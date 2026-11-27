import React, { useEffect, useMemo, useState } from 'react';
import { Bookmark, Check, ExternalLink, Search, Trash2 } from 'lucide-react';
import { apiFetch } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { DiamondRule } from '../components/DiamondRule';
import { ProductSocialProof, RatingBadge } from '../components/ProductSocialProof';
import type { DigitalProduct, SavedProductEntry } from '../types/api';

export const CatalogPage: React.FC = () => {
  const { hasScope } = useAuth();
  const canSave = hasScope('write:saved');

  const [products, setProducts] = useState<DigitalProduct[]>([]);
  const [savedEntries, setSavedEntries] = useState<SavedProductEntry[]>([]);
  const [tab, setTab] = useState<'all' | 'saved'>('all');
  const [search, setSearch] = useState('');
  const [categoryFilter, setCategoryFilter] = useState('');
  const [selected, setSelected] = useState<DigitalProduct | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadData = async () => {
    setLoading(true);
    setError(null);
    try {
      const [prodData, savedData] = await Promise.all([
        apiFetch<DigitalProduct[]>('/api/products'),
        apiFetch<{ items: SavedProductEntry[] }>('/api/saved').catch(() => ({ items: [] })),
      ]);
      setProducts(prodData);
      setSavedEntries(savedData.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load catalog');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadData();
  }, []);

  const savedIds = useMemo(() => new Set(savedEntries.map((e) => e.product.id)), [savedEntries]);
  const categories = useMemo(
    () => Array.from(new Set(products.map((p) => p.category))).sort(),
    [products],
  );

  const filteredProducts = useMemo(() => {
    const base = tab === 'saved' ? savedEntries.map((s) => s.product) : products;
    const q = search.trim().toLowerCase();
    return base.filter((p) => {
      if (categoryFilter && p.category !== categoryFilter) return false;
      if (!q) return true;
      return (
        p.name.toLowerCase().includes(q) ||
        p.tagline.toLowerCase().includes(q) ||
        p.description.toLowerCase().includes(q) ||
        p.tags.some((t) => t.toLowerCase().includes(q))
      );
    });
  }, [tab, products, savedEntries, search, categoryFilter]);

  const toggleSave = async (productId: string) => {
    const isSaved = savedIds.has(productId);
    if (isSaved) {
      await apiFetch(`/api/saved/${encodeURIComponent(productId)}`, { method: 'DELETE' });
      setSavedEntries((prev) => prev.filter((e) => e.product.id !== productId));
    } else {
      await apiFetch('/api/saved', {
        method: 'POST',
        body: JSON.stringify({ product_id: productId }),
      });
      const updated = await apiFetch<{ items: SavedProductEntry[] }>('/api/saved');
      setSavedEntries(updated.items);
    }
  };

  return (
    <div className="stack-lg">
      <header>
        <h1>Verified Product Catalog &amp; Shortlist</h1>
        <DiamondRule />
        <p className="intro">
          Browse the curated digital product repository with provenance links, technical stack metadata, and your
          authenticated personal shortlist.
        </p>
      </header>

      <div className="tool-panel stack-md">
        <div className="row-between">
          <div className="row-wrap">
            <button
              type="button"
              className={`btn-sm ${tab === 'all' ? 'btn-primary' : ''}`}
              onClick={() => setTab('all')}
            >
              All Catalog ({products.length})
            </button>
            <button
              type="button"
              className={`btn-sm ${tab === 'saved' ? 'btn-primary' : ''}`}
              onClick={() => setTab('saved')}
            >
              Saved Shortlist ({savedEntries.length})
            </button>
          </div>
          {!canSave && (
            <span className="tag">Read-only mode (write:saved scope required to bookmark)</span>
          )}
        </div>

        <div className="grid-2">
          <div style={{ position: 'relative' }}>
            <Search
              size={15}
              color="var(--ink-soft)"
              style={{ position: 'absolute', left: 12, top: 13 }}
            />
            <input
              className="input"
              style={{ paddingLeft: 36 }}
              placeholder="Filter by name, tagline, or tag..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <select
            className="select"
            value={categoryFilter}
            onChange={(e) => setCategoryFilter(e.target.value)}
          >
            <option value="">All Categories</option>
            {categories.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </div>
      </div>

      {error && <div className="status-callout error">{error}</div>}

      {loading ? (
        <div className="tool-panel small">Loading verified product records...</div>
      ) : (
        <div className="grid-2">
          {filteredProducts.map((prod) => {
            const isSaved = savedIds.has(prod.id);
            return (
              <article key={prod.id} className="tool-panel stack-sm" style={{ justifyContent: 'space-between' }}>
                <div className="stack-sm">
                  <div className="row-between">
                    <h3 style={{ fontFamily: 'var(--font-display)', fontSize: '1.2rem', fontWeight: 480, margin: 0 }}>
                      {prod.name}
                    </h3>
                    <span className="tag tag-gold">{prod.category}</span>
                  </div>
                  <p className="small" style={{ margin: 0 }}>
                    {prod.tagline}
                  </p>
                  <div className="row-wrap">
                    <span className={`tag ${prod.pricing.model === 'Open Source' ? 'tag-success' : ''}`}>
                      {prod.pricing.model}
                    </span>
                    <span className="tag mono">
                      {prod.pricing.starting_price_usd_monthly
                        ? `$${prod.pricing.starting_price_usd_monthly}/mo`
                        : 'Free tier'}
                    </span>
                    {prod.license && <span className="tag mono">{prod.license}</span>}
                    <RatingBadge product={prod} />
                  </div>
                </div>

                <div
                  className="row-between"
                  style={{ borderTop: '1px solid var(--rule)', paddingTop: 12, marginTop: 8 }}
                >
                  <button
                    type="button"
                    className="btn-sm"
                    onClick={() => setSelected(selected?.id === prod.id ? null : prod)}
                  >
                    {selected?.id === prod.id ? 'Hide Details' : 'Inspect Specs'}
                  </button>

                  <div className="row-wrap">
                    {canSave && (
                      <button
                        type="button"
                        className={`btn-sm ${isSaved ? 'btn-primary' : ''}`}
                        onClick={() => void toggleSave(prod.id)}
                      >
                        {tab === 'saved' ? (
                          <>
                            <Trash2 size={13} /> Remove
                          </>
                        ) : isSaved ? (
                          <>
                            <Check size={13} /> Saved
                          </>
                        ) : (
                          <>
                            <Bookmark size={13} /> Save
                          </>
                        )}
                      </button>
                    )}
                    <a href={prod.source_url} target="_blank" rel="noreferrer" className="btn btn-sm">
                      Source <ExternalLink size={12} />
                    </a>
                  </div>
                </div>

                {selected?.id === prod.id && (
                  <div className="gold-callout stack-sm" style={{ marginTop: 8 }}>
                    <div className="italic-label">Provenance &amp; Capabilities</div>
                    <p className="small" style={{ margin: 0 }}>
                      {prod.description}
                    </p>
                    <div className="small">
                      <strong>Key Features:</strong> {prod.features.join(', ') || '—'}
                    </div>
                    <div className="small">
                      <strong>Tech Stack:</strong>{' '}
                      <span className="mono">{prod.technical_stack.join(', ') || 'General'}</span>
                    </div>
                    <ProductSocialProof product={prod} />
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
};
