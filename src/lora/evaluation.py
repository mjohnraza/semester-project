"""Comparative evaluation of a no-retrieval baseline, Hybrid RAG, and LoRA+RAG.

Every number in the report is measured on this run:

* **Zero-shot proxy** – no retrieval and no model: catalog products ordered by
  their stored popularity score, under the same hard constraints as the other
  arms. It is a deterministic baseline, not a live LLM call.
* **Hybrid RAG** – the production BM25/vector retriever plus constraint reranker.
* **LoRA + RAG** – the same retrieval, then the trained adapter's ordering when
  real adapter weights exist. When no adapter is available the arm is reported
  as a RAG copy and the limitation is stated in the report.

Latency is timed per arm. Constraint satisfaction and hallucination are explicit
ratios over the returned lists, defined in ``metric_definitions``.
"""
import asyncio
import logging
import math
import time
from typing import Any, Dict, List, Sequence, Set

from src.config import settings
from src.data.loader import catalog
from src.lora.inference import LoRAInferenceUnavailable, lora_inference
from src.lora.vllm_client import filter_hard_constraints
from src.models.evaluation import EvaluationMetrics, EvaluationQuery, ModelComparisonReport
from src.models.product import DigitalProduct
from src.models.query import UserQuery
from src.retrieval.hybrid_retriever import HybridRetriever

logger = logging.getLogger(__name__)


def _satisfies_constraints(product: DigitalProduct, query: UserQuery) -> bool:
    if query.category is not None and product.category != query.category:
        return False
    if query.max_monthly_budget is not None:
        price = product.pricing.starting_price_usd_monthly
        if not product.pricing.free_tier_available and price is not None:
            if price > query.max_monthly_budget:
                return False
    if query.must_have_open_source:
        licence = (product.license or "").lower()
        if product.pricing.model.value != "Open Source" and "open" not in licence:
            return False
    if query.required_features:
        record = " ".join(
            [product.name, product.description, " ".join(product.features), " ".join(product.tags)]
        ).lower()
        for feature in query.required_features:
            if feature.lower() not in record:
                return False
    return True


def _metrics_for(
    ranked_lists: Sequence[List[DigitalProduct]],
    queries: Sequence[EvaluationQuery],
    queries_used: Sequence[UserQuery],
    latencies_ms: Sequence[float],
    catalog_ids: Set[str],
) -> EvaluationMetrics:
    ndcg, mrr, p1, p3, p5 = [], [], [], [], []
    satisfied_total = 0
    returned_total = 0
    ungrounded_total = 0

    for products, gold, query in zip(ranked_lists, queries, queries_used):
        ids = [product.id for product in products]
        ndcg.append(RecommendationEvaluator.calculate_ndcg(ids, gold.expected_top_ids, 5))
        mrr.append(RecommendationEvaluator.calculate_mrr(ids, gold.expected_top_ids))
        p1.append(RecommendationEvaluator.calculate_precision_at_k(ids, gold.expected_top_ids, 1))
        p3.append(RecommendationEvaluator.calculate_precision_at_k(ids, gold.expected_top_ids, 3))
        p5.append(RecommendationEvaluator.calculate_precision_at_k(ids, gold.expected_top_ids, 5))

        for product in products:
            returned_total += 1
            if _satisfies_constraints(product, query):
                satisfied_total += 1
            if product.id not in catalog_ids:
                ungrounded_total += 1

    count = max(len(ranked_lists), 1)
    return EvaluationMetrics(
        ndcg_at_5=round(sum(ndcg) / count, 3),
        mrr=round(sum(mrr) / count, 3),
        precision_at_1=round(sum(p1) / count, 3),
        precision_at_3=round(sum(p3) / count, 3),
        precision_at_5=round(sum(p5) / count, 3),
        constraint_satisfaction_rate=round(satisfied_total / returned_total, 3) if returned_total else 0.0,
        hallucination_score=round(ungrounded_total / returned_total, 3) if returned_total else 0.0,
        avg_latency_ms=round(sum(latencies_ms) / max(len(latencies_ms), 1), 3),
    )


class RecommendationEvaluator:
    """Computes nDCG@K, MRR, Precision@K, constraint satisfaction, and grounding."""

    BENCHMARK_QUERIES = [
        EvaluationQuery(
            query_id="eval-1",
            user_prompt="I need an open-source vector database for Python with metadata filtering and zero budget",
            category="Vector Databases",
            expected_top_ids=["qdrant-vector-db", "chroma-vector-db"],
            hard_constraints={"max_budget": 0.0, "must_open_source": True},
        ),
        EvaluationQuery(
            query_id="eval-2",
            user_prompt="Best tool for web scraping dynamic JavaScript pages to extract markdown for LLMs",
            category="Developer Tools",
            expected_top_ids=["firecrawl-crawler", "playwright-framework"],
            hard_constraints={"category": "Developer Tools"},
        ),
        EvaluationQuery(
            query_id="eval-3",
            user_prompt="Modern framework for building stateful multi-agent workflows with human-in-the-loop",
            category="AI Tools",
            expected_top_ids=["langgraph-agent-framework"],
            hard_constraints={"category": "AI Tools"},
        ),
        EvaluationQuery(
            query_id="eval-4",
            user_prompt="Observability and distributed tracing open-source standard for audit logging",
            category="Developer Tools",
            expected_top_ids=["opentelemetry-standard", "sentry-monitoring"],
            hard_constraints={"must_open_source": True},
        ),
    ]

    @staticmethod
    def calculate_dcg(relevance: List[int], k: int) -> float:
        dcg = 0.0
        for i in range(min(k, len(relevance))):
            dcg += (2**relevance[i] - 1) / math.log2(i + 2)
        return dcg

    @classmethod
    def calculate_ndcg(cls, retrieved_ids: List[str], ground_truth: List[str], k: int = 5) -> float:
        rel = [1 if item_id in ground_truth else 0 for item_id in retrieved_ids[:k]]
        ideal_rel = sorted(rel, reverse=True)
        dcg = cls.calculate_dcg(rel, k)
        idcg = cls.calculate_dcg(ideal_rel, k)
        return dcg / idcg if idcg > 0 else 0.0

    @staticmethod
    def calculate_mrr(retrieved_ids: List[str], ground_truth: List[str]) -> float:
        for rank, item_id in enumerate(retrieved_ids, start=1):
            if item_id in ground_truth:
                return 1.0 / rank
        return 0.0

    @staticmethod
    def calculate_precision_at_k(retrieved_ids: List[str], ground_truth: List[str], k: int) -> float:
        top_k = retrieved_ids[:k]
        if not top_k:
            return 0.0
        relevant = sum(1 for item_id in top_k if item_id in ground_truth)
        # Divide by the number of returned items so short lists are not penalised.
        return relevant / len(top_k)

    @staticmethod
    def _query_from(evaluation_query: EvaluationQuery) -> UserQuery:
        constraints: Dict[str, Any] = evaluation_query.hard_constraints or {}
        category = constraints.get("category")
        from src.models.product import ProductCategory
        from src.models.query import UserQuery as _UserQuery

        return _UserQuery(
            raw_query=evaluation_query.user_prompt,
            category=ProductCategory(category) if category else None,
            max_monthly_budget=constraints.get("max_budget"),
            must_have_open_source=bool(constraints.get("must_open_source", False)),
            required_features=list(constraints.get("required_features", [])),
            include_web_search=False,
            top_k=5,
        )

    @classmethod
    async def run_comparative_benchmark(cls) -> ModelComparisonReport:
        """Measure the three arms over the benchmark queries."""
        retriever = HybridRetriever()
        all_products = catalog.get_all()
        catalog_ids = {product.id for product in all_products}
        queries = cls.BENCHMARK_QUERIES
        user_queries = [cls._query_from(query) for query in queries]

        notes: List[str] = [
            "Zero-shot is a no-retrieval popularity baseline (deterministic proxy), "
            "not a live LLM call. All three arms enforce the same category, budget, "
            "licence, and required-feature constraints.",
        ]

        # --- Arm 1: no-retrieval zero-shot proxy -------------------------------
        zero_lists: List[List[DigitalProduct]] = []
        zero_latencies: List[float] = []
        for query in user_queries:
            started = time.perf_counter()
            eligible = [p for p in all_products if _satisfies_constraints(p, query)]
            eligible.sort(key=lambda product: product.popularity_score, reverse=True)
            zero_lists.append(eligible[: query.top_k])
            zero_latencies.append((time.perf_counter() - started) * 1000.0)

        # --- Arm 2: Hybrid RAG -------------------------------------------------
        # Apply the same production hard filters the ranking agent applies, so
        # every arm is measured under identical constraints.
        rag_lists: List[List[DigitalProduct]] = []
        rag_latencies: List[float] = []
        for query in user_queries:
            started = time.perf_counter()
            candidates = await retriever.retrieve(query)
            eligible = filter_hard_constraints(query, candidates)
            rag_lists.append([product for product, _score in eligible][: query.top_k])
            rag_latencies.append((time.perf_counter() - started) * 1000.0)

        # --- Arm 3: LoRA + RAG -------------------------------------------------
        adapter_loaded = lora_inference.is_loaded and settings.lora_arm_enabled
        lora_lists: List[List[DigitalProduct]] = []
        lora_latencies: List[float] = []
        adapter_measured = 0
        adapter_reordered = 0

        if adapter_loaded:
            for query, rag_products in zip(user_queries, rag_lists):
                started = time.perf_counter()
                scored = [(product, 1.0) for product in rag_products]
                try:
                    ordered_ids = await asyncio.to_thread(lora_inference.rerank, query, scored)
                    by_id = {product.id: product for product in rag_products}
                    ordered = [by_id[pid] for pid in ordered_ids if pid in by_id]
                    # Keep any candidate the model omitted at the end.
                    ordered.extend(product for product in rag_products if product not in ordered)
                    lora_lists.append(ordered[: query.top_k])
                    adapter_measured += 1
                    rag_ids = [product.id for product in rag_products[: query.top_k]]
                    if [product.id for product in ordered[: query.top_k]] != rag_ids:
                        adapter_reordered += 1
                except (LoRAInferenceUnavailable, RuntimeError, OSError) as exc:
                    logger.warning("LoRA adapter inference failed during evaluation: %s", exc)
                    notes.append(f"LoRA arm fell back to RAG ordering: {exc}")
                    lora_lists.append(list(rag_products))
                lora_latencies.append((time.perf_counter() - started) * 1000.0)
            notes.append(
                f"The trained adapter produced the LoRA+RAG ordering for "
                f"{adapter_measured}/{len(user_queries)} benchmark queries; "
                f"{adapter_reordered} of those orderings differ from Hybrid RAG."
            )
        else:
            notes.append(
                "No trained adapter weights are present, so the LoRA+RAG arm mirrors "
                "the measured RAG results instead of claiming adapter gains."
            )
            lora_lists = [list(products) for products in rag_lists]
            lora_latencies = list(rag_latencies)

        zero = _metrics_for(zero_lists, queries, user_queries, zero_latencies, catalog_ids)
        rag = _metrics_for(rag_lists, queries, user_queries, rag_latencies, catalog_ids)
        lora = _metrics_for(lora_lists, queries, user_queries, lora_latencies, catalog_ids)

        def _delta(baseline: float, value: float) -> float:
            if baseline == 0:
                return 0.0
            return round(((value - baseline) / baseline) * 100, 2)

        # Without adapter weights the LoRA arm is a RAG copy, so reporting a
        # "LoRA improvement" would misattribute retrieval gains.
        improvement_ndcg = _delta(zero.ndcg_at_5, lora.ndcg_at_5) if adapter_loaded else 0.0
        improvement_mrr = _delta(zero.mrr, lora.mrr) if adapter_loaded else 0.0

        if not adapter_loaded:
            verdict = (
                "LoRA+RAG is reported without a trained adapter, so no adapter gain is "
                f"claimed. Measured nDCG@5: zero-shot proxy {zero.ndcg_at_5}, RAG {rag.ndcg_at_5}."
            )
        elif lora.ndcg_at_5 > rag.ndcg_at_5:
            verdict = (
                f"The trained adapter improved nDCG@5 over Hybrid RAG "
                f"({rag.ndcg_at_5} -> {lora.ndcg_at_5}) on this four-query set."
            )
        else:
            verdict = (
                f"The trained adapter did not improve nDCG@5 over Hybrid RAG "
                f"({rag.ndcg_at_5} -> {lora.ndcg_at_5}) on this four-query set; this is "
                "reported as a negative result."
            )

        return ModelComparisonReport(
            baseline_zeroshot=zero,
            baseline_rag=rag,
            fine_tuned_lora_rag=lora,
            improvement_ndcg_pct=improvement_ndcg,
            improvement_mrr_pct=improvement_mrr,
            summary=verdict,
            lora_adapter_loaded=adapter_loaded,
            evaluation_notes=notes,
            metric_definitions={
                "ndcg_at_5": "Binary-relevance nDCG@5 against manually labelled expected IDs.",
                "mrr": "Reciprocal rank of the first expected ID.",
                "precision_at_k": "Relevant returned items / items actually returned (max k).",
                "constraint_satisfaction_rate": "Returned items satisfying all hard constraints / returned items.",
                "hallucination_score": "Returned items whose ID is absent from the verified catalog / returned items.",
                "avg_latency_ms": "Wall-clock time per query, averaged per arm.",
            },
        )


evaluator = RecommendationEvaluator()
