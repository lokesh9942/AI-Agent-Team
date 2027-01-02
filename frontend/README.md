# Frontend — AI Agent Team

Modern dark-theme React + TypeScript + Vite + Tailwind CSS interface for **AI Agent Team – Smart Research & Study Assistant**.

- **Live Frontend:** https://ai-agent-team-five.vercel.app/
- **Project Overview & API Reference:** See [../README.md](../README.md)

## Tech Stack

- **Framework:** React 19 + TypeScript
- **Authentication:** Clerk (`@clerk/react`)
- **Build Tool:** Vite 6
- **Styling:** Tailwind CSS 4 (`@tailwindcss/vite`)
- **Icons:** Lucide React

## Environment Configuration

Copy `.env.example` to `.env.local` inside `frontend/` for local development (required because Clerk authentication is enabled across the workspace):

```dotenv
VITE_API_BASE_URL=http://127.0.0.1:8000
VITE_CLERK_PUBLISHABLE_KEY=pk_test_your_clerk_publishable_key_here
```

- **Local dev requirements:** `VITE_CLERK_PUBLISHABLE_KEY` (`pk_test_...` or `pk_live_...`) is required to sign in and unlock the workspace. `VITE_API_BASE_URL` defaults to `http://127.0.0.1:8000` only in local development/test mode.
- **Build-time variables on Vercel:** Both `VITE_API_BASE_URL` and `VITE_CLERK_PUBLISHABLE_KEY` are baked into the compiled bundle during `npm run build`. In Vercel **Project Settings → Environment Variables**, configure both and redeploy whenever they change.
- **No localhost in production:** Production builds (`vite build`) abort if `VITE_API_BASE_URL` points to `localhost` or `127.0.0.1`, strip localhost dev fallback URLs from the compiled bundle, and never fall back to `http://127.0.0.1:8000`.
- **No secrets in Vite:** Production builds also abort if a `sk_*` secret key is placed in `VITE_CLERK_PUBLISHABLE_KEY`. Never place secret API keys (`GEMINI_API_KEY`, `TAVILY_API_KEY`, `CLERK_SECRET_KEY`, `UPSTASH_REDIS_REST_TOKEN`) in frontend files or `VITE_*` variables.
- **SPA Routing:** [vercel.json](./vercel.json) rewrites all non-file routes to `/index.html`.

## Commands (PowerShell)

```powershell
# Install packages
npm.cmd install

# Start development server (http://127.0.0.1:5173)
npm.cmd run dev

# Type-check and build production bundle (dist/)
npm.cmd run build

# Run frontend unit tests (20/20 verified: API client, Redis health, Clerk auth state, Dashboard metrics, agent progress, workspace state)
npm.cmd run test
```

## Implemented Views & Auth Gate

- **Clerk Authentication Gate (`AuthGate.tsx`, `main.tsx`):** Wraps the workspace in `<ClerkProvider>` and `<Show when="signed-in">`, surfaces a clear configuration error on missing or secret `sk_*` keys, exposes `<SignIn />` / `<SignUp />` / `<UserButton />` / Sign Out, and attaches short-lived Clerk Bearer tokens to every REST and SSE backend call.
- **Overview Dashboard (`DashboardView.tsx`):** Shows `GET /health` application status, owner-scoped `GET /conversations` & `GET /history` totals (backed by Neon PostgreSQL in production and SQLite in local dev), live 4-agent status overview, workflow mode shortcuts, recent research sessions & conversations, and a manual **Check Redis** diagnostic card.
- **Redis Connectivity Diagnostic (`DashboardView.tsx`, `services/api.ts`):** Calls authenticated `GET /health/redis` only on explicit click (never auto-polls), distinguishes Redis-specific `503` responses from Clerk/auth/generic `503` errors, blocks rapid duplicate clicks with a synchronous `useRef` guard, aborts in-flight requests on unmount, validates the `200` response shape (`status === "ok" && redis === "reachable"`), locks `requireAuth: true`, and exposes `role="status"` / `aria-live="polite"` / `aria-busy` announcements.
- **Workflow Progress & Agent Status Cards (`WorkflowPipeline.tsx`, `AgentStatusCards.tsx`):** Displays real-time SSE stage transitions from `POST /workflow/stream` (`Waiting`, `Running`, `Completed`, `Skipped`/`Not Selected`, `Failed`), per-agent assigned tasks, results, recovery hints, and expandable execution logs without simulated progress timers.

## Verification

- **Tests:** `20/20` passing (`npm.cmd run test`, `node --test tests/*.test.ts`)
- **Build:** `npm.cmd run build` (`tsc -b && vite build`) passing
- **Known UI note:** `DashboardView.tsx` currently displays `"From SQLite GET /conversations"` even though production uses Neon PostgreSQL.
