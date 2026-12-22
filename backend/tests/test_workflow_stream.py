"""Tests for POST /workflow/stream real-time stage progress events (Day 12)."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agents import (  # noqa: E402
    MultiAgentOrchestrator,
    ResearchAgent,
    ResearchReport,
    ResearchSection,
    StudyNotes,
    StudySection,
    WriterAgent,
    WritingStyle,
)
from app.api.dependencies import get_history_repository  # noqa: E402
from app.api.workflow import get_orchestrator  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.db import DatabaseError, reset_database_cache  # noqa: E402
from app.main import app  # noqa: E402


def _parse_sse_events(raw_body: str) -> list[dict[str, object]]:
    events: list[dict[str, object]] = []
    for block in raw_body.split("\n\n"):
        cleaned = block.strip()
        if not cleaned:
            continue
        data_lines = [line[5:].strip() for line in cleaned.splitlines() if line.startswith("data:")]
        if data_lines:
            events.append(json.loads("\n".join(data_lines)))
    return events


class _MockResearchProvider:
    def generate_research(self, question: str, context: str = "") -> ResearchReport:
        del context
        return ResearchReport(
            question=question,
            title="Understanding SQLite Transactions",
            request_summary="Explains ACID transactions and commit behavior in SQLite.",
            sections=[
                ResearchSection(
                    heading="ACID Properties",
                    key_points=[
                        "Transactions group multiple statements into an atomic unit.",
                        "Changes roll back automatically if any operation fails before COMMIT.",
                    ],
                ),
                ResearchSection(
                    heading="Locking & Concurrency",
                    key_points=[
                        "SQLite uses file-level locks or WAL mode for concurrent reads.",
                    ],
                ),
            ],
            conclusion="SQLite transactions keep persisted state consistent even during errors.",
            mode="mock_gemini",
            model="mock-gemini-model",
        )


class _ReviseOnceWriterProvider:
    """Produces weak notes first so the bounded revision loop runs once cleanly."""

    def __init__(self) -> None:
        self.calls = 0

    def generate_study_notes(
        self,
        report: ResearchReport,
        style: WritingStyle = WritingStyle.DETAILED,
        instructions: str = "",
    ) -> StudyNotes:
        self.calls += 1
        if self.calls == 1:
            return StudyNotes(
                question=report.question,
                title="Short Note",
                style=style,
                overview="Too brief.",
                sections=[
                    StudySection(
                        heading="Misc",
                        summary="Too brief.",
                        key_points=["Too brief"],
                        detailed_explanation="",
                    )
                ],
                takeaways=[],
                conclusion="Done.",
                markdown="# Short Note\n\nToo brief.",
                mode="mock_weak",
            )
        from app.agents.writer_agent import LocalWriterProvider

        return LocalWriterProvider().generate_study_notes(report, style=style, instructions=instructions)


class _FailingPersistRepo:
    def get_conversation(self, conversation_id: str) -> None:
        del conversation_id
        return None

    def persist_interaction(self, **_kwargs) -> None:  # type: ignore[no-untyped-def]
        raise DatabaseError("Simulated DB failure during workflow stream save.")


class TestWorkflowStreamingAPI(unittest.TestCase):
    """Verify real stage streaming over POST /workflow/stream without breaking /workflow."""

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "stream_test.db"
        self.db_url = f"sqlite:///{self.db_path.as_posix()}"
        self._env_patch = patch.dict(os.environ, {"DATABASE_URL": self.db_url})
        self._env_patch.start()
        reset_database_cache()

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        reset_database_cache()
        self._env_patch.stop()
        self._tmpdir.cleanup()

    def test_streams_real_stage_lifecycle_and_persists_full_workflow(self) -> None:
        app.dependency_overrides[get_orchestrator] = lambda: MultiAgentOrchestrator(
            research_agent=ResearchAgent(provider=_MockResearchProvider())
        )

        with TestClient(app) as client:
            preflight = client.options(
                "/workflow/stream",
                headers={
                    "Origin": "http://127.0.0.1:5173",
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "Content-Type",
                },
            )
            self.assertEqual(preflight.status_code, 200)
            self.assertEqual(
                preflight.headers.get("access-control-allow-origin"),
                "http://127.0.0.1:5173",
            )

            conv = client.post("/conversations", json={"title": "Streaming Workflow Session"})
            self.assertEqual(conv.status_code, 201)
            conv_id = conv.json()["id"]

            resp = client.post(
                "/workflow/stream",
                headers={"Origin": "http://127.0.0.1:5173"},
                json={
                    "question": "Explain SQLite transactions thoroughly",
                    "use_web_search": False,
                    "save_to_history": True,
                    "conversation_id": conv_id,
                },
            )
            self.assertEqual(resp.status_code, 200)
            self.assertIn("text/event-stream", resp.headers.get("content-type", ""))
            self.assertEqual(
                resp.headers.get("access-control-allow-origin"),
                "http://127.0.0.1:5173",
            )

            events = _parse_sse_events(resp.text)
            stage_transitions = [
                (evt["stage"], evt["status"])
                for evt in events
                if evt.get("type") == "stage"
            ]
            self.assertEqual(
                stage_transitions,
                [
                    ("team_manager", "running"),
                    ("team_manager", "completed"),
                    ("research", "running"),
                    ("research", "completed"),
                    ("writer", "running"),
                    ("writer", "completed"),
                    ("reviewer", "running"),
                    ("reviewer", "completed"),
                ],
            )
            self.assertTrue(any(evt.get("type") == "plan" for evt in events))
            result_events = [evt for evt in events if evt.get("type") == "result"]
            self.assertEqual(len(result_events), 1)
            payload = result_events[0]["payload"]
            assert isinstance(payload, dict)
            self.assertEqual(payload["execution_status"], "completed")
            self.assertEqual(payload["workflow_type"], "full_multi_agent")
            self.assertTrue(payload["saved_to_history"])
            self.assertIsNotNone(payload["research_id"])
            self.assertEqual(payload["conversation_id"], conv_id)

            conv_detail = client.get(f"/conversations/{conv_id}").json()
            self.assertEqual(len(conv_detail["messages"]), 2)
            self.assertEqual(conv_detail["messages"][1]["research_id"], payload["research_id"])

    def test_research_only_stream_marks_unselected_specialists_without_running(self) -> None:
        app.dependency_overrides[get_orchestrator] = lambda: MultiAgentOrchestrator(
            research_agent=ResearchAgent(provider=_MockResearchProvider())
        )

        with TestClient(app) as client:
            resp = client.post(
                "/workflow/stream",
                json={
                    "question": "Find facts about SQLite transactions",
                    "workflow_type": "research_only",
                    "save_to_history": False,
                },
            )
            self.assertEqual(resp.status_code, 200)
            events = _parse_sse_events(resp.text)

            stage_events = [evt for evt in events if evt.get("type") == "stage"]
            self.assertEqual(
                [(evt["stage"], evt["status"]) for evt in stage_events],
                [
                    ("team_manager", "running"),
                    ("team_manager", "completed"),
                    ("research", "running"),
                    ("research", "completed"),
                ],
            )

            plan_evt = next(evt for evt in events if evt.get("type") == "plan")
            planned_map = {item["stage"]: item for item in plan_evt["stages"]}  # type: ignore[index]
            self.assertEqual(planned_map["writer"]["status"], "not_selected")
            self.assertEqual(planned_map["reviewer"]["status"], "not_selected")

            final_payload = next(evt["payload"] for evt in events if evt.get("type") == "result")
            assert isinstance(final_payload, dict)
            self.assertEqual(final_payload["workflow_type"], "research_only")
            self.assertIsNone(final_payload["study_notes"])
            self.assertIsNone(final_payload["review_report"])

    def test_stream_reports_revision_loop_and_missing_key_failure_honestly(self) -> None:
        app.dependency_overrides[get_orchestrator] = lambda: MultiAgentOrchestrator(
            research_agent=ResearchAgent(provider=_MockResearchProvider()),
            writer_agent=WriterAgent(provider=_ReviseOnceWriterProvider()),
        )

        with TestClient(app) as client:
            revision_resp = client.post(
                "/workflow/stream",
                json={
                    "question": "Explain SQLite transactions thoroughly",
                    "auto_revise": True,
                    "max_revisions": 1,
                    "save_to_history": False,
                },
            )
            self.assertEqual(revision_resp.status_code, 200)
            rev_events = _parse_sse_events(revision_resp.text)
            writer_runs = [
                evt
                for evt in rev_events
                if evt.get("type") == "stage" and evt.get("stage") == "writer" and evt.get("status") == "running"
            ]
            self.assertEqual(len(writer_runs), 2)
            self.assertEqual(writer_runs[1]["attempts"], 2)

            app.dependency_overrides[get_orchestrator] = lambda: MultiAgentOrchestrator(
                research_agent=ResearchAgent(settings=Settings(gemini_api_key=None))
            )
            fail_resp = client.post(
                "/workflow/stream",
                json={
                    "question": "Explain SQLite transactions",
                    "save_to_history": False,
                },
            )
            self.assertEqual(fail_resp.status_code, 200)
            fail_events = _parse_sse_events(fail_resp.text)
            self.assertIn(
                ("research", "failed"),
                [(evt["stage"], evt["status"]) for evt in fail_events if evt.get("type") == "stage"],
            )
            fail_payload = next(evt["payload"] for evt in fail_events if evt.get("type") == "result")
            assert isinstance(fail_payload, dict)
            self.assertEqual(fail_payload["execution_status"], "failed")
            self.assertEqual(fail_payload["error_stage"], "research")
            self.assertEqual(fail_payload["error_code"], "missing_api_key")

    def test_stream_validates_bad_inputs_and_surfaces_db_errors(self) -> None:
        app.dependency_overrides[get_orchestrator] = lambda: MultiAgentOrchestrator(
            research_agent=ResearchAgent(provider=_MockResearchProvider())
        )

        with TestClient(app) as client:
            blank = client.post("/workflow/stream", json={"question": "   "})
            self.assertEqual(blank.status_code, 400)

            missing_conv = client.post(
                "/workflow/stream",
                json={
                    "question": "Explain SQLite",
                    "conversation_id": "00000000-0000-4000-8000-000000000001",
                },
            )
            self.assertEqual(missing_conv.status_code, 404)

            app.dependency_overrides[get_history_repository] = lambda: _FailingPersistRepo()
            db_fail = client.post(
                "/workflow/stream",
                json={
                    "question": "Explain SQLite",
                    "save_to_history": True,
                },
            )
            self.assertEqual(db_fail.status_code, 200)
            events = _parse_sse_events(db_fail.text)
            self.assertFalse(any(evt.get("type") == "result" for evt in events))
            err_evt = next(evt for evt in events if evt.get("type") == "error")
            self.assertEqual(err_evt["status_code"], 500)


if __name__ == "__main__":
    unittest.main()
