"""Secrets scanner — detects and redacts secrets from agent outputs."""

import re

PATTERNS = {
    "aws_access_key":    r"AKIA[0-9A-Z]{16}",
    "github_token":      r"gh[pousr]_[A-Za-z0-9_]{36,255}",
    "generic_api_key":   r"(?i)(api[_-]?key|apikey|secret[_-]?key)\s*[:=]\s*['\"]?([a-zA-Z0-9_\-]{20,})",
    "private_key":       r"-----BEGIN\s+(RSA\s+|EC\s+|OPENSSH\s+)?PRIVATE KEY-----",
    "jwt":               r"eyJ[A-Za-z0-9-_=]+\.eyJ[A-Za-z0-9-_=]+\.[A-Za-z0-9-_.+/=]*",
    "connection_string": r"(postgres|mysql|mongodb|redis)://[^\s]+@[^\s]+",
    "password_field":    r"(?i)(password|passwd|pwd)\s*[:=]\s*['\"]?([^\s'\"]{8,})",
    "bearer_token":      r"Bearer\s+[A-Za-z0-9\-._~+/]+=*",
}

REDACTED = "***REDACTED***"


def redact(text: str) -> str:
    """Redact all detected secrets from text."""
    for name, pattern in PATTERNS.items():
        text = re.sub(pattern, f"[{name}:{REDACTED}]", text)
    return text


def has_secrets(text: str) -> bool:
    """Check if text contains any secrets."""
    return any(re.search(p, text) for p in PATTERNS.values())
