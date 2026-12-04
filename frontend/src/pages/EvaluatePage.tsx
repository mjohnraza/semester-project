import React, { useEffect, useState } from 'react';
import { CheckCircle2, FlaskConical, Play, ShieldCheck, XCircle } from 'lucide-react';
import { apiFetch, ApiError } from '../api/client';
import { DiamondRule } from '../components/DiamondRule';
import type {
  DeepEvalReport,
  EvaluationMetrics,
  ModelComparisonReport,
} from '../types/api';

const ARMS: Array<{
  key: keyof Pick<
    ModelComparisonReport,
    'baseline_zeroshot' | 'baseline_rag' | 'fine_tuned_lora_rag'
  >;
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

export const EvaluatePage: React.FC = () => {
  const [activeTab, setActiveTab] = useState<'deepeval' | 'arms'>('deepeval');

  // DeepEval state
  const [judgeMode, setJudgeMode] = useState<'deterministic' | 'vllm' | 'openai' | 'auto'>('deterministic');
  const [threshold, setThreshold] = useState<number>(0.7);
  const [deepReport, setDeepReport] = useState<DeepEvalReport | null>(null);
  const [deepLoading, setDeepLoading] = useState(true);
  const [deepError, setDeepError] = useState<string | null>(null);

  // Custom LLMTestCase runner state
  const [customInput, setCustomInput] = useState('Open-source vector database for Python with zero budget');
  const [customOutput, setCustomOutput] = useState(
    '1. Qdrant (qdrant-vector-db) — Vector Databases, Open Source (Free / Open). Fast vector search for Python with metadata filtering.',
  );
  const [customContext, setCustomContext] = useState(
    'ID: qdrant-vector-db | Name: Qdrant | Category: Vector Databases | Pricing: Open Source (free/open, free_tier=True) | Features: HNSW Vector Indexing, Metadata Filtering, Python SDK',
  );
  const [customResult, setCustomResult] = useState<DeepEvalReport | null>(null);
  const [customLoading, setCustomLoading] = useState(false);

  // Comparative 3-arm benchmark state
  const [report, setReport] = useState<ModelComparisonReport | null>(null);
  const [armError, setArmError] = useState<string | null>(null);
  const [armLoading, setArmLoading] = useState(true);

  const runDeepEval = async (mode = judgeMode, thresh = threshold) => {
    setDeepLoading(true);
    setDeepError(null);
    try {
      const data = await apiFetch<DeepEvalReport>(
        `/api/evaluate/deepeval?judge_mode=${encodeURIComponent(mode)}&threshold=${thresh}`,
      );
      setDeepReport(data);
    } catch (err) {
      setDeepError(err instanceof ApiError ? err.message : 'DeepEval run failed');
    } finally {
      setDeepLoading(false);
    }
  };

  useEffect(() => {
    void runDeepEval();
    apiFetch<ModelComparisonReport>('/api/evaluate')
      .then(setReport)
      .catch((err) => setArmError(err instanceof Error ? err.message : 'Evaluation failed'))
      .finally(() => setArmLoading(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleRunCustomCase = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!customInput.trim() || !customOutput.trim()) return;
    setCustomLoading(true);
    setDeepError(null);
    try {
      const res = await apiFetch<DeepEvalReport>('/api/evaluate/deepeval/case', {
        method: 'POST',
        body: JSON.stringify({
          input: customInput.trim(),
          actual_output: customOutput.trim(),
          retrieval_context: customContext
            .split('\n')
            .map((l) => l.trim())
            .filter(Boolean),
          judge_mode: judgeMode,
          threshold,
        }),
      });
      setCustomResult(res);
    } catch (err) {
      setDeepError(err instanceof ApiError ? err.message : 'Custom test case failed');
    } finally {
      setCustomLoading(false);
    }
  };

  return (
    <div className="stack-lg">
      <header className="row-between" style={{ alignItems: 'flex-end' }}>
        <div>
          <h1>DeepEval &amp; RAG Benchmark</h1>
          <p className="intro" style={{ marginBottom: 0 }}>
            Automated RAG evaluation powered by{' '}
            <a
              href="https://github.com/confident-ai/deepeval"
              target="_blank"
              rel="noreferrer"
            >
              confident-ai/deepeval
            </a>{' '}
            alongside our three-arm comparative retrieval benchmark.
          </p>
        </div>

        <div className="row-wrap" style={{ gap: 6 }}>
          <button
            type="button"
            className={`btn-sm ${activeTab === 'deepeval' ? 'btn-primary' : ''}`}
            onClick={() => setActiveTab('deepeval')}
          >
            <FlaskConical size={14} /> DeepEval Suite
          </button>
          <button
            type="button"
            className={`btn-sm ${activeTab === 'arms' ? 'btn-primary' : ''}`}
            onClick={() => setActiveTab('arms')}
          >
            <ShieldCheck size={14} /> 3-Arm Benchmark
          </button>
        </div>
      </header>
      <DiamondRule />

      {activeTab === 'deepeval' && (
        <section className="stack-md">
          {/* Controls bar */}
          <div className="tool-panel row-between">
            <div className="row-wrap" style={{ gap: 12 }}>
              <label className="small row-wrap" style={{ gap: 6 }}>
                <span>Judge mode</span>
                <select
                  className="select"
                  style={{ width: 'auto', padding: '5px 10px' }}
                  value={judgeMode}
                  onChange={(e) =>
                    setJudgeMode(e.target.value as 'deterministic' | 'vllm' | 'openai' | 'auto')
                  }
                >
                  <option value="deterministic">Local BaseMetric (zero-key)</option>
                  <option value="vllm">vLLM Judge (DeepEvalBaseLLM)</option>
                  <option value="openai">OpenAI LLM Judge</option>
                  <option value="auto">Auto-detect</option>
                </select>
              </label>

              <label className="small row-wrap" style={{ gap: 6 }}>
                <span>Pass threshold</span>
                <select
                  className="select"
                  style={{ width: 'auto', padding: '5px 10px' }}
                  value={threshold}
                  onChange={(e) => setThreshold(Number(e.target.value))}
                >
                  <option value={0.5}>0.50</option>
                  <option value={0.7}>0.70</option>
                  <option value={0.8}>0.80</option>
                </select>
              </label>
            </div>

            <button
              type="button"
              className="btn-primary btn-sm"
              disabled={deepLoading}
              onClick={() => void runDeepEval(judgeMode, threshold)}
            >
              <Play size={13} /> {deepLoading ? 'Running DeepEval…' : 'Run DeepEval Suite'}
            </button>
          </div>

          {deepError && <div className="status-callout error">{deepError}</div>}

          {deepLoading && (
            <div className="loading-panel">
              <span className="spinner" aria-hidden="true" />
              <span className="small">Evaluating LLMTestCases with DeepEval…</span>
            </div>
          )}

          {deepReport && !deepLoading && (
            <>
              <div className="stats-strip">
                <div className="stat-chip">
                  <span className="stat-value tabular">
                    {Math.round(deepReport.pass_rate * 100)}%
                  </span>
                  <span className="stat-label">
                    Pass rate ({deepReport.passed_cases}/{deepReport.total_cases})
                  </span>
                </div>
                {Object.entries(deepReport.metric_averages).map(([name, val]) => (
                  <div key={name} className="stat-chip">
                    <span className="stat-value tabular">{(val * 100).toFixed(0)}%</span>
                    <span className="stat-label">{name}</span>
                  </div>
                ))}
                <div className="stat-chip">
                  <span className="stat-value stat-value-sm">v{deepReport.deepeval_version}</span>
                  <span className="stat-label">{deepReport.judge_mode} · {deepReport.execution_time_ms}ms</span>
                </div>
              </div>

              {deepReport.notes.length > 0 && (
                <div className="gold-callout small">
                  {deepReport.notes.map((n) => (
                    <div key={n}>{n}</div>
                  ))}
                </div>
              )}

              <div className="stack-sm">
                {deepReport.test_cases.map((tc) => (
                  <article key={tc.query_id} className="tool-panel stack-sm">
                    <div className="row-between">
                      <div className="row-wrap">
                        <span className={`tag ${tc.passed ? 'tag-success' : 'tag-error'}`}>
                          {tc.passed ? <CheckCircle2 size={12} /> : <XCircle size={12} />}
                          {tc.passed ? 'Passed' : 'Failed'}
                        </span>
                        <span className="mono small">{tc.query_id}</span>
                        <span className="tag">{tc.retrieval_context_count} contexts</span>
                      </div>
                      {tc.expected_output && (
                        <span className="mono small" style={{ color: 'var(--ink-soft)' }}>
                          expected: {tc.expected_output}
                        </span>
                      )}
                    </div>

                    <div style={{ fontWeight: 500 }}>{tc.input}</div>

                    <div className="grid-2" style={{ gap: 10 }}>
                      {tc.metrics.map((m) => (
                        <div key={m.name} className="tool-panel-alt stack-sm" style={{ padding: '10px 14px', gap: 4 }}>
                          <div className="row-between">
                            <span style={{ fontWeight: 600, fontSize: '0.84rem' }}>{m.name}</span>
                            <span className={`tag ${m.passed ? 'tag-success' : 'tag-error'}`}>
                              {(m.score * 100).toFixed(0)}% / {(m.threshold * 100).toFixed(0)}%
                            </span>
                          </div>
                          <p className="small" style={{ margin: 0, fontSize: '0.79rem' }}>
                            {m.reason}
                          </p>
                        </div>
                      ))}
                    </div>
                  </article>
                ))}
              </div>
            </>
          )}

          {/* Interactive Custom LLMTestCase Sandbox */}
          <form onSubmit={handleRunCustomCase} className="tool-panel stack-md">
            <div className="row-between">
              <div>
                <div className="italic-label">Interactive LLMTestCase</div>
                <h2 style={{ marginBottom: 0 }}>Test a custom query &amp; context</h2>
              </div>
              <button type="submit" className="btn-primary btn-sm" disabled={customLoading}>
                {customLoading ? 'Scoring…' : 'Evaluate LLMTestCase'}
              </button>
            </div>

            <div className="grid-2">
              <div>
                <label className="field-label" htmlFor="deInput">Input Query</label>
                <input
                  id="deInput"
                  className="input"
                  value={customInput}
                  onChange={(e) => setCustomInput(e.target.value)}
                />
              </div>
              <div>
                <label className="field-label" htmlFor="deContext">Retrieval Context (one passage per line)</label>
                <textarea
                  id="deContext"
                  className="textarea"
                  rows={2}
                  value={customContext}
                  onChange={(e) => setCustomContext(e.target.value)}
                />
              </div>
            </div>

            <div>
              <label className="field-label" htmlFor="deOutput">Actual Output</label>
              <textarea
                id="deOutput"
                className="textarea"
                rows={2}
                value={customOutput}
                onChange={(e) => setCustomOutput(e.target.value)}
              />
            </div>

            {customResult && customResult.test_cases[0] && (
              <div className="row-wrap" style={{ gap: 8 }}>
                {customResult.test_cases[0].metrics.map((m) => (
                  <span
                    key={m.name}
                    className={`tag ${m.passed ? 'tag-success' : 'tag-error'}`}
                    title={m.reason}
                  >
                    {m.name}: {(m.score * 100).toFixed(0)}% — {m.reason}
                  </span>
                ))}
              </div>
            )}
          </form>
        </section>
      )}

      {activeTab === 'arms' && (
        <>
          {armError && <div className="status-callout error">{armError}</div>}
          {armLoading && (
            <div className="loading-panel">
              <span className="spinner" aria-hidden="true" />
              <span className="small">Running 3-arm comparative benchmark…</span>
            </div>
          )}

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

              <div className="table-wrap">
                <table className="editorial-table">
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

              <div className="gold-callout small">
                <strong>Metric definitions:</strong>
                <ul className="editorial-list" style={{ marginTop: 6 }}>
                  {Object.entries(report.metric_definitions).map(([key, definition]) => (
                    <li key={key}>
                      <span className="mono">{key}</span>: {definition}
                    </li>
                  ))}
                </ul>
              </div>
            </section>
          )}
        </>
      )}
    </div>
  );
};
