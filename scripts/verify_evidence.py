"""Re-fetch pending evidence claims and record calibration outcomes.

    python scripts/verify_evidence.py --limit 10
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config import settings  # noqa: E402
from src.evidence.ledger import EvidenceLedger  # noqa: E402
from src.security.url_guard import safe_fetch  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=10)
    args = parser.parse_args()

    ledger = EvidenceLedger(settings.evidence_ledger_db)

    def fetch(url: str) -> str:
        return asyncio.run(safe_fetch(url))

    counts = ledger.resolve_pending(fetch, limit=args.limit)
    print(json.dumps({"resolved": counts, "calibration": ledger.calibration()}, indent=2))


if __name__ == "__main__":
    main()
