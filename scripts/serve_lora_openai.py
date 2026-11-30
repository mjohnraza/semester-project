"""Serve the fine-tuned SmolLM2 LoRA on an OpenAI-compatible API (CPU).

vLLM does not run natively on Windows. This small server exposes the same
``/v1/chat/completions`` contract the app already uses, loading the local PEFT
adapter so the LangGraph advisors and LoRA reranker run the actual fine-tuned
model.

    python scripts/serve_lora_openai.py --port 8001
"""
from __future__ import annotations

import argparse
import os
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import torch
import uvicorn
from fastapi import FastAPI, HTTPException
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

from src.config import settings

app = FastAPI(title="SmolLM2 LoRA OpenAI shim")
_lock = threading.Lock()
_state: Dict[str, Any] = {}


def _load() -> None:
    base = settings.base_llm_model
    adapter = settings.lora_adapter_path
    started = time.perf_counter()
    tokenizer = AutoTokenizer.from_pretrained(base, local_files_only=True)
    model = AutoModelForCausalLM.from_pretrained(
        base, local_files_only=True, torch_dtype=torch.float32
    )
    model = PeftModel.from_pretrained(model, adapter)
    model.eval()
    _state.update(
        tokenizer=tokenizer,
        model=model,
        alias=os.getenv("VLLM_MODEL", settings.vllm_model),
        load_seconds=round(time.perf_counter() - started, 2),
    )
    print(
        f"loaded {base} + {adapter} as {_state['alias']} "
        f"in {_state['load_seconds']}s",
        flush=True,
    )


def _generate(messages: List[Dict[str, str]], max_tokens: int) -> tuple[str, int, int]:
    tokenizer = _state["tokenizer"]
    model = _state["model"]
    try:
        prompt = tokenizer.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True
        )
    except Exception:  # noqa: BLE001 - base tokenizer may lack a template
        prompt = "\n".join(f"{m.get('role', 'user')}: {m.get('content', '')}" for m in messages)
        prompt += "\nassistant:"
    inputs = tokenizer(prompt, return_tensors="pt", truncation=True, max_length=4096)
    with _lock, torch.inference_mode():
        output = model.generate(
            **inputs,
            max_new_tokens=max(1, min(int(max_tokens), 512)),
            do_sample=False,
            pad_token_id=tokenizer.eos_token_id,
        )
    new_tokens = output[0][inputs["input_ids"].shape[1] :]
    text = tokenizer.decode(new_tokens, skip_special_tokens=True)
    return text, int(inputs["input_ids"].shape[1]), int(new_tokens.shape[0])


@app.get("/health")
def health() -> Dict[str, Any]:
    return {
        "status": "ok" if _state else "loading",
        "model": _state.get("alias", settings.vllm_model),
        "base_model": settings.base_llm_model,
        "adapter": settings.lora_adapter_path,
        "device": "cpu",
    }


@app.get("/v1/models")
def models() -> Dict[str, Any]:
    return {
        "object": "list",
        "data": [{"id": _state.get("alias", settings.vllm_model), "object": "model", "owned_by": "local"}],
    }


@app.post("/v1/chat/completions")
def chat_completions(payload: Dict[str, Any]) -> Dict[str, Any]:
    if not _state:
        raise HTTPException(status_code=503, detail="Model still loading.")
    messages = payload.get("messages") or []
    if not isinstance(messages, list) or not messages:
        raise HTTPException(status_code=400, detail="messages is required.")
    text, prompt_tokens, completion_tokens = _generate(
        messages, int(payload.get("max_tokens") or 256)
    )
    return {
        "id": f"chatcmpl-{uuid.uuid4().hex[:12]}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": _state.get("alias", settings.vllm_model),
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": text},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8001)
    args = parser.parse_args()
    _load()
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
