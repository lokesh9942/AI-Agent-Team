"""Secure environment configuration loader for AI Agent Team.

Reads settings from OS environment variables first, then falls back to local
`.env` files (`backend/.env` or project root `.env`) using Python's built-in
libraries—without extra dependencies or risking key exposure in logs/repr().
"""

import os
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_APP_ENV = "development"
VALID_APP_ENVS: tuple[str, ...] = ("development", "test", "production")

DEFAULT_GEMINI_MODEL = "gemini-4-hydrogen"
DEFAULT_GEMINI_TIMEOUT_SECONDS = 30.0
DEFAULT_GEMINI_MAX_RETRIES = 2
DEFAULT_GEMINI_RETRY_DELAY_SECONDS = 0.5
DEFAULT_GEMINI_MAX_OUTPUT_TOKENS = 2048
DEFAULT_GEMINI_THINKING_LEVEL = "medium"

VALID_THINKING_LEVELS: tuple[str, ...] = ("minimal", "low", "medium", "high", "xhigh")

DEFAULT_WEB_SEARCH_PROVIDER = "tavily"
VALID_WEB_SEARCH_PROVIDERS: tuple[str, ...] = ("tavily",)
DEFAULT_WEB_SEARCH_MAX_RESULTS = 5
DEFAULT_WEB_SEARCH_TIMEOUT_SECONDS = 15.0
DEFAULT_WEB_SEARCH_DEPTH = "basic"
VALID_WEB_SEARCH_DEPTHS: tuple[str, ...] = ("basic", "advanced")

DEFAULT_DATABASE_URL = "sqlite:///./ai_agent_team.db"

DEFAULT_CORS_ORIGINS: tuple[str, ...] = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
)

DEFAULT_CLERK_JWKS_CACHE_TTL_SECONDS = 300.0

DEFAULT_RATE_LIMIT_PER_MINUTE = 10
DEFAULT_RATE_LIMIT_PER_DAY = 100
DEFAULT_RATE_LIMIT_IP_BURST_REQUESTS = 20
DEFAULT_RATE_LIMIT_IP_BURST_WINDOW_SECONDS = 60

_BACKEND_DIR = Path(__file__).resolve().parents[2]
_ROOT_DIR = _BACKEND_DIR.parent
_DEFAULT_ENV_PATHS: tuple[Path, ...] = (_BACKEND_DIR / ".env", _ROOT_DIR / ".env")
_PLACEHOLDER_VALUES: frozenset[str] = frozenset(
    {
        "",
        "your_gemini_api_key_here",
        "your_tavily_api_key_here",
        "your_api_key_here",
        "your_upstash_redis_rest_url_here",
        "your_upstash_redis_rest_token_here",
        "https://your-instance.clerk.accounts.dev",
        "your_clerk_issuer_here",
        "replace_me",
    }
)


class ConfigurationError(ValueError):
    """Raised when an application configuration value is invalid."""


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


def _normalize_secret_or_optional(raw_value: str | None) -> str | None:
    """Treat blank or placeholder configuration values as unconfigured (None)."""
    if raw_value is None:
        return None
    cleaned = raw_value.strip()
    if cleaned.lower() in _PLACEHOLDER_VALUES:
        return None
    return cleaned


def _parse_bool_setting(name: str, raw_value: str | None, default: bool = False) -> bool:
    """Parse strict boolean flags from environment variables."""
    if raw_value is None or not raw_value.strip():
        return default
    normalized = raw_value.strip().lower()
    if normalized in {"true", "1", "yes", "on"}:
        return True
    if normalized in {"false", "0", "no", "off"}:
        return False
    raise ConfigurationError(f"{name} must be a boolean value (true or false).")


def _parse_int_setting(
    name: str,
    raw_value: str | None,
    default: int,
    *,
    min_value: int,
    max_value: int,
) -> int:
    """Parse and range-check an integer configuration value."""
    if raw_value is None or not raw_value.strip():
        return default
    try:
        parsed = int(raw_value.strip())
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be an integer between {min_value} and {max_value}.") from exc
    if parsed < min_value or parsed > max_value:
        raise ConfigurationError(f"{name} must be between {min_value} and {max_value}.")
    return parsed


def _parse_float_setting(
    name: str,
    raw_value: str | None,
    default: float,
    *,
    min_value: float,
    max_value: float,
) -> float:
    """Parse and range-check a floating-point configuration value."""
    if raw_value is None or not raw_value.strip():
        return default
    try:
        parsed = float(raw_value.strip())
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be a number between {min_value} and {max_value}.") from exc
    if parsed < min_value or parsed > max_value:
        raise ConfigurationError(f"{name} must be between {min_value} and {max_value}.")
    return parsed


def _parse_thinking_level(raw_value: str | None) -> str:
    """Validate GEMINI_THINKING_LEVEL against supported Gemini Interactions API values."""
    if raw_value is None or not raw_value.strip():
        return DEFAULT_GEMINI_THINKING_LEVEL
    normalized = raw_value.strip().lower()
    if normalized not in VALID_THINKING_LEVELS:
        allowed = ", ".join(VALID_THINKING_LEVELS)
        raise ConfigurationError(f"GEMINI_THINKING_LEVEL must be one of: {allowed}.")
    return normalized


def _parse_choice_setting(
    name: str,
    raw_value: str | None,
    default: str,
    valid_choices: tuple[str, ...],
) -> str:
    """Validate an enumerated string configuration value."""
    if raw_value is None or not raw_value.strip():
        return default
    normalized = raw_value.strip().lower()
    if normalized not in valid_choices:
        allowed = ", ".join(valid_choices)
        raise ConfigurationError(f"{name} must be one of: {allowed}.")
    return normalized


def _validate_http_url_setting(
    name: str,
    raw_value: str | None,
    *,
    strip_trailing_slash: bool = True,
) -> str | None:
    """Validate an optional HTTP/HTTPS URL configuration setting cleanly."""
    cleaned = _normalize_secret_or_optional(raw_value)
    if cleaned is None:
        return None
    if any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
        raise ConfigurationError(f"{name} cannot contain whitespace or control characters.")
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ConfigurationError(f"{name} must be a valid http:// or https:// URL.")
    return cleaned.rstrip("/") if strip_trailing_slash else cleaned


def normalize_database_url(database_url: str) -> str:
    """Normalize legacy or bare PostgreSQL schemes to SQLAlchemy's psycopg v3 dialect."""
    if not isinstance(database_url, str):
        return database_url  # type: ignore[unreachable]
    cleaned = database_url.strip()
    if "://" not in cleaned:
        return cleaned
    scheme, remainder = cleaned.split("://", 1)
    if scheme.lower() in {"postgres", "postgresql"}:
        return f"postgresql+psycopg://{remainder}"
    return cleaned


def _validate_database_url(raw_url: str | None) -> str:
    """Validate DATABASE_URL syntax without revealing database credentials."""
    if raw_url is None or not raw_url.strip():
        return DEFAULT_DATABASE_URL
    cleaned = raw_url.strip()
    if any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
        raise ConfigurationError("DATABASE_URL cannot contain whitespace or control characters.")
    if "://" not in cleaned:
        raise ConfigurationError(
            "DATABASE_URL must be a valid SQLAlchemy URL (for example, sqlite:///./ai_agent_team.db)."
        )
    try:
        parsed = urllib.parse.urlparse(cleaned)
    except ValueError:
        raise ConfigurationError("DATABASE_URL is not a valid database connection URL.") from None
    if not parsed.scheme or not parsed.scheme.replace("+", "").replace("_", "").isalnum():
        raise ConfigurationError("DATABASE_URL has an invalid database scheme.")
    if cleaned.lower().startswith("sqlite:"):
        _resolve_sqlite_url(cleaned)
        if cleaned in ("sqlite://", "sqlite:///", "sqlite:////"):
            raise ConfigurationError("SQLite DATABASE_URL must include a database file path or ':memory:'.")
    return cleaned


def _resolve_sqlite_url(database_url: str) -> str:
    """Resolve relative SQLite paths cleanly against the backend directory."""
    if database_url == "sqlite:///:memory:":
        return database_url
    if database_url.startswith("sqlite:///./"):
        relative_part = database_url[len("sqlite:///./") :]
        if not relative_part.strip():
            raise ConfigurationError("Relative SQLite DATABASE_URL must include a filename.")
        resolved = (_BACKEND_DIR / relative_part).resolve()
        return f"sqlite:///{resolved.as_posix()}"
    return database_url


def _parse_cors_origins(raw_origins: str | None) -> tuple[str, ...]:
    """Parse comma-separated CORS origins with safe localhost defaults."""
    if raw_origins is None or not raw_origins.strip():
        return DEFAULT_CORS_ORIGINS
    origins = tuple(item.strip().rstrip("/") for item in raw_origins.split(",") if item.strip())
    if not origins:
        raise ConfigurationError("CORS_ORIGINS must include at least one valid origin.")
    for origin in origins:
        if origin == "*":
            continue
        parsed = urllib.parse.urlparse(origin)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ConfigurationError(f"Invalid CORS origin: '{origin}'.")
    return origins


def _parse_authorized_parties(raw_parties: str | None) -> tuple[str, ...]:
    """Parse optional comma-separated Clerk azp origins cleanly."""
    if raw_parties is None or not raw_parties.strip():
        return ()
    parties = tuple(item.strip().rstrip("/") for item in raw_parties.split(",") if item.strip())
    for party in parties:
        parsed = urllib.parse.urlparse(party)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ConfigurationError(f"Invalid CLERK_AUTHORIZED_PARTIES origin: '{party}'.")
    return parties


@dataclass(frozen=True)
class Settings:
    """Application settings with secret-safe representation."""

    app_env: str = DEFAULT_APP_ENV
    gemini_api_key: str | None = field(default=None, repr=False)
    gemini_model: str = DEFAULT_GEMINI_MODEL
    gemini_timeout_seconds: float = DEFAULT_GEMINI_TIMEOUT_SECONDS
    gemini_max_retries: int = DEFAULT_GEMINI_MAX_RETRIES
    gemini_retry_delay_seconds: float = DEFAULT_GEMINI_RETRY_DELAY_SECONDS
    gemini_max_output_tokens: int = DEFAULT_GEMINI_MAX_OUTPUT_TOKENS
    gemini_thinking_level: str = DEFAULT_GEMINI_THINKING_LEVEL
    tavily_api_key: str | None = field(default=None, repr=False)
    web_search_provider: str = DEFAULT_WEB_SEARCH_PROVIDER
    web_search_max_results: int = DEFAULT_WEB_SEARCH_MAX_RESULTS
    web_search_timeout_seconds: float = DEFAULT_WEB_SEARCH_TIMEOUT_SECONDS
    web_search_depth: str = DEFAULT_WEB_SEARCH_DEPTH
    database_url: str = field(default=DEFAULT_DATABASE_URL, repr=False)
    cors_origins: tuple[str, ...] = DEFAULT_CORS_ORIGINS
    clerk_issuer: str | None = None
    clerk_jwks_url: str | None = None
    clerk_audience: str | None = None
    clerk_authorized_parties: tuple[str, ...] = ()
    clerk_jwks_cache_ttl_seconds: float = DEFAULT_CLERK_JWKS_CACHE_TTL_SECONDS
    upstash_redis_rest_url: str | None = field(default=None, repr=False)
    upstash_redis_rest_token: str | None = field(default=None, repr=False)
    rate_limit_allow_dev_passthrough: bool = False
    rate_limit_per_minute: int = DEFAULT_RATE_LIMIT_PER_MINUTE
    rate_limit_per_day: int = DEFAULT_RATE_LIMIT_PER_DAY
    rate_limit_ip_burst_requests: int = DEFAULT_RATE_LIMIT_IP_BURST_REQUESTS
    rate_limit_ip_burst_window_seconds: int = DEFAULT_RATE_LIMIT_IP_BURST_WINDOW_SECONDS
    trust_proxy_headers: bool = False

    def __post_init__(self) -> None:
        if self.app_env not in VALID_APP_ENVS:
            allowed = ", ".join(VALID_APP_ENVS)
            raise ConfigurationError(f"APP_ENV must be one of: {allowed}.")
        if not isinstance(self.gemini_model, str) or not self.gemini_model.strip():
            raise ConfigurationError("GEMINI_MODEL must be a non-empty model name.")
        if not (1.0 <= self.gemini_timeout_seconds <= 300.0):
            raise ConfigurationError("GEMINI_TIMEOUT_SECONDS must be between 1.0 and 300.0.")
        if isinstance(self.gemini_max_retries, bool) or not (0 <= self.gemini_max_retries <= 5):
            raise ConfigurationError("GEMINI_MAX_RETRIES must be between 0 and 5.")
        if not (0.0 <= self.gemini_retry_delay_seconds <= 10.0):
            raise ConfigurationError("GEMINI_RETRY_DELAY_SECONDS must be between 0.0 and 10.0.")
        if isinstance(self.gemini_max_output_tokens, bool) or not (256 <= self.gemini_max_output_tokens <= 16384):
            raise ConfigurationError("GEMINI_MAX_OUTPUT_TOKENS must be between 256 and 16384.")
        if self.gemini_thinking_level not in VALID_THINKING_LEVELS:
            allowed = ", ".join(VALID_THINKING_LEVELS)
            raise ConfigurationError(f"GEMINI_THINKING_LEVEL must be one of: {allowed}.")
        if self.web_search_provider not in VALID_WEB_SEARCH_PROVIDERS:
            allowed = ", ".join(VALID_WEB_SEARCH_PROVIDERS)
            raise ConfigurationError(f"WEB_SEARCH_PROVIDER must be one of: {allowed}.")
        if isinstance(self.web_search_max_results, bool) or not (1 <= self.web_search_max_results <= 10):
            raise ConfigurationError("WEB_SEARCH_MAX_RESULTS must be between 1 and 10.")
        if not (1.0 <= self.web_search_timeout_seconds <= 60.0):
            raise ConfigurationError("WEB_SEARCH_TIMEOUT_SECONDS must be between 1.0 and 60.0.")
        if self.web_search_depth not in VALID_WEB_SEARCH_DEPTHS:
            allowed = ", ".join(VALID_WEB_SEARCH_DEPTHS)
            raise ConfigurationError(f"WEB_SEARCH_DEPTH must be one of: {allowed}.")
        _validate_database_url(self.database_url)
        if not self.cors_origins:
            raise ConfigurationError("CORS_ORIGINS cannot be empty.")
        if self.app_env == "production" and "*" in self.cors_origins:
            raise ConfigurationError("Wildcard CORS origin '*' is not allowed in production.")
        if self.clerk_issuer is not None:
            _validate_http_url_setting("CLERK_ISSUER", self.clerk_issuer)
        if self.clerk_jwks_url is not None:
            _validate_http_url_setting("CLERK_JWKS_URL", self.clerk_jwks_url, strip_trailing_slash=False)
        if not (60.0 <= self.clerk_jwks_cache_ttl_seconds <= 86400.0):
            raise ConfigurationError("CLERK_JWKS_CACHE_TTL_SECONDS must be between 60 and 86400.")
        if self.upstash_redis_rest_url is not None:
            _validate_http_url_setting("UPSTASH_REDIS_REST_URL", self.upstash_redis_rest_url)
        if self.app_env == "production" and self.rate_limit_allow_dev_passthrough:
            raise ConfigurationError(
                "RATE_LIMIT_ALLOW_DEV_PASSTHROUGH cannot be enabled when APP_ENV=production."
            )
        if isinstance(self.rate_limit_per_minute, bool) or not (1 <= self.rate_limit_per_minute <= 1000):
            raise ConfigurationError("RATE_LIMIT_PER_MINUTE must be between 1 and 1000.")
        if isinstance(self.rate_limit_per_day, bool) or not (1 <= self.rate_limit_per_day <= 100000):
            raise ConfigurationError("RATE_LIMIT_PER_DAY must be between 1 and 100000.")
        if (
            isinstance(self.rate_limit_ip_burst_requests, bool)
            or not (1 <= self.rate_limit_ip_burst_requests <= 5000)
        ):
            raise ConfigurationError("RATE_LIMIT_IP_BURST_REQUESTS must be between 1 and 5000.")
        if (
            isinstance(self.rate_limit_ip_burst_window_seconds, bool)
            or not (1 <= self.rate_limit_ip_burst_window_seconds <= 3600)
        ):
            raise ConfigurationError("RATE_LIMIT_IP_BURST_WINDOW_SECONDS must be between 1 and 3600.")

    @property
    def has_gemini_api_key(self) -> bool:
        """Return True when a non-placeholder Gemini API key is configured."""
        return bool(self.gemini_api_key)

    @property
    def has_search_api_key(self) -> bool:
        """Return True when a non-placeholder web search API key is configured."""
        return bool(self.tavily_api_key)

    @property
    def api_key_status(self) -> str:
        """Return a safe status string that never reveals the actual key."""
        return "configured" if self.has_gemini_api_key else "not_configured"

    @property
    def search_api_key_status(self) -> str:
        """Return a safe status string for the web search key without revealing it."""
        return "configured" if self.has_search_api_key else "not_configured"

    @property
    def timeout_ms(self) -> int:
        """Return the configured timeout converted to milliseconds for Google Gen AI HttpOptions."""
        return int(round(self.gemini_timeout_seconds * 1000))

    @property
    def resolved_database_url(self) -> str:
        """Return the SQLAlchemy URL normalized for runtime (SQLite paths and psycopg dialect)."""
        return normalize_database_url(_resolve_sqlite_url(self.database_url))

    @property
    def database_backend(self) -> str:
        """Return a safe backend name without revealing paths or credentials."""
        try:
            scheme = urllib.parse.urlparse(self.resolved_database_url).scheme.lower()
        except ValueError:
            return "unknown"
        return scheme.split("+", 1)[0] or "unknown"

    @property
    def resolved_clerk_jwks_url(self) -> str | None:
        """Resolve Clerk JWKS endpoint from explicit CLERK_JWKS_URL or CLERK_ISSUER."""
        if self.clerk_jwks_url:
            return self.clerk_jwks_url
        if self.clerk_issuer:
            return f"{self.clerk_issuer.rstrip('/')}/.well-known/jwks.json"
        return None

    @property
    def has_clerk_auth_config(self) -> bool:
        """Return True when Clerk issuer and JWKS URL are configured."""
        return bool(self.clerk_issuer and self.resolved_clerk_jwks_url)

    @property
    def clerk_auth_status(self) -> str:
        """Return a safe Clerk authentication status string."""
        return "configured" if self.has_clerk_auth_config else "not_configured"

    @property
    def has_upstash_config(self) -> bool:
        """Return True when both Upstash REST URL and token are configured."""
        return bool(self.upstash_redis_rest_url and self.upstash_redis_rest_token)

    @property
    def upstash_status(self) -> str:
        """Return a safe Upstash rate-limiter status string without leaking secrets."""
        return "configured" if self.has_upstash_config else "not_configured"

    @property
    def can_use_rate_limit_dev_passthrough(self) -> bool:
        """Return True ONLY when running locally in development mode with explicit dev opt-in."""
        if self.app_env != "development" or not self.rate_limit_allow_dev_passthrough:
            return False
        if os.environ.get("RENDER", "").strip().lower() == "true":
            return False
        if os.environ.get("VERCEL", "").strip().lower() == "true":
            return False
        return True


def _resolve_setting_value(name: str, file_values: dict[str, str]) -> str | None:
    """Resolve an environment setting preferring OS env over .env file values."""
    env_val = os.environ.get(name)
    if env_val is not None:
        return env_val
    return file_values.get(name)


def get_settings(env_paths: tuple[Path, ...] | None = None) -> Settings:
    """Load application settings from environment variables and optional .env files."""
    file_values: dict[str, str] = {}
    paths_to_read = env_paths if env_paths is not None else _DEFAULT_ENV_PATHS

    # Read from lowest priority (root .env) to highest file priority (backend/.env)
    for path in reversed(paths_to_read):
        file_values.update(_parse_env_file(path))

    app_env = _parse_choice_setting(
        "APP_ENV",
        _resolve_setting_value("APP_ENV", file_values),
        DEFAULT_APP_ENV,
        VALID_APP_ENVS,
    )

    raw_api_key = _resolve_setting_value("GEMINI_API_KEY", file_values)
    raw_model = _resolve_setting_value("GEMINI_MODEL", file_values) or DEFAULT_GEMINI_MODEL
    clean_model = raw_model.strip() or DEFAULT_GEMINI_MODEL

    timeout_seconds = _parse_float_setting(
        "GEMINI_TIMEOUT_SECONDS",
        _resolve_setting_value("GEMINI_TIMEOUT_SECONDS", file_values),
        DEFAULT_GEMINI_TIMEOUT_SECONDS,
        min_value=1.0,
        max_value=300.0,
    )
    max_retries = _parse_int_setting(
        "GEMINI_MAX_RETRIES",
        _resolve_setting_value("GEMINI_MAX_RETRIES", file_values),
        DEFAULT_GEMINI_MAX_RETRIES,
        min_value=0,
        max_value=5,
    )
    retry_delay_seconds = _parse_float_setting(
        "GEMINI_RETRY_DELAY_SECONDS",
        _resolve_setting_value("GEMINI_RETRY_DELAY_SECONDS", file_values),
        DEFAULT_GEMINI_RETRY_DELAY_SECONDS,
        min_value=0.0,
        max_value=10.0,
    )
    max_output_tokens = _parse_int_setting(
        "GEMINI_MAX_OUTPUT_TOKENS",
        _resolve_setting_value("GEMINI_MAX_OUTPUT_TOKENS", file_values),
        DEFAULT_GEMINI_MAX_OUTPUT_TOKENS,
        min_value=256,
        max_value=16384,
    )
    thinking_level = _parse_thinking_level(
        _resolve_setting_value("GEMINI_THINKING_LEVEL", file_values)
    )
    raw_tavily_key = _resolve_setting_value("TAVILY_API_KEY", file_values)
    web_search_provider = _parse_choice_setting(
        "WEB_SEARCH_PROVIDER",
        _resolve_setting_value("WEB_SEARCH_PROVIDER", file_values),
        DEFAULT_WEB_SEARCH_PROVIDER,
        VALID_WEB_SEARCH_PROVIDERS,
    )
    web_search_max_results = _parse_int_setting(
        "WEB_SEARCH_MAX_RESULTS",
        _resolve_setting_value("WEB_SEARCH_MAX_RESULTS", file_values),
        DEFAULT_WEB_SEARCH_MAX_RESULTS,
        min_value=1,
        max_value=10,
    )
    web_search_timeout_seconds = _parse_float_setting(
        "WEB_SEARCH_TIMEOUT_SECONDS",
        _resolve_setting_value("WEB_SEARCH_TIMEOUT_SECONDS", file_values),
        DEFAULT_WEB_SEARCH_TIMEOUT_SECONDS,
        min_value=1.0,
        max_value=60.0,
    )
    web_search_depth = _parse_choice_setting(
        "WEB_SEARCH_DEPTH",
        _resolve_setting_value("WEB_SEARCH_DEPTH", file_values),
        DEFAULT_WEB_SEARCH_DEPTH,
        VALID_WEB_SEARCH_DEPTHS,
    )
    database_url = _validate_database_url(_resolve_setting_value("DATABASE_URL", file_values))
    cors_origins = _parse_cors_origins(_resolve_setting_value("CORS_ORIGINS", file_values))

    clerk_issuer = _validate_http_url_setting(
        "CLERK_ISSUER",
        _resolve_setting_value("CLERK_ISSUER", file_values),
        strip_trailing_slash=True,
    )
    clerk_jwks_url = _validate_http_url_setting(
        "CLERK_JWKS_URL",
        _resolve_setting_value("CLERK_JWKS_URL", file_values),
        strip_trailing_slash=False,
    )
    clerk_audience = _normalize_secret_or_optional(
        _resolve_setting_value("CLERK_AUDIENCE", file_values)
    )
    clerk_authorized_parties = _parse_authorized_parties(
        _resolve_setting_value("CLERK_AUTHORIZED_PARTIES", file_values)
    )
    clerk_jwks_cache_ttl_seconds = _parse_float_setting(
        "CLERK_JWKS_CACHE_TTL_SECONDS",
        _resolve_setting_value("CLERK_JWKS_CACHE_TTL_SECONDS", file_values),
        DEFAULT_CLERK_JWKS_CACHE_TTL_SECONDS,
        min_value=60.0,
        max_value=86400.0,
    )

    upstash_redis_rest_url = _validate_http_url_setting(
        "UPSTASH_REDIS_REST_URL",
        _resolve_setting_value("UPSTASH_REDIS_REST_URL", file_values),
        strip_trailing_slash=True,
    )
    upstash_redis_rest_token = _normalize_secret_or_optional(
        _resolve_setting_value("UPSTASH_REDIS_REST_TOKEN", file_values)
    )
    rate_limit_allow_dev_passthrough = _parse_bool_setting(
        "RATE_LIMIT_ALLOW_DEV_PASSTHROUGH",
        _resolve_setting_value("RATE_LIMIT_ALLOW_DEV_PASSTHROUGH", file_values),
        default=False,
    )
    rate_limit_per_minute = _parse_int_setting(
        "RATE_LIMIT_PER_MINUTE",
        _resolve_setting_value("RATE_LIMIT_PER_MINUTE", file_values),
        DEFAULT_RATE_LIMIT_PER_MINUTE,
        min_value=1,
        max_value=1000,
    )
    rate_limit_per_day = _parse_int_setting(
        "RATE_LIMIT_PER_DAY",
        _resolve_setting_value("RATE_LIMIT_PER_DAY", file_values),
        DEFAULT_RATE_LIMIT_PER_DAY,
        min_value=1,
        max_value=100000,
    )
    rate_limit_ip_burst_requests = _parse_int_setting(
        "RATE_LIMIT_IP_BURST_REQUESTS",
        _resolve_setting_value("RATE_LIMIT_IP_BURST_REQUESTS", file_values),
        DEFAULT_RATE_LIMIT_IP_BURST_REQUESTS,
        min_value=1,
        max_value=5000,
    )
    rate_limit_ip_burst_window_seconds = _parse_int_setting(
        "RATE_LIMIT_IP_BURST_WINDOW_SECONDS",
        _resolve_setting_value("RATE_LIMIT_IP_BURST_WINDOW_SECONDS", file_values),
        DEFAULT_RATE_LIMIT_IP_BURST_WINDOW_SECONDS,
        min_value=1,
        max_value=3600,
    )
    trust_proxy_headers = _parse_bool_setting(
        "TRUST_PROXY_HEADERS",
        _resolve_setting_value("TRUST_PROXY_HEADERS", file_values),
        default=False,
    )

    return Settings(
        app_env=app_env,
        gemini_api_key=_normalize_secret_or_optional(raw_api_key),
        gemini_model=clean_model,
        gemini_timeout_seconds=timeout_seconds,
        gemini_max_retries=max_retries,
        gemini_retry_delay_seconds=retry_delay_seconds,
        gemini_max_output_tokens=max_output_tokens,
        gemini_thinking_level=thinking_level,
        tavily_api_key=_normalize_secret_or_optional(raw_tavily_key),
        web_search_provider=web_search_provider,
        web_search_max_results=web_search_max_results,
        web_search_timeout_seconds=web_search_timeout_seconds,
        web_search_depth=web_search_depth,
        database_url=database_url,
        cors_origins=cors_origins,
        clerk_issuer=clerk_issuer,
        clerk_jwks_url=clerk_jwks_url,
        clerk_audience=clerk_audience,
        clerk_authorized_parties=clerk_authorized_parties,
        clerk_jwks_cache_ttl_seconds=clerk_jwks_cache_ttl_seconds,
        upstash_redis_rest_url=upstash_redis_rest_url,
        upstash_redis_rest_token=upstash_redis_rest_token,
        rate_limit_allow_dev_passthrough=rate_limit_allow_dev_passthrough,
        rate_limit_per_minute=rate_limit_per_minute,
        rate_limit_per_day=rate_limit_per_day,
        rate_limit_ip_burst_requests=rate_limit_ip_burst_requests,
        rate_limit_ip_burst_window_seconds=rate_limit_ip_burst_window_seconds,
        trust_proxy_headers=trust_proxy_headers,
    )
