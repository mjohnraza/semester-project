import React from 'react';
import { NavLink, useNavigate } from 'react-router-dom';
import { CheckCircle2, LogOut } from 'lucide-react';
import { useAuth } from '../auth/AuthContext';

const ROMAN = ['I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X'];

interface NavEntry {
  to: string;
  label: string;
  end?: boolean;
}

export const InstrumentBar: React.FC = () => {
  const { isAuthenticated, user, logout, hasScope } = useAuth();
  const navigate = useNavigate();

  const handleLogout = async () => {
    await logout();
    navigate('/login');
  };

  const links: NavEntry[] = [
    { to: '/', label: 'Studio', end: true },
    { to: '/vault', label: 'Vault' },
    { to: '/history', label: 'History' },
    { to: '/catalog', label: 'Catalog' },
  ];
  if (hasScope('read:products')) links.push({ to: '/appstore', label: 'App Store' });
  if (hasScope('read:evaluate')) links.push({ to: '/evaluate', label: 'Benchmark' });
  if (hasScope('read:audit')) links.push({ to: '/audit', label: 'Audit' });
  if (hasScope('admin:lora')) links.push({ to: '/admin-lab', label: 'Lab' });
  links.push({ to: '/access', label: 'Account' });

  return (
    <nav className="instrument-bar" aria-label="Primary Navigation">
      <div className="instrument-top">
        <NavLink to="/" end className="instrument-brand">
          <div className="brand-monogram">A</div>
          <div>
            <div className="brand-title">Agentic Recommender</div>
            <div className="brand-subtitle">Verified Digital Product Discovery</div>
          </div>
        </NavLink>

        <div className="instrument-session">
          {isAuthenticated && user ? (
            <>
              <div className="session-identity">
                <div className="session-name">{user.name}</div>
                <div className="session-meta">
                  <span className="session-badge">
                    <CheckCircle2 size={10} strokeWidth={2.4} />
                    {user.provider === 'google' ? 'Google Verified' : 'Verified'}
                  </span>
                </div>
              </div>
              <button
                type="button"
                className="session-signout"
                onClick={() => void handleLogout()}
                title="Sign out of this session"
              >
                <LogOut size={13} />
                Sign Out
              </button>
            </>
          ) : (
            <NavLink to="/login" className="btn btn-primary btn-sm">
              Sign In
            </NavLink>
          )}
        </div>
      </div>

      {isAuthenticated && (
        <div className="nav-links">
          {links.map((link, index) => (
            <NavLink
              key={link.to}
              to={link.to}
              end={link.end}
              className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`}
            >
              <span className="nav-num" aria-hidden="true">
                {ROMAN[index] ?? index + 1}.
              </span>
              {link.label}
            </NavLink>
          ))}
        </div>
      )}
    </nav>
  );
};
