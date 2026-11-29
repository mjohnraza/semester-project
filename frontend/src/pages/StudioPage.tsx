import React, { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Globe, Search } from 'lucide-react';
import { apiFetch, ApiError } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { AgentPipeline } from '../components/AgentPipeline';
import { DiamondRule } from '../components/DiamondRule';
import { RecommendationCard } from '../components/RecommendationCard';
import { ScopeNotice } from '../components/ScopeNotice';
import type { DigitalProduct, RecommendationResponse, VaultItemRecord } from '../types/api';

const EXAMPLES = [
  {
    label: 'Open-source Vector DB',
    prompt: 'open-source vector database for Python',
    category: 'Vector Databases',
    budget: 0,
    oss: true,
  },
  {
    label: 'AI Coding Assistant',
    prompt: 'best AI coding assistant IDE',
    category: 'AI Tools',
    budget: 25,
    oss: false,
  },
  {
    label: 'Web Scraping Tool',
    prompt: 'web scraping API for dynamic JavaScript websites',
    category: 'Developer Tools',
    budget: 30,
    oss: false,
  },
];

export const StudioPage: React.FC = () => {
  const [searchParams] = useSearchParams();
  const { user, hasScope } = useAuth();
  const canRecommend = hasScope('run:recommend');
  const canSave = hasScope('write:saved');
  const firstName = user?.name?.split(' ')[0] || 'there';

  const [prompt, setPrompt] = useState(searchParams.get('q') || '');
  const [category, setCategory] = useState<string>('');
  const [budget, setBudget] = useState<number>(0);
  const [mustOss, setMustOss] = useState<boolean>(false);
  const [includeWebSearch, setIncludeWebSearch] = useState<boolean>(true);
  const [showTrace, setShowTrace] = useState<boolean>(false);

  const [pipelineStatus, setPipelineStatus] = useState<'idle' | 'running' | 'completed' | 'error'>('idle');
  const [result, setResult] = useState<RecommendationResponse | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [savedIds, setSavedIds] = useState<Set<string>>(new Set());

  useEffect(() => {
    apiFetch<{ items: VaultItemRecord[] }>('/api/vault')
      .then((res) => {
        setSavedIds(new Set(res.items.map((entry) => entry.product_id)));
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    const q = searchParams.get('q');
    if (q && canRecommend) {
      setPrompt(q);
      void runSearch({ prompt: q, category: '', budget: 0, oss: false });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams]);

  const runSearch = async (override?: {
    prompt: string;
    category: string;
    budget: number;
    oss: boolean;
  }) => {
    const activePrompt = (override?.prompt ?? prompt).trim();
    if (!activePrompt) return;

    const activeCategory = (override?.category ?? category) || null;
    const activeBudgetVal = override?.budget ?? budget;
    const activeOss = override?.oss ?? mustOss;
    const maxBudget = activeBudgetVal > 0 ? activeBudgetVal : activeOss ? 0.0 : null;

    setPipelineStatus('running');
    setErrorMsg(null);

    try {
      const data = await apiFetch<RecommendationResponse>('/api/recommend', {
        method: 'POST',
        body: JSON.stringify({
          raw_query: activePrompt,
          category: activeCategory,
          max_monthly_budget: maxBudget,
          must_have_open_source: activeOss,
          include_web_search: includeWebSearch,
          top_k: 6,
        }),
      });
      setResult(data);
      setPipelineStatus('completed');
    } catch (err) {
      setPipelineStatus('error');
      if (err instanceof ApiError) {
        setErrorMsg(`HTTP ${err.status}: ${err.message}`);
      } else {
        setErrorMsg(err instanceof Error ? err.message : 'Search failed');
      }
    }
  };

  const toggleSave = async (product: DigitalProduct) => {
    const currentlySaved = savedIds.has(product.id);
    try {
      if (currentlySaved) {
        await apiFetch(`/api/vault/${encodeURIComponent(product.id)}`, { method: 'DELETE' });
        setSavedIds((prev) => {
          const next = new Set(prev);
          next.delete(product.id);
          return next;
        });
      } else {
        await apiFetch('/api/vault', {
          method: 'POST',
          body: JSON.stringify({ product }),
        });
        setSavedIds((prev) => new Set(prev).add(product.id));
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to update Vault');
    }
  };

  return (
    <div className="stack-lg">
      <header>
        <div className="row-wrap" style={{ marginBottom: 6 }}>
          <span className="italic-label">Welcome, {firstName}</span>
        </div>
        <h1>Find Digital Products</h1>
        <DiamondRule />
        <p className="intro">
          Search across live web results and verified catalog entries to get ranked digital product recommendations.
        </p>
      </header>

      {!canRecommend ? (
        <ScopeNotice
          title="Recommendation Studio Requires run:recommend Scope"
          requiredScopes={['run:recommend']}
          message="Your current session has read-only Viewer privileges. Browse verified entries in the Catalog tab."
        />
      ) : (
        <section className="tool-panel stack-md">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void runSearch();
            }}
            className="row-wrap"
            style={{ gap: 10 }}
          >
            <div style={{ flex: 1, minWidth: 240, position: 'relative' }}>
              <Search
                size={16}
                color="var(--ink-soft)"
                style={{ position: 'absolute', left: 13, top: 13 }}
              />
              <input
                id="studioPrompt"
                className="input"
                style={{ paddingLeft: 38 }}
                type="text"
                placeholder="e.g. best open-source vector database, AI video editor, cloud CRM..."
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
              />
            </div>
            <button
              type="submit"
              className="btn-primary"
              disabled={pipelineStatus === 'running' || !prompt.trim()}
            >
              <Globe size={15} />
              {pipelineStatus === 'running' ? 'Searching Web...' : 'Search Products'}
            </button>
          </form>

          <div className="grid-3">
            <div>
              <label className="field-label" htmlFor="studioCategory">
                Category
              </label>
              <select
                id="studioCategory"
                className="select"
                value={category}
                onChange={(e) => setCategory(e.target.value)}
              >
                <option value="">Any Category</option>
                <option value="Vector Databases">Vector Databases</option>
                <option value="AI Tools">AI Tools</option>
                <option value="Developer Tools">Developer Tools</option>
                <option value="SaaS Platforms">SaaS Platforms</option>
                <option value="APIs">APIs</option>
                <option value="Online Courses">Online Courses</option>
              </select>
            </div>

            <div>
              <label className="field-label" htmlFor="studioBudget">
                Max Budget:{' '}
                <strong style={{ color: 'var(--gold)' }}>
                  {budget === 0
                    ? mustOss
                      ? 'Free ($0, OSS only)'
                      : 'No limit'
                    : `$${budget}/mo`}
                </strong>
              </label>
              <input
                id="studioBudget"
                type="range"
                min={0}
                max={100}
                step={5}
                value={budget}
                onChange={(e) => setBudget(Number(e.target.value))}
                style={{ width: '100%', marginTop: 8 }}
              />
            </div>

            <div className="row-wrap" style={{ alignItems: 'flex-end', paddingBottom: 6, gap: 16 }}>
              <label className="row-wrap" style={{ cursor: 'pointer', fontSize: '0.86rem' }}>
                <input
                  type="checkbox"
                  checked={includeWebSearch}
                  onChange={(e) => setIncludeWebSearch(e.target.checked)}
                />
                Live Web Search
              </label>
              <label className="row-wrap" style={{ cursor: 'pointer', fontSize: '0.86rem' }}>
                <input
                  type="checkbox"
                  checked={mustOss}
                  onChange={(e) => setMustOss(e.target.checked)}
                />
                Open Source Only
              </label>
            </div>
          </div>

          <div className="example-row">
            <span className="small">Try:</span>
            {EXAMPLES.map((ex) => (
              <button
                key={ex.label}
                type="button"
                className="btn-sm"
                onClick={() => {
                  setPrompt(ex.prompt);
                  setCategory(ex.category);
                  setBudget(ex.budget);
                  setMustOss(ex.oss);
                  void runSearch(ex);
                }}
              >
                {ex.label}
              </button>
            ))}
          </div>
        </section>
      )}

      {errorMsg && <div className="status-callout error">{errorMsg}</div>}

      {pipelineStatus === 'running' && (
        <div className="loading-panel">
          <span className="spinner" aria-hidden="true" />
          <span className="small">Searching the live web and ranking digital products…</span>
        </div>
      )}

      {result && pipelineStatus !== 'running' && (
        <section className="stack-md">
          <div className="row-between">
            <div className="stats-strip">
              <div className="stat-chip">
                <span className="stat-value tabular">{result.items.length}</span>
                <span className="stat-label">Matches</span>
              </div>
              <div className="stat-chip">
                <span className="stat-value tabular">
                  {result.execution_time_ms}
                  <small> ms</small>
                </span>
                <span className="stat-label">Latency</span>
              </div>
              <div className="stat-chip">
                <span className="stat-value stat-value-sm">{result.model_adapter_used}</span>
                <span className="stat-label">Ranker</span>
              </div>
            </div>
            <button
              type="button"
              className="btn-sm"
              onClick={() => setShowTrace((prev) => !prev)}
            >
              {showTrace ? 'Hide Agent Trace' : 'Show Agent Trace'}
            </button>
          </div>

          {showTrace && (
            <AgentPipeline
              status={pipelineStatus}
              executionTimeMs={result.execution_time_ms}
              traceId={result.audit_trace_id}
            />
          )}

          {result.items.length === 0 ? (
            <div className="tool-panel small" style={{ textAlign: 'center' }}>
              No products matched your filters. Try turning off Open Source Only or widening your query.
            </div>
          ) : (
            <div className="stack-md">
              {result.items.map((item) => (
                <RecommendationCard
                  key={item.product.id}
                  item={item}
                  isSaved={savedIds.has(item.product.id)}
                  canSave={canSave}
                  onToggleSave={(prod) => void toggleSave(prod)}
                />
              ))}
            </div>
          )}
        </section>
      )}
    </div>
  );
};
