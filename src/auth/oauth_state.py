"""Durable OAuth 2.0 state for refresh tokens and revoked access tokens.

Refresh tokens and revocations are kept in SQLite (stdlib) rather than process
memory so that a restart cannot resurrect a revoked token, and multiple worker
processes observe the same denylist. Authorization codes and session listings
remain in memory because they are short-lived or informational.
"""
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.config import settings


class OAuthStateStore:
    """SQLite-backed store for refresh tokens and revoked access-token IDs."""

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = Path(db_path or settings.oauth_state_file)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS revoked_tokens (
                    jti TEXT PRIMARY KEY,
                    expires_at INTEGER NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS refresh_tokens (
                    token_hash TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    client_id TEXT NOT NULL,
                    scopes TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    expires_at INTEGER NOT NULL,
                    revoked INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            self._conn.commit()

    def close(self) -> None:
        """Close the underlying connection."""
        with self._lock:
            self._conn.close()

    # --- revoked access tokens -------------------------------------------

    def revoke_jti(self, jti: str, expires_at: int) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO revoked_tokens (jti, expires_at) VALUES (?, ?)",
                (jti, int(expires_at)),
            )
            self._conn.commit()

    def is_jti_revoked(self, jti: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM revoked_tokens WHERE jti = ?", (jti,)
            ).fetchone()
            return row is not None

    # --- refresh tokens ---------------------------------------------------

    def save_refresh_token(
        self,
        token_hash: str,
        user_id: str,
        client_id: str,
        scopes: List[str],
        session_id: str,
        expires_at: int,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO refresh_tokens
                    (token_hash, user_id, client_id, scopes, session_id, expires_at, revoked)
                VALUES (?, ?, ?, ?, ?, ?, 0)
                """,
                (token_hash, user_id, client_id, " ".join(scopes), session_id, int(expires_at)),
            )
            self._conn.commit()

    def get_refresh_token(self, token_hash: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM refresh_tokens WHERE token_hash = ?", (token_hash,)
            ).fetchone()
        return dict(row) if row else None

    def revoke_refresh_token(self, token_hash: str) -> Optional[Dict[str, Any]]:
        """Mark a refresh token revoked and return its record (if it existed)."""
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM refresh_tokens WHERE token_hash = ?", (token_hash,)
            ).fetchone()
            if not row:
                return None
            self._conn.execute(
                "UPDATE refresh_tokens SET revoked = 1 WHERE token_hash = ?", (token_hash,)
            )
            self._conn.commit()
        return dict(row)

    # --- housekeeping -----------------------------------------------------

    def prune_expired(self) -> None:
        """Drop expired revocation and refresh-token rows."""
        now = int(time.time())
        with self._lock:
            self._conn.execute("DELETE FROM revoked_tokens WHERE expires_at <= ?", (now,))
            self._conn.execute("DELETE FROM refresh_tokens WHERE expires_at <= ?", (now,))
            self._conn.commit()


oauth_state = OAuthStateStore()
