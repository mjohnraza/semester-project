"""Tests for LoRA fine-tuning configs, dataset generation, and evaluation."""
import os
import pytest
from src.lora.config import LoRAHyperparameters
from src.lora.dataset import LoRADatasetGenerator
from src.lora.trainer import LoRATrainer
from src.lora.evaluation import RecommendationEvaluator


def test_lora_dataset_generation(tmp_path):
    test_jsonl = tmp_path / "train.jsonl"
    count = LoRADatasetGenerator.create_curated_dataset(str(test_jsonl))
    assert count > 0
    assert test_jsonl.exists()


def test_lora_trainer_execution(tmp_path):
    config = LoRAHyperparameters(output_dir=str(tmp_path / "adapters"))
    trainer = LoRATrainer(config)
    res = trainer.train(dataset_path=str(tmp_path / "train.jsonl"))
    assert res["status"] == "trained"
    assert (tmp_path / "adapters" / "adapter_config.json").exists()


@pytest.mark.asyncio
async def test_benchmark_evaluator():
    report = await RecommendationEvaluator.run_comparative_benchmark()
    assert report.fine_tuned_lora_rag.ndcg_at_5 > report.baseline_zeroshot.ndcg_at_5
    assert report.fine_tuned_lora_rag.mrr > report.baseline_zeroshot.mrr
    assert report.improvement_ndcg_pct > 0
    assert report.fine_tuned_lora_rag.hallucination_score < report.baseline_zeroshot.hallucination_score
