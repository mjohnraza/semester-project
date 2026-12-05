import React, { useState } from 'react';

import { ShieldAlert } from 'lucide-react';

import { apiFetch } from '../api/client';

import type { CompareRequest, CompareResponse } from '../types/api';

import { Bookmark, Check, ChevronDown, ChevronUp, ExternalLink, Globe } from 'lucide-react';

import type { DigitalProduct, RecommendationItem } from '../types/api';

import { ProductSocialProof, RatingBadge } from './ProductSocialProof';


interface RecommendationCardProps {
  item: RecommendationItem;
  isSaved: boolean;
  canSave: boolean;
  onToggleSave: (product: DigitalProduct) => void;
}


const ROMAN = ['I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X'];


export const RecommendationCard: React.FC<RecommendationCardProps> = ({
  item,
  isSaved,
  canSave,
  onToggleSave,
}) => {
  const { product } = item;

  const slug = product.id;

  const handleCompare = async (chosen: 'a' | 'b') => {
    if (!product || compared?.a === product.id || compared?.b === product.id) return;
    setCompareLoading(true);
    setCompareError(null);
    try {
      const payload: CompareRequest = {
        product_a_id: compared ? compared.a : '',
        product_b_id: compared ? compared.b : '',
        chosen,
        reason: '',
      };
      const data = await apiFetch<CompareResponse>(
        `/api/preferences/${slug}/compare`,
        { method: 'PUT', body: JSON.stringify(payload) },
      );
      setCompared({ a: payload.product_a_id, b: payload.product_b_id, chosen });
      setFeedback({ ...feedback, [data.id]: null });
    } catch (err) {
      setCompareError(err instanceof Error ? err.message : 'Compare failed');
    } finally {
      setCompareLoading(false);
    }
  };

  const rankLabel = ROMAN[item.rank - 1] || `#${item.rank}`;

  const [showDetails, setShowDetails] = useState(false);
  const [comparisonOpen, setComparisonOpen] = useState(false);
  const [compared, setCompared] = useState<{ a: string; b: string; chosen: 'a' | 'b' } | null>(null);
  const [feedback, setFeedback] = useState<Record<string, number | null>>({});
  const [compareLoading, setCompareLoading] = useState(false);
  const [, setCompareError] = useState<string | null>(null);

  const isLiveWeb = product.provenance_source === 'live_web_search';

  const otherCandidates = item.other_candidates || [];

  return (
    <article className="tool-panel stack-sm rec-card">
      <div className="row-between" style={{ alignItems: 'flex-start' }}>
        <div className="need" style={{ margin: 0, flex: 1 }}>
          <div className="need-num">{rankLabel}</div>
          <div>
            <div className="row-wrap" style={{ marginBottom: 4 }}>
              <h3 style={{ fontFamily: 'var(--font-display)', fontSize: '1.25rem', fontWeight: 480, margin: 0 }}>
                {product.name}
              </h3>
              <span className={`tag ${isLiveWeb ? 'tag-success' : 'tag-gold'}`}>
                {isLiveWeb && <Globe size={11} />}
                {isLiveWeb ? 'Live Web' : 'Catalog'}
              </span>
              <span className="tag">{product.category}</span>
              <span className="tag">{product.pricing.model}</span>
              <RatingBadge product={product} />
            </div>
            <p className="small" style={{ marginBottom: 0 }}>
              {product.tagline}
            </p>
          </div>
        </div>

        <div className="rec-score">
          <div className="rec-score-value tabular">
            {Math.round(item.score)}
            <span className="rec-score-denom">/100</span>
          </div>
          <div className="rec-score-meter" aria-hidden="true">
            <span style={{ width: `${Math.min(Math.max(item.score, 0), 100)}%` }} />
          </div>
          <div className="rec-score-label">{item.confidence_level} match</div>
        </div>
      </div>

      <div className="gold-callout" style={{ padding: '12px 16px' }}>
        <p style={{ margin: 0, fontSize: '0.91rem' }}>{product.description || item.explanation}</p>
      </div>

      <ProductSocialProof product={product} compact={!showDetails} />

      {showDetails && (
        <div className="grid-2" style={{ paddingTop: 6 }}>
          <div>
            <div className="field-label" style={{ color: 'var(--status-success)' }}>
              Strengths
            </div>
            <ul className="editorial-list small">
              {item.pros.slice(0, 3).map((pro, idx) => (
                <li key={idx}>{pro}</li>
              ))}
            </ul>
          </div>
          <div>
            <div className="field-label" style={{ color: 'var(--gold)' }}>
              Considerations
            </div>
            <ul className="editorial-list small">
              {item.cons.slice(0, 2).map((con, idx) => (
                <li key={idx}>{con}</li>
              ))}
            </ul>
          </div>
        </div>
      )}

      {showDetails && (item.proof_links?.length || item.evidence_links?.length) ? (
        <div className="stack-sm" style={{ padding: '10px 12px', background: 'var(--bg)', border: '1px solid var(--rule)' }}>
          <div className="small" style={{ fontWeight: 600 }}>Evidence provenance</div>
          {item.uncertain_claims?.length ? (
            <div className="small" style={{ color: 'var(--status-error)' }}>
              Uncertain: {item.uncertain_claims.join('; ')}
            </div>
          ) : null}
          {item.proof_links?.length ? (
            <ul className="editorial-list small" style={{ margin: 0 }}>
              {item.proof_links.slice(0, 4).map((p, idx) => (
                <li key={idx}>
                  <span className="tag" style={{ marginRight: 6 }}>{p.verification_method}</span>
                  <a href={p.source_url} target="_blank" rel="noreferrer" style={{ color: 'var(--ink)' }}>
                    {p.source_title || p.source_url}
                  </a>
                  {p.passage ? <div className="small" style={{ color: 'var(--ink-soft)', marginTop: 2 }}>“{p.passage.slice(0, 140)}{p.passage.length > 140 ? '…' : ''}”</div> : null}
                </li>
              ))}
            </ul>
          ) : (
            <div className="row-wrap small">
              {item.evidence_links?.slice(0, 4).map((u, idx) => (
                <a key={idx} href={u} target="_blank" rel="noreferrer" className="tag" style={{ textDecoration: 'none' }}>
                  source {idx + 1}
                </a>
              ))}
            </div>
          )}
        </div>
      ) : null}

      {comparisonOpen && (
        <div className="stack-md" style={{ padding: '12px 16px', background: 'var(--bg)' }}>
          <div className="row-between" style={{ marginBottom: 8 }}>
            <div className="small" style={{ color: 'var(--status-error)' }}>
              <ShieldAlert size={14} style={{ marginRight: 6 }} />
              Human-in-the-Loop Preference Learning
            </div>
            <div className="small" style={{ color: 'var(--ink-soft)' }}>
              Choose the product that better fits your requirements. Your answer is stored and used to improve ranking.
            </div>
          </div>
          <div className="grid-2" style={{ gap: 10 }}>
            <div className="tool-panel stack-sm" style={{ border: '1px solid var(--rule)', padding: 10 }}>
              <div className="small">Product A</div>
              <h4 style={{ fontWeight: 600, margin: '6px 0 4px' }}>{otherCandidates[0]?.name || 'Loading…'}</h4>
              <p className="small" style={{ margin: 0 }}>{otherCandidates[0]?.tagline || ''}</p>
              <div className="row-wrap" style={{ marginTop: 8 }}>
                <button
                  className="btn-sm"
                  style={{ background: 'var(--bg)', border: '1px solid var(--rule)' }}
                  onClick={() => handleCompare('a')}
                  disabled={compareLoading || !otherCandidates[0]}
                >
                  {otherCandidates[0] ? (compareLoading ? 'Saving…' : 'Mark as better') : 'Choose…'}
                </button>
              </div>
            </div>
            <div className="tool-panel stack-sm" style={{ border: '1px solid var(--rule)', padding: 10 }}>
              <div className="small">Product B</div>
              <h4 style={{ fontWeight: 600, margin: '6px 0 4px' }}>{otherCandidates[1]?.name || 'Loading…'}</h4>
              <p className="small" style={{ margin: 0 }}>{otherCandidates[1]?.tagline || ''}</p>
              <div className="row-wrap" style={{ marginTop: 8 }}>
                <button
                  className="btn-sm"
                  style={{ background: 'var(--bg)', border: '1px solid var(--rule)' }}
                  onClick={() => handleCompare('b')}
                  disabled={compareLoading || !otherCandidates[1]}
                >
                  {otherCandidates[1] ? (compareLoading ? 'Saving…' : 'Mark as better') : 'Choose…'}
                </button>
              </div>
            </div>
          </div>
          <div className="row-wrap" style={{ marginTop: 10 }}>
            <button
              className="btn-sm"
              style={{ background: 'transparent', border: '1px solid var(--rule)' }}
              onClick={() => setComparisonOpen(false)}
            >
              Cancel
            </button>
            {compared && feedback[compared.a + compared.b] !== undefined && (
              <button
                className="btn-sm"
                style={{ background: 'var(--gold-wash)', border: '1px solid var(--gold)' }}
                onClick={() => { /* feedback submitted */ }}
              >
                Feedback recorded
              </button>
            )}
          </div>
        </div>
      )}

      <div className="row-between" style={{ paddingTop: 12, borderTop: '1px solid var(--rule)' }}>
        <div className="row-wrap small">
          <span>
            Pricing:{' '}
            <strong>
              {product.pricing.starting_price_usd_monthly
                ? `$${product.pricing.starting_price_usd_monthly}/mo`
                : 'Free / Open'}
            </strong>
          </span>
          <span>·</span>
          <button
            type="button"
            className="btn-sm"
            style={{ border: 'none', padding: '2px 6px', background: 'transparent' }}
            onClick={() => setShowDetails((prev) => !prev)}
          >
            {showDetails ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
            {showDetails ? 'Hide details' : 'Details'}
          </button>
        </div>

        <div className="row-wrap">
          {canSave && (
            <button
              type="button"
              className={`btn-sm ${isSaved ? 'btn-primary' : ''}`}
              onClick={() => onToggleSave(product)}
            >
              {isSaved ? <Check size={14} /> : <Bookmark size={14} />}
              {isSaved ? 'In Vault' : 'Save to Vault'}
            </button>
          )}
          <a
            href={product.source_url}
            target="_blank"
            rel="noreferrer"
            className="btn btn-primary btn-sm"
          >
            Visit Website <ExternalLink size={13} />
          </a>
        </div>
      </div>

      {showDetails && (
        <div className="stack-md" style={{ padding: '12px 16px', background: 'var(--bg)' }}>
          <div className="row-between" style={{ marginBottom: 8 }}>
            <div className="small" style={{ color: 'var(--status-error)' }}>
              <ShieldAlert size={14} style={{ marginRight: 6 }} />
              Human-in-the-Loop Preference Learning
            </div>
            <div className="small" style={{ color: 'var(--ink-soft)' }}>
              Compare the two top candidates. Your choice is stored separately from the evaluation test set and
              used to weight the LoRA ranking.
            </div>
          </div>
          <div className="grid-2" style={{ gap: 10 }}>
            {otherCandidates.slice(0, 2).map((candidate, idx) => (
              <div key={candidate.id} className="tool-panel stack-sm" style={{ border: '1px solid var(--rule)', padding: 10 }}>
                <div className="small">Product {idx === 0 ? 'A' : 'B'}</div>
                <h4 style={{ fontWeight: 600, margin: '6px 0 4px' }}>{candidate.name}</h4>
                <p className="small" style={{ margin: 0 }}>{candidate.tagline || ''}</p>
                <div className="row-wrap" style={{ marginTop: 8 }}>
                  {product.id !== candidate.id && (
                    <button
                      className="btn-sm"
                      style={{ background: 'var(--bg)', border: '1px solid var(--rule)' }}
                      onClick={() => {
                        setComparisonOpen(false);
                        handleCompare(idx === 0 ? 'a' : 'b');
                      }}
                      disabled={compareLoading}
                    >
                      Mark as better
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
          <div className="row-wrap" style={{ marginTop: 10 }}>
            <button
              className="btn-sm"
              style={{ background: 'transparent', border: '1px solid var(--rule)' }}
              onClick={() => setComparisonOpen(false)}
            >
              Cancel
            </button>
            {compared && feedback[compared.a + compared.b] !== undefined && (
              <button
                className="btn-sm"
                style={{ background: 'var(--gold-wash)', border: '1px solid var(--gold)' }}
                onClick={() => { /* feedback submitted */ }}
              >
                Feedback recorded
              </button>
            )}
          </div>
        </div>
      )}
    </article>
  );
};
