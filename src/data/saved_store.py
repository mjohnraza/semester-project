"""Per-user saved shortlist, Vault (with live web snapshots), and viewing history persistence."""
import json
import secrets
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.config import settings
from src.models.auth import HistoryEntryRecord, SavedProductRecord, VaultItemRecord
from src.models.product import DigitalProduct


class SavedProductsStore:
    """Stores personal product bookmarks scoped by authenticated user_id."""

    def __init__(self, data_file: Optional[str] = None):
        self.data_file = Path(data_file or settings.saved_data_file)
        self._lock = threading.RLock()
        self._items: List[SavedProductRecord] = []
        self._load()

    def _load(self) -> None:
        with self._lock:
            if not self.data_file.exists():
                self._items = []
                return
            try:
                raw = json.loads(self.data_file.read_text(encoding="utf-8"))
                self._items = [SavedProductRecord(**entry) for entry in raw]
            except Exception:
                self._items = []

    def _save(self) -> None:
        self.data_file.parent.mkdir(parents=True, exist_ok=True)
        payload = [item.model_dump(mode="json") for item in self._items]
        self.data_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def list_for_user(self, user_id: str) -> List[SavedProductRecord]:
        with self._lock:
            return [item for item in self._items if item.user_id == user_id]

    def save_for_user(self, user_id: str, product_id: str, note: Optional[str] = None) -> SavedProductRecord:
        with self._lock:
            for existing in self._items:
                if existing.user_id == user_id and existing.product_id == product_id:
                    existing.note = note
                    self._save()
                    return existing
            record = SavedProductRecord(user_id=user_id, product_id=product_id, note=note)
            self._items.append(record)
            self._save()
            return record

    def remove_for_user(self, user_id: str, product_id: str) -> bool:
        with self._lock:
            before = len(self._items)
            self._items = [
                item for item in self._items
                if not (item.user_id == user_id and item.product_id == product_id)
            ]
            removed = len(self._items) < before
            if removed:
                self._save()
            return removed


class VaultStore:
    """Stores full DigitalProduct snapshots (including live web search results) per user."""

    def __init__(self, data_file: Optional[str] = None):
        self.data_file = Path(data_file or settings.vault_data_file)
        self._lock = threading.RLock()
        self._items: List[VaultItemRecord] = []
        self._load()

    def _load(self) -> None:
        with self._lock:
            if not self.data_file.exists():
                self._items = []
                return
            try:
                raw = json.loads(self.data_file.read_text(encoding="utf-8"))
                self._items = [VaultItemRecord(**entry) for entry in raw]
            except Exception:
                self._items = []

    def _save(self) -> None:
        self.data_file.parent.mkdir(parents=True, exist_ok=True)
        payload = [item.model_dump(mode="json") for item in self._items]
        self.data_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def list_for_user(self, user_id: str) -> List[VaultItemRecord]:
        with self._lock:
            return [item for item in reversed(self._items) if item.user_id == user_id]

    def save_item(self, user_id: str, product: DigitalProduct, note: Optional[str] = None) -> VaultItemRecord:
        with self._lock:
            for existing in self._items:
                if existing.user_id == user_id and existing.product_id == product.id:
                    existing.product = product
                    existing.note = note
                    self._save()
                    return existing
            record = VaultItemRecord(
                user_id=user_id,
                product_id=product.id,
                product=product,
                note=note,
            )
            self._items.append(record)
            self._save()
            return record

    def remove_item(self, user_id: str, product_id: str) -> bool:
        with self._lock:
            before = len(self._items)
            self._items = [
                item for item in self._items
                if not (item.user_id == user_id and item.product_id == product_id)
            ]
            removed = len(self._items) < before
            if removed:
                self._save()
            return removed


class ViewingHistoryStore:
    """Persists per-user search and viewed recommendation history."""

    def __init__(self, data_file: Optional[str] = None):
        self.data_file = Path(data_file or settings.history_data_file)
        self._lock = threading.RLock()
        self._entries: List[HistoryEntryRecord] = []
        self._load()

    def _load(self) -> None:
        with self._lock:
            if not self.data_file.exists():
                self._entries = []
                return
            try:
                raw = json.loads(self.data_file.read_text(encoding="utf-8"))
                self._entries = [HistoryEntryRecord(**entry) for entry in raw]
            except Exception:
                self._entries = []

    def _save(self) -> None:
        self.data_file.parent.mkdir(parents=True, exist_ok=True)
        payload = [entry.model_dump(mode="json") for entry in self._entries[-200:]]
        self.data_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def record_search(
        self,
        user_id: str,
        query: str,
        top_items: List[Dict[str, Any]],
    ) -> HistoryEntryRecord:
        with self._lock:
            entry = HistoryEntryRecord(
                id=f"hist_{secrets.token_hex(6)}",
                user_id=user_id,
                query=query,
                result_count=len(top_items),
                top_items=top_items[:6],
            )
            self._entries.append(entry)
            if len(self._entries) > 200:
                self._entries = self._entries[-200:]
            self._save()
            return entry

    def list_for_user(self, user_id: str, limit: int = 40) -> List[HistoryEntryRecord]:
        with self._lock:
            user_entries = [e for e in reversed(self._entries) if e.user_id == user_id]
            return user_entries[:limit]

    def clear_for_user(self, user_id: str) -> int:
        with self._lock:
            before = len(self._entries)
            self._entries = [e for e in self._entries if e.user_id != user_id]
            removed = before - len(self._entries)
            if removed > 0:
                self._save()
            return removed


saved_store = SavedProductsStore()
vault_store = VaultStore()
history_store = ViewingHistoryStore()
