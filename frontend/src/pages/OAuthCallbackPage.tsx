import React, { useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import { clearPendingPkce, readPendingPkce } from '../auth/pkce';
import { DiamondRule } from '../components/DiamondRule';

export const OAuthCallbackPage: React.FC = () => {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { completeOAuthCallback } = useAuth();
  const [status, setStatus] = useState<'exchanging' | 'verified' | 'error'>('exchanging');
  const [errorMessage, setErrorMessage] = useState<string>('');
  const [grantedScopes, setGrantedScopes] = useState<string[]>([]);
  const executed = useRef(false);

  useEffect(() => {
    if (executed.current) return;
    executed.current = true;

    const oauthError = searchParams.get('error');
    const code = searchParams.get('code');
    const state = searchParams.get('state') || '';

    if (oauthError) {
      clearPendingPkce();
      setStatus('error');
      setErrorMessage(
        oauthError === 'access_denied'
          ? 'Authorization request was denied by the user.'
          : `OAuth 2.0 returned error: ${oauthError}`,
      );
      return;
    }

    if (!code) {
      setStatus('error');
      setErrorMessage('Missing authorization code in OAuth 2.0 callback URL.');
      return;
    }

    const pending = readPendingPkce();
    const returnTo = pending?.returnTo || '/';

    completeOAuthCallback(code, state)
      .then((tokens) => {
        setGrantedScopes(tokens.scope.split(' ').filter(Boolean));
        setStatus('verified');
        setTimeout(() => {
          navigate(returnTo, { replace: true });
        }, 700);
      })
      .catch((err) => {
        setStatus('error');
        setErrorMessage(err instanceof Error ? err.message : 'Token exchange failed');
      });
  }, [completeOAuthCallback, navigate, searchParams]);

  return (
    <div className="container-narrow stack-lg">
      <header>
        <h1>OAuth 2.0 Token Exchange</h1>
        <DiamondRule />
        <p className="intro">
          Exchanging single-use authorization code with PKCE verifier for signed JWT credentials.
        </p>
      </header>

      <div className="tool-panel stack-md">
        <div className="need">
          <div className="need-num">I</div>
          <h3>Anti-CSRF State Validation</h3>
          <p className="small">
            {status === 'error' ? 'Halted during callback inspection.' : 'Callback state parameter matched session transaction.'}
          </p>
        </div>

        <div className="need">
          <div className="need-num">II</div>
          <h3>PKCE S256 Proof Verification</h3>
          <p className="small">
            {status === 'exchanging' && 'Submitting code_verifier to /api/auth/oauth/token...'}
            {status === 'verified' && 'Server confirmed SHA-256(code_verifier) == code_challenge.'}
            {status === 'error' && errorMessage}
          </p>
        </div>

        <div className="need">
          <div className="need-num">III</div>
          <h3>JWT Bearer Session &amp; Scopes</h3>
          <p className="small">
            {status === 'verified' ? (
              <span className="mono">{grantedScopes.join(' · ')}</span>
            ) : (
              'Awaiting token payload...'
            )}
          </p>
        </div>

        <div className="card-dots">
          <span className="card-dot revealed" />
          <span className={`card-dot ${status === 'verified' ? 'revealed' : 'active'}`} />
          <span className={`card-dot ${status === 'verified' ? 'revealed' : ''}`} />
        </div>

        {status === 'error' && (
          <div className="row-wrap" style={{ paddingTop: 8 }}>
            <Link to="/login" className="btn btn-primary">
              Return to OAuth 2.0 Sign In
            </Link>
          </div>
        )}
      </div>
    </div>
  );
};
