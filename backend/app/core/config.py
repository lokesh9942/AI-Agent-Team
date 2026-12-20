"""Secure environment configuration loader for AI Agent Team.

Reads settings from OS environment variables first, then falls back to local
`.env` files (`backend/.env` or project root `.env`) using Python's built-in
libraries—without extra dependencies or risking key exposure in logs/repr().
"""

import os
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_GEMINI_MODEL = "gemini-4-hydrogen"

_BACKEND_DIR = Path(__file__).resolve().parents[2]
_ROOT_DIR = _BACKEND_DIR.parent
_DEFAULT_ENV_PATHS: tuple[Path, ...] = (_BACKEND_DIR / ".env", _ROOT_DIR / ".env")
_PLACEHOLDER_VALUES: frozenset[str] = frozenset(
    {
        "",
        "your_gemini_api_key_here",
        "your_api_key_here",
        "replace_me",
    }
)


def _strip_matching_quotes(value: str) -> str:
    """Remove matching surrounding single or double quotes from a .env value."""
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
        return value[1:-1]
    return value


def _parse_env_file(env_path: Path) -> dict[str, str]:
    """Parse key=value pairs from a .env file safely."""
    if not env_path.is_file():
        return {}

    values: dict[str, str] = {}
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue

        key, raw_val = line.split("=", 1)
        clean_key = key.strip()
        if not clean_key:
            continue
        values[clean_key] = _strip_matching_quotes(raw_val.strip())
    return values


def _normalize_api_key(raw_key: str | None) -> str | None:
    """Treat blank or placeholder API keys as unconfigured (None)."""
    if raw_key is None:
        return None
    cleaned = raw_key.strip()
    if cleaned.lower() in _PLACEHOLDER_VALUES:
        return None
    return cleaned


@dataclass(frozen=True)
class Settings:
    """Application settings with secret-safe representation."""

    gemini_api_key: str | None = field(default=None, repr=False)
    gemini_model: str = DEFAULT_GEMINI_MODEL

    @property
    def has_gemini_api_key(self) -> bool:
        """Return True when a non-placeholder Gemini API key is configured."""
        return bool(self.gemini_api_key)

    @property
    def api_key_status(self) -> str:
        """Return a safe status string that never reveals the actual key."""
        return "configured" if self.has_gemini_api_key else "not_configured"


def get_settings(env_paths: tuple[Path, ...] | None = None) -> Settings:
    """Load application settings from environment variables and optional .env files."""
    file_values: dict[str, str] = {}
    paths_to_read = env_paths if env_paths is not None else _DEFAULT_ENV_PATHS

    # Read from lowest priority (root .env) to highest file priority (backend/.env)
    for path in reversed(paths_to_read):
        file_values.update(_parse_env_file(path))

    raw_api_key = os.environ.get("GEMINI_API_KEY")
    if raw_api_key is None:
        raw_api_key = file_values.get("GEMINI_API_KEY")

    raw_model = os.environ.get("GEMINI_MODEL") or file_values.get("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL
    clean_model = raw_model.strip() or DEFAULT_GEMINI_MODEL

    return Settings(
        gemini_api_key=_normalize_api_key(raw_api_key),
        gemini_model=clean_model,
    )
