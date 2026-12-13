# PyQtApp/main_app.py

import sys
import os
import asyncio
import uuid
import datetime
import mimetypes
from pathlib import Path
import emoji

import qtinter
from telethon import events, types as telethon_types

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QMessageBox, QSplitter, QInputDialog, QLineEdit, QDialog
)
# *********************************************************************************
# **تغییر در اینجا: اضافه کردن QObject**
# *********************************************************************************
from PyQt6.QtCore import pyqtSlot, QTimer, pyqtSignal, Qt, QObject # <--- QObject اضافه شد
# *********************************************************************************

from . import constants
from .utils import log_to_console_and_file
from . import utils
from .config_manager import ConfigManager
from .database_manager import DatabaseManager
_TRANSLATION_HANDLER_IMPORT_ERROR = None
try:
    from .translation.translation_handler import TranslationHandler
except ImportError as e:
    _TRANSLATION_HANDLER_IMPORT_ERROR = e
    print(f"CRITICAL ERROR: Could not import TranslationHandler: {e}. Please ensure the file and its path are correct.")
    # Placeholder برای TranslationHandler در صورت بروز خطا در import
    class TranslationHandler(QObject): # <--- Placeholder هم از QObject ارث‌بری می‌کند
        log_message_signal = pyqtSignal(str, str)
        translation_status_update = pyqtSignal(str)
        translation_completed = pyqtSignal(dict)
        translation_failed = pyqtSignal(str, str)
        translation_queue_status_signal = pyqtSignal(bool, int)
        PATH_KEY_INCOMING_HIGH = "INCOMING_HIGH"
        PATH_KEY_INCOMING_LOW = "INCOMING_LOW"
        PATH_KEY_OUTGOING_HIGH = "OUTGOING_HIGH"
        PATH_KEY_OUTGOING_LOW = "OUTGOING_LOW"

        def __init__(self, config_manager=None, db_manager=None, parent=None, engine="gemini"):
            super().__init__(parent) # فراخوانی سازنده QObject
            self._log_placeholder_warning("init")
        def start_service_and_connect(self): self._log_placeholder_warning("start_service_and_connect")
        def add_item_to_queue(self, *args, **kwargs): self._log_placeholder_warning("add_item_to_queue")
        def stop_all_translations(self): self._log_placeholder_warning("stop_all_translations")
        def is_queue_idle(self): self._log_placeholder_warning("is_queue_idle"); return True
        def get_pending_count(self): self._log_placeholder_warning("get_pending_count"); return 0
        def _log_placeholder_warning(self, method_name: str):
            print(f"WARNING: Using Placeholder TranslationHandler.{method_name}() due to import error. Translation functionality will be disabled.")


from .telegram_manager import TelegramManager, AuthenticationError, ProxyError, TelegramManagerError
from .telegram_proxy_manager import TelegramProxyManager, build_telethon_proxy_config


from .ui_components.top_bar_widget import TopBarWidget
from .ui_components.message_area_widget import MessageAreaWidget
from .ui_components.input_area_widget import InputAreaWidget
# from .ui_components.log_display_widget import LogDisplayWidget
from .ui_components.settings_dialog import SettingsDialog # اطمینان از اینکه به نسخه به‌روز شده اشاره دارد
from .ui_components.translation_engine_dialog import TranslationEngineDialog
from .ui_components.chat_sidebar_widget import ChatSidebarWidget
from .ui_components.emoji_picker_dialog import EmojiPickerDialog


class LocalTranslatorApp(QMainWindow):
    """
    Main application class for the Local Telegram Translator.
    Handles UI, Telegram connection, database, and translation logic.
    Supports the existing Gemini WebSocket provider and an optional local CPU model.
    """
    log_message_to_widget_signal = pyqtSignal(str)
    telegram_connection_status_signal = pyqtSignal(str)
    telegram_user_info_signal = pyqtSignal(bool, str) # (is_connected, username_or_message)
    new_telegram_message_signal = pyqtSignal(dict) # payload پیام تلگرام
    update_sidebar_signal = pyqtSignal()


    def __init__(self, config_manager=None, translation_engine="gemini"):
        super().__init__()

        # ConfigManager is created before the startup selector and passed in by main().
        try:
            self.config_manager = config_manager or ConfigManager(
                constants.APP_COMPANY,
                constants.APP_NAME,
            )
        except RuntimeError as error:
            critical_error_msg = (
                f"امکان مقداردهی اولیه تنظیمات برنامه وجود ندارد: {error}\n"
                "برنامه بسته خواهد شد."
            )
            print(f"CRITICAL_ERROR_INIT_CONFIG: {critical_error_msg}")
            QMessageBox.critical(self, "خطای بحرانی در تنظیمات", critical_error_msg)
            sys.exit(1)

        self.translation_engine = (translation_engine or "gemini").strip().lower()
        if self.translation_engine not in {"gemini", "local"}:
            raise ValueError(f"موتور ترجمه ناشناخته است: {translation_engine}")
        if self.translation_engine == "local" and _TRANSLATION_HANDLER_IMPORT_ERROR is not None:
            raise RuntimeError(
                "موتور محلی به دلیل خطای import ماژول TranslationHandler قابل راه‌اندازی نیست: "
                f"{_TRANSLATION_HANDLER_IMPORT_ERROR}"
            ) from _TRANSLATION_HANDLER_IMPORT_ERROR

        self._close_confirmed = False
        self._close_pending = False
        self._telegram_connect_in_progress = False
        self._telegram_disconnect_in_progress = False
        self._telegram_disconnect_complete = False
        self._pending_auto_proxy_endpoint = None

        self._log(f"برنامه {constants.APP_NAME} (v{constants.APP_VERSION}) شروع به کار کرد.", constants.LOG_LEVEL_APP_LIFECYCLE)

        # 2. ایجاد پوشه‌های لازم
        self._create_necessary_directories()

        self._log(f"مسیر فایل لاگ برنامه: {self.config_manager.get_log_filepath()}", constants.LOG_LEVEL_DEBUG)
        self._log(f"مسیر پوشه داده‌های برنامه: {self.config_manager.get_data_dir()}", constants.LOG_LEVEL_DEBUG)

        # 3. مقداردهی اولیه DatabaseManager
        try:
            self.db_manager = DatabaseManager(
                db_path=self.config_manager.get_db_path(),
                logger_callback=self._log
            )
        except RuntimeError as e:
            self._log(f"خطای بحرانی در راه‌اندازی پایگاه داده: {e}", constants.LOG_LEVEL_CRITICAL)
            QMessageBox.critical(self, "خطای پایگاه داده", f"امکان راه‌اندازی پایگاه داده وجود ندارد: {e}\nبرنامه بسته خواهد شد.")
            sys.exit(1)

        # 4. مقداردهی اولیه TranslationHandler (کلاینت WebSocket)
        self.translation_handler = None # مقداردهی اولیه
        try:
            self.translation_handler = TranslationHandler(
                config_manager=self.config_manager,
                db_manager=self.db_manager,
                parent=self,
                engine=self.translation_engine,
            )
            self._log(
                f"TranslationHandler با موتور '{self.translation_engine}' مقداردهی اولیه شد.",
                constants.LOG_LEVEL_INFO,
            )

        except Exception as e_th:
            if self.translation_engine == "local":
                raise RuntimeError(
                    f"مقداردهی اولیه موتور ترجمه محلی ناموفق بود: {type(e_th).__name__}: {e_th}"
                ) from e_th
            self._log(f"خطای بحرانی در مقداردهی اولیه TranslationHandler: {type(e_th).__name__} - {e_th}", constants.LOG_LEVEL_CRITICAL)
            import traceback
            self._log(traceback.format_exc(), constants.LOG_LEVEL_DEBUG)
            QMessageBox.critical(self, "خطای ماژول ترجمه", f"ماژول مدیریت ترجمه به درستی بارگذاری نشد: {e_th}\nقابلیت ترجمه غیرفعال خواهد بود.")
            # اگر Placeholder TranslationHandler استفاده شده، لاگ آن قبلاً چاپ شده است.

        # 5. مدیر پروکسی تلگرام (مستقل از نشست پایدار Telethon)
        self._auto_proxy_connect_pending = False
        self._auto_proxy_reconnect_pending = False
        self._telegram_reconfiguration_pending = False
        self.telegram_proxy_manager = TelegramProxyManager(
            self.config_manager,
            logger_callback=self._log,
            parent=self,
        )
        self.telegram_proxy_manager.status_changed.connect(self._handle_proxy_status)
        self.telegram_proxy_manager.pool_updated.connect(self._handle_proxy_pool_updated)
        self.telegram_proxy_manager.scan_progress.connect(self._handle_proxy_scan_progress)
        self.telegram_proxy_manager.proxy_selected.connect(self._handle_auto_proxy_selected)
        self.telegram_proxy_manager.scan_completed.connect(self._handle_auto_proxy_scan_completed)
        self.telegram_proxy_manager.failover_requested.connect(self._handle_auto_proxy_failover_requested)
        self.telegram_proxy_manager.shutdown_complete.connect(self._resume_close_after_proxy_shutdown)

        # 6. مقداردهی اولیه TelegramManager (بدون اتصال)
        self.telegram_manager = None
        self._initialize_telegram_manager()
        if self.telegram_manager:
            self._log("TelegramManager (بدون اتصال) مقداردهی اولیه شد.", constants.LOG_LEVEL_INFO)
        else:
            self._log("TelegramManager به دلیل تنظیمات ناقص یا نامعتبر مقداردهی اولیه نشد.", constants.LOG_LEVEL_WARN)


        # 7. نمونه‌سازی EmojiPickerDialog
        try:
            self.emoji_picker = EmojiPickerDialog(self)
            self._log("EmojiPickerDialog initialized successfully.", constants.LOG_LEVEL_DEBUG)
        except Exception as e_emoji_picker_init:
            self._log(f"ERROR initializing EmojiPickerDialog: {e_emoji_picker_init}", constants.LOG_LEVEL_ERROR)
            self.emoji_picker = None
            QMessageBox.warning(self, "خطای رابط کاربری", "امکان بارگذاری انتخابگر ایموجی وجود ندارد. این قابلیت غیرفعال خواهد بود.")


        # 8. مقداردهی اولیه اجزای UI
        self._init_ui_components()
        self._log("UI components initialized.", constants.LOG_LEVEL_DEBUG)

        # 9. تنظیم Layout اصلی پنجره
        self._setup_main_window_layout()
        self._log("Main window layout setup complete.", constants.LOG_LEVEL_DEBUG)

        # 10. اتصال سیگنال‌ها به اسلات‌ها
        self._setup_connections()

        # 11. تنظیمات و متغیرهای وضعیت اولیه برنامه
        self.current_selected_chat_id = None
        self.current_selected_chat_title = "هیچ چتی انتخاب نشده"
        self._bulk_translation_in_progress = False
        self.current_bulk_translation_gumids = []
        self.chat_activated_timestamp = {}

        # به‌روزرسانی اولیه UI
        self._update_initial_ui_states()

        self._log("بارگذاری اولیه لیست چت‌ها از دیتابیس برای سایدبار...", constants.LOG_LEVEL_INFO)
        self._load_and_populate_sidebar()

        # Start only after all UI components, state and signal connections are ready.
        if self.translation_handler and hasattr(self.translation_handler, "start_service_and_connect"):
            self.translation_handler.start_service_and_connect()

        self._log("تمام ماژول‌ها و اجزا مقداردهی اولیه شدند. برنامه آماده است.", constants.LOG_LEVEL_APP_LIFECYCLE)

    @pyqtSlot(str)
    def _handle_local_model_failed(self, error_message: str):
        """Offer a safe retry or an application restart with another engine."""
        if self._close_pending or self.translation_engine != "local":
            return

        dialog = QMessageBox(self)
        dialog.setIcon(QMessageBox.Icon.Critical)
        dialog.setWindowTitle("خطا در موتور ترجمه محلی")
        dialog.setText("مدل محلی آماده نشد و ترجمه با این موتور انجام نمی‌شود.")
        dialog.setInformativeText(
            f"{str(error_message)[:1800]}\n\n"
            "می‌توانید دوباره تلاش کنید یا برنامه را ببندید و در اجرای بعدی Gemini را انتخاب کنید."
        )
        retry_button = dialog.addButton(
            "تلاش مجدد",
            QMessageBox.ButtonRole.AcceptRole,
        )
        change_engine_button = dialog.addButton(
            "خروج برای انتخاب موتور دیگر",
            QMessageBox.ButtonRole.DestructiveRole,
        )
        dialog.addButton("فعلاً نه", QMessageBox.ButtonRole.RejectRole)
        dialog.exec()

        clicked = dialog.clickedButton()
        if clicked is retry_button:
            if not self.translation_handler.retry_local_model():
                QMessageBox.warning(
                    self,
                    "تلاش مجدد ممکن نیست",
                    "Worker قبلی هنوز در حال پایان است یا برنامه در حال خاموش شدن است.",
                )
        elif clicked is change_engine_button:
            self.close()

    @pyqtSlot()
    def _resume_close_after_local_worker_stopped(self):
        if self._close_pending:
            self._close_pending = False
            QTimer.singleShot(0, self.close)

    def _create_necessary_directories(self):
        """ایجاد پوشه‌های لازم و نمایش خطای دقیق در صورت شکست."""
        try:
            # این بخش بدون تغییر باقی می‌ماند
            self.media_cache_dir = os.path.join(self.config_manager.get_data_dir(), "media_cache")
            self.profile_photos_cache_dir = os.path.join(self.media_cache_dir, "profile_photos")
            dirs_to_create = [self.media_cache_dir, self.profile_photos_cache_dir]
            if self.translation_engine == "gemini":
                dirs_to_create.append(self.config_manager.get_chrome_user_data_dir())

            for dir_path in dirs_to_create:
                if dir_path and not os.path.exists(dir_path): # اطمینان از اینکه مسیر خالی نیست
                    os.makedirs(dir_path, exist_ok=True)
                    self._log(f"پوشه ضروری '{os.path.basename(dir_path)}' در مسیر '{dir_path}' ایجاد/تأیید شد.", constants.LOG_LEVEL_INFO)

        except OSError as e_mkdir:
            # START OF MODIFICATION - Displaying a detailed, copy-able error dialog
            self._log(f"خطای بحرانی در ایجاد پوشه: {e_mkdir}", constants.LOG_LEVEL_CRITICAL)

            error_dialog = QDialog(self)
            error_dialog.setWindowTitle("خطای بحرانی در ایجاد پوشه")
            layout = QVBoxLayout(error_dialog)

            # استخراج مسیر از آبجکت خطا
            failed_path = e_mkdir.filename if hasattr(e_mkdir, 'filename') and e_mkdir.filename else "نامشخص"

            error_message = (
                f"برنامه نتوانست پوشه ضروری را در مسیر زیر ایجاد کند و به همین دلیل بسته خواهد شد.\n\n"
                f"**مسیر ناموفق:**\n{failed_path}\n\n"
                f"**خطای سیستم عامل:**\n{e_mkdir}\n\n"
                f"لطفاً این متن را کپی کرده و برای پشتیبانی ارسال کنید."
            )

            text_edit = QTextEdit()
            text_edit.setPlainText(error_message)
            text_edit.setReadOnly(True)
            layout.addWidget(text_edit)

            ok_button = QPushButton("بستن برنامه")
            ok_button.clicked.connect(error_dialog.accept)
            layout.addWidget(ok_button)

            error_dialog.exec()
            sys.exit(1)
            # END OF MODIFICATION
    def _update_initial_ui_states(self):
        """تنظیم وضعیت اولیه عناصر UI پس از مقداردهی اولیه."""
        if hasattr(self, 'top_bar_widget') and self.top_bar_widget:
            self.top_bar_widget.update_active_chat(None, None)
            self.top_bar_widget.set_chat_control_buttons_enabled(False)
            
            # --- START OF MODIFICATION ---
            # Force the UI to always start in a disconnected state, regardless of session files.
            self.top_bar_widget.update_telegram_button_status(False, None)
            
            has_session = bool(self.telegram_manager and self.telegram_manager.is_client_potentially_connected())
            status_message = "آماده اتصال (جلسه قبلی موجود است)" if has_session else "آماده اتصال"
            self.telegram_connection_status_signal.emit(status_message)
            # --- END OF MODIFICATION ---

        if self.translation_handler and hasattr(self.translation_handler, 'is_queue_idle') and hasattr(self.translation_handler, 'get_pending_count'):
            self._handle_translation_queue_status(
                self.translation_handler.is_queue_idle(),
                self.translation_handler.get_pending_count()
            )
        elif hasattr(self, 'top_bar_widget') and self.top_bar_widget and hasattr(self.top_bar_widget, 'set_bulk_translation_buttons_enabled_based_on_queue'):
            self.top_bar_widget.set_bulk_translation_buttons_enabled_based_on_queue(False)
            self._log("TranslationHandler not available for initial bulk button setup.", constants.LOG_LEVEL_WARN)

        if hasattr(self, 'input_area_widget') and self.input_area_widget:
            self.input_area_widget.set_enabled_input(False)


    def _get_telegram_api_credentials(self):
        api_id = self.config_manager.get_setting("Telegram", "api_id", "", str).strip()
        api_hash = self.config_manager.get_setting("Telegram", "api_hash", "", str).strip()
        phone_number = self.config_manager.get_setting("Telegram", "phone_number", "", str).strip()
        return api_id, api_hash, phone_number

    @pyqtSlot(str)
    def _handle_proxy_status(self, message: str):
        self.statusBar().showMessage(str(message), 15_000)

    @pyqtSlot(int, int, int)
    def _handle_proxy_scan_progress(self, completed: int, total: int, active: int):
        message = (
            f"آزمایش پروکسی‌های تلگرام: {completed}/{total} بررسی‌شده؛ "
            f"{active} Worker فعال (حداکثر ۱۶)."
        )
        self.statusBar().showMessage(message)
        self.telegram_connection_status_signal.emit(message)

    @pyqtSlot(int, int, str)
    def _handle_proxy_pool_updated(self, count: int, source_count: int, message: str):
        if self._auto_proxy_connect_pending:
            if count > 0:
                api_id, api_hash, _ = self._get_telegram_api_credentials()
                self.telegram_proxy_manager.refresh_proxies(api_id, api_hash, queue_if_busy=True)
            else:
                self._auto_proxy_connect_pending = False
                self.telegram_connection_status_signal.emit("هیچ پروکسی معتبری در منابع دریافت نشد.")

    @pyqtSlot(dict)
    def _handle_auto_proxy_selected(self, endpoint: dict):
        if (
            self.config_manager.get_telegram_proxy_mode() != "automatic"
            or self._close_pending
            or self._telegram_reconfiguration_pending
        ):
            return
        if self._telegram_connect_in_progress or self._telegram_disconnect_in_progress:
            self._pending_auto_proxy_endpoint = dict(endpoint)
            self.telegram_connection_status_signal.emit(
                "پروکسی جدید انتخاب شد؛ پس از پایان عملیات فعلی تلگرام اعمال می‌شود."
            )
            return
        if self.telegram_manager and self.telegram_manager.is_connected():
            self._auto_proxy_connect_pending = True
            self._auto_proxy_reconnect_pending = True
            self.telegram_connection_status_signal.emit(
                f"پروکسی جدید {endpoint.get('host')}:{endpoint.get('port')} انتخاب شد؛ "
                "در حال تعویض امن اتصال تلگرام..."
            )
            asyncio.create_task(self._switch_connected_session_to_selected_proxy(endpoint))
            return
        asyncio.create_task(self._apply_selected_auto_proxy(endpoint))

    async def _switch_connected_session_to_selected_proxy(self, endpoint: dict):
        self.telegram_proxy_manager.stop_health_monitor()
        previous = self.telegram_manager
        if previous is not None:
            try:
                await self._disconnect_telegram_manager_safely(previous)
            except Exception as error:
                self._auto_proxy_connect_pending = False
                self._auto_proxy_reconnect_pending = False
                self.telegram_connection_status_signal.emit(
                    "اتصال قبلی تلگرام به‌طور امن بسته نشد؛ تعویض پروکسی متوقف شد."
                )
                self._log(
                    f"تعویض پروکسی به دلیل بسته‌نشدن session متوقف شد: {type(error).__name__}",
                    constants.LOG_LEVEL_ERROR,
                )
                return
        self.telegram_manager = None
        self._initialize_telegram_manager()
        if self.telegram_manager is None:
            self._auto_proxy_connect_pending = False
            self._auto_proxy_reconnect_pending = False
            self.telegram_connection_status_signal.emit("پروکسی جدید انتخاب شد، اما TelegramManager آماده نیست.")
            return
        self._auto_proxy_connect_pending = False
        self._auto_proxy_reconnect_pending = False
        await self._connect_to_telegram_async(auto_proxy_attempt=True)

    async def _apply_selected_auto_proxy(self, endpoint: dict):
        previous = self.telegram_manager
        if previous is not None:
            try:
                await self._disconnect_telegram_manager_safely(previous)
            except Exception as error:
                self._auto_proxy_connect_pending = False
                self._auto_proxy_reconnect_pending = False
                self.telegram_connection_status_signal.emit(
                    "نشست قبلی تلگرام بسته نشد؛ برای جلوگیری از تداخل session، پروکسی جدید اعمال نشد."
                )
                self._log(
                    f"بستن نشست قبلی قبل از اعمال پروکسی جدید ناموفق بود: {type(error).__name__}",
                    constants.LOG_LEVEL_ERROR,
                )
                return
        self.telegram_manager = None
        self._initialize_telegram_manager()
        if self.telegram_manager is None:
            self._auto_proxy_connect_pending = False
            self._auto_proxy_reconnect_pending = False
            self.telegram_connection_status_signal.emit("پروکسی انتخاب شد، اما مدیر تلگرام آماده نیست.")
            return
        if self._auto_proxy_connect_pending or self._auto_proxy_reconnect_pending:
            self._auto_proxy_connect_pending = False
            self._auto_proxy_reconnect_pending = False
            self.telegram_connection_status_signal.emit(
                f"پروکسی {endpoint.get('host')}:{endpoint.get('port')} انتخاب شد؛ در حال اتصال واقعی..."
            )
            await self._connect_to_telegram_async(auto_proxy_attempt=True)

    async def _reinitialize_and_connect_auto_proxy(self):
        previous = self.telegram_manager
        if previous is not None:
            try:
                await self._disconnect_telegram_manager_safely(previous)
            except Exception as error:
                self.telegram_connection_status_signal.emit(
                    "نشست قبلی بسته نشد؛ اتصال با پروکسی جدید شروع نشد."
                )
                self._log(
                    f"بستن نشست قبلی برای اتصال مجدد ناموفق بود: {type(error).__name__}",
                    constants.LOG_LEVEL_ERROR,
                )
                return
        self.telegram_manager = None
        self._initialize_telegram_manager()
        if self.telegram_manager is not None:
            await self._connect_to_telegram_async(auto_proxy_attempt=True)

    @pyqtSlot(bool, str)
    def _handle_auto_proxy_scan_completed(self, success: bool, message: str):
        if success:
            return
        if self._auto_proxy_connect_pending or self._auto_proxy_reconnect_pending:
            self._auto_proxy_connect_pending = False
            self._auto_proxy_reconnect_pending = False
            self.telegram_connection_status_signal.emit("پروکسی متصل پیدا نشد؛ اتصال مستقیم انجام نمی‌شود.")
            QMessageBox.warning(
                self,
                "پروکسی تلگرام پیدا نشد",
                f"{message}\n\nبرای جلوگیری از اتصال مستقیم ناخواسته، اتصال تلگرام متوقف شد.",
            )

    @pyqtSlot(dict)
    def _handle_auto_proxy_failover_requested(self, failed_endpoint: dict):
        if (
            self.config_manager.get_telegram_proxy_mode() != "automatic"
            or self._close_pending
            or self._telegram_reconfiguration_pending
        ):
            return
        if self._telegram_connect_in_progress or self._telegram_disconnect_in_progress:
            QTimer.singleShot(
                250,
                lambda endpoint=dict(failed_endpoint): self._handle_auto_proxy_failover_requested(endpoint),
            )
            return
        self._auto_proxy_connect_pending = True
        self._auto_proxy_reconnect_pending = True
        asyncio.create_task(self._disconnect_and_scan_auto_proxy())

    async def _disconnect_and_scan_auto_proxy(self):
        if self._close_pending or self._telegram_reconfiguration_pending:
            return
        self.telegram_proxy_manager.stop_health_monitor()
        previous = self.telegram_manager
        if previous is not None:
            try:
                await self._disconnect_telegram_manager_safely(previous)
            except Exception as error:
                self._auto_proxy_connect_pending = False
                self._auto_proxy_reconnect_pending = False
                self.telegram_connection_status_signal.emit(
                    "نشست قبلی تلگرام بسته نشد؛ failover متوقف شد تا session هم‌زمان باز نشود."
                )
                self._log(
                    f"قطع اتصال نشست قبل از failover ناموفق بود: {type(error).__name__}",
                    constants.LOG_LEVEL_ERROR,
                )
                return
        self.telegram_manager = None
        api_id, api_hash, _ = self._get_telegram_api_credentials()
        self.telegram_proxy_manager.refresh_proxies(api_id, api_hash, queue_if_busy=True)

    async def _handle_auto_proxy_connection_failure(self, error):
        if self._close_pending or self._telegram_reconfiguration_pending:
            return
        self._log(
            f"پروکسی منتخب در اتصال واقعی Telethon رد شد: {type(error).__name__}: {error}",
            constants.LOG_LEVEL_WARN,
        )
        self.telegram_proxy_manager.stop_health_monitor()
        previous = self.telegram_manager
        if previous is not None:
            try:
                await self._disconnect_telegram_manager_safely(previous)
            except Exception as disconnect_error:
                self._auto_proxy_connect_pending = False
                self.telegram_connection_status_signal.emit(
                    "نشست قبلی بسته نشد؛ برای جلوگیری از تداخل session، جست‌وجوی جایگزین متوقف شد."
                )
                self._log(
                    f"بستن کلاینت قبلی قبل از رد پروکسی ناموفق بود: "
                    f"{type(disconnect_error).__name__}",
                    constants.LOG_LEVEL_ERROR,
                )
                return
        self.telegram_manager = None
        self.telegram_user_info_signal.emit(False, "")
        self._auto_proxy_connect_pending = True
        self.telegram_proxy_manager.reject_active_proxy(str(error))
        api_id, api_hash, _ = self._get_telegram_api_credentials()
        self.telegram_proxy_manager.refresh_proxies(api_id, api_hash, queue_if_busy=True)

    def _initialize_telegram_manager(self):
        """مقداردهی اولیه TelegramManager بر اساس تنظیمات فعلی. اتصال برقرار نمی‌کند."""
        try:
            api_id_str = self.config_manager.get_setting("Telegram", "api_id", "", str)
            api_hash = self.config_manager.get_setting("Telegram", "api_hash", "", str)
            phone_number = self.config_manager.get_setting("Telegram", "phone_number", "", str)

            if not all([api_id_str.strip(), api_hash.strip(), phone_number.strip()]):
                self._log("اطلاعات API تلگرام (ID, Hash, Phone) برای مقداردهی اولیه TelegramManager ناقص است. TelegramManager ایجاد نشد.", constants.LOG_LEVEL_WARN)
                self.telegram_manager = None
                return

            api_id = int(api_id_str) # تبدیل به int پس از بررسی عدم خالی بودن
            
            proxy_config_dict = None
            proxy_mode = self.config_manager.get_telegram_proxy_mode()
            if proxy_mode == "automatic":
                active_proxy = self.config_manager.get_telegram_proxy_active()
                if not active_proxy:
                    self._log(
                        "حالت پروکسی خودکار فعال است، اما هنوز پروکسی تأییدشده‌ای انتخاب نشده؛ "
                        "اتصال مستقیم غیرفعال می‌ماند.",
                        constants.LOG_LEVEL_WARN,
                    )
                    self.telegram_manager = None
                    return
                proxy_config_dict = build_telethon_proxy_config(
                    active_proxy.get("protocol", "socks5"),
                    active_proxy.get("host", ""),
                    active_proxy.get("port", 0),
                )
                self._log(
                    f"پروکسی خودکار منتخب: {active_proxy.get('host')}:{active_proxy.get('port')}",
                    constants.LOG_LEVEL_INFO,
                )
            else:
                proxy_is_enabled = self.config_manager.get_setting("TelegramProxy", "enabled", False, bool)
                if proxy_is_enabled:
                    proxy_type = self.config_manager.get_setting("TelegramProxy", "type", "socks5", str).lower()
                    proxy_addr = self.config_manager.get_setting("TelegramProxy", "address", "", str).strip()
                    proxy_port_str = self.config_manager.get_setting("TelegramProxy", "port", "", str).strip()
                    proxy_username = self.config_manager.get_setting("TelegramProxy", "username", "", str)
                    proxy_password = self.config_manager.get_setting("TelegramProxy", "password", "", str)
                    if not proxy_addr or not proxy_port_str:
                        self._log(
                            "پروکسی دستی فعال است، اما آدرس یا پورت خالی است؛ اتصال مستقیم انجام نمی‌شود.",
                            constants.LOG_LEVEL_ERROR,
                        )
                        self.telegram_manager = None
                        return
                    proxy_config_dict = build_telethon_proxy_config(
                        proxy_type,
                        proxy_addr,
                        int(proxy_port_str),
                        proxy_username,
                        proxy_password,
                    )
                    self._log(
                        f"پروکسی دستی فعال شد: {proxy_type}://{proxy_addr}:{int(proxy_port_str)}",
                        constants.LOG_LEVEL_INFO,
                    )
                else:
                    self._log("پروکسی دستی غیرفعال است؛ اتصال مستقیم مطابق تنظیمات دستی مجاز است.", constants.LOG_LEVEL_DEBUG)

            # ایجاد session_name از نام برنامه
            session_file_name = f"{constants.APP_NAME.lower().replace(' ', '_')}_telegram.session"
            session_full_path = os.path.join(self.config_manager.get_data_dir(), session_file_name)


            self.telegram_manager = TelegramManager(
                api_id=api_id, api_hash=api_hash, phone_number=phone_number,
                session_name=session_full_path, # استفاده از مسیر کامل برای فایل جلسه
                proxy_config=proxy_config_dict,
                logger_callback=self._log
            )
            # لاگ ایجاد موفق در خود __init__ زده شده.

        except ValueError: # فقط برای تبدیل api_id_str به int
            self._log(f"خطا: API ID تلگرام باید یک عدد صحیح باشد (مقدار داده شده: '{api_id_str}'). TelegramManager ایجاد نشد.", constants.LOG_LEVEL_CRITICAL)
            self.telegram_manager = None
        except Exception as e:
            self._log(f"خطای پیش‌بینی نشده در مقداردهی اولیه TelegramManager: {type(e).__name__}: {e}", constants.LOG_LEVEL_CRITICAL)
            import traceback
            self._log(traceback.format_exc(), constants.LOG_LEVEL_DEBUG)
            self.telegram_manager = None

    def _log(self, message: str, level: str = constants.LOG_LEVEL_INFO):
        log_filepath_val = None
        if hasattr(self, 'config_manager') and self.config_manager:
            try:
                log_filepath_val = self.config_manager.get_log_filepath()
            except Exception as e_cfg_log: # اگر get_log_filepath خطا دهد (بعید است با ساختار جدید)
                 print(f"INTERNAL LOGGING ERROR: Could not get log_filepath from config_manager: {e_cfg_log}")

        log_to_console_and_file(
            message=message, level=level,
            log_filepath=log_filepath_val,
            app_name_prefix=f"[{constants.APP_NAME}]" # پیشوند ثابت برای لاگ‌ها
        )
        # ارسال لاگ به ویجت UI
        if hasattr(self, 'log_display_widget') and self.log_display_widget and hasattr(self, 'log_message_to_widget_signal'):
            timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3] # با میلی‌ثانیه
            log_entry = f"[{timestamp}] [{level}] {message}"
            try:
                self.log_message_to_widget_signal.emit(log_entry)
            except RuntimeError: # اگر ویجت از بین رفته باشد (مثلاً هنگام بسته شدن برنامه)
                pass
            except Exception as e_emit_log: # سایر خطاهای احتمالی در emit
                 print(f"ERROR emitting log to widget: {e_emit_log}")


    def _init_ui_components(self):
        """Initializes the UI components of the input area."""
        self._log("Starting _init_ui_components...", constants.LOG_LEVEL_DEBUG) # Add log
        self.chat_sidebar_widget = ChatSidebarWidget(self)
        self.top_bar_widget = TopBarWidget(self)
        self.message_area_widget = MessageAreaWidget(self) # این باید بتواند مدیا را هم نمایش دهد
        
        self._log("Attempting to instantiate InputAreaWidget...", constants.LOG_LEVEL_DEBUG) # Add log before instantiation
        self.input_area_widget = InputAreaWidget(self)
        self._log(f"InputAreaWidget instantiated: {self.input_area_widget is not None}", constants.LOG_LEVEL_DEBUG) # Add log after instantiation

        # self.log_display_widget = LogDisplayWidget(self)
        # self.log_display_widget.set_maximum_height(150) # یا هر ارتفاع مناسب دیگر
        self._log("Finished _init_ui_components.", constants.LOG_LEVEL_DEBUG) # Add log


    def _setup_connections(self):
        self._log("شروع اتصال سیگنال‌ها و اسلات‌ها (_setup_connections)...", constants.LOG_LEVEL_DEBUG)

        # اتصالات مربوط به TranslationHandler
        if self.translation_handler and not isinstance(self.translation_handler, type(QObject)): # بررسی اینکه آیا Placeholder است
            try:
                self.translation_handler.log_message_signal.connect(self._log)
                self.translation_handler.translation_status_update.connect(self._handle_translation_status_update)
                self.translation_handler.translation_completed.connect(self._handle_translation_completed_new_logic)
                self.translation_handler.translation_failed.connect(self._handle_translation_failed)
                self.translation_handler.translation_queue_status_signal.connect(self._handle_translation_queue_status)
                # ADD THIS NEW CONNECTION
                self.translation_handler.gemini_warmup_status_signal.connect(self._handle_gemini_warmup_status)
                if hasattr(self.translation_handler, "local_model_failed"):
                    self.translation_handler.local_model_failed.connect(
                        self._handle_local_model_failed
                    )
                if hasattr(self.translation_handler, "local_worker_stopped"):
                    self.translation_handler.local_worker_stopped.connect(
                        self._resume_close_after_local_worker_stopped
                    )
                self._log("سیگنال‌های TranslationHandler با موفقیت متصل شدند.", constants.LOG_LEVEL_DEBUG)
            except Exception as e_th_connect:
                self._log(f"خطا در اتصال سیگنال‌های TranslationHandler: {e_th_connect}", constants.LOG_LEVEL_ERROR)
        else:
            self._log("TranslationHandler نامعتبر یا Placeholder است، سیگنال‌های آن متصل نشدند.", constants.LOG_LEVEL_WARN)

        # اتصالات مربوط به TopBarWidget
        if hasattr(self, 'top_bar_widget') and self.top_bar_widget:
            self.top_bar_widget.settings_button_clicked.connect(self._open_settings_dialog)
            self.top_bar_widget.translate_last_visible_messages_requested.connect(self._handle_translate_last_visible_requested)
            self.top_bar_widget.translate_bulk_recent_untranslated_requested.connect(self._handle_translate_bulk_recent_requested)
            self.top_bar_widget.translate_all_chat_untranslated_requested.connect(self._handle_translate_all_chat_requested)
            self.top_bar_widget.clear_chat_translations_requested.connect(self._handle_clear_current_chat_translations)
            self.top_bar_widget.connect_telegram_button_clicked.connect(self._handle_connect_disconnect_telegram)
            self._log("سیگنال‌های TopBarWidget با موفقیت متصل شدند.", constants.LOG_LEVEL_DEBUG)

        # اتصالات مربوط به InputAreaWidget
        if hasattr(self, 'input_area_widget') and self.input_area_widget:
            self.input_area_widget.send_message_requested.connect(self._handle_send_user_message_from_pyqt)

            # Check if emoji_picker exists before connecting emoji signals
            if hasattr(self, 'emoji_picker') and self.emoji_picker:
                 # Connect the original emoji_button_clicked signal to show the picker
                 # Keeping this connection allows the user to open the picker with a click as well.
                 if hasattr(self.input_area_widget, 'emoji_button_clicked'):
                     try:
                         # Attempt to disconnect previous connection to avoid duplicates if _setup_connections is called again
                         self.input_area_widget.emoji_button_clicked.disconnect(self.show_emoji_picker)
                     except (TypeError, RuntimeError):
                         pass
                     self.input_area_widget.emoji_button_clicked.connect(self.show_emoji_picker)

                 # Connect the NEW emoji_button_hovered signal to show the picker
                 # This enables opening the picker when the mouse hovers over the emoji button.
                 if hasattr(self.input_area_widget, 'emoji_button_hovered'):
                      try:
                         # Attempt to disconnect previous connection to avoid duplicates
                         self.input_area_widget.emoji_button_hovered.disconnect(self.show_emoji_picker)
                      except (TypeError, RuntimeError):
                          pass
                      self.input_area_widget.emoji_button_hovered.connect(self.show_emoji_picker)
                      self._log("InputAreaWidget emoji_button_hovered signal connected to show_emoji_picker.", constants.LOG_LEVEL_DEBUG)
                 else:
                      self._log("InputAreaWidget does not have 'emoji_button_hovered' signal.", constants.LOG_LEVEL_WARN)

            self._log("سیگنال‌های InputAreaWidget با موفقیت متصل شدند.", constants.LOG_LEVEL_DEBUG)


        # اتصالات مربوط به ChatSidebarWidget
        if hasattr(self, 'chat_sidebar_widget') and self.chat_sidebar_widget:
            self.chat_sidebar_widget.chat_selected_signal.connect(self._handle_chat_selected_from_sidebar)
            self._log("سیگنال‌های ChatSidebarWidget با موفقیت متصل شدند.", constants.LOG_LEVEL_DEBUG)

        # اتصال سیگنال لاگ داخلی به ویجت نمایش لاگ
        # if hasattr(self, 'log_display_widget') and self.log_display_widget:
        #     self.log_message_to_widget_signal.connect(self.log_display_widget.append_log_message)
        #     self._log("سیگنال log_message_to_widget_signal به LogDisplayWidget متصل شد.", constants.LOG_LEVEL_DEBUG)

        # اتصال سیگنال انتخاب ایموجی از EmojiPickerDialog
        # این اتصال باید به متد insert_emoji_in_input باشد، نه show_emoji_picker
        if hasattr(self, 'emoji_picker') and self.emoji_picker:
            try: # تلاش برای قطع اتصال قبلی برای جلوگیری از چندبار اتصال
                self.emoji_picker.emoji_selected.disconnect(self.insert_emoji_in_input)
            except (TypeError, RuntimeError): pass # اگر متصل نبوده یا خطای دیگری در disconnect رخ دهد
            self.emoji_picker.emoji_selected.connect(self.insert_emoji_in_input)
            self._log("سیگنال emoji_picker.emoji_selected به insert_emoji_in_input متصل شد.", constants.LOG_LEVEL_DEBUG)

        # اتصالات مربوط به MessageAreaWidget
        if hasattr(self, 'message_area_widget') and self.message_area_widget:
            self.message_area_widget.scrolled_to_top_requested_signal.connect(self._handle_scrolled_to_top)
            self._log("سیگنال‌های MessageAreaWidget با موفقیت متصل شدند.", constants.LOG_LEVEL_DEBUG)

        # اتصالات سیگنال‌های کلی مربوط به تلگرام
        self.telegram_connection_status_signal.connect(self._update_telegram_status_bar_message)
        if hasattr(self, 'top_bar_widget') and self.top_bar_widget : # اطمینان از وجود top_bar_widget
            self.telegram_user_info_signal.connect(self.top_bar_widget.update_telegram_button_status)
        self.new_telegram_message_signal.connect(self._process_telethon_new_message_wrapper) # اسلات آسنکرون
        self.update_sidebar_signal.connect(self._load_and_populate_sidebar_slot) # اسلات همزمان
        self._log("سیگنال‌های عمومی تلگرام با موفقیت متصل شدند.", constants.LOG_LEVEL_DEBUG)

        self._log("پایان اتصال سیگنال‌ها و اسلات‌ها (_setup_connections).", constants.LOG_LEVEL_DEBUG_UI) # سطح لاگ برای UI


    @pyqtSlot(bool)
    def _handle_gemini_warmup_status(self, is_ready: bool):
        """
        Receives the Gemini status from the TranslationHandler and updates
        the UI light in the top bar accordingly.
        """
        self._log(f"Received Gemini warm-up status: {'Ready' if is_ready else 'Not Ready'}", constants.LOG_LEVEL_INFO)
        if hasattr(self, 'top_bar_widget') and hasattr(self.top_bar_widget, 'update_gemini_status'):
            self.top_bar_widget.update_gemini_status(is_ready)

    def _setup_main_window_layout(self):
        """Sets up the main window's layout."""
        self._log("Starting _setup_main_window_layout...", constants.LOG_LEVEL_DEBUG) # Add log
        self.setWindowTitle(f"{constants.APP_NAME} (v{constants.APP_VERSION})")
        self.setGeometry(100, 100, 1500, 750) # افزایش اندازه اولیه برای نمایش بهتر
        central_widget = QWidget()
        self.setCentralWidget(central_widget)

        main_horizontal_layout = QHBoxLayout(central_widget)
        main_horizontal_layout.setContentsMargins(5, 5, 5, 5)
        main_horizontal_layout.setSpacing(5)

        main_content_widget = QWidget()
        main_content_layout = QVBoxLayout(main_content_widget)
        main_content_layout.setContentsMargins(0, 0, 0, 0)
        main_content_layout.setSpacing(5)

        main_content_layout.addWidget(self.top_bar_widget)
        main_content_layout.addWidget(self.message_area_widget, stretch=1) # بیشترین فضا به ناحیه پیام‌ها
        
        self._log(f"Attempting to add input_area_widget to layout. InputAreaWidget is None: {self.input_area_widget is None}", constants.LOG_LEVEL_DEBUG) # Add log before adding to layout
        main_content_layout.addWidget(self.input_area_widget)
        self._log("InputAreaWidget added to layout.", constants.LOG_LEVEL_DEBUG) # Add log after adding to layout
       # main_content_layout.addWidget(self.log_display_widget)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self.chat_sidebar_widget)
        splitter.addWidget(main_content_widget)
        splitter.setStretchFactor(0, 40) # سایدبار 25%
        splitter.setStretchFactor(1, 60) # محتوای اصلی 75%
        # تنظیم اندازه اولیه splitter (می‌توانید این مقادیر را تغییر دهید)
        splitter.setSizes([400, 600]) # مثال: سایدبار 250 پیکسل، بقیه برای محتوا

        main_horizontal_layout.addWidget(splitter)

        self.status_bar = self.statusBar()
        self.status_bar.showMessage("برنامه آماده است. لطفاً از طریق دکمه تنظیمات، اطلاعات لازم را وارد کنید.")
        self._log("Finished _setup_main_window_layout.", constants.LOG_LEVEL_DEBUG) # Add log

    # متدهای _load_and_populate_sidebar_slot و _load_and_populate_sidebar (بدون تغییر)
    @pyqtSlot()
    def _load_and_populate_sidebar_slot(self):
        self._load_and_populate_sidebar()

    def _load_and_populate_sidebar(self):
        self._log("بارگذاری لیست چت‌ها از دیتابیس برای سایدبار...", constants.LOG_LEVEL_INFO)
        if self.db_manager:
            all_chats_from_db = self.db_manager.get_all_chats(order_by="last_interaction_timestamp DESC")
            if hasattr(self, 'chat_sidebar_widget') and self.chat_sidebar_widget:
                self.chat_sidebar_widget.populate_chats(all_chats_from_db)
                self._log(f"{len(all_chats_from_db)} چت از دیتابیس در سایدبار بارگذاری شد.", constants.LOG_LEVEL_DEBUG)
            else:
                self._log("chat_sidebar_widget برای نمایش چت‌ها در دسترس نیست.", constants.LOG_LEVEL_WARN)
        else:
            self._log("DatabaseManager برای بارگذاری سایدبار در دسترس نیست.", constants.LOG_LEVEL_ERROR)

    # چرخه اتصال تلگرام با توجه به حالت Manual/Automatic مدیریت می‌شود؛
    # در حالت Automatic، انتخاب، تأیید اتصال واقعی و failover نیز از همین مسیر هماهنگ می‌شوند.
    @pyqtSlot()
    def _handle_connect_disconnect_telegram(self):
        if self._telegram_connect_in_progress or self._telegram_disconnect_in_progress:
            self.telegram_connection_status_signal.emit(
                "یک عملیات اتصال یا قطع اتصال تلگرام در حال انجام است؛ از اجرای هم‌زمان جلوگیری شد."
            )
            return
        if self._close_pending:
            return
        if self._telegram_reconfiguration_pending:
            self.telegram_connection_status_signal.emit("در حال اعمال تنظیمات جدید تلگرام؛ کمی صبر کنید.")
            return
        if self.config_manager.get_telegram_proxy_mode() == "automatic" and not self.telegram_manager:
            api_id, api_hash, phone_number = self._get_telegram_api_credentials()
            if not api_id.isdigit() or not api_hash or not phone_number:
                QMessageBox.warning(
                    self,
                    "تنظیمات تلگرام ناقص است",
                    "برای انتخاب و آزمایش پروکسی، ابتدا API ID، API Hash و شماره تلفن را در تنظیمات تکمیل کنید.",
                )
                self._open_settings_dialog()
                return
            self._auto_proxy_connect_pending = True
            self.telegram_connection_status_signal.emit("در حال آماده‌سازی پروکسی خودکار تلگرام...")
            if self.telegram_proxy_manager.get_pool_count() == 0:
                started = self.telegram_proxy_manager.fetch_proxies()
                if not started and not self.telegram_proxy_manager.is_busy:
                    self._auto_proxy_connect_pending = False
                    self.telegram_connection_status_signal.emit(
                        "واکشی منابع پروکسی شروع نشد؛ registry را در تنظیمات بررسی کنید."
                    )
            else:
                self.telegram_proxy_manager.refresh_proxies(api_id, api_hash, queue_if_busy=True)
            return

        if not self.telegram_manager:
            self._log("TelegramManager مقداردهی اولیه نشده است. بررسی تنظیمات...", constants.LOG_LEVEL_ERROR)
            QMessageBox.warning(self, "خطای تلگرام", "مدیر تلگرام به درستی مقداردهی اولیه نشده. لطفاً تنظیمات API تلگرام را بررسی کنید.")
            self.telegram_connection_status_signal.emit("مدیر تلگرام نامعتبر")
            self.telegram_user_info_signal.emit(False, "")
            reply = QMessageBox.question(self, "تنظیمات تلگرام",
                                     "اطلاعات لازم برای اتصال به تلگرام در تنظیمات یافت نشد. آیا مایلید به صفحه تنظیمات بروید؟",
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes)
            if reply == QMessageBox.StandardButton.Yes: self._open_settings_dialog()
            return

        if (
            self.config_manager.get_telegram_proxy_mode() == "automatic"
            and self.telegram_manager
            and not self.telegram_manager.is_connected()
        ):
            asyncio.create_task(self._reinitialize_and_connect_auto_proxy())
            return

        if self.telegram_manager.is_connected():
            self._log("درخواست قطع اتصال از تلگرام...", constants.LOG_LEVEL_INFO)
            self.telegram_connection_status_signal.emit("در حال قطع اتصال...")
            asyncio.create_task(self._disconnect_from_telegram_async())
        else:
            self._log("شروع فرآیند اتصال به تلگرام...", constants.LOG_LEVEL_INFO)
            self.telegram_connection_status_signal.emit("در حال اتصال...")
            asyncio.create_task(self._connect_to_telegram_async())

    async def _disconnect_telegram_manager_safely(self, manager):
        """Serialize access to the persistent Telethon session while closing it."""
        if manager is None:
            return
        if self._telegram_disconnect_in_progress:
            raise TelegramManagerError(
                "A Telegram session close is already in progress; refusing a concurrent close."
            )
        self._telegram_disconnect_in_progress = True
        try:
            await manager.disconnect()
        finally:
            self._telegram_disconnect_in_progress = False
            if self._pending_auto_proxy_endpoint and not self._close_pending and not self._telegram_reconfiguration_pending:
                endpoint = self._pending_auto_proxy_endpoint
                self._pending_auto_proxy_endpoint = None
                QTimer.singleShot(
                    0,
                    lambda endpoint=endpoint: self._handle_auto_proxy_selected(endpoint),
                )
            if self._close_pending:
                QTimer.singleShot(0, self.close)

    async def _disconnect_from_telegram_async(self):
        if self._telegram_disconnect_in_progress:
            return
        self._telegram_disconnect_in_progress = True
        try:
            await self._perform_telegram_disconnect_async()
        finally:
            self._telegram_disconnect_in_progress = False
            if self._pending_auto_proxy_endpoint and not self._close_pending and not self._telegram_reconfiguration_pending:
                endpoint = self._pending_auto_proxy_endpoint
                self._pending_auto_proxy_endpoint = None
                QTimer.singleShot(
                    0,
                    lambda endpoint=endpoint: self._handle_auto_proxy_selected(endpoint),
                )
            if self._close_pending:
                QTimer.singleShot(0, self.close)

    async def _perform_telegram_disconnect_async(self):
        if self.telegram_proxy_manager:
            self.telegram_proxy_manager.stop_health_monitor()
        if self.telegram_manager:
            try:
                await self.telegram_manager.disconnect()
                self._log("با موفقیت از تلگرام قطع اتصال شدید.", constants.LOG_LEVEL_SUCCESS)
                self.telegram_connection_status_signal.emit("قطع اتصال موفق")
                self.telegram_user_info_signal.emit(False, "")
                if hasattr(self, 'input_area_widget'): self.input_area_widget.set_enabled_input(False)
                if hasattr(self, 'top_bar_widget'): self.top_bar_widget.set_chat_control_buttons_enabled(False)
                if self.translation_handler and hasattr(self.translation_handler, 'is_queue_idle') and hasattr(self.translation_handler, 'get_pending_count'):
                     self._handle_translation_queue_status(self.translation_handler.is_queue_idle(), self.translation_handler.get_pending_count())
            except Exception as e:
                self._log(f"خطا در هنگام قطع اتصال از تلگرام: {e}", constants.LOG_LEVEL_ERROR)
                self.telegram_connection_status_signal.emit(f"خطا در قطع اتصال: {str(e)[:50]}")
                self.telegram_user_info_signal.emit(False, "")
                if hasattr(self, 'input_area_widget'): self.input_area_widget.set_enabled_input(False)
                if hasattr(self, 'top_bar_widget'): self.top_bar_widget.set_chat_control_buttons_enabled(False)
        else:
            self.telegram_user_info_signal.emit(False, "")
            if hasattr(self, 'input_area_widget'): self.input_area_widget.set_enabled_input(False)
            if hasattr(self, 'top_bar_widget'): self.top_bar_widget.set_chat_control_buttons_enabled(False)
            self.telegram_connection_status_signal.emit("مدیر تلگرام ناموجود")


    async def _connect_to_telegram_async(self, auto_proxy_attempt: bool = False):
        if self._telegram_connect_in_progress or self._telegram_disconnect_in_progress:
            self.telegram_connection_status_signal.emit(
                "اتصال یا قطع اتصال دیگری در حال انجام است؛ درخواست تکراری نادیده گرفته شد."
            )
            return False
        if self._close_pending or self._telegram_reconfiguration_pending:
            return False
        self._telegram_connect_in_progress = True
        try:
            return await self._perform_telegram_connect_async(auto_proxy_attempt)
        finally:
            self._telegram_connect_in_progress = False
            if self._pending_auto_proxy_endpoint and not self._close_pending and not self._telegram_reconfiguration_pending:
                endpoint = self._pending_auto_proxy_endpoint
                self._pending_auto_proxy_endpoint = None
                QTimer.singleShot(
                    0,
                    lambda endpoint=endpoint: self._handle_auto_proxy_selected(endpoint),
                )
            if self._close_pending:
                QTimer.singleShot(0, self.close)

    async def _perform_telegram_connect_async(self, auto_proxy_attempt: bool = False):
        if not self.telegram_manager:
            self.telegram_connection_status_signal.emit("مدیر تلگرام نامعتبر")
            self.telegram_user_info_signal.emit(False, "")
            return
        try:
            self.telegram_connection_status_signal.emit("ارسال کد تایید (در صورت نیاز)...")
            success = await self.telegram_manager.connect(
                phone_code_callback=self._phone_code_callback,
                password_callback=self._password_callback
            )
            if success:
                me = await self.telegram_manager.get_me()
                username = me.username if me and hasattr(me, 'username') and me.username else (me.first_name if me and hasattr(me, 'first_name') else "کاربر")
                self._log(f"اتصال به تلگرام موفقیت آمیز بود. کاربر: {username}", constants.LOG_LEVEL_SUCCESS)
                if self.config_manager.get_telegram_proxy_mode() == "automatic":
                    api_id, api_hash, _ = self._get_telegram_api_credentials()
                    self.telegram_proxy_manager.start_health_monitor(api_id, api_hash)
                self.telegram_connection_status_signal.emit(f"متصل به عنوان: {username}")
                self.telegram_user_info_signal.emit(True, username)
                self._log("اتصال موفق. شروع واکشی لیست چت‌ها از API...", constants.LOG_LEVEL_INFO)
                await self._fetch_and_populate_dialogs_from_api()
                self.update_sidebar_signal.emit()
                self._log("سایدبار با اطلاعات جدید از دیتابیس به‌روز شد.", constants.LOG_LEVEL_INFO)
                if hasattr(self, 'input_area_widget'): self.input_area_widget.set_enabled_input(bool(self.current_selected_chat_id))
                if hasattr(self, 'top_bar_widget'): self.top_bar_widget.set_chat_control_buttons_enabled(bool(self.current_selected_chat_id))
                if self.translation_handler and hasattr(self.translation_handler, 'is_queue_idle') and hasattr(self.translation_handler, 'get_pending_count'):
                     self._handle_translation_queue_status(self.translation_handler.is_queue_idle(), self.translation_handler.get_pending_count())
                if self.current_selected_chat_id:
                    await self._refresh_active_chat_after_reconnect()
                self._register_telegram_event_handlers()
            else:
                self._log("اتصال به تلگرام ناموفق بود (متد connect نتیجه False برگرداند).", constants.LOG_LEVEL_ERROR)
                self.telegram_connection_status_signal.emit("اتصال ناموفق")
                self.telegram_user_info_signal.emit(False, "")
        except asyncio.CancelledError as e:
            self._log(f"فرآیند اتصال به تلگرام توسط کاربر لغو شد: {e}", constants.LOG_LEVEL_WARN)
            self.telegram_connection_status_signal.emit("اتصال لغو شد")
            self.telegram_user_info_signal.emit(False, "")
        except AuthenticationError as e:
            self._log(f"خطای احراز هویت تلگرام: {e}", constants.LOG_LEVEL_ERROR)
            self.telegram_connection_status_signal.emit(f"خطای احراز هویت: {e}")
            self.telegram_user_info_signal.emit(False, "")
            QMessageBox.critical(self, "خطای احراز هویت تلگرام", str(e))
        except (ConnectionError, TelegramManagerError, ProxyError) as e_conn:
            proxy_connection_failed = isinstance(e_conn, ProxyError) or (
                isinstance(e_conn, ConnectionError)
                and "too many sign-in attempts" not in str(e_conn).lower()
            )
            if (
                self.config_manager.get_telegram_proxy_mode() == "automatic"
                and proxy_connection_failed
                and self.telegram_proxy_manager.get_active_proxy()
            ):
                asyncio.create_task(self._handle_auto_proxy_connection_failure(e_conn))
                self.telegram_connection_status_signal.emit(
                    "پروکسی منتخب در اتصال واقعی ناموفق بود؛ در حال یافتن جایگزین..."
                )
                return
            error_type_name = type(e_conn).__name__
            self._log(f"خطای {error_type_name} در اتصال به تلگرام: {e_conn}", constants.LOG_LEVEL_ERROR)
            self.telegram_connection_status_signal.emit(f"خطای {error_type_name}: {str(e_conn)[:50]}...")
            self.telegram_user_info_signal.emit(False, "")
            QMessageBox.critical(self, f"خطای {error_type_name} تلگرام", str(e_conn))
        except Exception as e:
            self._log(f"یک خطای غیرمنتظره در هنگام اتصال به تلگرام: {type(e).__name__}: {e}", constants.LOG_LEVEL_CRITICAL)
            import traceback; self._log(traceback.format_exc(), constants.LOG_LEVEL_DEBUG)
            self.telegram_connection_status_signal.emit(f"خطای ناشناخته: {str(e)[:50]}...")
            self.telegram_user_info_signal.emit(False, "")
            QMessageBox.critical(self, "خطای ناشناخته تلگرام", f"یک خطای غیرمنتظره رخ داد: {e}")

    
    async def _fetch_and_populate_dialogs_from_api(self):
        if not (self.telegram_manager and self.telegram_manager.is_connected()):
            self._log("تلگرام متصل نیست. امکان دریافت لیست چت‌ها از API وجود ندارد.", constants.LOG_LEVEL_WARN)
            return
        self._log("در حال واکشی لیست چت‌ها از API تلگرام...", constants.LOG_LEVEL_INFO)
        try:
            dialogs_from_telegram_api = await self.telegram_manager.get_dialogs(limit=constants.MAX_DIALOGS_TO_LOAD)
            if dialogs_from_telegram_api:
                self._log(f"{len(dialogs_from_telegram_api)} چت از API تلگرام دریافت شد.", constants.LOG_LEVEL_DEBUG)
                current_utc_timestamp = int(datetime.datetime.now(datetime.timezone.utc).timestamp())
                for dialog_info in dialogs_from_telegram_api:
                    chat_id_str = str(dialog_info.get('id'))
                    title = dialog_info.get('name', 'چت ناشناس')
                    chat_type = dialog_info.get('type', constants.CHAT_TYPE_UNKNOWN)
                    profile_photo_local_path = None # مقدار اولیه

                    # بررسی عکس پروفایل موجود در دیتابیس
                    existing_chat_in_db = self.db_manager.get_chat_info(chat_id_str)
                    if existing_chat_in_db and existing_chat_in_db.get('profile_photo_local_path') and \
                       os.path.exists(existing_chat_in_db.get('profile_photo_local_path')):
                        profile_photo_local_path = existing_chat_in_db.get('profile_photo_local_path')
                    elif dialog_info.get('has_photo'): # اگر عکس جدیدی دارد یا در دیتابیس نیست
                        profile_photo_filename = f"profile_{chat_id_str}.jpg"
                        local_save_path = os.path.join(self.profile_photos_cache_dir, profile_photo_filename)
                        # حتی اگر فایل از قبل وجود دارد، ممکن است بخواهیم آن را به‌روز کنیم (این منطق فعلا ساده است)
                        # if os.path.exists(local_save_path):
                        #     profile_photo_local_path = local_save_path
                        # else:
                        try:
                            downloaded_path = await self.telegram_manager.download_profile_photo(
                                entity_id=int(chat_id_str), file_path=local_save_path, download_big=False # دانلود عکس کوچک
                            )
                            if downloaded_path:
                                profile_photo_local_path = downloaded_path
                                self._log(f"عکس پروفایل برای چت '{title}' در '{profile_photo_local_path}' ذخیره/به‌روز شد.", constants.LOG_LEVEL_DEBUG)
                        except Exception as e_photo_dl:
                            self._log(f"خطا در دانلود عکس پروفایل چت '{title}': {e_photo_dl}", constants.LOG_LEVEL_ERROR)
                    
                    last_msg_telethon_obj = dialog_info.get('message')
                    last_msg_date_ts = None
                    last_msg_preview_text = "[پیام مدیا یا خالی]"

                    if last_msg_telethon_obj and hasattr(last_msg_telethon_obj, 'date') and last_msg_telethon_obj.date:
                        last_msg_date_ts = int(last_msg_telethon_obj.date.timestamp())
                    else: # اگر تاریخ آخرین پیام موجود نیست، از زمان فعلی استفاده کن
                        last_msg_date_ts = current_utc_timestamp
                    
                    if last_msg_telethon_obj and hasattr(last_msg_telethon_obj, 'text') and last_msg_telethon_obj.text:
                        last_msg_preview_text = last_msg_telethon_obj.text[:50] # پیش‌نمایش ۵۰ کاراکتری

                    # اگر در دیتابیس رکورد چت وجود دارد و timestamp جدیدتر است، last_interaction_timestamp را آپدیت کن
                    # در غیر این صورت (رکورد جدید یا timestamp قدیمی‌تر در DB)، last_interaction_timestamp را با مقدار جدید ست کن.
                    # این منطق در upsert_chat_info باید مدیریت شود.
                    self.db_manager.upsert_chat_info(
                        chat_id=chat_id_str,
                        title=title,
                        chat_type=chat_type,
                        url=None, # url فعلاً پشتیبانی نمی‌شود
                        last_interaction_timestamp=last_msg_date_ts,
                        last_message_preview=last_msg_preview_text,
                        unread_count=dialog_info.get('unread_count', 0),
                        profile_photo_local_path=profile_photo_local_path
                    )
                self._log(f"اطلاعات {len(dialogs_from_telegram_api)} چت در دیتابیس به‌روزرسانی/درج شد.", constants.LOG_LEVEL_DB_ACTION)
            else:
                self._log("هیچ چتی از API تلگرام دریافت نشد (یا لیست خالی بود).", constants.LOG_LEVEL_INFO)
        except Exception as e:
            self._log(f"خطا در واکشی یا پردازش لیست چت‌ها از API: {type(e).__name__} - {e}", constants.LOG_LEVEL_ERROR)
            import traceback
            self._log(traceback.format_exc(), constants.LOG_LEVEL_DEBUG)


    async def _refresh_active_chat_after_reconnect(self):
        if not self.current_selected_chat_id:
            return
        self._log(f"رفرش چت فعال ({self.current_selected_chat_title}) پس از اتصال مجدد...", constants.LOG_LEVEL_INFO)
        # واکشی پیام‌های جدیدتر از آخرین پیام موجود در دیتابیس
        newest_message_in_db = self.db_manager.get_messages_for_chat(self.current_selected_chat_id, limit=1, sort_order="DESC")
        min_id_for_api_refresh = 0 # اگر پیامی در DB نیست، همه را بگیر
        if newest_message_in_db and newest_message_in_db[0].get('telegram_message_id'):
            min_id_for_api_refresh = newest_message_in_db[0]['telegram_message_id']
        
        self._log(f"واکشی پیام‌های جدیدتر از شناسه تلگرامی {min_id_for_api_refresh} برای چت فعال {self.current_selected_chat_id} از API...", constants.LOG_LEVEL_DEBUG)
        await self._fetch_chat_history_async(
            chat_id=self.current_selected_chat_id,
            limit=constants.MAX_MESSAGES_TO_LOAD_PER_CHAT, # تعداد پیام برای بارگذاری اولیه
            min_id=min_id_for_api_refresh, # فقط پیام‌های جدیدتر از این ID
            add_to_top=False # پیام‌های جدید به پایین اضافه می‌شوند
        )
        self._log(f"نمایش پیام‌های چت {self.current_selected_chat_id} پس از رفرش از API تکمیل شد.", constants.LOG_LEVEL_DEBUG)


    @qtinter.asyncslot 
    async def _handle_chat_selected_from_sidebar(self, selected_chat_id: str, selected_chat_title: str):
        self._log(f"کاربر چت '{selected_chat_title}' (ID: {selected_chat_id}) را از سایدبار انتخاب کرد.", constants.LOG_LEVEL_UI)

        # اگر چت فعال است، فقط شمارنده آن را صفر کن و از بقیه منطق صرف نظر کن
        if self.current_selected_chat_id == selected_chat_id:
            self._log(f"چت {selected_chat_id} از قبل فعال است. شمارنده به صفر می‌رسد.", constants.LOG_LEVEL_DEBUG_UI)
            if self.db_manager:
                 # فرض می‌کنیم DatabaseManager متد reset_chat_unread_count را دارد
                 if hasattr(self.db_manager, 'reset_chat_unread_count') and callable(self.db_manager.reset_chat_unread_count):
                     self.db_manager.reset_chat_unread_count(selected_chat_id)
                     self._log(f"شمارنده پیام‌های خوانده نشده چت فعال {selected_chat_id} در DB به صفر رسید.", constants.LOG_LEVEL_DB_ACTION)
                 else:
                      self._log(f"خطا: DatabaseManager فاقد متد reset_chat_unread_count است.", constants.LOG_LEVEL_ERROR)

            if hasattr(self, 'chat_sidebar_widget') and hasattr(self.chat_sidebar_widget, 'update_chat_unread_count'):
                 # به‌روزرسانی نمایش در سایدبار (اگرچه شاید از قبل صفر باشد)
                 self.chat_sidebar_widget.update_chat_unread_count(selected_chat_id, 0)
                 self._log(f"شمارنده پیام‌های خوانده نشده چت فعال {selected_chat_id} در UI سایدبار به صفر رسید.", constants.LOG_LEVEL_DEBUG_UI)

            # اگر چت فعال از قبل انتخاب شده بود، وضعیت صف ترجمه را به‌روز کن و برگرد
            if self.translation_handler and hasattr(self.translation_handler, 'is_queue_idle') and hasattr(self.translation_handler, 'get_pending_count'):
                self._handle_translation_queue_status(self.translation_handler.is_queue_idle(), self.translation_handler.get_pending_count())
            return

        # --- اگر چت جدیدی انتخاب شده است ---
        self.current_selected_chat_id = selected_chat_id
        self.current_selected_chat_title = selected_chat_title
        self.chat_activated_timestamp[selected_chat_id] = datetime.datetime.now(datetime.timezone.utc)
        self._log(f"چت فعال به '{selected_chat_title}' (ID: {selected_chat_id}) تغییر کرد. زمان فعال‌سازی: {self.chat_activated_timestamp[selected_chat_id].isoformat()}", constants.LOG_LEVEL_INFO)

        # --- صفر کردن شمارنده پیام خوانده نشده برای چت تازه انتخاب شده ---
        if self.db_manager:
             # فرض می‌کنیم DatabaseManager متد reset_chat_unread_count را دارد
             if hasattr(self.db_manager, 'reset_chat_unread_count') and callable(self.db_manager.reset_chat_unread_count):
                 self.db_manager.reset_chat_unread_count(selected_chat_id)
                 self._log(f"شمارنده پیام‌های خوانده نشده چت جدید انتخاب شده {selected_chat_id} در DB به صفر رسید.", constants.LOG_LEVEL_DB_ACTION)
             else:
                 self._log(f"خطا: DatabaseManager فاقد متد reset_chat_unread_count است.", constants.LOG_LEVEL_ERROR)

        if hasattr(self, 'chat_sidebar_widget') and hasattr(self.chat_sidebar_widget, 'update_chat_unread_count'):
             # به‌روزرسانی نمایش در سایدبار
             self.chat_sidebar_widget.update_chat_unread_count(selected_chat_id, 0)
             self._log(f"شمارنده پیام‌های خوانده نشده چت جدید انتخاب شده {selected_chat_id} در UI سایدبار به صفر رسید.", constants.LOG_LEVEL_DEBUG_UI)
        # ---------------------------------------------------------------

        if hasattr(self, 'message_area_widget'):
            self.message_area_widget.clear_all_messages()
            if hasattr(self.message_area_widget, 'set_reached_history_end'):
                self.message_area_widget.set_reached_history_end(False)

        chat_info_from_db = self.db_manager.get_chat_info(selected_chat_id) if self.db_manager else {}
        chat_type_for_topbar = chat_info_from_db.get('chat_type', constants.CHAT_TYPE_UNKNOWN) if chat_info_from_db else constants.CHAT_TYPE_UNKNOWN

        if hasattr(self, 'top_bar_widget'):
            self.top_bar_widget.update_active_chat(selected_chat_title, chat_type_for_topbar)

        can_interact_with_chat = bool(self.telegram_manager and self.telegram_manager.is_connected())
        if hasattr(self, 'top_bar_widget'):
            self.top_bar_widget.set_chat_control_buttons_enabled(can_interact_with_chat)

        if self.translation_handler and hasattr(self.translation_handler, 'is_queue_idle') and hasattr(self.translation_handler, 'get_pending_count'):
            self._handle_translation_queue_status(self.translation_handler.is_queue_idle(), self.translation_handler.get_pending_count())

        if hasattr(self, 'input_area_widget'):
            self.input_area_widget.set_enabled_input(can_interact_with_chat)

        if hasattr(self, 'chat_sidebar_widget'):
            self.chat_sidebar_widget.highlight_chat(selected_chat_id)

        if self.db_manager:
            self.db_manager.update_chat_last_interaction(selected_chat_id)

        # بارگذاری پیام‌های موجود در DB برای چت انتخاب شده
        self._log(f"بارگذاری پیام‌های موجود در DB برای چت '{selected_chat_title}' (ID: {selected_chat_id})...", constants.LOG_LEVEL_DB_QUERY)
        messages_from_db = []
        if self.db_manager:
            messages_from_db = self.db_manager.get_messages_for_chat(
                selected_chat_id,
                limit=constants.MAX_MESSAGES_TO_LOAD_PER_CHAT,
                sort_order="ASC"
            )

        if messages_from_db:
            self._log(f"{len(messages_from_db)} پیام از DB برای چت '{selected_chat_title}' بارگذاری شد.", constants.LOG_LEVEL_INFO)
            for msg_data in messages_from_db:
                if hasattr(self, 'message_area_widget'):
                    self.message_area_widget.add_or_update_message(msg_data, on_load=True, add_to_top=False)
        else:
            self._log(f"هیچ پیامی برای چت '{selected_chat_title}' در DB یافت نشد.", constants.LOG_LEVEL_INFO)

        if hasattr(self, 'message_area_widget'):
             self.message_area_widget.set_initial_load_done()

        # اگر تلگرام متصل است، پیام‌های جدیدتر را از API واکشی کن
        if can_interact_with_chat:
            self._log(f"تلگرام متصل است. بررسی پیام‌های جدیدتر چت '{selected_chat_title}' از API...", constants.LOG_LEVEL_INFO)
            newest_message_in_db = self.db_manager.get_messages_for_chat(selected_chat_id, limit=1, sort_order="DESC") if self.db_manager else []
            min_id_for_api_fetch = newest_message_in_db[0]['telegram_message_id'] if newest_message_in_db and newest_message_in_db[0].get('telegram_message_id') else 0

            # واکشی پیام‌های جدیدتر از API (این پیام‌ها در _process_telethon_new_message پردازش می‌شوند)
            await self._fetch_chat_history_async(
                chat_id=selected_chat_id,
                limit=constants.MAX_MESSAGES_TO_LOAD_PER_CHAT,
                min_id=min_id_for_api_fetch,
                add_to_top=False
            )
            self._log(f"واکشی پیام‌های جدیدتر چت '{selected_chat_title}' از API تکمیل شد.", constants.LOG_LEVEL_INFO)

            # --- حذف منطق ارسال پیام‌های ورودی ترجمه نشده (از DB و API) برای ترجمه گروهی ---
            # این پیام‌ها فقط با دکمه‌های ترجمه گروهی باید برای ترجمه ارسال شوند.
            # منطق مربوط به یافتن و ارسال untranslated_incoming_messages حذف می‌شود.
            # if hasattr(self, 'message_area_widget'):
            #     all_displayed_messages_data = self.message_area_widget.get_all_displayed_messages_data()
            #     untranslated_incoming_messages = [...] # منطق فیلتر کردن
            #     if untranslated_incoming_messages:
            #         self._send_bulk_messages_to_translation_queue(untranslated_incoming_messages, "ترجمه پیام‌های خوانده نشده چت")
            # --- پایان حذف منطق ---

        else:
            self._log(f"تلگرام متصل نیست. از واکشی پیام‌های جدیدتر چت '{selected_chat_title}' و ارسال پیام‌های خوانده نشده برای ترجمه صرف نظر شد.", constants.LOG_LEVEL_INFO)


    @qtinter.asyncslot # اطمینان از اجرای آسنکرون
    async def _handle_scrolled_to_top(self):
        if not self.current_selected_chat_id:
            if hasattr(self.message_area_widget, 'set_loading_more_status'): self.message_area_widget.set_loading_more_status(False)
            return
        # جلوگیری از فراخوانی‌های متعدد همزمان
        if hasattr(self.message_area_widget, '_currently_loading_more') and self.message_area_widget._currently_loading_more:
            self._log("در حال حاضر در حال بارگذاری پیام‌های قدیمی‌تر هستیم، درخواست جدید نادیده گرفته شد.", constants.LOG_LEVEL_DEBUG_UI)
            return
        if hasattr(self.message_area_widget, '_reached_history_end') and self.message_area_widget._reached_history_end:
            self._log("به انتهای تاریخچه چت رسیده‌ایم، پیام قدیمی‌تری برای بارگذاری نیست.", constants.LOG_LEVEL_INFO)
            if hasattr(self.message_area_widget, 'set_loading_more_status'): self.message_area_widget.set_loading_more_status(False)
            return

        self._log(f"اسکرول به بالا در چت '{self.current_selected_chat_title}'. بارگذاری پیام‌های قدیمی‌تر...", constants.LOG_LEVEL_INFO)
        if hasattr(self.message_area_widget, 'set_loading_more_status'): self.message_area_widget.set_loading_more_status(True)

        offset_msg_id_for_api = 0 # شناسه پیامی که باید تاریخچه از قبل آن واکشی شود
        oldest_displayed_message_data = self.message_area_widget.get_oldest_message_data()
        
        if oldest_displayed_message_data and oldest_displayed_message_data.get("telegram_message_id"):
            offset_msg_id_for_api = oldest_displayed_message_data.get("telegram_message_id")
            # اگر شناسه پیام خیلی کوچک است (مثلاً ۱)، احتمالاً به ابتدای تاریخچه رسیده‌ایم
            if offset_msg_id_for_api <= 1 and self.telegram_manager and self.telegram_manager.is_connected():
                self._log(f"به ابتدای تاریخچه چت '{self.current_selected_chat_title}' در تلگرام رسیده‌ایم (offset_id <= 1).", constants.LOG_LEVEL_INFO)
                if hasattr(self.message_area_widget, 'set_reached_history_end'): self.message_area_widget.set_reached_history_end(True)
                if hasattr(self.message_area_widget, 'set_loading_more_status'): self.message_area_widget.set_loading_more_status(False)
                return
        elif not (self.telegram_manager and self.telegram_manager.is_connected()): # اگر تلگرام متصل نیست و پیامی برای offset نداریم
            self._log("تلگرام متصل نیست و پیامی برای تعیین offset وجود ندارد. بارگذاری پیام‌های قدیمی‌تر متوقف شد.", constants.LOG_LEVEL_WARN)
            if hasattr(self.message_area_widget, 'set_loading_more_status'): self.message_area_widget.set_loading_more_status(False)
            if hasattr(self.message_area_widget, 'set_reached_history_end'): self.message_area_widget.set_reached_history_end(True) # فرض بر اینکه به انتها رسیده‌ایم
            return
        # اگر هیچ پیامی نمایش داده نشده، offset_id صفر باقی می‌ماند (واکشی از انتها)

        if self.telegram_manager and self.telegram_manager.is_connected():
            self._log(f"ارسال درخواست به API برای پیام‌های قدیمی‌تر از شناسه تلگرامی {offset_msg_id_for_api} برای چت {self.current_selected_chat_id}", constants.LOG_LEVEL_INFO)
            await self._fetch_chat_history_async(
                chat_id=self.current_selected_chat_id,
                limit=constants.MESSAGES_TO_LOAD_ON_SCROLL, # تعداد پیام برای بارگذاری در هر اسکرول
                offset_id=offset_msg_id_for_api, # شناسه پیام برای شروع واکشی از قبل آن
                add_to_top=True # پیام‌های قدیمی‌تر به بالای UI اضافه می‌شوند
            )
        else:
            self._log("تلگرام متصل نیست. امکان واکشی پیام‌های قدیمی‌تر از API وجود ندارد.", constants.LOG_LEVEL_WARN)
            if hasattr(self.message_area_widget, 'set_loading_more_status'): self.message_area_widget.set_loading_more_status(False)
            if hasattr(self.message_area_widget, 'set_reached_history_end'): self.message_area_widget.set_reached_history_end(True) # اگر نمی‌توانیم بارگذاری کنیم، فرض بر انتها


    async def _fetch_chat_history_async(self, chat_id: str, limit: int, offset_id: int = 0, min_id: int = 0, add_to_top: bool = False):
        self._log(f"واکشی تاریخچه چت {chat_id} از API تلگرام. Limit:{limit}, OffsetID:{offset_id}, MinID:{min_id}, AddToTop:{add_to_top}", constants.LOG_LEVEL_TELEGRAM_ACTION)
        if not (self.telegram_manager and self.telegram_manager.is_connected()):
            self._log(f"تلگرام متصل نیست. واکشی تاریخچه چت {chat_id} لغو شد.", constants.LOG_LEVEL_WARN)
            if add_to_top and hasattr(self.message_area_widget, 'set_loading_more_status'):
                self.message_area_widget.set_loading_more_status(False) # بازنشانی وضعیت بارگذاری
            return
            
        processed_gumids_in_this_fetch = set() # برای جلوگیری از پردازش مجدد پیام‌های تکراری در یک دسته
        messages_processed_in_this_batch_count = 0

        try:
            history_messages_from_api = await self.telegram_manager.get_chat_history(
                chat_id=int(chat_id), # اطمینان از int بودن chat_id
                limit=limit,
                offset_id=offset_id,
                min_id=min_id
            )
            
            if history_messages_from_api:
                self._log(f"{len(history_messages_from_api)} پیام از تاریخچه چت {chat_id} از API دریافت شد.", constants.LOG_LEVEL_DEBUG)
                # اگر پیام‌ها به بالا اضافه می‌شوند، باید به ترتیب معکوس (از جدید به قدیم در لیست API) پردازش شوند
                # تا در UI به ترتیب صحیح (قدیمی‌تر بالا) نمایش داده شوند.
                # اما خود Telethon معمولاً پیام‌ها را به ترتیب از جدید به قدیم برمی‌گرداند.
                # بنابراین اگر add_to_top است، لیست را reversed می‌کنیم تا قدیمی‌ترین پیام دریافتی اول پردازش شود.
                messages_to_process_ordered = reversed(history_messages_from_api) if add_to_top else history_messages_from_api
                
                for telethon_message_obj in messages_to_process_ordered:
                    # استخراج اطلاعات پیام
                    chat_id_str_loop = str(telethon_message_obj.chat_id) # باید با chat_id ورودی یکی باشد
                    msg_id_str_loop = str(telethon_message_obj.id)
                    gumid_loop = f"tg_{chat_id_str_loop}_{msg_id_str_loop}"

                    if gumid_loop in processed_gumids_in_this_fetch:
                        self._log(f"پیام {gumid_loop} قبلاً در این دسته پردازش شده، نادیده گرفته می‌شود.", constants.LOG_LEVEL_DEBUG)
                        continue
                    processed_gumids_in_this_fetch.add(gumid_loop)
                    
                    chat_title_str, chat_type_str = await self._extract_chat_info_from_telethon_message(telethon_message_obj)
                    sender_name_str = await self._extract_sender_name_from_telethon_message(telethon_message_obj, chat_title_str, chat_type_str)
                    
                    direction = "incoming"
                    me_id = await self.telegram_manager.get_me_id() if self.telegram_manager else None
                    if me_id and telethon_message_obj.sender_id == me_id:
                        direction = "outgoing"
                        # اگر پیام خروجی است و قبلاً با یک GUMID محلی در DB ذخیره شده، آن را به‌روز کن
                        # این منطق بیشتر برای رویدادهای زنده است، اما اینجا هم می‌تواند مفید باشد
                        # با این حال، برای واکشی تاریخچه، فرض می‌کنیم پیام‌ها از قبل در DB نیستند یا اگر هستند،
                        # باید با داده‌های جدید API به‌روز شوند.
                        # در اینجا، فقط direction را تنظیم می‌کنیم.

                    msg_payload = {
                        "gumid": gumid_loop,
                        "telegram_message_id": telethon_message_obj.id,
                        "chat_id": chat_id_str_loop,
                        "chat_title": chat_title_str,
                        "chat_type": chat_type_str,
                        "sender": sender_name_str,
                        "message_text": telethon_message_obj.text or "", # اطمینان از وجود رشته
                        "timestamp": telethon_message_obj.date.isoformat() if telethon_message_obj.date else datetime.datetime.now(datetime.timezone.utc).isoformat(),
                        "direction": direction,
                        "has_media_to_download": telethon_message_obj.media is not None and not isinstance(telethon_message_obj.media, telethon_types.MessageMediaEmpty),
                        "telethon_message_object": telethon_message_obj, # برای دانلود مدیا در مرحله بعد
                        "translated_message": None, # ترجمه بعداً انجام می‌شود
                        "source_lang": None,
                        "translation_timestamp": None,
                        "media_local_path": None,
                        "media_type": None,
                        "thumbnail_local_path": None,
                        "_add_to_top_ui": add_to_top, # فلگ برای نحوه اضافه شدن به UI
                        "_processed_for_history": True # علامت‌گذاری به عنوان پیام از واکشی تاریخچه
                    }
                    self.new_telegram_message_signal.emit(msg_payload) # ارسال برای پردازش و ذخیره در DB
                    messages_processed_in_this_batch_count += 1
            else: # اگر history_messages_from_api خالی بود
                self._log(f"هیچ پیام دیگری در تاریخچه چت {chat_id} (با شرایط داده شده) از API یافت نشد.", constants.LOG_LEVEL_INFO)
                if add_to_top and hasattr(self.message_area_widget, 'set_reached_history_end'):
                    self.message_area_widget.set_reached_history_end(True) # به انتهای تاریخچه رسیده‌ایم
            
            # به‌روزرسانی سایدبار فقط یک بار پس از اتمام واکشی دسته پیام‌ها
            if messages_processed_in_this_batch_count > 0:
                self._log(f"واکشی تاریخچه برای چت {chat_id} تکمیل شد، {messages_processed_in_this_batch_count} پیام پردازش شد. درخواست به‌روزرسانی سایدبار.", constants.LOG_LEVEL_INFO)
                self.update_sidebar_signal.emit() 
            else: # اگر هیچ پیامی پردازش نشد (مثلاً لیست API خالی بود یا همه تکراری بودند)
                 self._log(f"هیچ پیام جدیدی در این دسته از واکشی تاریخچه چت {chat_id} پردازش نشد.", constants.LOG_LEVEL_DEBUG)


        except Exception as e_hist:
            self._log(f"خطا در واکشی تاریخچه چت {chat_id} از API: {type(e_hist).__name__} - {e_hist}", constants.LOG_LEVEL_ERROR)
            import traceback
            self._log(traceback.format_exc(), constants.LOG_LEVEL_DEBUG)
        finally:
            if add_to_top and hasattr(self.message_area_widget, 'set_loading_more_status'):
                self.message_area_widget.set_loading_more_status(False) # بازنشانی وضعیت بارگذاری


    async def _extract_chat_info_from_telethon_message(self, telethon_message_obj: telethon_types.Message) -> tuple[str, str]:
        chat_title_str, chat_type_str = "چت ناشناس", constants.CHAT_TYPE_UNKNOWN
        try:
            # .chat ممکن است None باشد اگر پیام از کانالی باشد که شما عضو آن نیستید (نادر برای NewMessage)
            # یا اگر از طریق get_history با offset_id و غیره واکشی شده باشد.
            # استفاده از get_chat() امن‌تر است.
            peer_entity = await telethon_message_obj.get_chat()
            if peer_entity:
                chat_title_str = getattr(peer_entity, 'title', None) or \
                                 (f"{getattr(peer_entity, 'first_name', '')} {getattr(peer_entity, 'last_name', '')}".strip() \
                                  if isinstance(peer_entity, telethon_types.User) else "چت بدون عنوان")
                if not chat_title_str: chat_title_str = f"Chat ID {peer_entity.id}"


                if isinstance(peer_entity, telethon_types.User):
                    chat_type_str = constants.CHAT_TYPE_USER
                    if getattr(peer_entity, 'bot', False): chat_type_str = constants.CHAT_TYPE_BOT
                elif isinstance(peer_entity, telethon_types.Chat): # گروه‌های قدیمی
                    chat_type_str = constants.CHAT_TYPE_GROUP
                elif isinstance(peer_entity, telethon_types.Channel): # سوپرگروه‌ها و کانال‌ها
                    chat_type_str = constants.CHAT_TYPE_CHANNEL if getattr(peer_entity, 'broadcast', False) else constants.CHAT_TYPE_SUPERGROUP
        except AttributeError: # اگر .chat وجود نداشت یا get_chat() خطا داد
             self._log(f"عدم توانایی در دریافت اطلاعات چت از پیام {telethon_message_obj.id} از طریق get_chat(). استفاده از chat_id", constants.LOG_LEVEL_WARN)
             chat_title_str = f"Chat ID {telethon_message_obj.chat_id}" # fallback
             # نوع چت را نمی‌توان به راحتی حدس زد، پس UNKNOWN باقی می‌ماند
        except Exception as e:
            self._log(f"خطا در استخراج اطلاعات چت از پیام {telethon_message_obj.id}: {type(e).__name__} - {e}", constants.LOG_LEVEL_WARN)
        return chat_title_str, chat_type_str


    async def _extract_sender_name_from_telethon_message(self, telethon_message_obj: telethon_types.Message, default_chat_title: str, chat_type:str) -> str:
        sender_name_str = "فرستنده ناشناس"
        try:
            sender_entity = await telethon_message_obj.get_sender() # این ممکن است None برگرداند
            if sender_entity:
                if isinstance(sender_entity, telethon_types.User):
                    name = getattr(sender_entity, 'first_name', '')
                    last_name = getattr(sender_entity, 'last_name', '')
                    if last_name: name = f"{name} {last_name}".strip()
                    if not name.strip(): name = getattr(sender_entity, 'username', None)
                    if not name: name = f"User ID: {sender_entity.id}"
                    sender_name_str = name
                elif isinstance(sender_entity, (telethon_types.Chat, telethon_types.Channel)): # پیام از طرف خود چت/کانال (مثلاً در کانال‌ها)
                    sender_name_str = getattr(sender_entity, 'title', f"Entity ID: {sender_entity.id}")
            # اگر get_sender() نتیجه‌ای نداشت (مثلاً برای پیام‌های سرویس یا کانال‌های ناشناس)
            elif telethon_message_obj.post_author: # برای پیام‌های کانال که نویسنده پست مشخص است
                sender_name_str = telethon_message_obj.post_author
            elif chat_type == constants.CHAT_TYPE_CHANNEL and telethon_message_obj.fwd_from is None: # اگر پیام در کانال است و فوروارد نشده، فرستنده خود کانال است
                sender_name_str = default_chat_title # استفاده از عنوان چت پیش‌فرض (که باید عنوان کانال باشد)
            elif telethon_message_obj.sender_id: # به عنوان آخرین fallback، از sender_id استفاده کن
                sender_name_str = f"Sender ID: {telethon_message_obj.sender_id}"
        except Exception as e:
            self._log(f"خطا در استخراج نام فرستنده برای پیام {telethon_message_obj.id}: {type(e).__name__} - {e}", constants.LOG_LEVEL_WARN)
        return sender_name_str
        
    @pyqtSlot(dict) # اطمینان از اینکه به عنوان اسلات شناخته می‌شود
    def _process_telethon_new_message_wrapper(self, msg_payload: dict):
        # این متد برای اجرای _process_telethon_new_message آسنکرون از یک سیگنال همزمان استفاده می‌شود
        if self.telegram_manager and self.telegram_manager.is_connected(): # فقط اگر تلگرام متصل است پردازش کن
            asyncio.create_task(self._process_telethon_new_message(msg_payload))
        else:
            self._log(f"تلگرام متصل نیست، پردازش پیام جدید {msg_payload.get('gumid')} نادیده گرفته شد.", constants.LOG_LEVEL_WARN)


    async def _process_telethon_new_message(self, msg_payload: dict):
        """
        Processes a new or updated Telethon message object.
        Handles message saving to DB, UI updates, and determines if the message
        should be sent for translation (with emoji-only bypass for incoming).
        """
        gumid = msg_payload.get("gumid")
        chat_id_of_message_str = str(msg_payload.get("chat_id")) # Ensure chat_id is string

        if not gumid or not chat_id_of_message_str:
            self._log(f"Received Telegram message is missing GUMID or chat_id: {constants.LOG_LEVEL_ERROR}")
            return

        is_from_history_fetch = msg_payload.get("_processed_for_history", False)
        log_msg_prefix = f"[MsgProc GUMID:{gumid}]"
        self._log(f"{log_msg_prefix} Processing started. Chat: {chat_id_of_message_str}. Media: {'Yes' if msg_payload.get('has_media_to_download') else 'No'}. From history: {'Yes' if is_from_history_fetch else 'No (Live)'}.", constants.LOG_LEVEL_DEBUG)

        # Download media if present
        telethon_msg_obj = msg_payload.get("telethon_message_object")
        if msg_payload.get("has_media_to_download") and telethon_msg_obj:
            await self._download_and_prepare_media(telethon_msg_obj, msg_payload)
            # After this call, 'telethon_message_object' should be removed from the original msg_payload.

        # Check for existing message in DB to preserve existing translation
        existing_db_message = self.db_manager.get_message_data_by_gumid(gumid) if self.db_manager else None
        if existing_db_message and existing_db_message.get("translated_message"):
            msg_payload["translated_message"] = existing_db_message.get("translated_message")
            msg_payload["translation_timestamp"] = existing_db_message.get("translation_timestamp")
            self._log(f"{log_msg_prefix} Message already exists in DB with translation. Using DB translation.", constants.LOG_LEVEL_DEBUG)
        elif is_from_history_fetch and not existing_db_message:
             # For history messages without existing translation in DB, ensure fields are None
             msg_payload["translated_message"] = None
             msg_payload["translation_timestamp"] = None

        # --- Logic to update unread count and save message in DB ---
        is_incoming = msg_payload.get("direction", "").startswith("incoming")
        chat_type = msg_payload.get("chat_type", constants.CHAT_TYPE_UNKNOWN)
        message_text = msg_payload.get("message_text", "") # Get text to use for logic

        if self.db_manager:
            # Save message in database
            self.db_manager.upsert_message_data(msg_payload)
            self._log(f"{log_msg_prefix} Message data saved/updated in database.", constants.LOG_LEVEL_DB_ACTION)

            # If it's an incoming live message (not from history) and the chat is not active, increment unread count in DB
            if is_incoming and not is_from_history_fetch and chat_id_of_message_str != self.current_selected_chat_id:
                if hasattr(self.db_manager, 'increment_chat_unread_count') and callable(self.db_manager.increment_chat_unread_count):
                    # Just increment the count in DB
                    self.db_manager.increment_chat_unread_count(chat_id_of_message_str)
                    self._log(f"{log_msg_prefix} New incoming message for inactive chat. Incrementing DB unread count.", constants.LOG_LEVEL_DB_ACTION)
                else:
                    self._log(f"{log_msg_prefix} Error: DatabaseManager lacks increment_chat_unread_count method for new incoming message.", constants.LOG_LEVEL_ERROR)

            # Update chat information in database (last message, timestamp, and preview)
            last_preview = message_text if message_text else "[پیام بدون متن]" # Use message_text for preview
            if not last_preview or not last_preview.strip(): # Handle media messages as well if message_text is empty
                m_type = msg_payload.get("media_type")
                if m_type == constants.MEDIA_TYPE_PHOTO: last_preview = "[عکس]"
                elif m_type == constants.MEDIA_TYPE_VIDEO: last_preview = "[ویدیو]"
                elif m_type == constants.MEDIA_TYPE_STICKER: last_preview = "[استیکر]"
                elif m_type == constants.MEDIA_TYPE_ANIMATION: last_preview = "[انیمیشن]"
                elif m_type == constants.MEDIA_TYPE_AUDIO: last_preview = "[فایل صوتی]"
                elif m_type == constants.MEDIA_TYPE_FILE: last_preview = "[فایل]"
                else: last_preview = "[پیام بدون متن یا مدیای ناشناس]" # Fallback if no text and no known media type


            ts_str = msg_payload.get("timestamp")
            ts_int = int(datetime.datetime.fromisoformat(ts_str.replace("Z", "+00:00")).timestamp()) if ts_str else int(datetime.datetime.now(datetime.timezone.utc).timestamp())

            chat_info_from_db_before_update = self.db_manager.get_chat_info(chat_id_of_message_str) if self.db_manager else {}
            photo_path_for_chat = chat_info_from_db_before_update.get('profile_photo_local_path') if chat_info_from_db_before_update else None

            if self.db_manager:
                # Update chat information in DB (only if message is newer)
                # unread_count is not passed here as it's managed by increment_chat_unread_count.
                self.db_manager.upsert_chat_info(
                    chat_id=chat_id_of_message_str,
                    title=msg_payload.get("chat_title", "چت ناشناس"),
                    chat_type=msg_payload.get("chat_type", constants.CHAT_TYPE_UNKNOWN),
                    last_interaction_timestamp=ts_int,
                    last_message_preview=last_preview[:70],
                    profile_photo_local_path=photo_path_for_chat,
                )


            # --- After saving message and updating chat in DB, read the full, updated chat info ---
            updated_chat_data = self.db_manager.get_chat_info(chat_id_of_message_str) if self.db_manager else None

            # --- Call the new method in ChatSidebarWidget to fully update the item ---
            if updated_chat_data and hasattr(self, 'chat_sidebar_widget') and hasattr(self.chat_sidebar_widget, 'update_chat_item_full'):
                 self._log(f"{log_msg_prefix} Updating chat item in sidebar UI with full info.", constants.LOG_LEVEL_UI)
                 self.chat_sidebar_widget.update_chat_item_full(updated_chat_data)
            elif not updated_chat_data:
                 self._log(f"{log_msg_prefix} Warning: Updated chat info {chat_id_of_message_str} not found in DB for sidebar update.", constants.LOG_LEVEL_WARN)
            else:
                 self._log(f"{log_msg_prefix} Error: ChatSidebarWidget or its update_chat_item_full method is not available for sidebar update.", constants.LOG_LEVEL_ERROR)
            # -----------------------------------------------------------------------

            self._log(f"{log_msg_prefix} Message processing completed up to chat/DB updates.", constants.LOG_LEVEL_DEBUG)

        # Display message in UI if the relevant chat is active
        if chat_id_of_message_str == self.current_selected_chat_id:
            self._log(f"{log_msg_prefix} Message received for active chat. Displaying in UI...", constants.LOG_LEVEL_UI)
            # Fetch from DB again to get the latest state including potential existing translation/timestamp
            final_msg_data_for_ui = self.db_manager.get_message_data_by_gumid(gumid) if self.db_manager else msg_payload
            if not final_msg_data_for_ui: final_msg_data_for_ui = msg_payload

            add_to_top_flag_ui = msg_payload.get("_add_to_top_ui", False)
            if hasattr(self, 'message_area_widget'):
                self.message_area_widget.add_or_update_message(final_msg_data_for_ui, add_to_top=add_to_top_flag_ui)
                self._log(f"{log_msg_prefix} Message displayed/updated in MessageAreaWidget.", constants.LOG_LEVEL_DEBUG_UI)


        # --- Check for incoming emoji-only message to bypass translation ---
        # Use the message_text variable populated earlier
        # Ensure is_emoji_only check handles potential None or empty string input gracefully
        is_only_emojis_check_result = utils.is_emoji_only(message_text) if message_text else False # Added check if message_text is not empty
        self._log(f"{log_msg_prefix} Check for incoming emoji-only bypass. Message text (starts): '{message_text[:50]}...'. is_emoji_only result: {is_only_emojis_check_result}", constants.LOG_LEVEL_DEBUG)


        if is_incoming and not is_from_history_fetch and is_only_emojis_check_result:
            self._log(f"{log_msg_prefix} Incoming message is emoji-only. Bypassing translation queue.", constants.LOG_LEVEL_INFO)
            # Update DB to mark as 'translated' (by setting translated_message to original text)
            # This happens even if the chat is not active, so the status is correct when selected later.
            if self.db_manager:
                latest_msg_data = self.db_manager.get_message_data_by_gumid(gumid)
                if latest_msg_data:
                    latest_msg_data["translated_message"] = message_text # Mark as 'translated' with original emojis
                    latest_msg_data["translation_timestamp"] = datetime.datetime.now(datetime.timezone.utc).isoformat() # Set translation timestamp
                    self.db_manager.upsert_message_data(latest_msg_data)
                    self._log(f"{log_msg_prefix} DB updated for emoji-only incoming message bypass.", constants.LOG_LEVEL_DB_ACTION)
                else:
                     self._log(f"{log_msg_prefix} Error: Could not retrieve latest message data from DB for emoji-only bypass update.", constants.LOG_LEVEL_ERROR)


            # Update UI if chat is active (remove any 'translating' indicator that might have been set initially)
            if chat_id_of_message_str == self.current_selected_chat_id and hasattr(self, 'message_area_widget') and hasattr(self.message_area_widget, 'update_message_translation_in_ui'):
                 # Set the translation text in UI to empty to remove 'translating...' status.
                 # The original message (emoji-only) is already shown by add_or_update_message.
                 self.message_area_widget.update_message_translation_in_ui(gumid, "")
                 self._log(f"{log_msg_prefix} UI translation status cleared for emoji-only incoming message in active chat.", constants.LOG_LEVEL_DEBUG_UI)

            return # Stop processing this message further

        # --- Original logic for sending to automatic translation queue (Consolidated) ---
        # This block is reached if the message is NOT an incoming emoji-only message
        else:
            text_to_translate_check = message_text # Use the variable populated earlier

            # Re-check translation status in DB after initial save and potential bypass update
            is_already_translated_in_db = bool(self.db_manager.get_message_data_by_gumid(gumid).get("translated_message")) if self.db_manager and self.db_manager.get_message_data_by_gumid(gumid) else bool(msg_payload.get("translated_message"))

            is_user_or_bot_chat = (chat_type == constants.CHAT_TYPE_USER or chat_type == constants.CHAT_TYPE_BOT)

            # *********************************************************************************
            # **کدهای لاگ جدید برای اشکال‌زدایی شرط ارسال به مترجم**
            # *********************************************************************************
            self._log(f"{log_msg_prefix} Checking criteria for sending to translator:", constants.LOG_LEVEL_DEBUG)
            self._log(f"{log_msg_prefix}   is_incoming: {is_incoming}", constants.LOG_LEVEL_DEBUG)
            self._log(f"{log_msg_prefix}   not is_from_history_fetch: {not is_from_history_fetch}", constants.LOG_LEVEL_DEBUG)
            self._log(f"{log_msg_prefix}   text_to_translate_check: '{text_to_translate_check[:50]}...' (Is True: {bool(text_to_translate_check)})", constants.LOG_LEVEL_DEBUG) # Check boolean value of text
            self._log(f"{log_msg_prefix}   not is_already_translated_in_db: {not is_already_translated_in_db}", constants.LOG_LEVEL_DEBUG)
            self._log(f"{log_msg_prefix}   is_user_or_bot_chat: {is_user_or_bot_chat}", constants.LOG_LEVEL_DEBUG)

            translation_condition_met = (
                is_incoming and
                not is_from_history_fetch and
                bool(text_to_translate_check) and # Explicitly check if text is not empty/None
                not is_already_translated_in_db and
                is_user_or_bot_chat
            )
            self._log(f"{log_msg_prefix} Final translation_condition_met: {translation_condition_met}", constants.LOG_LEVEL_DEBUG)
            # *********************************************************************************

            # This is the consolidated condition that decides if it *should* go to the translator
            # Conditions: Incoming, Not from history, has text, not already translated, is user/bot chat.
            if translation_condition_met:
                self._log(f"{log_msg_prefix} Incoming message meets criteria for automatic translation. Adding to queue (High Priority).", constants.LOG_LEVEL_ACTION)
                # ... prepare payload and add to queue ...
                payload_for_th = {
                    'gumid': gumid,
                    # Send the full original text including emojis to TH; Node.js/utils will handle stripping for translation
                    'message_text_for_translator': f"{constants.TRANSLATOR_INCOMING_PREFIX}{text_to_translate_check}", # Send the potentially full text
                    'raw_original_text_with_all_emojis': text_to_translate_check, # Ensure raw original text is sent for later reconstruction
                    'source_lang': msg_payload.get('source_lang'), # source_lang might be populated by TH or utils later
                    'target_lang': self.config_manager.get_setting('Translation', 'target_language_incoming', fallback_value='fa', type_hint=str),
                    'original_message_payload': msg_payload.copy() # Keep a copy of the original payload state
                }
                # Remove telethon_message_object from original_message_payload before sending to TH
                if 'telethon_message_object' in payload_for_th['original_message_payload']:
                     del payload_for_th['original_message_payload']['telethon_message_object']
                     self._log(f"{log_msg_prefix} telethon_message_object removed from translation payload.", constants.LOG_LEVEL_DEBUG)


                if self.translation_handler:
                    self.translation_handler.add_item_to_queue(gumid, payload_for_th, TranslationHandler.PATH_KEY_INCOMING_HIGH)
                    self._log(f"{log_msg_prefix} Message added to translation queue.", constants.LOG_LEVEL_ACTION)
                    # Update UI *only if chat is active* to show "Translating..." status
                    if chat_id_of_message_str == self.current_selected_chat_id and hasattr(self, 'message_area_widget') and hasattr(self.message_area_widget, 'update_message_translation_in_ui'):
                         self.message_area_widget.update_message_translation_in_ui(gumid, "[در حال ترجمه...]") # Set status to translating
                         self._log(f"{log_msg_prefix} UI translation status set to 'translating' for active chat.", constants.LOG_LEVEL_DEBUG_UI)
                elif not self.translation_handler:
                    self._log(f"{log_msg_prefix} Error: TranslationHandler is not available to send incoming message for translation.", constants.LOG_LEVEL_ERROR)
                    # Update UI with error status if TH is not available
                    if chat_id_of_message_str == self.current_selected_chat_id and hasattr(self, 'message_area_widget') and hasattr(self.message_area_widget, 'update_message_translation_in_ui'):
                         self.message_area_widget.update_message_translation_in_ui(gumid, "[خطا: مترجم آفلاین]")
                         self._log(f"{log_msg_prefix} UI translation status set to 'translator offline' for active chat.", constants.LOG_LEVEL_DEBUG_UI)


            else: # This else corresponds to the translation_condition_met if
                 self._log(f"{log_msg_prefix} Incoming message does not meet criteria for automatic translation.", constants.LOG_LEVEL_DEBUG)
                 # If the message doesn't meet criteria (e.g., no text, already translated, etc.),
                 # ensure the UI doesn't show a 'translating...' status that might have been set earlier
                 # during message creation.
                 if chat_id_of_message_str == self.current_selected_chat_id and hasattr(self, 'message_area_widget') and hasattr(self.message_area_widget, 'update_message_translation_in_ui'):
                      # Check if it was previously marked as translating and clear it.
                      current_ui_translation_text = self.message_area_widget.get_message_translation_text(gumid) if hasattr(self.message_area_widget, 'get_message_translation_text') else None
                      if current_ui_translation_text in ["[در حال ترجمه...]", "[درحال ارسال به صف ترجمه...]"]: # Only clear if it has these specific statuses
                           self.message_area_widget.update_message_translation_in_ui(gumid, "")
                           self._log(f"{log_msg_prefix} UI translation status cleared for incoming message not sent to queue.", constants.LOG_LEVEL_DEBUG_UI)


        # --- End of automatic translation queue logic ------

    # متد _prepare_and_send_to_translation_queue (بدون تغییر اساسی در اینجا، منطق اصلی در TranslationHandler است)
    def _prepare_and_send_to_translation_queue(self, message_data_main_app: dict, original_text_for_user: str, direction_key: str):
        """
        پیام اصلی را برای ارسال به صف ترجمه آماده می‌کند یا آن را از مسیر ترجمه دور می‌زند
        اگر شرایط خاصی (مانند فقط ایموجی بودن پیام خروجی) برقرار باشد.
        """
        gumid = message_data_main_app.get("gumid")
        if not gumid:
            self._log(f"خطا: GUMID برای ارسال به صف ترجمه نیست: {message_data_main_app}", constants.LOG_LEVEL_ERROR)
            return

        # بررسی اولیه برای پیام‌های خالی یا فقط شامل فضای خالی (منطق موجود قبلی)
        # این بررسی قبل از منطق جدید دور زدن ایموجی قرار می‌گیرد.
        if not original_text_for_user or not original_text_for_user.strip():
            self._log(f"پیام {gumid} (مسیر: {direction_key}) متنی برای ترجمه یا ارسال ندارد (خالی یا فقط فضای خالی).", constants.LOG_LEVEL_DEBUG)
            # مدیریت پیام‌های خروجی محلی خالی یا فقط فضای خالی (منطق موجود)
            if direction_key == "USER_OUTGOING" and gumid.startswith("pyqt_local_"):
                # حذف پیام موقت خالی یا فقط فضای خالی از UI و DB
                if hasattr(self, 'message_area_widget'):
                    self.message_area_widget.remove_message_by_gumid(gumid)
                if self.db_manager:
                    # فرض می‌کنیم DatabaseManager متد delete_message_by_gumid را دارد
                    if hasattr(self.db_manager, 'delete_message_by_gumid') and callable(self.db_manager.delete_message_by_gumid):
                         self.db_manager.delete_message_by_gumid(gumid)
                    else:
                         self._log(f"خطا: DatabaseManager فاقد متد delete_message_by_gumid برای حذف پیام {gumid} است.", constants.LOG_LEVEL_ERROR)
            return # خروج از متد چون پیامی برای پردازش بیشتر نیست

        # --- منطق جدید دور زدن مترجم برای پیام‌های خروجی فقط شامل ایموجی ---
        # بررسی می‌کنیم که آیا پیام از نوع خروجی کاربر است و آیا فقط شامل ایموجی‌ها است یا خیر.
        if direction_key == "USER_OUTGOING" and utils.is_emoji_only(original_text_for_user):
            self._log(f"پیام خروجی GUMID {gumid} فقط شامل ایموجی است. دور زدن سرویس ترجمه.", constants.LOG_LEVEL_INFO)

            # آماده‌سازی داده‌ها برای شبیه‌سازی یک نتیجه "ترجمه کامل" در مسیر دور زدن.
            # این ساختار داده شبیه به چیزی است که متد _handle_translation_completed_new_logic از TranslationHandler دریافت می‌کند.
            completed_data_bypass_emoji_only = message_data_main_app.copy()
            # در این حالت دور زدن، متن "ترجمه شده" همان متن اصلی ایموجی است.
            # همچنین یک وضعیت ویژه اضافه می‌کنیم تا هندلر تکمیل بداند این پیام از مسیر دور زدن آمده است.
            completed_data_bypass_emoji_only.update({
                "original_message": original_text_for_user, # اطمینان از وجود متن اصلی (توسط هندلر تکمیل استفاده می‌شود)
                "translated_message": original_text_for_user, # در این حالت دور زدن، نتیجه "ترجمه" همان متن اصلی ایموجی است
                "status": "emoji_only_bypass", # وضعیت ویژه برای شناسایی این مسیر در هندلر تکمیل
                # گنجاندن payload پیام اصلی برای فراهم کردن زمینه در متد _handle_translation_completed_new_logic
                # این کار برای دسترسی به سایر جزئیات پیام اصلی در هندلر تکمیل مفید است.
                'original_message_payload': message_data_main_app.copy()
            })

            # مستقیماً هندلر تکمیل ترجمه را با داده‌های آماده شده مسیر دور زدن فراخوانی می‌کنیم.
            # این باعث می‌شود پیام از صف TranslationHandler و سرویس Node.js به طور کامل رد شود.
            self._handle_translation_completed_new_logic(completed_data_bypass_emoji_only)

            # پس از رسیدگی به پیام از طریق مسیر دور زدن، از این متد خارج می‌شویم.
            return
        # --- پایان منطق جدید دور زدن مترجم برای پیام‌های خروجی فقط شامل ایموجی ---

        # --- منطق موجود برای پیام‌هایی که فقط ایموجی نیستند یا از نوع خروجی نیستند ---
        # این بلوک 'else' شامل تمام کدهای اصلی متد _prepare_and_send_to_translation_queue است
        # که بعد از بررسی اولیه پیام‌های خالی یا فقط فضای خالی می‌آمد.
        # این کد اکنون تنها در صورتی اجرا می‌شود که شرط دور زدن ایموجی‌ها False باشد.
        else:
            # بررسی وجود TranslationHandler (این بررسی در کد اصلی قبل از منطق دور زدن ایموجی‌ها بود)
            if not self.translation_handler or not hasattr(self.translation_handler, 'add_item_to_queue'):
                self._log(f"خطا: TranslationHandler برای GUMID {gumid} موجود نیست یا معتبر نیست. پیام برای ترجمه ارسال نمی‌شود.", constants.LOG_LEVEL_ERROR)
                # مدیریت خطاها اگر TranslationHandler در دسترس نیست (منطق موجود)
                if gumid.startswith("pyqt_local_") and direction_key == "USER_OUTGOING":
                    self._handle_send_failed_due_to_internal_error(gumid, "سرویس ترجمه در دسترس نیست.")
                elif self.current_selected_chat_id == message_data_main_app.get("chat_id"):
                    if hasattr(self, 'message_area_widget') and hasattr(self.message_area_widget, 'update_message_translation_in_ui'):
                        self.message_area_widget.update_message_translation_in_ui(gumid, "[خطا: سرویس ترجمه آفلاین]")
                return # خروج از متد اگر TranslationHandler در دسترس نیست

            # تعیین مسیر اولویت، پیشوند متن، و زبان مقصد بر اساس direction_key
            # این منطق در کد اصلی در میانه متد بود و برای پیام‌هایی که از مسیر دور زدن عبور نمی‌کنند، باقی می‌ماند.
            priority_path_key_for_th, text_prefix_for_th, target_lang_for_th = "", "", ""

            if direction_key == "USER_OUTGOING":
                # منطق موجود برای پیام‌های USER_OUTGOING که از مسیر دور زدن ایموجی عبور نکرده‌اند
                translate_outgoing_enabled_by_user = self.config_manager.get_translate_outgoing_enabled()
                self._log(f"وضعیت چک‌باکس ترجمه پیام‌های خروجی: {translate_outgoing_enabled_by_user} برای GUMID {gumid}", constants.LOG_LEVEL_DEBUG)
                # این بررسی برای 'not translate_outgoing_enabled_by_user' باقی می‌ماند.
                # این بخش، حالتی را مدیریت می‌کند که ترجمه پیام خروجی توسط تنظیمات کاربر غیرفعال شده باشد،
                # که حالتی متفاوت از دور زدن صرفاً به دلیل ایموجی بودن پیام است.
                if not translate_outgoing_enabled_by_user:
                    self._log(f"ترجمه پیام خروجی {gumid} توسط کاربر غیرفعال شده. ارسال متن اصلی.", constants.LOG_LEVEL_INFO)
                    # آماده‌سازی داده‌ها برای پردازش مستقیم اگر ترجمه توسط تنظیمات کاربر غیرفعال شده باشد (منطق موجود)
                    completed_data_no_trans = message_data_main_app.copy()
                    completed_data_no_trans.update({
                        "original_message": original_text_for_user,
                        "translated_message": original_text_for_user, # نتیجه "ترجمه" در این حالت همان متن اصلی است
                        "status": "translation_disabled_by_user", # وضعیت مشخص برای ترجمه غیرفعال شده توسط کاربر
                        'original_message_payload': message_data_main_app.copy()
                    })
                    self._handle_translation_completed_new_logic(completed_data_no_trans)
                    return # خروج از متد چون پیام به صورت مستقیم رسیدگی شد

                # اگر ترجمه خروجی توسط تنظیمات کاربر فعال باشد و پیام فقط ایموجی نبوده است
                priority_path_key_for_th = (TranslationHandler.PATH_KEY_OUTGOING_HIGH
                                            if len(original_text_for_user.splitlines()) <= constants.OUTGOING_MESSAGE_HIGH_PRIORITY_MAX_LINES
                                            else TranslationHandler.PATH_KEY_OUTGOING_LOW)
                text_prefix_for_th = constants.TRANSLATOR_OUTGOING_PREFIX
                target_lang_for_th = self.config_manager.get_target_lang_for_outgoing(
                    "zh" if self.translation_engine == "local" else "en"
                )

            elif direction_key == "INCOMING_LIVE_ACTIVE_CHAT":
                 # منطق برای پیام‌های ورودی زنده در چت فعال
                priority_path_key_for_th = TranslationHandler.PATH_KEY_INCOMING_HIGH
                text_prefix_for_th = constants.TRANSLATOR_INCOMING_PREFIX
                target_lang_for_th = self.config_manager.get_setting('Translation', 'target_language_incoming', fallback_value='fa', type_hint=str)

            elif direction_key == "INCOMING_BULK_TRANSLATE":
                # منطق برای ترجمه گروهی پیام‌های ورودی
                priority_path_key_for_th = TranslationHandler.PATH_KEY_INCOMING_LOW
                text_prefix_for_th = constants.TRANSLATOR_INCOMING_PREFIX
                target_lang_for_th = self.config_manager.get_setting('Translation', 'target_language_incoming', fallback_value='fa', type_hint=str)
            else:
                # مدیریت direction_key نامعتبر (منطق موجود)
                self._log(f"خطا: direction_key نامعتبر '{direction_key}' برای GUMID {gumid}. پیام برای ترجمه ارسال نشد.", constants.LOG_LEVEL_ERROR)
                return # خروج از متد برای direction_key نامعتبر


            # بررسی اینکه آیا یک مسیر اولویت معتبر تعیین شده است
            if not priority_path_key_for_th:
                 self._log(f"خطا: مسیر اولویت برای GUMID {gumid} تعیین نشد (direction_key: {direction_key}). پیام برای ترجمه ارسال نشد.", constants.LOG_LEVEL_ERROR)
                 # مدیریت خطا اگر مسیر اولویت قابل تعیین نبود (منطق موجود)
                 if gumid.startswith("pyqt_local_") and direction_key == "USER_OUTGOING":
                     self._handle_send_failed_due_to_internal_error(gumid, "خطای داخلی: مسیر ترجمه نامشخص")
                 return # خروج از متد اگر مسیر اولویت تعیین نشد


            # آماده‌سازی داده‌ها برای صف TranslationHandler (منطق موجود)
            # این payload ساختار یافته‌ای برای ورودی سرویس ترجمه Node.js است.
            msg_txt_for_th_proc = f"{text_prefix_for_th}{original_text_for_user}"
            data_for_th_q = {
                'message_text_for_translator': msg_txt_for_th_proc, # متنی با پیشوند و ایموجی‌ها برای پردازش توسط مترجم
                'raw_original_text_with_all_emojis': original_text_for_user, # متن اصلی خام برای استفاده‌های بعدی
                'gumid': gumid, # GUMID پیام
                'source_lang': message_data_main_app.get('source_lang'), # زبان مبدأ (اگر مشخص است)
                'target_lang': target_lang_for_th, # زبان مقصد برای ترجمه
                'original_message_payload': message_data_main_app.copy() # ارسال کپی از داده‌های پیام اصلی برای زمینه در هندلر تکمیل
            }

            # نمایش وضعیت اولیه در UI برای پیام‌هایی که به صف مترجم می‌روند (منطق موجود)
            status_display_text = "[در حال آماده‌سازی برای ارسال به مترجم...]" if direction_key == "USER_OUTGOING" else "[ارسال برای ترجمه...]"
            if self.current_selected_chat_id == message_data_main_app.get("chat_id") and \
               hasattr(self, 'message_area_widget') and hasattr(self.message_area_widget, 'update_message_translation_in_ui'):
                # از نمایش وضعیت برای ترجمه‌های گروهی ورودی که به صورت جداگانه مدیریت می‌شوند، خودداری کنید (منطق موجود)
                if direction_key != "INCOMING_BULK_TRANSLATE":
                    self.message_area_widget.update_message_translation_in_ui(gumid, status_display_text)

            # اضافه کردن آیتم به صف TranslationHandler (منطق موجود)
            # این فراخوانی، پیام را به صف داخلی TranslationHandler اضافه می‌کند که مسئول ارتباط با سرویس Node.js است.
            self.translation_handler.add_item_to_queue(gumid, data_for_th_q, priority_path_key_for_th)
            self._log(f"پیام {gumid} به صف TranslationHandler (مسیر: '{priority_path_key_for_th}') ارسال شد. متن پیشونددار: '{msg_txt_for_th_proc[:70]}...'", constants.LOG_LEVEL_QUEUE)



    # متد _handle_send_user_message_from_pyqt (بدون تغییر اساسی)
    @pyqtSlot(str)
    def _handle_send_user_message_from_pyqt(self, user_text: str):
        if not self.current_selected_chat_id:
            QMessageBox.warning(self, "چت انتخاب نشده", "برای ارسال پیام، ابتدا یک چت را از لیست انتخاب کنید."); self.input_area_widget.clear_input(); return
        if not (self.telegram_manager and self.telegram_manager.is_connected()):
            QMessageBox.warning(self, "تلگرام متصل نیست", "برای ارسال پیام، ابتدا به حساب تلگرام خود متصل شوید."); self.input_area_widget.clear_input(); return
        if not user_text or not user_text.strip():
            self._log("کاربر تلاش برای ارسال پیام خالی کرد، نادیده گرفته شد.", constants.LOG_LEVEL_INFO); self.input_area_widget.clear_input(); return

        self._log(f"کاربر درخواست ارسال پیام: '{user_text}' به چت '{self.current_selected_chat_title}' (ID: {self.current_selected_chat_id}) را دارد.", constants.LOG_LEVEL_INFO)
        local_gumid = f"pyqt_local_{uuid.uuid4().hex[:12]}" # شناسه یکتای محلی برای پیام ارسالی
        
        # ساخت دیکشنری داده‌های پیام برای ذخیره در DB و نمایش اولیه در UI
        msg_data_for_ui_and_db = {
            "gumid": local_gumid,
            "chat_id": self.current_selected_chat_id,
            "chat_title": self.current_selected_chat_title, # برای سازگاری، اگرچه chat_id کلید اصلی است
            "sender": "me_pyqt", # نشانگر اینکه پیام از این کلاینت است
            "message_text": user_text, # متن اصلی کاربر
            "original_message": user_text, # متن اصلی خام هم همین است
            "translated_message": None, # ترجمه هنوز انجام نشده
            "direction": "outgoing_from_pyqt", # جهت پیام برای پردازش‌های بعدی
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "source_lang": self.config_manager.get_setting('General', 'assumed_input_language', fallback_value='fa', type_hint=str), # زبان فرضی کاربر
            "target_lang": None, # زبان مقصد پس از ترجمه مشخص می‌شود (یا اگر ترجمه نشود)
            "translation_timestamp": None,
            "telegram_message_id": None, # پس از ارسال موفق به تلگرام پر می‌شود
            "media_local_path": None, "media_type": None, "thumbnail_local_path": None # پیام متنی مدیا ندارد
        }
        
        if self.db_manager: # ذخیره اولیه پیام در دیتابیس
            self.db_manager.upsert_message_data(msg_data_for_ui_and_db)
        
        if hasattr(self, 'message_area_widget'): # نمایش پیام در UI
            self.message_area_widget.add_or_update_message(msg_data_for_ui_and_db) # به پایین اضافه می‌شود
        
        if hasattr(self, 'input_area_widget'): # پاک کردن فیلد ورودی
            self.input_area_widget.clear_input()
        
        # ارسال پیام به صف ترجمه (یا برای ارسال مستقیم اگر ترجمه خروجی غیرفعال است)
        self._prepare_and_send_to_translation_queue(msg_data_for_ui_and_db.copy(), user_text, "USER_OUTGOING")


    @pyqtSlot(dict)
    def _handle_translation_completed_new_logic(self, completed_msg_data_from_th: dict):
        """
        Handles the result of a translation process completed by the TranslationHandler.
        This method processes the translated/status data, updates the database,
        updates the UI, and sends the final message (for outgoing messages) to Telegram.
        """
        gumid = completed_msg_data_from_th.get("gumid")
        # This raw_original_text_from_user should be the original user text with all its emojis,
        # which came from Node.js (from your raw_original_text_with_all_emojis field) under the name original_text.
        raw_original_text_from_user = completed_msg_data_from_th.get("original_message")
        # This response_from_node is the received response from Node.js.
        # It can be the pure translation or a Node.js error message (e.g., regarding timeout).
        response_from_node = completed_msg_data_from_th.get("translated_message")
        status_from_handler = completed_msg_data_from_th.get("status", "unknown_status_from_th") # Status from the Python TranslationHandler

        if not gumid:
            self._log("Error: Completed translation data from TH is missing GUMID.", constants.LOG_LEVEL_ERROR)
            return

        self._log(f"[HandleComplete GUMID:{gumid}] Processing result from TH with status '{status_from_handler}'. "
                  f"Original user text (from Node): '{raw_original_text_from_user}'. "
                  f"Response from Node: '{response_from_node}'", constants.LOG_LEVEL_DEBUG)

        original_payload_for_context = completed_msg_data_from_th.get('original_message_payload')
        if not original_payload_for_context: # Try reading from database if not in payload
            if self.db_manager:
                original_payload_for_context = self.db_manager.get_message_data_by_gumid(gumid)

        if not original_payload_for_context:
            self._log(f"[HandleComplete GUMID:{gumid}] Error: Original message data (payload) for context not found. Processing stopped.", constants.LOG_LEVEL_ERROR)
            # Handle bulk translation queue in case of error
            if gumid in self.current_bulk_translation_gumids: self.current_bulk_translation_gumids.remove(gumid)
            if not self.current_bulk_translation_gumids and self._bulk_translation_in_progress: self._set_bulk_translation_in_progress(False)
            return

        direction = original_payload_for_context.get("direction", "unknown")
        chat_id_msg = str(original_payload_for_context.get("chat_id"))

        ui_translation_display_text = ""  # Text to display in the UI below the original message
        text_to_send_to_telegram_api = None  # Text to eventually send to the Telegram API

        # Check for specific error messages from Node.js related to Timeout or no response
        node_timeout_messages = [
            "[پاسخ جدید در مدت زمان مشخص دریافت نشد - ممکن است پاسخ قدیمی باشد]",
            "[پاسخ جدید در مدت زمان مشخص دریافت نشد]",
            "[پاسخی یافت نشد یا متن پاسخ خالی بود پس از انتظار]",
            "[پاسخ جدیدی دریافت نشد و هیچ پاسخی در صفحه موجود نیست]",
            "[خطای داخلی: پاسخ جدید تشخیص داده شد ولی متنی استخراج نشد]"
        ]
        is_node_timeout_or_no_response = any(msg in (response_from_node or "") for msg in node_timeout_messages)

        is_node_specific_error = str(response_from_node or "").startswith("[خطا در استخراج پاسخ:")


        if direction.startswith("incoming"):
            # For incoming messages, we display the Node.js response (translation or error/status from Node) in the UI
            if is_node_timeout_or_no_response:
                ui_translation_display_text = f"[مترجم پاسخی نداد: {response_from_node}]"
                self._log(f"[HandleComplete GUMID:{gumid}] Incoming message: Translator did not respond or response was invalid (Status from Node: {response_from_node}).", constants.LOG_LEVEL_WARN)
            elif is_node_specific_error:
                ui_translation_display_text = f"[خطای مترجم: {response_from_node}]"
                self._log(f"[HandleComplete GUMID:{gumid}] Incoming message: Specific error from translator (Node.js): {response_from_node}", constants.LOG_LEVEL_ERROR)
            elif status_from_handler == "success" and response_from_node:
                # We assume response_from_node is the cleaned translation (without prefix)
                ui_translation_display_text = response_from_node
            elif status_from_handler == "error": # General error from Python TranslationHandler
                error_msg_th = str(completed_msg_data_from_th.get("error", "Unknown Error"))[:70]
                ui_translation_display_text = f"[خطای سرویس ترجمه: {error_msg_th}]"
            else: # Other statuses or empty response from Node
                ui_translation_display_text = response_from_node if response_from_node else "[ترجمه دریافت نشد]"

        elif direction == "outgoing_from_pyqt":
            # --- Start of logic for Outgoing Messages ---

            # Check for the special 'emoji_only_bypass' status
            # This status indicates the message was determined to be emoji-only
            # BEFORE being sent to the translator, and the translator was bypassed.
            if status_from_handler == "emoji_only_bypass":
                self._log(f"[HandleComplete GUMID:{gumid}] Outgoing message: 'emoji_only_bypass' status detected. Sending original text directly to Telegram.", constants.LOG_LEVEL_INFO)

                # For emoji_only_bypass, the original message was determined to be only emojis,
                # and was not sent to the translator. We should send the original message
                # directly to Telegram.
                text_to_send_to_telegram_api = raw_original_text_from_user

                # Set a UI display text to indicate this bypass happened.
                # You can set this to the original text or a specific message.
                ui_translation_display_text = "[فقط ایموجی ارسال شد]" # Or raw_original_text_from_user

                # No 'return' here, allow the rest of the method (DB update, UI update, sending to Telegram) to proceed.

            # Check if the original user text is empty or only whitespace
            elif not raw_original_text_from_user or not raw_original_text_from_user.strip():
                self._log(f"[HandleComplete GUMID:{gumid}] Outgoing message: Original user text is empty. Nothing will be sent to Telegram.", constants.LOG_LEVEL_INFO)
                ui_translation_display_text = "[پیام اصلی خالی بود - ارسال نشد]"
                text_to_send_to_telegram_api = None

            # Handle Node.js timeout or no response for outgoing messages
            elif is_node_timeout_or_no_response:
                self._log(f"[HandleComplete GUMID:{gumid}] Outgoing message: Translator did not respond or response was invalid (Status from Node: {response_from_node}). Original message will NOT be sent to Telegram.", constants.LOG_LEVEL_WARN)
                ui_translation_display_text = f"[ترجمه ناموفق: {response_from_node}]" # Inform user in UI
                text_to_send_to_telegram_api = None # Original message is NOT sent

            # Handle specific Node.js errors for outgoing messages
            elif is_node_specific_error:
                self._log(f"[HandleComplete GUMID:{gumid}] Outgoing message: Specific error from translator (Node.js): {response_from_node}. Original message will NOT be sent to Telegram.", constants.LOG_LEVEL_ERROR)
                ui_translation_display_text = f"[ترجمه ناموفق: {response_from_node}]"
                text_to_send_to_telegram_api = None

            # Handle case where translation was disabled by the user
            elif status_from_handler == "translation_disabled_by_user":
                text_to_send_to_telegram_api = raw_original_text_from_user # Send the raw original user text
                ui_translation_display_text = "[ترجمه توسط کاربر غیرفعال]"

            # Handle cases where there was no translatable text after processing (e.g., only middle emojis)
            # or where the translation was successful but the response from Node was empty/whitespace
            elif status_from_handler == "no_text_to_translate_after_emoji_processing_ws" or \
                 (status_from_handler == "success" and not (response_from_node or "").strip()):
                # If the translator said there was no text to translate (e.g., it was only emojis or the original text
                # became empty after processing) OR if the translation was successful but the result from Node is empty.
                # In this case, we only send the leading and trailing emojis of the original user text.
                leading_emojis, core_text_after_internal_strip, trailing_emojis = utils.process_text_for_translation_state2(raw_original_text_from_user)

                # If the original text was only emojis (core_text_after_internal_strip is empty)
                # or if there was no text for translation (response_from_node is empty)
                # we only send the leading and trailing emojis.
                text_to_send_to_telegram_api = f"{leading_emojis}{trailing_emojis}".strip()

                if text_to_send_to_telegram_api: # If there was at least one emoji at the start or end
                    ui_translation_display_text = "[فقط ایموجی - بدون ترجمه متنی]" if not core_text_after_internal_strip.strip() else "[متن میانی برای ترجمه یافت نشد، فقط ایموجی‌های اطراف ارسال شد]"
                else: # If there were no leading or trailing emojis either (and core text was also empty)
                    ui_translation_display_text = "[پیام خالی یا فقط شامل ایموجی‌های میانی بود - چیزی ارسال نشد]"
                    text_to_send_to_telegram_api = None # Ensure nothing is sent

            # Handle successful translation with a non-empty response from Node
            elif status_from_handler == "success" and response_from_node and response_from_node.strip():
                pure_translation = response_from_node
                self._log(f"[OutgoingDebug GUMID:{gumid}] pure_translation: '{pure_translation}'", constants.LOG_LEVEL_DEBUG)

                # Re-process the original text to get leading/trailing emojis to add back to the translation
                leading_emojis, core_text_val, trailing_emojis = utils.process_text_for_translation_state2(raw_original_text_from_user)
                self._log(f"[OutgoingDebug GUMID:{gumid}] leading_emojis: '{leading_emojis}', core_text_val: '{core_text_val}', trailing_emojis: '{trailing_emojis}'", constants.LOG_LEVEL_DEBUG)

                text_to_send_to_telegram_api = f"{leading_emojis}{pure_translation}{trailing_emojis}".strip()
                self._log(f"[OutgoingDebug GUMID:{gumid}] text_to_send_to_telegram_api (intermediate): '{text_to_send_to_telegram_api}'", constants.LOG_LEVEL_DEBUG)

                # Display the pure translation in the UI (or you could display text_to_send_telegram_api)
                ui_translation_display_text = pure_translation

            # Handle other error statuses from Python TranslationHandler for outgoing messages
            else:
                error_msg_th = str(completed_msg_data_from_th.get("error", "Unknown Error in Translation Service"))[:70]
                ui_translation_display_text = f"[ترجمه ناموفق: {error_msg_th}]"
                text_to_send_to_telegram_api = None # Nothing is sent to Telegram

            # --- End of logic for Outgoing Messages ---

        else: # Other directions (unlikely but for completeness)
            ui_translation_display_text = response_from_node if response_from_node else "[پاسخ نامشخص]"
            self._log(f"[HandleComplete GUMID:{gumid}] Unknown or unhandled message direction: '{direction}'. Node response: '{response_from_node}'", constants.LOG_LEVEL_WARN)


        # --- Database Storage ---
        if self.db_manager:
            db_update_data = {
                "gumid": gumid,
                # original_message should be the original user text itself, coming from original_payload_for_context or raw_original_text_from_user
                "original_message": original_payload_for_context.get("message_text", raw_original_text_from_user),
                "translated_message": ui_translation_display_text if ui_translation_display_text is not None else "",
                "translation_timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat()
            }
            # Ensure all necessary fields for upsert come from original_payload_for_context
            full_message_data_for_db = original_payload_for_context.copy()
            full_message_data_for_db.update(db_update_data)
            self.db_manager.upsert_message_data(full_message_data_for_db)
            self._log(f"[HandleComplete GUMID:{gumid}] Message data (including UI translation/status) saved/updated in database. UI Text: '{ui_translation_display_text}'", constants.LOG_LEVEL_DB_ACTION)

        # --- Update UI ---
        if chat_id_msg == self.current_selected_chat_id and hasattr(self, 'message_area_widget') and hasattr(self.message_area_widget, 'update_message_translation_in_ui'):
            self.message_area_widget.update_message_translation_in_ui(gumid, ui_translation_display_text if ui_translation_display_text is not None else "")
            self._log(f"[HandleComplete GUMID:{gumid}] UI updated for message in active chat.", constants.LOG_LEVEL_DEBUG_UI)

        # --- Send message to Telegram (only for outgoing messages and if there's text to send) ---
        if direction == "outgoing_from_pyqt":
            if text_to_send_to_telegram_api and text_to_send_to_telegram_api.strip():
                self._log(f"[HandleComplete GUMID:{gumid}] Sending to Telegram API: '{text_to_send_to_telegram_api[:70]}...'", constants.LOG_LEVEL_TELEGRAM_ACTION)
                # Assuming _send_message_via_telethon is an async method
                asyncio.create_task(self._send_message_via_telethon(chat_id_msg, text_to_send_to_telegram_api, gumid))
            else:
                self._log(f"[HandleComplete GUMID:{gumid}] No text to send to Telegram API for outgoing message (Status from TH: {status_from_handler}, Status from Node: {response_from_node}).", constants.LOG_LEVEL_INFO)
                # If the original user message was not empty but in the end there is nothing to send
                # (e.g., it only had middle emojis) and translation failed due to timeout or error,
                # show an error status in the UI for the sent message item.
                if raw_original_text_from_user and raw_original_text_from_user.strip() and \
                   chat_id_msg == self.current_selected_chat_id and \
                   hasattr(self, 'message_area_widget') and \
                   hasattr(self.message_area_widget, 'update_message_status_in_ui') and \
                   (is_node_timeout_or_no_response or is_node_specific_error or status_from_handler == "error"): # Only if it was actually an error
                    # If ui_translation_display_text already contains an error message, no change is needed.
                    # But if ui_translation_display_text has a message like "[Original message was empty...]", replace it with a more accurate status.
                    # Assuming get_message_translation_text method exists
                    current_ui_status = self.message_area_widget.get_message_translation_text(gumid)
                    if not (current_ui_status and "[ترجمه ناموفق" in current_ui_status): # If it doesn't already have a translation error
                        self.message_area_widget.update_message_status_in_ui(gumid, "[ارسال نشد: ترجمه ناموفق یا پیام خالی پس از پردازش]", is_error=True)


        # --- Bulk Translation Queue Management (This section remains unchanged) ---
        if gumid in self.current_bulk_translation_gumids:
            self.current_bulk_translation_gumids.remove(gumid)
            self._log(f"[HandleComplete GUMID:{gumid}] Removed from bulk translation list. Remaining: {len(self.current_bulk_translation_gumids)}", constants.LOG_LEVEL_DEBUG)
        if not self.current_bulk_translation_gumids and self._bulk_translation_in_progress:
            self._log("All bulk translations being tracked are processed (HandleComplete/HandleFail). Bulk operation status reset.", constants.LOG_LEVEL_INFO)
            self._set_bulk_translation_in_progress(False)


    # متد _handle_translation_failed (بدون تغییر اساسی، اما باید با payload جدید از TH سازگار باشد)
    @pyqtSlot(str, str)
    def _handle_translation_failed(self, gumid: str, error_message: str):
        # ... (کد این متد که قبلاً بررسی و ارائه شده بود، با همان منطق مدیریت خطا برای پیام‌های ورودی و خروجی) ...
        # ...
        self._log(f"[HandleFail GUMID:{gumid}] ترجمه ناموفق. خطا: {error_message}", constants.LOG_LEVEL_ERROR)
        ui_error_text = f"[خطا در ترجمه: {error_message[:100]}]"
        
        message_data_from_db = self.db_manager.get_message_data_by_gumid(gumid) if self.db_manager else None
        if not message_data_from_db:
            self._log(f"[HandleFail GUMID:{gumid}] داده پیام در DB یافت نشد.", constants.LOG_LEVEL_WARN)
            # ... (مدیریت خطای مشابه قبل) ...
            if gumid in self.current_bulk_translation_gumids: self.current_bulk_translation_gumids.remove(gumid)
            if not self.current_bulk_translation_gumids and self._bulk_translation_in_progress: self._set_bulk_translation_in_progress(False)
            return

        direction = message_data_from_db.get("direction", "unknown")
        chat_id_msg = str(message_data_from_db.get("chat_id"))

        if direction == "outgoing_from_pyqt":
            self._log(f"[HandleFail GUMID:{gumid}] ترجمه پیام خروجی با خطا مواجه شد. پیام به تلگرام ارسال نخواهد شد.", constants.LOG_LEVEL_WARN)
            ui_status_text = f"ارسال ناموفق: خطای ترجمه ({error_message[:50]}...)"
            if chat_id_msg == self.current_selected_chat_id and hasattr(self, 'message_area_widget') and hasattr(self.message_area_widget, 'update_message_status_in_ui'):
                self.message_area_widget.update_message_status_in_ui(gumid, ui_status_text, is_error=True)
            if self.db_manager:
                message_data_from_db["translated_message"] = f"[ترجمه ناموفق، ارسال نشد: {error_message[:50]}]"
                message_data_from_db["translation_timestamp"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
                message_data_from_db["telegram_message_id"] = None # اطمینان از عدم ارسال
                self.db_manager.upsert_message_data(message_data_from_db)
        elif direction.startswith("incoming"):
            if self.db_manager:
                message_data_from_db["translated_message"] = ui_error_text
                message_data_from_db["translation_timestamp"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
                self.db_manager.upsert_message_data(message_data_from_db)
            if chat_id_msg == self.current_selected_chat_id and hasattr(self, 'message_area_widget') and hasattr(self.message_area_widget, 'update_message_translation_in_ui'):
                self.message_area_widget.update_message_translation_in_ui(gumid, ui_error_text)
        
        if gumid in self.current_bulk_translation_gumids: self.current_bulk_translation_gumids.remove(gumid)
        if not self.current_bulk_translation_gumids and self._bulk_translation_in_progress:
            self._log("تمام ترجمه‌های دسته‌ای فعلی (HandleFail) به اتمام رسیدند.", constants.LOG_LEVEL_INFO)
            self._set_bulk_translation_in_progress(False)


    # متد _handle_translation_queue_status (بدون تغییر اساسی، اما پیام وضعیت ممکن است شامل وضعیت WebSocket باشد)
    @pyqtSlot(bool, int)
    def _handle_translation_queue_status(self, is_completely_idle_according_to_th: bool, total_pending_count_from_th: int):
        # is_completely_idle_according_to_th و total_pending_count_from_th از TranslationHandler می‌آیند
        # و به وضعیت داخلی صف پایتون و درخواست‌های فعال به Node.js اشاره دارند.
        status_message_for_statusbar = self.translation_handler.translation_status_update.emit # این باید اصلاح شود
        # در TranslationHandler جدید، سیگنال translation_status_update مستقیماً پیام وضعیت را emit می‌کند.
        # بنابراین، این اسلات فقط باید آن را نمایش دهد یا بر اساس آن عمل کند.
        # این بخش نیاز به بازبینی دارد که چگونه پیام وضعیت از TH جدید استفاده می‌شود.
        # فرض می‌کنیم self.translation_handler.translation_status_update.emit یک پیام متنی می‌دهد.
        # فعلا از مقادیر دریافتی استفاده می‌کنیم.
        
        # نمایش وضعیت در نوار وضعیت اصلی برنامه
        # پیام وضعیت حالا مستقیماً از TranslationHandler (از طریق سیگنال translation_status_update) می‌آید.
        # این اسلات (_handle_translation_queue_status) بیشتر برای مدیریت دکمه‌های ترجمه گروهی است.
        
        can_start_new_bulk_job = False
        if self.telegram_manager and self.telegram_manager.is_connected() and self.current_selected_chat_id:
            if not self._bulk_translation_in_progress: # اگر ترجمه گروهی دیگری در حال انجام نیست
                # اگر صف TranslationHandler (پایتون + درخواست‌های فعال به Node) تقریباً خالی است
                if is_completely_idle_according_to_th or total_pending_count_from_th < 5: # آستانه برای شلوغ نبودن صف
                    can_start_new_bulk_job = True
        
        if hasattr(self.top_bar_widget, 'set_bulk_translation_buttons_enabled_based_on_queue'):
            self.top_bar_widget.set_bulk_translation_buttons_enabled_based_on_queue(can_start_new_bulk_job)

        # غیرفعال کردن دکمه‌های کنترل چت اگر شرایط لازم برقرار نیست
        if not (self.telegram_manager and self.telegram_manager.is_connected() and self.current_selected_chat_id):
            if hasattr(self.top_bar_widget, 'set_chat_control_buttons_enabled'): 
                self.top_bar_widget.set_chat_control_buttons_enabled(False)
            if hasattr(self.top_bar_widget, 'set_bulk_translation_buttons_enabled_based_on_queue'): 
                self.top_bar_widget.set_bulk_translation_buttons_enabled_based_on_queue(False) # غیرفعال کردن دکمه‌های گروهی


    # متد _can_start_bulk_translation_job (بدون تغییر اساسی، اما به وضعیت TH جدید توجه می‌کند)
    def _can_start_bulk_translation_job(self, job_description: str) -> bool:
        if not self.current_selected_chat_id:
            QMessageBox.information(self, "چت انتخاب نشده", f"برای ترجمه '{job_description}'، ابتدا یک چت را از لیست انتخاب کنید."); return False
        if not (self.telegram_manager and self.telegram_manager.is_connected()):
            QMessageBox.warning(self, "تلگرام متصل نیست", f"برای شروع ترجمه '{job_description}'، لطفاً ابتدا به حساب تلگرام خود متصل شوید."); return False
        if self._bulk_translation_in_progress:
            QMessageBox.information(self, "عملیات در حال انجام", "یک عملیات ترجمه دسته‌ای دیگر در حال انجام است. لطفاً تا اتمام آن صبر کنید."); return False
        if not self.translation_handler or not hasattr(self.translation_handler, 'is_queue_idle'): # بررسی وجود متد
            QMessageBox.critical(self, "خطای داخلی مترجم", "سرویس مدیریت ترجمه در دسترس نیست یا به درستی مقداردهی اولیه نشده است."); return False
        
        # بررسی وضعیت صف TranslationHandler
        # is_idle و pending_count از خود TH گرفته می‌شوند
        is_th_idle = self.translation_handler.is_queue_idle()
        th_pending_count = self.translation_handler.get_pending_count()
        if not is_th_idle and th_pending_count > 10 : # آستانه برای شلوغ بودن صف
            QMessageBox.information(self, "صف ترجمه مشغول است", f"در حال حاضر {th_pending_count} درخواست ترجمه در صف وجود دارد. لطفاً کمی صبر کنید و سپس برای ترجمه '{job_description}' مجدداً تلاش کنید."); return False
        return True

    # متد _set_bulk_translation_in_progress (بدون تغییر اساسی)
    def _set_bulk_translation_in_progress(self, in_progress: bool):
        self._bulk_translation_in_progress = in_progress
        # به‌روزرسانی وضعیت دکمه‌های ترجمه گروهی بر اساس وضعیت جدید
        if self.translation_handler and hasattr(self.translation_handler, 'is_queue_idle') and hasattr(self.translation_handler, 'get_pending_count'):
            self._handle_translation_queue_status(
                self.translation_handler.is_queue_idle(), 
                self.translation_handler.get_pending_count()
            )
        elif hasattr(self.top_bar_widget, 'set_bulk_translation_buttons_enabled_based_on_queue'): # Fallback اگر TH در دسترس نیست
            self.top_bar_widget.set_bulk_translation_buttons_enabled_based_on_queue(not in_progress)


    # متد _send_bulk_messages_to_translation_queue (بدون تغییر اساسی)
    def _send_bulk_messages_to_translation_queue(self, messages_to_translate: list[dict], operation_description: str):
        if not messages_to_translate: 
            self.status_bar.showMessage(f"هیچ پیامی برای عملیات '{operation_description}' جهت ترجمه یافت نشد.", 3000)
            if not self.current_bulk_translation_gumids: # اگر لیست خالی بود، وضعیت را ریست کن
                 self._set_bulk_translation_in_progress(False)
            return

        self.current_bulk_translation_gumids = [] # پاک کردن لیست قبلی و شروع دسته جدید
        count_sent_to_th_queue = 0
        for msg_data_db in messages_to_translate:
            gumid = msg_data_db.get("gumid")
            original_text = msg_data_db.get("message_text") # یا "original_message" اگر همیشه متن اصلی خام را نگه می‌دارد
            
            if not gumid or not original_text or not original_text.strip():
                self._log(f"پیام با GUMID {gumid} فاقد متن معتبر برای ترجمه گروهی است، نادیده گرفته شد.", constants.LOG_LEVEL_DEBUG)
                continue
            
            self.current_bulk_translation_gumids.append(gumid) # اضافه کردن به لیست پیگیری
            
            # نمایش وضعیت اولیه در UI برای این پیام
            if self.current_selected_chat_id == msg_data_db.get("chat_id") and \
               hasattr(self, 'message_area_widget') and hasattr(self.message_area_widget, 'update_message_translation_in_ui'):
                self.message_area_widget.update_message_translation_in_ui(gumid, "[در صف ترجمه گروهی...]")
            
            # ارسال به TranslationHandler (که حالا از WebSocket استفاده می‌کند)
            # payload باید با آنچه add_item_to_queue در TH انتظار دارد، مطابقت داشته باشد
            payload_for_th_bulk = {
                'gumid': gumid,
                'message_text_for_translator': f"{constants.TRANSLATOR_INCOMING_PREFIX}{original_text}",
                'raw_original_text_with_all_emojis': original_text,
                'source_lang': msg_data_db.get('source_lang'),
                'target_lang': self.config_manager.get_setting('Translation', 'target_language_incoming', fallback_value='fa', type_hint=str),
                'original_message_payload': msg_data_db.copy() # ارسال کل داده پیام برای بازسازی
            }
            if self.translation_handler:
                self.translation_handler.add_item_to_queue(gumid, payload_for_th_bulk, TranslationHandler.PATH_KEY_INCOMING_LOW) # ترجمه گروهی با اولویت پایین
                count_sent_to_th_queue += 1
            else:
                self._log(f"TranslationHandler برای ارسال ترجمه گروهی GUMID {gumid} موجود نیست.", constants.LOG_LEVEL_ERROR)
        
        if count_sent_to_th_queue > 0:
            self._set_bulk_translation_in_progress(True) # علامت‌گذاری شروع عملیات گروهی
            self.status_bar.showMessage(f"ارسال {count_sent_to_th_queue} پیام ({operation_description}) به صف ترجمه...", 10000)
        else:
            self.status_bar.showMessage(f"هیچ پیام معتبری برای ارسال به صف در عملیات '{operation_description}' یافت نشد.", 5000)
            self.current_bulk_translation_gumids = [] # پاک کردن لیست چون چیزی ارسال نشد
            self._set_bulk_translation_in_progress(False) # اطمینان از ریست شدن وضعیت


    # متدهای _handle_translate_..._requested (بدون تغییر اساسی)
    @pyqtSlot(int)
    def _handle_translate_last_visible_requested(self, count: int):
        if not self._can_start_bulk_translation_job(f"ترجمه {count} پیام آخر قابل مشاهده"): return
        # ... (منطق قبلی شما برای جمع‌آوری پیام‌ها) ...
        # اطمینان حاصل کنید که پیام‌های جمع‌آوری شده به _send_bulk_messages_to_translation_queue ارسال می‌شوند.
        # مثال ساده:
        visible_msgs_data = self.message_area_widget.get_currently_visible_messages_data()
        untranslated_visible = [m for m in reversed(visible_msgs_data) if m.get("message_text") and not m.get("translated_message")][:count]
        if not untranslated_visible:
            self.status_bar.showMessage("موردی برای ترجمه در پیام‌های قابل مشاهده یافت نشد.", 3000)
            self._set_bulk_translation_in_progress(False); return
        self._send_bulk_messages_to_translation_queue(untranslated_visible, f"{count} پیام آخر قابل مشاهده")


    @pyqtSlot()
    def _handle_translate_bulk_recent_requested(self):
        num_tr = constants.NUM_RECENT_MESSAGES_FOR_BULK_TRANSLATE
        if not self._can_start_bulk_translation_job(f"ترجمه {num_tr} پیام اخیر چت"): return
        # ... (منطق قبلی شما برای جمع‌آوری پیام‌ها از DB) ...
        recent_msgs_from_db = self.db_manager.get_messages_for_chat(self.current_selected_chat_id, limit=num_tr * 2, sort_order="DESC") if self.db_manager else []
        if not recent_msgs_from_db:
            self.status_bar.showMessage(f"پیام اخیری برای ترجمه در چت '{self.current_selected_chat_title}' یافت نشد.", 3000)
            self._set_bulk_translation_in_progress(False); return
        untranslated_recent = [m for m in reversed(recent_msgs_from_db) if m.get("message_text") and not m.get("translated_message")][:num_tr]
        if not untranslated_recent:
            self.status_bar.showMessage(f"موردی برای ترجمه در {num_tr} پیام اخیر چت '{self.current_selected_chat_title}' یافت نشد.", 3000)
            self._set_bulk_translation_in_progress(False); return
        self._send_bulk_messages_to_translation_queue(untranslated_recent, f"{num_tr} پیام اخیر چت")

    @pyqtSlot()
    def _handle_translate_all_chat_requested(self):
        if not self._can_start_bulk_translation_job("ترجمه تمام پیام‌های ترجمه نشده چت"): return
        # ... (منطق قبلی شما برای جمع‌آوری پیام‌ها از DB) ...
        all_untranslated_in_chat = self.db_manager.get_all_untranslated_messages_for_chat(self.current_selected_chat_id) if self.db_manager else []
        if not all_untranslated_in_chat:
            self.status_bar.showMessage(f"هیچ پیام ترجمه نشده‌ای برای چت '{self.current_selected_chat_title}' در دیتابیس یافت نشد.", 5000)
            self._set_bulk_translation_in_progress(False); return
        
        if len(all_untranslated_in_chat) > 200: # یک آستانه برای ترجمه بسیار حجیم
            reply = QMessageBox.question(self, "تایید ترجمه حجیم",
                                         f"تعداد {len(all_untranslated_in_chat)} پیام برای ترجمه در این چت انتخاب شده است. این عملیات ممکن است زمان‌بر باشد.\nآیا مایل به ادامه هستید؟",
                                         QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if reply == QMessageBox.StandardButton.No:
                self.status_bar.showMessage("عملیات ترجمه تمام پیام‌های چت توسط کاربر لغو شد.", 3000)
                self._set_bulk_translation_in_progress(False); return
        self._send_bulk_messages_to_translation_queue(all_untranslated_in_chat, "تمام پیام‌های ترجمه نشده چت")
        

    # متد _open_settings_dialog (بدون تغییر، از SettingsDialog به‌روز شده استفاده می‌کند)
    def _open_settings_dialog(self):
        self._log("باز کردن دیالوگ تنظیمات...", constants.LOG_LEVEL_INFO)
        dialog = SettingsDialog(
            config_manager=self.config_manager,
            parent=self,
            proxy_controller=self.telegram_proxy_manager,
            translation_engine=self.translation_engine,
        )
        # قطع اتصال سیگنال قبلی (اگر وجود داشته باشد) برای جلوگیری از چندبار اتصال
        try:
            dialog.settings_saved_signal.disconnect(self._handle_settings_saved)
        except (TypeError, RuntimeError): # TypeError اگر قبلاً متصل نبوده، RuntimeError برای برخی موارد دیگر
            pass # طبیعی است اگر قبلاً متصل نبوده باشد
        dialog.settings_saved_signal.connect(self._handle_settings_saved)
        dialog.exec() # نمایش دیالوگ به صورت مدال

    # متد _handle_settings_saved (نیاز به بررسی برای اطمینان از راه‌اندازی مجدد سرویس ترجمه در صورت تغییر تنظیمات مرتبط)
    @pyqtSlot()
    def _handle_settings_saved(self):
        self._log("تنظیمات ذخیره شد. بررسی نیاز به اعمال تغییرات...", constants.LOG_LEVEL_CONFIG)
        
        # تنظیمات جدید ممکن است حالت پروکسی را تغییر داده باشند.
        if self.telegram_proxy_manager:
            self.telegram_proxy_manager.stop_health_monitor()
        previous_manager = self.telegram_manager
        was_connected = bool(previous_manager and previous_manager.is_connected())
        self.telegram_manager = None
        self._telegram_reconfiguration_pending = True
        self.telegram_user_info_signal.emit(False, "")
        self.telegram_connection_status_signal.emit("در حال اعمال تنظیمات جدید تلگرام...")
        asyncio.create_task(
            self._finish_telegram_settings_reconfiguration(
                previous_manager,
                was_connected,
            )
        )

        if self.translation_engine == "gemini":
            if self.translation_handler and hasattr(self.translation_handler, "stop_all_translations"):
                self._log(
                    "تنظیمات ذخیره شد؛ راه‌اندازی مجدد موتور Gemini...",
                    constants.LOG_LEVEL_INFO,
                )
                try:
                    self.translation_handler.stop_all_translations()
                    QTimer.singleShot(
                        1000,
                        self.translation_handler.start_service_and_connect,
                    )
                    self.status_bar.showMessage(
                        "موتور Gemini برای اعمال تنظیمات مجدداً راه‌اندازی می‌شود...",
                        5000,
                    )
                except Exception as error:
                    self._log(
                        f"خطا در راه‌اندازی مجدد Gemini: {error}",
                        constants.LOG_LEVEL_ERROR,
                    )
                    QMessageBox.warning(
                        self,
                        "خطای سرویس ترجمه",
                        f"خطایی در راه‌اندازی مجدد Gemini رخ داد: {error}",
                    )
        else:
            # No local-model settings are editable in this dialog. Telegram and
            # Gemini-only settings must not trigger an unnecessary model reload.
            self._log(
                "تنظیمات ذخیره شد؛ موتور محلی بدون تغییر فعال باقی می‌ماند.",
                constants.LOG_LEVEL_INFO,
            )

    async def _finish_telegram_settings_reconfiguration(
        self,
        previous_manager,
        was_connected: bool,
    ):
        try:
            if previous_manager is not None:
                await self._disconnect_telegram_manager_safely(previous_manager)
        except Exception as error:
            self.telegram_manager = previous_manager
            self._telegram_reconfiguration_pending = False
            self.telegram_connection_status_signal.emit(
                "نشست قبلی تلگرام بسته نشد؛ تنظیمات جدید اعمال نشد تا session آسیب نبیند."
            )
            self._log(
                f"قطع نشست قبلی هنگام اعمال تنظیمات ناموفق بود: {type(error).__name__}",
                constants.LOG_LEVEL_ERROR,
            )
            if self._close_pending:
                QTimer.singleShot(0, self.close)
                return
            QMessageBox.critical(
                self,
                "خطا در اعمال تنظیمات تلگرام",
                "نشست قبلی به‌طور امن بسته نشد؛ برنامه را نبندید و دوباره تلاش کنید.",
            )
            return

        self.telegram_manager = None
        self._initialize_telegram_manager()
        self._telegram_reconfiguration_pending = False
        if self._close_pending:
            QTimer.singleShot(0, self.close)
            return

        if self.telegram_manager:
            self._log("TelegramManager با تنظیمات جدید مقداردهی اولیه شد.", constants.LOG_LEVEL_INFO)
            self.telegram_connection_status_signal.emit(
                "تنظیمات تلگرام اعمال شد؛ برای اتصال مجدد اقدام کنید."
                if was_connected
                else "آماده اتصال با تنظیمات جدید."
            )
        elif self.config_manager.get_telegram_proxy_mode() == "automatic":
            self.telegram_connection_status_signal.emit(
                "حالت پروکسی خودکار آماده است؛ برای واکشی/آزمایش پروکسی دکمه اتصال را بزنید."
            )
        else:
            self.telegram_connection_status_signal.emit("تنظیمات تلگرام ناقص یا نامعتبر است.")
            if previous_manager is not None:
                QMessageBox.warning(
                    self,
                    "تنظیمات تلگرام ناقص",
                    "تنظیمات جدید تلگرام ناقص یا نامعتبر است.",
                )

    # متدهای _phone_code_callback و _password_callback (بدون تغییر)
    async def _phone_code_callback(self):
        # ... (کد قبلی شما)
        loop = asyncio.get_running_loop()
        future = loop.create_future()
        def get_input_code_gui(): # نام تابع داخلی تغییر کرد تا با callback اصلی اشتباه نشود
            code, ok = QInputDialog.getText(self, "کد تایید تلگرام", "کد تایید ارسال شده به تلگرام را وارد کنید:")
            if ok and code.strip():
                loop.call_soon_threadsafe(future.set_result, code.strip())
            else:
                loop.call_soon_threadsafe(future.set_exception, asyncio.CancelledError("دریافت کد تایید توسط کاربر لغو شد"))
        QTimer.singleShot(0, get_input_code_gui) # اجرای دیالوگ در نخ اصلی Qt
        return await future

    async def _password_callback(self):
        # ... (کد قبلی شما)
        loop = asyncio.get_running_loop()
        future = loop.create_future()
        def get_input_password_gui():
            password, ok = QInputDialog.getText(self, "رمز عبور دو مرحله‌ای تلگرام", "رمز عبور دو مرحله‌ای (2FA) خود را وارد کنید:", QLineEdit.EchoMode.Password)
            if ok and password: # نیازی به strip نیست، رمز عبور می‌تواند فاصله داشته باشد
                loop.call_soon_threadsafe(future.set_result, password)
            else:
                loop.call_soon_threadsafe(future.set_exception, asyncio.CancelledError("دریافت رمز عبور دو مرحله‌ای توسط کاربر لغو شد"))
        QTimer.singleShot(0, get_input_password_gui)
        return await future
        
    # متد _update_telegram_status_bar_message (بدون تغییر)
    @pyqtSlot(str)
    def _update_telegram_status_bar_message(self, message: str):
        if hasattr(self, 'status_bar') and self.status_bar:
             self.status_bar.showMessage(f"وضعیت تلگرام: {message}", 7000) # زمان نمایش پیام افزایش یافت

    # متدهای show_emoji_picker و insert_emoji_in_input (بدون تغییر)
    @pyqtSlot()
    def show_emoji_picker(self):
        self._log("[MAIN_APP] show_emoji_picker فراخوانی شد.", constants.LOG_LEVEL_DEBUG_UI)
        if hasattr(self, 'emoji_picker') and self.emoji_picker:
            if hasattr(self, 'input_area_widget') and self.input_area_widget and hasattr(self.input_area_widget, 'emoji_button'):
                try:
                    button_global_pos = self.input_area_widget.emoji_button.mapToGlobal(
                        self.input_area_widget.emoji_button.rect().bottomLeft() # موقعیت زیر دکمه
                    )
                    self.emoji_picker.move(button_global_pos)
                    self.emoji_picker.exec() # نمایش مدال
                except Exception as e_emoji_show:
                    self._log(f"[MAIN_APP] خطا در نمایش انتخابگر ایموجی: {e_emoji_show}", constants.LOG_LEVEL_ERROR)
            else: self._log("[MAIN_APP] دکمه ایموجی در InputAreaWidget برای موقعیت‌یابی یافت نشد.", constants.LOG_LEVEL_WARN)
        else: self._log("[MAIN_APP] انتخابگر ایموجی (emoji_picker) مقداردهی نشده است.", constants.LOG_LEVEL_WARN)

    @pyqtSlot(str)
    def insert_emoji_in_input(self, emoji_char: str):
        self._log(f"[MAIN_APP SLOT] insert_emoji_in_input فراخوانی شد. ایموجی: '{emoji_char}'", constants.LOG_LEVEL_DEBUG_UI)
        if not emoji_char: self._log("[MAIN_APP SLOT] ایموجی خالی دریافت شد.", constants.LOG_LEVEL_WARN); return
        if hasattr(self, 'input_area_widget') and self.input_area_widget and hasattr(self.input_area_widget, 'insert_text_at_cursor'):
            self.input_area_widget.insert_text_at_cursor(emoji_char)
        else: self._log("[MAIN_APP SLOT] InputAreaWidget یا متد insert_text_at_cursor آن یافت نشد.", constants.LOG_LEVEL_ERROR)


    # *********************************************************************************
    # **تغییر مهم ۲ (تکرار): متد closeEvent برای خاتمه سرویس ترجمه**
    # *********************************************************************************
    def closeEvent(self, event):
        self._log("درخواست بسته شدن برنامه توسط کاربر...", constants.LOG_LEVEL_APP_LIFECYCLE)
        if not self._close_confirmed:
            reply = QMessageBox.question(
                self,
                "خروج از برنامه",
                "آیا مطمئن هستید که می‌خواهید از برنامه خارج شوید؟",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.No:
                self._log("کاربر از خروج منصرف شد.", constants.LOG_LEVEL_DEBUG_UI)
                event.ignore()
                return
            self._close_confirmed = True

        self._log("شروع فرآیند پاکسازی و بستن سرویس‌ها قبل از خروج کامل...", constants.LOG_LEVEL_APP_LIFECYCLE)

        # 1. Stop translation and wait until the native local worker is actually gone.
        if self.translation_handler and hasattr(self.translation_handler, 'stop_all_translations'):
            try:
                self._log("ارسال دستور توقف به TranslationHandler...", constants.LOG_LEVEL_INFO)
                stopped = self.translation_handler.stop_all_translations()
                if stopped is False:
                    self._close_pending = True
                    self.setEnabled(False)
                    self.statusBar().showMessage(
                        "مدل محلی هنوز در حال پایان عملیات native است؛ برنامه پس از توقف امن بسته می‌شود."
                    )
                    event.ignore()
                    return
                self._log("TranslationHandler با موفقیت متوقف شد.", constants.LOG_LEVEL_INFO)
            except Exception as e_th_stop:
                self._log(f"خطا در هنگام فراخوانی stop_all_translations در TranslationHandler: {e_th_stop}", constants.LOG_LEVEL_ERROR)
                if self.translation_engine == "local":
                    self._close_pending = True
                    self.setEnabled(False)
                    QMessageBox.critical(
                        self,
                        "توقف امن موتور محلی ناموفق بود",
                        "برای جلوگیری از تخریب Thread فعال، برنامه فعلاً بسته نمی‌شود.\n"
                        f"جزئیات: {e_th_stop}",
                    )
                    event.ignore()
                    return

        # 2. توقف امن عملیات مدیر پروکسی و Workerهای آزمایش
        if self.telegram_proxy_manager and not self.telegram_proxy_manager.shutdown():
            self._close_pending = True
            self.setEnabled(False)
            self.statusBar().showMessage(
                "عملیات پروکسی در حال خاتمه امن است؛ برنامه پس از پایان آن بسته می‌شود."
            )
            event.ignore()
            return

        # Settings reconfiguration owns the previous session until it finishes.
        if self._telegram_reconfiguration_pending:
            self._close_pending = True
            self.setEnabled(False)
            self.statusBar().showMessage(
                "در حال اعمال تنظیمات تلگرام؛ برنامه پس از پایان امن آن بسته می‌شود."
            )
            event.ignore()
            return

        # 3. اتصال/session تلگرام باید پیش از بسته‌شدن DB واقعاً بسته شود.
        if self._telegram_connect_in_progress or self._telegram_disconnect_in_progress:
            self._close_pending = True
            self.setEnabled(False)
            self.statusBar().showMessage(
                "عملیات تلگرام در حال پایان است؛ برنامه پس از اتمام امن آن بسته می‌شود."
            )
            event.ignore()
            return

        if (
            self.telegram_manager
            and getattr(self.telegram_manager, "client", None) is not None
            and not self._telegram_disconnect_complete
        ):
            self._close_pending = True
            self.setEnabled(False)
            self.statusBar().showMessage("در حال بستن امن نشست تلگرام...")
            event.ignore()
            asyncio.create_task(self._disconnect_telegram_before_close())
            return

        # 3. بستن اتصال دیتابیس
        if self.db_manager:
            try:
                self._log("بستن اتصال دیتابیس...", constants.LOG_LEVEL_INFO)
                self.db_manager.close_connection()
                self._log("اتصال دیتابیس با موفقیت بسته شد.", constants.LOG_LEVEL_INFO)
            except Exception as e_db_close:
                self._log(f"خطا در بستن اتصال دیتابیس: {e_db_close}", constants.LOG_LEVEL_ERROR)

        self._log("پاکسازی منابع کامل شد. برنامه اکنون بسته می‌شود.", constants.LOG_LEVEL_APP_LIFECYCLE)
        event.accept() # پذیرش رویداد بسته شدن و خروج از برنامه
    # *********************************************************************************

    async def _disconnect_telegram_before_close(self):
        manager = self.telegram_manager
        try:
            if manager is not None:
                self._telegram_disconnect_in_progress = True
                await manager.disconnect()
            self._telegram_disconnect_complete = True
        except Exception as error:
            self._log(
                f"بستن نشست تلگرام هنگام خروج ناموفق بود: {type(error).__name__}: {error}",
                constants.LOG_LEVEL_ERROR,
            )
            self._close_pending = False
            self.setEnabled(True)
            QMessageBox.critical(
                self,
                "بستن نشست تلگرام ناموفق بود",
                "نشست تلگرام به‌طور امن بسته نشد؛ برنامه باز می‌ماند تا دوباره تلاش کنید.\n"
                f"جزئیات: {error}",
            )
            return
        finally:
            self._telegram_disconnect_in_progress = False

        self._close_pending = False
        QTimer.singleShot(0, self.close)

    @pyqtSlot()
    def _resume_close_after_proxy_shutdown(self):
        if self._close_pending:
            self._close_pending = False
            QTimer.singleShot(0, self.close)

    # متد _register_telegram_event_handlers (بدون تغییر)
    def _register_telegram_event_handlers(self):
        if self.telegram_manager and self.telegram_manager.client:
            # حذف هندلرهای قبلی برای جلوگیری از ثبت چندباره (اگر این متد چندبار فراخوانی شود)
            try:
                self.telegram_manager.client.remove_event_handler(self._handle_telethon_new_message_event, events.NewMessage())
            except Exception: pass # اگر قبلاً ثبت نشده بود

            self.telegram_manager.client.add_event_handler(
                self._handle_telethon_new_message_event,
                events.NewMessage()
            )
            self._log("Event handler برای پیام‌های جدید تلگرام با موفقیت ثبت (یا بازثبت) شد.", constants.LOG_LEVEL_INFO)
        else:
            self._log("TelegramManager یا client آن برای ثبت event handler ها در دسترس نیست.", constants.LOG_LEVEL_WARN)


    # متد _handle_telethon_new_message_event (بدون تغییر اساسی)
    async def _handle_telethon_new_message_event(self, event: events.NewMessage.Event):
        telethon_message_obj = event.message
        if not telethon_message_obj: return # اگر پیام معتبر نیست

        chat_id_str = str(telethon_message_obj.chat_id)
        msg_id_str = str(telethon_message_obj.id)
        gumid = f"tg_{chat_id_str}_{msg_id_str}"
        self._log(f"رویداد پیام جدید از تلگرام دریافت شد: GUMID {gumid}", constants.LOG_LEVEL_TELEGRAM_EVENT)

        # استخراج اطلاعات چت و فرستنده
        chat_title_str, chat_type_str = await self._extract_chat_info_from_telethon_message(telethon_message_obj)
        sender_name_str = await self._extract_sender_name_from_telethon_message(telethon_message_obj, chat_title_str, chat_type_str)
        
        direction = "incoming" # پیش‌فرض برای پیام‌های دریافتی
        me_id = await self.telegram_manager.get_me_id() if self.telegram_manager else None
        if me_id and telethon_message_obj.sender_id == me_id : # اگر پیام از طرف خودمان است
            direction = "outgoing" # این یک پیام خروجی است که از کلاینت دیگری ارسال شده یا همین کلاینت
            # بررسی اینکه آیا این پیام خروجی با یک پیام محلی که منتظر ارسال بوده مطابقت دارد یا خیر
            local_gumid_found = self.db_manager.find_local_gumid_for_outgoing_message_text(
                chat_id_str,
                telethon_message_obj.text # یا هر فیلد دیگری برای تطبیق
            ) if self.db_manager else None
            
            if local_gumid_found:
                self._log(f"پیام خروجی محلی {local_gumid_found} با پیام دریافتی از تلگرام {gumid} مطابقت داده شد.", constants.LOG_LEVEL_INFO)
                if self.db_manager:
                    self.db_manager.update_telegram_message_id_for_gumid(local_gumid_found, telethon_message_obj.id)
                # به‌روزرسانی UI اگر چت فعال است
                if chat_id_str == self.current_selected_chat_id and hasattr(self, 'message_area_widget'):
                    self.message_area_widget.replace_gumid_in_ui(local_gumid_found, gumid, new_timestamp=telethon_message_obj.date.isoformat())
                    self.message_area_widget.update_message_status_in_ui(gumid, "ارسال شد (همگام‌سازی شده)")
                return # دیگر نیازی به پردازش بیشتر این پیام خروجی به عنوان پیام "جدید" نیست

        # ساخت payload برای ارسال به new_telegram_message_signal
        msg_payload = {
            "gumid": gumid,
            "telegram_message_id": telethon_message_obj.id,
            "chat_id": chat_id_str,
            "chat_title": chat_title_str,
            "chat_type": chat_type_str,
            "sender": sender_name_str,
            "message_text": telethon_message_obj.text or "",
            "timestamp": telethon_message_obj.date.isoformat() if telethon_message_obj.date else datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "direction": direction, # "incoming" یا "outgoing" (اگر از کلاینت دیگری ارسال شده)
            "has_media_to_download": telethon_message_obj.media is not None and not isinstance(telethon_message_obj.media, telethon_types.MessageMediaEmpty),
            "telethon_message_object": telethon_message_obj, # برای دانلود مدیا در _process_telethon_new_message
            # فیلدهای ترجمه و مدیا در _process_telethon_new_message مقداردهی اولیه یا آپدیت می‌شوند
            "translated_message": None, "source_lang": None, "translation_timestamp": None,
            "media_local_path": None, "media_type": None, "thumbnail_local_path": None,
            "_add_to_top_ui": False, # پیام‌های زنده همیشه به پایین اضافه می‌شوند
            "_processed_for_history": False # این پیام از رویداد زنده است، نه واکشی تاریخچه
        }
        self.new_telegram_message_signal.emit(msg_payload)


    # متد _download_and_prepare_media (بدون تغییر اساسی)
    async def _download_and_prepare_media(self, telethon_msg_obj: telethon_types.Message, msg_payload_to_update: dict):
        # ... (کد قبلی شما برای دانلود مدیا، با همان منطق تشخیص نوع و ذخیره فایل) ...
        # ... اطمینان حاصل کنید که has_media_to_download در انتها False می‌شود ...
        # ... و telethon_message_object از msg_payload_to_update حذف می‌شود ...
        media_type_detected, downloaded_media_path, downloaded_thumb_path = None, None, None
        original_filename = f"unknown_media_{telethon_msg_obj.id}"
        msg_payload_to_update["has_media_to_download"] = False # پیش‌فرض False، اگر دانلود موفق بود تغییر می‌کند

        if not self.telegram_manager or not self.telegram_manager.client or not telethon_msg_obj.media: return

        try:
            # ... (منطق تشخیص نوع مدیا و نام فایل مانند قبل) ...
            doc_mime_type, original_filename_from_attr = None, None
            if isinstance(telethon_msg_obj.media, telethon_types.MessageMediaPhoto):
                media_type_detected, original_filename = constants.MEDIA_TYPE_PHOTO, f"photo_{telethon_msg_obj.id}.jpg"
            elif isinstance(telethon_msg_obj.media, telethon_types.MessageMediaDocument):
                # ... (منطق پیچیده‌تر برای MessageMediaDocument) ...
                doc_attrs = {type(attr).__name__: attr for attr in telethon_msg_obj.media.document.attributes}
                file_attr_obj = doc_attrs.get('DocumentAttributeFilename')
                if file_attr_obj: original_filename_from_attr = getattr(file_attr_obj, 'file_name', None)
                doc_mime_type = getattr(telethon_msg_obj.media.document, 'mime_type', None)

                if 'DocumentAttributeVideo' in doc_attrs: media_type_detected, original_filename = constants.MEDIA_TYPE_VIDEO, original_filename_from_attr or f"video_{telethon_msg_obj.id}.mp4"
                elif 'DocumentAttributeAudio' in doc_attrs: media_type_detected, original_filename = constants.MEDIA_TYPE_AUDIO, original_filename_from_attr or f"audio_{telethon_msg_obj.id}.mp3"
                # ... (سایر انواع DocumentAttribute) ...
                else: media_type_detected, original_filename = constants.MEDIA_TYPE_FILE, original_filename_from_attr or f"file_{telethon_msg_obj.id}{mimetypes.guess_extension(doc_mime_type) or '.dat'}"
            elif isinstance(telethon_msg_obj.media, telethon_types.MessageMediaWebPage):
                 media_type_detected, original_filename = constants.MEDIA_TYPE_WEBPAGE, getattr(getattr(telethon_msg_obj.media, 'webpage', None), 'url', f"webpage_{telethon_msg_obj.id}.html")
            else: media_type_detected = constants.MEDIA_TYPE_UNKNOWN

            if media_type_detected and media_type_detected not in [constants.MEDIA_TYPE_WEBPAGE, constants.MEDIA_TYPE_UNKNOWN]:
                file_ext = Path(original_filename).suffix or mimetypes.guess_extension(doc_mime_type or "") or ".dat"
                local_fn_base = f"{msg_payload_to_update['gumid']}_{uuid.uuid4().hex[:8]}"
                media_save_path = os.path.join(self.media_cache_dir, f"{local_fn_base}{file_ext}")
                
                downloaded_media_path = await self.telegram_manager.download_media_obj(telethon_msg_obj.media, media_save_path, thumb_flag=False)
                if downloaded_media_path: self._log(f"مدیا GUMID {msg_payload_to_update['gumid']} در {downloaded_media_path} دانلود شد.", constants.LOG_LEVEL_INFO)
                
                # دانلود Thumbnail
                # ... (منطق دانلود thumbnail مانند قبل) ...
                if media_type_detected in [constants.MEDIA_TYPE_PHOTO, constants.MEDIA_TYPE_VIDEO]: # مثال
                    thumb_save_path = os.path.join(self.media_cache_dir, f"{local_fn_base}_thumb.jpg")
                    downloaded_thumb_path = await self.telegram_manager.download_media_obj(telethon_msg_obj.media, thumb_save_path, thumb_flag=True)
                    if downloaded_thumb_path: self._log(f"تامبنیل GUMID {msg_payload_to_update['gumid']} در {downloaded_thumb_path} دانلود شد.", constants.LOG_LEVEL_INFO)

        except Exception as e_media_dl:
            self._log(f"خطا در دانلود/پردازش مدیا GUMID {msg_payload_to_update['gumid']}: {e_media_dl}", constants.LOG_LEVEL_ERROR)
        finally:
            msg_payload_to_update["media_type"] = media_type_detected
            msg_payload_to_update["media_local_path"] = downloaded_media_path
            msg_payload_to_update["thumbnail_local_path"] = downloaded_thumb_path
            # telethon_message_object از payload اصلی حذف شده بود

    # متد _send_message_via_telethon (بدون تغییر اساسی)
    async def _send_message_via_telethon(self, chat_id_str: str, text_to_send: str, local_gumid: str):
        # ... (کد قبلی شما برای ارسال پیام) ...
        if not self.telegram_manager or not self.telegram_manager.is_connected():
            self._log(f"عدم ارسال پیام (GUMID: {local_gumid}): تلگرام متصل نیست.", constants.LOG_LEVEL_ERROR)
            self._handle_send_failed_due_to_internal_error(local_gumid, "تلگرام متصل نیست"); return
        try:
            target_entity = await self.telegram_manager.client.get_entity(int(chat_id_str))
            self._log(f"ارسال پیام تلگرام '{text_to_send[:70]}' به چت {chat_id_str} (GUMID محلی: {local_gumid})", constants.LOG_LEVEL_TELEGRAM_ACTION)
            sent_message = await self.telegram_manager.send_message(target_entity, text_to_send)
            if sent_message:
                sent_msg_id, new_ts_iso = sent_message.id, sent_message.date.isoformat()
                new_tg_gumid = f"tg_{chat_id_str}_{sent_msg_id}"
                self._log(f"پیام با موفقیت به تلگرام ارسال شد. ID تلگرام: {sent_msg_id}, GUMID جدید: {new_tg_gumid}", constants.LOG_LEVEL_SUCCESS)
                if self.db_manager: self.db_manager.update_gumid_and_telegram_id_after_send(local_gumid, new_tg_gumid, sent_msg_id, new_ts_iso)
                if chat_id_str == self.current_selected_chat_id and hasattr(self, 'message_area_widget'):
                    self.message_area_widget.replace_gumid_in_ui(local_gumid, new_tg_gumid, new_timestamp=new_ts_iso)
                    self.message_area_widget.update_message_status_in_ui(new_tg_gumid, "ارسال شد")
            else: self._handle_send_failed_due_to_internal_error(local_gumid, "ارسال ناموفق (پاسخ None از API)")
        except Exception as e_send:
            self._log(f"خطا در ارسال پیام تلگرام (GUMID: {local_gumid}): {e_send}", constants.LOG_LEVEL_ERROR)
            self._handle_send_failed_due_to_internal_error(local_gumid, f"خطای تلگرام: {str(e_send)[:100]}")

    # متد _handle_send_failed_due_to_internal_error (بدون تغییر)
    def _handle_send_failed_due_to_internal_error(self, local_gumid: str, error_description: str):
        self._log(f"خطای داخلی در ارسال پیام {local_gumid}: {error_description}", constants.LOG_LEVEL_ERROR)
        if self.current_selected_chat_id and local_gumid.startswith(f"pyqt_local_") and hasattr(self, 'message_area_widget'):
            self.message_area_widget.update_message_status_in_ui(local_gumid, f"ارسال ناموفق: {error_description}", is_error=True)
        if self.db_manager: # ذخیره وضعیت خطا در دیتابیس
             current_data = self.db_manager.get_message_data_by_gumid(local_gumid)
             if current_data:
                 current_data["translated_message"] = f"[ارسال ناموفق: {error_description}]" # یا فیلد وضعیت جداگانه
                 self.db_manager.upsert_message_data(current_data)


    # متد _handle_clear_current_chat_translations (بدون تغییر)
    def _handle_clear_current_chat_translations(self):
        if not self.current_selected_chat_id: QMessageBox.warning(self, "چت انتخاب نشده", "ابتدا یک چت را انتخاب کنید."); return
        reply = QMessageBox.question(self, "پاک کردن ترجمه‌ها", f"آیا تمام ترجمه‌های چت '{self.current_selected_chat_title}' پاک شوند؟", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            self._log(f"درخواست پاک کردن ترجمه‌های چت ID: {self.current_selected_chat_id}", constants.LOG_LEVEL_ACTION)
            if self.db_manager:
                num_cleared = self.db_manager.clear_translations_for_chat(self.current_selected_chat_id)
                self._log(f"{num_cleared} ترجمه از دیتابیس برای چت {self.current_selected_chat_id} پاک شد.", constants.LOG_LEVEL_DB_ACTION)
                # رفرش پیام‌های چت فعال در UI
                if hasattr(self, 'message_area_widget'): self.message_area_widget.clear_all_messages()
                messages_from_db = self.db_manager.get_messages_for_chat(self.current_selected_chat_id, limit=constants.MAX_MESSAGES_TO_LOAD_PER_CHAT, sort_order="ASC")
                if messages_from_db and hasattr(self, 'message_area_widget'):
                    for msg_data in messages_from_db: self.message_area_widget.add_or_update_message(msg_data, on_load=True, add_to_top=False)
                if hasattr(self, 'message_area_widget'): self.message_area_widget.set_initial_load_done()
                QMessageBox.information(self, "ترجمه‌ها پاک شد", f"{num_cleared} ترجمه برای چت '{self.current_selected_chat_title}' پاک شد.")

    # متد _handle_translation_status_update (این متد حالا پیام وضعیت را از TranslationHandler دریافت و نمایش می‌دهد)
    @pyqtSlot(str)
    def _handle_translation_status_update(self, status_message_from_th: str):
        # status_message_from_th پیامی است که مستقیماً از TranslationHandler (شامل وضعیت WebSocket و صف) می‌آید.
        self._log(f"به‌روزرسانی وضعیت از TranslationHandler: {status_message_from_th}", constants.LOG_LEVEL_QUEUE_DEBUG) # یا سطح لاگ مناسب‌تر
        if hasattr(self, 'status_bar') and self.status_bar:
            self.status_bar.showMessage(status_message_from_th, 7000) # نمایش برای ۷ ثانیه

# تابع main (با تغییر جزئی برای اطمینان از فراخوانی _log در finally)
def main():
    if sys.platform == "win32" and sys.version_info >= (3,8):
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    app = QApplication(sys.argv)
    app.setApplicationName(constants.APP_NAME)
    app.setApplicationVersion(constants.APP_VERSION)

    translator_app_ui = None
    exit_code = 0
    try:
        with qtinter.using_asyncio_from_qt(): # بسیار مهم برای اجرای asyncio در کنار Qt
            config_manager = ConfigManager(constants.APP_COMPANY, constants.APP_NAME)
            last_engine = config_manager.get_setting(
                "Translation",
                "last_used_engine",
                "gemini",
                str,
            )
            engine_dialog = TranslationEngineDialog(last_used_engine=last_engine)
            if engine_dialog.exec() != QDialog.DialogCode.Accepted:
                return

            selected_engine = engine_dialog.selected_engine
            config_manager.set_setting("Translation", "last_used_engine", selected_engine)
            config_manager.save_all_settings()

            translator_app_ui = LocalTranslatorApp(
                config_manager=config_manager,
                translation_engine=selected_engine,
            )
            translator_app_ui.show()
            exit_code = app.exec()
    except Exception as e_main:
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        error_message_short = f"خطای اصلی و بحرانی در اجرای برنامه: {type(e_main).__name__}: {e_main}"
        print(f"[{timestamp}] [{constants.LOG_LEVEL_CRITICAL_ERROR_MAIN}] {error_message_short}")
        import traceback
        detailed_error_message = traceback.format_exc()
        print(detailed_error_message)
        log_path_fallback = os.path.join(os.getcwd(), f"{constants.APP_NAME}_critical_error.log")
        try:
            with open(log_path_fallback, 'a', encoding='utf-8') as f_err_log:
                f_err_log.write(f"\n--- MAIN EXECUTION ERROR ({timestamp}) ---\n{error_message_short}\n{detailed_error_message}\n--- END ERROR ---\n")
            QMessageBox.critical(None, "خطای بحرانی در برنامه", f"یک خطای پیش‌بینی نشده و جدی در اجرای برنامه رخ داد.\nجزئیات:\n{str(e_main)[:500]}...\n\nاطلاعات کامل خطا در فایل زیر ذخیره شد:\n{log_path_fallback}")
        except Exception as e_log_fallback:
            print(f"خطا در ذخیره لاگ بحرانی در فایل: {e_log_fallback}")
            QMessageBox.critical(None, "خطای بحرانی در برنامه", f"یک خطای پیش‌بینی نشده و جدی در اجرای برنامه رخ داد.\nجزئیات:\n{str(e_main)[:500]}...\n\nهمچنین امکان ذخیره جزئیات کامل خطا در فایل لاگ وجود نداشت.")
        exit_code = 1
    finally:
        final_log_message = f"برنامه {constants.APP_NAME} با کد خروج {exit_code} بسته شد."
        # تلاش برای لاگ‌گیری نهایی اگر آبجکت برنامه و متد لاگ هنوز موجود باشند
        if translator_app_ui and hasattr(translator_app_ui, '_log') and callable(translator_app_ui._log):
            try:
                translator_app_ui._log(final_log_message, constants.LOG_LEVEL_APP_LIFECYCLE)
            except Exception: # اگر _log در این مرحله کار نکند (مثلاً config_manager از بین رفته باشد)
                print(f"لاگ نهایی (چاپ مستقیم): {final_log_message}")
        else:
            print(f"لاگ نهایی (چاپ مستقیم): {final_log_message}")
        
        # اطمینان از خروج کامل برنامه (مخصوصاً اگر نخ‌هایی هنوز در حال اجرا باشند)
        # این معمولاً لازم نیست اگر همه چیز به درستی مدیریت شده باشد، اما برای اطمینان.
        # app.quit() # معمولاً app.exec() این کار را انجام می‌دهد.
        print(f"خروج از برنامه {constants.APP_NAME}.")
        sys.exit(exit_code)


if __name__ == '__main__':
    main()