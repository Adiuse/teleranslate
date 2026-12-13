"""Pure helpers for the local translation provider."""

from __future__ import annotations

import os
import re
import secrets
from pathlib import Path


LANGUAGE_NAMES = {
    "fa": "Persian",
    "zh": "Simplified Chinese",
    "zh-cn": "Simplified Chinese",
    "zh-hans": "Simplified Chinese",
    "zh-hans-cn": "Simplified Chinese",
    "zh-sg": "Simplified Chinese",
    "en": "English",
    "tr": "Turkish",
    "de": "German",
    "fr": "French",
    "es": "Spanish",
    "ru": "Russian",
    "ar": "Arabic",
    "ja": "Japanese",
    "ko": "Korean",
    "it": "Italian",
    "pt": "Portuguese",
    "pt-br": "Brazilian Portuguese",
    "hi": "Hindi",
    "ur": "Urdu",
    "nl": "Dutch",
    "pl": "Polish",
    "bn": "Bengali",
    "id": "Indonesian",
    "vi": "Vietnamese",
    "th": "Thai",
    "uk": "Ukrainian",
    "he": "Hebrew",
    "ms": "Malay",
    "ta": "Tamil",
    "te": "Telugu",
    "mr": "Marathi",
    "gu": "Gujarati",
    "km": "Khmer",
    "my": "Burmese",
    "tl": "Filipino",
    "cs": "Czech",
    "ro": "Romanian",
}


def language_name(language_code: str) -> str:
    """Return the full English language name expected by Hy-MT3."""
    code = (language_code or "").strip().lower().replace("_", "-")
    if not code:
        raise ValueError("کد زبان مقصد برای ترجمه محلی مشخص نشده است.")

    if code in LANGUAGE_NAMES:
        return LANGUAGE_NAMES[code]

    if code.startswith("zh-"):
        raise ValueError(
            "موتور محلی این نسخه فقط چینی ساده‌شده (zh / zh-CN / zh-Hans) را پشتیبانی می‌کند."
        )

    base_code = code.split("-", 1)[0]
    if base_code in LANGUAGE_NAMES:
        return LANGUAGE_NAMES[base_code]

    raise ValueError(
        f"کد زبان «{language_code}» در نگاشت زبان‌های موتور محلی تعریف نشده است."
    )


def build_translation_prompt(source_text: str, target_language: str) -> str:
    """Build a single-user-message prompt following Tencent's Hy-MT3 card."""
    if not source_text or not source_text.strip():
        raise ValueError("متن ورودی برای ترجمه خالی است.")

    prompt = (
        f"Translate the following text into {target_language}. "
        "Note that you should only output the translated result without any additional explanation.\n"
    )
    if target_language == "Simplified Chinese":
        prompt += "Use Simplified Chinese characters (简体中文), not Traditional Chinese characters.\n"
    prompt += (
        "Preserve line breaks, URLs, @usernames, hashtags, code, placeholders, numbers, "
        "emojis, and message formatting wherever possible. Keep every opaque marker ending in QXZ "
        "exactly once and unchanged; do not translate, split, or duplicate markers. "
        "Do not add commentary.\n\n"
    )
    return prompt + source_text


def is_persian_language_code(language_code: str) -> bool:
    """Recognize Persian language tags including regional variants such as fa-IR."""
    code = (language_code or "").strip().lower().replace("_", "-")
    return code == "persian" or code.split("-", 1)[0] == "fa"



def is_simplified_chinese_language_code(language_code: str) -> bool:
    """Recognize only Simplified Chinese tags accepted by this project."""
    code = (language_code or "").strip().lower().replace("_", "-")
    return code in {"zh", "zh-cn", "zh-hans", "zh-hans-cn", "zh-sg"}


_PROTECTED_TEXT_PATTERN = re.compile(
    r"[^\s]*ZXQKEEP[^\s]*"
    r"|\x60{3}[\s\S]*?\x60{3}"
    r"|\x60[^\x60\r\n]+\x60"
    r"|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
    r"|(?:https?://|www\.)[^\s<>()]+"
    r"|(?<![\w])@[A-Za-z0-9_]{2,}"
    r"|(?<![\w])#[A-Za-z0-9_\u0080-\uFFFF]+"
    r"|\{\{[^{}\r\n]+\}\}"
    r"|\$\{[^{}\r\n]+\}"
    r"|\{[A-Za-z_][A-Za-z0-9_.-]*\}"
    r"|<[^>\s]+>"
    r"|%[0-9$]*[sdif]"
)
_FORMATTING_PATTERN = re.compile(
    r"(?m:^[ \t]{0,3}(?:[-*+][ \t]+|\d+[.)][ \t]+|>[ \t]?))"
    r"|(?:\*\*|__|~~|\|\|)"
    r"|(?<!\*)\*(?!\*)"
    r"|(?<!\w)_(?=\w)|(?<=\w)_(?!\w)"
    r"|[\"'“”‘’«»「」『』]"
)
_NUMBER_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_])\d+(?:[.,:/-]\d+)*(?![A-Za-z0-9_])"
)
_LINE_BREAK_PATTERN = re.compile(r"\r\n|\r|\n")
_EMOJI_BASE = r"[\u00A9\u00AE\u203C\u2049\u2122\u2139\u2194-\u21FF\u2300-\u23FF\u24C2\u25AA-\u27BF\U0001F300-\U0001FAFF]"
_EMOJI_COMPONENT = rf"{_EMOJI_BASE}(?:\uFE0F|\uFE0E)?[\U0001F3FB-\U0001F3FF]?"
_EMOJI_PATTERN = re.compile(
    r"(?:"
    r"[\U0001F1E6-\U0001F1FF]{2}"
    r"|[0-9#*]\uFE0F?\u20E3"
    r"|\U0001F3F4[\U000E0020-\U000E007E]+\U000E007F"
    rf"|{_EMOJI_COMPONENT}(?:\u200D{_EMOJI_COMPONENT})*"
    r")"
)
_MARKER_RE = re.compile(r"ZXQKEEP[0-9A-F]{16}\d{6}QXZ")


def protect_translation_tokens(source_text: str) -> tuple[str, dict[str, str]]:
    """Replace formatting-sensitive spans with per-request, collision-resistant markers."""
    if not source_text:
        return source_text, {}

    marker_prefix = f"ZXQKEEP{secrets.token_hex(8).upper()}"
    while marker_prefix in source_text:
        marker_prefix = f"ZXQKEEP{secrets.token_hex(8).upper()}"

    protected: dict[str, str] = {}

    def replace_match(match: re.Match[str]) -> str:
        index = len(protected)
        if index > 999999:
            raise ValueError("تعداد بخش‌های محافظت‌شده متن بیش از حد مجاز است.")
        marker = f"{marker_prefix}{index:06d}QXZ"
        protected[marker] = match.group(0)
        return marker

    protected_text = _PROTECTED_TEXT_PATTERN.sub(replace_match, source_text)
    protected_text = _FORMATTING_PATTERN.sub(replace_match, protected_text)
    protected_text = _LINE_BREAK_PATTERN.sub(replace_match, protected_text)
    # Emoji/keycap sequences must be captured before the general number matcher.
    protected_text = _EMOJI_PATTERN.sub(replace_match, protected_text)
    protected_text = _NUMBER_PATTERN.sub(replace_match, protected_text)
    return protected_text, protected


def restore_translation_tokens(
    translated_text: str,
    protected_tokens: dict[str, str],
) -> str:
    """Validate the complete marker set before restoring any protected source spans."""
    if not isinstance(translated_text, str):
        raise TypeError("خروجی مدل برای بازیابی Markerها باید متن باشد.")
    if not isinstance(protected_tokens, dict):
        raise TypeError("جدول Markerهای محافظت‌شده معتبر نیست.")

    expected = set(protected_tokens)
    if any(not isinstance(marker, str) or not _MARKER_RE.fullmatch(marker) for marker in expected):
        raise ValueError("ساختار داخلی Marker محافظت‌شده معتبر نیست.")

    prefixes = {marker[:-9] for marker in expected}

    # The reserved namespace must never appear in model output except as
    # one of this request's exact expected markers. This also catches malformed
    # or partial markers, including when the source had no protected tokens.
    for occurrence in re.finditer("ZXQKEEP", translated_text):
        position = occurrence.start()
        matching_prefix = next(
            (
                prefix for prefix in prefixes
                if translated_text.startswith(prefix, position)
            ),
            None,
        )
        if matching_prefix is None:
            raise ValueError(
                "مدل Marker ناشناخته یا ناقصی تولید کرده است؛ خروجی برای حفظ یکپارچگی رد شد."
            )
        candidate = translated_text[
            position:position + len(matching_prefix) + 9
        ]
        if candidate not in expected:
            raise ValueError(
                "ساختار یک Marker در خروجی مدل تغییر کرده است؛ خروجی رد شد."
            )

    # Reject markers invented by the model, including valid-looking markers from
    # another request. A random per-request nonce prevents source-text collisions.
    found_markers = _MARKER_RE.findall(translated_text)
    if set(found_markers) - expected:
        raise ValueError("مدل Marker ناشناخته‌ای تولید کرده است؛ خروجی برای حفظ یکپارچگی رد شد.")
    if len(found_markers) != len(expected) or set(found_markers) != expected:
        raise ValueError(
            "مدل یک یا چند Marker را حذف، تکرار یا تغییر داده است؛ "
            "خروجی برای جلوگیری از خراب‌شدن پیام رد شد."
        )

    # Catch partially edited markers (for example a nonce followed by spaces or
    # a changed suffix) that would not match the complete marker expression.
    for prefix in prefixes:
        occurrences = [
            match.start()
            for match in re.finditer(re.escape(prefix), translated_text)
        ]
        expected_for_prefix = {
            marker for marker in expected if marker.startswith(prefix)
        }
        if len(occurrences) != len(expected_for_prefix):
            raise ValueError("یک Marker ناقص یا دست‌کاری‌شده در خروجی مدل شناسایی شد.")
        for position in occurrences:
            candidate = translated_text[position:position + len(prefix) + 9]
            if candidate not in expected_for_prefix:
                raise ValueError("ساختار یک Marker در خروجی مدل تغییر کرده است.")

    # Restore only after every marker has passed integrity validation.
    for marker, original in protected_tokens.items():
        translated_text = translated_text.replace(marker, original, 1)
    return translated_text


def _read_cgroup_file(path: Path) -> str:
    try:
        return path.read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        return ""


def _cgroup_relative_ancestors(group_path: str):
    """Yield the current cgroup path and each parent up to the mount root."""
    parts = [
        part for part in str(group_path or "").split("/")
        if part and part not in {".", ".."}
    ]
    for depth in range(len(parts), -1, -1):
        yield Path(*parts[:depth]) if depth else Path()


def _cgroup_base_candidates(root: Path, relative: Path, controller: str | None = None):
    """Return plausible v1/v2 mount paths for one cgroup and its ancestors."""
    if controller == "memory":
        yield root / "memory" / relative
    elif controller == "cpu":
        yield root / "cpu" / relative
        yield root / "cpu,cpuacct" / relative
    yield root / relative


def effective_available_memory_bytes(
    system_available_bytes: int,
    *,
    cgroup_root: str = "/sys/fs/cgroup",
    proc_cgroup_path: str = "/proc/self/cgroup",
) -> int:
    """Return host RAM headroom capped by every finite cgroup ancestor limit."""
    system_available = max(0, int(system_available_bytes))
    root = Path(cgroup_root)
    try:
        lines = Path(proc_cgroup_path).read_text(encoding="ascii").splitlines()
    except (OSError, UnicodeError):
        lines = []

    headrooms = []
    for line in lines:
        parts = line.split(":", 2)
        if len(parts) != 3:
            continue
        _, controllers, group_path = parts
        controller = "memory" if "memory" in controllers.split(",") else None
        if controllers and controller is None:
            continue

        visited_bases = set()
        for relative in _cgroup_relative_ancestors(group_path):
            for base in _cgroup_base_candidates(root, relative, controller):
                if base in visited_bases:
                    continue
                visited_bases.add(base)
                limit_name = "memory.max" if not controllers else "memory.limit_in_bytes"
                usage_name = "memory.current" if not controllers else "memory.usage_in_bytes"
                limit_text = _read_cgroup_file(base / limit_name)
                usage_text = _read_cgroup_file(base / usage_name)
                if not limit_text or limit_text == "max":
                    continue
                try:
                    limit_value = int(limit_text)
                    usage_value = int(usage_text) if usage_text else 0
                except ValueError:
                    continue
                if limit_value <= 0:
                    continue
                # cgroup v1 represents "unlimited" with a very large sentinel.
                if controllers and limit_value >= (1 << 60):
                    continue
                headrooms.append(max(0, limit_value - max(0, usage_value)))

    if not headrooms:
        # Compatibility fallback for cgroup v2 mounts with an unusual proc path.
        limit_text = _read_cgroup_file(root / "memory.max")
        usage_text = _read_cgroup_file(root / "memory.current")
        if limit_text and limit_text != "max":
            try:
                limit_value = int(limit_text)
                usage_value = int(usage_text) if usage_text else 0
                if limit_value > 0:
                    headrooms.append(max(0, limit_value - max(0, usage_value)))
            except ValueError:
                pass

    if not headrooms:
        return system_available
    return min(system_available, min(headrooms))


def detect_available_cpu_count(
    *,
    cpu_count: int | None = None,
    affinity_count: int | None = None,
    cgroup_root: str = "/sys/fs/cgroup",
    proc_cgroup_path: str = "/proc/self/cgroup",
) -> int:
    """Respect CPU affinity and the tightest finite quota in every cgroup ancestor."""
    logical_cpus = max(1, int(cpu_count or os.cpu_count() or 1))
    if affinity_count is None:
        try:
            affinity_count = len(os.sched_getaffinity(0))
        except (AttributeError, OSError):
            affinity_count = logical_cpus
    effective = min(logical_cpus, max(1, int(affinity_count or 1)))

    root = Path(cgroup_root)
    try:
        lines = Path(proc_cgroup_path).read_text(encoding="ascii").splitlines()
    except (OSError, UnicodeError):
        lines = []

    quota_limits = []
    for line in lines:
        parts = line.split(":", 2)
        if len(parts) != 3:
            continue
        _, controllers, group_path = parts
        controller = "cpu" if "cpu" in controllers.split(",") else None
        if controllers and controller is None:
            continue

        visited_bases = set()
        for relative in _cgroup_relative_ancestors(group_path):
            for base in _cgroup_base_candidates(root, relative, controller):
                if base in visited_bases:
                    continue
                visited_bases.add(base)
                if not controllers:
                    values = _read_cgroup_file(base / "cpu.max").split()
                    if len(values) != 2 or values[0] == "max":
                        continue
                    try:
                        quota, period = int(values[0]), int(values[1])
                    except ValueError:
                        continue
                else:
                    try:
                        quota = int(_read_cgroup_file(base / "cpu.cfs_quota_us"))
                        period = int(_read_cgroup_file(base / "cpu.cfs_period_us"))
                    except ValueError:
                        continue
                # A v1 quota of -1 means unlimited at this level. Continue
                # walking parents because an ancestor may still impose a cap.
                if quota > 0 and period > 0:
                    quota_limits.append(max(1, quota // period))

    if not quota_limits:
        values = _read_cgroup_file(root / "cpu.max").split()
        if len(values) == 2 and values[0] != "max":
            try:
                quota, period = int(values[0]), int(values[1])
                if quota > 0 and period > 0:
                    quota_limits.append(max(1, quota // period))
            except ValueError:
                pass

    if quota_limits:
        effective = min(effective, min(quota_limits))
    return max(1, effective)


def calculate_max_new_tokens(
    prompt_token_count: int,
    context_size: int = 8192,
    max_output_tokens: int = 4096,
) -> int:
    """Bound generation by both a practical output cap and remaining context."""
    if prompt_token_count < 1:
        raise ValueError("متن ورودی پس از توکن‌سازی خالی است.")

    available = context_size - prompt_token_count - 32
    if available < 128:
        raise ValueError(
            "پیام برای پنجره زمینه مدل محلی بیش از حد طولانی است؛ متن را کوتاه‌تر کنید یا از Gemini استفاده کنید."
        )

    estimated = max(128, min(max_output_tokens, prompt_token_count * 2))
    return min(estimated, available)


def resolve_cpu_threads(requested_threads: int = 0, cpu_count: int | None = None) -> int:
    """Choose a conservative CPU thread count; zero means automatic."""
    logical_cpus = detect_available_cpu_count() if cpu_count is None else max(1, int(cpu_count or 1))
    if requested_threads > 0:
        return max(1, min(int(requested_threads), logical_cpus))
    return max(1, min(8, logical_cpus // 2 or 1))


def select_runtime_profile(available_memory_bytes: int) -> tuple[int, int]:
    """Select conservative context and batch sizes using currently available RAM."""
    gib = 1024 ** 3
    if available_memory_bytes < int(3.5 * gib):
        raise MemoryError(
            "RAM آزاد برای بارگذاری امن مدل Hy-MT3 کافی نیست (حداقل حدود ۳٫۵ گیگابایت لازم است). "
            "برنامه‌های دیگر را ببندید یا در اجرای بعدی Gemini را انتخاب کنید."
        )
    if available_memory_bytes < 5 * gib:
        return 2048, 64
    if available_memory_bytes < 7 * gib:
        return 4096, 96
    return 8192, 128
