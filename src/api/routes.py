"""FastAPI API routes for the Agentic Digital Product Recommendation System."""
import logging
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from src.agents.orchestrator import orchestrator
from src.auth.dependencies import require_scopes
from src.data.loader import catalog
from src.data.crawler import crawler
from src.data.saved_store import history_store, saved_store, vault_store
from src.lora.evaluation import evaluator
from src.lora.trainer import LoRATrainer
from src.models.auth import AuthenticatedUser, SavedProductCreate, VaultItemCreate
from src.models.query import UserQuery
from src.models.product import DigitalProduct, ProductCategory
from src.models.recommendation import RecommendationResponse
from src.models.evaluation import ModelComparisonReport
from src.telemetry.otel_audit import audit_logger
from src.telemetry.sentry_setup import capture_exception

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")


@router.post("/recommend", response_model=RecommendationResponse)
async def get_recommendations(
    query: UserQuery,
    user: Optional[AuthenticatedUser] = Depends(require_scopes("run:recommend", optional_when_anonymous=True)),
):
    """Run multi-agent recommendation workflow with hybrid RAG and grounded verification."""
    try:
        response = await orchestrator.run_workflow(query)
        if user:
            audit_logger.record_event(
                event_type="authorized_recommendation_request",
                agent_name="OAuth2Guard",
                payload={"user_id": user.user_id, "role": user.role.value, "query_id": response.query_id},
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
    except Exception as e:
        capture_exception(e, {"query": query.model_dump()})
        raise HTTPException(status_code=500, detail=f"Recommendation workflow error: {str(e)}")


@router.get("/products", response_model=List[DigitalProduct])
async def list_products(
    category: Optional[ProductCategory] = None,
    max_price: Optional[float] = None,
    _: Optional[AuthenticatedUser] = Depends(require_scopes("read:products", optional_when_anonymous=True)),
):
    """List verified products in catalog with optional filtering."""
    products = catalog.get_all()
    if category:
        products = [p for p in products if p.category == category]
    if max_price is not None:
        products = [
            p
            for p in products
            if p.pricing.free_tier_available
            or (
                p.pricing.starting_price_usd_monthly is not None
                and p.pricing.starting_price_usd_monthly <= max_price
            )
        ]
    return products


@router.get("/products/{product_id}", response_model=DigitalProduct)
async def get_product_details(
    product_id: str,
    _: Optional[AuthenticatedUser] = Depends(require_scopes("read:products", optional_when_anonymous=True)),
):
    """Retrieve verified product details by ID."""
    prod = catalog.get_by_id(product_id)
    if not prod:
        raise HTTPException(status_code=404, detail="Product not found in catalog")
    return prod


@router.get("/saved")
async def list_saved_products(user: AuthenticatedUser = Depends(require_scopes("read:products"))):
    """List personal saved digital product shortlist for the authenticated user."""
    records = saved_store.list_for_user(user.user_id)
    enriched = []
    for rec in records:
        prod = catalog.get_by_id(rec.product_id)
        if prod:
            enriched.append({
                "product": prod,
                "note": rec.note,
                "saved_at": rec.saved_at,
            })
    return {"count": len(enriched), "items": enriched}


@router.post("/saved")
async def save_product_to_shortlist(
    payload: SavedProductCreate,
    user: AuthenticatedUser = Depends(require_scopes("write:saved")),
):
    """Bookmark a verified catalog product into the authenticated user's shortlist."""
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
    removed = saved_store.remove_for_user(user.user_id, product_id)
    if not removed:
        raise HTTPException(status_code=404, detail="Saved product not found")
    return {"status": "removed", "product_id": product_id}


@router.get("/vault")
async def list_vault_items(user: AuthenticatedUser = Depends(require_scopes("read:products"))):
    """List all saved Vault items (including live web search results) for the authenticated user."""
    items = vault_store.list_for_user(user.user_id)
    return {"count": len(items), "items": items}


@router.post("/vault")
async def save_to_vault(
    payload: VaultItemCreate,
    user: AuthenticatedUser = Depends(require_scopes("write:saved")),
):
    """Save any recommended product (live web or catalog) into the user's Vault."""
    record = vault_store.save_item(user.user_id, payload.product, payload.note)
    return {"status": "saved", "record": record}


@router.delete("/vault/{product_id}")
async def remove_from_vault(
    product_id: str,
    user: AuthenticatedUser = Depends(require_scopes("write:saved")),
):
    """Remove an item from the user's Vault."""
    removed = vault_store.remove_item(user.user_id, product_id)
    if not removed:
        raise HTTPException(status_code=404, detail="Vault item not found")
    return {"status": "removed", "product_id": product_id}


@router.get("/history")
async def list_viewing_history(
    limit: int = 40,
    user: AuthenticatedUser = Depends(require_scopes("read:products")),
):
    """List the authenticated user's search and viewing history."""
    entries = history_store.list_for_user(user.user_id, limit=limit)
    return {"count": len(entries), "items": entries}


@router.delete("/history")
async def clear_viewing_history(user: AuthenticatedUser = Depends(require_scopes("write:saved"))):
    """Clear viewing history for the authenticated user."""
    removed = history_store.clear_for_user(user.user_id)
    return {"status": "cleared", "removed_count": removed}


@router.post("/crawl")
async def crawl_and_index_product(
    url: str = Query(..., description="Target product webpage"),
    user: AuthenticatedUser = Depends(require_scopes("write:crawl")),
):
    """Crawl live webpage via Firecrawl or Playwright MCP and ingest into catalog (Admin scope required)."""
    try:
        scraped = await crawler.scrape_url(url)
        product = await crawler.extract_product_schema(scraped)
        catalog.add_product(product)
        catalog.save()
        audit_logger.record_event(
            event_type="authorized_crawl_completed",
            agent_name="WebResearcher",
            payload={"url": url, "product_id": product.id, "user_id": user.user_id},
        )
        return {"status": "success", "message": f"Crawled and indexed {product.name}", "product": product}
    except Exception as e:
        capture_exception(e, {"url": url})
        raise HTTPException(status_code=500, detail=f"Crawl failed: {str(e)}")


@router.get("/evaluate", response_model=ModelComparisonReport)
async def run_benchmark_evaluation(
    _: Optional[AuthenticatedUser] = Depends(require_scopes("read:evaluate", optional_when_anonymous=True)),
):
    """Run comparative benchmark: Baseline Zero-shot vs Baseline RAG vs LoRA+RAG."""
    try:
        return await evaluator.run_comparative_benchmark()
    except Exception as e:
        capture_exception(e)
        raise HTTPException(status_code=500, detail=f"Evaluation failed: {str(e)}")


@router.get("/audit")
async def get_audit_trail(
    limit: int = 50,
    trace_id: Optional[str] = None,
    user: AuthenticatedUser = Depends(require_scopes("read:audit")),
):
    """Retrieve OpenTelemetry audit log events (self-scoped unless admin:users)."""
    if trace_id:
        events = audit_logger.get_events_for_trace(trace_id)
    else:
        events = audit_logger.get_recent_events(limit=limit)
    if "admin:users" not in user.scopes:
        events = [e for e in events if e.payload.get("user_id") == user.user_id]
    return {"count": len(events), "events": events}


@router.get("/lora/status")
async def get_lora_status(
    _: Optional[AuthenticatedUser] = Depends(require_scopes("read:products", optional_when_anonymous=True)),
):
    """Get LoRA adapter fine-tuning configuration and status."""
    from src.lora.config import default_lora_config
    from src.lora.inference import lora_inference
    return {
        "adapter_loaded": lora_inference.is_loaded,
        "base_model": "meta-llama/Meta-Llama-3-8B-Instruct",
        "hyperparameters": default_lora_config.model_dump(),
    }


@router.post("/lora/train")
async def trigger_lora_training(user: AuthenticatedUser = Depends(require_scopes("admin:lora"))):
    """Trigger LoRA/QLoRA adapter fine-tuning pipeline (Admin scope required)."""
    try:
        trainer = LoRATrainer()
        result = trainer.train()
        audit_logger.record_event(
            event_type="authorized_lora_training",
            agent_name="LoRATrainer",
            payload={"user_id": user.user_id, "status": result.get("status")},
        )
        return {"status": "success", "training_results": result}
    except Exception as e:
        capture_exception(e)
        raise HTTPException(status_code=500, detail=f"LoRA training failed: {str(e)}")


@router.get("/health")
async def health_check():
    """Service health check with telemetry and OAuth 2.0 status."""
    return {
        "status": "healthy",
        "service": "Agentic Digital Product Recommender",
        "catalog_size": len(catalog.get_all()),
        "opentelemetry_enabled": True,
        "sentry_enabled": True,
        "oauth2_enabled": True,
    }
