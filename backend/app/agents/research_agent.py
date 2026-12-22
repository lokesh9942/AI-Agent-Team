"""Research Agent that produces structured study reports using a configurable AI provider."""

import inspect
from dataclasses import replace

from app.agents.base import BaseResearchProvider, BaseSearchProvider
from app.agents.models import (
    AgentRole,
    EmptySearchResultsError,
    GeminiRateLimitError,
    InvalidQuestionError,
    MissingAPIKeyError,
    MissingSearchAPIKeyError,
    ModelUnavailableError,
    ResearchGenerationError,
    ResearchReport,
    ResearchSource,
    SearchTimeoutError,
    WebSearchError,
    validate_question_text,
)
from app.core.config import Settings, get_settings
from app.services.web_search import (
    TavilySearchProvider,
    is_valid_http_url,
    sanitize_research_sources,
)

MAX_CONTEXT_LENGTH = 4000


class ResearchAgent:
    """Specialist agent that turns a research question into a structured report."""

    role: AgentRole = AgentRole.RESEARCH
    description: str = (
        "Understands research questions and creates structured reports with headings, "
        "key points, and a conclusion."
    )

    def __init__(
        self,
        provider: BaseResearchProvider | None = None,
        settings: Settings | None = None,
        search_provider: BaseSearchProvider | None = None,
    ) -> None:
        from app.services.gemini_client import GeminiResearchProvider

        selected_provider = provider if provider is not None else GeminiResearchProvider(settings=settings)
        effective_settings = settings
        if effective_settings is None and isinstance(selected_provider, GeminiResearchProvider):
            effective_settings = selected_provider._settings
        self._settings = effective_settings
        if not isinstance(selected_provider, BaseResearchProvider):
            raise TypeError(
                "provider must implement generate_research(question: str, context: str = '') -> ResearchReport."
            )
        if search_provider is not None and not isinstance(search_provider, BaseSearchProvider):
            raise TypeError(
                "search_provider must implement search(query: str, max_results: int | None = None) -> list[ResearchSource]."
            )
        self.provider: BaseResearchProvider = selected_provider
        self._provider_is_gemini = isinstance(selected_provider, GeminiResearchProvider)
        self._search_explicitly_provided = search_provider is not None
        self.search_provider: BaseSearchProvider = (
            search_provider
            if search_provider is not None
            else TavilySearchProvider(settings=effective_settings)
        )

    def validate_question(self, question: str) -> str:
        """Validate and normalize the incoming research question."""
        return validate_question_text(question)

    def validate_context(self, context: str) -> str:
        """Validate and normalize optional context passed by the Team Manager."""
        if not isinstance(context, str):
            raise InvalidQuestionError("Context must be a text string.")
        normalized = " ".join(context.split())
        if len(normalized) > MAX_CONTEXT_LENGTH:
            raise InvalidQuestionError(
                f"Context is too long. Please keep it under {MAX_CONTEXT_LENGTH} characters."
            )
        return normalized

    def _should_use_web_search(self, use_web_search: bool | None) -> bool:
        """Decide whether to perform live web search before calling the AI model."""
        if use_web_search is not None:
            return use_web_search
        if self._search_explicitly_provided:
            return True
        if self._settings is not None:
            return self._settings.has_search_api_key
        if not self._provider_is_gemini:
            return False
        return get_settings().has_search_api_key

    def _run_web_search(
        self,
        question: str,
        *,
        max_search_results: int | None,
        require_web_sources: bool,
    ) -> list[ResearchSource]:
        """Fetch, validate, and deduplicate web search sources without fabricating links."""
        raw_sources = self.search_provider.search(question, max_results=max_search_results)
        if not isinstance(raw_sources, list):
            raise WebSearchError("Web search provider returned an invalid result collection.")
        validated_sources = sanitize_research_sources(raw_sources)
        if not validated_sources and require_web_sources:
            raise EmptySearchResultsError(
                "Web search returned no valid sources for this research question."
            )
        return validated_sources

    @staticmethod
    def _format_sources_for_context(sources: list[ResearchSource]) -> str:
        """Format retrieved web sources cleanly for legacy BaseResearchProvider doubles."""
        lines = [
            f"[{idx}] {src.title} ({src.url}) - {src.description}"
            if src.description
            else f"[{idx}] {src.title} ({src.url})"
            for idx, src in enumerate(sources, start=1)
        ]
        return "Retrieved Web Sources:\n" + "\n".join(lines)

    def research(
        self,
        question: str,
        context: str = "",
        *,
        use_web_search: bool | None = None,
        max_search_results: int | None = None,
        require_web_sources: bool = False,
    ) -> ResearchReport:
        """Retrieve optional web sources, generate a structured report, and validate citations."""
        cleaned_question = self.validate_question(question)
        cleaned_context = self.validate_context(context)

        from app.services.gemini_client import GeminiResearchProvider

        # Fail fast if Gemini credentials are missing before calling external web search APIs.
        if (
            isinstance(self.provider, GeminiResearchProvider)
            and not self.provider._settings.has_gemini_api_key
        ):
            raise MissingAPIKeyError(
                "GEMINI_API_KEY is not configured. Set GEMINI_API_KEY in .env before calling the Research Agent."
            )

        should_search = self._should_use_web_search(use_web_search)
        retrieved_sources: list[ResearchSource] = []

        if should_search:
            try:
                retrieved_sources = self._run_web_search(
                    cleaned_question,
                    max_search_results=max_search_results,
                    require_web_sources=require_web_sources,
                )
            except (InvalidQuestionError, WebSearchError):
                raise
            except Exception as exc:
                raise WebSearchError("Unexpected error while running web search.") from exc

        try:
            signature_params = inspect.signature(self.provider.generate_research).parameters
            supports_sources = "sources" in signature_params and "web_search_used" in signature_params
            if supports_sources:
                report = self.provider.generate_research(
                    cleaned_question,
                    context=cleaned_context,
                    sources=retrieved_sources,
                    web_search_used=should_search,
                )
            else:
                provider_context = cleaned_context
                if retrieved_sources:
                    source_block = self._format_sources_for_context(retrieved_sources)
                    provider_context = (
                        f"{cleaned_context}\n\n{source_block}" if cleaned_context else source_block
                    )
                report = self.provider.generate_research(cleaned_question, context=provider_context)
        except (
            InvalidQuestionError,
            MissingAPIKeyError,
            ModelUnavailableError,
            GeminiRateLimitError,
            ResearchGenerationError,
            WebSearchError,
        ):
            raise
        except Exception as exc:
            raise ResearchGenerationError("Unexpected error while running the Research Agent.") from exc

        if not isinstance(report, ResearchReport):
            raise ResearchGenerationError("Research provider returned an invalid report type.")
        if (
            not report.title.strip()
            or not report.request_summary.strip()
            or not report.sections
            or not report.conclusion.strip()
        ):
            raise ResearchGenerationError(
                "Research report is missing a title, request summary, sections, or conclusion."
            )

        seen_headings: set[str] = set()
        for section in report.sections:
            heading = section.heading.strip()
            if not heading or not any(p.strip() for p in section.key_points):
                raise ResearchGenerationError(
                    "Each research section must include a heading and at least one non-empty key point."
                )
            lowered_h = heading.lower()
            if lowered_h in seen_headings:
                raise ResearchGenerationError(
                    f"Research report contains duplicate section heading '{heading}'."
                )
            seen_headings.add(lowered_h)

        # Attach retrieved validated sources when a custom provider did not set them directly.
        if should_search and not report.sources and retrieved_sources:
            report = replace(
                report,
                sources=retrieved_sources,
                knowledge_basis="web_search_and_gemini",
                web_search_used=True,
                sources_opened_verified=False,
                source_verification_note=(
                    "Web search retrieved source titles, URLs, and short snippets only; "
                    "source web pages were not opened or independently fact-checked."
                ),
            )
        elif should_search and not retrieved_sources and not report.web_search_used:
            report = replace(
                report,
                sources=[],
                knowledge_basis="gemini_general_knowledge",
                web_search_used=True,
                sources_opened_verified=False,
                source_verification_note=(
                    "Web search returned no valid sources; report was generated from "
                    "Gemini general AI knowledge without retrieved web citations."
                ),
            )

        # Enforce strict source integrity: no invalid or unretrieved/fabricated URLs.
        for src in report.sources:
            if not is_valid_http_url(src.url):
                raise ResearchGenerationError(
                    "Research report contained an invalid source URL."
                )
        if should_search:
            allowed_urls = {src.url for src in retrieved_sources}
            if any(src.url not in allowed_urls for src in report.sources):
                raise ResearchGenerationError(
                    "Research report attempted to include an unretrieved source URL."
                )
        elif report.sources:
            raise ResearchGenerationError(
                "Research report cannot include web sources when web search did not run."
            )

        return report

    def run(self, task: str, context: str = "") -> str:
        """Execute a Team Manager workflow step and return formatted Markdown text."""
        return self.research(task, context=context).to_markdown()
