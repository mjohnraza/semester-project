import React, { useEffect, useMemo, useState } from 'react';
import { ExternalLink, Globe, Search, Trash2 } from 'lucide-react';
import { apiFetch } from '../api/client';
import { DiamondRule } from '../components/DiamondRule';
import { ProductSocialProof, RatingBadge } from '../components/ProductSocialProof';
import type { VaultItemRecord } from '../types/api';

export const VaultPage: React.FC = () => {
  const [items, setItems] = useState<VaultItemRecord[]>([]);
  const [filter, setFilter] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadVault = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await apiFetch<{ count: number; items: VaultItemRecord[] }>('/api/vault');
      setItems(data.items || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load Vault');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadVault();
  }, []);

  const filtered = useMemo(() => {
    const q = filter.trim().toLowerCase();
    if (!q) return items;
    return items.filter(
      (entry) =>
        entry.product.name.toLowerCase().includes(q) ||
        entry.product.description.toLowerCase().includes(q) ||
        entry.product.category.toLowerCase().includes(q),
    );
  }, [items, filter]);

  const handleRemove = async (productId: string) => {
    try {
      await apiFetch(`/api/vault/${encodeURIComponent(productId)}`, { method: 'DELETE' });
      setItems((prev) => prev.filter((item) => item.product_id !== productId));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to remove item');
    }
  };

  return (
    <div className="stack-lg">
      <header>
        <h1>Your Vault 🎁</h1>
        <DiamondRule />
        <p className="intro">
          Saved digital products and live web discoveries stored in your personal collection.
        </p>
      </header>

      <div className="tool-panel row-between">
        <div style={{ flex: 1, minWidth: 240, position: 'relative' }}>
          <Search
            size={15}
            color="var(--ink-soft)"
            style={{ position: 'absolute', left: 12, top: 13 }}
          />
          <input
            className="input"
            style={{ paddingLeft: 36 }}
            placeholder="Filter saved Vault items..."
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
          />
        </div>
        <span className="tag tag-gold">{items.length} saved</span>
      </div>

      {error && <div className="status-callout error">{error}</div>}

      {loading ? (
        <div className="tool-panel small">Loading Vault...</div>
      ) : filtered.length === 0 ? (
        <div className="tool-panel small" style={{ textAlign: 'center' }}>
          Your Vault is empty. Search for products in Discover and click <strong>Save to Vault</strong> on any result.
        </div>
      ) : (
        <div className="grid-2">
          {filtered.map((entry) => {
            const prod = entry.product;
            const isLive = prod.provenance_source === 'live_web_search';
            return (
              <article key={entry.product_id} className="tool-panel stack-sm" style={{ justifyContent: 'space-between' }}>
                <div className="stack-sm">
                  <div className="row-between">
                    <h3 style={{ fontFamily: 'var(--font-display)', fontSize: '1.2rem', fontWeight: 480, margin: 0 }}>
                      {prod.name}
                    </h3>
                    <span className={`tag ${isLive ? 'tag-success' : 'tag-gold'}`}>
                      {isLive && <Globe size={11} />}
                      {isLive ? 'Live Web' : 'Catalog'}
                    </span>
                  </div>
                  <div className="row-wrap">
                    <span className="tag">{prod.category}</span>
                    <span className="tag">{prod.pricing.model}</span>
                    <RatingBadge product={prod} />
                  </div>
                  <p className="small" style={{ margin: 0 }}>
                    {prod.description}
                  </p>
                  <ProductSocialProof product={prod} compact />
                </div>

                <div
                  className="row-between"
                  style={{ borderTop: '1px solid var(--rule)', paddingTop: 12, marginTop: 8 }}
                >
                  <span className="small">
                    Saved {new Date(entry.saved_at).toLocaleDateString()}
                  </span>
                  <div className="row-wrap">
                    <button
                      type="button"
                      className="btn-sm"
                      onClick={() => void handleRemove(entry.product_id)}
                    >
                      <Trash2 size={13} /> Remove
                    </button>
                    <a
                      href={prod.source_url}
                      target="_blank"
                      rel="noreferrer"
                      className="btn btn-primary btn-sm"
                    >
                      Visit <ExternalLink size={12} />
                    </a>
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
};
