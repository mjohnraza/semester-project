import React, { useEffect, useState } from 'react';
import { BrowserRouter, NavLink, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import {
  Activity,
  BarChart3,
  Cpu,
  ExternalLink,
  FileSearch,
  HeartPulse,
  FlaskConical,
  Layers,
  Moon,
  Repeat,
  Sun,
  Workflow,
} from 'lucide-react';
import { OverviewPage } from './pages/OverviewPage';
import { DeepEvalPage } from './pages/DeepEvalPage';
import { MetricsPage } from './pages/MetricsPage';
import { AuditPage } from './pages/AuditPage';
import { LoraOpsPage } from './pages/LoraOpsPage';
import { ImprovementLoopPage } from './pages/ImprovementLoopPage';
import { AgentRunsPage } from './pages/AgentRunsPage';
import { ChannelFunnelPage } from './pages/ChannelFunnelPage';
import { IntegrationHealthPage } from './pages/IntegrationHealthPage';
import { ErrorBoundary } from './components/ErrorBoundary';

const OPS_LINKS = [
  { to: '/', label: 'Observability & Usage', icon: Activity, end: true },
  { to: '/deepeval', label: 'DeepEval Evals', icon: FlaskConical },
  { to: '/metrics', label: 'RAG Metrics', icon: BarChart3 },
  { to: '/audit', label: 'Audit & Traces', icon: FileSearch },
  { to: '/lora', label: 'LoRA Telemetry', icon: Cpu },
  { to: '/loop', label: 'Improvement Loop', icon: Repeat },
  { to: '/runs', label: 'Agent Runs', icon: Workflow },
  { to: '/funnel', label: 'Channel Funnel', icon: Layers },
  { to: '/health', label: 'Integration Health', icon: HeartPulse },
];

const ROUTE_TITLES: Record<string, string> = {
  '/': 'System Observability & Usage',
  '/deepeval': 'DeepEval Evaluation Console',
  '/metrics': 'RAG & LoRA Benchmark Metrics',
  '/audit': 'Audit Trail & Trace Inspector',
  '/lora': 'LoRA Adapter Telemetry',
  '/loop': 'Reranker Improvement Loop',
  '/runs': 'Chat Agent Runs & Approvals',
  '/funnel': 'Per-Channel Evidence Funnel',
  '/health': 'Integration Health',
};

const DashboardShell: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const location = useLocation();
  const [theme, setTheme] = useState<'dark' | 'light'>(() => {
    if (typeof window !== 'undefined') {
      return (localStorage.getItem('ops_ui_theme') as 'dark' | 'light') || 'dark';
    }
    return 'dark';
  });

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem('ops_ui_theme', theme);
  }, [theme]);

  const title = ROUTE_TITLES[location.pathname] || 'Observability Dashboard';
  const userAppHref = window.location.port === '5174' ? 'http://127.0.0.1:5173/' : '/';

  return (
    <div className="ops-shell">
      <aside className="ops-sidebar">
        <div>
          <div className="ops-brand">
            <span className="ops-brand-badge">
              <Activity size={17} />
            </span>
            <div>
              <div className="ops-brand-title">Agentic Ops</div>
              <div className="ops-brand-sub">Audit · Metrics · Evals</div>
            </div>
          </div>

          <nav className="ops-nav" aria-label="Observability Navigation">
            {OPS_LINKS.map((item) => {
              const Icon = item.icon;
              return (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.end}
                  className={({ isActive }) => `ops-nav-item ${isActive ? 'active' : ''}`}
                >
                  <Icon size={16} />
                  <span>{item.label}</span>
                </NavLink>
              );
            })}
          </nav>
        </div>

        <div className="stack-sm">
          <a href={userAppHref} className="ops-nav-item" style={{ border: '1px solid var(--rule)' }}>
            <ExternalLink size={15} />
            <span>Open User App</span>
          </a>
          <button
            type="button"
            className="ops-nav-item"
            style={{ width: '100%', background: 'transparent', border: 'none', justifyContent: 'flex-start' }}
            onClick={() => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))}
          >
            {theme === 'dark' ? <Sun size={15} /> : <Moon size={15} />}
            <span>{theme === 'dark' ? 'Light theme' : 'Dark theme'}</span>
          </button>
        </div>
      </aside>

      <div className="ops-main">
        <header className="ops-topbar">
          <strong style={{ fontSize: '0.9rem' }}>{title}</strong>
          <span className="tag tag-accent mono">observability-dashboard · isolated console</span>
        </header>
        <main className="ops-content">{children}</main>
      </div>
    </div>
  );
};

const DashboardRoutes: React.FC = () => {
  const location = useLocation();
  return (
    <ErrorBoundary key={location.pathname}>
      <Routes>
        <Route path="/" element={<OverviewPage />} />
        <Route path="/deepeval" element={<DeepEvalPage />} />
        <Route path="/metrics" element={<MetricsPage />} />
        <Route path="/audit" element={<AuditPage />} />
        <Route path="/lora" element={<LoraOpsPage />} />
        <Route path="/loop" element={<ImprovementLoopPage />} />
        <Route path="/runs" element={<AgentRunsPage />} />
        <Route path="/funnel" element={<ChannelFunnelPage />} />
        <Route path="/health" element={<IntegrationHealthPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </ErrorBoundary>
  );
};

export const App: React.FC = () => (
  <BrowserRouter basename={import.meta.env.BASE_URL.replace(/\/$/, '')}>
    <DashboardShell>
      <DashboardRoutes />
    </DashboardShell>
  </BrowserRouter>
);

export default App;
