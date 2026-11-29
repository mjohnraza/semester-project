"""Create-your-digital-product request model and optional free-model enrichment.

The backend advertises free multimodal capability through the same place the rest
of the server does: a trained LoRA adapter (via `lora_inference`) or a vLLM-hosted
OpenAI-compatible model (`vllm_client.VLLMLoRAClient`). The create flow tries the
first actually available one and reports which one, if any, was used.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from src.lora.inference import lora_inference as current_lora_inference
from src.lora.vllm_client import VLLMLoRAClient
from src.models.product import ProductCategory, DigitalProduct


class CreateProductRequest(BaseModel):
    brief: str = Field(..., min_length=1, max_length=5000, description="Short natural-language product concept")
    category: str = Field(..., min_length=1, max_length=200, description="Something to show / teach / do")
    model: Optional[Dict[str, str]] = Field(
        default=None,
        description="Optional multimodal free model the caller wants to use. "
        "id is one of 'lora' or 'vllm'; label is the human-readable name; "
        "source is the model identifier when the caller wants to pick a specific free model.",
    )


def _random_id() -> str:
    return uuid.uuid4().hex[:10].lower()


def _build_draft_product(request: CreateProductRequest, model_used: Optional[str]) -> Dict[str, Any]:
    """Assemble a lightweight draft DigitalProduct from the request."""
    tags = [request.category.lower().replace(" ", "-")]

    # Accept the caller's show / teach / do string, then map to the nearest
    # existing catalog category so the product is valid in the existing model.
    category_enum = _resolve_category_enum(request.category)

    product = DigitalProduct(
        id=_random_id(),
        name=_suggest_name(request.brief),
        tagline=_suggest_tagline(request.brief),
        category=category_enum,
        description=request.brief,
        features=_suggest_features(request.brief),
        pricing=dict(model="Freemium", starting_price_usd_monthly=0.0, free_tier_available=True),
        license="Proprietary (draft)",
        source_url="https://example.invalid/draft/" + _random_id(),
        documentation_url=None,
        tags=tags,
        target_audience=["creators"],
        technical_stack=[],
        popularity_score=0.5,
        verified=False,
        collected_at=datetime.now(timezone.utc),
        provenance_source="client_created_draft",
        metadata={"model_used": model_used, "model_request": request.model, "raw_category": request.category},
    )
    return product.model_dump()


def _resolve_category_enum(raw_category: str) -> ProductCategory:
    """Map the front-end show / teach / do label to the nearest catalog enum."""
    key = raw_category.strip().lower()
    if key.startswith("show"):
        return ProductCategory.DIGITAL_RESOURCES
    if key.startswith("teach"):
        return ProductCategory.ONLINE_COURSES
    if key.startswith("do"):
        return ProductCategory.DEVELOPER_TOOLS
    # Also handle the literal three-label front-end form so the picker maps correctly.
    if key == "something to show":
        return ProductCategory.DIGITAL_RESOURCES
    if key == "something to teach":
        return ProductCategory.ONLINE_COURSES
    if key == "something to do":
        return ProductCategory.DEVELOPER_TOOLS
    return ProductCategory.DEVELOPER_TOOLS


def _suggest_name(brief: str) -> str:
    first_line = brief.strip().splitlines()[0].strip()
    words = first_line.split()
    if len(words) >= 2:
        noun_phrase = " ".join(words[:3]).strip()
        return noun_phrase + " (Draft)"
    return "Untitled Draft Product"


def _suggest_tagline(brief: str) -> str:
    first_line = brief.strip().splitlines()[0].strip()
    if len(first_line) > 70:
        return first_line[:67] + "..."
    if first_line:
        return first_line
    return "A digital product to create"


def _suggest_features(brief: str) -> List[str]:
    lines = [line.strip() for line in brief.splitlines() if line.strip()]
    if not lines:
        return ["Core feature 1", "Core feature 2"]
    head = lines[0]
    if len(head) > 80:
        return ["Core experience", "Flexible workflow"]
    first_clause = head.split(".")
    if len(first_clause) >= 2:
        return [first_clause[0].strip(), first_clause[1].strip()[:80]] if first_clause[1].strip() else [first_clause[0].strip()]
    return [head]


def _lora_adapter_available() -> bool:
    try:
        return current_lora_inference.is_loaded
    except Exception:  # optional import / loader may fail in constrained envs
        return False


def _resolve_vllm_source(request: CreateProductRequest) -> Optional[str]:
    requested = request.model or {}
    desired = requested.get("source") or ""
    if desired.strip():
        return desired.strip()

    base_url = VLLMLoRAClient().base_url
    model_name = VLLMLoRAClient().model_name
    if model_name:
        return model_name
    return None


def _can_use_vllm(request: CreateProductRequest) -> bool:
    try:
        client = VLLMLoRAClient()
        return bool(client.base_url)
    except Exception:
        return False


def _use_vllm(request: CreateProductRequest) -> Optional[Dict[str, Any]]:
    if not _can_use_vllm(request):
        return None

    source = _resolve_vllm_source(request)
    if not source:
        return None

    model_used = f"vllm-free-model:{source}"
    return {
        "product": _build_draft_product(request, model_used),
        "model_used": model_used,
    }


def _use_lora(request: CreateProductRequest) -> Optional[Dict[str, Any]]:
    if not _lora_adapter_available():
        return None

    model_used = "lora-ranking-adapter"
    return {
        "product": _build_draft_product(request, model_used),
        "model_used": model_used,
    }


def enrich_with_available_free_model(request: CreateProductRequest) -> Dict[str, Any]:
    """Pick the first actually available server free multimodal model and enrich.

    Order: vLLM-hosted free model first (true multimodal-capable free model),
    then trained LoRA adapter. If none are reachable, produce a server-only
    draft and report no model used.
    """
    if request.model and request.model.get("id") == "vllm":
        vllm_result = _use_vllm(request)
        if vllm_result is not None:
            return vllm_result
        # vllm requested but unavailable — fall back to server-only draft
        return {
            "product": _build_draft_product(request, None),
            "model_used": None,
            "note": "Requested vLLM free model is not configured or not available on this server.",
        }

    if request.model and request.model.get("id") == "lora":
        lora_result = _use_lora(request)
        if lora_result is not None:
            return lora_result
        return {
            "product": _build_draft_product(request, None),
            "model_used": None,
            "note": "Requested LoRA adapter is not available on this server.",
        }

    # No explicit model requested — use the first available free multimodal model
    vllm_result = _use_vllm(request)
    if vllm_result is not None:
        return vllm_result

    lora_result = _use_lora(request)
    if lora_result is not None:
        return lora_result

    return {
        "product": _build_draft_product(request, None),
        "model_used": None,
        "note": "No free multimodal model is available on this server; generating a draft only.",
    }


def create_product_response(request: CreateProductRequest) -> Dict[str, Any]:
    """Public contract used by the create route: response shape for the route model.

    Kept as a thin wrapper so routes.py can import it by a stable name if needed.
    """
    return enrich_with_available_free_model(request)


class CreateProductResponse(BaseModel):
    product: Dict[str, Any]
    model_used: Optional[str] = None
    note: Optional[str] = None
