"""Integration tests for the FastAPI /health and /plan endpoints."""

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

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi import HTTPException  # noqa: E402

from app.agents import TeamManagerAgent, TeamPlan  # noqa: E402
from app.api.plan import PlanRequest, create_agent_plan  # noqa: E402
from app.core import AuthenticatedUser  # noqa: E402


def _get_free_port() -> int:
    """Ask the OS for an available localhost TCP port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class _BrokenPlanner:
    def plan(self, question: str) -> TeamPlan:
        raise RuntimeError("Simulated internal error")


class TestFastAPIEndpoints(unittest.TestCase):
    """End-to-end HTTP tests against a temporary local Uvicorn server."""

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
        public_jwk["kid"] = "plan-test-key"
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
        jwks_port = cls.jwks_server.server_port
        issuer = f"http://127.0.0.1:{jwks_port}"
        now = int(time.time())
        cls.auth_token = jwt.encode(
            {"sub": "user_plan_test", "iss": issuer, "iat": now, "exp": now + 300},
            private_key,
            algorithm="RS256",
            headers={"kid": "plan-test-key"},
        )

        cls.port = _get_free_port()
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        env = os.environ.copy()
        env["APP_ENV"] = "development"
        env["RATE_LIMIT_ALLOW_DEV_PASSTHROUGH"] = "true"
        env["CLERK_ISSUER"] = issuer
        env["CLERK_JWKS_URL"] = f"{issuer}/.well-known/jwks.json"
        env["DATABASE_URL"] = f"sqlite:///{(Path(cls.tmpdir.name) / 'plan_api.db').as_posix()}"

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
            env=env,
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

    def test_health_endpoint_still_works(self) -> None:
        with self.opener.open(f"{self.base_url}/health", timeout=3) as resp:
            self.assertEqual(resp.status, 200)
            body = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(
            body,
            {
                "status": "ok",
                "service": "AI Agent Team Backend",
                "version": "0.1.0",
            },
        )

    def test_plan_endpoint_requires_authentication(self) -> None:
        status_code, _body = self._post_json(
            "/plan",
            {"question": "Write a study guide on SQL joins"},
            authenticated=False,
        )
        self.assertEqual(status_code, 401)

    def test_plan_endpoint_returns_workflow_for_valid_question(self) -> None:
        status_code, body = self._post_json(
            "/plan",
            {"question": "Write a study guide on SQL joins"},
        )
        self.assertEqual(status_code, 200)
        self.assertEqual(body["primary_agent"], "writer")
        self.assertEqual(body["intent"], "content_writing")
        self.assertEqual(body["mode"], "rule_based")
        self.assertEqual(len(body["workflow"]), 3)  # type: ignore[arg-type]

    def test_plan_endpoint_returns_400_for_blank_question(self) -> None:
        status_code, body = self._post_json("/plan", {"question": "   "})
        self.assertEqual(status_code, 400)
        self.assertIn("detail", body)

    def test_plan_endpoint_returns_422_for_missing_question_field(self) -> None:
        status_code, body = self._post_json("/plan", {})
        self.assertEqual(status_code, 422)
        self.assertIn("detail", body)

    def test_docs_and_openapi_include_plan_route(self) -> None:
        with self.opener.open(f"{self.base_url}/openapi.json", timeout=3) as resp:
            self.assertEqual(resp.status, 200)
            spec = json.loads(resp.read().decode("utf-8"))
        self.assertIn("/plan", spec["paths"])
        self.assertIn("/health", spec["paths"])

        with self.opener.open(f"{self.base_url}/docs", timeout=3) as resp:
            self.assertEqual(resp.status, 200)
            html = resp.read().decode("utf-8")
        self.assertIn("SwaggerUIBundle", html)

    def test_plan_endpoint_returns_500_on_unexpected_planning_error(self) -> None:
        broken_manager = TeamManagerAgent(planner=_BrokenPlanner())
        with self.assertRaises(HTTPException) as ctx:
            create_agent_plan(
                PlanRequest(question="Explain Python classes"),
                manager=broken_manager,
                current_user=AuthenticatedUser(user_id="user_plan_test"),
            )
        self.assertEqual(ctx.exception.status_code, 500)


if __name__ == "__main__":
    unittest.main()
