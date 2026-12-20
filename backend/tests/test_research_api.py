"""Integration tests for FastAPI /research endpoint alongside /health and /plan."""

import json
import os
import socket
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi import HTTPException  # noqa: E402

from app.agents import (  # noqa: E402
    ModelUnavailableError,
    ResearchAgent,
    ResearchGenerationError,
    ResearchReport,
    ResearchSection,
)
from app.api.research import ResearchRequest, run_research  # noqa: E402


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


class TestResearchAPIEndpoints(unittest.TestCase):
    """Tests for POST /research and backward compatibility of /health and /plan."""

    port: int
    base_url: str
    proc: subprocess.Popen[bytes]
    opener: urllib.request.OpenerDirector

    @classmethod
    def setUpClass(cls) -> None:
        cls.port = _get_free_port()
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        clean_env = os.environ.copy()
        clean_env.pop("GEMINI_API_KEY", None)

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

    def _post_json(self, path: str, payload: dict[str, object]) -> tuple[int, dict[str, object]]:
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=data,
            headers={"Content-Type": "application/json"},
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
        response = run_research(
            ResearchRequest(question="What are neural networks?"),
            agent=mocked_agent,
        )
        self.assertEqual(response.title, "Overview of Neural Networks")
        self.assertEqual(len(response.sections), 1)
        self.assertEqual(response.sections[0].heading, "Core Architecture")
        self.assertTrue(response.conclusion)
        self.assertEqual(response.mode, "gemini")
        self.assertEqual(response.model, "gemini-4-hydrogen")

    def test_research_route_maps_model_unavailable_to_503_and_generation_error_to_502(self) -> None:
        unavailable_agent = ResearchAgent(provider=_UnavailableModelProvider())
        with self.assertRaises(HTTPException) as ctx_503:
            run_research(ResearchRequest(question="Explain TCP/IP"), agent=unavailable_agent)
        self.assertEqual(ctx_503.exception.status_code, 503)

        failing_agent = ResearchAgent(provider=_FailingResearchProvider())
        with self.assertRaises(HTTPException) as ctx_502:
            run_research(ResearchRequest(question="Explain TCP/IP"), agent=failing_agent)
        self.assertEqual(ctx_502.exception.status_code, 502)


if __name__ == "__main__":
    unittest.main()
