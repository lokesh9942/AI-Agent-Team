"""Comprehensive Phase 7 tests for Clerk JWT auth, per-user SQLite ownership, migration, and Upstash rate limiting."""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from starlette.requests import Request as StarletteRequest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agents import (  # noqa: E402
    MultiAgentOrchestrator,
    ResearchAgent,
    ResearchReport,
    ResearchSection,
)
from app.api.dependencies import get_jwt_verifier, get_rate_limit_service  # noqa: E402
from app.api.research import get_research_agent  # noqa: E402
from app.api.workflow import get_orchestrator  # noqa: E402
from app.core import (  # noqa: E402
    ClerkJWTVerifier,
    ConfigurationError,
    Settings,
    UpstashRateLimitService,
    clear_jwks_cache,
    clear_rate_limiter_cache,
    extract_client_ip,
    get_settings,
)
from app.db import (  # noqa: E402
    RecordNotFoundError,
    init_database,
    reset_database_cache,
)
from app.main import app  # noqa: E402


class _MockResearchProvider:
    def __init__(self) -> None:
        self.calls = 0

    def generate_research(self, question: str, context: str = "") -> ResearchReport:
        del context
        self.calls += 1
        return ResearchReport(
            question=question,
            title="Verified User Report",
            request_summary="Structured explanation generated for authenticated caller.",
            sections=[
                ResearchSection(
                    heading="Core Concepts",
                    key_points=[
                        "Data remains isolated per authenticated user subject claim.",
                        "Workflow snapshots preserve generated study notes safely.",
                    ],
                ),
                ResearchSection(
                    heading="Operational Details",
                    key_points=[
                        "Rate limiting prevents excessive paid API consumption.",
                    ],
                ),
            ],
            conclusion="Per-user scoping and distributed rate limits protect data and API credits.",
            mode="mock_gemini",
            model="mock-model",
        )


def _jwk_from_private_key(private_key: rsa.RSAPrivateKey, kid: str) -> dict[str, object]:
    jwk_dict = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key()))
    jwk_dict["kid"] = kid
    jwk_dict["use"] = "sig"
    jwk_dict["alg"] = "RS256"
    return jwk_dict


class _FakeSlidingWindowLimiter:
    """In-test deterministic simulation of Upstash Ratelimit.limit() for verifying limiter integration."""

    def __init__(self, *, max_requests: int, reset_offset_seconds: float = 45.0) -> None:
        self.max_requests = max_requests
        self.reset_offset_seconds = reset_offset_seconds
        self.counts: dict[str, int] = {}

    def limit(self, identifier: str, rate: int = 1) -> SimpleNamespace:
        used = self.counts.get(identifier, 0) + rate
        self.counts[identifier] = used
        allowed = used <= self.max_requests
        remaining = max(0, self.max_requests - used)
        return SimpleNamespace(
            allowed=allowed,
            limit=self.max_requests,
            remaining=remaining,
            reset=time.time() + self.reset_offset_seconds,
        )


class _BrokenRedisLimiter:
    def limit(self, identifier: str, rate: int = 1) -> SimpleNamespace:
        del identifier, rate
        raise RuntimeError("Upstash Redis connection refused")


class TestAuthOwnershipAndRateLimiting(unittest.TestCase):
    """End-to-end verification of Phase 3–8 security, migration, isolation, and rate limiting."""

    private_key_1: rsa.RSAPrivateKey
    private_key_2: rsa.RSAPrivateKey
    rogue_key: rsa.RSAPrivateKey
    jwks_server: ThreadingHTTPServer
    jwks_thread: threading.Thread
    issuer: str
    jwks_url: str
    jwks_requests: int
    active_jwks: list[dict[str, object]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.private_key_1 = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.private_key_2 = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.rogue_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.jwks_requests = 0
        cls.active_jwks = [_jwk_from_private_key(cls.private_key_1, "key-v1")]

        class _RotatingJWKSHandler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                cls.jwks_requests += 1
                body = json.dumps({"keys": cls.active_jwks}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: object) -> None:  # noqa: A003
                del format, args

        cls.jwks_server = ThreadingHTTPServer(("127.0.0.1", 0), _RotatingJWKSHandler)
        cls.jwks_thread = threading.Thread(target=cls.jwks_server.serve_forever, daemon=True)
        cls.jwks_thread.start()
        cls.issuer = f"http://127.0.0.1:{cls.jwks_server.server_port}"
        cls.jwks_url = f"{cls.issuer}/.well-known/jwks.json"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.jwks_server.shutdown()
        cls.jwks_server.server_close()

    def setUp(self) -> None:
        type(self).jwks_requests = 0
        type(self).active_jwks = [_jwk_from_private_key(self.private_key_1, "key-v1")]
        clear_jwks_cache()
        clear_rate_limiter_cache()
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "security_test.db"
        self.db_url = f"sqlite:///{self.db_path.as_posix()}"
        self._env_patch = patch.dict(
            os.environ,
            {
                "APP_ENV": "development",
                "RATE_LIMIT_ALLOW_DEV_PASSTHROUGH": "true",
                "CLERK_ISSUER": self.issuer,
                "CLERK_JWKS_URL": self.jwks_url,
                "DATABASE_URL": self.db_url,
            },
            clear=False,
        )
        self._env_patch.start()
        reset_database_cache()

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        clear_jwks_cache()
        clear_rate_limiter_cache()
        reset_database_cache()
        self._env_patch.stop()
        self._tmpdir.cleanup()

    def _mint_jwt(
        self,
        *,
        sub: str | None = "user_alpha",
        issuer: str | None = None,
        exp_offset: int = 300,
        key: rsa.RSAPrivateKey | None = None,
        kid: str = "key-v1",
        aud: str | None = None,
        azp: str | None = None,
    ) -> str:
        now = int(time.time())
        claims: dict[str, object] = {
            "iss": issuer if issuer is not None else self.issuer,
            "iat": now,
            "exp": now + exp_offset,
        }
        if sub is not None:
            claims["sub"] = sub
        if aud is not None:
            claims["aud"] = aud
        if azp is not None:
            claims["azp"] = azp
        return jwt.encode(
            claims,
            key if key is not None else self.private_key_1,
            algorithm="RS256",
            headers={"kid": kid},
        )

    def test_jwt_verification_validation_caching_rotation_and_endpoint_matrix(self) -> None:
        verifier = ClerkJWTVerifier(
            settings=Settings(
                clerk_issuer=self.issuer,
                clerk_jwks_url=self.jwks_url,
                clerk_audience="ai-agent-team",
                clerk_authorized_parties=("https://app.example.com",),
            )
        )

        # Valid JWT succeeds cleanly and caches JWKS across repeated verifications.
        valid = self._mint_jwt(
            sub="user_123",
            aud="ai-agent-team",
            azp="https://app.example.com/",
        )
        user_a = verifier.verify_token(valid)
        self.assertEqual(user_a.user_id, "user_123")
        user_a_cached = verifier.verify_token(valid)
        self.assertEqual(user_a_cached.user_id, "user_123")
        self.assertEqual(self.jwks_requests, 1)

        # JWKS key rotation: advertise key-v2 with cooldown elapsed -> refreshes safely.
        clear_jwks_cache()
        type(self).active_jwks = [
            _jwk_from_private_key(self.private_key_1, "key-v1"),
            _jwk_from_private_key(self.private_key_2, "key-v2"),
        ]
        rotated_token = self._mint_jwt(
            sub="user_456",
            key=self.private_key_2,
            kid="key-v2",
            aud="ai-agent-team",
            azp="https://app.example.com",
        )
        self.assertEqual(verifier.verify_token(rotated_token).user_id, "user_456")

        # Invalid tokens rejected cleanly with 401.
        hs256_token = jwt.encode(
            {"sub": "user_123", "iss": self.issuer, "exp": int(time.time()) + 300},
            "shared-secret-attack-at-least-32-bytes",
            algorithm="HS256",
        )
        for bad_token in (
            None,
            "",
            "not.a.jwt",
            "header.only",
            hs256_token,
            self._mint_jwt(exp_offset=-60, aud="ai-agent-team", azp="https://app.example.com"),
            self._mint_jwt(issuer="https://evil.example.com", aud="ai-agent-team", azp="https://app.example.com"),
            self._mint_jwt(key=self.rogue_key, aud="ai-agent-team", azp="https://app.example.com"),
            self._mint_jwt(aud="wrong-aud", azp="https://app.example.com"),
            self._mint_jwt(aud="ai-agent-team", azp="https://attacker.example.com"),
            self._mint_jwt(sub=None, aud="ai-agent-team", azp="https://app.example.com"),
            self._mint_jwt(sub="user\tbad", aud="ai-agent-team", azp="https://app.example.com"),
            self._mint_jwt(sub="user two", aud="ai-agent-team", azp="https://app.example.com"),
        ):
            with self.subTest(bad_token=bad_token):
                with self.assertRaises(Exception) as ctx:
                    verifier.verify_token(bad_token)
                self.assertEqual(getattr(ctx.exception, "status_code", None), 401)

        # Unconfigured Clerk verifier fails closed with 503 when token is supplied.
        unconfigured = ClerkJWTVerifier(settings=Settings(clerk_issuer=None, clerk_jwks_url=None))
        with self.assertRaises(Exception) as ctx_503:
            unconfigured.verify_token(valid)
        self.assertEqual(getattr(ctx_503.exception, "status_code", None), 503)

        # Endpoint authentication matrix over HTTP: public / and /health = 200; all others = 401.
        valid_http_jwt = self._mint_jwt(sub="user_http_matrix")
        fake_uuid = "00000000-0000-4000-8000-000000000001"
        with TestClient(app) as client:
            self.assertEqual(client.get("/").status_code, 200)
            self.assertEqual(client.get("/health").status_code, 200)

            protected_calls = (
                ("POST", "/plan", {"question": "Explain HTTP"}),
                ("POST", "/research", {"question": "Explain HTTP"}),
                ("POST", "/workflow", {"question": "Explain HTTP"}),
                ("POST", "/workflow/stream", {"question": "Explain HTTP"}),
                ("GET", "/history", None),
                ("GET", f"/history/{fake_uuid}", None),
                ("DELETE", f"/history/{fake_uuid}", None),
                ("POST", "/conversations", {"title": "Study"}),
                ("GET", "/conversations", None),
                ("GET", f"/conversations/{fake_uuid}", None),
                ("POST", f"/conversations/{fake_uuid}/messages", {"role": "user", "content": "Hi"}),
                ("GET", f"/conversations/{fake_uuid}/messages", None),
                ("DELETE", f"/conversations/{fake_uuid}", None),
            )
            for method, path, body in protected_calls:
                with self.subTest(method=method, path=path):
                    r_unauth = client.request(method, path, json=body)
                    self.assertEqual(r_unauth.status_code, 401)
                    r_bad = client.request(
                        method,
                        path,
                        json=body,
                        headers={"Authorization": "Bearer malformed.jwt.token"},
                    )
                    self.assertEqual(r_bad.status_code, 401)

            # Authenticated /plan works without exposing user spoofing.
            plan_ok = client.post(
                "/plan",
                json={"question": "Explain TCP/IP", "user_id": "spoofed_other_user"},
                headers={"Authorization": f"Bearer {valid_http_jwt}"},
            )
            self.assertEqual(plan_ok.status_code, 200)

    def test_per_user_ownership_isolation_dedup_and_cascades(self) -> None:
        mock_provider = _MockResearchProvider()
        mock_agent = ResearchAgent(provider=mock_provider)
        orchestrator = MultiAgentOrchestrator(research_agent=mock_agent)
        app.dependency_overrides[get_research_agent] = lambda: mock_agent
        app.dependency_overrides[get_orchestrator] = lambda: orchestrator

        token_a = {"Authorization": f"Bearer {self._mint_jwt(sub='user_alice')}"}
        token_b = {"Authorization": f"Bearer {self._mint_jwt(sub='user_bob')}"}

        with TestClient(app) as client:
            # Alice runs workflow inside a conversation -> saves report + conversation + snapshot.
            conv_a_resp = client.post("/conversations", json={"title": "Alice Session"}, headers=token_a)
            self.assertEqual(conv_a_resp.status_code, 201)
            conv_a_id = conv_a_resp.json()["id"]

            wf_a = client.post(
                "/workflow",
                json={
                    "question": "Explain SQLite indexes cleanly",
                    "conversation_id": conv_a_id,
                    "save_to_history": True,
                },
                headers=token_a,
            )
            self.assertEqual(wf_a.status_code, 200)
            research_a_id = wf_a.json()["research_id"]
            self.assertIsNotNone(research_a_id)

            # Alice sees her conversation, snapshot, and report; Bob sees empty lists.
            self.assertEqual(client.get("/conversations", headers=token_a).json()["total"], 1)
            self.assertEqual(client.get("/conversations", headers=token_b).json()["total"], 0)
            self.assertEqual(client.get("/history", headers=token_a).json()["total"], 1)
            self.assertEqual(client.get("/history", headers=token_b).json()["total"], 0)

            # Bob receives 404 on every direct and nested attempt against Alice's IDs.
            for method, path, body in (
                ("GET", f"/conversations/{conv_a_id}", None),
                ("GET", f"/conversations/{conv_a_id}/messages", None),
                ("POST", f"/conversations/{conv_a_id}/messages", {"role": "user", "content": "Inject"}),
                ("DELETE", f"/conversations/{conv_a_id}", None),
                ("GET", f"/history/{research_a_id}", None),
                ("DELETE", f"/history/{research_a_id}", None),
                ("POST", "/research", {"question": "Follow up", "conversation_id": conv_a_id}),
                ("POST", "/workflow", {"question": "Follow up", "conversation_id": conv_a_id}),
                ("POST", "/workflow/stream", {"question": "Follow up", "conversation_id": conv_a_id}),
            ):
                with self.subTest(bob_attack=f"{method} {path}"):
                    resp = client.request(method, path, json=body, headers=token_b)
                    self.assertEqual(resp.status_code, 404)

            # Bob cannot attach Alice's research_id to Bob's own conversation message.
            conv_b_id = client.post("/conversations", json={"title": "Bob Session"}, headers=token_b).json()["id"]
            attach_resp = client.post(
                f"/conversations/{conv_b_id}/messages",
                json={"role": "assistant", "content": "Copy", "research_id": research_a_id},
                headers=token_b,
            )
            self.assertEqual(attach_resp.status_code, 404)

            # Per-user content-hash deduplication: Alice deduplicates, Bob creates his own independent copy.
            shared_report = {
                "question": "What is binary search?",
                "title": "Binary Search Guide",
                "request_summary": "Overview of binary search on sorted arrays.",
                "sections": [{"heading": "Idea", "key_points": ["Halve range each comparison."]}],
                "conclusion": "Runs in O(log n) time.",
                "mode": "gemini",
                "model": "gemini-4-hydrogen",
                "sources": [],
                "knowledge_basis": "gemini_general_knowledge",
                "web_search_used": False,
            }
            a1 = client.post("/history", json=shared_report, headers=token_a)
            a2 = client.post("/history", json=shared_report, headers=token_a)
            b1 = client.post("/history", json=shared_report, headers=token_b)
            self.assertEqual(a1.status_code, 201)
            self.assertEqual(a2.status_code, 200)
            self.assertTrue(a2.json()["duplicate"])
            self.assertEqual(b1.status_code, 201)
            self.assertNotEqual(a1.json()["id"], b1.json()["id"])

            # Alice deletes her conversation -> messages and workflow_snapshots cascade cleanly without affecting Bob.
            self.assertEqual(client.delete(f"/conversations/{conv_a_id}", headers=token_a).status_code, 200)
            self.assertEqual(client.get(f"/conversations/{conv_a_id}", headers=token_a).status_code, 404)
            self.assertEqual(client.get(f"/history/{b1.json()['id']}", headers=token_b).status_code, 200)

        with closing(sqlite3.connect(self.db_path)) as raw_conn:
            remaining_snapshots = raw_conn.execute("SELECT COUNT(*) FROM workflow_snapshots").fetchone()[0]
            remaining_msgs = raw_conn.execute(
                "SELECT COUNT(*) FROM conversation_messages WHERE conversation_id = ?",
                (conv_a_id,),
            ).fetchone()[0]
            self.assertEqual(remaining_snapshots, 0)
            self.assertEqual(remaining_msgs, 0)

    def test_legacy_day13_sqlite_migration_preserves_data_foreign_keys_and_blocks_access(self) -> None:
        legacy_db_path = Path(self._tmpdir.name) / "legacy_day13.db"
        legacy_url = f"sqlite:///{legacy_db_path.as_posix()}"
        legacy_conv_id = "11111111-1111-4111-8111-111111111111"
        legacy_msg_user_id = "22222222-2222-4222-8222-222222222222"
        legacy_msg_asst_id = "33333333-3333-4333-8333-333333333333"
        legacy_research_id = "44444444-4444-4444-8444-444444444444"
        legacy_snapshot_id = "55555555-5555-4555-8555-555555555555"

        # Build exact Day 13 SQLite schema (NO owner_user_id, legacy single UNIQUE(content_hash)).
        with closing(sqlite3.connect(legacy_db_path)) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.executescript(
                """
                CREATE TABLE research_history (
                    id VARCHAR(36) NOT NULL PRIMARY KEY,
                    content_hash VARCHAR(64) NOT NULL UNIQUE,
                    question TEXT NOT NULL,
                    title VARCHAR(500) NOT NULL,
                    request_summary TEXT NOT NULL,
                    sections_json JSON NOT NULL,
                    conclusion TEXT NOT NULL,
                    mode VARCHAR(100) NOT NULL,
                    model VARCHAR(150) NOT NULL,
                    web_search_used BOOLEAN NOT NULL,
                    sources_json JSON NOT NULL,
                    knowledge_basis VARCHAR(100) NOT NULL,
                    sources_opened_verified BOOLEAN NOT NULL,
                    source_verification_note TEXT NOT NULL,
                    created_at DATETIME NOT NULL
                );
                CREATE TABLE conversations (
                    id VARCHAR(36) NOT NULL PRIMARY KEY,
                    title VARCHAR(255) NOT NULL,
                    created_at DATETIME NOT NULL,
                    updated_at DATETIME NOT NULL
                );
                CREATE TABLE conversation_messages (
                    id VARCHAR(36) NOT NULL PRIMARY KEY,
                    conversation_id VARCHAR(36) NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                    sequence INTEGER NOT NULL,
                    role VARCHAR(32) NOT NULL,
                    content TEXT NOT NULL,
                    research_id VARCHAR(36) REFERENCES research_history(id) ON DELETE SET NULL,
                    created_at DATETIME NOT NULL
                );
                CREATE TABLE workflow_snapshots (
                    id VARCHAR(36) NOT NULL PRIMARY KEY,
                    message_id VARCHAR(36) NOT NULL UNIQUE REFERENCES conversation_messages(id) ON DELETE CASCADE,
                    research_id VARCHAR(36) REFERENCES research_history(id) ON DELETE SET NULL,
                    workflow_json JSON NOT NULL,
                    created_at DATETIME NOT NULL
                );
                """
            )
            conn.execute(
                """
                INSERT INTO research_history VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    legacy_research_id,
                    "legacy_hash_abc",
                    "Legacy question",
                    "Legacy Report Title",
                    "Legacy summary",
                    json.dumps([{"heading": "Legacy", "key_points": ["Kept intact"]}]),
                    "Legacy conclusion",
                    "gemini",
                    "gemini-4-hydrogen",
                    0,
                    "[]",
                    "gemini_general_knowledge",
                    0,
                    "",
                    "2026-12-20T12:00:00Z",
                ),
            )
            conn.execute(
                "INSERT INTO conversations VALUES (?, ?, ?, ?)",
                (legacy_conv_id, "Legacy Session", "2026-12-20T12:00:00Z", "2026-12-20T12:01:00Z"),
            )
            conn.execute(
                "INSERT INTO conversation_messages VALUES (?, ?, ?, ?, ?, ?, ?)",
                (legacy_msg_user_id, legacy_conv_id, 1, "user", "Legacy prompt", None, "2026-12-20T12:00:00Z"),
            )
            conn.execute(
                "INSERT INTO conversation_messages VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    legacy_msg_asst_id,
                    legacy_conv_id,
                    2,
                    "assistant",
                    "Legacy notes",
                    legacy_research_id,
                    "2026-12-20T12:01:00Z",
                ),
            )
            conn.execute(
                "INSERT INTO workflow_snapshots VALUES (?, ?, ?, ?, ?)",
                (
                    legacy_snapshot_id,
                    legacy_msg_asst_id,
                    legacy_research_id,
                    json.dumps({"question": "Legacy question", "execution_status": "completed"}),
                    "2026-12-20T12:01:00Z",
                ),
            )
            conn.commit()

        # Run automatic startup migration safely (twice for idempotency check).
        with patch.dict(
            os.environ,
            {
                "APP_ENV": "development",
                "RATE_LIMIT_ALLOW_DEV_PASSTHROUGH": "true",
                "CLERK_ISSUER": self.issuer,
                "CLERK_JWKS_URL": self.jwks_url,
                "DATABASE_URL": legacy_url,
            },
            clear=False,
        ):
            reset_database_cache()
            init_database(database_url=legacy_url)
            init_database(database_url=legacy_url)

            # Verify legacy records & foreign-key references are 100% preserved with NULL owner.
            with closing(sqlite3.connect(legacy_db_path)) as check_conn:
                rh_row = check_conn.execute(
                    "SELECT id, owner_user_id, title FROM research_history WHERE id = ?",
                    (legacy_research_id,),
                ).fetchone()
                self.assertEqual(rh_row, (legacy_research_id, None, "Legacy Report Title"))

                conv_row = check_conn.execute(
                    "SELECT id, owner_user_id, title FROM conversations WHERE id = ?",
                    (legacy_conv_id,),
                ).fetchone()
                self.assertEqual(conv_row, (legacy_conv_id, None, "Legacy Session"))

                msg_link = check_conn.execute(
                    "SELECT research_id FROM conversation_messages WHERE id = ?",
                    (legacy_msg_asst_id,),
                ).fetchone()
                self.assertEqual(msg_link[0], legacy_research_id)

                snap_link = check_conn.execute(
                    "SELECT research_id FROM workflow_snapshots WHERE id = ?",
                    (legacy_snapshot_id,),
                ).fetchone()
                self.assertEqual(snap_link[0], legacy_research_id)

                fk_violations = check_conn.execute("PRAGMA foreign_key_check").fetchall()
                self.assertEqual(fk_violations, [])

            # Authenticated API calls cannot read, modify, or delete legacy unowned records.
            token_a = {"Authorization": f"Bearer {self._mint_jwt(sub='user_after_migration')}"}
            with TestClient(app) as client:
                self.assertEqual(client.get("/history", headers=token_a).json()["total"], 0)
                self.assertEqual(client.get("/conversations", headers=token_a).json()["total"], 0)
                self.assertEqual(client.get(f"/history/{legacy_research_id}", headers=token_a).status_code, 404)
                self.assertEqual(client.delete(f"/history/{legacy_research_id}", headers=token_a).status_code, 404)
                self.assertEqual(client.get(f"/conversations/{legacy_conv_id}", headers=token_a).status_code, 404)
                self.assertEqual(client.delete(f"/conversations/{legacy_conv_id}", headers=token_a).status_code, 404)

    def test_upstash_rate_limiting_limits_fail_closed_and_before_ai_execution(self) -> None:
        # 1. Production cannot activate dev pass-through under any config.
        with self.assertRaises(ConfigurationError):
            Settings(app_env="production", rate_limit_allow_dev_passthrough=True)

        with patch.dict(
            os.environ,
            {
                "APP_ENV": "development",
                "RATE_LIMIT_ALLOW_DEV_PASSTHROUGH": "true",
                "RENDER": "true",
            },
            clear=False,
        ):
            render_settings = get_settings(env_paths=())
            self.assertFalse(render_settings.can_use_rate_limit_dev_passthrough)

        # 2. Production fails closed with HTTP 503 when Upstash Redis is missing or fails.
        prod_verifier = ClerkJWTVerifier(
            settings=Settings(
                app_env="production",
                clerk_issuer=self.issuer,
                clerk_jwks_url=self.jwks_url,
                cors_origins=("https://app.example.com",),
            )
        )
        prod_missing_redis = UpstashRateLimitService(
            settings=Settings(
                app_env="production",
                clerk_issuer=self.issuer,
                clerk_jwks_url=self.jwks_url,
                cors_origins=("https://app.example.com",),
                upstash_redis_rest_url=None,
                upstash_redis_rest_token=None,
            )
        )
        provider_spy = _MockResearchProvider()
        mock_agent = ResearchAgent(provider=provider_spy)
        orchestrator = MultiAgentOrchestrator(research_agent=mock_agent)
        app.dependency_overrides[get_jwt_verifier] = lambda: prod_verifier
        app.dependency_overrides[get_rate_limit_service] = lambda: prod_missing_redis
        app.dependency_overrides[get_research_agent] = lambda: mock_agent
        app.dependency_overrides[get_orchestrator] = lambda: orchestrator

        tok_alice = {"Authorization": f"Bearer {self._mint_jwt(sub='user_rate_alice')}"}
        tok_bob = {"Authorization": f"Bearer {self._mint_jwt(sub='user_rate_bob')}"}

        with TestClient(app) as client:
            for endpoint in ("/research", "/workflow", "/workflow/stream"):
                resp_503 = client.post(endpoint, json={"question": "Explain Redis"}, headers=tok_alice)
                self.assertEqual(resp_503.status_code, 503)
            self.assertEqual(provider_spy.calls, 0)

            # Redis outage during check also fails closed with 503 before expensive work starts.
            prod_broken_redis = UpstashRateLimitService(
                settings=Settings(
                    app_env="production",
                    upstash_redis_rest_url="https://fake-redis.upstash.io",
                    upstash_redis_rest_token="fake-token",
                    cors_origins=("https://app.example.com",),
                ),
                limiters_factory=lambda _s: SimpleNamespace(
                    ip_burst=_BrokenRedisLimiter(),
                    user_minute=_BrokenRedisLimiter(),
                    user_day=_BrokenRedisLimiter(),
                ),
            )
            app.dependency_overrides[get_rate_limit_service] = lambda: prod_broken_redis
            resp_outage = client.post("/research", json={"question": "Explain Redis"}, headers=tok_alice)
            self.assertEqual(resp_outage.status_code, 503)
            self.assertEqual(provider_spy.calls, 0)

            # 3. Per-minute (10/min), per-day (100/day), and IP-burst limits with Retry-After header.
            minute_limiter = _FakeSlidingWindowLimiter(max_requests=10, reset_offset_seconds=37.0)
            day_limiter = _FakeSlidingWindowLimiter(max_requests=100, reset_offset_seconds=3600.0)
            ip_limiter = _FakeSlidingWindowLimiter(max_requests=25, reset_offset_seconds=22.0)

            enforced_service = UpstashRateLimitService(
                settings=Settings(
                    app_env="production",
                    upstash_redis_rest_url="https://fake-redis.upstash.io",
                    upstash_redis_rest_token="fake-token",
                    cors_origins=("https://app.example.com",),
                ),
                limiters_factory=lambda _s: SimpleNamespace(
                    ip_burst=ip_limiter,
                    user_minute=minute_limiter,
                    user_day=day_limiter,
                ),
            )
            app.dependency_overrides[get_rate_limit_service] = lambda: enforced_service

            for _ in range(10):
                ok_resp = client.post(
                    "/research",
                    json={"question": "Explain binary search", "save_to_history": False},
                    headers=tok_alice,
                )
                self.assertEqual(ok_resp.status_code, 200)
                self.assertIn("X-RateLimit-Limit", ok_resp.headers)
                self.assertIn("X-RateLimit-Remaining", ok_resp.headers)
                self.assertIn("X-RateLimit-Reset", ok_resp.headers)
            self.assertEqual(provider_spy.calls, 10)

            # 11th request for Alice hits 429 + Retry-After BEFORE invoking ResearchAgent!
            limited_min = client.post(
                "/workflow/stream",
                json={"question": "Explain binary search", "save_to_history": False},
                headers=tok_alice,
            )
            self.assertEqual(limited_min.status_code, 429)
            self.assertIn("Retry-After", limited_min.headers)
            self.assertGreaterEqual(int(limited_min.headers["Retry-After"]), 1)
            self.assertEqual(provider_spy.calls, 10)

            # Bob is unaffected by Alice's per-user minute quota and SSE exposes rate-limit headers.
            bob_ok = client.post(
                "/workflow/stream",
                json={"question": "Explain binary search", "save_to_history": False},
                headers=tok_bob,
            )
            self.assertEqual(bob_ok.status_code, 200)
            self.assertIn("X-RateLimit-Limit", bob_ok.headers)
            self.assertIn("X-RateLimit-Remaining", bob_ok.headers)
            self.assertIn("X-RateLimit-Reset", bob_ok.headers)
            self.assertEqual(provider_spy.calls, 11)

            # Simulate Bob hitting the daily quota (100/day).
            day_limiter.counts["user_rate_bob"] = 100
            bob_daily = client.post(
                "/workflow",
                json={"question": "Explain binary search", "save_to_history": False},
                headers=tok_bob,
            )
            self.assertEqual(bob_daily.status_code, 429)
            self.assertIn("Daily limit", bob_daily.json()["detail"])
            self.assertGreaterEqual(int(bob_daily.headers["Retry-After"]), 1)
            self.assertEqual(provider_spy.calls, 11)

            # IP burst limit blocks new users from the flooded IP cleanly before running AI agents.
            ip_limiter.counts["testclient"] = 25
            tok_carol = {"Authorization": f"Bearer {self._mint_jwt(sub='user_rate_carol')}"}
            ip_blocked = client.post(
                "/research",
                json={"question": "Explain binary search", "save_to_history": False},
                headers=tok_carol,
            )
            self.assertEqual(ip_blocked.status_code, 429)
            self.assertIn("IP burst limit", ip_blocked.json()["detail"])
            self.assertGreaterEqual(int(ip_blocked.headers["Retry-After"]), 1)
            self.assertEqual(provider_spy.calls, 11)

    def test_extract_client_ip_trusts_only_configured_proxy_and_prevents_xff_spoofing(self) -> None:
        def _make_req(headers: list[tuple[bytes, bytes]], host: str = "10.0.0.5") -> StarletteRequest:
            return StarletteRequest(
                {
                    "type": "http",
                    "method": "POST",
                    "path": "/research",
                    "headers": headers,
                    "client": (host, 54321),
                }
            )

        spoofed_headers = [
            (b"true-client-ip", b"198.51.100.77"),
            (b"cf-connecting-ip", b"198.51.100.88"),
            (b"x-forwarded-for", b"9.9.9.9, 203.0.113.42"),
        ]
        # Production without TRUST_PROXY_HEADERS or RENDER must ignore forwarding headers.
        prod_no_proxy = Settings(
            app_env="production",
            trust_proxy_headers=False,
            cors_origins=("https://app.example.com",),
        )
        with patch.dict(os.environ, {"RENDER": ""}, clear=False):
            self.assertEqual(
                extract_client_ip(_make_req(spoofed_headers), prod_no_proxy),
                "10.0.0.5",
            )

        # Generic TRUST_PROXY_HEADERS=true ignores leftmost client-spoofed XFF & unverified CDN headers.
        prod_trusted_proxy = Settings(
            app_env="production",
            trust_proxy_headers=True,
            cors_origins=("https://app.example.com",),
        )
        with patch.dict(os.environ, {"RENDER": ""}, clear=False):
            self.assertEqual(
                extract_client_ip(_make_req(spoofed_headers), prod_trusted_proxy),
                "203.0.113.42",
            )
            invalid_xff_req = _make_req([(b"x-forwarded-for", b"not-an-ip, ::gg")])
            self.assertEqual(extract_client_ip(invalid_xff_req, prod_trusted_proxy), "10.0.0.5")

        # Behind Render (RENDER=true), Render's edge True-Client-IP is trusted when valid IP.
        with patch.dict(os.environ, {"RENDER": "true"}, clear=False):
            self.assertEqual(
                extract_client_ip(_make_req(spoofed_headers), prod_no_proxy),
                "198.51.100.77",
            )
            self.assertEqual(
                extract_client_ip(
                    _make_req([(b"x-forwarded-for", b"9.9.9.9, 203.0.113.55")]),
                    prod_no_proxy,
                ),
                "203.0.113.55",
            )

    def test_rate_limit_logs_not_configured_503_safely(self) -> None:
        from fastapi import HTTPException

        settings = Settings(
            app_env="production",
            cors_origins=("https://app.example.com",),
            upstash_redis_rest_url=None,
            upstash_redis_rest_token=None,
        )
        service = UpstashRateLimitService(settings=settings)
        with self.assertLogs("app.core.rate_limit", level="WARNING") as log_ctx:
            with self.assertRaises(HTTPException) as ctx:
                service.check_ai_limit(user_id="user_secret_alice", client_ip="203.0.113.42")

        self.assertEqual(ctx.exception.status_code, 503)
        self.assertEqual(
            ctx.exception.detail,
            "Rate limiting service is unavailable because Redis is not configured.",
        )
        self.assertEqual(len(log_ctx.records), 1)
        rec = log_ctx.records[0]
        self.assertEqual(rec.levelno, logging.WARNING)
        self.assertIsNone(rec.exc_info)
        self.assertEqual(
            rec.getMessage(),
            "event=rate_limit_unavailable reason=not_configured http_status=503",
        )
        self.assertNotIn("user_secret_alice", rec.getMessage())
        self.assertNotIn("203.0.113.42", rec.getMessage())

    def test_rate_limit_logs_redis_error_without_leaking_sensitive_fields(self) -> None:
        from fastapi import HTTPException

        secret_url = "https://secret-redis-host.upstash.io"
        secret_token = "UPSTASH_SUPER_SECRET_TOKEN_999"
        secret_user = "user_secret_bob_777"
        secret_ip = "203.0.113.88"

        class _SensitiveBrokenLimiter:
            def limit(self, _identifier: str) -> object:
                raise RuntimeError(
                    f"POST {secret_url} token={secret_token} user={secret_user} ip={secret_ip}"
                )

        settings = Settings(
            app_env="production",
            cors_origins=("https://app.example.com",),
            upstash_redis_rest_url=secret_url,
            upstash_redis_rest_token=secret_token,
        )
        service = UpstashRateLimitService(
            settings=settings,
            limiters_factory=lambda _cfg: SimpleNamespace(
                ip_burst=_SensitiveBrokenLimiter(),
                user_minute=_SensitiveBrokenLimiter(),
                user_day=_SensitiveBrokenLimiter(),
            ),
        )
        with self.assertLogs("app.core.rate_limit", level="WARNING") as log_ctx:
            with self.assertRaises(HTTPException) as ctx:
                service.check_ai_limit(user_id=secret_user, client_ip=secret_ip)

        self.assertEqual(ctx.exception.status_code, 503)
        self.assertEqual(ctx.exception.detail, "Rate limiting service is temporarily unavailable.")
        self.assertEqual(len(log_ctx.records), 1)
        rec = log_ctx.records[0]
        self.assertEqual(rec.levelno, logging.WARNING)
        self.assertIsNone(rec.exc_info)
        msg = rec.getMessage()
        self.assertEqual(
            msg,
            "event=rate_limit_unavailable reason=redis_error check=ip_burst exception_type=RuntimeError http_status=503",
        )
        for forbidden in (secret_url, "secret-redis-host.upstash.io", secret_token, secret_user, secret_ip):
            self.assertNotIn(forbidden, msg)
            self.assertNotIn(forbidden, str(ctx.exception.detail))

    def test_rate_limit_logs_init_failure_safely(self) -> None:
        from fastapi import HTTPException

        def _broken_factory(_cfg: Settings) -> object:
            raise ConnectionError("init failed with https://secret.upstash.io token=abc")

        settings = Settings(
            app_env="production",
            cors_origins=("https://app.example.com",),
            upstash_redis_rest_url="https://secret.upstash.io",
            upstash_redis_rest_token="secret-token-abc",
        )
        service = UpstashRateLimitService(settings=settings, limiters_factory=_broken_factory)
        with self.assertLogs("app.core.rate_limit", level="WARNING") as log_ctx:
            with self.assertRaises(HTTPException) as ctx:
                service.check_ai_limit(user_id="user_init_check", client_ip="198.51.100.10")

        self.assertEqual(ctx.exception.status_code, 503)
        self.assertEqual(len(log_ctx.records), 1)
        msg = log_ctx.records[0].getMessage()
        self.assertEqual(
            msg,
            "event=rate_limit_unavailable reason=redis_error check=init exception_type=ConnectionError http_status=503",
        )
        self.assertIsNone(log_ctx.records[0].exc_info)
        for forbidden in ("secret.upstash.io", "secret-token-abc", "user_init_check", "198.51.100.10"):
            self.assertNotIn(forbidden, msg)

    def test_rate_limit_429_does_not_emit_unavailable_log(self) -> None:
        from fastapi import HTTPException

        class _DenyLimiter:
            def limit(self, _identifier: str) -> object:
                return SimpleNamespace(allowed=False, limit=10, remaining=0, reset=time.time() + 30.0)

        class _AllowLimiter:
            def limit(self, _identifier: str) -> object:
                return SimpleNamespace(allowed=True, limit=20, remaining=19, reset=time.time() + 60.0)

        settings = Settings(
            app_env="production",
            cors_origins=("https://app.example.com",),
            upstash_redis_rest_url="https://fake-redis.upstash.io",
            upstash_redis_rest_token="fake-token",
        )
        service = UpstashRateLimitService(
            settings=settings,
            limiters_factory=lambda _cfg: SimpleNamespace(
                ip_burst=_AllowLimiter(),
                user_minute=_DenyLimiter(),
                user_day=_AllowLimiter(),
            ),
        )
        with self.assertNoLogs("app.core.rate_limit", level="WARNING"):
            with self.assertRaises(HTTPException) as ctx:
                service.check_ai_limit(user_id="user_throttled", client_ip="203.0.113.9")

        self.assertEqual(ctx.exception.status_code, 429)
        self.assertIn("Retry-After", ctx.exception.headers or {})


if __name__ == "__main__":
    unittest.main()
