export interface ClerkConfigResolution {
  publishableKey: string | null;
  configError: string | null;
}

export class AuthSessionError extends Error {
  readonly statusCode: number | null;
  readonly isOffline: boolean;

  constructor(
    message: string,
    options?: { statusCode?: number | null; isOffline?: boolean }
  ) {
    super(message);
    this.name = "AuthSessionError";
    this.statusCode = options?.statusCode === undefined ? 401 : options.statusCode;
    this.isOffline = Boolean(options?.isOffline);
  }
}

/**
 * Validate VITE_CLERK_PUBLISHABLE_KEY cleanly without ever allowing secret keys in frontend config.
 */
export function resolveClerkPublishableKey(env?: {
  VITE_CLERK_PUBLISHABLE_KEY?: string;
}): ClerkConfigResolution {
  const raw = (env?.VITE_CLERK_PUBLISHABLE_KEY ?? "").trim();
  if (!raw || raw.toLowerCase().includes("your_clerk_publishable_key")) {
    return {
      publishableKey: null,
      configError:
        "VITE_CLERK_PUBLISHABLE_KEY is not configured. Add your Clerk Publishable Key (pk_test_... or pk_live_...) in frontend/.env.local or Vercel Environment Variables.",
    };
  }

  if (raw.startsWith("sk_")) {
    return {
      publishableKey: null,
      configError:
        "Security error: A secret key (sk_*) must never be configured in VITE_CLERK_PUBLISHABLE_KEY. Use your public Clerk Publishable Key (pk_*).",
    };
  }

  if (!raw.startsWith("pk_test_") && !raw.startsWith("pk_live_")) {
    return {
      publishableKey: null,
      configError:
        "Invalid VITE_CLERK_PUBLISHABLE_KEY format. Expected a Clerk Publishable Key starting with pk_test_ or pk_live_.",
    };
  }

  return {
    publishableKey: raw,
    configError: null,
  };
}

function isClerkOfflineError(err: unknown): boolean {
  if (!err || typeof err !== "object") {
    return false;
  }
  const candidate = err as { name?: unknown; code?: unknown; message?: unknown };
  if (candidate.name === "ClerkOfflineError" || candidate.code === "clerk_offline") {
    return true;
  }
  return (
    typeof candidate.message === "string" &&
    /\boffline\b|failed to fetch/i.test(candidate.message)
  );
}

/**
 * Retrieve a fresh short-lived Clerk session token and map expired/offline sessions cleanly.
 */
export async function acquireSessionToken(
  getToken: () => Promise<string | null>
): Promise<string> {
  let token: string | null;
  try {
    token = await getToken();
  } catch (err) {
    if (isClerkOfflineError(err)) {
      throw new AuthSessionError(
        "Unable to verify your authentication session while offline. Check your connection and try again.",
        { statusCode: null, isOffline: true }
      );
    }
    throw new AuthSessionError("Your session could not be verified. Please sign in again.", {
      statusCode: 401,
    });
  }

  if (typeof token !== "string" || !token.trim()) {
    throw new AuthSessionError("Your session has expired. Please sign in again.", {
      statusCode: 401,
    });
  }

  return token.trim();
}
