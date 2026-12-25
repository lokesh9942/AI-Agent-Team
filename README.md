# AI Agent Team – Smart Research & Study Assistant

A multi-agent AI application where specialized AI agents collaborate to research topics, write structured study materials, review content, and answer questions.

> **Current Stage: Day 15 — Final Verification & Portfolio Readiness**
> Complete full-stack multi-agent assistant with FastAPI, SQLite + SQLAlchemy (`owner_user_id` scoping & `workflow_snapshots`), Google Gemini Interactions API, Tavily web search snippets, React 19 + TypeScript + Tailwind CSS v4 frontend, Clerk authentication (`@clerk/react` + JWKS verification via `PyJWT`), Upstash Redis distributed rate limiting, Docker backend packaging, and Vercel frontend configuration.

## Implemented Tech Stack

- **Backend:** Python 3.12, FastAPI, Uvicorn, Google Gen AI SDK (`google-genai`), SQLAlchemy (`sqlite` local database), `PyJWT[crypto]`, `upstash-ratelimit`, `upstash-redis`, `httpx`, `httpx2`, Python `urllib.request`
- **Authentication:** Clerk (`@clerk/react` frontend SDK + FastAPI JWKS/JWT `RS256`/`RS384`/`RS512`/`PS256` verification)
- **Distributed Rate Limiting:** Upstash Redis REST sliding windows (`10/min` & `100/day` per user, `20/60s` IP burst)
- **Web Search Provider:** Tavily Search REST API (`POST https://api.tavily.com/search`) via `BaseSearchProvider` (snippets only; pages are not opened or fact-checked)
- **Frontend:** React 19, TypeScript, Vite 6, Tailwind CSS 4, Lucide React
- **AI Provider:** Google Gemini API (`gemini-4-hydrogen` default, configurable via `GEMINI_MODEL`)
- **Deferred / Not Implemented:** Semantic vector retrieval (`ChromaDB`) and live external source fact-checking are not implemented in this repository.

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
│   │   ├── main.py                 # FastAPI entry point, strict CORS, startup DB init/migration
│   │   ├── core/
│   │   │   ├── __init__.py
│   │   │   ├── auth.py             # Clerk JWKS/JWT signature, issuer, exp/nbf, aud/azp & sub verification
│   │   │   ├── config.py           # Secure .env loader, production guards & Settings dataclass
│   │   │   └── rate_limit.py       # Upstash Redis sliding-window rate limits & trusted-proxy IP parser
│   │   ├── db/
│   │   │   ├── __init__.py
│   │   │   ├── database.py         # SQLAlchemy Engine, FK PRAGMA, safe Day 14 SQLite migration, sessions
│   │   │   ├── models.py           # ResearchHistoryORM, ConversationORM, ConversationMessageORM, WorkflowSnapshotORM
│   │   │   └── repository.py       # Owner-scoped HistoryRepository CRUD, deduplication & atomic commits
│   │   ├── services/
│   │   │   ├── __init__.py
│   │   │   ├── gemini_client.py    # Official google-genai Interactions API wrapper
│   │   │   └── web_search.py       # TavilySearchProvider + URL validation & deduplication
│   │   ├── api/
│   │   │   ├── __init__.py
│   │   │   ├── dependencies.py     # Auth (`get_current_user`), rate limit (`enforce_ai_rate_limit`), DB error map
│   │   │   ├── plan.py             # POST /plan endpoint (Team Manager, JWT protected)
│   │   │   ├── research.py         # POST /research endpoint (Research Agent + DB save, JWT + rate-limited)
│   │   │   ├── workflow.py         # POST /workflow & SSE POST /workflow/stream (JWT + rate-limited)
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
│   │   ├── test_auth_ownership_ratelimit.py # Day 14 Clerk JWT, owner isolation, migration & Upstash limit tests
│   │   ├── test_config.py          # Environment & secret-safety unit tests
│   │   ├── test_database.py        # Isolated SQLite history, snapshots & conversation API tests
│   │   ├── test_deploy_config.py   # Dockerfile, .dockerignore, vercel.json & /health deployment tests
│   │   ├── test_gemini_integration.py # Mocked Gemini retries, timeouts, and validation tests
│   │   ├── test_orchestrator.py    # Mocked MultiAgentOrchestrator pipeline & revision loop tests
│   │   ├── test_plan_api.py        # Integration tests for /health and /plan
│   │   ├── test_research_agent.py  # Mocked Gemini & ResearchAgent unit tests
│   │   ├── test_research_api.py    # Integration tests for /research, /plan, and /health
│   │   ├── test_reviewer_agent.py  # Sample & mocked ReviewerAgent unit tests
│   │   ├── test_team_manager.py    # Team Manager unit tests
│   │   ├── test_web_search.py      # Mocked Tavily search, URL checks, and API tests
│   │   ├── test_workflow_api.py    # Integration tests for /workflow and existing endpoints
│   │   ├── test_workflow_automation.py # Dynamic workflows, progress, and recovery tests
│   │   ├── test_workflow_stream.py # SSE workflow streaming, thread-local DB & disconnect tests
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
            ├── DashboardView.tsx   # Project status, owner DB totals, modes & recent sessions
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

   # Day 10 Database configuration (SQLite + SQLAlchemy)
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
| `GEMINI_MODEL` | `gemini-4-hydrogen` | Non-empty Gemini model name | Model used by `ResearchAgent` |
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
| `DATABASE_URL` | `sqlite:///./ai_agent_team.db` | Valid SQLAlchemy URL | SQLite DB file (or persistent disk / managed DB URL) |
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

## API Endpoints & Examples

- `GET /` *(Public)* — Return API welcome metadata and documentation/health links.
- `GET /health` *(Public)* — Check whether the backend service is running (`200 OK`, no auth/AI keys needed).
- `POST /plan` *(Clerk JWT required)* — Ask the Team Manager Agent to route a question and prepare a workflow plan.
- `POST /research` *(Clerk JWT + Upstash rate limit)* — Ask the Research Agent to generate a structured research report (auto-saves to history by default).
- `POST /workflow` *(Clerk JWT + Upstash rate limit)* — Run the dynamic 4-agent pipeline (`Team Manager → Research → Writer → Reviewer → Final Output`) and optionally persist reports + `workflow_snapshots`.
- `POST /workflow/stream` *(Clerk JWT + Upstash rate limit)* — Execute a dynamic multi-agent workflow on a background thread and stream real-time Server-Sent Events (`team_manager`, `plan`, `research`, `writer`, `reviewer`, and final `result`) without simulated timers.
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

- **Configuration & Lifecycle (`backend/app/db/database.py`):** Reads `DATABASE_URL` via `Settings` (defaulting to `backend/ai_agent_team.db`), enables SQLite `PRAGMA foreign_keys=ON` for cascade integrity, and automatically creates all tables during FastAPI `lifespan` startup (`init_database()`).
- **ORM Models (`backend/app/db/models.py`):**
  - `research_history` (`ResearchHistoryORM`): Stores `id` (UUID), indexed `owner_user_id` (from Clerk JWT `sub`), `content_hash` with composite `UNIQUE(owner_user_id, content_hash)` per-user deduplication, `question`, `title`, `request_summary`, `sections_json`, `conclusion`, `mode`, `model`, `web_search_used`, `sources_json`, `knowledge_basis`, `sources_opened_verified`, `source_verification_note`, and `created_at`.
  - `conversations` (`ConversationORM`): Stores `id` (UUID), indexed `owner_user_id`, `title`, `created_at`, and `updated_at`.
  - `conversation_messages` (`ConversationMessageORM`): Stores `id` (UUID), `conversation_id` (cascade FK), `sequence` (chronological index), `role`, `content`, nullable `research_id` FK (`ON DELETE SET NULL`), and `created_at`.
  - `workflow_snapshots` (`WorkflowSnapshotORM`): Stores `id` (UUID), unique `message_id` (cascade FK), nullable `research_id` FK (`ON DELETE SET NULL`), `workflow_json` (study notes, review scorecard, stages), and `created_at`.
- **Safe Legacy Migration (`backend/app/db/database.py`):** `_migrate_sqlite_schema_if_needed()` upgrades pre-Day-14 SQLite databases idempotently on startup (`PRAGMA foreign_keys=ON` verified afterward), preserving pre-existing unowned rows intact with `owner_user_id = NULL` (inaccessible via API until explicit migration).
- **Repository Separation (`backend/app/db/repository.py`):** `HistoryRepository` isolates all SQL queries, input validation, SHA-256 deduplication, atomic multi-table persistence (`persist_interaction`), and safe `DatabaseError` wrapping away from agents and HTTP routes.
- **API Failure Safety:** Calling `POST /research` or `POST /workflow` with `"save_to_history": true` (default) or a `"conversation_id"` returns `HTTP 500` if persistence fails—never returning a false `HTTP 200` success response.

### Database Setup & Inspecting Stored History

1. Tables are created automatically when FastAPI starts (`uvicorn app.main:app --app-dir backend --reload`).
2. `backend/*.db` files are ignored by `.gitignore` so local data is never committed.
3. To inspect saved history via API, open Swagger UI at **http://127.0.0.1:8000/docs** or query `GET /history?limit=10&offset=0`.
4. To inspect the SQLite file directly from PowerShell (from `d:\AI-Agent-Team2`):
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

- **Per-user isolation enforced:** All conversation, message, workflow snapshot, and research history queries filter strictly by the verified Clerk JWT `sub` (`owner_user_id`); cross-user ID lookups or ID attachment attempts return `HTTP 404`. Legacy pre-Day-14 records (`owner_user_id IS NULL`) are preserved untouched in SQLite and remain inaccessible via API.
- **Single-writer SQLite concurrency:** Default SQLite deployment fits local development or single-worker (`--workers 1`) containers. Multi-worker scaling or serverless backend instances require a client/server database (such as PostgreSQL) and adding a database driver (e.g., `psycopg[binary]`) to `backend/requirements.txt`.
- **Ad-hoc schema migration scope:** Day 14 startup migration (`_migrate_sqlite_schema_if_needed`) upgrades SQLite tables automatically, whereas future production Postgres schema evolution would benefit from dedicated Alembic migrations.
- **No semantic vector search (`ChromaDB`) yet:** Queries currently use relational/chronological pagination rather than vector embeddings or RAG indexing.

## React Frontend, Dashboard & Agent Progress UI (Day 11–12)

- **API & Streaming Layer (`frontend/src/services/api.ts` & `src/types/api.ts`):** Uses `VITE_API_BASE_URL` (default `http://127.0.0.1:8000`), mirrors FastAPI schemas strictly without inventing fields, consumes `POST /workflow/stream` SSE events with automatic `POST /workflow` fallback, surfaces real backend errors (such as missing `GEMINI_API_KEY` or offline notices), and renders source links verbatim.
- **Dashboard (`DashboardView.tsx` & `utils/workflowProgress.ts`):** Displays the project title, live `GET /health` application status/version, true SQLite counts (`total` from `GET /conversations` and `GET /history`, plus web-grounded count across loaded reports), live 4-agent status overview, clickable `Available Workflow Modes`, `Recent Research Sessions`, `Recent Conversations`, and starter prompts without fabricated statistics.
- **Visual Workflow & Agent Progress UI (`WorkflowPipeline.tsx` & `AgentStatusCards.tsx`):**
  - Displays the 4-stage pipeline (`Team Manager → Research → Writer → Reviewer`) with an overall status badge, workflow type (`research_only`, `research_and_writing`, `research_writing_review`, `full_multi_agent`), completion percentage bar, revision counter, recovery actions, and collapsible backend `progress.events` log.
  - Renders dedicated status cards for **Team Manager Agent**, **Research Agent**, **Writer Agent**, and **Reviewer Agent** supporting real **Waiting**, **Running**, **Completed**, **Skipped** (`Not Selected` vs. skipped downstream), and **Failed** states, along with assigned tasks, execution results, attempt counts, and error/recovery hints.
- **Workspace Components (`frontend/src/components/`):**
  - `Sidebar.tsx`: App logo, **Dashboard** shortcut, collapsible rail (`lg`), mobile drawer, **New Research**, **New Conversation**, switchable **Chats** (`GET/DELETE /conversations`) and **Reports** (`GET/DELETE /history`) lists.
  - `ChatThread.tsx`: Hosts live Workflow Pipeline + Agent Cards, `POST /plan` Team Manager preview, chronological conversation messages, saved report viewer, and dismissible alerts.
  - `ResearchReportCard.tsx`: Structured headings/key points, source citations with verification notice, expandable **Study Notes**, and expandable **Review Scorecard** (5 category scores `/20`, strengths, weaknesses, disclaimer).
  - `PromptInput.tsx`: Multiline textarea (`Enter` to send, `Shift+Enter` for newline), empty validation, mode toggle (`POST /research` vs. `POST /workflow/stream`), workflow scope selector (`Auto`, `Research Only`, `Research + Write`, `Single Pass`, `Full Team`), **Preview Team Plan** (`POST /plan`), and `Auto`/`On`/`Off` web search controls.

### Capturing Updated Screenshots Locally

1. Start the FastAPI backend (`.\backend\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload`) and the React frontend (`npm.cmd --prefix frontend run dev`).
2. Open `http://127.0.0.1:5173` in your browser to view/capture the **Overview Dashboard** (application status, real metrics, workflow modes, recent sessions).
3. Select **Full Team Workflow**, enter a question, and capture **Preview Team Plan** (`POST /plan` works without API keys) or a workflow execution run in **Research Studio** showing the 4-stage pipeline and Agent Status Cards.

## Production Deployment Foundation (Day 14)

The repository is prepared for a split **Vercel (Frontend)** + **Render Docker Web Service (Backend)** architecture, without deploying or provisioning paid resources yet.

### Backend Docker Packaging

- **Dockerfile ([backend/Dockerfile](backend/Dockerfile)):** Uses `python:3.12-slim`, installs pinned dependencies from `backend/requirements.txt`, copies only `backend/app`, creates writable `/app` and `/var/data` directories, switches to a non-root user (`appuser`), reads `PORT` (default `8000`), binds Uvicorn to `0.0.0.0`, omits `--reload`, and runs `--workers 1` to avoid concurrent SQLite write locking.
- **Build context & `.dockerignore` ([.dockerignore](.dockerignore)):** Build from the **repository root** so `.dockerignore` excludes `.env*` (keeping `.env.example`), `.venv/`, `node_modules/`, `dist/`, `frontend/`, `backend/tests/`, `.git/`, and `*.db`/`*.sqlite*` files:
  ```powershell
  docker build -f backend/Dockerfile -t ai-agent-team-backend .
  ```

### Render Backend & SQLite Persistence Notes (Why `render.yaml` Is Withheld)

A declarative `render.yaml` blueprint is **intentionally not included yet** because Render's plans impose a conflict with the current SQLite-only `requirements.txt` and no-paid-plan rules:
1. **Free plan limitation:** Render's `free` plan only provides an **ephemeral filesystem** (wiping local SQLite databases on redeploys or after ~15 minutes of idle sleep) and does **not** support Render Persistent Disks (`disk:` requires a paid tier such as Starter or above).
2. **Omitting `plan` in `render.yaml` defaults to a paid plan**, and using `plan: free` without a disk would silently revert to ephemeral SQLite data loss.
3. **Production choices before Render deploy:**
   - **Option A — Paid Render Plan + Persistent Disk:** Attach a Persistent Disk at `/var/data` (set `DATABASE_URL=sqlite:////var/data/ai_agent_team.db`, `--workers 1`). Note that Render mounts Docker Persistent Disks as `root` by default, so non-root containers using a mounted disk will also need a small privilege-drop entrypoint (e.g., `gosu` chowning `/var/data`) or matching mount permissions.
   - **Option B — External PostgreSQL (Free or Managed):** Switch `DATABASE_URL` to a managed Postgres instance (`postgresql+psycopg://...`) after adding a Postgres driver (such as `psycopg[binary]`) to `backend/requirements.txt` and running migration tests.
4. **Required Render Environment Variables:** `APP_ENV=production`, `TRUST_PROXY_HEADERS=false` *(automatically enabled when `RENDER=true`)*, `GEMINI_API_KEY`, `TAVILY_API_KEY`, `CLERK_ISSUER`, optional `CLERK_JWKS_URL` / `CLERK_AUDIENCE` / `CLERK_AUTHORIZED_PARTIES`, `UPSTASH_REDIS_REST_URL`, `UPSTASH_REDIS_REST_TOKEN`, `RATE_LIMIT_PER_MINUTE`, `RATE_LIMIT_PER_DAY`, `RATE_LIMIT_IP_BURST_REQUESTS`, `RATE_LIMIT_IP_BURST_WINDOW_SECONDS`, `DATABASE_URL`, `CORS_ORIGINS=https://<your-vercel-domain>` (never commit real keys or wildcard `*`). Health check path: `/health`.

### Vercel Frontend Setup

- **Root Directory:** Configure Vercel Root Directory as `frontend` (Framework Preset: Vite, Output Directory: `dist`).
- **SPA Routing:** [frontend/vercel.json](frontend/vercel.json) rewrites routes cleanly to `/index.html`.
- **Build-Time Environment Variables:** Set `VITE_API_BASE_URL=https://<your-render-backend>` and `VITE_CLERK_PUBLISHABLE_KEY=pk_...` in Vercel **Environment Variables** before building and redeploy on changes.
- **Safety Checks:** [frontend/vite.config.ts](frontend/vite.config.ts) aborts builds if `VITE_API_BASE_URL` uses `localhost`/`127.0.0.1` in production or if `VITE_CLERK_PUBLISHABLE_KEY` contains a `sk_*` secret key; [frontend/src/services/api.ts](frontend/src/services/api.ts) disables localhost fallback when `PROD` is true.

### Authentication, Per-User Ownership & Distributed Rate Limiting (Day 14 Step 3)

- **Frontend Auth (`frontend/src/main.tsx`, `src/components/AuthGate.tsx`, `src/utils/authState.ts`):** Wraps the app in Clerk's `<ClerkProvider>`, guards workspace access with `<Show when="signed-in">`, exposes `<SignIn />`, `<SignUp />`, `<UserButton />`, and explicit Sign Out, and attaches fresh short-lived Bearer JWTs via `useAuth().getToken()` to every authenticated REST and SSE (`/workflow/stream`) `fetch()` request. Displays a safe config error if `VITE_CLERK_PUBLISHABLE_KEY` is missing or invalid (`sk_*`), and handles expired/offline sessions cleanly.
- **Backend JWT Verification (`backend/app/core/auth.py`, `backend/app/api/dependencies.py`):** Verifies Clerk RS256/PS256 signatures against Clerk's cached JWKS endpoint (`PyJWKClient`), checking `exp`, `nbf`, `iss`, optional `aud`/`azp`, and non-empty `sub`. Keeps `GET /` and `GET /health` public while protecting `/plan`, `/research`, `/workflow`, `/workflow/stream`, `/history*`, and `/conversations*` (including nested `/messages`).
- **Per-User SQLite Ownership & Safe Migration (`backend/app/db/`):** `conversations` and `research_history` carry indexed `owner_user_id` derived solely from the verified JWT `sub` (foreign records return `HTTP 404`; report deduplication uses composite `UNIQUE(owner_user_id, content_hash)`). Automatic startup migration preserves any pre-existing Day 10–13 rows intact with `owner_user_id = NULL` (inaccessible via API) and maintains SQLite foreign keys (`PRAGMA foreign_keys=ON`).
- **Upstash Redis Rate Limiting (`backend/app/core/rate_limit.py`):** Applies `10/min` and `100/day` per user plus an IP burst limit (`20/60s` default) on `/research`, `/workflow`, and `/workflow/stream` before running agents, returning `HTTP 429` with `Retry-After`. Production (`APP_ENV=production`) fails closed with `HTTP 503` if Upstash Redis is missing or unreachable; local pass-through (`RATE_LIMIT_ALLOW_DEV_PASSTHROUGH=true`) is permitted **only** when `APP_ENV=development` locally.

## Running Tests

All unit and API tests use mocked data/responses and require **no API key**:

```powershell
# Backend unit & API tests (includes POST /workflow/stream SSE tests)
.\backend\.venv\Scripts\python.exe -m unittest discover -s backend\tests -t backend -v

# Frontend TypeScript check & production build
npm.cmd --prefix frontend run build

# Frontend unit tests (API client, Clerk auth state, Dashboard metrics, agent progress, workspace state)
npm.cmd --prefix frontend test
```
