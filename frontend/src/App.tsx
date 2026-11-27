import React from 'react';
import { Auth0Provider } from '@auth0/auth0-react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { Auth0EnabledProvider, AuthProvider } from './auth/AuthContext';
import { ProtectedRoute } from './auth/ProtectedRoute';
import { InstrumentBar } from './components/InstrumentBar';
import { AccessPage } from './pages/AccessPage';
import { CatalogPage } from './pages/CatalogPage';
import { EvaluatePage } from './pages/EvaluatePage';
import { HistoryPage } from './pages/HistoryPage';
import { LoginPage } from './pages/LoginPage';
import { OAuthAuthorizePage } from './pages/OAuthAuthorizePage';
import { OAuthCallbackPage } from './pages/OAuthCallbackPage';
import { StudioPage } from './pages/StudioPage';
import { VaultPage } from './pages/VaultPage';

export interface Auth0RuntimeConfig {
  configured: boolean;
  domain: string;
  clientId: string;
  audience: string;
}

const AppRoutes: React.FC = () => (
  <BrowserRouter>
    <div className="app-shell">
      <main className="container">
        <InstrumentBar />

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
            path="/evaluate"
            element={
              <ProtectedRoute requiredScopes={['read:evaluate']}>
                <EvaluatePage />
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
          redirect_uri: window.location.origin,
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
