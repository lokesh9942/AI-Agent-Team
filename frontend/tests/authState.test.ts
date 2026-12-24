import assert from "node:assert/strict";
import test from "node:test";
import {
  AuthSessionError,
  acquireSessionToken,
  resolveClerkPublishableKey,
} from "../src/utils/authState.ts";

test("resolveClerkPublishableKey validates pk_* keys and rejects missing, malformed, or secret sk_* keys", () => {
  const validTest = resolveClerkPublishableKey({ VITE_CLERK_PUBLISHABLE_KEY: "pk_test_abc123" });
  assert.deepEqual(validTest, { publishableKey: "pk_test_abc123", configError: null });

  const validLive = resolveClerkPublishableKey({ VITE_CLERK_PUBLISHABLE_KEY: "  pk_live_xyz789  " });
  assert.deepEqual(validLive, { publishableKey: "pk_live_xyz789", configError: null });

  const missing = resolveClerkPublishableKey({});
  assert.equal(missing.publishableKey, null);
  assert.match(missing.configError ?? "", /VITE_CLERK_PUBLISHABLE_KEY is not configured/i);

  const placeholder = resolveClerkPublishableKey({
    VITE_CLERK_PUBLISHABLE_KEY: "pk_test_your_clerk_publishable_key_here",
  });
  assert.equal(placeholder.publishableKey, null);
  assert.match(placeholder.configError ?? "", /VITE_CLERK_PUBLISHABLE_KEY is not configured/i);

  const secretKey = resolveClerkPublishableKey({
    VITE_CLERK_PUBLISHABLE_KEY: "sk_test_should_never_be_here",
  });
  assert.equal(secretKey.publishableKey, null);
  assert.match(secretKey.configError ?? "", /secret key/i);

  const invalid = resolveClerkPublishableKey({ VITE_CLERK_PUBLISHABLE_KEY: "bad_prefix_123" });
  assert.equal(invalid.publishableKey, null);
  assert.match(invalid.configError ?? "", /Invalid VITE_CLERK_PUBLISHABLE_KEY/i);
});

test("acquireSessionToken returns fresh tokens and handles expired/null and offline sessions cleanly", async () => {
  const token = await acquireSessionToken(async () => "  header.payload.sig  ");
  assert.equal(token, "header.payload.sig");

  await assert.rejects(
    () => acquireSessionToken(async () => null),
    (err: unknown) =>
      err instanceof AuthSessionError &&
      err.statusCode === 401 &&
      err.isOffline === false &&
      /session has expired/i.test(err.message)
  );

  await assert.rejects(
    () =>
      acquireSessionToken(async () => {
        const offlineErr = new Error("Offline: unable to refresh session token");
        offlineErr.name = "ClerkOfflineError";
        throw offlineErr;
      }),
    (err: unknown) =>
      err instanceof AuthSessionError &&
      err.statusCode === null &&
      err.isOffline === true &&
      /offline/i.test(err.message)
  );
});
