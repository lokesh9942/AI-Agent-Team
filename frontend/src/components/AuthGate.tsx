import { useState } from "react";
import { SignIn, SignUp } from "@clerk/react";
import { AlertTriangle, Bot, Loader2, ShieldAlert } from "lucide-react";

type AuthMode = "sign-in" | "sign-up";

const CLERK_DARK_APPEARANCE = {
  variables: {
    colorPrimary: "#4f46e5",
    colorBackground: "#0f172a",
    colorText: "#f1f5f9",
    colorTextSecondary: "#94a3b8",
    colorInputBackground: "#020617",
    colorInputText: "#f8fafc",
    borderRadius: "0.75rem",
  },
} as const;

export function AuthConfigErrorScreen({ message }: { message: string }) {
  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-950 p-6 text-slate-100">
      <div className="w-full max-w-lg rounded-2xl border border-rose-500/40 bg-slate-900/90 p-6 shadow-2xl">
        <div className="flex items-start gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-rose-500/15 text-rose-400">
            <ShieldAlert className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-base font-semibold text-slate-100">
              Authentication Configuration Required
            </h1>
            <p className="mt-1.5 text-sm leading-relaxed text-slate-300">{message}</p>
            <p className="mt-3 text-xs text-slate-400">
              The workspace stays protected until valid Clerk credentials are configured. Never store backend or secret keys in <code className="text-slate-200">VITE_*</code> variables.
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}

export function AuthLoadingScreen() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-950 p-6 text-slate-200">
      <div className="flex items-center gap-3 rounded-2xl border border-slate-800 bg-slate-900/80 px-5 py-4">
        <Loader2 className="h-5 w-5 animate-spin text-indigo-400" />
        <span className="text-sm font-medium">Checking authentication session...</span>
      </div>
    </div>
  );
}

export function AuthFailedScreen() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-950 p-6 text-slate-100">
      <div className="w-full max-w-md rounded-2xl border border-amber-500/40 bg-slate-900/90 p-6">
        <div className="flex items-start gap-3">
          <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-400" />
          <div>
            <h1 className="text-base font-semibold">Authentication Unavailable</h1>
            <p className="mt-1.5 text-sm text-slate-300">
              Clerk failed to initialize. Verify your network connection and{" "}
              <code className="text-slate-200">VITE_CLERK_PUBLISHABLE_KEY</code>, then refresh.
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}

export function AuthLandingPage() {
  const [authMode, setAuthMode] = useState<AuthMode>("sign-in");

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-slate-950 px-4 py-10 text-slate-100">
      <div className="mb-6 text-center">
        <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-2xl border border-indigo-500/40 bg-indigo-600/20 text-indigo-300">
          <Bot className="h-6 w-6" />
        </div>
        <h1 className="text-xl font-bold tracking-tight text-slate-100 sm:text-2xl">
          AI Agent Team – Smart Research &amp; Study Assistant
        </h1>
        <p className="mt-1.5 text-sm text-slate-400">
          Sign in to access your private research reports, study notes, and agent workflows.
        </p>
      </div>

      <div className="mb-4 inline-flex rounded-xl border border-slate-800 bg-slate-900/90 p-1 text-xs">
        <button
          type="button"
          onClick={() => setAuthMode("sign-in")}
          className={`rounded-lg px-4 py-1.5 font-medium transition ${
            authMode === "sign-in"
              ? "bg-indigo-600 text-white"
              : "text-slate-400 hover:text-slate-200"
          }`}
        >
          Sign In
        </button>
        <button
          type="button"
          onClick={() => setAuthMode("sign-up")}
          className={`rounded-lg px-4 py-1.5 font-medium transition ${
            authMode === "sign-up"
              ? "bg-indigo-600 text-white"
              : "text-slate-400 hover:text-slate-200"
          }`}
        >
          Create Account
        </button>
      </div>

      <div className="flex w-full justify-center">
        {authMode === "sign-in" ? (
          <SignIn appearance={CLERK_DARK_APPEARANCE} />
        ) : (
          <SignUp appearance={CLERK_DARK_APPEARANCE} />
        )}
      </div>
    </div>
  );
}
