import React from 'react';

interface AgentPipelineProps {
  status: 'idle' | 'running' | 'completed' | 'error';
  executionTimeMs?: number;
  traceId?: string;
}

const STAGES = [
  { numeral: 'I', title: 'Requirement Analysis', detail: 'Parse constraints & budget' },
  { numeral: 'II', title: 'Web Research', detail: 'Firecrawl & Playwright MCP' },
  { numeral: 'III', title: 'Hybrid RAG', detail: 'BM25 + Dense RRF fusion' },
  { numeral: 'IV', title: 'LoRA Ranking', detail: 'Multi-factor scoring' },
  { numeral: 'V', title: 'Verification', detail: 'Evidence grounding check' },
];

export const AgentPipeline: React.FC<AgentPipelineProps> = ({ status, executionTimeMs, traceId }) => {
  if (status === 'idle') return null;

  return (
    <div className="tool-panel stack-md">
      <div className="row-between">
        <div className="row-wrap">
          <span className="italic-label">Collective Orchestration</span>
          <span
            className={`tag ${
              status === 'completed'
                ? 'tag-success'
                : status === 'error'
                  ? 'tag-error'
                  : 'tag-gold'
            }`}
          >
            {status === 'running' && 'Running Pipeline'}
            {status === 'completed' && 'Verified Complete'}
            {status === 'error' && 'Pipeline Fault'}
          </span>
        </div>
        <div className="row-wrap small tabular">
          {executionTimeMs !== undefined && <span>Latency: <strong>{executionTimeMs} ms</strong></span>}
          {traceId && (
            <span className="mono" style={{ color: 'var(--gold)' }}>
              trace:{traceId.slice(0, 12)}
            </span>
          )}
        </div>
      </div>

      <div className="grid-5">
        {STAGES.map((stage) => (
          <div
            key={stage.numeral}
            style={{
              border: '1px solid var(--rule)',
              background: status === 'completed' ? 'var(--gold-wash)' : 'var(--bg)',
              padding: '12px 14px',
            }}
          >
            <div className="need-num" style={{ fontSize: '1.15rem', marginBottom: 4 }}>
              {stage.numeral}
            </div>
            <div style={{ fontWeight: 600, fontSize: '0.84rem', lineHeight: 1.25 }}>{stage.title}</div>
            <div className="small" style={{ fontSize: '0.76rem', marginTop: 3 }}>
              {stage.detail}
            </div>
          </div>
        ))}
      </div>

      <div className="card-dots" aria-hidden="true">
        {STAGES.map((stage, idx) => (
          <span
            key={stage.numeral}
            className={`card-dot ${
              status === 'completed' ? 'revealed' : status === 'running' && idx === 0 ? 'active' : ''
            }`}
          />
        ))}
      </div>
    </div>
  );
};
