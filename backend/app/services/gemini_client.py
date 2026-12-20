"""Google Gen AI SDK client service for structured research generation."""

from collections.abc import Callable
from typing import Any

from google import genai
from google.genai import errors as genai_errors
from pydantic import BaseModel, Field, ValidationError

from app.agents.models import (
    MissingAPIKeyError,
    ModelUnavailableError,
    ResearchGenerationError,
    ResearchReport,
    ResearchSection,
)
from app.core.config import Settings, get_settings

RESEARCH_SYSTEM_INSTRUCTION = (
    "You are a knowledgeable Research Agent in a student study assistant. "
    "Understand the user's research question carefully, break the topic down "
    "clearly for a beginner-to-intermediate learner, organize the report into "
    "logical headings with concise bullet-style key points, and end with a "
    "clear conclusion. Always return valid JSON matching the requested schema."
)


class ResearchSectionSchema(BaseModel):
    """Pydantic schema constraining each section returned by Gemini."""

    heading: str = Field(..., min_length=1, description="Clear section heading.")
    key_points: list[str] = Field(
        ...,
        min_length=1,
        description="Concise, informative bullet points under this heading.",
    )


class ResearchReportSchema(BaseModel):
    """Pydantic schema constraining the structured JSON report from Gemini."""

    title: str = Field(..., min_length=1, description="Clear title for the research report.")
    request_summary: str = Field(
        ...,
        min_length=1,
        description="1-2 sentence explanation showing how the agent understood the user's request.",
    )
    sections: list[ResearchSectionSchema] = Field(
        ...,
        min_length=1,
        description="Ordered research sections, each with a heading and key points.",
    )
    conclusion: str = Field(
        ...,
        min_length=1,
        description="Clear concluding summary synthesizing the main takeaways.",
    )


def _default_client_factory(api_key: str) -> genai.Client:
    """Create a real Google Gen AI SDK client from an API key."""
    return genai.Client(api_key=api_key)


class GeminiResearchProvider:
    """Calls Google's Gemini Interactions API with structured Pydantic output."""

    mode = "gemini"

    def __init__(
        self,
        settings: Settings | None = None,
        client_factory: Callable[[str], Any] | None = None,
    ) -> None:
        self._settings = settings if settings is not None else get_settings()
        self._client_factory = client_factory or _default_client_factory

    @property
    def model(self) -> str:
        """Return the configured Gemini model name."""
        return self._settings.gemini_model

    def _build_client(self) -> Any:
        """Ensure an API key exists and create a Gemini client without exposing secrets."""
        if not self._settings.has_gemini_api_key or not self._settings.gemini_api_key:
            raise MissingAPIKeyError(
                "GEMINI_API_KEY is not configured. Copy .env.example to .env and add your Gemini API key."
            )
        return self._client_factory(self._settings.gemini_api_key)

    def verify_model_availability(self, client: Any) -> None:
        """Verify the configured Gemini model exists and is accessible before requesting generation."""
        try:
            model_info = client.models.get(model=self.model)
        except genai_errors.APIError as exc:
            status_code = getattr(exc, "code", None)
            if status_code in (401, 403):
                raise ResearchGenerationError(
                    "Gemini API authentication failed. Please check your GEMINI_API_KEY in .env."
                ) from exc
            if status_code == 404:
                raise ModelUnavailableError(
                    f"Configured Gemini model '{self.model}' was not found or is unavailable."
                ) from exc
            raise ModelUnavailableError(
                f"Unable to verify availability of Gemini model '{self.model}'."
            ) from exc
        except Exception as exc:
            raise ModelUnavailableError(
                f"Unable to verify availability of Gemini model '{self.model}'."
            ) from exc

        if model_info is None:
            raise ModelUnavailableError(
                f"Configured Gemini model '{self.model}' returned no model metadata."
            )

    def _build_prompt(self, question: str, context: str = "") -> str:
        """Build a clean, structured prompt for the Gemini Interactions API."""
        if context:
            return (
                f"Research Question: {question}\n\n"
                f"Additional Context from Team Workflow: {context}\n\n"
                "Create a structured, easy-to-understand research report with a title, "
                "a brief summary of what the request is asking, 2 to 5 organized sections "
                "with headings and key points, and a concise conclusion."
            )
        return (
            f"Research Question: {question}\n\n"
            "Create a structured, easy-to-understand research report with a title, "
            "a brief summary of what the request is asking, 2 to 5 organized sections "
            "with headings and key points, and a concise conclusion."
        )

    def generate_research(self, question: str, context: str = "") -> ResearchReport:
        """Verify the configured model, call Gemini Interactions API, and parse structured JSON."""
        client = self._build_client()
        try:
            self.verify_model_availability(client)

            try:
                interaction = client.interactions.create(
                    model=self.model,
                    system_instruction=RESEARCH_SYSTEM_INSTRUCTION,
                    input=self._build_prompt(question, context=context),
                    response_format={
                        "type": "text",
                        "mime_type": "application/json",
                        "schema": ResearchReportSchema.model_json_schema(),
                    },
                )
            except genai_errors.APIError as exc:
                status_code = getattr(exc, "code", None)
                if status_code in (401, 403):
                    raise ResearchGenerationError(
                        "Gemini API authentication failed. Please check your GEMINI_API_KEY in .env."
                    ) from exc
                raise ResearchGenerationError(
                    "Gemini API request failed while generating the research report."
                ) from exc
            except Exception as exc:
                raise ResearchGenerationError(
                    "Gemini API request failed while generating the research report."
                ) from exc

            raw_output = getattr(interaction, "output_text", None)
            if not isinstance(raw_output, str) or not raw_output.strip():
                raise ResearchGenerationError(
                    "Gemini returned an empty response instead of a structured report."
                )

            try:
                parsed = ResearchReportSchema.model_validate_json(raw_output)
            except ValidationError as exc:
                raise ResearchGenerationError(
                    "Gemini returned JSON that did not match the expected research report format."
                ) from exc

            return ResearchReport(
                question=question,
                title=parsed.title.strip(),
                request_summary=parsed.request_summary.strip(),
                sections=[
                    ResearchSection(
                        heading=section.heading.strip(),
                        key_points=[point.strip() for point in section.key_points if point.strip()],
                    )
                    for section in parsed.sections
                ],
                conclusion=parsed.conclusion.strip(),
                mode=self.mode,
                model=self.model,
            )
        finally:
            close_fn = getattr(client, "close", None)
            if callable(close_fn):
                close_fn()
