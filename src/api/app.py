"""FastAPI application initialization with OpenTelemetry and Sentry."""
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from src.config import settings
from src.telemetry.sentry_setup import init_sentry
from src.api.routes import router as api_router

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
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="Agentic Web-Based Digital Product Recommendation System Using RAG and LoRA Fine-Tuning",
        lifespan=lifespan,
    )

    # Enable CORS
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Include REST API routes
    app.include_router(api_router)

    # OpenTelemetry Instrumentation
    FastAPIInstrumentor.instrument_app(app)

    # Serve static files and frontend
    static_dir = Path(__file__).resolve().parent.parent / "web" / "static"
    static_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    @app.get("/", response_class=HTMLResponse)
    async def index_page():
        template_file = Path(__file__).resolve().parent.parent / "web" / "templates" / "index.html"
        if template_file.exists():
            return template_file.read_text(encoding="utf-8")
        return "<h1>Agentic Digital Product Recommender API is Running.</h1><p>Visit /docs for API.</p>"

    return app


app = create_app()
