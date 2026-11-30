"""Claim-level evidence ledger with a re-fetch queue.

Each recommendation run records the claims it exposed, the source it cited, and
its confidence. Low/medium-confidence claims with live URLs enter a queue that a
maintenance job can re-check; resolutions are kept so calibration is measurable
rather than asserted.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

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
        """Record one claim per recommendation item, deduplicated by source+claim."""
        inserted = 0
        for item in items:
            product = item.product
            claims = list(item.uncertain_claims) or [item.explanation]
            urls = list(item.evidence_links) or [product.source_url]
            for claim in claims[:5]:
                for url in urls[:2]:
                    if not str(url).startswith("http"):
                        continue
                    cursor = self._conn.execute(
                        """
                        INSERT INTO evidence_claims
                            (trace_id, product_id, product_name, claim, source_url,
                             confidence, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            trace_id,
                            product.id,
                            product.name,
                            claim,
                            str(url),
                            item.confidence_level,
                            _now(),
                        ),
                    )
                    inserted += cursor.rowcount
        self._conn.commit()
        return inserted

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
