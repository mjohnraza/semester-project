import React, { useState } from 'react';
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
  const rankLabel = ROMAN[item.rank - 1] || `#${item.rank}`;
  const [showDetails, setShowDetails] = useState(false);
  const isLiveWeb = product.provenance_source === 'live_web_search';

  return (
    <article className="tool-panel stack-sm">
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

        <div style={{ textAlign: 'right', minWidth: 95 }}>
          <div
            className="tabular"
            style={{
              fontFamily: 'var(--font-display)',
              fontSize: '1.65rem',
              fontWeight: 500,
              color: 'var(--gold)',
              lineHeight: 1,
            }}
          >
            {Math.round(item.score)}
            <span className="small" style={{ fontSize: '0.8rem' }}>
              /100
            </span>
          </div>
          <div className="small" style={{ fontSize: '0.74rem', marginTop: 3 }}>
            {item.confidence_level} match
          </div>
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

      <div
        className="row-between"
        style={{ paddingTop: 12, borderTop: '1px solid var(--rule)' }}
      >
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
    </article>
  );
};
