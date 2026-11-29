"""OpenTelemetry instrumentation and audit logging."""
import hashlib
import json
import logging
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter
from opentelemetry.sdk.resources import Resource
from src.config import settings
from src.models.telemetry import AuditEvent

logger = logging.getLogger("audit_telemetry")

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_SENSITIVE_KEYS = {"password", "password_hash", "token", "access_token", "refresh_token", "secret"}


def _redact_value(value: Any) -> Any:
    """Hash e-mail addresses and mask credentials before an event is stored."""
    if isinstance(value, str):
        def _hash(match: re.Match[str]) -> str:
            digest = hashlib.sha256(match.group(0).lower().encode("utf-8")).hexdigest()[:12]
            return f"sha256:{digest}"

        return _EMAIL_RE.sub(_hash, value)
    if isinstance(value, dict):
        return {
            key: ("[redacted]" if str(key).lower() in _SENSITIVE_KEYS else _redact_value(item))
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_value(item) for item in value]
    return value

# Initialize global tracer provider
_resource = Resource.create({"service.name": settings.otel_service_name, "environment": settings.app_env})
_provider = TracerProvider(resource=_resource)
trace.set_tracer_provider(_provider)
tracer = trace.get_tracer("agentic.product.recommender")


class AuditTelemetryLogger:
    """Centralized audit logger capturing structured trace events."""

    def __init__(self, log_path: Optional[str] = None):
        self.log_path = Path(log_path or settings.otel_audit_log_file)
        self.events_cache: List[AuditEvent] = []

    def record_event(
        self,
        event_type: str,
        agent_name: str,
        payload: Dict[str, Any],
        trace_id: Optional[str] = None,
        span_id: Optional[str] = None,
        latency_ms: Optional[float] = None,
        status: str = "SUCCESS",
        error_message: Optional[str] = None,
    ) -> AuditEvent:
        """Create and persist an immutable audit event."""
        current_span = trace.get_current_span()
        span_context = current_span.get_span_context() if current_span else None

        calculated_trace_id = trace_id or (
            f"{span_context.trace_id:032x}" if span_context and span_context.trace_id else uuid.uuid4().hex
        )
        calculated_span_id = span_id or (
            f"{span_context.span_id:016x}" if span_context and span_context.span_id else uuid.uuid4().hex[:16]
        )

        event = AuditEvent(
            event_id=f"evt_{uuid.uuid4().hex[:12]}",
            trace_id=calculated_trace_id,
            span_id=calculated_span_id,
            event_type=event_type,
            agent_name=agent_name,
            timestamp=datetime.now(timezone.utc),
            payload=_redact_value(payload),
            latency_ms=latency_ms,
            status=status,
            error_message=error_message,
        )

        self.events_cache.append(event)
        # Keep cache bounded in memory
        if len(self.events_cache) > 500:
            self.events_cache = self.events_cache[-500:]

        # Append to audit log file, rotating once the configured size is reached.
        try:
            self._rotate_if_needed()
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(event.model_dump_json() + "\n")
        except Exception as e:
            logger.error(f"Failed to write audit event to file: {e}")

        logger.info(f"AUDIT [{event.agent_name}] {event.event_type} status={event.status}")
        return event

    def _rotate_if_needed(self) -> None:
        """Bound retained audit data with simple numbered backups."""
        if not self.log_path.exists():
            return
        try:
            if self.log_path.stat().st_size < settings.audit_log_max_bytes:
                return
        except OSError:
            return

        backups = settings.audit_log_backup_count
        if backups <= 0:
            self.log_path.unlink(missing_ok=True)
            return
        oldest = self.log_path.with_name(f"{self.log_path.name}.{backups}")
        oldest.unlink(missing_ok=True)
        for index in range(backups - 1, 0, -1):
            source = self.log_path.with_name(f"{self.log_path.name}.{index}")
            if source.exists():
                source.replace(self.log_path.with_name(f"{self.log_path.name}.{index + 1}"))
        self.log_path.replace(self.log_path.with_name(f"{self.log_path.name}.1"))

    def get_recent_events(self, limit: int = 50) -> List[AuditEvent]:
        if self.events_cache:
            return list(reversed(self.events_cache[-limit:]))
        
        # Read from persisted audit log file if cache is empty
        if self.log_path.exists():
            events = []
            try:
                with open(self.log_path, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line:
                            events.append(AuditEvent.model_validate_json(line))
                return list(reversed(events[-limit:]))
            except Exception as e:
                logger.warning(f"Error reading audit file: {e}")
        return []

    def get_events_for_trace(self, trace_id: str) -> List[AuditEvent]:
        """Find a trace in the live cache and in the persisted log (durable)."""
        found = {event.event_id: event for event in self.events_cache if event.trace_id == trace_id}
        if self.log_path.exists():
            try:
                with open(self.log_path, "r", encoding="utf-8") as handle:
                    for line in handle:
                        line = line.strip()
                        if not line:
                            continue
                        event = AuditEvent.model_validate_json(line)
                        if event.trace_id == trace_id:
                            found[event.event_id] = event
            except Exception as exc:  # noqa: BLE001 - a corrupt tail must not break the API
                logger.warning("Error reading audit trace %s: %s", trace_id, exc)
        return list(found.values())


audit_logger = AuditTelemetryLogger()


def trace_agent_execution(agent_name: str, event_type: str):
    """Decorator to automatically trace and audit an async agent method."""
    def decorator(func: Callable):
        async def wrapper(*args, **kwargs):
            start_time = time.perf_counter()
            with tracer.start_as_current_span(f"{agent_name}.{func.__name__}") as span:
                span.set_attribute("agent.name", agent_name)
                span.set_attribute("agent.stage", event_type)
                try:
                    result = await func(*args, **kwargs)
                    elapsed_ms = (time.perf_counter() - start_time) * 1000.0
                    audit_logger.record_event(
                        event_type=event_type,
                        agent_name=agent_name,
                        payload={"status": "completed", "function": func.__name__},
                        latency_ms=round(elapsed_ms, 2),
                        status="SUCCESS",
                    )
                    return result
                except Exception as e:
                    elapsed_ms = (time.perf_counter() - start_time) * 1000.0
                    audit_logger.record_event(
                        event_type=event_type,
                        agent_name=agent_name,
                        payload={"error": str(e), "function": func.__name__},
                        latency_ms=round(elapsed_ms, 2),
                        status="ERROR",
                        error_message=str(e),
                    )
                    span.record_exception(e)
                    raise
        return wrapper
    return decorator
