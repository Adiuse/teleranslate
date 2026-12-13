"""CPU-only worker for Tencent Hy-MT3 GGUF inference."""

from __future__ import annotations

import hashlib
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
    detect_available_cpu_count,
    effective_available_memory_bytes,
    is_simplified_chinese_language_code,
    protect_translation_tokens,
    restore_translation_tokens,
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
        self._opencc_converter = None

    def request_stop(self) -> None:
        """Thread-safe stop request checked during download and streamed inference."""
        self._stop_event.set()

    def _release_model(self) -> None:
        """Explicitly release the native llama.cpp context before worker teardown."""
        model, self._llm = self._llm, None
        if model is not None:
            try:
                model.close()
            except Exception:
                pass

    def _sha256_file(self, path: Path, cancel_event: threading.Event | None = None) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as model_file:
            for chunk in iter(lambda: model_file.read(8 * 1024 * 1024), b""):
                if cancel_event is not None and cancel_event.is_set():
                    raise InterruptedError("بررسی فایل مدل به درخواست توقف لغو شد.")
                digest.update(chunk)
        return digest.hexdigest()

    def _is_valid_default_model(self, path: Path) -> bool:
        try:
            return (
                path.is_file()
                and path.stat().st_size == constants.LOCAL_MODEL_EXPECTED_SIZE
                and self._sha256_file(path, self._stop_event) == constants.LOCAL_MODEL_SHA256
            )
        except InterruptedError:
            raise
        except OSError:
            return False

    def __del__(self):
        # QThread has stopped before QObject destruction; release native memory
        # even when shutdown occurred while the worker was idle between requests.
        try:
            self.request_stop()
            self._release_model()
        except Exception:
            pass

    def _download_model(self) -> str:
        if self._stop_event.is_set():
            raise InterruptedError("دانلود مدل پیش از شروع به درخواست توقف لغو شد.")
        model_dir = Path(self.model_dir).expanduser()
        model_dir.mkdir(parents=True, exist_ok=True)

        filename = constants.LOCAL_MODEL_FILENAME
        destination = model_dir / filename
        partial_path = model_dir / f"{filename}.part"
        etag_path = model_dir / f"{filename}.etag"
        expected_size = constants.LOCAL_MODEL_EXPECTED_SIZE
        expected_sha256 = constants.LOCAL_MODEL_SHA256
        url = constants.LOCAL_MODEL_DOWNLOAD_URL

        if destination.exists():
            if self._is_valid_default_model(destination):
                return str(destination)
            self.status_update.emit(
                "فایل مدل موجود با نسخه معتبر مطابقت ندارد؛ فایل ناسالم حذف و دوباره دریافت می‌شود."
            )
            destination.unlink(missing_ok=True)

        existing_size = partial_path.stat().st_size if partial_path.exists() else 0
        if existing_size > expected_size:
            partial_path.unlink(missing_ok=True)
            etag_path.unlink(missing_ok=True)
            existing_size = 0
        elif existing_size == expected_size:
            if self._sha256_file(partial_path, self._stop_event) == expected_sha256:
                os.replace(partial_path, destination)
                etag_path.unlink(missing_ok=True)
                return str(destination)
            partial_path.unlink(missing_ok=True)
            etag_path.unlink(missing_ok=True)
            existing_size = 0

        saved_etag = etag_path.read_text(encoding="utf-8").strip() if etag_path.exists() else ""
        if existing_size and not saved_etag:
            partial_path.unlink(missing_ok=True)
            existing_size = 0
        if not existing_size:
            etag_path.unlink(missing_ok=True)

        headers = {"User-Agent": "teleranslate-local-model/1.0"}
        if existing_size:
            headers["Range"] = f"bytes={existing_size}-"
            headers["If-Range"] = saved_etag

        if self._stop_event.is_set():
            raise InterruptedError("دانلود مدل پیش از اتصال به سرور لغو شد.")
        request = Request(url, headers=headers)
        self.status_update.emit(
            "در حال دانلود مدل Hy-MT3 (حدود ۱٫۳۵ گیگابایت؛ دانلود ناقص قابل ادامه است)..."
        )

        try:
            response = urlopen(request, timeout=15)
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
                range_total = (
                    int(match.group(3))
                    if match and match.group(3) != "*"
                    else expected_size
                )
                if (
                    not match
                    or int(match.group(1)) != existing_size
                    or int(match.group(2)) < existing_size
                    or range_total != expected_size
                ):
                    partial_path.unlink(missing_ok=True)
                    etag_path.unlink(missing_ok=True)
                    raise RuntimeError("پاسخ سرور برای ادامه دانلود مدل معتبر یا متعلق به همین نسخه نیست.")

                response_etag = response.headers.get("ETag", "")
                if saved_etag and response_etag and saved_etag != response_etag:
                    partial_path.unlink(missing_ok=True)
                    etag_path.unlink(missing_ok=True)
                    raise RuntimeError("نسخه فایل مدل هنگام ادامه دانلود تغییر کرده است؛ دانلود را دوباره آغاز کنید.")
                total_size = expected_size
            else:
                existing_size = 0
                append_mode = False
                content_length = response.headers.get("Content-Length")
                total_size = (
                    int(content_length)
                    if content_length and content_length.isdigit()
                    else expected_size
                )
                if total_size != expected_size:
                    partial_path.unlink(missing_ok=True)
                    etag_path.unlink(missing_ok=True)
                    raise RuntimeError(
                        f"اندازه فایل مدل با نسخه تأییدشده مطابقت ندارد: {total_size} bytes."
                    )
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

                    progress = int(downloaded * 100 / total_size)
                    if progress >= next_progress:
                        self.status_update.emit(
                            f"دانلود مدل محلی: {min(progress, 100)}٪"
                        )
                        next_progress = (progress // 5 + 1) * 5

            if self._stop_event.is_set():
                raise InterruptedError("دانلود مدل به درخواست کاربر متوقف شد.")

        if not partial_path.is_file():
            raise RuntimeError("فایل مدل از سرور دریافت نشد.")
        actual_size = partial_path.stat().st_size
        if actual_size < expected_size:
            raise RuntimeError(
                "دانلود مدل ناقص است؛ فایل موقت نگهداری شد و اجرای بعدی از همان‌جا ادامه می‌دهد."
            )
        if actual_size > expected_size:
            partial_path.unlink(missing_ok=True)
            etag_path.unlink(missing_ok=True)
            raise RuntimeError("اندازه فایل دانلودشده از اندازه نسخه تأییدشده بیشتر است.")

        if self._stop_event.is_set():
            raise InterruptedError("بررسی مدل به درخواست توقف لغو شد.")
        actual_sha256 = self._sha256_file(partial_path, self._stop_event)
        if actual_sha256 != expected_sha256:
            partial_path.unlink(missing_ok=True)
            etag_path.unlink(missing_ok=True)
            raise RuntimeError(
                "SHA-256 فایل مدل با نسخه رسمی تأییدشده مطابقت ندارد؛ فایل دریافت‌شده حذف شد."
            )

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
                import llama_cpp
                from llama_cpp import Llama
            except ImportError as error:
                raise RuntimeError(
                    "وابستگی llama-cpp-python نصب نیست. دستور نصب در "
                    "PyQtApp/requirements-local.txt و docs/local-translation-installation-fa.md آمده است."
                ) from error

            runtime_marker = (
                Path(llama_cpp.__file__).resolve().parent
                / constants.LOCAL_LLAMA_CPP_MARKER_FILENAME
            )
            try:
                installed_backend_commit = runtime_marker.read_text(encoding="ascii").strip()
            except OSError as error:
                raise RuntimeError(
                    "نسخه سازگار llama.cpp تأیید نشده است؛ "
                    "اسکریپت PyQtApp/scripts/install_local_cpu_runtime.sh را اجرا کنید."
                ) from error
            if installed_backend_commit != constants.LOCAL_LLAMA_CPP_COMMIT:
                raise RuntimeError(
                    "نسخه backend نصب‌شده با Hy-MT3 سازگار نیست؛ "
                    "اسکریپت PyQtApp/scripts/install_local_cpu_runtime.sh را دوباره اجرا کنید."
                )
            try:
                import psutil
            except ImportError as error:
                raise RuntimeError(
                    "وابستگی psutil نصب نیست؛ آن را از PyQtApp/requirements-local.txt نصب کنید."
                ) from error

            if self._stop_event.is_set():
                return
            # Reject insufficient memory before downloading the 1.35 GB model.
            preflight_host_memory = int(psutil.virtual_memory().available)
            preflight_memory = effective_available_memory_bytes(preflight_host_memory)
            self._context_size, batch_size = select_runtime_profile(preflight_memory)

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

            # Re-read available RAM after download and immediately before model load.
            host_available_memory = int(psutil.virtual_memory().available)
            available_memory = effective_available_memory_bytes(host_available_memory)
            self._context_size, batch_size = select_runtime_profile(available_memory)

            self.status_update.emit("مدل دریافت شد؛ در حال بارگذاری مدل محلی روی CPU...")
            cpu_threads = resolve_cpu_threads(
                self.requested_threads,
                detect_available_cpu_count(),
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
                self._release_model()
                return

            metadata = getattr(self._llm, "metadata", {}) or {}
            architecture = str(metadata.get("general.architecture", "")).lower().replace("_", "-")
            if architecture != "hunyuan-dense":
                self._release_model()
                raise RuntimeError(
                    "فایل GGUF معماری Hunyuan Dense مربوط به Hy-MT3 نیست؛ "
                    "فقط مدل سازگار Tencent Hy-MT3-1.8B را انتخاب کنید."
                )
            has_chat_template = any(
                (
                    key == "tokenizer.chat_template"
                    or key.startswith("tokenizer.chat_template.")
                )
                and bool(value)
                for key, value in metadata.items()
            )
            if not has_chat_template:
                self._release_model()
                raise RuntimeError(
                    "فایل GGUF فاقد chat template لازم برای قالب مکالمه Hy-MT3 است."
                )

            if self._stop_event.is_set():
                self._release_model()
                return

            self.model_ready.emit(model_path)
        except InterruptedError:
            self._release_model()
            return
        except Exception as error:
            self._release_model()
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
            protected_source, protected_tokens = protect_translation_tokens(source_text)
            prompt = build_translation_prompt(protected_source, target_language)
            if self._stop_event.is_set():
                return
            prompt_tokens = len(self._llm.tokenize(prompt.encode("utf-8")))
            if self._stop_event.is_set():
                return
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
                min_p=0.0,
                repeat_penalty=1.05,
                max_tokens=max_tokens,
                stream=True,
            )

            output_parts: list[str] = []
            try:
                if self._stop_event.is_set():
                    return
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
                    try:
                        close_stream()
                    except Exception:
                        pass

            if self._stop_event.is_set():
                return

            translated_text = "".join(output_parts).strip()
            if not translated_text:
                raise RuntimeError("مدل محلی خروجی ترجمه خالی برگرداند.")

            if is_simplified_chinese_language_code(target_language_code):
                try:
                    if self._opencc_converter is None:
                        from opencc import OpenCC
                        self._opencc_converter = OpenCC("t2s")
                except ImportError as error:
                    raise RuntimeError(
                        "برای تضمین خروجی چینی ساده‌شده، وابستگی OpenCC نصب نیست؛ "
                        "PyQtApp/requirements-local.txt را نصب کنید."
                    ) from error
                translated_text = self._opencc_converter.convert(translated_text)

            translated_text = restore_translation_tokens(
                translated_text,
                protected_tokens,
            )
            if self._stop_event.is_set():
                return
            self.translation_succeeded.emit(gumid, translated_text)
        except Exception as error:
            if not self._stop_event.is_set():
                self.translation_failed.emit(
                    gumid,
                    f"{type(error).__name__}: {error}",
                )
