from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from fastapi import HTTPException


def _load_shim():
    path = Path(__file__).resolve().parents[1] / "scripts" / "serve_lora_openai.py"
    spec = importlib.util.spec_from_file_location("serve_lora_openai", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def shim(monkeypatch):
    module = _load_shim()
    monkeypatch.setattr(module, "_state", {"alias": "semester-lora"})
    monkeypatch.setattr(
        module, "_generate", lambda messages, max_tokens: ("{\"ok\": true}", 12, 5)
    )
    return module


def test_chat_completion_matches_openai_shape(shim):
    body = shim.chat_completions(
        {
            "model": "semester-lora",
            "messages": [{"role": "user", "content": "Return JSON"}],
            "max_tokens": 16,
        }
    )
    assert body["object"] == "chat.completion"
    assert body["model"] == "semester-lora"
    assert body["id"].startswith("chatcmpl-")
    assert body["choices"][0]["message"] == {
        "role": "assistant",
        "content": "{\"ok\": true}",
    }
    assert body["choices"][0]["finish_reason"] == "stop"
    assert body["usage"] == {
        "prompt_tokens": 12,
        "completion_tokens": 5,
        "total_tokens": 17,
    }


def test_chat_completion_requires_messages(shim):
    with pytest.raises(HTTPException) as exc:
        shim.chat_completions({"messages": []})
    assert exc.value.status_code == 400


def test_models_endpoint_uses_configured_alias(shim):
    listing = shim.models()
    assert listing["object"] == "list"
    assert listing["data"][0]["id"] == "semester-lora"
