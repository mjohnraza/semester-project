import React, { useEffect, useState } from 'react';
import { apiFetch } from '../api/client';
import { DiamondRule } from '../components/DiamondRule';
import type { AuditEvent } from '../types/api';

export const AuditPage: React.FC = () => {
  const [events, setEvents] = useState<AuditEvent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    apiFetch<{ count: number; events: AuditEvent[] }>('/api/audit?limit=50')
      .then((data) => setEvents(data.events || []))
      .catch((err) => setError(err instanceof Error ? err.message : 'Unable to load audit trail'))
      .finally(() => setLoading(false));
  }, []);

  return (
    <div className="stack-lg">
      <header>
        <h1>Audit Trail</h1>
        <DiamondRule />
        <p className="intro">
          Recent audit events. E-mail addresses are stored as SHA-256 prefixes, and non-admin
          sessions only see events carrying their own user id.
        </p>
      </header>

      {error && <div className="status-callout error">{error}</div>}
      {loading ? (
        <div className="tool-panel small">Loading audit events…</div>
      ) : events.length === 0 ? (
        <div className="tool-panel small" style={{ textAlign: 'center' }}>
          No audit events recorded for this account yet.
        </div>
      ) : (
        <div className="stack-sm">
          {events.map((event) => (
            <article key={event.event_id} className="tool-panel stack-sm">
              <div className="row-between row-wrap">
                <div className="row-wrap">
                  <span className={`tag ${event.status === 'SUCCESS' ? 'tag-success' : 'tag-error'}`}>
                    {event.status}
                  </span>
                  <strong>{event.event_type}</strong>
                  <span className="small">{event.agent_name}</span>
                </div>
                <span className="small tabular">{new Date(event.timestamp).toLocaleString()}</span>
              </div>
              <div className="small mono" style={{ wordBreak: 'break-all' }}>
                trace:{event.trace_id}
                {event.latency_ms != null && ` · ${event.latency_ms} ms`}
              </div>
              <pre className="small" style={{ margin: 0, whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>
                {JSON.stringify(event.payload, null, 2)}
              </pre>
            </article>
          ))}
        </div>
      )}
    </div>
  );
};
