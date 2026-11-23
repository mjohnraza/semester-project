"""Requirement Analysis Agent."""
import re
from typing import Any, Dict, List, Optional
from src.agents.base import BaseAgent
from src.agents.state import AgentState
from src.models.product import ProductCategory, PricingModel
from src.telemetry.otel_audit import audit_logger, trace_agent_execution


class RequirementAnalysisAgent(BaseAgent):
    """Analyzes raw natural language user queries to extract structured requirements."""

    def __init__(self):
        super().__init__(name="RequirementAnalyzer", role="Analyze intent and constraints")

    @trace_agent_execution(agent_name="RequirementAnalyzer", event_type="parse_requirements")
    async def process(self, state: AgentState) -> AgentState:
        text = state.query.raw_query.lower()

        # 1. Detect Category
        detected_category: Optional[ProductCategory] = state.query.category
        if not detected_category:
            if any(k in text for k in ["vector", "embedding", "hnsw", "pinecone", "chroma", "qdrant"]):
                detected_category = ProductCategory.VECTOR_DATABASES
            elif any(k in text for k in ["course", "learn", "tutorial", "masterclass"]):
                detected_category = ProductCategory.ONLINE_COURSES
            elif any(k in text for k in ["api", "endpoint", "sdk", "sonnet", "claude"]):
                detected_category = ProductCategory.APIS
            elif any(k in text for k in ["crawl", "scrape", "test", "browser", "playwright", "fastapi"]):
                detected_category = ProductCategory.DEVELOPER_TOOLS
            elif any(k in text for k in ["agent", "llm", "lora", "fine-tun", "langgraph"]):
                detected_category = ProductCategory.AI_TOOLS
            elif any(k in text for k in ["monitor", "apm", "sentry", "error", "saas"]):
                detected_category = ProductCategory.SAAS_PLATFORMS

        # 2. Extract Budget Constraint
        detected_budget: Optional[float] = state.query.max_monthly_budget
        if detected_budget is None:
            if "free" in text or "open source" in text or "zero cost" in text or "$0" in text:
                detected_budget = 0.0
            else:
                budget_match = re.search(r"\$(\d+(?:\.\d+)?)", text)
                if budget_match:
                    detected_budget = float(budget_match.group(1))

        # 3. Detect Open-Source preference
        open_source_req = state.query.must_have_open_source or ("open source" in text or "open-source" in text or "oss" in text or "apache" in text or "mit" in text)

        # 4. Extract tech stack & features
        tech_stack = list(state.query.preferred_tech_stack)
        for tech in ["python", "rust", "typescript", "docker", "fastapi", "react", "node"]:
            if tech in text and tech not in tech_stack:
                tech_stack.append(tech)

        parsed_intent = {
            "detected_category": detected_category.value if detected_category else "All",
            "max_budget_usd": detected_budget,
            "must_be_open_source": open_source_req,
            "tech_stack": tech_stack,
            "raw_text": state.query.raw_query,
        }

        # Sync back to query object
        state.query.category = detected_category
        state.query.max_monthly_budget = detected_budget
        state.query.must_have_open_source = open_source_req
        state.query.preferred_tech_stack = tech_stack
        state.parsed_intent = parsed_intent
        state.audit_notes.append(f"Parsed intent: category={parsed_intent['detected_category']}, budget={detected_budget}")

        return state
