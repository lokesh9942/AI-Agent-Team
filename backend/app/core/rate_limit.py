"""Distributed Upstash Redis rate limiting with fail-closed production safety (Day 14)."""

from __future__ import annotations

import hashlib
import ipaddress
import logging
import math
import os
import threading
import time
import urllib.parse
from dataclasses import dataclass

import httpx
from fastapi import HTTPException, Request, status
from upstash_ratelimit import Ratelimit, SlidingWindow
from upstash_redis import Redis

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)


def _log_rate_limit_unavailable(
    *,
    reason: str,
    check: str | None = None,
    exc: BaseException | None = None,
) -> None:
    """Log Redis rate-limiter unavailability using fixed allowlisted fields only."""
    fields: dict[str, object] = {
        "event": "rate_limit_unavailable",
        "reason": reason,
    }
    if check is not None:
        fields["check"] = check
    if exc is not None:
        fields["exception_type"] = type(exc).__name__
    fields["http_status"] = 503
    logger.warning("%s", " ".join(f"{key}={value}" for key, value in fields.items()))


@dataclass(frozen=True)
class RateLimitDecision:
    """Result returned after evaluating distributed rate limits."""

    allowed: bool
    limit: int
    remaining: int
    reset_timestamp: float
    retry_after_seconds: int
    bypassed_in_dev: bool = False

    def response_headers(self) -> dict[str, str]:
        """Return standard rate-limit HTTP headers."""
        headers = {
            "X-RateLimit-Limit": str(self.limit),
            "X-RateLimit-Remaining": str(max(0, self.remaining)),
            "X-RateLimit-Reset": str(int(math.ceil(self.reset_timestamp))),
        }
        if not self.allowed:
            headers["Retry-After"] = str(max(1, self.retry_after_seconds))
        return headers


def _parse_valid_ip(candidate: str) -> str | None:
    """Validate and normalize a forwarded IPv4/IPv6 header candidate."""
    cleaned = candidate.strip()
    if not cleaned:
        return None
    try:
        return str(ipaddress.ip_address(cleaned))[:128]
    except ValueError:
        return None


def _extract_rightmost_forwarded_ip(raw_header: str) -> str | None:
    """Extract the rightmost valid IP from X-Forwarded-For (proxy-appended, not client-spoofed prefix)."""
    for part in reversed(raw_header.split(",")):
        parsed = _parse_valid_ip(part)
        if parsed is not None:
            return parsed
    return None


def extract_client_ip(request: Request, settings: Settings) -> str:
    """Resolve client IP safely, trusting forwarding headers only behind an explicit trusted proxy."""
    on_render = os.environ.get("RENDER", "").strip().lower() == "true"
    trust_proxy = settings.trust_proxy_headers or on_render
    if trust_proxy:
        if on_render:
            for header_name in ("true-client-ip", "cf-connecting-ip"):
                raw = request.headers.get(header_name)
                if raw:
                    parsed = _parse_valid_ip(raw)
                    if parsed is not None:
                        return parsed
        raw_xff = request.headers.get("x-forwarded-for")
        if raw_xff:
            parsed_xff = _extract_rightmost_forwarded_ip(raw_xff)
            if parsed_xff is not None:
                return parsed_xff
    if request.client and request.client.host:
        return str(request.client.host)[:128]
    return "unknown"


@dataclass
class _LimiterBundle:
    ip_burst: Ratelimit
    user_minute: Ratelimit
    user_day: Ratelimit


_BUNDLE_LOCK = threading.Lock()
_LIMITER_BUNDLES: dict[tuple[object, ...], _LimiterBundle] = {}


def clear_rate_limiter_cache() -> None:
    """Clear cached Redis/Ratelimit bundles (primarily for unit tests)."""
    with _BUNDLE_LOCK:
        _LIMITER_BUNDLES.clear()


def _build_redis_client(url: str, token: str) -> Redis:
    """Construct an Upstash REST Redis client with fast timeout and zero retry sleep."""
    client = Redis(
        url=url,
        token=token,
        rest_retries=0,
        rest_retry_interval=0.0,
        allow_telemetry=False,
    )
    # SyncHttpClient initializes timeout=None; bound network wait so failures fail closed quickly.
    sync_http = getattr(client, "_http", None)
    httpx_client = getattr(sync_http, "_client", None)
    if httpx_client is not None and hasattr(httpx_client, "timeout"):
        httpx_client.timeout = httpx.Timeout(5.0)
    return client


def _get_limiter_bundle(settings: Settings) -> _LimiterBundle:
    """Return a cached set of Upstash Ratelimit windows matching current settings."""
    assert settings.upstash_redis_rest_url and settings.upstash_redis_rest_token
    token_fingerprint = hashlib.sha256(
        settings.upstash_redis_rest_token.encode("utf-8")
    ).hexdigest()[:16]
    cache_key = (
        settings.upstash_redis_rest_url,
        token_fingerprint,
        settings.rate_limit_per_minute,
        settings.rate_limit_per_day,
        settings.rate_limit_ip_burst_requests,
        settings.rate_limit_ip_burst_window_seconds,
    )
    with _BUNDLE_LOCK:
        bundle = _LIMITER_BUNDLES.get(cache_key)
        if bundle is None:
            redis_client = _build_redis_client(
                settings.upstash_redis_rest_url,
                settings.upstash_redis_rest_token,
            )
            bundle = _LimiterBundle(
                ip_burst=Ratelimit(
                    redis=redis_client,
                    limiter=SlidingWindow(
                        max_requests=settings.rate_limit_ip_burst_requests,
                        window=settings.rate_limit_ip_burst_window_seconds,
                        unit="s",
                    ),
                    prefix="ai_agent:rl:ai:ip_burst",
                ),
                user_minute=Ratelimit(
                    redis=redis_client,
                    limiter=SlidingWindow(
                        max_requests=settings.rate_limit_per_minute,
                        window=60,
                        unit="s",
                    ),
                    prefix="ai_agent:rl:ai:user_1m",
                ),
                user_day=Ratelimit(
                    redis=redis_client,
                    limiter=SlidingWindow(
                        max_requests=settings.rate_limit_per_day,
                        window=86400,
                        unit="s",
                    ),
                    prefix="ai_agent:rl:ai:user_1d",
                ),
            )
            _LIMITER_BUNDLES[cache_key] = bundle
        return bundle


class UpstashRateLimitService:
    """Enforces per-user (minute + daily) and IP-burst limits via Upstash Redis."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        limiters_factory=None,
    ) -> None:
        self._settings = settings
        self._limiters_factory = limiters_factory

    def _effective_settings(self) -> Settings:
        return self._settings if self._settings is not None else get_settings()

    def check_ai_limit(self, *, user_id: str, client_ip: str) -> RateLimitDecision:
        """Check IP burst, per-user 1m, and per-user 1d limits; fail closed in production."""
        settings = self._effective_settings()
        clean_user = user_id.strip()
        clean_ip = (client_ip or "unknown").strip() or "unknown"

        if self._limiters_factory is None and not settings.has_upstash_config:
            if settings.can_use_rate_limit_dev_passthrough:
                now = time.time()
                return RateLimitDecision(
                    allowed=True,
                    limit=settings.rate_limit_per_minute,
                    remaining=settings.rate_limit_per_minute,
                    reset_timestamp=now + 60.0,
                    retry_after_seconds=0,
                    bypassed_in_dev=True,
                )
            _log_rate_limit_unavailable(reason="not_configured")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Rate limiting service is unavailable because Redis is not configured.",
            )

        active_check = "init"
        try:
            bundle = (
                self._limiters_factory(settings)
                if self._limiters_factory is not None
                else _get_limiter_bundle(settings)
            )
            checks = (
                ("ip_burst", "IP burst limit", bundle.ip_burst, urllib.parse.quote(clean_ip, safe="")),
                ("user_minute", "Per-minute limit", bundle.user_minute, urllib.parse.quote(clean_user, safe="")),
                ("user_day", "Daily limit", bundle.user_day, urllib.parse.quote(clean_user, safe="")),
            )

            now = time.time()
            most_restrictive: RateLimitDecision | None = None

            for check_name, label, limiter, identifier in checks:
                active_check = check_name
                res = limiter.limit(identifier)
                reset_ts = float(getattr(res, "reset", now + 60.0))
                retry_after = max(1, int(math.ceil(reset_ts - now)))
                decision = RateLimitDecision(
                    allowed=bool(res.allowed),
                    limit=int(res.limit),
                    remaining=int(res.remaining),
                    reset_timestamp=reset_ts,
                    retry_after_seconds=retry_after,
                )
                if not decision.allowed:
                    raise HTTPException(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        detail=f"{label} exceeded. Please wait {retry_after} seconds before retrying.",
                        headers=decision.response_headers(),
                    )
                if most_restrictive is None or decision.remaining < most_restrictive.remaining:
                    most_restrictive = decision

            assert most_restrictive is not None
            return most_restrictive
        except HTTPException:
            raise
        except Exception as exc:
            _log_rate_limit_unavailable(
                reason="redis_error",
                check=active_check,
                exc=exc,
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Rate limiting service is temporarily unavailable.",
            ) from exc
