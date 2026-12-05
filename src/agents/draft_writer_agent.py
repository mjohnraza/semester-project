"""Draft Writer Agent.

Specialist agent that owns turning researched customer evidence into a draft
profile. It wraps :func:`src.research.customer_draft.build_draft` so the
deterministic, evidence-labelled draft logic stays in one place while the agent
becomes the named owner of the "draft" step in the customer chain.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from src.agents.base import BaseAgent
from src.agents.state import AgentState
from src.telemetry.otel_audit import trace_agent_execution

logger = logging.getLogger(__name__)


class DraftWriterAgent(BaseAgent):
    """Builds a draft customer profile from researched evidence."""

    def __init__(self) -> None:
        super().__init__(
            name="DraftWriter",
            role="Write a draft customer profile from evidence",
        )

    def write_draft(
        self,
        brief: str,
        evidence: List[Dict[str, str]],
        web_search_available: bool,
        *,
        quotes: Optional[List[str]] = None,
        pages_crawled: int = 0,
        first_person_quotes: int = 0,
    ) -> Dict[str, Any]:
        """Deterministic, evidence-labelled draft. Never auto-saves."""
        from src.research import customer_draft

        return customer_draft.build_draft(
            brief,
            evidence,
            web_search_available,
            quotes=quotes,
            pages_crawled=pages_crawled,
            first_person_quotes=first_person_quotes,
        )

    @trace_agent_execution(agent_name="DraftWriter", event_type="draft_profile")
    async def process(self, state: AgentState) -> AgentState:
        # Draft writing runs outside the recommendation workflow; the real work
        # happens through write_draft called by customer_draft.
        state.audit_notes.append("DraftWriter: draft-profile specialist ready.")
        return state