import React from 'react';
import { createPortal } from 'react-dom';
import {
  Check,
  ExternalLink,
  Globe,
  Loader2,
  ShieldQuestion,
  Sparkles,
  UserRound,
  X,
} from 'lucide-react';
import { Link } from 'react-router-dom';
import { ShinyHeart } from './ShinyHeart';
import type { CustomerDraftResponse } from '../types/api';

const METHOD_LABELS: Record<string, string> = {
  firecrawl_live: 'firecrawl',
  http_fetch: 'http',
  search_snippet: 'snippet',
  hn_comment: 'hacker news',
  stackexchange_question: 'stackexchange',
  github_issue: 'github',
};

export type CustomerArtifactState =
  | 'researching'
  | 'ready'
  | 'saving'
  | 'saved'
  | 'declined'
  | 'error';

interface CustomerProfileArtifactProps {
  state: CustomerArtifactState;
  prompt: string;
  data: CustomerDraftResponse | null;
  error?: string | null;
  savedName?: string | null;
  onApprove: () => void;
  onDecline: () => void;
  onRetry: () => void;
  onClose: () => void;
}

export const CustomerProfileArtifact: React.FC<CustomerProfileArtifactProps> = ({
  state,
  prompt,
  data,
  error,
  savedName,
  onApprove,
  onDecline,
  onRetry,
  onClose,
}) => {
  const draft = data?.draft;
  const busy = state === 'saving';
  const settled = state === 'saved' || state === 'declined';

  return createPortal(
    <div className="artifact-layer" role="dialog" aria-modal="true" aria-label="Customer profile draft">
      <div
        className="artifact-backdrop"
        onClick={() => {
          if (!busy && state !== 'researching') onClose();
        }}
      />
      <aside className="artifact-drawer">
        <header className="artifact-head">
          <div className="row-wrap" style={{ gap: 8 }}>
            <span className="customer-avatar" aria-hidden="true">
              <UserRound size={15} />
            </span>
            <div>
              <span className="italic-label">Serve Your Customers · artifact</span>
              <strong className="artifact-title">
                Customer profile <ShinyHeart size={14} />
              </strong>
            </div>
          </div>
          <button
            type="button"
            className="claude-icon-btn"
            onClick={onClose}
            disabled={busy}
            aria-label="Close customer artifact"
          >
            <X size={16} />
          </button>
        </header>

        <div className="artifact-body">
          <div className="row-wrap artifact-badges">
            <span className={`tag ${data?.grounded ? 'tag-success' : 'tag-gold'}`}>
              <Globe size={11} />
              {data?.grounded
                ? data.retrieval?.pages_crawled
                  ? 'grounded in crawled evidence'
                  : 'grounded in web evidence'
                : data?.web_search_used
                  ? 'searched · no usable friction found'
                  : 'brief-only draft'}
            </span>
            {data?.retrieval?.pages_crawled ? (
              <span className="tag tag-muted">
                {data.retrieval.pages_crawled} page
                {data.retrieval.pages_crawled === 1 ? '' : 's'} crawled
              </span>
            ) : (
              data?.web_search_used && (
                <span className="tag tag-muted">{data.evidence.length} results read</span>
              )
            )}
            {!!data?.retrieval?.quotes && (
              <span className="tag tag-muted">
                {data.retrieval.quotes} quoted friction sentence
                {data.retrieval.quotes === 1 ? '' : 's'}
              </span>
            )}
            {!!data?.retrieval?.first_person_quotes && (
              <span
                className="tag tag-success"
                title="Quotes written by the customer, not about them"
              >
                {data.retrieval.first_person_quotes} in their words
              </span>
            )}
            {data?.retrieval?.vector_store && data.retrieval.vector_store !== 'none' && (
              <span
                className="tag tag-muted"
                title={
                  data.retrieval.vector_store === 'qdrant'
                    ? `Sentences embedded with ${data.retrieval.embedder || 'the project embedder'} and ranked by Qdrant`
                    : 'Qdrant unavailable — ranked lexically instead'
                }
              >
                {data.retrieval.vector_store === 'qdrant'
                  ? `qdrant · ${data.retrieval.embedder || 'dense'}`
                  : 'lexical rank'}
              </span>
            )}
            <a
              className="tag"
              href={data?.inspiration || 'https://bigideasdb.com/'}
              target="_blank"
              rel="noreferrer"
            >
              <Sparkles size={11} /> inspired by bigideasdb <ExternalLink size={10} />
            </a>
          </div>

          {data?.retrieval?.channels && Object.keys(data.retrieval.channels).length > 0 && (
            <div className="row-wrap small mono" style={{ gap: 12, opacity: 0.85 }}>
              {Object.entries(data.retrieval.channels).map(([name, stats]) => (
                <span key={name}>
                  {name.replace(/_/g, ' ')}: {stats.posts_read} read ·{' '}
                  {stats.quotes_kept} kept · {stats.quotes_in_draft} in draft
                </span>
              ))}
            </div>
          )}

          <pre className="artifact-prompt">{prompt}</pre>

          {state === 'researching' && (
            <div className="artifact-researching">
              <Loader2 size={18} className="spin" />
              <div>
                <strong>Searching, crawling and quoting the customer’s pain</strong>
                <p className="small" style={{ margin: '4px 0 0' }}>
                  Planning two rounds of queries, reading Hacker News comments and Stack Exchange
                  questions (first-person) alongside crawled pages, then embedding every friction
                  sentence with the project’s model and ranking them in Qdrant so the customer’s
                  own words come first. Nothing is saved yet.
                </p>
              </div>
            </div>
          )}

          {state === 'error' && (
            <div className="status-callout error small">
              <p style={{ margin: 0 }}>{error || 'The customer research failed.'}</p>
              <button type="button" className="btn-sm" style={{ marginTop: 8 }} onClick={onRetry}>
                Try the research again
              </button>
            </div>
          )}

          {draft && state !== 'researching' && state !== 'error' && (
            <div className="stack-md">
              <section className="stack-sm">
                <span className="field-label">Draft persona</span>
                <h3 style={{ margin: 0 }}>{draft.name}</h3>
                <span className="small mono">{draft.segment || 'No segment inferred'}</span>
              </section>

              {draft.pain_points.length > 0 && (
                <section className="stack-sm">
                  <span className="field-label">Pain points</span>
                  <ul className="editorial-list small">
                    {draft.pain_points.map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                  </ul>
                </section>
              )}

              {draft.symptoms.length > 0 && (
                <section className="stack-sm">
                  <span className="field-label">Symptoms</span>
                  <ul className="editorial-list small">
                    {draft.symptoms.map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                  </ul>
                </section>
              )}

              {draft.root_cause && (
                <section className="stack-sm">
                  <span className="field-label">Root cause</span>
                  <p className="small" style={{ margin: 0 }}>
                    {draft.root_cause}
                  </p>
                </section>
              )}

              {data?.evidence && data.evidence.length > 0 && (
                <section className="stack-sm">
                  <span className="field-label">Evidence · crawled sources</span>
                  <div className="artifact-evidence">
                    {data.evidence.map((item) => (
                      <a
                        key={item.url}
                        className="artifact-evidence-item"
                        href={item.url}
                        target="_blank"
                        rel="noreferrer"
                      >
                        <span className="mono small">
                          {item.source}
                          {item.method ? ` · ${METHOD_LABELS[item.method] ?? item.method}` : ''}
                          {/* Say which text is shown: a quote, the search snippet
                              when a crawled page yielded none, or the post body
                              for the first-person channels. */}
                          {!item.quotes?.length && !item.quote
                            ? item.method === 'hn_comment' ||
                              item.method === 'stackexchange_question' ||
                              item.method === 'github_issue'
                              ? ' · post'
                              : ' · snippet'
                            : ''}
                          {item.first_person ? ' · their words' : ''}
                        </span>
                        <strong className="small">{item.title}</strong>
                        {(() => {
                          const quotes = item.quotes?.length
                            ? item.quotes
                            : item.quote
                              ? [item.quote]
                              : [];
                          if (quotes.length === 0) {
                            return item.snippet ? (
                              <span className="small">{item.snippet}</span>
                            ) : null;
                          }
                          return (
                            <span className="artifact-evidence-quotes">
                              {quotes.map((sentence) => (
                                <span key={sentence} className="small artifact-evidence-quote">
                                  “{sentence}”
                                </span>
                              ))}
                            </span>
                          );
                        })()}
                      </a>
                    ))}
                  </div>
                </section>
              )}

              <div className="status-callout info small">
                <ShieldQuestion size={13} style={{ marginRight: 6 }} />
                {data?.note}
              </div>

              <p className="small artifact-disclaimer">
                {draft.notes}
              </p>
            </div>
          )}

          {state === 'saved' && (
            <div className="status-callout success small stack-sm">
              <strong>Approved and saved{savedName ? `: ${savedName}` : ''}.</strong>
              <span>
                The profile now feeds Radar and Create from the Serve Your Customers page.
              </span>
              <Link className="btn-sm" to="/serve" style={{ alignSelf: 'flex-start' }}>
                Open Serve Your Customers
              </Link>
            </div>
          )}

          {state === 'declined' && (
            <div className="status-callout info small">
              Declined — nothing was saved. Your prompt is still in the chat, so you can adjust it
              and try again.
            </div>
          )}
        </div>

        <footer className="artifact-foot">
          {settled ? (
            <button type="button" className="btn-primary btn-sm" onClick={onClose}>
              Close artifact
            </button>
          ) : (
            <>
              <span className="small">
                {state === 'researching'
                  ? 'Approve becomes available when the research finishes.'
                  : 'Nothing is saved on the server until you approve.'}
              </span>
              <div className="row-wrap" style={{ gap: 8 }}>
                <button
                  type="button"
                  className="btn-sm"
                  onClick={onDecline}
                  disabled={busy || state === 'researching'}
                >
                  <X size={13} /> Decline
                </button>
                <button
                  type="button"
                  className="btn-primary btn-sm"
                  onClick={onApprove}
                  disabled={busy || state !== 'ready' || !draft}
                >
                  {busy ? <Loader2 size={13} className="spin" /> : <Check size={13} />}
                  {busy ? 'Saving…' : 'Approve & save profile'}
                </button>
              </div>
            </>
          )}
        </footer>
      </aside>
    </div>,
    document.body,
  );
};

export default CustomerProfileArtifact;
