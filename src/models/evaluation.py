"""Evaluation models for RAG, LoRA, and DeepEval benchmarks."""
from typing import Any, Dict, List, Optional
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


class DeepEvalMetricResult(BaseModel):
    name: str
    score: float
    threshold: float
    passed: bool
    reason: str
    evaluation_model: str


class DeepEvalTestCaseResult(BaseModel):
    query_id: str
    input: str
    actual_output: str
    expected_output: Optional[str] = None
    retrieval_context_count: int
    retrieval_context_preview: List[str] = Field(default_factory=list)
    passed: bool
    metrics: List[DeepEvalMetricResult]


class DeepEvalReport(BaseModel):
    deepeval_version: str
    judge_mode: str
    judge_model: str
    threshold: float
    total_cases: int
    passed_cases: int
    pass_rate: float
    metric_averages: Dict[str, float]
    test_cases: List[DeepEvalTestCaseResult]
    notes: List[str] = Field(default_factory=list)
    execution_time_ms: float


class DeepEvalCaseRequest(BaseModel):
    input: str
    actual_output: str
    retrieval_context: List[str] = Field(default_factory=list)
    expected_output: Optional[str] = None
    constraints: Dict[str, Any] = Field(default_factory=dict)
    judge_mode: str = "deterministic"
    threshold: Optional[float] = None
