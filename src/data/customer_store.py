"""Persistent customer profiles captured on the Serve You page."""
import json
import secrets
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from src.config import settings
from src.data.persistence import atomic_write_json
from src.models.customer import CustomerProfile, CustomerProfileCreate


def _clean_list(items: List[str]) -> List[str]:
    """Trim, drop blanks, and de-duplicate while preserving order."""
    cleaned: List[str] = []
    for item in items:
        text = (item or "").strip()
        if text and text not in cleaned:
            cleaned.append(text)
    return cleaned[:20]


class CustomerProfileStore:
    """Stores customer profiles scoped by owner user_id."""

    def __init__(self, data_file: Optional[str] = None):
        self.data_file = Path(data_file or settings.customer_data_file)
        self._lock = threading.RLock()
        self._items: List[CustomerProfile] = []
        self._load()

    def _load(self) -> None:
        with self._lock:
            if not self.data_file.exists():
                self._items = []
                return
            try:
                raw = json.loads(self.data_file.read_text(encoding="utf-8"))
                self._items = [CustomerProfile(**entry) for entry in raw]
            except Exception:
                self._items = []

    def _save(self) -> None:
        payload = [item.model_dump(mode="json") for item in self._items]
        atomic_write_json(self.data_file, payload)

    def list_for_user(self, user_id: str) -> List[CustomerProfile]:
        with self._lock:
            return [item for item in reversed(self._items) if item.user_id == user_id]

    def get_for_user(self, user_id: str, profile_id: str) -> Optional[CustomerProfile]:
        with self._lock:
            for item in self._items:
                if item.user_id == user_id and item.id == profile_id:
                    return item
            return None

    def create_for_user(self, user_id: str, payload: CustomerProfileCreate) -> CustomerProfile:
        with self._lock:
            profile = CustomerProfile(
                id=f"cust_{secrets.token_hex(6)}",
                user_id=user_id,
                name=payload.name.strip(),
                evidence=list(payload.evidence),
                segment=(payload.segment or "").strip() or None,
                contact=(payload.contact or "").strip() or None,
                pain_points=_clean_list(payload.pain_points),
                symptoms=_clean_list(payload.symptoms),
                root_cause=(payload.root_cause or "").strip() or None,
                notes=(payload.notes or "").strip() or None,
            )
            self._items.append(profile)
            self._save()
            return profile

    def update_for_user(
        self, user_id: str, profile_id: str, payload: CustomerProfileCreate
    ) -> Optional[CustomerProfile]:
        with self._lock:
            profile = self.get_for_user(user_id, profile_id)
            if profile is None:
                return None
            profile.name = payload.name.strip()
            profile.evidence = list(payload.evidence)
            profile.segment = (payload.segment or "").strip() or None
            profile.contact = (payload.contact or "").strip() or None
            profile.pain_points = _clean_list(payload.pain_points)
            profile.symptoms = _clean_list(payload.symptoms)
            profile.root_cause = (payload.root_cause or "").strip() or None
            profile.notes = (payload.notes or "").strip() or None
            profile.updated_at = datetime.now(timezone.utc)
            self._save()
            return profile

    def remove_for_user(self, user_id: str, profile_id: str) -> bool:
        with self._lock:
            before = len(self._items)
            self._items = [
                item
                for item in self._items
                if not (item.user_id == user_id and item.id == profile_id)
            ]
            removed = len(self._items) < before
            if removed:
                self._save()
            return removed


customer_store = CustomerProfileStore()
