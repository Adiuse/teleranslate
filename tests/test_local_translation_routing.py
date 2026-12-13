import unittest

from PyQtApp.translation.translation_handler import TranslationHandler


class DummyConfig:
    def get_target_lang_for_outgoing(self, default):
        return default


class DummyDatabase:
    def get_message_data_by_gumid(self, gumid):
        return None


class LocalTranslationRoutingTests(unittest.TestCase):
    def make_handler(self):
        return TranslationHandler(
            config_manager=DummyConfig(),
            db_manager=DummyDatabase(),
            engine="local",
        )

    def test_local_shutdown_requests_stop_without_blocking_on_qthread_wait(self):
        handler = self.make_handler()

        class FakeWorker:
            stop_requested = False
            def request_stop(self):
                self.stop_requested = True

        class FakeThread:
            running = True
            quit_called = False
            wait_called = False
            def isRunning(self):
                return self.running
            def quit(self):
                self.quit_called = True
            def wait(self, *_args):
                self.wait_called = True
                raise AssertionError("GUI shutdown must not block on QThread.wait")

        worker = FakeWorker()
        thread = FakeThread()
        handler._local_worker = worker
        handler._local_thread = thread

        result = handler.stop_all_translations()

        self.assertFalse(result)
        self.assertTrue(worker.stop_requested)
        self.assertTrue(thread.quit_called)
        self.assertFalse(thread.wait_called)
        thread.running = False

    def test_local_request_uses_raw_text_and_keeps_all_emojis(self):
        handler = self.make_handler()
        raw_text = "😀Hello 😂middle 👍"
        payload = {
            "message_text_for_translator": "Çevir: " + raw_text,
            "raw_original_text_with_all_emojis": raw_text,
            "target_lang": "fa",
            "source_lang": "en",
            "original_message_payload": {"direction": "incoming", "chat_id": "1"},
        }
        handler.add_item_to_queue("local-routing-1", payload, TranslationHandler.PATH_KEY_INCOMING_HIGH)
        self.assertEqual(len(handler._request_queue), 1)
        self.assertEqual(handler._request_queue[0]["text_to_translate"], raw_text)
        self.assertEqual(handler._preserved_data_map["local-routing-1"]["leading_emojis"], "")
        self.assertEqual(handler._preserved_data_map["local-routing-1"]["trailing_emojis"], "")

    def test_local_emoji_only_completion_carries_provider_and_compatible_status(self):
        handler = self.make_handler()
        completed = []
        handler.translation_completed.connect(completed.append)
        raw_text = "😀😂👍"
        payload = {
            "message_text_for_translator": "internal-prefix " + raw_text,
            "raw_original_text_with_all_emojis": raw_text,
            "target_lang": "fa",
            "source_lang": "en",
            "original_message_payload": {
                "direction": "outgoing_from_pyqt",
                "chat_id": "chat-1",
                "message_text": raw_text,
            },
        }

        handler.add_item_to_queue(
            "local-emoji-only",
            payload,
            TranslationHandler.PATH_KEY_OUTGOING_HIGH,
        )

        self.assertEqual(len(completed), 1)
        self.assertEqual(completed[0]["translation_provider"], "local")
        self.assertEqual(
            completed[0]["status"],
            "no_text_to_translate_after_emoji_processing_ws",
        )
        self.assertEqual(completed[0]["translated_message"], raw_text)

    def test_local_success_does_not_reappend_boundary_emojis(self):
        handler = self.make_handler()
        completed = []
        handler.translation_completed.connect(completed.append)
        payload = {"direction": "incoming", "chat_id": "1"}
        handler._pending_requests["local-routing-2"] = {
            "path_key": TranslationHandler.PATH_KEY_INCOMING_HIGH,
            "target_lang": "fa",
            "original_message_payload": payload,
        }
        handler._active_ws_requests_count = 1
        handler._preserved_data_map["local-routing-2"] = {
            "leading_emojis": "😀",
            "trailing_emojis": "👍",
            "raw_original_text": "😀Hello👍",
            "original_message_payload": payload,
        }
        worker_output = "سلام 😀😂👍"
        handler._handle_translation_response_success(
            "local-routing-2",
            {"translated_message": worker_output, "status": "success", "provider": "local"},
        )
        self.assertEqual(len(completed), 1)
        self.assertEqual(completed[0]["translated_message"], worker_output)
        self.assertEqual(completed[0]["translation_provider"], "local")


if __name__ == "__main__":
    unittest.main()
