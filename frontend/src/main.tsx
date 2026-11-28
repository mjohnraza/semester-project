import React from 'react';
import ReactDOM from 'react-dom/client';
import App, { type Auth0RuntimeConfig } from './App';
import './styles/tokens.css';
import './styles/global.css';

async function loadAuth0Config(): Promise<Auth0RuntimeConfig> {
  const envDomain = import.meta.env.VITE_AUTH0_DOMAIN as string | undefined;
  const envClientId = import.meta.env.VITE_AUTH0_CLIENT_ID as string | undefined;
  const envAudience = import.meta.env.VITE_AUTH0_AUDIENCE as string | undefined;
  // Must byte-match an Auth0 "Allowed Callback URL". Defaults to the page origin.
  const envRedirectUri = import.meta.env.VITE_AUTH0_REDIRECT_URI as string | undefined;

  if (envDomain && envClientId) {
    return {
      configured: true,
      domain: envDomain,
      clientId: envClientId,
      audience: envAudience || '',
      redirectUri: envRedirectUri || '',
    };
  }

  try {
    const res = await fetch('/api/auth/auth0/config');
    if (res.ok) {
      return (await res.json()) as Auth0RuntimeConfig;
    }
  } catch {
    // Fallback to unconfigured
  }

  return { configured: false, domain: '', clientId: '', audience: '', redirectUri: envRedirectUri || '' };
}

loadAuth0Config().then((auth0Config) => {
  ReactDOM.createRoot(document.getElementById('root')!).render(
    <React.StrictMode>
      <App auth0Config={auth0Config} />
    </React.StrictMode>,
  );
});
