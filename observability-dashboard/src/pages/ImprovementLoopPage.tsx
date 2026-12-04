import React, { useCallback, useEffect, useState } from 'react';
import { RefreshCw, Repeat, Timer, TrendingUp } from 'lucide-react';
import { apiFetch, ApiError } from '../api/client';

interface LoopIteration {
  iteration: number;
  hit_rate_at_5: number;
  ndcg_at_5: number;
  improved: boolean;
  weights: Record<string, number>;
  examples: number;
}

interface LoopRun {
  status: string;
  started_at: string;
  finished_at: string;
  iterations_run: number;
  baseline: { hit_rate_at_5: number; ndcg_at_5: number; examples: number };
  best: { hit_rate_at_5: number; ndcg_at_5: number; examples: number };
  improved: boolean;
  best_weights: Record<string, number>;
  weights_applied: boolean;
  dataset: { path: string; records: number; label_sources: string[] };
  weak_examples?: number;
  training: { status: string; reason?: string; adapter_path?: string };
  iterations: LoopIteration[];
}

interface TuningStatus {
  state: {
    running: boolean;
    stage: string;
    error: string | null;
    started_at: string | null;
    finished_at: string | null;
  };
  catalog_size: number;
  data_sources: {
    history_entries: number;
    saved_products: number;
    vault_items: number;
    customer_profiles: number;
  };
  examples_available: number;
  weak_examples_available: number;
  dataset: { path: string; records: number; exists: boolean };
  active_weights: Record<string, number>;
  weights_applied: boolean;
  training: { ready: boolean; blockers: string[]; notes: string[]; model: string };
  last_run: LoopRun | null;
}

const pct = (value?: number) => (value == null ? '—' : `${(value * 100).toFixed(1)}%`);

export const ImprovementLoopPage: React.FC = () => {
  const [status, setStatus] = useState<TuningStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    try {
      const data = await apiFetch<TuningStatus>('/api/tuning/status');
      setStatus(data);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to load the improvement loop');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!status?.state.running) return;
    const timer = window.setInterval(() => void load(), 4000);
    return () => window.clearInterval(timer);
  }, [status?.state.running, load]);

  const lastRun = status?.last_run;

  return (
    <div className="stack-lg">
      <header className="row-between">
        <div>
          <h1>Reranker Improvement Loop</h1>
          <p className="intro">
            Monitor the loop that learns reranker weights from saved and vaulted results, writes a
            fine-tuning dataset, and optionally trains an adapter.
          </p>
        </div>
        <button type="button" className="btn-sm" disabled={loading} onClick={() => void load()}>
          <RefreshCw size={13} /> {loading ? 'Refreshing…' : 'Refresh'}
        </button>
      </header>

      {error && <div className="callout error">{error}</div>}

      {status && (
        <>
          <div className="grid-4">
            <div className="kpi-card">
              <span className="kpi-value">
                {status.state.running ? 'Running' : status.state.error ? 'Failed' : 'Idle'}
              </span>
              <span className="kpi-label">
                {status.state.running ? status.state.stage : 'Loop state'}
              </span>
            </div>
            <div className="kpi-card">
              <span className="kpi-value">{status.examples_available}</span>
              <span className="kpi-label">Saved/vaulted labels · {status.weak_examples_available} weak ignored</span>
            </div>
            <div className="kpi-card">
              <span className="kpi-value">{status.dataset.records}</span>
              <span className="kpi-label">Dataset records</span>
            </div>
            <div className="kpi-card">
              <span className="kpi-value">{status.weights_applied ? 'Tuned' : 'Default'}</span>
              <span className="kpi-label">Live reranker weights</span>
            </div>
          </div>

          <div className="grid-2">
            <section className="panel stack-md">
              <div className="row-between">
                <span className="label-caps">Existing data</span>
                <Repeat size={16} color="var(--accent)" />
              </div>
              <div className="mono small">history {status.data_sources.history_entries}</div>
              <div className="mono small">saved {status.data_sources.saved_products}</div>
              <div className="mono small">vault {status.data_sources.vault_items}</div>
              <div className="mono small">customer profiles {status.data_sources.customer_profiles}</div>
              <div className="mono small">
                {Object.entries(status.active_weights)
                  .map(([key, value]) => `${key} ${value.toFixed(2)}`)
                  .join(' · ')}
              </div>
            </section>

            <section className="panel stack-md">
              <div className="row-between">
                <span className="label-caps">Training readiness</span>
                <Timer size={16} color="var(--accent)" />
              </div>
              <span className={`tag ${status.training.ready ? 'tag-success' : 'tag-accent'}`}>
                {status.training.ready ? 'Ready' : 'Blocked'}
              </span>
              <div className="mono small">{status.training.model}</div>
              {!status.training.ready &&
                status.training.blockers.map((blocker) => (
                  <div key={blocker} className="small" style={{ color: 'var(--status-warning)' }}>
                    {blocker}
                  </div>
                ))}
            </section>
          </div>

          {lastRun ? (
            <section className="panel stack-md">
              <div className="row-between">
                <span className="label-caps">Last run · {lastRun.finished_at}</span>
                <span className={`tag ${lastRun.improved ? 'tag-success' : 'tag-accent'}`}>
                  <TrendingUp size={12} /> {lastRun.improved ? 'Improved' : 'No improvement'}
                </span>
              </div>

              <div className="grid-4">
                <div className="kpi-card">
                  <span className="kpi-value">{pct(lastRun.baseline.hit_rate_at_5)}</span>
                  <span className="kpi-label">Baseline hit@5</span>
                </div>
                <div className="kpi-card">
                  <span className="kpi-value">{pct(lastRun.best.hit_rate_at_5)}</span>
                  <span className="kpi-label">Best hit@5</span>
                </div>
                <div className="kpi-card">
                  <span className="kpi-value">{lastRun.best.ndcg_at_5.toFixed(4)}</span>
                  <span className="kpi-label">Best nDCG@5</span>
                </div>
                <div className="kpi-card">
                  <span className="kpi-value">{lastRun.training.status}</span>
                  <span className="kpi-label">Adapter training</span>
                </div>
              </div>

              {lastRun.training.reason && <div className="small">{lastRun.training.reason}</div>}
              {typeof lastRun.weak_examples === 'number' && (
                <div className="small" style={{ color: 'var(--ink-faint)' }}>
                  {lastRun.weak_examples} app top-1 matches were excluded as weak evidence.
                </div>
              )}

              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Iteration</th>
                      <th>Hit@5</th>
                      <th>nDCG@5</th>
                      <th>Improved</th>
                      <th>Weights</th>
                    </tr>
                  </thead>
                  <tbody>
                    {lastRun.iterations.map((row) => (
                      <tr key={row.iteration}>
                        <td className="mono">{row.iteration}</td>
                        <td>{pct(row.hit_rate_at_5)}</td>
                        <td>{row.ndcg_at_5.toFixed(4)}</td>
                        <td>{row.improved ? 'yes' : 'no'}</td>
                        <td className="mono small">
                          {Object.entries(row.weights)
                            .map(([key, value]) => `${key} ${value.toFixed(2)}`)
                            .join(' · ')}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          ) : (
            <div className="panel small">
              No loop run recorded yet. Start one on the Fine-Tuning page in the user app.
            </div>
          )}
        </>
      )}
    </div>
  );
};
