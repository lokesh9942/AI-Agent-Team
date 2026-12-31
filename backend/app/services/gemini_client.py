"""Google Gen AI SDK client service with timeouts, retries, and strict JSON validation."""

import inspect
import logging
import random
import re
import time
from collections.abc import Callable
from typing import Any

import httpx2
from google import genai
from google.genai import errors as genai_errors
from google.genai._gaos.errors.genaierror import GenAiError
from pydantic import BaseModel, Field, ValidationError

logger = logging.getLogger(__name__)

from app.agents.models import (
    GeminiRateLimitError,
    MissingAPIKeyError,
    ModelUnavailableError,
    ResearchGenerationError,
    ResearchReport,
    ResearchSection,
    ResearchSource,
)
from app.core.config import Settings, get_settings

RESEARCH_SYSTEM_INSTRUCTION = (
    "You are an expert Research Agent in an educational AI study assistant. "
    "Analyze the user's research question carefully and produce clear, accurate, "
    "beginner-friendly study material. Follow these quality rules strictly:\n"
    "1. Summarize what the user's question is asking in 'request_summary'.\n"
    "2. Organize findings into 2 to 5 distinct, descriptive section headings "
    "(never use generic headings like 'Misc' or 'Notes' and never repeat headings).\n"
    "3. Include 2 to 5 clear, complete-sentence bullet points per section; avoid vague "
    "filler like 'etc.' or 'and stuff', and briefly define technical terms when helpful.\n"
    "4. Write a concise 'conclusion' synthesizing the core takeaways without repeating "
    "'request_summary' word-for-word.\n"
    "5. When retrieved web search snippets are provided, ground your report in those snippets "
    "and distinguish facts supported by retrieved sources from general AI background knowledge.\n"
    "6. Do not invent fake citations, URLs, or unverified statistics; do not claim that "
    "source web pages were opened or independently fact-checked. If a topic involves "
    "uncertainty or debate, note it honestly.\n"
    "7. Return ONLY valid JSON matching the requested schema."
)

_TRANSIENT_STATUS_CODES: frozenset[int] = frozenset({408, 429, 500, 502, 503, 504})
_MAX_TOTAL_BUDGET_SECONDS = 90.0
_TOTAL_BUDGET_MULTIPLIER = 1.5
_INTERACTION_MIN_RETRY_FRACTION = 0.75
_MODEL_CHECK_MIN_RETRY_SECONDS = 5.0
_INVALID_PLACEHOLDERS: frozenset[str] = frozenset({"n/a", "na", "none", "null", "todo", "tbd", "unknown"})
_JSON_FENCE_PATTERN = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL | re.IGNORECASE)
_KEY_SCRUB_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"AIza[0-9A-Za-z_-]{10,}"),
    re.compile(r"([?&]key=)[^&\s]+", re.IGNORECASE),
)


class ResearchSectionSchema(BaseModel):
    """Pydantic schema constraining each section returned by Gemini."""

    heading: str = Field(..., min_length=2, description="Clear, descriptive section heading.")
    key_points: list[str] = Field(
        ...,
        min_length=1,
        description="Concise, informative bullet points under this heading.",
    )


class ResearchReportSchema(BaseModel):
    """Pydantic schema constraining the structured JSON report from Gemini."""

    title: str = Field(..., min_length=3, description="Clear title for the research report.")
    request_summary: str = Field(
        ...,
        min_length=5,
        description="1-2 sentence explanation showing how the agent understood the user's request.",
    )
    sections: list[ResearchSectionSchema] = Field(
        ...,
        min_length=1,
        description="Ordered research sections, each with a heading and key points.",
    )
    conclusion: str = Field(
        ...,
        min_length=5,
        description="Clear concluding summary synthesizing the main takeaways.",
    )


def _sanitize_error_text(text: str, api_key: str | None) -> str:
    """Redact any API key material from text before formatting errors."""
    cleaned = text
    if api_key:
        cleaned = cleaned.replace(api_key, "[REDACTED]")
    for pattern in _KEY_SCRUB_PATTERNS:
        if pattern.groups:
            cleaned = pattern.sub(r"\1[REDACTED]", cleaned)
        else:
            cleaned = pattern.sub("[REDACTED]", cleaned)
    return cleaned


def _iter_exception_chain(exc: BaseException) -> list[BaseException]:
    """Return an exception and its explicit __cause__ chain without cycling."""
    chain: list[BaseException] = []
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append(current)
        current = current.__cause__
    return chain


def _extract_status_code(exc: BaseException) -> int | None:
    """Extract an HTTP status code from google-genai SDK or GAOS exceptions."""
    for attr in ("status_code", "code"):
        val = getattr(exc, attr, None)
        if isinstance(val, int) and not isinstance(val, bool):
            return val
    for resp_attr in ("raw_response", "response"):
        raw_resp = getattr(exc, resp_attr, None)
        if raw_resp is not None:
            resp_code = getattr(raw_resp, "status_code", None)
            if isinstance(resp_code, int) and not isinstance(resp_code, bool):
                return resp_code
    return None


def _extract_retry_after_seconds(exc: BaseException) -> float | None:
    """Extract numeric Retry-After seconds from an SDK exception response if present."""
    for resp_attr in ("raw_response", "response"):
        raw_resp = getattr(exc, resp_attr, None)
        headers = getattr(raw_resp, "headers", None) if raw_resp is not None else None
        if headers and hasattr(headers, "get"):
            raw_header = headers.get("retry-after") or headers.get("Retry-After")
            if raw_header is not None:
                try:
                    return float(str(raw_header).strip())
                except ValueError:
                    pass
    return None


def _is_non_retryable_rate_limit(exc: BaseException, *, retry_delay_cap: float = 10.0) -> bool:
    """Return True when a 429 indicates exhausted quota or an impractical retry wait."""
    retry_after = _extract_retry_after_seconds(exc)
    if retry_after is not None and retry_after > retry_delay_cap:
        return True

    lowered = str(exc).lower()
    exhausted_cues = (
        "per day",
        "daily",
        "limit: 0",
        "exceeded your current quota",
    )
    if any(cue in lowered for cue in exhausted_cues):
        return True

    if re.search(r"retry in\s*(?:\d+\s*h|\d+\s*m(?!s))", lowered):
        return True

    return False


def _is_timeout_exception(exc: BaseException) -> bool:
    """Return True if an exception or its wrapped cause represents a timeout."""
    for item in _iter_exception_chain(exc):
        if isinstance(item, (TimeoutError, httpx2.TimeoutException)) or type(item).__name__ == "APITimeoutError":
            return True
        if _extract_status_code(item) in (408, 504):
            return True
    return False


def _is_transient_exception(exc: BaseException) -> bool:
    """Return True when an exception is safe to retry (429/5xx/timeouts/network)."""
    for item in _iter_exception_chain(exc):
        if isinstance(item, (TimeoutError, ConnectionError, OSError, httpx2.TimeoutException, httpx2.TransportError)):
            return True
        if type(item).__name__ in ("APITimeoutError", "APIConnectionError"):
            return True
        status_code = _extract_status_code(item)
        if status_code == 429:
            return not _is_non_retryable_rate_limit(item)
        if status_code is not None:
            return status_code in _TRANSIENT_STATUS_CODES
    return False


def _classify_error_category(exc: BaseException, status_code: int | None) -> str:
    """Map a Gemini SDK/network exception to a safe, fixed diagnostic category."""
    if status_code in (401, 403):
        return "auth"
    if status_code == 429:
        return "quota_exhausted" if _is_non_retryable_rate_limit(exc) else "rate_limit"
    if _is_timeout_exception(exc):
        return "timeout"
    if status_code == 404:
        return "not_found"
    if status_code == 400:
        return "bad_request"
    if status_code in (500, 502, 503):
        return "upstream_5xx"
    return "unknown"


def _compute_total_budget_seconds(per_call_timeout: float) -> float:
    """Compute a shared per-request deadline budget across model check and generation."""
    return max(
        per_call_timeout,
        min(per_call_timeout * _TOTAL_BUDGET_MULTIPLIER, _MAX_TOTAL_BUDGET_SECONDS),
    )


def _default_equal_jitter(base_delay: float) -> float:
    """Apply 50%-100% equal jitter so retries spread out without exceeding base_delay."""
    if base_delay <= 0:
        return 0.0
    sampled = random.uniform(base_delay * 0.5, base_delay)
    if base_delay >= 0.01:
        return round(sampled, 3)
    return sampled


def _log_gemini_failure(
    *,
    stage: str,
    model: str,
    exc: BaseException,
    attempt: int,
    max_attempts: int,
    elapsed_ms: int,
    will_retry: bool,
    retry_delay_s: float | None = None,
    skip_reason: str | None = None,
) -> None:
    """Log Gemini failures using an explicit allowlist of safe diagnostic fields only."""
    status_code = _extract_status_code(exc)
    error_category = _classify_error_category(exc, status_code)
    fields: dict[str, object] = {
        "event": "gemini_request_failed",
        "stage": stage,
        "model": model,
        "exception_type": type(exc).__name__,
        "http_status": status_code if status_code is not None else "none",
        "error_category": error_category,
        "attempt": attempt,
        "max_attempts": max_attempts,
        "elapsed_ms": max(0, int(elapsed_ms)),
        "will_retry": will_retry,
    }
    if will_retry and retry_delay_s is not None:
        fields["retry_delay_s"] = retry_delay_s
    if skip_reason is not None:
        fields["skip_reason"] = skip_reason
    message = " ".join(f"{key}={value}" for key, value in fields.items())
    if will_retry:
        logger.warning("%s", message)
    else:
        logger.error("%s", message)


_SAFE_USAGE_FIELDS: tuple[tuple[str, str], ...] = (
    ("total_input_tokens", "input_tokens"),
    ("total_output_tokens", "output_tokens"),
    ("total_thought_tokens", "thought_tokens"),
    ("total_tokens", "total_tokens"),
)


def _extract_safe_usage_fields(result: Any) -> dict[str, int]:
    """Extract only non-negative integer token counts from an Interaction usage object."""
    usage = getattr(result, "usage", None)
    if usage is None:
        return {}
    extracted: dict[str, int] = {}
    for attr_name, log_key in _SAFE_USAGE_FIELDS:
        val = getattr(usage, attr_name, None)
        if isinstance(val, int) and not isinstance(val, bool) and val >= 0:
            extracted[log_key] = val
    return extracted


def _log_gemini_success(
    *,
    stage: str,
    model: str,
    attempt: int,
    elapsed_ms: int,
    result: Any = None,
) -> None:
    """Log Gemini success using an explicit allowlist of safe diagnostic fields only."""
    fields: dict[str, object] = {
        "event": "gemini_request_succeeded",
        "stage": stage,
        "model": model,
        "attempt": attempt,
        "elapsed_ms": max(0, int(elapsed_ms)),
    }
    fields.update(_extract_safe_usage_fields(result))
    message = " ".join(f"{key}={value}" for key, value in fields.items())
    logger.info("%s", message)


def _strip_json_code_fence(raw_output: str) -> str:
    """Remove optional surrounding ```json ... ``` markdown fences if present."""
    match = _JSON_FENCE_PATTERN.match(raw_output)
    if match:
        return match.group(1).strip()
    return raw_output.strip()


def _validate_clean_field(value: str, field_name: str) -> str:
    """Trim whitespace and reject blank or meaningless placeholder strings."""
    cleaned = " ".join(value.split())
    if not cleaned or cleaned.lower() in _INVALID_PLACEHOLDERS:
        raise ResearchGenerationError(
            f"Gemini returned an empty or placeholder value for '{field_name}'."
        )
    return cleaned


class GeminiResearchProvider:
    """Calls Google's Gemini Interactions API with timeout, retries, and strict validation."""

    mode = "gemini"

    def __init__(
        self,
        settings: Settings | None = None,
        client_factory: Callable[[str], Any] | None = None,
        sleep_fn: Callable[[float], None] | None = None,
        jitter_fn: Callable[[float], float] | None = None,
    ) -> None:
        self._settings = settings if settings is not None else get_settings()
        self._client_factory = client_factory
        self._sleep_fn = sleep_fn or time.sleep
        self._jitter_fn = jitter_fn or _default_equal_jitter

    def _apply_jitter(self, base_delay: float) -> float:
        """Apply bounded jitter in [0, base_delay] using the configured jitter function."""
        if base_delay <= 0:
            return 0.0
        jittered = float(self._jitter_fn(base_delay))
        return max(0.0, min(base_delay, jittered))

    @property
    def model(self) -> str:
        """Return the configured Gemini model name."""
        return self._settings.gemini_model

    def _build_client(self) -> Any:
        """Ensure an API key exists and create a Gemini client with configured timeout."""
        if not self._settings.has_gemini_api_key or not self._settings.gemini_api_key:
            raise MissingAPIKeyError(
                "GEMINI_API_KEY is not configured. Copy .env.example to .env and add your Gemini API key."
            )
        if self._client_factory is not None:
            return self._client_factory(self._settings.gemini_api_key)
        # Disable SDK-internal retries so GeminiResearchProvider enforces bounded timeouts/retries
        # and does not sleep synchronously on multi-hour 429 Retry-After headers.
        return genai.Client(
            api_key=self._settings.gemini_api_key,
            http_options={
                "timeout": self._settings.timeout_ms,
                "retry_options": {"attempts": 1},
            },
        )

    def _execute_with_retry(
        self,
        operation: Callable[[float], Any],
        *,
        stage: str = "gemini_call",
        deadline: float | None = None,
        min_retry_budget: float = 0.0,
    ) -> Any:
        """Run an SDK operation with bounded jittered backoff under a shared wall-clock deadline."""
        max_attempts = 1 + self._settings.gemini_max_retries
        last_exc: Exception | None = None

        for attempt in range(max_attempts):
            started = time.monotonic()
            if deadline is not None:
                remaining = deadline - started
                if remaining <= 0:
                    timeout_exc = TimeoutError("Gemini request deadline exhausted.")
                    _log_gemini_failure(
                        stage=stage,
                        model=self.model,
                        exc=timeout_exc,
                        attempt=attempt,
                        max_attempts=max_attempts,
                        elapsed_ms=0,
                        will_retry=False,
                        skip_reason="deadline_exhausted",
                    )
                    raise timeout_exc
                attempt_timeout_s = min(self._settings.gemini_timeout_seconds, remaining)
            else:
                attempt_timeout_s = self._settings.gemini_timeout_seconds

            try:
                result = operation(attempt_timeout_s)
            except Exception as exc:
                last_exc = exc
                finished = time.monotonic()
                elapsed_ms = int((finished - started) * 1000)
                should_retry = attempt < (max_attempts - 1) and _is_transient_exception(exc)
                skip_reason: str | None = None
                delay = 0.0
                if should_retry:
                    base_delay = self._settings.gemini_retry_delay_seconds * (2**attempt)
                    delay = self._apply_jitter(base_delay)
                    if deadline is not None:
                        remaining_after_sleep = deadline - finished - delay
                        if remaining_after_sleep < min_retry_budget:
                            should_retry = False
                            skip_reason = "deadline_exhausted"
                _log_gemini_failure(
                    stage=stage,
                    model=self.model,
                    exc=exc,
                    attempt=attempt + 1,
                    max_attempts=max_attempts,
                    elapsed_ms=elapsed_ms,
                    will_retry=should_retry,
                    retry_delay_s=delay if should_retry else None,
                    skip_reason=skip_reason,
                )
                if not should_retry:
                    raise
                if delay > 0:
                    self._sleep_fn(delay)
                continue
            elapsed_ms = round((time.monotonic() - started) * 1000)
            _log_gemini_success(
                stage=stage,
                model=self.model,
                attempt=attempt + 1,
                elapsed_ms=elapsed_ms,
                result=result,
            )
            return result

        assert last_exc is not None
        raise last_exc

    def _map_sdk_error(self, exc: Exception, *, during_model_check: bool) -> ResearchGenerationError | ModelUnavailableError:
        """Convert SDK/network exceptions into safe, descriptive domain exceptions."""
        status_code = _extract_status_code(exc)

        if status_code in (401, 403):
            return ResearchGenerationError(
                "Gemini API authentication failed. Please verify your GEMINI_API_KEY in .env."
            )

        if status_code == 429:
            safe_detail = _sanitize_error_text(str(exc), self._settings.gemini_api_key)
            if _is_non_retryable_rate_limit(exc):
                hint_match = re.search(r"limit:\s*[^)\n]+", safe_detail, re.IGNORECASE)
                retry_match = re.search(r"retry in\s+[0-9hms]+", safe_detail, re.IGNORECASE)
                details = "; ".join(
                    part for part in (hint_match.group(0) if hint_match else "", retry_match.group(0) if retry_match else "") if part
                )
                suffix = f" ({details})" if details else ""
                return GeminiRateLimitError(
                    f"Gemini API quota or rate limit exceeded for model '{self.model}'{suffix}. "
                    "Wait for quota reset, upgrade your tier, or switch GEMINI_MODEL in .env."
                )
            return GeminiRateLimitError(
                f"Gemini API rate limit exceeded for model '{self.model}'. Please wait and try again."
            )

        if during_model_check:
            if status_code == 404:
                return ModelUnavailableError(
                    f"Configured Gemini model '{self.model}' was not found or is unavailable."
                )
            if _is_timeout_exception(exc):
                return ModelUnavailableError(
                    f"Timed out after {self._settings.gemini_timeout_seconds:g}s while verifying "
                    f"Gemini model '{self.model}'."
                )
            return ModelUnavailableError(
                f"Unable to verify availability of Gemini model '{self.model}'."
            )

        if _is_timeout_exception(exc):
            return ResearchGenerationError(
                f"Gemini API request timed out after {self._settings.gemini_timeout_seconds:g}s. "
                "Please try again."
            )
        if status_code == 400:
            return ResearchGenerationError(
                "Gemini API rejected the request format. Please simplify or shorten your question."
            )
        if status_code in (500, 502, 503):
            return ResearchGenerationError(
                "Gemini API service is temporarily unavailable. Please try again later."
            )

        # Preserve safe generic summary without leaking any raw exception key fragments.
        _ = _sanitize_error_text(str(exc), self._settings.gemini_api_key)
        return ResearchGenerationError(
            "Gemini API request failed while generating the research report."
        )

    def verify_model_availability(self, client: Any, *, deadline: float | None = None) -> None:
        """Verify the configured Gemini model exists and is accessible before requesting generation."""
        def _invoke_model_get(attempt_timeout_s: float) -> Any:
            timeout_ms = max(1, int(round(attempt_timeout_s * 1000)))
            model_get_fn = client.models.get
            if "config" in inspect.signature(model_get_fn).parameters:
                return model_get_fn(
                    model=self.model,
                    config={
                        "http_options": {
                            "timeout": timeout_ms,
                            "retry_options": {"attempts": 1},
                        }
                    },
                )
            return model_get_fn(model=self.model)

        try:
            model_info = self._execute_with_retry(
                _invoke_model_get,
                stage="models.get",
                deadline=deadline,
                min_retry_budget=min(
                    self._settings.gemini_timeout_seconds,
                    _MODEL_CHECK_MIN_RETRY_SECONDS,
                ),
            )
        except (genai_errors.APIError, GenAiError, Exception) as exc:
            raise self._map_sdk_error(exc, during_model_check=True) from exc

        if model_info is None:
            raise ModelUnavailableError(
                f"Configured Gemini model '{self.model}' returned no model metadata."
            )

    def _build_prompt(
        self,
        question: str,
        context: str = "",
        sources: list[ResearchSource] | None = None,
        web_search_used: bool = False,
    ) -> str:
        """Build a clear, structured prompt for the Gemini Interactions API."""
        parts = [
            "Task: Produce a structured, beginner-friendly research report.",
            f"Question:\n{question}",
        ]
        if context:
            parts.append(f"Workflow Context:\n{context}")
        if sources:
            source_lines = [
                "Retrieved Web Search Sources (titles, URLs, and snippets only; pages were not opened):"
            ]
            for index, source in enumerate(sources, start=1):
                snippet = source.description or "No description snippet returned."
                source_lines.append(
                    f"[Source {index}] Title: {source.title}\n"
                    f"URL: {source.url}\n"
                    f"Snippet: {snippet}"
                )
            source_lines.append(
                "Grounding Instructions: Base your report primarily on these retrieved snippets. "
                "You may reference sources by title or [Source N] if helpful, and if you add extra "
                "explanation from general AI knowledge, state clearly that it comes from general AI "
                "knowledge rather than the retrieved snippets. Never invent or alter any URL."
            )
            parts.append("\n\n".join(source_lines))
        elif web_search_used:
            parts.append(
                "Web Search Note:\n"
                "Live web search ran but returned 0 valid sources. Generate the report from general "
                "AI knowledge only, note the lack of retrieved web sources honestly, and do NOT "
                "invent any URLs or citations."
            )
        else:
            parts.append(
                "Knowledge Source Note:\n"
                "No live web search results were provided. Generate the report from general AI "
                "knowledge without inventing external URLs or citations."
            )
        parts.append(
            "Output Requirements:\n"
            "- Provide a clear, specific 'title'.\n"
            "- Provide 'request_summary' explaining what the user wants in 1-2 sentences.\n"
            "- Provide 2 to 5 'sections', each with a descriptive 'heading' and 2 to 5 clear 'key_points'.\n"
            "- Provide a concise 'conclusion' synthesizing the main takeaways."
        )
        return "\n\n".join(parts)

    def _extract_raw_output_text(self, interaction: Any) -> str:
        """Safely extract non-empty text from an Interaction response."""
        if interaction is None:
            raise ResearchGenerationError("Gemini returned no interaction response.")

        status = getattr(interaction, "status", None)
        if isinstance(status, str) and status.lower() in ("failed", "cancelled"):
            raise ResearchGenerationError(
                f"Gemini interaction ended with status '{status}'."
            )

        raw_output = getattr(interaction, "output_text", None)
        if isinstance(raw_output, str) and raw_output.strip():
            return raw_output

        raise ResearchGenerationError(
            "Gemini returned an empty response instead of a structured report."
        )

    def _parse_and_validate_output(
        self,
        question: str,
        raw_output: str,
        *,
        sources: list[ResearchSource] | None = None,
        web_search_used: bool = False,
    ) -> ResearchReport:
        """Parse JSON output with Pydantic and enforce non-empty, non-duplicate sections."""
        cleaned_json = _strip_json_code_fence(raw_output)
        if not cleaned_json:
            raise ResearchGenerationError(
                "Gemini returned an empty response instead of a structured report."
            )

        try:
            parsed = ResearchReportSchema.model_validate_json(cleaned_json)
        except ValidationError as exc:
            raise ResearchGenerationError(
                "Gemini returned JSON that did not match the expected research report format."
            ) from exc

        title = _validate_clean_field(parsed.title, "title")
        request_summary = _validate_clean_field(parsed.request_summary, "request_summary")
        conclusion = _validate_clean_field(parsed.conclusion, "conclusion")

        seen_headings: set[str] = set()
        validated_sections: list[ResearchSection] = []
        for section in parsed.sections:
            heading = _validate_clean_field(section.heading, "section.heading")
            norm_heading = heading.lower()
            if norm_heading in seen_headings:
                raise ResearchGenerationError(
                    f"Gemini returned duplicate section heading '{heading}'."
                )
            seen_headings.add(norm_heading)

            cleaned_points = [
                " ".join(point.split())
                for point in section.key_points
                if isinstance(point, str)
                and point.strip()
                and point.strip().lower() not in _INVALID_PLACEHOLDERS
            ]
            if not cleaned_points:
                raise ResearchGenerationError(
                    f"Gemini returned no usable key points for section '{heading}'."
                )
            validated_sections.append(ResearchSection(heading=heading, key_points=cleaned_points))

        validated_sources = list(sources) if sources else []
        if validated_sources:
            knowledge_basis = "web_search_and_gemini"
            verification_note = (
                "Web search retrieved source titles, URLs, and short snippets only; "
                "source web pages were not opened or independently fact-checked."
            )
        elif web_search_used:
            knowledge_basis = "gemini_general_knowledge"
            verification_note = (
                "Web search returned no valid sources; report was generated from "
                "Gemini general AI knowledge without retrieved web citations."
            )
        else:
            knowledge_basis = "gemini_general_knowledge"
            verification_note = (
                "Generated from Gemini general AI knowledge without live web search."
            )

        return ResearchReport(
            question=question,
            title=title,
            request_summary=request_summary,
            sections=validated_sections,
            conclusion=conclusion,
            mode=self.mode,
            model=self.model,
            sources=validated_sources,
            knowledge_basis=knowledge_basis,
            web_search_used=web_search_used,
            sources_opened_verified=False,
            source_verification_note=verification_note,
        )

    def generate_research(
        self,
        question: str,
        context: str = "",
        *,
        sources: list[ResearchSource] | None = None,
        web_search_used: bool = False,
    ) -> ResearchReport:
        """Verify model availability, call Gemini Interactions API with retries, and validate JSON."""
        client = self._build_client()
        deadline = time.monotonic() + _compute_total_budget_seconds(
            self._settings.gemini_timeout_seconds
        )
        try:
            self.verify_model_availability(client, deadline=deadline)

            request_kwargs: dict[str, Any] = {
                "model": self.model,
                "system_instruction": RESEARCH_SYSTEM_INSTRUCTION,
                "input": self._build_prompt(
                    question,
                    context=context,
                    sources=sources,
                    web_search_used=web_search_used,
                ),
                "generation_config": {
                    "max_output_tokens": self._settings.gemini_max_output_tokens,
                    "thinking_level": self._settings.gemini_thinking_level,
                },
                "response_format": {
                    "type": "text",
                    "mime_type": "application/json",
                    "schema": ResearchReportSchema.model_json_schema(),
                },
            }

            try:
                interaction = self._execute_with_retry(
                    lambda attempt_timeout_s: client.interactions.create(
                        **request_kwargs,
                        timeout=attempt_timeout_s,
                    ),
                    stage="interactions.create",
                    deadline=deadline,
                    min_retry_budget=(
                        self._settings.gemini_timeout_seconds * _INTERACTION_MIN_RETRY_FRACTION
                    ),
                )
            except (genai_errors.APIError, GenAiError, Exception) as exc:
                raise self._map_sdk_error(exc, during_model_check=False) from exc

            raw_output = self._extract_raw_output_text(interaction)
            return self._parse_and_validate_output(
                question,
                raw_output,
                sources=sources,
                web_search_used=web_search_used,
            )
        finally:
            close_fn = getattr(client, "close", None)
            if callable(close_fn):
                close_fn()
