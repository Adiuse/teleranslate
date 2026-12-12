# PyQtApp/main_app.py

import sys
import os
import asyncio
import uuid
import datetime
# import websockets # اگر مستقیما استفاده نمی‌شود، می‌توان حذف کرد. در فایل فعلی شما import شده بود.

import qtinter # این معمولاً باید جزو اولین importهای مربوط به Qt/asyncio باشد

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QMessageBox, QSplitter, QInputDialog, QLineEdit
)
from PyQt6.QtCore import pyqtSlot, QTimer, pyqtSignal, Qt

# وارد کردن ثابت‌ها و ابزارهای کمکی
from . import constants # فایل constants.py در پوشه PyQtApp
from .utils import log_to_console_and_file # فایل utils.py در پوشه PyQtApp

# وارد کردن مدیران و کنترل‌کننده‌ها
from .config_manager import ConfigManager # فایل config_manager.py در پوشه PyQtApp
from .database_manager import DatabaseManager # فایل database_manager.py در پوشه PyQtApp
from .websocket_manager import WebSocketManager # فایل websocket_manager.py در پوشه PyQtApp
from .translation.translation_handler import TranslationHandler # فایل translation_handler.py در پوشه PyQtApp/translation/

# --- وارد کردن TelegramManager و کلاس‌های خطای آن ---
from .telegram_manager import TelegramManager, AuthenticationError, ProxyError, TelegramManagerError # فایل telegram_manager.py در پوشه PyQtApp

# --- وارد کردن تمام اجزای UI ---
# مطمئن شوید که مسیر و نام فایل‌ها و کلاس‌ها دقیقاً با پروژه شما مطابقت دارد.
from .ui_components.top_bar_widget import TopBarWidget
from .ui_components.message_area_widget import MessageAreaWidget
from .ui_components.input_area_widget import InputAreaWidget
from .ui_components.log_display_widget import LogDisplayWidget
from .ui_components.settings_dialog import SettingsDialog
from .ui_components.chat_sidebar_widget import ChatSidebarWidget # <--- این برای رفع خطای قبلی ضروری است
from .ui_components.emoji_picker_dialog import EmojiPickerDialog



class LocalTranslatorApp(QMainWindow):
    log_message_to_widget_signal = pyqtSignal(str)
    telegram_connection_status_signal = pyqtSignal(str) # سیگنال برای وضعیت کلی
    telegram_user_info_signal = pyqtSignal(bool, str) # سیگنال برای (is_connected, username)

    def __init__(self):
        super().__init__()

        # --- 1. تنظیمات اولیه و لاگ ---
        try:
            self.config_manager = ConfigManager(constants.APP_COMPANY, constants.APP_NAME)
        except RuntimeError as e:
            QMessageBox.critical(self, "خطای بحرانی در تنظیمات", f"امکان مقداردهی اولیه تنظیمات وجود ندارد: {e}\nبرنامه بسته خواهد شد.")
            sys.exit(1)
        self._log(f"برنامه {constants.APP_NAME} شروع به کار کرد.", constants.LOG_LEVEL_INFO)
        self._log(f"مسیر فایل لاگ: {self.config_manager.get_log_filepath()}", constants.LOG_LEVEL_DEBUG)

        # --- مقداردهی اولیه TelegramManager ---
        self.telegram_manager = None
        self._initialize_telegram_manager() # فراخوانی متد جداگانه برای خوانایی

        # --- 2. راه‌اندازی مدیر پایگاه داده ---
        try:
            self.db_manager = DatabaseManager(
                db_path=self.config_manager.get_db_path(),
                logger_callback=self._log
            )
        except RuntimeError as e:
            self._log(f"خطای بحرانی در راه‌اندازی پایگاه داده: {e}", constants.LOG_LEVEL_CRITICAL)
            QMessageBox.critical(self, "خطای پایگاه داده", f"امکان راه‌اندازی پایگاه داده وجود ندارد: {e}\nبرنامه بسته خواهد شد.")
            sys.exit(1)

        # --- 3. مقداردهی اولیه مدیران اصلی (WebSocket, Translation) ---
        self.websocket_manager = WebSocketManager(
            host=constants.WEBSOCKET_HOST,
            port=self.config_manager.get_websocket_port(),
            parent=self
        )
        self.translation_handler = TranslationHandler(
            config_manager=self.config_manager,
            db_manager=self.db_manager,
            parent=self
        )

        # --- 4. مقداردهی اولیه اجزای UI ---
        self._init_ui_components()
        self._setup_main_window_layout()

        # --- 5. اتصال سیگنال‌ها ---
        self._setup_connections()

        # --- 6. تنظیمات نهایی و شروع سرویس‌ها ---
        self._log("رابط کاربری و اتصالات اولیه تنظیم شدند.", constants.LOG_LEVEL_INFO)
        self._websocket_server_task = None
        self.start_websocket_server()

        self.current_selected_chat_id = None
        self.current_selected_chat_title = "هیچ چتی انتخاب نشده"
        self.current_active_telegram_web_info = None

        self.top_bar_widget.update_active_chat(None, None)
        self.top_bar_widget.set_chat_control_buttons_enabled(False)
        self.input_area_widget.set_enabled_input(False)
        
        # به‌روزرسانی اولیه دکمه تلگرام
        if self.telegram_manager and self.telegram_manager.is_connected():
             # این حالت کم پیش می‌آید در شروع اولیه مگر اینکه session از قبل معتبر باشد
            asyncio.create_task(self._check_initial_telegram_connection())
        else:
            self.top_bar_widget.update_telegram_button_status(False)
            self.telegram_connection_status_signal.emit("آماده اتصال")


        self._load_and_populate_sidebar()

        self.emoji_picker = EmojiPickerDialog(self)

        self._log("تمام ماژول‌ها و اجزا مقداردهی اولیه شدند. برنامه آماده است.", constants.LOG_LEVEL_INFO)

    def _initialize_telegram_manager(self):
        """مقداردهی اولیه TelegramManager با خواندن تنظیمات از QSettings در ConfigManager
           بر اساس نام کلیدهای استفاده شده در settings_dialog.py به‌روز شده."""
        try:
            # خواندن اطلاعات API تلگرام از QSettings
            # این نام کلیدها باید دقیقاً با نام‌هایی که در SettingsDialog برای ذخیره‌سازی استفاده می‌شود، مطابقت داشته باشد.
            api_id_str = self.config_manager.settings.value("Telegram/api_id", "", type=str)
            api_hash = self.config_manager.settings.value("Telegram/api_hash", "", type=str)
            phone_number = self.config_manager.settings.value("Telegram/phone_number", "", type=str)

            if not all([api_id_str.strip(), api_hash.strip(), phone_number.strip()]):
                self._log("اطلاعات API تلگرام (api_id, api_hash, phone_number) به طور کامل در تنظیمات یافت نشد یا خالی است.", constants.LOG_LEVEL_WARN)
                self.telegram_manager = None # اطمینان از None بودن
                return

            api_id = int(api_id_str)

            proxy_config_dict = None
            # خواندن وضعیت فعال بودن پروکسی
            # SettingsDialog مقدار "TelegramProxy/enabled" را به صورت bool ذخیره می‌کند.
            proxy_is_enabled = self.config_manager.settings.value("TelegramProxy/enabled", False, type=bool)

            if proxy_is_enabled:
                proxy_type = self.config_manager.settings.value("TelegramProxy/type", "socks5", type=str)
                proxy_addr = self.config_manager.settings.value("TelegramProxy/address", "127.0.0.1", type=str)
                # پورت پروکسی به صورت رشته ذخیره شده و خوانده می‌شود، سپس به int تبدیل می‌شود.
                proxy_port_str = self.config_manager.settings.value("TelegramProxy/port", "1080", type=str)
                proxy_username = self.config_manager.settings.value("TelegramProxy/username", "", type=str)
                proxy_password = self.config_manager.settings.value("TelegramProxy/password", "", type=str)

                if not proxy_addr.strip() or not proxy_port_str.strip():
                    self._log("تنظیمات پروکسی تلگرام (آدرس یا پورت) ناقص است، با وجود اینکه پروکسی فعال شده است. پروکسی نادیده گرفته می‌شود.", constants.LOG_LEVEL_WARN)
                else:
                    try:
                        proxy_port = int(proxy_port_str)
                        if not (1 <= proxy_port <= 65535): # اعتبارسنجی پورت
                            raise ValueError("Proxy port out of valid range 1-65535")

                        proxy_config_dict = {'proxy_type': proxy_type, 'addr': proxy_addr, 'port': proxy_port}
                        if proxy_username.strip():
                            proxy_config_dict['username'] = proxy_username
                        # برای رمز عبور، حتی اگر فقط فاصله باشد، ممکن است معتبر باشد، پس strip نمی‌کنیم مگر اینکه بخواهیم.
                        # در SettingsDialog، رمز عبور بدون strip ذخیره شده است.
                        if proxy_password: # اگر رشته خالی نباشد
                            proxy_config_dict['password'] = proxy_password
                        self._log(f"تنظیمات پروکسی تلگرام با موفقیت خوانده و اعمال شد: {proxy_config_dict}", constants.LOG_LEVEL_DEBUG)
                    except ValueError as ve:
                        self._log(f"پورت پروکسی نامعتبر: '{proxy_port_str}'. خطا: {ve}. پروکسی نادیده گرفته می‌شود.", constants.LOG_LEVEL_ERROR)
            
            self.telegram_manager = TelegramManager(
                api_id=api_id,
                api_hash=api_hash,
                phone_number=phone_number,
                session_name=f'{constants.APP_NAME.lower()}_telegram_session',
                proxy_config=proxy_config_dict
            )
            self._log("نمونه TelegramManager با موفقیت ایجاد و مقداردهی اولیه شد.", constants.LOG_LEVEL_INFO)

        except ValueError as ve_main: # برای خطای تبدیل api_id
            self._log(f"خطا در مقداردهی اولیه TelegramManager: مقدار عددی API ID نامعتبر است. '{api_id_str}'. خطا: {ve_main}", constants.LOG_LEVEL_CRITICAL)
            QMessageBox.critical(self, "خطای تنظیمات تلگرام", f"مقدار API ID تلگرام نامعتبر است: '{api_id_str}'. لطفاً تنظیمات برنامه را بررسی کنید.")
            self.telegram_manager = None
        except Exception as e:
            self._log(f"خطای پیش‌بینی نشده در مقداردهی اولیه TelegramManager: {type(e).__name__}: {e}", constants.LOG_LEVEL_CRITICAL)
            import traceback
            self._log(traceback.format_exc(), constants.LOG_LEVEL_DEBUG)
            self.telegram_manager = None

    async def _check_initial_telegram_connection(self):
        """بررسی وضعیت اتصال تلگرام در شروع برنامه اگر session معتبر باشد."""
        if self.telegram_manager and self.telegram_manager.is_connected():
            try:
                me = await self.telegram_manager.get_me()
                username = me.username if me and hasattr(me, 'username') and me.username else (me.first_name if me and hasattr(me, 'first_name') else "کاربر")
                self.telegram_user_info_signal.emit(True, username)
                self.telegram_connection_status_signal.emit(f"متصل به عنوان {username}")
            except Exception as e:
                self._log(f"خطا در بررسی اتصال اولیه تلگرام: {e}", constants.LOG_LEVEL_WARN)
                self.telegram_user_info_signal.emit(False, "")
                self.telegram_connection_status_signal.emit("نیاز به اتصال مجدد")
        else:
            self.telegram_user_info_signal.emit(False, "")
            # self.telegram_connection_status_signal.emit("آماده اتصال") # این در __init__ تنظیم می‌شود

    def _log(self, message: str, level: str = constants.LOG_LEVEL_INFO):
        log_to_console_and_file(
            message=message,
            level=level,
            log_filepath=self.config_manager.get_log_filepath() if hasattr(self, 'config_manager') else None,
        )
        if hasattr(self, 'log_display_widget') and self.log_display_widget:
            timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            log_entry = f"[{timestamp}] [{level}] {message}"
            try:
                self.log_message_to_widget_signal.emit(log_entry)
            except RuntimeError as e:
                print(f"[LOG EMIT ERROR] {e}")
                print(f"[Fallback Log] {log_entry}")

    def _init_ui_components(self):
        self.chat_sidebar_widget = ChatSidebarWidget(self)
        self.top_bar_widget = TopBarWidget(self)
        self.message_area_widget = MessageAreaWidget(self)
        self.input_area_widget = InputAreaWidget(self)
        self.log_display_widget = LogDisplayWidget(self)
        self.log_display_widget.set_maximum_height(150)

    def _setup_connections(self):
        # WebSocketManager
        self.websocket_manager.log_message_signal.connect(self._log)
        self.websocket_manager.server_status_changed.connect(self._handle_websocket_server_status)
        self.websocket_manager.active_chat_info_signal.connect(self._handle_active_chat_change)
        self.websocket_manager.new_message_signal.connect(self._handle_new_telegram_message)
        self.websocket_manager.chat_switch_status_received.connect(self._handle_chat_switch_status)

        # TranslationHandler
        self.translation_handler.log_message_signal.connect(self._log)
        self.translation_handler.translation_status_update.connect(self._handle_translation_status_update)
        self.translation_handler.translation_completed.connect(self._handle_translation_completed)
        self.translation_handler.translation_failed.connect(self._handle_translation_failed)

        # UI Components
        self.top_bar_widget.settings_button_clicked.connect(self._open_settings_dialog)
        self.top_bar_widget.translate_all_untranslated_requested.connect(self._on_translate_all_requested)
        self.top_bar_widget.translate_recent_untranslated_requested.connect(self._on_translate_recent_requested)
        self.top_bar_widget.clear_chat_translations_requested.connect(self._handle_clear_current_chat_translations)
        # --- اتصال دکمه تلگرام از TopBarWidget ---
        self.top_bar_widget.connect_telegram_button_clicked.connect(self._handle_connect_disconnect_telegram)

        self.input_area_widget.send_message_requested.connect(self._handle_send_user_message_from_pyqt)
        self.chat_sidebar_widget.chat_selected_signal.connect(self._handle_chat_selected_from_sidebar)
        self.log_message_to_widget_signal.connect(self.log_display_widget.append_log_message)
        self.input_area_widget.emoji_button_clicked.connect(self.show_emoji_picker)
        if hasattr(self, 'emoji_picker'):
            self.emoji_picker.emoji_selected.connect(self.insert_emoji_in_input)

        # --- سیگنال‌های مربوط به تلگرام ---
        self.telegram_connection_status_signal.connect(self._update_telegram_status_bar_message)
        self.telegram_user_info_signal.connect(self.top_bar_widget.update_telegram_button_status)


    def _setup_main_window_layout(self):
        self.setWindowTitle(f"{constants.APP_NAME} (v{constants.APP_VERSION})")
        self.setGeometry(100, 100, 950, 700)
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
        main_content_layout.addWidget(self.message_area_widget, 1)
        main_content_layout.addWidget(self.input_area_widget)
        main_content_layout.addWidget(self.log_display_widget)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self.chat_sidebar_widget)
        splitter.addWidget(main_content_widget)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 3)
        main_horizontal_layout.addWidget(splitter)
        self.status_bar = self.statusBar()
        self.status_bar.showMessage("برنامه آماده است.")

    def _load_and_populate_sidebar(self):
        self._log("در حال بارگذاری لیست چت‌ها از دیتابیس برای سایدبار...", constants.LOG_LEVEL_INFO)
        if self.db_manager:
            all_chats = self.db_manager.get_all_chats(order_by="last_interaction_timestamp DESC")
            self.chat_sidebar_widget.populate_chats(all_chats)
            self._log(f"{len(all_chats)} چت در سایدبار بارگذاری شد.", constants.LOG_LEVEL_DEBUG)

    @pyqtSlot(str, str)
    def _handle_chat_selected_from_sidebar(self, selected_chat_id: str, selected_chat_title: str):
        self._log(f"چت '{selected_chat_title}' (ID: {selected_chat_id}) از سایدبار انتخاب شد.", constants.LOG_LEVEL_UI)
        self.current_selected_chat_id = selected_chat_id
        self.current_selected_chat_title = selected_chat_title
        self.message_area_widget.clear_all_messages()
        self._load_and_display_messages_for_chat(selected_chat_id)
        self.chat_sidebar_widget.highlight_chat(selected_chat_id)
        is_different_from_web_active = True
        current_web_chat_id = None
        if self.current_active_telegram_web_info:
            current_web_chat_id = self.current_active_telegram_web_info.get('id')
            if str(current_web_chat_id) == str(selected_chat_id):
                is_different_from_web_active = False
        if is_different_from_web_active:
            self._log(f"چت انتخاب شده ({selected_chat_id}) با چت فعال در تلگرام وب ({current_web_chat_id}) متفاوت است. ارسال درخواست تغییر چت...", constants.LOG_LEVEL_ACTION)
            if self.db_manager:
                chat_data = self.db_manager.get_chat_info(selected_chat_id)
                target_url = chat_data.get('url') if chat_data else None
                if target_url:
                    request_id = str(uuid.uuid4())
                    if self.websocket_manager.send_switch_chat_request(target_url, request_id):
                        self.status_bar.showMessage(f"درخواست تغییر چت به '{selected_chat_title}' ارسال شد...", 5000)
                    else:
                        self.status_bar.showMessage(f"خطا در ارسال درخواست تغییر چت به '{selected_chat_title}'. اتصال WebSocket را بررسی کنید.", 8000)
                        self._log(f"ارسال درخواست تغییر چت برای URL {target_url} ناموفق بود.", constants.LOG_LEVEL_ERROR)
                else:
                    self._log(f"URL برای چت {selected_chat_id} در دیتابیس یافت نشد. امکان ارسال درخواست تغییر چت وجود ندارد.", constants.LOG_LEVEL_ERROR)
                    self.status_bar.showMessage(f"خطا: URL برای چت '{selected_chat_title}' یافت نشد.", 8000)
            else:
                 self._log("مدیر پایگاه داده در دسترس نیست.", constants.LOG_LEVEL_ERROR)
        else:
            self._log("چت انتخاب شده همان چت فعال در تلگرام وب است. نیازی به ارسال درخواست تغییر نیست.", constants.LOG_LEVEL_DEBUG)
            can_input = self.websocket_manager.current_client is not None
            self.input_area_widget.set_enabled_input(can_input)
            self.top_bar_widget.set_chat_control_buttons_enabled(True)
        if self.db_manager:
            self.db_manager.update_chat_last_interaction(selected_chat_id)

    def start_websocket_server(self):
        if self._websocket_server_task and not self._websocket_server_task.done():
            self._log("تلاش برای شروع سرور WebSocket در حالی که یک تسک از قبل فعال است.", constants.LOG_LEVEL_WARN)
            return
        self._websocket_server_task = self.websocket_manager.start_server_task()
        if self._websocket_server_task:
            self._log("تسک سرور WebSocket ایجاد و برای اجرا زمان‌بندی شد.", constants.LOG_LEVEL_WS_SERVER)
        else:
            self._log("ایجاد تسک سرور WebSocket ناموفق بود.", constants.LOG_LEVEL_CRITICAL)
            QMessageBox.critical(self, "خطای WebSocket", "ایجاد تسک سرور WebSocket ناموفق بود.")

    def stop_websocket_server(self):
        self._log("درخواست توقف سرور WebSocket...", constants.LOG_LEVEL_WS_SERVER)
        self.websocket_manager.stop_server_task()
        self._websocket_server_task = None

    @pyqtSlot(str)
    def _handle_websocket_server_status(self, status_message: str):
        self.top_bar_widget.update_websocket_status(status_message)
        is_connected = "کلاینت متصل" in status_message
        can_input = self.websocket_manager.current_client is not None
        self.input_area_widget.set_enabled_input(can_input)
        if is_connected:
            self._log("ارتباط WebSocket برقرار شد.", constants.LOG_LEVEL_INFO)
        elif "خطا" in status_message:
             self._log(f"خطای WebSocket: {status_message}", constants.LOG_LEVEL_ERROR)

    @pyqtSlot(dict)
    def _handle_active_chat_change(self, chat_info: dict):
        new_chat_id = str(chat_info.get("id"))
        new_chat_title = chat_info.get("title", "چت ناشناس")
        new_chat_type = chat_info.get("type", constants.CHAT_TYPE_UNKNOWN)
        new_chat_url = chat_info.get("url")
        self._log(f"افزونه گزارش داد چت فعال در تلگرام وب تغییر کرد به: '{new_chat_title}' (ID: {new_chat_id}, Type: {new_chat_type})", constants.LOG_LEVEL_INFO)
        self.current_active_telegram_web_info = chat_info
        current_timestamp = int(datetime.datetime.now(datetime.timezone.utc).timestamp())
        if self.db_manager:
            self.db_manager.upsert_chat_info(
                chat_id=new_chat_id, title=new_chat_title, chat_type=new_chat_type,
                url=new_chat_url, last_interaction_timestamp=current_timestamp
            )
            self.chat_sidebar_widget.add_chat_item(
                chat_id=new_chat_id, title=new_chat_title, chat_type=new_chat_type,
                last_interaction_timestamp=current_timestamp,
                select_item=(new_chat_id == self.current_selected_chat_id), add_to_top=True
            )
        display_title = new_chat_title
        self.top_bar_widget.update_active_chat(display_title, new_chat_type)
        if new_chat_id == self.current_selected_chat_id:
            self.top_bar_widget.set_chat_control_buttons_enabled(True)
            can_input = self.websocket_manager.current_client is not None
            self.input_area_widget.set_enabled_input(can_input)
            self.chat_sidebar_widget.highlight_chat(new_chat_id)

    @pyqtSlot(dict)
    def _handle_new_telegram_message(self, msg_payload: dict):
        gumid = msg_payload.get("gumid")
        chat_id_of_message = str(msg_payload.get("chat_id"))
        chat_type_of_message = msg_payload.get("chat_type", constants.CHAT_TYPE_UNKNOWN)
        if not gumid or not chat_id_of_message:
            self._log(f"پیام تلگرام دریافتی فاقد GUMID یا chat_id است: {msg_payload}", constants.LOG_LEVEL_ERROR)
            return
        self._log(f"پردازش پیام دریافتی {gumid} برای چت {chat_id_of_message} (Type: {chat_type_of_message}). عکس دارد: {'بله' if msg_payload.get('image_data_url') else 'خیر'}", constants.LOG_LEVEL_DEBUG)
        db_data = {
            "gumid": gumid, "chat_id": chat_id_of_message, "sender": msg_payload.get("sender"),
            "message_text": msg_payload.get("message_text"), "image_data_url": msg_payload.get("image_data_url"),
            "translated_message": msg_payload.get("translated_message"), "direction": msg_payload.get("direction", "incoming"),
            "timestamp": msg_payload.get("timestamp", datetime.datetime.now(datetime.timezone.utc).isoformat()),
            "source_lang": msg_payload.get("source_lang"), "target_lang": msg_payload.get("target_lang"),
            "translation_timestamp": msg_payload.get("translation_timestamp")
        }
        if self.db_manager:
            self.db_manager.upsert_message_data(db_data)
            last_preview = db_data["message_text"] if db_data["message_text"] else ("[عکس]" if db_data["image_data_url"] else "[پیام بدون متن]")
            interaction_time = int(datetime.datetime.fromisoformat(db_data["timestamp"].replace("Z", "+00:00")).timestamp()) if db_data["timestamp"] else int(datetime.datetime.now(datetime.timezone.utc).timestamp())
            chat_info_for_update = self.db_manager.get_chat_info(chat_id_of_message)
            chat_title_for_update = chat_info_for_update.get("title", "چت ناشناس") if chat_info_for_update else "چت ناشناس"
            if not chat_info_for_update or chat_info_for_update.get('chat_type') != chat_type_of_message:
                 self.db_manager.upsert_chat_info(
                     chat_id=chat_id_of_message, title=chat_title_for_update, chat_type=chat_type_of_message,
                     last_interaction_timestamp=interaction_time, last_message_preview=last_preview[:50]
                 )
                 chat_info_for_sidebar = self.db_manager.get_chat_info(chat_id_of_message)
            else:
                 self.db_manager.update_chat_last_interaction(
                     chat_id=chat_id_of_message, timestamp=interaction_time, last_message_preview=last_preview[:50]
                 )
                 chat_info_for_sidebar = chat_info_for_update
                 chat_info_for_sidebar['last_interaction_timestamp'] = interaction_time
                 chat_info_for_sidebar['last_message_preview'] = last_preview[:50]
            if chat_info_for_sidebar:
                 self.chat_sidebar_widget.add_chat_item(
                    chat_id=chat_id_of_message, title=chat_info_for_sidebar.get("title", "چت ناشناس"),
                    chat_type=chat_info_for_sidebar.get("chat_type", constants.CHAT_TYPE_UNKNOWN),
                    last_interaction_timestamp=interaction_time, last_message_preview=last_preview[:50],
                    unread_count=0, select_item=False, add_to_top=True
                )
        if chat_id_of_message == self.current_selected_chat_id:
            ui_message_data = self.db_manager.get_message_data_by_gumid(gumid) if self.db_manager else db_data
            if ui_message_data:
                 self.message_area_widget.add_or_update_message(ui_message_data)
            if ui_message_data and ui_message_data.get("message_text") and not ui_message_data.get("translated_message"):
                if ui_message_data.get("source_lang") != ui_message_data.get("target_lang") and \
                   ui_message_data.get("source_lang") != "unknown" and \
                   len(ui_message_data.get("message_text", "")) > 1 :
                    self._log(f"پیام {gumid} از چت فعال نیاز به ترجمه دارد.", constants.LOG_LEVEL_ACTION)
                    data_for_translation_module = {"gumid": gumid, "message": ui_message_data.get("message_text"), "chat_id": chat_id_of_message}
                    self.translation_handler.add_to_translation_queue(gumid, data_for_translation_module)
                else:
                    self._log(f"پیام {gumid} نیاز به ترجمه ندارد.", constants.LOG_LEVEL_DEBUG)
        else:
            self._log(f"پیام {gumid} برای چت غیرفعال در PyQt ({chat_id_of_message}) دریافت شد.", constants.LOG_LEVEL_INFO)

    @pyqtSlot(str)
    def _handle_send_user_message_from_pyqt(self, user_text: str):
         if not self.current_selected_chat_id:
             QMessageBox.warning(self, "چت انتخاب نشده", "لطفاً ابتدا یک چت از سایدبار انتخاب کنید.")
             return
         if not self.websocket_manager.current_client:
             QMessageBox.warning(self, "WebSocket متصل نیست", "اتصال با افزونه برقرار نیست.")
             return
         self._log(f"کاربر درخواست ارسال پیام: '{user_text}' به چت {self.current_selected_chat_id}", constants.LOG_LEVEL_INFO)
         gumid = f"pyqt_local_{uuid.uuid4().hex[:12]}"
         timestamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
         target_lang = self.config_manager.get_setting('Translation', 'target_language_outgoing', 'fa')
         message_to_save_and_display = {
             "gumid": gumid, "chat_id": self.current_selected_chat_id, "sender": "me_pyqt",
             "message_text": user_text, "image_data_url": None,
             "translated_message": None if target_lang and target_lang != 'none' else user_text, # 'none' for no translation
             "direction": "outgoing_from_pyqt", "timestamp": timestamp, "source_lang": "fa", # Assuming Persian input
             "target_lang": target_lang if target_lang != 'none' else "fa", 
             "translation_timestamp": None
         }
         if self.db_manager:
            self.db_manager.upsert_message_data(message_to_save_and_display)
         self.message_area_widget.add_or_update_message(message_to_save_and_display)
         self.input_area_widget.clear_input()
         if target_lang and target_lang != 'none':
             message_to_save_and_display["translated_message"] = "[درحال آماده‌سازی برای ترجمه...]"
             self.message_area_widget.add_or_update_message(message_to_save_and_display)
             data_for_translation_module = {
                 "gumid": gumid, "message": user_text,
                 "chat_id": self.current_selected_chat_id, "target_lang": target_lang
             }
             self.translation_handler.add_to_translation_queue(gumid, data_for_translation_module)
         else:
              self._log(f"زبان مقصد برای پیام‌های ارسالی تنظیم نشده یا none است، پیام {gumid} فقط ذخیره و نمایش داده شد.", constants.LOG_LEVEL_INFO)


    def _load_and_display_messages_for_chat(self, chat_id: str):
        if not self.db_manager: return
        self._log(f"بارگذاری پیام‌ها برای چت {chat_id} از DB...", constants.LOG_LEVEL_DB_QUERY)
        messages_from_db = self.db_manager.get_messages_for_chat(
            chat_id, limit=constants.MAX_MESSAGES_TO_LOAD_PER_CHAT, sort_order="ASC"
        )
        if messages_from_db:
            self._log(f"{len(messages_from_db)} پیام برای چت {chat_id} از DB بارگذاری و نمایش داده می‌شود.", constants.LOG_LEVEL_INFO)
            for msg_data in messages_from_db:
                self.message_area_widget.add_or_update_message(msg_data, on_load=True)
            QTimer.singleShot(100, self.message_area_widget.scroll_to_bottom)
        else:
            self._log(f"هیچ پیامی برای چت {chat_id} در DB یافت نشد.", constants.LOG_LEVEL_INFO)

    @pyqtSlot()
    def _on_translate_all_requested(self):
        if not self.current_selected_chat_id:
            self.status_bar.showMessage("هیچ چتی برای ترجمه انتخاب نشده است.", 5000)
            return
        self._log(f"درخواست ترجمه تمام پیام‌های ترجمه نشده برای چت: {self.current_selected_chat_title} ({self.current_selected_chat_id})", constants.LOG_LEVEL_ACTION)
        untranslated_messages = self.db_manager.get_all_untranslated_messages_for_chat(self.current_selected_chat_id)
        if not untranslated_messages:
            self.status_bar.showMessage(f"هیچ پیام ترجمه نشده‌ای برای چت '{self.current_selected_chat_title}' یافت نشد.", 5000)
            return
        count = 0
        default_target_lang = self.config_manager.get_setting('Translation', 'target_language_incoming', fallback_value='fa')
        for msg_data in untranslated_messages:
            if msg_data.get("message_text", "").strip(): # Changed "message" to "message_text"
                if "target_lang" not in msg_data or not msg_data["target_lang"]:
                     msg_data["target_lang"] = default_target_lang
                self.translation_handler.add_to_translation_queue(msg_data["gumid"], msg_data)
                count += 1
        if count > 0:
            self.status_bar.showMessage(f"{count} پیام برای ترجمه به صف اضافه شد.", 5000)
        else:
             self.status_bar.showMessage(f"هیچ پیام متنی برای ترجمه (از همه موارد) در این چت یافت نشد.", 5000)

    @pyqtSlot()
    def _on_translate_recent_requested(self):
        num_recent = constants.NUM_RECENT_MESSAGES_FOR_BULK_TRANSLATE if hasattr(constants, 'NUM_RECENT_MESSAGES_FOR_BULK_TRANSLATE') else 50
        if not self.current_selected_chat_id:
            self.status_bar.showMessage("هیچ چتی برای ترجمه انتخاب نشده است.", 5000)
            return
        self._log(f"درخواست ترجمه پیام‌های ترجمه نشده در {num_recent} پیام آخر برای چت: {self.current_selected_chat_title} ({self.current_selected_chat_id})", constants.LOG_LEVEL_ACTION)
        last_n_messages = self.db_manager.get_last_n_messages_for_chat_with_translation_status(self.current_selected_chat_id, num_recent)
        if not last_n_messages:
            self.status_bar.showMessage(f"هیچ پیامی در {num_recent} پیام آخر چت '{self.current_selected_chat_title}' یافت نشد.", 5000)
            return
        untranslated_to_queue = []
        for msg_data in last_n_messages:
            if not msg_data.get("translated_message", "").strip() and msg_data.get("message_text", "").strip(): # Changed "message" to "message_text"
                untranslated_to_queue.append(msg_data)
        if not untranslated_to_queue:
            self.status_bar.showMessage(f"در {num_recent} پیام آخر، مورد متنی ترجمه نشده‌ای یافت نشد.", 5000)
            return
        count = 0
        default_target_lang = self.config_manager.get_setting('Translation', 'target_language_incoming', fallback_value='fa')
        for msg_data in untranslated_to_queue:
            if "target_lang" not in msg_data or not msg_data["target_lang"]:
                 msg_data["target_lang"] = default_target_lang
            self.translation_handler.add_to_translation_queue(msg_data["gumid"], msg_data)
            count += 1
        self.status_bar.showMessage(f"{count} پیام برای ترجمه به صف اضافه شد.", 5000)

    @pyqtSlot()
    def _handle_clear_current_chat_translations(self):
        if not self.current_selected_chat_id:
            QMessageBox.information(self, "توجه", "هیچ چتی برای پاکسازی انتخاب نشده است.")
            return
        reply = QMessageBox.question(self, "تایید پاکسازی",
                                     f"آیا از پاکسازی تمام پیام‌های ذخیره شده برای چت '{self.current_selected_chat_title}' مطمئن هستید؟\nاین عمل غیرقابل بازگشت است.",
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            if self.db_manager and self.db_manager.delete_translations_for_chat(self.current_selected_chat_id):
                self._log(f"تمام پیام‌های چت {self.current_selected_chat_id} ({self.current_selected_chat_title}) از DB پاک شدند.", constants.LOG_LEVEL_DB_ACTION)
                self.message_area_widget.clear_all_messages()
                QMessageBox.information(self, "موفقیت", f"پیام‌های چت '{self.current_selected_chat_title}' با موفقیت پاک شدند.")
                self.db_manager.update_chat_last_interaction(
                    self.current_selected_chat_id, last_message_preview="[پیام‌ها پاک شدند]"
                )
                self.chat_sidebar_widget.update_chat_item_preview(self.current_selected_chat_id, "[پیام‌ها پاک شدند]")
            else:
                self._log(f"خطا در پاکسازی پیام‌های چت {self.current_selected_chat_id} از DB.", constants.LOG_LEVEL_DB_ERROR)
                QMessageBox.critical(self, "خطا", "خطا در پاکسازی پیام‌ها از پایگاه داده.")

    @pyqtSlot(str)
    def _handle_translation_status_update(self, status_message: str):
        self.status_bar.showMessage(status_message, 5000)

    @pyqtSlot(dict)
    def _handle_translation_completed(self, completed_msg_data: dict):
         gumid = completed_msg_data.get("gumid")
         translated_text = completed_msg_data.get("translated_message")
         self._log(f"ترجمه برای GUMID {gumid} تکمیل شد.", constants.LOG_LEVEL_SUCCESS)
         db_message_data = self.db_manager.get_message_data_by_gumid(gumid) if self.db_manager else None
         if not db_message_data:
             self._log(f"خطا: داده‌های اصلی پیام {gumid} یافت نشد.", constants.LOG_LEVEL_ERROR)
             db_message_data = {"gumid": gumid, "chat_id": completed_msg_data.get("chat_id", "unknown")}
         db_message_data["translated_message"] = translated_text
         db_message_data["translation_timestamp"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
         if self.db_manager:
            self.db_manager.upsert_message_data(db_message_data)
         if db_message_data.get("chat_id") == self.current_selected_chat_id:
             self.message_area_widget.add_or_update_message(db_message_data)
         if db_message_data.get("direction") == "outgoing_from_pyqt":
            db_message_data["direction"] = "outgoing_to_telegram" # Update status
            if self.db_manager:
                 self.db_manager.upsert_message_data(db_message_data) # Save updated status
            payload_for_background = {
                "type": constants.WS_MSG_TYPE_SEND_TRANSLATED,
                "payload": {
                    "gumid": gumid, "chat_id": db_message_data.get("chat_id"),
                    "translated_text": translated_text
                }
            }
            if self.websocket_manager.send_message_from_qt_thread(payload_for_background):
                self._log(f"درخواست ارسال پیام ترجمه شده {gumid} به تلگرام ارسال شد.", constants.LOG_LEVEL_WS_MSG_OUT)
            else:
                self._log(f"خطا در ارسال پیام ترجمه شده {gumid} به تلگرام.", constants.LOG_LEVEL_ERROR)

    @pyqtSlot(str, str)
    def _handle_translation_failed(self, gumid: str, error_message: str):
        self._log(f"ترجمه برای GUMID {gumid} ناموفق بود: {error_message}", constants.LOG_LEVEL_ERROR)
        self.status_bar.showMessage(f"خطا در ترجمه پیام {gumid[:10]}...", 8000)
        message_data_to_update = self.db_manager.get_message_data_by_gumid(gumid) if self.db_manager else None
        if not message_data_to_update:
             message_data_to_update = {"gumid": gumid, "chat_id": self.current_selected_chat_id or "unknown"}
        message_data_to_update["translated_message"] = f"[خطا در ترجمه: {error_message[:100]}]"
        message_data_to_update["translation_timestamp"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        if self.db_manager:
            self.db_manager.upsert_message_data(message_data_to_update)
        if message_data_to_update.get("chat_id") == self.current_selected_chat_id:
            self.message_area_widget.add_or_update_message(message_data_to_update)

    def _open_settings_dialog(self):
        self._log("باز کردن دیالوگ تنظیمات...", constants.LOG_LEVEL_INFO)
        dialog = SettingsDialog(config_manager=self.config_manager, parent=self)
        try: dialog.settings_saved_signal.disconnect(self._handle_settings_saved)
        except TypeError: pass
        dialog.settings_saved_signal.connect(self._handle_settings_saved)
        dialog.exec()

    @pyqtSlot(bool)
    def _handle_settings_saved(self, websocket_port_changed: bool):
        self._log("تنظیمات با موفقیت ذخیره شد. بررسی نیاز به اعمال تغییرات...", constants.LOG_LEVEL_CONFIG)

        # --- بازنشانی TelegramManager در صورت تغییر تنظیمات مربوط به تلگرام ---
        # برای اطمینان از اعمال تغییرات API ID، شماره تلفن یا پروکسی،
        # باید TelegramManager را دوباره مقداردهی اولیه کنیم.

        # 1. ابتدا وضعیت اتصال فعلی را بررسی و در صورت نیاز قطع اتصال می‌کنیم
        # این کار باید به صورت async انجام شود، اما _handle_settings_saved یک اسلات sync است.
        # بنابراین، یک تسک برای قطع اتصال ایجاد می‌کنیم و منتظر آن نمی‌مانیم یا
        # بهتر است قبل از ایجاد نمونه جدید، اطمینان حاصل کنیم که نمونه قدیمی آزاد شده.
        
        previous_telegram_manager = self.telegram_manager
        is_previously_connected = False
        if previous_telegram_manager and previous_telegram_manager.is_connected():
            is_previously_connected = True
            self._log("تنظیمات تلگرام تغییر کرده و کلاینت متصل است. ابتدا قطع اتصال...", constants.LOG_LEVEL_INFO)
            # مستقیماً نمی‌توانیم await کنیم. تسک ایجاد می‌کنیم.
            # توجه: این قطع اتصال ممکن است قبل از مقداردهی اولیه جدید کامل نشود.
            # راه بهتر: در _initialize_telegram_manager جدید، ابتدا نمونه قبلی را disconnect کنیم.
            # یا اینکه یک فلگ بگذاریم که در اتصال بعدی، از تنظیمات جدید استفاده شود.
            # ساده‌ترین راه این است که نمونه را None کنیم و در صورت نیاز، کاربر مجدداً دکمه اتصال را بزند.
            # یا اگر می‌خواهیم خودکار باشد، باید پیچیده‌تر عمل کنیم.
            
            # برای سادگی فعلی: اگر متصل بود، فقط لاگ می‌کنیم و به کاربر اطلاع می‌دهیم
            # که برای اعمال کامل تغییرات تلگرام، ممکن است نیاز به اتصال مجدد دستی باشد
            # یا برنامه را طوری طراحی کنیم که اتصال قبلی را ببندد.
            asyncio.create_task(previous_telegram_manager.disconnect()) # تلاش برای قطع اتصال
            self.telegram_user_info_signal.emit(False, "") # به‌روزرسانی UI که دیگر متصل نیستیم
            self.telegram_connection_status_signal.emit("تنظیمات تغییر کرد، در حال قطع اتصال...")


        self._log("مقداردهی مجدد TelegramManager با تنظیمات جدید...", constants.LOG_LEVEL_INFO)
        self.telegram_manager = None # پاک کردن نمونه قبلی
        self._initialize_telegram_manager() # ایجاد نمونه جدید با تنظیمات به‌روز شده از ConfigManager

        if self.telegram_manager:
            self._log("TelegramManager با موفقیت با تنظیمات جدید مقداردهی اولیه شد.", constants.LOG_LEVEL_INFO)
            # اگر قبلاً متصل بودیم و تنظیمات هنوز معتبر هستند، می‌توانیم تلاش کنیم دوباره وصل شویم
            # اما این ممکن است تجربه کاربری گیج‌کننده‌ای باشد اگر مثلاً API ID اشتباه وارد شده باشد.
            # بهتر است به کاربر اجازه دهیم خودش دوباره دکمه اتصال را بزند.
            if is_previously_connected:
                 self.telegram_connection_status_signal.emit("تنظیمات به‌روز شد. لطفاً مجدد متصل شوید.")
                 QMessageBox.information(self, "تنظیمات تلگرام به‌روز شد",
                                         "تنظیمات مربوط به اتصال تلگرام تغییر کرده است. لطفاً برای اعمال کامل، مجدداً به تلگرام متصل شوید.")
            else:
                self.telegram_connection_status_signal.emit("آماده اتصال (تنظیمات جدید)")
            self.telegram_user_info_signal.emit(False, "") # در هر صورت، اتصال جدید برقرار نشده است

        elif previous_telegram_manager and self.telegram_manager is None:
            # اگر قبلا مدیر تلگرام داشتیم ولی حالا به خاطر تنظیمات ناقص نداریم
            self._log("TelegramManager پس از به‌روزرسانی تنظیمات، مقداردهی نشد (احتمالا اطلاعات ناقص است).", constants.LOG_LEVEL_WARN)
            self.telegram_user_info_signal.emit(False, "")
            self.telegram_connection_status_signal.emit("تنظیمات تلگرام ناقص")
            QMessageBox.warning(self, "تنظیمات تلگرام ناقص",
                                 "تنظیمات جدید تلگرام ناقص یا نامعتبر است. امکان اتصال به تلگرام وجود ندارد تا زمانی که اصلاح شوند.")
        # else: سایر حالات (مثلا از اول telegram_manager نداشته‌ایم و هنوز هم نداریم)

        # مدیریت تغییر پورت WebSocket (این بخش به تلگرام مستقیم ربطی ندارد)
        if websocket_port_changed:
            self._log("پورت WebSocket تغییر کرده است. ری‌استارت سرور WebSocket...", constants.LOG_LEVEL_WS_SERVER)
            QMessageBox.information(self, "تغییر پورت", "پورت WebSocket تغییر کرده است. سرور WebSocket راه‌اندازی مجدد خواهد شد.")
            self.stop_websocket_server()
            # نمونه websocket_manager باید با پورت جدید از config_manager ایجاد شود
            self.websocket_manager = WebSocketManager(
                host=constants.WEBSOCKET_HOST,
                port=self.config_manager.get_websocket_port(), # خواندن پورت جدید
                parent=self
            )
            # اتصال مجدد سیگنال‌های WebSocketManager (این بخش باید در یک متد جداگانه برای جلوگیری از تکرار کد باشد)
            self._reconnect_websocket_signals() # فرض می‌کنیم چنین متدی برای اتصال سیگنال‌ها وجود دارد
            self.start_websocket_server()
        else:
            self._log("تنظیمات ذخیره شد، پورت WebSocket تغییری نکرده است.", constants.LOG_LEVEL_CONFIG)

    def _reconnect_websocket_signals(self):
        """متدی برای اتصال مجدد سیگنال‌های WebSocketManager پس از ایجاد نمونه جدید."""
        # ابتدا سیگنال‌های قدیمی را قطع کنید اگر امکان‌پذیر است (برای جلوگیری از اتصالات چندگانه)
        # سپس سیگنال‌های جدید را وصل کنید
        self.websocket_manager.log_message_signal.connect(self._log)
        self.websocket_manager.server_status_changed.connect(self._handle_websocket_server_status)
        self.websocket_manager.active_chat_info_signal.connect(self._handle_active_chat_change)
        self.websocket_manager.new_message_signal.connect(self._handle_new_telegram_message)
        self.websocket_manager.chat_switch_status_received.connect(self._handle_chat_switch_status)


    @pyqtSlot(dict)
    def _handle_chat_switch_status(self, status_info: dict):
        request_id = status_info.get('request_id', 'N/A')
        status = status_info.get('status', 'unknown')
        success = status_info.get('success', False)
        message = status_info.get('message', 'No details.')
        log_level = constants.LOG_LEVEL_INFO if success else constants.LOG_LEVEL_WARN
        self._log(f"بازخورد تغییر چت برای ID {request_id}: Status={status}, Success={success}, Msg='{message}'", log_level)
        if success:
            self.status_bar.showMessage(f"دستور تغییر چت ارسال شد.", 4000)
        else:
            self.status_bar.showMessage(f"خطا در تغییر چت در تلگرام: {message}", 8000)

    # --- متدهای مربوط به اتصال تلگرام ---
    @pyqtSlot()
    def _handle_connect_disconnect_telegram(self):
        """مدیریت کلیک روی دکمه اتصال/قطع اتصال تلگرام."""
        if not self.telegram_manager:
            self._log("TelegramManager مقداردهی اولیه نشده است. اتصال ممکن نیست.", constants.LOG_LEVEL_ERROR)
            QMessageBox.warning(self, "خطای تلگرام", "مدیر تلگرام به درستی مقداردهی اولیه نشده است. لطفاً تنظیمات را بررسی کنید.")
            self.telegram_connection_status_signal.emit("مدیر تلگرام نامعتبر")
            self.telegram_user_info_signal.emit(False, "")
            # اگر تنظیمات ناقص است، کاربر را به تنظیمات هدایت کن
            reply = QMessageBox.question(self, "تنظیمات تلگرام", 
                                     "اطلاعات لازم برای اتصال به تلگرام (API ID, API Hash, شماره تلفن) در تنظیمات برنامه یافت نشد یا ناقص است. آیا مایلید اکنون به صفحه تنظیمات بروید؟",
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes)
            if reply == QMessageBox.StandardButton.Yes:
                self._open_settings_dialog()
            return

        if self.telegram_manager.is_connected():
            self._log("درخواست قطع اتصال از تلگرام...", constants.LOG_LEVEL_INFO)
            self.telegram_connection_status_signal.emit("در حال قطع اتصال...")
            asyncio.create_task(self._disconnect_from_telegram_async())
        else:
            self._log("شروع فرآیند اتصال به تلگرام...", constants.LOG_LEVEL_INFO)
            self.telegram_connection_status_signal.emit("در حال اتصال...")
            asyncio.create_task(self._connect_to_telegram_async())

    async def _disconnect_from_telegram_async(self):
        """متد async برای قطع اتصال از تلگرام."""
        if self.telegram_manager:
            try:
                await self.telegram_manager.disconnect()
                self._log("با موفقیت از تلگرام قطع اتصال شدید.", constants.LOG_LEVEL_SUCCESS)
                self.telegram_connection_status_signal.emit("قطع اتصال موفق")
                self.telegram_user_info_signal.emit(False, "")
            except Exception as e:
                self._log(f"خطا در هنگام قطع اتصال از تلگرام: {e}", constants.LOG_LEVEL_ERROR)
                self.telegram_connection_status_signal.emit(f"خطا در قطع اتصال: {str(e)[:50]}")
                # حتی در صورت خطا، وضعیت UI را به‌روز می‌کنیم که متصل نیست
                self.telegram_user_info_signal.emit(False, "") 
        else:
            self.telegram_user_info_signal.emit(False, "")


    async def _phone_code_callback(self):
        loop = asyncio.get_running_loop()
        future = loop.create_future()
        def get_input():
            code, ok = QInputDialog.getText(self, "کد تایید تلگرام", "کد تایید ارسال شده به تلگرام را وارد کنید:")
            if ok and code:
                loop.call_soon_threadsafe(future.set_result, code.strip())
            else:
                # کاربر کنسل کرده یا ورودی خالی است
                loop.call_soon_threadsafe(future.set_exception, asyncio.CancelledError("دریافت کد توسط کاربر لغو شد"))
        QTimer.singleShot(0, get_input)
        return await future

    async def _password_callback(self):
        loop = asyncio.get_running_loop()
        future = loop.create_future()
        def get_input():
            password, ok = QInputDialog.getText(self, "رمز عبور دو مرحله‌ای تلگرام", 
                                                "رمز عبور دو مرحله‌ای (2FA) خود را وارد کنید:", 
                                                QLineEdit.EchoMode.Password)
            if ok and password: # اجازه رمز عبور خالی را نمی‌دهیم
                loop.call_soon_threadsafe(future.set_result, password.strip())
            else:
                loop.call_soon_threadsafe(future.set_exception, asyncio.CancelledError("دریافت رمز عبور توسط کاربر لغو شد"))
        QTimer.singleShot(0, get_input)
        return await future

    async def _connect_to_telegram_async(self):
        if not self.telegram_manager: # باید در _handle_connect_disconnect_telegram بررسی شده باشد، اما برای اطمینان
            self.telegram_connection_status_signal.emit("مدیر تلگرام نامعتبر")
            self.telegram_user_info_signal.emit(False, "")
            return

        try:
            self.telegram_connection_status_signal.emit("ارسال کد تایید...")
            success = await self.telegram_manager.connect(
                phone_code_callback=self._phone_code_callback,
                password_callback=self._password_callback
            )
            if success: # connect() در TelegramManager باید True برگرداند
                me = await self.telegram_manager.get_me()
                username = me.username if me and hasattr(me, 'username') and me.username else (me.first_name if me and hasattr(me, 'first_name') else "کاربر")
                self._log(f"اتصال به تلگرام موفقیت آمیز بود. کاربر: {username}", constants.LOG_LEVEL_SUCCESS)
                self.telegram_connection_status_signal.emit(f"متصل به عنوان {username}")
                self.telegram_user_info_signal.emit(True, username)
            else:
                # این حالت نباید اتفاق بیفتد اگر connect() خطاهای خود را raise می‌کند
                self._log("اتصال به تلگرام ناموفق بود (بدون خطای مشخص از connect).", constants.LOG_LEVEL_ERROR)
                self.telegram_connection_status_signal.emit("اتصال ناموفق (نامشخص)")
                self.telegram_user_info_signal.emit(False, "")

        except asyncio.CancelledError as e: # اگر کاربر QInputDialog را لغو کند
            self._log(f"فرآیند اتصال به تلگرام توسط کاربر لغو شد: {e}", constants.LOG_LEVEL_WARN)
            self.telegram_connection_status_signal.emit("اتصال لغو شد")
            self.telegram_user_info_signal.emit(False, "")
        except AuthenticationError as e:
            self._log(f"خطای احراز هویت تلگرام: {e}", constants.LOG_LEVEL_ERROR)
            self.telegram_connection_status_signal.emit(f"خطای احراز هویت: {e}")
            self.telegram_user_info_signal.emit(False, "")
            QMessageBox.critical(self, "خطای احراز هویت تلگرام", str(e))
        except ConnectionError as e: # استفاده از ConnectionError داخلی پایتون برای خطاهای کلی اتصال
            # این بخش خطاهای شبکه‌ای عمومی‌تر را دریافت می‌کند
            # یا خطاهایی که TelegramManager به عنوان ConnectionError داخلی raise می‌کند.
            self._log(f"خطای اتصال تلگرام (عمومی): {type(e).__name__}: {e}", constants.LOG_LEVEL_ERROR)
            self.telegram_connection_status_signal.emit(f"خطای اتصال: {e}")
            self.telegram_user_info_signal.emit(False, "")
            QMessageBox.critical(self, "خطای اتصال تلگرام", str(e))
        except ProxyError as e: # این کلاس از telegram_manager وارد شده و معتبر است
            self._log(f"خطای پروکسی تلگرام: {e}", constants.LOG_LEVEL_ERROR)
            self.telegram_connection_status_signal.emit(f"خطای پروکسی: {e}")
            self.telegram_user_info_signal.emit(False, "")
            QMessageBox.critical(self, "خطای پروکسی تلگرام", str(e))
        except Exception as e:
            self._log(f"یک خطای غیرمنتظره در هنگام اتصال به تلگرام رخ داد: {type(e).__name__}: {e}", constants.LOG_LEVEL_CRITICAL)
            import traceback
            self._log(traceback.format_exc(), constants.LOG_LEVEL_DEBUG)
            self.telegram_connection_status_signal.emit(f"خطای ناشناخته: {str(e)[:50]}...")
            self.telegram_user_info_signal.emit(False, "")
            QMessageBox.critical(self, "خطای ناشناخته تلگرام", f"یک خطای غیرمنتظره رخ داد: {e}")
        # finally:
            # به‌روزرسانی وضعیت دکمه در هر صورت توسط سیگنال telegram_user_info_signal انجام می‌شود

    @pyqtSlot(str)
    def _update_telegram_status_bar_message(self, message: str):
        self.status_bar.showMessage(f"تلگرام: {message}", 7000)
        self._log(f"وضعیت تلگرام در نوار وضعیت UI: {message}", constants.LOG_LEVEL_UI)

    def closeEvent(self, event):
        self._log("درخواست بسته شدن برنامه دریافت شد...", constants.LOG_LEVEL_APP_LIFECYCLE)
        reply = QMessageBox.question(self, "خروج از برنامه", "آیا مطمئن هستید که می‌خواهید از برنامه خارج شوید؟",
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                     QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.No:
            self._log("کاربر از خروج از برنامه انصراف داد.", constants.LOG_LEVEL_DEBUG)
            event.ignore()
            return

        self._log("شروع فرآیند پاکسازی قبل از خروج...", constants.LOG_LEVEL_APP_LIFECYCLE)
        if hasattr(self, 'translation_handler'):
            self.translation_handler.stop_all_translations()
        self.stop_websocket_server()

        # --- قطع اتصال از تلگرام قبل از خروج ---
        if self.telegram_manager and self.telegram_manager.is_connected():
            self._log("قطع اتصال از تلگرام در هنگام خروج از برنامه...", constants.LOG_LEVEL_INFO)
            # چون closeEvent یک متد sync است، نمی‌توانیم await کنیم.
            # یک تسک ایجاد می‌کنیم اما منتظر اتمام آن نمی‌مانیم (fire and forget)
            # یا اینکه حلقه رویداد را برای مدت کوتاهی برای اجرای این تسک اجرا کنیم.
            # ساده‌ترین راه، اجرای disconnect در یک تسک asyncio است.
            # qtinter باید هنوز در این مرحله فعال باشد.
            try:
                # اگر حلقه در حال اجراست، تسک ایجاد کن
                loop = asyncio.get_running_loop()
                if loop.is_running():
                     loop.create_task(self.telegram_manager.disconnect())
                else: # اگر حلقه در حال اجرا نیست (بعید در qtinter مگر اینکه main تمام شده باشد)
                     asyncio.run(self.telegram_manager.disconnect()) # این ممکن است مشکل‌ساز باشد
                self._log("درخواست قطع اتصال از تلگرام ارسال شد (هنگام خروج).", constants.LOG_LEVEL_DEBUG)
            except RuntimeError: # اگر حلقه رویداد در دسترس نباشد
                 self._log("حلقه رویداد asyncio برای قطع اتصال از تلگرام در دسترس نیست (هنگام خروج).", constants.LOG_LEVEL_WARN)
            except Exception as e:
                self._log(f"خطا هنگام تلاش برای قطع اتصال از تلگرام در زمان خروج: {e}", constants.LOG_LEVEL_ERROR)


        if hasattr(self, 'db_manager') and self.db_manager:
            self.db_manager.close_connection()
        self._log("پاکسازی کامل شد. برنامه بسته می‌شود.", constants.LOG_LEVEL_APP_LIFECYCLE)
        event.accept()

    @pyqtSlot()
    def show_emoji_picker(self):
        if hasattr(self, 'emoji_picker') and self.emoji_picker:
            self._log("نمایش دیالوگ انتخابگر ایموجی...", constants.LOG_LEVEL_DEBUG_UI)
            input_widget = self.input_area_widget.message_input
            button_pos = self.input_area_widget.emoji_button.mapToGlobal(self.input_area_widget.emoji_button.rect().bottomLeft())
            self.emoji_picker.move(button_pos)
            self.emoji_picker.exec()
        else:
            self._log("خطا: نمونه emoji_picker ایجاد نشده است.", constants.LOG_LEVEL_ERROR)

    @pyqtSlot(str)
    def insert_emoji_in_input(self, emoji_char: str):
        if hasattr(self, 'input_area_widget') and self.input_area_widget:
            self._log(f"درج ایموجی '{emoji_char}' در فیلد ورودی.", constants.LOG_LEVEL_DEBUG_UI)
            self.input_area_widget.insert_text_at_cursor(emoji_char)
        else:
             self._log("خطا: نمونه input_area_widget برای درج ایموجی یافت نشد.", constants.LOG_LEVEL_ERROR)


def main():
    if sys.platform == "win32" and sys.version_info >= (3,8): # بررسی دقیق‌تر برای ویندوز
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    app = QApplication(sys.argv)
    app.setApplicationName(constants.APP_NAME)
    app.setApplicationVersion(constants.APP_VERSION)

    translator_app_ui = None
    exit_code = 0

    try:
        with qtinter.using_asyncio_from_qt():
            translator_app_ui = LocalTranslatorApp()
            translator_app_ui.show()
            exit_code = app.exec()

    except Exception as e_main:
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        error_message_short = f"خطای اصلی در اجرای برنامه: {type(e_main).__name__}: {e_main}"
        print(f"[{timestamp}] [CRITICAL_ERROR_MAIN] {error_message_short}")
        import traceback
        detailed_error_message = traceback.format_exc()
        print(detailed_error_message)
        log_path_fallback = os.path.join(os.getcwd(), "critical_error_main_app.log")
        try:
            with open(log_path_fallback, 'a', encoding='utf-8') as f_err_log:
                f_err_log.write(f"\n--- MAIN EXECUTION ERROR ({timestamp}) ---\n{error_message_short}\n{detailed_error_message}\n--- END ERROR ---\n")
            QMessageBox.critical(None, "خطای بحرانی", f"یک خطای پیش‌بینی نشده رخ داد.\nجزئیات:\n{str(e_main)[:500]}...\n\nجزئیات بیشتر در {log_path_fallback}")
        except Exception as e_log_fallback:
            print(f"Fallback logging failed: {e_log_fallback}")
            QMessageBox.critical(None, "خطای بحرانی", f"یک خطای پیش‌بینی نشده رخ داد.\nجزئیات:\n{str(e_main)[:500]}...\n\nامکان ذخیره لاگ نیز وجود نداشت.")
        exit_code = 1
    finally:
        final_log_message = f"Application exiting with code {exit_code}."
        if translator_app_ui and hasattr(translator_app_ui, '_log'):
            try:
                translator_app_ui._log(final_log_message, constants.LOG_LEVEL_APP_LIFECYCLE)
            except Exception:
                print(f"Final log (print): {final_log_message}")
        else:
            print(f"Final log (print): {final_log_message}")
        print(f"برنامه {constants.APP_NAME} بسته شد.")
        sys.exit(exit_code)

if __name__ == '__main__':
    main()