"""FastAPI application initialization with OpenTelemetry, Sentry, and the React SPA."""
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from src.config import assert_secure_configuration, settings
from src.telemetry.sentry_setup import init_sentry
from src.api.appstore_routes import router as appstore_router
from src.api.routes import router as api_router
from src.api.integration_routes import router as integration_router
from src.api.customer_routes import router as customer_router
from src.api.agent_run_routes import router as agent_run_router
from src.api.tuning_routes import router as tuning_router
from src.api.discovery_routes import router as discovery_router
from src.api.producthunt_routes import router as producthunt_router
from src.webz.routes import router as webz_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: Initialize Sentry and catalog
    logger.info("Initializing Agentic Digital Product Recommender...")
    init_sentry(
        dsn=settings.sentry_dsn,
        environment=settings.sentry_environment,
        traces_sample_rate=settings.sentry_traces_sample_rate,
    )
    yield
    logger.info("Shutting down Agentic Digital Product Recommender...")


def create_app() -> FastAPI:
    """Factory creating configured FastAPI application."""
    assert_secure_configuration()
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="Agentic Web-Based Digital Product Recommendation System Using RAG and LoRA Fine-Tuning",
        lifespan=lifespan,
    )

    # Enable CORS (explicit origins: browsers reject wildcard with credentials)
    cors_origins = [origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        """Add baseline browser security headers (SEC-06)."""
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; "
            "script-src 'self' https://js.puter.com; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "img-src 'self' data: https:; "
            "font-src 'self' data: https://fonts.gstatic.com; "
            "connect-src 'self' https://js.puter.com https://*.puter.com; "
            "frame-ancestors 'none'; "
            "base-uri 'self'; "
            "form-action 'self'",
        )
        if settings.app_env.strip().lower() not in {"development", "dev", "test", "testing", "local"}:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    # Include the API, App Store and Webz routers
    app.include_router(api_router)
    app.include_router(integration_router)
    app.include_router(customer_router)
    app.include_router(agent_run_router)
    app.include_router(tuning_router)
    app.include_router(discovery_router)
    app.include_router(appstore_router)
    app.include_router(producthunt_router)
    app.include_router(webz_router)

    # OpenTelemetry Instrumentation
    FastAPIInstrumentor.instrument_app(app)

    # Serve static assets
    root_dir = Path(__file__).resolve().parent.parent.parent
    static_dir = Path(__file__).resolve().parent.parent / "web" / "static"
    static_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    frontend_dist = root_dir / "frontend" / "dist"
    assets_dir = frontend_dist / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

    dashboard_dist = root_dir / "observability-dashboard" / "dist"
    dashboard_assets_dir = dashboard_dist / "assets"
    if dashboard_assets_dir.exists():
        app.mount(
            "/dashboard/assets",
            StaticFiles(directory=str(dashboard_assets_dir)),
            name="observability-dashboard-assets",
        )

    def _serve_frontend_index():
        spa_index = frontend_dist / "index.html"
        if spa_index.exists():
            return FileResponse(str(spa_index))
        template_file = Path(__file__).resolve().parent.parent / "web" / "templates" / "index.html"
        if template_file.exists():
            return HTMLResponse(template_file.read_text(encoding="utf-8"))
        return HTMLResponse("<h1>Agentic Digital Product Recommender API is Running.</h1><p>Visit /docs for API.</p>")

    def _serve_dashboard_index():
        dash_index = dashboard_dist / "index.html"
        if dash_index.exists():
            return FileResponse(str(dash_index))
        return HTMLResponse(
            "<h1>Observability Dashboard not built yet.</h1>"
            "<p>Run <code>npm run build</code> inside <code>observability-dashboard/</code>.</p>"
        )

    @app.get("/")
    async def index_page():
        return _serve_frontend_index()

    @app.get("/dashboard")
    @app.get("/dashboard/{subpath:path}")
    async def dashboard_spa(subpath: str = ""):
        if subpath and dashboard_dist.exists():
            resolved_dash = dashboard_dist.resolve()
            candidate = (resolved_dash / subpath).resolve()
            if candidate.is_relative_to(resolved_dash) and candidate.is_file():
                return FileResponse(str(candidate))
        return _serve_dashboard_index()

    @app.get("/{full_path:path}")
    async def spa_fallback(full_path: str):
        if full_path == "api" or full_path.startswith("api/") or full_path in {"docs", "redoc", "openapi.json"}:
            raise HTTPException(status_code=404, detail="Endpoint not found")
        if frontend_dist.exists():
            resolved_dist = frontend_dist.resolve()
            candidate = (resolved_dist / full_path).resolve()
            if candidate.is_relative_to(resolved_dist) and candidate.is_file():
                return FileResponse(str(candidate))
        return _serve_frontend_index()

    return app


app = create_app()
