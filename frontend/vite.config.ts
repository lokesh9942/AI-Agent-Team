import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

const LOCALHOST_API_PATTERN = /^https?:\/\/(localhost|127(?:\.\d{1,3}){3}|0\.0\.0\.0|\[::1\]|::1)(?::\d+)?(?:\/|$)/i;

export default defineConfig(({ command, mode }) => {
  const env = loadEnv(mode, ".", "VITE_");
  const configuredApiUrl = (env.VITE_API_BASE_URL ?? "").trim();
  const configuredClerkKey = (env.VITE_CLERK_PUBLISHABLE_KEY ?? "").trim();

  if (configuredClerkKey.startsWith("sk_")) {
    throw new Error(
      "Build aborted: A secret key (sk_*) must never be configured in VITE_CLERK_PUBLISHABLE_KEY."
    );
  }

  if (command === "build" && mode === "production" && configuredApiUrl && LOCALHOST_API_PATTERN.test(configuredApiUrl)) {
    throw new Error(
      "Production build aborted: VITE_API_BASE_URL cannot point to localhost or 127.0.0.1."
    );
  }

  return {
    plugins: [react(), tailwindcss()],
    define: {
      __ALLOW_LOCAL_API_FALLBACK__: JSON.stringify(
        command !== "build" || mode !== "production"
      ),
    },
    server: {
      host: "127.0.0.1",
      port: 5173,
    },
    preview: {
      host: "127.0.0.1",
      port: 4173,
    },
  };
});
