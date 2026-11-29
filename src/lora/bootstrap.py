"""Helpers for downloading and checking the small LoRA base model."""
from __future__ import annotations

import urllib.parse
import urllib.request
from pathlib import Path
from typing import List

MODELSCOPE_REPO = "HuggingFaceTB/SmolLM2-135M-Instruct"
MODELSCOPE_REVISION = "master"
BASE_MODEL_FILES = [
    "config.json",
    "model.safetensors",
    "tokenizer.json",
    "tokenizer_config.json",
    "generation_config.json",
    "special_tokens_map.json",
]


def base_model_status(path: str) -> dict:
    model_path = Path(path)
    present = [name for name in BASE_MODEL_FILES if (model_path / name).is_file()]
    missing = [name for name in BASE_MODEL_FILES if name not in present]
    return {
        "path": str(model_path),
        "exists": model_path.exists(),
        "present_files": present,
        "missing_files": missing,
        "complete": model_path.exists() and not missing,
    }


def download_base_model(target: str, files: List[str] | None = None, overwrite: bool = False) -> Path:
    target_path = Path(target)
    target_path.mkdir(parents=True, exist_ok=True)
    for filename in files or BASE_MODEL_FILES:
        destination = target_path / filename
        if destination.exists() and not overwrite:
            continue
        encoded = urllib.parse.quote(filename, safe="")
        url = (
            f"https://www.modelscope.cn/api/v1/models/{MODELSCOPE_REPO}/repo"
            f"?Revision={MODELSCOPE_REVISION}&FilePath={encoded}"
        )
        urllib.request.urlretrieve(url, destination)
    return target_path