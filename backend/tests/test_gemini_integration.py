"""Day 8 unit tests for Gemini AI quality, timeouts, retries, errors, and validation."""

import json
import logging
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import httpx
import httpx2

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from google.genai import errors as genai_errors  # noqa: E402
from google.genai._gaos.errors.genaierror import GenAiError  # noqa: E402

from app.agents import (  # noqa: E402
    GeminiRateLimitError,
    ModelUnavailableError,
    ResearchAgent,
    ResearchGenerationError,
    ResearchReport,
    ResearchSection,
)
from app.core.config import Settings  # noqa: E402
from app.services.gemini_client import GeminiResearchProvider  # noqa: E402


def _valid_json_str(**overrides: Any) -> str:
    payload: dict[str, Any] = {
        "title": "How Neural Networks Learn",
        "request_summary": "Explains how artificial neural networks adjust weights from training data.",
        "sections": [
            {
                "heading": "Forward Propagation",
                "key_points": [
                    "Input values pass through weighted connections across hidden layers.",
                    "Activation functions introduce non-linearity so the network learns complex patterns.",
                ],
            },
            {
                "heading": "Backpropagation and Optimization",
                "key_points": [
                    "Loss functions measure how far predictions are from ground-truth labels.",
                    "Gradient descent updates weights step by step to reduce prediction error.",
                ],
            },
        ],
        "conclusion": "Iterative forward passes and gradient-based weight updates enable neural networks to learn.",
    }
    payload.update(overrides)
    return json.dumps(payload)


class _SequenceModelsAPI:
    def __init__(self, outcomes: list[Any]) -> None:
        self._outcomes = list(outcomes)
        self.calls = 0

    def get(self, *, model: str, config: Any = None) -> Any:
        self.calls += 1
        outcome = self._outcomes.pop(0) if self._outcomes else SimpleNamespace(name=f"models/{model}")
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class _SequenceInteractionsAPI:
    def __init__(self, outcomes: list[Any]) -> None:
        self._outcomes = list(outcomes)
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        outcome = self._outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class _SequenceClient:
    def __init__(self, model_outcomes: list[Any], interaction_outcomes: list[Any]) -> None:
        self.models = _SequenceModelsAPI(model_outcomes)
        self.interactions = _SequenceInteractionsAPI(interaction_outcomes)
        self.closed = False

    def close(self) -> None:
        self.closed = True


class _FakeProviderReturning:
    def __init__(self, report: ResearchReport) -> None:
        self._report = report

    def generate_research(self, question: str, context: str = "") -> ResearchReport:
        return self._report


class TestGeminiDay8Integration(unittest.TestCase):
    """Verify retries, timeouts, error mapping, secret protection, and strict validation."""

    def test_passes_generation_config_timeout_and_http_options(self) -> None:
        captured_http_options: list[Any] = []
        fake_client = _SequenceClient(
            model_outcomes=[SimpleNamespace(name="models/gemini-4-hydrogen")],
            interaction_outcomes=[SimpleNamespace(status="completed", output_text=_valid_json_str())],
        )

        def fake_genai_client(*, api_key: str, http_options: Any = None) -> Any:
            captured_http_options.append(http_options)
            return fake_client

        settings = Settings(
            gemini_api_key="test-fake-key",
            gemini_model="gemini-4-hydrogen",
            gemini_timeout_seconds=25.0,
            gemini_max_output_tokens=3072,
            gemini_thinking_level="high",
        )
        provider = GeminiResearchProvider(settings=settings)
        with patch("app.services.gemini_client.genai.Client", side_effect=fake_genai_client):
            report = ResearchAgent(provider=provider).research("How do neural networks learn?")

        self.assertEqual(
            captured_http_options,
            [{"timeout": 25000, "retry_options": {"attempts": 1}}],
        )
        kwargs = fake_client.interactions.calls[0]
        self.assertEqual(kwargs["timeout"], 25.0)
        self.assertEqual(
            kwargs["generation_config"],
            {"max_output_tokens": 3072, "thinking_level": "high"},
        )
        self.assertIn("Do not invent fake citations", kwargs["system_instruction"])
        self.assertEqual(report.title, "How Neural Networks Learn")
        self.assertTrue(fake_client.closed)

    def test_retries_transient_503_and_timeout_errors_with_backoff(self) -> None:
        sleep_calls: list[float] = []
        transient_503 = genai_errors.APIError(503, {"error": {"message": "Temporarily unavailable"}}, None)
        fake_client = _SequenceClient(
            model_outcomes=[transient_503, SimpleNamespace(name="models/gemini-4-hydrogen")],
            interaction_outcomes=[
                TimeoutError("Read timed out"),
                SimpleNamespace(status="completed", output_text=_valid_json_str()),
            ],
        )
        settings = Settings(
            gemini_api_key="test-fake-key",
            gemini_max_retries=2,
            gemini_retry_delay_seconds=0.5,
        )
        provider = GeminiResearchProvider(
            settings=settings,
            client_factory=lambda _key: fake_client,
            sleep_fn=sleep_calls.append,
        )

        report = ResearchAgent(provider=provider).research("How do neural networks learn?")
        self.assertEqual(fake_client.models.calls, 2)
        self.assertEqual(len(fake_client.interactions.calls), 2)
        self.assertEqual(sleep_calls, [0.5, 0.5])
        self.assertEqual(report.title, "How Neural Networks Learn")

    def test_does_not_retry_auth_401_or_model_404_errors(self) -> None:
        sleep_calls: list[float] = []
        secret_key = "AIzaSyFakeSecretValue123456"

        err_401 = genai_errors.APIError(
            401,
            {"error": {"message": f"Invalid key {secret_key} in request?key={secret_key}"}},
            None,
        )
        auth_client = _SequenceClient(
            model_outcomes=[SimpleNamespace(name="models/gemini-4-hydrogen")],
            interaction_outcomes=[err_401],
        )
        settings = Settings(gemini_api_key=secret_key, gemini_max_retries=3)
        provider_auth = GeminiResearchProvider(
            settings=settings,
            client_factory=lambda _key: auth_client,
            sleep_fn=sleep_calls.append,
        )
        with self.assertRaises(ResearchGenerationError) as auth_ctx:
            ResearchAgent(provider=provider_auth).research("What is gradient descent?")
        self.assertEqual(len(auth_client.interactions.calls), 1)
        self.assertEqual(sleep_calls, [])
        self.assertNotIn(secret_key, str(auth_ctx.exception))
        self.assertIn("authentication failed", str(auth_ctx.exception).lower())

        err_404 = genai_errors.APIError(404, {"error": {"message": "Not found"}}, None)
        missing_model_client = _SequenceClient(model_outcomes=[err_404], interaction_outcomes=[])
        provider_404 = GeminiResearchProvider(
            settings=settings,
            client_factory=lambda _key: missing_model_client,
            sleep_fn=sleep_calls.append,
        )
        with self.assertRaises(ModelUnavailableError):
            ResearchAgent(provider=provider_404).research("What is gradient descent?")
        self.assertEqual(missing_model_client.models.calls, 1)
        self.assertEqual(sleep_calls, [])

    def test_maps_exhausted_timeouts_rate_limits_and_server_errors_cleanly(self) -> None:
        sleep_calls: list[float] = []
        settings = Settings(
            gemini_api_key="AIzaSyFakeSecretValue999999",
            gemini_timeout_seconds=12.0,
            gemini_max_retries=2,
            gemini_retry_delay_seconds=0.25,
        )

        # Exhausted timeouts
        timeout_client = _SequenceClient(
            model_outcomes=[SimpleNamespace(name="models/gemini-4-hydrogen")],
            interaction_outcomes=[TimeoutError("t1"), TimeoutError("t2"), TimeoutError("t3")],
        )
        provider_timeout = GeminiResearchProvider(
            settings=settings,
            client_factory=lambda _key: timeout_client,
            sleep_fn=sleep_calls.append,
        )
        with self.assertRaises(ResearchGenerationError) as timeout_ctx:
            ResearchAgent(provider=provider_timeout).research("Explain backpropagation")
        self.assertEqual(len(timeout_client.interactions.calls), 3)
        self.assertEqual(sleep_calls, [0.25, 0.5])
        self.assertIn("timed out after 12s", str(timeout_ctx.exception).lower())

        # Exhausted 429 burst rate limits retry with backoff, then raise GeminiRateLimitError
        err_429_burst = genai_errors.APIError(
            429,
            {"error": {"message": "Burst rate limit exceeded; retry in 500ms"}},
            None,
        )
        burst_sleeps: list[float] = []
        rate_client = _SequenceClient(
            model_outcomes=[SimpleNamespace(name="models/gemini-4-hydrogen")],
            interaction_outcomes=[err_429_burst, err_429_burst, err_429_burst],
        )
        provider_429 = GeminiResearchProvider(
            settings=settings,
            client_factory=lambda _key: rate_client,
            sleep_fn=burst_sleeps.append,
        )
        with self.assertRaises(GeminiRateLimitError) as rate_ctx:
            ResearchAgent(provider=provider_429).research("Explain backpropagation")
        self.assertEqual(len(rate_client.interactions.calls), 3)
        self.assertEqual(burst_sleeps, [0.25, 0.5])
        self.assertIn("rate limit", str(rate_ctx.exception).lower())

        # Daily quota exhaustion or large Retry-After fails fast WITHOUT retrying or sleeping!
        secret_key = settings.gemini_api_key or ""
        daily_resp = SimpleNamespace(status_code=429, headers={"Retry-After": "69756"})
        err_429_daily = genai_errors.APIError(
            429,
            {
                "error": {
                    "message": (
                        f"Rate limit exceeded for model gemini-4-hydrogen using {secret_key} "
                        "(limit: 20 requests per day on Free Tier). Please retry in 19h22m7s."
                    )
                }
            },
            daily_resp,
        )
        daily_sleeps: list[float] = []
        daily_client = _SequenceClient(
            model_outcomes=[SimpleNamespace(name="models/gemini-4-hydrogen")],
            interaction_outcomes=[err_429_daily],
        )
        provider_daily = GeminiResearchProvider(
            settings=settings,
            client_factory=lambda _key: daily_client,
            sleep_fn=daily_sleeps.append,
        )
        with self.assertRaises(GeminiRateLimitError) as daily_ctx:
            ResearchAgent(provider=provider_daily).research("Explain backpropagation")
        self.assertEqual(len(daily_client.interactions.calls), 1)
        self.assertEqual(daily_sleeps, [])
        self.assertIn("gemini-4-hydrogen", str(daily_ctx.exception))
        self.assertIn("20 requests per day", str(daily_ctx.exception))
        self.assertNotIn(secret_key, str(daily_ctx.exception))

    def test_parses_fenced_json_and_rejects_empty_failed_or_malformed_responses(self) -> None:
        settings = Settings(gemini_api_key="test-fake-key", gemini_max_retries=0)

        # Accepts JSON wrapped in markdown code fences cleanly
        fenced_client = _SequenceClient(
            model_outcomes=[SimpleNamespace(name="models/gemini-4-hydrogen")],
            interaction_outcomes=[
                SimpleNamespace(status="completed", output_text=f"```json\n{_valid_json_str()}\n```")
            ],
        )
        report = ResearchAgent(
            provider=GeminiResearchProvider(settings=settings, client_factory=lambda _k: fenced_client)
        ).research("How do neural networks learn?")
        self.assertEqual(report.title, "How Neural Networks Learn")

        invalid_outputs: list[Any] = [
            None,
            SimpleNamespace(status="failed", output_text=_valid_json_str()),
            SimpleNamespace(status="completed", output_text="   "),
            SimpleNamespace(status="completed", output_text=_valid_json_str(title="N/A")),
            SimpleNamespace(status="completed", output_text=_valid_json_str(conclusion="   ")),
            SimpleNamespace(
                status="completed",
                output_text=_valid_json_str(
                    sections=[
                        {"heading": "Basics", "key_points": ["Valid point one."]},
                        {"heading": "basics", "key_points": ["Duplicate heading section."]},
                    ]
                ),
            ),
            SimpleNamespace(
                status="completed",
                output_text=_valid_json_str(
                    sections=[{"heading": "Empty Points", "key_points": ["N/A", "   "]}]
                ),
            ),
        ]

        for idx, bad_interaction in enumerate(invalid_outputs):
            with self.subTest(case=idx):
                bad_client = _SequenceClient(
                    model_outcomes=[SimpleNamespace(name="models/gemini-4-hydrogen")],
                    interaction_outcomes=[bad_interaction],
                )
                provider = GeminiResearchProvider(settings=settings, client_factory=lambda _k: bad_client)
                with self.assertRaises(ResearchGenerationError):
                    ResearchAgent(provider=provider).research("How do neural networks learn?")

    def test_research_agent_rejects_duplicate_headings_or_missing_request_summary(self) -> None:
        bad_summary = ResearchReport(
            question="Explain SQL",
            title="SQL Basics",
            request_summary="   ",
            sections=[ResearchSection(heading="Queries", key_points=["SELECT fetches rows."])],
            conclusion="SQL queries relational tables.",
        )
        with self.assertRaises(ResearchGenerationError):
            ResearchAgent(provider=_FakeProviderReturning(bad_summary)).research("Explain SQL")

        dup_headings = ResearchReport(
            question="Explain SQL",
            title="SQL Basics",
            request_summary="Overview of SQL queries.",
            sections=[
                ResearchSection(heading="Queries", key_points=["SELECT fetches rows."]),
                ResearchSection(heading="queries", key_points=["WHERE filters rows."]),
            ],
            conclusion="SQL queries relational tables.",
        )
        with self.assertRaises(ResearchGenerationError):
            ResearchAgent(provider=_FakeProviderReturning(dup_headings)).research("Explain SQL")

    def test_real_genai_client_disables_sdk_retries_for_models_and_interactions(self) -> None:
        settings = Settings(
            gemini_api_key="test-fake-key",
            gemini_model="gemini-2.5-flash",
            gemini_timeout_seconds=12.0,
            gemini_max_retries=0,
        )
        provider = GeminiResearchProvider(settings=settings)
        client = provider._build_client()
        try:
            self.assertEqual(client._api_client._http_options.retry_options.attempts, 1)
            self.assertEqual(client._api_client._retry.stop.max_attempt_number, 1)
            retry_config = client.interactions.sdk_configuration.retry_config
            self.assertEqual(retry_config.max_retries, 0)
            self.assertEqual(client.interactions.sdk_configuration.timeout_ms, 12000)
            self.assertIs(client._api_client._httpx_client, client.interactions.sdk_configuration.client)

            model_calls: list[str] = []
            interaction_calls: list[str] = []

            def fake_transport_send(request: Any, **kwargs: Any) -> Any:
                url = str(request.url)
                if "/interactions" in url:
                    interaction_calls.append(url)
                    return httpx2.Response(
                        429,
                        headers={"Retry-After": "69756", "Content-Type": "application/json"},
                        json={"error": {"code": "too_many_requests", "message": "Quota exceeded"}},
                        request=request,
                    )
                model_calls.append(url)
                if len(model_calls) == 1:
                    return httpx2.Response(
                        503,
                        headers={"Content-Type": "application/json"},
                        json={"error": {"code": 503, "message": "Unavailable"}},
                        request=request,
                    )
                return httpx2.Response(
                    200,
                    headers={"Content-Type": "application/json"},
                    json={"name": "models/gemini-2.5-flash"},
                    request=request,
                )

            client._api_client._httpx_client.send = fake_transport_send

            # models.get makes strictly 1 HTTP attempt (no SDK retry on 503)
            with self.assertRaises(ModelUnavailableError):
                provider.verify_model_availability(client)
            self.assertEqual(len(model_calls), 1)

            # Second call succeeds on models.get, then interactions.create gets 429 Retry-After: 69756
            # and fails immediately after 1 HTTP attempt without sleeping.
            provider_no_retry = GeminiResearchProvider(
                settings=settings,
                client_factory=lambda _k: client,
            )
            with self.assertRaises(GeminiRateLimitError):
                ResearchAgent(provider=provider_no_retry).research("Explain HTTP retries")
            self.assertEqual(len(model_calls), 2)
            self.assertEqual(len(interaction_calls), 1)
        finally:
            client.close()

    def test_provider_retries_wrapped_interaction_timeout_and_raises_timeout_message(self) -> None:
        settings = Settings(
            gemini_api_key="test-fake-key",
            gemini_model="gemini-2.5-flash",
            gemini_timeout_seconds=12.0,
            gemini_max_retries=1,
            gemini_retry_delay_seconds=0.25,
        )
        sleeps: list[float] = []
        provider = GeminiResearchProvider(settings=settings, sleep_fn=sleeps.append)
        client = provider._build_client()
        interaction_calls = 0

        def fake_transport_send(request: Any, **kwargs: Any) -> Any:
            nonlocal interaction_calls
            if "/interactions" in str(request.url):
                interaction_calls += 1
                raise httpx2.ReadTimeout("timed out waiting for upstream", request=request)
            return httpx2.Response(
                200,
                headers={"Content-Type": "application/json"},
                json={"name": "models/gemini-2.5-flash"},
                request=request,
            )

        try:
            client._api_client._httpx_client.send = fake_transport_send
            provider_with_real_client = GeminiResearchProvider(
                settings=settings,
                client_factory=lambda _k: client,
                sleep_fn=sleeps.append,
            )
            with self.assertRaises(ResearchGenerationError) as ctx:
                ResearchAgent(provider=provider_with_real_client).research("Explain timeouts")

            # 1 initial attempt + 1 provider retry = 2 total HTTP calls (0 SDK-internal retries)
            self.assertEqual(interaction_calls, 2)
            self.assertEqual(sleeps, [0.25])
            self.assertIn("timed out after 12s", str(ctx.exception).lower())
        finally:
            client.close()

    def test_logs_upstream_500_502_503_diagnostics_with_unchanged_messages(self) -> None:
        settings = Settings(
            gemini_api_key="test-fake-key",
            gemini_model="gemini-4-hydrogen",
            gemini_max_retries=0,
        )
        for status_code in (500, 502, 503):
            raw_resp = httpx.Response(status_code=status_code, text="upstream error payload")
            exceptions = (
                GenAiError("upstream failed", raw_response=raw_resp, body="upstream error payload"),
                genai_errors.ServerError(status_code, {"error": {"message": "server error"}}, None),
            )
            for exc in exceptions:
                with self.subTest(status_code=status_code, exc_type=type(exc).__name__):
                    client = _SequenceClient(
                        model_outcomes=[SimpleNamespace(name="models/gemini-4-hydrogen")],
                        interaction_outcomes=[exc],
                    )
                    provider = GeminiResearchProvider(
                        settings=settings,
                        client_factory=lambda _k: client,
                    )
                    with self.assertLogs("app.services.gemini_client", level="INFO") as log_ctx:
                        with self.assertRaises(ResearchGenerationError) as err_ctx:
                            ResearchAgent(provider=provider).research("Explain HTTP status codes")

                    self.assertEqual(
                        str(err_ctx.exception),
                        "Gemini API service is temporarily unavailable. Please try again later.",
                    )
                    self.assertEqual(len(log_ctx.records), 2)
                    self.assertIn("event=gemini_request_succeeded", log_ctx.records[0].getMessage())
                    self.assertIn("stage=models.get", log_ctx.records[0].getMessage())
                    record = log_ctx.records[1]
                    msg = record.getMessage()
                    self.assertEqual(record.levelno, logging.ERROR)
                    self.assertIsNone(record.exc_info)
                    self.assertIn("event=gemini_request_failed", msg)
                    self.assertIn("stage=interactions.create", msg)
                    self.assertIn("model=gemini-4-hydrogen", msg)
                    self.assertIn(f"exception_type={type(exc).__name__}", msg)
                    self.assertIn(f"http_status={status_code}", msg)
                    self.assertIn("error_category=upstream_5xx", msg)
                    self.assertIn("attempt=1", msg)
                    self.assertIn("max_attempts=1", msg)
                    self.assertIn("elapsed_ms=", msg)
                    self.assertIn("will_retry=False", msg)
                    self.assertNotIn("retry_delay_s=", msg)

    def test_logs_retry_sequence_and_exhausted_retries(self) -> None:
        sleeps: list[float] = []
        settings = Settings(
            gemini_api_key="test-fake-key",
            gemini_model="gemini-4-hydrogen",
            gemini_max_retries=2,
            gemini_retry_delay_seconds=0.5,
        )
        raw_503 = httpx.Response(status_code=503, text="busy")
        exc_503 = GenAiError("overloaded", raw_response=raw_503, body="busy")
        client = _SequenceClient(
            model_outcomes=[SimpleNamespace(name="models/gemini-4-hydrogen")],
            interaction_outcomes=[exc_503, exc_503, exc_503],
        )
        provider = GeminiResearchProvider(
            settings=settings,
            client_factory=lambda _k: client,
            sleep_fn=sleeps.append,
        )
        with self.assertLogs("app.services.gemini_client", level="INFO") as log_ctx:
            with self.assertRaises(ResearchGenerationError) as err_ctx:
                ResearchAgent(provider=provider).research("Explain exponential backoff")

        self.assertEqual(
            str(err_ctx.exception),
            "Gemini API service is temporarily unavailable. Please try again later.",
        )
        self.assertEqual(sleeps, [0.5, 1.0])
        self.assertEqual(len(log_ctx.records), 4)
        self.assertIn("event=gemini_request_succeeded", log_ctx.records[0].getMessage())
        self.assertIn("stage=models.get", log_ctx.records[0].getMessage())

        r1, r2, r3 = log_ctx.records[1:]
        self.assertEqual(r1.levelno, logging.WARNING)
        self.assertIn("attempt=1 max_attempts=3", r1.getMessage())
        self.assertIn("will_retry=True retry_delay_s=0.5", r1.getMessage())

        self.assertEqual(r2.levelno, logging.WARNING)
        self.assertIn("attempt=2 max_attempts=3", r2.getMessage())
        self.assertIn("will_retry=True retry_delay_s=1.0", r2.getMessage())

        self.assertEqual(r3.levelno, logging.ERROR)
        self.assertIn("attempt=3 max_attempts=3", r3.getMessage())
        self.assertIn("will_retry=False", r3.getMessage())
        self.assertNotIn("retry_delay_s=", r3.getMessage())

    def test_logs_distinguish_models_get_and_interactions_create_stages(self) -> None:
        settings = Settings(
            gemini_api_key="test-fake-key",
            gemini_model="gemini-4-hydrogen",
            gemini_max_retries=0,
        )
        err_503 = genai_errors.APIError(503, {"error": {"message": "down"}}, None)

        model_fail_client = _SequenceClient(model_outcomes=[err_503], interaction_outcomes=[])
        provider_model = GeminiResearchProvider(
            settings=settings,
            client_factory=lambda _k: model_fail_client,
        )
        with self.assertLogs("app.services.gemini_client", level="INFO") as model_logs:
            with self.assertRaises(ModelUnavailableError) as model_err:
                ResearchAgent(provider=provider_model).research("Explain DNS")
        self.assertEqual(
            str(model_err.exception),
            "Unable to verify availability of Gemini model 'gemini-4-hydrogen'.",
        )
        self.assertIn("stage=models.get", model_logs.records[0].getMessage())
        self.assertIn("error_category=upstream_5xx", model_logs.records[0].getMessage())

        create_fail_client = _SequenceClient(
            model_outcomes=[SimpleNamespace(name="models/gemini-4-hydrogen")],
            interaction_outcomes=[err_503],
        )
        provider_create = GeminiResearchProvider(
            settings=settings,
            client_factory=lambda _k: create_fail_client,
        )
        with self.assertLogs("app.services.gemini_client", level="INFO") as create_logs:
            with self.assertRaises(ResearchGenerationError) as create_err:
                ResearchAgent(provider=provider_create).research("Explain DNS")
        self.assertEqual(
            str(create_err.exception),
            "Gemini API service is temporarily unavailable. Please try again later.",
        )
        self.assertEqual(len(create_logs.records), 2)
        self.assertIn("event=gemini_request_succeeded", create_logs.records[0].getMessage())
        self.assertIn("stage=models.get", create_logs.records[0].getMessage())
        self.assertIn("stage=interactions.create", create_logs.records[1].getMessage())

    def test_logs_distinguish_timeout_from_upstream_5xx(self) -> None:
        settings = Settings(
            gemini_api_key="test-fake-key",
            gemini_model="gemini-4-hydrogen",
            gemini_timeout_seconds=15.0,
            gemini_max_retries=0,
        )
        cases = (
            (httpx2.ReadTimeout("timed out"), "timeout", "none", "Gemini API request timed out after 15s. Please try again."),
            (
                GenAiError("gw timeout", raw_response=httpx.Response(status_code=504, text="timeout"), body="timeout"),
                "timeout",
                "504",
                "Gemini API request timed out after 15s. Please try again.",
            ),
            (
                GenAiError("unavailable", raw_response=httpx.Response(status_code=503, text="down"), body="down"),
                "upstream_5xx",
                "503",
                "Gemini API service is temporarily unavailable. Please try again later.",
            ),
        )
        for exc, expected_category, expected_status, expected_message in cases:
            with self.subTest(expected_category=expected_category, expected_status=expected_status):
                client = _SequenceClient(
                    model_outcomes=[SimpleNamespace(name="models/gemini-4-hydrogen")],
                    interaction_outcomes=[exc],
                )
                provider = GeminiResearchProvider(
                    settings=settings,
                    client_factory=lambda _k: client,
                )
                with self.assertLogs("app.services.gemini_client", level="INFO") as log_ctx:
                    with self.assertRaises(ResearchGenerationError) as err_ctx:
                        ResearchAgent(provider=provider).research("Explain latency")

                self.assertEqual(str(err_ctx.exception), expected_message)
                self.assertEqual(len(log_ctx.records), 2)
                self.assertIn("event=gemini_request_succeeded", log_ctx.records[0].getMessage())
                self.assertIn("stage=models.get", log_ctx.records[0].getMessage())
                msg = log_ctx.records[1].getMessage()
                self.assertIn(f"error_category={expected_category}", msg)
                self.assertIn(f"http_status={expected_status}", msg)

    def test_logs_and_errors_never_leak_secrets_tokens_bodies_or_prompts(self) -> None:
        fake_key = "AIzaSySecretKeyNeverLog987654"
        fake_jwt = "eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJ1c2VyXzEyMyJ9.sig"
        fake_body = "RAW_PROVIDER_BODY_SECRET_MARKER_999"
        private_question = "PRIVATE_USER_QUESTION_MARKER_888"
        private_context = "PRIVATE_USER_CONTEXT_MARKER_777"

        sensitive_raw_msg = (
            f"Bearer {fake_jwt} failed for key={fake_key} "
            f"body={fake_body} question={private_question} context={private_context}"
        )
        raw_resp = httpx.Response(status_code=502, text=fake_body)
        exc = GenAiError(sensitive_raw_msg, raw_response=raw_resp, body=fake_body)

        settings = Settings(
            gemini_api_key=fake_key,
            gemini_model="gemini-4-hydrogen",
            gemini_max_retries=0,
        )
        client = _SequenceClient(
            model_outcomes=[SimpleNamespace(name="models/gemini-4-hydrogen")],
            interaction_outcomes=[exc],
        )
        provider = GeminiResearchProvider(
            settings=settings,
            client_factory=lambda _k: client,
        )
        with self.assertLogs("app.services.gemini_client", level="INFO") as log_ctx:
            with self.assertRaises(ResearchGenerationError) as err_ctx:
                ResearchAgent(provider=provider).research(private_question, context=private_context)

        all_log_text = "\n".join(
            f"{rec.getMessage()} {rec.exc_text or ''}" for rec in log_ctx.records
        )
        for forbidden in (fake_key, fake_jwt, "Bearer ", fake_body, private_question, private_context):
            self.assertNotIn(forbidden, all_log_text)
            self.assertNotIn(forbidden, str(err_ctx.exception))
        self.assertIsNone(log_ctx.records[0].exc_info)

    def test_main_configure_logging_writes_to_stdout_when_root_has_no_handlers(self) -> None:
        from app.main import _configure_logging

        root_logger = logging.getLogger()
        with patch.object(root_logger, "handlers", []):
            with patch("app.main.logging.basicConfig") as mock_basic_config:
                _configure_logging()
        mock_basic_config.assert_called_once()
        kwargs = mock_basic_config.call_args.kwargs
        self.assertEqual(kwargs.get("level"), logging.INFO)
        self.assertIs(kwargs.get("stream"), sys.stdout)

    def test_logs_success_events_for_models_get_and_interactions_create_with_usage(self) -> None:
        settings = Settings(
            gemini_api_key="test-fake-key",
            gemini_model="gemini-helium",
            gemini_max_retries=1,
        )
        interaction_result = SimpleNamespace(
            status="completed",
            output_text=_valid_json_str(),
            usage=SimpleNamespace(
                total_input_tokens=120,
                total_output_tokens=450,
                total_thought_tokens=80,
                total_tokens=650,
            ),
        )
        client = _SequenceClient(
            model_outcomes=[SimpleNamespace(name="models/gemini-helium")],
            interaction_outcomes=[interaction_result],
        )
        provider = GeminiResearchProvider(settings=settings, client_factory=lambda _k: client)

        # Deterministic monotonic clock: models.get = 350ms, interactions.create = 1240ms
        with patch(
            "app.services.gemini_client.time.monotonic",
            side_effect=[10.0, 10.35, 20.0, 21.24],
        ):
            with self.assertLogs("app.services.gemini_client", level="INFO") as log_ctx:
                report = ResearchAgent(provider=provider).research("What is Python?")

        self.assertEqual(report.title, "How Neural Networks Learn")
        self.assertEqual(len(log_ctx.records), 2)

        model_rec, create_rec = log_ctx.records
        self.assertEqual(model_rec.levelno, logging.INFO)
        self.assertIsNone(model_rec.exc_info)
        model_msg = model_rec.getMessage()
        self.assertIn("event=gemini_request_succeeded", model_msg)
        self.assertIn("stage=models.get", model_msg)
        self.assertIn("model=gemini-helium", model_msg)
        self.assertIn("attempt=1", model_msg)
        self.assertIn("elapsed_ms=350", model_msg)
        self.assertNotIn("input_tokens=", model_msg)

        self.assertEqual(create_rec.levelno, logging.INFO)
        self.assertIsNone(create_rec.exc_info)
        create_msg = create_rec.getMessage()
        self.assertIn("event=gemini_request_succeeded", create_msg)
        self.assertIn("stage=interactions.create", create_msg)
        self.assertIn("model=gemini-helium", create_msg)
        self.assertIn("attempt=1", create_msg)
        self.assertIn("elapsed_ms=1240", create_msg)
        self.assertIn("input_tokens=120", create_msg)
        self.assertIn("output_tokens=450", create_msg)
        self.assertIn("thought_tokens=80", create_msg)
        self.assertIn("total_tokens=650", create_msg)

    def test_failed_operations_never_emit_success_event_and_retry_logs_attempt_number(self) -> None:
        sleeps: list[float] = []
        settings = Settings(
            gemini_api_key="test-fake-key",
            gemini_model="gemini-helium",
            gemini_max_retries=1,
            gemini_retry_delay_seconds=0.5,
        )
        err_503 = genai_errors.APIError(503, {"error": {"message": "busy"}}, None)

        # Completely failing call emits zero success events for the failed stage.
        fail_client = _SequenceClient(
            model_outcomes=[SimpleNamespace(name="models/gemini-helium")],
            interaction_outcomes=[err_503, err_503],
        )
        fail_provider = GeminiResearchProvider(
            settings=settings,
            client_factory=lambda _k: fail_client,
            sleep_fn=sleeps.append,
        )
        with self.assertLogs("app.services.gemini_client", level="INFO") as fail_logs:
            with self.assertRaises(ResearchGenerationError):
                ResearchAgent(provider=fail_provider).research("Explain HTTP")

        create_successes = [
            rec.getMessage()
            for rec in fail_logs.records
            if "event=gemini_request_succeeded" in rec.getMessage()
            and "stage=interactions.create" in rec.getMessage()
        ]
        self.assertEqual(create_successes, [])

        # Transient failure on attempt 1 followed by success on attempt 2 logs attempt=2.
        retry_client = _SequenceClient(
            model_outcomes=[SimpleNamespace(name="models/gemini-helium")],
            interaction_outcomes=[
                err_503,
                SimpleNamespace(status="completed", output_text=_valid_json_str()),
            ],
        )
        retry_provider = GeminiResearchProvider(
            settings=settings,
            client_factory=lambda _k: retry_client,
            sleep_fn=sleeps.append,
        )
        with self.assertLogs("app.services.gemini_client", level="INFO") as retry_logs:
            ResearchAgent(provider=retry_provider).research("Explain HTTP")

        messages = [rec.getMessage() for rec in retry_logs.records]
        self.assertTrue(any("event=gemini_request_failed" in m and "attempt=1" in m for m in messages))
        self.assertTrue(
            any(
                "event=gemini_request_succeeded" in m
                and "stage=interactions.create" in m
                and "attempt=2" in m
                for m in messages
            )
        )

    def test_success_logs_never_leak_prompts_keys_jwts_bodies_or_bad_usage_types(self) -> None:
        fake_key = "AIzaSySuccessLeakCheck123456"
        fake_jwt = "eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJ1c2VyX3N1YyJ9.sig"
        private_question = f"PRIVATE_QUESTION_999 Bearer {fake_jwt}"
        private_context = f"PRIVATE_CONTEXT_888 key={fake_key}"
        raw_output = _valid_json_str(
            title="RAW_RESPONSE_TITLE_777",
            conclusion=f"RAW_RESPONSE_BODY_666 {fake_key}",
        )
        settings = Settings(
            gemini_api_key=fake_key,
            gemini_model="gemini-helium",
            gemini_max_retries=0,
        )
        interaction_result = SimpleNamespace(
            status="completed",
            output_text=raw_output,
            usage=SimpleNamespace(
                total_input_tokens=f"leak-{fake_key}",
                total_output_tokens=True,
                total_thought_tokens=-10,
                total_tokens=250,
            ),
        )
        client = _SequenceClient(
            model_outcomes=[SimpleNamespace(name="models/gemini-helium")],
            interaction_outcomes=[interaction_result],
        )
        provider = GeminiResearchProvider(settings=settings, client_factory=lambda _k: client)

        with self.assertLogs("app.services.gemini_client", level="INFO") as log_ctx:
            ResearchAgent(provider=provider).research(private_question, context=private_context)

        all_log_text = "\n".join(
            f"{rec.getMessage()} {rec.exc_text or ''}" for rec in log_ctx.records
        )
        for forbidden in (
            fake_key,
            fake_jwt,
            "Bearer ",
            "PRIVATE_QUESTION_999",
            "PRIVATE_CONTEXT_888",
            "RAW_RESPONSE_TITLE_777",
            "RAW_RESPONSE_BODY_666",
            "input_tokens=",
            "output_tokens=",
            "thought_tokens=",
        ):
            self.assertNotIn(forbidden, all_log_text)
        self.assertIn("total_tokens=250", all_log_text)
        for rec in log_ctx.records:
            self.assertIsNone(rec.exc_info)


if __name__ == "__main__":
    unittest.main()
