import sys
import tempfile
import threading
import types
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch

from PyQtApp import constants
from PyQtApp.translation.local_model_worker import LocalModelWorker


class FakeStream:
    def __init__(self, worker):
        self.worker = worker
        self.calls = 0
        self.closed = False

    def __iter__(self):
        return self

    def __next__(self):
        self.calls += 1
        if self.calls == 1:
            return {"choices": [{"delta": {"content": "سلام"}}]}
        if self.calls == 2:
            self.worker.request_stop()
            return {"choices": [{"delta": {"content": " نباید اضافه شود"}}]}
        raise StopIteration

    def close(self):
        self.closed = True


class FakeLlama:
    def __init__(self, worker):
        self.worker = worker
        self.stream = None

    def tokenize(self, prompt):
        return [1, 2, 3, 4]

    def create_chat_completion(self, **kwargs):
        self.stream = FakeStream(self.worker)
        return self.stream

    def close(self):
        self.closed = True


class LocalModelWorkerLifecycleTests(unittest.TestCase):
    def test_stop_request_is_thread_safe_and_idempotent(self):
        worker = LocalModelWorker()
        worker.request_stop()
        worker.request_stop()
        self.assertTrue(worker._stop_event.is_set())

    def test_cancelled_stream_is_closed_and_never_emits_partial_translation(self):
        worker = LocalModelWorker()
        fake_model = FakeLlama(worker)
        worker._llm = fake_model
        successes = []
        failures = []
        worker.translation_succeeded.connect(lambda *args: successes.append(args))
        worker.translation_failed.connect(lambda *args: failures.append(args))

        worker.translate("gumid-1", "Hello world", "fa", "en")

        self.assertTrue(fake_model.stream.closed)
        self.assertEqual(successes, [])
        self.assertEqual(failures, [])

    def test_checksum_can_be_cancelled_between_chunks(self):
        worker = LocalModelWorker()
        cancel = threading.Event()
        cancel.set()
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "model.gguf"
            path.write_bytes(b"small model")
            with self.assertRaises(InterruptedError):
                worker._sha256_file(path, cancel)

    def test_insufficient_cgroup_aware_ram_is_rejected_before_model_download(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            package_dir = Path(temp_dir) / "llama_cpp"
            package_dir.mkdir()
            (package_dir / constants.LOCAL_LLAMA_CPP_MARKER_FILENAME).write_text(
                constants.LOCAL_LLAMA_CPP_COMMIT,
                encoding="ascii",
            )
            fake_llama = types.ModuleType("llama_cpp")
            fake_llama.__file__ = str(package_dir / "__init__.py")
            fake_llama.Llama = object
            fake_psutil = types.ModuleType("psutil")
            fake_psutil.virtual_memory = lambda: SimpleNamespace(
                available=int(3.4 * 1024 ** 3)
            )

            worker = LocalModelWorker(model_dir=temp_dir)
            failures = []
            worker.model_failed.connect(failures.append)
            with patch.dict(
                sys.modules,
                {"llama_cpp": fake_llama, "psutil": fake_psutil},
            ):
                with patch("PyQtApp.translation.local_model_worker.urlopen") as mocked_urlopen:
                    worker.load_model()

            mocked_urlopen.assert_not_called()
            self.assertEqual(len(failures), 1)
            self.assertIn("RAM آزاد", failures[0])

    def test_cancelled_worker_does_not_start_model_download(self):
        worker = LocalModelWorker()
        worker.request_stop()
        with patch("PyQtApp.translation.local_model_worker.urlopen") as mocked_urlopen:
            with self.assertRaises(InterruptedError):
                worker._download_model()
        mocked_urlopen.assert_not_called()

    def test_worker_destruction_releases_native_model(self):
        worker = LocalModelWorker()
        fake_model = FakeLlama(worker)
        fake_model.closed = False
        worker._llm = fake_model
        worker.__del__()
        self.assertTrue(fake_model.closed)
        self.assertIsNone(worker._llm)


if __name__ == "__main__":
    unittest.main()
