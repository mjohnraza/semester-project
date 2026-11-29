"""Evidence Verification Agent.

Verification is grounded in evidence the server actually captured: the scraped
page record for a URL, or the catalog record for a seed product. Optionally
(``EVIDENCE_LIVE_VERIFICATION=true``) the source page is re-fetched through the
SSRF-safe fetcher and the claimed name/price are checked against it. Records that
only have a search-result snippet are labelled as such rather than "verified".
"""
import asyncio
import logging
import re
from typing import Any, Dict, Optional

from src.agents.base import BaseAgent
from src.agents.state import AgentState
from src.config import settings
from src.optimization.tool_guard import (
    RepeatedToolCallError,
    ToolOutputInvalidError,
    tool_guard,
)
from src.security.url_guard import BlockedURLError, safe_fetch
from src.telemetry.otel_audit import trace_agent_execution

logger = logging.getLogger(__name__)

_PRICE_RE = re.compile(r"\$\s*(\d+(?:\.\d{1,2})?)")


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def _evidence_text(entry: Dict[str, Any]) -> str:
    parts = [
        entry.get("markdown"),
        entry.get("content_sample"),
        entry.get("title"),
    ]
    return _normalize(" ".join(str(part) for part in parts if part))


class EvidenceVerificationAgent(BaseAgent):
    """Cross-checks each recommendation against captured source evidence."""

    def __init__(self):
        super().__init__(name="EvidenceVerifier", role="Cross-check claims, licences, and links")

    async def _verify_live_cached(self, product) -> Optional[str]:
        """Re-fetch through the tool guard so repeated verification is bounded."""

        async def _run() -> Dict[str, Optional[str]]:
            return {"problem": await self._verify_live(product)}

        try:
            result = await tool_guard.run_async(
                "verify_source",
                {"url": product.source_url, "name": product.name},
                _run,
                validator=lambda value: isinstance(value, dict) and "problem" in value,
            )
            return result["problem"]
        except (RepeatedToolCallError, ToolOutputInvalidError) as exc:
            logger.warning("Live verification tool guard rejected call: %s", exc)
            return "Live verification was skipped by the tool guard."

    async def _verify_live(self, product) -> Optional[str]:
        """Re-fetch the source page; return a problem description or None."""
        try:
            fetched = await safe_fetch(product.source_url)
        except BlockedURLError as exc:
            return f"Source URL could not be fetched safely: {exc}"
        except Exception as exc:  # noqa: BLE001 - network failure is a real uncertainty
            logger.warning("Live verification fetch failed for %s: %s", product.source_url, exc)
            return "Source page could not be re-fetched for verification."

        if not fetched.ok:
            return f"Source page returned HTTP {fetched.status_code}."
        page = _normalize(fetched.text)
        if not page:
            return "Source page returned no readable content."

        if product.name and _normalize(product.name)[:40] not in page:
            return "Product name was not found on the cited source page."

        price = product.pricing.starting_price_usd_monthly
        if price:
            if f"{price:g}" not in page and f"{price:.2f}" not in page:
                return f"Price ${price:g}/mo was not found on the cited source page."
        return None

    @trace_agent_execution(agent_name="EvidenceVerifier", event_type="verify_evidence")
    async def process(self, state: AgentState) -> AgentState:
        evidence_by_url: Dict[str, Dict[str, Any]] = {
            entry.get("url"): entry
            for entry in state.crawled_evidence
            if isinstance(entry, dict) and entry.get("url")
        }
        methods: set[str] = set()

        # Layer 5: verification fetches are independent; run them concurrently.
        live_targets = []
        if settings.evidence_live_verification:
            for item in state.ranked_items:
                product = item.product
                if product.provenance_source == "live_web_search_snippet":
                    continue
                captured = evidence_by_url.get(product.source_url)
                if product.source_url and not (captured and _evidence_text(captured)):
                    live_targets.append(item)
        live_problems: Dict[int, Optional[str]] = {}
        if live_targets:
            results = await asyncio.gather(
                *(self._verify_live_cached(item.product) for item in live_targets),
                return_exceptions=True,
            )
            for item, result in zip(live_targets, results):
                live_problems[id(item)] = (
                    str(result)
                    if isinstance(result, Exception)
                    else result
                )

        for item in state.ranked_items:
            product = item.product
            product.metadata = dict(product.metadata or {})
            item_methods: set[str] = set()

            # 1. Provenance URL integrity (scheme, not merely "starts with http").
            if not product.source_url or not product.source_url.lower().startswith(
                ("http://", "https://")
            ):
                item.uncertain_claims.append("Missing or invalid official URL provenance.")

            # 2. Budget claim.
            if state.query.max_monthly_budget is not None:
                cost = product.pricing.starting_price_usd_monthly or 0.0
                if cost > state.query.max_monthly_budget and not product.pricing.free_tier_available:
                    item.uncertain_claims.append(
                        f"Price exceeds the user budget of ${state.query.max_monthly_budget:g}."
                    )

            # 3. Mandatory features must appear in the product record.
            record_text = _normalize(
                " ".join(
                    [
                        product.name,
                        product.description,
                        " ".join(product.features),
                        " ".join(product.tags),
                    ]
                )
            )
            for feature in state.query.required_features:
                if _normalize(feature) not in record_text:
                    item.uncertain_claims.append(
                        f"Mandatory feature '{feature}' is not evidenced in the product record."
                    )

            # 4. Evidence comparison against the captured page when available.
            if product.provenance_source == "live_web_search_snippet":
                product.verified = False
                item_methods.add("search_snippet")
                if "Snippet-level evidence only" not in " ".join(item.uncertain_claims):
                    item.uncertain_claims.append(
                        "Snippet-level evidence only; price and features were not confirmed "
                        "on the vendor page."
                    )
            else:
                captured = evidence_by_url.get(product.source_url)
                if captured and _evidence_text(captured):
                    item_methods.add("captured_page")
                    page = _evidence_text(captured)
                    if _normalize(product.name)[:40] not in page:
                        item.uncertain_claims.append(
                            "Product name is not present in the captured source page."
                        )
                    price = product.pricing.starting_price_usd_monthly
                    if price and f"{price:g}" not in page and f"{price:.2f}" not in page:
                        item.uncertain_claims.append(
                            "Extracted price is not present in the captured source page."
                        )
                elif settings.evidence_live_verification and product.source_url:
                    item_methods.add("live_refetch")
                    problem = live_problems.get(id(item))
                    if problem:
                        item.uncertain_claims.append(problem)
                elif product.provenance_source == "seed_verified":
                    item_methods.add("catalog_record")
                    product.metadata["verification"] = "catalog_record"
                else:
                    item_methods.add("record_only")
                    product.metadata["verification"] = "record_only"

            product.metadata["verification_methods"] = sorted(item_methods)
            methods.update(item_methods)

            if item.uncertain_claims:
                item.confidence_level = "Medium" if len(item.uncertain_claims) == 1 else "Low"
            else:
                item.confidence_level = "High"

        state.verification_passed = all(len(item.uncertain_claims) == 0 for item in state.ranked_items)
        state.audit_notes.append(
            f"EvidenceVerifier completed: passed={state.verification_passed}, "
            f"methods={sorted(methods)}"
        )
        return state
