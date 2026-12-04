import React, { useEffect, useState } from 'react';
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import {
  Check,
  ChevronDown,
  ChevronRight,
  DollarSign,
  Globe,
  LockOpen,
  RotateCcw,
  SquareTerminal,
  X,
} from 'lucide-react';
import { apiFetch, ApiError } from '../api/client';
import { AgentPipeline } from '../components/AgentPipeline';
import { ClaudeMark } from '../components/ClaudeSidebar';
import { RecommendationCard } from '../components/RecommendationCard';
import { stripTool, parseTool, ToolComposer } from '../components/ToolComposer';
import { generateImageWithPuter } from '../utils/puter';
import type { ToolDef } from '../components/ToolComposer';
import type {
  DigitalProduct,
  ProductSuggestion,
  RecommendationResponse,
  SuggestionResponse,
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

interface DraftImageResult {
  name: string;
  tagline: string;
  description: string;
  features: string[];
  image_prompt: string;
  image_url: string | null;
  source?: string;
}

interface PendingPlan {
  tool: ToolDef;
  prompt: string;
}

interface GeneratedImage {
  url: string;
  prompt: string;
  name: string;
  tagline: string;
}

export const RecommenderPage: React.FC = () => {
  const [searchParams] = useSearchParams();
  const location = useLocation();
  const navigate = useNavigate();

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
  const [suggestions, setSuggestions] = useState<ProductSuggestion[]>([]);
  const [suggestionNote, setSuggestionNote] = useState<string | null>(null);
  const [suggestionsLoading, setSuggestionsLoading] = useState(false);

  // Human-in-the-loop approval + @generate output
  const [pendingPlan, setPendingPlan] = useState<PendingPlan | null>(null);
  const [declinedNotice, setDeclinedNotice] = useState<string | null>(null);
  const [generating, setGenerating] = useState(false);
  const [generatedImage, setGeneratedImage] = useState<GeneratedImage | null>(null);
  const [imageError, setImageError] = useState(false);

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
      setShowTrace(false);
      setPendingPlan(null);
      setGeneratedImage(null);
      setDeclinedNotice(null);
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

  const loadSuggestions = async (query: string) => {
    setSuggestionsLoading(true);
    setSuggestionNote(null);
    try {
      const data = await apiFetch<SuggestionResponse>(
        `/api/discover/suggestions?q=${encodeURIComponent(query)}&limit=4`,
      );
      setSuggestions(data.items || []);
      setSuggestionNote(data.note);
    } catch {
      setSuggestions([]);
    } finally {
      setSuggestionsLoading(false);
    }
  };

  const widenSearch = () => {
    setCategory('');
    setBudget(0);
    setMustOss(false);
    void runSearch({
      prompt: submittedQuery || prompt,
      category: '',
      budget: 0,
      oss: false,
    });
  };

  const runSearch = async (override?: { prompt: string; category: string; budget: number; oss: boolean }) => {
    const activePrompt = (override?.prompt ?? prompt).trim();
    if (!activePrompt) return;

    setSuggestions([]);
    setSuggestionNote(null);
    setSuggestionsLoading(false);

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
    setGeneratedImage(null);
    setErrorMsg(null);
    setDeclinedNotice(null);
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
      if (data.items.length === 0) {
        void loadSuggestions(activePrompt);
      }
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? `${err.message}` : 'Search failed — check the server.');
      setPipelineStatus('error');
    }
  };

  const runGenerate = async (rawPrompt: string) => {
    const brief = rawPrompt.trim() || 'a polished product concept illustration, soft studio lighting';
    setSubmittedQuery(rawPrompt.trim() || brief);
    setGenerating(true);
    setPipelineStatus('running');
    setResult(null);
    setGeneratedImage(null);
    setImageError(false);
    setErrorMsg(null);

    try {
      // Puter.js first: keyless, in-browser, and only when the visitor signed in.
      const puterImage = await generateImageWithPuter(brief);
      if (puterImage) {
        setGeneratedImage({
          url: puterImage,
          prompt: brief,
          name: 'Puter.js',
          tagline: 'Generated in your browser',
        });
        setPipelineStatus('idle');
        return;
      }

      const data = await apiFetch<DraftImageResult>('/api/draft/generate', {
        method: 'POST',
        body: JSON.stringify({ brief }),
      });
      if (!data.image_url) {
        throw new Error('The generator returned no image.');
      }
      setGeneratedImage({
        url: data.image_url,
        prompt: data.image_prompt || brief,
        name: data.name,
        tagline: data.tagline,
      });
      setPipelineStatus('idle');
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : 'Image generation failed — check the server.');
      setPipelineStatus('error');
    } finally {
      setGenerating(false);
    }
  };

  const executePlan = (plan: PendingPlan) => {
    const cleanPrompt = stripTool(plan.prompt, plan.tool);
    switch (plan.tool.id) {
      case 'vault':
        navigate('/vault');
        return;
      case 'radar':
        navigate('/radar');
        return;
      case 'draft':
        navigate(`/create?brief=${encodeURIComponent(cleanPrompt)}`);
        return;
      case 'generate':
        void runGenerate(cleanPrompt);
        return;
      default:
        void runSearch({ prompt: cleanPrompt || plan.prompt, category, budget, oss: mustOss });
    }
  };

  const handleSubmit = () => {
    const tool = parseTool(prompt);
    if (tool) {
      setDeclinedNotice(null);
      setPendingPlan({ tool, prompt: prompt.trim() });
      return;
    }
    void runSearch();
  };

  const approvePlan = () => {
    const plan = pendingPlan;
    if (!plan) return;
    setPendingPlan(null);
    executePlan(plan);
  };

  const declinePlan = () => {
    const tool = pendingPlan?.tool;
    setPendingPlan(null);
    setDeclinedNotice(
      tool ? `${tool.command} was declined — nothing was sent. Your prompt is still here.` : 'Declined.',
    );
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

  const isRunning = pipelineStatus === 'running';
  const showHero = pipelineStatus === 'idle' && !result && !generatedImage && !pendingPlan && !declinedNotice;

  const composerBox = (
    <ToolComposer
      value={prompt}
      onChange={setPrompt}
      onSubmit={handleSubmit}
      busy={isRunning}
      hero={showHero}
      controls={
        <>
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
        </>
      }
    />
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
            {' '}Type <span className="mono">@</span> for the tool list.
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
                setPendingPlan(null);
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

      {declinedNotice && (
        <div className="status-callout info small row-between" role="status">
          <span>{declinedNotice}</span>
          <button
            type="button"
            className="claude-icon-btn"
            onClick={() => setDeclinedNotice(null)}
            aria-label="Dismiss notice"
          >
            <X size={14} />
          </button>
        </div>
      )}

      {errorMsg && <div className="status-callout error">{errorMsg}</div>}

      {/* Human-in-the-loop approval before a tool runs */}
      {pendingPlan && (
        <div className="claude-assistant-row">
          <span className="claude-mark" style={{ marginTop: 2 }}>
            <ClaudeMark size={16} />
          </span>
          <div className="tool-panel tool-permission">
            <div className="tool-permission-head">
              <SquareTerminal size={15} />
              <span>tool permission required</span>
              <span className="tag tag-gold">{pendingPlan.tool.command}</span>
            </div>
            <p className="small" style={{ margin: 0 }}>
              {pendingPlan.tool.description}
            </p>
            <pre className="tool-permission-input">
              {stripTool(pendingPlan.prompt, pendingPlan.tool) || '(no extra input)'}
            </pre>
            <div className="row-wrap" style={{ gap: 8 }}>
              <button type="button" className="btn-primary btn-sm" onClick={approvePlan}>
                <Check size={13} /> Approve
              </button>
              <button type="button" className="btn-sm" onClick={declinePlan}>
                <X size={13} /> Decline
              </button>
            </div>
            <p className="tool-permission-note">Nothing runs until you approve. You stay in the loop.</p>
          </div>
        </div>
      )}

      {isRunning && (
        <div className="claude-assistant-row">
          <span className="claude-mark" style={{ marginTop: 2 }}>
            <ClaudeMark size={16} />
          </span>
          <div className="tool-panel row-wrap" style={{ flex: 1, gap: 12 }}>
            <span className="spinner" aria-hidden="true" />
            <span className="small">
              {generating
                ? 'Generating your image with @generate…'
                : 'Running multi-agent retrieval, web verification, and LoRA ranking…'}
            </span>
          </div>
        </div>
      )}

      {/* @generate output */}
      {generatedImage && !isRunning && (
        <div className="claude-assistant-row">
          <span className="claude-mark" style={{ marginTop: 2 }}>
            <ClaudeMark size={16} />
          </span>
          <figure className="tool-panel stack-sm gen-card" style={{ flex: 1, minWidth: 0, margin: 0 }}>
            <figcaption className="row-between">
              <span className="mono small gen-card-label">⏺ @generate</span>
              <a className="small" href={generatedImage.url} target="_blank" rel="noreferrer">
                Open full size
              </a>
            </figcaption>
            {imageError ? (
              <div className="tool-panel-alt small" style={{ textAlign: 'center' }}>
                The image could not be loaded. Try generating again.
              </div>
            ) : (
              <img
                className="gen-card-image"
                src={generatedImage.url}
                alt={generatedImage.prompt}
                onError={() => setImageError(true)}
              />
            )}
            <div className="small">
              <strong>{generatedImage.name}</strong>
              {generatedImage.tagline ? ` · ${generatedImage.tagline}` : ''}
            </div>
            <div className="mono gen-card-prompt">prompt: {generatedImage.prompt}</div>
          </figure>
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

              <button
                type="button"
                className="btn-sm"
                onClick={() => {
                  setPipelineStatus('idle');
                  setResult(null);
                  setPrompt('');
                  setGeneratedImage(null);
                }}
              >
                <RotateCcw size={13} /> New
              </button>
            </div>

            {showTrace && (
              <AgentPipeline
                status={pipelineStatus}
                executionTimeMs={result.execution_time_ms}
                traceId={result.audit_trace_id}
              />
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
              <div className="tool-panel stack-sm discovery-empty">
                <p className="small" style={{ margin: 0 }}>
                  No verified products matched “{submittedQuery}”. The relevance gate rejected every
                  candidate, so nothing is being passed off as a match.
                </p>
                <div className="row-wrap" style={{ gap: 8 }}>
                  <button type="button" className="btn-primary btn-sm" onClick={widenSearch}>
                    Widen search · clear filters &amp; retry
                  </button>
                </div>

                {suggestionsLoading && (
                  <span className="row-wrap small" style={{ gap: 8 }}>
                    <span className="spinner" aria-hidden="true" /> Finding the nearest products…
                  </span>
                )}

                {suggestions.length > 0 && (
                  <>
                    <span className="italic-label">
                      Nearest products · suggestions, not verified matches
                    </span>
                    <div className="suggestions-list">
                      {suggestions.map(({ product, similarity }) => (
                        <div key={product.id} className="suggestion-row">
                          <div className="suggestion-copy">
                            <strong>{product.name}</strong>
                            <span className="small">
                              {' '}
                              · {product.category} ·{' '}
                              {product.pricing.starting_price_usd_monthly
                                ? `$${product.pricing.starting_price_usd_monthly}/mo`
                                : product.pricing.free_tier_available
                                  ? 'Free tier'
                                  : 'Contact sales'}
                            </span>
                            <div className="small">{product.tagline}</div>
                          </div>
                          <div className="row-wrap" style={{ gap: 8 }}>
                            <button
                              type="button"
                              className="btn-sm"
                              onClick={() => {
                                setPrompt(product.name);
                                void runSearch({
                                  prompt: product.name,
                                  category: '',
                                  budget: 0,
                                  oss: false,
                                });
                              }}
                            >
                              Search this
                            </button>
                            <a
                              className="btn-sm"
                              href={product.source_url}
                              target="_blank"
                              rel="noreferrer"
                            >
                              Open
                            </a>
                          </div>
                          <span className="small mono suggestion-score">
                            similarity {Math.round(similarity * 100)}%
                          </span>
                        </div>
                      ))}
                    </div>
                    {suggestionNote && <span className="small">{suggestionNote}</span>}
                  </>
                )}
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
