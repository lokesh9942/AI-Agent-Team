"""Unit tests for ResearchAgent and GeminiResearchProvider using mocks (no real API key)."""

import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from google.genai import errors as genai_errors  # noqa: E402

from app.agents import (  # noqa: E402
    AgentRole,
    BaseSpecialistAgent,
    InvalidQuestionError,
    MissingAPIKeyError,
    ModelUnavailableError,
    ResearchAgent,
    ResearchGenerationError,
    ResearchReport,
    ResearchSection,
    TeamManagerAgent,
)
from app.core.config import Settings  # noqa: E402
from app.services.gemini_client import GeminiResearchProvider  # noqa: E402


class _FakeModelsAPI:
    def __init__(self, call_log: list[str], error: Exception | None = None, result: Any = None) -> None:
        self.call_log = call_log
        self.error = error
        self.result = result if result is not None else SimpleNamespace(name="models/gemini-4-hydrogen")
        self.checked_models: list[str] = []

    def get(self, *, model: str, config: Any = None) -> Any:
        self.call_log.append("models.get")
        self.checked_models.append(model)
        if self.error is not None:
            raise self.error
        return self.result


class _FakeInteractionsAPI:
    def __init__(self, call_log: list[str], output_text: str | None = None, error: Exception | None = None) -> None:
        self.call_log = call_log
        self.output_text = output_text
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.call_log.append("interactions.create")
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return SimpleNamespace(output_text=self.output_text)


class _FakeGeminiClient:
    def __init__(
        self,
        output_text: str | None = None,
        model_error: Exception | None = None,
        model_result: Any = object(),
        interaction_error: Exception | None = None,
    ) -> None:
        self.call_log: list[str] = []
        self.closed = False
        self.models = _FakeModelsAPI(
            self.call_log,
            error=model_error,
            result=None if model_result is None else model_result,
        )
        self.interactions = _FakeInteractionsAPI(
            self.call_log,
            output_text=output_text,
            error=interaction_error,
        )

    def close(self) -> None:
        self.closed = True


class _FakeProvider:
    def generate_research(self, question: str, context: str = "") -> ResearchReport:
        return ResearchReport(
            question=question,
            title="Understanding Photosynthesis",
            request_summary=f"Explains how plants convert light energy for: {question}",
            sections=[
                ResearchSection(
                    heading="Light-Dependent Reactions",
                    key_points=[
                        "Occur in the thylakoid membranes of chloroplasts.",
                        "Capture sunlight to split water and produce ATP and NADPH.",
                    ],
                ),
                ResearchSection(
                    heading="Calvin Cycle",
                    key_points=[
                        "Occurs in the stroma using ATP and NADPH.",
                        "Converts carbon dioxide into glucose.",
                    ],
                ),
            ],
            conclusion="Photosynthesis stores solar energy as chemical energy in glucose.",
            mode="gemini",
            model="gemini-4-hydrogen",
        )


class TestResearchAgent(unittest.TestCase):
    """Tests covering structured reports, model checks, error handling, and Team Manager integration."""

    def _valid_json_payload(self) -> str:
        return json.dumps(
            {
                "title": "Introduction to HTTP Methods",
                "request_summary": "The user wants a clear beginner overview of common HTTP request methods.",
                "sections": [
                    {
                        "heading": "Reading and Creating Data",
                        "key_points": [
                            "GET retrieves data without modifying server state.",
                            "POST sends new data to create or trigger a resource.",
                        ],
                    },
                    {
                        "heading": "Updating and Deleting Data",
                        "key_points": [
                            "PUT or PATCH updates existing resources.",
                            "DELETE removes a specified resource.",
                        ],
                    },
                ],
                "conclusion": "Each HTTP method communicates the intended action clearly to a web API.",
            }
        )

    def test_gemini_provider_verifies_model_before_calling_interactions_api(self) -> None:
        fake_client = _FakeGeminiClient(output_text=self._valid_json_payload())
        settings = Settings(gemini_api_key="test-fake-key", gemini_model="gemini-4-hydrogen")
        provider = GeminiResearchProvider(settings=settings, client_factory=lambda _key: fake_client)
        agent = ResearchAgent(provider=provider)

        report = agent.research("Explain HTTP methods")

        self.assertEqual(fake_client.call_log, ["models.get", "interactions.create"])
        self.assertEqual(fake_client.models.checked_models, ["gemini-4-hydrogen"])
        self.assertTrue(fake_client.closed)

        call_kwargs = fake_client.interactions.calls[0]
        self.assertEqual(call_kwargs["model"], "gemini-4-hydrogen")
        self.assertIn("system_instruction", call_kwargs)
        self.assertEqual(call_kwargs["response_format"]["mime_type"], "application/json")
        self.assertIn("properties", call_kwargs["response_format"]["schema"])

        self.assertEqual(report.title, "Introduction to HTTP Methods")
        self.assertEqual(len(report.sections), 2)
        self.assertTrue(report.sections[0].heading)
        self.assertTrue(report.sections[0].key_points)
        self.assertTrue(report.conclusion)

    def test_raises_missing_api_key_error_without_creating_client(self) -> None:
        called = False

        def fail_if_called(_key: str) -> Any:
            nonlocal called
            called = True
            return None

        settings = Settings(gemini_api_key=None, gemini_model="gemini-4-hydrogen")
        provider = GeminiResearchProvider(settings=settings, client_factory=fail_if_called)
        agent = ResearchAgent(provider=provider)

        with self.assertRaises(MissingAPIKeyError):
            agent.research("How do neural networks learn?")
        self.assertFalse(called)

    def test_raises_model_unavailable_when_model_get_fails_404(self) -> None:
        err = genai_errors.APIError(404, {"error": {"message": "Model not found"}}, None)
        fake_client = _FakeGeminiClient(model_error=err)
        settings = Settings(gemini_api_key="test-fake-key", gemini_model="missing-model")
        provider = GeminiResearchProvider(settings=settings, client_factory=lambda _key: fake_client)
        agent = ResearchAgent(provider=provider)

        with self.assertRaises(ModelUnavailableError):
            agent.research("What is gradient descent?")
        self.assertEqual(fake_client.call_log, ["models.get"])
        self.assertEqual(len(fake_client.interactions.calls), 0)
        self.assertTrue(fake_client.closed)

    def test_raises_generation_error_and_hides_api_key_on_sdk_failure(self) -> None:
        secret_key = "secret-key-do-not-expose"
        err = genai_errors.APIError(500, {"error": {"message": f"Failure with {secret_key}"}}, None)
        fake_client = _FakeGeminiClient(interaction_error=err)
        settings = Settings(gemini_api_key=secret_key, gemini_model="gemini-4-hydrogen")
        provider = GeminiResearchProvider(settings=settings, client_factory=lambda _key: fake_client)
        agent = ResearchAgent(provider=provider)

        with self.assertRaises(ResearchGenerationError) as ctx:
            agent.research("What is DNA replication?")
        self.assertNotIn(secret_key, str(ctx.exception))
        self.assertTrue(fake_client.closed)

    def test_raises_generation_error_on_malformed_json_output(self) -> None:
        fake_client = _FakeGeminiClient(output_text="not valid json")
        settings = Settings(gemini_api_key="test-fake-key", gemini_model="gemini-4-hydrogen")
        provider = GeminiResearchProvider(settings=settings, client_factory=lambda _key: fake_client)
        agent = ResearchAgent(provider=provider)

        with self.assertRaises(ResearchGenerationError):
            agent.research("Explain binary search")

    def test_works_with_team_manager_workflow_step_one(self) -> None:
        team_manager = TeamManagerAgent()
        research_agent = ResearchAgent(provider=_FakeProvider())
        self.assertIsInstance(research_agent, BaseSpecialistAgent)

        plan = team_manager.create_plan("Explain how photosynthesis works")
        step_one = plan.workflow[0]
        self.assertEqual(step_one.agent, AgentRole.RESEARCH)

        markdown_output = research_agent.run(step_one.task, context=f"Intent: {plan.intent}")
        self.assertIn("# Understanding Photosynthesis", markdown_output)
        self.assertIn("## Light-Dependent Reactions", markdown_output)
        self.assertIn("## Conclusion", markdown_output)

    def test_rejects_invalid_questions_and_invalid_provider(self) -> None:
        agent = ResearchAgent(provider=_FakeProvider())
        for bad_input in ["", "   ", "ab", "???"]:
            with self.subTest(bad_input=bad_input):
                with self.assertRaises(InvalidQuestionError):
                    agent.research(bad_input)

        with self.assertRaises(InvalidQuestionError):
            agent.research("Valid question", context="x" * 4001)

        with self.assertRaises(TypeError):
            ResearchAgent(provider="invalid-provider")  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
