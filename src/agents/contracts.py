"""Typed contracts shared by the PydanticAI advisors and the LangGraph nodes.

These models are the *only* structured outputs the LLM advisors may return.
They deliberately reuse the existing product/query enums instead of defining a
second vocabulary, and every value is validated by Pydantic before it can touch
workflow state.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from pydantic import BaseModel, Field

from src.models.product import ProductCategory


class RequirementRefinement(BaseModel):
    """Optional corrections/additions to the deterministic requirement parse."""

    category: Optional[ProductCategory] = Field(
        default=None, description="Catalog category, only when the query clearly names one."
    )
    max_monthly_budget: Optional[float] = Field(
        default=None, ge=0, description="Monthly USD ceiling stated by the user."
    )
    must_have_open_source: Optional[bool] = Field(
        default=None, description="True only if the user requires open source."
    )
    preferred_tech_stack: List[str] = Field(
        default_factory=list, description="Languages/frameworks the user explicitly named."
    )
    required_features: List[str] = Field(
        default_factory=list,
        description="Mandatory capabilities the user explicitly stated (short canonical labels).",
    )
    notes: str = Field(default="", description="One sentence on what was uncertain.")


class ResearchPlan(BaseModel):
    """Whether live research adds information, and which queries to run."""

    should_research: bool = Field(
        default=True,
        description="False when the indexed catalog already covers the request.",
    )
    queries: List[str] = Field(
        default_factory=list,
        description="At most two focused web search queries; empty when research is skipped.",
    )
    reason: str = Field(default="", description="Short reason for the decision.")


class RankingNote(BaseModel):
    """One grounded note about an already-ranked product."""

    product_id: str
    key_reason: str = Field(
        default="", description="One sentence grounded in the product record's features."
    )
    caution: Optional[str] = Field(
        default=None, description="A limitation worth surfacing, or null."
    )


class RankingNarrative(BaseModel):
    notes: List[RankingNote] = Field(default_factory=list)


class EvidenceFinding(BaseModel):
    """A model review of claims already extracted by the deterministic verifier."""

    product_id: str
    supported: bool = True
    concern: Optional[str] = Field(
        default=None, description="A concrete unsupported claim, or null when none."
    )


class EvidenceReview(BaseModel):
    findings: List[EvidenceFinding] = Field(default_factory=list)
    summary: str = ""


@dataclass(frozen=True)
class AgentDependencies:
    """Injected per-run context; advisors never read global workflow state."""

    trace_id: str
