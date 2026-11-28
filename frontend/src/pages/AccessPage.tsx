import React, { useEffect, useState } from 'react';
import { RefreshCw, Users } from 'lucide-react';
import { apiFetch, ApiError } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { DiamondRule } from '../components/DiamondRule';
import type { UserPublic, UserRole } from '../types/api';

export const AccessPage: React.FC = () => {
  const { hasScope, refreshSession, logout } = useAuth();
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
        <div className="tool-panel">
          <p className="small" style={{ margin: 0 }}>
            Role permissions for this workspace are managed by an administrator.
          </p>
        </div>
      )}
    </div>
  );
};
