import React, { useEffect, useState } from 'react';
import { NavLink, useLocation, useNavigate } from 'react-router-dom';
import {
  BarChart3,
  Bookmark,
  Eye,
  EyeOff,
  History,
  Menu,
  MessageSquare,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  Radar,
  Rocket,
  Sparkles,
  Sun,
  Wand2,
} from 'lucide-react';
import { apiFetch } from '../api/client';
import type { HistoryEntryRecord } from '../types/api';
import { ShinyHeart } from './ShinyHeart';

interface ClaudeMarkProps {
  size?: number;
}

export const ClaudeMark: React.FC<ClaudeMarkProps> = ({ size = 18 }) => (
  <svg
    width={size}
    height={size}
    viewBox="0 0 24 24"
    fill="none"
    aria-hidden="true"
  >
    <path
      d="M12 2.5L13.9 8.8L20.1 6.9L15.8 11.9L21.5 15.2L15.1 15.6L16.3 21.8L12 17L7.7 21.8L8.9 15.6L2.5 15.2L8.2 11.9L3.9 6.9L10.1 8.8L12 2.5Z"
      fill="currentColor"
    />
  </svg>
);

interface NavItem {
  to: string;
  label: string;
  icon: React.FC<{ size?: number }>;
  end?: boolean;
}

const NAV_ITEMS: NavItem[] = [
  { to: '/', label: 'Discover', icon: MessageSquare, end: true },
  { to: '/create', label: 'Draft Studio', icon: Sparkles },
  { to: '/vault', label: 'Vault 🎁', icon: Bookmark },
  { to: '/radar', label: 'Radar', icon: Radar },
  { to: '/producthunt', label: 'Product Hunt', icon: Rocket },
  { to: '/serve', label: 'Serve Your Customers', icon: ShinyHeart },
  { to: '/tuning', label: 'Fine-Tuning', icon: Wand2 },
  { to: '/history', label: 'History', icon: History },
  { to: '/dashboard', label: 'Observability Dashboard', icon: BarChart3 },
];

export const ROUTE_TITLES: Record<string, string> = {
  '/': 'Discover',
  '/create': 'Draft Studio',
  '/vault': 'Saved Vault 🎁',
  '/radar': 'Market Radar',
  '/producthunt': 'Product Hunt Leaderboard',
  '/serve': 'Serve Your Customers',
  '/tuning': 'Fine-Tuning & Reranker Loop',
  '/history': 'Discovery History',
};

interface IntegrationHealth {
  id: string;
  name: string;
  state: 'idle' | 'configured' | 'failing';
  configured: boolean;
  detail?: string | null;
  events?: number;
  last_event_at?: string | null;
}

interface HealthSnapshot {
  catalog_size?: number;
  lora_adapter_loaded?: boolean;
  integrations?: IntegrationHealth[];
}

interface ClaudeShellProps {
  children: React.ReactNode;
}

const readTheme = (): 'light' | 'dark' => {
  if (typeof window === 'undefined') return 'light';
  const stored = localStorage.getItem('claude_ui_theme');
  if (stored === 'light' || stored === 'dark') return stored;
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
};

const readRecentsHidden = (): boolean => {
  if (typeof window === 'undefined') return false;
  return localStorage.getItem('claude_recents_hidden') === '1';
};

export const ClaudeShell: React.FC<ClaudeShellProps> = ({ children }) => {
  const location = useLocation();
  const navigate = useNavigate();

  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [theme, setTheme] = useState<'light' | 'dark'>(readTheme);
  const [recentsHidden, setRecentsHidden] = useState<boolean>(readRecentsHidden);
  const [recents, setRecents] = useState<HistoryEntryRecord[]>([]);
  const [health, setHealth] = useState<HealthSnapshot | null>(null);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem('claude_ui_theme', theme);
    document
      .querySelector('meta[name="theme-color"]')
      ?.setAttribute('content', theme === 'dark' ? '#262624' : '#faf9f5');
  }, [theme]);

  useEffect(() => {
    localStorage.setItem('claude_recents_hidden', recentsHidden ? '1' : '0');
  }, [recentsHidden]);

  useEffect(() => {
    setMobileOpen(false);
  }, [location.pathname, location.search]);

  useEffect(() => {
    apiFetch<{ items: HistoryEntryRecord[] }>('/api/history?limit=6')
      .then((res) => setRecents(res.items || []))
      .catch(() => {});
    apiFetch<HealthSnapshot>('/api/health')
      .then(setHealth)
      .catch(() => {});
  }, [location.pathname]);

  useEffect(() => {
    const poll = () =>
      apiFetch<HealthSnapshot>('/api/health')
        .then(setHealth)
        .catch(() => {});
    const timer = window.setInterval(poll, 20000);
    return () => window.clearInterval(timer);
  }, []);

  const activeTitle = ROUTE_TITLES[location.pathname] || 'Your Next Digital Product';
  const toggleTheme = () => setTheme((t) => (t === 'light' ? 'dark' : 'light'));

  return (
    <div className="claude-shell">
      <div
        className={`mobile-backdrop ${mobileOpen ? 'open' : ''}`}
        onClick={() => setMobileOpen(false)}
      />

      <aside className={`claude-sidebar ${collapsed ? 'collapsed' : ''} ${mobileOpen ? 'mobile-open' : ''}`}>
        <div className="claude-sidebar-top">
          <div className="claude-brand-row">
            <NavLink to="/" end className="claude-brand" title="Your Next Digital Product">
              <span className="claude-mark">
                <ClaudeMark size={16} />
              </span>
              {!collapsed && <span className="claude-brand-name">Your Next Digital Product</span>}
            </NavLink>
            <button
              type="button"
              className="claude-icon-btn"
              onClick={() => setCollapsed((c) => !c)}
              aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
              title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            >
              {collapsed ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}
            </button>
          </div>

          <button
            type="button"
            className="claude-new-chat-btn"
            onClick={() => navigate('/', { state: { reset: Date.now() } })}
            title="New discovery"
          >
            <Plus size={16} color="var(--accent)" />
            {!collapsed && <span>New discovery</span>}
          </button>

          <nav className="claude-nav-section" aria-label="Workspace navigation">
            {!collapsed && <div className="claude-section-label">Workspace</div>}
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              if (item.to === '/dashboard') {
                // In dev the dashboard runs as its own Vite server; the built
                // app serves it from this origin at /dashboard.
                const href =
                  typeof window !== 'undefined' && window.location.port === '5173'
                    ? 'http://127.0.0.1:5174/'
                    : '/dashboard';
                return (
                  <a
                    key={item.to}
                    href={href}
                    target="_blank"
                    rel="noreferrer"
                    title={collapsed ? item.label : undefined}
                    className="claude-nav-item"
                  >
                    <Icon size={16} />
                    {!collapsed && <span>{item.label}</span>}
                  </a>
                );
              }
              return (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.end}
                  title={collapsed ? item.label : undefined}
                  className={({ isActive }) => `claude-nav-item ${isActive ? 'active' : ''}`}
                >
                  <Icon size={16} />
                  {!collapsed && <span>{item.label}</span>}
                </NavLink>
              );
            })}
          </nav>

          {!collapsed && (recents.length > 0 || recentsHidden) && (
            <div className="claude-recents">
              <div className="claude-recents-head">
                <span className="claude-section-label">Recents</span>
                <button
                  type="button"
                  className="claude-icon-btn claude-recents-toggle"
                  onClick={() => setRecentsHidden((hidden) => !hidden)}
                  aria-pressed={recentsHidden}
                  aria-label={recentsHidden ? 'Show recents' : 'Hide recents'}
                  title={recentsHidden ? 'Show recents' : 'Hide recents'}
                >
                  {recentsHidden ? <Eye size={14} /> : <EyeOff size={14} />}
                </button>
              </div>
              {recentsHidden ? (
                <div className="claude-recents-hidden-note">Recents hidden</div>
              ) : (
                <div className="claude-recents-list">
                  {recents.map((entry) => (
                    <button
                      key={entry.id}
                      type="button"
                      className="claude-recent-item"
                      title={entry.query}
                      onClick={() => navigate(`/?q=${encodeURIComponent(entry.query)}`)}
                    >
                      {entry.query}
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>

        <div className="claude-sidebar-footer">
          {!collapsed && health && (
            <div className="claude-status-card">
              <span className="row-wrap" style={{ gap: 6 }}>
                <span className="claude-status-dot" />
                <span>{health.catalog_size ?? 0} indexed</span>
              </span>
              <span className="mono" style={{ fontSize: '0.7rem', color: 'var(--accent-deep)' }}>
                Ready
              </span>
            </div>
          )}
          {!collapsed && health?.integrations && health.integrations.filter((item) => item.state !== 'idle').length > 0 && (
            <div className="claude-stack-card" aria-label="Agent stack status">
              <span className="claude-section-label">Agent stack</span>
              {health.integrations.filter((item) => item.state !== 'idle').map((item) => (
                <span
                  key={item.id}
                  className="claude-stack-row"
                  title={item.detail || item.name}
                >
                  <span className={`claude-stack-dot ${item.state}`} />
                  <span className="claude-stack-name">{item.name}</span>
                  <span className="claude-stack-state">{item.state}</span>
                </span>
              ))}
            </div>
          )}
          <button
            type="button"
            className="claude-nav-item"
            style={{ width: '100%', border: 'none', background: 'transparent', boxShadow: 'none' }}
            onClick={toggleTheme}
            title="Toggle appearance"
            aria-pressed={theme === 'dark'}
          >
            {theme === 'light' ? <Moon size={16} /> : <Sun size={16} />}
            {!collapsed && <span>{theme === 'light' ? 'Dark mode' : 'Light mode'}</span>}
          </button>
        </div>
      </aside>

      <div className="claude-main">
        <header className="claude-topbar">
          <div className="claude-topbar-title">
            <button
              type="button"
              className="claude-icon-btn mobile-menu-btn"
              onClick={() => setMobileOpen(true)}
              aria-label="Open menu"
            >
              <Menu size={18} />
            </button>
            <span>{activeTitle}</span>
          </div>

          <div className="row-wrap" style={{ gap: 8 }}>
            <span className="claude-model-pill">
              <ClaudeMark size={12} />
              <span>
                Hybrid RAG {health?.lora_adapter_loaded ? '+ LoRA' : ''}
              </span>
            </span>
            <button
              type="button"
              className="claude-icon-btn"
              onClick={toggleTheme}
              aria-label={theme === 'light' ? 'Switch to dark mode' : 'Switch to light mode'}
              aria-pressed={theme === 'dark'}
              title={theme === 'light' ? 'Dark mode' : 'Light mode'}
            >
              {theme === 'light' ? <Moon size={16} /> : <Sun size={16} />}
            </button>
          </div>
        </header>

        <main className="container">{children}</main>
      </div>
    </div>
  );
};
