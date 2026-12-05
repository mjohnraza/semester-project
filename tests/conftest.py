"""Pytest bootstrap: isolate persistent stores and audit logs from real app data.

Environment variables are set before any ``src`` module is imported, so the
module-level singletons (identity store, saved/vault/history stores, audit
logger) point at a throwaway directory instead of ``data/``.
"""
import os
import shutil
import tempfile

_TEST_DATA_DIR = tempfile.mkdtemp(prefix="recommender-tests-")

os.environ["SAVED_DATA_FILE"] = os.path.join(_TEST_DATA_DIR, "saved_items.json")
os.environ["VAULT_DATA_FILE"] = os.path.join(_TEST_DATA_DIR, "vault_items.json")
os.environ["HISTORY_DATA_FILE"] = os.path.join(_TEST_DATA_DIR, "history_items.json")
os.environ["AGENT_RUN_DATA_FILE"] = os.path.join(_TEST_DATA_DIR, "agent_runs.json")
os.environ["CUSTOMER_DATA_FILE"] = os.path.join(_TEST_DATA_DIR, "customer_profiles.json")
os.environ["APPSTORE_DB_FILE"] = os.path.join(_TEST_DATA_DIR, "appstore.sqlite3")
os.environ["OTEL_AUDIT_LOG_FILE"] = os.path.join(_TEST_DATA_DIR, "audit_telemetry.log")
# Keep the ranking agent offline: no Puter auth token or vLLM server is available during tests.
os.environ["PUTER_BASE_URL"] = ""
os.environ["PUTER_AUTH_TOKEN"] = ""
# Keep the model alias hermetic so a developer's local choice (e.g. an Ollama
# model) cannot change the deterministic test expectations.
os.environ["PUTER_MODEL"] = "gpt-5.4-nano"
os.environ["VLLM_BASE_URL"] = ""
os.environ["VLLM_MODEL"] = "semester-lora"
# PydanticAI agents use the same vLLM endpoint; disable them explicitly so a
# developer's local server cannot change deterministic test outcomes.
os.environ["AI_AGENT_ENABLED"] = "false"
# Never download a model or launch a real training run from the test suite.
os.environ["LORA_TRAINING_ENABLED"] = "false"
os.environ["LORA_ALLOW_MODEL_DOWNLOAD"] = "false"
# Point at a directory with no adapter artifacts so a developer's locally trained
# adapter cannot change benchmark/status expectations or make tests load it.
os.environ["LORA_ADAPTER_PATH"] = os.path.join(_TEST_DATA_DIR, "no-adapter")
# Keep tests hermetic: no local base model and no downloads.
os.environ["LORA_TRAINING_MODEL"] = os.path.join(_TEST_DATA_DIR, "no-base-model")
# No live DuckDuckGo/Firecrawl traffic or source re-fetching in tests.
os.environ["WEB_SEARCH_ENABLED"] = "false"
os.environ["EVIDENCE_LIVE_VERIFICATION"] = "false"
# Keep sentence-transformers / HuggingFace offline so tests never hang on Hub DNS retries.
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
# Prevent DeepEval from sending telemetry or spinning in tests.
os.environ["DEEPEVAL_TELEMETRY_OPT_OUT"] = "YES"


def pytest_sessionfinish(session, exitstatus):
    """Remove the temporary data directory once the suite finishes."""
    shutil.rmtree(_TEST_DATA_DIR, ignore_errors=True)


import pytest  # noqa: E402  (import after the environment is configured)


@pytest.fixture(autouse=True)
def _reset_auth_rate_limiters():
    """Give every test a clean request throttle budget."""
    from src.api import appstore_routes, routes
    from src.optimization.cache import clear_pipeline_caches
    from src.optimization.tool_guard import tool_guard

    clear_pipeline_caches()
    tool_guard.reset()

    limiters = (
        routes._RECOMMEND_LIMITER,
        routes._CRAWL_LIMITER,
        appstore_routes._APPSTORE_LIMITER,
    )
    for limiter in limiters:
        limiter.reset()
    yield
