"""Core application configuration."""
import logging
from typing import Optional
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="allow")

    app_name: str = "Agentic Digital Product Recommender"
    app_version: str = "0.1.0"
    app_env: str = "development"
    debug: bool = True
    port: int = 8000
    host: str = "0.0.0.0"

    # Sentry Configuration
    sentry_dsn: Optional[str] = None
    sentry_environment: str = "development"
    sentry_traces_sample_rate: float = 1.0

    # OpenTelemetry Configuration
    otel_service_name: str = "agentic-product-recommender"
    otel_exporter_otlp_endpoint: Optional[str] = None
    otel_enable_audit_log: bool = True
    otel_audit_log_file: str = "audit_telemetry.log"

    # Firecrawl & Playwright MCP
    firecrawl_api_key: Optional[str] = None
    playwright_mcp_enabled: bool = True
    playwright_headless: bool = True

    # Data paths
    data_dir: str = "data"
    seed_data_file: str = "data/seed_products.json"

    # LoRA / Model Settings
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    base_llm_model: str = "meta-llama/Meta-Llama-3-8B-Instruct"
    lora_adapter_path: str = "models/adapters/lora_recommender"
    use_simulated_llm_fallback: bool = True

    # vLLM OpenAI-compatible serving of the trained LoRA adapter.
    # vLLM runs on its own port: PORT (8000) is the FastAPI app, so do not
    # point VLLM_BASE_URL at it, or ranking requests hit the SPA instead.
    vllm_base_url: str = "http://127.0.0.1:8001/v1"
    vllm_model: str = "semester-lora"
    vllm_api_key: Optional[str] = None
    vllm_timeout_seconds: float = 45.0

    # OAuth 2.0 & Authentication / RBAC Settings
    auth_secret_key: str = "dev-agentic-recommender-secret-change-in-production"
    auth_issuer: str = "https://agentic-recommender.local"
    auth_audience: str = "agentic-recommender-api"
    access_token_ttl_seconds: int = 1800
    refresh_token_ttl_seconds: int = 604800
    auth_code_ttl_seconds: int = 300
    auth_enforce_all: bool = False
    oauth_state_file: str = "data/oauth_state.sqlite3"
    users_data_file: str = "data/users.json"
    saved_data_file: str = "data/saved_items.json"
    vault_data_file: str = "data/vault_items.json"
    history_data_file: str = "data/history_items.json"

    # CORS: comma-separated exact origins (wildcard is invalid with credentials)
    cors_origins: str = (
        "http://localhost:5173,http://127.0.0.1:5173,"
        "http://localhost:8000,http://127.0.0.1:8000"
    )

    # External OAuth 2.0 Providers (Optional)
    google_oauth_client_id: Optional[str] = None
    google_oauth_client_secret: Optional[str] = None
    google_oauth_redirect_uri: str = "http://localhost:8000/oauth/callback"
    github_oauth_client_id: Optional[str] = None
    github_oauth_client_secret: Optional[str] = None
    github_oauth_redirect_uri: str = "http://localhost:8000/oauth/callback"

    # Gmail / SMTP Email Verification Settings
    smtp_host: Optional[str] = None
    smtp_port: int = 587
    smtp_user: Optional[str] = None
    smtp_password: Optional[str] = None
    smtp_from_email: Optional[str] = None
    email_verification_ttl_seconds: int = 900

    # Auth0 Integration Settings (Optional)
    auth0_domain: Optional[str] = None
    auth0_client_id: Optional[str] = None
    auth0_audience: Optional[str] = None


settings = Settings()


DEV_AUTH_SECRET = "dev-agentic-recommender-secret-change-in-production"
_LOGGER = logging.getLogger(__name__)


def assert_secure_configuration() -> None:
    """Refuse to start with development defaults outside the development environment."""
    environment = (settings.app_env or "development").strip().lower()
    if environment in {"development", "dev", "test", "testing", "local"}:
        return
    if settings.auth_secret_key == DEV_AUTH_SECRET or len(settings.auth_secret_key) < 32:
        raise RuntimeError(
            "AUTH_SECRET_KEY must be set to a unique value of at least 32 characters "
            f"when APP_ENV='{settings.app_env}'. Refusing to start with the development default."
        )
    if settings.cors_origins.strip() == "*":
        raise RuntimeError("CORS_ORIGINS must not be '*' outside development.")
