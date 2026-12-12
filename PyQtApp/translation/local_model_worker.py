"""CPU-only worker for Tencent Hy-MT3 GGUF inference."""

from __future__ import annotations

import os
import re
import threading
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot

from .. import constants
from .local_translation_utils import (
    build_translation_prompt,
    calculate_max_new_tokens,
    language_name,
    resolve_cpu_threads,
    select_runtime_profile,
)


class LocalModelWorker(QObject):
    """Loads the local GGUF model once and serializes inference on one QThread."""

    model_ready = pyqtSignal(str)
    model_failed = pyqtSignal(str)
    status_update = pyqtSignal(str)
    translation_succeeded = pyqtSignal(str, str)
    translation_failed = pyqtSignal(str, str)

    def __init__(
        self,
        model_path: str = "",
        model_dir: str = "",
        requested_threads: int = 0,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self.model_path = (model_path or "").strip()
        self.model_dir = model_dir
        self.requested_threads = requested_threads
        self._stop_event = threading.Event()
        self._llm = None
        self._context_size = constants.LOCAL_MODEL_CONTEXT_SIZE

    def request_stop(self) -> None:
        """Thread-safe stop request checked during download and streamed inference."""
        self._stop_event.set()

    def _download_model(self) -> str:
        model_dir = Path(self.model_dir)
        model_dir.mkdir(parents=True, exist_ok=True)

        filename = constants.LOCAL_MODEL_FILENAME
        destination = model_dir / filename
        partial_path = model_dir / f"{filename}.part"
        etag_path = model_dir / f"{filename}.etag"
        url = constants.LOCAL_MODEL_DOWNLOAD_URL

        if destination.is_file() and destination.stat().st_size > 0:
            return str(destination)

        existing_size = partial_path.stat().st_size if partial_path.exists() else 0
        saved_etag = etag_path.read_text(encoding="utf-8").strip() if etag_path.exists() else ""

        # A partial file without its ETag cannot be safely resumed.
        if existing_size and not saved_etag:
            partial_path.unlink(missing_ok=True)
            existing_size = 0

        headers = {"User-Agent": "teleranslate-local-model/1.0"}
        if existing_size:
            headers["Range"] = f"bytes={existing_size}-"
            headers["If-Range"] = saved_etag

        request = Request(url, headers=headers)
        self.status_update.emit(
            "در حال دانلود مدل Hy-MT3 (حدود ۱٫۳۵ گیگابایت؛ دانلود ناقص قابل ادامه است)..."
        )

        try:
            response = urlopen(request, timeout=10)
        except HTTPError as error:
            if error.code == 416 and existing_size:
                partial_path.unlink(missing_ok=True)
                etag_path.unlink(missing_ok=True)
                return self._download_model()
            raise

        with response:
            status_code = getattr(response, "status", response.getcode())
            append_mode = bool(existing_size and status_code == 206)
            if append_mode:
                content_range = response.headers.get("Content-Range", "")
                match = re.match(r"bytes\s+(\d+)-(\d+)/(\d+|\*)", content_range)
                if not match or int(match.group(1)) != existing_size:
                    raise RuntimeError("پاسخ سرور برای ادامه دانلود مدل معتبر نیست.")
                total_size = int(match.group(3)) if match.group(3) != "*" else 0
            else:
                existing_size = 0
                append_mode = False
                content_length = response.headers.get("Content-Length")
                total_size = int(content_length) if content_length and content_length.isdigit() else 0

            response_etag = response.headers.get("ETag", "")
            if response_etag:
                etag_path.write_text(response_etag, encoding="utf-8")

            downloaded = existing_size
            next_progress = 5
            mode = "ab" if append_mode else "wb"
            with open(partial_path, mode) as output_file:
                while True:
                    if self._stop_event.is_set():
                        raise InterruptedError("دانلود مدل به درخواست کاربر متوقف شد.")
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    output_file.write(chunk)
                    downloaded += len(chunk)

                    if total_size:
                        progress = int(downloaded * 100 / total_size)
                        if progress >= next_progress:
                            self.status_update.emit(f"دانلود مدل محلی: {min(progress, 100)}٪")
                            next_progress = (progress // 5 + 1) * 5

            if self._stop_event.is_set():
                raise InterruptedError("دانلود مدل به درخواست کاربر متوقف شد.")

        if not partial_path.is_file() or partial_path.stat().st_size == 0:
            raise RuntimeError("فایل مدل از سرور دریافت نشد یا خالی است.")
        if total_size and partial_path.stat().st_size != total_size:
            raise RuntimeError("دانلود مدل ناقص است؛ اجرای بعدی دانلود را ادامه خواهد داد.")

        os.replace(partial_path, destination)
        etag_path.unlink(missing_ok=True)
        return str(destination)

    @pyqtSlot()
    def load_model(self) -> None:
        if self._stop_event.is_set():
            return

        try:
            # Check the optional runtime before downloading a large model file.
            try:
                from llama_cpp import Llama
            except ImportError as error:
                raise RuntimeError(
                    "وابستگی llama-cpp-python نصب نیست. دستور نصب در "
                    "PyQtApp/requirements-local.txt و docs/local-translation-installation-fa.md آمده است."
                ) from error
            try:
                import psutil
            except ImportError as error:
                raise RuntimeError(
                    "وابستگی psutil نصب نیست؛ آن را از PyQtApp/requirements-local.txt نصب کنید."
                ) from error

            available_memory = int(psutil.virtual_memory().available)
            self._context_size, batch_size = select_runtime_profile(available_memory)

            if self.model_path:
                model_file = Path(self.model_path).expanduser()
                if not model_file.is_file() or model_file.suffix.lower() != ".gguf":
                    raise FileNotFoundError(
                        f"مسیر مدل GGUF نامعتبر است: {self.model_path}"
                    )
                model_path = str(model_file.resolve())
            else:
                model_path = self._download_model()

            if self._stop_event.is_set():
                return

            self.status_update.emit("مدل دریافت شد؛ در حال بارگذاری مدل محلی روی CPU...")
            cpu_threads = resolve_cpu_threads(
                self.requested_threads,
                os.cpu_count(),
            )
            available_gib = available_memory / (1024 ** 3)
            self.status_update.emit(
                f"RAM آزاد: {available_gib:.1f} GiB؛ context: {self._context_size}؛ "
                f"batch: {batch_size}؛ CPU threads: {cpu_threads}؛ بدون GPU..."
            )
            self._llm = Llama(
                model_path=model_path,
                n_ctx=self._context_size,
                n_batch=batch_size,
                n_threads=cpu_threads,
                n_threads_batch=cpu_threads,
                n_gpu_layers=0,
                use_mmap=True,
                use_mlock=False,
                verbose=False,
            )

            if self._stop_event.is_set():
                self._llm = None
                return

            self.model_ready.emit(model_path)
        except InterruptedError:
            return
        except Exception as error:
            if not self._stop_event.is_set():
                self.model_failed.emit(f"{type(error).__name__}: {error}")

    @pyqtSlot(str, str, str, str)
    def translate(
        self,
        gumid: str,
        source_text: str,
        target_language_code: str,
        source_language_code: str = "",
    ) -> None:
        if self._stop_event.is_set():
            return
        if self._llm is None:
            self.translation_failed.emit(gumid, "مدل محلی هنوز آماده نیست.")
            return

        try:
            target_language = language_name(target_language_code)
            prompt = build_translation_prompt(source_text, target_language)
            prompt_tokens = len(self._llm.tokenize(prompt.encode("utf-8")))
            max_tokens = calculate_max_new_tokens(
                prompt_tokens,
                context_size=self._context_size,
                max_output_tokens=constants.LOCAL_MODEL_MAX_OUTPUT_TOKENS,
            )

            # Hy-MT3 expects one user message and no custom system prompt.
            stream = self._llm.create_chat_completion(
                messages=[{"role": "user", "content": prompt}],
                temperature=0.7,
                top_p=0.6,
                top_k=20,
                repeat_penalty=1.05,
                max_tokens=max_tokens,
                stream=True,
            )

            output_parts: list[str] = []
            try:
                for chunk in stream:
                    if self._stop_event.is_set():
                        return
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    piece = delta.get("content")
                    if piece:
                        output_parts.append(piece)
            finally:
                close_stream = getattr(stream, "close", None)
                if callable(close_stream):
                    close_stream()

            if self._stop_event.is_set():
                return

            translated_text = "".join(output_parts).strip()
            if not translated_text:
                raise RuntimeError("مدل محلی خروجی ترجمه خالی برگرداند.")

            self.translation_succeeded.emit(gumid, translated_text)
        except Exception as error:
            if not self._stop_event.is_set():
                self.translation_failed.emit(
                    gumid,
                    f"{type(error).__name__}: {error}",
                )
