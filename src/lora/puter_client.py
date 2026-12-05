"""OpenAI-compatible Puter.js client for AI model selection and ranking.

Puter provides 500+ models via https://api.puter.com/puterai/openai/v1/
using a user auth token. No local GPU or vLLM server is required.
The client mirrors VLLMLoRAClient's interface so the ranking agent can
swap providers without changing its control flow.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

import httpx

from src.config import settings
from src.models.product import DigitalProduct
from src.models.query import UserQuery
from src.lora.vllm_client import filter_hard_constraints

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "You are an expert digital-product recommendation ranking model. "
    "Rank only the candidate products provided from best to worst match for the "
    "user request. Enforce every stated constraint, never invent products, prices, "
    "or features, and reply with JSON only in the form "
    '{"ranked_ids": ["candidate-id", ...]}.'
)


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
    """Parse a model ranking, reject unknown IDs/duplicates, and append omitted IDs."""
    import re as _re

    cleaned = (content or "").strip()
    if cleaned.startswith("```"):
        cleaned = _re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=_re.IGNORECASE)

    valid_order = list(dict.fromkeys(str(item) for item in valid_ids))
    valid_set = set(valid_order)

    payload: Any = None
    attempts = [cleaned]
    embedded = _re.search(r"\{.*\}", cleaned, flags=_re.DOTALL)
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
        for token in _re.findall(r"[A-Za-z0-9][A-Za-z0-9._-]*", cleaned):
            if token in valid_set and token not in ordered:
                ordered.append(token)

    if not ordered:
        raise ValueError("model response contained no valid candidate IDs")

    ordered.extend(item for item in valid_order if item not in ordered)
    return ordered


class PuterClient:
    """Small async client for Puter's OpenAI-compatible endpoint."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        model_name: Optional[str] = None,
        auth_token: Optional[str] = None,
        timeout_seconds: Optional[float] = None,
    ) -> None:
        resolved_base_url = settings.puter_base_url if base_url is None else base_url
        self.base_url = (resolved_base_url or "").rstrip("/")
        self.model_name = model_name or settings.puter_model
        self.auth_token = auth_token if auth_token is not None else (settings.puter_auth_token or "")
        self.timeout_seconds = (
            settings.puter_timeout_seconds if timeout_seconds is None else timeout_seconds
        )

    @property
    def enabled(self) -> bool:
        return bool(self.base_url and self.auth_token)

    async def rerank(
        self,
        query: UserQuery,
        candidates: Sequence[Tuple[DigitalProduct, float]],
        model_name: Optional[str] = None,
    ) -> List[str]:
        """Return candidate IDs in model-predicted order; raise on service errors."""
        valid_ids = [product.id for product, _score in candidates]
        if not candidates:
            return []
        if not self.enabled:
            raise RuntimeError("PUTER_AUTH_TOKEN is not configured")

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
        }
        headers = {"Content-Type": "application/json"}
        if self.auth_token:
            headers["Authorization"] = f"Bearer {self.auth_token}"

        content = await self._chat_completion(payload, headers)
        return parse_ranked_ids(content, valid_ids)

    async def _chat_completion(self, payload: dict[str, Any], headers: dict[str, str]) -> str:
        """Call Puter's free /drivers/call endpoint and return the assistant text.

        The OpenAI-compatible /puterai/openai/v1/chat/completions endpoint
        requires a paid plan (402 for free accounts).  The /drivers/call
        endpoint works for every account, so we use it for free access.
        """
        drivers_url = self.base_url.split("/puterai/")[0] + "/drivers/call"
        model = payload.get("model", self.model_name)
        messages = payload.get("messages", [])
        puter_args = {k: v for k, v in payload.items() if k not in ("model", "messages")}
        puter_args["model"] = model
        puter_args["messages"] = messages
        puter_args["stream"] = True

        request_body = {
            "interface": "puter-chat-completion",
            "driver": "ai-chat",
            "method": "complete",
            "test_mode": False,
            "auth_token": self.auth_token,
            "args": puter_args,
        }

        content_parts: list[str] = []
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            response = await client.post(
                drivers_url,
                json=request_body,
                headers={"Content-Type": "text/plain;actually=json"},
            )
            response.raise_for_status()
            for line in response.text.splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except (json.JSONDecodeError, ValueError):
                    continue
                if obj.get("type") == "text":
                    content_parts.append(obj.get("text", ""))
                elif obj.get("type") in ("error",):
                    raise ValueError(f"Puter driver error: {obj}")

        content = "".join(content_parts)
        if not content:
            raise ValueError("Puter driver returned no text content")
        return content

    async def list_models(self) -> list[dict[str, Any]]:
        """Fetch available models from Puter's model catalog endpoint."""
        # Puter exposes the model catalog at /puterai/chat/models (not the
        # OpenAI-compatible /models path, which returns 404).
        catalog_url = self.base_url.split("/puterai/")[0] + "/puterai/chat/models"
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                headers = {}
                if self.auth_token:
                    headers["Authorization"] = f"Bearer {self.auth_token}"
                response = await client.get(catalog_url, headers=headers)
                response.raise_for_status()
                body = response.json()
                raw_models = []
                if isinstance(body, dict) and "models" in body:
                    raw_models = body["models"]
                elif isinstance(body, list):
                    raw_models = body
                # Normalize string IDs to {id, name} dicts for the frontend.
                result = []
                for m in raw_models:
                    if isinstance(m, str):
                        result.append({"id": m, "name": m})
                    elif isinstance(m, dict):
                        result.append(m)
                return result
        except Exception as exc:
            logger.warning("Failed to list Puter models: %s", exc)
            return []

    async def chat(self, prompt: str, model_name: Optional[str] = None) -> str:
        """Simple chat completion for advisor/narrative use."""
        payload: dict[str, Any] = {
            "model": (model_name or self.model_name),
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.3,
            "max_tokens": 512,
        }
        headers = {"Content-Type": "application/json"}
        if self.auth_token:
            headers["Authorization"] = f"Bearer {self.auth_token}"
        return await self._chat_completion(payload, headers)
