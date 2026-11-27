import React, { useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { apiFetch, ApiError } from '../api/client';
import { DiamondRule } from '../components/DiamondRule';
import type { ModelComparisonReport } from '../types/api';

export const EvaluatePage: React.FC = () => {
  const [report, setReport] = useState<ModelComparisonReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const runEval = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await apiFetch<ModelComparisonReport>('/api/evaluate');
      setReport(data);
    } catch (err) {
      setError(
        err instanceof ApiError ? `HTTP ${err.status}: ${err.message}` : 'Benchmark evaluation failed',
      );
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void runEval();
  }, []);

  return (
    <div className="stack-lg">
      <header className="row-between" style={{ alignItems: 'flex-end' }}>
        <div>
          <h1>Comparative Benchmark Matrix</h1>
          <p className="intro" style={{ marginBottom: 0 }}>
            Quantitative ranking evaluation comparing Baseline Zero-shot, Hybrid RAG, and Fine-Tuned LoRA + RAG.
          </p>
        </div>
        <button type="button" className="btn-primary" disabled={loading} onClick={() => void runEval()}>
          <RefreshCw size={14} /> {loading ? 'Computing...' : 'Re-Run Benchmark'}
        </button>
      </header>
      <DiamondRule />

      {error && <div className="status-callout error">{error}</div>}

      {loading && !report && (
        <div className="tool-panel small">Computing retrieval &amp; ranking benchmark metrics...</div>
      )}

      {report && (
        <div className="stack-lg">
          <div className="grid-2">
            <div className="tool-panel">
              <div className="italic-label">nDCG@5 Relative Gain</div>
              <div
                className="tabular"
                style={{ fontFamily: 'var(--font-display)', fontSize: '2.2rem', color: 'var(--gold)' }}
              >
                +{report.improvement_ndcg_pct}%
              </div>
              <div className="small">LoRA + Hybrid RAG vs Zero-shot baseline</div>
            </div>

            <div className="tool-panel">
              <div className="italic-label">MRR Relative Gain</div>
              <div
                className="tabular"
                style={{ fontFamily: 'var(--font-display)', fontSize: '2.2rem', color: 'var(--gold)' }}
              >
                +{report.improvement_mrr_pct}%
              </div>
              <div className="small">First-relevant-rank precision gain</div>
            </div>
          </div>

          <div className="table-wrap">
            <table className="editorial-table tabular">
              <thead>
                <tr>
                  <th>Configuration</th>
                  <th>nDCG@5</th>
                  <th>MRR</th>
                  <th>Precision@1</th>
                  <th>Precision@5</th>
                  <th>Constraint Fit</th>
                  <th>Hallucination</th>
                  <th>Latency</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>Baseline Zero-shot</td>
                  <td className="mono">{report.baseline_zeroshot.ndcg_at_5}</td>
                  <td className="mono">{report.baseline_zeroshot.mrr}</td>
                  <td className="mono">{report.baseline_zeroshot.precision_at_1}</td>
                  <td className="mono">{report.baseline_zeroshot.precision_at_5}</td>
                  <td className="mono">{(report.baseline_zeroshot.constraint_satisfaction_rate * 100).toFixed(0)}%</td>
                  <td className="mono" style={{ color: 'var(--status-error)' }}>
                    {(report.baseline_zeroshot.hallucination_score * 100).toFixed(0)}%
                  </td>
                  <td className="mono">{report.baseline_zeroshot.avg_latency_ms} ms</td>
                </tr>
                <tr>
                  <td>Baseline Hybrid RAG</td>
                  <td className="mono">{report.baseline_rag.ndcg_at_5}</td>
                  <td className="mono">{report.baseline_rag.mrr}</td>
                  <td className="mono">{report.baseline_rag.precision_at_1}</td>
                  <td className="mono">{report.baseline_rag.precision_at_5}</td>
                  <td className="mono">{(report.baseline_rag.constraint_satisfaction_rate * 100).toFixed(0)}%</td>
                  <td className="mono" style={{ color: 'var(--gold)' }}>
                    {(report.baseline_rag.hallucination_score * 100).toFixed(0)}%
                  </td>
                  <td className="mono">{report.baseline_rag.avg_latency_ms} ms</td>
                </tr>
                <tr className="highlight-row">
                  <td>
                    <strong>Fine-Tuned LoRA + RAG Agent</strong>
                  </td>
                  <td className="mono" style={{ color: 'var(--status-success)', fontWeight: 700 }}>
                    {report.fine_tuned_lora_rag.ndcg_at_5}
                  </td>
                  <td className="mono" style={{ color: 'var(--status-success)', fontWeight: 700 }}>
                    {report.fine_tuned_lora_rag.mrr}
                  </td>
                  <td className="mono" style={{ color: 'var(--status-success)', fontWeight: 700 }}>
                    {report.fine_tuned_lora_rag.precision_at_1}
                  </td>
                  <td className="mono" style={{ color: 'var(--status-success)', fontWeight: 700 }}>
                    {report.fine_tuned_lora_rag.precision_at_5}
                  </td>
                  <td className="mono" style={{ color: 'var(--status-success)', fontWeight: 700 }}>
                    {(report.fine_tuned_lora_rag.constraint_satisfaction_rate * 100).toFixed(0)}%
                  </td>
                  <td className="mono" style={{ color: 'var(--status-success)', fontWeight: 700 }}>
                    {(report.fine_tuned_lora_rag.hallucination_score * 100).toFixed(0)}%
                  </td>
                  <td className="mono">{report.fine_tuned_lora_rag.avg_latency_ms} ms</td>
                </tr>
              </tbody>
            </table>
          </div>

          <section className="editorial-section">
            <blockquote>{report.summary}</blockquote>
          </section>
        </div>
      )}
    </div>
  );
};
