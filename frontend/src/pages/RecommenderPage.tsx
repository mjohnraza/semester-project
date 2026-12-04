import React, { useEffect, useRef, useState } from 'react';
import { useLocation, useSearchParams } from 'react-router-dom';
import {
  ArrowUp,
  ChevronDown,
  ChevronRight,
  DollarSign,
  FlaskConical,
  Globe,
  LockOpen,
  RotateCcw,
} from 'lucide-react';
import { apiFetch, ApiError } from '../api/client';
import { AgentPipeline } from '../components/AgentPipeline';
import { ClaudeMark } from '../components/ClaudeSidebar';
import { RecommendationCard } from '../components/RecommendationCard';
import type {
  DeepEvalReport,
  DigitalProduct,
  RecommendationResponse,
  VaultItemRecord,
} from '../types/api';

const PROMPT_CHIPS = [
  { label: 'Best free-forever tools', prompt: 'best tool with a free tier forever', budget: 0, oss: false },
  { label: 'Open-source vector DB', prompt: 'open-source vector database for Python', budget: 0, oss: true },
  { label: 'Developer tool under $20', prompt: 'affordable developer tool under $20', budget: 20, oss: false },
  { label: 'AI coding assistant', prompt: 'best AI coding assistant IDE', budget: 25, oss: false },
  { label: 'JS web scraper API', prompt: 'web scraping API for dynamic JavaScript websites', budget: 30, oss: false },
];

const CATEGORIES = [
  '',
  'Vector Databases',
  'AI Tools',
  'Developer Tools',
  'SaaS Platforms',
  'APIs',
  'Online Courses',
];

export const RecommenderPage: React.FC = () => {
  const [searchParams] = useSearchParams();
  const location = useLocation();
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const [prompt, setPrompt] = useState(searchParams.get('q') || '');
  const [submittedQuery, setSubmittedQuery] = useState('');
  const [category, setCategory] = useState<string>('');
  const [budget, setBudget] = useState<number>(0);
  const [mustOss, setMustOss] = useState<boolean>(false);
  const [includeWeb, setIncludeWeb] = useState<boolean>(true);
  const [showTrace, setShowTrace] = useState<boolean>(false);

  const [pipelineStatus, setPipelineStatus] = useState<'idle' | 'running' | 'completed' | 'error'>('idle');
  const [result, setResult] = useState<RecommendationResponse | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [savedIds, setSavedIds] = useState<Set<string>>(new Set());

  const [deepEvalLoading, setDeepEvalLoading] = useState(false);
  const [deepEvalResult, setDeepEvalResult] = useState<DeepEvalReport | null>(null);

  useEffect(() => {
    apiFetch<{ items: VaultItemRecord[] }>('/api/vault')
      .then((res) => setSavedIds(new Set(res.items.map((e) => e.product_id))))
      .catch(() => {});
  }, []);

  useEffect(() => {
    const state = location.state as { reset?: number } | null;
    if (state?.reset) {
      setPipelineStatus('idle');
      setResult(null);
      setSubmittedQuery('');
      setPrompt('');
      setErrorMsg(null);
      setDeepEvalResult(null);
      setShowTrace(false);
    }
  }, [location.state]);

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

    const activeCategory = override?.category ?? category;
    const activeBudgetVal = override?.budget ?? budget;
    const activeOss = override?.oss ?? mustOss;
    const maxBudget = activeBudgetVal > 0 ? activeBudgetVal : activeOss ? 0.0 : null;

    const pricedPrompt =
      maxBudget !== null && maxBudget === 0 && !activeOss
        ? `${activePrompt} free or cheapest`
        : maxBudget !== null && maxBudget > 0 && maxBudget < 30
          ? `${activePrompt} affordable under $${maxBudget}`
          : activePrompt;

    setSubmittedQuery(activePrompt);
    setPipelineStatus('running');
    setResult(null);
    setErrorMsg(null);
    setDeepEvalResult(null);
    setShowTrace(false);

    try {
      const data = await apiFetch<RecommendationResponse>('/api/recommend', {
        method: 'POST',
        body: JSON.stringify({
          raw_query: pricedPrompt,
          category: activeCategory || null,
          max_monthly_budget: maxBudget,
          open_source_only: activeOss,
          must_have_open_source: activeOss,
          include_web_search: includeWeb,
          top_k: 5,
        }),
      });
      setResult(data);
      setPipelineStatus('completed');
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? `${err.message}` : 'Search failed — check the server.');
      setPipelineStatus('error');
    }
  };

  const runLiveDeepEval = async () => {
    if (!result || result.items.length === 0) return;
    setDeepEvalLoading(true);
    try {
      const actualOutput = result.items
        .map((it, idx) => {
          const price = it.product.pricing.starting_price_usd_monthly
            ? `$${it.product.pricing.starting_price_usd_monthly}/mo`
            : 'Free / Open';
          return `${idx + 1}. ${it.product.name} (${it.product.id}) — ${it.product.category}, ${it.product.pricing.model} (${price}). ${it.product.tagline}. Features: ${it.product.features.slice(0, 4).join(', ')}.`;
        })
        .join('\n');

      const retrievalContext = result.items.map((it) => {
        const p = it.product;
        const price = p.pricing.starting_price_usd_monthly != null
          ? `$${p.pricing.starting_price_usd_monthly}/mo`
          : 'free/open';
        return (
          `ID: ${p.id} | Name: ${p.name} | Category: ${p.category} | ` +
          `Pricing: ${p.pricing.model} (${price}, free_tier=${p.pricing.free_tier_available}) | ` +
          `License: ${p.license || 'Proprietary'} | Tagline: ${p.tagline} | ` +
          `Features: ${p.features.slice(0, 6).join(', ')} | Description: ${p.description}`
        );
      });

      const report = await apiFetch<DeepEvalReport>('/api/evaluate/deepeval/case', {
        method: 'POST',
        body: JSON.stringify({
          input: result.original_query,
          actual_output: actualOutput,
          retrieval_context: retrievalContext,
          constraints: {
            ...(category ? { category } : {}),
            ...(mustOss ? { must_open_source: true } : {}),
            ...(budget > 0 ? { max_budget: budget } : {}),
          },
          judge_mode: 'deterministic',
          threshold: 0.7,
        }),
      });
      setDeepEvalResult(report);
    } catch {
      // silent UI badge fallback
    } finally {
      setDeepEvalLoading(false);
    }
  };

  const toggleSave = async (prod: DigitalProduct) => {
    const isSaved = savedIds.has(prod.id);
    try {
      if (isSaved) {
        await apiFetch(`/api/vault/${encodeURIComponent(prod.id)}`, { method: 'DELETE' });
        setSavedIds((prev) => {
          const s = new Set(prev);
          s.delete(prod.id);
          return s;
        });
      } else {
        await apiFetch('/api/vault', {
          method: 'POST',
          body: JSON.stringify({ product: prod, note: null }),
        });
        setSavedIds((prev) => new Set(prev).add(prod.id));
      }
    } catch {
      /* silent */
    }
  };

  const handleSubmit = (e?: React.FormEvent) => {
    e?.preventDefault();
    void runSearch();
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      void runSearch();
    }
  };

  const isRunning = pipelineStatus === 'running';
  const showHero = pipelineStatus === 'idle' && !result;

  const composerBox = (
    <form onSubmit={handleSubmit} className="claude-composer">
      <textarea
        ref={textareaRef}
        id="studioPrompt"
        className="claude-composer-input"
        rows={showHero ? 3 : 2}
        placeholder="Describe the tool, SDK, SaaS platform, or database you need…"
        value={prompt}
        onChange={(e) => setPrompt(e.target.value)}
        onKeyDown={handleKeyDown}
        autoFocus={showHero}
      />

      <div className="claude-composer-bar">
        <div className="row-wrap" style={{ gap: 6 }}>
          <select
            aria-label="Category"
            className="claude-pill-control"
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            style={{ fontFamily: 'var(--font-sans)' }}
          >
            {CATEGORIES.map((c) => (
              <option key={c} value={c}>
                {c || 'Any Category'}
              </option>
            ))}
          </select>

          <button
            type="button"
            className={`claude-pill-control ${budget > 0 ? 'active' : ''}`}
            onClick={() => setBudget((b) => (b === 0 ? 20 : b === 20 ? 50 : 0))}
            title="Cycle max monthly budget"
          >
            <DollarSign size={13} />
            {budget === 0 ? 'Any budget' : `≤ $${budget}/mo`}
          </button>

          <button
            type="button"
            className={`claude-pill-control ${mustOss ? 'active' : ''}`}
            onClick={() => setMustOss((v) => !v)}
          >
            <LockOpen size={13} />
            Open source
          </button>

          <button
            type="button"
            className={`claude-pill-control ${includeWeb ? 'active' : ''}`}
            onClick={() => setIncludeWeb((v) => !v)}
          >
            <Globe size={13} />
            Live web
          </button>
        </div>

        <button
          type="submit"
          className="claude-send-btn"
          disabled={!prompt.trim() || isRunning}
          aria-label="Send discovery prompt"
          title="Discover products (Enter)"
        >
          <ArrowUp size={17} />
        </button>
      </div>
    </form>
  );

  if (showHero) {
    return (
      <div className="claude-hero container-narrow">
        <div className="claude-hero-greeting">
          <span className="claude-mark" style={{ width: 42, height: 42, borderRadius: 12 }}>
            <ClaudeMark size={24} />
          </span>
          <h1>What are we discovering today?</h1>
          <p className="intro" style={{ margin: 0, maxWidth: '54ch', fontSize: '0.95rem' }}>
            Describe your requirements in plain language. Hybrid RAG, live web discovery,
            and LoRA reranking find and verify the best-fit digital products.
          </p>
        </div>

        {composerBox}

        <div className="row-wrap" style={{ justifyContent: 'center', gap: 8 }}>
          {PROMPT_CHIPS.map((chip) => (
            <button
              key={chip.label}
              type="button"
              className="btn-sm"
              onClick={() => {
                setPrompt(chip.prompt);
                setBudget(chip.budget);
                setMustOss(chip.oss);
                void runSearch({ prompt: chip.prompt, category, budget: chip.budget, oss: chip.oss });
              }}
            >
              {chip.label}
            </button>
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="stack-lg">
      {/* User Message Turn */}
      <div className="claude-user-bubble">{submittedQuery || prompt}</div>

      {errorMsg && <div className="status-callout error">{errorMsg}</div>}

      {isRunning && (
        <div className="claude-assistant-row">
          <span className="claude-mark" style={{ marginTop: 2 }}>
            <ClaudeMark size={16} />
          </span>
          <div className="tool-panel row-wrap" style={{ flex: 1, gap: 12 }}>
            <span className="spinner" aria-hidden="true" />
            <span className="small">
              Running multi-agent retrieval, web verification, and LoRA ranking…
            </span>
          </div>
        </div>
      )}

      {result && !isRunning && (
        <div className="claude-assistant-row">
          <span className="claude-mark" style={{ marginTop: 2 }}>
            <ClaudeMark size={16} />
          </span>

          <div className="stack-md" style={{ flex: 1, minWidth: 0 }}>
            {/* Claude-style Thinking / Agent Trace Accordion */}
            <div className="row-between">
              <button
                type="button"
                className="claude-thinking-btn"
                onClick={() => setShowTrace((prev) => !prev)}
              >
                {showTrace ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                <span>
                  Thought process · {result.execution_time_ms} ms · {result.model_adapter_used}
                </span>
              </button>

              <div className="row-wrap" style={{ gap: 8 }}>
                <button
                  type="button"
                  className="btn-sm"
                  disabled={deepEvalLoading || result.items.length === 0}
                  onClick={() => void runLiveDeepEval()}
                >
                  <FlaskConical size={13} />
                  {deepEvalLoading ? 'Evaluating…' : 'Verify with DeepEval'}
                </button>
                <button
                  type="button"
                  className="btn-sm"
                  onClick={() => {
                    setPipelineStatus('idle');
                    setResult(null);
                    setPrompt('');
                    setDeepEvalResult(null);
                  }}
                >
                  <RotateCcw size={13} /> New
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

            {deepEvalResult && deepEvalResult.test_cases[0] && (
              <div className="tool-panel-alt stack-sm">
                <div className="row-between">
                  <div className="row-wrap">
                    <span className="italic-label">DeepEval Live Score</span>
                    <span className={`tag ${deepEvalResult.passed_cases === 1 ? 'tag-success' : 'tag-gold'}`}>
                      {deepEvalResult.passed_cases === 1 ? 'Passed' : 'Partial'} ·{' '}
                      {Math.round(deepEvalResult.pass_rate * 100)}%
                    </span>
                  </div>
                  <span className="mono small">deepeval v{deepEvalResult.deepeval_version}</span>
                </div>
                <div className="row-wrap" style={{ gap: 10 }}>
                  {deepEvalResult.test_cases[0].metrics.map((m) => (
                    <span
                      key={m.name}
                      className={`tag ${m.passed ? 'tag-success' : 'tag-error'}`}
                      title={m.reason}
                    >
                      {m.name}: {(m.score * 100).toFixed(0)}%
                    </span>
                  ))}
                </div>
              </div>
            )}

            <div className="stats-strip">
              <div className="stat-chip">
                <span className="stat-value tabular">{result.items.length}</span>
                <span className="stat-label">Verified matches</span>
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

            {result.items.length === 0 ? (
              <div className="tool-panel small" style={{ textAlign: 'center' }}>
                No products matched your filters. Try turning off Open source or widening your query.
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
          </div>
        </div>
      )}

      {/* Docked follow-up composer */}
      <div style={{ marginTop: 12 }}>{composerBox}</div>
    </div>
  );
};
