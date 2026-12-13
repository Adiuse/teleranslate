import tempfile
import unittest
from pathlib import Path

from PyQtApp.translation.local_translation_utils import (
    build_translation_prompt,
    calculate_max_new_tokens,
    language_name,
    resolve_cpu_threads,
    select_runtime_profile,
    effective_available_memory_bytes,
    detect_available_cpu_count,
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

    def test_user_supplied_marker_like_text_is_protected_as_source_content(self):
        source = "literal ZXQKEEP0123456789ABCDEF000000QXZ must survive"
        protected, tokens = protect_translation_tokens(source)
        self.assertEqual(restore_translation_tokens(protected, tokens), source)

    def test_partial_user_supplied_marker_prefix_is_preserved_as_source_text(self):
        source = "literal ZXQKEEP123abc and ZXQKEEP remain unchanged"
        protected, tokens = protect_translation_tokens(source)
        self.assertEqual(restore_translation_tokens(protected, tokens), source)

    def test_marker_validation_rejects_injected_partial_marker_with_no_expected_tokens(self):
        with self.assertRaises(ValueError):
            restore_translation_tokens("model output ZXQKEEP0123456789ABCDEF000000QX", {})

    def test_marker_validation_rejects_injected_unknown_prefix_alongside_valid_markers(self):
        protected, tokens = protect_translation_tokens("Keep https://example.com")
        unknown_partial = "ZXQKEEPFEDCBA9876543210000000QX"
        with self.assertRaises(ValueError):
            restore_translation_tokens(protected + " " + unknown_partial, tokens)

    def test_marker_validation_rejects_duplicate_marker(self):
        protected, tokens = protect_translation_tokens("See https://example.com and 42")
        marker = next(iter(tokens))
        with self.assertRaises(ValueError):
            restore_translation_tokens(protected + marker, tokens)

    def test_marker_validation_rejects_unknown_marker(self):
        protected, tokens = protect_translation_tokens("See https://example.com")
        unknown = "ZXQKEEP0123456789ABCDEF000000QXZ"
        with self.assertRaises(ValueError):
            restore_translation_tokens(protected + " " + unknown, tokens)

    def test_marker_validation_rejects_partially_modified_marker(self):
        protected, tokens = protect_translation_tokens("See https://example.com")
        marker = next(iter(tokens))
        modified = marker[:-3] + "BAD"
        with self.assertRaises(ValueError):
            restore_translation_tokens(protected.replace(marker, modified), tokens)

    def test_marker_validation_rejects_unknown_marker_when_no_tokens_expected(self):
        with self.assertRaises(ValueError):
            restore_translation_tokens("ZXQKEEP0123456789ABCDEF000000QXZ", {})

    def test_complex_emoji_graphemes_round_trip_without_splitting(self):
        source = "👩🏽‍💻 👨‍👩‍👧‍👦 🇮🇷 1️⃣ ❤️ 🏳️‍🌈"
        protected, tokens = protect_translation_tokens(source)
        self.assertEqual(len(tokens), 6)
        self.assertEqual(restore_translation_tokens(protected, tokens), source)

    def test_cgroup_v2_memory_limit_caps_host_available_memory(self):
        gib = 1024 ** 3
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            group = root / "tenant"
            group.mkdir()
            (group / "memory.max").write_text(str(8 * gib), encoding="ascii")
            (group / "memory.current").write_text(str(7 * gib), encoding="ascii")
            proc = root / "proc-cgroup"
            proc.write_text("0::/tenant\n", encoding="ascii")
            self.assertEqual(
                effective_available_memory_bytes(
                    6 * gib,
                    cgroup_root=str(root),
                    proc_cgroup_path=str(proc),
                ),
                1 * gib,
            )

    def test_cgroup_v1_memory_limit_caps_host_available_memory(self):
        gib = 1024 ** 3
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            group = root / "memory" / "tenant"
            group.mkdir(parents=True)
            (group / "memory.limit_in_bytes").write_text(str(8 * gib), encoding="ascii")
            (group / "memory.usage_in_bytes").write_text(str(6 * gib), encoding="ascii")
            proc = root / "proc-cgroup"
            proc.write_text("6:memory:/tenant\n", encoding="ascii")
            self.assertEqual(
                effective_available_memory_bytes(
                    5 * gib,
                    cgroup_root=str(root),
                    proc_cgroup_path=str(proc),
                ),
                2 * gib,
            )

    def test_cgroup_v2_memory_uses_tightest_ancestor_when_leaf_is_unlimited(self):
        gib = 1024 ** 3
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            parent = root / "tenant"
            leaf = parent / "child"
            leaf.mkdir(parents=True)
            (leaf / "memory.max").write_text("max", encoding="ascii")
            (leaf / "memory.current").write_text(str(gib), encoding="ascii")
            (parent / "memory.max").write_text(str(8 * gib), encoding="ascii")
            (parent / "memory.current").write_text(str(7 * gib), encoding="ascii")
            proc = root / "proc-cgroup"
            proc.write_text("0::/tenant/child\n", encoding="ascii")
            self.assertEqual(
                effective_available_memory_bytes(
                    6 * gib,
                    cgroup_root=str(root),
                    proc_cgroup_path=str(proc),
                ),
                gib,
            )

    def test_cgroup_v1_memory_uses_parent_limit(self):
        gib = 1024 ** 3
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            leaf = root / "memory" / "tenant" / "child"
            parent = root / "memory" / "tenant"
            leaf.mkdir(parents=True)
            (leaf / "memory.limit_in_bytes").write_text(str(1 << 62), encoding="ascii")
            (leaf / "memory.usage_in_bytes").write_text(str(gib), encoding="ascii")
            (parent / "memory.limit_in_bytes").write_text(str(8 * gib), encoding="ascii")
            (parent / "memory.usage_in_bytes").write_text(str(6 * gib), encoding="ascii")
            proc = root / "proc-cgroup"
            proc.write_text("6:memory:/tenant/child\n", encoding="ascii")
            self.assertEqual(
                effective_available_memory_bytes(
                    5 * gib,
                    cgroup_root=str(root),
                    proc_cgroup_path=str(proc),
                ),
                2 * gib,
            )

    def test_system_memory_is_used_when_no_cgroup_limit_is_available(self):
        gib = 1024 ** 3
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            proc = root / "proc-cgroup"
            proc.write_text("0::/tenant\n", encoding="ascii")
            self.assertEqual(
                effective_available_memory_bytes(
                    3 * gib,
                    cgroup_root=str(root),
                    proc_cgroup_path=str(proc),
                ),
                3 * gib,
            )

    def test_cgroup_v1_cpu_quota_caps_affinity_and_host_cpu_count(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            group = root / "cpu,cpuacct" / "tenant"
            group.mkdir(parents=True)
            (group / "cpu.cfs_quota_us").write_text("150000", encoding="ascii")
            (group / "cpu.cfs_period_us").write_text("100000", encoding="ascii")
            proc = root / "proc-cgroup"
            proc.write_text("5:cpu,cpuacct:/tenant\n", encoding="ascii")
            self.assertEqual(
                detect_available_cpu_count(
                    cpu_count=16,
                    affinity_count=8,
                    cgroup_root=str(root),
                    proc_cgroup_path=str(proc),
                ),
                1,
            )

    def test_cgroup_v2_cpu_quota_is_respected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            group = root / "tenant"
            group.mkdir()
            (group / "cpu.max").write_text("250000 100000", encoding="ascii")
            proc = root / "proc-cgroup"
            proc.write_text("0::/tenant\n", encoding="ascii")
            self.assertEqual(
                detect_available_cpu_count(
                    cpu_count=16,
                    affinity_count=8,
                    cgroup_root=str(root),
                    proc_cgroup_path=str(proc),
                ),
                2,
            )

    def test_cgroup_v1_cpu_uses_parent_quota_when_leaf_is_unlimited(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            leaf = root / "cpu,cpuacct" / "tenant" / "child"
            parent = root / "cpu,cpuacct" / "tenant"
            leaf.mkdir(parents=True)
            (leaf / "cpu.cfs_quota_us").write_text("-1", encoding="ascii")
            (leaf / "cpu.cfs_period_us").write_text("100000", encoding="ascii")
            (parent / "cpu.cfs_quota_us").write_text("150000", encoding="ascii")
            (parent / "cpu.cfs_period_us").write_text("100000", encoding="ascii")
            proc = root / "proc-cgroup"
            proc.write_text("5:cpu,cpuacct:/tenant/child\n", encoding="ascii")
            self.assertEqual(
                detect_available_cpu_count(
                    cpu_count=16,
                    affinity_count=8,
                    cgroup_root=str(root),
                    proc_cgroup_path=str(proc),
                ),
                1,
            )

    def test_cgroup_v2_cpu_uses_parent_quota_when_leaf_is_unlimited(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            parent = root / "tenant"
            leaf = parent / "child"
            leaf.mkdir(parents=True)
            (leaf / "cpu.max").write_text("max 100000", encoding="ascii")
            (parent / "cpu.max").write_text("250000 100000", encoding="ascii")
            proc = root / "proc-cgroup"
            proc.write_text("0::/tenant/child\n", encoding="ascii")
            self.assertEqual(
                detect_available_cpu_count(
                    cpu_count=16,
                    affinity_count=8,
                    cgroup_root=str(root),
                    proc_cgroup_path=str(proc),
                ),
                2,
            )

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
