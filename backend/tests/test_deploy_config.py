"""Deployment configuration & container hygiene tests (Day 14)."""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings, get_settings  # noqa: E402
from app.db import reset_database_cache  # noqa: E402
from app.main import app  # noqa: E402


class TestDeploymentConfiguration(unittest.TestCase):
    """Verify Docker, Vercel, CORS, persistent DB path, and health checks."""

    def test_dockerignore_excludes_secrets_databases_and_build_artifacts(self) -> None:
        dockerignore_path = REPO_ROOT / ".dockerignore"
        self.assertTrue(dockerignore_path.is_file(), ".dockerignore must exist at repo root.")
        lines = {
            line.strip()
            for line in dockerignore_path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        }

        for required_pattern in (
            ".env",
            "**/.env",
            ".env.*",
            "!.env.example",
            ".venv/",
            "node_modules/",
            "dist/",
            "*.db",
            "*.sqlite",
            "*.sqlite3",
            ".git/",
        ):
            self.assertIn(required_pattern, lines)

    def test_backend_dockerfile_follows_single_worker_non_root_production_rules(self) -> None:
        dockerfile_path = BACKEND_DIR / "Dockerfile"
        self.assertTrue(dockerfile_path.is_file(), "backend/Dockerfile must exist.")
        content = dockerfile_path.read_text(encoding="utf-8")
        instructions = "\n".join(
            line for line in content.splitlines() if line.strip() and not line.strip().startswith("#")
        )

        self.assertIn("FROM python:3.12-slim", instructions)
        self.assertIn("COPY backend/requirements.txt", instructions)
        self.assertIn("COPY backend/app ./app", instructions)
        self.assertIn("USER appuser", instructions)
        self.assertIn("--host 0.0.0.0", instructions)
        self.assertIn("${PORT:-8000}", instructions)
        self.assertIn("--workers 1", instructions)
        self.assertNotIn("--reload", instructions)
        self.assertNotIn("GEMINI_API_KEY", instructions)
        self.assertNotIn("TAVILY_API_KEY", instructions)

    def test_vercel_config_defines_vite_spa_rewrite_without_secrets(self) -> None:
        vercel_path = REPO_ROOT / "frontend" / "vercel.json"
        self.assertTrue(vercel_path.is_file(), "frontend/vercel.json must exist.")
        parsed = json.loads(vercel_path.read_text(encoding="utf-8"))
        self.assertEqual(parsed.get("framework"), "vite")
        self.assertEqual(
            parsed.get("rewrites"),
            [{"source": "/(.*)", "destination": "/index.html"}],
        )

    def test_settings_accept_production_https_cors_and_persistent_sqlite_mount_path(self) -> None:
        cfg = get_settings(env_paths=())
        prod_settings = Settings(
            cors_origins=("https://ai-agent-team.vercel.app",),
            database_url="sqlite:////var/data/ai_agent_team.db",
        )
        self.assertIsNotNone(cfg)
        self.assertEqual(prod_settings.cors_origins, ("https://ai-agent-team.vercel.app",))
        self.assertEqual(prod_settings.database_backend, "sqlite")
        self.assertEqual(prod_settings.resolved_database_url, "sqlite:////var/data/ai_agent_team.db")

    def test_health_endpoint_responds_ok_without_external_keys(self) -> None:
        reset_database_cache()
        try:
            with patch.dict(
                os.environ,
                {
                    "DATABASE_URL": "sqlite:///:memory:",
                    "GEMINI_API_KEY": "",
                    "TAVILY_API_KEY": "",
                },
                clear=False,
            ):
                with TestClient(app) as client:
                    resp = client.get("/health")
                    self.assertEqual(resp.status_code, 200)
                    self.assertEqual(
                        resp.json(),
                        {
                            "status": "ok",
                            "service": "AI Agent Team Backend",
                            "version": "0.1.0",
                        },
                    )
        finally:
            reset_database_cache()


if __name__ == "__main__":
    unittest.main()
