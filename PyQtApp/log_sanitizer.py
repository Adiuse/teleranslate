"""Small, dependency-free redaction helpers for application logs."""

from __future__ import annotations

import re


_SECRET_ASSIGNMENT = re.compile(
    r"""(?ix)
    \b(
        api[_ -]?hash|api[_ -]?key|password|passwd|secret|
        access[_ -]?token|refresh[_ -]?token|token|
        authorization|phone(?:[_ -]?number)?|
        session(?:[_ -]?(?:name|string|key))?|bot[_ -]?token
    )\b
    (\s*[:=]\s*)
    (?:"[^"]*"|'[^']*'|[^\s,;]+)
    """
)
_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*")
_PROXY_CREDENTIALS = re.compile(
    r"(?i)\b(socks[45]?|https?)://[^/@\s:]+:[^/@\s]+@"
)
_TELEGRAM_BOT_TOKEN = re.compile(r"\b\d{5,}:[A-Za-z0-9_-]{20,}\b")


def sanitize_log_message(message: object) -> str:
    """Redact common credentials and cap pathological log payloads."""
    text = str(message)
    text = _SECRET_ASSIGNMENT.sub(lambda match: f"{match.group(1)}{match.group(2)}[REDACTED]", text)
    text = _BEARER.sub("Bearer [REDACTED]", text)
    text = _PROXY_CREDENTIALS.sub(lambda match: f"{match.group(1)}://[REDACTED]@", text)
    text = _TELEGRAM_BOT_TOKEN.sub("[REDACTED_BOT_TOKEN]", text)
    if len(text) > 4000:
        text = text[:4000] + "…[truncated]"
    return text
