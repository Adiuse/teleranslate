import unittest

from PyQtApp.log_sanitizer import sanitize_log_message


class SensitiveLogRedactionTests(unittest.TestCase):
    def test_redacts_api_hash_password_phone_and_session_values(self):
        message = (
            "api_hash=abcdef password:secret phone_number=+49123456789 "
            "session_name=/home/user/private.session"
        )
        redacted = sanitize_log_message(message)
        for secret in ("abcdef", "secret", "+49123456789", "/home/user/private.session"):
            self.assertNotIn(secret, redacted)
        self.assertIn("[REDACTED]", redacted)

    def test_redacts_bearer_bot_and_proxy_credentials(self):
        message = (
            "Authorization: Bearer abcdef.123456 "
            "bot=123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdef "
            "proxy=socks5://user:pass@proxy.example:1080"
        )
        redacted = sanitize_log_message(message)
        for secret in ("abcdef.123456", "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdef", "user:pass"):
            self.assertNotIn(secret, redacted)

    def test_redacts_chat_ids_usernames_and_persian_chat_labels(self):
        message = "چت فعال 123456789 selected; user_id=998877; @private_user"
        redacted = sanitize_log_message(message)
        self.assertNotIn("123456789", redacted)
        self.assertNotIn("998877", redacted)
        self.assertNotIn("@private_user", redacted)

    def test_redacts_absolute_posix_and_windows_paths_without_corrupting_urls(self):
        message = "model=/home/alice/private/model.gguf; cache=C:\\Users\\Alice\\cache; url=https://example.com/a/b"
        redacted = sanitize_log_message(message)
        self.assertNotIn("/home/alice/private/model.gguf", redacted)
        self.assertNotIn("C:\\Users\\Alice\\cache", redacted)
        self.assertIn("https://example.com/a/b", redacted)

    def test_redacts_chat_slugs_message_numbers_and_persian_telegram_ids(self):
        message = "chat info 123456 chat-1 message 987654 شناسه تلگرامی 555666"
        redacted = sanitize_log_message(message)
        for identifier in ("123456", "chat-1", "987654", "555666"):
            self.assertNotIn(identifier, redacted)

    def test_redacts_telegram_auth_material_and_proxy_usernames(self):
        message = (
            "auth_key=abcdef012345 phone_code=12345 otp=998877 "
            "username=alice proxy_username=bob telegram_username=charlie"
        )
        redacted = sanitize_log_message(message)
        for secret in ("abcdef012345", "12345", "998877", "alice", "bob", "charlie"):
            self.assertNotIn(secret, redacted)

    def test_redacts_quoted_and_labeled_paths_with_spaces(self):
        message = (
            "model_path=/home/alice/My Models/model.gguf; "
            "session file='C:\\Users\\Alice Smith\\App Data\\session.session'; "
            "ordinary_url=https://example.com/a/b"
        )
        redacted = sanitize_log_message(message)
        self.assertNotIn("/home/alice/My Models/model.gguf", redacted)
        self.assertNotIn("C:\\Users\\Alice Smith\\App Data\\session.session", redacted)
        self.assertIn("https://example.com/a/b", redacted)

    def test_redacts_unlabeled_international_phone_and_persian_labeled_path(self):
        message = (
            "callback failed for +491234567890; "
            "مسیر مدل GGUF نامعتبر است: /home/alice/My Models/model.gguf"
        )
        redacted = sanitize_log_message(message)
        self.assertNotIn("+491234567890", redacted)
        self.assertNotIn("/home/alice/My Models/model.gguf", redacted)

    def test_caps_unbounded_log_payloads(self):
        redacted = sanitize_log_message("x" * 5000)
        self.assertLessEqual(len(redacted), 4020)
        self.assertIn("[truncated]", redacted)


if __name__ == "__main__":
    unittest.main()
