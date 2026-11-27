import React from 'react';
import { Lock } from 'lucide-react';

interface ScopeNoticeProps {
  title: string;
  requiredScopes: string[];
  message: string;
}

export const ScopeNotice: React.FC<ScopeNoticeProps> = ({ title, requiredScopes, message }) => (
  <div className="tool-panel stack-sm">
    <div className="row-wrap">
      <Lock size={17} color="var(--gold)" />
      <h3>{title}</h3>
      <span className="tag tag-error">403 Forbidden</span>
    </div>
    <p className="small">{message}</p>
    <div className="gold-callout mono" style={{ fontSize: '0.82rem' }}>
      Required OAuth 2.0 Scope(s): {requiredScopes.join(', ')}
    </div>
  </div>
);
