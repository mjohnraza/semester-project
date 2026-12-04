import React, { useEffect, useState } from 'react';
import { NavLink, useLocation, useNavigate } from 'react-router-dom';
import {
  Activity,
  Bookmark,
  Cpu,
  FlaskConical,
  History,
  Menu,
  MessageSquare,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  Radar,
  Sparkles,
  Sun,
} from 'lucide-react';
import { apiFetch } from '../api/client';
import type { HistoryEntryRecord } from '../types/api';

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

const NAV_ITEMS = [
  { to: '/', label: 'Discover', icon: MessageSquare, end: true },
  { to: '/create', label: 'Draft Studio', icon: Sparkles },
  { to: '/evaluate', label: 'DeepEval & Bench', icon: FlaskConical },
  { to: '/vault', label: 'Vault', icon: Bookmark },
  { to: '/radar', label: 'Radar', icon: Radar },
  { to: '/lab', label: 'LoRA Lab', icon: Cpu },
  { to: '/audit', label: 'Audit', icon: Activity },
  { to: '/history', label: 'History', icon: History },
];

export const ROUTE_TITLES: Record<string, string> = {
  '/': 'Discover',
  '/create': 'Draft Studio',
  '/evaluate': 'DeepEval & RAG Benchmark',
  '/vault': 'Saved Vault',
  '/radar': 'Market Radar',
  '/lab': 'LoRA Adapter Lab',
  '/audit': 'Telemetry & Audit',
  '/history': 'Discovery History',
};

interface HealthSnapshot {
  catalog_size?: number;
  lora_adapter_loaded?: boolean;
  deepeval_enabled?: boolean;
  deepeval_version?: string;
}

interface ClaudeShellProps {
  children: React.ReactNode;
}

export const ClaudeShell: React.FC<ClaudeShellProps> = ({ children }) => {
  const location = useLocation();
  const navigate = useNavigate();

  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [theme, setTheme] = useState<'light' | 'dark'>(() => {
    if (typeof window !== 'undefined') {
      return (localStorage.getItem('claude_ui_theme') as 'light' | 'dark') || 'light';
    }
    return 'light';
  });
  const [recents, setRecents] = useState<HistoryEntryRecord[]>([]);
  const [health, setHealth] = useState<HealthSnapshot | null>(null);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem('claude_ui_theme', theme);
  }, [theme]);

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

  const activeTitle = ROUTE_TITLES[location.pathname] || 'Agentic Studio';

  return (
    <div className="claude-shell">
      <div
        className={`mobile-backdrop ${mobileOpen ? 'open' : ''}`}
        onClick={() => setMobileOpen(false)}
      />

      <aside className={`claude-sidebar ${collapsed ? 'collapsed' : ''} ${mobileOpen ? 'mobile-open' : ''}`}>
        <div className="claude-sidebar-top">
          <div className="claude-brand-row">
            <NavLink to="/" end className="claude-brand" title="Agentic Studio">
              <span className="claude-mark">
                <ClaudeMark size={16} />
              </span>
              {!collapsed && <span className="claude-brand-name">Agentic Studio</span>}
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

          {!collapsed && recents.length > 0 && (
            <div className="claude-recents">
              <div className="claude-section-label">Recents</div>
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

        <div className="claude-sidebar-footer">
          {!collapsed && health && (
            <div className="claude-status-card">
              <span className="row-wrap" style={{ gap: 6 }}>
                <span className="claude-status-dot" />
                <span>{health.catalog_size ?? 0} indexed</span>
              </span>
              <span className="mono" style={{ fontSize: '0.7rem', color: 'var(--accent-deep)' }}>
                {health.deepeval_enabled ? `DeepEval ${health.deepeval_version ?? ''}` : 'Local'}
              </span>
            </div>
          )}
          <button
            type="button"
            className="claude-nav-item"
            style={{ width: '100%', border: 'none', background: 'transparent', boxShadow: 'none' }}
            onClick={() => setTheme((t) => (t === 'light' ? 'dark' : 'light'))}
            title="Toggle appearance"
          >
            {theme === 'light' ? <Moon size={16} /> : <Sun size={16} />}
            {!collapsed && <span>{theme === 'light' ? 'Dark theme' : 'Light theme'}</span>}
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
                Hybrid RAG {health?.lora_adapter_loaded ? '+ LoRA' : ''} · DeepEval
              </span>
            </span>
          </div>
        </header>

        <main className="container">{children}</main>
      </div>
    </div>
  );
};
