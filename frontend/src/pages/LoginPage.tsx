import React, { useEffect, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { CheckCircle2, MailCheck } from 'lucide-react';
import { useAuth } from '../auth/AuthContext';
import { DiamondRule } from '../components/DiamondRule';
import type { OAuthProviderInfo, OAuthProvidersResponse, RegisterResponse } from '../types/api';

const GoogleMark: React.FC = () => (
  <svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true">
    <path
      fill="#4285F4"
      d="M23.745 12.27c0-.7-.06-1.4-.19-2.07H12v4.51h6.6c-.29 1.52-1.14 2.82-2.4 3.68v3.05h3.88c2.27-2.09 3.665-5.17 3.665-9.17Z"
    />
    <path
      fill="#34A853"
      d="M12 24c3.3 0 6.08-1.09 8.11-2.96l-3.88-3.05c-1.08.72-2.46 1.16-4.23 1.16-3.26 0-6.02-2.2-7-5.16H1.01v3.14C3.05 21.18 7.21 24 12 24Z"
    />
    <path
      fill="#FBBC05"
      d="M5 13.99c-.25-.72-.39-1.49-.39-2.29s.14-1.57.39-2.29V6.27H1.01A11.97 11.97 0 0 0 0 11.7c0 1.93.46 3.76 1.01 5.43l3.99-3.14Z"
    />
    <path
      fill="#EA4335"
      d="M12 4.75c1.8 0 3.41.62 4.68 1.84l3.51-3.51C18.07 1.19 15.3 0 12 0 7.21 0 3.05 2.82 1.01 6.27l3.99 3.14c.98-2.96 3.74-5.16 7-5.16Z"
    />
  </svg>
);

export const LoginPage: React.FC = () => {
  const { startOAuthFlow, loginWithAuth0, auth0Enabled, loginWithEmail, verifyEmailCode, isAuthenticated } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const returnTo = (location.state as { from?: string } | null)?.from || '/';

  const [googleProvider, setGoogleProvider] = useState<OAuthProviderInfo | null>(null);
  const [tab, setTab] = useState<'signin' | 'signup' | 'verify'>('signin');
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [verificationCode, setVerificationCode] = useState('');
  const [devPreviewCode, setDevPreviewCode] = useState<string | null>(null);

  const [notice, setNotice] = useState<{ kind: 'success' | 'error' | 'info'; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (isAuthenticated) {
      navigate(returnTo, { replace: true });
    }
  }, [isAuthenticated, navigate, returnTo]);

  useEffect(() => {
    fetch('/api/auth/oauth/providers')
      .then((r) => r.json())
      .then((data: OAuthProvidersResponse) => {
        const g = (data.providers || []).find((p) => p.id === 'google') || null;
        setGoogleProvider(g);
      })
      .catch(() => {});
  }, []);

  const handleGoogleSignIn = async () => {
    setNotice(null);
    if (auth0Enabled) {
      setBusy(true);
      await loginWithAuth0({ connection: 'google-oauth2' });
      return;
    }
    if (!googleProvider?.configured) {
      setNotice({
        kind: 'error',
        text: 'Google Sign-In is not configured yet. Set AUTH0_DOMAIN and AUTH0_CLIENT_ID in .env.',
      });
      return;
    }
    setBusy(true);
    try {
      const url = await startOAuthFlow({ provider: 'google', returnTo });
      window.location.href = url;
    } catch (err) {
      setNotice({ kind: 'error', text: err instanceof Error ? err.message : 'Unable to start Google sign in' });
      setBusy(false);
    }
  };

  const handleResendCode = async (targetEmail: string) => {
    try {
      const res = await fetch('/api/auth/resend-verification', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: targetEmail }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || 'Could not resend verification code');
      }
      if (data.dev_verification_code) {
        setDevPreviewCode(data.dev_verification_code as string);
      }
      setNotice({
        kind: 'info',
        text: data.message || `Sent a fresh verification code to ${targetEmail}.`,
      });
    } catch (err) {
      setNotice({ kind: 'error', text: err instanceof Error ? err.message : 'Failed to resend code' });
    }
  };

  const handleSignIn = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setNotice(null);
    try {
      await loginWithEmail(email, password);
      navigate(returnTo, { replace: true });
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Invalid email or password';
      if (msg.toLowerCase().includes('verify your email')) {
        await handleResendCode(email);
        setTab('verify');
      } else {
        setNotice({ kind: 'error', text: msg });
      }
    } finally {
      setBusy(false);
    }
  };

  const handleSignUp = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setNotice(null);
    setDevPreviewCode(null);
    try {
      const res = await fetch('/api/auth/register', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, email, password }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || 'Could not create account');
      }
      const reg = data as RegisterResponse;
      const targetEmail = reg.user?.email || email;
      setDevPreviewCode(reg.dev_verification_code || null);
      setNotice({
        kind: 'success',
        text:
          reg.delivery === 'smtp'
            ? `${reg.message || `We sent a 6-digit verification code to ${targetEmail}.`} Check your inbox to complete signup.`
            : `Account created for ${targetEmail}. Enter the 6-digit verification code below to continue.`,
      });
      setTab('verify');
    } catch (err) {
      setNotice({ kind: 'error', text: err instanceof Error ? err.message : 'Sign up failed' });
    } finally {
      setBusy(false);
    }
  };

  const handleVerifyEmail = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setNotice(null);
    try {
      await verifyEmailCode(email, verificationCode);
      navigate(returnTo, { replace: true });
    } catch (err) {
      setNotice({ kind: 'error', text: err instanceof Error ? err.message : 'Verification failed' });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div style={{ maxWidth: 460, margin: '32px auto 0' }} className="stack-lg">
      <header style={{ textAlign: 'center' }}>
        <h1 style={{ marginBottom: 14 }}>Welcome</h1>
        <DiamondRule />
        <p className="intro" style={{ margin: '0 auto', fontSize: '1.02rem' }}>
          Sign in with Google or create an account to explore verified digital product recommendations.
        </p>
      </header>

      {notice && (
        <div className={`status-callout ${notice.kind === 'info' ? '' : notice.kind}`}>
          {notice.text}
        </div>
      )}

      <section className="tool-panel stack-md">
        {tab !== 'verify' && (
          <>
            <button
              type="button"
              onClick={() => void handleGoogleSignIn()}
              disabled={busy}
              style={{
                width: '100%',
                padding: '11px 16px',
                background: 'var(--surface)',
                border: '1px solid var(--rule)',
                fontWeight: 600,
                gap: 10,
              }}
            >
              <GoogleMark />
              {busy ? 'Redirecting to Google...' : 'Continue with Google'}
            </button>

            <div className="rule-orn" style={{ margin: '6px 0' }}>
              <span />
            </div>

            <div className="grid-2" style={{ gap: 8 }}>
              <button
                type="button"
                className={tab === 'signin' ? 'btn-primary' : ''}
                onClick={() => {
                  setTab('signin');
                  setNotice(null);
                }}
              >
                Sign In
              </button>
              <button
                type="button"
                className={tab === 'signup' ? 'btn-primary' : ''}
                onClick={() => {
                  setTab('signup');
                  setNotice(null);
                }}
              >
                Sign Up
              </button>
            </div>
          </>
        )}

        {tab === 'signin' && (
          <form onSubmit={handleSignIn} className="stack-md">
            <div>
              <label className="field-label" htmlFor="signinEmail">
                Email Address
              </label>
              <input
                id="signinEmail"
                className="input"
                type="email"
                required
                placeholder="name@example.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </div>

            <div>
              <label className="field-label" htmlFor="signinPassword">
                Password
              </label>
              <input
                id="signinPassword"
                className="input"
                type="password"
                required
                placeholder="Enter your password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </div>

            <button type="submit" className="btn-primary" style={{ width: '100%' }} disabled={busy}>
              {busy ? 'Signing in...' : 'Sign In'}
            </button>
          </form>
        )}

        {tab === 'signup' && (
          <form onSubmit={handleSignUp} className="stack-md">
            <div>
              <label className="field-label" htmlFor="signupName">
                Full Name
              </label>
              <input
                id="signupName"
                className="input"
                type="text"
                required
                placeholder="Your name"
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </div>

            <div>
              <label className="field-label" htmlFor="signupEmail">
                Email Address
              </label>
              <input
                id="signupEmail"
                className="input"
                type="email"
                required
                placeholder="name@example.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </div>

            <div>
              <label className="field-label" htmlFor="signupPassword">
                Password (min. 8 characters)
              </label>
              <input
                id="signupPassword"
                className="input"
                type="password"
                minLength={8}
                required
                placeholder="Create a password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </div>

            <button type="submit" className="btn-primary" style={{ width: '100%' }} disabled={busy}>
              {busy ? 'Creating account...' : 'Sign Up'}
            </button>
          </form>
        )}

        {tab === 'verify' && (
          <form onSubmit={handleVerifyEmail} className="stack-md">
            <div className="row-wrap">
              <MailCheck size={20} color="var(--gold)" />
              <h2 style={{ margin: 0 }}>Verify Your Email</h2>
            </div>

            <p className="small" style={{ margin: 0 }}>
              Enter the 6-digit verification code for <strong>{email}</strong>.
            </p>

            {devPreviewCode && (
              <div className="gold-callout">
                <div className="italic-label" style={{ marginBottom: 4 }}>
                  Verification Code
                </div>
                <div className="small">
                  Your 6-digit code is{' '}
                  <strong className="mono" style={{ fontSize: '1rem', color: 'var(--gold)' }}>
                    {devPreviewCode}
                  </strong>
                </div>
              </div>
            )}

            <div>
              <label className="field-label" htmlFor="verifyCodeInput">
                6-Digit Code
              </label>
              <input
                id="verifyCodeInput"
                className="input mono tabular"
                type="text"
                inputMode="numeric"
                maxLength={6}
                required
                placeholder="123456"
                value={verificationCode}
                onChange={(e) => setVerificationCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
              />
            </div>

            <button type="submit" className="btn-primary" style={{ width: '100%' }} disabled={busy}>
              <CheckCircle2 size={15} /> {busy ? 'Verifying...' : 'Verify & Sign In'}
            </button>

            <div className="row-between">
              <button type="button" className="btn-sm" onClick={() => void handleResendCode(email)}>
                Resend Code
              </button>
              <button
                type="button"
                className="btn-sm"
                onClick={() => {
                  setTab('signin');
                  setNotice(null);
                }}
              >
                Back to Sign In
              </button>
            </div>
          </form>
        )}
      </section>
    </div>
  );
};
