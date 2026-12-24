"""API authentication middleware."""

import os
import hmac
import logging

logger = logging.getLogger("sma.auth")

CLUSTER_API_KEY = os.environ.get("SMA_CLUSTER_API_KEY", "")
USER_API_KEY = os.environ.get("SMA_USER_API_KEY", "")


def _matches(token: str, expected: str) -> bool:
    # Compare bytes: compare_digest raises on non-ASCII str
    return hmac.compare_digest(token.encode(), expected.encode())


def check_cluster_auth(headers) -> bool:
    return not CLUSTER_API_KEY or _matches(headers.get("X-API-Key", ""), CLUSTER_API_KEY)


def check_user_auth(headers) -> bool:
    if not USER_API_KEY:
        return True
    if _matches(headers.get("X-API-Key", ""), USER_API_KEY):
        return True
    auth = headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return _matches(auth[7:], USER_API_KEY)
    return False


def bind_host() -> str:
    """Listen on all interfaces only when API keys are set; SMA_BIND_HOST overrides."""
    explicit = os.environ.get("SMA_BIND_HOST")
    if explicit:
        return explicit
    if USER_API_KEY and CLUSTER_API_KEY:
        return "0.0.0.0"
    logger.warning("SMA_USER_API_KEY / SMA_CLUSTER_API_KEY not set: listening on 127.0.0.1 only")
    return "127.0.0.1"


MAX_BODY = 5 * 1024 * 1024


def read_raw_body(handler) -> bytes | None:
    """Read the request body, or return None if its length is invalid or over MAX_BODY."""
    try:
        length = int(handler.headers.get("Content-Length", 0))
    except ValueError:
        return None
    return handler.rfile.read(length) if 0 <= length <= MAX_BODY else None


def get_username(headers) -> str:
    return headers.get("X-User", "") or headers.get("x-user", "") or "anonymous"


def send_cors_headers(handler):
    """Allow one browser origin, and only if SMA_CORS_ORIGIN is set (same-origin otherwise)."""
    origin = os.environ.get("SMA_CORS_ORIGIN")
    if origin:
        handler.send_header("Access-Control-Allow-Origin", origin)
        handler.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        handler.send_header("Access-Control-Allow-Headers", "Content-Type, X-API-Key, Authorization")
