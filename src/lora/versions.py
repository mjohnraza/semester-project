"""Versioning and rollback helpers for trained LoRA adapters.

Adapters are immutable snapshots under ``models/adapters/archive/<timestamp>``.
The active adapter lives at the configured path. Training archives the previous
complete adapter before overwriting it, and ``rollback_adapter`` restores one
of those snapshots.
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from src.config import settings


def _inspect_adapter(path):
    from src.lora.trainer import inspect_adapter

    return inspect_adapter(path)


def _archive_root() -> Path:
    return Path(settings.lora_adapter_path).resolve().parent / "archive"


def list_adapter_versions() -> List[Dict[str, Any]]:
    """Return archived adapter snapshots, newest first."""
    root = _archive_root()
    if not root.exists():
        return []
    versions: List[Dict[str, Any]] = []
    for path in sorted(root.iterdir(), reverse=True):
        if not path.is_dir():
            continue
        manifest_path = path / "training_manifest.json"
        manifest = {}
        if manifest_path.is_file():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                manifest = {}
        versions.append(
            {
                "name": path.name,
                "path": str(path),
                "complete": _inspect_adapter(path).complete,
                "base_model": manifest.get("base_model"),
                "adapter_type": manifest.get("adapter_type"),
                "train_loss": manifest.get("train_loss"),
                "finished_at": manifest.get("finished_at"),
            }
        )
    return versions


def archive_adapter(source: str | Path, label: str | None = None) -> Path | None:
    """Copy a complete adapter into the archive. Returns its path or None."""
    source_path = Path(source)
    if not _inspect_adapter(source_path).complete:
        return None
    root = _archive_root()
    root.mkdir(parents=True, exist_ok=True)
    timestamp = label or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    destination = root / timestamp
    suffix = 1
    while destination.exists():
        destination = root / f"{timestamp}-{suffix}"
        suffix += 1
    shutil.copytree(source_path, destination)
    return destination


def rollback_adapter(version_name: str, target: str | Path | None = None) -> Path:
    """Restore an archived adapter over the active adapter path."""
    target_path = Path(target or settings.lora_adapter_path)
    source_path = _archive_root() / version_name
    if not source_path.is_dir() or not _inspect_adapter(source_path).complete:
        raise FileNotFoundError(f"Unknown or incomplete adapter version: {version_name}")
    if target_path.exists():
        shutil.rmtree(target_path)
    shutil.copytree(source_path, target_path)

    # Drop any cached model/tokenizer so the restored weights are loaded.
    try:
        from src.lora.inference import invalidate_model_cache

        invalidate_model_cache(target_path)
    except Exception:  # pragma: no cover - cache invalidation is best-effort
        pass
    return target_path