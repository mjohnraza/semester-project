import React, { useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { apiFetch, ApiError } from '../api/client';
import { DiamondRule } from '../components/DiamondRule';
import type { AuditEvent } from '../types/api';

export const AuditPage: React.FC = () => {
  const [events, setEvents] = useState<AuditEvent[]>([]);
  const [traceFilter, setTraceFilter] = useState('');
  const [limit, setLimit] = useState(30);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadEvents = async () => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams({ limit: String(limit) });
      if (traceFilter.trim()) {
        params.set('trace_id', traceFilter.trim());
      }
      const data = await apiFetch<{ count: number; events: AuditEvent[] }>(
        `/api/audit?${params.toString()}`,
      );
      setEvents(data.events || []);
    } catch (err) {
      setError(
        err instanceof ApiError ? `HTTP ${err.status}: ${err.message}` : 'Failed to load audit trail',
      );
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadEvents();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="stack-lg">
      <header className="row-between" style={{ alignItems: 'flex-end' }}>
        <div>
          <h1>OpenTelemetry Audit Trail</h1>
          <p className="intro" style={{ marginBottom: 0 }}>
            Immutable span-correlated telemetry across agent execution, OAuth 2.0 token issuance, and RBAC enforcement.
          </p>
        </div>
        <button type="button" className="btn-primary" onClick={() => void loadEvents()}>
          <RefreshCw size={14} /> Refresh Events
        </button>
      </header>
      <DiamondRule />

      <div className="tool-panel grid-3">
        <div style={{ gridColumn: 'span 2' }}>
          <label className="field-label" htmlFor="traceFilter">
            Filter by Trace ID (optional)
          </label>
          <input
            id="traceFilter"
            className="input mono"
            placeholder="Paste full 32-char OpenTelemetry trace_id..."
            value={traceFilter}
            onChange={(e) => setTraceFilter(e.target.value)}
          />
        </div>
        <div className="row-wrap" style={{ alignItems: 'flex-end' }}>
          <div style={{ flex: 1 }}>
            <label className="field-label" htmlFor="auditLimit">
              Limit
            </label>
            <select
              id="auditLimit"
              className="select"
              value={limit}
              onChange={(e) => setLimit(Number(e.target.value))}
            >
              {[15, 30, 50, 100].map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </select>
          </div>
          <button type="button" onClick={() => void loadEvents()}>
            Apply Filter
          </button>
        </div>
      </div>

      {error && <div className="status-callout error">{error}</div>}

      {loading ? (
        <div className="tool-panel small">Loading OpenTelemetry audit records...</div>
      ) : events.length === 0 ? (
        <div className="tool-panel small">No audit events recorded for this filter.</div>
      ) : (
        <div className="table-wrap">
          <table className="editorial-table tabular">
            <thead>
              <tr>
                <th>Time</th>
                <th>Agent</th>
                <th>Event Type</th>
                <th>Trace ID</th>
                <th>Latency</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {events.map((evt) => (
                <tr key={evt.event_id}>
                  <td className="mono" style={{ whiteSpace: 'nowrap' }}>
                    {new Date(evt.timestamp).toLocaleTimeString()}
                  </td>
                  <td>
                    <strong>{evt.agent_name}</strong>
                  </td>
                  <td>
                    <div className="mono">{evt.event_type}</div>
                    <div className="small mono" style={{ fontSize: '0.73rem', marginTop: 2 }}>
                      {JSON.stringify(evt.payload)}
                    </div>
                  </td>
                  <td className="mono" style={{ fontSize: '0.76rem' }}>
                    {evt.trace_id.slice(0, 14)}...
                  </td>
                  <td className="mono">{evt.latency_ms ? `${evt.latency_ms} ms` : '—'}</td>
                  <td>
                    <span
                      className={`tag ${
                        evt.status === 'SUCCESS'
                          ? 'tag-success'
                          : evt.status === 'WARNING'
                            ? 'tag-gold'
                            : 'tag-error'
                      }`}
                    >
                      {evt.status}
                    </span>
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
