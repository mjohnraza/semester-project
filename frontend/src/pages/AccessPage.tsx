import React, { useEffect, useState } from 'react';
import { RefreshCw, Shield, Users } from 'lucide-react';
import { apiFetch, ApiError } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { DiamondRule } from '../components/DiamondRule';
import type { UserPublic, UserRole } from '../types/api';

export const AccessPage: React.FC = () => {
  const { user, hasScope, refreshSession, logout } = useAuth();
  const isAdmin = hasScope('admin:users');

  const [users, setUsers] = useState<UserPublic[]>([]);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadConsole = async () => {
    setErrorMsg(null);
    try {
      if (isAdmin) {
        const userList = await apiFetch<UserPublic[]>('/api/auth/users');
        setUsers(userList);
      }
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : 'Failed to load role permissions');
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
          <h1>Role Permissions</h1>
          <p className="intro" style={{ marginBottom: 0 }}>
            Review and manage the roles assigned to accounts in this workspace.
          </p>
        </div>
        <div className="row-wrap">
          <button type="button" onClick={() => void refreshSession().then(() => loadConsole())}>
            <RefreshCw size={14} /> Refresh Session
          </button>
          <button type="button" className="btn-primary" onClick={() => void logout()}>
            Revoke &amp; Sign Out
          </button>
        </div>
      </header>
      <DiamondRule />

      {statusMsg && <div className="status-callout success">{statusMsg}</div>}
      {errorMsg && <div className="status-callout error">{errorMsg}</div>}

      {isAdmin ? (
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
      ) : (
        /* ── Non-admin: Your Profile ───────────────────────────────────── */
        <section className="stack-md">
          <div className="row-wrap">
            <Shield size={18} color="var(--gold)" />
            <h2 style={{ margin: 0 }}>Your Profile</h2>
          </div>

          {user ? (
            <div className="tool-panel stack-md" style={{ maxWidth: 560 }}>
              {/* Avatar + name */}
              <div className="row-wrap" style={{ gap: 14, alignItems: 'center' }}>
                <div
                  style={{
                    width: 52,
                    height: 52,
                    borderRadius: '50%',
                    background: 'var(--gold)',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    fontWeight: 700,
                    fontSize: '1.4rem',
                    color: '#fff',
                    flexShrink: 0,
                  }}
                >
                  {(user.name || user.email || '?')[0].toUpperCase()}
                </div>
                <div>
                  <div style={{ fontWeight: 700, fontSize: '1.05rem' }}>{user.name || '—'}</div>
                  <div className="mono small" style={{ opacity: 0.7 }}>{user.email}</div>
                </div>
              </div>

              <DiamondRule />

              {/* Detail rows */}
              <dl style={{ display: 'grid', gridTemplateColumns: '140px 1fr', rowGap: 10, margin: 0 }}>
                <dt className="small" style={{ opacity: 0.6, alignSelf: 'center' }}>Role</dt>
                <dd style={{ margin: 0 }}>
                  <span className="tag tag-gold" style={{ textTransform: 'capitalize' }}>{user.role}</span>
                </dd>

                <dt className="small" style={{ opacity: 0.6, alignSelf: 'center' }}>Provider</dt>
                <dd className="mono small" style={{ margin: 0 }}>
                  {user.provider === 'google' ? '🔵 Google' : user.provider === 'github' ? '⚫ GitHub' : '📧 Email'}
                </dd>

                <dt className="small" style={{ opacity: 0.6, alignSelf: 'flex-start', paddingTop: 2 }}>Scopes</dt>
                <dd style={{ margin: 0, display: 'flex', flexWrap: 'wrap', gap: 4 }}>
                  {(user.scopes ?? []).map((s) => (
                    <span key={s} className="tag" style={{ fontSize: '0.72rem', fontFamily: 'var(--font-mono)' }}>{s}</span>
                  ))}
                </dd>
              </dl>

              <DiamondRule />

              <p className="small" style={{ opacity: 0.65, margin: 0 }}>
                Role permissions for this workspace are managed by an administrator.
                Contact your admin to request elevated access.
              </p>
            </div>
          ) : (
            <div className="tool-panel">
              <p className="small" style={{ margin: 0 }}>Not signed in.</p>
            </div>
          )}
        </section>
      )}
    </div>
  );
};
