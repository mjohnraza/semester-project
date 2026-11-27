import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { useAuth0 } from '@auth0/auth0-react';
import { apiFetch, registerTokenAccessor } from '../api/client';
import {
  clearPendingPkce,
  createS256CodeChallenge,
  generateRandomToken,
  readPendingPkce,
  storePendingPkce,
} from './pkce';
import type { OAuthTokenResponse, UserPublic, UserRole } from '../types/api';

const SESSION_STORAGE_KEY = 'agentic_recommender_oauth_session';
export const DEFAULT_CLIENT_ID = 'agentic-recommender-spa';
export const DEFAULT_SCOPES = [
  'openid',
  'profile',
  'email',
  'offline_access',
  'read:products',
  'write:saved',
  'run:recommend',
  'read:evaluate',
  'read:audit',
  'write:crawl',
  'admin:lora',
  'admin:users',
].join(' ');

interface StoredSession {
  accessToken: string;
  refreshToken: string | null;
  idToken: string | null;
  expiresAt: number; // unix epoch ms
  scopes: string[];
  user: UserPublic;
}

export interface DecodedJwtClaims {
  header: Record<string, unknown>;
  payload: Record<string, unknown>;
}

interface AuthContextValue {
  user: UserPublic | null;
  accessToken: string | null;
  refreshToken: string | null;
  idToken: string | null;
  scopes: string[];
  expiresAt: number | null;
  secondsRemaining: number;
  isAuthenticated: boolean;
  isLoading: boolean;
  auth0Enabled: boolean;
  decodedClaims: DecodedJwtClaims | null;
  hasScope: (scope: string) => boolean;
  hasRole: (...roles: UserRole[]) => boolean;
  startOAuthFlow: (options?: {
    provider?: 'local' | 'google' | 'github';
    scopes?: string;
    returnTo?: string;
  }) => Promise<string>;
  loginWithAuth0: (options?: { connection?: 'google-oauth2'; screenHint?: 'signup' }) => Promise<void>;
  loginWithEmail: (email: string, password: string) => Promise<OAuthTokenResponse>;
  verifyEmailCode: (email: string, code: string) => Promise<OAuthTokenResponse>;
  completeOAuthCallback: (code: string, state: string) => Promise<OAuthTokenResponse>;
  refreshSession: () => Promise<OAuthTokenResponse | null>;
  applyTokenResponse: (resp: OAuthTokenResponse) => void;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

function decodeJwtUnverified(token: string): DecodedJwtClaims | null {
  try {
    const parts = token.split('.');
    if (parts.length !== 3) return null;
    const decodePart = (segment: string) => {
      const padded = segment.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - (segment.length % 4)) % 4);
      return JSON.parse(atob(padded)) as Record<string, unknown>;
    };
    return {
      header: decodePart(parts[0]),
      payload: decodePart(parts[1]),
    };
  } catch {
    return null;
  }
}

function loadStoredSession(): StoredSession | null {
  try {
    const raw = localStorage.getItem(SESSION_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as StoredSession;
    if (!parsed.accessToken || !parsed.user) return null;
    return parsed;
  } catch {
    return null;
  }
}

interface Auth0BridgeProps {
  enabled: boolean;
  hasAudience: boolean;
  isLoading: boolean;
  isAuthenticated: boolean;
  user?: { email?: string; name?: string; sub?: string; email_verified?: boolean };
  getAccessTokenSilently: () => Promise<string | undefined>;
  getIdTokenClaims: () => Promise<{ __raw?: string } | undefined>;
  loginWithRedirect: (opts?: Record<string, unknown>) => Promise<void>;
  logout: (opts?: Record<string, unknown>) => Promise<void>;
}

const AuthProviderInner: React.FC<{
  children: React.ReactNode;
  auth0Bridge: Auth0BridgeProps | null;
}> = ({ children, auth0Bridge }) => {
  const [session, setSession] = useState<StoredSession | null>(() => loadStoredSession());
  const [authSyncDone, setAuthSyncDone] = useState<boolean>(false);
  const [secondsRemaining, setSecondsRemaining] = useState<number>(() => {
    const initial = loadStoredSession();
    if (!initial) return 0;
    return Math.max(0, Math.floor((initial.expiresAt - Date.now()) / 1000));
  });

  const refreshInFlight = useRef<Promise<OAuthTokenResponse | null> | null>(null);
  const sessionRef = useRef<StoredSession | null>(session);
  sessionRef.current = session;

  const persistSession = useCallback((next: StoredSession | null) => {
    setSession(next);
    sessionRef.current = next;
    if (next) {
      localStorage.setItem(SESSION_STORAGE_KEY, JSON.stringify(next));
      setSecondsRemaining(Math.max(0, Math.floor((next.expiresAt - Date.now()) / 1000)));
    } else {
      localStorage.removeItem(SESSION_STORAGE_KEY);
      setSecondsRemaining(0);
    }
  }, []);

  const applyTokenResponse = useCallback(
    (resp: OAuthTokenResponse) => {
      const scopes = resp.scope
        .split(' ')
        .map((s) => s.trim())
        .filter(Boolean);
      persistSession({
        accessToken: resp.access_token,
        refreshToken: resp.refresh_token || null,
        idToken: resp.id_token || null,
        expiresAt: Date.now() + resp.expires_in * 1000,
        scopes,
        user: resp.user,
      });
    },
    [persistSession],
  );

  const refreshSession = useCallback(async (): Promise<OAuthTokenResponse | null> => {
    if (refreshInFlight.current) {
      return refreshInFlight.current;
    }
    const current = sessionRef.current;
    if (!current?.refreshToken) {
      return null;
    }

    const promise = (async () => {
      try {
        const res = await fetch('/api/auth/oauth/token', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            grant_type: 'refresh_token',
            client_id: DEFAULT_CLIENT_ID,
            refresh_token: current.refreshToken,
          }),
        });
        if (!res.ok) {
          persistSession(null);
          return null;
        }
        const data = (await res.json()) as OAuthTokenResponse;
        applyTokenResponse(data);
        return data;
      } catch {
        return null;
      } finally {
        refreshInFlight.current = null;
      }
    })();

    refreshInFlight.current = promise;
    return promise;
  }, [applyTokenResponse, persistSession]);

  // Register token accessor for API client
  useEffect(() => {
    registerTokenAccessor({
      getAccessToken: () => sessionRef.current?.accessToken ?? null,
      refreshAccessToken: refreshSession,
    });
  }, [refreshSession]);

  // Live session token countdown timer (1-second interval, honoring index.html timer instrument)
  useEffect(() => {
    if (!session) {
      setSecondsRemaining(0);
      return;
    }
    const update = () => {
      const remaining = Math.max(0, Math.floor((session.expiresAt - Date.now()) / 1000));
      setSecondsRemaining(remaining);
    };
    update();
    const id = window.setInterval(update, 1000);
    return () => window.clearInterval(id);
  }, [session]);

  // Validate stored token with /api/auth/me on mount
  useEffect(() => {
    if (!session?.accessToken) return;
    apiFetch<{ role: UserRole; scopes: string[]; email: string; name: string; user_id: string }>('/api/auth/me')
      .then((me) => {
        setSession((prev) =>
          prev
            ? {
                ...prev,
                scopes: me.scopes,
                user: { ...prev.user, role: me.role, email: me.email, name: me.name, scopes: me.scopes },
              }
            : null,
        );
      })
      .catch(() => {
        persistSession(null);
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const startOAuthFlow = useCallback(
    async (options?: { provider?: 'local' | 'google' | 'github'; scopes?: string; returnTo?: string }) => {
      const provider = options?.provider ?? 'local';
      const requestedScopes = options?.scopes ?? DEFAULT_SCOPES;
      const returnTo = options?.returnTo ?? '/';
      const redirectUri = `${window.location.origin}/oauth/callback`;
      const state = generateRandomToken(18);
      const codeVerifier = generateRandomToken(48);
      const codeChallenge = await createS256CodeChallenge(codeVerifier);

      storePendingPkce({
        state,
        codeVerifier,
        codeChallenge,
        redirectUri,
        clientId: DEFAULT_CLIENT_ID,
        provider,
        requestedScopes,
        returnTo,
      });

      const params = new URLSearchParams({
        response_type: 'code',
        client_id: DEFAULT_CLIENT_ID,
        redirect_uri: redirectUri,
        scope: requestedScopes,
        state,
        code_challenge: codeChallenge,
        code_challenge_method: 'S256',
        provider,
      });

      if (provider === 'google' || provider === 'github') {
        return `/api/auth/oauth/authorize?${params.toString()}`;
      }
      return `/oauth/authorize?${params.toString()}`;
    },
    [],
  );

  const loginWithEmail = useCallback(
    async (email: string, password: string): Promise<OAuthTokenResponse> => {
      const res = await fetch('/api/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email, password }),
      });
      const data = await res.json();
      if (!res.ok) {
        const msg = data?.detail?.message || data?.detail || 'Invalid email or password';
        throw new Error(typeof msg === 'string' ? msg : 'Invalid email or password');
      }
      const tokenData = data as OAuthTokenResponse;
      applyTokenResponse(tokenData);
      return tokenData;
    },
    [applyTokenResponse],
  );

  const verifyEmailCode = useCallback(
    async (email: string, code: string): Promise<OAuthTokenResponse> => {
      const res = await fetch('/api/auth/verify-email', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email, code }),
      });
      const data = await res.json();
      if (!res.ok) {
        const msg = data?.detail?.message || data?.detail || 'Verification failed';
        throw new Error(typeof msg === 'string' ? msg : 'Verification failed');
      }
      const tokenData = data as OAuthTokenResponse;
      applyTokenResponse(tokenData);
      return tokenData;
    },
    [applyTokenResponse],
  );

  const completeOAuthCallback = useCallback(
    async (code: string, state: string): Promise<OAuthTokenResponse> => {
      const pending = readPendingPkce();
      const isExternal = state.startsWith('google:') || state.startsWith('github:');
      const provider = state.startsWith('google:')
        ? 'google'
        : state.startsWith('github:')
          ? 'github'
          : pending?.provider || 'local';

      const expectedState = pending?.state || '';
      const cleanState = isExternal ? state.split(':', 2)[1] : state;

      if (!pending || cleanState !== expectedState) {
        throw new Error('OAuth 2.0 state verification failed (CSRF protection). Please restart sign-in.');
      }

      const res = await fetch('/api/auth/oauth/token', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          grant_type: 'authorization_code',
          client_id: pending.clientId,
          redirect_uri: pending.redirectUri,
          code,
          code_verifier: pending.codeVerifier,
          provider,
        }),
      });

      if (!res.ok) {
        const errBody = await res.json().catch(() => null);
        const msg =
          errBody?.detail?.error_description || errBody?.detail || 'OAuth 2.0 token exchange failed';
        throw new Error(typeof msg === 'string' ? msg : 'OAuth 2.0 token exchange failed');
      }

      const tokenData = (await res.json()) as OAuthTokenResponse;
      applyTokenResponse(tokenData);
      clearPendingPkce();
      return tokenData;
    },
    [applyTokenResponse],
  );

  const logout = useCallback(async () => {
    const current = sessionRef.current;
    if (current?.accessToken) {
      try {
        await fetch('/api/auth/oauth/revoke', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${current.accessToken}`,
          },
          body: JSON.stringify({
            token: current.accessToken,
            refresh_token: current.refreshToken,
          }),
        });
      } catch {
        // Proceed with local clear even if server unreachable
      }
    }
    persistSession(null);
  }, [persistSession]);

  const hasScope = useCallback(
    (scope: string) => {
      return Boolean(session?.scopes.includes(scope));
    },
    [session],
  );

  const hasRole = useCallback(
    (...roles: UserRole[]) => {
      return Boolean(session?.user && roles.includes(session.user.role));
    },
    [session],
  );

  // Sync Auth0 Universal Login session into app session & Bearer token
  useEffect(() => {
    if (!auth0Bridge?.enabled || auth0Bridge.isLoading) return;
    if (!auth0Bridge.isAuthenticated) {
      setAuthSyncDone(true);
      return;
    }
    let cancelled = false;
    setAuthSyncDone(false);
    (async () => {
      try {
        let token = '';
        if (auth0Bridge.hasAudience) {
          token = (await auth0Bridge.getAccessTokenSilently()) || '';
        } else {
          const claims = await auth0Bridge.getIdTokenClaims();
          token = claims?.__raw || '';
        }
        if (!token || cancelled) return;

        const meRes = await fetch('/api/auth/me', {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (!meRes.ok || cancelled) return;
        const me = (await meRes.json()) as {
          user_id: string;
          email: string;
          name: string;
          role: UserRole;
          provider: string;
          email_verified: boolean;
          scopes: string[];
          expires_at: number;
        };
        persistSession({
          accessToken: token,
          refreshToken: null,
          idToken: null,
          expiresAt: (me.expires_at || Math.floor(Date.now() / 1000) + 3600) * 1000,
          scopes: me.scopes,
          user: {
            id: me.user_id,
            email: me.email,
            name: me.name,
            role: me.role,
            provider: me.provider,
            email_verified: me.email_verified,
            scopes: me.scopes,
            disabled: false,
            created_at: new Date().toISOString(),
          },
        });
      } catch {
        // Ignore transient token sync errors
      } finally {
        if (!cancelled) {
          setAuthSyncDone(true);
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [auth0Bridge, persistSession]);

  const loginWithAuth0 = useCallback(
    async (options?: { connection?: 'google-oauth2'; screenHint?: 'signup' }) => {
      if (!auth0Bridge?.enabled) return;
      const authorizationParams: Record<string, string> = {};
      if (options?.connection) authorizationParams.connection = options.connection;
      if (options?.screenHint) authorizationParams.screen_hint = options.screenHint;
      await auth0Bridge.loginWithRedirect({
        authorizationParams: Object.keys(authorizationParams).length > 0 ? authorizationParams : undefined,
      });
    },
    [auth0Bridge],
  );

  const decodedClaims = useMemo(() => {
    return session?.accessToken ? decodeJwtUnverified(session.accessToken) : null;
  }, [session?.accessToken]);

  const handleLogout = useCallback(async () => {
    await logout();
    if (auth0Bridge?.enabled && auth0Bridge.isAuthenticated) {
      await auth0Bridge.logout({ logoutParams: { returnTo: window.location.origin } });
    }
  }, [auth0Bridge, logout]);

  const value: AuthContextValue = {
    user: session?.user ?? null,
    accessToken: session?.accessToken ?? null,
    refreshToken: session?.refreshToken ?? null,
    idToken: session?.idToken ?? null,
    scopes: session?.scopes ?? [],
    expiresAt: session?.expiresAt ?? null,
    secondsRemaining,
    isAuthenticated: Boolean(session?.accessToken && session?.user),
    isLoading: Boolean(auth0Bridge?.enabled && (auth0Bridge.isLoading || (auth0Bridge.isAuthenticated && !session?.user && !authSyncDone))),
    auth0Enabled: Boolean(auth0Bridge?.enabled),
    decodedClaims,
    hasScope,
    hasRole,
    startOAuthFlow,
    loginWithAuth0,
    loginWithEmail,
    verifyEmailCode,
    completeOAuthCallback,
    refreshSession,
    applyTokenResponse,
    logout: handleLogout,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
};

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <AuthProviderInner auth0Bridge={null}>{children}</AuthProviderInner>
);

export const Auth0EnabledProvider: React.FC<{ children: React.ReactNode; hasAudience: boolean }> = ({
  children,
  hasAudience,
}) => {
  const {
    isLoading,
    isAuthenticated,
    user,
    getAccessTokenSilently,
    getIdTokenClaims,
    loginWithRedirect,
    logout,
  } = useAuth0();

  const bridge = useMemo<Auth0BridgeProps>(
    () => ({
      enabled: true,
      hasAudience,
      isLoading,
      isAuthenticated,
      user,
      getAccessTokenSilently: () => getAccessTokenSilently(),
      getIdTokenClaims,
      loginWithRedirect,
      logout,
    }),
    [hasAudience, isLoading, isAuthenticated, user, getAccessTokenSilently, getIdTokenClaims, loginWithRedirect, logout],
  );

  return <AuthProviderInner auth0Bridge={bridge}>{children}</AuthProviderInner>;
};

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth must be used inside AuthProvider');
  }
  return ctx;
}
