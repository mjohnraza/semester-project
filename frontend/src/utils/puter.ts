/** Puter.js browser helpers: keyless AI when the visitor is signed in. */

export const puterAvailable = (): boolean =>
  typeof window !== 'undefined' && Boolean(window.puter?.ai?.txt2img);

export const puterSignedIn = async (): Promise<boolean> => {
  const puter = window.puter;
  if (!puter?.auth?.isSignedIn) return false;
  try {
    return await puter.auth.isSignedIn();
  } catch {
    return false;
  }
};

export const signInToPuter = async (): Promise<boolean> => {
  const puter = window.puter;
  if (!puter?.auth?.signIn) return false;
  try {
    await puter.auth.signIn();
    return await puterSignedIn();
  } catch {
    return false;
  }
};

/**
 * Generate an image in the browser with Puter's user-pays AI.
 * Returns null when the SDK is missing, nobody is signed in, or the call fails,
 * so callers can fall back to the server generator.
 */
export const generateImageWithPuter = async (
  prompt: string,
  timeoutMs = 60_000,
): Promise<string | null> => {
  const puter = window.puter;
  if (!puter?.ai?.txt2img) return null;
  if (!(await puterSignedIn())) return null;

  try {
    const image = await Promise.race([
      puter.ai.txt2img(prompt),
      new Promise<never>((_, reject) =>
        window.setTimeout(() => reject(new Error('puter timeout')), timeoutMs),
      ),
    ]);
    const src = (image as HTMLImageElement | undefined)?.src;
    return typeof src === 'string' && src ? src : null;
  } catch {
    return null;
  }
};
