"""API authentication middleware."""

import os
import hmac
import logging

logger = logging.getLogger("sma.auth")

CLUSTER_API_KEY = os.environ.get("SMA_CLUSTER_API_KEY", "")
USER_API_KEY = os.environ.get("SMA_USER_API_KEY", "")


def check_cluster_auth(headers) -> bool:
    if not CLUSTER_API_KEY:
        return True
    token = headers.get("X-API-Key", "") or headers.get("x-api-key", "")
    return hmac.compare_digest(token, CLUSTER_API_KEY)


def check_user_auth(headers) -> bool:
    if not USER_API_KEY:
        return True
    token = headers.get("X-API-Key", "") or headers.get("x-api-key", "")
    if hmac.compare_digest(token, USER_API_KEY):
        return True
    auth = headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return hmac.compare_digest(auth[7:], USER_API_KEY)
    return False


def get_username(headers) -> str:
    return headers.get("X-User", "") or headers.get("x-user", "") or "anonymous"
