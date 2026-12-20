"""Modular web search providers and source URL validation (Day 9)."""

from __future__ import annotations

import json
import socket
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

from app.agents.models import (
    InvalidQuestionError,
    MissingSearchAPIKeyError,
    ResearchSource,
    SearchTimeoutError,
    WebSearchError,
)
from app.core.config import Settings, get_settings

TAVILY_SEARCH_ENDPOINT = "https://api.tavily.com/search"
MAX_SNIPPET_LENGTH = 500

HttpPostCallable = Callable[[str, dict[str, Any], dict[str, str], float], tuple[int, str]]


def _sanitize_search_error(text: str, secret_values: tuple[str | None, ...] = ()) -> str:
    """Remove any API keys or bearer tokens before surfacing an error message."""
    cleaned = text.strip()
    for secret in secret_values:
        if secret and len(secret) >= 4:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    lowered = cleaned.lower()
    if "bearer " in lowered:
        parts = cleaned.split()
        redacted_parts: list[str] = []
        skip_next = False
        for part in parts:
            if skip_next:
                redacted_parts.append("[REDACTED]")
                skip_next = False
                continue
            if part.lower() == "bearer":
                redacted_parts.append(part)
                skip_next = True
            else:
                redacted_parts.append(part)
        cleaned = " ".join(redacted_parts)
    return cleaned or "Unexpected web search error."


def is_valid_http_url(raw_url: Any) -> bool:
    """Return True if raw_url is a well-formed http or https URL with a valid host."""
    if not isinstance(raw_url, str):
        return False
    candidate = raw_url.strip()
    if not candidate:
        return False
    if any(ch.isspace() or ord(ch) < 32 for ch in candidate):
        return False

    try:
        parsed = urllib.parse.urlparse(candidate)
        _ = parsed.port
    except ValueError:
        return False

    if parsed.scheme.lower() not in {"http", "https"}:
        return False
    if not parsed.netloc:
        return False

    hostname = parsed.hostname or ""
    if not hostname:
        return False
    if hostname != "localhost" and ("." not in hostname or hostname.startswith(".") or hostname.endswith(".") or ".." in hostname):
        return False
    return True


def _normalize_url_for_dedup(url: str) -> tuple[str, str, str]:
    """Build a comparison key for duplicate detection without altering the original URL."""
    parsed = urllib.parse.urlparse(url.strip())
    host = parsed.netloc.lower()
    path = parsed.path.rstrip("/") or "/"
    return (host, path, parsed.query)


def _clean_snippet(raw_snippet: Any) -> str:
    """Normalize and bound retrieved description snippets."""
    if not isinstance(raw_snippet, str):
        return ""
    collapsed = " ".join(raw_snippet.split())
    if len(collapsed) <= MAX_SNIPPET_LENGTH:
        return collapsed
    return collapsed[: MAX_SNIPPET_LENGTH - 3].rstrip() + "..."


def validate_and_deduplicate_sources(
    raw_results: list[dict[str, Any]],
    *,
    provider: str = "tavily",
    max_results: int | None = None,
) -> list[ResearchSource]:
    """Validate URLs and remove duplicate sources while preserving original URLs verbatim."""
    validated: list[ResearchSource] = []
    seen_keys: set[tuple[str, str, str]] = set()

    for item in raw_results:
        if not isinstance(item, dict):
            continue

        raw_url = item.get("url")
        if not is_valid_http_url(raw_url):
            continue

        # Keep the provider's original URL string intact (only stripping outer whitespace if any).
        original_url = raw_url.strip()
        dedup_key = _normalize_url_for_dedup(original_url)
        if dedup_key in seen_keys:
            continue

        raw_title = item.get("title")
        title = " ".join(str(raw_title).split()) if raw_title is not None else ""
        description = _clean_snippet(item.get("content") or item.get("description") or "")

        if not title:
            parsed = urllib.parse.urlparse(original_url)
            title = parsed.hostname or original_url

        seen_keys.add(dedup_key)
        validated.append(
            ResearchSource(
                title=title,
                url=original_url,
                description=description,
                provider=provider,
            )
        )
        if max_results is not None and len(validated) >= max_results:
            break

    return validated


def sanitize_research_sources(sources: list[ResearchSource]) -> list[ResearchSource]:
    """Validate and deduplicate pre-built ResearchSource items while preserving original URLs."""
    validated: list[ResearchSource] = []
    seen_keys: set[tuple[str, str, str]] = set()

    for item in sources:
        if not isinstance(item, ResearchSource):
            raise WebSearchError("Search provider returned an invalid source object.")
        if not is_valid_http_url(item.url):
            continue

        original_url = item.url.strip()
        dedup_key = _normalize_url_for_dedup(original_url)
        if dedup_key in seen_keys:
            continue

        seen_keys.add(dedup_key)
        clean_title = " ".join(item.title.split()) if isinstance(item.title, str) else ""
        if not clean_title:
            clean_title = urllib.parse.urlparse(original_url).hostname or original_url
        validated.append(
            ResearchSource(
                title=clean_title,
                url=original_url,
                description=_clean_snippet(item.description),
                provider=" ".join(str(item.provider or "tavily").split()) or "tavily",
            )
        )

    return validated


def _default_http_post(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    timeout_seconds: float,
) -> tuple[int, str]:
    """Send an HTTPS POST JSON request using Python's standard library."""
    body_bytes = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url=url,
        data=body_bytes,
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
            status_code = getattr(response, "status", response.getcode())
            raw_body = response.read().decode("utf-8", errors="replace")
            return int(status_code), raw_body
    except urllib.error.HTTPError as exc:
        error_body = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        return int(exc.code), error_body
    except (TimeoutError, socket.timeout) as exc:
        raise SearchTimeoutError(
            f"Web search timed out after {timeout_seconds} seconds."
        ) from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            raise SearchTimeoutError(
                f"Web search timed out after {timeout_seconds} seconds."
            ) from exc
        raise WebSearchError(f"Network error during web search: {exc.reason}") from exc


class TavilySearchProvider:
    """Web search provider backed by the Tavily Search REST API."""

    provider_name = "tavily"

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        http_post: HttpPostCallable | None = None,
        endpoint_url: str = TAVILY_SEARCH_ENDPOINT,
    ) -> None:
        self._settings = settings
        self._http_post: HttpPostCallable = http_post or _default_http_post
        self.endpoint_url = endpoint_url

    def _get_settings(self) -> Settings:
        return self._settings if self._settings is not None else get_settings()

    def search(self, query: str, max_results: int | None = None) -> list[ResearchSource]:
        """Execute a Tavily search and return validated, deduplicated sources."""
        if not isinstance(query, str) or not query.strip():
            raise InvalidQuestionError("Search query cannot be empty.")

        clean_query = " ".join(query.strip().split())
        settings = self._get_settings()

        if not settings.has_search_api_key:
            raise MissingSearchAPIKeyError(
                "TAVILY_API_KEY is not configured. Set TAVILY_API_KEY in .env to enable web search."
            )

        effective_max_results = (
            max_results if max_results is not None else settings.web_search_max_results
        )
        if isinstance(effective_max_results, bool) or not (1 <= effective_max_results <= 10):
            raise WebSearchError("max_results must be between 1 and 10.")

        headers = {
            "Authorization": f"Bearer {settings.tavily_api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        payload = {
            "query": clean_query,
            "search_depth": settings.web_search_depth,
            "topic": "general",
            "max_results": effective_max_results,
            "include_answer": False,
            "include_raw_content": False,
        }

        try:
            status_code, response_text = self._http_post(
                self.endpoint_url,
                payload,
                headers,
                settings.web_search_timeout_seconds,
            )
        except (SearchTimeoutError, WebSearchError):
            raise
        except (TimeoutError, socket.timeout) as exc:
            raise SearchTimeoutError(
                f"Web search timed out after {settings.web_search_timeout_seconds} seconds."
            ) from exc
        except OSError as exc:
            safe_msg = _sanitize_search_error(str(exc), (settings.tavily_api_key,))
            raise WebSearchError(f"Network error during web search: {safe_msg}") from exc
        except Exception as exc:
            safe_msg = _sanitize_search_error(str(exc), (settings.tavily_api_key,))
            raise WebSearchError(f"Unexpected web search failure: {safe_msg}") from exc

        if status_code in (408, 504):
            raise SearchTimeoutError(f"Web search provider timed out (HTTP {status_code}).")
        if status_code in (401, 403):
            raise WebSearchError(
                f"Web search authentication failed (HTTP {status_code}). Verify TAVILY_API_KEY."
            )
        if status_code == 429:
            raise WebSearchError(
                "Web search rate limit exceeded (HTTP 429). Please try again shortly."
            )
        if status_code < 200 or status_code >= 300:
            raise WebSearchError(f"Web search API returned HTTP {status_code}.")

        try:
            parsed = json.loads(response_text)
        except (json.JSONDecodeError, TypeError) as exc:
            raise WebSearchError("Web search provider returned invalid JSON.") from exc

        if not isinstance(parsed, dict) or not isinstance(parsed.get("results"), list):
            raise WebSearchError(
                "Web search response is missing a valid 'results' list."
            )

        return validate_and_deduplicate_sources(
            parsed["results"],
            provider=self.provider_name,
            max_results=effective_max_results,
        )
