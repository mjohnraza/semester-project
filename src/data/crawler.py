"""Firecrawl and guarded HTTP page ingestion with real field extraction.

The crawler never fabricates a product: if a page cannot be fetched or yields
no usable product evidence it raises :class:`CrawlError`. Extracted fields come
from the page markup/metadata; missing values stay missing instead of being
filled with invented prices or generic features.

Marketplace storefronts expose their catalog in predictable layouts, so
:class:`ShopifyIngestionParser` and :class:`AmazonIngestionParser` read those
layouts (Shopify product JSON-LD/meta price fields, Amazon ``/dp/<ASIN>``
listings) when a Firecrawl scrape comes back from one of those hosts.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx

from src.config import settings
from src.models.product import (
    DigitalProduct,
    PricingDetail,
    PricingModel,
    ProductCategory,
    RatingSummary,
)
from src.security.url_guard import BlockedURLError, safe_fetch, validate_outbound_url
from src.telemetry.otel_audit import trace_agent_execution

logger = logging.getLogger(__name__)

_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")
_PRICE_RE = re.compile(
    r"\$\s*(\d+(?:\.\d{1,2})?)\s*(?:/|per\s*)?(?:mo(?:nth)?|monthly)",
    re.IGNORECASE,
)
_MONEY_RE = re.compile(r"\$\s?(\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?)")
_LICENSE_PATTERNS = (
    ("MIT", re.compile(r"\bMIT\s+(?:license|licence)\b", re.IGNORECASE)),
    ("Apache-2.0", re.compile(r"\bApache(?:-|\s*)2\.0\b", re.IGNORECASE)),
    ("GPL-3.0", re.compile(r"\bGPL(?:-|\s*)3(?:\.0)?\b", re.IGNORECASE)),
    ("BSD-3-Clause", re.compile(r"\bBSD(?:-|\s*)3(?:-Clause)?\b", re.IGNORECASE)),
    ("AGPL-3.0", re.compile(r"\bAGPL(?:-|\s*)3(?:\.0)?\b", re.IGNORECASE)),
)
_AMAZON_HOST_RE = re.compile(r"(?:^|\.)amazon\.[a-z.]{2,}$", re.IGNORECASE)
_AMAZON_ASIN_RE = re.compile(
    r"/(?:dp|gp/product|gp/aw/d|exec/obidos/asin)/([A-Z0-9]{10})(?:[/?#]|$)",
    re.IGNORECASE,
)
_AMAZON_TITLE_PREFIX_RE = re.compile(r"^\s*Amazon(?:\.[a-z]{2,3})?\s*:\s*", re.IGNORECASE)
_AMAZON_RATING_RE = re.compile(r"([0-5](?:\.\d)?)\s+out of\s+5\s+stars?", re.IGNORECASE)
_AMAZON_REVIEWS_RE = re.compile(r"([\d,]+)\s+(?:global\s+)?ratings?", re.IGNORECASE)
_SHOPIFY_HOST_RE = re.compile(r"(?:^|\.)myshopify\.com$", re.IGNORECASE)
_SHOPIFY_PRODUCT_PATH_RE = re.compile(r"/products/[^/?#]+", re.IGNORECASE)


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


def _section_bullets(markdown: str, headings: str, limit: int = 8) -> List[str]:
    """Collect bullet lines under the first heading matching ``headings``."""
    heading_re = re.compile(r"^\s{0,3}#{1,4}\s*(?:" + headings + r")\s*$", re.IGNORECASE)
    lines = markdown.splitlines()
    for index, line in enumerate(lines):
        if not heading_re.match(line):
            continue
        bullets: List[str] = []
        seen: set[str] = set()
        for candidate in lines[index + 1 :]:
            if re.match(r"^\s{0,3}#{1,4}\s+\S", candidate):
                break
            match = re.match(r"^\s{0,3}(?:[-*+]|\d+\.)\s+(.{3,140})$", candidate)
            if not match:
                continue
            value = _strip_html(match.group(1)).strip(" .;:")
            lowered = value.lower()
            if not value or lowered in seen or lowered.startswith(("http", "[", "!")):
                continue
            seen.add(lowered)
            bullets.append(value[:140])
            if len(bullets) >= limit:
                break
        if bullets:
            return bullets
    return []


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


def _extract_money(text: str) -> Optional[float]:
    """Return the smallest ``$`` amount on the page, or ``None``."""
    amounts: List[float] = []
    for match in _MONEY_RE.finditer(text):
        try:
            amounts.append(float(match.group(1).replace(",", "")))
        except ValueError:  # pragma: no cover - defensive, regex is numeric
            continue
    return min(amounts) if amounts else None


def _metadata_text(metadata: Any, *keys: str) -> Optional[str]:
    if not isinstance(metadata, dict):
        return None
    for key in keys:
        value = metadata.get(key)
        if isinstance(value, str) and value.strip():
            return _strip_html(value).strip()
    return None


def _metadata_amount(metadata: Any, *keys: str) -> Optional[float]:
    if not isinstance(metadata, dict):
        return None
    for key in keys:
        value = metadata.get(key)
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str):
            match = re.search(r"\d+(?:[.,]\d+)?", value)
            if match:
                try:
                    return float(match.group(0).replace(",", ""))
                except ValueError:  # pragma: no cover - defensive
                    continue
    return None


def _metadata_list(metadata: Any, *keys: str) -> List[str]:
    if not isinstance(metadata, dict):
        return []
    for key in keys:
        value = metadata.get(key)
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item).strip()]
        if isinstance(value, str) and value.strip():
            return [part.strip() for part in value.split(",") if part.strip()]
    return []


def _slugify(url: str) -> str:
    path = url.rstrip("/").split("/")[-1] or "product"
    slug = re.sub(r"[^a-z0-9]+", "-", path.lower()).strip("-")
    return slug[:60] or "crawled-product"


@dataclass
class IngestedPageFields:
    """Parsed marketplace fields that override the generic heuristics."""

    source: str
    name: Optional[str] = None
    description: Optional[str] = None
    price: Optional[float] = None
    features: List[str] = field(default_factory=list)
    tags: List[str] = field(default_factory=list)
    category: Optional[ProductCategory] = None
    rating: Optional[RatingSummary] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    limitations: List[str] = field(default_factory=list)


class SourceIngestionParser:
    """Extracts structured hints from one storefront's page layout."""

    source = "page"

    def matches(self, url: str) -> bool:  # pragma: no cover - interface
        raise NotImplementedError

    def parse(
        self,
        url: str,
        markdown: str,
        metadata: Dict[str, Any],
    ) -> IngestedPageFields:  # pragma: no cover - interface
        raise NotImplementedError


class ShopifyIngestionParser(SourceIngestionParser):
    """Reads Shopify product pages (``*.myshopify.com`` or ``/products/<handle>``).

    Shopify exposes price, vendor and currency through ``product:*`` / ``og:*``
    meta tags, so those win over regex guessing on the rendered markdown.
    """

    source = "shopify"

    def matches(self, url: str) -> bool:
        parsed = urlparse(url)
        return bool(
            _SHOPIFY_HOST_RE.search(parsed.netloc)
            or _SHOPIFY_PRODUCT_PATH_RE.search(parsed.path)
        )

    def parse(
        self,
        url: str,
        markdown: str,
        metadata: Dict[str, Any],
    ) -> IngestedPageFields:
        vendor = _metadata_text(metadata, "vendor", "product:vendor", "og:site_name")
        title = (
            _metadata_text(metadata, "title", "og:title", "twitter:title")
            or _first_heading(markdown)
        )
        name = self._clean_title(title, vendor)

        price = _metadata_amount(
            metadata,
            "product:price:amount",
            "og:price:amount",
            "price",
        )
        if price is None:
            price = self._markdown_price(markdown)

        description = (
            _metadata_text(metadata, "description", "og:description", "twitter:description")
            or _first_paragraph(markdown)
        )

        features = _section_bullets(
            markdown,
            r"what'?s included|features|highlights|details|specs",
        ) or _extract_features(markdown)

        tags = _metadata_list(metadata, "product:tag", "tags")
        currency = _metadata_text(metadata, "product:price:currency", "og:price:currency")
        shop = urlparse(url).netloc
        category = self._infer_category(markdown, tags)

        parsed_metadata: Dict[str, Any] = {
            "ingestor": self.source,
            "shop": shop,
        }
        if vendor:
            parsed_metadata["vendor"] = vendor
        if currency:
            parsed_metadata["currency"] = currency.upper()
        if tags:
            parsed_metadata["tags"] = tags

        return IngestedPageFields(
            source=self.source,
            name=name,
            description=description,
            price=price,
            features=features,
            tags=tags,
            category=category,
            metadata=parsed_metadata,
            limitations=[
                "Shopify storefront prices and availability are controlled by the merchant and may change."
            ],
        )

    @staticmethod
    def _clean_title(title: Optional[str], vendor: Optional[str]) -> Optional[str]:
        if not title:
            return None
        cleaned = _strip_html(title).strip()
        if vendor:
            for separator in (" – ", " — ", " | ", " - "):
                suffix = f"{separator}{vendor}"
                if cleaned.endswith(suffix):
                    cleaned = cleaned[: -len(suffix)].strip()
                    break
        return cleaned[:120] or None

    @staticmethod
    def _markdown_price(markdown: str) -> Optional[float]:
        for label in ("sale price", "regular price", "price"):
            match = re.search(
                label + r"\s*[:\-]?\s*\$?\s*(\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?)",
                markdown,
                re.IGNORECASE,
            )
            if match:
                try:
                    return float(match.group(1).replace(",", ""))
                except ValueError:  # pragma: no cover - defensive
                    continue
        return _extract_money(markdown)

    @staticmethod
    def _infer_category(markdown: str, tags: List[str]) -> Optional[ProductCategory]:
        haystack = " ".join([markdown[:50_000], " ".join(tags)]).lower()
        if re.search(r"\b(?:online course|bootcamp|masterclass|video lessons?)\b", haystack):
            return ProductCategory.ONLINE_COURSES
        if re.search(
            r"\b(?:notion|template|preset|spreadsheet|planner|ebook|e-book|"
            r"digital download|svg|font|icon pack|printable)\b",
            haystack,
        ):
            return ProductCategory.DIGITAL_RESOURCES
        return None


class AmazonIngestionParser(SourceIngestionParser):
    """Reads Amazon product detail pages (``/dp/<ASIN>``).

    Search and category pages are deliberately not matched: without an ASIN
    there is no single product to extract, so those fall back to the generic
    page heuristics (which usually refuse the page).
    """

    source = "amazon"

    def matches(self, url: str) -> bool:
        parsed = urlparse(url)
        if not _AMAZON_HOST_RE.search(parsed.netloc):
            return False
        return bool(_AMAZON_ASIN_RE.search(parsed.path))

    def parse(
        self,
        url: str,
        markdown: str,
        metadata: Dict[str, Any],
    ) -> IngestedPageFields:
        parsed_url = urlparse(url)
        asin_match = _AMAZON_ASIN_RE.search(parsed_url.path)
        asin = asin_match.group(1).upper() if asin_match else _metadata_text(metadata, "asin")

        raw_title = (
            _metadata_text(metadata, "title", "og:title")
            or _first_heading(markdown)
        )
        name = self._clean_title(raw_title)

        description = (
            _metadata_text(metadata, "description", "og:description")
            or _first_paragraph(markdown)
        )

        price = _metadata_amount(metadata, "product:price:amount", "price")
        if price is None:
            price = self._markdown_price(markdown)

        features = _section_bullets(
            markdown,
            r"about this item|features|product features|key features",
        ) or _extract_features(markdown)

        rating = self._parse_rating(markdown, metadata)
        category = self._infer_category("\n".join(filter(None, (raw_title, description, markdown))))

        parsed_metadata: Dict[str, Any] = {
            "ingestor": self.source,
            "marketplace": parsed_url.netloc,
        }
        if asin:
            parsed_metadata["asin"] = asin
        currency = _metadata_text(metadata, "product:price:currency")
        if currency:
            parsed_metadata["currency"] = currency.upper()

        return IngestedPageFields(
            source=self.source,
            name=name,
            description=description,
            price=price,
            features=features,
            category=category,
            rating=rating,
            metadata=parsed_metadata,
            limitations=[
                "Amazon listing prices, sellers and availability can change; verify digital delivery and licensing."
            ],
        )

    @staticmethod
    def _clean_title(title: Optional[str]) -> Optional[str]:
        if not title:
            return None
        cleaned = _AMAZON_TITLE_PREFIX_RE.sub("", _strip_html(title)).strip()
        # Amazon titles append author/category segments: "Title : Author: Kindle Store".
        if " : " in cleaned:
            cleaned = cleaned.split(" : ", 1)[0].strip()
        return cleaned[:120] or None

    @staticmethod
    def _markdown_price(markdown: str) -> Optional[float]:
        labelled = re.search(
            r"(?:buy new|list price|price)\s*[:\-]?\s*\$?\s*(\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?)",
            markdown,
            re.IGNORECASE,
        )
        if labelled:
            try:
                return float(labelled.group(1).replace(",", ""))
            except ValueError:  # pragma: no cover - defensive
                pass
        return _extract_money(markdown)

    @staticmethod
    def _parse_rating(markdown: str, metadata: Dict[str, Any]) -> Optional[RatingSummary]:
        rating_match = _AMAZON_RATING_RE.search(markdown)
        reviews_match = _AMAZON_REVIEWS_RE.search(markdown)
        if not rating_match or not reviews_match:
            return None
        try:
            average = float(rating_match.group(1))
            count = int(reviews_match.group(1).replace(",", ""))
        except ValueError:  # pragma: no cover - defensive
            return None
        return RatingSummary(average_rating=average, review_count=count, source="Amazon")

    @staticmethod
    def _infer_category(markdown: str) -> Optional[ProductCategory]:
        haystack = markdown[:50_000].lower()
        if re.search(r"\b(?:online course|video course|masterclass)\b", haystack):
            return ProductCategory.ONLINE_COURSES
        if re.search(
            r"\b(?:kindle|ebook|e-book|audiobook|digital download|software license|"
            r"template|printable|course materials?)\b",
            haystack,
        ):
            return ProductCategory.DIGITAL_RESOURCES
        return None


SOURCE_INGESTION_PARSERS: tuple[SourceIngestionParser, ...] = (
    ShopifyIngestionParser(),
    AmazonIngestionParser(),
)


class WebDataCrawler:
    """Asynchronous crawler using Firecrawl or a guarded HTTP fetch."""

    def __init__(
        self,
        firecrawl_key: Optional[str] = None,
        parsers: Optional[tuple[SourceIngestionParser, ...]] = None,
    ):
        self.firecrawl_key = firecrawl_key or settings.firecrawl_api_key
        self.parsers = parsers if parsers is not None else SOURCE_INGESTION_PARSERS

    def parser_for(self, url: str) -> Optional[SourceIngestionParser]:
        """Return the marketplace parser that understands ``url``, if any."""
        for parser in self.parsers:
            if parser.matches(url):
                return parser
        return None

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

        parser = self.parser_for(url)
        logger.info(
            "Fetching product page: %s (%s ingestor)",
            url,
            parser.source if parser else "generic",
        )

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
                            "ingestor": parser.source if parser else "generic",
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
            "ingestor": parser.source if parser else "generic",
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
        parser = self.parser_for(url)
        parsed = parser.parse(url, text, metadata) if parser else None

        name = (
            (parsed.name if parsed and parsed.name else None)
            or (metadata.get("title") if isinstance(metadata, dict) else None)
            or raw_data.get("title")
            or _first_heading(text)
        )
        name = _strip_html(str(name)) if name else None
        if not name or len(name) < 2:
            raise CrawlError(f"Could not determine a product name from {url}.")

        description = (
            (parsed.description if parsed and parsed.description else None)
            or (metadata.get("description") if isinstance(metadata, dict) else None)
            or raw_data.get("title")
            or _first_paragraph(text)
            or _strip_html(text)[:300]
        )
        description = _strip_html(str(description))[:300]
        if not description:
            description = name

        price = parsed.price if parsed and parsed.price is not None else _extract_price(text)
        features = parsed.features if parsed and parsed.features else _extract_features(text)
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

        category = (
            parsed.category
            if parsed and parsed.category
            else _infer_category(text, seed_category)
        )

        product_id = _slugify(url)
        if not product_id or product_id in {"product", "crawled-product"}:
            product_id = f"crawled-{abs(hash(url)) % 100000}"

        product_metadata: Dict[str, Any] = {"extraction": "page_markdown_heuristics"}
        if parsed:
            product_metadata["extraction"] = f"{parsed.source}_page_layout"
            product_metadata.update(parsed.metadata)

        limitations = ["Pricing and features are extracted from the page and may change."]
        if parsed:
            limitations.extend(parsed.limitations)

        return DigitalProduct(
            id=product_id,
            name=name[:120],
            tagline=description[:140],
            category=category,
            description=description,
            features=features,
            pricing=PricingDetail(
                model=pricing_model,
                starting_price_usd_monthly=price,
                free_tier_available=free_tier or price == 0.0,
            ),
            license=license_name,
            limitations=limitations,
            source_url=url,
            provenance_source=str(raw_data.get("source") or "http_fetch"),
            verified=True,
            rating_summary=parsed.rating if parsed else None,
            tags=parsed.tags if parsed else [],
            metadata=product_metadata,
        )


crawler = WebDataCrawler()
