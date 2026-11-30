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

    # Firecrawl & web fetching (no Playwright/MCP browser dependency is shipped)
    firecrawl_api_key: Optional[str] = None
    # Live DuckDuckGo/Firecrawl discovery. Off in tests and offline deployments.
    web_search_enabled: bool = True
    # SSRF guard: outbound crawls/verification must never reach private ranges
    # unless an operator explicitly opts in for a local lab environment.
    allow_private_url_fetch: bool = False
    url_fetch_max_bytes: int = 2_000_000
    url_fetch_timeout_seconds: float = 8.0
    url_fetch_max_redirects: int = 3
    # Re-fetch source pages in the evidence verifier instead of only comparing
    # against the evidence captured during discovery.
    evidence_live_verification: bool = False

    # Data paths
    data_dir: str = "data"
    seed_data_file: str = "data/seed_products.json"

    # Retrieval embeddings: "auto" uses sentence-transformers when installed
    # (real dense vectors) and otherwise falls back to lexical TF-IDF vectors.
    embedding_backend: str = "auto"
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    base_llm_model: str = "models/base/SmolLM2-135M-Instruct"
    lora_adapter_path: str = "models/adapters/lora_recommender"
    use_simulated_llm_fallback: bool = True

    # Real PEFT/QLoRA training. Disabled until explicitly enabled so a request
    # never triggers a multi-gigabyte model download by accident.
    lora_training_enabled: bool = False
    lora_allow_model_download: bool = False
    lora_training_model: Optional[str] = None
    lora_dataset_file: str = "data/lora_train_dataset.jsonl"
    # Epochs for a training run. The curated starter dataset is tiny, so more
    # epochs than the library default are often needed for a usable adapter.
    lora_train_epochs: int = 3
    lora_random_seed: int = 42
    lora_arm_enabled: bool = True
    lora_eval_ratio: float = 0.25
    lora_gradient_accumulation_steps: int = 1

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
    # Scope-labelled endpoints are private by default; anonymous browsing is
    # only available by explicitly setting AUTH_ENFORCE_ALL=false.
    auth_enforce_all: bool = True
    # Development-only seed accounts. Never enable outside a local environment.
    seed_dev_users: bool = False
    oauth_state_file: str = "data/oauth_state.sqlite3"
    users_data_file: str = "data/users.json"

    # Cost-control layers: deterministic routing, model tiering, caching,
    # tool guards, and workflow guardrails. All are opt-out configurable.
    deterministic_first_enabled: bool = True
    model_routing_enabled: bool = True
    model_tier_small: Optional[str] = None
    model_tier_mid: Optional[str] = None
    model_tier_large: Optional[str] = None

    cache_enabled: bool = True
    response_cache_ttl_seconds: int = 60
    response_cache_max_entries: int = 256
    retrieval_cache_ttl_seconds: int = 120
    retrieval_cache_max_entries: int = 256
    embedding_cache_max_entries: int = 1024
    tool_cache_ttl_seconds: int = 300
    tool_cache_max_entries: int = 512

    tool_loop_window_seconds: float = 30.0
    tool_loop_max_repeats: int = 2

    agent_max_steps: int = 8
    # CPU-only render machine: the local LoRA reranker needs far more time than a
    # GPU-backed vLLM server. The recommendation still returns ranked items on the
    # deterministic fallback; this only widens the per-stage window so the adapter
    # can finish when it is actually fast.
    agent_step_timeout_seconds: float = 60.0
    # Total request deadline (requirements + web_research + retrieval + ranking +
    # verification + finalize). Keep a hard ceiling so a stuck CPU LLM never blocks
    # the response indefinitely.
    agent_total_timeout_seconds: float = 120.0

    # PydanticAI typed agents. The provider is the existing vLLM OpenAI-compatible
    # endpoint; failures degrade to deterministic behaviour after one attempt.
    ai_agent_enabled: bool = False
    ai_agent_model: Optional[str] = None  # blank -> VLLM_MODEL
    # Structured-output mode: "prompted" works with any vLLM/LoRA model;
    # "tool" needs a tool-call parser; "native" needs response_format support.
    ai_agent_output_mode: str = "prompted"
    ai_agent_timeout_seconds: float = 8.0
    # Usage governance: 0 disables the cap. Prices are USD per 1K tokens.
    ai_agent_token_budget: int = 0
    ai_agent_input_cost_per_1k: float = 0.0
    ai_agent_output_cost_per_1k: float = 0.0
    ai_agent_cache_enabled: bool = True
    # Bounded TCP connect probe: an unreachable vLLM must not stall a request.
    ai_agent_connect_timeout_seconds: float = 1.0
    ai_agent_probe_timeout_seconds: float = 0.4
    ai_agent_max_retries: int = 1
    ai_agent_failure_cooldown_seconds: float = 60.0

    # LangGraph workflow engine.
    langgraph_checkpointing: bool = True
    langgraph_checkpoint_db: str = "data/workflow_runs.sqlite3"
    evidence_ledger_db: str = "data/evidence_ledger.sqlite3"
    catalog_maintenance_db: str = "data/catalog_maintenance.sqlite3"
    catalog_staleness_days: int = 30
    agent_max_verification_retries: int = 2
    context_max_evidence_entries: int = 12
    context_max_evidence_chars: int = 2000
    context_max_notes: int = 24

    # Per-client throttles for expensive outbound endpoints.
    recommend_rate_limit_per_minute: int = 40
    crawl_rate_limit_per_minute: int = 10

    # Audit log hygiene: e-mail redaction is always on; size-based rotation
    # bounds how much personal data the append-only log retains.
    audit_log_max_bytes: int = 5_000_000
    audit_log_backup_count: int = 3
    saved_data_file: str = "data/saved_items.json"
    vault_data_file: str = "data/vault_items.json"
    history_data_file: str = "data/history_items.json"

    # App Store market intelligence (SQLite, user-scoped, on-demand checks).
    appstore_db_file: str = "data/appstore.sqlite3"
    preferences_db_file: str = "data/preferences.sqlite3"
    appstore_max_check_pairs: int = 15

    # Webz analytics (SQLite, user-scoped, on-demand scans).
    webz_analytics_db_file: str = "data/webz_analytics.sqlite3"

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
    if settings.seed_dev_users:
        raise RuntimeError(
            "SEED_DEV_USERS must not be enabled outside development: the seeded "
            "accounts use well-known passwords. Create real users instead."
        )
    if settings.allow_private_url_fetch:
        raise RuntimeError(
            "ALLOW_PRIVATE_URL_FETCH must not be enabled outside development; it "
            "disables the SSRF guard for private and loopback addresses."
        )
