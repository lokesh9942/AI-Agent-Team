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

from app.core.config import DEFAULT_GEMINI_MODEL, Settings, get_settings  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
