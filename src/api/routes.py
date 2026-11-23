"""FastAPI API routes for the Agentic Digital Product Recommendation System."""
import logging
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, HTTPException, Query
from src.agents.orchestrator import orchestrator
from src.data.loader import catalog
from src.data.crawler import crawler
from src.lora.evaluation import evaluator
from src.lora.trainer import LoRATrainer
from src.models.query import UserQuery
from src.models.product import DigitalProduct, ProductCategory
from src.models.recommendation import RecommendationResponse
from src.models.evaluation import ModelComparisonReport
from src.telemetry.otel_audit import audit_logger
from src.telemetry.sentry_setup import capture_exception

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")


@router.post("/recommend", response_model=RecommendationResponse)
async def get_recommendations(query: UserQuery):
    """Run multi-agent recommendation workflow with hybrid RAG and grounded verification."""
    try:
        return await orchestrator.run_workflow(query)
    except Exception as e:
        capture_exception(e, {"query": query.model_dump()})
        raise HTTPException(status_code=500, detail=f"Recommendation workflow error: {str(e)}")


@router.get("/products", response_model=List[DigitalProduct])
async def list_products(
    category: Optional[ProductCategory] = None,
    max_price: Optional[float] = None,
):
    """List verified products in catalog with optional filtering."""
    products = catalog.get_all()
    if category:
        products = [p for p in products if p.category == category]
    if max_price is not None:
        products = [p for p in products if (p.pricing.starting_price_usd_monthly or 0.0) <= max_price or p.pricing.free_tier_available]
    return products


@router.get("/products/{product_id}", response_model=DigitalProduct)
async def get_product_details(product_id: str):
    """Retrieve verified product details by ID."""
    prod = catalog.get_by_id(product_id)
    if not prod:
        raise HTTPException(status_code=404, detail="Product not found in catalog")
    return prod


@router.post("/crawl")
async def crawl_and_index_product(url: str = Query(..., description="Target product webpage")):
    """Crawl live webpage via Firecrawl or Playwright MCP and ingest into catalog."""
    try:
        scraped = await crawler.scrape_url(url)
        product = await crawler.extract_product_schema(scraped)
        catalog.add_product(product)
        catalog.save()
        return {"status": "success", "message": f"Crawled and indexed {product.name}", "product": product}
    except Exception as e:
        capture_exception(e, {"url": url})
        raise HTTPException(status_code=500, detail=f"Crawl failed: {str(e)}")


@router.get("/evaluate", response_model=ModelComparisonReport)
async def run_benchmark_evaluation():
    """Run comparative benchmark: Baseline Zero-shot vs Baseline RAG vs LoRA+RAG."""
    try:
        return await evaluator.run_comparative_benchmark()
    except Exception as e:
        capture_exception(e)
        raise HTTPException(status_code=500, detail=f"Evaluation failed: {str(e)}")


@router.get("/audit")
async def get_audit_trail(limit: int = 50, trace_id: Optional[str] = None):
    """Retrieve OpenTelemetry audit log events."""
    if trace_id:
        events = audit_logger.get_events_for_trace(trace_id)
    else:
        events = audit_logger.get_recent_events(limit=limit)
    return {"count": len(events), "events": events}


@router.get("/lora/status")
async def get_lora_status():
    """Get LoRA adapter fine-tuning configuration and status."""
    from src.lora.config import default_lora_config
    from src.lora.inference import lora_inference
    return {
        "adapter_loaded": lora_inference.is_loaded,
        "base_model": "meta-llama/Meta-Llama-3-8B-Instruct",
        "hyperparameters": default_lora_config.model_dump(),
    }


@router.post("/lora/train")
async def trigger_lora_training():
    """Trigger LoRA/QLoRA adapter fine-tuning pipeline."""
    try:
        trainer = LoRATrainer()
        result = trainer.train()
        return {"status": "success", "training_results": result}
    except Exception as e:
        capture_exception(e)
        raise HTTPException(status_code=500, detail=f"LoRA training failed: {str(e)}")


@router.get("/health")
async def health_check():
    """Service health check with telemetry status."""
    return {
        "status": "healthy",
        "service": "Agentic Digital Product Recommender",
        "catalog_size": len(catalog.get_all()),
        "opentelemetry_enabled": True,
        "sentry_enabled": True,
    }
