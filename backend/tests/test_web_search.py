"""Unit and API tests for Day 9 real web search integration (fully offline with mocks)."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agents import (  # noqa: E402
    EmptySearchResultsError,
    MissingSearchAPIKeyError,
    MultiAgentOrchestrator,
    ResearchAgent,
    ResearchGenerationError,
    ResearchReport,
    ResearchSection,
    ResearchSource,
    SearchTimeoutError,
    WebSearchError,
    WorkflowType,
)
from app.api.dependencies import enforce_ai_rate_limit, get_current_user  # noqa: E402
from app.api.research import get_research_agent  # noqa: E402
from app.api.workflow import get_orchestrator  # noqa: E402
from app.core import AuthenticatedUser, RateLimitDecision  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.db import reset_database_cache  # noqa: E402
from app.main import app  # noqa: E402
from app.services.gemini_client import GeminiResearchProvider  # noqa: E402
from app.services.web_search import (  # noqa: E402
    TAVILY_SEARCH_ENDPOINT,
    TavilySearchProvider,
    is_valid_http_url,
    validate_and_deduplicate_sources,
)


def _valid_gemini_json(title: str = "Photosynthesis Study Guide") -> str:
    return json.dumps(
        {
            "title": title,
            "request_summary": "Explains photosynthesis using the retrieved biology overview snippets.",
            "sections": [
                {
                    "heading": "Light Reactions",
                    "key_points": [
                        "Chloroplasts capture sunlight in thylakoid membranes to generate ATP and NADPH.",
                        "Water molecules are split during light reactions, releasing oxygen gas.",
                    ],
                },
                {
                    "heading": "Calvin Cycle",
                    "key_points": [
                        "Enzymes in the stroma use ATP and NADPH to fix carbon dioxide into glucose.",
                        "General AI background: the Calvin cycle is also called light-independent carbon fixation.",
                    ],
                },
            ],
            "conclusion": "Plants store solar energy as chemical bonds in glucose across two linked stages.",
        }
    )


class _FakeInteractions:
    def __init__(self, output_text: str | None = None, error: Exception | None = None) -> None:
        self._output_text = output_text
        self._error = error
        self.calls: list[dict[str, object]] = []

    def create(self, **kwargs):  # type: ignore[no-untyped-def]
        self.calls.append(kwargs)
        if self._error is not None:
            raise self._error
        return SimpleNamespace(status="completed", output_text=self._output_text)


class _FakeModels:
    def get(self, *, model: str):  # type: ignore[no-untyped-def]
        return SimpleNamespace(name=model)


class _FakeGenAIClient:
    def __init__(self, output_text: str | None = None, error: Exception | None = None) -> None:
        self.models = _FakeModels()
        self.interactions = _FakeInteractions(output_text=output_text, error=error)
        self.closed = False

    def close(self) -> None:
        self.closed = True


class _FakeSearchProvider:
    def __init__(self, results: list[ResearchSource] | None = None, error: Exception | None = None) -> None:
        self._results = results if results is not None else []
        self._error = error
        self.queries: list[tuple[str, int | None]] = []

    def search(self, query: str, max_results: int | None = None) -> list[ResearchSource]:
        self.queries.append((query, max_results))
        if self._error is not None:
            raise self._error
        return list(self._results)


class _LegacyTwoArgGeminiMock:
    """Simulates a Day 3-8 custom BaseResearchProvider with 2-arg generate_research."""

    def __init__(self) -> None:
        self.received_contexts: list[str] = []

    def generate_research(self, question: str, context: str = "") -> ResearchReport:
        self.received_contexts.append(context)
        return ResearchReport(
            question=question,
            title="Legacy Provider Report",
            request_summary="Handled via legacy 2-argument provider signature.",
            sections=[
                ResearchSection(
                    heading="Core Overview",
                    key_points=[
                        "Legacy provider received context including retrieved web snippets.",
                        "Original source links are preserved cleanly by ResearchAgent.",
                    ],
                ),
                ResearchSection(
                    heading="Key Takeaways",
                    key_points=[
                        "Preserves backward compatibility with Day 3 through Day 8 providers.",
                        "Adds sources without modifying custom provider classes.",
                    ],
                ),
            ],
            conclusion="Legacy providers remain compatible with Day 9 web search.",
            mode="mock_legacy",
            model="legacy-model",
        )


class _FabricatingProvider:
    """Malicious/buggy provider that tries to emit an unretrieved URL."""

    def generate_research(
        self,
        question: str,
        context: str = "",
        *,
        sources: list[ResearchSource] | None = None,
        web_search_used: bool = False,
    ) -> ResearchReport:
        del context, sources, web_search_used
        return ResearchReport(
            question=question,
            title="Report With Fabricated Citation",
            request_summary="Attempts to attach a link that never came from search.",
            sections=[
                ResearchSection(
                    heading="Details",
                    key_points=["First key sentence.", "Second key sentence."],
                )
            ],
            conclusion="Conclusion.",
            mode="mock",
            model="mock",
            sources=[
                ResearchSource(
                    title="Invented Source",
                    url="https://invented.example.com/fake-citation",
                    description="Not returned by search provider.",
                )
            ],
            web_search_used=True,
        )


class TestWebSearchProvider(unittest.TestCase):
    """Verify TavilySearchProvider HTTP requests, URL validation, deduplication, and error mapping."""

    def test_successful_search_sends_bearer_header_and_preserves_original_urls(self) -> None:
        captured: dict[str, object] = {}
        original_url_1 = "https://BiologyDocs.example.org/Articles/Photosynthesis?utm_source=test&section=1"
        original_url_2 = "https://khan.example.edu/science/photosynthesis-overview"

        def fake_http_post(url: str, payload: dict, headers: dict, timeout: float) -> tuple[int, str]:
            captured["url"] = url
            captured["payload"] = payload
            captured["headers"] = headers
            captured["timeout"] = timeout
            return (
                200,
                json.dumps(
                    {
                        "query": "photosynthesis",
                        "results": [
                            {
                                "title": "  Photosynthesis   Article ",
                                "url": original_url_1,
                                "content": "Plants capture light energy in chloroplasts.",
                            },
                            {
                                "title": "Photosynthesis Overview",
                                "url": original_url_2,
                                "content": "Two stages: light reactions and the Calvin cycle.",
                            },
                        ],
                    }
                ),
            )

        settings = Settings(
            tavily_api_key="tvly-test-key-999",
            web_search_max_results=4,
            web_search_timeout_seconds=12.0,
            web_search_depth="basic",
        )
        provider = TavilySearchProvider(settings=settings, http_post=fake_http_post)
        sources = provider.search("How does photosynthesis work?")

        self.assertEqual(captured["url"], TAVILY_SEARCH_ENDPOINT)
        self.assertEqual(captured["headers"]["Authorization"], "Bearer tvly-test-key-999")
        self.assertNotIn("api_key", captured["payload"])
        self.assertFalse(captured["payload"]["include_answer"])
        self.assertFalse(captured["payload"]["include_raw_content"])
        self.assertEqual(captured["payload"]["max_results"], 4)
        self.assertEqual(captured["timeout"], 12.0)

        self.assertEqual(len(sources), 2)
        self.assertEqual(sources[0].title, "Photosynthesis Article")
        self.assertEqual(sources[0].url, original_url_1)
        self.assertEqual(sources[1].url, original_url_2)
        self.assertEqual(sources[0].provider, "tavily")

    def test_filters_invalid_urls_and_deduplicates_preserving_first_original_url(self) -> None:
        raw_results = [
            {"title": "Empty URL", "url": "", "content": "Should be ignored."},
            {"title": "Bad Scheme", "url": "javascript:alert(1)", "content": "Unsafe."},
            {"title": "FTP URL", "url": "ftp://files.example.com/data", "content": "Wrong scheme."},
            {"title": "Relative Path", "url": "/wiki/Photosynthesis", "content": "Not absolute."},
            {"title": "No Host Dot", "url": "http://badhost/page", "content": "Invalid host."},
            {"title": "Spaces", "url": "https://example.com/bad path", "content": "Contains space."},
            {"title": "Bad Port", "url": "https://example.com:notaport/page", "content": "Bad port."},
            {
                "title": "Primary Valid Guide",
                "url": "https://Docs.Example.com/Guides/Python/",
                "content": "First valid URL keeps its original casing and trailing slash.",
            },
            {
                "title": "Duplicate Different Case and Slash",
                "url": "http://docs.example.com/Guides/Python",
                "content": "Duplicate normalized URL should be removed.",
            },
            {
                "title": "Exact Duplicate",
                "url": "https://Docs.Example.com/Guides/Python/",
                "content": "Duplicate exact URL should be removed.",
            },
            {
                "title": "",
                "url": "https://wiki.example.org/wiki/Python",
                "content": "Missing title falls back cleanly to hostname.",
            },
        ]

        cleaned = validate_and_deduplicate_sources(raw_results)

        self.assertEqual(len(cleaned), 2)
        self.assertEqual(cleaned[0].url, "https://Docs.Example.com/Guides/Python/")
        self.assertEqual(cleaned[0].title, "Primary Valid Guide")
        self.assertEqual(cleaned[1].url, "https://wiki.example.org/wiki/Python")
        self.assertEqual(cleaned[1].title, "wiki.example.org")
        self.assertFalse(is_valid_http_url("not-a-url"))
        self.assertTrue(is_valid_http_url("http://localhost:8000/docs"))

    def test_empty_results_returns_empty_list_without_inventing_sources(self) -> None:
        settings = Settings(tavily_api_key="tvly-test-key")
        provider = TavilySearchProvider(
            settings=settings,
            http_post=lambda _u, _p, _h, _t: (200, json.dumps({"results": []})),
        )
        self.assertEqual(provider.search("very obscure query"), [])

        all_invalid = TavilySearchProvider(
            settings=settings,
            http_post=lambda _u, _p, _h, _t: (
                200,
                json.dumps({"results": [{"title": "Bad", "url": "not a url", "content": "x"}]}),
            ),
        )
        self.assertEqual(all_invalid.search("bad urls query"), [])

    def test_missing_api_key_raises_without_calling_http(self) -> None:
        called = False

        def unexpected_call(*_args):  # type: ignore[no-untyped-def]
            nonlocal called
            called = True
            return (200, "{}")

        provider = TavilySearchProvider(settings=Settings(tavily_api_key=None), http_post=unexpected_call)
        with self.assertRaises(MissingSearchAPIKeyError):
            provider.search("What is DNA?")
        self.assertFalse(called)

    def test_handles_timeouts_network_failures_http_errors_and_invalid_json_without_leaking_key(self) -> None:
        secret = "tvly-top-secret-value-777"
        settings = Settings(tavily_api_key=secret, web_search_timeout_seconds=8.0)

        timeout_provider = TavilySearchProvider(
            settings=settings,
            http_post=lambda *_args: (_ for _ in ()).throw(TimeoutError("socket timed out")),
        )
        with self.assertRaises(SearchTimeoutError):
            timeout_provider.search("quantum tunneling")

        net_provider = TavilySearchProvider(
            settings=settings,
            http_post=lambda *_args: (_ for _ in ()).throw(
                OSError(f"Connection failed with Bearer {secret}")
            ),
        )
        with self.assertRaises(WebSearchError) as ctx:
            net_provider.search("quantum tunneling")
        self.assertNotIn(secret, str(ctx.exception))

        for bad_status in (401, 403, 429, 500):
            err_provider = TavilySearchProvider(
                settings=settings,
                http_post=lambda _u, _p, _h, _t, s=bad_status: (s, "error"),
            )
            with self.assertRaises(WebSearchError):
                err_provider.search("status failure")

        gateway_timeout = TavilySearchProvider(
            settings=settings,
            http_post=lambda *_args: (504, "gateway timeout"),
        )
        with self.assertRaises(SearchTimeoutError):
            gateway_timeout.search("timeout status")

        invalid_json_provider = TavilySearchProvider(
            settings=settings,
            http_post=lambda *_args: (200, "<html>not json</html>"),
        )
        with self.assertRaises(WebSearchError):
            invalid_json_provider.search("bad json")

        missing_results_provider = TavilySearchProvider(
            settings=settings,
            http_post=lambda *_args: (200, json.dumps({"unexpected": []})),
        )
        with self.assertRaises(WebSearchError):
            missing_results_provider.search("missing results key")


class TestResearchAgentWithWebSearch(unittest.TestCase):
    """Verify ResearchAgent + GeminiResearchProvider integration with web search."""

    def test_gemini_summarizes_retrieved_sources_and_preserves_references(self) -> None:
        fake_client = _FakeGenAIClient(output_text=_valid_gemini_json())
        settings = Settings(gemini_api_key="AIzaFakeKey123", tavily_api_key="tvly-test-key")
        gemini_provider = GeminiResearchProvider(
            settings=settings,
            client_factory=lambda _key: fake_client,
        )
        raw_sources = [
            ResearchSource(
                title="NASA Earth Observatory: Photosynthesis",
                url="https://earth.example.gov/features/Photosynthesis",
                description="Sunlight powers conversion of CO2 and water into sugar.",
            ),
            ResearchSource(
                title="Duplicate URL From Custom Search",
                url="http://earth.example.gov/features/Photosynthesis/",
                description="Should be deduplicated by ResearchAgent.",
            ),
            ResearchSource(
                title="Invalid URL",
                url="bad://link",
                description="Should be rejected by ResearchAgent.",
            ),
            ResearchSource(
                title="OpenStax Biology Ch 8",
                url="https://openstax.example.org/books/biology/pages/8-1",
                description="Describes light-dependent reactions and the Calvin cycle.",
            ),
        ]
        search_provider = _FakeSearchProvider(results=raw_sources)
        agent = ResearchAgent(
            provider=gemini_provider,
            settings=settings,
            search_provider=search_provider,
        )

        report = agent.research("How does photosynthesis work?", use_web_search=True, max_search_results=5)

        self.assertEqual(len(search_provider.queries), 1)
        self.assertEqual(search_provider.queries[0], ("How does photosynthesis work?", 5))

        # Verify Gemini received retrieved snippets and anti-hallucination instructions.
        prompt_sent = str(fake_client.interactions.calls[0]["input"])
        self.assertIn("NASA Earth Observatory: Photosynthesis", prompt_sent)
        self.assertIn("https://earth.example.gov/features/Photosynthesis", prompt_sent)
        self.assertIn("pages were not opened", prompt_sent)
        self.assertIn("general AI knowledge", prompt_sent)

        # Verify report distinguishes retrieved sources and never fabricated or altered URLs.
        self.assertTrue(report.web_search_used)
        self.assertEqual(report.knowledge_basis, "web_search_and_gemini")
        self.assertFalse(report.sources_opened_verified)
        self.assertIn("not opened", report.source_verification_note.lower())
        self.assertEqual(
            [s.url for s in report.sources],
            [
                "https://earth.example.gov/features/Photosynthesis",
                "https://openstax.example.org/books/biology/pages/8-1",
            ],
        )

        markdown = report.to_markdown()
        self.assertIn("## Sources", markdown)
        self.assertIn("https://earth.example.gov/features/Photosynthesis", markdown)
        self.assertIn("not opened or independently fact-checked", markdown.lower())

    def test_empty_search_results_degrades_honestly_or_raises_when_required(self) -> None:
        fake_client = _FakeGenAIClient(output_text=_valid_gemini_json("Fallback Study Guide"))
        settings = Settings(gemini_api_key="AIzaFakeKey123", tavily_api_key="tvly-test-key")
        gemini_provider = GeminiResearchProvider(
            settings=settings,
            client_factory=lambda _key: fake_client,
        )
        empty_search = _FakeSearchProvider(results=[])
        agent = ResearchAgent(
            provider=gemini_provider,
            settings=settings,
            search_provider=empty_search,
        )

        report = agent.research("Explain rare phenomenon xyz", use_web_search=True)
        self.assertTrue(report.web_search_used)
        self.assertEqual(report.sources, [])
        self.assertEqual(report.knowledge_basis, "gemini_general_knowledge")
        self.assertFalse(report.sources_opened_verified)
        self.assertIn("no valid sources", report.source_verification_note.lower())

        with self.assertRaises(EmptySearchResultsError):
            agent.research("Explain rare phenomenon xyz", use_web_search=True, require_web_sources=True)

    def test_gemini_failure_after_search_raises_generation_error(self) -> None:
        failing_client = _FakeGenAIClient(error=TimeoutError("Gemini timed out"))
        settings = Settings(
            gemini_api_key="AIzaFakeKey123",
            tavily_api_key="tvly-test-key",
            gemini_max_retries=0,
        )
        gemini_provider = GeminiResearchProvider(
            settings=settings,
            client_factory=lambda _key: failing_client,
        )
        search_provider = _FakeSearchProvider(
            results=[
                ResearchSource(
                    title="Real Source",
                    url="https://docs.example.com/topic",
                    description="Valid snippet.",
                )
            ]
        )
        agent = ResearchAgent(
            provider=gemini_provider,
            settings=settings,
            search_provider=search_provider,
        )

        with self.assertRaises(ResearchGenerationError):
            agent.research("How does photosynthesis work?", use_web_search=True)

    def test_rejects_fabricated_urls_returned_by_rogue_provider(self) -> None:
        search_provider = _FakeSearchProvider(
            results=[
                ResearchSource(
                    title="Authorized Source",
                    url="https://authorized.example.com/page",
                    description="Real search result.",
                )
            ]
        )
        agent = ResearchAgent(provider=_FabricatingProvider(), search_provider=search_provider)
        with self.assertRaises(ResearchGenerationError):
            agent.research("Explain photosynthesis", use_web_search=True)

    def test_preserves_legacy_two_arg_provider_compatibility(self) -> None:
        legacy_provider = _LegacyTwoArgGeminiMock()
        search_provider = _FakeSearchProvider(
            results=[
                ResearchSource(
                    title="Python Docs",
                    url="https://docs.python.org/3/howto/functional.html",
                    description="Official documentation on generators and iterators.",
                )
            ]
        )
        agent = ResearchAgent(provider=legacy_provider, search_provider=search_provider)
        report = agent.research("How do Python generators work?", use_web_search=True)

        self.assertIn("https://docs.python.org/3/howto/functional.html", legacy_provider.received_contexts[0])
        self.assertTrue(report.web_search_used)
        self.assertEqual(report.knowledge_basis, "web_search_and_gemini")
        self.assertEqual(report.sources[0].url, "https://docs.python.org/3/howto/functional.html")


class TestWebSearchAPIEndpoints(unittest.TestCase):
    """Verify /research and /workflow API responses and HTTP error mappings with web search."""

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        db_path = Path(self._tmpdir.name) / "web_search_test.db"
        self._env_patch = patch.dict(os.environ, {"DATABASE_URL": f"sqlite:///{db_path.as_posix()}"})
        self._env_patch.start()
        reset_database_cache()
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
            user_id="user_web_search_test"
        )
        app.dependency_overrides[enforce_ai_rate_limit] = lambda: RateLimitDecision(
            allowed=True,
            limit=10,
            remaining=9,
            reset_timestamp=9999999999.0,
            retry_after_seconds=0,
            bypassed_in_dev=True,
        )
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        reset_database_cache()
        self._env_patch.stop()
        self._tmpdir.cleanup()

    def test_research_endpoint_returns_sources_when_web_search_enabled(self) -> None:
        fake_client = _FakeGenAIClient(output_text=_valid_gemini_json())
        settings = Settings(gemini_api_key="AIzaFakeKey123", tavily_api_key="tvly-test-key")
        provider = GeminiResearchProvider(settings=settings, client_factory=lambda _k: fake_client)
        search_provider = _FakeSearchProvider(
            results=[
                ResearchSource(
                    title="Biology Textbook",
                    url="https://bio.example.org/photosynthesis",
                    description="Chloroplasts transform sunlight into chemical energy.",
                )
            ]
        )
        agent = ResearchAgent(provider=provider, settings=settings, search_provider=search_provider)
        app.dependency_overrides[get_research_agent] = lambda: agent

        response = self.client.post(
            "/research",
            json={
                "question": "How does photosynthesis convert sunlight into chemical energy?",
                "use_web_search": True,
                "max_search_results": 3,
            },
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data["web_search_used"])
        self.assertEqual(data["knowledge_basis"], "web_search_and_gemini")
        self.assertFalse(data["sources_opened_verified"])
        self.assertEqual(len(data["sources"]), 1)
        self.assertEqual(data["sources"][0]["url"], "https://bio.example.org/photosynthesis")
        self.assertEqual(data["sources"][0]["provider"], "tavily")

    def test_research_endpoint_skips_web_search_when_use_web_search_false(self) -> None:
        fake_client = _FakeGenAIClient(output_text=_valid_gemini_json())
        settings = Settings(gemini_api_key="AIzaFakeKey123", tavily_api_key="tvly-test-key")
        provider = GeminiResearchProvider(settings=settings, client_factory=lambda _k: fake_client)
        search_provider = _FakeSearchProvider(
            error=AssertionError("Search provider must not be called when use_web_search=False")
        )
        agent = ResearchAgent(provider=provider, settings=settings, search_provider=search_provider)
        app.dependency_overrides[get_research_agent] = lambda: agent

        response = self.client.post(
            "/research",
            json={
                "question": "How does photosynthesis work?",
                "use_web_search": False,
            },
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertFalse(data["web_search_used"])
        self.assertEqual(data["knowledge_basis"], "gemini_general_knowledge")
        self.assertEqual(data["sources"], [])
        self.assertEqual(search_provider.queries, [])

    def test_research_endpoint_maps_search_errors_and_missing_key(self) -> None:
        # 1. Missing TAVILY_API_KEY when use_web_search=True -> 503
        fake_client = _FakeGenAIClient(output_text=_valid_gemini_json())
        no_search_settings = Settings(gemini_api_key="AIzaFakeKey123", tavily_api_key=None)
        provider = GeminiResearchProvider(
            settings=no_search_settings, client_factory=lambda _k: fake_client
        )
        agent_missing_key = ResearchAgent(provider=provider, settings=no_search_settings)
        app.dependency_overrides[get_research_agent] = lambda: agent_missing_key

        resp_503 = self.client.post(
            "/research",
            json={"question": "How does photosynthesis work?", "use_web_search": True},
        )
        self.assertEqual(resp_503.status_code, 503)
        self.assertIn("TAVILY_API_KEY", resp_503.json()["detail"])

        # 2. Search timeout -> 504
        with_search_settings = Settings(gemini_api_key="AIzaFakeKey123", tavily_api_key="tvly-key")
        agent_timeout = ResearchAgent(
            provider=GeminiResearchProvider(
                settings=with_search_settings, client_factory=lambda _k: fake_client
            ),
            settings=with_search_settings,
            search_provider=_FakeSearchProvider(error=SearchTimeoutError("Search timed out.")),
        )
        app.dependency_overrides[get_research_agent] = lambda: agent_timeout
        resp_504 = self.client.post(
            "/research",
            json={"question": "How does photosynthesis work?", "use_web_search": True},
        )
        self.assertEqual(resp_504.status_code, 504)

        # 3. Search API / network error -> 502
        agent_502 = ResearchAgent(
            provider=GeminiResearchProvider(
                settings=with_search_settings, client_factory=lambda _k: fake_client
            ),
            settings=with_search_settings,
            search_provider=_FakeSearchProvider(error=WebSearchError("Search API failed.")),
        )
        app.dependency_overrides[get_research_agent] = lambda: agent_502
        resp_502 = self.client.post(
            "/research",
            json={"question": "How does photosynthesis work?", "use_web_search": True},
        )
        self.assertEqual(resp_502.status_code, 502)

    def test_workflow_endpoint_forwards_web_search_sources_and_handles_search_failure(self) -> None:
        fake_client = _FakeGenAIClient(output_text=_valid_gemini_json())
        settings = Settings(gemini_api_key="AIzaFakeKey123", tavily_api_key="tvly-key")
        agent = ResearchAgent(
            provider=GeminiResearchProvider(settings=settings, client_factory=lambda _k: fake_client),
            settings=settings,
            search_provider=_FakeSearchProvider(
                results=[
                    ResearchSource(
                        title="Reference Note",
                        url="https://reference.example.org/photosynthesis",
                        description="Verified URL preserved verbatim.",
                    )
                ]
            ),
        )
        orchestrator = MultiAgentOrchestrator(research_agent=agent)
        app.dependency_overrides[get_orchestrator] = lambda: orchestrator

        success_resp = self.client.post(
            "/workflow",
            json={
                "question": "Find facts about photosynthesis",
                "workflow_type": WorkflowType.RESEARCH_ONLY.value,
                "use_web_search": True,
            },
        )
        self.assertEqual(success_resp.status_code, 200)
        payload = success_resp.json()
        self.assertEqual(payload["execution_status"], "completed")
        self.assertEqual(
            payload["research_report"]["sources"][0]["url"],
            "https://reference.example.org/photosynthesis",
        )
        self.assertIn("## Sources", payload["final_output"]["markdown"])

        # Search failure inside workflow returns structured failure instead of crashing.
        failing_orchestrator = MultiAgentOrchestrator(
            research_agent=ResearchAgent(
                provider=GeminiResearchProvider(
                    settings=settings, client_factory=lambda _k: fake_client
                ),
                settings=settings,
                search_provider=_FakeSearchProvider(error=SearchTimeoutError("Tavily timed out")),
            )
        )
        app.dependency_overrides[get_orchestrator] = lambda: failing_orchestrator

        fail_resp = self.client.post(
            "/workflow",
            json={"question": "Find facts about photosynthesis", "use_web_search": True},
        )
        self.assertEqual(fail_resp.status_code, 200)
        fail_data = fail_resp.json()
        self.assertEqual(fail_data["execution_status"], "failed")
        self.assertEqual(fail_data["error_stage"], "research")
        self.assertEqual(fail_data["error_code"], "search_timeout")


if __name__ == "__main__":
    unittest.main()
