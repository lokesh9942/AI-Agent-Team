# AI Agent Team – Smart Research & Study Assistant

A multi-agent AI application where specialized AI agents collaborate to research topics, write structured study materials, review content, and answer questions.

> **Current Stage: Day 2 — Team Manager Agent & `/plan` Endpoint**
> The backend now includes a modular **Team Manager Agent** (using built-in Python logic, no API keys required yet) and a `POST /plan` FastAPI endpoint that routes a user question and prepares a 3-step workflow for the Research, Writer, and Reviewer agents.

## Planned Tech Stack

- **Backend:** Python, FastAPI, Uvicorn
- **Frontend (later):** React.js, Tailwind CSS
- **Storage & Vector DB (later):** SQLite, ChromaDB
- **AI Provider (later):** Google Gemini API

## Current Project Structure

```text
AI-Agent-Team2/
├── .gitignore                      # Tells Git which files/folders to ignore (.venv, .env, etc.)
├── README.md                       # Project overview, architecture, and instructions
├── backend/
│   ├── .venv/                      # Isolated Python virtual environment (ignored by Git)
│   ├── app/
│   │   ├── __init__.py             # Marks app as a Python package
│   │   ├── main.py                 # FastAPI entry point (/, /health, and /plan router)
│   │   ├── api/
│   │   │   ├── __init__.py         # Exports API routers
│   │   │   └── plan.py             # POST /plan endpoint + Pydantic request/response schemas
│   │   ├── agents/
│   │   │   ├── __init__.py         # Exports Team Manager classes and exceptions
│   │   │   ├── models.py           # AgentRole, WorkflowStep, TeamPlan, and custom errors
│   │   │   ├── base.py             # BasePlanner & BaseSpecialistAgent interfaces (Gemini-ready)
│   │   │   └── team_manager.py     # RuleBasedPlanner and TeamManagerAgent coordinator
│   │   └── services/               # Future database, ChromaDB, and Gemini API services
│   ├── tests/
│   │   ├── __init__.py
│   │   ├── test_team_manager.py    # Unit tests for TeamManagerAgent routing & validation
│   │   └── test_plan_api.py        # Integration tests for /health, /plan, and /docs
│   └── requirements.txt            # Pinned Python dependencies for the backend
└── frontend/
    └── README.md                   # Placeholder for the React + Tailwind CSS frontend
```

## Day 2 Architecture: How the Team Manager Works

1. **Input Validation (`TeamManagerAgent.validate_question`):** Rejects non-strings, blank inputs, very short meaningless strings (`< 3` characters), and overly long inputs (`> 2000` characters) with a clear `InvalidQuestionError` (`HTTP 400` in the API).
2. **Specialist Identification (`RuleBasedPlanner.identify_specialist`):** Inspects the question using clean Python keyword/phrase matching to identify which specialist should lead:
   - `research` — factual, conceptual, and comparison questions (and sensible default).
   - `writer` — drafting summaries, study guides, outlines, essays, or flashcards.
   - `reviewer` — reviewing, proofreading, checking, or improving existing work.
3. **3-Agent Workflow Preparation:** Builds an ordered 3-step workflow involving **Research Agent**, **Writer Agent**, and **Reviewer Agent**, with `depends_on` references showing which steps feed into later steps.
4. **Gemini-Ready Design (`BasePlanner`):** `TeamManagerAgent` accepts any planner matching `BasePlanner`. Later, a `GeminiPlanner` can replace `RuleBasedPlanner` without rewriting `TeamManagerAgent` or the `/plan` route.

## Getting Started

Open PowerShell in `d:\AI-Agent-Team2`, activate the virtual environment, and start FastAPI:

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --reload
```

> **Note:** If PowerShell blocks script activation (`Activate.ps1`), run directly without activating:
> ```powershell
> .\backend\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload
> ```

### API Endpoints & Swagger UI

Once the server is running, open your browser:

- **Interactive API Docs (Swagger UI):** http://127.0.0.1:8000/docs
- **Health Check:** `GET http://127.0.0.1:8000/health`
- **Plan Workflow:** `POST http://127.0.0.1:8000/plan`

### Testing `POST /plan` in Swagger UI

1. Open http://127.0.0.1:8000/docs in your browser.
2. Click **`POST /plan`** → **Try it out**.
3. Enter a JSON request body:
   ```json
   {
     "question": "Write a study guide on Python functions"
   }
   ```
4. Click **Execute** and inspect the `200` JSON response:
   ```json
   {
     "question": "Write a study guide on Python functions",
     "primary_agent": "writer",
     "intent": "content_writing",
     "reasoning": "Routed primarily to the Writer Agent to create structured study material, supported by Research first and Reviewer at the end. (Matched signals: 'write', 'study guide'.)",
     "mode": "rule_based",
     "workflow": [
       {
         "step_number": 1,
         "agent": "research",
         "task": "Collect essential facts and examples needed for: Write a study guide on Python functions",
         "depends_on": []
       },
       {
         "step_number": 2,
         "agent": "writer",
         "task": "Draft well-structured study content fulfilling: Write a study guide on Python functions",
         "depends_on": [1]
       },
       {
         "step_number": 3,
         "agent": "reviewer",
         "task": "Proofread and verify the draft for clarity and factual accuracy.",
         "depends_on": [2]
       }
     ]
   }
   ```

## Running Tests

From `d:\AI-Agent-Team2\backend` (with `.venv` activated):

```powershell
python -m unittest discover -s tests -v
```

Or from the project root `d:\AI-Agent-Team2`:

```powershell
.\backend\.venv\Scripts\python.exe -m unittest discover -s backend\tests -t backend -v
```

## Security Reminder

Never hardcode or commit API keys or `.env` files to Git. `.gitignore` already excludes `.env` and `.env.*` files.
