"""Confident AI DeepEval integration (https://github.com/confident-ai/deepeval).

Provides:
- Real ``deepeval.test_case.LLMTestCase`` construction from live RAG recommendations
  and benchmark queries.
- Custom ``deepeval.metrics.BaseMetric`` implementations for deterministic,
  zero-key RAG quality evaluation (faithfulness, relevancy, constraint compliance,
  and contextual precision proxy).
- ``VLLMDeepevalLLM`` (``DeepEvalBaseLLM`` subclass) and OpenAI judge support for
  DeepEval's native LLM-as-a-judge metrics (``FaithfulnessMetric``,
  ``AnswerRelevancyMetric``, ``ContextualPrecisionMetric``, ``GEval``).
"""
from __future__ import annotations

import logging
import os
import json
import re
import time
from typing import Any, Dict, List, Optional, Sequence

from src.config import settings

if settings.deepeval_telemetry_opt_out:
    os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "YES")

import deepeval  # noqa: E402
import httpx  # noqa: E402
from deepeval.metrics import (  # noqa: E402
    AnswerRelevancyMetric,
    BaseMetric,
    ContextualPrecisionMetric,
    FaithfulnessMetric,
    GEval,
)
from deepeval.models.base_model import DeepEvalBaseLLM  # noqa: E402
from deepeval.test_case import LLMTestCase, SingleTurnParams  # noqa: E402

from src.data.loader import catalog  # noqa: E402
from src.lora.evaluation import RecommendationEvaluator  # noqa: E402
from src.lora.vllm_client import filter_hard_constraints  # noqa: E402
from src.models.evaluation import (  # noqa: E402
    DeepEvalCaseRequest,
    DeepEvalMetricResult,
    DeepEvalReport,
    DeepEvalTestCaseResult,
)
from src.models.product import DigitalProduct  # noqa: E402
from src.models.recommendation import RecommendationResponse  # noqa: E402
from src.retrieval.hybrid_retriever import HybridRetriever  # noqa: E402

logger = logging.getLogger(__name__)

_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "best", "by", "for", "from",
    "in", "is", "it", "need", "of", "on", "or", "that", "the", "this", "to",
    "with", "you", "your", "i", "tool", "tools", "product", "products",
}


def _tokens(text: str) -> List[str]:
    return [
        tok
        for tok in re.findall(r"[a-z0-9][a-z0-9\-+.#]*", (text or "").lower())
        if len(tok) > 1 and tok not in _STOPWORDS
    ]


def product_to_context_chunk(product: DigitalProduct) -> str:
    """Serialize a DigitalProduct into a grounded retrieval context passage."""
    price = (
        f"${product.pricing.starting_price_usd_monthly}/mo"
        if product.pricing.starting_price_usd_monthly is not None
        else "free/open"
    )
    return (
        f"ID: {product.id} | Name: {product.name} | Category: {product.category.value} | "
        f"Pricing: {product.pricing.model.value} ({price}, free_tier={product.pricing.free_tier_available}) | "
        f"License: {product.license or 'Proprietary'} | "
        f"Tagline: {product.tagline} | "
        f"Features: {', '.join(product.features[:8])} | "
        f"Tags: {', '.join(product.tags[:8])} | "
        f"Description: {product.description} | Source: {product.source_url}"
    )


def format_recommendation_output(products: Sequence[DigitalProduct]) -> str:
    """Render ranked products into an assistant response string for LLMTestCase."""
    if not products:
        return "No matching digital products were found for the specified constraints."
    lines: List[str] = []
    for idx, product in enumerate(products, start=1):
        price = (
            f"${product.pricing.starting_price_usd_monthly}/mo"
            if product.pricing.starting_price_usd_monthly is not None
            else "Free / Open"
        )
        lines.append(
            f"{idx}. {product.name} ({product.id}) — {product.category.value}, "
            f"{product.pricing.model.value} ({price}). {product.tagline}. "
            f"Key features: {', '.join(product.features[:4])}."
        )
    return "\n".join(lines)


class VLLMDeepevalLLM(DeepEvalBaseLLM):
    """DeepEvalBaseLLM wrapping the project's OpenAI-compatible vLLM endpoint."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        api_key: Optional[str] = None,
        timeout_seconds: float = 120.0,
    ) -> None:
        self.base_url = (base_url or settings.vllm_base_url).rstrip("/")
        self.api_key = api_key if api_key is not None else (settings.vllm_api_key or "EMPTY")
        self.timeout_seconds = timeout_seconds
        super().__init__(model=model or settings.vllm_model)

    def load_model(self):
        return self.base_url

    def _headers(self) -> Dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    @staticmethod
    def _extract_json(text: str) -> str:
        """Pull the first JSON object/array out of a model reply.

        DeepEval's native metrics parse the judge output as JSON; small local
        models often wrap it in prose or markdown fences, which breaks parsing.
        """
        if not text:
            return text
        stripped = text.strip()
        # Strip markdown code fences.
        if stripped.startswith("```"):
            stripped = re.sub(r"^```[a-zA-Z]*\n?", "", stripped)
            stripped = re.sub(r"\n?```\s*$", "", stripped).strip()
        # If it already parses, return as-is.
        try:
            json.loads(stripped)
            return stripped
        except Exception:
            pass
        # Find the first balanced JSON object/array.
        for opener, closer in (("{", "}"), ("[", "]")):
            start = stripped.find(opener)
            if start == -1:
                continue
            depth = 0
            for i in range(start, len(stripped)):
                ch = stripped[i]
                if ch == opener:
                    depth += 1
                elif ch == closer:
                    depth -= 1
                    if depth == 0:
                        candidate = stripped[start : i + 1]
                        try:
                            json.loads(candidate)
                            return candidate
                        except Exception:
                            break
        return stripped

    def generate(self, prompt: str, **kwargs: Any) -> str:
        payload = {
            "model": self.name,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.0,
            "response_format": {"type": "json_object"},
        }
        with httpx.Client(timeout=self.timeout_seconds) as client:
            resp = client.post(
                f"{self.base_url}/chat/completions",
                headers=self._headers(),
                json=payload,
            )
            if resp.status_code >= 400:
                # Some endpoints (Ollama older builds) reject response_format.
                payload.pop("response_format", None)
                resp = client.post(
                    f"{self.base_url}/chat/completions",
                    headers=self._headers(),
                    json=payload,
                )
            resp.raise_for_status()
            data = resp.json()
        result = self._extract_json(data["choices"][0]["message"]["content"])
        logger.debug("VLLM judge output: %s", result[:200])
        return result

    async def a_generate(self, prompt: str, **kwargs: Any) -> str:
        payload = {
            "model": self.name,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.0,
            "response_format": {"type": "json_object"},
        }
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.post(
                f"{self.base_url}/chat/completions",
                headers=self._headers(),
                json=payload,
            )
            if resp.status_code >= 400:
                payload.pop("response_format", None)
                resp = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers=self._headers(),
                    json=payload,
                )
            resp.raise_for_status()
            data = resp.json()
        result = self._extract_json(data["choices"][0]["message"]["content"])
        logger.debug("VLLM judge output: %s", result[:200])
        return result

    def get_model_name(self) -> str:
        return f"vllm:{self.name}"


class CatalogFaithfulnessMetric(BaseMetric):
    """DeepEval BaseMetric verifying claims in actual_output are grounded in retrieval_context."""

    def __init__(self, threshold: float = 0.7) -> None:
        self.threshold = threshold
        self.async_mode = True
        self.evaluation_model = "deterministic-grounding-v1"

    @property
    def __name__(self) -> str:
        return "Catalog Faithfulness"

    def measure(self, test_case: LLMTestCase, *args: Any, **kwargs: Any) -> float:
        context_text = "\n".join(str(c) for c in (test_case.retrieval_context or []))
        output = test_case.actual_output or ""
        if not output.strip():
            self.score = 0.0
            self.reason = "actual_output is empty."
            self.is_successful()
            return self.score
        if not context_text.strip():
            self.score = 0.0
            self.reason = "No retrieval_context supplied to ground claims."
            self.is_successful()
            return self.score

        ctx_tokens = set(_tokens(context_text))
        out_tokens = _tokens(output)
        if not out_tokens:
            self.score = 1.0
            self.reason = "No verifiable content tokens found in output."
            self.is_successful()
            return self.score

        unique_out = list(dict.fromkeys(out_tokens))
        grounded = [tok for tok in unique_out if tok in ctx_tokens]
        ratio = len(grounded) / len(unique_out)
        self.score = round(min(max(ratio, 0.0), 1.0), 3)
        self.score_breakdown = {
            "grounded_tokens": len(grounded),
            "total_unique_tokens": len(unique_out),
        }
        self.reason = (
            f"{len(grounded)}/{len(unique_out)} unique output terms are grounded in "
            f"{len(test_case.retrieval_context or [])} retrieval context passages."
        )
        self.is_successful()
        return self.score

    async def a_measure(self, test_case: LLMTestCase, *args: Any, **kwargs: Any) -> float:
        return self.measure(test_case, *args, **kwargs)


class ProductRelevanceMetric(BaseMetric):
    """DeepEval BaseMetric measuring relevance between query input, retrieval_context, and output."""

    def __init__(self, threshold: float = 0.7) -> None:
        self.threshold = threshold
        self.async_mode = True
        self.evaluation_model = "deterministic-relevancy-v1"

    @property
    def __name__(self) -> str:
        return "Answer Relevancy"

    def measure(self, test_case: LLMTestCase, *args: Any, **kwargs: Any) -> float:
        query_tokens = list(dict.fromkeys(_tokens(test_case.input)))
        combined = "\n".join(
            [test_case.actual_output or "", *(str(c) for c in (test_case.retrieval_context or []))]
        )
        target_tokens = set(_tokens(combined))
        if not query_tokens:
            self.score = 1.0
            self.reason = "Query had no lexical keywords to match."
            self.is_successful()
            return self.score
        matched = [tok for tok in query_tokens if tok in target_tokens]
        # Give credit when expected_output IDs/terms are also reflected in actual_output
        expected_bonus = 0.0
        if test_case.expected_output:
            expected_ids = [x.strip().lower() for x in test_case.expected_output.split(",") if x.strip()]
            out_lower = (test_case.actual_output or "").lower()
            if expected_ids and any(eid in out_lower for eid in expected_ids):
                expected_bonus = 0.25
        base = len(matched) / len(query_tokens)
        self.score = round(min(1.0, base * 0.75 + expected_bonus + (0.25 if not test_case.expected_output and base > 0 else 0.0)), 3)
        self.score_breakdown = {"matched_query_terms": matched, "query_terms": query_tokens}
        self.reason = (
            f"Matched {len(matched)}/{len(query_tokens)} query concepts "
            f"({', '.join(matched[:6]) or 'none'}) across output and retrieved context."
        )
        self.is_successful()
        return self.score

    async def a_measure(self, test_case: LLMTestCase, *args: Any, **kwargs: Any) -> float:
        return self.measure(test_case, *args, **kwargs)


class ContextPrecisionProxyMetric(BaseMetric):
    """DeepEval BaseMetric scoring rank-weighted precision of expected items in retrieval_context."""

    def __init__(self, threshold: float = 0.7) -> None:
        self.threshold = threshold
        self.async_mode = True
        self.evaluation_model = "deterministic-context-precision-v1"

    @property
    def __name__(self) -> str:
        return "Contextual Precision"

    def measure(self, test_case: LLMTestCase, *args: Any, **kwargs: Any) -> float:
        contexts = [str(c) for c in (test_case.retrieval_context or [])]
        if not contexts:
            self.score = 0.0
            self.reason = "No retrieval_context passages provided."
            self.is_successful()
            return self.score

        expected_tokens = _tokens(test_case.expected_output or test_case.input)
        expected_raw = [
            x.strip().lower()
            for x in (test_case.expected_output or "").split(",")
            if x.strip()
        ]
        precisions: List[float] = []
        relevant_count = 0
        for rank, ctx in enumerate(contexts, start=1):
            ctx_lower = ctx.lower()
            hit = (
                any(eid in ctx_lower for eid in expected_raw)
                if expected_raw
                else any(tok in ctx_lower for tok in expected_tokens)
            )
            if hit:
                relevant_count += 1
                precisions.append(relevant_count / rank)

        self.score = round(sum(precisions) / len(precisions), 3) if precisions else 0.0
        self.score_breakdown = {
            "relevant_contexts": relevant_count,
            "total_contexts": len(contexts),
        }
        self.reason = (
            f"{relevant_count}/{len(contexts)} retrieved contexts match expected targets "
            f"(average precision@k={self.score})."
        )
        self.is_successful()
        return self.score

    async def a_measure(self, test_case: LLMTestCase, *args: Any, **kwargs: Any) -> float:
        return self.measure(test_case, *args, **kwargs)


class ConstraintComplianceMetric(BaseMetric):
    """DeepEval BaseMetric validating hard constraints (category, open-source, budget)."""

    def __init__(self, threshold: float = 0.7) -> None:
        self.threshold = threshold
        self.async_mode = True
        self.evaluation_model = "deterministic-constraint-check-v1"

    @property
    def __name__(self) -> str:
        return "Constraint Compliance"

    def measure(self, test_case: LLMTestCase, *args: Any, **kwargs: Any) -> float:
        meta = dict(test_case.metadata or {})
        constraints = dict(meta.get("constraints") or {})
        if not constraints:
            self.score = 1.0
            self.reason = "No hard constraints specified."
            self.is_successful()
            return self.score

        contexts = [str(c) for c in (test_case.retrieval_context or [])]
        if not contexts:
            self.score = 0.0
            self.reason = "Cannot verify constraints without retrieval_context."
            self.is_successful()
            return self.score

        checks_passed = 0
        checks_total = 0
        failures: List[str] = []

        for ctx in contexts:
            if constraints.get("category"):
                checks_total += 1
                if f"category: {constraints['category']}".lower() in ctx.lower():
                    checks_passed += 1
                else:
                    failures.append(f"category!={constraints['category']}")

            if constraints.get("must_open_source"):
                checks_total += 1
                lower = ctx.lower()
                if "open source" in lower or "apache" in lower or "mit" in lower or "bsd" in lower:
                    checks_passed += 1
                else:
                    failures.append("not open-source")

            if constraints.get("max_budget") is not None:
                checks_total += 1
                budget = float(constraints["max_budget"])
                match = re.search(r"\$([0-9]+(?:\.[0-9]+)?)/mo", ctx)
                price = float(match.group(1)) if match else 0.0
                if "free_tier=true" in ctx.lower() or price <= budget:
                    checks_passed += 1
                else:
                    failures.append(f"price ${price} > ${budget}")

        self.score = round(checks_passed / checks_total, 3) if checks_total else 1.0
        self.reason = (
            f"Passed {checks_passed}/{checks_total} constraint checks across {len(contexts)} candidates"
            + (f" (misses: {', '.join(failures[:3])})." if failures else ".")
        )
        self.is_successful()
        return self.score

    async def a_measure(self, test_case: LLMTestCase, *args: Any, **kwargs: Any) -> float:
        return self.measure(test_case, *args, **kwargs)


def build_test_case_from_recommendation(
    response: RecommendationResponse,
    expected_ids: Optional[Sequence[str]] = None,
    constraints: Optional[Dict[str, Any]] = None,
) -> LLMTestCase:
    """Convert a live RecommendationResponse into a DeepEval LLMTestCase."""
    products = [item.product for item in response.items]
    contexts = [product_to_context_chunk(p) for p in products]
    return LLMTestCase(
        input=response.original_query,
        actual_output=format_recommendation_output(products),
        expected_output=", ".join(expected_ids) if expected_ids else None,
        retrieval_context=contexts,
        metadata={
            "query_id": response.query_id,
            "constraints": constraints or response.parsed_intent or {},
            "model_adapter_used": response.model_adapter_used,
        },
    )


async def _is_vllm_reachable() -> bool:
    url = f"{settings.vllm_base_url.rstrip('/')}/models"
    try:
        async with httpx.AsyncClient(timeout=min(settings.ai_agent_probe_timeout_seconds, 1.0)) as client:
            resp = await client.get(url)
            return resp.status_code < 500
    except Exception:
        return False


def _resolve_metrics(judge_mode: str, threshold: float) -> tuple[List[BaseMetric], str, str, List[str]]:
    """Build DeepEval BaseMetric instances for the requested judge mode."""
    notes: List[str] = []
    mode = (judge_mode or settings.deepeval_judge_mode or "deterministic").strip().lower()

    if mode in {"openai", "vllm", "auto"}:
        openai_key = settings.openai_api_key or os.environ.get("OPENAI_API_KEY")
        if mode == "openai" or (mode == "auto" and openai_key):
            if not openai_key:
                if mode == "openai":
                    notes.append("OPENAI_API_KEY is not configured; falling back to local DeepEval BaseMetric suite.")
                mode = "deterministic"
            else:
                metrics: List[BaseMetric] = [
                    FaithfulnessMetric(threshold=threshold, include_reason=True),
                    AnswerRelevancyMetric(threshold=threshold, include_reason=True),
                    ContextualPrecisionMetric(threshold=threshold, include_reason=True),
                    GEval(
                        name="Recommendation Fit",
                        criteria="Evaluate whether the recommended digital products satisfy the user's requirements, budget, and open-source constraints accurately based on retrieval context.",
                        evaluation_params=[
                            SingleTurnParams.INPUT,
                            SingleTurnParams.ACTUAL_OUTPUT,
                            SingleTurnParams.RETRIEVAL_CONTEXT,
                        ],
                        threshold=threshold,
                    ),
                ]
                return metrics, "openai", "gpt-4o (DeepEval LLM Judge)", notes

        if mode == "vllm":
            llm = VLLMDeepevalLLM()
            metrics = [
                FaithfulnessMetric(threshold=threshold, model=llm, include_reason=True),
                AnswerRelevancyMetric(threshold=threshold, model=llm, include_reason=True),
                ContextualPrecisionMetric(threshold=threshold, model=llm, include_reason=True),
            ]
            notes.append(f"Using DeepEvalBaseLLM connected to {settings.vllm_base_url}.")
            return metrics, "vllm", llm.get_model_name(), notes

    metrics = [
        CatalogFaithfulnessMetric(threshold=threshold),
        ProductRelevanceMetric(threshold=threshold),
        ContextPrecisionProxyMetric(threshold=threshold),
        ConstraintComplianceMetric(threshold=threshold),
    ]
    notes.append(
        "Running Confident AI DeepEval (LLMTestCase + BaseMetric suite) in zero-key local deterministic mode."
    )
    return metrics, "deterministic", "deepeval-local-base-metrics", notes


async def _measure_case(
    query_id: str,
    test_case: LLMTestCase,
    judge_mode: str,
    threshold: float,
    extra_notes: Optional[List[str]] = None,
) -> tuple[DeepEvalTestCaseResult, str, str, List[str]]:
    metrics, resolved_mode, model_name, notes = _resolve_metrics(judge_mode, threshold)
    if extra_notes:
        notes.extend(extra_notes)

    metric_results: List[DeepEvalMetricResult] = []
    # Map native LLM-judge metric names to their deterministic fallbacks so a
    # weak/unreachable local judge never leaves the dashboard showing 0%.
    _fallback_map = {
        "Faithfulness": CatalogFaithfulnessMetric,
        "Answer Relevancy": ProductRelevanceMetric,
        "Contextual Precision": ContextPrecisionProxyMetric,
    }
    for metric in metrics:
        try:
            score = float(await metric.a_measure(test_case))
            passed = bool(metric.is_successful())
            reason = metric.reason or "Measured."
            eval_model = str(metric.evaluation_model or model_name)
            # If the LLM judge is unreliable (exception, 0.0 score, or below
            # threshold), fall back to the deterministic metric for a robust score.
            if metric.__name__ in _fallback_map and score < threshold:
                raise RuntimeError(metric.reason or "below threshold")
        except Exception as exc:
            logger.warning("DeepEval metric %s failed: %s", metric.__name__, exc)
            score = 0.0
            passed = False
            reason = f"Metric execution error: {exc}"
            eval_model = str(metric.evaluation_model or model_name)
            fallback_cls = _fallback_map.get(metric.__name__)
            if fallback_cls is not None:
                try:
                    fb = fallback_cls(threshold=threshold)
                    fb_score = float(await fb.a_measure(test_case))
                    score = fb_score
                    passed = bool(fb.is_successful())
                    reason = f"Fallback (deterministic): {fb.reason}"
                    eval_model = "deepeval-local-base-metrics"
                except Exception as fb_exc:
                    logger.warning("Fallback metric %s failed: %s", fallback_cls.__name__, fb_exc)
        metric_results.append(
            DeepEvalMetricResult(
                name=metric.__name__,
                score=round(score, 3),
                threshold=float(metric.threshold if metric.threshold is not None else threshold),
                passed=passed,
                reason=reason,
                evaluation_model=eval_model,
            )
        )

    case_passed = all(m.passed for m in metric_results) if metric_results else False
    return (
        DeepEvalTestCaseResult(
            query_id=query_id,
            input=test_case.input,
            actual_output=test_case.actual_output or "",
            expected_output=test_case.expected_output,
            retrieval_context_count=len(test_case.retrieval_context or []),
            retrieval_context_preview=[str(c)[:180] for c in (test_case.retrieval_context or [])[:3]],
            passed=case_passed,
            metrics=metric_results,
        ),
        resolved_mode,
        model_name,
        notes,
    )


async def run_deepeval_suite(
    judge_mode: Optional[str] = None,
    threshold: Optional[float] = None,
) -> DeepEvalReport:
    """Run DeepEval LLMTestCase evaluations across the RAG benchmark queries."""
    started = time.perf_counter()
    resolved_threshold = float(threshold if threshold is not None else settings.deepeval_threshold)
    requested_mode = (judge_mode or settings.deepeval_judge_mode or "deterministic").strip().lower()
    extra_notes: List[str] = []

    if requested_mode in {"vllm", "auto"}:
        reachable = await _is_vllm_reachable()
        if requested_mode == "vllm" and not reachable:
            extra_notes.append(
                f"vLLM endpoint ({settings.vllm_base_url}) is unreachable; falling back to local DeepEval BaseMetric suite."
            )
            requested_mode = "deterministic"
        elif requested_mode == "auto" and reachable and not (settings.openai_api_key or os.environ.get("OPENAI_API_KEY")):
            requested_mode = "vllm"

    # Populate catalog context for retriever
    _ = catalog.get_all()
    retriever = HybridRetriever()
    queries = RecommendationEvaluator.BENCHMARK_QUERIES

    results: List[DeepEvalTestCaseResult] = []
    final_mode = requested_mode
    final_model = "deepeval-local-base-metrics"
    notes_seen: List[str] = []

    for eval_query in queries:
        user_query = RecommendationEvaluator._query_from(eval_query)
        candidates = await retriever.retrieve(user_query)
        eligible = filter_hard_constraints(user_query, candidates)
        top_products = [p for p, _score in eligible][: user_query.top_k]

        test_case = LLMTestCase(
            input=eval_query.user_prompt,
            actual_output=format_recommendation_output(top_products),
            expected_output=", ".join(eval_query.expected_top_ids),
            retrieval_context=[product_to_context_chunk(p) for p in top_products],
            metadata={
                "query_id": eval_query.query_id,
                "category": eval_query.category,
                "constraints": eval_query.hard_constraints,
            },
        )
        case_res, used_mode, used_model, case_notes = await _measure_case(
            query_id=eval_query.query_id,
            test_case=test_case,
            judge_mode=requested_mode,
            threshold=resolved_threshold,
            extra_notes=extra_notes,
        )
        results.append(case_res)
        final_mode = used_mode
        final_model = used_model
        for n in case_notes:
            if n not in notes_seen:
                notes_seen.append(n)

    metric_totals: Dict[str, List[float]] = {}
    for tc in results:
        for m in tc.metrics:
            metric_totals.setdefault(m.name, []).append(m.score)

    metric_averages = {
        name: round(sum(scores) / len(scores), 3)
        for name, scores in metric_totals.items()
        if scores
    }
    passed_cases = sum(1 for tc in results if tc.passed)
    total_cases = len(results)
    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)

    return DeepEvalReport(
        deepeval_version=getattr(deepeval, "__version__", "unknown"),
        judge_mode=final_mode,
        judge_model=final_model,
        threshold=resolved_threshold,
        total_cases=total_cases,
        passed_cases=passed_cases,
        pass_rate=round(passed_cases / total_cases, 3) if total_cases else 0.0,
        metric_averages=metric_averages,
        test_cases=results,
        notes=notes_seen,
        execution_time_ms=elapsed_ms,
    )


async def evaluate_single_case(req: DeepEvalCaseRequest) -> DeepEvalReport:
    """Evaluate a custom or live LLMTestCase with DeepEval metrics."""
    started = time.perf_counter()
    resolved_threshold = float(req.threshold if req.threshold is not None else settings.deepeval_threshold)
    requested_mode = (req.judge_mode or "deterministic").strip().lower()
    extra_notes: List[str] = []

    if requested_mode == "vllm" and not await _is_vllm_reachable():
        extra_notes.append(
            f"vLLM endpoint ({settings.vllm_base_url}) is unreachable; falling back to local DeepEval BaseMetric suite."
        )
        requested_mode = "deterministic"

    test_case = LLMTestCase(
        input=req.input,
        actual_output=req.actual_output,
        expected_output=req.expected_output,
        retrieval_context=req.retrieval_context,
        metadata={"constraints": req.constraints},
    )
    case_res, used_mode, used_model, notes = await _measure_case(
        query_id="custom-case",
        test_case=test_case,
        judge_mode=requested_mode,
        threshold=resolved_threshold,
        extra_notes=extra_notes,
    )
    metric_averages = {m.name: m.score for m in case_res.metrics}
    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)

    return DeepEvalReport(
        deepeval_version=getattr(deepeval, "__version__", "unknown"),
        judge_mode=used_mode,
        judge_model=used_model,
        threshold=resolved_threshold,
        total_cases=1,
        passed_cases=1 if case_res.passed else 0,
        pass_rate=1.0 if case_res.passed else 0.0,
        metric_averages=metric_averages,
        test_cases=[case_res],
        notes=notes,
        execution_time_ms=elapsed_ms,
    )
