"""Claim-level evidence ledger with a re-fetch queue.

Each recommendation run records the claims it exposed, the source it cited, and
its confidence. Low/medium-confidence claims with live URLs enter a queue that a
maintenance job can re-check; resolutions are kept so calibration is measurable
rather than asserted.
"""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence
from src.models.recommendation import ProofLink

_SCHEMA = """
CREATE TABLE IF NOT EXISTS evidence_claims (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trace_id TEXT NOT NULL,
    product_id TEXT NOT NULL,
    product_name TEXT NOT NULL,
    claim TEXT NOT NULL,
    source_url TEXT NOT NULL,
    confidence TEXT NOT NULL,
    verdict TEXT NOT NULL DEFAULT 'unverified',
    resolution TEXT NOT NULL DEFAULT '',
    passage TEXT,
    excerpt_start INTEGER,
    excerpt_length INTEGER,
    source_title TEXT,
    source_timestamp TEXT,
    checked_at TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_evidence_pending ON evidence_claims(verdict, source_url);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()

class EvidenceLedger:
    def __init__(self, path: str) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def record_response(self, trace_id: str, items: Sequence[Any]) -> int:
        """Record one claim per recommendation item, including its proof passage.

        Each claim is stored with the exact source passage that supports it,
        the timestamp the source page was captured, and the verification verdict.
        """
        inserted = 0
        for item in items:
            product = item.product
            claims = list(item.uncertain_claims) or [item.explanation]
            urls = list(item.evidence_links) or [product.source_url]
            for claim in claims[:5]:
                for url in urls[:2]:
                    if not str(url).startswith("http"):
                        continue
                    proof = self._find_proof(item, product, claim, url)
                    cursor = self._conn.execute(
                        """
                        INSERT INTO evidence_claims
                            (trace_id, product_id, product_name, claim, source_url,
                             confidence, verdict, passage, excerpt_start, excerpt_length,
                             source_title, source_timestamp, checked_at, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            trace_id,
                            product.id,
                            product.name,
                            claim,
                            str(url),
                            item.confidence_level,
                            proof.get("verdict", "unverified"),
                            proof.get("passage", ""),
                            proof.get("excerpt_start", 0),
                            proof.get("excerpt_length", 0),
                            proof.get("source_title", ""),
                            proof.get("source_timestamp", ""),
                            _now(),
                            _now(),
                        ),
                    )
                    inserted += cursor.rowcount
        self._conn.commit()
        return inserted

    def _find_proof(self, item, product, claim, url) -> Dict[str, Any]:
        """Attach the extracted proof passage, timestamp and verification method."""
        from src.agents.verifier_agent import _evidence_text

        passage = ""
        excerpt_start = 0
        excerpt_length = 0
        source_timestamp = ""
        verification_method = "catalog_record"

        # 1. Captured live page (highest-fidelity proof source).
        captured = next(
            (entry for entry in item.product.metadata.get("captured_pages", []) if entry.get("url") == url),
            None,
        )
        if captured:
            raw = captured.get("markdown") or captured.get("content_sample") or ""
            if raw:
                passage, excerpt_start, excerpt_length = self._passage_for(claim, raw)
            source_timestamp = captured.get("timestamp") or ""
            verification_method = "captured_page"

        # 2. Search-result snippet (recommendation was built from a live web search).
        elif product.provenance_source == "live_web_search_snippet":
            snippet = item.metadata.get("search_result_snippet") if isinstance(item.metadata, dict) else None
            if snippet:
                passage, excerpt_start, excerpt_length = self._passage_for(claim, snippet)
            source_timestamp = item.metadata.get("query_timestamp", "") if isinstance(item.metadata, dict) else ""
            verification_method = "search_snippet"

        # 3. Catalog record with captured source URL.
        # The catalog seed alone is not an independent verification, so a
        # claim sourced from the catalog defaults to 'unverified' and enters
        # the re-fetch queue for the maintenance job to settle.
        elif item.product.source_url:
            passage, excerpt_start, excerpt_length = self._passage_for(claim, item.product.description)
            verification_method = "catalog_record"
            verdict = "unverified"

        # 4. Seed-verified source (e.g., a fixture or user-supplied excerpt).
        # Treat the same as catalog record for now.
        elif item.product.provenance_source == "seed_verified":
            passage, excerpt_start, excerpt_length = self._passage_for(claim, item.product.description)
            verification_method = "catalog_record"
            verdict = "unverified"
        else:
            verdict = "unverified"
            passage = ""
            excerpt_start = 0
            excerpt_length = 0

        return {
            "verdict": verdict,
            "passage": passage,
            "excerpt_start": excerpt_start,
            "excerpt_length": excerpt_length,
            "source_title": captured.get("title", item.product.source_url) if captured else item.product.source_url,
            "source_timestamp": source_timestamp,
            "verification_method": verification_method,
        }

    @staticmethod
    def _passage_for(claim: str, text: str) -> tuple[str, int, int]:
        """Return (passage, start_offset, length) of the sentence closest to the claim."""
        if not text:
            return "", 0, 0

        # Anchor the passage to the key token of the claim (product name, price,
        # or feature), so the reader can see the exact supporting sentence.
        claim_lower = claim.lower()
        anchor_tokens: List[str] = []
        for token in claim_lower.split():
            if len(token) > 3 and token not in {"the", "a", "an", "is", "and", "with", "for", "from", "that", "this", "your", "what", "how"}:
                anchor_tokens.append(token)

        best_offset = 0
        best_distance = 10**9

        for match in re.finditer(r"[^.!?]*[.!?]", text):
            sentence = match.group(0).strip()
            offset = match.start()
            lowered = sentence.lower()
            words = set(lowered.split())
            matched = sum(1 for token in anchor_tokens if token in words)
            distance = max(0, len(anchor_tokens) - matched)
            if distance < best_distance:
                best_distance = distance
                best_offset = offset

        if best_distance == 10**9:
            # No sentences found; return the first 150 characters.
            return text[:150], 0, 150

        start = best_offset
        end = min(start + 400, len(text))
        # Return the sentence containing the best match, plus a small window.
        sentence_start = max(0, start)
        return text[sentence_start : min(sentence_start + 400, len(text))], sentence_start, 400

    def pending(self, limit: int = 25) -> List[Dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT * FROM evidence_claims
            WHERE verdict = 'unverified' AND source_url LIKE 'http%'
            ORDER BY id LIMIT ?
            """,
            (max(1, min(limit, 200)),),
        ).fetchall()
        return [dict(row) for row in rows]

    def resolve_pending(
        self,
        fetcher: Callable[[str], str],
        *,
        limit: int = 10,
    ) -> Dict[str, int]:
        """Re-fetch pending claims and record supported/conflict/unreachable."""
        counts = {"supported": 0, "conflict": 0, "unreachable": 0}
        for claim in self.pending(limit):
            try:
                page = fetcher(claim["source_url"]) or ""
            except Exception:  # noqa: BLE001 - a dead source is a resolution
                counts["unreachable"] += 1
                self._resolve(claim["id"], "unreachable", "source fetch failed")
                continue
            if claim["product_name"].lower() in page.lower():
                verdict = "supported"
                note = "product name present on re-fetched source"
            else:
                verdict = "conflict"
                note = "product name absent from re-fetched source"
            counts[verdict] += 1
            self._resolve(claim["id"], verdict, note)
        return counts

    def _resolve(self, claim_id: int, verdict: str, note: str) -> None:
        self._conn.execute(
            "UPDATE evidence_claims SET verdict=?, resolution=?, checked_at=? WHERE id=?",
            (verdict, note, _now(), claim_id),
        )
        self._conn.commit()

    def calibration(self) -> Dict[str, Dict[str, int]]:
        """Resolved outcomes grouped by the confidence level originally shown."""
        rows = self._conn.execute(
            """
            SELECT confidence, verdict, COUNT(*) AS n
            FROM evidence_claims
            WHERE verdict != 'unverified'
            GROUP BY confidence, verdict
            """
        ).fetchall()
        report: Dict[str, Dict[str, int]] = {}
        for row in rows:
            report.setdefault(row["confidence"], {})[row["verdict"]] = row["n"]
        return report

    @classmethod
    def _from_state(cls, state: AgentState) -> "EvidenceLedger":
        """Construct the proof ledger from a workflow state object."""
        # Backward-compatible: the old AgentState did not carry evidence_ledger_db.
        # In that case we return None and callers must handle it.
        return cls(state.evidence_ledger_db) if getattr(state, "evidence_ledger_db", None) else None

    def record_claim_proofs(self, trace_id: str, item: Any, links: List[ProofLink]) -> int:
        """Persist one proof link per claim, deduplicated by source+claim."""
        if self is None:
            return 0
        inserted = 0
        for link in links:
            existing = self._conn.execute(
                "SELECT id FROM evidence_claims WHERE product_id=? AND claim=? AND source_url=?",
                (item.product.id, link.claim, link.source_url),
            ).fetchone()
            if existing is not None:
                continue
            cursor = self._conn.execute(
                """
                INSERT INTO evidence_claims
                    (trace_id, product_id, product_name, claim, source_url,
                     confidence, verdict, passage, excerpt_start, excerpt_length,
                     source_title, source_timestamp, checked_at, created_at,
                     verification_method)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    trace_id,
                    item.product.id,
                    item.product.name,
                    link.claim,
                    link.source_url,
                    "High",
                    link.verdict,
                    link.passage,
                    0,
                    link.excerpt_length,
                    link.source_title,
                    "",
                    link.checked_at or _now(),
                    _now(),
                    link.verification_method,
                ),
            )
            inserted += cursor.rowcount
        self._conn.commit()
        return inserted

    @staticmethod
    def _source_title(product, url: str) -> str:
        """Return a human-readable title for a product's source URL."""
        if product.source_url:
            return product.source_url
        return url

    @staticmethod
    def _freshness_days(product: Any) -> Optional[float]:
        """Return days since the capturing source was published, or None."""
        timestamp = product.metadata.get("source_captured_at") if isinstance(product.metadata, dict) else None
        if timestamp:
            try:
                captured = datetime.fromisoformat(str(timestamp))
                return (datetime.now(timezone.utc) - captured).total_seconds() / 86400.0
            except Exception:
                return None
        return None

    @staticmethod
    def _extract_passage(product: Any, claim: str, url: str) -> str:
        """Extract the passage from the product description or captured page that supports the claim."""
        text = product.description or ""
        if not text:
            return ""

        # Try to find the claim's key tokens inside the description.
        claim_lower = claim.lower()
        # Prefer the description sentence that contains the product name or a
        # feature keyword.
        keywords = [claim_lower[:30]] + [product.name.lower()[:40]]
        for keyword in keywords:
            if keyword in text.lower():
                idx = text.lower().find(keyword)
                return text[max(0, idx - 30):idx + 200].strip()

        # Fall back to the first meaningful paragraph.
        return text[:200].strip()
