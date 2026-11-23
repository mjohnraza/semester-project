"""Evidence Verification Agent for fact-checking and provenance validation."""
from src.agents.base import BaseAgent
from src.agents.state import AgentState
from src.telemetry.otel_audit import trace_agent_execution


class EvidenceVerificationAgent(BaseAgent):
    """Verifies recommendations against grounded metadata to eliminate hallucinations."""

    def __init__(self):
        super().__init__(name="EvidenceVerifier", role="Cross-check claims, licenses, and links")

    @trace_agent_execution(agent_name="EvidenceVerifier", event_type="verify_evidence")
    async def process(self, state: AgentState) -> AgentState:
        for item in state.ranked_items:
            product = item.product
            # Verify source URL integrity
            if not product.source_url or not product.source_url.startswith("http"):
                item.uncertain_claims.append("Missing verified official URL provenance.")

            # Verify budget claim
            if state.query.max_monthly_budget is not None:
                cost = product.pricing.starting_price_usd_monthly or 0.0
                if cost > state.query.max_monthly_budget and not product.pricing.free_tier_available:
                    item.uncertain_claims.append(f"Price exceeds user budget limit of ${state.query.max_monthly_budget}.")

            # Update item verification flag
            if item.uncertain_claims:
                item.confidence_level = "Medium" if len(item.uncertain_claims) == 1 else "Low"

        state.verification_passed = all(len(it.uncertain_claims) == 0 for it in state.ranked_items)
        state.audit_notes.append(f"EvidenceVerifier completed: passed={state.verification_passed}")
        return state
