import React from 'react';
import {
  Bookmark,
  Check,
  Circle,
  FileText,
  Loader2,
  Radar,
  SquareTerminal,
  X,
} from 'lucide-react';
import { ClaudeMark } from './ClaudeSidebar';

export type ChainStepStatus =
  | 'pending'
  | 'awaiting_approval'
  | 'running'
  | 'completed'
  | 'declined'
  | 'failed';

export interface ChainStep {
  id: string;
  tool: string;
  label: string;
  description: string;
  status: ChainStepStatus;
  detail?: string;
}

interface AgentChainPanelProps {
  prompt: string;
  steps: ChainStep[];
  runId: string | null;
  onApprove: (stepId: string) => void;
  onDecline: (stepId: string) => void;
  onDismiss: () => void;
}

const STEP_ICON: Record<string, React.ReactNode> = {
  '@radar': <Radar size={14} />,
  '@draft': <FileText size={14} />,
  '@vault': <Bookmark size={14} />,
};

const STATUS_LABEL: Record<ChainStepStatus, string> = {
  pending: 'queued',
  awaiting_approval: 'needs approval',
  running: 'running',
  completed: 'approved · done',
  declined: 'declined',
  failed: 'failed',
};

const statusIcon = (status: ChainStepStatus) => {
  if (status === 'completed') return <Check size={12} />;
  if (status === 'declined' || status === 'failed') return <X size={12} />;
  if (status === 'running') return <Loader2 size={12} className="spin" />;
  return <Circle size={9} />;
};

export const AgentChainPanel: React.FC<AgentChainPanelProps> = ({
  prompt,
  steps,
  runId,
  onApprove,
  onDecline,
  onDismiss,
}) => {
  const done = steps.filter((step) => step.status !== 'pending' && step.status !== 'awaiting_approval' && step.status !== 'running');
  const finished = steps.every(
    (step) => step.status === 'completed' || step.status === 'declined' || step.status === 'failed',
  );

  return (
    <div className="claude-assistant-row">
      <span className="claude-mark" style={{ marginTop: 2 }}>
        <ClaudeMark size={16} />
      </span>
      <div className="tool-panel chain-panel" style={{ flex: 1, minWidth: 0 }}>
        <div className="row-between" style={{ alignItems: 'flex-start' }}>
          <div className="chain-head">
            <SquareTerminal size={15} />
            <span>product chain · human in the loop</span>
            {runId && <span className="tag tag-gold mono">{runId}</span>}
          </div>
          <button
            type="button"
            className="claude-icon-btn"
            onClick={onDismiss}
            aria-label="Close chain"
            title="Close chain"
          >
            <X size={14} />
          </button>
        </div>

        <pre className="tool-permission-input">{prompt}</pre>

        <ol className="chain-steps">
          {steps.map((step, index) => (
            <li key={step.id} className={`chain-step ${step.status}`}>
              <span className="chain-step-rail" aria-hidden="true">
                <span className="chain-step-dot">{statusIcon(step.status)}</span>
                {index < steps.length - 1 && <span className="chain-step-line" />}
              </span>

              <div className="chain-step-body">
                <div className="chain-step-head">
                  <span className="chain-step-icon">{STEP_ICON[step.tool] ?? <SquareTerminal size={14} />}</span>
                  <strong>{step.label}</strong>
                  <span className="mono small chain-step-tool">{step.tool}</span>
                  <span className={`chain-step-status ${step.status}`}>{STATUS_LABEL[step.status]}</span>
                </div>
                <span className="small chain-step-desc">{step.description}</span>

                {step.detail && <pre className="chain-step-output">{step.detail}</pre>}

                {step.status === 'awaiting_approval' && (
                  <div className="chain-step-actions">
                    <span className="small">Run this step? Nothing runs until you approve.</span>
                    <div className="row-wrap" style={{ gap: 8 }}>
                      <button
                        type="button"
                        className="btn-primary btn-sm"
                        onClick={() => onApprove(step.id)}
                      >
                        <Check size={13} /> Approve
                      </button>
                      <button type="button" className="btn-sm" onClick={() => onDecline(step.id)}>
                        <X size={13} /> Decline
                      </button>
                    </div>
                  </div>
                )}
              </div>
            </li>
          ))}
        </ol>

        <div className="chain-foot small">
          {finished ? (
            <span>
              {done.length} of {steps.length} step{steps.length === 1 ? '' : 's'} resolved. Follow the
              run on the dashboard’s <strong>Agent Runs</strong> page.
            </span>
          ) : (
            <span>Approve or decline each step. Every decision is traced in the dashboard.</span>
          )}
        </div>
      </div>
    </div>
  );
};

export default AgentChainPanel;
