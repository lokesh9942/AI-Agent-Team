"""Integration tests for POST /workflow and backward compatibility of existing endpoints."""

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
    MultiAgentOrchestrator,
    ResearchAgent,
    ResearchReport,
    ResearchSection,
)
from app.api.workflow import WorkflowRequest, run_multi_agent_workflow  # noqa: E402


def _get_free_port() -> int:
    """Ask the OS for an available localhost TCP port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class _MockResearchProvider:
    def generate_research(self, question: str, context: str = "") -> ResearchReport:
        return ResearchReport(
            question=question,
            title="Understanding Photosynthesis",
            request_summary="Explains how plants convert light energy into chemical energy inside glucose.",
            sections=[
                ResearchSection(
                    heading="Light-Dependent Reactions",
                    key_points=[
                        "Occur inside chloroplast thylakoid membranes using sunlight.",
                        "Produce ATP and NADPH while releasing oxygen from water.",
                    ],
                ),
                ResearchSection(
                    heading="The Calvin Cycle",
                    key_points=[
                        "Uses ATP and NADPH in the stroma to fix carbon dioxide.",
                        "Builds glucose molecules for long-term energy storage.",
                    ],
                ),
            ],
            conclusion="Photosynthesis converts solar energy into usable chemical energy stored in glucose.",
            mode="gemini",
            model="gemini-4-hydrogen",
        )


class TestWorkflowAPIEndpoints(unittest.TestCase):
    """End-to-end tests for /workflow while preserving /, /health, /plan, and /research."""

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

    def test_all_existing_endpoints_and_openapi_remain_intact(self) -> None:
        with self.opener.open(f"{self.base_url}/", timeout=3) as resp:
            self.assertEqual(resp.status, 200)

        with self.opener.open(f"{self.base_url}/health", timeout=3) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(json.loads(resp.read().decode("utf-8"))["status"], "ok")

        plan_status, plan_body = self._post_json("/plan", {"question": "Explain HTTP"})
        self.assertEqual(plan_status, 200)
        self.assertEqual(plan_body["primary_agent"], "research")

        research_status, _ = self._post_json("/research", {"question": "Explain HTTP"})
        self.assertEqual(research_status, 503)

        with self.opener.open(f"{self.base_url}/openapi.json", timeout=3) as resp:
            spec = json.loads(resp.read().decode("utf-8"))
        for route in ("/", "/health", "/plan", "/research", "/workflow"):
            self.assertIn(route, spec["paths"])

    def test_workflow_endpoint_returns_structured_failure_without_api_key(self) -> None:
        status_code, body = self._post_json(
            "/workflow",
            {"question": "How does photosynthesis work?"},
        )
        self.assertEqual(status_code, 200)
        self.assertEqual(body["execution_status"], "failed")
        self.assertEqual(body["error_stage"], "research")
        self.assertEqual(body["error_code"], "missing_api_key")
        self.assertIsNotNone(body["team_plan"])
        self.assertIsNone(body["research_report"])
        self.assertIsNone(body["final_output"])
        stages = body["stages"]
        self.assertEqual(len(stages), 4)  # type: ignore[arg-type]
        self.assertEqual(stages[0]["status"], "completed")  # type: ignore[index]
        self.assertEqual(stages[1]["status"], "failed")  # type: ignore[index]
        self.assertEqual(stages[2]["status"], "skipped")  # type: ignore[index]
        self.assertEqual(stages[3]["status"], "skipped")  # type: ignore[index]

    def test_workflow_endpoint_validates_bad_question_and_invalid_max_revisions(self) -> None:
        blank_status, _ = self._post_json("/workflow", {"question": "   "})
        self.assertEqual(blank_status, 400)

        missing_status, _ = self._post_json("/workflow", {})
        self.assertEqual(missing_status, 422)

        loop_limit_status, _ = self._post_json(
            "/workflow",
            {"question": "Explain photosynthesis", "max_revisions": 50},
        )
        self.assertEqual(loop_limit_status, 422)

    def test_workflow_route_returns_complete_results_with_mocked_orchestrator(self) -> None:
        orchestrator = MultiAgentOrchestrator(
            research_agent=ResearchAgent(provider=_MockResearchProvider())
        )
        response = run_multi_agent_workflow(
            WorkflowRequest(
                question="How does photosynthesis convert sunlight into chemical energy?",
                writing_style="detailed",
                auto_revise=True,
                max_revisions=1,
            ),
            orchestrator=orchestrator,
        )

        self.assertEqual(response.execution_status, "completed")
        self.assertIsNone(response.error)
        self.assertEqual(len(response.stages), 4)
        self.assertTrue(all(stage.status.value == "completed" for stage in response.stages))
        self.assertIsNotNone(response.team_plan)
        self.assertIsNotNone(response.research_report)
        self.assertIsNotNone(response.study_notes)
        self.assertIsNotNone(response.review_report)
        self.assertIsNotNone(response.final_output)
        assert response.final_output is not None
        self.assertGreaterEqual(response.final_output.quality_score or 0, 90)
        self.assertFalse(response.final_output.factual_accuracy_verified)
        self.assertTrue(response.final_output.ready_for_study)

    def test_workflow_route_raises_400_on_blank_question_in_process(self) -> None:
        orchestrator = MultiAgentOrchestrator(
            research_agent=ResearchAgent(provider=_MockResearchProvider())
        )
        with self.assertRaises(HTTPException) as ctx:
            run_multi_agent_workflow(WorkflowRequest(question="  "), orchestrator=orchestrator)
        self.assertEqual(ctx.exception.status_code, 400)


if __name__ == "__main__":
    unittest.main()
