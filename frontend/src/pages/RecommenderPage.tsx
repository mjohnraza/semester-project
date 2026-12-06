import React, { useEffect, useRef, useState } from 'react';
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
import { apiFetch, ApiError, fetchAppStoreOpportunities } from '../api/client';
import { describeScanSource } from '../utils/scanProvenance';
import { AgentChainPanel } from '../components/AgentChainPanel';
import { AgentPipeline } from '../components/AgentPipeline';
import { ChainResultArtifact } from '../components/ChainResultArtifact';
import { ClaudeMark } from '../components/ClaudeSidebar';
import { CustomerProfileArtifact } from '../components/CustomerProfileArtifact';
import { RecommendationCard } from '../components/RecommendationCard';
import {
  isCustomerIntent,
  isProductChainIntent,
  parseTool,
  parseTools,
  stripTool,
  stripTools,
  TOOLS,
  ToolComposer,
} from '../components/ToolComposer';
import type { ChainStep, ChainStepStatus } from '../components/AgentChainPanel';
import type { CustomerArtifactState } from '../components/CustomerProfileArtifact';
import type { ToolDef } from '../components/ToolComposer';
import type {
  AppStoreOpportunityScan,
  CustomerDraftResponse,
  DigitalProduct,
  OpportunityTopItem,
  ProductSuggestion,
  RecommendationResponse,
  SuggestionResponse,
  VaultItemRecord,
} from '../types/api';

const PROMPT_CHIPS: {
  label: string;
  prompt: string;
  mode: 'search' | 'chain' | 'customer';
  budget?: number;
  oss?: boolean;
}[] = [
  {
    label: 'Create a digital product',
    prompt: 'I want to create a digital product for busy freelance designers',
    mode: 'chain',
  },
  {
    label: 'Make a customer profile',
    prompt: 'Make a customer profile for freelance designers who hate invoicing',
    mode: 'customer',
  },
  { label: 'Best free-forever tools', prompt: 'best tool with a free tier forever', mode: 'search', budget: 0, oss: false },
  { label: 'Open-source vector DB', prompt: 'open-source vector database for Python', mode: 'search', budget: 0, oss: true },
  { label: 'Developer tool under $20', prompt: 'affordable developer tool under $20', mode: 'search', budget: 20, oss: false },
  { label: 'AI coding assistant', prompt: 'best AI coding assistant IDE', mode: 'search', budget: 25, oss: false },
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

const CHAIN_ORDER = ['radar', 'draft', 'vault'];

// Puter exposes hundreds of models; a native select with all of them is
// unusable. Show a short, representative set until the user asks for more.
const CURATED_MODEL_HINTS = [
  'gpt-4o',
  'gpt-5',
  'claude-sonnet',
  'claude-opus',
  'gemini-2.5-flash',
  'gemini-3',
  'deepseek',
  'qwq',
  'qwen3',
  'llama-3.3',
  'mistral-large',
];
const MAX_CURATED_MODELS = 24;
const CHAIN_TOOLS: ToolDef[] = CHAIN_ORDER.map((id) => TOOLS.find((tool) => tool.id === id)).filter(
  (tool): tool is ToolDef => Boolean(tool),
);

interface DraftResult {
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

interface ProductChainState {
  runId: string | null;
  prompt: string;
  brief: string;
  steps: ChainStep[];
  radarBrief?: string;
  draft?: DraftResult;
  savedProduct?: { id: string; name: string } | null;
}

interface CustomerArtifact {
  runId: string | null;
  state: CustomerArtifactState;
  prompt: string;
  data: CustomerDraftResponse | null;
  error: string | null;
  savedName: string | null;
}

interface AgentRunResponse {
  run: { id: string };
}

interface CustomerResponse {
  profile: { id: string; name: string };
  brief: string;
}

async function createAgentRun(payload: {
  title: string;
  prompt: string;
  kind: 'chain' | 'customer';
  steps: { id: string; tool: string; label: string; status: string }[];
}): Promise<string | null> {
  try {
    const data = await apiFetch<AgentRunResponse>('/api/agent-runs', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    return data.run.id;
  } catch {
    return null;
  }
}

async function patchRunStep(
  runId: string | null,
  stepId: string,
  status: ChainStepStatus | 'pending',
  detail?: string,
): Promise<void> {
  if (!runId) return;
  try {
    await apiFetch(`/api/agent-runs/${encodeURIComponent(runId)}/steps/${encodeURIComponent(stepId)}`, {
      method: 'PATCH',
      body: JSON.stringify({ status, detail: detail ?? null }),
    });
  } catch {
    /* the chat must not break when tracing is unavailable */
  }
}

async function patchRun(
  runId: string | null,
  status: 'running' | 'completed' | 'attention' | 'declined' | 'failed',
  detail?: string,
): Promise<void> {
  if (!runId) return;
  try {
    await apiFetch(`/api/agent-runs/${encodeURIComponent(runId)}`, {
      method: 'PATCH',
      body: JSON.stringify({ status, detail: detail ?? null }),
    });
  } catch {
    /* tracing is best-effort */
  }
}

/** Pick App Store themes from the prompt so Radar scans something relevant. */
function categoriesForPrompt(text: string): string[] {
  const lower = text.toLowerCase();
  const hints: [RegExp, string][] = [
    [/health|fitness|habit|sleep|meditat|workout|meal|calorie/, 'health'],
    [/money|financ|budget|invoice|payment|expense|accounting/, 'fintech'],
    [/learn|course|teach|study|language|education|student/, 'education'],
    [/productiv|task|project|focus|note|calendar|workflow/, 'productivity'],
    [/travel|trip|itiner|flight|hotel/, 'travel'],
    [/photo|camera|image|design|creative/, 'photography'],
    [/music|audio|podcast|sound/, 'music'],
  ];
  const matched = hints.filter(([pattern]) => pattern.test(lower)).map(([, category]) => category);
  return matched.length ? matched : ['productivity', 'education', 'health'];
}

/** Turn one radar row into the brief that seeds Draft. */
function briefFromOpportunity(item: OpportunityTopItem): string {
  const evidence = [
    `opportunity score ${item.score}`,
    `demand ${item.demand_score == null ? 'not measured' : item.demand_score}`,
    `difficulty ${item.difficulty_score == null ? 'not measured' : item.difficulty_score}`,
    `verdict "${item.verdict}"`,
  ];
  return [
    `Build an app for the App Store search phrase "${item.phrase}" in the ` +
      `${item.storefront.name} (${item.storefront.code.toUpperCase()}, ${item.storefront.language}) storefront, ` +
      `scanned under the "${item.category}" category.`,
    '',
    `Radar evidence: ${evidence.join(', ')}.`,
    item.reason ? `Why this market: ${item.reason}` : '',
    'Differentiate from the apps already ranking for this phrase instead of cloning them.',
  ]
    .filter((line) => line !== '')
    .join('\n');
}

function categoryForBrief(brief: string): string {
  const lower = brief.toLowerCase();
  if (/course|teach|learn|tutorial|curriculum|lesson/.test(lower)) return 'Online Courses';
  if (/api|endpoint|sdk|integration/.test(lower)) return 'APIs';
  if (/developer|engineer|code|ide|debug|deploy/.test(lower)) return 'Developer Tools';
  if (/vector|embedding|retrieval|rag/.test(lower)) return 'Vector Databases';
  if (/ai|agent|model|prompt|llm/.test(lower)) return 'AI Tools';
  return 'SaaS Platforms';
}

function buildVaultProduct(draft: DraftResult, brief: string): DigitalProduct {
  const slug = draft.name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-|-$/g, '')
    .slice(0, 40);
  return {
    id: `draft-${slug || 'product'}-${Date.now().toString(36)}`,
    name: draft.name,
    tagline: draft.tagline,
    category: categoryForBrief(`${brief} ${draft.name} ${draft.description}`),
    description: draft.description,
    features: draft.features,
    pricing: {
      model: 'Free',
      starting_price_usd_monthly: 0,
      free_tier_available: true,
    },
    license: 'Proprietary',
    integrations: [],
    limitations: ['Draft concept approved in chat — validate demand before building.'],
    source_url: 'https://bigideasdb.com/',
    tags: ['chat-chain', 'draft'],
    target_audience: [brief.slice(0, 160)],
    technical_stack: [],
    popularity_score: 0.5,
    verified: false,
    collected_at: new Date().toISOString(),
    provenance_source: 'chat_chain_draft',
  };
}

const errorText = (err: unknown, fallback: string): string =>
  err instanceof ApiError ? err.message : err instanceof Error ? err.message : fallback;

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
  // Which ranker the request asks for; changing it changes the server cache key,
  // so the next run is a fresh one rather than the stored response.
  const [ranker, setRanker] = useState<'auto' | 'deterministic' | 'lora'>('auto');
  const [puterModel, setPuterModel] = useState<string>('');
  const [puterModels, setPuterModels] = useState<{ id: string; name?: string }[]>([]);
  const [showAllModels, setShowAllModels] = useState(false);
  const visibleModels = React.useMemo(() => {
    if (showAllModels || puterModels.length <= 40) return puterModels;
    const preferred = puterModels.filter((m) =>
      CURATED_MODEL_HINTS.some((hint) => m.id.toLowerCase().includes(hint)),
    );
    const selected = puterModels.find((m) => m.id === puterModel);
    const list = [...preferred];
    if (selected && !list.some((m) => m.id === selected.id)) list.push(selected);
    return list.slice(0, MAX_CURATED_MODELS);
  }, [puterModels, puterModel, showAllModels]);
  const [showTrace, setShowTrace] = useState<boolean>(false);

  const [pipelineStatus, setPipelineStatus] = useState<'idle' | 'running' | 'completed' | 'error'>('idle');
  const [result, setResult] = useState<RecommendationResponse | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [savedIds, setSavedIds] = useState<Set<string>>(new Set());
  const [suggestions, setSuggestions] = useState<ProductSuggestion[]>([]);
  const [suggestionNote, setSuggestionNote] = useState<string | null>(null);
  const [suggestionsLoading, setSuggestionsLoading] = useState(false);

  // Human-in-the-loop approval for one tool.
  const [pendingPlan, setPendingPlan] = useState<PendingPlan | null>(null);
  const [declinedNotice, setDeclinedNotice] = useState<string | null>(null);

  // Chained @radar → @draft → @vault run.
  const [chain, setChain] = useState<ProductChainState | null>(null);
  const [chainError, setChainError] = useState<string | null>(null);

  // Serve Your Customers artifact, opened sideways from the chat.
  const [customer, setCustomer] = useState<CustomerArtifact | null>(null);

  // Trace lifecycle: every submitted prompt starts a new epoch. Closing a
  // chain or artifact, or sending a new prompt mid-run, ends the active run and
  // invalidates its token so a late response cannot reopen it.
  const runToken = useRef(0);
  const chainRef = useRef<ProductChainState | null>(null);
  const customerRef = useRef<CustomerArtifact | null>(null);

  useEffect(() => {
    chainRef.current = chain;
  }, [chain]);

  useEffect(() => {
    customerRef.current = customer;
  }, [customer]);

  /** Mark every unresolved chain step closed, then end the run itself. */
  const closeChainRun = async (active: ProductChainState, detail: string) => {
    const unfinished = active.steps.filter(
      (step) =>
        step.status === 'pending' ||
        step.status === 'awaiting_approval' ||
        step.status === 'running',
    );
    for (const step of unfinished) {
      await patchRunStep(active.runId, step.id, 'declined', detail);
    }
    if (unfinished.length > 0) await patchRun(active.runId, 'declined', detail);
  };

  /** Mark the unresolved customer steps closed, then end the run itself. */
  const closeCustomerRun = async (active: CustomerArtifact, detail: string) => {
    if (active.state === 'researching') {
      await patchRunStep(active.runId, 'research', 'declined', detail);
    }
    await patchRunStep(active.runId, 'review', 'declined', detail);
    await patchRunStep(active.runId, 'save', 'declined', 'Not run.');
    await patchRun(active.runId, 'declined', detail);
  };

  /** Close any in-flight trace and hand out a token for the new one. */
  const startRunEpoch = (detail = 'Superseded by a new prompt.'): number => {
    runToken.current += 1;
    const activeChain = chainRef.current;
    const activeCustomer = customerRef.current;
    const chainUnfinished = Boolean(
      activeChain?.steps.some(
        (step) =>
          step.status === 'pending' ||
          step.status === 'awaiting_approval' ||
          step.status === 'running',
      ),
    );
    if (activeChain && chainUnfinished) void closeChainRun(activeChain, detail);
    if (activeCustomer && activeCustomer.state !== 'saved' && activeCustomer.state !== 'declined') {
      void closeCustomerRun(activeCustomer, detail);
    }
    chainRef.current = null;
    customerRef.current = null;
    return runToken.current;
  };

  useEffect(() => {
    apiFetch<{ items: VaultItemRecord[] }>('/api/vault')
      .then((res) => setSavedIds(new Set(res.items.map((e) => e.product_id))))
      .catch(() => {});
  }, []);

  // Fetch available Puter.js models for the model selector.
  useEffect(() => {
    apiFetch<{ count: number; models: { id: string; name?: string }[]; default_model: string }>(
      '/api/puter/models',
    )
      .then((res) => {
        setPuterModels(res.models || []);
        if (!puterModel && res.default_model) setPuterModel(res.default_model);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    const state = location.state as { reset?: number } | null;
    if (state?.reset) {
      runToken.current += 1;
      chainRef.current = null;
      customerRef.current = null;
      setPipelineStatus('idle');
      setResult(null);
      setSubmittedQuery('');
      setPrompt('');
      setErrorMsg(null);
      setShowTrace(false);
      setPendingPlan(null);
      setDeclinedNotice(null);
      setChain(null);
      setChainError(null);
      setCustomer(null);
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

  const runSearch = async (override?: {
    prompt: string;
    category: string;
    budget: number;
    oss: boolean;
    ranker?: 'auto' | 'deterministic' | 'lora';
  }) => {
    const activePrompt = (override?.prompt ?? prompt).trim();
    if (!activePrompt) return;
    const token = startRunEpoch();

    setSuggestions([]);
    setSuggestionNote(null);
    setSuggestionsLoading(false);
    setChain(null);
    setCustomer(null);

    const activeCategory = override?.category ?? category;
    const activeBudgetVal = override?.budget ?? budget;
    const activeOss = override?.oss ?? mustOss;
    const activeRanker = override?.ranker ?? ranker;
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
          ranker: activeRanker,
          puter_model: puterModel || undefined,
          top_k: 5,
        }),
      });
      if (token !== runToken.current) return;
      setResult(data);
      setPipelineStatus('completed');
      if (data.items.length === 0) {
        void loadSuggestions(activePrompt);
      }
    } catch (err) {
      if (token !== runToken.current) return;
      setErrorMsg(err instanceof ApiError ? `${err.message}` : 'Search failed — check the server.');
      setPipelineStatus('error');
    }
  };

  const beginChain = async (rawPrompt: string, tools: ToolDef[]) => {
    const cleanPrompt = stripTools(rawPrompt) || rawPrompt;
    const steps: ChainStep[] = tools.map((tool) => ({
      id: tool.id,
      tool: tool.command,
      label: tool.label,
      description: tool.description,
      status: 'pending' as ChainStepStatus,
    }));
    if (steps.length === 0) return;
    const token = startRunEpoch();
    steps[0].status = 'awaiting_approval';

    setPendingPlan(null);
    setResult(null);
    setCustomer(null);
    setPipelineStatus('idle');
    setShowTrace(false);
    setDeclinedNotice(null);
    setChainError(null);
    setSubmittedQuery(cleanPrompt);
    setChain({ runId: null, prompt: cleanPrompt, brief: cleanPrompt, steps });

    const runId = await createAgentRun({
      title: `Product chain · ${cleanPrompt.slice(0, 70)}`,
      prompt: cleanPrompt,
      kind: 'chain',
      steps: steps.map((step) => ({
        id: step.id,
        tool: step.tool,
        label: step.label,
        status: step.status,
      })),
    });
    if (token !== runToken.current) {
      void patchRun(runId, 'declined', 'Superseded by a new prompt before the chain started.');
      return;
    }
    setChain((prev) => (prev ? { ...prev, runId } : prev));
  };

  const startCustomerArtifact = async (rawPrompt: string) => {
    const cleanPrompt = stripTools(rawPrompt) || rawPrompt;
    const token = startRunEpoch();
    setPrompt(rawPrompt);
    setPendingPlan(null);
    setResult(null);
    setChain(null);
    setChainError(null);
    setPipelineStatus('idle');
    setShowTrace(false);
    setDeclinedNotice(null);
    setSubmittedQuery(cleanPrompt);
    setIncludeWeb(true); // "make a customer profile" always researches the web
    setCustomer({
      runId: null,
      state: 'researching',
      prompt: cleanPrompt,
      data: null,
      error: null,
      savedName: null,
    });

    const runId = await createAgentRun({
      title: `Customer profile · ${cleanPrompt.slice(0, 70)}`,
      prompt: cleanPrompt,
      kind: 'customer',
      steps: [
        { id: 'research', tool: '@customer', label: 'Web research', status: 'running' },
        { id: 'review', tool: '@customer', label: 'Human review', status: 'awaiting_approval' },
        { id: 'save', tool: '@customer', label: 'Save profile', status: 'pending' },
      ],
    });
    if (token !== runToken.current) {
      void patchRun(runId, 'declined', 'Superseded before the research started.');
      return;
    }
    setCustomer((prev) => (prev ? { ...prev, runId } : prev));
    void patchRunStep(runId, 'research', 'running');

    try {
      const data = await apiFetch<CustomerDraftResponse>('/api/customers/draft', {
        method: 'POST',
        body: JSON.stringify({ brief: cleanPrompt, use_web_search: true }),
      });
      if (token !== runToken.current) return;
      setCustomer((prev) => (prev ? { ...prev, state: 'ready', data } : prev));
      void patchRunStep(
        runId,
        'research',
        'completed',
        data.retrieval?.quotes
          ? `Read ${data.retrieval.pages_crawled} page${data.retrieval.pages_crawled === 1 ? '' : 's'} and ${data.retrieval.complaints_read ?? 0} first-person post${(data.retrieval.complaints_read ?? 0) === 1 ? '' : 's'} over ${data.retrieval.rounds?.length ?? 1} round${(data.retrieval.rounds?.length ?? 1) === 1 ? '' : 's'}, quoting ${data.retrieval.quotes} friction sentence${data.retrieval.quotes === 1 ? '' : 's'}${data.retrieval.first_person_quotes ? ` (${data.retrieval.first_person_quotes} in their words)` : ''} — ${data.retrieval.vector_store === 'qdrant' ? `qdrant · ${data.retrieval.embedder ?? 'dense'}` : 'lexical rank'}.`
          : data.web_search_used
            ? `Read ${data.retrieval?.pages_crawled ?? 0} crawled page${(data.retrieval?.pages_crawled ?? 0) === 1 ? '' : 's'} from ${data.evidence.length} results; no friction quotes found.`
            : 'No usable live results; draft inferred from the prompt.',
      );
    } catch (err) {
      if (token !== runToken.current) return;
      const message = errorText(err, 'The customer research failed.');
      setCustomer((prev) => (prev ? { ...prev, state: 'error', error: message } : prev));
      void patchRunStep(runId, 'research', 'failed', message);
      void patchRun(runId, 'attention', message);
    }
  };

  const approveCustomer = async () => {
    const active = customer;
    if (!active?.data) return;
    const token = runToken.current;
    setCustomer((prev) => (prev ? { ...prev, state: 'saving' } : prev));
    void patchRunStep(active.runId, 'review', 'completed', 'Approved by the user.');
    try {
      const res = await apiFetch<CustomerResponse>('/api/customers', {
        method: 'POST',
        body: JSON.stringify({ ...active.data.draft, evidence: active.data.evidence }),
      });
      if (token !== runToken.current) return;
      setCustomer((prev) =>
        prev ? { ...prev, state: 'saved', savedName: res.profile.name } : prev,
      );
      void patchRunStep(active.runId, 'save', 'completed', `Saved profile "${res.profile.name}".`);
      void patchRun(active.runId, 'completed');
    } catch (err) {
      if (token !== runToken.current) return;
      const message = errorText(err, 'Could not save the customer profile.');
      setCustomer((prev) => (prev ? { ...prev, state: 'error', error: message } : prev));
      void patchRunStep(active.runId, 'review', 'completed', 'Approved by the user.');
      void patchRunStep(active.runId, 'save', 'failed', message);
      void patchRun(active.runId, 'attention', message);
    }
  };

  const declineCustomer = () => {
    const active = customer;
    runToken.current += 1;
    setCustomer((prev) => (prev ? { ...prev, state: 'declined' } : prev));
    if (!active) return;
    void patchRunStep(active.runId, 'review', 'declined', 'Declined by the user; nothing was saved.');
    void patchRunStep(active.runId, 'save', 'declined', 'Not run.');
    void patchRun(active.runId, 'declined');
  };

  const closeCustomer = () => {
    const active = customerRef.current;
    // Closing is the end of this run: ignore any research or save reply still
    // in flight, and record the steps nobody resolved.
    runToken.current += 1;
    if (active && active.state !== 'saved' && active.state !== 'declined') {
      void closeCustomerRun(active, 'Artifact closed before a decision was made.');
    }
    customerRef.current = null;
    setCustomer(null);
  };

  const setStepStatus = (stepId: string, status: ChainStepStatus, detail?: string) => {
    setChain((prev) =>
      prev
        ? {
            ...prev,
            steps: prev.steps.map((step) =>
              step.id === stepId ? { ...step, status, detail: detail ?? step.detail } : step,
            ),
          }
        : prev,
    );
  };

  const approveChainStep = async (stepId: string) => {
    if (!chain) return;
    const token = runToken.current;
    const index = chain.steps.findIndex((step) => step.id === stepId);
    if (index < 0 || chain.steps[index].status !== 'awaiting_approval') return;
    const step = chain.steps[index];
    const next = chain.steps.slice(index + 1).find((item) => item.status === 'pending');

    setStepStatus(stepId, 'running');
    void patchRunStep(chain.runId, stepId, 'running');
    setChainError(null);

    let detail = '';
    let ok = true;
    let radarBrief = chain.radarBrief;
    let draft = chain.draft;
    let savedProduct = chain.savedProduct ?? null;

    try {
      if (step.id === 'radar') {
        const scanStarted = performance.now();
        const scan: AppStoreOpportunityScan = await fetchAppStoreOpportunities(
          categoriesForPrompt(chain.brief),
          ['us', 'de'],
        );
        const scanMs = Math.round(performance.now() - scanStarted);
        const source = describeScanSource(scan, scanMs);
        const top = scan.top?.[0];
        if (top) {
          radarBrief = briefFromOpportunity(top);
          detail =
            `Top opportunity: “${top.phrase}” in ${top.storefront.code.toUpperCase()} ` +
            `(${top.storefront.language})\n` +
            `score ${top.score} · demand ${top.demand_score ?? 'not measured'} · ` +
            `difficulty ${top.difficulty_score ?? 'not measured'} · verdict ${top.verdict}\n` +
            `${source}\n\n` +
            `Brief handed to @draft:\n${radarBrief}`;
        } else {
          detail =
            `Radar returned no ranked opportunities (${source}). ` +
            '@draft will use your original prompt.';
        }
      } else if (step.id === 'draft') {
        const data = await apiFetch<DraftResult>('/api/draft/generate', {
          method: 'POST',
          body: JSON.stringify({ brief: radarBrief || chain.brief }),
        });
        draft = data;
        detail =
          `${data.name}\n${data.tagline}\n\n${data.description}\n\n` +
          `Features:\n${data.features.map((feature) => `· ${feature}`).join('\n')}`;
      } else if (step.id === 'vault') {
        if (!draft) {
          throw new Error('There is no approved draft to save — @draft was declined or skipped.');
        }
        const product = buildVaultProduct(draft, radarBrief || chain.brief);
        await apiFetch('/api/vault', {
          method: 'POST',
          body: JSON.stringify({ product, note: 'Approved in the chat product chain' }),
        });
        setSavedIds((prev) => new Set(prev).add(product.id));
        savedProduct = { id: product.id, name: product.name };
        detail = `Saved “${product.name}” to Saved Vault 🎁\nProduct id: ${product.id}`;
      }
    } catch (err) {
      ok = false;
      detail = errorText(err, 'This step failed. You can still decline the next step.');
      setChainError(detail);
    }

    if (token !== runToken.current) return;

    setChain((prev) =>
      prev
        ? {
            ...prev,
            radarBrief,
            draft,
            savedProduct,
            steps: prev.steps.map((item) => {
              if (item.id === stepId) {
                return { ...item, status: ok ? 'completed' : 'failed', detail };
              }
              if (next && item.id === next.id) {
                return { ...item, status: 'awaiting_approval' };
              }
              return item;
            }),
          }
        : prev,
    );

    void patchRunStep(chain.runId, stepId, ok ? 'completed' : 'failed', detail);
    if (next) {
      void patchRunStep(chain.runId, next.id, 'awaiting_approval');
    } else {
      void patchRun(chain.runId, ok ? 'completed' : 'attention');
    }
  };

  const declineChainStep = (stepId: string) => {
    if (!chain) return;
    const index = chain.steps.findIndex((step) => step.id === stepId);
    if (index < 0 || chain.steps[index].status !== 'awaiting_approval') return;
    const step = chain.steps[index];
    const remaining = chain.steps
      .slice(index + 1)
      .filter((item) => item.status === 'pending');
    // Without an approved draft there is nothing to save, so Vault is skipped
    // rather than offered and then failed.
    const skipVault = step.id === 'draft' && remaining.some((item) => item.id === 'vault');
    const next = skipVault ? undefined : remaining[0];
    const detail = 'Declined by the user — this step was skipped.';
    const skipDetail =
      'Skipped because @draft was declined; there is no approved draft to save.';

    setChain((prev) =>
      prev
        ? {
            ...prev,
            steps: prev.steps.map((item) => {
              if (item.id === stepId) return { ...item, status: 'declined', detail };
              if (skipVault && item.id === 'vault') {
                return { ...item, status: 'declined', detail: skipDetail };
              }
              if (next && item.id === next.id) return { ...item, status: 'awaiting_approval' };
              return item;
            }),
          }
        : prev,
    );

    void patchRunStep(chain.runId, stepId, 'declined', detail);
    if (skipVault) {
      void patchRunStep(chain.runId, 'vault', 'declined', skipDetail);
      void patchRun(chain.runId, 'completed', 'Chain finished with declined steps.');
    } else if (next) {
      void patchRunStep(chain.runId, next.id, 'awaiting_approval');
    } else {
      void patchRun(chain.runId, 'completed', 'Chain finished with declined steps.');
    }
  };

  const dismissChain = () => {
    const active = chainRef.current;
    // Closing the chain ends its run; a late radar or draft reply must not
    // redraw a panel the human already closed.
    runToken.current += 1;
    if (active) void closeChainRun(active, 'Chain closed before every step was resolved.');
    chainRef.current = null;
    setChain(null);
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
      case 'customer':
        void startCustomerArtifact(plan.prompt);
        return;
      default:
        void runSearch({ prompt: cleanPrompt || plan.prompt, category, budget, oss: mustOss });
    }
  };

  const handleSubmit = () => {
    const text = prompt.trim();
    if (!text) return;
    // A new prompt is a new run: whatever was awaiting approval ends here.
    startRunEpoch();
    const tools = parseTools(text);
    const wantsCustomer =
      tools.some((tool) => tool.id === 'customer') ||
      (tools.length === 0 && isCustomerIntent(text));

    if (wantsCustomer) {
      void startCustomerArtifact(text);
      return;
    }

    const chainTools = tools.filter((tool) => CHAIN_ORDER.includes(tool.id));
    const wantsChain =
      chainTools.length >= 2 || (tools.length === 0 && isProductChainIntent(text));

    if (wantsChain) {
      const ordered =
        chainTools.length >= 2
          ? CHAIN_TOOLS.filter((tool) => chainTools.some((picked) => picked.id === tool.id))
          : CHAIN_TOOLS;
      void beginChain(text, ordered);
      return;
    }

    const tool = parseTool(text);
    if (tool) {
      setDeclinedNotice(null);
      setPendingPlan({ tool, prompt: text });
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
  const chainRunning = Boolean(
    chain?.steps.some((step) => step.status === 'running'),
  );
  const chainFinished =
    chain !== null &&
    chain.steps.every(
      (step) =>
        step.status === 'completed' || step.status === 'declined' || step.status === 'failed',
    );
  const customerBusy = customer?.state === 'researching' || customer?.state === 'saving';
  const showHero =
    pipelineStatus === 'idle' &&
    !result &&
    !chain &&
    !customer &&
    !pendingPlan &&
    !declinedNotice;

  const composerBox = (
    <ToolComposer
      value={prompt}
      onChange={setPrompt}
      onSubmit={handleSubmit}
      busy={isRunning || chainRunning || customerBusy}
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
            title="Customer profiles always research the web"
          >
            <Globe size={13} />
            Live web
          </button>

          <select
            aria-label="Ranker"
            className={`claude-pill-control ${ranker !== 'auto' ? 'active' : ''}`}
            value={ranker}
            onChange={(e) => setRanker(e.target.value as 'auto' | 'deterministic' | 'lora')}
            title="Which ranker to run: auto routes by cost, LoRA insists on the adapter"
            style={{ fontFamily: 'var(--font-sans)' }}
          >
            <option value="auto">Ranker: auto</option>
            <option value="lora">Ranker: LoRA</option>
            <option value="deterministic">Ranker: deterministic</option>
          </select>

          {puterModels.length > 0 && (
            <select
              aria-label="Puter model"
              className={`claude-pill-control ${puterModel ? 'active' : ''}`}
              value={puterModel}
              onChange={(e) => {
                if (e.target.value === '__all__') {
                  setShowAllModels(true);
                  return;
                }
                setPuterModel(e.target.value);
              }}
              title="Select which AI model to use for reranking (via Puter.js)"
              style={{ fontFamily: 'var(--font-sans)' }}
            >
              <option value="">Model: default</option>
              {visibleModels.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name || m.id}
                </option>
              ))}
              {!showAllModels && puterModels.length > 40 && (
                <option value="__all__">Show all {puterModels.length} models…</option>
              )}
            </select>
          )}
        </>
      }
    />
  );

  const runChip = (chip: (typeof PROMPT_CHIPS)[number]) => {
    setPrompt(chip.prompt);
    setPendingPlan(null);
    if (chip.mode === 'customer') {
      void startCustomerArtifact(chip.prompt);
      return;
    }
    if (chip.mode === 'chain') {
      void beginChain(chip.prompt, CHAIN_TOOLS);
      return;
    }
    setBudget(chip.budget ?? 0);
    setMustOss(chip.oss ?? false);
    void runSearch({
      prompt: chip.prompt,
      category,
      budget: chip.budget ?? 0,
      oss: chip.oss ?? false,
    });
  };

  if (showHero) {
    return (
      <div className="claude-hero container-narrow">
        <div className="claude-hero-greeting">
          <span className="claude-mark" style={{ width: 42, height: 42, borderRadius: 12 }}>
            <ClaudeMark size={24} />
          </span>
          <h1>What are we discovering today?</h1>
          <p className="intro" style={{ margin: 0, maxWidth: '58ch', fontSize: '0.95rem' }}>
            Describe your requirements, or say <em>“I want to create a digital product”</em> to chain
            <span className="mono"> @radar → @draft → @vault</span> with an approval at every step.
            Ask for a <em>customer profile</em> and the Serve Your Customers artifact opens from the
            web for you to approve. Type <span className="mono">@</span> for the tool list.
          </p>
        </div>

        {composerBox}

        <div className="row-wrap" style={{ justifyContent: 'center', gap: 8 }}>
          {PROMPT_CHIPS.map((chip) => (
            <button key={chip.label} type="button" className="btn-sm" onClick={() => runChip(chip)}>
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

      {/* Chained tools, approved one step at a time */}
      {chain && (
        <>
          <AgentChainPanel
            prompt={chain.prompt}
            steps={chain.steps}
            runId={chain.runId}
            onApprove={(stepId) => void approveChainStep(stepId)}
            onDecline={declineChainStep}
            onDismiss={dismissChain}
          />
          {chainError && <div className="status-callout error small">{chainError}</div>}
        </>
      )}

      {/* A finished chain leaves an artifact with a way into Vault/Draft Studio */}
      {chain && chainFinished && (
        <ChainResultArtifact
          runId={chain.runId}
          prompt={chain.prompt}
          draft={chain.draft ?? null}
          saved={chain.savedProduct ?? null}
          declined={chain.steps.filter((step) => step.status === 'declined').length}
          onClose={dismissChain}
        />
      )}

      {/* Human-in-the-loop approval before a single tool runs */}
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

      {customer && (
        <CustomerProfileArtifact
          state={customer.state}
          prompt={customer.prompt}
          data={customer.data}
          error={customer.error}
          savedName={customer.savedName}
          onApprove={() => void approveCustomer()}
          onDecline={declineCustomer}
          onRetry={() => void startCustomerArtifact(customer.prompt)}
          onClose={closeCustomer}
        />
      )}
    </div>
  );
};
