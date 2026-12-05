import React, { useEffect, useState } from 'react';
import { RefreshCw, Trophy, ExternalLink, Sparkles } from 'lucide-react';
import { ApiError } from '../api/client';
import { fetchProductHuntLeaderboard } from '../api/client';

interface PHItem {
  rank?: number | null;
  name?: string;
  slug?: string;
  tagline?: string;
  points?: number | null;
  url?: string;
  website_url?: string;
  thumbnail_url?: string;
  categories?: string[];
  has_mcp_server?: boolean;
  open_source?: boolean;
  makers?: string[];
}

export const ProductHuntPage: React.FC = () => {
  const [items, setItems] = useState<PHItem[]>([]);
  const [period, setPeriod] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchProductHuntLeaderboard();
      setItems(data.items || []);
      setPeriod(data.period || null);
    } catch (err) {
      setError(err instanceof ApiError ? `HTTP ${err.status}: ${err.message}` : 'Failed to load leaderboard');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  return (
    <div className="stack-lg">
      <header>
        <h1>Product Hunt Leaderboard</h1>
        <p className="intro">
          The products hunted today on Product Hunt — ranked by points. Use it to spot what's
          launching, which categories are hot, and which launches ship an MCP server you can
          wire into your own agent stack.
        </p>
      </header>

      {error && <div className="status-callout error">{error}</div>}

      <section className="tool-panel stack-md">
        <div className="row-between">
          <div>
            <div className="italic-label">Today's hunts</div>
            <h2 style={{ marginBottom: 0 }}>
              {period?.date ? `Leaderboard for ${period.date}` : 'Daily leaderboard'}
            </h2>
          </div>
          <button type="button" className="btn-sm" onClick={() => void load()} disabled={loading}>
            <RefreshCw size={14} /> {loading ? 'Loading…' : 'Refresh'}
          </button>
        </div>
      </section>

      {loading && items.length === 0 && (
        <div className="loading-panel">
          <span className="spinner" aria-hidden="true" />
          <span className="small">Loading leaderboard…</span>
        </div>
      )}

      {items.length > 0 && (
        <section className="tool-panel" style={{ overflowX: 'auto' }}>
          <table className="aso-board">
            <thead>
              <tr>
                <th>Rank</th>
                <th>Product</th>
                <th>Tagline</th>
                <th>Points</th>
                <th>Categories</th>
                <th>Links</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.slug || item.name}>
                  <td className="mono">
                    <Trophy size={12} style={{ marginRight: 4, verticalAlign: 'middle' }} />
                    {item.rank ?? '—'}
                  </td>
                  <td>
                    <div className="row-wrap" style={{ gap: 8, alignItems: 'center' }}>
                      {item.thumbnail_url && (
                        <img
                          src={item.thumbnail_url}
                          alt={item.name || ''}
                          style={{ width: 32, height: 32, borderRadius: 6, objectFit: 'cover' }}
                        />
                      )}
                      <strong>{item.name}</strong>
                      {item.has_mcp_server && (
                        <span className="tag tag-gold small">
                          <Sparkles size={10} /> MCP
                        </span>
                      )}
                      {item.open_source && <span className="tag tag-success small">OSS</span>}
                    </div>
                  </td>
                  <td className="small">{item.tagline}</td>
                  <td className="mono">{item.points ?? '—'}</td>
                  <td className="small">{(item.categories || []).join(', ')}</td>
                  <td className="small">
                    {item.url && (
                      <a href={item.url} target="_blank" rel="noreferrer" className="row-wrap" style={{ gap: 4 }}>
                        <ExternalLink size={12} /> PH
                      </a>
                    )}
                    {item.website_url && (
                      <>
                        {' · '}
                        <a href={item.website_url} target="_blank" rel="noreferrer" className="row-wrap" style={{ gap: 4 }}>
                          <ExternalLink size={12} /> site
                        </a>
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

      {!loading && items.length === 0 && !error && (
        <section className="tool-panel">
          <p className="small" style={{ margin: 0 }}>No leaderboard entries returned.</p>
        </section>
      )}
    </div>
  );
};

export default ProductHuntPage;