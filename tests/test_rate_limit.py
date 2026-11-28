"""Tests for the authentication sliding-window rate limiter."""
import pytest
from fastapi import HTTPException

from src.auth import rate_limit


def test_limiter_allows_up_to_limit_then_blocks():
    limiter = rate_limit.SlidingWindowRateLimiter(limit=2, window_seconds=60)

    limiter.check("client-a")
    limiter.check("client-a")

    with pytest.raises(HTTPException) as exc_info:
        limiter.check("client-a")

    assert exc_info.value.status_code == 429
    assert exc_info.value.detail["error"] == "rate_limited"
    assert int(exc_info.value.headers["Retry-After"]) >= 1


def test_limiter_keeps_keys_independent():
    limiter = rate_limit.SlidingWindowRateLimiter(limit=1, window_seconds=60)

    limiter.check("client-a")
    limiter.check("client-b")  # must not be affected by client-a

    with pytest.raises(HTTPException):
        limiter.check("client-a")


def test_limiter_window_expiry_and_reset(monkeypatch):
    clock = {"now": 1000.0}
    monkeypatch.setattr(rate_limit.time, "monotonic", lambda: clock["now"])
    limiter = rate_limit.SlidingWindowRateLimiter(limit=1, window_seconds=30)

    limiter.check("client-a")
    with pytest.raises(HTTPException):
        limiter.check("client-a")

    clock["now"] += 31
    limiter.check("client-a")  # window rolled over

    limiter.reset()
    limiter.check("client-a")
