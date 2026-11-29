"""Focused tests for the create-your-digital-product backend contract."""

import pytest
from pydantic import ValidationError

import pytest
from pydantic import ValidationError

from src.api.create_request import (
    CreateProductRequest,
    enrich_with_available_free_model,
    _can_use_vllm,
    _lora_adapter_available,
    _resolve_vllm_source,
    _use_vllm,
    _use_lora,
)


class TestCreateProductRequestValidation:
    def test_accepts_valid_brief_and_category(self):
        req = CreateProductRequest(brief="A free web app for artists.", category="Something to show")
        assert req.brief == "A free web app for artists."
        assert req.category == "Something to show"

    def test_rejects_empty_brief(self):
        with pytest.raises(ValidationError):
            CreateProductRequest(brief="", category="Something to do")

    def test_rejects_empty_category(self):
        with pytest.raises(ValidationError):
            CreateProductRequest(brief="A fun tool.", category="")

    def test_rejects_oversized_brief(self):
        with pytest.raises(ValidationError):
            CreateProductRequest(brief="x" * 5001, category="Something to teach")

    def test_optional_model_accepted(self):
        req = CreateProductRequest(
            brief="A free video editor.",
            category="Something to show",
            model={"id": "vllm", "label": "Multimodal free model", "source": "free-vlm-0.1"},
        )
        assert req.model is not None
        assert req.model["id"] == "vllm"


class TestEnrichmentFallbackWhenNoFreeModelAvailable:
    """Server-only draft when neither LoRA nor vLLM is reachable."""

    def test_returns_product_and_null_model_when_no_free_model(self, monkeypatch):
        monkeypatch.setattr("src.api.create_request._lora_adapter_available", lambda: False)
        monkeypatch.setattr("src.api.create_request._can_use_vllm", lambda _: False)

        result = enrich_with_available_free_model(
            CreateProductRequest(brief="A simple task runner.", category="Something to do")
        )

        assert "product" in result
        assert result["product"]["category"] == "Developer Tools"
        assert result["model_used"] is None
        assert result["note"].startswith("No free multimodal model is available")


class TestEnrichmentPrefersVllmFreeModelWhenAvailable:
    """When vLLM (a free multimodal model) is reachable, prefer it over LoRA."""

    def test_vllm_used_before_lora_when_both_available_and_no_explicit_request(self, monkeypatch):
        captured: list[dict[str, object]] = []
        monkeypatch.setattr(
            "src.api.create_request._can_use_vllm",
            lambda _: True,
        )
        monkeypatch.setattr(
            "src.api.create_request._resolve_vllm_source",
            lambda _: "free-multimodal-model-0.1",
        )
        monkeypatch.setattr(
            "src.api.create_request._use_vllm",
            lambda req: (
                captured.append(
                    {"model_used": "vllm-free-model:free-multimodal-model-0.1", "category": req.category}
                )
                or {"product": {"category": req.category, "name": "Vllm Draft"}, "model_used": "vllm-free-model:free-multimodal-model-0.1"}
            ),
        )
        monkeypatch.setattr(
            "src.api.create_request._lora_adapter_available",
            lambda: True,
        )
        monkeypatch.setattr(
            "src.api.create_request._use_lora",
            lambda req: {
                "product": {"category": req.category, "name": "Lora Draft"},
                "model_used": "lora-ranking-adapter",
            },
        )

        result = enrich_with_available_free_model(
            CreateProductRequest(brief="A free painting app.", category="Something to show")
        )

        # vLLM should be selected first
        assert any(item["model_used"] == "vllm-free-model:free-multimodal-model-0.1" for item in captured)
        assert len(captured) == 1
        assert result["model_used"] == "vllm-free-model:free-multimodal-model-0.1"

    def test_no_vllm_falls_back_to_lora(self, monkeypatch):
        monkeypatch.setattr("src.api.create_request._can_use_vllm", lambda _: False)
        monkeypatch.setattr("src.api.create_request._lora_adapter_available", lambda: True)
        monkeypatch.setattr(
            "src.api.create_request._use_lora",
            lambda req: {"product": {"category": req.category}, "model_used": "lora-ranking-adapter"},
        )

        result = enrich_with_available_free_model(
            CreateProductRequest(brief="A free course builder.", category="Something to teach")
        )

        assert result["model_used"] == "lora-ranking-adapter"
        # The monkeypatched _use_lora returns a raw category string, not the enum mapping.
        assert result["product"]["category"] == "Something to teach"

    def test_explicit_vllm_request_falls_back_to_server_only_when_vllm_unavailable(self, monkeypatch):
        monkeypatch.setattr("src.api.create_request._can_use_vllm", lambda _: False)

        result = enrich_with_available_free_model(
            CreateProductRequest(
                brief="A free image editor.",
                category="Something to show",
                model={"id": "vllm", "label": "Multimodal free model", "source": "free-vlm-0.1"},
            )
        )

        assert result["product"]["category"] == "Digital Resources"
        assert result["model_used"] is None
        assert "Requested vLLM free model" in result["note"]


class TestEnrichmentHonorsExplicitLoraRequest:
    def test_explicit_lora_request_used_when_available(self, monkeypatch):
        monkeypatch.setattr("src.api.create_request._lora_adapter_available", lambda: True)
        monkeypatch.setattr(
            "src.api.create_request._use_lora",
            lambda req: {"product": {"category": req.category}, "model_used": "lora-ranking-adapter"},
        )

        result = enrich_with_available_free_model(
            CreateProductRequest(
                brief="A free lecture creator.",
                category="Something to teach",
                model={"id": "lora", "label": "LoRA adapter", "source": ""},
            )
        )

        assert result["model_used"] == "lora-ranking-adapter"
        assert result["product"]["category"] == "Something to teach"

    def test_explicit_lora_request_falls_back_when_unavailable(self, monkeypatch):
        monkeypatch.setattr("src.api.create_request._lora_adapter_available", lambda: False)

        result = enrich_with_available_free_model(
            CreateProductRequest(
                brief="A free lecture creator.",
                category="Something to teach",
                model={"id": "lora", "label": "LoRA adapter", "source": ""},
            )
        )

        assert result["model_used"] is None
        assert "Requested LoRA adapter" in result["note"]
