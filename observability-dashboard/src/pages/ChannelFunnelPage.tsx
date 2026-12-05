import React, { useCallback, useEffect, useState } from 'react';
import { Play, RefreshCw } from 'lucide-react';
import { apiFetch, ApiError } from '../api/client';

interface ChannelStats {
  posts_read: number;
  posts_quoted: number;
  quotes_kept: number;
  quotes_in_draft: number;
}

const CHANNEL_LABELS: Record<string, string> = {
  web: 'Web',
  hacker_news: 'Hacker News',
  stack_exchange: 'Stack Exchange',
};

const COUNTERS: Array<{ key: keyof ChannelStats; label: string }> = [
  { key: 'posts_read', label: 'Posts read' },
  { key: 'posts_quoted', label: 'Posts quoted' },
  { key: 'quotes_kept', label: 'Quotes kept' },
  { key: 'quotes_in_draft', label: 'Quotes in draft' },
];

export const ChannelFunnelPage: React.FC = () => {
  const [brief, setBrief] = useState(
    'Make a customer profile for freelance designers who hate invoicing',
  );
  const [channels, setChannels] = useState<Record<string, ChannelStats> | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const runScan = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await apiFetch<{
        note?: string;
        retrieval?: { channels?: Record<string, ChannelStats> };
      }>('/api/customers/draft', {
        method: 'POST',
        body: JSON.stringify({ brief, use_web_search: true }),
      });
      setChannels(data.retrieval?.channels ?? null);
      setNote(data.note ?? null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Customer scan failed');
    } finally {
      setLoading(false);
    }
  }, [brief]);

  // Try to surface the most recent persisted scan's channel tally on load.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const data = await apiFetch<{
          events?: Array<{ event_type: string; payload?: { channels?: Record<string, ChannelStats> } }>;
        }>('/api/audit?limit=50');
        const latest = (data.events || [])
          .filter((e) => e.event_type === 'customer_profile_drafted')
          .find((e) => e.payload?.channels && Object.keys(e.payload.channels).length > 0);
        if (!cancelled && latest?.payload?.channels) {
          setChannels(latest.payload.channels);
        }
      } catch {
        // Audit may be empty; ignore.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const channelNames = channels ? Object.keys(channels) : [];
  return (
    <div className="stack-lg">
      <header className="row-between">
        <div>
          <h1>Per-Channel Evidence Funnel</h1>
          <p className="intro">
            Posts read → quotes kept → quotes in draft, split by web / Hacker News / Stack
            Exchange. Run a scan to populate.
          </p>
        </div>
        <button type="button" className="btn-sm" disabled={loading} onClick={() => void runScan()}>
          <RefreshCw size={13} /> {loading ? 'Scanning…' : 'Refresh'}
        </button>
      </header>

      {error && <div className="callout error">{error}</div>}

      <section className="panel stack-sm">
        <div className="label-caps">Scan brief</div>
        <textarea
          className="input"
          rows={3}
          value={brief}
          onChange={(e) => setBrief(e.target.value)}
          style={{ width: '100%', resize: 'vertical' }}
        />
        <button
          type="button"
          className="btn-primary btn-sm"
          disabled={loading || !brief.trim()}
          onClick={() => void runScan()}
          style={{ alignSelf: 'flex-start' }}
        >
          <Play size={13} /> {loading ? 'Running scan…' : 'Run scan'}
        </button>
      </section>

      {loading && (
        <div className="panel row-wrap">
          <span className="spinner" />
          <span className="small">Researching customer evidence…</span>
        </div>
      )}

      {!loading && channels && channelNames.length > 0 && (
        <>
          <div className="grid-3">
            {channelNames.map((name) => {
              const c = channels[name];
              return (
                <section key={name} className="panel stack-sm">
                  <div className="row-between">
                    <strong>{CHANNEL_LABELS[name] || name.replace(/_/g, ' ')}</strong>
                    <span className="tag mono">{c.quotes_in_draft} in draft</span>
                  </div>
                  {COUNTERS.map(({ key, label }) => {
                    const value = c[key] || 0;
                    const width = key === 'posts_read' ? 100 : Math.round((value / Math.max(1, c.posts_read)) * 100);
                    return (
                      <div key={key} className="stack-sm" style={{ gap: 2 }}>
                        <div className="row-between small">
                          <span>{label}</span>
                          <span className="mono">{value}</span>
                        </div>
                        <div style={{ height: 6, borderRadius: 999, background: 'var(--rule)', overflow: 'hidden' }}>
                          <div
                            style={{
                              width: `${Math.min(100, Math.max(0, width))}%`,
                              height: '100%',
                              borderRadius: 999,
                              background: 'var(--accent)',
                            }}
                          />
                        </div>
                      </div>
                    );
                  })}
                </section>
              );
            })}
          </div>

          <section className="panel stack-sm">
            <div className="label-caps">Funnel totals</div>
            <div className="table-wrap">
              <table className="ops-table">
                <thead>
                  <tr>
                    <th>Channel</th>
                    {COUNTERS.map(({ label }) => (
                      <th key={label} style={{ textAlign: 'right' }}>
                        {label}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {channelNames.map((name) => {
                    const c = channels[name];
                    return (
                      <tr key={name}>
                        <td className="mono">{CHANNEL_LABELS[name] || name}</td>
                        {COUNTERS.map(({ key }) => (
                          <td key={key} className="tabular" style={{ textAlign: 'right' }}>
                            {c[key] || 0}
                          </td>
                        ))}
                      </tr>
                    );
                  })}
                  <tr>
                    <td className="mono">
                      <strong>Total</strong>
                    </td>
                    {COUNTERS.map(({ key }) => (
                      <td key={key} className="tabular" style={{ textAlign: 'right' }}>
                        <strong>
                          {channelNames.reduce((sum, n) => sum + (channels[n][key] || 0), 0)}
                        </strong>
                      </td>
                    ))}
                  </tr>
                </tbody>
              </table>
            </div>
          </section>

          {note && <div className="callout small">{note}</div>}
        </>
      )}

      {!loading && (!channels || channelNames.length === 0) && (
        <div className="panel small" style={{ textAlign: 'center' }}>
          No channel data yet. Run a scan above to see the evidence funnel.
        </div>
      )}
    </div>
  );
};

export default ChannelFunnelPage;
