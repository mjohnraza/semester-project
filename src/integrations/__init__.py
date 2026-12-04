"""Optional integration registry (Puter.js, HarnessRouter, Switch, InsForge, Beacon)."""
from src.integrations.registry import (
    IntegrationNotConfigured,
    UnknownIntegration,
    integration_catalog,
    probe_integration,
    run_harness_task,
    send_switch_message,
)

__all__ = [
    "IntegrationNotConfigured",
    "UnknownIntegration",
    "integration_catalog",
    "probe_integration",
    "run_harness_task",
    "send_switch_message",
]
