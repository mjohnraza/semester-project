"""LoRA adapter loading and local inference.

``LoRAInferenceEngine.rerank`` loads the base model plus the trained PEFT
adapter and generates a JSON ranking. The legacy ``predict_rankings`` heuristic
is retained only for the existing benchmark harness and is explicitly not
adapter inference.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from src.config import settings
from src.lora.config import default_lora_config
from src.lora.trainer import inspect_adapter
from src.models.product import DigitalProduct
from src.models.query import UserQuery

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = (
    "You are an expert digital-product recommendation ranking model. Rank only the "
    "candidate products provided from best to worst match for the user request. Enforce "
    "every stated constraint, never invent products, prices, or features, and reply with "
    'JSON only in the form {"ranked_ids": ["candidate-id", ...]}.'
)


class LoRAInferenceUnavailable(RuntimeError):
    """Raised when no trained adapter can be loaded for inference."""


_MODEL_CACHE: dict = {}


class LoRAInferenceEngine:
    """Loads a trained PEFT adapter and ranks candidates with the fine-tuned model."""

    def __init__(self, adapter_path: Optional[str] = None, base_model: Optional[str] = None):
        self.adapter_path = Path(adapter_path or settings.lora_adapter_path)
        self.base_model = base_model
        self._model = None
        self._tokenizer = None
        self._device = None

    @property
    def is_loaded(self) -> bool:
        """True only when adapter artifacts exist AND their base model is usable.

        An adapter whose base model cannot be loaded (missing local directory or
        downloads disabled) is reported as not loaded instead of failing later
        during inference.
        """
        if not inspect_adapter(self.adapter_path).complete:
            return False
        return self.base_model_available

    @property
    def base_model_available(self) -> bool:
        """Whether the base model the adapter was trained on can actually be loaded."""
        base_model = self._resolve_base_model()
        if Path(base_model).exists():
            return True
        # Allow a Hugging Face identifier to be fetched when downloads are enabled.
        return bool(settings.lora_allow_model_download)

    def _resolve_base_model(self) -> str:
        if self.base_model:
            return self.base_model
        config_file = self.adapter_path / "adapter_config.json"
        if config_file.is_file():
            try:
                payload = json.loads(config_file.read_text(encoding="utf-8"))
                base = payload.get("base_model_name_or_path")
                if isinstance(base, str) and base.strip():
                    return base.strip()
            except (OSError, ValueError):
                logger.warning("Could not read base model from %s", config_file)
        return settings.lora_training_model or settings.base_llm_model

    def _ensure_loaded(self) -> None:
        if self._model is not None and self._tokenizer is not None:
            return
        cache_key = (str(self.adapter_path), self._resolve_base_model())
        cached = _MODEL_CACHE.get(cache_key)
        if cached is not None:
            self._model, self._tokenizer, self._device = cached
            return
        if not self.is_loaded:
            raise LoRAInferenceUnavailable(
                f"No trained adapter weights found in {self.adapter_path}. "
                "Train an adapter before running local inference."
            )

        import torch
        from peft import PeftModel
        from transformers import AutoModelForCausalLM, AutoTokenizer

        base_model = self._resolve_base_model()
        tokenizer_source = (
            str(self.adapter_path)
            if (self.adapter_path / "tokenizer_config.json").is_file()
            else base_model
        )
        try:
            tokenizer = AutoTokenizer.from_pretrained(tokenizer_source, use_fast=True)
            if tokenizer.pad_token is None:
                tokenizer.pad_token = tokenizer.eos_token

            load_kwargs = {}
            if torch.cuda.is_available():
                load_kwargs["device_map"] = "auto"
            model = AutoModelForCausalLM.from_pretrained(base_model, **load_kwargs)
            model = PeftModel.from_pretrained(model, str(self.adapter_path))
            model.eval()
        except Exception as exc:  # noqa: BLE001 - surface an actionable adapter error
            raise LoRAInferenceUnavailable(
                f"Could not load adapter '{self.adapter_path}' on base model "
                f"'{base_model}': {exc}. Check LORA_TRAINING_MODEL and the adapter files."
            ) from exc

        self._model = model
        self._tokenizer = tokenizer
        self._device = next(model.parameters()).device
        _MODEL_CACHE[cache_key] = (self._model, self._tokenizer, self._device)

    def rerank(
        self,
        query: UserQuery,
        candidates: Sequence[Tuple[DigitalProduct, float]],
        max_new_tokens: int = 256,
    ) -> List[str]:
        """Return candidate IDs ordered by the fine-tuned adapter."""
        if not candidates:
            return []
        self._ensure_loaded()

        import torch

        blocks = []
        for product, _score in candidates:
            blocks.append(
                f"- ID: {product.id}\n"
                f"  Name: {product.name}\n"
                f"  Category: {product.category.value}\n"
                f"  Pricing: {product.pricing.model.value} "
                f"(${product.pricing.starting_price_usd_monthly}/mo, "
                f"free tier: {product.pricing.free_tier_available})\n"
                f"  License: {product.license or 'unknown'}\n"
                f"  Features: {', '.join(product.features[:8])}\n"
                f"  URL: {product.source_url}"
            )

        user_prompt = (
            f"User Request: {query.raw_query}\n\n"
            f"Mandatory constraints: category={query.category.value if query.category else 'any'}; "
            f"max_monthly_budget={query.max_monthly_budget}; "
            f"must_have_open_source={query.must_have_open_source}; "
            f"required_features={query.required_features}\n\n"
            f"Retrieved Candidates:\n" + "\n\n".join(blocks) + "\n\n"
            "Task: Return ranked candidate IDs from best to worst. Return JSON only."
        )

        messages = [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ]
        if getattr(self._tokenizer, "chat_template", None):
            prompt = self._tokenizer.apply_chat_template(
                messages, tokenize=False, add_generation_prompt=True
            )
        else:
            prompt = f"{_SYSTEM_PROMPT}\n\n{user_prompt}\n\n"

        inputs = self._tokenizer(prompt, return_tensors="pt").to(self._device)
        with torch.inference_mode():
            output = self._model.generate(
                **inputs,
                max_new_tokens=max_new_tokens,
                do_sample=False,
                pad_token_id=self._tokenizer.pad_token_id or self._tokenizer.eos_token_id,
            )
        generated = self._tokenizer.decode(
            output[0][inputs["input_ids"].shape[1] :], skip_special_tokens=True
        )

        from src.lora.vllm_client import parse_ranked_ids

        try:
            return parse_ranked_ids(generated, [product.id for product, _ in candidates])
        except ValueError as exc:
            raise LoRAInferenceUnavailable(
                f"Adapter output could not be parsed as a ranking: {exc}. "
                f"Generated text: {generated[:200]!r}"
            ) from exc

    def predict_rankings(
        self,
        candidates: List[Tuple[DigitalProduct, float]],
        query: UserQuery,
    ) -> List[Tuple[DigitalProduct, float]]:
        """Legacy heuristic ordering used by the benchmark harness.

        This is **not** adapter inference. Use :meth:`rerank` for the trained
        adapter; this method exists only until the benchmark is rewritten.
        """
        scored: List[Tuple[DigitalProduct, float]] = []

        for prod, base_sim in candidates:
            score = base_sim * 0.50

            if (
                query.max_monthly_budget is not None
                and (prod.pricing.starting_price_usd_monthly or 0.0) <= query.max_monthly_budget
            ):
                score += 0.25
            elif prod.pricing.free_tier_available:
                score += 0.15

            if query.must_have_open_source and prod.pricing.model.value == "Open Source":
                score += 0.20
            else:
                score += 0.10

            score += prod.popularity_score * 0.05
            scored.append((prod, min(max(score, 0.0), 1.0)))

        scored.sort(key=lambda x: x[1], reverse=True)
        return scored


lora_inference = LoRAInferenceEngine()
