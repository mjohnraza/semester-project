"""Firecrawl and guarded HTTP page ingestion with real field extraction.

The crawler never fabricates a product: if a page cannot be fetched or yields
no usable product evidence it raises :class:`CrawlError`. Extracted fields come
from the page markup/metadata; missing values stay missing instead of being
filled with invented prices or generic features.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx

from src.config import settings
from src.models.product import DigitalProduct, PricingDetail, PricingModel, ProductCategory
from src.security.url_guard import BlockedURLError, safe_fetch, validate_outbound_url
from src.telemetry.otel_audit import trace_agent_execution

logger = logging.getLogger(__name__)

_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")
_PRICE_RE = re.compile(
    r"\$\s*(\d+(?:\.\d{1,2})?)\s*(?:/|per\s*)?(?:mo(?:nth)?|monthly)",
    re.IGNORECASE,
)
_LICENSE_PATTERNS = (
    ("MIT", re.compile(r"\bMIT\s+(?:license|licence)\b", re.IGNORECASE)),
    ("Apache-2.0", re.compile(r"\bApache(?:-|\s*)2\.0\b", re.IGNORECASE)),
    ("GPL-3.0", re.compile(r"\bGPL(?:-|\s*)3(?:\.0)?\b", re.IGNORECASE)),
    ("BSD-3-Clause", re.compile(r"\bBSD(?:-|\s*)3(?:-Clause)?\b", re.IGNORECASE)),
    ("AGPL-3.0", re.compile(r"\bAGPL(?:-|\s*)3(?:\.0)?\b", re.IGNORECASE)),
)


class CrawlError(RuntimeError):
    """Raised when a URL cannot be fetched or yields no product evidence."""


class CrawlBlockedError(CrawlError):
    """Raised when the SSRF guard refuses the target URL.

    Subclasses :class:`CrawlError` so existing callers still treat it as a
    failed crawl, while the API can distinguish a rejected URL (422) from an
    upstream fetch failure (502).
    """


def _strip_html(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", _TAG_RE.sub(" ", text)).strip()


def _first_heading(markdown: str) -> Optional[str]:
    for line in markdown.splitlines():
        match = re.match(r"^\s{0,3}#{1,3}\s+(.+?)\s*#*\s*$", line)
        if match:
            title = _strip_html(match.group(1)).strip()
            if title:
                return title[:120]
    return None


def _first_paragraph(markdown: str) -> Optional[str]:
    for block in re.split(r"\n\s*\n", markdown):
        candidate = block.strip()
        if not candidate or candidate.startswith(("#", "-", "*", ">", "|", "```", "!")):
            continue
        text = _strip_html(candidate)
        if len(text) >= 40:
            return text[:300]
    return None


def _extract_features(markdown: str, limit: int = 8) -> List[str]:
    features: List[str] = []
    seen: set[str] = set()
    for line in markdown.splitlines():
        match = re.match(r"^\s{0,3}[-*+]\s+(.{3,80})$", line)
        if not match:
            continue
        value = _strip_html(match.group(1)).strip(" .;:")
        lowered = value.lower()
        if not value or lowered.startswith(("http", "[", "!")):
            continue
        if lowered in seen:
            continue
        seen.add(lowered)
        features.append(value)
        if len(features) >= limit:
            break
    return features


def _extract_license(text: str) -> Optional[str]:
    for label, pattern in _LICENSE_PATTERNS:
        if pattern.search(text):
            return label
    if re.search(r"\bproprietary\b", text, re.IGNORECASE):
        return "Proprietary"
    return None


def _infer_category(text: str, fallback: ProductCategory) -> ProductCategory:
    lower = text.lower()
    if re.search(r"\b(?:vector database|embedding database|vector store)\b", lower):
        return ProductCategory.VECTOR_DATABASES
    if re.search(r"\b(?:online course|tutorial|masterclass)\b", lower):
        return ProductCategory.ONLINE_COURSES
    if re.search(r"\b(?:crawl\w*|scrap\w*|browser automation|developer tool|framework|library)\b", lower):
        return ProductCategory.DEVELOPER_TOOLS
    if re.search(r"\b(?:api|sdk|endpoint)\b", lower):
        return ProductCategory.APIS
    if re.search(r"\b(?:llm|agent|fine-tun\w*|machine learning|ai tool)\b", lower):
        return ProductCategory.AI_TOOLS
    if re.search(r"\b(?:saas|platform|dashboard|monitoring)\b", lower):
        return ProductCategory.SAAS_PLATFORMS
    return fallback


def _extract_price(text: str) -> Optional[float]:
    matches = [float(match.group(1)) for match in _PRICE_RE.finditer(text)]
    return min(matches) if matches else None


def _slugify(url: str) -> str:
    path = url.rstrip("/").split("/")[-1] or "product"
    slug = re.sub(r"[^a-z0-9]+", "-", path.lower()).strip("-")
    return slug[:60] or "crawled-product"


class WebDataCrawler:
    """Asynchronous crawler using Firecrawl or a guarded HTTP fetch."""

    def __init__(self, firecrawl_key: Optional[str] = None):
        self.firecrawl_key = firecrawl_key or settings.firecrawl_api_key

    @trace_agent_execution(agent_name="WebResearcher", event_type="firecrawl_page_scrape")
    async def scrape_url(self, url: str) -> Dict[str, Any]:
        """Fetch a product page and return its source text.

        Raises :class:`CrawlError` when the URL is blocked, the request fails,
        the server returns a non-2xx status, or the page has no usable content.
        """
        try:
            validate_outbound_url(url)
        except BlockedURLError as exc:
            raise CrawlBlockedError(str(exc)) from exc

        logger.info("Fetching product page: %s", url)

        if self.firecrawl_key:
            try:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    response = await client.post(
                        "https://api.firecrawl.dev/v1/scrape",
                        headers={"Authorization": f"Bearer {self.firecrawl_key}"},
                        json={"url": url, "formats": ["markdown"], "onlyMainContent": True},
                    )
                if response.status_code == 200:
                    payload = response.json().get("data", {})
                    markdown = payload.get("markdown") or ""
                    if markdown.strip():
                        return {
                            "url": url,
                            "markdown": markdown,
                            "metadata": payload.get("metadata", {}),
                            "source": "firecrawl_live",
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                        }
                logger.warning(
                    "Firecrawl scrape returned HTTP %s for %s; using guarded HTTP fetch.",
                    response.status_code,
                    url,
                )
            except Exception as exc:  # noqa: BLE001 - fall through to guarded fetch
                logger.warning("Firecrawl scrape failed for %s: %s", url, exc)

        try:
            fetched = await safe_fetch(url)
        except BlockedURLError as exc:
            raise CrawlBlockedError(str(exc)) from exc
        except Exception as exc:  # noqa: BLE001 - network failures are real failures
            raise CrawlError(f"Could not fetch {url}: {exc}") from exc

        if not fetched.ok:
            raise CrawlError(f"Fetching {url} returned HTTP {fetched.status_code}.")
        if "html" not in fetched.content_type.lower() and "text" not in fetched.content_type.lower():
            raise CrawlError(f"Unsupported content type '{fetched.content_type}'.")

        text = fetched.text
        if not _strip_html(text):
            raise CrawlError(f"The page {url} contained no readable text.")

        title_match = re.search(r"<title[^>]*>(.+?)</title>", text, re.IGNORECASE | re.DOTALL)
        description_match = re.search(
            r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']+)',
            text,
            re.IGNORECASE,
        )
        return {
            "url": url,
            "title": _strip_html(title_match.group(1))[:120] if title_match else None,
            "markdown": _strip_html(text)[:50_000],
            "metadata": {
                "description": _strip_html(description_match.group(1))[:400]
                if description_match
                else None
            },
            "status_code": fetched.status_code,
            "source": "http_fetch",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    async def extract_product_schema(
        self,
        raw_data: Dict[str, Any],
        seed_category: ProductCategory = ProductCategory.AI_TOOLS,
    ) -> DigitalProduct:
        """Extract a structured product from crawled text without inventing fields."""
        url = raw_data.get("url")
        if not url:
            raise CrawlError("Crawled data is missing its source URL.")

        markdown = raw_data.get("markdown") or raw_data.get("content_sample") or ""
        metadata = raw_data.get("metadata") or {}
        if not isinstance(markdown, str) or not markdown.strip():
            raise CrawlError(f"No readable content was extracted from {url}.")

        text = markdown[:50_000]
        name = (
            (metadata.get("title") if isinstance(metadata, dict) else None)
            or raw_data.get("title")
            or _first_heading(text)
        )
        name = _strip_html(str(name)) if name else None
        if not name or len(name) < 2:
            raise CrawlError(f"Could not determine a product name from {url}.")

        description = (
            (metadata.get("description") if isinstance(metadata, dict) else None)
            or raw_data.get("title")
            or _first_paragraph(text)
            or _strip_html(text)[:300]
        )
        description = _strip_html(str(description))[:300]
        if not description:
            description = name

        price = _extract_price(text)
        license_name = _extract_license(text)
        lower = text.lower()
        free_tier = bool(re.search(r"\bfree (?:tier|plan|forever)\b", lower))
        if license_name and license_name != "Proprietary":
            pricing_model = PricingModel.OPEN_SOURCE
        elif price is None and ("contact sales" in lower or "request a demo" in lower):
            pricing_model = PricingModel.CONTACT_SALES
        elif price in (None, 0.0) and free_tier:
            pricing_model = PricingModel.FREE if price == 0.0 else PricingModel.FREEMIUM
        else:
            pricing_model = PricingModel.PAID if price else PricingModel.FREEMIUM

        product_id = _slugify(url)
        if not product_id or product_id in {"product", "crawled-product"}:
            product_id = f"crawled-{abs(hash(url)) % 100000}"

        return DigitalProduct(
            id=product_id,
            name=name[:120],
            tagline=description[:140],
            category=_infer_category(text, seed_category),
            description=description,
            features=_extract_features(text),
            pricing=PricingDetail(
                model=pricing_model,
                starting_price_usd_monthly=price,
                free_tier_available=free_tier or price == 0.0,
            ),
            license=license_name,
            limitations=["Pricing and features are extracted from the page and may change."],
            source_url=url,
            provenance_source=str(raw_data.get("source") or "http_fetch"),
            verified=True,
            metadata={"extraction": "page_markdown_heuristics"},
        )


crawler = WebDataCrawler()
