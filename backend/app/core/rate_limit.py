"""Lightweight fixed-window rate limiting for sensitive endpoints.

In-memory and per-process: adequate for single-worker deployments and for
blunting brute-force/login-stuffing on the auth endpoints. For multi-worker
or multi-host deployments, swap the storage for Redis (the settings already
expose RATE_LIMIT_REQUESTS / RATE_LIMIT_WINDOW_SECONDS).
"""

import time
from collections import defaultdict

from fastapi import HTTPException, Request, status


class FixedWindowRateLimiter:
    """Fixed-window rate limiter keyed by client IP and request path."""

    def __init__(self, max_requests: int, window_seconds: int):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[tuple[str, str], list[float]] = defaultdict(list)

    async def __call__(self, request: Request) -> None:
        client = request.client.host if request.client else "unknown"
        key = (client, request.url.path)
        now = time.monotonic()

        hits = [t for t in self._hits[key] if now - t < self.window_seconds]
        if len(hits) >= self.max_requests:
            retry_after = max(1, int(self.window_seconds - (now - hits[0])))
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please slow down.",
                headers={"Retry-After": str(retry_after)},
            )
        hits.append(now)
        self._hits[key] = hits


# Stricter limits than the generic setting: credential endpoints are the
# brute-force target.
login_rate_limit = FixedWindowRateLimiter(max_requests=10, window_seconds=60)
register_rate_limit = FixedWindowRateLimiter(max_requests=5, window_seconds=60)