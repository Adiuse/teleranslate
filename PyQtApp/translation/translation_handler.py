# PyQtApp/translation/translation_handler.py
import asyncio
import json
import subprocess
import sys
import os
import signal
import datetime
import traceback
from collections import deque
import threading
import uuid
from PyQt6.QtCore import QObject, pyqtSignal, QTimer, QThread
try:
    import websockets
except ImportError:
    websockets = None
from .. import constants
from ..log_sanitizer import sanitize_log_message
from ..utils import process_text_for_translation_state2
from ..text_processors import remove_persian_chars # <--- تغییر: ایمپورت فانکشن جدید
from .local_model_worker import LocalModelWorker
from .local_translation_utils import is_persian_language_code
from .translation_queue import pop_next_translation_request

LOG_PREFIX_HANDLER = "[TranslationHandler]"

class TranslationHandler(QObject):
    translation_status_update = pyqtSignal(str)
    translation_completed = pyqtSignal(dict)
    translation_failed = pyqtSignal(str, str)
    log_message_signal = pyqtSignal(str, str)
    translation_queue_status_signal = pyqtSignal(bool, int)
    gemini_warmup_status_signal = pyqtSignal(bool)
    local_translation_requested = pyqtSignal(str, str, str, str)
    local_model_failed = pyqtSignal(str)
    local_worker_stopped = pyqtSignal()

    PATH_KEY_INCOMING_HIGH = "INCOMING_HIGH"
    PATH_KEY_INCOMING_LOW = "INCOMING_LOW"
    PATH_KEY_OUTGOING_HIGH = "OUTGOING_HIGH"
    PATH_KEY_OUTGOING_LOW = "OUTGOING_LOW"
    HIGH_PRIORITY_PATH_KEYS = frozenset({PATH_KEY_INCOMING_HIGH, PATH_KEY_OUTGOING_HIGH})

    def __init__(self, config_manager, db_manager, parent=None, engine="gemini"):
        super().__init__(parent)
        self.config_manager = config_manager
        self.db_manager = db_manager
        self._parent_app = parent
        self.engine = (engine or "gemini").strip().lower()
        if self.engine not in {"gemini", "local"}:
            raise ValueError(f"Unsupported translation engine: {engine}")

        self._local_thread: QThread | None = None
        self._local_worker: LocalModelWorker | None = None
        self._local_model_ready = False
        self._local_model_failed = False
        self._local_model_error = ""
        self._local_retry_requested = False

        self._log(
            f"Initializing translation handler with engine='{self.engine}'.",
            constants.LOG_LEVEL_TRANSLATION_HANDLER,
        )

        self._node_process: subprocess.Popen | None = None
        self._ws_connection = None
        self._listen_task: asyncio.Task | None = None

        if self.engine == "gemini":
            if websockets is None:
                raise RuntimeError(
                    "وابستگی websockets برای موتور Gemini نصب نیست؛ "
                    "برای موتور محلی نیازی به این وابستگی وجود ندارد."
                )
            try:
                self._ws_uri = self.config_manager.get_translation_service_websocket_uri()
                self._node_script_path = self.config_manager.get_translation_service_node_script_path()
                self._chrome_executable_path = self.config_manager.get_chrome_executable_path()
                self._user_data_dir = self.config_manager.get_chrome_user_data_dir()
                self._chrome_profile_directory = self.config_manager.get_chrome_profile_directory()
                self._node_executable_path = self.config_manager.get_node_executable_path()
                self._max_concurrent_ws_requests = self.config_manager.get_max_concurrent_ws_requests()
                self._log(
                    f"Gemini config loaded: WS_URI='{self._ws_uri}', "
                    f"NodeScript='{self._node_script_path}', "
                    f"MaxReq='{self._max_concurrent_ws_requests}', "
                    f"ChromeProfileDir='{self._chrome_profile_directory}'",
                    constants.LOG_LEVEL_CONFIG_DETAIL,
                )
            except Exception as e_cfg:
                self._log(
                    f"CRITICAL Error reading Gemini configuration: {e_cfg}",
                    constants.LOG_LEVEL_CRITICAL,
                )
                self._ws_uri = "ws://localhost:8080"
                self._node_script_path = ""
                self._chrome_executable_path = ""
                self._user_data_dir = ""
                self._chrome_profile_directory = "Default"
                self._node_executable_path = "node"
                self._max_concurrent_ws_requests = 1
                self.translation_status_update.emit("خطا در خواندن تنظیمات سرویس Gemini!")
        else:
            # Local inference is independent of Node.js, Chrome and WebSocket settings.
            self._ws_uri = ""
            self._node_script_path = ""
            self._chrome_executable_path = ""
            self._user_data_dir = ""
            self._chrome_profile_directory = ""
            self._node_executable_path = ""
            self._max_concurrent_ws_requests = 1

        self._pending_requests = {}
        self._request_queue = deque()
        self._preserved_data_map: dict[str, dict] = {}
        self._is_shutting_down = False
        self._connection_retry_timer = QTimer(self)
        self._connection_retry_timer.setSingleShot(True)
        self._connection_retry_timer.timeout.connect(self.start_service_and_connect)
        self._active_ws_requests_count = 0

        if self.engine == "gemini":
            try:
                self.async_loop = asyncio.get_running_loop()
            except RuntimeError:
                self._log(
                    "No running asyncio event loop found during Gemini initialization.",
                    constants.LOG_LEVEL_CRITICAL,
                )
                self.async_loop = None
        else:
            self.async_loop = None
            
        self._initial_warm_up_command_sent = False


    def _log(self, message: str, level: str = constants.LOG_LEVEL_INFO):
        """
        Logs a message using the parent application's logging mechanism.
        Prepends a prefix to identify messages from this handler.
        Ensures the log level is valid, defaulting to INFO if not.
        """
        valid_levels = [getattr(constants, attr) for attr in dir(constants) if attr.startswith("LOG_LEVEL_")]
        if level not in valid_levels: level = constants.LOG_LEVEL_INFO
        self.log_message_signal.emit(
            f"{LOG_PREFIX_HANDLER} {sanitize_log_message(message)}",
            level,
        )

    def _ensure_node_process_stopped(self):
        """
        Ensures that any existing Node.js service process is stopped.
        It tries to terminate gracefully first, then kills if necessary.
        """
        if self._node_process and self._node_process.poll() is None:
            pid = self._node_process.pid
            self._log(f"Attempting to terminate existing Node.js process (PID: {pid}) before starting/stopping.", constants.LOG_LEVEL_WARN)
            try:
                self._node_process.terminate() 
                self._node_process.wait(timeout=3)
                if self._node_process.poll() is None: 
                    self._log(f"Node.js process (PID: {pid}) did not terminate gracefully after 3s, killing...", constants.LOG_LEVEL_WARN)
                    self._node_process.kill() 
                    self._node_process.wait(timeout=2) 
                if self._node_process.poll() is not None:
                    self._log(f"Previous Node.js process (PID: {pid}) stopped successfully (Return code: {self._node_process.returncode}).", constants.LOG_LEVEL_INFO)
                else:
                    self._log(f"Failed to confirm termination of Node.js process (PID: {pid}) after kill.", constants.LOG_LEVEL_ERROR)
            except subprocess.TimeoutExpired:
                self._log(f"Timeout expired waiting for Node.js process (PID: {pid}) to terminate. It might still be running.", constants.LOG_LEVEL_ERROR)
            except Exception as e:
                self._log(f"Error terminating previous Node.js process (PID: {pid}): {type(e).__name__} - {e}", constants.LOG_LEVEL_ERROR)
            finally:
                self._node_process = None 
        else:
            if self._node_process and self._node_process.poll() is not None:
                 self._log(f"Previous Node.js process (PID: {self._node_process.pid}) was already stopped (Return code: {self._node_process.returncode}).", constants.LOG_LEVEL_DEBUG)
            self._node_process = None

    def start_service_and_connect(self):
        """
        Starts the selected translation provider. Gemini uses Node.js/WebSocket;
        local mode loads the GGUF model on a dedicated CPU worker thread.
        """
        # This method is also used after settings changes. A previous stop must
        # not permanently disable the handler.
        self._is_shutting_down = False

        # Local mode must not read or depend on any Gemini/Node.js/Chrome settings.
        if self.engine == "local":
            self._start_local_model()
            return

        # Refresh Gemini configuration before reconnecting the WebSocket provider.
        self._ws_uri = self.config_manager.get_translation_service_websocket_uri()
        self._node_script_path = self.config_manager.get_translation_service_node_script_path()
        self._chrome_executable_path = self.config_manager.get_chrome_executable_path()
        self._user_data_dir = self.config_manager.get_chrome_user_data_dir()
        self._chrome_profile_directory = self.config_manager.get_chrome_profile_directory()
        self._node_executable_path = self.config_manager.get_node_executable_path()
        self._max_concurrent_ws_requests = self.config_manager.get_max_concurrent_ws_requests()
        self._log(
            f"Gemini config refreshed: WS_URI='{self._ws_uri}', "
            f"NodeScript='{self._node_script_path}', "
            f"MaxReq='{self._max_concurrent_ws_requests}', "
            f"ChromeProfileDir='{self._chrome_profile_directory}'",
            constants.LOG_LEVEL_CONFIG_DETAIL,
        )

        if self._ws_connection is not None:
            self._log("WebSocket connection object exists. Assuming connected or attempting.", constants.LOG_LEVEL_DEBUG)
            if not self._listen_task or (self._listen_task and self._listen_task.done()):
                self._log("Listen task was not running or finished, restarting it.", constants.LOG_LEVEL_DEBUG)
                if self.async_loop and self.async_loop.is_running():
                     self._listen_task = asyncio.ensure_future(self._listen_to_websocket_async(), loop=self.async_loop)
            return
        self._log("Attempting to start/connect to Node.js service and WebSocket...", constants.LOG_LEVEL_INFO)
        self._ensure_node_process_stopped() 
        if not self._node_process or self._node_process.poll() is not None:
            self._start_node_service_process()
        else:
            self._log("Node.js process appears to be already running. Proceeding to connect WebSocket.", constants.LOG_LEVEL_WARN)
        if self.async_loop and self.async_loop.is_running():
            asyncio.ensure_future(self._connect_websocket_async(), loop=self.async_loop)
        else:
            self._log("Asyncio loop not available/running. Cannot connect WebSocket.", constants.LOG_LEVEL_ERROR)
            self._schedule_connection_retry()

    def _start_local_model(self):
        """Start the persistent CPU model worker without blocking the Qt UI."""
        if self._local_thread is not None and self._local_thread.isRunning():
            if self._local_model_ready:
                state = "آماده"
            elif self._local_model_failed:
                state = "در حال پایان عملیات ناموفق"
            else:
                state = "در حال آماده‌سازی"
            self.translation_status_update.emit(f"موتور محلی: {state}")
            return

        if self._local_thread is not None:
            self._local_thread.deleteLater()
        self._local_thread = None
        self._local_worker = None
        self._local_model_ready = False
        self._local_model_failed = False
        self._local_model_error = ""

        try:
            self._local_worker = LocalModelWorker(
                model_path=self.config_manager.get_local_model_path(),
                model_dir=self.config_manager.get_local_model_dir(),
                requested_threads=self.config_manager.get_local_model_threads(),
            )
            self._local_thread = QThread(self)
            self._local_worker.moveToThread(self._local_thread)

            self._local_thread.started.connect(self._local_worker.load_model)
            self.local_translation_requested.connect(self._local_worker.translate)
            self._local_worker.status_update.connect(self.translation_status_update.emit)
            self._local_worker.model_ready.connect(self._on_local_model_ready)
            self._local_worker.model_failed.connect(self._on_local_model_failed)
            self._local_worker.translation_succeeded.connect(
                self._on_local_translation_succeeded
            )
            self._local_worker.translation_failed.connect(
                self._on_local_translation_failed
            )
            self._local_thread.finished.connect(self._local_worker.deleteLater)
            self._local_thread.finished.connect(self._on_local_thread_finished)

            self.translation_status_update.emit(
                "موتور محلی: در حال آماده‌سازی مدل و بررسی فایل‌های موردنیاز..."
            )
            self._local_thread.start()
        except Exception as error:
            self._on_local_model_failed(f"{type(error).__name__}: {error}")

    def retry_local_model(self) -> bool:
        """Retry a failed local-model startup without creating overlapping workers."""
        if self.engine != "local" or self._is_shutting_down:
            return False

        if self._local_thread is not None and self._local_thread.isRunning():
            if not self._local_model_failed:
                return False
            self._local_retry_requested = True
            if self._local_worker is not None:
                self._local_worker.request_stop()
            self._local_thread.quit()
            self.translation_status_update.emit(
                "درخواست تلاش مجدد ثبت شد؛ پس از توقف امن worker آغاز می‌شود."
            )
            return True

        self._start_local_model()
        return not self._local_model_failed

    def is_local_worker_running(self) -> bool:
        return bool(
            self.engine == "local"
            and self._local_thread is not None
            and self._local_thread.isRunning()
        )

    def _on_local_thread_finished(self):
        # Ignore a queued finished signal from an older thread if a replacement
        # worker has already been created.
        finished_thread = self.sender()
        if finished_thread is not None and self._local_thread is not finished_thread:
            finished_thread.deleteLater()
            return

        if finished_thread is not None:
            self._local_thread = None
            finished_thread.deleteLater()
        self._local_worker = None
        self.local_worker_stopped.emit()

        if self._local_retry_requested and not self._is_shutting_down:
            self._local_retry_requested = False
            QTimer.singleShot(0, self._start_local_model)
        elif self._local_model_ready and not self._is_shutting_down:
            self._local_model_ready = False
            QTimer.singleShot(
                0,
                lambda: self._on_local_model_failed(
                    "نخ پردازش مدل محلی به‌صورت غیرمنتظره متوقف شد."
                ),
            )

    def _on_local_model_ready(self, model_path: str):
        if self._is_shutting_down:
            return
        self._local_model_ready = True
        self._local_model_failed = False
        self._local_model_error = ""
        self._log(
            f"Local CPU model is ready: {os.path.basename(model_path)}",
            constants.LOG_LEVEL_SUCCESS,
        )
        self.translation_status_update.emit("موتور ترجمه محلی آماده است.")
        self._emit_queue_status()
        self._process_request_queue()

    def _on_local_model_failed(self, error_message: str):
        if self._is_shutting_down:
            return
        self._local_model_ready = False
        self._local_model_failed = True
        self._local_model_error = str(error_message)
        self._log(
            f"Local model initialization failed: {self._local_model_error}",
            constants.LOG_LEVEL_ERROR,
        )
        self.translation_status_update.emit(
            f"خطای آماده‌سازی مدل محلی: {self._local_model_error}"
        )

        failed_gumids = set()
        while self._request_queue:
            request_data = self._request_queue.popleft()
            gumid = request_data.get("gumid")
            if gumid:
                failed_gumids.add(gumid)

        # A worker may also terminate unexpectedly while one request is active.
        # Release those pending IDs too; otherwise the queue can remain non-idle forever.
        for gumid in list(self._pending_requests):
            self._pending_requests.pop(gumid, None)
            failed_gumids.add(gumid)

        self._active_ws_requests_count = 0
        for gumid in failed_gumids:
            self._preserved_data_map.pop(gumid, None)
            self.translation_failed.emit(gumid, self._local_model_error)

        if self._local_thread is not None and self._local_thread.isRunning():
            self._local_thread.quit()
        self._emit_queue_status()
        QTimer.singleShot(
            0,
            lambda error=self._local_model_error: self.local_model_failed.emit(error),
        )

    def _on_local_translation_succeeded(self, gumid: str, translated_text: str):
        # Both providers expose the same success contract to MainApp.
        self._handle_translation_response_success(
            gumid,
            {
                "translated_message": translated_text,
                "status": "success",
                "provider": "local",
            },
        )

    def _on_local_translation_failed(self, gumid: str, error_message: str):
        self._handle_translation_response_error(gumid, error_message)

    def _start_node_service_process(self):
        """
        Starts the Node.js service as a subprocess.
        Configures paths for Node executable, script, Chrome, and user data.
        Logs stdout and stderr from the Node process.
        """
        if not self._node_script_path or not os.path.exists(self._node_script_path):
            self._log(f"Node.js service script path is invalid or not found: '{self._node_script_path}'. Cannot start service.", constants.LOG_LEVEL_CRITICAL)
            self.translation_status_update.emit("سرویس ترجمه: خطای مسیر اسکریپت Node")
            return
        try:
            # اضافه کردن _chrome_profile_directory به آرگومان‌ها
            args = [
                self._node_executable_path, 
                self._node_script_path,
                self._chrome_executable_path,
                self._user_data_dir,
                self._chrome_profile_directory # NEW ARGUMENT
            ]
            self._log(f"Starting Node.js service with command: {' '.join(args)}", constants.LOG_LEVEL_INFO)
            creation_flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
            self._node_process = subprocess.Popen(
                args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8', creationflags=creation_flags,
                cwd=os.path.dirname(self._node_script_path) 
            )
            self._log(f"Node.js service process started with PID: {self._node_process.pid if self._node_process else 'UNKNOWN'}", constants.LOG_LEVEL_INFO)
            threading.Thread(target=self._log_subprocess_output, args=(self._node_process.stdout, "NODE_STDOUT"), daemon=True).start()
            threading.Thread(target=self._log_subprocess_output, args=(self._node_process.stderr, "NODE_STDERR"), daemon=True).start()
        except FileNotFoundError: 
            self._log(f"Node.js executable not found at '{self._node_executable_path}'. Please ensure Node.js is installed and in PATH, or configure the path correctly.", constants.LOG_LEVEL_CRITICAL)
            self.translation_status_update.emit("سرویس ترجمه: Node.js یافت نشد")
            self._node_process = None
        except Exception as e:
            self._log(f"Failed to start Node.js service process: {type(e).__name__} - {e}", constants.LOG_LEVEL_CRITICAL)
            self._log(traceback.format_exc(), constants.LOG_LEVEL_DEBUG)
            self._node_process = None

    def _log_subprocess_output(self, pipe, pipe_name):
        """
        Reads and logs output from a subprocess pipe (stdout or stderr).
        This runs in a separate thread for each pipe.
        """
        try:
            if pipe is None: return 
            for line in iter(pipe.readline, ''):
                # Node stdout/stderr can contain source or translated message text.
                self._log(
                    f"[{pipe_name}] Node process emitted {len(line)} characters; content redacted.",
                    constants.LOG_LEVEL_PUPPETEER,
                )
        except ValueError:
            self._log(f"ValueError reading from Node.js {pipe_name} (pipe likely closed during shutdown).", constants.LOG_LEVEL_DEBUG)
        except Exception as e:
            self._log(f"Error reading from Node.js {pipe_name}: {type(e).__name__} - {e}", constants.LOG_LEVEL_ERROR)
        finally:
            if pipe and not pipe.closed:
                try: pipe.close()
                except Exception: pass

    async def _connect_websocket_async(self):
        """
        Asynchronously connects to the WebSocket server.
        If successful, sends a warm-up command and starts listening for messages.
        Schedules a retry on failure if not shutting down.
        """
        if self._is_shutting_down: return
        if self._ws_connection is not None: return

        try:
            self._log(f"Attempting to connect to WebSocket: {self._ws_uri}", constants.LOG_LEVEL_INFO)
            self._ws_connection = await websockets.connect(
                self._ws_uri, open_timeout=10, close_timeout=5, ping_interval=20, ping_timeout=15
            )
            self._log(f"✅ Successfully connected to WebSocket: {self._ws_uri}", constants.LOG_LEVEL_SUCCESS)
            self.translation_status_update.emit("سرویس ترجمه: متصل")
            
            if not self._initial_warm_up_command_sent:
                await self.send_warm_up_command_to_node()   
                self._initial_warm_up_command_sent = True

            if not self._listen_task or (self._listen_task and self._listen_task.done()):
                if self.async_loop and self.async_loop.is_running():
                    self._listen_task = asyncio.ensure_future(self._listen_to_websocket_async(), loop=self.async_loop)
                else:
                    self._log("Asyncio loop not running, cannot start listen task!", constants.LOG_LEVEL_CRITICAL)
            
            self._emit_queue_status()
            self._process_request_queue()

        except (websockets.exceptions.WebSocketException, ConnectionRefusedError, OSError, asyncio.TimeoutError) as e:
            self._log(f"❌ WebSocket connection failed: {type(e).__name__} - {e}", constants.LOG_LEVEL_ERROR)
            if self._ws_connection:
                try: await self._ws_connection.close()
                except: pass
            self._ws_connection = None
            self.translation_status_update.emit(f"سرویس ترجمه: خطا در اتصال ({type(e).__name__})")
            self._schedule_connection_retry()
        except Exception as e_general:
            self._log(f"❌ Unexpected error during WebSocket connection: {type(e_general).__name__} - {e_general}", constants.LOG_LEVEL_ERROR)
            self._log(traceback.format_exc(), constants.LOG_LEVEL_DEBUG)
            if self._ws_connection:
                try: await self._ws_connection.close()
                except: pass
            self._ws_connection = None
            self.translation_status_update.emit("سرویس ترجمه: خطای ناشناخته در اتصال")
            self._schedule_connection_retry()

    def _schedule_connection_retry(self):
        """
        Schedules a delayed attempt to reconnect to the WebSocket server.
        Does not schedule if already shutting down or a retry is active.
        """
        if not self._is_shutting_down and not self._connection_retry_timer.isActive():
            retry_delay_ms = 7000 
            self._log(f"Scheduling WebSocket connection retry in {retry_delay_ms / 1000} seconds.", constants.LOG_LEVEL_INFO)
            self._connection_retry_timer.start(retry_delay_ms)

    async def _listen_to_websocket_async(self):
        """
        Asynchronously listens for messages from the WebSocket server.
        Processes received JSON messages, handling translations, errors, and status updates.
        Handles connection closure and schedules retries if needed.
        """
        if self._ws_connection is None:
             self._log("Cannot listen, WebSocket connection object is None.", constants.LOG_LEVEL_ERROR)
             if not self._is_shutting_down: self._schedule_connection_retry()
             self._listen_task = None
             return
        self._log(f"👂 Starting to listen for messages from WebSocket server ({self._ws_uri})...", constants.LOG_LEVEL_DEBUG)
        try:
            async for message_str in self._ws_connection:
                if self._is_shutting_down:
                    self._log("Shutting down, breaking listen loop.", constants.LOG_LEVEL_DEBUG); break
                self._log(
                    f"WebSocket response received from Node ({len(message_str)} characters; content redacted).",
                    constants.LOG_LEVEL_WEBSOCKET,
                )
                try:
                    data = json.loads(message_str)
                    gumid = data.get("gumid")
                    status = data.get("status")
                    if status == "connected":
                        self._log("Node.js WebSocket connection confirmed.", constants.LOG_LEVEL_INFO)
                        self.translation_status_update.emit("سرویس ترجمه: Node.js آماده است")
                        continue
                        
                    # ADD THIS NEW BLOCK to handle warm-up success
                    if gumid and gumid.startswith("py_warmup_cmd_") and status == "success":
                        self._log(f"✅ Node.js warm-up successful. Gemini is ready.", constants.LOG_LEVEL_SUCCESS)
                        self.gemini_warmup_status_signal.emit(True)
                        continue

                    if status == "busy" and gumid: 
                        self._log(f"Node.js service busy for path {data.get('path_key')}. GUMID {gumid} requeued/failed by Node.", constants.LOG_LEVEL_WARN)
                        self._handle_node_response_error(gumid, f"سرویس Node برای مسیر {data.get('path_key')} مشغول است. لطفاً مجدداً تلاش کنید.")
                        continue
                        
                    if "error" in data and gumid:
                        self._log(
                            f"Node provider error for GUMID {gumid}; error_length={len(str(data['error']))}.",
                            constants.LOG_LEVEL_ERROR,
                        )
                        self._handle_node_response_error(gumid, data["error"])
                    elif "translated_message" in data and gumid:
                        if gumid and gumid.startswith("warmup_cmd_") and status == "success":
                            self._log("Node.js warm-up command processed.", constants.LOG_LEVEL_INFO)
                        else: 
                            self._log(
                                f"Node translation completed for GUMID {gumid} "
                                f"({len(str(data.get('translated_message', '')))} characters).",
                                constants.LOG_LEVEL_SUCCESS,
                            )
                            self._handle_node_response_success(gumid, data)
                    elif gumid: 
                         self._log(
                             f"Unknown Node response for GUMID {gumid}; keys={sorted(data.keys())[:20]}.",
                             constants.LOG_LEVEL_WARN,
                         )
                         self._handle_node_response_error(gumid, "پاسخ با فرمت ناشناخته از سرویس Node.js")
                    else: 
                        self._log(
                            f"Unknown Node response without GUMID; keys={sorted(data.keys())[:20]}.",
                            constants.LOG_LEVEL_WARN,
                        )
                except json.JSONDecodeError:
                    self._log(
                        f"Failed to decode Node JSON response ({len(message_str)} characters).",
                        constants.LOG_LEVEL_ERROR,
                    )
                except Exception as e_proc_msg:
                    self._log(
                        f"Error processing Node response: {type(e_proc_msg).__name__}.",
                        constants.LOG_LEVEL_ERROR,
                    )
        except websockets.exceptions.ConnectionClosed as e_closed:
            log_level_on_close = constants.LOG_LEVEL_WARN if self._is_shutting_down else constants.LOG_LEVEL_ERROR
            self._log(f"🔌 WebSocket connection closed: Code={e_closed.code}, Reason='{e_closed.reason}'. Shutting down: {self._is_shutting_down}", log_level_on_close)
            self._ws_connection = None 
        except asyncio.CancelledError:
            self._log("WebSocket listen task was cancelled.", constants.LOG_LEVEL_INFO)
        except Exception as e_listen_loop:
            self._log(f"💥 Unexpected error in WebSocket listening loop: {type(e_listen_loop).__name__} - {e_listen_loop}", constants.LOG_LEVEL_CRITICAL)
            self._log(traceback.format_exc(), constants.LOG_LEVEL_DEBUG)
            self._ws_connection = None 
        finally:
            self._log(f"👂 WebSocket listening loop finished for {self._ws_uri}.", constants.LOG_LEVEL_DEBUG)
            if self._ws_connection is None and not self._is_shutting_down:
                self.translation_status_update.emit("سرویس ترجمه: اتصال قطع شد. تلاش مجدد...")
                self._schedule_connection_retry()
            self._listen_task = None

    def _handle_node_response_success(self, gumid: str, response_data: dict):
        """Backward-compatible WebSocket response entry point."""
        self._handle_translation_response_success(gumid, response_data)

    def _handle_translation_response_success(self, gumid: str, response_data: dict):
        """
        Handles a successful response from either translation provider.
        Reconstructs the final message with emojis, applies Persian character removal
        for outgoing messages, and emits the translation_completed signal.
        """
        if gumid not in self._pending_requests:
            self._log(
                f"Success for non-pending GUMID {gumid} discarded; "
                f"response_length={len(str(response_data.get('translated_message', '')))}.",
                constants.LOG_LEVEL_WARN,
            )
            return

        original_request_data = self._pending_requests.pop(gumid)
        self._active_ws_requests_count = max(0, self._active_ws_requests_count - 1)
        
        preserved_data = self._preserved_data_map.pop(gumid, None)
        if preserved_data is None:
            self._log(f"ERROR: preserved_data for GUMID {gumid} not found! Emoji reconstruction/original text might be incorrect.", constants.LOG_LEVEL_ERROR)
            leading_emojis = ""
            trailing_emojis = ""
            raw_original_text_for_db = original_request_data.get('raw_original_text_with_all_emojis',
                                                               response_data.get('original_text', '[متن اصلی یافت نشد]'))
            original_message_payload = original_request_data.get('original_message_payload', {})
        else:
            leading_emojis = preserved_data.get('leading_emojis', '')
            trailing_emojis = preserved_data.get('trailing_emojis', '')
            raw_original_text_for_db = preserved_data.get('raw_original_text', '[متن اصلی خام یافت نشد در preserved_data]')
            original_message_payload = preserved_data.get('original_message_payload', {})

        # The selected in-process engine is authoritative; never trust a provider
        # label echoed by a remote Node/WebSocket response.
        provider = self.engine
        translated_text_from_node = response_data.get("translated_message", "")
        if provider == "local":
            # The local worker has already restored every protected token and emoji.
            final_translated_text_with_emojis_and_prefix = translated_text_from_node
        else:
            final_translated_text_with_emojis_and_prefix = (
                leading_emojis + translated_text_from_node + trailing_emojis
            )

        # --- تغییر: اعمال حذف کاراکترهای فارسی برای پیام‌های خروجی ---
        path_key_of_request = original_request_data.get("path_key", "")
        is_outgoing_message = "OUTGOING" in path_key_of_request.upper()

        text_to_emit = final_translated_text_with_emojis_and_prefix
        if is_outgoing_message:
            local_target_language = str(original_request_data.get("target_lang", "")).lower()
            should_remove_persian = not (
                self.engine == "local"
                and is_persian_language_code(local_target_language)
            )
            if should_remove_persian:
                self._log(
                    f"GUMID {gumid} is outgoing (Path: {path_key_of_request}). "
                    "Applying Persian character removal.",
                    constants.LOG_LEVEL_INFO,
                )
                text_to_emit = remove_persian_chars(final_translated_text_with_emojis_and_prefix)
                self._log(
                    f"GUMID {gumid} after Persian removal; output_length={len(text_to_emit)}.",
                    constants.LOG_LEVEL_DEBUG,
                )
        # --- پایان تغییر ---

        if not original_message_payload: 
            self._log(f"WARN: original_message_payload for GUMID {gumid} is empty. Using minimal data.", constants.LOG_LEVEL_WARN)
            original_message_payload = {"gumid": gumid}

        completed_data_for_main_app = original_message_payload.copy()
        completed_data_for_main_app.update({
            "gumid": gumid,
            "original_message": raw_original_text_for_db,
            "translated_message": text_to_emit,
            "translation_timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "status": response_data.get("status", "success_from_node_ws"),
            "translation_provider": provider,
        })
        
        self.translation_completed.emit(completed_data_for_main_app)
        provider_label = "مدل محلی" if provider == "local" else "Gemini"
        self.translation_status_update.emit(f"{gumid}: ترجمه موفق ({provider_label})")
        self._emit_queue_status()
        self._process_request_queue()

    def _handle_node_response_error(self, gumid: str | None, error_message: str):
        """Backward-compatible WebSocket error entry point."""
        self._handle_translation_response_error(gumid, error_message)

    def _handle_translation_response_error(self, gumid: str | None, error_message: str):
        """
        Handles an error response from the selected translation provider.
        Removes the request from pending, emits failure signals, and updates status.
        """
        if not gumid: 
            self._log(
                f"Translation provider error without GUMID; error_length={len(str(error_message))}.",
                constants.LOG_LEVEL_ERROR,
            )
            return
        if gumid not in self._pending_requests:
            self._log(
                f"Error for non-pending GUMID {gumid} discarded; error_length={len(str(error_message))}.",
                constants.LOG_LEVEL_WARN,
            )
            return
        self._pending_requests.pop(gumid, None)
        self._active_ws_requests_count = max(0, self._active_ws_requests_count - 1)
        self._preserved_data_map.pop(gumid, None)
        self.translation_failed.emit(gumid, str(error_message))
        provider_label = "مدل محلی" if self.engine == "local" else "Gemini"
        self.translation_status_update.emit(
            f"{gumid}: خطای ترجمه ({provider_label}) - {str(error_message)[:70]}"
        )
        self._emit_queue_status()
        self._process_request_queue() 

    def add_item_to_queue(self, gumid: str, message_data_from_main_app: dict, priority_path_key: str):
        if self.engine == "local" and self._is_shutting_down:
            self.translation_failed.emit(
                gumid,
                "موتور ترجمه محلی در حال خاموش شدن است؛ درخواست جدید پذیرفته نشد.",
            )
            return

        raw_text_received = message_data_from_main_app.get('raw_original_text_with_all_emojis', "")
        self._log(
            f"[AddItem GUMID:{gumid}] Path: {priority_path_key}; source_length={len(raw_text_received)}.",
            constants.LOG_LEVEL_QUEUE,
        )
        if gumid in self._pending_requests or any(item['gumid'] == gumid for item in self._request_queue):
            self._log(f"[AddItem GUMID:{gumid}] Already pending/queued. Ignoring.", constants.LOG_LEVEL_QUEUE_DEBUG); return
        
        db_data = self.db_manager.get_message_data_by_gumid(gumid) if self.db_manager else None
        if db_data and db_data.get("translated_message"):
            self._log(f"[AddItem GUMID:{gumid}] Already translated in DB. Not queueing.", constants.LOG_LEVEL_INFO); self._emit_queue_status(); return

        prefixed_text = message_data_from_main_app.get('message_text_for_translator', "")
        raw_original = message_data_from_main_app.get('raw_original_text_with_all_emojis', "")

        if self.engine == "local":
            # The raw user payload is authoritative for Local; never pass an
            # internal Gemini instruction prefix or strip emoji before token protection.
            source_text = raw_original
            if not source_text.strip():
                self._emit_queue_status()
                return
            _, text_without_emojis, _ = process_text_for_translation_state2(source_text)
            leading, trailing = "", ""
            core_node = source_text
            has_translatable_core = bool(text_without_emojis.strip())
        else:
            # Preserve Gemini's established prefixed-text and state-2 emoji path.
            source_text = prefixed_text
            if not source_text.strip():
                self._emit_queue_status()
                return
            leading, core_node, trailing = process_text_for_translation_state2(source_text)
            has_translatable_core = bool(core_node.strip())

        self._log(
            f"[AddItem GUMID:{gumid}] Provider source length={len(core_node)}",
            constants.LOG_LEVEL_DEBUG,
        )
        self._preserved_data_map[gumid] = {
            'leading_emojis': leading,
            'trailing_emojis': trailing,
            'raw_original_text': raw_original,
            'original_message_payload': message_data_from_main_app.get('original_message_payload', message_data_from_main_app.copy())
        }

        if not has_translatable_core:
            self._log(f"[AddItem GUMID:{gumid}] No core text after emoji/prefix processing. Emitting as completed.", constants.LOG_LEVEL_INFO)
            preserved = self._preserved_data_map.pop(gumid)
            final_text_without_translation = preserved['raw_original_text']
            path_key_of_request = priority_path_key
            is_outgoing_message = "OUTGOING" in path_key_of_request.upper()
            text_to_emit_no_core = final_text_without_translation
            if is_outgoing_message:
                self._log(
                    f"GUMID {gumid} (outgoing, no translatable core); "
                    f"original_length={len(text_to_emit_no_core)}.",
                    constants.LOG_LEVEL_DEBUG,
                )
            
            original_payload = preserved['original_message_payload']
            completed_data = original_payload.copy()
            completed_data.update({
                "gumid": gumid, 
                "original_message": final_text_without_translation,
                "translated_message": text_to_emit_no_core,
                "translation_timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "status": "no_text_to_translate_after_emoji_processing_ws",
                "translation_provider": self.engine,
            })
            self.translation_completed.emit(completed_data)
            self.translation_status_update.emit(f"{gumid}: متنی برای ترجمه نبود (فقط ایموجی/پیشوند)."); self._emit_queue_status(); return

        if self.engine == "local" and self._local_model_failed:
            self._preserved_data_map.pop(gumid, None)
            self.translation_failed.emit(
                gumid,
                self._local_model_error or "موتور ترجمه محلی آماده نیست.",
            )
            self._emit_queue_status()
            return

        request_node_payload = {
            "gumid": gumid,
            "text_to_translate": core_node,
            "path_key": priority_path_key,
            "raw_original_text_with_all_emojis": raw_original,
            "original_message_payload": self._preserved_data_map[gumid]["original_message_payload"],
        }

        if self.engine == "gemini":
            url_path = ""
            if priority_path_key == self.PATH_KEY_INCOMING_HIGH:
                url_path = self.config_manager.get_incoming_high_priority_gemini_url_config()
            elif priority_path_key == self.PATH_KEY_INCOMING_LOW:
                url_path = self.config_manager.get_incoming_low_priority_gemini_url_config()
            elif priority_path_key == self.PATH_KEY_OUTGOING_HIGH:
                url_path = self.config_manager.get_outgoing_high_priority_gemini_url_config()
            elif priority_path_key == self.PATH_KEY_OUTGOING_LOW:
                url_path = self.config_manager.get_outgoing_low_priority_gemini_url_config()

            if not url_path:
                self._log(
                    f"ERROR: Gemini URL for path_key '{priority_path_key}' is not configured. "
                    f"Cannot translate GUMID {gumid}.",
                    constants.LOG_LEVEL_ERROR,
                )
                self.translation_failed.emit(
                    gumid,
                    f"URL برای مسیر {priority_path_key} تنظیم نشده.",
                )
                self._preserved_data_map.pop(gumid, None)
                self._emit_queue_status()
                return

            request_node_payload.update(
                {
                    "gemini_url": url_path,
                    "config": {
                        "chrome_executable_path": self._chrome_executable_path,
                        "user_data_dir": self._user_data_dir,
                        "chrome_profile_directory": self._chrome_profile_directory,
                    },
                }
            )
        else:
            default_target = (
                "fa"
                if "INCOMING" in priority_path_key.upper()
                else self.config_manager.get_target_lang_for_outgoing(
                    "zh" if self.engine == "local" else "en"
                )
            )
            target_language = (
                message_data_from_main_app.get("target_lang") or default_target or "en"
            )
            request_node_payload.update(
                {
                    "target_lang": str(target_language),
                    "source_lang": str(message_data_from_main_app.get("source_lang") or ""),
                }
            )
        
        self._request_queue.append(request_node_payload)
        self._log(f"[AddItem GUMID:{gumid}] Added to py-queue for path '{priority_path_key}'. QSize: {len(self._request_queue)}", constants.LOG_LEVEL_QUEUE)
        self.translation_status_update.emit(f"{gumid}: در صف ترجمه ({priority_path_key})")
        self._emit_queue_status()
        self._process_request_queue()

    def _process_request_queue(self):
        """
        Processes the request queue, sending items to the Node.js service
        via WebSocket as long as the connection is active and the number of
        concurrent requests does not exceed the maximum allowed.
        """
        if self._is_shutting_down:
            return

        if self.engine == "local":
            if self._local_model_failed:
                return
            if not self._local_model_ready:
                self._emit_queue_status()
                return
            if self._local_worker is None or self._local_thread is None or not self._local_thread.isRunning():
                self._on_local_model_failed("مدل محلی آماده نیست یا نخ پردازش آن متوقف شده است.")
                return

            # A single persistent worker serializes CPU inference and protects the
            # model context from concurrent access.
            while self._request_queue and self._active_ws_requests_count < 1:
                request_data = pop_next_translation_request(
                    self._request_queue,
                    self.HIGH_PRIORITY_PATH_KEYS,
                )
                gumid = request_data["gumid"]

                db_data_check = self.db_manager.get_message_data_by_gumid(gumid) if self.db_manager else None
                if db_data_check and db_data_check.get("translated_message"):
                    self._preserved_data_map.pop(gumid, None)
                    self._emit_queue_status()
                    continue

                self._pending_requests[gumid] = request_data
                self._active_ws_requests_count += 1
                self.translation_status_update.emit(f"{gumid}: ارسال به مدل محلی...")
                self.local_translation_requested.emit(
                    gumid,
                    request_data.get("text_to_translate", ""),
                    request_data.get("target_lang", "fa"),
                    request_data.get("source_lang", ""),
                )

            self._emit_queue_status()
            return

        if self._ws_connection is None:
             self._log("WS connection object is None. Cannot process queue. Scheduling retry if not already.", constants.LOG_LEVEL_WARN)
             if not self._connection_retry_timer.isActive(): self._schedule_connection_retry()
             return

        while self._request_queue and self._active_ws_requests_count < self._max_concurrent_ws_requests:
            request_data = pop_next_translation_request(
                self._request_queue,
                self.HIGH_PRIORITY_PATH_KEYS,
            )
            gumid = request_data["gumid"]
            
            db_data_check = self.db_manager.get_message_data_by_gumid(gumid) if self.db_manager else None
            if db_data_check and db_data_check.get("translated_message"):
                # این شرط ممکن است نیاز به بازبینی داشته باشد اگر پیام‌های خروجی ترجمه‌شده
                # نیاز به پردازش مجدد (حذف فارسی) داشته باشند، حتی اگر در دیتابیس هستند.
                # اما فعلاً طبق توضیحات، اگر در دیتابیس هست، از آن رد می‌شویم.
                self._log(f"GUMID {gumid} (from py-queue) already translated in DB. Skipping.", constants.LOG_LEVEL_INFO)
                self._preserved_data_map.pop(gumid, None); self._emit_queue_status(); continue 
            
            self._pending_requests[gumid] = request_data # شامل path_key هم می‌شود
            self._active_ws_requests_count += 1
            self._log(f"[ProcessQ GUMID:{gumid}] Sending to Node (Path: {request_data['path_key']}). Active WS reqs: {self._active_ws_requests_count}", constants.LOG_LEVEL_QUEUE)
            self.translation_status_update.emit(f"{gumid}: ارسال به سرویس Node.js...")
            
            if self.async_loop and self.async_loop.is_running():
                asyncio.ensure_future(self._send_to_websocket_async(request_data), loop=self.async_loop)
            else:
                self._log("CRITICAL: Asyncio loop not running in _process_request_queue. Cannot send message.", constants.LOG_LEVEL_CRITICAL)
                self._handle_send_failure(gumid, "Asyncio loop not available for sending")
        self._emit_queue_status() 

    async def _send_to_websocket_async(self, payload: dict):
        """
        Asynchronously sends a JSON payload to the WebSocket server.
        Handles send failures and connection closures.
        """
        gumid_to_send = payload.get("gumid", "UNKNOWN_GUMID_IN_SEND")
        if self._ws_connection is None:
             self._log(f"Cannot send GUMID {gumid_to_send}: WebSocket connection object is None.", constants.LOG_LEVEL_ERROR)
             self._handle_send_failure(gumid_to_send, "WebSocket not connected (object is None)")
             return
        try:
            source_length = len(str(payload.get("message_text_for_translator", "")))
            self._log(
                f"Attempting to send GUMID {gumid_to_send} via WebSocket; "
                f"path={payload.get('path_key')}; source_length={source_length}; payload redacted.",
                constants.LOG_LEVEL_WEBSOCKET,
            )
            await self._ws_connection.send(json.dumps(payload))
            self._log(f"GUMID {gumid_to_send} successfully sent to Node.js.", constants.LOG_LEVEL_DEBUG)
        except websockets.exceptions.ConnectionClosed as e_closed:
            self._log(f"Failed to send GUMID {gumid_to_send}: WebSocket conn closed during send. Code: {e_closed.code}, Reason: '{e_closed.reason}'", constants.LOG_LEVEL_ERROR)
            self._ws_connection = None 
            self._handle_send_failure(gumid_to_send, f"Connection closed (code {e_closed.code})")
        except Exception as e: 
            self._log(f"Error sending GUMID {gumid_to_send} via WebSocket: {type(e).__name__} - {e}", constants.LOG_LEVEL_ERROR)
            self._handle_send_failure(gumid_to_send, str(e))

    def _handle_send_failure(self, gumid: str | None, reason: str):
        """
        Handles failures that occur when trying to send a message via WebSocket.
        Updates request status, emits failure signals, and may schedule a connection retry.
        """
        if not gumid: self._log(f"Send failure for UNKNOWN GUMID. Reason: {reason}", constants.LOG_LEVEL_ERROR); return
        self._log(f"Handling send failure for GUMID {gumid}. Reason: {reason}", constants.LOG_LEVEL_ERROR)
        if gumid in self._pending_requests:
            self._pending_requests.pop(gumid) # Remove from pending if send failed
            self._active_ws_requests_count = max(0, self._active_ws_requests_count - 1)
        self._preserved_data_map.pop(gumid, None) # Clean up preserved data as well
        self.translation_failed.emit(gumid, f"ارسال به سرویس ترجمه ناموفق: {reason}")
        self._emit_queue_status()
        if self._ws_connection is None and not self._connection_retry_timer.isActive() and not self._is_shutting_down:
            self._schedule_connection_retry()

    def get_pending_count(self) -> int:
        """Returns the total number of pending and queued translation requests."""
        return len(self._pending_requests) + len(self._request_queue)

    def is_queue_idle(self) -> bool:
        """Checks if the translation queue and active requests are empty."""
        return len(self._request_queue) == 0 and self._active_ws_requests_count == 0

    def _emit_queue_status(self):
        """
        Emits signals indicating the current status of the translation queue
        and the overall connection status of the translation service.
        """
        py_pending_count = len(self._request_queue) 
        active_to_node_count = self._active_ws_requests_count 
        total_handler_pending = py_pending_count + active_to_node_count 
        is_handler_idle = total_handler_pending == 0 
        if self.engine == "local":
            if self._is_shutting_down:
                engine_status = "در حال خاموش شدن"
            elif self._local_model_failed:
                engine_status = "خطا در آماده‌سازی"
            elif self._local_model_ready:
                engine_status = "آماده روی CPU"
            else:
                engine_status = "در حال دانلود/بارگذاری مدل"
            status_text = f"موتور محلی: {engine_status}"
            status_text += f" | صف: {py_pending_count}"
            if active_to_node_count:
                status_text += f" | فعال: {active_to_node_count}"
        else:
            status_text = "سرویس ترجمه: "
            if self._ws_connection is not None:
                status_text += "متصل"
            elif self._connection_retry_timer and self._connection_retry_timer.isActive():
                status_text += "در حال تلاش برای اتصال..."
            elif self._is_shutting_down:
                status_text += "در حال خاموش شدن..."
            else:
                status_text += "قطع (یا در حال راه‌اندازی)"
            status_text += f" | صف پایتون: {py_pending_count}"
            if self._ws_connection is not None or active_to_node_count > 0:
                status_text += f" | فعال به Node: {active_to_node_count}"
        self.translation_queue_status_signal.emit(is_handler_idle, total_handler_pending)
        self.translation_status_update.emit(status_text)
        if self.engine == "gemini":
            ws_state_log = "Exists" if self._ws_connection is not None else "None"
            if self._ws_connection:
                self._log(
                    f"Queue status: PyQ={py_pending_count}, ActiveToNode={active_to_node_count}, "
                    f"TotalPendingPySide={total_handler_pending}. WS: {ws_state_log}",
                    constants.LOG_LEVEL_QUEUE_DEBUG,
                )

    def stop_all_translations(self) -> bool:
        """Stop the active provider; return False while a local native worker is still alive."""
        self._log("Stopping translation provider...", constants.LOG_LEVEL_INFO)

        if self._is_shutting_down:
            if self.engine == "local":
                if self._local_thread is not None and self._local_thread.isRunning():
                    return False
                if self._local_thread is not None:
                    self._local_thread.deleteLater()
                    self._local_thread = None
                self._local_worker = None
                self._local_model_ready = False
            return True

        self._is_shutting_down = True

        if self._connection_retry_timer:
            self._connection_retry_timer.stop()

        if self._listen_task and not self._listen_task.done():
            self._listen_task.cancel()

        self._request_queue.clear()
        self._pending_requests.clear()
        self._preserved_data_map.clear()
        self._active_ws_requests_count = 0

        if self.engine == "local":
            if self._local_worker is not None:
                try:
                    self._local_worker.request_stop()
                except RuntimeError:
                    # The worker QObject may already have been deleted by QThread.
                    self._local_worker = None

            if self._local_thread is not None:
                if self._local_thread.isRunning():
                    # Never block the GUI thread waiting for native inference.
                    # request_stop() is observed by the worker; finished is
                    # handled asynchronously by _on_local_thread_finished.
                    self._local_thread.quit()
                    self._log(
                        "Local worker stop requested; waiting asynchronously for native resources to close.",
                        constants.LOG_LEVEL_WARN,
                    )
                    return False
                self._local_thread.deleteLater()

            self._local_thread = None
            self._local_worker = None
            self._local_model_ready = False
            self._log("Local translation worker stopped.", constants.LOG_LEVEL_SUCCESS)
            return True

        if self._ws_connection is not None and self.async_loop and self.async_loop.is_running():
            asyncio.run_coroutine_threadsafe(self._ws_connection.close(), self.async_loop)
            self._ws_connection = None

        if self._node_process and self._node_process.poll() is None:
            pid = self._node_process.pid
            self._log(
                f"Node.js process (PID: {pid}) is running. Sending graceful shutdown signal (SIGINT)...",
                constants.LOG_LEVEL_INFO,
            )
            try:
                if sys.platform == "win32":
                    os.kill(pid, signal.CTRL_C_EVENT)
                else:
                    self._node_process.send_signal(signal.SIGINT)
                self._node_process.wait(timeout=8)
                self._log(
                    f"Node.js process (PID: {pid}) terminated gracefully.",
                    constants.LOG_LEVEL_SUCCESS,
                )
            except subprocess.TimeoutExpired:
                self._log(
                    f"Node.js process (PID: {pid}) did not terminate gracefully after 8 seconds. Killing it.",
                    constants.LOG_LEVEL_WARN,
                )
                self._node_process.kill()
            except Exception as error:
                self._log(
                    f"An error occurred during graceful shutdown: {error}. Forcefully killing it.",
                    constants.LOG_LEVEL_ERROR,
                )
                self._node_process.kill()
        else:
            self._log("Node.js process was not running or already terminated.", constants.LOG_LEVEL_INFO)

        self._log("Translation provider shutdown complete.", constants.LOG_LEVEL_INFO)
        return True

    def _get_path_urls_from_config(self) -> dict:
            """
            Retrieves Gemini URLs for different translation paths from the ConfigManager.
            Uses default constants as fallbacks if specific configurations are missing or invalid.
            Returns a dictionary mapping path keys to their corresponding URLs.
            """
            self._log("Attempting to fetch path URLs from ConfigManager...", constants.LOG_LEVEL_DEBUG)
            urls = {}
            if self.config_manager:
                try:
                    cfg_og_high = self.config_manager.get_outgoing_high_priority_gemini_url_config()
                    self._log("[URL_FETCH] Outgoing high-priority Gemini URL configured (redacted).", constants.LOG_LEVEL_DEBUG)
                    urls[self.PATH_KEY_OUTGOING_HIGH] = cfg_og_high

                    cfg_og_low = self.config_manager.get_outgoing_low_priority_gemini_url_config()
                    self._log("[URL_FETCH] Outgoing low-priority Gemini URL configured (redacted).", constants.LOG_LEVEL_DEBUG)
                    urls[self.PATH_KEY_OUTGOING_LOW] = cfg_og_low

                    cfg_inc_high = self.config_manager.get_incoming_high_priority_gemini_url_config()
                    self._log("[URL_FETCH] Incoming high-priority Gemini URL configured (redacted).", constants.LOG_LEVEL_DEBUG)
                    urls[self.PATH_KEY_INCOMING_HIGH] = cfg_inc_high

                    cfg_inc_low = self.config_manager.get_incoming_low_priority_gemini_url_config()
                    self._log("[URL_FETCH] Incoming low-priority Gemini URL configured (redacted).", constants.LOG_LEVEL_DEBUG)
                    urls[self.PATH_KEY_INCOMING_LOW] = cfg_inc_low

                    for key in [self.PATH_KEY_OUTGOING_HIGH, self.PATH_KEY_OUTGOING_LOW, self.PATH_KEY_INCOMING_HIGH, self.PATH_KEY_INCOMING_LOW]:
                        current_value = urls.get(key)
                        is_valid_str = current_value and isinstance(current_value, str) and current_value.strip()
                        
                        if not is_valid_str:
                            self._log(f"[URL_FALLBACK] URL for path_key '{key}' from ConfigManager was invalid ('{current_value}'). Attempting fallback to constant.", constants.LOG_LEVEL_WARN)
                            fallback_url = None
                            try:
                                if key == self.PATH_KEY_OUTGOING_HIGH: fallback_url = constants.DEFAULT_TRANS_URL_OUTGOING_HIGH
                                elif key == self.PATH_KEY_OUTGOING_LOW: fallback_url = constants.DEFAULT_TRANS_URL_OUTGOING_LOW
                                elif key == self.PATH_KEY_INCOMING_HIGH: fallback_url = constants.DEFAULT_TRANS_URL_INCOMING_HIGH
                                elif key == self.PATH_KEY_INCOMING_LOW: fallback_url = constants.DEFAULT_TRANS_URL_INCOMING_LOW
                            except AttributeError as e_const:
                                self._log(f"[URL_FALLBACK] Constant for path_key '{key}' not found: {e_const}", constants.LOG_LEVEL_ERROR)
                                urls[key] = None 
                                continue

                            if fallback_url and isinstance(fallback_url, str) and fallback_url.strip():
                                urls[key] = fallback_url
                                self._log(f"[URL_FALLBACK] Successfully used constant for path_key '{key}': '{urls[key]}'", constants.LOG_LEVEL_DEBUG)
                            else:
                                self._log(f"[URL_FALLBACK] Constant for path_key '{key}' is also invalid or empty ('{fallback_url}'). URL for this path remains unset.", constants.LOG_LEVEL_ERROR)
                                urls[key] = None 

                except AttributeError as e:
                    self._log(f"AttributeError while fetching URLs using specific ConfigManager getters: {e}. This suggests a method is missing or misnamed in ConfigManager. Attempting to use direct constants as a last resort.", constants.LOG_LEVEL_CRITICAL)
                    urls.clear() 
                    try:
                        urls[self.PATH_KEY_OUTGOING_HIGH] = constants.DEFAULT_TRANS_URL_OUTGOING_HIGH
                        urls[self.PATH_KEY_OUTGOING_LOW] = constants.DEFAULT_TRANS_URL_OUTGOING_LOW
                        urls[self.PATH_KEY_INCOMING_HIGH] = constants.DEFAULT_TRANS_URL_INCOMING_HIGH
                        urls[self.PATH_KEY_INCOMING_LOW] = constants.DEFAULT_TRANS_URL_INCOMING_LOW
                        self._log("[URL_FALLBACK] Used constants for ALL URLs due to AttributeError in ConfigManager.", constants.LOG_LEVEL_WARN)
                    except AttributeError as e_const_fatal:
                        self._log(f"FATAL: Could not fetch URLs (AttributeError in ConfigManager) AND default constants are also missing: {e_const_fatal}", constants.LOG_LEVEL_CRITICAL)
                        return {}
                except Exception as e_gen:
                    self._log(f"Unexpected error while fetching URLs from ConfigManager: {type(e_gen).__name__} - {e_gen}. No URLs will be used for warm-up.", constants.LOG_LEVEL_CRITICAL)
                    return {} 
            else:
                self._log("ConfigManager is not available. Cannot fetch URLs for warm-up. No URLs will be used.", constants.LOG_LEVEL_CRITICAL)
                return {}

            final_urls = {k: v for k, v in urls.items() if v and isinstance(v, str) and v.strip()}
            
            if len(final_urls) < len(urls.keys()): 
                missing_or_invalid_keys = set(urls.keys()) - set(final_urls.keys())
                self._log(f"Warning: URLs for some paths are missing or invalid after all checks: {missing_or_invalid_keys}. These paths will not be included in warm-up URLs.", constants.LOG_LEVEL_WARN)

            if not final_urls:
                 self._log("CRITICAL: No valid URLs found for any path. Warm-up command will be sent without specific path URLs.", constants.LOG_LEVEL_CRITICAL)
            
            self._log(f"Final URLs prepared for warm-up command: {final_urls}", constants.LOG_LEVEL_DEBUG)
            return final_urls

    async def send_warm_up_command_to_node(self):
        """
        Sends an initial warm-up command to the Node.js service.
        This command includes configured URLs for each translation path,
        allowing Node.js to preload and prepare the respective pages.
        """
        if self._is_shutting_down:
            self._log("Skipping warm-up command send as service is shutting down.", constants.LOG_LEVEL_INFO)
            return

        if self._ws_connection is None:
            self._log("Cannot send warm-up command: WebSocket connection object is None. Scheduling connection retry.", constants.LOG_LEVEL_WARN)
            if not self._connection_retry_timer.isActive():
                self._schedule_connection_retry()
            self._emit_queue_status() # Update status to reflect connection issue
            return

        self._log("Attempting to send INITIALIZE_AND_WARM_UP command to Node.js...", constants.LOG_LEVEL_INFO)
        warmup_gumid = f"py_warmup_cmd_{uuid.uuid4()}" # Define here for use in exception logging too
        
        try:
            path_urls = self._get_path_urls_from_config()
            if not path_urls or not all(path_urls.values()): 
                self._log("Critical: Could not retrieve valid URLs for warm-up. Aborting warm-up command.", constants.LOG_LEVEL_CRITICAL)
                self.gemini_warmup_status_signal.emit(False)
                return

            payload_data_for_warm_up = {
                "command": "INITIALIZE_AND_WARM_UP",
                "gumid": warmup_gumid,
                "paths_config_for_warmup": path_urls,
                # اضافه کردن chrome_profile_directory به payload
                "config": {
                    "chrome_executable_path": self._chrome_executable_path,
                    "user_data_dir": self._user_data_dir,
                    "chrome_profile_directory": self._chrome_profile_directory # NEW ADDITION
                }
            }

            json_payload = json.dumps(payload_data_for_warm_up)
            
            self._log(
                f"Sending INITIALIZE_AND_WARM_UP command to Node.js with GUMID {warmup_gumid}; "
                "configuration values redacted.",
                constants.LOG_LEVEL_WEBSOCKET,
            )
            await self._ws_connection.send(json_payload)
            self._log(f"INITIALIZE_AND_WARM_UP command (GUMID: {warmup_gumid}) successfully sent to Node.js.", constants.LOG_LEVEL_SUCCESS)

        except websockets.exceptions.ConnectionClosed as e_closed:
            self._log(f"Failed to send INITIALIZE_AND_WARM_UP command: WebSocket connection closed during send. GUMID: {warmup_gumid}. Code: {e_closed.code}, Reason: '{e_closed.reason}'", constants.LOG_LEVEL_ERROR)
            self.gemini_warmup_status_signal.emit(False)
            if self._ws_connection is not None and self._ws_connection.closed: 
                 self._ws_connection = None
            if not self._is_shutting_down: 
                self._schedule_connection_retry()
            self._emit_queue_status()
            
        except TypeError as e_json: 
            self._log(f"Failed to send INITIALIZE_AND_WARM_UP command: JSON serialization error. GUMID: {warmup_gumid}. Error: {e_json}", constants.LOG_LEVEL_CRITICAL)
            self.gemini_warmup_status_signal.emit(False)

        except Exception as e_general:
            self._log(f"Error sending INITIALIZE_AND_WARM_UP command to Node.js. GUMID: {warmup_gumid}. Error: {type(e_general).__name__} - {e_general}", constants.LOG_LEVEL_ERROR)
            self.gemini_warmup_status_signal.emit(False)
            self._log(traceback.format_exc(), constants.LOG_LEVEL_DEBUG) 
            self._emit_queue_status() # Update status if any other error occurs
            
    def __del__(self):
        """
        Destructor for the TranslationHandler. Ensures that all resources are
        cleaned up by calling stop_all_translations if not already shutting down.
        """
        if not self._is_shutting_down:
             self._log("__del__ called on TranslationHandler, ensuring stop_all_translations is executed.", constants.LOG_LEVEL_WARN)
             self.stop_all_translations()