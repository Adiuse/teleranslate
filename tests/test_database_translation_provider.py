import sqlite3
import tempfile
import unittest
from pathlib import Path

from PyQtApp.database_manager import DatabaseManager


class DatabaseTranslationProviderTests(unittest.TestCase):
    def make_message(self, gumid="message-1", provider="local", translated="translated"):
        return {
            "gumid": gumid,
            "chat_id": "chat-1",
            "sender": "user-1",
            "message_text": "original text",
            "original_message": "original text",
            "translated_message": translated,
            "direction": "incoming",
            "timestamp": "2026-12-13T10:00:00+00:00",
            "source_lang": "en",
            "target_lang": "fa",
            "translation_timestamp": "2026-12-13T10:00:01+00:00",
            "translation_provider": provider,
        }

    def test_provider_round_trips_through_all_message_read_paths(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db = DatabaseManager(str(Path(temp_dir) / "messages.sqlite3"))
            self.assertTrue(db.upsert_message_data(self.make_message()))

            by_id = db.get_message_data_by_gumid("message-1")
            self.assertEqual(by_id["translation_provider"], "local")

            chat_messages = db.get_messages_for_chat("chat-1")
            self.assertEqual(chat_messages[0]["translation_provider"], "local")

            last_messages = db.get_last_n_messages_for_chat_with_translation_status("chat-1", 10)
            self.assertEqual(last_messages[0]["translation_provider"], "local")

            # A request without provider metadata must not erase the existing value.
            update = self.make_message(provider=None, translated="updated translation")
            self.assertTrue(db.upsert_message_data(update))
            self.assertEqual(
                db.get_message_data_by_gumid("message-1")["translation_provider"],
                "local",
            )
            db.db_conn.close()

    def test_provider_is_available_for_untranslated_message_records(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db = DatabaseManager(str(Path(temp_dir) / "messages.sqlite3"))
            message = self.make_message(provider="gemini", translated=None)
            self.assertTrue(db.upsert_message_data(message))
            untranslated = db.get_all_untranslated_messages_for_chat("chat-1")
            self.assertEqual(untranslated[0]["translation_provider"], "gemini")
            db.db_conn.close()

    def test_unknown_provider_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db = DatabaseManager(str(Path(temp_dir) / "messages.sqlite3"))
            self.assertFalse(db.upsert_message_data(self.make_message(provider="unknown")))
            self.assertIsNone(db.get_message_data_by_gumid("message-1"))
            db.db_conn.close()

    def test_existing_database_is_migrated_without_losing_rows(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "old.sqlite3"
            connection = sqlite3.connect(db_path)
            connection.execute(
                """
                CREATE TABLE translations (
                    gumid TEXT PRIMARY KEY,
                    chat_id TEXT NOT NULL,
                    sender TEXT,
                    original_message TEXT,
                    translated_message TEXT,
                    direction TEXT,
                    timestamp TEXT,
                    source_lang TEXT,
                    target_lang TEXT,
                    translation_timestamp TEXT,
                    telegram_message_id INTEGER DEFAULT NULL,
                    last_updated INTEGER
                )
                """
            )
            connection.execute(
                "INSERT INTO translations (gumid, chat_id, original_message) VALUES (?, ?, ?)",
                ("legacy-1", "chat-1", "legacy message"),
            )
            connection.commit()
            connection.close()

            db = DatabaseManager(str(db_path))
            columns = {
                row[1]
                for row in db.db_conn.execute("PRAGMA table_info(translations)").fetchall()
            }
            self.assertIn("translation_provider", columns)
            legacy = db.get_message_data_by_gumid("legacy-1")
            self.assertEqual(legacy["original_message"], "legacy message")
            self.assertIsNone(legacy["translation_provider"])
            db.db_conn.close()


if __name__ == "__main__":
    unittest.main()
