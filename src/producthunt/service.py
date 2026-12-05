"""Product Hunt leaderboard service."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from src.producthunt.client import producthunt_client

logger = logging.getLogger(__name__)


class ProductHuntService:
    async def leaderboard(self, date: Optional[str] = None) -> Dict[str, Any]:
        """Fetch Product Hunt's official daily leaderboard."""
        args: Dict[str, Any] = {}
        if date:
            args["date"] = date
        try:
            payload = await producthunt_client.call_tool("get_product_leaderboard", args)
        except Exception as exc:  # noqa: BLE001 - surface as a structured error
            logger.warning("Product Hunt leaderboard fetch failed: %s", exc)
            return {"ok": False, "error": str(exc), "items": []}

        data = (payload.get("data") if isinstance(payload, dict) else None) or {}
        period = data.get("period") or {}
        raw = data.get("results") or []

        items: List[Dict[str, Any]] = []
        for entry in raw:
            launch = (entry.get("launches") or [{}])[0] if isinstance(entry.get("launches"), list) else {}
            items.append(
                {
                    "rank": launch.get("daily_rank") or launch.get("rank"),
                    "name": entry.get("name"),
                    "slug": entry.get("slug"),
                    "tagline": entry.get("tagline"),
                    "points": launch.get("points") or entry.get("top_launch_points"),
                    "url": entry.get("url"),
                    "website_url": entry.get("website_url"),
                    "thumbnail_url": entry.get("thumbnail_url"),
                    "categories": [c.get("name") for c in (entry.get("categories") or []) if isinstance(c, dict)],
                    "has_mcp_server": bool(entry.get("has_mcp_server")),
                    "open_source": bool(entry.get("open_source")),
                    "makers": [m.get("name") for m in (entry.get("makers") or []) if isinstance(m, dict)],
                }
            )

        # Fall back to the plain-text ranking if structured data is missing.
        if not items:
            text = ""
            for block in payload.get("content") or []:
                if isinstance(block, dict) and isinstance(block.get("text"), str):
                    text += block["text"] + "\n"
            # nothing more to parse; return raw text
            return {"ok": True, "period": period, "items": [], "raw": text.strip()}

        return {
            "ok": True,
            "period": {
                "date": period.get("date"),
                "launched_after": period.get("launched_after"),
                "launched_before": period.get("launched_before"),
            },
            "count": len(items),
            "items": items,
        }


producthunt_service = ProductHuntService()