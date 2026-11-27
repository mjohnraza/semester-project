import React from 'react';
import { NavLink, useNavigate } from 'react-router-dom';
import { CheckCircle2, LogOut } from 'lucide-react';
import { useAuth } from '../auth/AuthContext';

export const InstrumentBar: React.FC = () => {
  const { isAuthenticated, user, logout } = useAuth();
  const navigate = useNavigate();

  const handleLogout = async () => {
    await logout();
    navigate('/login');
  };

  return (
    <nav className="instrument-bar" aria-label="Primary Navigation">
      <NavLink to="/" className="instrument-brand">
        <div className="brand-monogram">A</div>
        <div>
          <div className="brand-title">Agentic Recommender</div>
          <div className="brand-subtitle">Verified Digital Product Discovery</div>
        </div>
      </NavLink>

      {isAuthenticated && (
        <div className="nav-links">
          <NavLink to="/" end className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`}>
            <span className="nav-num">I.</span> Studio
          </NavLink>
          <NavLink to="/vault" className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`}>
            <span className="nav-num">II.</span> Vault
          </NavLink>
          <NavLink to="/history" className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`}>
            <span className="nav-num">III.</span> History
          </NavLink>
          <NavLink to="/catalog" className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`}>
            <span className="nav-num">IV.</span> Catalog
          </NavLink>
          <NavLink to="/evaluate" className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`}>
            <span className="nav-num">V.</span> Benchmark
          </NavLink>
          <NavLink to="/access" className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`}>
            <span className="nav-num">VI.</span> Account
          </NavLink>
        </div>
      )}

      <div className="instrument-session">
        {isAuthenticated && user ? (
          <>
            <div style={{ textAlign: 'right' }}>
              <div style={{ fontSize: '0.84rem', fontWeight: 600, lineHeight: 1.2 }}>{user.name}</div>
              <div className="row-wrap" style={{ gap: 6, justifyContent: 'flex-end', marginTop: 2 }}>
                <span className="tag tag-success" style={{ padding: '1px 7px', fontSize: '0.7rem' }}>
                  <CheckCircle2 size={10} /> {user.provider === 'google' ? 'Google Verified' : 'Verified'}
                </span>
              </div>
            </div>
            <button type="button" className="btn-primary btn-sm" onClick={() => void handleLogout()}>
              <LogOut size={13} /> Sign Out
            </button>
          </>
        ) : (
          <NavLink to="/login" className="btn btn-primary btn-sm">
            Sign In
          </NavLink>
        )}
      </div>
    </nav>
  );
};
