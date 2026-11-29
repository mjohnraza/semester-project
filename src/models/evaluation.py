"""Evaluation models for RAG and LoRA benchmarks."""
from typing import Any, Dict, List
from pydantic import BaseModel, Field


class EvaluationQuery(BaseModel):
    query_id: str
    user_prompt: str
    category: str
    expected_top_ids: List[str]
    hard_constraints: Dict[str, Any] = Field(default_factory=dict)


class EvaluationMetrics(BaseModel):
    ndcg_at_5: float
    mrr: float
    precision_at_1: float
    precision_at_3: float
    precision_at_5: float
    constraint_satisfaction_rate: float
    hallucination_score: float
    avg_latency_ms: float


class ModelComparisonReport(BaseModel):
    baseline_zeroshot: EvaluationMetrics
    baseline_rag: EvaluationMetrics
    fine_tuned_lora_rag: EvaluationMetrics
    improvement_ndcg_pct: float
    improvement_mrr_pct: float
    summary: str
    # Provenance of the numbers above: which arms were really executed, how
    # each metric is defined, and whether a trained adapter took part.
    lora_adapter_loaded: bool = False
    evaluation_notes: List[str] = Field(default_factory=list)
    metric_definitions: Dict[str, str] = Field(default_factory=dict)
