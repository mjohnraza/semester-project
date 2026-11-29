"""Tests for LoRA/QLoRA configs, dataset generation, honest preflight, and artifacts."""
import json

import pytest

from src.config import settings
from src.lora import trainer as trainer_module
from src.lora.config import LoRAHyperparameters
from src.lora.dataset import LoRADatasetGenerator, validate_instruction_dataset
from src.lora.evaluation import RecommendationEvaluator
from src.lora.inference import LoRAInferenceEngine
from src.lora.trainer import (
    LoRATrainer,
    LoRATrainingUnavailable,
    inspect_adapter,
    training_readiness,
)
from src.lora.vllm_client import parse_ranked_ids


def test_parse_ranked_ids_recovers_fenced_and_prose_output():
    valid = ["a", "b", "c"]

    assert parse_ranked_ids('{"ranked_ids": ["c", "a"]}', valid) == ["c", "a", "b"]
    assert parse_ranked_ids('```json\n{"ranked_ids": ["b"]}\n```', valid) == ["b", "a", "c"]
    # A small model often explains first; recover IDs in order of appearance and
    # reject unknown IDs and duplicates.
    assert parse_ranked_ids("I would rank c, then a, then a again. Unknown: z", valid) == [
        "c",
        "a",
        "b",
    ]


def test_parse_ranked_ids_rejects_output_without_candidates():
    with pytest.raises(ValueError):
        parse_ranked_ids("```python\nimport requests\n```", ["a", "b"])


def test_lora_dataset_generation(tmp_path):
    test_jsonl = tmp_path / "train.jsonl"
    count = LoRADatasetGenerator.create_curated_dataset(str(test_jsonl))
    assert count > 0
    assert test_jsonl.exists()

    records = [json.loads(line) for line in test_jsonl.read_text(encoding="utf-8").splitlines() if line]
    assert len(records) == count
    for record in records:
        assert {"instruction", "input", "output"} <= set(record)
        payload = json.loads(record["output"])
        assert payload["ranked_ids"]


def test_trainer_refuses_when_training_is_disabled(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "lora_training_enabled", False)
    monkeypatch.setattr(trainer_module, "missing_training_dependencies", lambda: [])

    output_dir = tmp_path / "adapters"
    trainer = LoRATrainer(LoRAHyperparameters(output_dir=str(output_dir)))

    with pytest.raises(LoRATrainingUnavailable) as excinfo:
        trainer.train(dataset_path=str(tmp_path / "train.jsonl"))

    assert "LORA_TRAINING_ENABLED" in str(excinfo.value)
    assert not (output_dir / "adapter_config.json").exists()
    assert not (output_dir / "adapter_model.safetensors").exists()


def test_trainer_refuses_without_available_model_or_download(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "lora_training_enabled", True)
    monkeypatch.setattr(settings, "lora_allow_model_download", False)
    monkeypatch.setattr(settings, "lora_training_model", str(tmp_path / "missing-model"))
    monkeypatch.setattr(trainer_module, "missing_training_dependencies", lambda: [])

    dataset = tmp_path / "train.jsonl"
    LoRADatasetGenerator.create_curated_dataset(str(dataset))
    output_dir = tmp_path / "adapters"

    trainer = LoRATrainer(LoRAHyperparameters(output_dir=str(output_dir)))
    with pytest.raises(LoRATrainingUnavailable) as excinfo:
        trainer.train(dataset_path=str(dataset))

    assert "not available locally" in str(excinfo.value)
    assert not (output_dir / "adapter_config.json").exists()


def test_training_readiness_lists_actionable_blockers(monkeypatch):
    monkeypatch.setattr(settings, "lora_training_enabled", False)
    monkeypatch.setattr(settings, "lora_allow_model_download", False)
    monkeypatch.setattr(settings, "lora_training_model", "/definitely/not/a/model")
    monkeypatch.setattr(trainer_module, "missing_training_dependencies", lambda: [])

    readiness = training_readiness()

    assert readiness["ready"] is False
    assert any("LORA_TRAINING_ENABLED" in blocker for blocker in readiness["blockers"])
    assert any("not available locally" in blocker for blocker in readiness["blockers"])
    assert readiness["model"] == "/definitely/not/a/model"


def test_adapter_detection_requires_real_weights(tmp_path):
    adapter_dir = tmp_path / "adapter"
    adapter_dir.mkdir()
    base_dir = tmp_path / "base-model"
    base_dir.mkdir()
    (adapter_dir / "adapter_config.json").write_text(
        json.dumps({"base_model_name_or_path": str(base_dir)}), encoding="utf-8"
    )

    # A metadata-only directory must never count as a trained adapter.
    assert inspect_adapter(adapter_dir).complete is False
    assert LoRAInferenceEngine(adapter_path=str(adapter_dir)).is_loaded is False

    (adapter_dir / "adapter_model.safetensors").write_bytes(b"not-a-real-tensor")
    assert inspect_adapter(adapter_dir).complete is True
    assert LoRAInferenceEngine(adapter_path=str(adapter_dir)).is_loaded is True


@pytest.mark.asyncio
async def test_benchmark_measures_every_arm_honestly():
    report = await RecommendationEvaluator.run_comparative_benchmark()

    assert report.baseline_zeroshot.ndcg_at_5 >= 0.0
    assert report.baseline_rag.ndcg_at_5 >= 0.0
    # Latency is timed, not a literal.
    assert report.baseline_rag.avg_latency_ms > 0
    assert report.baseline_zeroshot.avg_latency_ms >= 0
    # Metric definitions are published with the numbers.
    assert "ndcg_at_5" in report.metric_definitions
    # No adapter weights exist here, so the LoRA arm must mirror RAG and claim
    # no adapter improvement.
    assert report.lora_adapter_loaded is False
    assert report.improvement_ndcg_pct == 0.0
    assert report.fine_tuned_lora_rag.ndcg_at_5 == report.baseline_rag.ndcg_at_5
    assert any("adapter" in note.lower() for note in report.evaluation_notes)


def test_validate_instruction_dataset_catches_bad_records(tmp_path):
    dataset = tmp_path / "bad.jsonl"
    dataset.write_text('{"instruction": "x", "input": "y", "output": "not-json"}\n', encoding="utf-8")
    errors = validate_instruction_dataset(str(dataset))
    assert errors
    assert any("output is not JSON" in error for error in errors)


def test_validate_instruction_dataset_accepts_curated_dataset(tmp_path):
    dataset = tmp_path / "train.jsonl"
    LoRADatasetGenerator.create_curated_dataset(str(dataset))
    assert validate_instruction_dataset(str(dataset)) == []


def test_engine_reports_unloaded_when_base_model_missing(tmp_path):
    adapter_dir = tmp_path / "adapter"
    adapter_dir.mkdir()
    (adapter_dir / "adapter_config.json").write_text(
        json.dumps({"base_model_name_or_path": str(tmp_path / "missing-base")}), encoding="utf-8"
    )
    (adapter_dir / "adapter_model.safetensors").write_bytes(b"weights")
    engine = LoRAInferenceEngine(adapter_path=str(adapter_dir))
    assert engine.is_loaded is False
    assert engine.base_model_available is False
