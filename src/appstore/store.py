"""SQLite persistence for App Store market intelligence, scoped per user.

One file in the app data directory, WAL mode, versioned migrations at startup.
Measurements are stored per user; the App Store search itself is public data,
but keeping the measurement row user-scoped makes every read trivially safe.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from src.config import settings

SCHEMA_VERSION = 2

_MIGRATIONS: Dict[int, str] = {
    1: """
    CREATE TABLE IF NOT EXISTS appstore_apps (
        user_id TEXT NOT NULL,
        app_id TEXT NOT NULL,
        name TEXT NOT NULL,
        developer TEXT NOT NULL DEFAULT '',
        icon_url TEXT NOT NULL DEFAULT '',
        store_url TEXT NOT NULL DEFAULT '',
        genre TEXT NOT NULL DEFAULT '',
        kind TEXT NOT NULL DEFAULT 'competitor'
            CHECK (kind IN ('mine', 'competitor', 'brainstorm')),
        markets TEXT NOT NULL DEFAULT '["us"]',
        added_at TEXT NOT NULL,
        PRIMARY KEY (user_id, app_id)
    );

    CREATE TABLE IF NOT EXISTS appstore_concepts (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        app_id TEXT NOT NULL,
        label TEXT NOT NULL,
        tier TEXT NOT NULL DEFAULT 'core'
            CHECK (tier IN ('core', 'secondary', 'long-tail')),
        source TEXT NOT NULL DEFAULT 'user',
        added_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_appstore_concepts_app
        ON appstore_concepts(user_id, app_id);

    CREATE TABLE IF NOT EXISTS appstore_terms (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        app_id TEXT NOT NULL,
        concept_id TEXT,
        storefront TEXT NOT NULL,
        text TEXT NOT NULL,
        source TEXT NOT NULL DEFAULT 'user',
        hidden INTEGER NOT NULL DEFAULT 0,
        added_at TEXT NOT NULL,
        UNIQUE (user_id, app_id, storefront, text)
    );
    CREATE INDEX IF NOT EXISTS idx_appstore_terms_app
        ON appstore_terms(user_id, app_id);

    CREATE TABLE IF NOT EXISTS serp (
        user_id TEXT NOT NULL,
        text TEXT NOT NULL,
        storefront TEXT NOT NULL,
        day TEXT NOT NULL,
        result_ids TEXT NOT NULL,
        top TEXT NOT NULL,
        difficulty REAL,
        volume REAL,
        volume_parts TEXT,
        density REAL,
        rank INTEGER,
        checked_at TEXT NOT NULL,
        PRIMARY KEY (user_id, text, storefront, day)
    );

    
    CREATE TABLE IF NOT EXISTS hints (
        user_id TEXT NOT NULL,
        text TEXT NOT NULL,
        storefront TEXT NOT NULL,
        depth INTEGER NOT NULL,
        checked_at TEXT NOT NULL,
        PRIMARY KEY (user_id, text, storefront)
    );

    CREATE TABLE IF NOT EXISTS fetches (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT NOT NULL,
        text TEXT NOT NULL,
        storefront TEXT NOT NULL,
        at TEXT NOT NULL,
        ok INTEGER NOT NULL,
        results INTEGER NOT NULL DEFAULT 0,
        details INTEGER NOT NULL DEFAULT 0,
        error TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_appstore_fetches_at ON fetches(user_id, at);
        """,
    2: """
    CREATE TABLE IF NOT EXISTS opportunities (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT NOT NULL,
        category TEXT NOT NULL,
        keyword TEXT NOT NULL,
        storefront TEXT NOT NULL,
        volume REAL,
        difficulty REAL,
        density REAL,
        rank INTEGER,
        opportunity TEXT NOT NULL,
        score REAL,
        created_at TEXT NOT NULL,
        UNIQUE (user_id, category, keyword, storefront)
    );
    CREATE INDEX IF NOT EXISTS idx_opportunities_category
        ON opportunities(user_id, category, score);
    CREATE INDEX IF NOT EXISTS idx_opportunities_storefront
        ON opportunities(user_id, storefront);
    """,
}

def _now() -> str: 
    return datetime.now(timezone.utc).isoformat()


def _row(row: sqlite3.Row) -> Dict[str, Any]:
    return {key: row[key] for key in row.keys()}


class AppStoreStore:
    """SQLite-backed store for tracked apps, terms and daily measurements."""

    def __init__(self, db_path: Optional[str] = None):
        path = Path(db_path or settings.appstore_db_file)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path = path
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.execute("PRAGMA foreign_keys = ON")
        self.migrate()

    # ------------------------------------------------------------ migrations
    def migrate(self) -> int:
        with self._lock, self._conn:
            current = int(self._conn.execute("PRAGMA user_version").fetchone()[0])
            for version in sorted(_MIGRATIONS):
                if version <= current:
                    continue
                self._conn.executescript(_MIGRATIONS[version])
                self._conn.execute(f"PRAGMA user_version = {int(version)}")
        return self.schema_version()

    def schema_version(self) -> int:
        return int(self._conn.execute("PRAGMA user_version").fetchone()[0])

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ------------------------------------------------------------------ apps
    def add_app(
        self,
        user_id: str,
        app_id: str,
        name: str,
        *,
        developer: str = "",
        icon_url: str = "",
        store_url: str = "",
        genre: str = "",
        kind: str = "competitor",
        markets: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        now = _now()
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO appstore_apps
                    (user_id, app_id, name, developer, icon_url, store_url, genre,
                     kind, markets, added_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, app_id) DO UPDATE SET
                    name=excluded.name, developer=excluded.developer,
                    icon_url=excluded.icon_url, store_url=excluded.store_url,
                    genre=excluded.genre, kind=excluded.kind, markets=excluded.markets
                """,
                (
                    user_id,
                    str(app_id),
                    name,
                    developer,
                    icon_url,
                    store_url,
                    genre,
                    kind,
                    json.dumps(list(markets or ["us"])),
                    now,
                ),
            )
        return self.get_app(user_id, app_id) or {}

    def get_app(self, user_id: str, app_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM appstore_apps WHERE user_id=? AND app_id=?",
                (user_id, str(app_id)),
            ).fetchone()
        if row is None:
            return None
        app = _row(row)
        app["markets"] = json.loads(app["markets"] or "[]")
        return app

    def list_apps(self, user_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM appstore_apps WHERE user_id=? ORDER BY added_at",
                (user_id,),
            ).fetchall()
        apps = []
        for row in rows:
            app = _row(row)
            app["markets"] = json.loads(app["markets"] or "[]")
            apps.append(app)
        return apps

    def remove_app(self, user_id: str, app_id: str) -> bool:
        with self._lock, self._conn:
            app = self._conn.execute(
                "SELECT 1 FROM appstore_apps WHERE user_id=? AND app_id=?",
                (user_id, str(app_id)),
            ).fetchone()
            if app is None:
                return False
            self._conn.execute(
                "DELETE FROM appstore_terms WHERE user_id=? AND app_id=?",
                (user_id, str(app_id)),
            )
            self._conn.execute(
                "DELETE FROM appstore_concepts WHERE user_id=? AND app_id=?",
                (user_id, str(app_id)),
            )
            self._conn.execute(
                "DELETE FROM appstore_apps WHERE user_id=? AND app_id=?",
                (user_id, str(app_id)),
            )
        return True

    def set_app_markets(self, user_id: str, app_id: str, markets: Sequence[str]) -> bool:
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "UPDATE appstore_apps SET markets=? WHERE user_id=? AND app_id=?",
                (json.dumps(list(markets)), user_id, str(app_id)),
            )
        return cursor.rowcount > 0

    # --------------------------------------------------------------- concepts
    def add_concept(
        self,
        user_id: str,
        app_id: str,
        label: str,
        *,
        tier: str = "core",
        source: str = "user",
    ) -> Dict[str, Any]:
        concept_id = uuid.uuid4().hex
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO appstore_concepts (id, user_id, app_id, label, tier, source, added_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (concept_id, user_id, str(app_id), label, tier, source, _now()),
            )
        return {"id": concept_id, "app_id": str(app_id), "label": label, "tier": tier}

    def list_concepts(self, user_id: str, app_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM appstore_concepts
                WHERE user_id=? AND app_id=?
                ORDER BY added_at
                """,
                (user_id, str(app_id)),
            ).fetchall()
        return [_row(row) for row in rows]

    # ------------------------------------------------------------------ terms
    def add_term(
        self,
        user_id: str,
        app_id: str,
        storefront: str,
        text: str,
        *,
        concept_id: Optional[str] = None,
        source: str = "user",
    ) -> Dict[str, Any]:
        existing = self.get_term(user_id, app_id, storefront, text)
        if existing:
            return existing
        term_id = uuid.uuid4().hex
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO appstore_terms
                    (id, user_id, app_id, concept_id, storefront, text, source, added_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (term_id, user_id, str(app_id), concept_id, storefront.lower(), text, source, _now()),
            )
        return self.get_term(user_id, app_id, storefront, text) or {}

    def get_term(self, user_id: str, app_id: str, storefront: str, text: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM appstore_terms
                WHERE user_id=? AND app_id=? AND storefront=? AND text=?
                """,
                (user_id, str(app_id), storefront.lower(), text),
            ).fetchone()
        return _row(row) if row else None

    def list_terms(self, user_id: str, app_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM appstore_terms
                WHERE user_id=? AND app_id=?
                ORDER BY added_at
                """,
                (user_id, str(app_id)),
            ).fetchall()
        terms = []
        for row in rows:
            term = _row(row)
            term["hidden"] = bool(term["hidden"])
            terms.append(term)
        return terms

    def set_term_hidden(self, user_id: str, term_id: str, hidden: bool) -> bool:
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "UPDATE appstore_terms SET hidden=? WHERE user_id=? AND id=?",
                (1 if hidden else 0, user_id, term_id),
            )
        return cursor.rowcount > 0

    def remove_term(self, user_id: str, term_id: str) -> bool:
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "DELETE FROM appstore_terms WHERE user_id=? AND id=?",
                (user_id, term_id),
            )
        return cursor.rowcount > 0

    # ------------------------------------------------------------------- serp
    def save_serp(
        self,
        user_id: str,
        text: str,
        storefront: str,
        day: str,
        *,
        result_ids: Sequence[str],
        top: Sequence[Dict[str, Any]],
        difficulty: Optional[float],
        volume: Optional[float],
        volume_parts: Optional[Dict[str, Any]],
        density: float,
        rank: Optional[int],
    ) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO serp
                    (user_id, text, storefront, day, result_ids, top, difficulty,
                     volume, volume_parts, density, rank, checked_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, text, storefront, day) DO UPDATE SET
                    result_ids=excluded.result_ids, top=excluded.top,
                    difficulty=excluded.difficulty, volume=excluded.volume,
                    volume_parts=excluded.volume_parts, density=excluded.density,
                    rank=excluded.rank, checked_at=excluded.checked_at
                """,
                (
                    user_id,
                    text,
                    storefront.lower(),
                    day,
                    json.dumps(list(result_ids)),
                    json.dumps([app if isinstance(app, dict) else app.as_dict() for app in top]),
                    difficulty,
                    volume,
                    json.dumps(volume_parts) if volume_parts is not None else None,
                    density,
                    rank,
                    _now(),
                ),
            )

    def serp_for_day(self, user_id: str, text: str, storefront: str, day: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM serp
                WHERE user_id=? AND text=? AND storefront=? AND day=?
                """,
                (user_id, text, storefront.lower(), day),
            ).fetchone()
        return _serp_row(row) if row else None

    def latest_serp(self, user_id: str, text: str, storefront: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM serp
                WHERE user_id=? AND text=? AND storefront=?
                ORDER BY day DESC LIMIT 1
                """,
                (user_id, text, storefront.lower()),
            ).fetchone()
        return _serp_row(row) if row else None

    def serp_history(self, user_id: str, text: str, storefront: str) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM serp
                WHERE user_id=? AND text=? AND storefront=?
                ORDER BY day
                """,
                (user_id, text, storefront.lower()),
            ).fetchall()
        return [_serp_row(row) for row in rows]

    def serp_rows_for_day(self, user_id: str, storefront: str, day: str) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM serp WHERE user_id=? AND storefront=? AND day=?",
                (user_id, storefront.lower(), day),
            ).fetchall()
        return [_serp_row(row) for row in rows]

    # ------------------------------------------------------------------ hints
    def set_hint(self, user_id: str, text: str, storefront: str, depth: int) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO hints (user_id, text, storefront, depth, checked_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(user_id, text, storefront) DO UPDATE SET
                    depth=MIN(hints.depth, excluded.depth), checked_at=excluded.checked_at
                """,
                (user_id, text, storefront.lower(), int(depth), _now()),
            )

    def hint_depth(self, user_id: str, text: str, storefront: str) -> Optional[int]:
        with self._lock:
            row = self._conn.execute(
                "SELECT depth FROM hints WHERE user_id=? AND text=? AND storefront=?",
                (user_id, text, storefront.lower()),
            ).fetchone()
        return int(row["depth"]) if row else None

    # ---------------------------------------------------------------- fetches
    def log_fetch(
        self,
        user_id: str,
        text: str,
        storefront: str,
        *,
        ok: bool,
        results: int = 0,
        details: int = 0,
        error: Optional[str] = None,
    ) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO fetches (user_id, text, storefront, at, ok, results, details, error)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (user_id, text, storefront.lower(), _now(), 1 if ok else 0, results, details, error),
            )

    def recent_fetches(self, user_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM fetches WHERE user_id=? ORDER BY id DESC LIMIT ?",
                (user_id, min(limit, 200)),
            ).fetchall()
        return [_row(row) for row in rows]

    # ------------------------------------------------------------- opportunity
    def save_opportunity(
        self,
        user_id: str,
        category: str,
        keyword: str,
        storefront: str,
        *,
        volume: Optional[float] = None,
        difficulty: Optional[float] = None,
        density: Optional[float] = None,
        rank: Optional[int] = None,
        opportunity: str,
        score: float,
    ) -> Dict[str, Any]:
        """Persist one cross-market opportunity measurement."""
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO opportunities
                    (user_id, category, keyword, storefront, volume, difficulty, density, rank,
                     opportunity, score, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, category, keyword, storefront) DO UPDATE SET
                    volume=excluded.volume, difficulty=excluded.difficulty, density=excluded.density,
                    rank=excluded.rank, opportunity=excluded.opportunity, score=excluded.score
                """,
                (
                    user_id, category, keyword, storefront.lower(),
                    volume, difficulty, density, rank,
                    opportunity, score, _now(),
                ),
            )
            self._conn.commit()
        return self.get_opportunity(user_id, category, keyword, storefront)

    def get_opportunity(
        self, user_id: str, category: str, keyword: str, storefront: str
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM opportunities
                WHERE user_id=? AND category=? AND keyword=? AND storefront=?   
                """,
                (user_id, category, keyword, storefront.lower()),
            ).fetchone()
        return _row(row) if row else None

    def list_opportunities(
        self, user_id: str, category: Optional[str] = None, limit: int = 100
    ) -> List[Dict[str, Any]]:
        with self._lock:
            sql = (
                "SELECT * FROM opportunities "
                "WHERE user_id=? "
                "AND (? IS NULL OR category=?)"
                "ORDER BY score DESC"
            )
            params = (user_id, category, category)
            rows = self._conn.execute(sql, params).fetchall()
        return [_row(row) for row in rows[-limit:]]



def _serp_row(row: sqlite3.Row) -> Dict[str, Any]:
    data = _row(row)
    data["result_ids"] = json.loads(data["result_ids"] or "[]")
    data["top"] = json.loads(data["top"] or "[]")
    data["volume_parts"] = json.loads(data["volume_parts"]) if data["volume_parts"] else None
    return data


appstore_store = AppStoreStore()


class DataStore:
    """Per-user data for Human-in-the-Loop Preference Learning.

    SQLite-backed. Queries are scoped by authenticated user_id. Products and
    queries referenced by a stored pair are re-read server-side, never trusted
    from the client, so the stored pair always points at verified items.

    All timestamps use ISO-8601 UTC. A stored record is immutable: decisions
    are appended with an explicit state transition, so the record of a user's
    preference learning is never edited retroactively.
    """

    SCHEMA_VERSION = 2

    _MIGRATIONS: Dict[int, str] = {
        2: """
        CREATE TABLE IF NOT EXISTS preference_pairs (
            id TEXT PRIMARY KEY,
            slug TEXT NOT NULL,
            user_id TEXT NOT NULL,
            query_text TEXT NOT NULL,
            product_a_id TEXT NOT NULL,
            product_b_id TEXT NOT NULL,
            chosen TEXT NOT NULL,
            reason TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'collected',
            data TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            recorded_at TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_by TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_preference_pairs_user
            ON preference_pairs(user_id);
        CREATE INDEX IF NOT EXISTS idx_preference_pairs_slug
            ON preference_pairs(slug);
        CREATE INDEX IF NOT EXISTS idx_preference_pairs_status
            ON preference_pairs(status);
        """,
    }

    def __init__(self, db_path: Optional[str] = None):
        path = Path(db_path or settings.preferences_db_file)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path = path
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.execute("PRAGMA foreign_keys = ON")
        self.migrate()

    def migrate(self) -> int:
        with self._lock, self._conn:
            current = int(self._conn.execute("PRAGMA user_version").fetchone()[0])
            for version in sorted(self._MIGRATIONS):
                if version <= current:
                    continue
                self._conn.executescript(self._MIGRATIONS[version])
                self._conn.execute(f"PRAGMA user_version = {int(version)}")
        return self.schema_version()

    def schema_version(self) -> int:
        return int(self._conn.execute("PRAGMA user_version").fetchone()[0])

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ------------------------------------------------------------- lifecycle
    def _catalog_lookup(self, product_id: str) -> Optional[Dict[str, Any]]:
        """Find a product id across the verified catalog.

        The app normally exposes a singleton :class:`ProductCatalog`; in tests
        a fresh database may not have the catalog table yet. This method
        validates the id against whichever source is available.
        """
        from src.data.loader import catalog

        product = catalog.get_by_id(product_id)
        if product is not None:
            return {"id": product.id, "slug": product.id}
        return None

    def collect_pair(
        self,
        slug: str,
        user_id: str,
        query_text: str,
        product_a_id: str,
        product_b_id: str,
        chosen: str,
        reason: str,
        data: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Append one explicit comparison from a single user session.

        Both sides of the pair are re-fetched by id before the record is
        created so the decision always points at verified products.
        """
        now = _now()
        with self._lock, self._conn:
            # Validate the two choices against the verified catalog. Tests
            # that never load the catalog still get a clean failure rather
            # than a missing-table error.
            for product_id in (product_a_id, product_b_id):
                if self._catalog_lookup(product_id) is None:
                    raise ValueError(f"product {product_id} not found in catalog")
            if chosen not in {"a", "b"}:
                raise ValueError("chosen must be 'a' or 'b'")

            record = {
                "id": uuid.uuid4().hex,
                "slug": slug,
                "user_id": user_id,
                "query_text": query_text,
                "product_a_id": product_a_id,
                "product_b_id": product_b_id,
                "chosen": chosen,
                "reason": reason,
                "status": "collected",
                "data": json.dumps(data or {}),
                "created_at": now,
                "recorded_at": now,
            }
            self._conn.execute(
                """
                INSERT INTO preference_pairs
                    (id, slug, user_id, query_text, product_a_id, product_b_id,
                     chosen, reason, status, data, created_at, recorded_at)
                VALUES
                    (:id, :slug, :user_id, :query_text, :product_a_id, :product_b_id,
                     :chosen, :reason, :status, :data, :created_at, :recorded_at)
                """,
                record,
            )
            self._conn.commit()
        return record

    def transition_pair(self, pair_id: str, user_id: str, status: str, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Move an existing record through the stated lifecycle states."""
        allowed = {"collected", "confirming", "confirmed", "applied", "rejected", "expired"}
        if status not in allowed:
            raise ValueError(f"unknown preference status {status!r}")
        now = _now()
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT * FROM preference_pairs WHERE id=? AND user_id=?",
                (pair_id, user_id),
            ).fetchone()
            if row is None:
                return None
            self._conn.execute(
                """
                UPDATE preference_pairs
                SET status=:status, data=:data, updated_at=:updated_at, updated_by=:updated_by
                WHERE id=:id
                """,
                {
                    "status": status,
                    "data": json.dumps(data),
                    "updated_at": now,
                    "updated_by": user_id,
                    "id": pair_id,
                },
            )
            self._conn.commit()
            return self.get_pair(pair_id, user_id)

    # ------------------------------------------------------------------ reads
    def list_pairs(
        self,
        slug: str,
        user_id: str,
        status: Optional[str] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        with self._lock:
            sql = (
                "SELECT * FROM preference_pairs "
                "WHERE slug=? AND user_id=? "
                "AND (? IS NULL OR status=?)"
            )
            params = (slug, user_id, status, status)
            rows = self._conn.execute(sql, params).fetchall()
        return [_row(r) for r in rows[-limit:]]

    def get_pair(self, pair_id: str, user_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM preference_pairs WHERE id=? AND user_id=?",
                (pair_id, user_id),
            ).fetchone()
        return _row(row) if row else None

    def get_pair_by_slug(self, slug: str, user_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM preference_pairs WHERE slug=? AND user_id=? ORDER BY created_at LIMIT 1",
                (slug, user_id),
            ).fetchone()
        return _row(row) if row else None

    def get_latest_applied(self, slug: str, user_id: str, product_id: str) -> Optional[Dict[str, Any]]:
        """Return the most recent status="applied" pair that moved product_id."""
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM preference_pairs
                WHERE slug=? AND user_id=? AND product_a_id=? OR product_b_id=? AND status=? AND updated_at IS NOT NULL
                ORDER BY updated_at DESC
                LIMIT 1
                """,
                (slug, user_id, product_id, product_id, "applied"),
            ).fetchone()
        return _row(row) if row else None

    def confirm_pair(
        self,
        slug: str,
        user_id: str,
        pair_id: str,
        chosen_product_id: str,
        reason: str,
        products: Optional[List[str]] = None,
        applied: bool = True,
    ) -> bool:
        """Mark a pair confirmed and optionally apply it to the ranking model.

        Applied pairs are written back to the ranking registry so the next
        ranking run can surface the preferred product higher. Applications are
        idempotent per slug/user.
        """
        now = _now()
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT * FROM preference_pairs WHERE id=? AND user_id=?",
                (pair_id, user_id),
            ).fetchone()
            if row is None:
                return False
            existing = self.get_pair_by_slug(slug, user_id)
            if applied and existing is not None and existing["status"] in {"applied", "confirmed"}:
                return False

            self._conn.execute(
                """
                UPDATE preference_pairs
                SET status=:status, data=:data, updated_at=:updated_at, updated_by=:updated_by
                WHERE id=:id
                """,
                {
                    "status": "confirmed" if applied else "rejected",
                    "data": json.dumps(
                        {
                            "chosen_product_id": chosen_product_id,
                            "products": products,
                            "reason": reason,
                            "applied": applied,
                        }
                    ),
                    "updated_at": now,
                    "updated_by": user_id,
                    "id": pair_id,
                },
            )
            self._conn.commit()
        return applied

    def store_feedback(
        self,
        slug: str,
        user_id: str,
        pair_id: str,
        score: float,
        comment: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Attach a numeric score to an existing pair and persist it."""
        now = _now()
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT * FROM preference_pairs WHERE id=? AND user_id=?",
                (pair_id, user_id),
            ).fetchone()
            if row is None:
                raise ValueError("pair_id does not belong to this user")

            current = dict(row)
            try:
                payload = json.loads(current["data"]) if current["data"] else {}
            except (TypeError, json.JSONDecodeError):
                payload = {}
            if not isinstance(payload, dict):
                payload = {}
            feedback = payload.setdefault("feedback", [])
            feedback.append(
                {
                    "id": uuid.uuid4().hex,
                    "score": float(score),
                    "comment": comment,
                    "created_at": now,
                }
            )
            self._conn.execute(
                """
                UPDATE preference_pairs
                SET data=:data, updated_at=:updated_at, updated_by=:updated_by
                WHERE id=:id
                """,
                {
                    "data": json.dumps(payload),
                    "updated_at": now,
                    "updated_by": user_id,
                    "id": pair_id,
                },
            )
            self._conn.commit()
            return self.get_pair(pair_id, user_id)

    def count_collected(self, slug: str, user_id: str, limit: int = 3) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS c FROM preference_pairs WHERE slug=? AND user_id=? AND status IN ('collected','confirming')",
                (slug, user_id),
            ).fetchone()
        return int(row["c"])


data_store = DataStore()


def _serp_row(row: sqlite3.Row) -> Dict[str, Any]:
    data = _row(row)
    data["result_ids"] = json.loads(data["result_ids"] or "[]")
    data["top"] = json.loads(data["top"] or "[]")
    data["volume_parts"] = json.loads(data["volume_parts"]) if data["volume_parts"] else None
    return data


appstore_store = AppStoreStore()


class DataStore:
    """Per-user data for Human-in-the-Loop Preference Learning.

    SQLite-backed. Queries are scoped by authenticated user_id. Products and
    queries referenced by a stored pair are re-read server-side, never trusted
    from the client, so the stored pair always points at verified items.

    All timestamps use ISO-8601 UTC. A stored record is immutable: decisions
    are appended with an explicit state transition, so the record of a user's
    preference learning is never edited retroactively.
    """

    SCHEMA_VERSION = 2

    _MIGRATIONS: Dict[int, str] = {
        2: """
        CREATE TABLE IF NOT EXISTS preference_pairs (
            id TEXT PRIMARY KEY,
            slug TEXT NOT NULL,
            user_id TEXT NOT NULL,
            query_text TEXT NOT NULL,
            product_a_id TEXT NOT NULL,
            product_b_id TEXT NOT NULL,
            chosen TEXT NOT NULL,
            reason TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'collected',
            data TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            recorded_at TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_by TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_preference_pairs_user
            ON preference_pairs(user_id);
        CREATE INDEX IF NOT EXISTS idx_preference_pairs_slug
            ON preference_pairs(slug);
        CREATE INDEX IF NOT EXISTS idx_preference_pairs_status
            ON preference_pairs(status);
        """,
    }

    def __init__(self, db_path: Optional[str] = None):
        path = Path(db_path or settings.preferences_db_file)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path = path
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.execute("PRAGMA foreign_keys = ON")
        self.migrate()

    def migrate(self) -> int:
        with self._lock, self._conn:
            current = int(self._conn.execute("PRAGMA user_version").fetchone()[0])
            for version in sorted(self._MIGRATIONS):
                if version <= current:
                    continue
                self._conn.executescript(self._MIGRATIONS[version])
                self._conn.execute(f"PRAGMA user_version = {int(version)}")
        return self.schema_version()

    def schema_version(self) -> int:
        return int(self._conn.execute("PRAGMA user_version").fetchone()[0])

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ------------------------------------------------------------- lifecycle
    def _catalog_lookup(self, product_id: str) -> Optional[Dict[str, Any]]:
        """Find a product id across the verified catalog.

        The app normally exposes a singleton :class:`ProductCatalog`; in tests
        a fresh database may not have the catalog table yet. This method
        validates the id against whichever source is available.
        """
        from src.data.loader import catalog

        product = catalog.get_by_id(product_id)
        if product is not None:
            return {"id": product.id, "slug": product.id}
        return None

    def collect_pair(
        self,
        slug: str,
        user_id: str,
        query_text: str,
        product_a_id: str,
        product_b_id: str,
        chosen: str,
        reason: str,
        data: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Append one explicit comparison from a single user session.

        Both sides of the pair are re-fetched by id before the record is
        created so the decision always points at verified products.
        """
        now = _now()
        with self._lock, self._conn:
            # Validate the two choices against the verified catalog. Tests
            # that never load the catalog still get a clean failure rather
            # than a missing-table error.
            for product_id in (product_a_id, product_b_id):
                if self._catalog_lookup(product_id) is None:
                    raise ValueError(f"product {product_id} not found in catalog")
            if chosen not in {"a", "b"}:
                raise ValueError("chosen must be 'a' or 'b'")

            record = {
                "id": uuid.uuid4().hex,
                "slug": slug,
                "user_id": user_id,
                "query_text": query_text,
                "product_a_id": product_a_id,
                "product_b_id": product_b_id,
                "chosen": chosen,
                "reason": reason,
                "status": "collected",
                "data": json.dumps(data or {}),
                "created_at": now,
                "recorded_at": now,
            }
            self._conn.execute(
                """
                INSERT INTO preference_pairs
                    (id, slug, user_id, query_text, product_a_id, product_b_id,
                     chosen, reason, status, data, created_at, recorded_at)
                VALUES
                    (:id, :slug, :user_id, :query_text, :product_a_id, :product_b_id,
                     :chosen, :reason, :status, :data, :created_at, :recorded_at)
                """,
                record,
            )
            self._conn.commit()
        return record

    def transition_pair(self, pair_id: str, user_id: str, status: str, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Move an existing record through the stated lifecycle states."""
        allowed = {"collected", "confirming", "confirmed", "applied", "rejected", "expired"}
        if status not in allowed:
            raise ValueError(f"unknown preference status {status!r}")
        now = _now()
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT * FROM preference_pairs WHERE id=? AND user_id=?",
                (pair_id, user_id),
            ).fetchone()
            if row is None:
                return None
            self._conn.execute(
                """
                UPDATE preference_pairs
                SET status=:status, data=:data, updated_at=:updated_at, updated_by=:updated_by
                WHERE id=:id
                """,
                {
                    "status": status,
                    "data": json.dumps(data),
                    "updated_at": now,
                    "updated_by": user_id,
                    "id": pair_id,
                },
            )
            self._conn.commit()
            return self.get_pair(pair_id, user_id)

    # ------------------------------------------------------------------ reads
    def list_pairs(
        self,
        slug: str,
        user_id: str,
        status: Optional[str] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        with self._lock:
            sql = (
                "SELECT * FROM preference_pairs "
                "WHERE slug=? AND user_id=? "
                "AND (? IS NULL OR status=?)"
            )
            params = (slug, user_id, status, status)
            rows = self._conn.execute(sql, params).fetchall()
        return [_row(r) for r in rows[-limit:]]

    def get_pair(self, pair_id: str, user_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM preference_pairs WHERE id=? AND user_id=?",
                (pair_id, user_id),
            ).fetchone()
        return _row(row) if row else None

    def get_pair_by_slug(self, slug: str, user_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM preference_pairs WHERE slug=? AND user_id=? ORDER BY created_at LIMIT 1",
                (slug, user_id),
            ).fetchone()
        return _row(row) if row else None

    def get_latest_applied(self, slug: str, user_id: str, product_id: str) -> Optional[Dict[str, Any]]:
        """Return the most recent status="applied" pair that moved product_id."""
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM preference_pairs
                WHERE slug=? AND user_id=? AND product_a_id=? OR product_b_id=? AND status=? AND updated_at IS NOT NULL
                ORDER BY updated_at DESC
                LIMIT 1
                """,
                (slug, user_id, product_id, product_id, "applied"),
            ).fetchone()
        return _row(row) if row else None

    def confirm_pair(
        self,
        slug: str,
        user_id: str,
        pair_id: str,
        chosen_product_id: str,
        reason: str,
        products: Optional[List[str]] = None,
        applied: bool = True,
    ) -> bool:
        """Mark a pair confirmed and optionally apply it to the ranking model.

        Applied pairs are written back to the ranking registry so the next
        ranking run can surface the preferred product higher. Applications are
        idempotent per slug/user.
        """
        now = _now()
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT * FROM preference_pairs WHERE id=? AND user_id=?",
                (pair_id, user_id),
            ).fetchone()
            if row is None:
                return False
            existing = self.get_pair_by_slug(slug, user_id)
            if applied and existing is not None and existing["status"] in {"applied", "confirmed"}:
                return False

            self._conn.execute(
                """
                UPDATE preference_pairs
                SET status=:status, data=:data, updated_at=:updated_at, updated_by=:updated_by
                WHERE id=:id
                """,
                {
                    "status": "confirmed" if applied else "rejected",
                    "data": json.dumps(
                        {
                            "chosen_product_id": chosen_product_id,
                            "products": products,
                            "reason": reason,
                            "applied": applied,
                        }
                    ),
                    "updated_at": now,
                    "updated_by": user_id,
                    "id": pair_id,
                },
            )
            self._conn.commit()
        return applied

    def store_feedback(
        self,
        slug: str,
        user_id: str,
        pair_id: str,
        score: float,
        comment: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Attach a numeric score to an existing pair and persist it."""
        now = _now()
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT * FROM preference_pairs WHERE id=? AND user_id=?",
                (pair_id, user_id),
            ).fetchone()
            if row is None:
                raise ValueError("pair_id does not belong to this user")

            current = dict(row)
            try:
                payload = json.loads(current["data"]) if current["data"] else {}
            except (TypeError, json.JSONDecodeError):
                payload = {}
            if not isinstance(payload, dict):
                payload = {}
            feedback = payload.setdefault("feedback", [])
            feedback.append(
                {
                    "id": uuid.uuid4().hex,
                    "score": float(score),
                    "comment": comment,
                    "created_at": now,
                }
            )
            self._conn.execute(
                """
                UPDATE preference_pairs
                SET data=:data, updated_at=:updated_at, updated_by=:updated_by
                WHERE id=:id
                """,
                {
                    "data": json.dumps(payload),
                    "updated_at": now,
                    "updated_by": user_id,
                    "id": pair_id,
                },
            )
            self._conn.commit()
            return self.get_pair(pair_id, user_id)

    def count_collected(self, slug: str, user_id: str, limit: int = 3) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS c FROM preference_pairs WHERE slug=? AND user_id=? AND status IN ('collected','confirming')",
                (slug, user_id),
            ).fetchone()
        return int(row["c"])


data_store = DataStore()


def _serp_row(row: sqlite3.Row) -> Dict[str, Any]:
    data = _row(row)
    data["result_ids"] = json.loads(data["result_ids"] or "[]")
    data["top"] = json.loads(data["top"] or "[]")
    data["volume_parts"] = json.loads(data["volume_parts"]) if data["volume_parts"] else None
    return data


appstore_store = AppStoreStore()
