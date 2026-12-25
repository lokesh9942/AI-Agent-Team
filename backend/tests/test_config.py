"""Unit tests for secure environment configuration loading."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import (  # noqa: E402
    DEFAULT_CORS_ORIGINS,
    DEFAULT_DATABASE_URL,
    DEFAULT_GEMINI_MAX_OUTPUT_TOKENS,
    DEFAULT_GEMINI_MAX_RETRIES,
    DEFAULT_GEMINI_MODEL,
    DEFAULT_GEMINI_RETRY_DELAY_SECONDS,
    DEFAULT_GEMINI_THINKING_LEVEL,
    DEFAULT_GEMINI_TIMEOUT_SECONDS,
    DEFAULT_WEB_SEARCH_DEPTH,
    DEFAULT_WEB_SEARCH_MAX_RESULTS,
    DEFAULT_WEB_SEARCH_PROVIDER,
    DEFAULT_WEB_SEARCH_TIMEOUT_SECONDS,
    ConfigurationError,
    Settings,
    get_settings,
    normalize_database_url,
)


class TestConfig(unittest.TestCase):
    """Verify .env parsing, overrides, placeholders, and secret protection."""

    def test_loads_values_from_env_file_and_ignores_comments(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            env_path = Path(tmpdir) / ".env"
            env_path.write_text(
                "# Comment line\n"
                'GEMINI_API_KEY="secret-test-value-123"\n'
                "GEMINI_MODEL='gemini-3.5-flash-lite'\n",
                encoding="utf-8",
            )
            with patch.dict(os.environ, {}, clear=True):
                settings = get_settings(env_paths=(env_path,))

        self.assertEqual(settings.gemini_api_key, "secret-test-value-123")
        self.assertEqual(settings.gemini_model, "gemini-3.5-flash-lite")
        self.assertTrue(settings.has_gemini_api_key)
        self.assertEqual(settings.api_key_status, "configured")

    def test_os_environment_takes_precedence_over_env_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            env_path = Path(tmpdir) / ".env"
            env_path.write_text(
                "GEMINI_API_KEY=file-key\n"
                "GEMINI_MODEL=gemini-3.5-flash-lite\n",
                encoding="utf-8",
            )
            with patch.dict(
                os.environ,
                {"GEMINI_API_KEY": "env-override-key", "GEMINI_MODEL": "gemini-4-neon"},
                clear=True,
            ):
                settings = get_settings(env_paths=(env_path,))

        self.assertEqual(settings.gemini_api_key, "env-override-key")
        self.assertEqual(settings.gemini_model, "gemini-4-neon")

    def test_treats_placeholder_api_key_as_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            env_path = Path(tmpdir) / ".env"
            env_path.write_text("GEMINI_API_KEY=your_gemini_api_key_here\n", encoding="utf-8")
            with patch.dict(os.environ, {}, clear=True):
                settings = get_settings(env_paths=(env_path,))

        self.assertIsNone(settings.gemini_api_key)
        self.assertFalse(settings.has_gemini_api_key)
        self.assertEqual(settings.gemini_model, DEFAULT_GEMINI_MODEL)
        self.assertEqual(settings.api_key_status, "not_configured")

    def test_settings_repr_never_exposes_api_key(self) -> None:
        secret = "AIzaSy-super-secret-value-do-not-leak"
        settings = Settings(gemini_api_key=secret, gemini_model="gemini-4-hydrogen")
        self.assertNotIn(secret, repr(settings))
        self.assertNotIn(secret, settings.api_key_status)

    def test_loads_timeout_retry_and_generation_settings_from_env(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            env_path = Path(tmpdir) / ".env"
            env_path.write_text(
                "GEMINI_TIMEOUT_SECONDS=45.5\n"
                "GEMINI_MAX_RETRIES=3\n"
                "GEMINI_RETRY_DELAY_SECONDS=1.25\n"
                "GEMINI_MAX_OUTPUT_TOKENS=4096\n"
                "GEMINI_THINKING_LEVEL=HIGH\n",
                encoding="utf-8",
            )
            with patch.dict(os.environ, {}, clear=True):
                settings = get_settings(env_paths=(env_path,))

        self.assertEqual(settings.gemini_timeout_seconds, 45.5)
        self.assertEqual(settings.timeout_ms, 45500)
        self.assertEqual(settings.gemini_max_retries, 3)
        self.assertEqual(settings.gemini_retry_delay_seconds, 1.25)
        self.assertEqual(settings.gemini_max_output_tokens, 4096)
        self.assertEqual(settings.gemini_thinking_level, "high")

    def test_uses_sensible_defaults_and_rejects_invalid_numeric_or_thinking_settings(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            defaults = get_settings(env_paths=())
        self.assertEqual(defaults.gemini_timeout_seconds, DEFAULT_GEMINI_TIMEOUT_SECONDS)
        self.assertEqual(defaults.gemini_max_retries, DEFAULT_GEMINI_MAX_RETRIES)
        self.assertEqual(defaults.gemini_retry_delay_seconds, DEFAULT_GEMINI_RETRY_DELAY_SECONDS)
        self.assertEqual(defaults.gemini_max_output_tokens, DEFAULT_GEMINI_MAX_OUTPUT_TOKENS)
        self.assertEqual(defaults.gemini_thinking_level, DEFAULT_GEMINI_THINKING_LEVEL)

        bad_cases = [
            {"GEMINI_TIMEOUT_SECONDS": "-5"},
            {"GEMINI_MAX_RETRIES": "99"},
            {"GEMINI_MAX_RETRIES": "not-an-int"},
            {"GEMINI_RETRY_DELAY_SECONDS": "25"},
            {"GEMINI_MAX_OUTPUT_TOKENS": "50"},
            {"GEMINI_THINKING_LEVEL": "ultra_mega"},
        ]
        for bad_env in bad_cases:
            with self.subTest(bad_env=bad_env):
                with patch.dict(os.environ, bad_env, clear=True):
                    with self.assertRaises(ConfigurationError):
                        get_settings(env_paths=())

    def test_loads_and_validates_web_search_settings_safely(self) -> None:
        tavily_secret = "tvly-secret-test-key-do-not-leak"
        with tempfile.TemporaryDirectory() as tmpdir:
            env_path = Path(tmpdir) / ".env"
            env_path.write_text(
                f"TAVILY_API_KEY={tavily_secret}\n"
                "WEB_SEARCH_PROVIDER=tavily\n"
                "WEB_SEARCH_MAX_RESULTS=7\n"
                "WEB_SEARCH_TIMEOUT_SECONDS=20.5\n"
                "WEB_SEARCH_DEPTH=ADVANCED\n",
                encoding="utf-8",
            )
            with patch.dict(os.environ, {}, clear=True):
                settings = get_settings(env_paths=(env_path,))

        self.assertEqual(settings.tavily_api_key, tavily_secret)
        self.assertTrue(settings.has_search_api_key)
        self.assertEqual(settings.search_api_key_status, "configured")
        self.assertEqual(settings.web_search_provider, "tavily")
        self.assertEqual(settings.web_search_max_results, 7)
        self.assertEqual(settings.web_search_timeout_seconds, 20.5)
        self.assertEqual(settings.web_search_depth, "advanced")
        self.assertNotIn(tavily_secret, repr(settings))

        with patch.dict(os.environ, {"TAVILY_API_KEY": "your_tavily_api_key_here"}, clear=True):
            placeholder = get_settings(env_paths=())
        self.assertIsNone(placeholder.tavily_api_key)
        self.assertFalse(placeholder.has_search_api_key)
        self.assertEqual(placeholder.web_search_provider, DEFAULT_WEB_SEARCH_PROVIDER)
        self.assertEqual(placeholder.web_search_max_results, DEFAULT_WEB_SEARCH_MAX_RESULTS)
        self.assertEqual(
            placeholder.web_search_timeout_seconds, DEFAULT_WEB_SEARCH_TIMEOUT_SECONDS
        )
        self.assertEqual(placeholder.web_search_depth, DEFAULT_WEB_SEARCH_DEPTH)

        for bad_env in (
            {"WEB_SEARCH_PROVIDER": "bing"},
            {"WEB_SEARCH_MAX_RESULTS": "0"},
            {"WEB_SEARCH_MAX_RESULTS": "25"},
            {"WEB_SEARCH_TIMEOUT_SECONDS": "0.1"},
            {"WEB_SEARCH_DEPTH": "deep"},
        ):
            with self.subTest(bad_env=bad_env):
                with patch.dict(os.environ, bad_env, clear=True):
                    with self.assertRaises(ConfigurationError):
                        get_settings(env_paths=())

    def test_loads_and_validates_database_url_without_exposing_secrets(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            defaults = get_settings(env_paths=())
        self.assertEqual(defaults.database_url, DEFAULT_DATABASE_URL)
        self.assertTrue(defaults.resolved_database_url.startswith("sqlite:///"))
        self.assertEqual(defaults.database_backend, "sqlite")

        db_secret = "super-secret-db-password-987"
        with patch.dict(
            os.environ,
            {"DATABASE_URL": f"postgresql://appuser:{db_secret}@localhost:5432/study_db"},
            clear=True,
        ):
            pg_settings = get_settings(env_paths=())
        self.assertEqual(pg_settings.database_backend, "postgresql")
        self.assertNotIn(db_secret, repr(pg_settings))

        for bad_db_env in (
            {"DATABASE_URL": "not-a-sqlalchemy-url"},
            {"DATABASE_URL": "sqlite:///./relative db with spaces.db"},
            {"DATABASE_URL": "://missing-scheme"},
            {"DATABASE_URL": "sqlite:///./"},
        ):
            with self.subTest(bad_db_env=bad_db_env):
                with patch.dict(os.environ, bad_db_env, clear=True):
                    with self.assertRaises(ConfigurationError):
                        get_settings(env_paths=())

    def test_loads_and_validates_cors_origins(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            defaults = get_settings(env_paths=())
        self.assertEqual(defaults.cors_origins, DEFAULT_CORS_ORIGINS)

        with patch.dict(
            os.environ,
            {"CORS_ORIGINS": "http://localhost:5173/, https://example.com"},
            clear=True,
        ):
            custom = get_settings(env_paths=())
        self.assertEqual(custom.cors_origins, ("http://localhost:5173", "https://example.com"))

        with patch.dict(os.environ, {"CORS_ORIGINS": "not-an-origin"}, clear=True):
            with self.assertRaises(ConfigurationError):
                get_settings(env_paths=())

    def test_database_url_normalization_preserves_credentials_queries_sqlite_and_other_schemes(
        self,
    ) -> None:
        encoded_creds = "neon_user:p%40ss%2F%3A%2B%21word%23"
        query = "?sslmode=require&channel_binding=require"

        postgres_legacy = f"postgres://{encoded_creds}@ep-cool-123.us-east-2.aws.neon.tech:5432/neondb{query}"
        postgresql_bare = f"postgresql://{encoded_creds}@ep-cool-123.us-east-2.aws.neon.tech:5432/neondb{query}"
        postgresql_psycopg = f"postgresql+psycopg://{encoded_creds}@ep-cool-123.us-east-2.aws.neon.tech:5432/neondb{query}"

        # 1-3, 5-6. postgres:// & postgresql:// -> postgresql+psycopg:// while preserving special creds & query params.
        self.assertEqual(normalize_database_url(postgres_legacy), postgresql_psycopg)
        self.assertEqual(normalize_database_url(postgresql_bare), postgresql_psycopg)
        self.assertEqual(normalize_database_url(postgresql_psycopg), postgresql_psycopg)

        with patch.dict(os.environ, {"DATABASE_URL": postgres_legacy}, clear=True):
            legacy_settings = get_settings(env_paths=())
        self.assertEqual(legacy_settings.resolved_database_url, postgresql_psycopg)
        self.assertEqual(legacy_settings.database_backend, "postgresql")
        self.assertNotIn("p%40ss", repr(legacy_settings))

        with patch.dict(os.environ, {"DATABASE_URL": postgresql_bare}, clear=True):
            bare_settings = get_settings(env_paths=())
        self.assertEqual(bare_settings.resolved_database_url, postgresql_psycopg)

        with patch.dict(os.environ, {"DATABASE_URL": postgresql_psycopg}, clear=True):
            psycopg_settings = get_settings(env_paths=())
        self.assertEqual(psycopg_settings.resolved_database_url, postgresql_psycopg)

        # 4. SQLite URLs remain SQLite (unchanged semantics).
        for sqlite_url in (
            "sqlite:///:memory:",
            "sqlite:////var/data/ai_agent_team.db",
        ):
            self.assertEqual(normalize_database_url(sqlite_url), sqlite_url)
            self.assertEqual(Settings(database_url=sqlite_url).resolved_database_url, sqlite_url)
        relative_sqlite = "sqlite:///./ai_agent_team.db"
        self.assertEqual(normalize_database_url(relative_sqlite), relative_sqlite)
        resolved_sqlite = Settings(database_url=relative_sqlite).resolved_database_url
        self.assertTrue(resolved_sqlite.startswith("sqlite:///"))
        self.assertTrue(resolved_sqlite.endswith("/backend/ai_agent_team.db"))

        # 7. Unsupported or unrelated schemes are never silently rewritten to psycopg.
        for other_url in (
            "mysql://user:pw@localhost:3306/app",
            "mysql+pymysql://user:pw@localhost:3306/app?charset=utf8mb4",
            "postgresql+asyncpg://user:pw@localhost:5432/app",
            "oracle://user:pw@localhost:1521/orcl",
        ):
            with self.subTest(other_url=other_url):
                self.assertEqual(normalize_database_url(other_url), other_url)
                self.assertEqual(Settings(database_url=other_url).resolved_database_url, other_url)

        # Secrets in invalid DB URLs must never appear in raised ConfigurationError messages.
        secret_pw = "ultra_secret_db_pw_999"
        with patch.dict(
            os.environ,
            {"DATABASE_URL": f"postgres://user:{secret_pw}@[invalid-ipv6/neondb"},
            clear=True,
        ):
            with self.assertRaises(ConfigurationError) as ctx:
                get_settings(env_paths=())
        self.assertNotIn(secret_pw, str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
