# AI Agent Team – Smart Research & Study Assistant

A multi-agent AI application where specialized AI agents collaborate to research topics, write structured study materials, review content, and answer questions.

> **Current Stage: Day 9 — Real Web Search in the Research Agent**
> Added a modular `BaseSearchProvider` protocol and `TavilySearchProvider` (`backend/app/services/web_search.py`) so `ResearchAgent` retrieves real web sources (titles, original URLs, and snippets), validates and deduplicates links without inventing citations, passes snippets to Gemini for structured summarization, and exposes source metadata in `POST /research` and `POST /workflow`.

## Planned Tech Stack

- **Backend:** Python, FastAPI, Uvicorn, Google Gen AI SDK (`google-genai`), Python `urllib.request`
- **Web Search Provider:** Tavily Search REST API (`POST https://api.tavily.com/search`) via `BaseSearchProvider`
- **Frontend (later):** React.js, Tailwind CSS
- **Storage & Vector DB (later):** SQLite, ChromaDB
- **AI Provider:** Google Gemini API (`gemini-4-hydrogen` default, configurable via `GEMINI_MODEL`)

## Current Project Structure

```text
AI-Agent-Team2/
├── .env.example                    # Template for environment variables (copy to .env)
├── .gitignore                      # Excludes .venv, .env, caches, DB files, etc.
├── README.md                       # Project overview, setup, and API guide
├── backend/
│   ├── .venv/                      # Isolated Python virtual environment (ignored by Git)
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py                 # FastAPI entry point (/, /health, /plan, /research, /workflow)
│   │   ├── core/
│   │   │   ├── __init__.py
│   │   │   └── config.py           # Secure .env loader and Settings dataclass
│   │   ├── services/
│   │   │   ├── __init__.py
│   │   │   ├── gemini_client.py    # Official google-genai Interactions API wrapper
│   │   │   └── web_search.py       # TavilySearchProvider + URL validation & deduplication
│   │   ├── api/
│   │   │   ├── __init__.py
│   │   │   ├── plan.py             # POST /plan endpoint (Team Manager)
│   │   │   ├── research.py         # POST /research endpoint (Research Agent)
│   │   │   └── workflow.py         # POST /workflow endpoint (Multi-Agent Orchestrator)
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
│   │   ├── test_config.py          # Environment & secret-safety unit tests
│   │   ├── test_team_manager.py    # Team Manager unit tests
│   │   ├── test_plan_api.py        # Integration tests for /health and /plan
│   │   ├── test_research_agent.py  # Mocked Gemini & ResearchAgent unit tests
│   │   ├── test_research_api.py    # Integration tests for /research, /plan, and /health
│   │   ├── test_writer_agent.py    # Mocked WriterAgent unit tests (summary & detailed)
│   │   ├── test_reviewer_agent.py  # Sample & mocked ReviewerAgent unit tests
│   │   ├── test_orchestrator.py        # Mocked MultiAgentOrchestrator pipeline & loop tests
│   │   ├── test_workflow_api.py        # Integration tests for /workflow and existing endpoints
│   │   ├── test_workflow_automation.py # Day 7 dynamic workflows, progress, and recovery tests
│   │   ├── test_gemini_integration.py  # Day 8 mocked Gemini retries, timeouts, and validation tests
│   │   └── test_web_search.py          # Day 9 mocked Tavily search, URL checks, and API tests
│   └── requirements.txt            # Pinned Python dependencies
└── frontend/
    └── README.md                   # Placeholder for the React + Tailwind CSS frontend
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
   ```
3. Never commit `.env` to Git—`.gitignore` already blocks `.env` and `.env.*`.
4. To enable live web search, get a free Tavily API key from [Tavily](https://app.tavily.com/) and replace `your_tavily_api_key_here`.

#### Configurable Gemini & Web Search Settings (Day 8–9)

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

> **Without API keys:** `GET /health` and `POST /plan` continue to work normally, and all automated tests run offline with mocks. If `TAVILY_API_KEY` is omitted and `use_web_search` is left `null`, `POST /research` runs with Gemini general knowledge (`web_search_used: false`). Explicitly requesting `"use_web_search": true` without `TAVILY_API_KEY`, or calling `POST /research` without `GEMINI_API_KEY`, returns `HTTP 503` instead of inventing fake results.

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

## API Endpoints & Examples

- `GET /health` — Check whether the backend is running.
- `POST /plan` — Ask the Team Manager Agent to route a question and prepare a 3-agent workflow.
- `POST /research` — Ask the Research Agent to generate a structured research report.
- `POST /workflow` — Run the full 4-agent pipeline (`Team Manager → Research → Writer → Reviewer → Final Output`).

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

## Running Tests

All unit and API tests use mocked data/responses and require **no API key**:

```powershell
.\backend\.venv\Scripts\python.exe -m unittest discover -s backend\tests -t backend -v
```
