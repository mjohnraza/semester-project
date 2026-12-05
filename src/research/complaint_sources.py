"""First-person complaint channels.

Search results for a persona are mostly advice blogs, which describe pain in
the third person ("clients are busy, invoices get lost"). The people who feel
that pain write it in the first person, and they write it in places that
expose a public, keyless API:

* **Hacker News** (Algolia) — comments, where founders say "invoicing was
  always such a pain".
* **Stack Exchange** (api.stackexchange.com) — questions on the *freelancing*
  site, written by the person in the situation.

GitHub issue search and the *workplace* Stack Exchange site were dropped: in
practice they returned changelogs, Portuguese release notes and employees
complaining about their employer, which is a different customer entirely.
Every channel returns the page's own text plus a link, so a quote can always be
traced back, and a dead channel returns nothing rather than failing the draft.
"""
from __future__ import annotations

import asyncio
import html
import logging
import re
from typing import Any, Dict, List, Optional

import httpx

logger = logging.getLogger(__name__)

TAG_RE = re.compile(r"<[^>]+>")
WHITESPACE_RE = re.compile(r"\s+")

_HEADERS = {"User-Agent": "AgenticStudio/1.0 (+customer research)"}
_USER_AGENT_GITHUB = {"Accept": "application/vnd.github+json", "User-Agent": "AgenticStudio/1.0"}


def _text(raw: str) -> str:
    """Plain text from an API body that may still carry HTML."""
    return WHITESPACE_RE.sub(" ", TAG_RE.sub(" ", html.unescape(raw or ""))).strip()


async def _get_json(
    url: str, params: Dict[str, Any], headers: Optional[Dict[str, str]] = None, timeout: float = 8.0
) -> Any:
    """One JSON GET; tests monkeypatch this instead of the network."""
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        response = await client.get(url, params=params, headers=headers or _HEADERS)
        response.raise_for_status()
        return response.json()


async def search_hackernews(query: str, limit: int = 4) -> List[Dict[str, str]]:
    """Comments that match the query, quoted from the thread."""
    try:
        payload = await _get_json(
            "https://hn.algolia.com/api/v1/search",
            {"query": query, "tags": "comment", "hitsPerPage": max(1, limit)},
        )
    except Exception as exc:  # noqa: BLE001 - a dead channel is not a failure
        logger.info("Hacker News complaint search failed: %s", exc)
        return []

    found: List[Dict[str, str]] = []
    for hit in payload.get("hits") or []:
        body = _text(hit.get("comment_text") or "")
        object_id = hit.get("objectID")
        if not body or not object_id:
            continue
        found.append(
            {
                "title": _text(hit.get("story_title") or "Hacker News comment")[:200],
                "url": f"https://news.ycombinator.com/item?id={object_id}",
                "snippet": body[:400],
                "text": body,
                "source": "news.ycombinator.com",
                "method": "hn_comment",
            }
        )
    return found


async def search_stackexchange(query: str, limit: int = 4) -> List[Dict[str, str]]:
    """Questions asked by the person living the problem."""
    found: List[Dict[str, str]] = []
    for site in ("freelancing",):
        try:
            payload = await _get_json(
                "https://api.stackexchange.com/2.3/search/advanced",
                {
                    "order": "desc",
                    "sort": "relevance",
                    "q": query,
                    "site": site,
                    "filter": "withbody",
                    "pagesize": max(1, limit),
                },
            )
        except Exception as exc:  # noqa: BLE001
            logger.info("Stack Exchange complaint search failed on %s: %s", site, exc)
            continue
        for item in payload.get("items") or []:
            body = _text(item.get("body") or "")
            link = item.get("link")
            if not body or not link:
                continue
            found.append(
                {
                    "title": _text(item.get("title") or "Stack Exchange question")[:200],
                    "url": link,
                    "snippet": body[:400],
                    "text": body,
                    "source": f"{site}.stackexchange.com",
                    "method": "stackexchange_question",
                }
            )
        if len(found) >= limit:
            break
    return found[:limit]


async def search_github_issues(query: str, limit: int = 3) -> List[Dict[str, str]]:
    """Issue reports, where users describe the workflow that hurts."""
    try:
        payload = await _get_json(
            "https://api.github.com/search/issues",
            {"q": f"{query} in:body", "per_page": max(1, limit), "sort": "relevance"},
            headers=_USER_AGENT_GITHUB,
        )
    except Exception as exc:  # noqa: BLE001 - unauthenticated search is rate limited
        logger.info("GitHub issue complaint search failed: %s", exc)
        return []

    found: List[Dict[str, str]] = []
    for item in payload.get("items") or []:
        body = _text(item.get("body") or "")
        link = item.get("html_url")
        if not body or not link:
            continue
        found.append(
            {
                "title": _text(item.get("title") or "GitHub issue")[:200],
                "url": link,
                "snippet": body[:400],
                "text": body,
                "source": "github.com",
                "method": "github_issue",
            }
        )
    return found


async def search_complaints(query: str, limit: int = 4) -> List[Dict[str, str]]:
    """All first-person channels for one query, in parallel."""
    channels = (
        search_hackernews(query, limit),
        search_stackexchange(query, limit),
    )
    results = await asyncio.gather(*channels, return_exceptions=True)
    found: List[Dict[str, str]] = []
    seen: set[str] = set()
    for result in results:
        if isinstance(result, Exception):
            logger.info("Complaint channel failed: %s", result)
            continue
        for item in result:
            if item["url"] in seen:
                continue
            seen.add(item["url"])
            found.append(item)
    return found
