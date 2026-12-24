import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { ClerkFailed, ClerkLoading, ClerkProvider, Show, useAuth } from "@clerk/react";
import App from "./App.tsx";
import {
  AuthConfigErrorScreen,
  AuthFailedScreen,
  AuthLandingPage,
  AuthLoadingScreen,
} from "./components/AuthGate.tsx";
import { resolveClerkPublishableKey } from "./utils/authState.ts";
import "./index.css";

function SignedInApp() {
  const { userId } = useAuth();
  return <App key={userId ?? "authenticated"} />;
}

const clerkConfig = resolveClerkPublishableKey(
  (import.meta as { env?: { VITE_CLERK_PUBLISHABLE_KEY?: string } }).env
);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {clerkConfig.configError || !clerkConfig.publishableKey ? (
      <AuthConfigErrorScreen
        message={clerkConfig.configError ?? "Clerk publishable key is missing."}
      />
    ) : (
      <ClerkProvider publishableKey={clerkConfig.publishableKey} afterSignOutUrl="/">
        <ClerkLoading>
          <AuthLoadingScreen />
        </ClerkLoading>
        <ClerkFailed>
          <AuthFailedScreen />
        </ClerkFailed>
        <Show when="signed-out">
          <AuthLandingPage />
        </Show>
        <Show when="signed-in">
          <SignedInApp />
        </Show>
      </ClerkProvider>
    )}
  </StrictMode>
);
