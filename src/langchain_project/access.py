"""Who may spend the owner's Claude API credit, and how much of it."""

import os
import threading
import time
from collections import deque
from contextlib import contextmanager

import jwt
from fastapi import HTTPException, Request

IDENTITY_HEADERS = ("x-cursor-identity-v2", "x-cursor-identity")
LOCAL_VIEWER = "local-dev"

MAX_JOBS_PER_VIEWER_PER_HOUR = 20
MAX_JOBS_PER_HOUR = 60
MAX_CONCURRENT_JOBS = 1

_jwks_client: jwt.PyJWKClient | None = None
_jwks_lock = threading.Lock()


def _is_local() -> bool:
    return not (os.getenv("CURSOR_APP_ID") or os.getenv("VERCEL"))


def _jwks() -> jwt.PyJWKClient:
    global _jwks_client
    with _jwks_lock:
        if _jwks_client is None:
            issuer = os.environ["CURSOR_APP_IDENTITY_ISSUER"].rstrip("/")
            _jwks_client = jwt.PyJWKClient(f"{issuer}/keys", cache_keys=True, timeout=10)
        return _jwks_client


def require_viewer(request: Request) -> str:
    """Return the stable id of the signed-in viewer the hosting gate vouched for, or refuse the request."""
    token = next((request.headers[name] for name in IDENTITY_HEADERS if request.headers.get(name)), None)
    if token is None and _is_local():
        return LOCAL_VIEWER

    app_id = os.getenv("CURSOR_APP_ID")
    issuer = (os.getenv("CURSOR_APP_IDENTITY_ISSUER") or "").rstrip("/")
    if not token or not app_id or not issuer:
        raise HTTPException(401, "Sign in to use the summarizer.")
    try:
        key = _jwks().get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            key.key,
            algorithms=["RS256"],
            audience=app_id,
            options={"require": ["exp", "iat", "iss", "aud", "sub"]},
        )
    except jwt.PyJWTError:
        raise HTTPException(401, "Sign in to use the summarizer.")
    if str(claims["iss"]).rstrip("/") != issuer or not claims["sub"]:
        raise HTTPException(401, "Sign in to use the summarizer.")
    return str(claims["sub"])


class ModelQuota:
    """Caps Claude jobs per viewer and per server instance, and runs one at a time."""

    def __init__(self):
        self._lock = threading.Lock()
        self._running = threading.BoundedSemaphore(MAX_CONCURRENT_JOBS)
        self._by_viewer: dict[str, deque[float]] = {}
        self._all: deque[float] = deque()

    @staticmethod
    def _prune(times: deque[float], now: float) -> None:
        while times and now - times[0] > 3600:
            times.popleft()

    @contextmanager
    def job(self, viewer: str):
        now = time.monotonic()
        with self._lock:
            for times in self._by_viewer.values():
                self._prune(times, now)
            self._by_viewer = {v: t for v, t in self._by_viewer.items() if t}
            self._prune(self._all, now)
            mine = self._by_viewer.setdefault(viewer, deque())
            if len(mine) >= MAX_JOBS_PER_VIEWER_PER_HOUR or len(self._all) >= MAX_JOBS_PER_HOUR:
                raise HTTPException(429, "You've reached the hourly limit for summaries. Try again later.")
            if not self._running.acquire(blocking=False):
                raise HTTPException(429, "Another summary is still running. Try again when it finishes.")
            mine.append(now)
            self._all.append(now)
        try:
            yield
        finally:
            self._running.release()


model_quota = ModelQuota()
