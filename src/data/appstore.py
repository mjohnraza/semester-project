"""App Store market data from Apple's public storefront endpoints.

Every request goes through one HTTP layer with a desktop Safari user agent, a
15 second timeout, no caching, and quadratic retries for network/5xx errors.
403/429 raise :class:`BlockedError` and slow the shared :class:`Pacer` down.

Rank comes only from the App Store's own search endpoint. ``itunes.apple.com``
search is used for the "find an app by name" picker, never for rank.

The storefront table was verified against Apple's live search response
(``meta.storefront.cc`` / ``meta.language.tag``); see
``tests/fixtures/appstore/storefront_verification.json`` and
``scripts/record_appstore_fixtures.py``.
"""
from __future__ import annotations

import asyncio
import html
import json
import logging
import plistlib
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

import httpx

logger = logging.getLogger(__name__)

SEARCH_URL = "https://search.itunes.apple.com/WebObjects/MZStore.woa/wa/search"
HINTS_URL = "https://search.itunes.apple.com/WebObjects/MZSearchHints.woa/wa/hints"
LOOKUP_URL = "https://itunes.apple.com/lookup"
ITUNES_SEARCH_URL = "https://itunes.apple.com/search"
LISTING_URL = "https://apps.apple.com/{cc}/app/id{app_id}"

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Safari/605.1.15"
)

MAX_RESULT_IDS = 200
TOP_RESULTS = 50


@dataclass(frozen=True)
class Storefront:
    """One App Store storefront with its verified language variant."""

    code: str
    storefront_id: int
    language_id: Optional[int]
    language: str
    asc_locales: Tuple[str, ...]
    name: str
    flag: str
    note: str = ""

    def header(self) -> str:
        """Build the ``X-Apple-Store-Front`` value Apple expects."""
        if self.language_id is None:
            return f"{self.storefront_id},29"
        return f"{self.storefront_id}-{self.language_id},29"


# Verified live with scripts/record_appstore_fixtures.py. language_id is the
# language variation Apple accepts for that storefront; None means Apple only
# served this storefront's default language and rejected variation ids.
STOREFRONTS: Tuple[Storefront, ...] = (
    Storefront("us", 143441, 1, "en-US", ("en-US",), "United States", "🇺🇸"),
    Storefront("gb", 143444, 2, "en-GB", ("en-GB",), "United Kingdom", "🇬🇧"),
    Storefront("ca", 143455, 6, "en-CA", ("en-CA", "en-US"), "Canada", "🇨🇦"),
    Storefront("au", 143460, 27, "en-AU", ("en-AU",), "Australia", "🇦🇺"),
    Storefront("de", 143443, 4, "de-DE", ("de-DE",), "Germany", "🇩🇪"),
    Storefront("fr", 143442, 3, "fr-FR", ("fr-FR",), "France", "🇫🇷"),
    Storefront("es", 143454, 8, "es-ES", ("es-ES",), "Spain", "🇪🇸"),
    Storefront("it", 143450, 7, "it-IT", ("it",), "Italy", "🇮🇹"),
    Storefront("nl", 143452, 10, "nl-NL", ("nl-NL",), "Netherlands", "🇳🇱"),
    Storefront("se", 143456, 17, "sv-SE", ("sv",), "Sweden", "🇸🇪"),
    Storefront("no", 143457, 14, "nb-NO", ("nb",), "Norway", "🇳🇴"),
    Storefront("dk", 143458, 11, "da-DK", ("da",), "Denmark", "🇩🇰"),
    Storefront("fi", 143447, 12, "fi-FI", ("fi",), "Finland", "🇫🇮"),
    Storefront("pl", 143478, 20, "pl-PL", ("pl",), "Poland", "🇵🇱"),
    Storefront("pt", 143453, 24, "pt-PT", ("pt-PT",), "Portugal", "🇵🇹"),
    Storefront("br", 143503, 15, "pt-BR", ("pt-BR",), "Brazil", "🇧🇷"),
    Storefront("mx", 143468, 28, "es-MX", ("es-MX",), "Mexico", "🇲🇽"),
    Storefront(
        "ar", 143505, 28, "es-MX", ("es-MX",), "Argentina", "🇦🇷",
        note="Apple serves Latin American Spanish (es-MX) for this storefront.",
    ),
    Storefront(
        "cl", 143483, 28, "es-MX", ("es-MX",), "Chile", "🇨🇱",
        note="Apple serves Latin American Spanish (es-MX) for this storefront.",
    ),
    Storefront(
        "co", 143501, 28, "es-MX", ("es-MX",), "Colombia", "🇨🇴",
        note="Apple serves Latin American Spanish (es-MX) for this storefront.",
    ),
    Storefront("jp", 143462, 9, "ja-JP", ("ja",), "Japan", "🇯🇵"),
    Storefront("kr", 143466, 13, "ko-KR", ("ko",), "South Korea", "🇰🇷"),
    Storefront("cn", 143465, 19, "zh-CN", ("zh-Hans",), "China", "🇨🇳"),
    Storefront("tw", 143470, 18, "zh-TW", ("zh-Hant",), "Taiwan", "🇹🇼"),
    Storefront("hk", 143463, 45, "zh-HK", ("zh-HK",), "Hong Kong", "🇭🇰"),
    Storefront(
        "sg", 143464, None, "en-GB", ("en-GB",), "Singapore", "🇸🇬",
        note="Apple serves this storefront's default English (en-GB).",
    ),
    Storefront(
        "in", 143467, None, "en-GB", ("en-GB",), "India", "🇮🇳",
        note="Apple serves this storefront's default English (en-GB).",
    ),
    Storefront("id", 143476, 37, "id-ID", ("id",), "Indonesia", "🇮🇩"),
    Storefront("th", 143475, 35, "th-TH", ("th",), "Thailand", "🇹🇭"),
    Storefront("vn", 143471, 43, "vi-VN", ("vi",), "Vietnam", "🇻🇳"),
    Storefront("my", 143473, 38, "ms-MY", ("ms",), "Malaysia", "🇲🇾"),
    Storefront("ph", 143474, None, "en-GB", ("en-GB",), "Philippines", "🇵🇭",
               note="Apple serves this storefront's default English (en-GB)."),
    Storefront("tr", 143480, 25, "tr-TR", ("tr",), "Turkey", "🇹🇷"),
    Storefront("ru", 143469, 16, "ru-RU", ("ru",), "Russia", "🇷🇺"),
    Storefront("ua", 143492, 29, "uk-UA", ("uk",), "Ukraine", "🇺🇦"),
    Storefront("sa", 143479, None, "en-GB", ("en-GB",), "Saudi Arabia", "🇸🇦",
               note="Apple rejected language variation ids for this storefront; search runs in its default English."),
    Storefront("ae", 143481, None, "en-GB", ("en-GB",), "United Arab Emirates", "🇦🇪",
               note="Apple rejected language variation ids for this storefront; search runs in its default English."),
    Storefront("il", 143491, None, "en-GB", ("en-GB",), "Israel", "🇮🇱",
               note="Apple rejected language variation ids for this storefront; search runs in its default English."),
    Storefront("za", 143472, None, "en-GB", ("en-GB",), "South Africa", "🇿🇦",
               note="Apple serves this storefront's default English (en-GB)."),
    Storefront("nz", 143461, 27, "en-AU", ("en-AU",), "New Zealand", "🇳🇿"),
)

STOREFRONTS_BY_CODE: Dict[str, Storefront] = {row.code: row for row in STOREFRONTS}


class AppStoreError(RuntimeError):
    """Base class for App Store data failures."""


class BlockedError(AppStoreError):
    """Apple rate-limited this machine (HTTP 403/429)."""


class OfflineError(AppStoreError):
    """The network is unreachable."""


class AppStoreResponseError(AppStoreError):
    """Apple returned a non-retryable error or an unexpected payload."""

    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


@dataclass
class AppSummary:
    """One App Store app, normalized from a lockup or iTunes lookup row."""

    id: str
    name: str
    developer: str = ""
    icon_url: str = ""
    rating_count: Optional[int] = None
    genre: str = ""
    store_url: str = ""
    subtitle: Optional[str] = None

    def as_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "developer": self.developer,
            "icon_url": self.icon_url,
            "rating_count": self.rating_count,
            "genre": self.genre,
            "store_url": self.store_url,
            "subtitle": self.subtitle,
        }


@dataclass
class SearchOutcome:
    """Result of one real App Store search (the only rank source)."""

    phrase: str
    storefront: str
    result_ids: List[str] = field(default_factory=list)
    top: List[AppSummary] = field(default_factory=list)
    checked_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def rank_of(self, app_id: str) -> Optional[int]:
        try:
            return self.result_ids.index(str(app_id)) + 1
        except ValueError:
            return None


@dataclass
class ListingInfo:
    """Public listing text for one app in one storefront."""

    app_id: str
    storefront: str
    name: Optional[str]
    subtitle: Optional[str]
    source: str = "public"
    warning: Optional[str] = None


class Pacer:
    """Global request pacer with one lane per endpoint type.

    All lanes share a slowdown multiplier: it doubles on a 403/429 (max 4x, at
    most once per 10 seconds) and halves after 300 consecutive successes.
    """

    LANE_GAPS: Dict[str, Tuple[float, float]] = {
        "search": (1.2, 0.85),
        "lookup": (1.2, 0.85),
        "itunes_search": (3.2, 3.2),
        "hints": (0.25, 0.25),
        "finder": (0.3, 0.3),
    }

    def __init__(self, fast: bool = False):
        self.fast = fast
        self.multiplier = 1.0
        self._last_call: Dict[str, float] = {}
        self._lane_scale: Dict[str, int] = {}
        self._lane_leases: Dict[str, int] = {}
        self._lane_base: Dict[str, int] = {}
        self._lock = asyncio.Lock()
        self._successes = 0
        self._last_slowdown = 0.0

    def gap_seconds(self, lane: str) -> float:
        normal, fast = self.LANE_GAPS.get(lane, (1.0, 1.0))
        scale = max(1, self._lane_scale.get(lane, 1))
        return (fast if self.fast else normal) * self.multiplier / scale

    def acquire_concurrency(self, lane: str, slots: int) -> None:
        """Borrow extra concurrency on a lane for the lifetime of one batch.

        Batches nest: the lane keeps the widest divisor any live batch asked
        for, and the original gap is restored only when the last one releases.
        A plain save/restore would let a batch that started *while* another was
        running record the accelerated gap as its baseline, so the lane would
        stay permanently faster after both finished.
        """
        leases = self._lane_leases.get(lane, 0)
        if leases == 0:
            self._lane_base[lane] = self._lane_scale.get(lane, 1)
        self._lane_leases[lane] = leases + 1
        self._lane_scale[lane] = max(self._lane_scale.get(lane, 1), max(1, int(slots)))

    def release_concurrency(self, lane: str) -> None:
        """Return a lease taken with :meth:`acquire_concurrency`."""
        leases = self._lane_leases.get(lane, 0) - 1
        if leases > 0:
            self._lane_leases[lane] = leases
            return
        self._lane_leases.pop(lane, None)
        restored = self._lane_base.pop(lane, 1)
        if restored > 1:
            self._lane_scale[lane] = restored
        else:
            self._lane_scale.pop(lane, None)

    async def wait(self, lane: str) -> None:
        loop = asyncio.get_running_loop()
        async with self._lock:
            elapsed = loop.time() - self._last_call.get(lane, 0.0)
            remaining = self.gap_seconds(lane) - elapsed
            if remaining > 0:
                await asyncio.sleep(remaining)
            self._last_call[lane] = loop.time()

    def on_success(self) -> None:
        self._successes += 1
        if self._successes >= 300 and self.multiplier > 1.0:
            self.multiplier = max(1.0, self.multiplier / 2)
            self._successes = 0

    def on_blocked(self) -> None:
        now = asyncio.get_running_loop().time() if _loop_running() else 0.0
        if now - self._last_slowdown >= 10.0:
            self.multiplier = min(4.0, self.multiplier * 2)
            self._last_slowdown = now
        self._successes = 0


def _loop_running() -> bool:
    try:
        asyncio.get_running_loop()
        return True
    except RuntimeError:
        return False


# --------------------------------------------------------------------- parsing
def icon_url(template: Optional[str]) -> str:
    """Fill an Apple artwork template with 128x128 png placeholders."""
    if not template:
        return ""
    return (
        template.replace("{w}", "128")
        .replace("{h}", "128")
        .replace("{c}", "bb")
        .replace("{f}", "png")
    )


def normalize_store_url(url: Optional[str]) -> str:
    if not url:
        return ""
    return url.split("?", 1)[0]


def parse_app_id(value: str) -> str:
    """Accept a numeric id, an apps.apple.com URL, or ``?id=``."""
    text = (value or "").strip()
    if re.fullmatch(r"\d{5,}", text):
        return text
    match = re.search(r"[?&]id=(\d+)", text) or re.search(r"/id(\d+)", text)
    if match:
        return match.group(1)
    raise ValueError(f"Could not read an App Store app id from '{value}'.")


def _app_from_lockup(app_id: str, data: Dict[str, Any]) -> AppSummary:
    genres = data.get("genres") or []
    genre = genres[0].get("name", "") if genres and isinstance(genres[0], dict) else ""
    artwork = data.get("artwork") or {}
    rating = data.get("userRating") or {}
    return AppSummary(
        id=app_id,
        name=str(data.get("name") or data.get("trackName") or ""),
        developer=str(data.get("artistName") or data.get("sellerName") or ""),
        icon_url=icon_url(artwork.get("url")),
        rating_count=int(rating.get("ratingCount") or data.get("userRatingCount") or 0),
        genre=genre,
        store_url=normalize_store_url(data.get("url") or data.get("trackViewUrl")),
    )


def parse_search_payload(payload: Any) -> Tuple[List[str], Dict[str, Dict[str, Any]]]:
    """Return ordered result ids and the lockups Apple included."""
    if not isinstance(payload, dict):
        raise AppStoreResponseError("App Store search returned a non-JSON payload.")
    page = payload.get("pageData")
    if not isinstance(page, dict) or "bubbles" not in page:
        raise AppStoreResponseError("App Store search payload is missing pageData.bubbles.")
    bubbles = page["bubbles"]
    if not isinstance(bubbles, list):
        raise AppStoreResponseError("App Store search returned malformed bubbles.")
    if not bubbles:
        return [], {}
    first = bubbles[0]
    results = first.get("results") if isinstance(first, dict) else None
    if results is None:
        raise AppStoreResponseError("App Store search payload is missing bubbles[0].results.")
    ids: List[str] = []
    for item in results:
        if isinstance(item, dict) and item.get("id") is not None:
            ids.append(str(item["id"]))
    lockups = (
        payload.get("storePlatformData", {})
        .get("native-search-lockup", {})
        .get("results", {})
    )
    return ids, lockups if isinstance(lockups, dict) else {}


def parse_lookup_payload(payload: Any) -> Dict[str, AppSummary]:
    rows = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise AppStoreResponseError("iTunes lookup returned no results array.")
    found: Dict[str, AppSummary] = {}
    for row in rows:
        if not isinstance(row, dict) or "trackId" not in row:
            continue
        app_id = str(row["trackId"])
        found[app_id] = AppSummary(
            id=app_id,
            name=str(row.get("trackName") or ""),
            developer=str(row.get("artistName") or row.get("sellerName") or ""),
            icon_url=icon_url(row.get("artworkUrl512") or row.get("artworkUrl100")),
            rating_count=int(row.get("userRatingCount") or 0),
            genre=str(row.get("primaryGenreName") or ""),
            store_url=normalize_store_url(row.get("trackViewUrl")),
        )
    return found


def _hint_terms(node: Any) -> List[str]:
    terms: List[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "term" and isinstance(value, str):
                terms.append(value)
            else:
                terms.extend(_hint_terms(value))
    elif isinstance(node, list):
        for item in node:
            terms.extend(_hint_terms(item))
    return terms


def parse_hints_payload(raw: bytes) -> List[str]:
    """Parse Apple's search hints, which arrive as JSON or a plist."""
    text = raw.decode("utf-8", "replace").lstrip()
    try:
        if text.startswith("<?xml") or text.startswith("bplist"):
            data = plistlib.loads(raw)
        else:
            data = json.loads(text)
    except (ValueError, plistlib.InvalidFileException):
        return []
    seen: set[str] = set()
    terms: List[str] = []
    for term in _hint_terms(data):
        cleaned = re.sub(r"\s+", " ", term).strip()
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            terms.append(cleaned)
    return terms


_H1_RE = re.compile(r"<h1[^>]*>(.*?)</h1>", re.IGNORECASE | re.DOTALL)
_BADGE_RE = re.compile(r"<span[^>]*class=\"[^\"]*badge[^\"]*\"[^>]*>.*?</span>", re.IGNORECASE | re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def _clean_markup(value: str) -> str:
    return _WS_RE.sub(" ", html.unescape(_TAG_RE.sub(" ", value))).strip()


def parse_listing_html(body: str) -> Tuple[Optional[str], Optional[str]]:
    """Extract name and subtitle from an App Store product page."""
    h1 = _H1_RE.search(body)
    name = _clean_markup(_BADGE_RE.sub(" ", h1.group(1))) if h1 else None
    subtitle = None
    if h1:
        tail = body[h1.end():]
        match = re.search(
            r"<(h2|p)[^>]*class=\"[^\"]*subtitle[^\"]*\"[^>]*>(.*?)</\1>",
            tail,
            re.IGNORECASE | re.DOTALL,
        )
        if match:
            subtitle = _clean_markup(match.group(2))
    return (name or None), (subtitle or None)


def parse_listing_json(payload: Any, app_id: str) -> Tuple[Optional[str], Optional[str]]:
    try:
        row = payload["storePlatformData"]["product-dv"]["results"][app_id]
    except (KeyError, TypeError):
        return None, None
    return row.get("name") or None, row.get("subtitle") or None


# ---------------------------------------------------------------------- client
class AppStoreClient:
    """Async client for Apple's public App Store endpoints."""

    def __init__(
        self,
        pacer: Optional[Pacer] = None,
        timeout: float = 15.0,
        fetch_log: Optional[Callable[[Dict[str, Any]], None]] = None,
    ):
        self.pacer = pacer or Pacer()
        self.timeout = timeout
        self.fetch_log = fetch_log
        self._client: Optional[httpx.AsyncClient] = None
        self._lookup_cache: Dict[Tuple[str, str], Tuple[float, AppSummary]] = {}

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=self.timeout,
                follow_redirects=True,
                headers={
                    "User-Agent": USER_AGENT,
                    "Cache-Control": "no-cache",
                    "Pragma": "no-cache",
                },
            )
        return self._client

    def _log(self, text: str, storefront: str, *, ok: bool, results: int = 0,
             details: int = 0, error: Optional[str] = None) -> None:
        if self.fetch_log is None:
            return
        try:
            self.fetch_log(
                {
                    "text": text,
                    "storefront": storefront,
                    "at": datetime.now(timezone.utc).isoformat(),
                    "ok": ok,
                    "results": results,
                    "details": details,
                    "error": error,
                }
            )
        except Exception:  # noqa: BLE001 - logging must never break a request
            logger.exception("App Store fetch log failed")

    async def _request(
        self,
        lane: str,
        url: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        storefront: Optional[Storefront] = None,
    ) -> httpx.Response:
        headers = {"X-Apple-Store-Front": storefront.header()} if storefront else {}
        last_error: Optional[Exception] = None
        for attempt, backoff in enumerate((0.0, 0.8, 3.2)):
            if backoff:
                await asyncio.sleep(backoff)
            await self.pacer.wait(lane)
            try:
                response = await self.client.get(url, params=params, headers=headers)
            except httpx.RequestError as exc:
                last_error = exc
                continue
            if response.status_code in (403, 429):
                self.pacer.on_blocked()
                raise BlockedError(
                    "Apple is rate-limiting this machine. Try again in a few minutes."
                )
            if 500 <= response.status_code < 600:
                last_error = AppStoreResponseError(
                    f"Apple returned HTTP {response.status_code}.", response.status_code
                )
                continue
            if 400 <= response.status_code < 500:
                raise AppStoreResponseError(
                    f"Apple returned HTTP {response.status_code}.", response.status_code
                )
            self.pacer.on_success()
            return response
        if isinstance(last_error, AppStoreResponseError):
            raise last_error
        raise OfflineError("Could not reach the App Store. Check your connection.")

    async def search(self, phrase: str, storefront_code: str) -> SearchOutcome:
        storefront = require_storefront(storefront_code)
        try:
            response = await self._request(
                "search",
                SEARCH_URL,
                params={
                    "clientApplication": "Software",
                    "caller": "com.apple.AppStore",
                    "term": phrase,
                },
                storefront=storefront,
            )
        except AppStoreError as exc:
            self._log(phrase, storefront.code, ok=False, error=str(exc))
            raise
        try:
            ids, lockups = parse_search_payload(response.json())
        except (ValueError, AppStoreResponseError) as exc:
            self._log(phrase, storefront.code, ok=False, error=str(exc))
            raise AppStoreResponseError(f"Could not parse App Store search: {exc}") from exc

        ordered_ids = ids[:MAX_RESULT_IDS]
        top: List[AppSummary] = []
        missing: List[str] = []
        for app_id in ordered_ids[:TOP_RESULTS]:
            row = lockups.get(app_id)
            if isinstance(row, dict) and row.get("name"):
                top.append(_app_from_lockup(app_id, row))
            else:
                missing.append(app_id)
        if missing:
            details = await self.lookup(missing, storefront.code)
            top.extend(details[app_id] for app_id in missing if app_id in details)
        self._log(phrase, storefront.code, ok=True, results=len(ordered_ids), details=len(top))
        return SearchOutcome(phrase=phrase, storefront=storefront.code, result_ids=ordered_ids, top=top)

    async def search_many(
        self,
        pairs: Sequence[Tuple[str, str]],
        *,
        concurrency: int = 3,
    ) -> List[Any]:
        """Search several ``(phrase, storefront)`` pairs concurrently.

        Each result is a :class:`SearchOutcome` or the App Store error that pair
        hit, so one blocked search never discards the rest of the batch. The
        shared pacer still spaces request starts; it divides the search gap by
        ``concurrency`` for the batch, then restores it.
        """
        work = [(str(phrase), str(code)) for phrase, code in pairs]
        if not work:
            return []
        slots = max(1, min(int(concurrency), len(work)))
        self.pacer.acquire_concurrency("search", slots)
        semaphore = asyncio.Semaphore(slots)
        blocked = asyncio.Event()

        async def run(phrase: str, code: str) -> Any:
            async with semaphore:
                if blocked.is_set():
                    return BlockedError(
                        "Apple is rate-limiting this machine. Try again in a few minutes."
                    )
                try:
                    return await self.search(phrase, code)
                except BlockedError as exc:
                    blocked.set()
                    return exc
                except AppStoreError as exc:
                    return exc

        try:
            return list(await asyncio.gather(*(run(phrase, code) for phrase, code in work)))
        finally:
            self.pacer.release_concurrency("search")

    async def lookup(self, ids: Sequence[str], country: str) -> Dict[str, AppSummary]:
        """Batch iTunes lookup with a 24h in-memory cache (max 100k rows)."""
        country = country.lower()
        now = asyncio.get_running_loop().time()
        pending = [str(app_id) for app_id in ids if str(app_id)]
        found: Dict[str, AppSummary] = {}
        uncached: List[str] = []
        for app_id in pending:
            cached = self._lookup_cache.get((country, app_id))
            if cached and now - cached[0] < 86_400:
                found[app_id] = cached[1]
            else:
                uncached.append(app_id)

        for start in range(0, len(uncached), 100):
            batch = uncached[start : start + 100]
            response = await self._request(
                "lookup",
                LOOKUP_URL,
                params={"id": ",".join(batch), "country": country, "entity": "software"},
            )
            try:
                rows = parse_lookup_payload(response.json())
            except ValueError as exc:
                raise AppStoreResponseError(f"Could not parse iTunes lookup: {exc}") from exc
            for app_id, summary in rows.items():
                found[app_id] = summary
                if len(self._lookup_cache) < 100_000:
                    self._lookup_cache[(country, app_id)] = (now, summary)
        return found

    async def search_apps(self, term: str, country: str, limit: int = 10) -> List[AppSummary]:
        """iTunes search for the find-an-app picker. Never used for rank."""
        country = country.lower()
        response = await self._request(
            "finder",
            ITUNES_SEARCH_URL,
            params={
                "term": term,
                "country": country,
                "entity": "software",
                "limit": max(1, min(limit, 25)),
            },
        )
        try:
            return list(parse_lookup_payload(response.json()).values())
        except ValueError as exc:
            raise AppStoreResponseError(f"Could not parse iTunes search: {exc}") from exc

    async def hints(self, prefix: str, storefront_code: str) -> List[str]:
        """Best-effort autocomplete hints; failures return an empty list."""
        storefront = require_storefront(storefront_code)
        try:
            response = await self._request(
                "hints",
                HINTS_URL,
                params={"clientApplication": "Software", "term": prefix},
                storefront=storefront,
            )
        except AppStoreError:
            return []
        return parse_hints_payload(response.content)

    async def fetch_listing(self, app_id: str, storefront_code: str) -> ListingInfo:
        """Read name/subtitle from the public product page (keywords stay hidden)."""
        storefront = require_storefront(storefront_code)
        response = await self._request(
            "lookup",
            LISTING_URL.format(cc=storefront.code, app_id=app_id),
            storefront=storefront,
        )
        content_type = response.headers.get("content-type", "")
        if "json" in content_type:
            try:
                name, subtitle = parse_listing_json(response.json(), app_id)
            except ValueError:
                name, subtitle = None, None
        else:
            name, subtitle = parse_listing_html(response.text)
        warning = None
        if not name:
            warning = "App Store page markup did not expose a name; the layout may have changed."
        return ListingInfo(app_id=app_id, storefront=storefront.code, name=name,
                           subtitle=subtitle, warning=warning)


def require_storefront(code: str) -> Storefront:
    storefront = STOREFRONTS_BY_CODE.get((code or "").lower())
    if storefront is None:
        raise ValueError(f"Unsupported App Store storefront '{code}'.")
    return storefront


def storefront_catalog() -> List[Dict[str, Any]]:
    return [
        {
            "code": row.code,
            "storefront_id": row.storefront_id,
            "language_id": row.language_id,
            "language": row.language,
            "asc_locales": list(row.asc_locales),
            "name": row.name,
            "flag": row.flag,
            "note": row.note,
            "header": row.header(),
        }
        for row in STOREFRONTS
    ]


# Exported for tests and callers that need the same normalization rules.
def normalize_text(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text or "")
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    recomposed = unicodedata.normalize("NFC", stripped).casefold()
    return _WS_RE.sub(" ", re.sub(r"[\u2010-\u2015-]", " ", recomposed)).strip()
