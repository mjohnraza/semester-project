export {};

declare global {
  interface Window {
    puter?: {
      ai?: {
        txt2img: (
          prompt: string,
          options?: Record<string, unknown> | boolean,
        ) => Promise<HTMLImageElement>;
        chat?: (prompt: string, options?: Record<string, unknown>) => Promise<unknown>;
      };
      auth?: {
        isSignedIn: () => Promise<boolean>;
        signIn: () => Promise<unknown>;
        signOut: () => Promise<unknown>;
        getUser?: () => Promise<{ username?: string }>;
      };
    };
  }
}
