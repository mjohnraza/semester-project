import React from 'react';
import { MessageSquareQuote, Star } from 'lucide-react';
import type { DigitalProduct } from '../types/api';

interface ProductSocialProofProps {
  product: DigitalProduct;
  compact?: boolean;
}

export const RatingBadge: React.FC<{ product: DigitalProduct }> = ({ product }) => {
  const summary = product.rating_summary;
  const reviews = product.reviews ?? [];
  if (!summary && reviews.length === 0) return null;

  const avg =
    summary?.average_rating ??
    Number((reviews.reduce((acc, r) => acc + r.rating, 0) / reviews.length).toFixed(1));
  const count = summary?.review_count ?? reviews.length;

  return (
    <span className="tag tag-gold" title={summary?.source ? `Source: ${summary.source}` : undefined}>
      <Star size={11} fill="currentColor" />
      {avg.toFixed(1)} ({count.toLocaleString()})
    </span>
  );
};

export const ProductSocialProof: React.FC<ProductSocialProofProps> = ({ product, compact = false }) => {
  const reviews = product.reviews ?? [];
  const testimonials = product.testimonials ?? [];

  if (reviews.length === 0 && testimonials.length === 0) {
    return null;
  }

  const visibleReviews = compact ? reviews.slice(0, 1) : reviews;
  const visibleTestimonials = compact ? testimonials.slice(0, 1) : testimonials;

  return (
    <div className="stack-sm" style={{ paddingTop: 6 }}>
      {visibleReviews.length > 0 && (
        <div className="stack-sm">
          <div className="field-label" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
            <Star size={12} color="var(--gold)" fill="var(--gold)" />
            Product Reviews
          </div>
          <div className="stack-sm">
            {visibleReviews.map((rev, idx) => (
              <div
                key={idx}
                style={{
                  background: 'var(--bg-alt, rgba(0,0,0,0.025))',
                  border: '1px solid var(--rule)',
                  padding: '10px 12px',
                  borderRadius: 4,
                }}
              >
                <div className="row-between" style={{ marginBottom: 4 }}>
                  <span className="small" style={{ fontWeight: 600, color: 'var(--ink)' }}>
                    {rev.author}
                    {rev.role ? ` · ${rev.role}` : ''}
                  </span>
                  <span className="row-wrap" style={{ gap: 6 }}>
                    <span className="tag tag-gold" style={{ fontSize: '0.72rem' }}>
                      ★ {rev.rating.toFixed(1)}
                    </span>
                    {rev.source && (
                      <span className="tag" style={{ fontSize: '0.7rem' }}>
                        {rev.source}
                      </span>
                    )}
                  </span>
                </div>
                <p className="small" style={{ margin: 0 }}>
                  {rev.comment}
                </p>
              </div>
            ))}
          </div>
        </div>
      )}

      {visibleTestimonials.length > 0 && (
        <div className="stack-sm">
          <div className="field-label" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
            <MessageSquareQuote size={12} color="var(--gold)" />
            Testimonials
          </div>
          {visibleTestimonials.map((t, idx) => (
            <div
              key={idx}
              className="gold-callout"
              style={{ padding: '10px 14px', fontStyle: 'italic' }}
            >
              <p className="small" style={{ margin: '0 0 4px', color: 'var(--ink)' }}>
                “{t.quote}”
              </p>
              <div className="small" style={{ fontStyle: 'normal', fontSize: '0.78rem' }}>
                — <strong>{t.author}</strong>
                {t.title ? `, ${t.title}` : ''}
                {t.company ? ` at ${t.company}` : ''}
                {t.source ? ` (${t.source})` : ''}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
