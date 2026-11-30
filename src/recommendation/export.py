"""Markdown decision memos and comparisons from persisted workflow runs."""
from __future__ import annotations

from typing import Any, Dict, Optional


def _run_response(run: Dict[str, Any]) -> Dict[str, Any]:
    return run.get("response") or {}


def render_markdown(run: Dict[str, Any]) -> str:
    response = _run_response(run)
    lines = [
        "# Recommendation memo",
        "",
        f"**Query:** {response.get('original_query', run.get('query', ''))}",
        f"**Trace:** `{run.get('trace_id', '')}`",
        f"**Generated:** {run.get('created_at', '')}",
        f"**Engine:** {response.get('guardrails', {}).get('engine', 'unknown')}",
        "",
    ]
    items = response.get("items") or []
    if not items:
        lines.append("_No recommendation items were produced for this run._")
    for index, item in enumerate(items, start=1):
        product = item.get("product") or {}
        lines.extend(
            [
                f"## {index}. {product.get('name', 'Unknown product')}",
                "",
                f"- **Score:** {item.get('score')}",
                f"- **Confidence:** {item.get('confidence_level', 'unknown')}",
                f"- **Category:** {product.get('category', '')}",
                f"- **Source:** {product.get('source_url', '')}",
                "",
                item.get("explanation", ""),
                "",
            ]
        )
        reasons = item.get("key_reasons") or []
        if reasons:
            lines.append("**Reasons**")
            lines.extend(f"- {reason}" for reason in reasons)
            lines.append("")
        cons = item.get("cons") or []
        if cons:
            lines.append("**Cautions**")
            lines.extend(f"- {con}" for con in cons)
            lines.append("")
    usage = response.get("guardrails", {}).get("llm_usage")
    if usage:
        lines.extend(
            [
                "## Cost",
                "",
                f"- Tokens: {usage.get('total_tokens', 0)}",
                f"- Estimated cost: ${response.get('guardrails', {}).get('llm_cost_usd', 0.0)}",
                "",
            ]
        )
    return "\n".join(lines).rstrip() + "\n"


def compare_markdown(a: Dict[str, Any], b: Dict[str, Any]) -> str:
    ra, rb = _run_response(a), _run_response(b)
    left = {item["product"]["id"]: item for item in ra.get("items", [])}
    right = {item["product"]["id"]: item for item in rb.get("items", [])}
    lines = [
        "# Recommendation comparison",
        "",
        f"| | `{a.get('trace_id', '')}` | `{b.get('trace_id', '')}` |",
        "| --- | --- | --- |",
        f"| Query | {ra.get('original_query', a.get('query', ''))} | {rb.get('original_query', b.get('query', ''))} |",
        f"| Items | {len(left)} | {len(right)} |",
        "",
        "## Shared products",
        "",
    ]
    shared = sorted(set(left) & set(right))
    if not shared:
        lines.append("_No products appeared in both runs._")
    for product_id in shared:
        lines.append(
            f"- {left[product_id]['product']['name']}: "
            f"{left[product_id]['score']} vs {right[product_id]['score']}"
        )
    only_left = sorted(set(left) - set(right))
    only_right = sorted(set(right) - set(left))
    if only_left:
        lines.extend(["", "## Only in first run", ""])
        lines.extend(f"- {left[pid]['product']['name']} ({left[pid]['score']})" for pid in only_left)
    if only_right:
        lines.extend(["", "## Only in second run", ""])
        lines.extend(f"- {right[pid]['product']['name']} ({right[pid]['score']})" for pid in only_right)
    return "\n".join(lines).rstrip() + "\n"
