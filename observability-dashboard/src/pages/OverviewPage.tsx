import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Activity, Coins, Database, Play, RefreshCw, ShieldCheck } from 'lucide-react';
import { apiFetch, ApiError } from '../api/client';
import type { DeepEvalReport, ObservabilitySummary } from '../types/api';

export const OverviewPage: React.FC = () => {
  const [summary, setSummary] = useState<ObservabilitySummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [deepeval, setDeepeval] = useState<DeepEvalReport | null>(null);
  const [evalLoading, setEvalLoading] = useState(false);
  const [evalError, setEvalError] = useState<string | null>(null);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await apiFetch<ObservabilitySummary>('/api/observability/summary');
      setSummary(data);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to load observability summary');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const runQualityGate = async () => {
    setEvalLoading(true);
    setEvalError(null);
    try {
      const mode = summary?.deepeval.judge_mode || 'deterministic';
      const threshold = summary?.deepeval.threshold ?? 0.7;
      const data = await apiFetch<DeepEvalReport>(
        `/api/evaluate/deepeval?judge_mode=${encodeURIComponent(mode)}&threshold=${threshold}`,
      );
      setDeepeval(data);
    } catch (err) {
      setEvalError(err instanceof ApiError ? err.message : 'DeepEval quality gate failed');
    } finally {
      setEvalLoading(false);
    }
  };

  return (
    <div className="stack-lg">
      <header className="row-between">
        <div>
          <h1>System Observability &amp; Usage</h1>
          <p className="intro">
            Live OpenTelemetry audit telemetry, token &amp; cost usage, pipeline cache metrics, tool-loop guardrails, and DeepEval configuration.
          </p>
        </div>
        <button type="button" className="btn-sm" disabled={loading} onClick={() => void load()}>
          <RefreshCw size={13} /> {loading ? 'Refreshing…' : 'Refresh'}
        </button>
      </header>

      {error && <div className="callout error">{error}</div>}

      {loading && !summary && (
        <div className="panel row-wrap">
          <span className="spinner" />
          <span className="small">Collecting telemetry snapshot…</span>
        </div>
      )}

      {summary && (
        <>
          <div className="grid-4">
            <div className="kpi-card">
              <span className="kpi-value">{summary.catalog_size}</span>
              <span className="kpi-label">Indexed Products ({summary.embeddings_backend})</span>
            </div>
            <div className="kpi-card">
              <span className="kpi-value">{summary.audit_stats.sampled_events}</span>
              <span className="kpi-label">Recent Audit Events</span>
            </div>
            <div className="kpi-card">
              <span className="kpi-value">
                {summary.usage.total_tokens.toLocaleString()}
              </span>
              <span className="kpi-label">
                Tokens Used (${summary.usage.estimated_cost_usd.toFixed(4)})
              </span>
            </div>
            <div className="kpi-card">
              <span className="kpi-value">v{summary.deepeval.version}</span>
              <span className="kpi-label">DeepEval ({summary.deepeval.judge_mode})</span>
            </div>
          </div>

          {/* DeepEval quality gate */}
          <section className="panel stack-sm">
            <div className="row-between">
              <div>
                <div className="label-caps">DeepEval quality gate</div>
                <h2 style={{ marginBottom: 0 }}>RAG evaluation in this snapshot</h2>
              </div>
              <div className="row-wrap">
                <span className="tag">{summary.deepeval.judge_mode}</span>
                <span className="tag">threshold {summary.deepeval.threshold}</span>
                <button
                  type="button"
                  className="btn-primary btn-sm"
                  disabled={evalLoading}
                  onClick={() => void runQualityGate()}
                >
                  <Play size={13} />
                  {evalLoading ? 'Evaluating…' : deepeval ? 'Re-run gate' : 'Run quality gate'}
                </button>
              </div>
            </div>

            {evalError && <div className="callout error small">{evalError}</div>}

            {!deepeval && !evalLoading && (
              <p className="small" style={{ margin: 0 }}>
                Gate this snapshot against DeepEval {summary.deepeval.version}. Per-case LLMTestCases and a
                custom scoring sandbox live under <Link to="/deepeval">DeepEval Evals</Link>.
              </p>
            )}

            {evalLoading && (
              <div className="row-wrap">
                <span className="spinner" />
                <span className="small">Scoring RAG cases with DeepEval…</span>
              </div>
            )}

            {deepeval && !evalLoading && (
              <>
                <div className="grid-4">
                  <div className="kpi-card">
                    <span className="kpi-value">{Math.round(deepeval.pass_rate * 100)}%</span>
                    <span className="kpi-label">
                      Pass rate ({deepeval.passed_cases}/{deepeval.total_cases})
                    </span>
                  </div>
                  {Object.entries(deepeval.metric_averages)
                    .slice(0, 3)
                    .map(([name, value]) => (
                      <div key={name} className="kpi-card">
                        <span className="kpi-value">{(value * 100).toFixed(0)}%</span>
                        <span className="kpi-label">{name}</span>
                      </div>
                    ))}
                </div>

                <div className="stack-sm">
                  {Object.entries(deepeval.metric_averages).map(([name, value]) => (
                    <div key={name} className="stack-sm" style={{ gap: 4 }}>
                      <div className="row-between small">
                        <span>{name}</span>
                        <span className="mono">
                          {value.toFixed(2)} / {deepeval.threshold.toFixed(2)}
                        </span>
                      </div>
                      <div
                        style={{
                          height: 6,
                          borderRadius: 999,
                          background: 'var(--rule)',
                          overflow: 'hidden',
                        }}
                      >
                        <div
                          style={{
                            width: `${Math.min(100, Math.max(0, value * 100))}%`,
                            height: '100%',
                            borderRadius: 999,
                            background:
                              value >= deepeval.threshold
                                ? 'var(--status-success)'
                                : 'var(--status-warning)',
                          }}
                        />
                      </div>
                    </div>
                  ))}
                </div>

                <div className="callout small row-between">
                  <span>{deepeval.notes[0] || `Judge: ${deepeval.judge_model}`}</span>
                  <Link to="/deepeval" className="btn btn-sm">
                    Open DeepEval console
                  </Link>
                </div>
              </>
            )}
          </section>

          <div className="grid-2">
            {/* Telemetry Stack */}
            <section className="panel stack-sm">
              <div className="row-between">
                <div>
                  <div className="label-caps">Instrumentation</div>
                  <h2 style={{ marginBottom: 0 }}>Telemetry &amp; Guardrails</h2>
                </div>
                <ShieldCheck size={18} color="var(--accent)" />
              </div>
              <div className="panel-alt stack-sm">
                <div className="row-between">
                  <span className="small">OpenTelemetry Service</span>
                  <span className="mono">{summary.telemetry.otel_service_name}</span>
                </div>
                <div className="row-between">
                  <span className="small">OTLP Exporter</span>
                  <span className={`tag ${summary.telemetry.otel_enabled ? 'tag-success' : ''}`}>
                    {summary.telemetry.otel_enabled ? 'Connected' : 'Local log only'}
                  </span>
                </div>
                <div className="row-between">
                  <span className="small">Audit Log File</span>
                  <span className="mono">{summary.telemetry.otel_audit_log_file}</span>
                </div>
                <div className="row-between">
                  <span className="small">Sentry Error Tracking</span>
                  <span className={`tag ${summary.telemetry.sentry_enabled ? 'tag-success' : ''}`}>
                    {summary.telemetry.sentry_enabled
                      ? `${summary.telemetry.sentry_environment}`
                      : 'Disabled (no DSN)'}
                  </span>
                </div>
                <div className="row-between">
                  <span className="small">LoRA Adapter</span>
                  <span className={`tag ${summary.lora_adapter_loaded ? 'tag-success' : 'tag-accent'}`}>
                    {summary.lora_adapter_loaded ? 'Loaded' : 'Not loaded'}
                  </span>
                </div>
                <div className="row-between">
                  <span className="small">Tool Loop Guard</span>
                  <span className="mono">
                    {summary.tool_guard.tracked_calls} keys · max {summary.tool_guard.max_repeats} / {summary.tool_guard.window_seconds}s
                  </span>
                </div>
              </div>
            </section>

            {/* Token & Cost Usage */}
            <section className="panel stack-sm">
              <div className="row-between">
                <div>
                  <div className="label-caps">Usage Governance</div>
                  <h2 style={{ marginBottom: 0 }}>LLM &amp; Token Usage</h2>
                </div>
                <Coins size={18} color="var(--accent)" />
              </div>
              <div className="panel-alt stack-sm">
                <div className="row-between">
                  <span className="small">AI Agent Mode</span>
                  <span className={`tag ${summary.usage.ai_agent_enabled ? 'tag-success' : ''}`}>
                    {summary.usage.ai_agent_enabled ? 'PydanticAI Enabled' : 'Deterministic-First'}
                  </span>
                </div>
                <div className="row-between">
                  <span className="small">Input / Output Tokens</span>
                  <span className="mono">
                    {summary.usage.input_tokens.toLocaleString()} in · {summary.usage.output_tokens.toLocaleString()} out
                  </span>
                </div>
                <div className="row-between">
                  <span className="small">LLM Requests (Live / Cached)</span>
                  <span className="mono">
                    {summary.usage.requests} live · {summary.usage.cached_requests} cached
                  </span>
                </div>
                <div className="row-between">
                  <span className="small">Token Budget Cap / Run</span>
                  <span className="mono">
                    {summary.usage.token_budget_per_run > 0
                      ? `${summary.usage.token_budget_per_run.toLocaleString()} tokens`
                      : 'Unlimited (0)'}
                  </span>
                </div>
                <div className="row-between">
                  <span className="small">Estimated Session Cost</span>
                  <span className="mono">${summary.usage.estimated_cost_usd.toFixed(6)} USD</span>
                </div>
                <div className="row-between">
                  <span className="small">Avg Recorded Span Latency</span>
                  <span className="mono">
                    {summary.audit_stats.avg_latency_ms != null ? `${summary.audit_stats.avg_latency_ms} ms` : '—'}
                  </span>
                </div>
              </div>
            </section>
          </div>

          {/* Caches */}
          <section className="panel stack-sm">
            <div className="row-between">
              <div>
                <div className="label-caps">Cost &amp; Latency Control</div>
                <h2 style={{ marginBottom: 0 }}>Pipeline Caches</h2>
              </div>
              <Database size={18} color="var(--accent)" />
            </div>
            <div className="table-wrap">
              <table className="ops-table">
                <thead>
                  <tr>
                    <th>Cache</th>
                    <th style={{ textAlign: 'right' }}>Entries</th>
                    <th style={{ textAlign: 'right' }}>Hits</th>
                    <th style={{ textAlign: 'right' }}>Misses</th>
                    <th style={{ textAlign: 'right' }}>TTL</th>
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(summary.caches).map(([name, c]) => (
                    <tr key={name}>
                      <td className="mono">{name}</td>
                      <td className="tabular" style={{ textAlign: 'right' }}>{c.entries}</td>
                      <td className="tabular" style={{ textAlign: 'right' }}>{c.hits}</td>
                      <td className="tabular" style={{ textAlign: 'right' }}>{c.misses}</td>
                      <td className="tabular" style={{ textAlign: 'right' }}>{c.ttl_seconds}s</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          {/* Agent Breakdown & Recent Traces */}
          <div className="grid-2">
            <section className="panel stack-sm">
              <div className="row-between">
                <div>
                  <div className="label-caps">Pipeline Performance</div>
                  <h2 style={{ marginBottom: 0 }}>Events by Agent</h2>
                </div>
                <Activity size={18} color="var(--accent)" />
              </div>
              {Object.keys(summary.audit_stats.by_agent).length === 0 ? (
                <p className="small">No agent spans recorded yet.</p>
              ) : (
                <div className="table-wrap">
                  <table className="ops-table">
                    <thead>
                      <tr>
                        <th>Agent</th>
                        <th style={{ textAlign: 'right' }}>Events</th>
                        <th style={{ textAlign: 'right' }}>Non-OK</th>
                        <th style={{ textAlign: 'right' }}>Avg Latency</th>
                      </tr>
                    </thead>
                    <tbody>
                      {Object.entries(summary.audit_stats.by_agent).map(([agent, stat]) => (
                        <tr key={agent}>
                          <td className="mono">{agent}</td>
                          <td className="tabular" style={{ textAlign: 'right' }}>{stat.count}</td>
                          <td className="tabular" style={{ textAlign: 'right' }}>{stat.errors}</td>
                          <td className="tabular" style={{ textAlign: 'right' }}>
                            {stat.avg_latency_ms != null ? `${stat.avg_latency_ms} ms` : '—'}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            <section className="panel stack-sm">
              <div className="row-between">
                <div>
                  <div className="label-caps">Distributed Tracing</div>
                  <h2 style={{ marginBottom: 0 }}>Recent Traces</h2>
                </div>
                <Link to="/audit" className="btn btn-sm">Open Audit Trail</Link>
              </div>
              {summary.audit_stats.recent_traces.length === 0 ? (
                <p className="small">No trace IDs recorded yet.</p>
              ) : (
                <div className="stack-sm">
                  {summary.audit_stats.recent_traces.slice(0, 6).map((tr) => (
                    <div key={tr.trace_id} className="panel-alt row-between">
                      <div>
                        <Link
                          to={`/audit?trace_id=${encodeURIComponent(tr.trace_id)}`}
                          className="mono"
                          style={{ color: 'var(--accent)', textDecoration: 'none' }}
                        >
                          {tr.trace_id.slice(0, 16)}…
                        </Link>
                        <div className="small" style={{ fontSize: '0.76rem' }}>
                          {tr.agents.join(' · ')} ({tr.event_count} spans)
                        </div>
                      </div>
                      <span className={`tag ${tr.status === 'SUCCESS' ? 'tag-success' : 'tag-error'}`}>
                        {tr.status}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>
        </>
      )}
    </div>
  );
};
