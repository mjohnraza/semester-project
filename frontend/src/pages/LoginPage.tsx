import React, { useEffect, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { CheckCircle2, MailCheck } from 'lucide-react';
import { useAuth } from '../auth/AuthContext';
import { DiamondRule } from '../components/DiamondRule';
import type { RegisterResponse } from '../types/api';

export const LoginPage: React.FC = () => {
  const { loginWithEmail, verifyEmailCode, isAuthenticated } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const returnTo = (location.state as { from?: string } | null)?.from || '/';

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
          Sign in or create an account with your email to explore verified digital product recommendations.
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
