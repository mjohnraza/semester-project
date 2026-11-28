import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ExternalLink, History, RotateCcw, Trash2 } from 'lucide-react';
import { apiFetch } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { DiamondRule } from '../components/DiamondRule';
import type { HistoryEntryRecord } from '../types/api';

export const HistoryPage: React.FC = () => {
  const navigate = useNavigate();
  const { hasScope } = useAuth();
  const [entries, setEntries] = useState<HistoryEntryRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadHistory = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await apiFetch<{ count: number; items: HistoryEntryRecord[] }>('/api/history');
      setEntries(data.items || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load viewing history');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadHistory();
  }, []);

  const handleClear = async () => {
    try {
      await apiFetch('/api/history', { method: 'DELETE' });
      setEntries([]);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to clear history');
    }
  };

  return (
    <div className="stack-lg">
      <header className="row-between" style={{ alignItems: 'flex-end' }}>
        <div>
          <h1>Viewing History</h1>
          <p className="intro" style={{ marginBottom: 0 }}>
            Your recent product searches and discovered results.
          </p>
        </div>
        {entries.length > 0 && hasScope('write:saved') && (
          <button type="button" className="btn-sm" onClick={() => void handleClear()}>
            <Trash2 size={13} /> Clear History
          </button>
        )}
      </header>
      <DiamondRule />

      {error && <div className="status-callout error">{error}</div>}

      {loading ? (
        <div className="tool-panel small">Loading viewing history...</div>
      ) : entries.length === 0 ? (
        <div className="tool-panel small" style={{ textAlign: 'center' }}>
          No searches recorded yet. Run a search in Studio to see your viewing history here.
        </div>
      ) : (
        <div className="stack-md">
          {entries.map((entry) => (
            <article key={entry.id} className="tool-panel stack-sm">
              <div className="row-between">
                <div className="row-wrap">
                  <History size={16} color="var(--gold)" />
                  <h3 style={{ fontFamily: 'var(--font-display)', fontSize: '1.15rem', fontWeight: 480, margin: 0 }}>
                    {entry.query}
                  </h3>
                  <span className="tag tag-gold">{entry.result_count} results</span>
                </div>
                <div className="row-wrap">
                  <span className="small">{new Date(entry.viewed_at).toLocaleString()}</span>
                  <button
                    type="button"
                    className="btn-sm"
                    onClick={() => navigate(`/?q=${encodeURIComponent(entry.query)}`)}
                  >
                    <RotateCcw size={13} /> Search Again
                  </button>
                </div>
              </div>

              {entry.top_items.length > 0 && (
                <div className="gold-callout stack-sm" style={{ padding: '12px 16px' }}>
                  {entry.top_items.map((item) => (
                    <div key={item.id} className="row-between" style={{ fontSize: '0.86rem' }}>
                      <div className="row-wrap">
                        <strong>{item.name}</strong>
                        <span className="tag" style={{ fontSize: '0.72rem' }}>
                          {item.source === 'live_web_search' ? 'Live Web' : 'Catalog'}
                        </span>
                      </div>
                      <a href={item.url} target="_blank" rel="noreferrer" className="small" style={{ color: 'var(--gold)' }}>
                        Visit <ExternalLink size={11} style={{ verticalAlign: 'middle' }} />
                      </a>
                    </div>
                  ))}
                </div>
              )}
            </article>
          ))}
        </div>
      )}
    </div>
  );
};
