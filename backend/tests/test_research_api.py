"""Integration tests for FastAPI /research endpoint alongside /health and /plan."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agents import (  # noqa: E402
    GeminiRateLimitError,
    MissingSearchAPIKeyError,
    ModelUnavailableError,
    ResearchAgent,
    ResearchGenerationError,
    ResearchReport,
    ResearchSection,
    ResearchSource,
    SearchTimeoutError,
    WebSearchError,
)
from app.api.dependencies import enforce_ai_rate_limit, get_current_user  # noqa: E402
from app.api.research import ResearchRequest, get_research_agent, run_research  # noqa: E402
from app.core import AuthenticatedUser, RateLimitDecision  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.db import reset_database_cache  # noqa: E402
from app.main import app  # noqa: E402


def _get_free_port() -> int:
    """Ask the OS for an available localhost TCP port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class _MockResearchProvider:
    def generate_research(self, question: str, context: str = "") -> ResearchReport:
        return ResearchReport(
            question=question,
            title="Overview of Neural Networks",
            request_summary="Summarizes how artificial neural networks process inputs and learn.",
            sections=[
                ResearchSection(
                    heading="Core Architecture",
                    key_points=[
                        "Composed of input, hidden, and output layers.",
                        "Each connection carries a learnable weight.",
                    ],
                )
            ],
            conclusion="Neural networks learn patterns by adjusting weights from training examples.",
            mode="gemini",
            model="gemini-4-hydrogen",
        )


class _UnavailableModelProvider:
    def generate_research(self, question: str, context: str = "") -> ResearchReport:
        raise ModelUnavailableError("Configured model was not found.")


class _FailingResearchProvider:
    def generate_research(self, question: str, context: str = "") -> ResearchReport:
        raise ResearchGenerationError("Upstream Gemini failure.")


class _RateLimitedProvider:
    def generate_research(self, question: str, context: str = "") -> ResearchReport:
        del question, context
        raise GeminiRateLimitError(
            "Gemini API quota or rate limit exceeded for model 'gemini-4-hydrogen'."
        )


class _FakeSearchProvider:
    def search(self, query: str, max_results: int | None = None) -> list[ResearchSource]:
        del query, max_results
        return [
            ResearchSource(
                title="OpenStax Biology",
                url="https://openstax.org/books/biology-2e/pages/8-1-overview-of-photosynthesis",
                description="Overview of light-dependent reactions and Calvin cycle.",
                provider="tavily",
            )
        ]


class _FailingSearchProvider:
    def __init__(self, exc: Exception) -> None:
        self._exc = exc

    def search(self, query: str, max_results: int | None = None) -> list[ResearchSource]:
        del query, max_results
        raise self._exc


class TestResearchAPIEndpoints(unittest.TestCase):
    """Tests for POST /research and backward compatibility of /health and /plan."""

    port: int
    base_url: str
    proc: subprocess.Popen[bytes]
    opener: urllib.request.OpenerDirector
    jwks_server: ThreadingHTTPServer
    jwks_thread: threading.Thread
    tmpdir: tempfile.TemporaryDirectory[str]
    auth_token: str

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmpdir = tempfile.TemporaryDirectory()
        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        public_jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key()))
        public_jwk["kid"] = "research-test-key"
        public_jwk["use"] = "sig"
        public_jwk["alg"] = "RS256"
        jwks_payload = json.dumps({"keys": [public_jwk]}).encode("utf-8")

        class _JWKSHandler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(jwks_payload)

            def log_message(self, format: str, *args: object) -> None:  # noqa: A003
                del format, args

        cls.jwks_server = ThreadingHTTPServer(("127.0.0.1", 0), _JWKSHandler)
        cls.jwks_thread = threading.Thread(target=cls.jwks_server.serve_forever, daemon=True)
        cls.jwks_thread.start()
        issuer = f"http://127.0.0.1:{cls.jwks_server.server_port}"
        now = int(time.time())
        cls.auth_token = jwt.encode(
            {"sub": "user_research_http", "iss": issuer, "iat": now, "exp": now + 300},
            private_key,
            algorithm="RS256",
            headers={"kid": "research-test-key"},
        )

        cls.port = _get_free_port()
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        clean_env = os.environ.copy()
        clean_env["APP_ENV"] = "development"
        clean_env["RATE_LIMIT_ALLOW_DEV_PASSTHROUGH"] = "true"
        clean_env["CLERK_ISSUER"] = issuer
        clean_env["CLERK_JWKS_URL"] = f"{issuer}/.well-known/jwks.json"
        clean_env["DATABASE_URL"] = f"sqlite:///{(Path(cls.tmpdir.name) / 'research_sub.db').as_posix()}"
        clean_env["GEMINI_API_KEY"] = ""
        clean_env["TAVILY_API_KEY"] = ""

        cls.proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(cls.port),
            ],
            cwd=str(BACKEND_DIR),
            env=clean_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        for _ in range(40):
            if cls.proc.poll() is not None:
                raise RuntimeError(f"Uvicorn exited early with code {cls.proc.returncode}")
            try:
                with cls.opener.open(f"{cls.base_url}/health", timeout=1) as resp:
                    if resp.status == 200:
                        return
            except Exception:
                time.sleep(0.25)

        cls.tearDownClass()
        raise RuntimeError("Timed out waiting for Uvicorn test server to start.")

    @classmethod
    def tearDownClass(cls) -> None:
        if getattr(cls, "proc", None) and cls.proc.poll() is None:
            cls.proc.terminate()
            try:
                cls.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                cls.proc.kill()
                cls.proc.wait(timeout=5)
        if getattr(cls, "jwks_server", None):
            cls.jwks_server.shutdown()
            cls.jwks_server.server_close()
        if getattr(cls, "tmpdir", None):
            cls.tmpdir.cleanup()

    def _post_json(
        self,
        path: str,
        payload: dict[str, object],
        *,
        authenticated: bool = True,
    ) -> tuple[int, dict[str, object]]:
        data = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if authenticated:
            headers["Authorization"] = f"Bearer {self.auth_token}"
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=data,
            headers=headers,
            method="POST",
        )
        try:
            with self.opener.open(req, timeout=3) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))

    def test_existing_health_and_plan_routes_remain_working(self) -> None:
        with self.opener.open(f"{self.base_url}/health", timeout=3) as resp:
            self.assertEqual(resp.status, 200)
            health = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(health["status"], "ok")

        status_code, plan = self._post_json("/plan", {"question": "Explain neural networks"})
        self.assertEqual(status_code, 200)
        self.assertEqual(plan["primary_agent"], "research")

    def test_openapi_lists_health_plan_and_research(self) -> None:
        with self.opener.open(f"{self.base_url}/openapi.json", timeout=3) as resp:
            self.assertEqual(resp.status, 200)
            spec = json.loads(resp.read().decode("utf-8"))
        self.assertIn("/health", spec["paths"])
        self.assertIn("/plan", spec["paths"])
        self.assertIn("/research", spec["paths"])

    def test_research_endpoint_returns_503_when_api_key_missing(self) -> None:
        status_code, body = self._post_json(
            "/research",
            {"question": "How does photosynthesis work?"},
        )
        self.assertEqual(status_code, 503)
        self.assertIn("GEMINI_API_KEY", str(body["detail"]))

    def test_research_endpoint_returns_400_for_blank_question(self) -> None:
        status_code, body = self._post_json("/research", {"question": "   "})
        self.assertEqual(status_code, 400)
        self.assertIn("detail", body)

    def test_research_endpoint_returns_422_for_missing_question(self) -> None:
        status_code, body = self._post_json("/research", {})
        self.assertEqual(status_code, 422)
        self.assertIn("detail", body)

    def test_research_route_returns_structured_report_with_mocked_provider(self) -> None:
        mocked_agent = ResearchAgent(provider=_MockResearchProvider())
        test_user = AuthenticatedUser(user_id="user_research_unit")
        allow_rate = RateLimitDecision(
            allowed=True,
            limit=10,
            remaining=9,
            reset_timestamp=9999999999.0,
            retry_after_seconds=0,
            bypassed_in_dev=True,
        )
        response = run_research(
            ResearchRequest(question="What are neural networks?"),
            current_user=test_user,
            _rate_limit=allow_rate,
            agent=mocked_agent,
        )
        self.assertEqual(response.title, "Overview of Neural Networks")
        self.assertEqual(len(response.sections), 1)
        self.assertEqual(response.sections[0].heading, "Core Architecture")
        self.assertTrue(response.conclusion)
        self.assertEqual(response.mode, "gemini")
        self.assertEqual(response.model, "gemini-4-hydrogen")

    def test_research_route_maps_model_unavailable_to_503_and_generation_error_to_502(self) -> None:
        test_user = AuthenticatedUser(user_id="user_research_unit")
        allow_rate = RateLimitDecision(
            allowed=True,
            limit=10,
            remaining=9,
            reset_timestamp=9999999999.0,
            retry_after_seconds=0,
            bypassed_in_dev=True,
        )
        unavailable_agent = ResearchAgent(provider=_UnavailableModelProvider())
        with self.assertRaises(HTTPException) as ctx_503:
            run_research(
                ResearchRequest(question="Explain TCP/IP"),
                current_user=test_user,
                _rate_limit=allow_rate,
                agent=unavailable_agent,
            )
        self.assertEqual(ctx_503.exception.status_code, 503)

        failing_agent = ResearchAgent(provider=_FailingResearchProvider())
        with self.assertRaises(HTTPException) as ctx_502:
            run_research(
                ResearchRequest(question="Explain TCP/IP"),
                current_user=test_user,
                _rate_limit=allow_rate,
                agent=failing_agent,
            )
        self.assertEqual(ctx_502.exception.status_code, 502)

        rate_agent = ResearchAgent(provider=_RateLimitedProvider())
        with self.assertRaises(HTTPException) as ctx_429:
            run_research(
                ResearchRequest(question="Explain TCP/IP"),
                current_user=test_user,
                _rate_limit=allow_rate,
                agent=rate_agent,
            )
        self.assertEqual(ctx_429.exception.status_code, 429)
        self.assertIn("quota", str(ctx_429.exception.detail).lower())

    def test_research_http_validation_web_search_persistence_and_error_codes(self) -> None:
        tmpdir = tempfile.TemporaryDirectory()
        db_path = Path(tmpdir.name) / "research_api_test.db"
        db_url = f"sqlite:///{db_path.as_posix()}"

        try:
            with patch.dict(os.environ, {"DATABASE_URL": db_url}):
                reset_database_cache()
                app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
                    user_id="user_research_http"
                )
                app.dependency_overrides[enforce_ai_rate_limit] = lambda: RateLimitDecision(
                    allowed=True,
                    limit=10,
                    remaining=9,
                    reset_timestamp=9999999999.0,
                    retry_after_seconds=0,
                    bypassed_in_dev=True,
                )
                with TestClient(app) as client:
                    # Validation checks: out-of-range max_search_results -> 422, missing question -> 422
                    self.assertEqual(
                        client.post(
                            "/research",
                            json={"question": "Explain Photosynthesis", "max_search_results": 0},
                        ).status_code,
                        422,
                    )
                    self.assertEqual(client.post("/research", json={}).status_code, 422)

                    # 1. Valid request with context=null, web search enabled, and history persistence
                    agent_web = ResearchAgent(
                        provider=_MockResearchProvider(),
                        search_provider=_FakeSearchProvider(),
                    )
                    app.dependency_overrides[get_research_agent] = lambda: agent_web
                    resp_web = client.post(
                        "/research",
                        json={
                            "question": "How does photosynthesis work?",
                            "context": None,
                            "use_web_search": True,
                            "max_search_results": 3,
                            "save_to_history": True,
                        },
                    )
                    self.assertEqual(resp_web.status_code, 200)
                    web_data = resp_web.json()
                    self.assertEqual(web_data["title"], "Overview of Neural Networks")
                    self.assertTrue(web_data["web_search_used"])
                    self.assertEqual(web_data["knowledge_basis"], "web_search_and_gemini")
                    self.assertEqual(len(web_data["sources"]), 1)
                    self.assertEqual(
                        web_data["sources"][0]["url"],
                        "https://openstax.org/books/biology-2e/pages/8-1-overview-of-photosynthesis",
                    )
                    self.assertTrue(web_data["saved_to_history"])
                    self.assertIsNotNone(web_data["research_id"])
                    hist = client.get(f"/history/{web_data['research_id']}")
                    self.assertEqual(hist.status_code, 200)

                    # 2. Valid request with web search explicitly disabled
                    resp_no_web = client.post(
                        "/research",
                        json={
                            "question": "Explain neural networks",
                            "use_web_search": False,
                            "save_to_history": False,
                        },
                    )
                    self.assertEqual(resp_no_web.status_code, 200)
                    self.assertFalse(resp_no_web.json()["web_search_used"])
                    self.assertEqual(resp_no_web.json()["sources"], [])
                    self.assertFalse(resp_no_web.json()["saved_to_history"])

                    # 3. Gemini 429 rate limit maps cleanly to HTTP 429
                    app.dependency_overrides[get_research_agent] = lambda: ResearchAgent(
                        provider=_RateLimitedProvider()
                    )
                    resp_429 = client.post("/research", json={"question": "Explain neural networks"})
                    self.assertEqual(resp_429.status_code, 429)
                    self.assertIn("gemini-4-hydrogen", resp_429.json()["detail"])

                    # 4. Tavily failure mappings -> 503, 504, 502
                    for err, expected_status in (
                        (MissingSearchAPIKeyError("TAVILY_API_KEY missing"), 503),
                        (SearchTimeoutError("Search timed out after 15s"), 504),
                        (WebSearchError("Search upstream 403"), 502),
                    ):
                        app.dependency_overrides[get_research_agent] = lambda e=err: ResearchAgent(
                            provider=_MockResearchProvider(),
                            search_provider=_FailingSearchProvider(e),
                            settings=Settings(gemini_api_key="fake-key"),
                        )
                        fail_resp = client.post(
                            "/research",
                            json={"question": "Explain photosynthesis", "use_web_search": True},
                        )
                        self.assertEqual(fail_resp.status_code, expected_status)
        finally:
            app.dependency_overrides.clear()
            reset_database_cache()
            tmpdir.cleanup()

    def test_services_package_imports_cleanly_without_circular_import(self) -> None:
        proc = subprocess.run(
            [
                sys.executable,
                "-c",
                "import app.services; from app.services import GeminiResearchProvider, TavilySearchProvider; print('OK')",
            ],
            cwd=str(BACKEND_DIR),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
