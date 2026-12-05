"""FastAPI API routes for the Agentic Digital Product Recommendation System."""

import logging
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from src.agents.orchestrator import orchestrator
from src.api.identity import LOCAL_USER_ID
from src.api.rate_limit import SlidingWindowRateLimiter, client_key
from src.config import settings
from src.data.crawler import CrawlBlockedError, CrawlError, crawler
from src.data.loader import catalog
from src.data.saved_store import history_store, saved_store, vault_store
from src.appstore.store import data_store
from src.lora.evaluation import evaluator
from src.lora.trainer import LoRATrainer, LoRATrainingUnavailable, training_readiness
from src.mcp.server import MCPProtocolError, mcp_server
from src.models.user_data import SavedProductCreate, VaultItemCreate
from src.models.product import DigitalProduct, ProductCategory
from src.api.create_request import (
    CreateProductRequest,
    CreateProductResponse,
    enrich_with_available_free_model,
)
from src.models.preference import (
    CompareRequest,
    CompareResponse,
    ConfirmRequest,
    FeedbackRequest,
    ListPairsResponse,
    PreferenceStatusResponse,
)
from src.models.query import UserQuery
from src.models.recommendation import RecommendationResponse
from src.models.evaluation import (
    DeepEvalCaseRequest,
    DeepEvalReport,
    ModelComparisonReport,
)
from src.evaluation.deepeval_suite import evaluate_single_case, run_deepeval_suite
from src.integrations.hooks import after_draft_generated, record_event
from src.integrations.registry import run_harness_task
from src.recommendation.export import compare_markdown, render_markdown
from src.api.draft_copy import DRAFT_NAME, draft_description, draft_tagline
from src.security.url_guard import BlockedURLError
from src.telemetry.otel_audit import audit_logger
from src.telemetry.sentry_setup import capture_exception

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")


def _now_iso() -> str:
    """Current UTC time in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


_LORA_TRAINING_LOCK = threading.Lock()

# Expensive endpoints get their own per-client budget.
_RECOMMEND_LIMITER = SlidingWindowRateLimiter(settings.recommend_rate_limit_per_minute, 60.0)
_CRAWL_LIMITER = SlidingWindowRateLimiter(settings.crawl_rate_limit_per_minute, 60.0)


# ---------------------------------------------------------------------------
# AI draft generation (deterministic local draft + Pollinations image URL).
# ---------------------------------------------------------------------------

class DraftRequest(BaseModel):
    brief: str


def _build_rule_based_draft(brief: str) -> Dict[str, Any]:
    """Produce a deterministic concept draft from the brief using local heuristics."""
    text = brief.strip()
    first_line = text.splitlines()[0].strip() if text else ""
    concept = first_line or text
    # The brief is an instruction; the draft's copy is written around the
    # concept it names instead of repeating "Build an app for …".
    name = DRAFT_NAME
    tagline = draft_tagline(concept)
    description = draft_description(concept)
    features = [
        "Core experience built around your brief",
        "Simple, focused user interface",
        "Freemium pricing with a free tier",
        "Works on desktop and mobile",
    ]
    return {
        "name": name,
        "tagline": tagline,
        "description": description,
        "features": features,
        "image_prompt": f"A clean product screenshot of {name}, modern UI, soft lighting",
        "image_url": None,
        "source": "local",
    }


@router.post("/draft/generate")
async def generate_draft(req: DraftRequest):
    """
    Expand a product brief into a full product concept.

    Uses a deterministic rule-based draft generated locally,
    so the AI Draft Studio works offline without any API key or network access.
    Returns: { name, tagline, description, features, image_prompt, image_url, source }
    """
    brief = req.brief.strip()
    if not brief:
        raise HTTPException(status_code=422, detail="brief is required")

    if settings.harnessrouter_use_for_drafts and settings.harnessrouter_api_key and settings.harnessrouter_harness_id:
        try:
            task = await run_harness_task(
                "Expand this product brief into a concept. Return a name, a one-line tagline, "
                "a 2-3 sentence description, and four short features.\n\nBrief:\n" + brief
            )
            if task.get("ok") and task.get("output"):
                harness_data = _build_rule_based_draft(brief)
                harness_data["description"] = str(task["output"]).strip()[:1500]
                harness_data["source"] = f"harnessrouter:{(settings.harnessrouter_harness_id or '').strip()}"
                record_event(
                    "harnessrouter", True, "Draft concept generated by the harness."
                )
                after_draft_generated(brief, harness_data["source"])
                return _finalize_draft(harness_data, brief)
        except Exception as exc:  # noqa: BLE001 - fall back to the local draft
            record_event(
                "harnessrouter", False, f"Draft request failed: {exc.__class__.__name__}"
            )
            logger.warning("HarnessRouter draft failed; using the local draft", exc_info=True)

    data = _build_rule_based_draft(brief)
    after_draft_generated(brief, str(data.get("source", "local")))
    return _finalize_draft(data, brief)


def _finalize_draft(data: Dict[str, Any], brief: str) -> Dict[str, Any]:
    """Attach the image URL and normalize the response shape."""
    from urllib.parse import quote

    image_prompt = data.get("image_prompt", brief[:80])
    image_url = data.get("image_url")
    if not image_url:
        image_url = (
            f"https://image.pollinations.ai/prompt/{quote(image_prompt)}"
            + "?width=800&height=400&nologo=true"
        )
    return {
        "name": data.get("name", "Draft Product"),
        "tagline": data.get("tagline", ""),
        "description": data.get("description", brief),
        "features": data.get("features", []),
        "image_prompt": image_prompt,
        "image_url": image_url,
        "source": data.get("source", "local"),
    }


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


def _throttle(limiter: SlidingWindowRateLimiter, request: Request) -> None:
    key = client_key(request)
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
):
    """Run the multi-agent recommendation workflow."""
    _throttle(_RECOMMEND_LIMITER, request)
    try:
        response = await orchestrator.run_workflow(query, allow_url_fetch=True)
        audit_logger.record_event(
            event_type="recommendation_request",
            agent_name="Workflow",
            payload={
                "user_id": LOCAL_USER_ID,
                "query_id": response.query_id,
            },
            trace_id=response.audit_trace_id,
        )
        history_store.record_search(
            user_id=LOCAL_USER_ID,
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


@router.post("/recommend/stream")
async def stream_recommendations(
    query: UserQuery,
    request: Request,
):
    """Run the workflow while streaming stage progress as Server-Sent Events."""
    _throttle(_RECOMMEND_LIMITER, request)

    async def event_generator():
        import asyncio as _asyncio
        import json as _json
        queue: _asyncio.Queue = _asyncio.Queue()

        async def on_stage(payload):
            await queue.put({"type": "stage", **payload})

        async def runner():
            try:
                response = await orchestrator.run_workflow(
                    query, allow_url_fetch=True, on_stage=on_stage
                )
                await queue.put({"type": "result", "data": response.model_dump(mode="json")})
            except Exception as exc:  # noqa: BLE001
                await queue.put({"type": "error", "message": str(exc)})
            finally:
                await queue.put(None)

        task = _asyncio.create_task(runner())
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield f"data: {_json.dumps(item)}\n\n"
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@router.get("/puter/models")
async def list_puter_models():
    """List available AI models from Puter.js for the model selector."""
    from src.lora.puter_client import PuterClient

    client = PuterClient()
    models = await client.list_models()
    return {"count": len(models), "models": models, "default_model": settings.puter_model}


@router.get("/products", response_model=List[DigitalProduct])
async def list_products(
    category: Optional[ProductCategory] = None,
    max_price: Optional[float] = None,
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
):
    """Retrieve product details by ID."""
    product = catalog.get_by_id(product_id)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found in catalog")
    return product


@router.get("/saved")
async def list_saved_products():
    """List the saved shortlist."""
    records = saved_store.list_for_user(LOCAL_USER_ID)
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
):
    """Bookmark a catalog product into the shortlist."""
    if not catalog.get_by_id(payload.product_id):
        raise HTTPException(status_code=404, detail="Product not found in catalog")
    record = saved_store.save_for_user(LOCAL_USER_ID, payload.product_id, payload.note)
    return {"status": "saved", "record": record}


@router.delete("/saved/{product_id}")
async def remove_saved_product(
    product_id: str,
):
    """Remove a product from the shortlist."""
    if not saved_store.remove_for_user(LOCAL_USER_ID, product_id):
        raise HTTPException(status_code=404, detail="Saved product not found")
    return {"status": "removed", "product_id": product_id}


@router.get("/vault")
async def list_vault_items():
    """List Vault items."""
    items = vault_store.list_for_user(LOCAL_USER_ID)
    return {"count": len(items), "items": items}


@router.post("/vault")
async def save_to_vault(
    payload: VaultItemCreate,
):
    """Save a product snapshot into the user's Vault.

    A catalog product is re-read server-side so the stored snapshot cannot be
    fabricated; a non-catalog snapshot is marked unverified and client-supplied.
    """
    catalog_product = catalog.get_by_id(payload.product.id)
    product = catalog_product.model_copy(deep=True) if catalog_product else _sanitize_client_product(payload.product)
    record = vault_store.save_item(LOCAL_USER_ID, product, payload.note)
    return {"status": "saved", "record": record}


@router.post("/products/create", response_model=CreateProductResponse)
async def create_product(
    request: CreateProductRequest,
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
):
    """Remove an item from the Vault."""
    if not vault_store.remove_item(LOCAL_USER_ID, product_id):
        raise HTTPException(status_code=404, detail="Vault item not found")
    return {"status": "removed", "product_id": product_id}


@router.get("/history")
async def list_viewing_history(
    limit: int = 40,
):
    """List the search history."""
    entries = history_store.list_for_user(LOCAL_USER_ID, limit=limit)
    return {"count": len(entries), "items": entries}


@router.delete("/history")
async def clear_viewing_history():
    """Clear viewing history."""
    removed = history_store.clear_for_user(LOCAL_USER_ID)
    return {"status": "cleared", "removed_count": removed}


@router.post("/crawl")
async def crawl_and_index_product(
    request: Request,
    url: str = Query(..., description="Target product webpage"),
):
    """Crawl a public page, extract a product, and index it."""
    _throttle(_CRAWL_LIMITER, request)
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
            payload={"url": url, "product_id": product.id, "user_id": LOCAL_USER_ID},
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
):
    """Run the measured benchmark: no-retrieval baseline vs Hybrid RAG vs LoRA+RAG."""
    try:
        return await evaluator.run_comparative_benchmark()
    except Exception as exc:  # noqa: BLE001 - translate to a safe HTTP error
        raise _internal_error("Evaluation", exc) from exc


@router.get("/evaluate/deepeval", response_model=DeepEvalReport)
async def run_deepeval_evaluation(
    judge_mode: Optional[str] = Query(None, description="deterministic | vllm | openai | auto"),
    threshold: Optional[float] = Query(None, ge=0.0, le=1.0),
):
    """Run Confident AI DeepEval LLMTestCase evaluations across the RAG benchmark."""
    try:
        return await run_deepeval_suite(judge_mode=judge_mode, threshold=threshold)
    except Exception as exc:  # noqa: BLE001 - translate to a safe HTTP error
        raise _internal_error("DeepEval suite", exc) from exc


@router.post("/evaluate/deepeval/case", response_model=DeepEvalReport)
async def evaluate_deepeval_custom_case(
    payload: DeepEvalCaseRequest,
):
    """Evaluate a custom or live recommendation output using DeepEval LLMTestCase."""
    if not payload.input.strip() or not payload.actual_output.strip():
        raise HTTPException(status_code=422, detail="Both input and actual_output are required.")
    try:
        return await evaluate_single_case(payload)
    except Exception as exc:  # noqa: BLE001 - translate to a safe HTTP error
        raise _internal_error("DeepEval case", exc) from exc


@router.get("/audit")
async def get_audit_trail(
    limit: int = 50,
    trace_id: Optional[str] = None,
):
    """Retrieve audit events."""
    if trace_id:
        events = audit_logger.get_events_for_trace(trace_id)
    else:
        events = audit_logger.get_recent_events(limit=limit)
    return {"count": len(events), "events": events}


@router.get("/observability/summary")
async def get_observability_summary():
    """Aggregate runtime observability, telemetry, cache, tool-guard, and audit stats."""
    import deepeval
    from src.agents.ai_runtime import get_usage_summary
    from src.lora.inference import lora_inference
    from src.optimization.cache import cache_summary
    from src.optimization.tool_guard import tool_guard

    events = audit_logger.get_recent_events(limit=200)
    by_status: Dict[str, int] = {}
    by_agent: Dict[str, Dict[str, Any]] = {}
    latencies: List[float] = []
    traces_map: Dict[str, Dict[str, Any]] = {}

    for evt in events:
        by_status[evt.status] = by_status.get(evt.status, 0) + 1
        agent_entry = by_agent.setdefault(
            evt.agent_name,
            {"count": 0, "errors": 0, "total_latency_ms": 0.0, "latency_samples": 0},
        )
        agent_entry["count"] += 1
        if evt.status != "SUCCESS":
            agent_entry["errors"] += 1
        if evt.latency_ms is not None:
            latencies.append(float(evt.latency_ms))
            agent_entry["total_latency_ms"] += float(evt.latency_ms)
            agent_entry["latency_samples"] += 1

        trace_entry = traces_map.setdefault(
            evt.trace_id,
            {
                "trace_id": evt.trace_id,
                "event_count": 0,
                "agents": [],
                "status": "SUCCESS",
                "latest_timestamp": evt.timestamp.isoformat(),
            },
        )
        trace_entry["event_count"] += 1
        if evt.agent_name not in trace_entry["agents"]:
            trace_entry["agents"].append(evt.agent_name)
        if evt.status != "SUCCESS":
            trace_entry["status"] = evt.status

    agent_stats = {
        name: {
            "count": info["count"],
            "errors": info["errors"],
            "avg_latency_ms": (
                round(info["total_latency_ms"] / info["latency_samples"], 2)
                if info["latency_samples"]
                else None
            ),
        }
        for name, info in sorted(by_agent.items())
    }

    backend = "tfidf"
    try:
        from src.retrieval.vector_store import SentenceTransformer

        if SentenceTransformer is not None and settings.embedding_backend != "tfidf":
            backend = "sentence-transformers"
    except Exception:  # noqa: BLE001
        backend = "tfidf"

    return {
        "service": settings.app_name,
        "app_env": settings.app_env,
        "catalog_size": len(catalog.get_all()),
        "embeddings_backend": backend,
        "lora_adapter_loaded": lora_inference.is_loaded,
        "telemetry": {
            "otel_service_name": settings.otel_service_name,
            "otel_enabled": bool(settings.otel_exporter_otlp_endpoint),
            "otel_audit_log_enabled": settings.otel_enable_audit_log,
            "otel_audit_log_file": settings.otel_audit_log_file,
            "sentry_enabled": bool(settings.sentry_dsn),
            "sentry_environment": settings.sentry_environment,
            "sentry_traces_sample_rate": settings.sentry_traces_sample_rate,
        },
        "deepeval": {
            "enabled": settings.deepeval_enabled,
            "version": getattr(deepeval, "__version__", "unknown"),
            "judge_mode": settings.deepeval_judge_mode,
            "threshold": settings.deepeval_threshold,
            "telemetry_opt_out": settings.deepeval_telemetry_opt_out,
        },
        "caches": cache_summary(),
        "tool_guard": tool_guard.snapshot(),
        "usage": get_usage_summary(),
        "audit_stats": {
            "sampled_events": len(events),
            "by_status": by_status,
            "avg_latency_ms": round(sum(latencies) / len(latencies), 2) if latencies else None,
            "by_agent": agent_stats,
            "recent_traces": list(traces_map.values())[:25],
        },
    }


@router.post("/mcp")
async def mcp_jsonrpc(
    payload: Dict[str, Any],
):
    """MCP JSON-RPC 2.0 endpoint over HTTP."""
    method = payload.get("method")
    if method == "tools/call":
        tool_name = (payload.get("params") or {}).get("name")
        if str(tool_name).startswith("appstore_"):
            # App Store rows belong to the local user; never accept a client-supplied owner.
            params = payload.setdefault("params", {})
            arguments = params.setdefault("arguments", {})
            if isinstance(arguments, dict):
                arguments["user_id"] = LOCAL_USER_ID
    try:
        response = await mcp_server.handle_message(payload)
    except MCPProtocolError as exc:
        response = mcp_server._error(payload.get("id"), exc.code, exc.message, exc.data)
    return response if response is not None else {"jsonrpc": "2.0", "id": None, "result": {}}


@router.get("/lora/status")
async def get_lora_status(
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
async def trigger_lora_training():
    """Run genuine PEFT/QLoRA training."""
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
                "user_id": LOCAL_USER_ID,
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
            payload={"user_id": LOCAL_USER_ID, "reason": exc.reason},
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
):
    """List preference pairs collected for a single slug."""
    _throttle(_RECOMMEND_LIMITER, request)
    pairs = data_store.list_pairs(slug=slug, user_id=LOCAL_USER_ID)
    return ListPairsResponse(count=len(pairs), pairs=pairs)


@router.put("/preferences/{slug}/compare", response_model=CompareResponse)
async def compare_two_products(
    slug: str,
    payload: CompareRequest,
    request: Request,
):
    """Compare two candidate products and return which one the user prefers.

    The pair is recorded in the preference store so it can later be applied to
    the ranking model. No model update happens on this endpoint; the client
    then requests the adjusted ranking.
    """
    _throttle(_RECOMMEND_LIMITER, request)
    if not catalog.get_by_id(payload.product_a_id):
        raise HTTPException(status_code=404, detail="product_a not found")
    if not catalog.get_by_id(payload.product_b_id):
        raise HTTPException(status_code=404, detail="product_b not found")
    if payload.chosen not in {"a", "b"}:
        raise HTTPException(status_code=422, detail="chosen must be 'a' or 'b'")

    stored = data_store.collect_pair(
        slug=slug,
        user_id=LOCAL_USER_ID,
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
):
    """Transition a submitted pair to 'confirmed' and apply it to the ranking."""
    _throttle(_RECOMMEND_LIMITER, request)
    slug = slug or (payload.slug or "")
    if not slug:
        raise HTTPException(status_code=422, detail="slug is required")
    if not catalog.get_by_id(payload.chosen_product_id):
        raise HTTPException(status_code=404, detail="chosen_product_id not found")

    ok = data_store.confirm_pair(
        slug=slug,
        user_id=LOCAL_USER_ID,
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
):
    """Return the feedback collected for a single preference slug."""
    _throttle(_RECOMMEND_LIMITER, request)
    pairs = data_store.list_pairs(slug=slug, user_id=LOCAL_USER_ID, status="confirmed")
    return ListPairsResponse(count=len(pairs), pairs=pairs)


@router.post("/preferences/{slug}/feedback", response_model=PreferenceStatusResponse)
async def record_preference_feedback(
    slug: str,
    payload: FeedbackRequest,
    request: Request,
):
    """Record a user's feedback for a specific preference pair."""
    _throttle(_RECOMMEND_LIMITER, request)
    stored = data_store.store_feedback(
        slug=slug,
        user_id=LOCAL_USER_ID,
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

    import deepeval

    from src.integrations.hooks import integration_health

    return {
        "status": "healthy",
        "service": "Agentic Digital Product Recommender",
        "catalog_size": len(catalog.get_all()),
        "embeddings_backend": backend,
        "web_search_enabled": settings.web_search_enabled,
        "lora_adapter_loaded": lora_inference.is_loaded,
        "deepeval_enabled": settings.deepeval_enabled,
        "deepeval_version": getattr(deepeval, "__version__", "unknown"),
        "opentelemetry_enabled": bool(settings.otel_exporter_otlp_endpoint),
        "sentry_enabled": bool(settings.sentry_dsn),
        "integrations": integration_health(),
    }
