"""Unit and API tests for the authenticated GET /health/redis diagnostic endpoint."""

from __future__ import annotations

import inspect
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.api.dependencies import get_current_user, get_jwt_verifier  # noqa: E402
from app.api.health import redis_health_check  # noqa: E402
from app.core.auth import AuthenticatedUser, ClerkJWTVerifier  # noqa: E402
from app.core.config import Settings, get_settings  # noqa: E402
from app.core.rate_limit import _build_redis_client  # noqa: E402
from app.db import reset_database_cache  # noqa: E402
from app.main import app  # noqa: E402


class TestRedisHealthEndpoint(unittest.TestCase):
    """Verify auth, config checks, timeout/cleanup, and safe 503 responses on /health/redis."""

    def setUp(self) -> None:
        self._env_patch = patch.dict(
            os.environ,
            {
                "APP_ENV": "production",
                "DATABASE_URL": "sqlite:///:memory:",
                "CORS_ORIGINS": "https://ai-agent-team-five.vercel.app",
            },
            clear=True,
        )
        self._env_patch.start()
        reset_database_cache()
        app.dependency_overrides.clear()

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        reset_database_cache()
        self._env_patch.stop()

    @staticmethod
    def _configured_settings() -> Settings:
        return Settings(
            app_env="production",
            database_url="sqlite:///:memory:",
            cors_origins=("https://ai-agent-team-five.vercel.app",),
            clerk_issuer="https://ideal-lacewing-7591.clerk.accounts.dev",
            upstash_redis_rest_url="https://fake-redis.upstash.io",
            upstash_redis_rest_token="super-secret-upstash-token-12345",
        )

    def test_route_is_synchronous_def_not_async(self) -> None:
        self.assertFalse(inspect.iscoroutinefunction(redis_health_check))

    def test_requires_authentication_and_does_not_touch_redis(self) -> None:
        cfg = self._configured_settings()
        app.dependency_overrides[get_settings] = lambda: cfg
        app.dependency_overrides[get_jwt_verifier] = lambda: ClerkJWTVerifier(settings=cfg)
        with patch("app.api.health._build_redis_client") as mock_build:
            with TestClient(app) as client:
                missing_resp = client.get("/health/redis")
                self.assertEqual(missing_resp.status_code, 401)

                invalid_resp = client.get(
                    "/health/redis",
                    headers={"Authorization": "Bearer not.a.valid-jwt"},
                )
                self.assertEqual(invalid_resp.status_code, 401)

            mock_build.assert_not_called()

    def test_returns_503_when_clerk_is_not_configured(self) -> None:
        unconfigured = Settings(
            app_env="production",
            database_url="sqlite:///:memory:",
            cors_origins=("https://ai-agent-team-five.vercel.app",),
            upstash_redis_rest_url="https://fake-redis.upstash.io",
            upstash_redis_rest_token="super-secret-upstash-token-12345",
        )
        app.dependency_overrides[get_settings] = lambda: unconfigured
        app.dependency_overrides[get_jwt_verifier] = lambda: ClerkJWTVerifier(settings=unconfigured)
        with patch("app.api.health._build_redis_client") as mock_build:
            with TestClient(app) as client:
                resp = client.get(
                    "/health/redis",
                    headers={"Authorization": "Bearer aaa.bbb.ccc"},
                )
                self.assertEqual(resp.status_code, 503)
                self.assertEqual(
                    resp.json(),
                    {"detail": "Authentication service is not configured on the server."},
                )
            mock_build.assert_not_called()

    def test_returns_503_when_upstash_config_is_missing_or_partial(self) -> None:
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id="user_1")
        cases = (
            (None, None),
            ("https://fake-redis.upstash.io", None),
            (None, "super-secret-upstash-token-12345"),
        )
        for url, token in cases:
            with self.subTest(url_present=bool(url), token_present=bool(token)):
                cfg = Settings(
                    app_env="production",
                    database_url="sqlite:///:memory:",
                    cors_origins=("https://ai-agent-team-five.vercel.app",),
                    upstash_redis_rest_url=url,
                    upstash_redis_rest_token=token,
                )
                app.dependency_overrides[get_settings] = lambda c=cfg: c
                with patch("app.api.health._build_redis_client") as mock_build:
                    with TestClient(app) as client:
                        resp = client.get("/health/redis")
                        self.assertEqual(resp.status_code, 503)
                        self.assertEqual(
                            resp.json(),
                            {"detail": "Redis service is not configured."},
                        )
                    mock_build.assert_not_called()

    def test_returns_200_on_pong_and_closes_client(self) -> None:
        cfg = self._configured_settings()
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id="user_1")
        app.dependency_overrides[get_settings] = lambda: cfg

        mock_client = MagicMock()
        mock_client.ping.return_value = "PONG"

        with patch("app.api.health._build_redis_client", return_value=mock_client) as mock_build:
            with TestClient(app) as client:
                resp = client.get("/health/redis")
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(resp.json(), {"status": "ok", "redis": "reachable"})

            mock_build.assert_called_once_with(
                "https://fake-redis.upstash.io",
                "super-secret-upstash-token-12345",
            )
            mock_client.ping.assert_called_once_with()
            mock_client.close.assert_called_once_with()

    def test_real_redis_client_uses_5s_timeout_and_close_releases_http_client(self) -> None:
        redis_client = _build_redis_client(
            "https://fake-redis.upstash.io",
            "super-secret-upstash-token-12345",
        )
        try:
            self.assertEqual(redis_client._http._client.timeout, httpx.Timeout(5.0))
            self.assertFalse(redis_client._http._client.is_closed)
        finally:
            redis_client.close()
        self.assertTrue(redis_client._http._client.is_closed)

    def test_returns_safe_503_on_redis_error_without_leaking_secrets(self) -> None:
        cfg = self._configured_settings()
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id="user_1")
        app.dependency_overrides[get_settings] = lambda: cfg

        mock_client = MagicMock()
        mock_client.ping.side_effect = RuntimeError(
            "Connection failed to https://fake-redis.upstash.io with token super-secret-upstash-token-12345"
        )

        with patch("app.api.health._build_redis_client", return_value=mock_client):
            with TestClient(app) as client:
                resp = client.get("/health/redis")
                self.assertEqual(resp.status_code, 503)
                self.assertEqual(resp.json(), {"detail": "Redis service is unavailable."})
                self.assertNotIn("fake-redis.upstash.io", resp.text)
                self.assertNotIn("super-secret-upstash-token-12345", resp.text)
                self.assertNotIn("Connection failed", resp.text)
            mock_client.close.assert_called_once_with()

    def test_returns_safe_503_on_unexpected_ping_response(self) -> None:
        cfg = self._configured_settings()
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id="user_1")
        app.dependency_overrides[get_settings] = lambda: cfg

        for bad_response in (None, "ERROR", 123):
            with self.subTest(bad_response=bad_response):
                mock_client = MagicMock()
                mock_client.ping.return_value = bad_response
                with patch("app.api.health._build_redis_client", return_value=mock_client):
                    with TestClient(app) as client:
                        resp = client.get("/health/redis")
                        self.assertEqual(resp.status_code, 503)
                        self.assertEqual(resp.json(), {"detail": "Redis service is unavailable."})
                    mock_client.close.assert_called_once_with()

    def test_health_endpoint_unchanged_and_openapi_documents_redis_health(self) -> None:
        with TestClient(app) as client:
            health_resp = client.get("/health")
            self.assertEqual(health_resp.status_code, 200)
            self.assertEqual(
                health_resp.json(),
                {
                    "status": "ok",
                    "service": "AI Agent Team Backend",
                    "version": "0.1.0",
                },
            )
            spec = client.get("/openapi.json").json()
            self.assertIn("/health", spec["paths"])
            self.assertIn("/health/redis", spec["paths"])
            redis_op = spec["paths"]["/health/redis"]["get"]
            self.assertEqual(redis_op.get("security"), [{"HTTPBearer": []}])


if __name__ == "__main__":
    unittest.main()
