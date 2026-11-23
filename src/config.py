"""Core application configuration."""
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


settings = Settings()
