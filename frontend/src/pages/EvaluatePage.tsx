import React, { useEffect, useState } from 'react';
import { apiFetch } from '../api/client';
import { DiamondRule } from '../components/DiamondRule';
import type { EvaluationMetrics, ModelComparisonReport } from '../types/api';

const ARMS: Array<{ key: keyof Pick<ModelComparisonReport, 'baseline_zeroshot' | 'baseline_rag' | 'fine_tuned_lora_rag'>; label: string }> = [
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

export const EvaluatePage: React.FC = () => {
  const [report, setReport] = useState<ModelComparisonReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    apiFetch<ModelComparisonReport>('/api/evaluate')
      .then(setReport)
      .catch((err) => setError(err instanceof Error ? err.message : 'Evaluation failed'))
      .finally(() => setLoading(false));
  }, []);

  return (
    <div className="stack-lg">
      <header>
        <h1>Comparative Evaluation</h1>
        <DiamondRule />
        <p className="intro">
          Metrics measured on this run over the fixed four-query benchmark. Latency is timed per arm;
          the LoRA arm only uses a trained adapter when real adapter weights are present.
        </p>
      </header>

      {error && <div className="status-callout error">{error}</div>}
      {loading && <div className="tool-panel small">Running benchmark…</div>}

      {report && (
        <section className="stack-md">
          <div className="tool-panel stack-sm">
            <div className="row-wrap">
              <span className={`tag ${report.lora_adapter_loaded ? 'tag-success' : 'tag-gold'}`}>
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

          <div className="tool-panel" style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.86rem' }}>
              <thead>
                <tr>
                  <th style={{ textAlign: 'left', padding: '8px 10px' }}>Metric</th>
                  {ARMS.map((arm) => (
                    <th key={arm.key} style={{ textAlign: 'right', padding: '8px 10px' }}>
                      {arm.label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {METRICS.map((metric) => (
                  <tr key={metric.key} style={{ borderTop: '1px solid var(--rule)' }}>
                    <td style={{ padding: '8px 10px' }} title={report.metric_definitions[metric.key]}>
                      {metric.label}
                    </td>
                    {ARMS.map((arm) => (
                      <td key={arm.key} className="tabular" style={{ textAlign: 'right', padding: '8px 10px' }}>
                        {report[arm.key][metric.key]}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="gold-callout small">
            <strong>Metric definitions:</strong>
            <ul style={{ margin: '6px 0 0 18px' }}>
              {Object.entries(report.metric_definitions).map(([key, definition]) => (
                <li key={key}>
                  <span className="mono">{key}</span>: {definition}
                </li>
              ))}
            </ul>
          </div>
        </section>
      )}
    </div>
  );
};
