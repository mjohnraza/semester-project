export interface EvaluationMetrics {
  ndcg_at_5: number;
  mrr: number;
  precision_at_1: number;
  precision_at_3: number;
  precision_at_5: number;
  constraint_satisfaction_rate: number;
  hallucination_score: number;
  avg_latency_ms: number;
}

export interface ModelComparisonReport {
  baseline_zeroshot: EvaluationMetrics;
  baseline_rag: EvaluationMetrics;
  fine_tuned_lora_rag: EvaluationMetrics;
  improvement_ndcg_pct: number;
  improvement_mrr_pct: number;
  summary: string;
  lora_adapter_loaded: boolean;
  evaluation_notes: string[];
  metric_definitions: Record<string, string>;
}

export interface DeepEvalMetricResult {
  name: string;
  score: number;
  threshold: number;
  passed: boolean;
  reason: string;
  evaluation_model: string;
}

export interface DeepEvalTestCaseResult {
  query_id: string;
  input: string;
  actual_output: string;
  expected_output?: string | null;
  retrieval_context_count: number;
  retrieval_context_preview: string[];
  passed: boolean;
  metrics: DeepEvalMetricResult[];
}

export interface DeepEvalReport {
  deepeval_version: string;
  judge_mode: string;
  judge_model: string;
  threshold: number;
  total_cases: number;
  passed_cases: number;
  pass_rate: number;
  metric_averages: Record<string, number>;
  test_cases: DeepEvalTestCaseResult[];
  notes: string[];
  execution_time_ms: number;
}

export interface AuditEvent {
  event_id: string;
  trace_id: string;
  span_id: string;
  event_type: string;
  agent_name: string;
  timestamp: string;
  payload: Record<string, unknown>;
  latency_ms?: number | null;
  status: string;
  error_message?: string | null;
}

export interface LoRAStatusResponse {
  adapter_loaded: boolean;
  base_model_available: boolean;
  adapter_path?: string;
  adapter_files?: string[];
  base_model: string;
  hyperparameters: Record<string, unknown>;
  training_ready?: boolean;
  training_blockers?: string[];
  training_notes?: string[];
  quantization?: string;
}

export interface CacheStats {
  entries: number;
  hits: number;
  misses: number;
  ttl_seconds: number;
}

export interface ObservabilitySummary {
  service: string;
  app_env: string;
  catalog_size: number;
  embeddings_backend: string;
  lora_adapter_loaded: boolean;
  telemetry: {
    otel_service_name: string;
    otel_enabled: boolean;
    otel_audit_log_enabled: boolean;
    otel_audit_log_file: string;
    sentry_enabled: boolean;
    sentry_environment: string;
    sentry_traces_sample_rate: number;
  };
  deepeval: {
    enabled: boolean;
    version: string;
    judge_mode: string;
    threshold: number;
    telemetry_opt_out: boolean;
  };
  caches: Record<string, CacheStats>;
  tool_guard: {
    tracked_calls: number;
    window_seconds: number;
    max_repeats: number;
  };
  usage: {
    input_tokens: number;
    output_tokens: number;
    total_tokens: number;
    requests: number;
    cached_requests: number;
    estimated_cost_usd: number;
    token_budget_per_run: number;
    input_cost_per_1k_usd: number;
    output_cost_per_1k_usd: number;
    ai_agent_enabled: boolean;
  };
  audit_stats: {
    sampled_events: number;
    by_status: Record<string, number>;
    avg_latency_ms: number | null;
    by_agent: Record<
      string,
      { count: number; errors: number; avg_latency_ms: number | null }
    >;
    recent_traces: Array<{
      trace_id: string;
      event_count: number;
      agents: string[];
      status: string;
      latest_timestamp: string;
    }>;
  };
}
