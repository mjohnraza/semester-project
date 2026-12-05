import React from 'react';
import { createPortal } from 'react-dom';
import { ArrowUpRight, Bookmark, Check, FileText, X } from 'lucide-react';
import { Link } from 'react-router-dom';

export interface ChainDraftSummary {
  name: string;
  tagline: string;
  description: string;
  features: string[];
}

interface ChainResultArtifactProps {
  runId: string | null;
  prompt: string;
  draft: ChainDraftSummary | null;
  saved: { id: string; name: string } | null;
  declined: number;
  onClose: () => void;
}

/**
 * Pops up once every chain step is resolved, so a finished chain leaves a
 * result you can open instead of only a transcript of step output.
 */
export const ChainResultArtifact: React.FC<ChainResultArtifactProps> = ({
  runId,
  prompt,
  draft,
  saved,
  declined,
  onClose,
}) =>
  createPortal(
    <div className="artifact-layer" role="dialog" aria-modal="true" aria-label="Product chain result">
      <div className="artifact-backdrop" onClick={onClose} />
      <aside className="artifact-drawer">
        <header className="artifact-head">
          <div className="row-wrap" style={{ gap: 8 }}>
            <span className="customer-avatar" aria-hidden="true">
              <Bookmark size={15} />
            </span>
            <div>
              <span className="italic-label">Product chain · artifact</span>
              <strong className="artifact-title">
                {saved ? 'Saved to your vault' : 'Chain finished'}
              </strong>
            </div>
          </div>
          <button
            type="button"
            className="claude-icon-btn"
            onClick={onClose}
            aria-label="Close chain result"
          >
            <X size={16} />
          </button>
        </header>

        <div className="artifact-body">
          <div className="row-wrap artifact-badges">
            <span className={`tag ${saved ? 'tag-success' : 'tag-gold'}`}>
              <Check size={11} />
              {saved ? 'approved and saved' : 'nothing saved'}
            </span>
            {declined > 0 && (
              <span className="tag tag-muted">
                {declined} step{declined === 1 ? '' : 's'} declined
              </span>
            )}
            {runId && <span className="tag tag-gold mono">{runId}</span>}
          </div>

          <pre className="artifact-prompt">{prompt}</pre>

          {saved && (
            <div className="status-callout success small stack-sm">
              <strong>Saved “{saved.name}” to Saved Vault 🎁</strong>
              <span className="mono small">Product id: {saved.id}</span>
              <span>The product is on the Vault page and can be opened from here.</span>
            </div>
          )}

          {draft ? (
            <section className="stack-sm">
              <span className="field-label">
                <FileText size={11} /> Approved draft
              </span>
              <h3 style={{ margin: 0 }}>{draft.name}</h3>
              <span className="small">{draft.tagline}</span>
              <p className="small" style={{ margin: 0 }}>
                {draft.description}
              </p>
              {draft.features.length > 0 && (
                <ul className="editorial-list small">
                  {draft.features.map((feature) => (
                    <li key={feature}>{feature}</li>
                  ))}
                </ul>
              )}
            </section>
          ) : (
            <div className="status-callout info small">
              No draft was approved, so nothing was saved. Your prompt is still in the chat.
            </div>
          )}
        </div>

        <footer className="artifact-foot">
          <span className="small">Follow the run on the dashboard’s Agent Runs page.</span>
          <div className="row-wrap" style={{ gap: 8 }}>
            {saved && (
              <Link className="btn-primary btn-sm" to="/vault" onClick={onClose}>
                <Bookmark size={13} /> Open Saved Vault
              </Link>
            )}
            <Link
              className="btn-sm"
              to={`/create?brief=${encodeURIComponent(prompt)}`}
              onClick={onClose}
            >
              <ArrowUpRight size={13} /> Open Draft Studio
            </Link>
          </div>
        </footer>
      </aside>
    </div>,
    document.body,
  );

export default ChainResultArtifact;
