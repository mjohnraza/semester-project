"""Demand-vs-competition decision for the creation flow.

Only measured App Store rows are used; when every market failed the decision is
``insufficient_evidence`` rather than a guess.
"""
from __future__ import annotations

from statistics import mean
from typing import Any, Dict, Sequence


def creation_decision(markets: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    checked = [row for row in markets if row.get("volume") is not None]
    if not checked:
        return {
            "decision": "insufficient_evidence",
            "demand_score": None,
            "difficulty_score": None,
            "reason": "No App Store market returned a checked measurement.",
            "measured_markets": 0,
        }

    volume = round(mean(float(row["volume"]) for row in checked), 1)
    difficulty_values = [float(row["difficulty"]) for row in checked if row.get("difficulty") is not None]
    difficulty = round(mean(difficulty_values), 1) if difficulty_values else None
    demand_score = round(max(0.0, min(100.0, volume - 0.25 * (difficulty or 0.0))), 1)

    if volume < 25:
        decision = "low_demand"
        reason = "Estimated demand is low across the measured storefronts."
    elif difficulty is not None and difficulty > 65:
        decision = "crowded"
        reason = "Demand exists, but top results have strong review moats."
    elif volume >= 40 and (difficulty is None or difficulty <= 60):
        decision = "promising"
        reason = "Measured demand is solid relative to observed competition."
    else:
        decision = "uncertain"
        reason = "Demand and competition are mixed; more storefronts would help."

    return {
        "decision": decision,
        "demand_score": demand_score,
        "difficulty_score": difficulty,
        "volume_score": volume,
        "reason": reason,
        "measured_markets": len(checked),
        "basis": "Estimated from top-result relevance and rating counts; Apple does not publish search volume.",
    }
