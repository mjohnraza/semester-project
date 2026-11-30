"""FastAPI API routes for the Agentic Digital Product Recommendation System."""

import logging
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from starlette.concurrency import run_in_threadpool

from src.agents.orchestrator import orchestrator
from src.auth.dependencies import require_scopes
from src.auth.rate_limit import SlidingWindowRateLimiter, client_key
from src.config import settings
from src.data.crawler import CrawlBlockedError, CrawlError, crawler
from src.data.loader import catalog
from src.data.saved_store import history_store, saved_store, vault_store
from src.appstore.store import data_store
from src.lora.evaluation import evaluator
from src.lora.trainer import LoRATrainer, LoRATrainingUnavailable, training_readiness
from src.mcp.server import TOOL_SCOPES, MCPProtocolError, mcp_server
from src.models.auth import AuthenticatedUser, SavedProductCreate, VaultItemCreate
from src.models.product import DigitalProduct, ProductCategory
from src.api.create_request import (
    CreateProductRequest,
    CreateProductResponse,
    enrich_with_available_free_model,
)
from src.models.preference import (
    CollectPairRequest,
    CompareRequest,
    CompareResponse,
    ConfirmRequest,
    FeedbackRequest,
    FeedbackResponse,
    ListPairsResponse,
    PreferenceRead,
    PreferenceStatusResponse,
)
from src.models.query import UserQuery
from src.models.recommendation import RecommendationResponse
from src.models.evaluation import ModelComparisonReport
from src.recommendation.export import compare_markdown, render_markdown
from src.security.url_guard import BlockedURLError
from src.telemetry.otel_audit import audit_logger
from src.telemetry.sentry_setup import capture_exception

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")


def _now_iso() -> str:
    """Current UTC time in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


_LORA_TRAINING_LOCK = threading.Lock()

# Expensive endpoints get their own per-client budget; authentication endpoints
# already have one in auth_routes.
_RECOMMEND_LIMITER = SlidingWindowRateLimiter(settings.recommend_rate_limit_per_minute, 60.0)
_CRAWL_LIMITER = SlidingWindowRateLimiter(settings.crawl_rate_limit_per_minute, 60.0)


def _internal_error(context: str, exc: Exception) -> HTTPException:
    """Log the real exception, return a generic message plus a correlation id."""
    error_id = uuid.uuid4().hex[:12]
    logger.exception("%s failed [error_id=%s]", context, error_id)
    capture_exception(exc, {"error_id": error_id, "context": context})
    return HTTPException(
        status_code=500,
        detail={
            "error": "internal_error",
            "message": f"{context} failed. Quote this error id when reporting the issue.",
            "error_id": error_id,
        },
    )


def _throttle(limiter: SlidingWindowRateLimiter, request: Request, user: Optional[AuthenticatedUser]) -> None:
    key = f"user:{user.user_id}" if user else f"ip:{client_key(request)}"
    limiter.check(key)


def _sanitize_client_product(product: DigitalProduct) -> DigitalProduct:
    """Validate a client-supplied product snapshot (SEC-04)."""
    if not product.source_url.lower().startswith(("http://", "https://")):
        raise HTTPException(
            status_code=422,
            detail="Vault product source_url must be an http(s) URL.",
        )
    safe = product.model_copy(deep=True)
    safe.verified = False
    safe.metadata = dict(safe.metadata or {})
    safe.metadata["client_supplied"] = True
    safe.provenance_source = "client_supplied"
    return safe


@router.post("/recommend", response_model=RecommendationResponse)
async def get_recommendations(
    query: UserQuery,
    request: Request,
    user: Optional[AuthenticatedUser] = Depends(
        require_scopes("run:recommend", optional_when_anonymous=True)
    ),
):
    """Run the multi-agent recommendation workflow."""
    _throttle(_RECOMMEND_LIMITER, request, user)
    try:
        # Only authenticated callers may make the server fetch arbitrary URLs.
        response = await orchestrator.run_workflow(query, allow_url_fetch=user is not None)
        if user:
            audit_logger.record_event(
                event_type="authorized_recommendation_request",
                agent_name="OAuth2Guard",
                payload={
                    "user_id": user.user_id,
                    "role": user.role.value,
                    "query_id": response.query_id,
                },
                trace_id=response.audit_trace_id,
            )
            history_store.record_search(
                user_id=user.user_id,
                query=query.raw_query,
                top_items=[
                    {
                        "id": item.product.id,
                        "name": item.product.name,
                        "url": item.product.source_url,
                        "category": item.product.category.value,
                        "score": item.score,
                        "source": item.product.provenance_source,
                    }
                    for item in response.items
                ],
            )
        return response
    except Exception as exc:  # noqa: BLE001 - translate to a safe HTTP error
        raise _internal_error("Recommendation workflow", exc) from exc


@router.get("/products", response_model=List[DigitalProduct])
async def list_products(
    category: Optional[ProductCategory] = None,
    max_price: Optional[float] = None,
    _: Optional[AuthenticatedUser] = Depends(
        require_scopes("read:products", optional_when_anonymous=True)
    ),
):
    """List verified products in the catalog with optional filtering."""
    products = catalog.get_all()
    if category:
        products = [product for product in products if product.category == category]
    if max_price is not None:
        products = [
            product
            for product in products
            if product.pricing.free_tier_available
            or (
                product.pricing.starting_price_usd_monthly is not None
                and product.pricing.starting_price_usd_monthly <= max_price
            )
        ]
    return products


@router.get("/products/{product_id}", response_model=DigitalProduct)
async def get_product_details(
    product_id: str,
    _: Optional[AuthenticatedUser] = Depends(
        require_scopes("read:products", optional_when_anonymous=True)
    ),
):
    """Retrieve product details by ID."""
    product = catalog.get_by_id(product_id)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found in catalog")
    return product


@router.get("/saved")
async def list_saved_products(user: AuthenticatedUser = Depends(require_scopes("read:products"))):
    """List the authenticated user's saved shortlist."""
    records = saved_store.list_for_user(user.user_id)
    enriched = []
    for record in records:
        product = catalog.get_by_id(record.product_id)
        if product:
            enriched.append(
                {"product": product, "note": record.note, "saved_at": record.saved_at}
            )
    return {"count": len(enriched), "items": enriched}


@router.post("/saved")
async def save_product_to_shortlist(
    payload: SavedProductCreate,
    user: AuthenticatedUser = Depends(require_scopes("write:saved")),
):
    """Bookmark a catalog product into the authenticated user's shortlist."""
    if not catalog.get_by_id(payload.product_id):
        raise HTTPException(status_code=404, detail="Product not found in catalog")
    record = saved_store.save_for_user(user.user_id, payload.product_id, payload.note)
    return {"status": "saved", "record": record}


@router.delete("/saved/{product_id}")
async def remove_saved_product(
    product_id: str,
    user: AuthenticatedUser = Depends(require_scopes("write:saved")),
):
    """Remove a product from the authenticated user's shortlist."""
    if not saved_store.remove_for_user(user.user_id, product_id):
        raise HTTPException(status_code=404, detail="Saved product not found")
    return {"status": "removed", "product_id": product_id}


@router.get("/vault")
async def list_vault_items(user: AuthenticatedUser = Depends(require_scopes("read:products"))):
    """List Vault items for the authenticated user."""
    items = vault_store.list_for_user(user.user_id)
    return {"count": len(items), "items": items}


@router.post("/vault")
async def save_to_vault(
    payload: VaultItemCreate,
    user: AuthenticatedUser = Depends(require_scopes("write:saved")),
):
    """Save a product snapshot into the user's Vault.

    A catalog product is re-read server-side so the stored snapshot cannot be
    fabricated; a non-catalog snapshot is marked unverified and client-supplied.
    """
    catalog_product = catalog.get_by_id(payload.product.id)
    product = catalog_product.model_copy(deep=True) if catalog_product else _sanitize_client_product(payload.product)
    record = vault_store.save_item(user.user_id, product, payload.note)
    return {"status": "saved", "record": record}


@router.post("/products/create", response_model=CreateProductResponse)
async def create_product(
    request: CreateProductRequest,
    user: Optional[AuthenticatedUser] = Depends(
        require_scopes("read:products", optional_when_anonymous=True)
    ),
):
    """Create a draft digital product from a short brief.

    The caller chooses a category (something to show / teach / do). If the caller
    passes an optional multimodal free model, the backend tries to use the first
    server-advertised free multimodal adapter that is actually available: a trained
    LoRA adapter (via the local inference engine) or a vLLM-hosted free model.
    If no free multimodal model is reachable, the request falls back to a server-only
    draft and the response reports which model, if any, was used.
    """
    try:
        enriched = enrich_with_available_free_model(request)
        return CreateProductResponse(**enriched)
    except Exception as exc:  # noqa: BLE001 - translate to a safe HTTP error
        raise _internal_error("Create product", exc) from exc


@router.delete("/vault/{product_id}")
async def remove_from_vault(
    product_id: str,
    user: AuthenticatedUser = Depends(require_scopes("write:saved")),
):
    """Remove an item from the authenticated user's Vault."""
    if not vault_store.remove_item(user.user_id, product_id):
        raise HTTPException(status_code=404, detail="Vault item not found")
    return {"status": "removed", "product_id": product_id}


@router.get("/history")
async def list_viewing_history(
    limit: int = 40,
    user: AuthenticatedUser = Depends(require_scopes("read:products")),
):
    """List the authenticated user's search history."""
    entries = history_store.list_for_user(user.user_id, limit=limit)
    return {"count": len(entries), "items": entries}


@router.delete("/history")
async def clear_viewing_history(user: AuthenticatedUser = Depends(require_scopes("write:saved"))):
    """Clear viewing history for the authenticated user."""
    removed = history_store.clear_for_user(user.user_id)
    return {"status": "cleared", "removed_count": removed}


@router.post("/crawl")
async def crawl_and_index_product(
    request: Request,
    url: str = Query(..., description="Target product webpage"),
    user: AuthenticatedUser = Depends(require_scopes("write:crawl")),
):
    """Crawl a public page, extract a product, and index it (Admin scope required)."""
    _throttle(_CRAWL_LIMITER, request, user)
    try:
        scraped = await crawler.scrape_url(url)
        product = await crawler.extract_product_schema(scraped)
        catalog.add_product(product)
        catalog.save()
        # Re-index in-process so the new product is immediately searchable.
        orchestrator.refresh_retriever()
        audit_logger.record_event(
            event_type="authorized_crawl_completed",
            agent_name="WebResearcher",
            payload={"url": url, "product_id": product.id, "user_id": user.user_id},
        )
        return {
            "status": "success",
            "message": f"Crawled and indexed {product.name}",
            "product": product,
        }
    except (BlockedURLError, CrawlBlockedError) as exc:
        raise HTTPException(status_code=422, detail=f"Crawl URL is not allowed: {exc}") from exc
    except CrawlError as exc:
        raise HTTPException(status_code=502, detail=f"Crawl failed: {exc}") from exc
    except Exception as exc:  # noqa: BLE001 - translate to a safe HTTP error
        raise _internal_error("Crawl", exc) from exc


@router.get("/evaluate", response_model=ModelComparisonReport)
async def run_benchmark_evaluation(
    _: Optional[AuthenticatedUser] = Depends(
        require_scopes("read:evaluate", optional_when_anonymous=True)
    ),
):
    """Run the measured benchmark: no-retrieval baseline vs Hybrid RAG vs LoRA+RAG."""
    try:
        return await evaluator.run_comparative_benchmark()
    except Exception as exc:  # noqa: BLE001 - translate to a safe HTTP error
        raise _internal_error("Evaluation", exc) from exc


@router.get("/audit")
async def get_audit_trail(
    limit: int = 50,
    trace_id: Optional[str] = None,
    user: AuthenticatedUser = Depends(require_scopes("read:audit")),
):
    """Retrieve audit events (self-scoped unless admin:users)."""
    if trace_id:
        events = audit_logger.get_events_for_trace(trace_id)
    else:
        events = audit_logger.get_recent_events(limit=limit)
    if "admin:users" not in user.scopes:
        events = [event for event in events if event.payload.get("user_id") == user.user_id]
    return {"count": len(events), "events": events}


@router.post("/mcp")
async def mcp_jsonrpc(
    payload: Dict[str, Any],
    request: Request,
    user: AuthenticatedUser = Depends(require_scopes("read:products")),
):
    """MCP JSON-RPC 2.0 endpoint over HTTP."""
    method = payload.get("method")
    if method == "tools/call":
        tool_name = (payload.get("params") or {}).get("name")
        if str(tool_name).startswith("appstore_"):
            # App Store data is user-scoped: never trust a client-supplied owner.
            params = payload.setdefault("params", {})
            arguments = params.setdefault("arguments", {})
            if isinstance(arguments, dict):
                arguments["user_id"] = user.user_id
        required = TOOL_SCOPES.get(str(tool_name))
        if required and required not in user.scopes:
            raise HTTPException(
                status_code=403,
                detail={
                    "error": "insufficient_scope",
                    "message": f"MCP tool '{tool_name}' requires scope '{required}'.",
                },
            )
    try:
        response = await mcp_server.handle_message(payload)
    except MCPProtocolError as exc:
        response = mcp_server._error(payload.get("id"), exc.code, exc.message, exc.data)
    return response if response is not None else {"jsonrpc": "2.0", "id": None, "result": {}}


@router.get("/lora/status")
async def get_lora_status(
    _: Optional[AuthenticatedUser] = Depends(
        require_scopes("read:products", optional_when_anonymous=True)
    ),
):
    """Report real adapter artifacts and whether genuine training can run."""
    from src.lora.inference import lora_inference
    from src.lora.trainer import effective_lora_config

    readiness = training_readiness()
    adapter_dir = lora_inference.adapter_path
    adapter_files = (
        sorted(path.name for path in adapter_dir.iterdir() if path.is_file())
        if adapter_dir.exists()
        else []
    )
    return {
        "adapter_loaded": lora_inference.is_loaded,
        "base_model_available": lora_inference.base_model_available,
        "adapter_path": str(adapter_dir),
        "adapter_files": adapter_files,
        "base_model": readiness["model"],
        "hyperparameters": effective_lora_config().model_dump(),
        "training_ready": readiness["ready"],
        "training_blockers": readiness["blockers"],
        "training_notes": readiness["notes"],
        "quantization": readiness["quantization"],
    }


@router.post("/lora/train")
async def trigger_lora_training(user: AuthenticatedUser = Depends(require_scopes("admin:lora"))):
    """Run genuine PEFT/QLoRA training (Admin scope required)."""
    if not _LORA_TRAINING_LOCK.acquire(blocking=False):
        raise HTTPException(
            status_code=409,
            detail={
                "error": "lora_training_in_progress",
                "message": "A LoRA training run is already in progress.",
            },
        )
    try:
        trainer = LoRATrainer()
        result = await run_in_threadpool(trainer.train, settings.lora_dataset_file)
        audit_logger.record_event(
            event_type="authorized_lora_training",
            agent_name="LoRATrainer",
            payload={
                "user_id": user.user_id,
                "status": result.get("status"),
                "adapter_type": result.get("adapter_type"),
                "train_loss": result.get("train_loss"),
                "eval_loss": result.get("eval_loss"),
            },
        )
        return {"status": "success", "training_results": result}
    except LoRATrainingUnavailable as exc:
        audit_logger.record_event(
            event_type="lora_training_unavailable",
            agent_name="LoRATrainer",
            payload={"user_id": user.user_id, "reason": exc.reason},
            status="WARNING",
        )
        raise HTTPException(
            status_code=501,
            detail={
                "error": "lora_training_unavailable",
                "message": exc.reason,
                "remediation": exc.remediation,
            },
        ) from exc
    except Exception as exc:  # noqa: BLE001 - translate to a safe HTTP error
        raise _internal_error("LoRA training", exc) from exc
    finally:
        _LORA_TRAINING_LOCK.release()


@router.get("/runs/{trace_id}/export", response_class=PlainTextResponse)
async def export_run(
    trace_id: str,
    _: AuthenticatedUser = Depends(require_scopes("read:products")),
):
    """Download a persisted recommendation run as a Markdown decision memo."""
    run = orchestrator.store.get_run(trace_id)
    if run is None or not run.get("response"):
        raise HTTPException(status_code=404, detail="Unknown or incomplete run.")
    return PlainTextResponse(
        render_markdown(run), media_type="text/markdown; charset=utf-8"
    )


@router.get("/runs/compare", response_class=PlainTextResponse)
async def compare_runs(
    a: str = Query(..., description="First trace id"),
    b: str = Query(..., description="Second trace id"),
    _: AuthenticatedUser = Depends(require_scopes("read:products")),
):
    """Compare two persisted runs and return the shared/unique products."""
    left = orchestrator.store.get_run(a)
    right = orchestrator.store.get_run(b)
    if not left or not right or not left.get("response") or not right.get("response"):
        raise HTTPException(status_code=404, detail="Both runs must exist and be complete.")
    return PlainTextResponse(
        compare_markdown(left, right), media_type="text/markdown; charset=utf-8"
    )


@router.get("/preferences/{slug}", response_model=ListPairsResponse)
async def list_preference_feedback(
    slug: str,
    request: Request,
    user: Optional[AuthenticatedUser] = Depends(
        require_scopes("user:preferences", optional_when_anonymous=True)
    ),
):
    """List preference pairs collected for a single slug."""
    _throttle(_RECOMMEND_LIMITER, request, user)
    if not user:
        return ListPairsResponse(count=0, pairs=[])
    pairs = data_store.list_pairs(slug=slug, user_id=user.user_id)
    return ListPairsResponse(count=len(pairs), pairs=pairs)


@router.put("/preferences/{slug}/compare", response_model=CompareResponse)
async def compare_two_products(
    slug: str,
    payload: CompareRequest,
    request: Request,
    user: Optional[AuthenticatedUser] = Depends(
        require_scopes("user:preferences", optional_when_anonymous=True)
    ),
):
    """Compare two candidate products and return which one the user prefers.

    The pair is recorded in the preference store so it can later be applied to
    the ranking model. No model update happens on this endpoint; the client
    then requests the adjusted ranking.
    """
    _throttle(_RECOMMEND_LIMITER, request, user)
    if not catalog.get_by_id(payload.product_a_id):
        raise HTTPException(status_code=404, detail="product_a not found")
    if not catalog.get_by_id(payload.product_b_id):
        raise HTTPException(status_code=404, detail="product_b not found")
    if payload.chosen not in {"a", "b"}:
        raise HTTPException(status_code=422, detail="chosen must be 'a' or 'b'")

    stored = data_store.collect_pair(
        slug=slug,
        user_id=user.user_id,
        query_text=payload.query,
        product_a_id=payload.product_a_id,
        product_b_id=payload.product_b_id,
        chosen=payload.chosen,
        reason=payload.reason,
        data={"scores": payload.scores, "context": payload.context},
    )
    return CompareResponse(id=stored["id"], slug=slug, status="collected")


@router.post("/preferences/{slug}/confirm", response_model=CompareResponse)
async def confirm_preference_pair(
    slug: str,
    payload: ConfirmRequest,
    request: Request,
    user: Optional[AuthenticatedUser] = Depends(
        require_scopes("user:preferences", optional_when_anonymous=True)
    ),
):
    """Transition a submitted pair to 'confirmed' and apply it to the ranking."""
    _throttle(_RECOMMEND_LIMITER, request, user)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    slug = slug or (payload.slug or "")
    if not slug:
        raise HTTPException(status_code=422, detail="slug is required")
    if not catalog.get_by_id(payload.chosen_product_id):
        raise HTTPException(status_code=404, detail="chosen_product_id not found")

    ok = data_store.confirm_pair(
        slug=slug,
        user_id=user.user_id,
        pair_id=payload.pair_id,
        chosen_product_id=payload.chosen_product_id,
        reason=payload.reason,
        products=payload.products,
        applied=True,
    )
    return CompareResponse(slug=slug, status="confirmed" if ok else "rejected")


@router.get("/preferences/{slug}/feedback", response_model=ListPairsResponse)
async def list_feedback(
    slug: str,
    request: Request,
    user: Optional[AuthenticatedUser] = Depends(
        require_scopes("user:preferences", optional_when_anonymous=True)
    ),
):
    """Return the feedback collected for a single preference slug."""
    _throttle(_RECOMMEND_LIMITER, request, user)
    if not user:
        return ListPairsResponse(count=0, pairs=[])
    pairs = data_store.list_pairs(slug=slug, user_id=user.user_id, status="confirmed")
    return ListPairsResponse(count=len(pairs), pairs=pairs)


@router.post("/preferences/{slug}/feedback", response_model=PreferenceStatusResponse)
async def record_preference_feedback(
    slug: str,
    payload: FeedbackRequest,
    request: Request,
    user: Optional[AuthenticatedUser] = Depends(
        require_scopes("user:preferences", optional_when_anonymous=True)
    ),
):
    """Record a user's feedback for a specific preference pair."""
    _throttle(_RECOMMEND_LIMITER, request, user)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    stored = data_store.store_feedback(
        slug=slug,
        user_id=user.user_id,
        pair_id=payload.pair_id,
        score=payload.score,
        comment=payload.comment,
    )
    return PreferenceStatusResponse(id=stored["id"], slug=slug, status=stored["status"])


@router.get("/health")
async def health_check():
    """Service health, capability, and telemetry status."""
    from src.lora.inference import lora_inference

    # Report the actual retrieval backend without building a throwaway index.
    backend = "tfidf"
    try:
        from src.retrieval.vector_store import SentenceTransformer

        if SentenceTransformer is not None and settings.embedding_backend != "tfidf":
            backend = "sentence-transformers"
    except Exception:  # noqa: BLE001 - optional dependency
        backend = "tfidf"

    return {
        "status": "healthy",
        "service": "Agentic Digital Product Recommender",
        "catalog_size": len(catalog.get_all()),
        "embeddings_backend": backend,
        "web_search_enabled": settings.web_search_enabled,
        "auth_enforced": settings.auth_enforce_all,
        "lora_adapter_loaded": lora_inference.is_loaded,
        "opentelemetry_enabled": bool(settings.otel_exporter_otlp_endpoint),
        "sentry_enabled": bool(settings.sentry_dsn),
        "oauth2_enabled": True,
    }
