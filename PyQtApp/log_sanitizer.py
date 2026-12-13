"""Small, dependency-free redaction helpers for application logs."""

from __future__ import annotations

import re


_SECRET_ASSIGNMENT = re.compile(
    r"""(?ix)
    \b(
        api[_ -]?hash|api[_ -]?key|client[_ -]?secret|auth[_ -]?key|
        password|passwd|secret|key|signature|sig|cookie|csrf|
        access[_ -]?token|refresh[_ -]?token|token|
        authorization|phone(?:[_ -]?number)?|phone[_ -]?code|
        verification[_ -]?code|login[_ -]?code|otp|
        two[_ -]?factor[_ -]?password|2fa[_ -]?password|
        proxy[_ -]?user(?:name)?|telegram[_ -]?username|username|
        session(?:[_ -]?(?:name|string|key|file|data))?|bot[_ -]?token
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
_IDENTIFIER = re.compile(r"(?i)\b(?:chat|user|entity|message)[ _-]?id\s*[:= ]\s*-?\d{3,}")
_PERSIAN_CHAT = re.compile(r"چت(?:\s+[\w-]+){0,3}\s+(?:'[^']*'|\"[^\"]*\"|-?\d{3,})")
_GENERIC_ID = re.compile(r"(?i)\bID\s*[:=]\s*-?\d{3,}")
_CHAT_SLUG = re.compile(r"(?i)\bchat[-_][\w-]*\d[\w-]*")
_ENGLISH_CHAT = re.compile(
    r"(?i)\bchat(?:\s+(?:info|history|selected|active))?\s*(?:[:=]\s*|\s+)(?:'[^']*'|\"[^\"]*\"|-?\d{3,})"
)
_MESSAGE_VALUE = re.compile(r"(?i)\bmessage\s+-?\d{3,}")
_PERSIAN_TELEGRAM_ID = re.compile(r"شناسه\s+تلگرامی\s+\d{3,}")
_PERSIAN_TELEGRAM_ID_LABEL = re.compile(r"(?i)ID\s+تلگرام\s*[:=]\s*\d{3,}")
_TELEGRAM_USERNAME = re.compile(r"(?<![\w\]])@[A-Za-z0-9_]{5,}")
_PHONE_NUMBER = re.compile(r"(?<![\w])\+\d[\d .()\-]{5,}\d(?!\w)")
_QUOTED_PATH = re.compile(r"""(?i)(["'])(?:/[^\r\n"']+|[A-Z]:\\[^\r\n"']+)\1""")
_PERSIAN_LABELED_PATH = re.compile(
    r"مسیر(?:\s+[\w‌-]+){0,4}\s*[:=]\s*(?:'[^']*'|\"[^\"]*\"|/[^\r\n,;]+|[A-Z]:\\\\[^\r\n,;]+)"
)
_LABELED_PATH = re.compile(
    r"""(?ix)
    \b(?:model|session|log|data|cache|file|directory|folder|script)?[_ -]?path
    \s*[:=]\s*
    (?:"[^"]*"|'[^']*'|/(?:[^\r\n,;]+)|[A-Z]:\\[^\r\n,;]+)
    """
)
_POSIX_PATH = re.compile(r"(?<![:/\w])/(?:[^/\s]+/)*[^/\s]+")
_WINDOWS_PATH = re.compile(r"(?i)\b[A-Z]:\\(?:[^\\\s]+\\)*[^\\\s]+")


def sanitize_log_message(message: object) -> str:
    """Redact credentials, Telegram identifiers and private filesystem paths."""
    text = str(message)
    # Redact bearer credentials before the generic authorization assignment
    # pattern consumes the "Bearer" scheme token.
    text = _BEARER.sub("Bearer [REDACTED]", text)
    text = _SECRET_ASSIGNMENT.sub(lambda match: f"{match.group(1)}{match.group(2)}[REDACTED]", text)
    text = _PROXY_CREDENTIALS.sub(lambda match: f"{match.group(1)}://[REDACTED]@", text)
    text = _TELEGRAM_BOT_TOKEN.sub("[REDACTED_BOT_TOKEN]", text)
    text = _IDENTIFIER.sub("[REDACTED_ID]", text)
    text = _PERSIAN_CHAT.sub("چت [REDACTED]", text)
    text = _GENERIC_ID.sub("ID: [REDACTED_ID]", text)
    text = _ENGLISH_CHAT.sub("chat [REDACTED_ID]", text)
    text = _CHAT_SLUG.sub("chat-[REDACTED_ID]", text)
    text = _MESSAGE_VALUE.sub("message [REDACTED_ID]", text)
    text = _PERSIAN_TELEGRAM_ID.sub("شناسه تلگرامی [REDACTED_ID]", text)
    text = _PERSIAN_TELEGRAM_ID_LABEL.sub("ID تلگرام: [REDACTED_ID]", text)
    text = _TELEGRAM_USERNAME.sub("@[REDACTED]", text)
    text = _PHONE_NUMBER.sub("[REDACTED_PHONE]", text)
    text = _PERSIAN_LABELED_PATH.sub("مسیر [PATH_REDACTED]", text)
    text = _QUOTED_PATH.sub("[PATH_REDACTED]", text)
    text = _LABELED_PATH.sub("path=[PATH_REDACTED]", text)
    text = _POSIX_PATH.sub("[PATH_REDACTED]", text)
    text = _WINDOWS_PATH.sub("[PATH_REDACTED]", text)
    if len(text) > 4000:
        text = text[:4000] + "…[truncated]"
    return text
