/**
 * RFC 7636 PKCE (Proof Key for Code Exchange) helpers using browser Web Crypto API.
 */

const PKCE_STORAGE_KEY = 'oauth2_pkce_pending';

export interface PendingPkceTransaction {
  state: string;
  codeVerifier: string;
  codeChallenge: string;
  redirectUri: string;
  clientId: string;
  provider: string;
  requestedScopes: string;
  returnTo: string;
}

function toBase64Url(bytes: Uint8Array): string {
  let binary = '';
  for (let i = 0; i < bytes.byteLength; i++) {
    binary += String.fromCharCode(bytes[i]);
  }
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

export function generateRandomToken(byteLength = 32): string {
  const bytes = new Uint8Array(byteLength);
  window.crypto.getRandomValues(bytes);
  return toBase64Url(bytes);
}

export async function createS256CodeChallenge(codeVerifier: string): Promise<string> {
  const encoded = new TextEncoder().encode(codeVerifier);
  const digest = await window.crypto.subtle.digest('SHA-256', encoded);
  return toBase64Url(new Uint8Array(digest));
}

export function storePendingPkce(tx: PendingPkceTransaction): void {
  sessionStorage.setItem(PKCE_STORAGE_KEY, JSON.stringify(tx));
}

export function readPendingPkce(): PendingPkceTransaction | null {
  const raw = sessionStorage.getItem(PKCE_STORAGE_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as PendingPkceTransaction;
  } catch {
    return null;
  }
}

export function clearPendingPkce(): void {
  sessionStorage.removeItem(PKCE_STORAGE_KEY);
}
