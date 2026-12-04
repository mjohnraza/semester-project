import React, { useCallback, useEffect, useState } from 'react';
import {
  Check,
  Circle,
  Loader2,
  RefreshCw,
  UserRound,
  Workflow,
  X,
} from 'lucide-react';
import { apiFetch, ApiError } from '../api/client';

type StepStatus =
  | 'pending'
  | 'awaiting_approval'
  | 'running'
  | 'completed'
  | 'declined'
  | 'failed';

interface RunStep {
  id: string;
  tool: string;
  label: string;
  status: StepStatus;
  detail?: string | null;
  updated_at: string;
}

interface AgentRun {
  id: string;
  title: string;
  prompt: string;
  kind: 'chain' | 'customer';
  status: 'running' | 'completed' | 'attention' | 'declined' | 'failed';
  created_at: string;
  updated_at: string;
  steps: RunStep[];
}

const RUN_TAG: Record<AgentRun['status'], string> = {
  running: 'tag tag-accent',
  completed: 'tag tag-success',
  attention: 'tag tag-error',
  declined: 'tag',
  failed: 'tag tag-error',
};

const STEP_TAG: Record<StepStatus, string> = {
  pending: 'tag',
  awaiting_approval: 'tag tag-warning',
  running: 'tag tag-accent',
  completed: 'tag tag-success',
  declined: 'tag',
  failed: 'tag tag-error',
};

const stepIcon = (status: StepStatus) => {
  if (status === 'completed') return <Check size={12} />;
  if (status === 'declined' || status === 'failed') return <X size={12} />;
  if (status === 'running') return <Loader2 size={12} className="spin" />;
  return <Circle size={8} />;
};

export const AgentRunsPage: React.FC = () => {
  const [runs, setRuns] = useState<AgentRun[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    try {
      const data = await apiFetch<{ count: number; items: AgentRun[] }>(
        '/api/agent-runs?limit=50',
      );
      setRuns(data.items || []);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to load chat agent runs');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    const timer = window.setInterval(() => void load(), 5000);
    return () => window.clearInterval(timer);
  }, [load]);

  return (
    <div className="stack-lg">
      <header className="row-between">
        <div>
          <h1>Chat Agent Runs</h1>
          <p className="intro">
            Every chained <span className="mono">@radar → @draft → @vault</span> approval and every
            customer-profile artifact, traced step by step. Declines and failures stay visible
            instead of being counted as successes.
          </p>
        </div>
        <button type="button" className="btn-sm" disabled={loading} onClick={() => void load()}>
          <RefreshCw size={13} /> {loading ? 'Refreshing…' : 'Refresh'}
        </button>
      </header>

      {error && <div className="callout error">{error}</div>}

      {loading && runs.length === 0 ? (
        <div className="panel row-wrap">
          <span className="spinner" />
          <span className="small">Loading agent runs…</span>
        </div>
      ) : runs.length === 0 ? (
        <div className="panel small" style={{ textAlign: 'center' }}>
          No chat runs recorded yet. Ask for a product chain or a customer profile in the chat.
        </div>
      ) : (
        <div className="stack-md">
          {runs.map((run) => (
            <article key={run.id} className="panel stack-sm">
              <div className="row-between" style={{ alignItems: 'flex-start' }}>
                <div className="row-wrap" style={{ gap: 8 }}>
                  {run.kind === 'customer' ? <UserRound size={15} /> : <Workflow size={15} />}
                  <strong>{run.title}</strong>
                  <span className="tag mono">{run.id}</span>
                  <span className="tag">{run.kind}</span>
                </div>
                <div className="row-wrap" style={{ gap: 8 }}>
                  <span className={RUN_TAG[run.status] || 'tag'}>{run.status}</span>
                  <span className="small tabular">
                    {new Date(run.updated_at).toLocaleString()}
                  </span>
                </div>
              </div>

              <pre
                className="panel-alt mono"
                style={{ margin: 0, whiteSpace: 'pre-wrap', wordBreak: 'break-word', fontSize: '0.76rem' }}
              >
                {run.prompt}
              </pre>

              <ol className="run-steps">
                {run.steps.map((step) => (
                  <li key={step.id} className={`run-step ${step.status}`}>
                    <span className="run-step-dot">{stepIcon(step.status)}</span>
                    <div className="run-step-body">
                      <div className="row-wrap" style={{ gap: 8 }}>
                        <strong className="small">{step.label}</strong>
                        <span className="tag mono">{step.tool}</span>
                        <span className={STEP_TAG[step.status] || 'tag'}>{step.status}</span>
                      </div>
                      {step.detail && <div className="run-step-detail small">{step.detail}</div>}
                    </div>
                  </li>
                ))}
              </ol>
            </article>
          ))}
        </div>
      )}
    </div>
  );
};

export default AgentRunsPage;
