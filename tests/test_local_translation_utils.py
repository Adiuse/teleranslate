import unittest

from PyQtApp.translation.local_translation_utils import (
    build_translation_prompt,
    calculate_max_new_tokens,
    language_name,
    resolve_cpu_threads,
    select_runtime_profile,
    is_persian_language_code,
    is_simplified_chinese_language_code,
    protect_translation_tokens,
    restore_translation_tokens,
)


class LocalTranslationUtilsTests(unittest.TestCase):
    def test_persian_language_name(self):
        self.assertEqual(language_name("fa"), "Persian")

    def test_persian_language_code_accepts_regional_variants(self):
        self.assertTrue(is_persian_language_code("fa"))
        self.assertTrue(is_persian_language_code("fa-IR"))
        self.assertTrue(is_persian_language_code("fa_AF"))
        self.assertTrue(is_persian_language_code("Persian"))
        self.assertFalse(is_persian_language_code("zh-CN"))

    def test_simplified_chinese_language_code_detection(self):
        self.assertTrue(is_simplified_chinese_language_code("zh"))
        self.assertTrue(is_simplified_chinese_language_code("zh-CN"))
        self.assertTrue(is_simplified_chinese_language_code("zh-Hans"))
        self.assertTrue(is_simplified_chinese_language_code("zh-Hans-CN"))
        self.assertFalse(is_simplified_chinese_language_code("zh-TW"))

    def test_protected_translation_tokens_round_trip(self):
        source = (
            "Open https://example.com/a?id=42 and ping @user #release. "
            "Keep `code`, {name}, 2026-12-12, 😀\n下一行"
        )
        protected, tokens = protect_translation_tokens(source)
        self.assertTrue(tokens)
        self.assertNotIn("https://example.com/a?id=42", protected)
        self.assertNotIn("@user", protected)
        self.assertNotIn("2026-12-12", protected)
        self.assertEqual(restore_translation_tokens(protected, tokens), source)

    def test_markdown_and_quote_formatting_are_protected(self):
        source = (
            '**bold** _italic_ ~~strike~~ ||spoiler|| "quoted" «متن»\n'
            '- item\n'
            '> block quote\n'
            '1. numbered item\n'
            'identifier_with_underscores'
        )
        protected, tokens = protect_translation_tokens(source)
        self.assertTrue(tokens)
        self.assertNotIn("**", protected)
        self.assertNotIn("~~", protected)
        self.assertNotIn("||", protected)
        self.assertNotIn("- ", protected)
        self.assertNotIn("> ", protected)
        self.assertNotIn("1. ", protected)
        self.assertEqual(restore_translation_tokens(protected, tokens), source)

    def test_protected_translation_tokens_reject_missing_marker(self):
        protected, tokens = protect_translation_tokens("See https://example.com")
        marker = next(iter(tokens))
        with self.assertRaises(ValueError):
            restore_translation_tokens(protected.replace(marker, ""), tokens)

    def test_simplified_chinese_language_names(self):
        self.assertEqual(language_name("zh"), "Simplified Chinese")
        self.assertEqual(language_name("zh-CN"), "Simplified Chinese")
        self.assertEqual(language_name("zh_Hans"), "Simplified Chinese")
        self.assertEqual(language_name("zh-Hans-CN"), "Simplified Chinese")
        self.assertEqual(language_name("zh-SG"), "Simplified Chinese")

    def test_traditional_chinese_is_not_silently_mapped_to_simplified(self):
        with self.assertRaises(ValueError):
            language_name("zh-TW")

    def test_unknown_language_is_rejected(self):
        with self.assertRaises(ValueError):
            language_name("xx-UNKNOWN")

    def test_prompt_uses_translation_instruction_and_preserves_source(self):
        source = "سلام\nhttps://example.com\n@username 😀"
        prompt = build_translation_prompt(source, "Simplified Chinese")
        self.assertIn("Translate the following text into Simplified Chinese", prompt)
        self.assertIn("Simplified Chinese characters", prompt)
        self.assertIn(source, prompt)
        self.assertIn("only output the translated result", prompt)

    def test_generation_length_is_bounded_by_context(self):
        result = calculate_max_new_tokens(1000, context_size=4096, max_output_tokens=2048)
        self.assertLessEqual(result, 2048)
        self.assertLessEqual(result, 4096 - 1000 - 32)

    def test_oversized_prompt_is_rejected_instead_of_truncated(self):
        with self.assertRaises(ValueError):
            calculate_max_new_tokens(4000, context_size=4096)

    def test_cpu_thread_count_is_adaptive_and_bounded(self):
        self.assertEqual(resolve_cpu_threads(0, cpu_count=8), 4)
        self.assertEqual(resolve_cpu_threads(0, cpu_count=2), 1)
        self.assertEqual(resolve_cpu_threads(16, cpu_count=4), 4)
        self.assertEqual(resolve_cpu_threads(2, cpu_count=8), 2)

    def test_runtime_profile_adapts_context_and_batch_to_available_ram(self):
        gib = 1024 ** 3
        self.assertEqual(select_runtime_profile(8 * gib), (8192, 128))
        self.assertEqual(select_runtime_profile(6 * gib), (4096, 96))
        self.assertEqual(select_runtime_profile(4 * gib), (2048, 64))

    def test_runtime_profile_rejects_insufficient_ram(self):
        with self.assertRaises(MemoryError):
            select_runtime_profile(int(3.4 * 1024 ** 3))


if __name__ == "__main__":
    unittest.main()
