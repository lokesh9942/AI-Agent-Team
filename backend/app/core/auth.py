"""Clerk JWKS JWT verification for FastAPI endpoints (Day 14 Step 3)."""

from __future__ import annotations

import http.client
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

import jwt
from jwt import PyJWKClient, PyJWKClientConnectionError, PyJWKClientError

from app.core.config import Settings, get_settings

ALLOWED_JWT_ALGORITHMS: tuple[str, ...] = ("RS256", "RS384", "RS512", "PS256")
MAX_USER_ID_LENGTH = 128

_JWKS_CACHE_LOCK = threading.Lock()
_JWKS_CLIENTS: dict[tuple[str, float], PyJWKClient] = {}


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Prevent unsafe HTTP redirects when resolving local loopback JWKS endpoints."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        del req, fp, code, msg, headers, newurl
        return None


class _LoopbackNoProxyJWKClient(PyJWKClient):
    """PyJWKClient variant that bypasses OS HTTP proxies for localhost/127.0.0.1 test servers."""

    def fetch_data(self) -> Any:
        try:
            req = urllib.request.Request(url=self.uri, headers=self.headers)
            handlers: list[Any] = [urllib.request.ProxyHandler({}), _NoRedirectHandler()]
            if self.ssl_context is not None:
                handlers.append(urllib.request.HTTPSHandler(context=self.ssl_context))
            opener = urllib.request.build_opener(*handlers)
            with opener.open(req, timeout=self.timeout) as response:
                jwk_set = json.load(response)
        except (urllib.error.URLError, TimeoutError, http.client.HTTPException) as exc:
            if isinstance(exc, urllib.error.HTTPError):
                exc.close()
            raise PyJWKClientConnectionError(
                f'Fail to fetch data from the url, err: "{exc}"'
            ) from exc

        jwk_set = self._as_jwk_set_payload(jwk_set)
        if self.jwk_set_cache is not None:
            self.jwk_set_cache.put(jwk_set)
        self._last_successful_fetch = time.monotonic()
        return jwk_set


@dataclass(frozen=True)
class AuthenticatedUser:
    """Verified identity extracted from a Clerk session JWT."""

    user_id: str
    issuer: str | None = None
    authorized_party: str | None = None


class AuthenticationError(Exception):
    """Raised when JWT verification fails or authentication is misconfigured."""

    def __init__(self, detail: str, *, status_code: int = 401) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def _get_cached_jwk_client(jwks_url: str, cache_ttl_seconds: float) -> PyJWKClient:
    """Return a thread-safe cached PyJWKClient for Clerk public keys."""
    key = (jwks_url, float(cache_ttl_seconds))
    parsed = urllib.parse.urlparse(jwks_url)
    client_cls = (
        _LoopbackNoProxyJWKClient
        if (parsed.hostname or "").lower() in {"127.0.0.1", "localhost", "::1"}
        else PyJWKClient
    )
    with _JWKS_CACHE_LOCK:
        client = _JWKS_CLIENTS.get(key)
        if client is None:
            client = client_cls(
                jwks_url,
                cache_keys=True,
                max_cached_keys=16,
                cache_jwk_set=True,
                lifespan=float(cache_ttl_seconds),
                timeout=10.0,
                cooldown_duration=5.0,
            )
            _JWKS_CLIENTS[key] = client
        return client


def clear_jwks_cache() -> None:
    """Clear cached PyJWKClient instances (useful in tests)."""
    with _JWKS_CACHE_LOCK:
        _JWKS_CLIENTS.clear()


class ClerkJWTVerifier:
    """Verifies Clerk RS256/PS256 Bearer JWTs against the Clerk JWKS endpoint."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        jwk_client: PyJWKClient | None = None,
    ) -> None:
        self._settings = settings
        self._jwk_client = jwk_client

    def _effective_settings(self) -> Settings:
        return self._settings if self._settings is not None else get_settings()

    def verify_token(self, token: str | None) -> AuthenticatedUser:
        """Verify a raw Bearer JWT string and return the authenticated Clerk user."""
        if not isinstance(token, str) or not token.strip():
            raise AuthenticationError("Authentication required. Provide a Bearer token.", status_code=401)
        clean_token = token.strip()
        if len(clean_token.split(".")) != 3:
            raise AuthenticationError("Malformed authentication token.", status_code=401)

        settings = self._effective_settings()
        jwks_url = settings.resolved_clerk_jwks_url
        if not settings.has_clerk_auth_config or not jwks_url or not settings.clerk_issuer:
            raise AuthenticationError(
                "Authentication service is not configured on the server.",
                status_code=503,
            )

        try:
            header = jwt.get_unverified_header(clean_token)
        except jwt.InvalidTokenError as exc:
            raise AuthenticationError("Malformed authentication token header.", status_code=401) from exc

        alg = header.get("alg")
        if not isinstance(alg, str) or alg not in ALLOWED_JWT_ALGORITHMS:
            raise AuthenticationError("Unsupported authentication token algorithm.", status_code=401)

        jwk_client = (
            self._jwk_client
            if self._jwk_client is not None
            else _get_cached_jwk_client(jwks_url, settings.clerk_jwks_cache_ttl_seconds)
        )

        try:
            signing_key = jwk_client.get_signing_key_from_jwt(clean_token)
        except PyJWKClientConnectionError as exc:
            raise AuthenticationError(
                "Authentication key service is temporarily unavailable.",
                status_code=503,
            ) from exc
        except PyJWKClientError as exc:
            raise AuthenticationError("Unable to verify token signing key.", status_code=401) from exc
        except Exception as exc:
            raise AuthenticationError("Unable to verify authentication token key.", status_code=401) from exc

        decode_options: dict[str, object] = {
            "verify_signature": True,
            "verify_exp": True,
            "verify_nbf": True,
            "verify_iss": True,
            "verify_aud": bool(settings.clerk_audience),
            "require": ["exp", "sub", "iss"],
        }

        try:
            payload = jwt.decode(
                clean_token,
                signing_key.key,
                algorithms=list(ALLOWED_JWT_ALGORITHMS),
                issuer=settings.clerk_issuer,
                audience=settings.clerk_audience,
                leeway=5,
                options=decode_options,
            )
        except jwt.ExpiredSignatureError as exc:
            raise AuthenticationError("Session token has expired. Please sign in again.", status_code=401) from exc
        except jwt.InvalidIssuerError as exc:
            raise AuthenticationError("Invalid authentication token issuer.", status_code=401) from exc
        except jwt.InvalidAudienceError as exc:
            raise AuthenticationError("Invalid authentication token audience.", status_code=401) from exc
        except jwt.InvalidTokenError as exc:
            raise AuthenticationError("Invalid authentication token.", status_code=401) from exc

        raw_sub = payload.get("sub")
        cleaned_sub = raw_sub.strip() if isinstance(raw_sub, str) else ""
        if (
            not cleaned_sub
            or len(cleaned_sub) > MAX_USER_ID_LENGTH
            or any(ch.isspace() or ord(ch) < 32 for ch in cleaned_sub)
        ):
            raise AuthenticationError("Authentication token is missing a valid subject.", status_code=401)

        azp = payload.get("azp")
        normalized_azp = azp.strip().rstrip("/") if isinstance(azp, str) and azp.strip() else None
        if settings.clerk_authorized_parties:
            if not normalized_azp or normalized_azp not in settings.clerk_authorized_parties:
                raise AuthenticationError("Authentication token origin is not authorized.", status_code=401)

        return AuthenticatedUser(
            user_id=cleaned_sub,
            issuer=str(payload.get("iss", "")).strip() or None,
            authorized_party=normalized_azp,
        )
