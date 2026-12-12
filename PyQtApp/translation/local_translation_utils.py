"""Pure helpers for the local translation provider."""

from __future__ import annotations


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
        "emojis, and message formatting wherever possible. Do not add commentary.\n\n"
    )
    return prompt + source_text


def is_persian_language_code(language_code: str) -> bool:
    """Recognize Persian language tags including regional variants such as fa-IR."""
    code = (language_code or "").strip().lower().replace("_", "-")
    return code == "persian" or code.split("-", 1)[0] == "fa"


def calculate_max_new_tokens(
    prompt_token_count: int,
    context_size: int = 4096,
    max_output_tokens: int = 2048,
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
        return 3072, 96
    return 4096, 128
