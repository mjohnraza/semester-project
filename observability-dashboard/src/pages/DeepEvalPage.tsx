import React, { useEffect, useState } from 'react';
import { CheckCircle2, Play, XCircle } from 'lucide-react';
import { apiFetch, ApiError } from '../api/client';
import type { DeepEvalReport } from '../types/api';

export const DeepEvalPage: React.FC = () => {
  const [judgeMode, setJudgeMode] = useState<'deterministic' | 'vllm' | 'openai' | 'auto'>('deterministic');
  const [threshold, setThreshold] = useState<number>(0.7);
  const [report, setReport] = useState<DeepEvalReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [customInput, setCustomInput] = useState('Open-source vector database for Python with zero budget');
  const [customOutput, setCustomOutput] = useState(
    '1. Qdrant (qdrant-vector-db) — Vector Databases, Open Source (Free / Open). Fast vector search for Python with metadata filtering.',
  );
  const [customContext, setCustomContext] = useState(
    'ID: qdrant-vector-db | Name: Qdrant | Category: Vector Databases | Pricing: Open Source (free/open, free_tier=True) | Features: HNSW Vector Indexing, Metadata Filtering, Python SDK',
  );
  const [customResult, setCustomResult] = useState<DeepEvalReport | null>(null);
  const [customLoading, setCustomLoading] = useState(false);

  const runSuite = async (mode = judgeMode, thresh = threshold) => {
    setLoading(true);
    setError(null);
    try {
      const data = await apiFetch<DeepEvalReport>(
        `/api/evaluate/deepeval?judge_mode=${encodeURIComponent(mode)}&threshold=${thresh}`,
      );
      setReport(data);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'DeepEval run failed');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void runSuite();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleRunCustom = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!customInput.trim() || !customOutput.trim()) return;
    setCustomLoading(true);
    setError(null);
    try {
      const data = await apiFetch<DeepEvalReport>('/api/evaluate/deepeval/case', {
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
      setCustomResult(data);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Custom LLMTestCase evaluation failed');
    } finally {
      setCustomLoading(false);
    }
  };

  return (
    <div className="stack-lg">
      <header className="row-between">
        <div>
          <h1>DeepEval Evals</h1>
          <p className="intro">
            Automated <span className="mono">LLMTestCase</span> &amp; <span className="mono">BaseMetric</span> evaluation powered by{' '}
            <a href="https://github.com/confident-ai/deepeval" target="_blank" rel="noreferrer">
              confident-ai/deepeval
            </a>.
          </p>
        </div>

        <div className="row-wrap">
          <select
            className="select"
            style={{ width: 'auto' }}
            value={judgeMode}
            onChange={(e) => setJudgeMode(e.target.value as 'deterministic' | 'vllm' | 'openai' | 'auto')}
          >
            <option value="deterministic">Local BaseMetric (zero-key)</option>
            <option value="vllm">vLLM Judge (DeepEvalBaseLLM)</option>
            <option value="openai">OpenAI LLM Judge</option>
            <option value="auto">Auto-detect</option>
          </select>

          <select
            className="select"
            style={{ width: 'auto' }}
            value={threshold}
            onChange={(e) => setThreshold(Number(e.target.value))}
          >
            <option value={0.5}>Threshold 0.50</option>
            <option value={0.7}>Threshold 0.70</option>
            <option value={0.8}>Threshold 0.80</option>
          </select>

          <button
            type="button"
            className="btn-primary"
            disabled={loading}
            onClick={() => void runSuite(judgeMode, threshold)}
          >
            <Play size={14} /> {loading ? 'Evaluating…' : 'Run DeepEval Suite'}
          </button>
        </div>
      </header>

      {error && <div className="callout error">{error}</div>}

      {loading && (
        <div className="panel row-wrap">
          <span className="spinner" />
          <span className="small">Running DeepEval LLMTestCases…</span>
        </div>
      )}

      {report && !loading && (
        <>
          <div className="grid-4">
            <div className="kpi-card">
              <span className="kpi-value">{Math.round(report.pass_rate * 100)}%</span>
              <span className="kpi-label">
                Pass Rate ({report.passed_cases}/{report.total_cases})
              </span>
            </div>
            {Object.entries(report.metric_averages).map(([name, val]) => (
              <div key={name} className="kpi-card">
                <span className="kpi-value">{(val * 100).toFixed(0)}%</span>
                <span className="kpi-label">{name}</span>
              </div>
            ))}
          </div>

          <div className="callout small row-between">
            <div>
              {report.notes.map((n) => (
                <div key={n}>{n}</div>
              ))}
            </div>
            <span className="mono">
              deepeval v{report.deepeval_version} · {report.judge_model} · {report.execution_time_ms}ms
            </span>
          </div>

          <div className="stack-sm">
            {report.test_cases.map((tc) => (
              <article key={tc.query_id} className="panel stack-sm">
                <div className="row-between">
                  <div className="row-wrap">
                    <span className={`tag ${tc.passed ? 'tag-success' : 'tag-error'}`}>
                      {tc.passed ? <CheckCircle2 size={12} /> : <XCircle size={12} />}
                      {tc.passed ? 'Passed' : 'Failed'}
                    </span>
                    <span className="mono">{tc.query_id}</span>
                    <span className="tag">{tc.retrieval_context_count} contexts</span>
                  </div>
                  {tc.expected_output && (
                    <span className="mono small">expected: {tc.expected_output}</span>
                  )}
                </div>

                <div style={{ fontWeight: 500 }}>{tc.input}</div>

                <div className="grid-2" style={{ gap: 10 }}>
                  {tc.metrics.map((m) => (
                    <div key={m.name} className="panel-alt stack-sm" style={{ gap: 4 }}>
                      <div className="row-between">
                        <strong style={{ fontSize: '0.84rem' }}>{m.name}</strong>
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

      <form onSubmit={handleRunCustom} className="panel stack-md">
        <div className="row-between">
          <div>
            <div className="label-caps">Interactive Sandbox</div>
            <h2 style={{ marginBottom: 0 }}>Evaluate Custom LLMTestCase</h2>
          </div>
          <button type="submit" className="btn-primary btn-sm" disabled={customLoading}>
            {customLoading ? 'Scoring…' : 'Run Custom Case'}
          </button>
        </div>

        <div className="grid-2">
          <div>
            <label className="small" htmlFor="deIn">Input Query</label>
            <input
              id="deIn"
              className="input"
              value={customInput}
              onChange={(e) => setCustomInput(e.target.value)}
            />
          </div>
          <div>
            <label className="small" htmlFor="deCtx">Retrieval Context (one passage per line)</label>
            <textarea
              id="deCtx"
              className="textarea"
              rows={2}
              value={customContext}
              onChange={(e) => setCustomContext(e.target.value)}
            />
          </div>
        </div>

        <div>
          <label className="small" htmlFor="deOut">Actual Output</label>
          <textarea
            id="deOut"
            className="textarea"
            rows={2}
            value={customOutput}
            onChange={(e) => setCustomOutput(e.target.value)}
          />
        </div>

        {customResult && customResult.test_cases[0] && (
          <div className="row-wrap">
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
    </div>
  );
};
