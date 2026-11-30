import React, { useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { DollarSign, MessageCircle, Search, Sparkles } from 'lucide-react';
import { apiFetch, ApiError } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { AgentPipeline } from '../components/AgentPipeline';
import { DiamondRule } from '../components/DiamondRule';
import { RecommendationCard } from '../components/RecommendationCard';
import { ScopeNotice } from '../components/ScopeNotice';
import type { DigitalProduct, RecommendationResponse, VaultItemRecord } from '../types/api';

// ── Quick prompt chips ────────────────────────────────────────────────────────
const PROMPT_CHIPS = [
  { label: '💸 Best possible price', prompt: 'best possible price digital tool', budget: 0, oss: false },
  { label: '🆓 Cheapest free tier', prompt: 'best tool with a free tier forever', budget: 0, oss: false },
  { label: '🪙 Under $20/mo', prompt: 'affordable developer tool under $20', budget: 20, oss: false },
  { label: '📦 Open-source & free', prompt: 'open-source free alternative', budget: 0, oss: true },
  { label: '🎯 Lowest paid plan', prompt: 'cheapest paid plan professional SaaS', budget: 50, oss: false },
];

// ── Example searches ──────────────────────────────────────────────────────────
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
  const promptRef = useRef<HTMLInputElement>(null);

  const [prompt, setPrompt] = useState(searchParams.get('q') || '');
  const [category, setCategory] = useState<string>('');
  const [budget, setBudget] = useState<number>(0);
  const [priceInput, setPriceInput] = useState<string>('');   // the typed $ value
  const [mustOss, setMustOss] = useState<boolean>(false);
  const [includeWebSearch, setIncludeWebSearch] = useState<boolean>(true);
  const [showTrace, setShowTrace] = useState<boolean>(false);

  const [pipelineStatus, setPipelineStatus] = useState<'idle' | 'running' | 'completed' | 'error'>('idle');
  const [result, setResult] = useState<RecommendationResponse | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [savedIds, setSavedIds] = useState<Set<string>>(new Set());

  // ── sync slider ↔ text input ──────────────────────────────────────────────
  const handleSliderChange = (val: number) => {
    setBudget(val);
    setPriceInput(val === 0 ? '' : String(val));
  };
  const handlePriceInput = (raw: string) => {
    setPriceInput(raw);
    const parsed = parseFloat(raw);
    if (!isNaN(parsed) && parsed >= 0) setBudget(Math.min(parsed, 500));
    else if (raw === '') setBudget(0);
  };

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

    // Auto-inject price intent when user is hunting for cheapest options
    const pricedPrompt =
      (maxBudget !== null && maxBudget === 0 && !activeOss)
        ? `${activePrompt} free cheapest best price`
        : (maxBudget !== null && maxBudget > 0 && maxBudget < 30)
          ? `${activePrompt} affordable under $${maxBudget}`
          : activePrompt;

    setPipelineStatus('running');
    setErrorMsg(null);

    try {
      const data = await apiFetch<RecommendationResponse>('/api/recommend', {
        method: 'POST',
        body: JSON.stringify({
          raw_query: pricedPrompt,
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
          Search across live web results and verified catalog entries — ranked by price, relevance, and fit.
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

          {/* ── Chat-style prompt chips ──────────────────────────────── */}
          <div>
            <div className="field-label" style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 8 }}>
              <MessageCircle size={13} color="var(--gold)" />
              Quick prompts
            </div>
            <div className="row-wrap" style={{ gap: 8 }}>
              {PROMPT_CHIPS.map((chip) => (
                <button
                  key={chip.label}
                  type="button"
                  className="btn-sm"
                  style={{ borderRadius: 999, fontWeight: 500 }}
                  onClick={() => {
                    setPrompt(chip.prompt);
                    setBudget(chip.budget);
                    setPriceInput(chip.budget === 0 ? '' : String(chip.budget));
                    setMustOss(chip.oss);
                    void runSearch({ prompt: chip.prompt, category, budget: chip.budget, oss: chip.oss });
                  }}
                >
                  {chip.label}
                </button>
              ))}
            </div>
          </div>

          {/* ── Main search bar ──────────────────────────────────────── */}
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
                ref={promptRef}
                id="studioPrompt"
                className="input"
                style={{ paddingLeft: 38 }}
                type="text"
                placeholder="e.g. best open-source vector database, AI video editor, cheapest CRM..."
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
              />
            </div>
            <button
              type="submit"
              className="btn-primary"
              disabled={pipelineStatus === 'running' || !prompt.trim()}
            >
              <Sparkles size={15} />
              {pipelineStatus === 'running' ? 'Searching...' : 'Find Products'}
            </button>
          </form>

          {/* ── Filters ─────────────────────────────────────────────── */}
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

            {/* Price / budget column */}
            <div>
              <label className="field-label" htmlFor="studioPrice">
                Max Price{' '}
                <strong style={{ color: 'var(--gold)' }}>
                  {budget === 0
                    ? mustOss ? 'Free (OSS only)' : 'Any price'
                    : `$${budget}/mo`}
                </strong>
              </label>
              {/* numeric $ input + slider together */}
              <div className="row-wrap" style={{ gap: 8, marginTop: 6, alignItems: 'center' }}>
                <div style={{ position: 'relative', width: 110, flexShrink: 0 }}>
                  <DollarSign
                    size={13}
                    color="var(--ink-soft)"
                    style={{ position: 'absolute', left: 9, top: '50%', transform: 'translateY(-50%)' }}
                  />
                  <input
                    id="studioPrice"
                    className="input"
                    style={{ paddingLeft: 26, fontSize: '0.88rem', height: 38 }}
                    type="number"
                    min={0}
                    max={500}
                    step={5}
                    placeholder="e.g. 20"
                    value={priceInput}
                    onChange={(e) => handlePriceInput(e.target.value)}
                  />
                </div>
                <input
                  type="range"
                  min={0}
                  max={200}
                  step={5}
                  value={budget}
                  onChange={(e) => handleSliderChange(Number(e.target.value))}
                  style={{ flex: 1, minWidth: 60 }}
                />
              </div>
              <div className="small" style={{ marginTop: 4, opacity: 0.65 }}>
                {budget === 0 ? 'No price limit — show all' : `Rank products ≤ $${budget}/mo highest`}
              </div>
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

          {/* ── Example searches ─────────────────────────────────────── */}
          <div className="example-row">
            <span className="small">More examples:</span>
            {EXAMPLES.map((ex) => (
              <button
                key={ex.label}
                type="button"
                className="btn-sm"
                onClick={() => {
                  setPrompt(ex.prompt);
                  setCategory(ex.category);
                  setBudget(ex.budget);
                  setPriceInput(ex.budget === 0 ? '' : String(ex.budget));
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
