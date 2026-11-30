import React, { useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { DollarSign, MessageCircle, Search, Sparkles } from 'lucide-react';
import { apiFetch, ApiError } from '../api/client';
import { AgentPipeline } from '../components/AgentPipeline';
import { DiamondRule } from '../components/DiamondRule';
import { RecommendationCard } from '../components/RecommendationCard';
import type { DigitalProduct, RecommendationResponse, VaultItemRecord } from '../types/api';

// ── Quick prompt chips ────────────────────────────────────────────────────────
const PROMPT_CHIPS = [
  { label: '💸 Best possible price', prompt: 'best possible price digital tool', budget: 0, oss: false },
  { label: '🆓 Cheapest free tier',  prompt: 'best tool with a free tier forever', budget: 0, oss: false },
  { label: '🪙 Under $20/mo',        prompt: 'affordable developer tool under $20', budget: 20, oss: false },
  { label: '📦 Open-source & free',  prompt: 'open-source free alternative', budget: 0, oss: true },
  { label: '🎯 Lowest paid plan',    prompt: 'cheapest paid plan professional SaaS', budget: 50, oss: false },
];

// ── Example searches ──────────────────────────────────────────────────────────
const EXAMPLES = [
  { label: 'Open-source Vector DB', prompt: 'open-source vector database for Python', category: 'Vector Databases', budget: 0, oss: true },
  { label: 'AI Coding Assistant',   prompt: 'best AI coding assistant IDE',           category: 'AI Tools',         budget: 25, oss: false },
  { label: 'Web Scraping Tool',     prompt: 'web scraping API for dynamic JavaScript websites', category: 'Developer Tools', budget: 30, oss: false },
];

const CATEGORIES = ['', 'Vector Databases', 'AI Tools', 'Developer Tools', 'SaaS Platforms', 'APIs', 'Online Courses'];

export const RecommenderPage: React.FC = () => {
  const [searchParams] = useSearchParams();
  const promptRef = useRef<HTMLInputElement>(null);

  const [prompt, setPrompt]           = useState(searchParams.get('q') || '');
  const [category, setCategory]       = useState<string>('');
  const [budget, setBudget]           = useState<number>(0);
  const [priceInput, setPriceInput]   = useState<string>('');
  const [mustOss, setMustOss]         = useState<boolean>(false);
  const [includeWeb, setIncludeWeb]   = useState<boolean>(true);
  const [showTrace, setShowTrace]     = useState<boolean>(false);

  const [pipelineStatus, setPipelineStatus] = useState<'idle' | 'running' | 'completed' | 'error'>('idle');
  const [result, setResult]           = useState<RecommendationResponse | null>(null);
  const [errorMsg, setErrorMsg]       = useState<string | null>(null);
  const [savedIds, setSavedIds]       = useState<Set<string>>(new Set());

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

  // load vault saved-ids on mount
  useEffect(() => {
    apiFetch<{ items: VaultItemRecord[] }>('/api/vault')
      .then((res) => setSavedIds(new Set(res.items.map((e) => e.product_id))))
      .catch(() => {});
  }, []);

  // auto-run when ?q= is set in URL
  useEffect(() => {
    const q = searchParams.get('q');
    if (q) {
      setPrompt(q);
      void runSearch({ prompt: q, category: '', budget: 0, oss: false });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams]);

  const runSearch = async (override?: { prompt: string; category: string; budget: number; oss: boolean }) => {
    const activePrompt = (override?.prompt ?? prompt).trim();
    if (!activePrompt) return;

    const activeCategory  = override?.category ?? category;
    const activeBudgetVal = override?.budget   ?? budget;
    const activeOss       = override?.oss      ?? mustOss;
    const maxBudget       = activeBudgetVal > 0 ? activeBudgetVal : activeOss ? 0.0 : null;

    // Auto-inject price intent for budget hunts
    const pricedPrompt =
      maxBudget !== null && maxBudget === 0 && !activeOss
        ? `${activePrompt} free or cheapest`
        : maxBudget !== null && maxBudget > 0 && maxBudget < 30
          ? `${activePrompt} affordable under $${maxBudget}`
          : activePrompt;

    setPipelineStatus('running');
    setResult(null);
    setErrorMsg(null);

    try {
      const data = await apiFetch<RecommendationResponse>('/api/recommend', {
        method: 'POST',
        body: JSON.stringify({
          prompt: pricedPrompt,
          category: activeCategory || null,
          max_monthly_budget: maxBudget,
          open_source_only: activeOss,
          include_web_search: includeWeb,
          top_k: 5,
        }),
      });

      // Record history
      void apiFetch('/api/history', {
        method: 'POST',
        body: JSON.stringify({
          query: activePrompt,
          result_count: data.items.length,
          top_items: data.items.slice(0, 3).map((it) => ({
            id: it.product.id,
            name: it.product.name,
            url: it.product.source_url,
            source: it.product.provenance_source,
          })),
        }),
      }).catch(() => {});

      setResult(data);
      setPipelineStatus('completed');
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? `${err.message}` : 'Search failed — check the server.');
      setPipelineStatus('error');
    }
  };

  const toggleSave = async (prod: DigitalProduct) => {
    const isSaved = savedIds.has(prod.id);
    try {
      if (isSaved) {
        await apiFetch(`/api/vault/${encodeURIComponent(prod.id)}`, { method: 'DELETE' });
        setSavedIds((prev) => { const s = new Set(prev); s.delete(prod.id); return s; });
      } else {
        await apiFetch('/api/vault', {
          method: 'POST',
          body: JSON.stringify({ product_id: prod.id, product: prod }),
        });
        setSavedIds((prev) => new Set(prev).add(prod.id));
      }
    } catch { /* silent — user sees nothing */ }
  };

  const handleSubmit = (e: React.FormEvent) => { e.preventDefault(); void runSearch(); };

  const isRunning = pipelineStatus === 'running';

  return (
    <div className="stack-lg">
      <header>
        <h1>Agentic Product Discovery</h1>
        <DiamondRule />
        <p className="intro">
          Describe what you need in plain language. The multi-agent pipeline searches the live web,
          ranks results with Hybrid RAG and a LoRA adapter, and returns verified digital products.
        </p>
      </header>

      {/* ── Prompt chips ──────────────────────────────────────────────── */}
      <div className="row-wrap" style={{ gap: 8 }}>
        <MessageCircle size={15} color="var(--ink-soft)" />
        {PROMPT_CHIPS.map((chip) => (
          <button
            key={chip.label}
            type="button"
            className="btn-sm"
            style={{ gap: 5 }}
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

      {/* ── Search form ───────────────────────────────────────────────── */}
      {!isRunning && (
        <section className="tool-panel stack-md">
          <form onSubmit={handleSubmit} className="stack-sm">
            <label className="field-label" htmlFor="studioPrompt">
              <Sparkles size={14} color="var(--gold)" style={{ marginRight: 5 }} />
              What digital product are you looking for?
            </label>
            <div className="row-wrap" style={{ gap: 8 }}>
              <input
                ref={promptRef}
                id="studioPrompt"
                className="input"
                style={{ flex: 1, minWidth: 260 }}
                placeholder="e.g. open-source vector database for Python"
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                autoFocus
              />
              <button
                type="submit"
                className="btn-primary"
                disabled={!prompt.trim() || isRunning}
              >
                <Search size={15} />
                {isRunning ? 'Searching…' : 'Search'}
              </button>
            </div>
          </form>

          {/* ── Filters ──────────────────────────────────────────────── */}
          <div className="grid-3">
            <div>
              <label className="field-label" htmlFor="studioCategory">Category</label>
              <select
                id="studioCategory"
                className="select"
                value={category}
                onChange={(e) => setCategory(e.target.value)}
              >
                {CATEGORIES.map((c) => (
                  <option key={c} value={c}>{c || 'Any Category'}</option>
                ))}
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
                    min={0} max={500} step={5}
                    placeholder="e.g. 20"
                    value={priceInput}
                    onChange={(e) => handlePriceInput(e.target.value)}
                  />
                </div>
                <input
                  type="range"
                  min={0} max={200} step={5}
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
                  checked={includeWeb}
                  onChange={(e) => setIncludeWeb(e.target.checked)}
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

      {isRunning && (
        <div className="loading-panel">
          <span className="spinner" aria-hidden="true" />
          <span className="small">Searching the live web and ranking digital products…</span>
        </div>
      )}

      {result && !isRunning && (
        <section className="stack-md">
          <div className="row-between">
            <div className="stats-strip">
              <div className="stat-chip">
                <span className="stat-value tabular">{result.items.length}</span>
                <span className="stat-label">Matches</span>
              </div>
              <div className="stat-chip">
                <span className="stat-value tabular">
                  {result.execution_time_ms}<small> ms</small>
                </span>
                <span className="stat-label">Latency</span>
              </div>
              <div className="stat-chip">
                <span className="stat-value stat-value-sm">{result.model_adapter_used}</span>
                <span className="stat-label">Ranker</span>
              </div>
            </div>
            <div className="row-wrap" style={{ gap: 8 }}>
              <button
                type="button"
                className="btn-sm"
                onClick={() => { setPipelineStatus('idle'); setResult(null); setPrompt(''); }}
              >
                New Search
              </button>
              <button
                type="button"
                className="btn-sm"
                onClick={() => setShowTrace((prev) => !prev)}
              >
                {showTrace ? 'Hide Trace' : 'Show Agent Trace'}
              </button>
            </div>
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
                  canSave={true}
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
