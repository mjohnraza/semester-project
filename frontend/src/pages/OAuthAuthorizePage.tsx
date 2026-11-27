import React, { useEffect, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { CheckSquare, Lock, ShieldCheck } from 'lucide-react';
import { DiamondRule } from '../components/DiamondRule';

interface AuthorizeMeta {
  client: {
    client_id: string;
    client_name: string;
    client_type: string;
  };
  state: string;
  redirect_uri: string;
  code_challenge: string;
  code_challenge_method: string;
  requested_scopes: Array<{ scope: string; description: string }>;
}

const DEMO_PASSWORDS: Record<string, string> = {
  'admin@recommender.local': 'AdminPass!2026',
  'analyst@recommender.local': 'AnalystPass!2026',
  'viewer@recommender.local': 'ViewerPass!2026',
};

export const OAuthAuthorizePage: React.FC = () => {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();

  const clientId = searchParams.get('client_id') || 'agentic-recommender-spa';
  const redirectUri = searchParams.get('redirect_uri') || `${window.location.origin}/oauth/callback`;
  const scopeParam = searchParams.get('scope') || 'openid profile email read:products run:recommend';
  const state = searchParams.get('state') || '';
  const codeChallenge = searchParams.get('code_challenge') || '';
  const codeChallengeMethod = searchParams.get('code_challenge_method') || 'S256';
  const loginHint = searchParams.get('login_hint') || 'analyst@recommender.local';

  const [meta, setMeta] = useState<AuthorizeMeta | null>(null);
  const [email, setEmail] = useState(loginHint);
  const [password, setPassword] = useState(DEMO_PASSWORDS[loginHint] || '');
  const [selectedScopes, setSelectedScopes] = useState<string[]>(() =>
    scopeParam.split(' ').map((s) => s.trim()).filter(Boolean),
  );
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    const query = new URLSearchParams({
      response_type: 'code',
      client_id: clientId,
      redirect_uri: redirectUri,
      scope: scopeParam,
      state,
      code_challenge: codeChallenge,
      code_challenge_method: codeChallengeMethod,
      provider: 'local',
    });

    fetch(`/api/auth/oauth/authorize?${query.toString()}`)
      .then(async (res) => {
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || 'Invalid OAuth 2.0 authorization request');
        setMeta(data as AuthorizeMeta);
      })
      .catch((err) => {
        setError(err instanceof Error ? err.message : 'Unable to initialize OAuth consent');
      });
  }, [clientId, codeChallenge, codeChallengeMethod, redirectUri, scopeParam, state]);

  const toggleScope = (scope: string) => {
    setSelectedScopes((prev) =>
      prev.includes(scope) ? prev.filter((s) => s !== scope) : [...prev, scope],
    );
  };

  const handleDecision = async (approved: boolean) => {
    setSubmitting(true);
    setError(null);
    try {
      const res = await fetch('/api/auth/oauth/authorize/decision', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          email,
          password,
          client_id: clientId,
          redirect_uri: redirectUri,
          scope: selectedScopes.join(' '),
          state,
          code_challenge: codeChallenge,
          code_challenge_method: codeChallengeMethod,
          approved,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        const msg = data?.detail?.message || data?.detail || 'Authentication failed';
        throw new Error(typeof msg === 'string' ? msg : 'Authentication failed');
      }

      const redirectUrl = new URL(data.redirect_url);
      navigate(`${redirectUrl.pathname}${redirectUrl.search}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Consent decision failed');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="container-narrow stack-lg">
      <header>
        <h1>OAuth 2.0 Consent &amp; Authorization</h1>
        <DiamondRule />
        <p className="intro">
          Review the requesting OAuth client, authenticate your identity, and authorize the permissions granted to this session.
        </p>
      </header>

      {error && <div className="status-callout error">{error}</div>}

      <div className="tool-panel stack-md">
        <div className="gold-callout stack-sm">
          <div className="row-between">
            <span className="italic-label">Client Verification</span>
            <span className="tag tag-gold">PKCE {codeChallengeMethod}</span>
          </div>
          <div className="small">
            <strong>Application:</strong> {meta?.client.client_name || clientId} (
            <span className="mono">{clientId}</span>)
          </div>
          <div className="small">
            <strong>Redirect URI:</strong> <span className="mono">{redirectUri}</span>
          </div>
          <div className="small">
            <strong>Code Challenge:</strong>{' '}
            <span className="mono">{codeChallenge ? `${codeChallenge.slice(0, 24)}...` : 'missing'}</span>
          </div>
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            void handleDecision(true);
          }}
          className="stack-md"
        >
          <div className="grid-2">
            <div>
              <label className="field-label" htmlFor="oauthEmail">
                Account Email
              </label>
              <input
                id="oauthEmail"
                className="input"
                type="email"
                required
                value={email}
                onChange={(e) => {
                  const next = e.target.value;
                  setEmail(next);
                  if (DEMO_PASSWORDS[next]) {
                    setPassword(DEMO_PASSWORDS[next]);
                  }
                }}
              />
            </div>
            <div>
              <label className="field-label" htmlFor="oauthPassword">
                Password
              </label>
              <input
                id="oauthPassword"
                className="input"
                type="password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </div>
          </div>

          <div style={{ borderTop: '1px solid var(--rule)', paddingTop: 16 }}>
            <div className="row-between" style={{ marginBottom: 10 }}>
              <span className="field-label" style={{ margin: 0 }}>
                <CheckSquare size={14} style={{ verticalAlign: 'text-bottom', marginRight: 5 }} />
                Requested OAuth 2.0 Scopes
              </span>
              <span className="small">Server narrows scopes to your assigned RBAC role</span>
            </div>

            <div className="grid-2" style={{ gap: 10 }}>
              {(meta?.requested_scopes || []).map((item) => {
                const checked = selectedScopes.includes(item.scope);
                return (
                  <label
                    key={item.scope}
                    style={{
                      display: 'flex',
                      alignItems: 'flex-start',
                      gap: 10,
                      padding: '10px 12px',
                      border: '1px solid var(--rule)',
                      background: checked ? 'var(--gold-wash)' : 'var(--bg)',
                      cursor: 'pointer',
                    }}
                  >
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => toggleScope(item.scope)}
                      style={{ marginTop: 3 }}
                    />
                    <div>
                      <div className="mono" style={{ fontWeight: 600, fontSize: '0.8rem' }}>
                        {item.scope}
                      </div>
                      <div className="small" style={{ fontSize: '0.78rem', lineHeight: 1.35 }}>
                        {item.description}
                      </div>
                    </div>
                  </label>
                );
              })}
            </div>
          </div>

          <div className="row-between" style={{ borderTop: '1px solid var(--rule)', paddingTop: 18 }}>
            <button
              type="button"
              disabled={submitting}
              onClick={() => void handleDecision(false)}
            >
              <Lock size={14} /> Deny Access
            </button>
            <button type="submit" className="btn-primary" disabled={submitting || !codeChallenge}>
              <ShieldCheck size={15} /> Approve &amp; Issue Authorization Code
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
