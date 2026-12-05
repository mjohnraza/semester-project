"""Customer Research Agent.

Specialist agent that owns the customer-friction research half of a customer
profile draft: live web search plus the keyless first-person complaint channels
(Hacker News, Stack Exchange). It wraps :class:`WebResearchAgent` for web search
so the same tool guard and cache apply, and keeps the complaint-channel calls
going through :mod:`src.research.complaint_sources`.

The agent is a :class:`BaseAgent` so it sits in the same collective as the
other specialists, while its customer-specific entry points
(:meth:`search_web`, :meth:`search_complaints`) are what
:mod:`src.research.customer_draft` calls.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from src.agents.base import BaseAgent
from src.agents.state import AgentState
from src.agents.web_researcher import WebResearchAgent
from src.config import settings
from src.research.complaint_sources import search_complaints
from src.telemetry.otel_audit import trace_agent_execution

logger = logging.getLogger(__name__)


class CustomerResearchAgent(BaseAgent):
    """Researches customer friction from the web and first-person channels."""

    def __init__(self, research_advisor: Optional[Any] = None) -> None:
        super().__init__(
            name="CustomerResearcher",
            role="Research customer friction and first-person evidence",
        )
        self._web = WebResearchAgent(research_advisor=research_advisor)

    async def search(self, query_text: str, limit: int = 6) -> List[Dict[str, str]]:
        """Live web search through the shared tool guard (alias for search_web)."""
        return await self.search_web(query_text, limit=limit)

    async def search_web(self, query_text: str, limit: int = 6) -> List[Dict[str, str]]:
        """Live web search through the shared tool guard."""
        return await self._web.search(query_text, limit=limit)

    async def search_complaints(
        self, query_text: str, limit: int = 4
    ) -> List[Dict[str, Any]]:
        """Keyless first-person channels (HN, Stack Exchange, ...)."""
        if not settings.complaint_sources_enabled:
            return []
        try:
            return await search_complaints(query_text, limit)
        except Exception as exc:  # noqa: BLE001 - a dead channel is a real result
            logger.warning("CustomerResearchAgent complaint search failed: %s", exc)
            return []

    @trace_agent_execution(agent_name="CustomerResearcher", event_type="customer_research")
    async def process(self, state: AgentState) -> AgentState:
        # Customer research runs outside the recommendation workflow, so this
        # specialist only records that it was invoked; the real work happens
        # through search_web / search_complaints called by customer_draft.
        state.audit_notes.append("CustomerResearchAgent: customer-friction research specialist ready.")
        return state