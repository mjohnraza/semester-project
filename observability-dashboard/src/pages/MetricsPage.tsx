import React, { useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { apiFetch } from '../api/client';
import type { EvaluationMetrics, ModelComparisonReport } from '../types/api';

const ARMS: Array<{
  key: keyof Pick<ModelComparisonReport, 'baseline_zeroshot' | 'baseline_rag' | 'fine_tuned_lora_rag'>;
  label: string;
}> = [
  { key: 'baseline_zeroshot', label: 'No-retrieval baseline' },
  { key: 'baseline_rag', label: 'Hybrid RAG' },
  { key: 'fine_tuned_lora_rag', label: 'LoRA + RAG' },
];

const METRICS: Array<{ key: keyof EvaluationMetrics; label: string }> = [
  { key: 'ndcg_at_5', label: 'nDCG@5' },
  { key: 'mrr', label: 'MRR' },
  { key: 'precision_at_1', label: 'P@1' },
  { key: 'precision_at_3', label: 'P@3' },
  { key: 'precision_at_5', label: 'P@5' },
  { key: 'constraint_satisfaction_rate', label: 'Constraint satisfaction' },
  { key: 'hallucination_score', label: 'Ungrounded rate' },
  { key: 'avg_latency_ms', label: 'Avg latency (ms)' },
];

export const MetricsPage: React.FC = () => {
  const [report, setReport] = useState<ModelComparisonReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = () => {
    setLoading(true);
    setError(null);
    apiFetch<ModelComparisonReport>('/api/evaluate')
      .then(setReport)
      .catch((err) => setError(err instanceof Error ? err.message : 'Evaluation failed'))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    load();
  }, []);

  return (
    <div className="stack-lg">
      <header className="row-between">
        <div>
          <h1>RAG &amp; LoRA Metrics</h1>
          <p className="intro">
            Three-arm retrieval and ranking comparison over the fixed benchmark queries.
          </p>
        </div>
        <button type="button" className="btn-sm" disabled={loading} onClick={load}>
          <RefreshCw size={13} /> {loading ? 'Running…' : 'Re-run Benchmark'}
        </button>
      </header>

      {error && <div className="callout error">{error}</div>}
      {loading && (
        <div className="panel row-wrap">
          <span className="spinner" />
          <span className="small">Running comparative arms…</span>
        </div>
      )}

      {report && !loading && (
        <>
          <div className="grid-4">
            <div className="kpi-card">
              <span className="kpi-value">{report.fine_tuned_lora_rag.ndcg_at_5}</span>
              <span className="kpi-label">LoRA+RAG nDCG@5</span>
            </div>
            <div className="kpi-card">
              <span className="kpi-value">{report.fine_tuned_lora_rag.mrr}</span>
              <span className="kpi-label">LoRA+RAG MRR</span>
            </div>
            <div className="kpi-card">
              <span className="kpi-value">{report.improvement_ndcg_pct}%</span>
              <span className="kpi-label">nDCG Uplift vs Zero-Shot</span>
            </div>
            <div className="kpi-card">
              <span className="kpi-value">{report.fine_tuned_lora_rag.avg_latency_ms}ms</span>
              <span className="kpi-label">Avg Latency</span>
            </div>
          </div>

          <div className="panel stack-sm">
            <div className="row-wrap">
              <span className={`tag ${report.lora_adapter_loaded ? 'tag-success' : 'tag-accent'}`}>
                {report.lora_adapter_loaded ? 'Trained adapter measured' : 'No adapter weights'}
              </span>
              <span className="small">{report.summary}</span>
            </div>
            {report.evaluation_notes.map((note) => (
              <p key={note} className="small" style={{ margin: 0 }}>
                {note}
              </p>
            ))}
          </div>

          <div className="table-wrap">
            <table className="ops-table">
              <thead>
                <tr>
                  <th>Metric</th>
                  {ARMS.map((arm) => (
                    <th key={arm.key} style={{ textAlign: 'right' }}>
                      {arm.label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {METRICS.map((metric) => (
                  <tr key={metric.key}>
                    <td title={report.metric_definitions[metric.key]}>{metric.label}</td>
                    {ARMS.map((arm) => (
                      <td key={arm.key} className="tabular" style={{ textAlign: 'right' }}>
                        {report[arm.key][metric.key]}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="callout small">
            <strong>Metric definitions</strong>
            <ul style={{ margin: '6px 0 0 18px' }}>
              {Object.entries(report.metric_definitions).map(([key, def]) => (
                <li key={key}>
                  <span className="mono">{key}</span>: {def}
                </li>
              ))}
            </ul>
          </div>
        </>
      )}
    </div>
  );
};
