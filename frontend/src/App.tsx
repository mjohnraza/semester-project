import React, { lazy, Suspense } from 'react';
import { Auth0Provider } from '@auth0/auth0-react';
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { Auth0EnabledProvider, AuthProvider } from './auth/AuthContext';
import { ProtectedRoute } from './auth/ProtectedRoute';
import { InstrumentBar } from './components/InstrumentBar';
const AccessPage = lazy(() => import('./pages/AccessPage').then((m) => ({ default: m.AccessPage })));
const AuditPage = lazy(() => import('./pages/AuditPage').then((m) => ({ default: m.AuditPage })));
const CatalogPage = lazy(() => import('./pages/CatalogPage').then((m) => ({ default: m.CatalogPage })));
const EvaluatePage = lazy(() => import('./pages/EvaluatePage').then((m) => ({ default: m.EvaluatePage })));
const HistoryPage = lazy(() => import('./pages/HistoryPage').then((m) => ({ default: m.HistoryPage })));
const LabPage = lazy(() => import('./pages/LabPage').then((m) => ({ default: m.LabPage })));
const LoginPage = lazy(() => import('./pages/LoginPage').then((m) => ({ default: m.LoginPage })));
const OAuthAuthorizePage = lazy(() =>
  import('./pages/OAuthAuthorizePage').then((m) => ({ default: m.OAuthAuthorizePage })),
);
const OAuthCallbackPage = lazy(() =>
  import('./pages/OAuthCallbackPage').then((m) => ({ default: m.OAuthCallbackPage })),
);
const StudioPage = lazy(() => import('./pages/StudioPage').then((m) => ({ default: m.StudioPage })));
const VaultPage = lazy(() => import('./pages/VaultPage').then((m) => ({ default: m.VaultPage })));
const CreatePage = lazy(() => import('./pages/CreatePage').then((m) => ({ default: m.CreatePage })));
const AppStorePage = lazy(() =>
  import('./pages/AppStorePage').then((m) => ({ default: m.AppStorePage })),
);

export interface Auth0RuntimeConfig {
  configured: boolean;
  domain: string;
  clientId: string;
  audience: string;
  /** Optional override; must exactly match an Auth0 Allowed Callback URL. */
  redirectUri?: string;
}

const RoutedContent: React.FC = () => {
  const location = useLocation();

  return (
    <div className="route-frame" key={location.pathname}>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/oauth/authorize" element={<OAuthAuthorizePage />} />
        <Route path="/oauth/callback" element={<OAuthCallbackPage />} />

        <Route
          path="/"
          element={
            <ProtectedRoute>
              <StudioPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/vault"
          element={
            <ProtectedRoute requiredScopes={['read:products']}>
              <VaultPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/history"
          element={
            <ProtectedRoute requiredScopes={['read:products']}>
              <HistoryPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/catalog"
          element={
            <ProtectedRoute requiredScopes={['read:products']}>
              <CatalogPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/create"
          element={
            <ProtectedRoute requiredScopes={['read:products']}>
              <CreatePage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/appstore"
          element={
            <ProtectedRoute requiredScopes={['read:products']}>
              <AppStorePage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/admin-lab"
          element={
            <ProtectedRoute requiredScopes={['admin:lora']}>
              <LabPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/evaluate"
          element={
            <ProtectedRoute requiredScopes={['read:evaluate']}>
              <EvaluatePage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/audit"
          element={
            <ProtectedRoute requiredScopes={['read:audit']}>
              <AuditPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/access"
          element={
            <ProtectedRoute>
              <AccessPage />
            </ProtectedRoute>
          }
        />
        <Route path="*" element={<Navigate to="/" replace />} />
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

export const App: React.FC<{ auth0Config: Auth0RuntimeConfig }> = ({ auth0Config }) => {
  if (auth0Config.configured && auth0Config.domain && auth0Config.clientId) {
    return (
      <Auth0Provider
        domain={auth0Config.domain}
        clientId={auth0Config.clientId}
        authorizationParams={{
          redirect_uri: auth0Config.redirectUri || window.location.origin,
          scope: 'openid profile email',
          ...(auth0Config.audience ? { audience: auth0Config.audience } : {}),
        }}
      >
        <Auth0EnabledProvider hasAudience={Boolean(auth0Config.audience)}>
          <AppRoutes />
        </Auth0EnabledProvider>
      </Auth0Provider>
    );
  }

  return (
    <AuthProvider>
      <AppRoutes />
    </AuthProvider>
  );
};

export default App;
