"""Pure helpers for the local translation provider."""

from __future__ import annotations

import re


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
    r"\x60{3}[\s\S]*?\x60{3}"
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
_EMOJI_PATTERN = re.compile(
    r"(?:"
    r"[\U0001F1E6-\U0001F1FF]{2}"
    r"|[\U0001F300-\U0001FAFF](?:\uFE0F|\uFE0E)?"
    r"(?:\u200D[\U0001F300-\U0001FAFF\u2600-\u27BF](?:\uFE0F|\uFE0E)?)*"
    r"|[\u2600-\u27BF](?:\uFE0F|\uFE0E)?"
    r"|[0-9#*]\uFE0F?\u20E3"
    r")(?:[\U0001F3FB-\U0001F3FF])?"
)


def protect_translation_tokens(source_text: str) -> tuple[str, dict[str, str]]:
    """Replace formatting-sensitive spans with unique opaque markers."""
    if not source_text:
        return source_text, {}

    marker_prefix = "ZXQKEEP"
    while marker_prefix in source_text:
        marker_prefix = "Z" + marker_prefix

    protected: dict[str, str] = {}

    def replace_match(match: re.Match[str]) -> str:
        marker = f"{marker_prefix}{len(protected):04d}QXZ"
        protected[marker] = match.group(0)
        return marker

    protected_text = _PROTECTED_TEXT_PATTERN.sub(replace_match, source_text)
    protected_text = _FORMATTING_PATTERN.sub(replace_match, protected_text)
    protected_text = _NUMBER_PATTERN.sub(replace_match, protected_text)
    protected_text = _LINE_BREAK_PATTERN.sub(replace_match, protected_text)
    protected_text = _EMOJI_PATTERN.sub(replace_match, protected_text)
    return protected_text, protected


def restore_translation_tokens(
    translated_text: str,
    protected_tokens: dict[str, str],
) -> str:
    """Restore protected spans, rejecting missing or duplicated markers."""
    for marker, original in protected_tokens.items():
        if translated_text.count(marker) != 1:
            raise ValueError(
                "مدل یکی از بخش‌های محافظت‌شده متن (لینک، کد، عدد، قالب‌بندی یا ایموجی) "
                "را حذف یا تغییر داده است؛ خروجی برای جلوگیری از خراب‌شدن پیام رد شد."
            )
        translated_text = translated_text.replace(marker, original, 1)
    return translated_text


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
    logical_cpus = max(1, int(cpu_count or 0) or 1)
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
