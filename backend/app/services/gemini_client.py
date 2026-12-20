"""Google Gen AI SDK client service with timeouts, retries, and strict JSON validation."""

import re
import time
from collections.abc import Callable
from typing import Any

import httpx2
from google import genai
from google.genai import errors as genai_errors
from google.genai._gaos.errors.genaierror import GenAiError
from pydantic import BaseModel, Field, ValidationError

from app.agents.models import (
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


def _extract_status_code(exc: Exception) -> int | None:
    """Extract an HTTP status code from google-genai SDK or GAOS exceptions."""
    for attr in ("code", "status_code"):
        val = getattr(exc, attr, None)
        if isinstance(val, int):
            return val
    raw_resp = getattr(exc, "raw_response", None)
    if raw_resp is not None:
        resp_code = getattr(raw_resp, "status_code", None)
        if isinstance(resp_code, int):
            return resp_code
    return None


def _is_timeout_exception(exc: Exception) -> bool:
    """Return True if an exception represents a request timeout."""
    if isinstance(exc, (TimeoutError, httpx2.TimeoutException)):
        return True
    status_code = _extract_status_code(exc)
    return status_code in (408, 504)


def _is_transient_exception(exc: Exception) -> bool:
    """Return True when an exception is safe to retry (429/5xx/timeouts/network)."""
    if isinstance(exc, (TimeoutError, ConnectionError, OSError, httpx2.TimeoutException, httpx2.TransportError)):
        return True
    status_code = _extract_status_code(exc)
    if status_code is not None:
        return status_code in _TRANSIENT_STATUS_CODES
    return False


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
    ) -> None:
        self._settings = settings if settings is not None else get_settings()
        self._client_factory = client_factory
        self._sleep_fn = sleep_fn or time.sleep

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
        return genai.Client(
            api_key=self._settings.gemini_api_key,
            http_options={"timeout": self._settings.timeout_ms},
        )

    def _execute_with_retry(self, operation: Callable[[], Any]) -> Any:
        """Run an SDK operation with bounded exponential backoff on transient failures."""
        max_attempts = 1 + self._settings.gemini_max_retries
        last_exc: Exception | None = None

        for attempt in range(max_attempts):
            try:
                return operation()
            except Exception as exc:
                last_exc = exc
                should_retry = attempt < (max_attempts - 1) and _is_transient_exception(exc)
                if not should_retry:
                    raise
                delay = self._settings.gemini_retry_delay_seconds * (2**attempt)
                if delay > 0:
                    self._sleep_fn(delay)

        assert last_exc is not None
        raise last_exc

    def _map_sdk_error(self, exc: Exception, *, during_model_check: bool) -> ResearchGenerationError | ModelUnavailableError:
        """Convert SDK/network exceptions into safe, descriptive domain exceptions."""
        status_code = _extract_status_code(exc)

        if status_code in (401, 403):
            return ResearchGenerationError(
                "Gemini API authentication failed. Please verify your GEMINI_API_KEY in .env."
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
        if status_code == 429:
            return ResearchGenerationError(
                "Gemini API rate limit or quota exceeded. Please wait and try again."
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

    def verify_model_availability(self, client: Any) -> None:
        """Verify the configured Gemini model exists and is accessible before requesting generation."""
        try:
            model_info = self._execute_with_retry(lambda: client.models.get(model=self.model))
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
        try:
            self.verify_model_availability(client)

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
                "timeout": self._settings.gemini_timeout_seconds,
            }

            try:
                interaction = self._execute_with_retry(
                    lambda: client.interactions.create(**request_kwargs)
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
