import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { RefreshCw, Search, TrendingUp, Target, Scale, TrendingDown, Info, Hammer } from 'lucide-react';
import { ApiError } from '../api/client';
import { fetchAppStoreOpportunities } from '../api/client';
import { describeScanSource } from '../utils/scanProvenance';
import type { AppStoreOpportunityScan, OpportunityTopItem } from '../types/api';

const VERDICT_LABEL: Record<string, string> = {
  unchecked: 'not checked',
  unknown: 'measurement failed',
  dead: 'no demand',
  swap: 'no demand — swap out',
  own: 'you own this',
  push: 'close — push',
  maybe: 'some demand',
  target: 'target',
  hard: 'strong competition',
};

const VERDICT_CLASS: Record<string, string> = {
  own: 'tag tag-success',
  target: 'tag tag-success',
  push: 'tag tag-gold',
  maybe: 'tag tag-gold',
  hard: 'tag',
  dead: 'tag',
  swap: 'tag',
  unknown: 'tag',
  unchecked: 'tag',
};

/** Map a decision string to a human-readable label and a tab colour. */
const DECISION_CONFIG: Record<string, { label: string; tone: 'success' | 'gold' | 'muted' | 'danger' | 'neutral' }> = {
  promising: { label: 'Promising', tone: 'success' },
  low_demand: { label: 'Low demand', tone: 'danger' },
  crowded: { label: 'Crowded', tone: 'neutral' },
  uncertain: { label: 'Unclear', tone: 'neutral' },
  insufficient_evidence: { label: 'Insufficient data', tone: 'muted' },
};

const OPPORTUNITY_ICON: Record<string, React.ReactNode> = {
  own: <Target size={14} />,
  target: <TrendingUp size={14} />,
  push: <TrendingUp size={14} />,
  hard: <Scale size={14} />,
  dead: <TrendingDown size={14} />,
};

const OPPORTUNITY_CLASS: Record<string, string> = {
  own: 'tag tag-success',
  target: 'tag tag-success',
  push: 'tag tag-gold',
  hard: 'tag',
  dead: 'tag',
};

const DEFAULT_CATEGORIES = ['health', 'fintech', 'education', 'productivity', 'travel', 'photography', 'music'];

/** Turn one radar row into the brief that seeds the Create page. */
function briefFromOpportunity(item: OpportunityTopItem): string {
  const market = `${item.storefront.name} (${item.storefront.code.toUpperCase()}, ${item.storefront.language})`;
  const evidence = [
    `opportunity score ${item.score}`,
    `demand ${item.demand_score == null ? 'not measured' : item.demand_score}`,
    `difficulty ${item.difficulty_score == null ? 'not measured' : item.difficulty_score}`,
    item.density == null ? null : `market density ${item.density}`,
    `verdict "${VERDICT_LABEL[item.verdict] || item.verdict}"`,
  ].filter(Boolean);
  return [
    `Build an app for the App Store search phrase "${item.phrase}" in the ${market} storefront, ` +
      `scanned under the "${item.category}" category.`,
    '',
    `Radar evidence: ${evidence.join(', ')}.`,
    item.reason ? `Why this market: ${item.reason}` : '',
    'Differentiate from the apps already ranking for this phrase instead of cloning them.',
  ]
    .filter((line) => line !== '')
    .join('\n');
}

export const StudioPage: React.FC = () => {
  const navigate = useNavigate();
  const [categories, setCategories] = useState<string[]>(DEFAULT_CATEGORIES);
  const [query, setQuery] = useState('');
  const [storefronts, setStorefronts] = useState<string[]>(['us', 'de']);
  const [scan, setScan] = useState<AppStoreOpportunityScan | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const addQuery = () => {
    const phrase = query.trim();
    if (!phrase) return;
    setCategories((current) =>
      current.some((c) => c.toLowerCase() === phrase.toLowerCase()) ? current : [...current, phrase],
    );
    setQuery('');
  };

  const run = async (force = false) => {
    setLoading(true);
    setError(null);
    setScan(null);
    try {
      const data = await fetchAppStoreOpportunities(categories, storefronts, force);
      setScan(data);
    } catch (err) {
      setError(err instanceof ApiError ? `HTTP ${err.status}: ${err.message}` : 'Radar scan failed');
    } finally {
      setLoading(false);
    }
  };

  const customCategories = categories.filter((cat) => !DEFAULT_CATEGORIES.includes(cat));

  return (
    <div className="stack-lg">
      <header>
        <h1>Cross-Market Opportunity Radar</h1>
        <p className="intro">
          Find underserved app categories and keywords across the US, Germany, Japan and more.
          This is where to build, not what to buy: each row is a phrase-market combination with
          demand, competition and a verdict for a new product.
        </p>
      </header>

      {error && <div className="status-callout error">{error}</div>}

      <section className="tool-panel stack-md">
        <div className="row-between">
          <div>
            <div className="italic-label">Scan categories</div>
            <h2 style={{ marginBottom: 0 }}>What to scan for opportunities</h2>
          </div>
          <span className="small mono" style={{ color: 'var(--ink-soft)' }}>
            {categories.join(' · ')}
          </span>
        </div>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            addQuery();
          }}
          style={{ marginTop: 8 }}
        >
          <label className="field-label" htmlFor="radarQuery">
            Your query
          </label>
          <div className="row-wrap" style={{ gap: 8 }}>
            <input
              id="radarQuery"
              className="input"
              style={{ flex: 1, minWidth: 240 }}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Type a phrase to scan, e.g. habit tracker"
            />
            <button type="submit" className="btn btn-sm" disabled={!query.trim()}>
              Add query
            </button>
          </div>
        </form>
        <div className="row-wrap" style={{ gap: 8, marginTop: 8 }}>
          {[...DEFAULT_CATEGORIES, ...customCategories].map((cat) => (
            <label key={cat} className="small" style={{ display: 'flex', gap: 4, alignItems: 'center' }}>
              <input
                type="checkbox"
                checked={categories.includes(cat)}
                onChange={(e) =>
                  setCategories((current) =>
                    e.target.checked
                      ? [...current, cat]
                      : current.filter((c) => c !== cat),
                  )
                }
              />
              <span>{cat}</span>
            </label>
          ))}
        </div>
        <div className="row-wrap" style={{ gap: 8, marginTop: 8 }}>
          <label className="small">
            <span>Markets</span>
            <select
              className="select"
              value={storefronts.join(',')}
              onChange={(e) =>
                setStorefronts((e.target.value || 'us,de,jp').split(',').map((s) => s.trim()).filter(Boolean))
              }
            >
              <option value="us,de">US · Germany</option>
              <option value="us,de,jp">US · Germany · Japan</option>
              <option value="us,de,fr,jp">US · Germany · France · Japan</option>
              <option value="us,jp,kr,cn">US · Japan · Korea · China</option>
              <option value="us,gb,au">US · UK · Australia</option>
              <option value="us,de,jp,fr,es">US · Germany · Japan · France · Spain</option>
            </select>
          </label>
        </div>
        {scan && scan.cache && (
          <span className="small mono" style={{ color: 'var(--ink-soft)' }}>
            {describeScanSource(scan, scan.elapsed_ms ?? 0)}
          </span>
        )}
        <div className="row-wrap" style={{ gap: 10, marginTop: 10 }}>
          <button
            type="button"
            className="btn-primary"
            onClick={() => void run()}
            disabled={loading}
          >
            <Search size={14} /> {loading ? 'Scanning…' : 'Run radar'}
          </button>
          <button
            type="button"
            className="btn-sm"
            onClick={() => void run(true)}
            disabled={loading}
            title="Ignore today's cached measurements and ask the App Store again"
          >
            <RefreshCw size={14} /> Fresh scan
          </button>
          <span className="small" style={{ color: 'var(--ink-soft)' }}>
            {loading ? 'Search is in-flight across all selected storefronts.' : 'Scores are estimates from Apple\u2019s search endpoint; Apple does not publish search volume.'}
          </span>
        </div>
      </section>

      {scan?.top.length === 0 && !loading && (
        <section className="tool-panel">
          <p className="small" style={{ margin: 0 }}>
            No opportunities were ranked. Try a different category list or more storefronts.
          </p>
        </section>
      )}

      {scan && scan.top.length > 0 && (
        <section className="stack-md">
          {scan.by_decision && scan.by_decision.promising && (
            <div className="row-wrap" style={{ gap: 8, marginBottom: 12 }}>
              <span className="tag tag-success small">{DECISION_CONFIG.promising.label}</span>
              <span className="small">
                {scan.by_decision.promising.length} phrase-market pair{scan.by_decision.promising.length > 1 ? 's' : ''} scored promising.
              </span>
            </div>
          )}

          <div className="tool-panel" style={{ overflowX: 'auto' }}>
            <table className="aso-board">
              <thead>
                <tr>
                  <th>Category</th>
                  <th>Phrase</th>
                  <th>Market</th>
                  <th>Score</th>
                  <th>Demand</th>
                  <th>Difficulty</th>
                  <th>Verdict</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {scan.top.map((item) => (
                  <tr key={`${item.category}-${item.phrase}-${item.storefront.code}`}>
                    <td className="mono small" style={{ verticalAlign: 'top' }}>
                      {item.category}
                    </td>
                    <td className="mono small" style={{ verticalAlign: 'top' }}>
                      {item.phrase}
                    </td>
                    <td className="mono small" style={{ verticalAlign: 'top' }}>
                      {item.storefront.flag} {item.storefront.code.toUpperCase()} ({item.storefront.language})
                    </td>
                    <td className="mono">{item.score}</td>
                    <td className="mono">{item.demand_score == null ? '—' : item.demand_score}</td>
                    <td className="mono">{item.difficulty_score == null ? '—' : item.difficulty_score}</td>
                    <td>
                      <span className={VERDICT_CLASS[item.verdict] || 'tag'}>
                        {VERDICT_LABEL[item.verdict] || item.verdict}
                      </span>
                    </td>
                    <td className="small" style={{ verticalAlign: 'top' }}>
                      {OPPORTUNITY_ICON[item.opportunity] || <Info size={10} />}
                      <span className={OPPORTUNITY_CLASS[item.opportunity] || 'tag'}>
                        {item.opportunity}
                      </span>
                      <div className="small" style={{ marginTop: 2 }}>
                        {item.reason || 'No detail.'}
                      </div>
                      <button
                        type="button"
                        className="btn btn-sm"
                        style={{ marginTop: 6 }}
                        onClick={() =>
                          navigate(`/create?brief=${encodeURIComponent(briefFromOpportunity(item))}`)
                        }
                      >
                        <Hammer size={12} /> Build this
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="flex-row" style={{ gap: 16, flexWrap: 'wrap', marginTop: 12 }}>
            {scan.by_decision && Object.entries(scan.by_decision).map(([decision, items]) => {
              const config = DECISION_CONFIG[decision] || DECISION_CONFIG.uncertain;
              if (items.length === 0) return null;
              return (
                <div key={decision} className="card" style={{ flex: 1, minWidth: 220, maxWidth: 320 }}>
                  <h3>
                    <span className={`tag ${config.tone === 'success' ? 'tag-success' : config.tone === 'gold' ? 'tag-gold' : config.tone === 'danger' ? 'tag-danger' : config.tone === 'muted' ? 'tag-muted' : 'tag'}`}>
                      {config.label}
                    </span>
                    <span className="small mono" style={{ marginLeft: 6 }}>{items.length} items</span>
                  </h3>
                  <p className="small" style={{ margin: '4px 0 8px' }}>{config.label} phrase-markets for a new build.</p>
                  <div className="row-wrap" style={{ gap: 6 }}>
                    {items.slice(0, 4).map((it) => (
                      <div key={`${it.phrase}-${it.storefront.code}`} className="small" style={{ gap: 4 }}>
                        <span className="mono" style={{ fontSize: 11 }}>{it.phrase}</span>
                        <span className="small mono">{it.storefront.flag} {it.storefront.code}</span>
                        <span className={VERDICT_CLASS[it.verdict] || 'tag'}>{VERDICT_LABEL[it.verdict] || it.verdict}</span>
                        <span className="mono small">score {it.score}</span>
                      </div>
                    ))}
                  </div>
                </div>
              );
            })}
          </div>

          <div className="status-callout info small" style={{ marginTop: 12 }}>
            <Info size={12} style={{ marginRight: 6 }} />
            {scan.note || 'Scores are estimates from App Store search relevance; Apple does not publish search volume.'}
          </div>
        </section>
      )}
    </div>
  );
};

export default StudioPage;
