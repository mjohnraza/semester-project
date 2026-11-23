"""Base agent interface with OpenTelemetry instrumentation."""
import logging
from abc import ABC, abstractmethod
from typing import Any, Dict
from src.agents.state import AgentState
from src.telemetry.otel_audit import audit_logger, tracer

logger = logging.getLogger(__name__)


class BaseAgent(ABC):
    """Abstract base class for all specialized agents in the collective."""

    def __init__(self, name: str, role: str):
        self.name = name
        self.role = role

    @abstractmethod
    async def process(self, state: AgentState) -> AgentState:
        """Execute agent task, modify state, and return updated state."""
        pass
