"""Requirement Analysis Agent.

The deterministic lexicon/pattern parser is authoritative. When a PydanticAI
model is configured, :class:`RequirementAdvisor` may *fill gaps* the parser
missed (never override explicit user constraints), and only feature labels from
the curated lexicon are accepted so the advisor cannot invent a hard filter.
"""
import re
from typing import Dict, List, Optional

from src.agents.ai_runtime import RequirementAdvisor
from src.agents.base import BaseAgent
from src.agents.state import AgentState
from src.data.loader import catalog
from src.models.product import ProductCategory
from src.optimization.deterministic import deterministic_router
from src.telemetry.otel_audit import trace_agent_execution


# Canonical mandatory features keyed by the phrases users actually type.
# Only phrases present in the lexicon become hard constraints, so the parser
# never invents a requirement the user did not state.
_FEATURE_LEXICON: Dict[str, tuple[str, ...]] = {
    "Metadata Filtering": ("metadata filtering", "metadata filter", "metadata filters"),
    "Vector Search": ("vector search", "vector similarity", "similarity search"),
    "Hybrid Search": ("hybrid search", "hybrid retrieval"),
    "Semantic Search": ("semantic search", "semantic retrieval"),
    "Self-Hosted": ("self-hosted", "self hosted", "self-hosting"),
    "On-Premises": ("on-prem", "on premises", "on-premise", "on premise"),
    "Real-Time": ("real-time", "realtime", "real time"),
    "Streaming": ("streaming", "stream responses"),
    "Webhooks": ("webhook", "webhooks"),
    "SSO": ("single sign-on", "single sign on", "sso"),
    "RBAC": ("role-based access", "role based access", "rbac"),
    "Audit Logging": ("audit log", "audit logs", "audit logging"),
    "Multilingual": ("multilingual", "multi-language", "multi language"),
    "API Access": ("api access", "rest api", "public api"),
    "Markdown Extraction": ("markdown extraction", "extract markdown", "markdown output"),
    "Human-in-the-Loop": ("human-in-the-loop", "human in the loop"),
    "Observability": ("observability",),
    "Distributed Tracing": ("distributed tracing", "tracing"),
    "Rate Limiting": ("rate limiting", "rate limit", "rate limits"),
    "GraphQL": ("graphql",),
    "Kubernetes": ("kubernetes", "k8s"),
    "Docker": ("docker",),
    "Browser Automation": ("browser automation", "headless browser"),
    "Offline Mode": ("offline mode", "offline support", "works offline"),
}

_FEATURE_REQUEST_PATTERNS = (
    re.compile(r"(?:must have|must include|needs?|requires?|with)\s+([^.;]+)", re.IGNORECASE),
)

_BUDGET_PATTERNS = (
    re.compile(r"\$\s*(\d+(?:\.\d{1,2})?)"),
    re.compile(
        r"(?:under|below|less than|up to|max(?:imum)?|budget(?: of)?)\s*\$?\s*(\d+(?:\.\d{1,2})?)",
        re.IGNORECASE,
    ),
    re.compile(r"(\d+(?:\.\d{1,2})?)\s*(?:dollars?|usd|bucks)", re.IGNORECASE),
)

_OSS_PATTERN = re.compile(
    r"\bopen[\s-]?source\b|\boss\b|\bmit\s+licen[cs]e\b|\bapache(?:-|\s*)2\.0\b|\bgpl\b|\bbsd\b",
    re.IGNORECASE,
)

_FREE_PATTERN = re.compile(
    r"\bzero[\s-]?budget\b|\bzero[\s-]?cost\b|\bno[\s-]?cost\b|\bfree\b|\$0(?!\d)",
    re.IGNORECASE,
)


class RequirementAnalysisAgent(BaseAgent):
    """Extracts category, budget, licence, stack, and mandatory features from free text."""

    def __init__(self, advisor: Optional[RequirementAdvisor] = None):
        super().__init__(name="RequirementAnalyzer", role="Analyze intent and constraints")
        # Dependency injection: tests pass an advisor backed by a test model.
        self.advisor = advisor if advisor is not None else RequirementAdvisor()

    @staticmethod
    def _detect_category(text: str) -> Optional[ProductCategory]:
        # Word-boundary matching avoids substring false positives such as
        # "latest" matching "test" or "FastAPI" matching "api".
        if re.search(r"\b(?:vector|embedding|hnsw|pinecone|chroma|qdrant)\w*\b", text):
            return ProductCategory.VECTOR_DATABASES
        if re.search(r"\b(?:course|learn|tutorial|masterclass)\w*\b", text):
            return ProductCategory.ONLINE_COURSES
        # Developer tools are checked before the generic API branch so that
        # "FastAPI" lands here rather than in APIs.
        if re.search(
            r"\b(?:crawl\w*|scrap\w*|test\w*|browser|playwright|fastapi|ide|framework|library)\b",
            text,
        ):
            return ProductCategory.DEVELOPER_TOOLS
        if re.search(r"\bapis?\b|\bendpoints?\b|\bsdks?\b|\bclaude\b|\bsonnet\b", text):
            return ProductCategory.APIS
        if re.search(r"\b(?:agent|llm|lora|fine-tun\w*|langgraph)\w*\b", text):
            return ProductCategory.AI_TOOLS
        if re.search(r"\b(?:monitor\w*|apm|sentry|error|saas)\b", text):
            return ProductCategory.SAAS_PLATFORMS
        return None

    @staticmethod
    def _detect_budget(text: str) -> Optional[float]:
        if _FREE_PATTERN.search(text):
            return 0.0
        for pattern in _BUDGET_PATTERNS:
            match = pattern.search(text)
            if match:
                try:
                    return float(match.group(1))
                except ValueError:
                    continue
        return None

    @staticmethod
    def _detect_required_features(text: str, existing: List[str]) -> List[str]:
        features: List[str] = list(existing)
        lowered = text.lower()
        for canonical, phrases in _FEATURE_LEXICON.items():
            if canonical in features:
                continue
            if any(phrase in lowered for phrase in phrases):
                features.append(canonical)

        # "must have X" style clauses: keep only phrases that map onto the
        # lexicon, so an arbitrary noun is not silently enforced.
        for pattern in _FEATURE_REQUEST_PATTERNS:
            for clause in pattern.findall(text):
                clause_lower = clause.lower()
                for canonical, phrases in _FEATURE_LEXICON.items():
                    if canonical in features:
                        continue
                    if any(phrase in clause_lower for phrase in phrases):
                        features.append(canonical)
        return features

    @trace_agent_execution(agent_name="RequirementAnalyzer", event_type="parse_requirements")
    async def process(self, state: AgentState) -> AgentState:
        text = state.query.raw_query.lower()

        detected_category = state.query.category or self._detect_category(text)
        detected_budget = (
            state.query.max_monthly_budget
            if state.query.max_monthly_budget is not None
            else self._detect_budget(text)
        )
        open_source_req = state.query.must_have_open_source or bool(_OSS_PATTERN.search(text))

        tech_stack = list(state.query.preferred_tech_stack)
        for tech in ("python", "rust", "typescript", "docker", "fastapi", "react", "node"):
            if re.search(rf"\b{tech}\b", text) and tech not in tech_stack:
                tech_stack.append(tech)

        required_features = self._detect_required_features(
            state.query.raw_query, list(state.query.required_features)
        )

        parsed_intent = {
            "detected_category": detected_category.value if detected_category else "All",
            "max_budget_usd": detected_budget,
            "must_be_open_source": open_source_req,
            "tech_stack": tech_stack,
            "required_features": required_features,
            "raw_text": state.query.raw_query,
        }

        state.query.category = detected_category
        state.query.max_monthly_budget = detected_budget
        state.query.must_have_open_source = open_source_req
        state.query.preferred_tech_stack = tech_stack
        state.query.required_features = required_features
        state.parsed_intent = parsed_intent

        # Preserve Layer 1: a request the deterministic router can answer never
        # reaches the model, including the requirement advisor.
        deterministic_preplan = deterministic_router.plan(state.query, catalog.get_all())
        refinement = (
            None
            if deterministic_preplan.handled
            else await self.advisor.advise(
                state.query.raw_query, parsed_intent, state.trace_id
            )
        )
        if refinement is not None:
            applied: List[str] = []
            if detected_category is None and refinement.category is not None:
                state.query.category = refinement.category
                parsed_intent["detected_category"] = refinement.category.value
                applied.append(f"category={refinement.category.value}")
            if detected_budget is None and refinement.max_monthly_budget is not None:
                state.query.max_monthly_budget = refinement.max_monthly_budget
                parsed_intent["max_budget_usd"] = refinement.max_monthly_budget
                applied.append(f"budget={refinement.max_monthly_budget}")
            if (
                not state.query.must_have_open_source
                and not open_source_req
                and refinement.must_have_open_source is True
            ):
                state.query.must_have_open_source = True
                parsed_intent["must_be_open_source"] = True
                applied.append("open_source=True")
            for tech in refinement.preferred_tech_stack:
                normalized = tech.strip().lower()
                if normalized and normalized not in state.query.preferred_tech_stack:
                    state.query.preferred_tech_stack.append(normalized)
                    applied.append(f"tech={normalized}")
            for feature in refinement.required_features:
                canonical = next(
                    (
                        name
                        for name in _FEATURE_LEXICON
                        if name.casefold() == feature.strip().casefold()
                    ),
                    None,
                )
                if canonical and canonical not in state.query.required_features:
                    state.query.required_features.append(canonical)
                    applied.append(f"feature={canonical}")

            parsed_intent["preferred_tech_stack"] = list(state.query.preferred_tech_stack)
            parsed_intent["required_features"] = list(state.query.required_features)
            if applied:
                state.audit_notes.append(
                    "PydanticAI requirement refinement applied: " + ", ".join(applied)
                )
            elif refinement.notes:
                state.audit_notes.append(
                    f"PydanticAI requirement review: {refinement.notes[:200]}"
                )

        state.audit_notes.append(
            f"Parsed intent: category={parsed_intent['detected_category']}, "
            f"budget={detected_budget}, features={required_features}"
        )
        return state
