"""Verify storefront ids live and record offline App Store fixtures.

Run once (or when Apple's payload changes) from the project root:

    python scripts/record_appstore_fixtures.py

It prints a table of `code -> storefront id, language tag` as returned by Apple
and writes trimmed real responses to tests/fixtures/appstore/.
"""
from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Safari/605.1.15"
)
BASE = "https://search.itunes.apple.com/WebObjects/MZStore.woa/wa/search"
HINTS = "https://search.itunes.apple.com/WebObjects/MZSearchHints.woa/wa/hints"
FIXTURES = Path("tests/fixtures/appstore")

# Storefront ids sourced from Apple's published storefront table; every row is
# verified below by asking Apple and reading meta.storefront.cc back.
STOREFRONTS = {
    "us": 143441, "gb": 143444, "ca": 143455, "au": 143460, "de": 143443,
    "fr": 143442, "es": 143454, "it": 143450, "nl": 143452, "se": 143456,
    "no": 143457, "dk": 143458, "fi": 143447, "pl": 143478, "pt": 143453,
    "br": 143503, "mx": 143468, "ar": 143505, "cl": 143483, "co": 143501,
    "jp": 143462, "kr": 143466, "cn": 143465, "tw": 143470, "hk": 143463,
    "sg": 143464, "in": 143467, "id": 143476, "th": 143475, "vn": 143471,
    "my": 143473, "ph": 143474, "tr": 143480, "ru": 143469, "ua": 143492,
    "sa": 143479, "ae": 143481, "il": 143491, "za": 143472, "nz": 143461,
}


def fetch(url: str, storefront: int, language: int | None = None) -> bytes:
    header = f"{storefront}-{language},29" if language else f"{storefront},29"
    request = urllib.request.Request(
        url,
        headers={"User-Agent": UA, "X-Apple-Store-Front": header, "Cache-Control": "no-cache"},
    )
    with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310 - fixed hosts
        return response.read()


def search(term: str, storefront: int, language: int | None = None) -> dict:
    query = urllib.parse.urlencode(
        {"clientApplication": "Software", "caller": "com.apple.AppStore", "term": term}
    )
    return json.loads(fetch(f"{BASE}?{query}", storefront, language))


def trim(payload: dict) -> dict:
    data = payload.get("storePlatformData", {})
    return {
        "storePlatformData": {
            "native-search-lockup": {
                "meta": data.get("native-search-lockup", {}).get("meta", {}),
                "results": data.get("native-search-lockup", {}).get("results", {}),
            }
        },
        "pageData": {"bubbles": payload.get("pageData", {}).get("bubbles", [])},
    }


def main() -> None:
    FIXTURES.mkdir(parents=True, exist_ok=True)
    verified: dict[str, dict[str, object]] = {}

    for code, storefront in STOREFRONTS.items():
        payload = search("habit tracker", storefront)
        meta = payload.get("storePlatformData", {}).get("native-search-lockup", {}).get("meta", {})
        cc = str(meta.get("storefront", {}).get("cc", "")).lower()
        tag = str(meta.get("language", {}).get("tag", ""))
        verified[code] = {"storefront": storefront, "cc": cc, "language": tag}
        print(f"{code} -> {storefront} cc={cc} language={tag}")
        time.sleep(0.6)

    (FIXTURES / "storefront_verification.json").write_text(
        json.dumps(verified, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    for code, term, name, language in (
        ("us", "habit tracker", "search_us_habit_tracker.json", 1),
        ("de", "gewohnheiten", "search_de_gewohnheiten.json", 4),
        ("jp", "習慣トラッカー", "search_jp_habit.json", 9),
    ):
        payload = search(term, STOREFRONTS[code], language)
        (FIXTURES / name).write_text(
            json.dumps(trim(payload), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        print("wrote", name, "results", len(payload.get("pageData", {}).get("bubbles", [])))

    hints_url = f"{HINTS}?{urllib.parse.urlencode({'clientApplication': 'Software', 'term': 'habit'})}"
    (FIXTURES / "hints_us_habit.json").write_bytes(fetch(hints_url, 143441, 1))
    print("wrote hints_us_habit.json")


if __name__ == "__main__":
    main()
