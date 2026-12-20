# AI Agent Team – Smart Research & Study Assistant

A multi-agent AI application where specialized AI agents collaborate to research topics, write structured study materials, review content, and answer questions.

> **Current Stage: Day 4 — Modular Writer Agent (Markdown Study Notes)**
> The backend now includes a modular **Writer Agent** (`WriterAgent`) that transforms structured `ResearchReport` data into clear **summary** or **detailed** Markdown study notes and follows the `BaseSpecialistAgent` contract, alongside the Day 1–3 FastAPI endpoints (`/health`, `/plan`, `/research`).

## Planned Tech Stack

- **Backend:** Python, FastAPI, Uvicorn, Google Gen AI SDK (`google-genai`)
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
│   │   ├── main.py                 # FastAPI entry point (/, /health, /plan, /research)
│   │   ├── core/
│   │   │   ├── __init__.py
│   │   │   └── config.py           # Secure .env loader and Settings dataclass
│   │   ├── services/
│   │   │   ├── __init__.py
│   │   │   └── gemini_client.py    # Official google-genai Interactions API wrapper
│   │   ├── api/
│   │   │   ├── __init__.py
│   │   │   ├── plan.py             # POST /plan endpoint (Team Manager)
│   │   │   └── research.py         # POST /research endpoint (Research Agent)
│   │   └── agents/
│   │       ├── __init__.py
│   │       ├── base.py             # BasePlanner, BaseResearchProvider, BaseWriterProvider, BaseSpecialistAgent
│   │       ├── models.py           # Data models, shared validation, custom exceptions
│   │       ├── team_manager.py     # RuleBasedPlanner and TeamManagerAgent
│   │       ├── research_agent.py   # Modular ResearchAgent producing structured reports
│   │       └── writer_agent.py     # Modular WriterAgent generating Markdown study notes
│   ├── tests/
│   │   ├── __init__.py
│   │   ├── test_config.py          # Environment & secret-safety unit tests
│   │   ├── test_team_manager.py    # Team Manager unit tests
│   │   ├── test_plan_api.py        # Integration tests for /health and /plan
│   │   ├── test_research_agent.py  # Mocked Gemini & ResearchAgent unit tests
│   │   ├── test_research_api.py    # Integration tests for /research, /plan, and /health
│   │   └── test_writer_agent.py    # Mocked WriterAgent unit tests (summary & detailed)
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
   ```
3. Never commit `.env` to Git—`.gitignore` already blocks `.env` and `.env.*`.

> **Without an API key:** `GET /health` and `POST /plan` continue to work normally, and all automated tests run offline with mocks. Calling `POST /research` without a valid key returns `HTTP 503` with setup instructions instead of generating fake research.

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

### Example: `POST /research`

**Request:**
```json
{
  "question": "How does photosynthesis convert sunlight into chemical energy?",
  "context": ""
}
```

**Success Response (`HTTP 200` when `GEMINI_API_KEY` is configured):**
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
  "model": "gemini-4-hydrogen"
}
```

**Missing Key Response (`HTTP 503` when `GEMINI_API_KEY` is not configured):**
```json
{
  "detail": "GEMINI_API_KEY is not configured. Copy .env.example to .env and add your Gemini API key."
}
```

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

## Running Tests

All unit and API tests use mocked data/responses and require **no API key**:

```powershell
.\backend\.venv\Scripts\python.exe -m unittest discover -s backend\tests -t backend -v
```
