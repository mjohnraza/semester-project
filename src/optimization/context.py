"""Layer 3: context engineering.

Only the previous stage's useful output is carried forward. Large web-research
records are trimmed to the candidates that actually survived retrieval, and the
workflow keeps a compact state summary instead of replaying every note/prompt.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict

from src.config import settings

if TYPE_CHECKING:  # pragma: no cover - typing only, avoids an import cycle
    from src.agents.state import AgentState


class ContextEngineer:
    """Prune and summarise workflow state before the model-facing stage."""

    def compact(self, state: "AgentState") -> "AgentState":
        candidate_ids = {product.id for product, _score in state.retrieved_candidates}

        retained_evidence: list[Dict[str, Any]] = []
        for entry in state.crawled_evidence:
            if not isinstance(entry, dict):
                continue
            product = entry.get("product")
            product_id = getattr(product, "id", None)
            if product_id not in candidate_ids:
                continue
            # Keep provenance and a bounded excerpt, not the full page payload.
            compact_entry = {
                "product": product,
                "url": entry.get("url") or getattr(product, "source_url", None),
                "source": entry.get("source", "web"),
            }
            for text_key in ("title", "markdown", "content_sample"):
                value = entry.get(text_key)
                if value:
                    compact_entry[text_key] = str(value)[: settings.context_max_evidence_chars]
            retained_evidence.append(compact_entry)

        state.crawled_evidence = retained_evidence[: settings.context_max_evidence_entries]

        top_terms = sorted(
            {
                token
                for product, _score in state.retrieved_candidates
                for token in (product.name.lower().split()[:3] if product.name else [])
            }
        )[:8]
        state.context_summary = {
            "query": state.query.raw_query[:500],
            "constraints": {
                "category": state.query.category.value if state.query.category else None,
                "max_monthly_budget": state.query.max_monthly_budget,
                "must_have_open_source": state.query.must_have_open_source,
                "required_features": state.query.required_features,
            },
            "candidate_ids": sorted(candidate_ids),
            "evidence_entries": len(state.crawled_evidence),
            "top_terms": top_terms,
        }
        state.audit_notes.append(
            f"ContextEngineer kept {len(state.crawled_evidence)} evidence entries "
            f"for {len(candidate_ids)} candidates."
        )
        if len(state.audit_notes) > settings.context_max_notes:
            state.audit_notes = state.audit_notes[-settings.context_max_notes :]
        return state


context_engineer = ContextEngineer()
