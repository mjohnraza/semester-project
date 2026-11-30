import React, { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Sparkles, Image } from 'lucide-react';
import { apiFetch, ApiError } from '../api/client';
import { DiamondRule } from '../components/DiamondRule';
import type { DigitalProduct } from '../types/api';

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

interface DraftResult {
  name: string;
  tagline: string;
  description: string;
  features: string[];
  image_prompt: string;
  image_url: string;
}

export const CreatePage: React.FC = () => {
  const [searchParams] = useSearchParams();
  const incomingBrief = searchParams.get('brief') ?? '';
  const [brief, setBrief] = useState(incomingBrief);
  const [category, setCategory] = useState(() => detectCategoryFromBrief(incomingBrief));

  // Draft product (rule-based)
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<{ product: DigitalProduct; model_used: string | null } | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // AI Draft Studio
  const [drafting, setDrafting] = useState(false);
  const [draftResult, setDraftResult] = useState<DraftResult | null>(null);
  const [draftError, setDraftError] = useState<string | null>(null);
  const [imageLoaded, setImageLoaded] = useState(false);
  const [imageError, setImageError] = useState(false);

  const updateDetectedCategory = (text: string) => {
    setBrief(text);
    const detected = detectCategoryFromBrief(text);
    if (detected && !category) setCategory(detected);
  };

  const handleAIDraft = async () => {
    if (!brief.trim()) return;
    setDrafting(true);
    setDraftError(null);
    setDraftResult(null);
    setImageLoaded(false);
    setImageError(false);
    try {
      const data = await apiFetch<DraftResult>('/api/draft/generate', {
        method: 'POST',
        body: JSON.stringify({ brief: brief.trim() }),
      });
      setDraftResult(data);
    } catch (err) {
      const msg = err instanceof ApiError ? `${err.message}` : 'AI draft generation failed';
      setDraftError(msg);
    } finally {
      setDrafting(false);
    }
  };

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!brief.trim()) return;
    const targetCategory = category || detectCategoryFromBrief(brief) || 'Something to do';
    setLoading(true);
    setErrorMsg(null);
    setResult(null);
    try {
      type CreateResponse = { product: DigitalProduct; model_used: string | null };
      const data = await apiFetch<CreateResponse>('/api/products/create', {
        method: 'POST',
        body: JSON.stringify({ brief, category: targetCategory, model: null }),
      });
      setResult({ product: data.product, model_used: data.model_used });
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
          Sketch a product idea in plain language, then let the free open-source AI expand it into
          a full concept with generated imagery — or save it directly as a draft.
        </p>
      </header>

      {errorMsg && <div className="status-callout error">{errorMsg}</div>}

      <div className="grid-2">
        {/* ── Left: Brief input ───────────────────────────────────── */}
        <section className="tool-panel stack-md">
          <div>
            <div className="italic-label">Product Concept</div>
            <h2 style={{ marginBottom: 0 }}>What are you building?</h2>
          </div>

          <div style={{ marginTop: 18 }}>
            <label className="field-label" htmlFor="briefInput">Product Brief</label>
            <textarea
              id="briefInput"
              className="textarea"
              rows={5}
              placeholder="Describe the product in a few sentences. Example: a free web app that lets indie creators showcase their art collections with a public gallery page."
              value={brief}
              onChange={(e) => updateDetectedCategory(e.target.value)}
            />
          </div>

          <div>
            <label className="field-label" htmlFor="categorySelect">Category</label>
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
                Auto-detected: <strong>{detectCategoryFromBrief(brief)}</strong>
              </p>
            )}
          </div>

          <div className="row-wrap" style={{ gap: 8, marginTop: 8 }}>
            <button
              type="button"
              className="btn-primary"
              style={{ flex: 1 }}
              disabled={drafting || !brief.trim()}
              onClick={() => void handleAIDraft()}
            >
              <Sparkles size={14} />
              {drafting ? 'Generating with AI…' : 'Draft with Free AI'}
            </button>
            <button
              type="submit"
              className="btn"
              disabled={loading || !brief.trim()}
              onClick={handleCreate}
            >
              {loading ? 'Saving…' : 'Save as Draft'}
            </button>
          </div>
        </section>

        {/* ── Right: AI Draft Studio ───────────────────────────────── */}
        <section className="tool-panel stack-md">
          <div className="row-between">
            <div>
              <div className="italic-label">Free Open-Source AI · Mistral 7B + Pollinations</div>
              <h2 style={{ marginBottom: 0 }}>AI Draft Studio</h2>
            </div>
            <span className="tag tag-success">Free · No key</span>
          </div>

          {!draftResult && !drafting && !draftError && (
            <div className="small" style={{ color: 'var(--ink-soft)', marginTop: 8 }}>
              <p style={{ margin: 0 }}>
                Click <strong>Draft with Free AI</strong> to expand your brief using
                Mistral 7B (HuggingFace free inference) and auto-generate a product concept image
                via Pollinations.ai — both completely free, no API key required.
              </p>
              <ul className="editorial-list" style={{ marginTop: 8 }}>
                <li>Name, tagline &amp; description — written by Mistral 7B</li>
                <li>4 key features — extracted from your brief</li>
                <li>Product concept image — generated by Pollinations AI</li>
              </ul>
            </div>
          )}

          {draftError && (
            <div className="status-callout error">
              {draftError.includes('503')
                ? 'The AI model is loading on HuggingFace (cold start). Wait 20s and try again.'
                : draftError}
            </div>
          )}

          {drafting && (
            <div className="loading-panel">
              <span className="spinner" aria-hidden="true" />
              <span className="small">Mistral 7B is drafting your concept…</span>
            </div>
          )}

          {draftResult && (
            <div className="stack-sm">
              {/* Generated image */}
              <div style={{ borderRadius: 'var(--radius)', overflow: 'hidden', background: 'var(--surface-muted)', minHeight: 160, position: 'relative' }}>
                {!imageLoaded && !imageError && (
                  <div className="loading-panel" style={{ position: 'absolute', inset: 0 }}>
                    <span className="spinner" aria-hidden="true" />
                    <span className="small">Generating image…</span>
                  </div>
                )}
                {imageError && (
                  <div style={{ padding: 24, textAlign: 'center' }}>
                    <Image size={32} color="var(--ink-soft)" />
                    <p className="small" style={{ margin: '8px 0 0', color: 'var(--ink-soft)' }}>Image unavailable</p>
                  </div>
                )}
                <img
                  src={draftResult.image_url}
                  alt={draftResult.image_prompt}
                  style={{ width: '100%', display: imageLoaded ? 'block' : 'none', borderRadius: 'var(--radius)' }}
                  onLoad={() => setImageLoaded(true)}
                  onError={() => setImageError(true)}
                />
              </div>

              {/* Product concept */}
              <div className="gold-callout stack-sm">
                <div className="italic-label">AI-Generated Concept</div>
                <h3 style={{ margin: 0 }}>{draftResult.name}</h3>
                <p className="small" style={{ margin: '4px 0 0', fontStyle: 'italic' }}>{draftResult.tagline}</p>
                <p className="small" style={{ margin: '8px 0 0' }}>{draftResult.description}</p>
                {draftResult.features.length > 0 && (
                  <ul className="editorial-list" style={{ marginTop: 8 }}>
                    {draftResult.features.map((f, i) => (
                      <li key={i}>{f}</li>
                    ))}
                  </ul>
                )}
                <div className="mono small" style={{ fontSize: '0.72rem', marginTop: 4, opacity: 0.65 }}>
                  Image prompt: {draftResult.image_prompt}
                </div>
              </div>

              <button
                type="button"
                className="btn-sm"
                onClick={() => { setDraftResult(null); setImageLoaded(false); setImageError(false); }}
              >
                Clear &amp; try again
              </button>
            </div>
          )}
        </section>
      </div>

      {/* ── Saved draft result ──────────────────────────────────────── */}
      {result && (
        <div className="gold-callout stack-sm" style={{ marginTop: 20 }}>
          <div className="row-between">
            <div className="italic-label">Draft Saved</div>
            <span className="tag tag-success">Created</span>
          </div>
          <h3 style={{ margin: 0 }}>{result.product.name}</h3>
          <p className="small" style={{ margin: '4px 0 0' }}>{result.product.description}</p>
          <div className="row-wrap" style={{ marginTop: 8, gap: 8 }}>
            <span className="tag tag-gold">{result.product.id}</span>
            <span className="tag">{result.product.category}</span>
            <span className="tag">{result.product.provenance_source}</span>
          </div>
        </div>
      )}
    </div>
  );
};

export { CreatePage as default };
