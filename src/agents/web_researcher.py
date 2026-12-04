"""Web Research Agent coordinating live web search, Firecrawl, and Playwright MCP tools."""
import asyncio
import html
import logging
import re
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, unquote, urlparse

import httpx

from src.agents.ai_runtime import ResearchAdvisor
from src.agents.base import BaseAgent
from src.agents.state import AgentState
from src.config import settings
from src.data.crawler import crawler
from src.data.loader import catalog
from src.optimization.tool_guard import (
    RepeatedToolCallError,
    ToolOutputInvalidError,
    tool_guard,
)
from src.models.product import (
    DigitalProduct,
    PricingDetail,
    PricingModel,
    ProductCategory,
    ProductReview,
    RatingSummary,
)
from src.telemetry.otel_audit import trace_agent_execution

logger = logging.getLogger(__name__)


class _DuckDuckGoHTMLParser(HTMLParser):
    """Minimal HTML parser extracting result titles, URLs, and snippets from DuckDuckGo HTML."""

    def __init__(self) -> None:
        super().__init__()
        self.results: List[Dict[str, str]] = []
        self._in_title = False
        self._in_snippet = False
        self._current_title: List[str] = []
        self._current_snippet: List[str] = []
        self._current_url: str = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        cls = attr_map.get("class") or ""
        if tag == "a" and "result__a" in cls:
            self._in_title = True
            self._current_title = []
            self._current_url = attr_map.get("href") or ""
        elif tag in {"a", "div", "span"} and "result__snippet" in cls:
            self._in_snippet = True
            self._current_snippet = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._in_title:
            self._in_title = False
        elif self._in_snippet and tag in {"a", "div", "span"}:
            self._in_snippet = False
            title = html.unescape("".join(self._current_title)).strip()
            snippet = html.unescape("".join(self._current_snippet)).strip()
            url = _clean_ddg_url(self._current_url)
            if title and url.startswith("http"):
                self.results.append({"title": title, "url": url, "snippet": snippet})
            self._current_title = []
            self._current_snippet = []
            self._current_url = ""

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._current_title.append(data)
        elif self._in_snippet:
            self._current_snippet.append(data)


def _clean_ddg_url(raw_url: str) -> str:
    if raw_url.startswith("//"):
        raw_url = "https:" + raw_url
    parsed = urlparse(raw_url)
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        uddg = parse_qs(parsed.query).get("uddg")
        if uddg:
            return unquote(uddg[0])
    return raw_url


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:48] or "web-product"


_NON_PRODUCT_DOMAINS = {
    "merriam-webster.com",
    "dictionary.com",
    "vocabulary.com",
    "thesaurus.com",
    "cambridge.org",
    "oxfordlearnersdictionaries.com",
    "collinsdictionary.com",
    "wiktionary.org",
    "wikipedia.org",
    "britannica.com",
    "urbandictionary.com",
}

_PRODUCT_INTENT_HINTS = (
    "software",
    "tool",
    "tools",
    "app",
    "apps",
    "platform",
    "saas",
    "api",
    "database",
    "course",
    "framework",
    "library",
    "sdk",
    "ide",
    "ai",
)


def _is_non_product_result(title: str, url: str) -> bool:
    domain = urlparse(url).netloc.lower().replace("www.", "")
    if any(domain == blocked or domain.endswith("." + blocked) for blocked in _NON_PRODUCT_DOMAINS):
        return True
    lower_title = title.lower()
    return "definition & meaning" in lower_title or "meaning in english" in lower_title


def _extract_rating_signals(snippet: str, domain: str) -> tuple[RatingSummary | None, List[ProductReview]]:
    """Extract rating or review snippets from live web text if present."""
    match = re.search(r"(\d(?:\.\d)?)\s*(?:/\s*5|out of 5|stars?)", snippet, re.IGNORECASE)
    if not match:
        return None, []
    try:
        rating_val = float(match.group(1))
    except ValueError:
        return None, []
    if not (1.0 <= rating_val <= 5.0):
        return None, []

    count_match = re.search(r"([\d,]+)\s*(?:reviews?|ratings?)", snippet, re.IGNORECASE)
    count = int(count_match.group(1).replace(",", "")) if count_match else 1
    summary = RatingSummary(average_rating=round(rating_val, 1), review_count=count, source=domain)
    review = ProductReview(
        author="Search result snippet",
        role="Unverified listing",
        rating=round(rating_val, 1),
        comment=snippet[:240],
        source=domain,
    )
    return summary, [review]


class WebResearchAgent(BaseAgent):
    """Conducts live web search to discover real digital products and extract evidence."""

    def __init__(self, research_advisor: Optional[ResearchAdvisor] = None):
        super().__init__(name="WebResearcher", role="Discover digital products via live web search")
        self.research_advisor = (
            research_advisor if research_advisor is not None else ResearchAdvisor()
        )

    async def _search_web_products(self, query_text: str, limit: int = 8) -> List[Dict[str, str]]:
        """Search through the tool guard so repeat calls are cached and bounded."""

        async def _run() -> List[Dict[str, str]]:
            return await self._search_web_products_uncached(query_text, limit)

        try:
            return await tool_guard.run_async(
                "web_search",
                {"query": query_text, "limit": limit},
                _run,
                validator=lambda result: isinstance(result, list),
            )
        except (RepeatedToolCallError, ToolOutputInvalidError) as exc:
            logger.warning("Web search tool guard rejected call: %s", exc)
            return []

    async def search(self, query_text: str, limit: int = 6) -> List[Dict[str, str]]:
        """Public entry point for features that need live web results.

        Shares the same tool guard and cache as discovery, so a chat tool cannot
        hammer the web with a query discovery just made.
        """
        return await self._search_web_products(query_text, limit)

    async def _search_web_products_uncached(
        self, query_text: str, limit: int = 8
    ) -> List[Dict[str, str]]:
        # 1. Prefer Firecrawl search API if configured
        if settings.firecrawl_api_key:
            try:
                async with httpx.AsyncClient(timeout=8.0) as client:
                    resp = await client.post(
                        "https://api.firecrawl.dev/v1/search",
                        headers={"Authorization": f"Bearer {settings.firecrawl_api_key}"},
                        json={"query": query_text, "limit": limit},
                    )
                    if resp.status_code == 200:
                        items = resp.json().get("data", [])
                        return [
                            {
                                "title": item.get("title", ""),
                                "url": item.get("url", ""),
                                "snippet": item.get("description") or item.get("markdown", "")[:260],
                            }
                            for item in items
                            if item.get("url")
                        ]
            except Exception as exc:
                logger.warning("Firecrawl search failed, falling back to DuckDuckGo: %s", exc)

        # 2. Live DuckDuckGo HTML search (no API key required)
        try:
            async with httpx.AsyncClient(follow_redirects=True, timeout=6.0) as client:
                resp = await client.post(
                    "https://html.duckduckgo.com/html/",
                    data={"q": query_text},
                    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
                )
                if resp.status_code == 200:
                    parser = _DuckDuckGoHTMLParser()
                    parser.feed(resp.text)
                    return parser.results[:limit]
        except Exception as exc:
            logger.warning("Live web search failed (using catalog fallback): %s", exc)

        return []

    @staticmethod
    def _build_web_product(item: Dict[str, str], state: AgentState) -> DigitalProduct:
        title = item["title"].split(" - ")[0].split(" | ")[0].strip() or item["title"]
        url = item["url"]
        snippet = item.get("snippet") or f"Discovered live on the web for: {state.query.raw_query}"
        lower_blob = f"{title} {snippet} {url}".lower()

        is_oss = (
            "github.com" in lower_blob
            or "open source" in lower_blob
            or "open-source" in lower_blob
            or "apache" in lower_blob
            or "mit license" in lower_blob
        )
        is_free = "free" in lower_blob or is_oss or state.query.max_monthly_budget == 0

        pricing_model = (
            PricingModel.OPEN_SOURCE
            if is_oss
            else (PricingModel.FREE if "100% free" in lower_blob else PricingModel.FREEMIUM)
        )
        category = state.query.category or ProductCategory.AI_TOOLS
        domain = urlparse(url).netloc.replace("www.", "")
        rating_summary, extracted_reviews = _extract_rating_signals(snippet, domain)

        return DigitalProduct(
            id=f"web-{_slugify(title)}-{abs(hash(url)) % 10000}",
            name=title[:80],
            tagline=snippet[:140] if snippet else f"Verified via {domain}",
            category=category,
            description=snippet,
            features=[
                "Live Web Discovery",
                f"Official Domain: {domain}",
                "Open Source" if is_oss else "Cloud / Web Product",
            ],
            pricing=PricingDetail(
                model=pricing_model,
                starting_price_usd_monthly=0.0 if is_free else None,
                free_tier_available=is_free,
            ),
            license="Open Source" if is_oss else "Proprietary / SaaS",
            limitations=["Live web result — verify current pricing tiers on vendor site"],
            source_url=url,
            tags=[t for t in [domain, "live-web", "open-source" if is_oss else "saas"] if t],
            technical_stack=list(state.query.preferred_tech_stack),
            popularity_score=0.85,
            # Snippet-derived records are leads, not verified product data.
            verified=False,
            provenance_source="live_web_search_snippet",
            rating_summary=rating_summary,
            reviews=extracted_reviews,
            metadata={"evidence": "search_result_snippet"},
        )

    async def _fetch_direct_url(self, url: str) -> Dict[str, Any]:
        """Fetch and extract one URL through the tool guard."""

        async def _run() -> Dict[str, Any]:
            scraped_info = await crawler.scrape_url(url)
            product = await crawler.extract_product_schema(scraped_info)
            return {"scraped": scraped_info, "product": product}

        return await tool_guard.run_async(
            "fetch_url",
            {"url": url},
            _run,
            validator=lambda result: isinstance(result, dict) and result.get("product") is not None,
        )

    async def _research_direct_urls(self, state: AgentState, query_text: str) -> None:
        """Turn explicitly supplied URLs into grounded product candidates.

        Server-side fetches only happen when the run allows them. Independent
        URLs are fetched concurrently, and each fetch is cached/guarded so a
        repeated URL does not cause a second network call.
        """
        urls: List[str] = []
        for word in query_text.split():
            word = word.strip("'\"),.;]}>")
            if word.startswith(("http://", "https://")) and word not in urls:
                urls.append(word)
        if not urls:
            return
        if not state.url_fetch_allowed:
            state.audit_notes.append(
                "WebResearcher skipped direct URL fetching: not allowed for this run."
            )
            return

        results = await asyncio.gather(
            *(self._fetch_direct_url(url) for url in urls), return_exceptions=True
        )
        for url, result in zip(urls, results):
            if isinstance(result, Exception):
                logger.warning("Direct URL research failed for %s: %s", url, result)
                state.audit_notes.append(f"WebResearcher could not fetch {url}: {result}")
                continue
            product = result["product"]
            state.crawled_evidence.append(
                {**result["scraped"], "product": product, "source": "direct_url_fetch"}
            )
            state.audit_notes.append(
                f"WebResearcher fetched and extracted product '{product.name}' from {url}."
            )

    @trace_agent_execution(agent_name="WebResearcher", event_type="web_research")
    async def process(self, state: AgentState) -> AgentState:
        query_text = state.query.raw_query

        if state.query.include_web_search:
            await self._research_direct_urls(state, query_text)

        if state.query.include_web_search and settings.web_search_enabled:
            search_query = query_text.strip()
            lower_q = search_query.lower()
            if not any(hint in lower_q for hint in _PRODUCT_INTENT_HINTS):
                category_hint = state.query.category.value if state.query.category else "software app tool"
                search_query = f"{search_query} {category_hint}"
            if state.query.must_have_open_source and "open source" not in lower_q:
                search_query += " open source"

            # PydanticAI decides whether live research can add information and may
            # propose up to two focused queries. The deterministic query always runs
            # unless the advisor explicitly says the catalog is sufficient.
            plan = await self.research_advisor.advise(
                query_text,
                len(catalog.get_all()),
                bool(state.query.include_web_search),
                state.trace_id,
            )
            queries = [search_query]
            if plan is not None:
                if not plan.should_research:
                    state.audit_notes.append(
                        "WebResearcher skipped live search: "
                        f"{plan.reason or 'advisor judged the indexed catalog sufficient'}."
                    )
                    return state
                for candidate_query in plan.queries[:2]:
                    cleaned_query = " ".join(candidate_query.split())[:180]
                    if len(cleaned_query) >= 3 and cleaned_query.casefold() not in {
                        query.casefold() for query in queries
                    }:
                        queries.append(cleaned_query)

            collected: List[Dict[str, str]] = []
            seen_urls: set[str] = set()
            for search_phrase in queries:
                for result in await self._search_web_products(search_phrase, limit=10):
                    url = result.get("url", "")
                    if not url or url in seen_urls:
                        continue
                    seen_urls.add(url)
                    collected.append(result)

            filtered_results = [
                res for res in collected
                if not _is_non_product_result(res.get("title", ""), res.get("url", ""))
            ][:8]
            for res in filtered_results:
                prod = self._build_web_product(res, state)
                state.crawled_evidence.append({"product": prod, "url": res["url"], "source": "live_web_search"})
            state.audit_notes.append(f"WebResearcher discovered {len(filtered_results)} live web product results.")
        elif state.query.include_web_search:
            state.audit_notes.append("WebResearcher: live web search disabled by configuration; using indexed catalog.")
        else:
            state.audit_notes.append("WebResearcher: Live web search disabled; using indexed catalog.")

        return state
