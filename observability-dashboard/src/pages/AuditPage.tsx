import React, { useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { RefreshCw, Search } from 'lucide-react';
import { apiFetch } from '../api/client';
import type { AuditEvent } from '../types/api';

export const AuditPage: React.FC = () => {
  const [searchParams, setSearchParams] = useSearchParams();
  const initialTrace = searchParams.get('trace_id') || '';

  const [events, setEvents] = useState<AuditEvent[]>([]);
  const [traceFilter, setTraceFilter] = useState(initialTrace);
  const [statusFilter, setStatusFilter] = useState('ALL');
  const [textFilter, setTextFilter] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const loadAudit = (traceId = traceFilter) => {
    setLoading(true);
    setError(null);
    const url = traceId.trim()
      ? `/api/audit?limit=100&trace_id=${encodeURIComponent(traceId.trim())}`
      : '/api/audit?limit=100';
    apiFetch<{ count: number; events: AuditEvent[] }>(url)
      .then((data) => setEvents(data.events || []))
      .catch((err) => setError(err instanceof Error ? err.message : 'Unable to load audit trail'))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    loadAudit(initialTrace);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialTrace]);

  const filtered = useMemo(() => {
    const q = textFilter.trim().toLowerCase();
    return events.filter((ev) => {
      if (statusFilter !== 'ALL' && ev.status !== statusFilter) return false;
      if (!q) return true;
      return (
        ev.event_type.toLowerCase().includes(q) ||
        ev.agent_name.toLowerCase().includes(q) ||
        ev.trace_id.toLowerCase().includes(q) ||
        JSON.stringify(ev.payload).toLowerCase().includes(q)
      );
    });
  }, [events, statusFilter, textFilter]);

  return (
    <div className="stack-lg">
      <header className="row-between">
        <div>
          <h1>Audit Trail &amp; Traces</h1>
          <p className="intro">
            Immutable OpenTelemetry audit events with PII redaction, newest first.
          </p>
        </div>
        <button type="button" className="btn-sm" disabled={loading} onClick={() => loadAudit()}>
          <RefreshCw size={13} /> Refresh
        </button>
      </header>

      <div className="panel row-wrap" style={{ gap: 10 }}>
        <div style={{ flex: 1, minWidth: 200, position: 'relative' }}>
          <Search size={14} style={{ position: 'absolute', left: 10, top: 10, color: 'var(--ink-faint)' }} />
          <input
            className="input"
            style={{ paddingLeft: 32 }}
            placeholder="Filter by agent, event type, or payload…"
            value={textFilter}
            onChange={(e) => setTextFilter(e.target.value)}
          />
        </div>

        <input
          className="input mono"
          style={{ width: 240 }}
          placeholder="Exact trace_id…"
          value={traceFilter}
          onChange={(e) => setTraceFilter(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') {
              setSearchParams(traceFilter.trim() ? { trace_id: traceFilter.trim() } : {});
              loadAudit(traceFilter);
            }
          }}
        />

        <select
          className="select"
          style={{ width: 140 }}
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
        >
          <option value="ALL">All statuses</option>
          <option value="SUCCESS">SUCCESS</option>
          <option value="WARNING">WARNING</option>
          <option value="ERROR">ERROR</option>
        </select>

        <button
          type="button"
          className="btn-primary btn-sm"
          onClick={() => {
            setSearchParams(traceFilter.trim() ? { trace_id: traceFilter.trim() } : {});
            loadAudit(traceFilter);
          }}
        >
          Query Trace
        </button>
      </div>

      {error && <div className="callout error">{error}</div>}

      {loading ? (
        <div className="panel row-wrap">
          <span className="spinner" />
          <span className="small">Loading audit events…</span>
        </div>
      ) : filtered.length === 0 ? (
        <div className="panel small" style={{ textAlign: 'center' }}>
          No matching audit events found.
        </div>
      ) : (
        <div className="stack-sm">
          {filtered.map((event) => (
            <article key={event.event_id} className="panel stack-sm">
              <div className="row-between">
                <div className="row-wrap">
                  <span className={`tag ${event.status === 'SUCCESS' ? 'tag-success' : 'tag-error'}`}>
                    {event.status}
                  </span>
                  <strong>{event.event_type}</strong>
                  <span className="tag">{event.agent_name}</span>
                </div>
                <span className="small tabular">{new Date(event.timestamp).toLocaleString()}</span>
              </div>

              <div className="small mono" style={{ wordBreak: 'break-all' }}>
                trace:{event.trace_id} · span:{event.span_id}
                {event.latency_ms != null && ` · ${event.latency_ms} ms`}
              </div>

              <pre
                className="panel-alt mono"
                style={{ margin: 0, whiteSpace: 'pre-wrap', wordBreak: 'break-word', fontSize: '0.76rem' }}
              >
                {JSON.stringify(event.payload, null, 2)}
              </pre>
            </article>
          ))}
        </div>
      )}
    </div>
  );
};
