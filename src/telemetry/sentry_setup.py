"""Sentry error tracking and performance monitoring initialization."""
import logging
from typing import Optional
import sentry_sdk
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.logging import LoggingIntegration

logger = logging.getLogger(__name__)


def init_sentry(
    dsn: Optional[str] = None,
    environment: str = "development",
    traces_sample_rate: float = 1.0,
) -> bool:
    """Initialize Sentry SDK with safety fallback."""
    if not dsn:
        logger.info("Sentry DSN not provided; running in local mock logging mode.")
        return False

    try:
        sentry_sdk.init(
            dsn=dsn,
            environment=environment,
            traces_sample_rate=traces_sample_rate,
            integrations=[
                FastApiIntegration(),
                LoggingIntegration(level=logging.INFO, event_level=logging.ERROR),
            ],
            send_default_pii=False,
            attach_stacktrace=True,
        )
        logger.info("Sentry successfully initialized.")
        return True
    except Exception as e:
        logger.warning(f"Failed to initialize Sentry: {e}")
        return False


def capture_exception(exc: Exception, context: Optional[dict] = None) -> None:
    """Safely capture exception in Sentry and local logs."""
    logger.error(f"Captured Exception: {exc}", exc_info=True)
    if sentry_sdk.is_initialized():
        if context:
            with sentry_sdk.push_scope() as scope:
                for k, v in context.items():
                    scope.set_extra(k, v)
                sentry_sdk.capture_exception(exc)
        else:
            sentry_sdk.capture_exception(exc)
