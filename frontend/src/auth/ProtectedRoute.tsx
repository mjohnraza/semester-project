import React from 'react';
import { Link, Navigate, useLocation } from 'react-router-dom';
import { ShieldAlert } from 'lucide-react';
import { useAuth } from './AuthContext';
import { DiamondRule } from '../components/DiamondRule';

interface ProtectedRouteProps {
  children: React.ReactNode;
  requiredScopes?: string[];
}

export const ProtectedRoute: React.FC<ProtectedRouteProps> = ({ children, requiredScopes = [] }) => {
  const { isAuthenticated, isLoading, user, scopes, hasScope } = useAuth();
  const location = useLocation();

  if (isLoading) {
    return (
      <div className="container-narrow">
        <div className="tool-panel small" style={{ textAlign: 'center', marginTop: 40 }}>
          Completing authentication...
        </div>
      </div>
    );
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" state={{ from: location.pathname }} replace />;
  }

  const missingScopes = requiredScopes.filter((s) => !hasScope(s));
  if (missingScopes.length > 0) {
    return (
      <div className="container-narrow stack-md">
        <header>
          <h1>Insufficient OAuth 2.0 Scope</h1>
          <DiamondRule />
          <p className="intro">
            HTTP 403 Forbidden — Your authenticated session does not carry the authorization scopes required for this instrument.
          </p>
        </header>

        <div className="tool-panel stack-md">
          <div className="row-wrap">
            <ShieldAlert size={20} color="var(--status-error)" />
            <strong>Role: {user?.role}</strong>
            <span className="tag tag-error">Authorization Denied</span>
          </div>

          <div className="gold-callout">
            <div className="italic-label" style={{ marginBottom: 8 }}>
              Required vs. Granted Scopes
            </div>
            <p className="small">
              <strong>Missing Scope(s):</strong>{' '}
              <span className="mono">{missingScopes.join(', ')}</span>
            </p>
            <p className="small">
              <strong>Currently Granted:</strong>{' '}
              <span className="mono">{scopes.join(', ') || 'none'}</span>
            </p>
          </div>

          <div className="row-wrap">
            <Link to="/" className="btn btn-primary">
              Return to Studio
            </Link>
            <Link to="/access" className="btn">
              Inspect Token &amp; RBAC Console
            </Link>
          </div>
        </div>
      </div>
    );
  }

  return <>{children}</>;
};
