import React, { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { apiFetch, ApiError, queryAppStore } from '../api/client';
import { DiamondRule } from '../components/DiamondRule';
import type { AppStoreQueryResult, DigitalProduct, LoRAStatusResponse } from '../types/api';

interface ModelOption {
  id: string;
  label: string;
  source: string;
}

const CATEGORY_PROMPTS: Record<string, string[]> = {
  'Something to show': [
    'portfolio', 'gallery', 'showcase', 'demo', 'video', 'image', 'presentation',
    'landing page', 'storefront', 'exhibit',
  ],
  'Something to teach': [
    'course', 'tutorial', 'lesson', 'class', 'learn', 'training', 'educational',
    'lecture', 'workshop', 'curriculum', 'book', 'ebook',
  ],
  'Something to do': [
    'app', 'tool', 'utility', 'automation', 'workflow', 'productivity', 'task',
    'dashboard', 'checker', 'generator', 'converter', 'calculator',
  ],
};

function detectCategoryFromBrief(brief: string): string {
  const text = brief.trim().toLowerCase();
  if (!text) return '';
  const matchCount = (terms: string[]) =>
    terms.filter((term) => text.includes(term)).length;

  const showScore = matchCount(CATEGORY_PROMPTS['Something to show']);
  const teachScore = matchCount(CATEGORY_PROMPTS['Something to teach']);
  const doScore = matchCount(CATEGORY_PROMPTS['Something to do']);

  const best = Math.max(showScore, teachScore, doScore);
  if (best === 0) return '';
  if (showScore === best) return 'Something to show';
  if (teachScore === best) return 'Something to teach';
  return 'Something to do';
}

export const CreatePage: React.FC = () => {
  // A radar row can hand its keyword, market and evidence over as ?brief=.
  const [searchParams] = useSearchParams();
  const incomingBrief = searchParams.get('brief') ?? '';
  const [brief, setBrief] = useState(incomingBrief);
  const [category, setCategory] = useState(() => detectCategoryFromBrief(incomingBrief));
  const [modelChoice, setModelChoice] = useState<ModelOption>({
    id: 'none',
    label: 'None (draft only)',
    source: '',
  });
  const [modelFreeText, setModelFreeText] = useState('');
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<{ product: DigitalProduct; model_used: string | null } | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [loraStatus, setLoraStatus] = useState<LoRAStatusResponse | null>(null);
  const [marketResult, setMarketResult] = useState<AppStoreQueryResult | null>(null);
  const [marketLoading, setMarketLoading] = useState(false);
  const [marketError, setMarketError] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<LoRAStatusResponse>('/api/lora/status')
      .then(setLoraStatus)
      .catch(() => {});
  }, []);

  const availableModels: ModelOption[] = [
    { id: 'none', label: 'None (draft only, generate on the front end later)', source: '' },
    {
      id: 'lora',
      label: 'Trained LoRA ranking adapter (local)',
      source: loraStatus?.adapter_loaded ? 'Loaded' : 'Not available on this server',
    },
    {
      id: 'vllm',
      label: 'Multimodal-ready free model served by vLLM (extra)',
      source:
        loraStatus?.base_model_available
          ? 'Base model available locally'
          : 'No base model available on this server',
    },
  ];

  const enrichedModels = availableModels.map((m) => ({
    ...m,
    label: m.id === 'vllm' ? 'Multimodal-ready free model served by vLLM (extra)' : m.label,
  }));

  const updateDetectedCategory = (text: string) => {
    setBrief(text);
    const detected = detectCategoryFromBrief(text);
    if (detected && !category) setCategory(detected);
  };

  const handleMarketCheck = async () => {
    if (!brief.trim()) return;
    setMarketLoading(true);
    setMarketError(null);
    setMarketResult(null);
    try {
      setMarketResult(await queryAppStore(brief.trim(), ['us', 'de', 'jp']));
    } catch (err) {
      setMarketError(
        err instanceof ApiError ? `HTTP ${err.status}: ${err.message}` : 'App Store check failed',
      );
    } finally {
      setMarketLoading(false);
    }
  };

  const chooseLabelledOption = (option: ModelOption) => {
    if (option.id === 'vllm' && modelFreeText.trim()) {
      setModelChoice({ id: 'vllm', label: option.label, source: modelFreeText.trim() });
      return;
    }
    setModelChoice(option);
    setModelFreeText('');
  };

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!brief.trim()) return;

    const targetCategory = category || detectCategoryFromBrief(brief) || 'Something to do';
    if (!modelChoice.id || modelChoice.id === 'none') {
      setLoading(true);
      setErrorMsg(null);
      setResult(null);
      try {
        const product = await createDraftProduct({
          brief,
          category: targetCategory,
          modelInfo: null,
        });
        setResult({ product, model_used: null });
      } catch (err) {
        setErrorMsg(err instanceof ApiError ? `HTTP ${err.status}: ${err.message}` : 'Create failed');
      } finally {
        setLoading(false);
      }
      return;
    }

    setLoading(true);
    setErrorMsg(null);
    setResult(null);
    try {
      const product = await createDraftProduct({
        brief,
        category: targetCategory,
        modelInfo: {
          id: modelChoice.id,
          label: modelChoice.label,
          source: modelChoice.source || modelFreeText.trim(),
        },
      });
      setResult({ product, model_used: modelChoice.label });
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? `HTTP ${err.status}: ${err.message}` : 'Create failed');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="stack-lg">
      <header>
        <h1>Create Your Digital Product</h1>
        <DiamondRule />
        <p className="intro">
          Sketch a product idea in plain language, pick whether it is something to show, teach, or do,
          and optionally enrich its metadata with a free multimodal model the server can reach (LoRA or
          a vLLM-hosted free model). The result is a draft product you can refine later.
        </p>
      </header>

      {errorMsg && <div className="status-callout error">{errorMsg}</div>}

      <div className="grid-2">
        <section className="tool-panel stack-md">
          <div className="row-between">
            <div>
              <div className="italic-label">Product Concept</div>
              <h2 style={{ marginBottom: 0 }}>What are you building?</h2>
            </div>
          </div>

          <div style={{ marginTop: 18 }}>
            <label className="field-label" htmlFor="briefInput">
              Product Brief
            </label>
            <textarea
              id="briefInput"
              className="textarea"
              rows={4}
              placeholder="Describe the product in a few sentences. Example: a free web app that lets indie creators showcase their art collections with a public gallery page."
              value={brief}
              onChange={(e) => updateDetectedCategory(e.target.value)}
            />
          </div>

          <div style={{ marginTop: 18 }}>
            <label className="field-label" htmlFor="categorySelect">
              Category
            </label>
            <select
              id="categorySelect"
              className="select"
              value={category}
              onChange={(e) => setCategory(e.target.value)}
            >
              <option value="">Auto-detect from brief</option>
              <option value="Something to show">Something to show</option>
              <option value="Something to teach">Something to teach</option>
              <option value="Something to do">Something to do</option>
            </select>
            {detectCategoryFromBrief(brief) && !category && (
              <p className="small" style={{ marginTop: 6 }}>
                Auto-detected: <strong>{detectCategoryFromBrief(brief)}</strong> from your brief.
              </p>
            )}
          </div>
        </section>

        <section className="tool-panel stack-md">
          <div className="row-between">
            <div>
              <div className="italic-label">Optional Enrichment</div>
              <h2 style={{ marginBottom: 0 }}>Take any multimodal free model</h2>
            </div>
            <span className="tag tag-gold">Extra</span>
          </div>

          <p className="small" style={{ marginTop: 6 }}>
            Available free models on this server:{' '}
            {enrichedModels
              .filter((m) => m.id !== 'none')
              .map((m) => (
                <span key={m.id} className="mono">
                  {m.label}
                  {m.source ? ` — ${m.source}` : ''}
                </span>
              ))}
            {enrichedModels.filter((m) => m.id !== 'none').length === 0 && (
              <span className="small">none configured on this server.</span>
            )}
          </p>

          <div className="stack-sm" style={{ marginTop: 16 }}>
            {enrichedModels
              .filter((m) => m.id !== 'none')
              .map((option) => (
                <label
                  key={option.id}
                  className="row-wrap"
                  style={{ cursor: 'pointer', padding: '8px 12px', border: '1px solid var(--rule)', borderRadius: 'var(--radius)' }}
                >
                  <input
                    type="radio"
                    name="modelChoice"
                    value={option.id}
                    checked={modelChoice.id === option.id}
                    onChange={() => chooseLabelledOption(option)}
                    style={{ accentColor: 'var(--gold)', width: 14, height: 14, marginTop: 2 }}
                  />
                  <span style={{ flex: 1 }}>
                    <strong>{option.label}</strong>
                    {modelChoice.id === option.id && modelFreeText.trim() && (
                      <span className="mono small" style={{ display: 'block', marginTop: 4 }}>
                        Using: {modelFreeText.trim()}
                      </span>
                    )}
                  </span>
                  {option.id === 'vllm' && (
                    <span className="tag tag-gold">
                      multimodal free
                    </span>
                  )}
                </label>
              ))}
          </div>

          {modelChoice.id === 'vllm' && (
            <div style={{ marginTop: 16 }}>
              <label className="field-label" htmlFor="modelFreeInput">
                Which free multimodal model?
              </label>
              <input
                id="modelFreeInput"
                className="input mono"
                type="text"
                placeholder="e.g. free-vlm-0.1, qwen-vl-max, gemini-2.0-flash-exp"
                value={modelFreeText}
                onChange={(e) => {
                  setModelFreeText(e.target.value);
                  chooseLabelledOption({ id: 'vllm', label: 'Multimodal-ready free model served by vLLM (extra)', source: e.target.value });
                }}
              />
              <p className="small" style={{ marginTop: 6 }}>
                Type the model identifier the server’s free multimodal adapter should use. Any multimodal free model is supported here — this is the extra capability.
              </p>
            </div>
          )}

          <button
            type="submit"
            className="btn-primary"
            disabled={loading || !brief.trim()}
            onClick={handleCreate}
            style={{ marginTop: 16 }}
          >
            {loading ? 'Creating product...' : 'Create Product'}
          </button>
        </section>
      </div>

      <section className="tool-panel stack-md">
        <div className="row-between">
          <div>
            <div className="italic-label">App Store market check</div>
            <h2 style={{ marginBottom: 0 }}>Is anyone searching for this?</h2>
          </div>
          <button
            type="button"
            className="btn-primary"
            onClick={() => void handleMarketCheck()}
            disabled={marketLoading || !brief.trim()}
          >
            {marketLoading ? 'Measuring App Store…' : 'Check App Store demand'}
          </button>
        </div>
        <p className="small" style={{ margin: 0 }}>
          Runs the App Store’s own search for your brief in US, DE and JP, then asks the retrieval
          pipeline for related catalog products. Demand is estimated from result relevance and
          Apple’s suggestions; Apple does not publish search volume.
        </p>
        {marketError && <div className="status-callout error">{marketError}</div>}
        {marketResult && (
          <div className="stack-sm">
            <div className="row-wrap" style={{ gap: 10 }}>
              {marketResult.markets.map((market) => (
                <div key={market.storefront.code} className="gold-callout" style={{ minWidth: 200 }}>
                  <div className="italic-label">
                    {market.storefront.flag} {market.storefront.name} ({market.storefront.language})
                  </div>
                  <div className="small">
                    demand <strong>{market.volume}</strong> (estimate) · difficulty{' '}
                    <strong>{market.difficulty == null ? 'not checked' : market.difficulty}</strong>
                  </div>
                  <div className="small mono" style={{ fontSize: '0.74rem' }}>
                    {market.top.slice(0, 2).map((app) => app.name).join(' · ')}
                  </div>
                </div>
              ))}
            </div>
            {marketResult.related_products.length > 0 && (
              <div className="small">
                Related catalog products: 
                <strong>{marketResult.related_products.map((item) => item.name).join(', ')}</strong>
              </div>
            )}
            {marketResult.errors.length > 0 && (
              <div className="status-callout error small">
                {marketResult.errors.map((item) => `${item.storefront}: ${item.error}`).join(' · ')}
              </div>
            )}
          </div>
        )}
      </section>

      {result && (
        <div className="stack-md" style={{ marginTop: 28 }}>
          <div className="row-between">
            <div className="stats-strip">
              <div className="stat-chip">
                <span className="stat-value tabular">{result.product.name}</span>
                <span className="stat-label">Draft Product</span>
              </div>
              <div className="stat-chip">
                <span className="stat-value stat-value-sm">{result.product.category}</span>
                <span className="stat-label">Category</span>
              </div>
              {result.model_used && (
                <div className="stat-chip">
                  <span className="stat-value stat-value-sm">{result.model_used}</span>
                  <span className="stat-label">Model used</span>
                </div>
              )}
            </div>
          </div>

          <div className="gold-callout stack-sm" style={{ marginTop: 10 }}>
            <div className="italic-label">Created Draft</div>
            <p className="small" style={{ margin: 0 }}>{result.product.description}</p>
            <div className="row-wrap" style={{ marginTop: 8 }}>
              <span className="tag tag-gold">{result.product.id}</span>
              <span className="tag">{result.product.provenance_source}</span>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

async function createDraftProduct({
  brief,
  category,
  modelInfo,
}: {
  brief: string;
  category: string;
  modelInfo: { id: string; label: string; source: string } | null;
}): Promise<DigitalProduct> {
  type CreateResponse = { product: DigitalProduct; model_used: string | null };
  const data = await apiFetch<CreateResponse>('/api/products/create', {
    method: 'POST',
    body: JSON.stringify({ brief, category, model: modelInfo }),
  });
  return data.product as DigitalProduct;
}
