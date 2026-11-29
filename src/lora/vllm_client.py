"""OpenAI-compatible vLLM client for the trained LoRA ranking adapter.

The adapter is served by ``vllm serve`` on its own port (8001 by default) and is
*not* the FastAPI app, which listens on ``PORT`` (8000 by default). Point
``VLLM_BASE_URL`` at the vLLM OpenAI-compatible root, e.g.
``http://127.0.0.1:8001/v1``.

Deterministic constraints (category, budget, license, required features) are
applied locally before any candidate is sent to the model. The model only
proposes an order for the already-eligible candidates, and prices, licenses,
evidence links, and explanations still come from the repository records.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

import httpx

from src.config import settings
from src.models.product import DigitalProduct, PricingModel
from src.models.query import UserQuery

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "You are an expert digital-product recommendation ranking model. "
    "Rank only the candidate products provided from best to worst match for the "
    "user request. Enforce every stated constraint, never invent products, prices, "
    "or features, and reply with JSON only in the form "
    '{"ranked_ids": ["candidate-id", ...]}.'
)

# Licenses that explicitly grant open-source usage.
_OPEN_SOURCE_LICENSE_TOKENS = (
    "apache-2.0",
    "apache 2.0",
    "mit license",
    "bsd-2-clause",
    "bsd-3-clause",
    "isc license",
    "mpl-2.0",
    "gpl-",
    "lgpl-",
    "agpl-",
    "epl-",
    "unlicense",
    "cc0-1.0",
)


def _is_open_source(product: DigitalProduct) -> bool:
    """Return True only for products with an explicit open-source marker."""
    if product.pricing.model == PricingModel.OPEN_SOURCE:
        return True
    license_text = (product.license or "").lower()
    return any(token in license_text for token in _OPEN_SOURCE_LICENSE_TOKENS)


def feature_supported(feature: str, product: DigitalProduct) -> bool:
    """Return True when the product record evidences every token of the feature.

    Matching uses the product name, description, features and tags, so a
    canonical label such as "Browser Automation" is satisfied by a record that
    stores the same concept as a tag rather than an identically worded feature.
    """
    tokens = [token for token in re.findall(r"[a-z0-9]+", feature.casefold()) if len(token) > 1]
    if not tokens:
        return True
    record = " ".join(
        [
            product.name,
            product.description,
            " ".join(product.features),
            " ".join(product.tags),
        ]
    ).casefold()
    return all(token in record for token in tokens)


def filter_hard_constraints(
    query: UserQuery,
    candidates: Sequence[Tuple[DigitalProduct, float]],
) -> List[Tuple[DigitalProduct, float]]:
    """Filter mandatory constraints before the LLM reranker sees candidates.

    Unknown prices do not satisfy a mandatory budget check unless a free tier is
    explicitly recorded. An open-source request requires an explicit OSS license
    marker; unknown licenses are not assumed to be open source.
    """
    eligible: List[Tuple[DigitalProduct, float]] = []
    required_features = [value.strip().casefold() for value in query.required_features if value.strip()]

    for product, score in candidates:
        if query.category is not None and product.category != query.category:
            continue

        if query.must_have_open_source and not _is_open_source(product):
            continue

        if query.max_monthly_budget is not None:
            price = product.pricing.starting_price_usd_monthly
            has_free_tier = bool(product.pricing.free_tier_available)
            if price is None:
                if not has_free_tier:
                    continue
            elif price > query.max_monthly_budget and not has_free_tier:
                continue

        if required_features and not all(
            feature_supported(feature, product) for feature in required_features
        ):
            continue

        eligible.append((product, float(score)))

    return eligible


def _candidate_text(candidates: Sequence[Tuple[DigitalProduct, float]]) -> str:
    """Render candidates compactly for the model prompt."""
    blocks: List[str] = []
    for product, _score in candidates:
        price = product.pricing.starting_price_usd_monthly
        price_text = "unknown" if price is None else f"${price}/mo"
        block = (
            f"- ID: {product.id}\n"
            f"  Name: {product.name}\n"
            f"  Category: {product.category.value}\n"
            f"  Pricing: {product.pricing.model.value} ({price_text}; "
            f"free tier: {product.pricing.free_tier_available})\n"
            f"  License: {product.license or 'unknown'}\n"
            f"  Features: {', '.join(product.features[:8])}\n"
            f"  Description: {(product.description or '')[:180]}\n"
            f"  URL: {product.source_url}"
        )
        blocks.append(block)
    return "\n\n".join(blocks)


def parse_ranked_ids(content: str, valid_ids: Iterable[str]) -> List[str]:
    """Parse a model ranking, reject unknown IDs/duplicates, and append omitted IDs.

    Models do not always honour the JSON-only instruction (a small or lightly
    trained adapter especially). A fenced or prose-wrapped response is recovered
    by extracting the known candidate IDs in the order they appear; only a
    response with no recognisable candidate raises.
    """
    cleaned = (content or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE)

    valid_order = list(dict.fromkeys(str(item) for item in valid_ids))
    valid_set = set(valid_order)

    payload: Any = None
    attempts = [cleaned]
    embedded = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if embedded and embedded.group(0) != cleaned:
        attempts.append(embedded.group(0))
    for attempt in attempts:
        try:
            payload = json.loads(attempt)
            break
        except (json.JSONDecodeError, TypeError, ValueError):
            continue

    ordered: List[str] = []
    if isinstance(payload, dict) and isinstance(payload.get("ranked_ids"), list):
        for item in payload["ranked_ids"]:
            if isinstance(item, str) and item in valid_set and item not in ordered:
                ordered.append(item)
    else:
        for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9._-]*", cleaned):
            if token in valid_set and token not in ordered:
                ordered.append(token)

    if not ordered:
        raise ValueError("model response contained no valid candidate IDs")

    # Candidates the model omitted keep their deterministic relative position.
    ordered.extend(item for item in valid_order if item not in ordered)
    return ordered


def _same_port_as_api(base_url: str) -> bool:
    """Detect a vLLM base URL pointed at the FastAPI app's own port."""
    try:
        parsed = urlparse(base_url if "//" in base_url else f"//{base_url}")
        port = parsed.port
    except ValueError:
        return False
    return port is not None and port == settings.port


class VLLMLoRAClient:
    """Small async client for a vLLM OpenAI-compatible server."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        model_name: Optional[str] = None,
        api_key: Optional[str] = None,
        timeout_seconds: Optional[float] = None,
    ) -> None:
        resolved_base_url = settings.vllm_base_url if base_url is None else base_url
        self.base_url = (resolved_base_url or "").rstrip("/")
        self.model_name = model_name or settings.vllm_model
        self.api_key = api_key if api_key is not None else (settings.vllm_api_key or "")
        self.timeout_seconds = (
            settings.vllm_timeout_seconds if timeout_seconds is None else timeout_seconds
        )
        if self.base_url and _same_port_as_api(self.base_url):
            # vLLM must not share the API port; otherwise requests land on the SPA.
            logger.warning(
                "VLLM_BASE_URL (%s) uses the API port %s; serve vLLM on its own port "
                "(e.g. 8001) or the reranker will not reach the model.",
                self.base_url,
                settings.port,
            )

    @property
    def enabled(self) -> bool:
        return bool(self.base_url)

    async def rerank(
        self,
        query: UserQuery,
        candidates: Sequence[Tuple[DigitalProduct, float]],
        model_name: Optional[str] = None,
    ) -> List[str]:
        """Return candidate IDs in adapter-predicted order; raise on service errors."""
        valid_ids = [product.id for product, _score in candidates]
        if not candidates:
            return []
        if not self.enabled:
            raise RuntimeError("VLLM_BASE_URL is not configured")

        user_prompt = (
            f"User Request: {query.raw_query}\n\n"
            f"Mandatory constraints: category={query.category.value if query.category else 'any'}; "
            f"max_monthly_budget={query.max_monthly_budget}; "
            f"must_have_open_source={query.must_have_open_source}; "
            f"required_features={query.required_features}\n\n"
            f"Retrieved Candidates:\n{_candidate_text(candidates)}\n\n"
            "Task: Return ranked candidate IDs from best to worst. Return JSON only."
        )
        payload: dict[str, Any] = {
            "model": (model_name or self.model_name),
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0,
            "max_tokens": 384,
            "response_format": {"type": "json_object"},
        }
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        content = await self._chat_completion(payload, headers)
        return parse_ranked_ids(content, valid_ids)

    async def _chat_completion(self, payload: dict[str, Any], headers: dict[str, str]) -> str:
        """POST /chat/completions and return the assistant message text."""
        url = f"{self.base_url}/chat/completions"
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            response = await client.post(url, headers=headers, json=payload)
            # Older vLLM builds may not support OpenAI's response_format field.
            if response.status_code == 400:
                fallback_payload = dict(payload)
                fallback_payload.pop("response_format", None)
                response = await client.post(url, headers=headers, json=fallback_payload)
            response.raise_for_status()

        body = response.json()
        try:
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ValueError("Unexpected vLLM chat-completions response shape") from exc
        if isinstance(content, list):
            content = "".join(
                part.get("text", "") for part in content if isinstance(part, dict)
            )
        if not isinstance(content, str):
            raise ValueError("vLLM message content is not text")
        return content
