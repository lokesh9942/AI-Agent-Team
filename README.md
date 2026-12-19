# AI Agent Team – Smart Research & Study Assistant

A multi-agent AI application where specialized AI agents collaborate to research topics, write structured study materials, review content, and answer questions.

> **Current Stage: Day 1 — Environment Setup & FastAPI Starter Backend**
> Only the foundational folder layout, Python virtual environment, and minimal FastAPI health-check backend are set up right now. Database storage, vector search, AI integrations, and the React frontend will be added step by step in upcoming days.

## Planned Tech Stack

- **Backend:** Python, FastAPI, Uvicorn
- **Frontend (later):** React.js, Tailwind CSS
- **Storage & Vector DB (later):** SQLite, ChromaDB
- **AI Provider (later):** Google Gemini API

## Current Project Structure

```text
AI-Agent-Team2/
├── .gitignore              # Tells Git which files/folders to ignore (e.g., .venv, .env)
├── README.md               # Project overview and setup instructions
├── backend/
│   ├── .venv/              # Isolated Python virtual environment (ignored by Git)
│   ├── app/
│   │   ├── __init__.py     # Marks app as a Python package
│   │   ├── main.py         # FastAPI entry point and health-check endpoint
│   │   ├── api/            # Future API route modules
│   │   ├── agents/         # Future AI agents (researcher, writer, reviewer, Q&A)
│   │   └── services/       # Future database, RAG, and AI service integrations
│   ├── tests/              # Future automated backend tests
│   └── requirements.txt    # Pinned Python dependencies for the backend
└── frontend/
    └── README.md           # Placeholder for the React + Tailwind CSS frontend
```

## Getting Started (Day 1 Backend)

Open PowerShell in the project root (`d:\AI-Agent-Team2`), move into `backend`, activate the virtual environment, and start the FastAPI server:

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --reload
```

> **Note:** If PowerShell blocks script activation (`Activate.ps1`), you can either allow local scripts once for your user (`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`) or run the server directly without activating:
> ```powershell
> .\backend\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload
> ```

Once running, open these URLs in your browser:

- **Interactive API Docs (Swagger UI):** http://127.0.0.1:8000/docs
- **Alternative API Docs (ReDoc):** http://127.0.0.1:8000/redoc
- **Health Check Endpoint:** http://127.0.0.1:8000/health
- **Welcome Endpoint:** http://127.0.0.1:8000/

## Security Reminder

Never hardcode or commit API keys or `.env` files to Git. `.gitignore` is already configured to exclude `.env` and `.env.*` files.
