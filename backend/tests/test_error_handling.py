"""Tests for safe global exception handling, CORS on 500 responses, and sanitized logs."""

import asyncio
import json
import logging
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agents import (  # noqa: E402
    GeminiRateLimitError,
    MissingAPIKeyError,
    ResearchGenerationError,
    SearchTimeoutError,
)
from app.api.dependencies import enforce_ai_rate_limit, get_current_user  # noqa: E402
from app.api.plan import get_team_manager  # noqa: E402
from app.api.research import get_research_agent  # noqa: E402
from app.api.workflow import get_orchestrator  # noqa: E402
from app.core import AuthenticatedUser, RateLimitDecision  # noqa: E402
from app.db import reset_database_cache  # noqa: E402
from app.main import (  # noqa: E402
    SafeErrorMiddleware,
    _INTERNAL_ERROR_DETAIL,
    _QUIET_HTTP_CLIENT_LOGGERS,
    _configure_logging,
    app,
    outer_exception_handler,
)


def _dummy_rate_limit() -> RateLimitDecision:
    return RateLimitDecision(
        allowed=True,
        limit=10,
        remaining=9,
        reset_timestamp=9999999999.0,
        retry_after_seconds=0,
        bypassed_in_dev=True,
    )


def _build_cors_test_app() -> FastAPI:
    test_app = FastAPI()
    test_app.add_middleware(SafeErrorMiddleware)
    test_app.add_middleware(
        CORSMiddleware,
        allow_origins=["https://ai-agent-team-five.vercel.app"],
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization"],
    )
    test_app.add_exception_handler(Exception, outer_exception_handler)

    @test_app.post("/boom")
    def boom() -> dict[str, str]:
        raise RuntimeError(
            "SELECT * FROM users password=SUPER_SECRET_123 Bearer eyJ.fake.jwt AIzaSyFakeKey999999"
        )

    @test_app.get("/items/{item_id}")
    def boom_item(item_id: str) -> dict[str, str]:
        del item_id
        raise RuntimeError("RAW_EXCEPTION_SECRET_MARKER")

    return test_app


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


class TestSafeGlobalExceptionHandling(unittest.TestCase):
    """Verify safe JSON 500 responses, CORS preservation, and allowlisted error logging."""

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        db_path = Path(self._tmpdir.name) / "error_handling_test.db"
        self._env_patch = patch.dict(os.environ, {"DATABASE_URL": f"sqlite:///{db_path.as_posix()}"})
        self._env_patch.start()
        reset_database_cache()
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
            user_id="user_error_test"
        )
        app.dependency_overrides[enforce_ai_rate_limit] = _dummy_rate_limit

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        reset_database_cache()
        self._env_patch.stop()
        self._tmpdir.cleanup()

    def test_unhandled_errors_across_core_routes_return_safe_json_and_single_log(self) -> None:
        secret_msg = (
            "SQL password=SUPER_SECRET_PW_999 Bearer eyJ.fake.token AIzaSyFakeKey999999 "
            "PRIVATE_BODY_MARKER"
        )

        class _ExplodingManager:
            def create_plan(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
                raise RuntimeError(secret_msg)

        class _ExplodingAgent:
            def research(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
                raise RuntimeError(secret_msg)

        class _ExplodingOrchestrator:
            def run_workflow(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
                raise RuntimeError(secret_msg)

        app.dependency_overrides[get_team_manager] = lambda: _ExplodingManager()
        app.dependency_overrides[get_research_agent] = lambda: _ExplodingAgent()
        app.dependency_overrides[get_orchestrator] = lambda: _ExplodingOrchestrator()

        cases = (
            ("/plan", {"question": "Explain HTTP"}, "/plan"),
            ("/research", {"question": "Explain HTTP"}, "/research"),
            ("/workflow", {"question": "Explain HTTP"}, "/workflow"),
        )
        with TestClient(app) as client:
            for path, payload, expected_template in cases:
                with self.subTest(path=path):
                    with self.assertLogs("app.main", level="ERROR") as log_ctx:
                        resp = client.post(
                            f"{path}?token=QUERY_SECRET_777",
                            json=payload,
                            headers={
                                "Authorization": "Bearer HEADER_JWT_666",
                                "Cookie": "session=COOKIE_SECRET_555",
                            },
                        )

                    self.assertEqual(resp.status_code, 500)
                    self.assertIn("application/json", resp.headers.get("content-type", ""))
                    self.assertEqual(resp.json(), {"detail": _INTERNAL_ERROR_DETAIL})
                    self.assertEqual(len(log_ctx.records), 1)
                    rec = log_ctx.records[0]
                    self.assertIsNone(rec.exc_info)
                    log_text = rec.getMessage()
                    self.assertIn("event=unhandled_exception", log_text)
                    self.assertIn("layer=app", log_text)
                    self.assertIn("exception_type=RuntimeError", log_text)
                    self.assertIn("http_status=500", log_text)
                    self.assertIn("method=POST", log_text)
                    self.assertIn(f"path={expected_template}", log_text)
                    for forbidden in (
                        "SUPER_SECRET_PW_999",
                        "eyJ.fake.token",
                        "AIzaSyFakeKey999999",
                        "PRIVATE_BODY_MARKER",
                        "QUERY_SECRET_777",
                        "HEADER_JWT_666",
                        "COOKIE_SECRET_555",
                        "Traceback",
                        "Explain HTTP",
                    ):
                        self.assertNotIn(forbidden, resp.text)
                        self.assertNotIn(forbidden, log_text)

            # Pre-stream failure on /workflow/stream also produces safe JSON 500 + single log.
            with patch(
                "app.api.workflow._open_stream_repository",
                side_effect=RuntimeError(secret_msg),
            ):
                with self.assertLogs("app.main", level="ERROR") as stream_log:
                    stream_resp = client.post(
                        "/workflow/stream?debug=QUERY_SECRET_888",
                        json={
                            "question": "Explain HTTP",
                            "conversation_id": "00000000-0000-4000-8000-000000000001",
                        },
                    )
            self.assertEqual(stream_resp.status_code, 500)
            self.assertEqual(stream_resp.json(), {"detail": _INTERNAL_ERROR_DETAIL})
            self.assertEqual(len(stream_log.records), 1)
            self.assertIn("path=/workflow/stream", stream_log.records[0].getMessage())
            self.assertNotIn("QUERY_SECRET_888", stream_log.records[0].getMessage())
            self.assertNotIn("SUPER_SECRET_PW_999", stream_log.records[0].getMessage())

    def test_cors_headers_present_only_for_allowed_origin_and_route_template_used(self) -> None:
        cors_app = _build_cors_test_app()
        with TestClient(cors_app) as client:
            allowed = client.post(
                "/boom?secret=DO_NOT_LOG",
                headers={"Origin": "https://ai-agent-team-five.vercel.app"},
            )
            self.assertEqual(allowed.status_code, 500)
            self.assertEqual(allowed.json(), {"detail": _INTERNAL_ERROR_DETAIL})
            self.assertEqual(
                allowed.headers.get("access-control-allow-origin"),
                "https://ai-agent-team-five.vercel.app",
            )

            disallowed = client.post(
                "/boom",
                headers={"Origin": "https://evil.example.com"},
            )
            self.assertEqual(disallowed.status_code, 500)
            self.assertEqual(disallowed.json(), {"detail": _INTERNAL_ERROR_DETAIL})
            self.assertIsNone(disallowed.headers.get("access-control-allow-origin"))

            with self.assertLogs("app.main", level="ERROR") as log_ctx:
                templated = client.get(
                    "/items/SENSITIVE_ID_12345?api_key=QUERY_KEY_999",
                    headers={"Origin": "https://ai-agent-team-five.vercel.app"},
                )
            self.assertEqual(templated.status_code, 500)
            self.assertEqual(
                templated.headers.get("access-control-allow-origin"),
                "https://ai-agent-team-five.vercel.app",
            )
            log_text = log_ctx.records[0].getMessage()
            self.assertIn("path=/items/{item_id}", log_text)
            for forbidden in ("SENSITIVE_ID_12345", "QUERY_KEY_999", "RAW_EXCEPTION_SECRET_MARKER"):
                self.assertNotIn(forbidden, log_text)
                self.assertNotIn(forbidden, templated.text)

    def test_omits_path_when_route_template_unavailable_and_handles_outer_layer_once(self) -> None:
        async def exploding_inner(scope, receive, send):  # type: ignore[no-untyped-def]
            del scope, receive, send
            raise RuntimeError("RAW_ERROR_NO_ROUTE")

        middleware = SafeErrorMiddleware(exploding_inner)
        sent_messages: list[dict[str, object]] = []

        async def capture_send(message):  # type: ignore[no-untyped-def]
            sent_messages.append(message)

        async def dummy_receive():  # type: ignore[no-untyped-def]
            return {"type": "http.request", "body": b"", "more_body": False}

        scope = {
            "type": "http",
            "method": "GET",
            "path": "/raw/secret/id/999",
            "query_string": b"token=RAW_QUERY_TOKEN",
            "headers": [],
        }

        with self.assertLogs("app.main", level="ERROR") as log_ctx:
            asyncio.run(middleware(scope, dummy_receive, capture_send))

        self.assertEqual(len(log_ctx.records), 1)
        msg = log_ctx.records[0].getMessage()
        self.assertIn("event=unhandled_exception", msg)
        self.assertIn("layer=app", msg)
        self.assertIn("method=GET", msg)
        self.assertIn("exception_type=RuntimeError", msg)
        self.assertNotIn("path=", msg)
        for forbidden in ("/raw/secret/id/999", "RAW_QUERY_TOKEN", "RAW_ERROR_NO_ROUTE"):
            self.assertNotIn(forbidden, msg)
        self.assertEqual(sent_messages[0]["status"], 500)
        self.assertEqual(
            json.loads(sent_messages[1]["body"].decode("utf-8")),  # type: ignore[union-attr]
            {"detail": _INTERNAL_ERROR_DETAIL},
        )

        # Outer middleware failure (outside SafeErrorMiddleware) returns safe JSON 500 & logs once.
        outer_app = FastAPI()
        outer_app.add_exception_handler(Exception, outer_exception_handler)

        class _OuterBoomMiddleware:
            def __init__(self, inner):  # type: ignore[no-untyped-def]
                self.inner = inner

            async def __call__(self, s, r, snd):  # type: ignore[no-untyped-def]
                if s["type"] != "http":
                    await self.inner(s, r, snd)
                    return
                raise RuntimeError("OUTER_SECRET_BOOM")

        outer_app.add_middleware(_OuterBoomMiddleware)

        with TestClient(outer_app, raise_server_exceptions=False) as client:
            with self.assertLogs("app.main", level="ERROR") as outer_logs:
                resp = client.get("/unmatched/raw/42?secret=OUTER_Q")
        self.assertEqual(resp.status_code, 500)
        self.assertEqual(resp.json(), {"detail": _INTERNAL_ERROR_DETAIL})
        self.assertEqual(len(outer_logs.records), 1)
        outer_msg = outer_logs.records[0].getMessage()
        self.assertIn("layer=outer", outer_msg)
        self.assertNotIn("path=", outer_msg)
        for forbidden in ("OUTER_SECRET_BOOM", "/unmatched/raw/42", "OUTER_Q"):
            self.assertNotIn(forbidden, outer_msg)
            self.assertNotIn(forbidden, resp.text)

    def test_response_started_reraises_without_duplicate_headers_or_duplicate_logs(self) -> None:
        async def fail_after_start(scope, receive, send):  # type: ignore[no-untyped-def]
            del scope, receive
            await send(
                {
                    "type": "http.response.start",
                    "status": 200,
                    "headers": [(b"content-type", b"text/event-stream")],
                }
            )
            raise RuntimeError("MID_STREAM_SECRET_BOOM")

        middleware = SafeErrorMiddleware(fail_after_start)
        sent_messages: list[dict[str, object]] = []

        async def capture_send(message):  # type: ignore[no-untyped-def]
            sent_messages.append(message)

        async def dummy_receive():  # type: ignore[no-untyped-def]
            return {"type": "http.request", "body": b"", "more_body": False}

        scope = {"type": "http", "method": "POST", "path": "/workflow/stream", "headers": []}

        with self.assertLogs("app.main", level="ERROR") as log_ctx:
            with self.assertRaises(RuntimeError):
                asyncio.run(middleware(scope, dummy_receive, capture_send))

            # Calling outer_exception_handler with the same scope must NOT emit a second log.
            fake_request = type("FakeReq", (), {"scope": scope})()
            outer_resp = asyncio.run(outer_exception_handler(fake_request, RuntimeError("MID_STREAM_SECRET_BOOM")))

        self.assertEqual(outer_resp.status_code, 500)
        self.assertEqual(len(sent_messages), 1)
        self.assertEqual(sent_messages[0]["type"], "http.response.start")
        self.assertEqual(len(log_ctx.records), 1)
        msg = log_ctx.records[0].getMessage()
        self.assertIn("layer=app_after_start", msg)
        self.assertNotIn("MID_STREAM_SECRET_BOOM", msg)

    def test_does_not_swallow_cancellation_or_non_http_lifespan_errors(self) -> None:
        async def cancel_inner(scope, receive, send):  # type: ignore[no-untyped-def]
            del scope, receive, send
            raise asyncio.CancelledError()

        async def lifespan_boom(scope, receive, send):  # type: ignore[no-untyped-def]
            del scope, receive, send
            raise RuntimeError("startup failure")

        async def dummy_receive():  # type: ignore[no-untyped-def]
            return {"type": "http.request", "body": b"", "more_body": False}

        async def dummy_send(message):  # type: ignore[no-untyped-def]
            del message

        with self.assertRaises(asyncio.CancelledError):
            asyncio.run(
                SafeErrorMiddleware(cancel_inner)(
                    {"type": "http", "method": "GET", "headers": []},
                    dummy_receive,
                    dummy_send,
                )
            )

        with self.assertRaises(RuntimeError):
            asyncio.run(
                SafeErrorMiddleware(lifespan_boom)(
                    {"type": "lifespan"},
                    dummy_receive,
                    dummy_send,
                )
            )

    def test_preserves_handled_domain_errors_and_logs_sse_worker_failure_safely(self) -> None:
        with TestClient(app) as client:
            # 400 invalid question
            self.assertEqual(client.post("/plan", json={"question": "   "}).status_code, 400)
            # 422 Pydantic validation preserves detail list
            r422 = client.post("/plan", json={})
            self.assertEqual(r422.status_code, 422)
            self.assertIsInstance(r422.json()["detail"], list)
            # 404 missing conversation
            self.assertEqual(
                client.get("/conversations/00000000-0000-4000-8000-000000000001").status_code,
                404,
            )

            # 401 unauthenticated when override removed
            app.dependency_overrides.pop(get_current_user, None)
            self.assertEqual(client.post("/plan", json={"question": "Explain HTTP"}).status_code, 401)
            app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
                user_id="user_error_test"
            )

            # 503, 504, 429, 502 preserved on /research
            for exc, expected_code in (
                (MissingAPIKeyError("GEMINI_API_KEY is missing"), 503),
                (SearchTimeoutError("Search timed out"), 504),
                (GeminiRateLimitError("Rate limit exceeded"), 429),
                (ResearchGenerationError("Generation failed"), 502),
            ):
                class _RaisingAgent:
                    def __init__(self, error: Exception) -> None:
                        self._error = error

                    def research(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
                        raise self._error

                app.dependency_overrides[get_research_agent] = lambda e=exc: _RaisingAgent(e)
                res = client.post("/research", json={"question": "Explain HTTP"})
                self.assertEqual(res.status_code, expected_code)

            # SSE worker unexpected failure emits unchanged error payload + 1 sanitized log
            class _BoomWorkerOrchestrator:
                def run_workflow(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
                    raise RuntimeError("Bearer WORKER_SECRET_JWT_999 boom")

            app.dependency_overrides[get_orchestrator] = lambda: _BoomWorkerOrchestrator()
            with self.assertLogs("app.api.workflow", level="ERROR") as wf_logs:
                stream_resp = client.post(
                    "/workflow/stream",
                    json={"question": "Explain HTTP", "save_to_history": False},
                )

            self.assertEqual(stream_resp.status_code, 200)
            self.assertIn("text/event-stream", stream_resp.headers.get("content-type", ""))
            events = _parse_sse_events(stream_resp.text)
            self.assertFalse(any(evt.get("type") == "result" for evt in events))
            err_evt = next(evt for evt in events if evt.get("type") == "error")
            self.assertEqual(
                err_evt,
                {
                    "type": "error",
                    "status_code": 500,
                    "detail": "Unexpected error while executing multi-agent workflow.",
                },
            )
            self.assertEqual(len(wf_logs.records), 1)
            self.assertIsNone(wf_logs.records[0].exc_info)
            wf_msg = wf_logs.records[0].getMessage()
            self.assertEqual(
                wf_msg,
                "event=workflow_stream_failed exception_type=RuntimeError http_status=500",
            )
            self.assertNotIn("WORKER_SECRET_JWT_999", wf_msg)

    def test_configure_logging_quiets_httpx_info_logs_without_affecting_app_logs(self) -> None:
        root_logger = logging.getLogger()
        orig_root_level = root_logger.level
        orig_levels = {name: logging.getLogger(name).level for name in _QUIET_HTTP_CLIENT_LOGGERS}
        captured: list[logging.LogRecord] = []

        class _MemoryHandler(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                captured.append(record)

        handler = _MemoryHandler(level=logging.INFO)
        root_logger.addHandler(handler)
        root_logger.setLevel(logging.INFO)
        self.addCleanup(root_logger.removeHandler, handler)
        self.addCleanup(root_logger.setLevel, orig_root_level)
        for name, level in orig_levels.items():
            self.addCleanup(logging.getLogger(name).setLevel, level)
            logging.getLogger(name).setLevel(logging.NOTSET)

        # Even with an existing root handler, httpx and httpx2 are pinned to WARNING.
        self.assertTrue(root_logger.handlers)
        _configure_logging()

        self.assertEqual(_QUIET_HTTP_CLIENT_LOGGERS, ("httpx", "httpx2"))
        fake_host = "fake-redis.upstash.example.invalid"
        for name in _QUIET_HTTP_CLIENT_LOGGERS:
            client_logger = logging.getLogger(name)
            self.assertEqual(client_logger.level, logging.WARNING)
            client_logger.info("HTTP Request: POST https://%s/pipeline 'HTTP/1.1 200 OK'", fake_host)
            client_logger.warning("Synthetic warning from %s", name)

        app_logger = logging.getLogger("app.main")
        gemini_logger = logging.getLogger("app.services.gemini_client")
        self.assertNotEqual(app_logger.level, logging.WARNING)
        self.assertNotEqual(gemini_logger.level, logging.WARNING)
        app_logger.info("app_info_check")
        gemini_logger.info("gemini_info_check")

        messages = [(rec.name, rec.levelno, rec.getMessage()) for rec in captured]
        for name in _QUIET_HTTP_CLIENT_LOGGERS:
            self.assertFalse(any(n == name and lvl == logging.INFO for n, lvl, _ in messages))
            self.assertTrue(any(n == name and lvl == logging.WARNING for n, lvl, _ in messages))
        self.assertFalse(any(fake_host in msg for _, _, msg in messages))
        self.assertTrue(any(n == "app.main" and msg == "app_info_check" for n, _, msg in messages))
        self.assertTrue(
            any(n == "app.services.gemini_client" and msg == "gemini_info_check" for n, _, msg in messages)
        )


if __name__ == "__main__":
    unittest.main()
