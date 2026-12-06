import React, { lazy, Suspense } from 'react';
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { ClaudeShell } from './components/ClaudeSidebar';
import { ErrorBoundary } from './components/ErrorBoundary';
import { WordHoverHighlight } from './components/WordHoverHighlight';

const RecommenderPage = lazy(() => import('./pages/RecommenderPage').then((m) => ({ default: m.RecommenderPage })));
const HistoryPage    = lazy(() => import('./pages/HistoryPage').then((m)    => ({ default: m.HistoryPage })));
const RadarPage      = lazy(() => import('./pages/RadarPage').then((m)      => ({ default: m.RadarPage })));
const VaultPage      = lazy(() => import('./pages/VaultPage').then((m)      => ({ default: m.VaultPage })));
const CreatePage     = lazy(() => import('./pages/CreatePage').then((m)     => ({ default: m.CreatePage })));
const ServeCustomersPage = lazy(() => import('./pages/ServeCustomersPage').then((m) => ({ default: m.ServeCustomersPage })));
const TuningPage = lazy(() => import('./pages/TuningPage').then((m) => ({ default: m.TuningPage })));
const ProductHuntPage = lazy(() => import('./pages/ProductHuntPage').then((m) => ({ default: m.ProductHuntPage })));

const RoutedContent: React.FC = () => {
  const location = useLocation();

  return (
    <div className="route-frame" key={location.pathname}>
      <ErrorBoundary>
        <Routes>
          <Route path="/"          element={<RecommenderPage />} />
          <Route path="/vault"     element={<VaultPage />} />
          <Route path="/history"   element={<HistoryPage />} />
          <Route path="/radar"     element={<RadarPage />} />
          <Route path="/create"    element={<CreatePage />} />
          <Route path="/serve"     element={<ServeCustomersPage />} />
          <Route path="/tuning"    element={<TuningPage />} />
          <Route path="/producthunt" element={<ProductHuntPage />} />
          <Route path="*"          element={<Navigate to="/" replace />} />
        </Routes>
      </ErrorBoundary>
    </div>
  );
};

export { CreatePage };

const AppRoutes: React.FC = () => (
  <BrowserRouter>
    <WordHoverHighlight />
    <ClaudeShell>
      <Suspense
        fallback={
          <div className="loading-panel" style={{ marginTop: 40 }}>
            <span className="spinner" aria-hidden="true" />
            <span className="small">Loading workspace…</span>
          </div>
        }
      >
        <RoutedContent />
      </Suspense>
    </ClaudeShell>
  </BrowserRouter>
);

export const App: React.FC = () => <AppRoutes />;

export default App;
