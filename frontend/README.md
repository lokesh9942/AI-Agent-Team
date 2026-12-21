# Frontend — AI Agent Team

Modern dark-theme React + TypeScript + Vite + Tailwind CSS interface for **AI Agent Team – Smart Research & Study Assistant**.

## Tech Stack

- **Framework:** React 19 + TypeScript
- **Build Tool:** Vite 6
- **Styling:** Tailwind CSS 4 (`@tailwindcss/vite`)
- **Icons:** Lucide React

## Environment Configuration

Copy `.env.example` to `.env` inside `frontend/` if your FastAPI backend is not on the default local port:

```dotenv
VITE_API_BASE_URL=http://127.0.0.1:8000
```

Never place secret API keys (`GEMINI_API_KEY`, `TAVILY_API_KEY`) in frontend files or `VITE_*` variables.

## Commands (PowerShell)

```powershell
# Install packages
npm.cmd install

# Start development server (http://127.0.0.1:5173)
npm.cmd run dev

# Type-check and build production bundle (dist/)
npm.cmd run build
```
