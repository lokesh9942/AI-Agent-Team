# Frontend — AI Agent Team

Modern dark-theme React + TypeScript + Vite + Tailwind CSS interface for **AI Agent Team – Smart Research & Study Assistant**.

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

# Run frontend unit tests (API client, Clerk auth state, Dashboard metrics, agent progress, workspace state)
npm.cmd run test
```

## Implemented Views & Auth Gate (Days 11–14)

- **Clerk Authentication Gate (`AuthGate.tsx`, `main.tsx`):** Wraps the workspace in `<ClerkProvider>` and `<Show when="signed-in">`, surfaces a clear configuration error on missing or secret `sk_*` keys, exposes `<SignIn />` / `<SignUp />` / `<UserButton />` / Sign Out, and attaches short-lived Clerk Bearer tokens to every REST and SSE backend call.
- **Overview Dashboard (`DashboardView.tsx`):** Shows `GET /health` application status, owner-scoped SQLite `GET /conversations` & `GET /history` totals, live 4-agent status overview, workflow mode shortcuts, and recent research sessions & conversations.
- **Workflow Progress & Agent Status Cards (`WorkflowPipeline.tsx`, `AgentStatusCards.tsx`):** Displays real-time SSE stage transitions from `POST /workflow/stream` (`Waiting`, `Running`, `Completed`, `Skipped`/`Not Selected`, `Failed`), per-agent assigned tasks, results, recovery hints, and expandable execution logs without simulated progress timers.
