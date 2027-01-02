# AI Agent Team – Smart Research & Study Assistant

A multi-agent AI application where specialized AI agents collaborate to research topics, write structured study materials, review content, and answer questions.

> **Status: Production Deployed (Vercel + Render + Neon PostgreSQL + Upstash Redis)**
> Full-stack multi-agent assistant with FastAPI, SQLAlchemy + `psycopg` v3 (**Neon PostgreSQL** in production, **SQLite** local fallback), Google Gemini Interactions API, Tavily web search snippets, React 19 + TypeScript + Tailwind CSS v4 frontend, Clerk authentication (`@clerk/react` + JWKS verification via `PyJWT`), Upstash Redis distributed rate limiting, an authenticated `GET /health/redis` diagnostic, and hardened logging/error handling.

## Live Application

- **Frontend (Vercel):** https://ai-agent-team-five.vercel.app/
- **Backend API (Render Docker Web Service):** https://ai-agent-team-api.onrender.com
- **Public Health Check:** https://ai-agent-team-api.onrender.com/health

> **Free-tier & Auth Notes:** The Render backend runs on the Free tier and spins down after ~15 minutes without external traffic (~25–50s cold start on the first request). Authentication currently uses a Clerk **Development** instance (`pk_test_` / `accounts.dev` issuer).

## Architecture Diagram

```mermaid
flowchart LR
    User["User Browser"] --> Vercel["Vercel Frontend (React 19 + Vite + Clerk)"]
    Vercel -->|"HTTPS REST + SSE (Bearer JWT)"| Render["Render Backend (FastAPI + Docker)"]
    Render -->|"JWKS JWT Verify"| Clerk["Clerk Auth"]
    Render -->|"Sliding Window Limits + PING"| Upstash["Upstash Redis"]
    Render -->|"SQLAlchemy + psycopg v3"| Neon["Neon PostgreSQL (Prod) / SQLite (Local)"]
    Render -->|"Interactions API (Shared Deadline)"| Gemini["Google Gemini API"]
    Render -->|"Snippet Search API"| Tavily["Tavily Search API"]

    subgraph Pipeline["Multi-Agent Orchestrator (Background Thread + 15s SSE Keepalive)"]
        TM["Team Manager"] --> R["Research Agent"]
        R --> W["Writer Agent"]
        W --> RV["Reviewer Agent"]
        RV -->|"Bounded Revisions (max 3)"| W
    end

    Render --- Pipeline
```

## Implemented Tech Stack

- **Backend:** Python 3.12, FastAPI, Uvicorn, Google Gen AI SDK (`google-genai`), SQLAlchemy 2.1, `psycopg[binary]==3.3.11`, `PyJWT[crypto]`, `upstash-ratelimit`, `upstash-redis`, `httpx`, `httpx2`, Python `urllib.request`
- **Database:** **Neon PostgreSQL** in production (`postgres://`/`postgresql://` normalized to `postgresql+psycopg://` with `pool_pre_ping=True`); **SQLite** fallback for local development and isolated tests
- **Authentication:** Clerk (`@clerk/react` frontend SDK + FastAPI JWKS/JWT `RS256`/`RS384`/`RS512`/`PS256` verification)
- **Distributed Rate Limiting & Health:** Upstash Redis REST sliding windows (`10/min` & `100/day` per user, `20/60s` IP burst) + authenticated `GET /health/redis` `PING` diagnostic
- **Web Search Provider:** Tavily Search REST API (`POST https://api.tavily.com/search`) via `BaseSearchProvider` (snippets only; pages are not opened or fact-checked)
- **Frontend:** React 19, TypeScript, Vite 6, Tailwind CSS 4, Lucide React
- **AI Provider:** Google Gemini API (`gemini-4-hydrogen` code/config default via `GEMINI_MODEL`; deployed Render production environment uses `gemini-helium`)
- **Hosting:** Vercel (frontend, auto-deploys from `main`) + Render Free Docker Web Service (backend, `Auto-Deploy: Off`)
- **Deferred / Not Implemented:** Semantic vector retrieval (`ChromaDB`), live external source fact-checking, Alembic migrations, GitHub Actions CI, and HTTP security headers/CSP are not yet implemented in this repository.

## Current Project Structure

```text
AI-Agent-Team2/
├── .dockerignore                   # Excludes .env*, .venv, DBs, frontend/, and tests from Docker builds
├── .env.example                    # Template for backend environment variables (copy to .env)
├── .gitignore                      # Excludes .venv, .env*, caches, DB files, node_modules, dist
├── README.md                       # Project overview, setup, security, deployment, and API guide
├── backend/
│   ├── .venv/                      # Isolated Python virtual environment (ignored by Git)
│   ├── Dockerfile                  # Non-root Python 3.12 single-worker Uvicorn container image
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py                 # FastAPI entry point, SafeErrorMiddleware, CORS, httpx log suppression, startup DB init
│   │   ├── core/
│   │   │   ├── __init__.py
│   │   │   ├── auth.py             # Clerk JWKS/JWT signature, issuer, exp/nbf, aud/azp & sub verification
│   │   │   ├── config.py           # Secure .env loader, PostgreSQL URL normalization, production guards & Settings
│   │   │   └── rate_limit.py       # Upstash Redis sliding-window limits, trusted-proxy IP parser & sanitized diagnostics
│   │   ├── db/
│   │   │   ├── __init__.py
│   │   │   ├── database.py         # SQLAlchemy Engine (PostgreSQL pool_pre_ping / SQLite FK PRAGMA & legacy migration)
│   │   │   ├── models.py           # ResearchHistoryORM, ConversationORM, ConversationMessageORM, WorkflowSnapshotORM
│   │   │   └── repository.py       # Owner-scoped HistoryRepository CRUD, deduplication & atomic commits
│   │   ├── services/
│   │   │   ├── __init__.py
│   │   │   ├── gemini_client.py    # google-genai Interactions API, shared deadline, jittered retries & sanitized logs
│   │   │   └── web_search.py       # TavilySearchProvider, URL validation, safe generic errors & allowlisted diagnostics
│   │   ├── api/
│   │   │   ├── __init__.py
│   │   │   ├── dependencies.py     # Auth (`get_current_user`), rate limit (`enforce_ai_rate_limit`), DB error map
│   │   │   ├── health.py           # Authenticated GET /health/redis read-only PING endpoint
│   │   │   ├── plan.py             # POST /plan endpoint (Team Manager, JWT protected)
│   │   │   ├── research.py         # POST /research endpoint (Research Agent + DB save, JWT + rate-limited)
│   │   │   ├── workflow.py         # POST /workflow & SSE POST /workflow/stream (15s keepalive, JWT + rate-limited)
│   │   │   ├── history.py          # POST/GET/DELETE /history endpoints (owner-scoped)
│   │   │   └── conversations.py    # POST/GET/DELETE /conversations and /messages (owner-scoped)
│   │   └── agents/
│   │       ├── __init__.py
│   │       ├── base.py             # BasePlanner, BaseResearchProvider, BaseWriterProvider, BaseReviewerProvider, BaseSpecialistAgent
│   │       ├── models.py           # Data models, workflow statuses, shared validation, exceptions
│   │       ├── team_manager.py     # RuleBasedPlanner and TeamManagerAgent
│   │       ├── research_agent.py   # Modular ResearchAgent producing structured reports
│   │       ├── writer_agent.py     # Modular WriterAgent generating Markdown study notes
│   │       ├── reviewer_agent.py   # Modular ReviewerAgent scoring quality & suggesting edits
│   │       └── orchestrator.py     # MultiAgentOrchestrator coordinating the 4-agent pipeline
│   ├── tests/
│   │   ├── __init__.py
│   │   ├── test_auth_ownership_ratelimit.py # Clerk JWT, owner isolation, migration, Upstash limits & diagnostics
│   │   ├── test_config.py          # Environment & secret-safety unit tests
│   │   ├── test_database.py        # Isolated SQLite history, snapshots & conversation API tests
│   │   ├── test_deploy_config.py   # Dockerfile, .dockerignore, vercel.json & /health deployment tests
│   │   ├── test_error_handling.py  # SafeErrorMiddleware, CORS-on-500, route-template & httpx log suppression tests
│   │   ├── test_gemini_integration.py # Mocked Gemini retries, shared deadline, jitter & sanitized logging tests
│   │   ├── test_orchestrator.py    # Mocked MultiAgentOrchestrator pipeline & revision loop tests
│   │   ├── test_plan_api.py        # Integration tests for /health and /plan
│   │   ├── test_redis_health.py    # Authenticated GET /health/redis success, 401 & 503 tests
│   │   ├── test_research_agent.py  # Mocked Gemini & ResearchAgent unit tests
│   │   ├── test_research_api.py    # Integration tests for /research, /plan, and /health
│   │   ├── test_reviewer_agent.py  # Sample & mocked ReviewerAgent unit tests
│   │   ├── test_team_manager.py    # Team Manager unit tests
│   │   ├── test_web_search.py      # Mocked Tavily search, generic errors, API/SSE non-leakage & log tests
│   │   ├── test_workflow_api.py    # Integration tests for /workflow and existing endpoints
│   │   ├── test_workflow_automation.py # Dynamic workflows, progress, and recovery tests
│   │   ├── test_workflow_stream.py # SSE streaming, 15s keepalive, thread-local DB & disconnect tests
│   │   └── test_writer_agent.py    # Mocked WriterAgent unit tests (summary & detailed)
│   └── requirements.txt            # Pinned Python dependencies (includes httpx==0.29.0, httpx2==2.18.1)
└── frontend/
    ├── .env.example                # Frontend VITE_API_BASE_URL & VITE_CLERK_PUBLISHABLE_KEY template
    ├── README.md                   # Frontend setup, environment & test guide
    ├── vercel.json                 # Vercel Vite framework & SPA rewrite config
    ├── index.html
    ├── package.json                # React 19, TypeScript, @clerk/react, Vite, Tailwind, Lucide React
    ├── package-lock.json
    ├── vite.config.ts              # Build guards for localhost URLs and secret keys
    ├── tests/
    │   ├── api.test.ts             # Typed REST/SSE client, Bearer header & 401/429 tests
    │   ├── authState.test.ts       # Clerk publishable key validation & session token tests
    │   ├── workflowProgress.test.ts # Dashboard metrics & Agent progress reducer tests
    │   └── workspaceState.test.ts  # Question validation & snapshot/state helper tests
    └── src/
        ├── App.tsx                 # Dashboard/Studio navigation, state coordination, API calls
        ├── main.tsx                # ClerkProvider, <Show when="signed-in"> auth gate
        ├── index.css               # Tailwind v4 dark theme styles
        ├── types/api.ts            # Exact FastAPI Pydantic & SSE TypeScript interfaces
        ├── services/api.ts         # Typed REST + SSE client with Clerk Bearer token injection
        ├── utils/
        │   ├── authState.ts        # Clerk key validation & session token error mapping
        │   ├── workflowProgress.ts # Honest stage state reducers, workflow catalog & Dashboard stats
        │   └── workspaceState.ts   # Input validation, message matching & delete state helpers
        └── components/
            ├── AgentStatusCards.tsx # Team Manager, Research, Writer & Reviewer status cards
            ├── AuthGate.tsx        # Config error, loading, failed & Clerk SignIn/SignUp landing UI
            ├── ChatThread.tsx      # Research Studio thread, plan preview, messages & alerts
            ├── DashboardView.tsx   # Project status, owner DB totals, manual Redis PING, modes & recent sessions
            ├── PromptInput.tsx     # Multiline composer, mode/scope/search toggles & Plan preview
            ├── ResearchReportCard.tsx # Report sections, sources, study notes & review scorecard
            ├── Sidebar.tsx         # Brand header, Dashboard nav, collapse toggle, chats & reports
            └── WorkflowPipeline.tsx # 4-stage visual pipeline, % bar & backend execution log
```

## Setup Instructions

### 1. Install Backend Dependencies

Open PowerShell in `d:\AI-Agent-Team2`:

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Configure Your Gemini API Key Securely

1. Copy `.env.example` to `.env` (in either the project root `d:\AI-Agent-Team2\.env` or `d:\AI-Agent-Team2\backend\.env`):
   ```powershell
   copy .env.example .env
   ```
2. Open `.env` and replace `your_gemini_api_key_here` with your key from [Google AI Studio](https://aistudio.google.com/apikey):
   ```dotenv
   GEMINI_API_KEY=your_actual_key_here
   GEMINI_MODEL=gemini-4-hydrogen
   GEMINI_TIMEOUT_SECONDS=30.0
   GEMINI_MAX_RETRIES=2
   GEMINI_RETRY_DELAY_SECONDS=0.5
   GEMINI_MAX_OUTPUT_TOKENS=2048
   GEMINI_THINKING_LEVEL=medium

   # Optional Day 9 Web Search (Tavily)
   TAVILY_API_KEY=your_tavily_api_key_here
   WEB_SEARCH_PROVIDER=tavily
   WEB_SEARCH_MAX_RESULTS=5
   WEB_SEARCH_TIMEOUT_SECONDS=15
   WEB_SEARCH_DEPTH=basic

   # Database configuration: SQLite locally, Neon PostgreSQL in production (postgres:// -> postgresql+psycopg://)
   DATABASE_URL=sqlite:///./ai_agent_team.db

   # Day 11 / Day 14 CORS & Runtime Security
   CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,http://127.0.0.1:4173
   APP_ENV=development
   TRUST_PROXY_HEADERS=false

   # Day 14 Clerk JWT Verification (public JWKS only — never store Clerk secret keys here)
   CLERK_ISSUER=https://your-instance.clerk.accounts.dev
   # CLERK_JWKS_URL=https://your-instance.clerk.accounts.dev/.well-known/jwks.json
   # CLERK_AUTHORIZED_PARTIES=http://127.0.0.1:5173,http://localhost:5173

   # Day 14 Upstash Redis Distributed Rate Limiting (production fails closed with 503 if unset)
   # UPSTASH_REDIS_REST_URL=https://your-redis-url.upstash.io
   # UPSTASH_REDIS_REST_TOKEN=your_upstash_redis_rest_token_here
   # RATE_LIMIT_ALLOW_DEV_PASSTHROUGH=true  # Development-only opt-in when running locally without Redis
   ```
3. Never commit `.env` to Git—`.gitignore` already blocks `.env` and `.env.*` (keeping `.env.example` and `frontend/.env.example`).
4. To enable live web search, get a free Tavily API key from [Tavily](https://app.tavily.com/) and replace `your_tavily_api_key_here`.

#### Configurable Gemini, Search, Auth & Rate-Limit Settings

| Variable | Default | Allowed Range / Values | Purpose |
| :--- | :--- | :--- | :--- |
| `GEMINI_MODEL` | `gemini-4-hydrogen` | Non-empty Gemini model name | Model used by `ResearchAgent` (code/config default; deployed Render production uses `gemini-helium`) |
| `GEMINI_TIMEOUT_SECONDS` | `30.0` | `1.0` – `300.0` | Request timeout (also passed in ms to SDK `HttpOptions`) |
| `GEMINI_MAX_RETRIES` | `2` | `0` – `5` | Automatic retries for transient `429`/`5xx`/timeout errors |
| `GEMINI_RETRY_DELAY_SECONDS` | `0.5` | `0.0` – `10.0` | Base delay for exponential retry backoff (`delay * 2^attempt`) |
| `GEMINI_MAX_OUTPUT_TOKENS` | `2048` | `256` – `16384` | Token limit for model thinking + JSON output |
| `GEMINI_THINKING_LEVEL` | `medium` | `minimal`, `low`, `medium`, `high`, `xhigh` | Reasoning effort for Interactions API |
| `TAVILY_API_KEY` | `None` (unset) | Valid Tavily key (`tvly-...`) | Enables automatic live web search (`Authorization: Bearer ...`) |
| `WEB_SEARCH_PROVIDER` | `tavily` | `tavily` | Search backend used by `ResearchAgent` |
| `WEB_SEARCH_MAX_RESULTS` | `5` | `1` – `10` | Maximum search sources retrieved per question |
| `WEB_SEARCH_TIMEOUT_SECONDS` | `15.0` | `1.0` – `60.0` | Timeout in seconds for web search HTTP requests |
| `WEB_SEARCH_DEPTH` | `basic` | `basic`, `advanced` | Tavily search depth preset |
| `DATABASE_URL` | `sqlite:///./ai_agent_team.db` | Valid SQLAlchemy URL | Local SQLite DB file by default; Neon PostgreSQL (`postgres://` / `postgresql://`, auto-normalized to `postgresql+psycopg://`) in production |
| `CORS_ORIGINS` | Localhost dev/preview origins | Comma-separated origins (no `*` in `production`) | Allowed browser origins for FastAPI CORS |
| `APP_ENV` | `development` | `development`, `test`, `production` | Controls production safety guards (`CORS`, dev rate-limit block) |
| `TRUST_PROXY_HEADERS` | `false` | `true` / `false` (`RENDER=true` also enables) | Trusts proxy-appended client IP headers cleanly for IP burst limits |
| `CLERK_ISSUER` | `None` (unset) | Clerk Frontend API / issuer URL | Required to verify Clerk JWT signatures (returns `503` if missing) |
| `CLERK_JWKS_URL` | Derived from `CLERK_ISSUER` | `https://.../.well-known/jwks.json` | Optional override for Clerk JWKS URL (`5m` default cache TTL) |
| `CLERK_AUDIENCE` / `CLERK_AUTHORIZED_PARTIES` | `None` / `()` | Strings / comma-separated origins | Optional `aud` and `azp` origin verification on Clerk JWTs |
| `CLERK_JWKS_CACHE_TTL_SECONDS` | `300` | `30` – `86400` | JWKS signing-key cache lifetime in seconds |
| `UPSTASH_REDIS_REST_URL` & `UPSTASH_REDIS_REST_TOKEN` | `None` (unset) | Upstash REST URL & token | Shared distributed Redis rate limiter (required in `production`) |
| `RATE_LIMIT_PER_MINUTE` / `RATE_LIMIT_PER_DAY` | `10` / `100` | Positive integers | Per-user AI request quotas across `/research`, `/workflow`, `/workflow/stream` |
| `RATE_LIMIT_IP_BURST_REQUESTS` / `..._WINDOW_SECONDS` | `20` / `60` | Positive integers | Short-window IP burst quota before per-user quotas |
| `RATE_LIMIT_ALLOW_DEV_PASSTHROUGH` | `false` | `true` / `false` (forbidden in `production` / `RENDER` / `VERCEL`) | Explicit local-dev opt-in to run `/research` & `/workflow*` without Redis |

> **Authentication, External Keys & Offline Behavior:**
> - `GET /` and `GET /health` are public and succeed without API keys, Clerk config, or Redis.
> - All other endpoints require a valid `Authorization: Bearer <Clerk JWT>` token (returning `HTTP 401` on missing/invalid tokens or `HTTP 503` if `CLERK_ISSUER` is unconfigured).
> - `/research`, `/workflow`, and `/workflow/stream` also enforce Upstash Redis rate limits (`HTTP 429` + `Retry-After` when exceeded, `HTTP 503` if Redis is unavailable unless `APP_ENV=development` + `RATE_LIMIT_ALLOW_DEV_PASSTHROUGH=true` locally).
> - Automated backend/frontend tests mock Clerk JWKS, Upstash Redis, Gemini, and Tavily cleanly offline. Live `POST /research` / `POST /workflow*` calls without `GEMINI_API_KEY` fail cleanly (`HTTP 503` on `/research`; `"missing_api_key"` status on `/workflow`) rather than fabricating results.

### 3. Start the FastAPI Server

From `d:\AI-Agent-Team2\backend` (with `.venv` activated):

```powershell
uvicorn app.main:app --reload
```

Or directly from the project root `d:\AI-Agent-Team2`:

```powershell
.\backend\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload
```

Open **http://127.0.0.1:8000/docs** in your browser to explore Swagger UI.

### 4. Start the React Frontend (Days 11–14)

In a second PowerShell window from `d:\AI-Agent-Team2\frontend`:

```powershell
# Install frontend dependencies once
npm.cmd install

# Required for Clerk login locally: copy frontend/.env.example to frontend/.env.local
# and set VITE_CLERK_PUBLISHABLE_KEY=pk_test_...
copy .env.example .env.local

# Start Vite dev server (http://127.0.0.1:5173)
npm.cmd run dev

# Build production bundle (dist/)
npm.cmd run build
```

## Demo Walkthrough

### Live Production Walkthrough

1. **Open the app:** Visit https://ai-agent-team-five.vercel.app/ *(if the Render Free-tier backend has spun down after ~15 minutes idle, allow ~25–50s for the first wake-up)*.
2. **Sign in via Clerk:** Authenticate with a test or demo account to unlock the workspace.
3. **Inspect the Overview Dashboard:** Confirm **Backend Online** (`AI Agent Team Backend v0.1.0`), owner-scoped conversation and history totals, 4-agent status overview, and available workflow modes.
4. **Check Redis Connectivity (read-only):** Click **Check Redis** → observe `Checking...` → `Reachable` (`Redis responded to PING.`). No tokens or secrets are displayed or stored.
5. **Preview a Team Plan (`POST /plan` — no AI call):** Open **Research Studio**, select **Full Team Workflow**, enter a question (e.g., `"Explain Python generators for a beginner"`), and click **Preview Team Plan** to view the Team Manager's routing.
6. **Run a Multi-Agent Workflow (`POST /workflow/stream`):** Submit a prompt with web search set to `Auto`, `On`, or `Off` and watch real-time SSE stage updates across **Team Manager → Research → Writer → Reviewer**, followed by structured Markdown study notes, the snippet-only source verification notice, and the 5-category review scorecard.
7. **Reload & Persistence:** Reopen saved sessions from the sidebar **Chats** and **Reports** lists to verify PostgreSQL-backed reload of messages, linked reports, and workflow snapshots, and use **Delete** to confirm cleanup.

### Local Offline Verification (No API Keys Required)

Run the mocked backend tests (last verified: `171/171`), frontend tests (last verified: `20/20`), and frontend production build using the commands in [Running Tests](#running-tests) below.

## API Endpoints & Examples (17 Implemented Endpoints)

- `GET /` *(Public)* — Return API welcome metadata and documentation/health links.
- `GET /health` *(Public)* — Check whether the backend service is running (`200 OK`, no auth/AI keys needed).
- `GET /health/redis` *(Clerk JWT required, no rate limit)* — Synchronous threadpool read-only Upstash Redis `PING` using the 5-second client timeout. Returns `HTTP 200` `{"status":"ok","redis":"reachable"}` on `PONG`, `HTTP 401` on missing/invalid auth, or safe `HTTP 503` (`"Redis service is not configured."` / `"Redis service is unavailable."`, or Clerk auth `503` if auth is unconfigured/unreachable).
- `POST /plan` *(Clerk JWT required)* — Ask the Team Manager Agent to route a question and prepare a workflow plan.
- `POST /research` *(Clerk JWT + Upstash rate limit)* — Ask the Research Agent to generate a structured research report (auto-saves to history by default).
- `POST /workflow` *(Clerk JWT + Upstash rate limit)* — Run the dynamic 4-agent pipeline (`Team Manager → Research → Writer → Reviewer → Final Output`) and optionally persist reports + `workflow_snapshots`.
- `POST /workflow/stream` *(Clerk JWT + Upstash rate limit)* — Execute a dynamic multi-agent workflow on a background thread with a thread-local DB session, streaming real-time Server-Sent Events (`team_manager`, `plan`, `research`, `writer`, `reviewer`, `result`, `error`) plus `: keepalive` heartbeat comments every `15s` (`SSE_KEEPALIVE_INTERVAL_SECONDS = 15.0`) without simulated timers.
- `POST /history` *(Clerk JWT required, owner-scoped)* — Save a structured research report manually (deduplicates per user via `(owner_user_id, content_hash)`).
- `GET /history` *(Clerk JWT required, owner-scoped)* — List the authenticated user's saved research history with `limit` / `offset` pagination.
- `GET /history/{research_id}` *(Clerk JWT required, owner-scoped)* — Fetch one complete saved research report by UUID (`404` if foreign/missing).
- `DELETE /history/{research_id}` *(Clerk JWT required, owner-scoped)* — Delete one saved research report by UUID (`404` if foreign/missing).
- `POST /conversations` *(Clerk JWT required, owner-scoped)* — Create a new conversation session owned by the verified JWT `sub`.
- `GET /conversations` *(Clerk JWT required, owner-scoped)* — List the authenticated user's conversations ordered by `updated_at` with pagination.
- `GET /conversations/{conversation_id}` *(Clerk JWT required, owner-scoped)* — View owned conversation metadata and chronological messages (including persisted `workflow_snapshots`).
- `POST /conversations/{conversation_id}/messages` *(Clerk JWT required, owner-scoped)* — Add a `user`, `assistant`, or `system` message (and verify ownership if linking `research_id`).
- `GET /conversations/{conversation_id}/messages` *(Clerk JWT required, owner-scoped)* — Retrieve owned conversation messages in chronological order.
- `DELETE /conversations/{conversation_id}` *(Clerk JWT required, owner-scoped)* — Delete an owned conversation and cascade-delete its messages and `workflow_snapshots`.

### Example: `POST /research`

**Request:**
```json
{
  "question": "How does photosynthesis convert sunlight into chemical energy?",
  "context": "",
  "use_web_search": true,
  "max_search_results": 3
}
```

**Success Response (`HTTP 200` when `GEMINI_API_KEY` and `TAVILY_API_KEY` are configured):**
```json
{
  "question": "How does photosynthesis convert sunlight into chemical energy?",
  "title": "How Photosynthesis Converts Sunlight into Chemical Energy",
  "request_summary": "Explains the two main stages plants use to capture sunlight and build glucose.",
  "sections": [
    {
      "heading": "Light-Dependent Reactions",
      "key_points": [
        "Occur in the thylakoid membranes of chloroplasts.",
        "Chlorophyll absorbs light energy to split water molecules and produce ATP and NADPH."
      ]
    },
    {
      "heading": "The Calvin Cycle",
      "key_points": [
        "Takes place in the chloroplast stroma.",
        "Uses ATP and NADPH to convert carbon dioxide into glucose."
      ]
    }
  ],
  "conclusion": "Photosynthesis transforms light energy into stored chemical bonds inside glucose.",
  "mode": "gemini",
  "model": "gemini-4-hydrogen",
  "sources": [
    {
      "title": "Photosynthesis Overview — OpenStax Biology",
      "url": "https://openstax.org/books/biology-2e/pages/8-1-overview-of-photosynthesis",
      "description": "Sunlight provides the energy plants use to synthesize carbohydrates from carbon dioxide and water.",
      "provider": "tavily"
    }
  ],
  "knowledge_basis": "web_search_and_gemini",
  "web_search_used": true,
  "sources_opened_verified": false,
  "source_verification_note": "Web search retrieved source titles, URLs, and short snippets only; source web pages were not opened or independently fact-checked."
}
```

**Error Responses:**
- `HTTP 503` when `GEMINI_API_KEY` is missing, `TAVILY_API_KEY` is missing while `"use_web_search": true`, or the configured Gemini model is unavailable.
- `HTTP 504` when the web search request times out.
- `HTTP 502` when Tavily returns an HTTP/network/JSON error or Gemini report generation fails.

## Web Search Architecture & Limitations (Day 9)

1. **`TavilySearchProvider` (`backend/app/services/web_search.py`):** Sends a `POST` request to `https://api.tavily.com/search` using `Authorization: Bearer <TAVILY_API_KEY>` (stdlib `urllib.request`, no extra packages added).
2. **Source Validation & Deduplication (`validate_and_deduplicate_sources`):** Drops malformed/non-HTTP(S) URLs, removes duplicates by normalized host/path/query, and **preserves each first valid original URL verbatim**.
3. **Anti-Hallucination Grounding:** Retrieved titles, URLs, and short snippets are sent to Gemini with instructions to distinguish snippet facts from general AI knowledge and never invent URLs. `ResearchAgent` also attaches and cross-checks validated `ResearchSource` objects in Python, rejecting any unretrieved URLs.
4. **Honest Limitations:**
   - **Snippet-only retrieval:** `sources_opened_verified` is always `false`—the backend does not open external web pages or verify primary claims inside linked sites.
   - **Third-party search dependency & quota:** Live web search depends on an external Tavily API key, network connectivity, and Tavily plan rate limits.
   - **Automatic vs. explicit search:** If `use_web_search` is omitted (`null`), `ResearchAgent` searches automatically only when `TAVILY_API_KEY` is set in `.env`. Pass `"use_web_search": false` to bypass search cleanly or `"use_web_search": true` to require it.

## Writer Agent (Day 4)

`WriterAgent` (in `backend/app/agents/writer_agent.py`) converts structured `ResearchReport` output from `ResearchAgent` into organized Markdown study notes:

- **Summary mode (`WritingStyle.SUMMARY` / `"summary"`):** Produces quick revision notes with condensed bullet takeaways per section.
- **Detailed mode (`WritingStyle.DETAILED` / `"detailed"`):** Produces a full study guide with beginner-friendly explanatory paragraphs, all key points, review takeaways, and a conclusion.
- **`BaseSpecialistAgent` support (`writer.run(task, context)`):** Accepts Markdown or plain-text research output from the Research Agent during multi-agent workflows.

```python
from app.agents import WriterAgent, WritingStyle

writer = WriterAgent()
notes = writer.write_notes(research_report, style=WritingStyle.SUMMARY)
print(notes.to_markdown())
```

## Reviewer Agent (Day 5)

`ReviewerAgent` (in `backend/app/agents/reviewer_agent.py`) evaluates both `ResearchReport` and `StudyNotes` objects using a deterministic `LocalReviewerProvider` (no API key required), with a `BaseReviewerProvider` protocol ready for future AI-powered review backends.

- **Five Quality Categories (`0–20` each, `0–100` total):**
  - `clarity` — readability, concise bullet phrasing, and avoiding vague filler words.
  - `completeness` — title, overview, multi-section depth, bullet density, and conclusion.
  - `relevance` — keyword alignment with the original user question.
  - `repetition` — detecting duplicate headings, overlapping bullet points, and repeated conclusions.
  - `organization` — descriptive non-generic headings, balanced section sizes, and clear flow.
- **Honest Verification Notice:** `LocalReviewerProvider` checks structure and writing quality only (`factual_accuracy_verified=False`) and explicitly reports that factual accuracy has not been checked against external sources.

```python
from app.agents import ReviewerAgent, WriterAgent, WritingStyle

writer = WriterAgent()
reviewer = ReviewerAgent()

notes = writer.write_notes(research_report, style=WritingStyle.DETAILED)
review = reviewer.review(notes)

print(f"Score: {review.quality_score}/100")
print(review.to_markdown())
```

## Multi-Agent Orchestrator (Day 6)

`MultiAgentOrchestrator` (in `backend/app/agents/orchestrator.py`) coordinates all four agents using typed structured data (`TeamPlan` → `ResearchReport` → `StudyNotes` → `ReviewReport` → `WorkflowFinalOutput`) rather than converting everything to plain text between stages:

```text
User Question ─▶ Team Manager (TeamPlan)
                      │
                      ▼
               Research Agent (ResearchReport)
                      │
                      ▼
                Writer Agent (StudyNotes) ◀──┐
                      │                      │ (auto_revise if important issues,
                      ▼                      │  capped by max_revisions <= 3)
               Reviewer Agent (ReviewReport) ┘
                      │
                      ▼
                Final Output (Markdown + quality score + disclaimer)
```

- **Per-Stage Status Tracking (`selected` + `StageStatus`):** Every stage (`team_manager`, `research`, `writer`, `reviewer`) records `completed`, `failed`, `skipped` (if an upstream step failed), or `not_selected` (when skipped intentionally to prevent unnecessary agent execution).
- **Progress Tracking (`WorkflowProgress`):** Reports `total_selected_agents`, `completed_agents`, `percent_complete`, `current_stage`, and a chronological `events` log (plus optional `progress_callback`).
- **Graceful Error Handling & Recovery:** Failures are captured in `WorkflowResult` (`"completed"`, `"completed_with_recovery"`, `"partial_failure"`, or `"failed"`). Setting `recover_on_error=True` enables built-in fallback recovery for planner/writer/reviewer/revision failures while never inventing fake research.
- **Bounded Revision Loop:** In `full_multi_agent` mode, set `auto_revise=True` and `max_revisions` (`0–3`, default `1`) to regenerate study notes using reviewer feedback when important issues are found.

### SSE Streaming, Reliability & Security Hardening

- **SSE Keepalive & Thread Isolation (`backend/app/api/workflow.py`):** `POST /workflow/stream` runs the orchestrator on a background thread with its own database session (`_open_stream_repository`), emits real stage/plan/result/error events, sends `: keepalive` comments every `15s` while waiting (`asyncio.wait_for`), stops pushing on client disconnect, and logs sanitized `workflow_stream_failed` events (exception class name and HTTP status only). The frontend falls back to `POST /workflow` only on `405` or route `404`.
- **Gemini Shared Deadline & Diagnostics (`backend/app/services/gemini_client.py`):** Computes a shared per-request wall-clock deadline from `GEMINI_TIMEOUT_SECONDS` across both `models.get` and `interactions.create`, caps per-attempt timeouts to remaining budget, uses bounded retries with 50%–100% equal jitter, and emits allowlisted `gemini_request_succeeded` / `gemini_request_failed` logs without prompts, keys, JWTs, or response bodies.
- **Tavily Error Sanitization (`backend/app/services/web_search.py`):** Replaces raw `URLError`, `OSError`, generic `Exception`, custom `WebSearchError`, and custom `SearchTimeoutError` messages with fixed safe generic strings (preserving exception types, `from exc` chaining, and safe static HTTP error messages) so internal hostnames, credentials, paths, or upstream bodies cannot leak into `/research`, `/workflow`, `/workflow/stream`, or persisted conversation records. Emits one allowlisted diagnostic log per search attempt.
- **Global Exception Handling & Log Hygiene (`backend/app/main.py`, `backend/app/core/rate_limit.py`):** Registers `SafeErrorMiddleware` inside `CORSMiddleware` so unexpected `500` responses return generic JSON with CORS headers and route-template-only error logs. Suppresses `httpx` and `httpx2` `INFO` logs to prevent Upstash REST endpoint hostnames from appearing in logs. Logs sanitized `rate_limit_unavailable` events without URLs, tokens, user IDs, or IP addresses.

## Intelligent Workflow Types (Day 7)

| Request Example | Classified `TaskType` | Selected `WorkflowType` | Executed Agents |
| :--- | :--- | :--- | :--- |
| `"Find facts about Python generators"` | `fact_lookup` | `research_only` | Team Manager → Research |
| `"Create flashcards for cellular respiration"` | `study_writing` | `research_and_writing` | Team Manager → Research → Writer |
| `"Write and review a study guide on SQL joins"` | `guided_study` | `research_writing_review` | Team Manager → Research → Writer → Reviewer (single pass) |
| `"How does photosynthesis convert sunlight into energy?"` | `comprehensive_study` | `full_multi_agent` | Team Manager → Research → Writer → Reviewer (+ bounded revisions) |

You can also pass `"workflow_type"` explicitly to `POST /plan` or `POST /workflow` to override automatic classification.

### Example: `POST /workflow`

**Request (Automatic Selection or Explicit Override):**
```json
{
  "question": "How does photosynthesis convert sunlight into chemical energy?",
  "workflow_type": null,
  "writing_style": "detailed",
  "auto_revise": true,
  "max_revisions": 1,
  "min_quality_score": 80,
  "recover_on_error": false
}
```

**Research-Only Request Example (Skips Writer & Reviewer):**
```json
{
  "question": "Research only: what are Python generators?"
}
```

**Success Response (`HTTP 200` when `GEMINI_API_KEY` is configured):**
Returns `execution_status: "completed"`, all 4 `stages`, plus `team_plan`, `research_report`, `study_notes`, `review_report`, and `final_output` (with `quality_score`, Markdown study notes, `factual_accuracy_verified: false`, and `verification_disclaimer`).

**Missing API Key Response (`HTTP 200` graceful failure when `GEMINI_API_KEY` is not configured):**
Returns `execution_status: "failed"`, `error_stage: "research"`, `error_code: "missing_api_key"`, `team_manager: completed`, `research: failed`, `writer: skipped`, `reviewer: skipped`, and `research_report: null` (never inventing fake research).

## Database & Conversation History (Day 10)

### Database Architecture

- **Configuration & Lifecycle (`backend/app/db/database.py`, `backend/app/core/config.py`):** Reads `DATABASE_URL` via `Settings`, defaulting to `backend/ai_agent_team.db` locally. Production uses **Neon PostgreSQL** (`psycopg[binary]==3.3.11` is already installed in `backend/requirements.txt`); `normalize_database_url()` automatically converts `postgres://` and `postgresql://` schemes to `postgresql+psycopg://`, and SQLAlchemy enables `pool_pre_ping=True`. For SQLite, the engine enables `PRAGMA foreign_keys=ON`. FastAPI's `lifespan` startup initializes tables via `init_database()`.
- **ORM Models (`backend/app/db/models.py`):**
  - `research_history` (`ResearchHistoryORM`): Stores `id` (UUID), indexed `owner_user_id` (from Clerk JWT `sub`), `content_hash` with composite `UNIQUE(owner_user_id, content_hash)` per-user deduplication, `question`, `title`, `request_summary`, `sections_json`, `conclusion`, `mode`, `model`, `web_search_used`, `sources_json`, `knowledge_basis`, `sources_opened_verified`, `source_verification_note`, and `created_at`.
  - `conversations` (`ConversationORM`): Stores `id` (UUID), indexed `owner_user_id`, `title`, `created_at`, and `updated_at`.
  - `conversation_messages` (`ConversationMessageORM`): Stores `id` (UUID), `conversation_id` (cascade FK), `sequence` (chronological index), `role`, `content`, nullable `research_id` FK (`ON DELETE SET NULL`), and `created_at`.
  - `workflow_snapshots` (`WorkflowSnapshotORM`): Stores `id` (UUID), unique `message_id` (cascade FK), nullable `research_id` FK (`ON DELETE SET NULL`), `workflow_json` (study notes, review scorecard, stages), and `created_at`.
- **Safe Legacy Migration (SQLite only):** `_migrate_sqlite_schema_if_needed()` upgrades pre-Day-14 local SQLite databases idempotently on startup (`PRAGMA foreign_keys=ON` verified afterward), preserving pre-existing unowned rows intact with `owner_user_id = NULL` (inaccessible via API until explicit migration).
- **Repository Separation (`backend/app/db/repository.py`):** `HistoryRepository` isolates all SQL queries, input validation, SHA-256 deduplication, atomic multi-table persistence (`persist_interaction`), and safe `DatabaseError` wrapping away from agents and HTTP routes.
- **API Failure Safety:** Calling `POST /research` or `POST /workflow` with `"save_to_history": true` (default) or a `"conversation_id"` returns `HTTP 500` if persistence fails—never returning a false `HTTP 200` success response.

### Local Database Setup & Inspecting Stored History

1. Tables are created automatically when FastAPI starts (`uvicorn app.main:app --app-dir backend --reload`).
2. `backend/*.db` files are ignored by `.gitignore` so local data is never committed.
3. To inspect saved history via API, open Swagger UI at **http://127.0.0.1:8000/docs** or query `GET /history?limit=10&offset=0`.
4. *(Local SQLite dev only)* To inspect the local SQLite file directly from PowerShell (from `d:\AI-Agent-Team2`):
   ```powershell
   .\backend\.venv\Scripts\python.exe -c "import sqlite3; conn=sqlite3.connect('backend/ai_agent_team.db'); print(conn.execute('SELECT id, title, created_at FROM research_history ORDER BY created_at DESC LIMIT 5').fetchall())"
   ```

### Example: Save & Paginate Research History

**`POST /history` Request:**
```json
{
  "question": "How does photosynthesis convert sunlight into chemical energy?",
  "title": "Photosynthesis Overview",
  "request_summary": "Explains light reactions and the Calvin cycle.",
  "sections": [
    {
      "heading": "Light Reactions",
      "key_points": [
        "Chlorophyll captures solar energy inside thylakoid membranes.",
        "Water molecules split to produce ATP, NADPH, and oxygen."
      ]
    }
  ],
  "conclusion": "Photosynthesis stores light energy as chemical bonds in glucose.",
  "mode": "gemini",
  "model": "gemini-4-hydrogen",
  "sources": [],
  "knowledge_basis": "gemini_general_knowledge",
  "web_search_used": false
}
```

**`POST /history` Response (`HTTP 201` on create, `HTTP 200` with `"duplicate": true` on repeat):**
```json
{
  "id": "b6d9f1b4-3c6b-4b24-9c42-9b8f38d58c1a",
  "question": "How does photosynthesis convert sunlight into chemical energy?",
  "title": "Photosynthesis Overview",
  "saved": true,
  "duplicate": false,
  "created_at": "2026-12-20T14:30:00Z"
}
```

**`GET /history?limit=5&offset=0` Response:** Returns `{ "items": [...], "total": 1, "limit": 5, "offset": 0, "has_more": false }`.

### Example: Conversations & Chronological Messages

```powershell
# 1. Create a conversation
POST /conversations
{"title": "Biology Study Session"}

# 2. Add messages or pass "conversation_id" to POST /research or POST /workflow
POST /conversations/{conversation_id}/messages
{"role": "user", "content": "Explain the Calvin cycle step by step."}

# 3. Retrieve messages in chronological order
GET /conversations/{conversation_id}/messages
```

- Invalid UUID format on `{research_id}` or `{conversation_id}` returns `HTTP 400`; nonexistent valid UUIDs return `HTTP 404`.

### Database Limitations & Data Isolation

- **Per-user isolation enforced:** All conversation, message, workflow snapshot, and research history queries filter strictly by the verified Clerk JWT `sub` (`owner_user_id`); cross-user ID lookups or ID attachment attempts return `HTTP 404`. Legacy pre-Day-14 local SQLite records (`owner_user_id IS NULL`) remain inaccessible via API.
- **PostgreSQL production & SQLite local fallback:** Production uses managed **Neon PostgreSQL** (`psycopg[binary]==3.3.11` is already included in `backend/requirements.txt`). Local SQLite remains single-writer (`--workers 1`) and is intended only for local development and isolated automated tests.
- **Deferred database hardening:** PostgreSQL `connect_timeout`/`statement_timeout`, startup connection retry logic, and dedicated Alembic schema migrations are not yet implemented.
- **No semantic vector search (`ChromaDB`) yet:** Queries currently use relational/chronological pagination rather than vector embeddings or RAG indexing.

## React Frontend, Dashboard & Agent Progress UI

- **API & Streaming Layer (`frontend/src/services/api.ts` & `src/types/api.ts`):** Uses `VITE_API_BASE_URL` (default `http://127.0.0.1:8000` in dev/test only), mirrors FastAPI schemas strictly without inventing fields, consumes `POST /workflow/stream` SSE events with automatic `POST /workflow` fallback (`405` / route `404` only), surfaces real backend errors, and renders source links verbatim.
- **Dashboard (`DashboardView.tsx` & `utils/workflowProgress.ts`):** Displays the project title, live `GET /health` application status/version, owner-scoped database counts (`total` from `GET /conversations` and `GET /history`, plus web-grounded count across loaded reports), live 4-agent status overview, clickable `Available Workflow Modes`, `Recent Research Sessions`, `Recent Conversations`, starter prompts, and a manual **Check Redis** diagnostic (`GET /health/redis` — `Not checked` / `Checking...` / `Reachable` / `Unavailable` / `Error`, never auto-polling, synchronous `isCheckingRef` double-click guard, unmount `AbortController`, Redis-specific vs auth/generic `503` classification, strict `200` payload validation, and ARIA live announcements).
- **Visual Workflow & Agent Progress UI (`WorkflowPipeline.tsx` & `AgentStatusCards.tsx`):**
  - Displays the 4-stage pipeline (`Team Manager → Research → Writer → Reviewer`) with an overall status badge, workflow type (`research_only`, `research_and_writing`, `research_writing_review`, `full_multi_agent`), completion percentage bar, revision counter, recovery actions, and collapsible backend `progress.events` log.
  - Renders dedicated status cards for **Team Manager Agent**, **Research Agent**, **Writer Agent**, and **Reviewer Agent** supporting real **Waiting**, **Running**, **Completed**, **Skipped** (`Not Selected` vs. skipped downstream), and **Failed** states, along with assigned tasks, execution results, attempt counts, and error/recovery hints.
- **Workspace Components (`frontend/src/components/`):**
  - `Sidebar.tsx`: App logo, **Dashboard** shortcut, collapsible rail (`lg`), mobile drawer, **New Research**, **New Conversation**, switchable **Chats** (`GET/DELETE /conversations`) and **Reports** (`GET/DELETE /history`) lists.
  - `ChatThread.tsx`: Hosts live Workflow Pipeline + Agent Cards, `POST /plan` Team Manager preview, chronological conversation messages, saved report viewer, and dismissible alerts.
  - `ResearchReportCard.tsx`: Structured headings/key points, source citations with verification notice, expandable **Study Notes**, and expandable **Review Scorecard** (5 category scores `/20`, strengths, weaknesses, disclaimer).
  - `PromptInput.tsx`: Multiline textarea (`Enter` to send, `Shift+Enter` for newline), empty validation, mode toggle (`POST /research` vs. `POST /workflow/stream`), workflow scope selector (`Auto`, `Research Only`, `Research + Write`, `Single Pass`, `Full Team`), **Preview Team Plan** (`POST /plan`), and `Auto`/`On`/`Off` web search controls.

### Screenshots *(Planned — Not Yet Captured)*

Screenshots will be added under `docs/screenshots/` using a demo/sanitized account (no emails, tokens, headers, or private data):

- `docs/screenshots/01-auth-landing.png` — Clerk sign-in landing screen *(placeholder)*
- `docs/screenshots/02-dashboard-redis-reachable.png` — Overview Dashboard showing `Backend Online` and **Redis Connectivity: Reachable** *(placeholder)*
- `docs/screenshots/03-team-plan-preview.png` — Research Studio `POST /plan` routing preview *(placeholder)*
- `docs/screenshots/04-workflow-stream-pipeline.png` — 4-stage `WorkflowPipeline` and `AgentStatusCards` during/after SSE execution *(placeholder)*
- `docs/screenshots/05-report-notes-review.png` — Completed `ResearchReportCard` with Study Notes and Review Scorecard *(placeholder)*
- `docs/screenshots/06-mobile-dashboard.png` — Optional mobile responsive layout check *(placeholder)*

## Production Deployment (Live)

The application runs on a split **Vercel (Frontend)** + **Render Docker Web Service (Backend)** + **Neon PostgreSQL** + **Upstash Redis** + **Clerk** architecture.

### Backend Docker Packaging & Render Configuration

- **Live Backend:** https://ai-agent-team-api.onrender.com (Render Free Docker Web Service, `Auto-Deploy: Off`, Health Check Path: `/health`).
- **Dockerfile ([backend/Dockerfile](backend/Dockerfile)):** Uses `python:3.12-slim`, installs pinned dependencies from `backend/requirements.txt` (including `psycopg[binary]==3.3.11`), copies only `backend/app`, creates writable `/app` and `/var/data` directories, switches to a non-root user (`appuser`), reads `PORT` (default `8000`), binds Uvicorn to `0.0.0.0`, omits `--reload`, and runs `--workers 1`.
- **Build context & `.dockerignore` ([.dockerignore](.dockerignore)):** Built from the repository root (`.` context, `backend/Dockerfile` path, Root Directory unset) so `.dockerignore` excludes `.env*` (keeping `.env.example`), `.venv/`, `node_modules/`, `dist/`, `frontend/`, `backend/tests/`, `.git/`, and `*.db`/`*.sqlite*` files:
  ```powershell
  docker build -f backend/Dockerfile -t ai-agent-team-backend .
  ```
- **Why `render.yaml` is withheld:** The Render service is managed manually with `Auto-Deploy: Off` on the Free tier (which spins down after ~15 minutes without external traffic and takes ~25–50s to cold start). Because persistence is offloaded to external **Neon PostgreSQL**, ephemeral container restarts do not lose saved data.
- **Required Render Environment Variables:** `APP_ENV=production`, `TRUST_PROXY_HEADERS` *(automatically enabled when `RENDER=true`)*, `GEMINI_API_KEY`, `TAVILY_API_KEY`, `CLERK_ISSUER`, optional `CLERK_JWKS_URL` / `CLERK_AUDIENCE` / `CLERK_AUTHORIZED_PARTIES`, `UPSTASH_REDIS_REST_URL`, `UPSTASH_REDIS_REST_TOKEN`, `RATE_LIMIT_PER_MINUTE`, `RATE_LIMIT_PER_DAY`, `RATE_LIMIT_IP_BURST_REQUESTS`, `RATE_LIMIT_IP_BURST_WINDOW_SECONDS`, `DATABASE_URL` (Neon Postgres URL), `CORS_ORIGINS=https://ai-agent-team-five.vercel.app` (never commit real keys or wildcard `*`).

### Vercel Frontend Setup

- **Live Frontend:** https://ai-agent-team-five.vercel.app/ (Vercel auto-deploys from `main`).
- **Root Directory:** Configure Vercel Root Directory as `frontend` (Framework Preset: Vite, Output Directory: `dist`).
- **SPA Routing:** [frontend/vercel.json](frontend/vercel.json) rewrites routes cleanly to `/index.html`.
- **Build-Time Environment Variables:** Set `VITE_API_BASE_URL=https://ai-agent-team-api.onrender.com` and `VITE_CLERK_PUBLISHABLE_KEY=pk_...` in Vercel **Environment Variables** before building and redeploy on changes.
- **Safety Checks:** [frontend/vite.config.ts](frontend/vite.config.ts) aborts builds if `VITE_API_BASE_URL` uses `localhost`/`127.0.0.1` in production or if `VITE_CLERK_PUBLISHABLE_KEY` contains a `sk_*` secret key; [frontend/src/services/api.ts](frontend/src/services/api.ts) disables localhost fallback when `PROD` is true.

### Authentication, Per-User Ownership & Distributed Rate Limiting

- **Frontend Auth (`frontend/src/main.tsx`, `src/components/AuthGate.tsx`, `src/utils/authState.ts`):** Wraps the app in Clerk's `<ClerkProvider>`, guards workspace access with `<Show when="signed-in">`, exposes `<SignIn />`, `<SignUp />`, `<UserButton />`, and explicit Sign Out, and attaches fresh short-lived Bearer JWTs via `useAuth().getToken()` to every authenticated REST and SSE (`/workflow/stream`) `fetch()` request. Displays a safe config error if `VITE_CLERK_PUBLISHABLE_KEY` is missing or invalid (`sk_*`), and handles expired/offline sessions cleanly.
- **Backend JWT Verification (`backend/app/core/auth.py`, `backend/app/api/dependencies.py`):** Verifies Clerk RS256/RS384/RS512/PS256 signatures against Clerk's cached JWKS endpoint (`PyJWKClient`), checking `exp`, `nbf`, `iss`, optional `aud`/`azp`, and non-empty `sub`. Keeps `GET /` and `GET /health` public while protecting `/health/redis`, `/plan`, `/research`, `/workflow`, `/workflow/stream`, `/history*`, and `/conversations*` (including nested `/messages`).
- **Per-User Ownership & Isolation (`backend/app/db/`):** `conversations` and `research_history` carry indexed `owner_user_id` derived solely from the verified JWT `sub` (foreign records return `HTTP 404`; report deduplication uses composite `UNIQUE(owner_user_id, content_hash)`). Startup migration preserves pre-existing local SQLite rows intact with `owner_user_id = NULL` (inaccessible via API) and maintains SQLite foreign keys (`PRAGMA foreign_keys=ON`).
- **Upstash Redis Rate Limiting (`backend/app/core/rate_limit.py`):** Applies `10/min` and `100/day` per user plus an IP burst limit (`20/60s` default) on `/research`, `/workflow`, and `/workflow/stream` before running agents, returning `HTTP 429` with `Retry-After`. Production (`APP_ENV=production`) fails closed with `HTTP 503` if Upstash Redis is missing or unreachable; local pass-through (`RATE_LIMIT_ALLOW_DEV_PASSTHROUGH=true`) is permitted **only** when `APP_ENV=development` locally.

## Running Tests

All unit and API tests use mocked data/responses and require **no API keys**:

- **Last Verified Backend Suite:** **`171/171` passing** (`unittest`, 18 test files)
- **Last Verified Frontend Suite:** **`20/20` passing** (`node --test`, 4 test files)
- **Last Verified Frontend Build:** `tsc -b && vite build` passing

```powershell
# Backend unit & API tests (18 files, includes SSE keepalive, Redis health, error handling & Tavily non-leakage)
.\backend\.venv\Scripts\python.exe -B -m unittest discover -s backend\tests -t backend -v

# Frontend TypeScript check & production build
npm.cmd --prefix frontend run build

# Frontend unit tests (API client, Redis health, Clerk auth state, Dashboard metrics, agent progress, workspace state)
npm.cmd --prefix frontend test
```

## Known Limitations

- **Render Free-tier spin-down:** Backend sleeps after ~15 minutes without external traffic (~25–50s wake-up latency or transient edge `502` without CORS headers while waking).
- **Clerk Development instance:** Production currently uses Clerk's Development instance (`pk_test_` / `accounts.dev` issuer) rather than a dedicated Production custom-domain instance.
- **No CI workflow or HTTP security headers yet:** GitHub Actions CI, CSP/`X-Frame-Options`/`X-Content-Type-Options`/`HSTS` headers, and FastAPI body-size limits have not yet been added.
- **Minor UI/backend polish pending:** The Dashboard conversation card still displays `"From SQLite GET /conversations"`, `api.ts` offline wording still references Uvicorn, `enforce_ai_rate_limit` runs before `400`/`404` checks, and `DashboardView.tsx` has no automated DOM component tests (`node --test` covers `services/api.ts` and utils only).
- **Unverified live edge cases:** Live SSE `: keepalive` over Cloudflare/Render on long streams, live `HTTP 429` throttling, and live two-user cross-account isolation have not yet been re-tested on the latest deployed commits.

## License

*No explicit license has been added to this repository, and reuse permissions have not been granted.* **MIT** is recommended for open portfolio sharing, pending selection.
