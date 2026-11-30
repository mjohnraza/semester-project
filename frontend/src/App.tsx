import React, { lazy, Suspense } from 'react';
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { InstrumentBar } from './components/InstrumentBar';

const RecommenderPage = lazy(() => import('./pages/RecommenderPage').then((m) => ({ default: m.RecommenderPage })));
const AuditPage      = lazy(() => import('./pages/AuditPage').then((m)      => ({ default: m.AuditPage })));
const EvaluatePage   = lazy(() => import('./pages/EvaluatePage').then((m)   => ({ default: m.EvaluatePage })));
const HistoryPage    = lazy(() => import('./pages/HistoryPage').then((m)    => ({ default: m.HistoryPage })));
const LabPage        = lazy(() => import('./pages/LabPage').then((m)        => ({ default: m.LabPage })));
const RadarPage      = lazy(() => import('./pages/RadarPage').then((m)      => ({ default: m.RadarPage })));
const VaultPage      = lazy(() => import('./pages/VaultPage').then((m)      => ({ default: m.VaultPage })));
const CreatePage     = lazy(() => import('./pages/CreatePage').then((m)     => ({ default: m.CreatePage })));
const AppStorePage   = lazy(() => import('./pages/AppStorePage').then((m)   => ({ default: m.AppStorePage })));

const RoutedContent: React.FC = () => {
  const location = useLocation();

  return (
    <div className="route-frame" key={location.pathname}>
      <Routes>
        <Route path="/"          element={<RecommenderPage />} />
        <Route path="/vault"     element={<VaultPage />} />
        <Route path="/history"   element={<HistoryPage />} />
        <Route path="/radar"     element={<RadarPage />} />
        <Route path="/create"    element={<CreatePage />} />
        <Route path="/appstore"  element={<AppStorePage />} />
        <Route path="/lab"       element={<LabPage />} />
        <Route path="/evaluate"  element={<EvaluatePage />} />
        <Route path="/audit"     element={<AuditPage />} />
        <Route path="*"          element={<Navigate to="/" replace />} />
      </Routes>
    </div>
  );
};

export { CreatePage };

const AppRoutes: React.FC = () => (
  <BrowserRouter>
    <div className="app-shell">
      <main className="container">
        <InstrumentBar />

        <Suspense
          fallback={
            <div className="loading-panel" style={{ marginTop: 40 }}>
              <span className="spinner" aria-hidden="true" />
              <span className="small">Loading instrument…</span>
            </div>
          }
        >
          <RoutedContent />
        </Suspense>
      </main>

      <footer className="app-footer">
        Agentic Digital Product Recommender · Curated Discovery Powered by Hybrid RAG &amp; LoRA
      </footer>
    </div>
  </BrowserRouter>
);

export const App: React.FC = () => <AppRoutes />;

export default App;
