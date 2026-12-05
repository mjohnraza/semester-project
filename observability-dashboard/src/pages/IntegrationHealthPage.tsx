import React, { useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { apiFetch, ApiError } from '../api/client';

interface Integration {
  id: string;
  name: string;
  state: string;
  configured: boolean;
  events: number;
  last_ok: boolean | null;
  last_detail: string | null;
  last_event_at: string | null;
  detail: string;
}

const STATE_TAG: Record<string, string> = {
  configured: 'tag tag-success',
  failing: 'tag tag-error',
  idle: 'tag',
};

export const IntegrationHealthPage: React.FC = () => {
  const [integrations, setIntegrations] = useState<Integration[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await apiFetch<{ integrations: Integration[] }>('/api/health');
      setIntegrations(data.integrations || []);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to load integration health');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  return (
    <div className="stack-lg">
      <header className="row-between">
        <div>
          <h1>Integration Health</h1>
          <p className="intro">
            State, event counts and last outcomes for every agent-stack integration.
          </p>
        </div>
        <button type="button" className="btn-sm" disabled={loading} onClick={() => void load()}>
          <RefreshCw size={13} /> {loading ? 'Refreshing…' : 'Refresh'}
        </button>
      </header>

      {error && <div className="callout error">{error}</div>}

      {loading && integrations.length === 0 ? (
        <div className="panel row-wrap">
          <span className="spinner" />
          <span className="small">Loading integration health…</span>
        </div>
      ) : (
        <div className="table-wrap">
          <table className="ops-table">
            <thead>
              <tr>
                <th>Integration</th>
                <th>State</th>
                <th style={{ textAlign: 'right' }}>Events</th>
                <th>Last OK</th>
                <th>Last detail</th>
                <th>Last event</th>
              </tr>
            </thead>
            <tbody>
              {integrations.map((item) => (
                <tr key={item.id}>
                  <td className="mono">{item.name}</td>
                  <td>
                    <span className={STATE_TAG[item.state] || 'tag'}>{item.state}</span>
                  </td>
                  <td className="tabular" style={{ textAlign: 'right' }}>
                    {item.events}
                  </td>
                  <td>
                    {item.last_ok === null ? '—' : item.last_ok ? 'yes' : 'no'}
                  </td>
                  <td className="small">{item.last_detail || item.detail || '—'}</td>
                  <td className="small mono">
                    {item.last_event_at ? new Date(item.last_event_at).toLocaleString() : '—'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
};

export default IntegrationHealthPage;
