import React, { useEffect, useState } from 'react';
import { KeyRound, RefreshCw, Shield, Users } from 'lucide-react';
import { apiFetch, ApiError } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { DiamondRule } from '../components/DiamondRule';
import type { OAuthSessionInfo, UserPublic, UserRole } from '../types/api';

export const AccessPage: React.FC = () => {
  const { user, scopes, decodedClaims, hasScope, refreshSession, logout } = useAuth();
  const isAdmin = hasScope('admin:users');

  const [sessions, setSessions] = useState<OAuthSessionInfo[]>([]);
  const [users, setUsers] = useState<UserPublic[]>([]);
  const [discovery, setDiscovery] = useState<Record<string, unknown> | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadConsole = async () => {
    setErrorMsg(null);
    try {
      const [sessData, discData] = await Promise.all([
        apiFetch<{ sessions: OAuthSessionInfo[] }>('/api/auth/sessions'),
        apiFetch<Record<string, unknown>>('/api/auth/.well-known/openid-configuration'),
      ]);
      setSessions(sessData.sessions || []);
      setDiscovery(discData);

      if (isAdmin) {
        const userList = await apiFetch<UserPublic[]>('/api/auth/users');
        setUsers(userList);
      }
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : 'Failed to load access telemetry');
    }
  };

  useEffect(() => {
    void loadConsole();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isAdmin]);

  const handleRoleUpdate = async (userId: string, role: UserRole) => {
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const updated = await apiFetch<UserPublic>(`/api/auth/users/${encodeURIComponent(userId)}/role`, {
        method: 'PATCH',
        body: JSON.stringify({ role }),
      });
      setUsers((prev) => prev.map((u) => (u.id === userId ? updated : u)));
      setStatusMsg(`Updated ${updated.email} role to ${updated.role}. Next token refresh will reflect updated scopes.`);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : 'Role update failed');
    }
  };

  return (
    <div className="stack-lg">
      <header className="row-between" style={{ alignItems: 'flex-end' }}>
        <div>
          <h1>OAuth 2.0 Tokens &amp; RBAC Authorization</h1>
          <p className="intro" style={{ marginBottom: 0 }}>
            Inspect your active JWT claims, granted OAuth scopes, active sessions, OIDC discovery metadata, and user role permissions.
          </p>
        </div>
        <div className="row-wrap">
          <button type="button" onClick={() => void refreshSession().then(() => loadConsole())}>
            <RefreshCw size={14} /> Rotate Refresh Token
          </button>
          <button type="button" className="btn-primary" onClick={() => void logout()}>
            Revoke &amp; Sign Out
          </button>
        </div>
      </header>
      <DiamondRule />

      {statusMsg && <div className="status-callout success">{statusMsg}</div>}
      {errorMsg && <div className="status-callout error">{errorMsg}</div>}

      <div className="grid-2">
        <section className="tool-panel stack-md">
          <div className="row-between">
            <div>
              <div className="italic-label">Authenticated Principal</div>
              <h2 style={{ marginBottom: 0 }}>{user?.name}</h2>
            </div>
            <span className="tag tag-gold">
              <Shield size={12} /> {user?.role.toUpperCase()}
            </span>
          </div>

          <div className="small">
            <strong>Email:</strong> {user?.email} · <strong>Provider:</strong>{' '}
            <span className="mono">{user?.provider}</span>
          </div>

          <div className="gold-callout stack-sm">
            <div className="italic-label">Granted OAuth 2.0 Scopes ({scopes.length})</div>
            <div className="row-wrap">
              {scopes.map((s) => (
                <span key={s} className="tag mono">
                  {s}
                </span>
              ))}
            </div>
          </div>
        </section>

        <section className="tool-panel stack-sm">
          <div className="row-between">
            <div>
              <div className="italic-label">RFC 7519 Access Token</div>
              <h2 style={{ marginBottom: 0 }}>Decoded JWT Claims</h2>
            </div>
            <KeyRound size={18} color="var(--gold)" />
          </div>
          <pre
            className="mono"
            style={{
              background: 'var(--bg)',
              border: '1px solid var(--rule)',
              padding: 12,
              margin: 0,
              fontSize: '0.76rem',
              overflowX: 'auto',
            }}
          >
            {JSON.stringify(decodedClaims, null, 2)}
          </pre>
        </section>
      </div>

      {isAdmin && (
        <section className="stack-md">
          <div className="row-wrap">
            <Users size={18} color="var(--gold)" />
            <h2 style={{ margin: 0 }}>RBAC User Directory (Admin Scope)</h2>
          </div>
          <div className="table-wrap">
            <table className="editorial-table">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Email</th>
                  <th>Provider</th>
                  <th>Assigned Role</th>
                  <th>Change Role</th>
                </tr>
              </thead>
              <tbody>
                {users.map((u) => (
                  <tr key={u.id}>
                    <td>
                      <strong>{u.name}</strong>
                    </td>
                    <td className="mono">{u.email}</td>
                    <td className="mono">{u.provider}</td>
                    <td>
                      <span className="tag tag-gold">{u.role}</span>
                    </td>
                    <td>
                      <select
                        className="select"
                        style={{ maxWidth: 160, padding: '6px 10px' }}
                        value={u.role}
                        onChange={(e) => void handleRoleUpdate(u.id, e.target.value as UserRole)}
                      >
                        <option value="viewer">viewer</option>
                        <option value="analyst">analyst</option>
                        <option value="admin">admin</option>
                      </select>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <section className="stack-md">
        <h2 style={{ margin: 0 }}>OAuth 2.0 Session Ledger</h2>
        <div className="table-wrap">
          <table className="editorial-table tabular">
            <thead>
              <tr>
                <th>Session ID</th>
                <th>User</th>
                <th>Role</th>
                <th>Client</th>
                <th>Expires</th>
                <th>State</th>
              </tr>
            </thead>
            <tbody>
              {sessions.map((s) => (
                <tr key={s.session_id}>
                  <td className="mono">{s.session_id}</td>
                  <td className="mono">{s.user_email}</td>
                  <td>
                    <span className="tag tag-gold">{s.role}</span>
                  </td>
                  <td className="mono">{s.client_id}</td>
                  <td className="mono">{new Date(s.expires_at).toLocaleTimeString()}</td>
                  <td>
                    <span className={`tag ${s.active ? 'tag-success' : 'tag-error'}`}>
                      {s.revoked ? 'Revoked' : s.active ? 'Active' : 'Expired'}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {discovery && (
        <section className="tool-panel stack-sm">
          <div className="italic-label">OpenID / OAuth 2.0 Discovery (/.well-known/openid-configuration)</div>
          <pre
            className="mono"
            style={{
              background: 'var(--bg)',
              border: '1px solid var(--rule)',
              padding: 12,
              margin: 0,
              fontSize: '0.75rem',
              overflowX: 'auto',
            }}
          >
            {JSON.stringify(discovery, null, 2)}
          </pre>
        </section>
      )}
    </div>
  );
};
