import React, { useCallback, useEffect, useState } from 'react';
import { Activity, FlaskConical, Gauge, Play, RefreshCw } from 'lucide-react';
import { apiFetch, ApiError } from '../api/client';
import { DiamondRule } from '../components/DiamondRule';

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
  weights_kept?: 'tuned' | 'default';
  dataset: { path: string; records: number; label_sources: string[] };
  weak_examples?: number;
  training: {
    status: string;
    reason?: string;
    adapter_path?: string;
    train_loss?: number | null;
    eval_loss?: number | null;
  };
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
  training: {
    ready: boolean;
    blockers: string[];
    notes: string[];
    model: string;
    quantization: string;
  };
  last_run: LoopRun | null;
}

const pct = (value?: number) => (value == null ? '—' : `${(value * 100).toFixed(1)}%`);

const weightLine = (weights?: Record<string, number>) =>
  weights
    ? Object.entries(weights)
        .map(([key, value]) => `${key} ${value.toFixed(2)}`)
        .join(' · ')
    : '—';

export const TuningPage: React.FC = () => {
  const [status, setStatus] = useState<TuningStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [iterations, setIterations] = useState(3);
  const [train, setTrain] = useState(false);
  const [applyWeights, setApplyWeights] = useState(true);

  const load = useCallback(async () => {
    try {
      const data = await apiFetch<TuningStatus>('/api/tuning/status');
      setStatus(data);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to load tuning status');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!status?.state.running) return;
    const timer = window.setInterval(() => void load(), 3000);
    return () => window.clearInterval(timer);
  }, [status?.state.running, load]);

  const startLoop = async () => {
    setError(null);
    setNotice(null);
    try {
      await apiFetch('/api/tuning/loop', {
        method: 'POST',
        body: JSON.stringify({
          iterations,
          train,
          apply_weights: applyWeights,
        }),
      });
      setNotice('Improvement loop started. Results appear here as each iteration finishes.');
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not start the improvement loop');
    }
  };

  const lastRun = status?.last_run;
  // The dashboard is a separate console: in dev it runs as its own Vite
  // server on 5174, in production it is mounted at /dashboard here.
  const dashboardHref =
    typeof window !== 'undefined' && window.location.port === '5173'
      ? 'http://127.0.0.1:5174/loop'
      : '/dashboard/loop';

  return (
    <div className="stack-lg">
      <header className="row-between">
        <div>
          <h1>Fine-Tuning &amp; Reranker Loop</h1>
          <DiamondRule />
          <p className="intro">
            Turn this workspace&apos;s own history into better rankings: the loop scores reranker
            weight configurations against saved and vaulted results, applies the winner, and can
            fine-tune an adapter from the dataset it builds.
          </p>
        </div>
        <div className="row-wrap" style={{ gap: 8 }}>
          <a className="btn-sm" href={dashboardHref} target="_blank" rel="noreferrer">
            <Activity size={13} /> Monitor in dashboard
          </a>
          <button type="button" className="btn-sm" onClick={() => void load()} disabled={loading}>
            <RefreshCw size={13} /> {loading ? 'Loading…' : 'Refresh'}
          </button>
        </div>
      </header>

      {error && <div className="status-callout error">{error}</div>}
      {notice && <div className="status-callout success">{notice}</div>}

      {status && (
        <>
          <div className="tuning-kpis">
            <div className="card tuning-kpi">
              <span className="small">Labelled queries</span>
              <strong>{status.examples_available}</strong>
              <span className="small">
                saved or vaulted · {status.weak_examples_available} weak app top-1 ignored
              </span>
            </div>
            <div className="card tuning-kpi">
              <span className="small">Dataset records</span>
              <strong>{status.dataset.records}</strong>
              <span className="small">{status.dataset.exists ? 'on disk' : 'not built yet'}</span>
            </div>
            <div className="card tuning-kpi">
              <span className="small">Reranker weights</span>
              <strong>{status.weights_applied ? 'Tuned' : 'Default'}</strong>
              <span className="small mono">{weightLine(status.active_weights)}</span>
            </div>
            <div className="card tuning-kpi">
              <span className="small">Adapter</span>
              <strong>{status.training.ready ? 'Ready to train' : 'Blocked'}</strong>
              <span className="small">{status.training.model}</span>
            </div>
          </div>

          <div className="grid-2">
            <section className="card stack-sm">
              <span className="italic-label">Data sources</span>
              <div className="tuning-source-row">
                <span>Discovery history</span>
                <strong>{status.data_sources.history_entries}</strong>
              </div>
              <div className="tuning-source-row">
                <span>Saved products</span>
                <strong>{status.data_sources.saved_products}</strong>
              </div>
              <div className="tuning-source-row">
                <span>Vault items</span>
                <strong>{status.data_sources.vault_items}</strong>
              </div>
              <div className="tuning-source-row">
                <span>Customer profiles</span>
                <strong>{status.data_sources.customer_profiles}</strong>
              </div>
              <p className="small" style={{ margin: 0 }}>
                Only products you saved or vaulted count as labels. The app&apos;s own top result is
                recorded as weak evidence and excluded from every hit rate and nDCG score.
              </p>
            </section>

            <section className="card stack-sm">
              <span className="italic-label">Training readiness</span>
              {status.training.ready ? (
                <span className="tag tag-success">
                  <FlaskConical size={12} /> ML stack and dataset ready
                </span>
              ) : (
                <ul className="tuning-blockers">
                  {status.training.blockers.map((blocker) => (
                    <li key={blocker}>{blocker}</li>
                  ))}
                </ul>
              )}
              {status.training.notes.map((note) => (
                <span key={note} className="small">
                  {note}
                </span>
              ))}
            </section>
          </div>

          <section className="card stack-sm">
            <span className="italic-label">Run the loop</span>
            <div className="row-wrap" style={{ gap: 16, alignItems: 'flex-end' }}>
              <label className="field-label" style={{ margin: 0 }}>
                Iterations
                <select
                  className="input"
                  value={iterations}
                  onChange={(event) => setIterations(Number(event.target.value))}
                  disabled={status.state.running}
                >
                  {[1, 2, 3, 4, 5].map((value) => (
                    <option key={value} value={value}>
                      {value}
                    </option>
                  ))}
                </select>
              </label>
              <label className="row-wrap small" style={{ gap: 6, alignItems: 'center' }}>
                <input
                  type="checkbox"
                  checked={applyWeights}
                  onChange={(event) => setApplyWeights(event.target.checked)}
                  disabled={status.state.running}
                />
                Apply winning weights to live reranking
              </label>
              <label className="row-wrap small" style={{ gap: 6, alignItems: 'center' }}>
                <input
                  type="checkbox"
                  checked={train}
                  onChange={(event) => setTrain(event.target.checked)}
                  disabled={status.state.running}
                />
                Also train an adapter when the ML stack is ready
              </label>
              <button
                type="button"
                className="btn-sm"
                onClick={() => void startLoop()}
                disabled={status.state.running || status.examples_available === 0}
              >
                <Play size={13} /> {status.state.running ? 'Loop running…' : 'Start improvement loop'}
              </button>
            </div>
            {status.examples_available === 0 && (
              <span className="small">
                Save or vault a recommended product first. App top-1 matches are weak evidence, so
                the loop refuses to score or call itself improved on them.
              </span>
            )}
            {status.state.running && (
              <span className="row-wrap small" style={{ gap: 8 }}>
                <span className="spinner" aria-hidden="true" /> {status.state.stage}
              </span>
            )}
            {status.state.error && <div className="status-callout error">{status.state.error}</div>}
          </section>

          {lastRun && (
            <section className="card stack-sm">
              <div className="row-between">
                <span className="italic-label">Last run</span>
                <span className="mono small">{lastRun.finished_at}</span>
              </div>
              <div className="tuning-kpis">
                <div className="tuning-kpi">
                  <span className="small">Baseline hit@5</span>
                  <strong>{pct(lastRun.baseline.hit_rate_at_5)}</strong>
                </div>
                <div className="tuning-kpi">
                  <span className="small">Best hit@5</span>
                  <strong>{pct(lastRun.best.hit_rate_at_5)}</strong>
                </div>
                <div className="tuning-kpi">
                  <span className="small">Best nDCG@5</span>
                  <strong>{lastRun.best.ndcg_at_5.toFixed(4)}</strong>
                </div>
                <div className="tuning-kpi">
                  <span className="small">Dataset</span>
                  <strong>{lastRun.dataset.records}</strong>
                </div>
              </div>

              <div className="row-wrap small" style={{ gap: 10 }}>
                <span className="tag tag-gold">
                  <Gauge size={12} /> {lastRun.improved ? 'Improved' : 'No improvement'}
                </span>
                <span className="tag">
                  {lastRun.weights_applied ? 'tuned weights applied' : 'default weights kept'}
                </span>
                {typeof lastRun.weak_examples === 'number' && (
                  <span className="tag tag-muted">{lastRun.weak_examples} weak excluded</span>
                )}
                <span className="tag">training: {lastRun.training.status}</span>
              </div>
              {lastRun.training.reason && (
                <span className="small">{lastRun.training.reason}</span>
              )}
              <span className="small mono">best: {weightLine(lastRun.best_weights)}</span>

              <div className="table-wrap">
                <table className="editorial-table">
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
                        <td className="mono small">{weightLine(row.weights)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}
        </>
      )}
    </div>
  );
};

export default TuningPage;
