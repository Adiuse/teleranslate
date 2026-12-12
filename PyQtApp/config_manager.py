# PyQtApp/config_manager.py

import os
import sys
import datetime
import json
from PyQt6.QtCore import QSettings, QStandardPaths

from . import constants # این باید به نسخه به‌روز شده constants.py اشاره کند

class ConfigManager:
    def __init__(self, company_name: str, app_name: str):
        # START OF MODIFICATION - Force QSettings to use INI file format instead of Windows Registry
        QSettings.setDefaultFormat(QSettings.Format.IniFormat)
        # END OF MODIFICATION

        self.settings = QSettings(company_name, app_name)
        self._log_filepath = None
        # _default_script_paths دیگر به آن شکل برای هر اولویت لازم نیست.
        # یک مسیر پیش‌فرض برای اسکریپت سرویس Node.js اصلی خواهیم داشت.
        self._default_node_service_script_path = ""
        self.init_paths_and_settings()
    def _initialize_log_file_path_early(self):
        try:
            default_data_dir = os.path.join(
                QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation),
                constants.DEFAULT_DATA_DIR_NAME
            )
            data_dir_for_log = self.settings.value("Paths/data_dir", default_data_dir, type=str)

            if not os.path.exists(data_dir_for_log):
                os.makedirs(data_dir_for_log, exist_ok=True)

            self._log_filepath = os.path.join(data_dir_for_log, constants.LOG_FILE_NAME)

            if not os.path.exists(self._log_filepath) and self._log_filepath:
                with open(self._log_filepath, 'w', encoding='utf-8') as f_log:
                    f_log.write(f"Log file created by ConfigManager._initialize_log_file_path_early at {datetime.datetime.now()}\n")
        except Exception as e:
            print(f"CRITICAL_CONFIG: Could not initialize log file path early: {e}")
            self._log_filepath = None

    def _build_default_node_service_script_path(self) -> str:
        script_name = constants.DEFAULT_TRANSLATION_SERVICE_NODE_SCRIPT_NAME
        if getattr(sys, 'frozen', False): # اگر برنامه پک شده باشد
            # در حالت پک شده، اسکریپت Node.js باید در کنار فایل اجرایی یا در یک زیرپوشه مشخص باشد
            base_path = sys._MEIPASS # type: ignore # مسیر پوشه‌ای که برنامه از آن اجرا می‌شود (معمولاً در temp)
            # یا اگر اسکریپت‌ها را در کنار فایل اجرایی اصلی کپی می‌کنید:
            # base_path = os.path.dirname(sys.executable)
            return os.path.join(base_path, "NodeJsTranslator", script_name) # فرض بر اینکه پوشه NodeJsTranslator کپی شده
        else: # در حالت توسعه
            current_file_dir = os.path.dirname(os.path.abspath(__file__)) # پوشه PyQtApp
            project_root = os.path.dirname(current_file_dir) # ریشه پروژه (یک سطح بالاتر از PyQtApp)
            node_js_translator_dir = os.path.join(project_root, "NodeJsTranslator") # فرض می‌کنیم پوشه NodeJsTranslator در ریشه است
            if os.path.isdir(node_js_translator_dir):
                return os.path.join(node_js_translator_dir, script_name)
            else:
                # Fallback: اگر ساختار پوشه متفاوت است، این بخش نیاز به تنظیم دارد
                self._log_message(f"Warning: 'NodeJsTranslator' directory not found at expected location: {node_js_translator_dir}. Using relative script name: {script_name}", constants.LOG_LEVEL_WARN)
                return script_name # ممکن است در PATH باشد یا نیاز به تنظیم دستی داشته باشد


    def _build_default_chrome_user_data_dir(self) -> str:
        # پروفایل را در پوشه داده‌های برنامه ذخیره می‌کنیم تا قابل حمل‌تر باشد
        app_data_path = self.get_data_dir() # از پوشه داده‌های اصلی برنامه استفاده می‌کنیم
        return os.path.join(app_data_path, constants.DEFAULT_CHROME_USER_DATA_DIR_NAME)


    def init_paths_and_settings(self):
        self._initialize_log_file_path_early() # برای لاگ‌گیری اولیه

        # --- مسیرهای اصلی برنامه ---
        default_data_dir = os.path.join(
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation),
            constants.DEFAULT_DATA_DIR_NAME
        )
        # استفاده از گروه بندی برای تنظیمات در QSettings
        self.data_dir = self.get_setting("Paths", "data_dir", default_data_dir, str)

        if not os.path.exists(self.data_dir):
            try:
                os.makedirs(self.data_dir, exist_ok=True)
                self._log_message(f"Created data directory: {self.data_dir}", constants.LOG_LEVEL_INFO)
            except OSError as e:
                self._log_message(f"Could not create data directory ({self.data_dir}): {e}", constants.LOG_LEVEL_CRITICAL)
                raise RuntimeError(f"Could not create data directory: {self.data_dir} - {e}")

        self.db_path = os.path.join(self.data_dir, constants.DB_FILENAME)
        if self.data_dir: # اطمینان از اینکه data_dir معتبر است قبل از ساخت مسیر لاگ
            new_log_filepath = os.path.join(self.data_dir, constants.LOG_FILE_NAME)
            if not self._log_filepath or self._log_filepath != new_log_filepath: # اگر مسیر لاگ اولیه متفاوت بود یا هنوز ست نشده بود
                self._log_filepath = new_log_filepath
                if not os.path.exists(self._log_filepath):
                    try:
                        with open(self._log_filepath, 'w', encoding='utf-8') as f_log:
                            f_log.write(f"Log file created/ensured by ConfigManager.init_paths_and_settings at {datetime.datetime.now()}\n")
                    except Exception as e_log_create:
                        print(f"CONFIG_WARN: Could not create log file at {self._log_filepath}: {e_log_create}")
        
        # --- مقداردهی اولیه مسیرهای پیش‌فرض برای سرویس Node.js ---
        self._default_node_service_script_path = self._build_default_node_service_script_path()


        self._log_message("Configuration and paths initialized.", constants.LOG_LEVEL_INFO)
        self._log_message(f"    Data Directory: {self.get_data_dir()}", constants.LOG_LEVEL_DEBUG)
        self._log_message(f"    DB Path: {self.get_db_path()}", constants.LOG_LEVEL_DEBUG)
        self._log_message(f"    Log File: {self.get_log_filepath()}", constants.LOG_LEVEL_DEBUG)

        # لاگ کردن تنظیمات جدید
        self._log_message(f"    Translation Service WebSocket URI (cfg): {self.get_translation_service_websocket_uri()}", constants.LOG_LEVEL_CONFIG_DETAIL)
        self._log_message(f"    Translation Service Node Script Path (cfg): {self.get_translation_service_node_script_path()}", constants.LOG_LEVEL_CONFIG_DETAIL)
        self._log_message(f"    Node Executable Path (cfg): {self.get_node_executable_path()}", constants.LOG_LEVEL_CONFIG_DETAIL)
        self._log_message(f"    Chrome Executable Path (cfg): {self.get_chrome_executable_path()}", constants.LOG_LEVEL_CONFIG_DETAIL)
        self._log_message(f"    Chrome User Data Dir (cfg): {self.get_chrome_user_data_dir()}", constants.LOG_LEVEL_CONFIG_DETAIL)
        # اضافه کردن لاگ برای chrome_profile_directory
        self._log_message(f"    Chrome Profile Directory (cfg): {self.get_chrome_profile_directory()}", constants.LOG_LEVEL_CONFIG_DETAIL)
        self._log_message(f"    Max Concurrent WS Requests (cfg): {self.get_max_concurrent_ws_requests()}", constants.LOG_LEVEL_CONFIG_DETAIL)

        # لاگ کردن URL های مسیرهای ترجمه (اینها بدون تغییر باقی می‌مانند)
        self._log_message(f"    IncHigh Gemini URL (cfg): {self.get_incoming_high_priority_gemini_url_config()}", constants.LOG_LEVEL_CONFIG_DETAIL)
        self._log_message(f"    IncLow Gemini URL (cfg): {self.get_incoming_low_priority_gemini_url_config()}", constants.LOG_LEVEL_CONFIG_DETAIL)
        self._log_message(f"    OutHigh Gemini URL (cfg): {self.get_outgoing_high_priority_gemini_url_config()}", constants.LOG_LEVEL_CONFIG_DETAIL)
        self._log_message(f"    OutLow Gemini URL (cfg): {self.get_outgoing_low_priority_gemini_url_config()}", constants.LOG_LEVEL_CONFIG_DETAIL)
        self._log_message(f"    Target Lang Outgoing: {self.get_target_lang_for_outgoing()}", constants.LOG_LEVEL_DEBUG)
        self._log_message(f"    Translate Outgoing Enabled (cfg): {self.get_setting('Translation', constants.SETTING_TRANSLATE_OUTGOING_ENABLED, False, type_hint=bool)}", constants.LOG_LEVEL_CONFIG_DETAIL)


    def _log_message(self, message: str, level: str):
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        log_entry = f"[{timestamp}] [{level}] [ConfigManager] {message}"
        print(log_entry) # همیشه در کنسول چاپ کن، مخصوصا برای مراحل اولیه
        if self._log_filepath:
            try:
                with open(self._log_filepath, 'a', encoding='utf-8') as f:
                    f.write(log_entry + "\n")
            except Exception as e_log:
                print(f"CONFIG_ERROR_LOGGING: Could not write to log file {self._log_filepath}: {e_log}")
                pass

    def get_setting(self, group: str, key: str, fallback_value: any = None, type_hint: type = str) -> any:
        full_key = f"{group}/{key}" if group else key
        
        if not self.settings.contains(full_key) and fallback_value is not None:
            # اگر کلید وجود ندارد و مقدار پیش‌فرض داریم، آن را در QSettings ذخیره می‌کنیم (فقط برای بار اول)
            # self.settings.setValue(full_key, fallback_value) # این خط می‌تواند باعث ذخیره پیش‌فرض‌ها در فایل شود.
            # فعلا فقط مقدار پیش‌فرض را برمی‌گردانیم بدون ذخیره در QSettings، مگر اینکه صریحا setValue فراخوانی شود.
            pass

        raw_value = self.settings.value(full_key, fallback_value)

        if type_hint == bool:
            if isinstance(raw_value, bool): return raw_value
            if isinstance(raw_value, str): return raw_value.lower() == 'true'
            try:
                return bool(int(raw_value)) if isinstance(raw_value, (int, str)) and str(raw_value).isdigit() else bool(raw_value)
            except ValueError: # اگر تبدیل به int ممکن نباشد
                return bool(raw_value)
        elif type_hint == int:
            try:
                return int(raw_value)
            except (ValueError, TypeError):
                return fallback_value if isinstance(fallback_value, int) else 0 # یا یک مقدار پیش‌فرض int دیگر
        
        # برای سایر type_hint ها، QSettings معمولا به درستی تبدیل می‌کند اگر مقدار ذخیره شده از همان نوع باشد
        # یا اگر fallback_value از نوع درستی باشد.
        if raw_value is None and fallback_value is not None:
            return fallback_value
        if raw_value is not None:
            try:
                return type_hint(raw_value)
            except (ValueError, TypeError):
                # اگر تبدیل مستقیم ممکن نیست، و fallback داریم، fallback را برگردان
                if fallback_value is not None:
                    return fallback_value
                # اگر fallback هم نداریم، خود raw_value را برگردان یا None/خطا
                return raw_value # یا None
        return fallback_value


    def set_setting(self, group: str, key: str, value: any):
        full_key = f"{group}/{key}" if group else key
        self.settings.setValue(full_key, value)

    # --- Getters برای مسیرهای اصلی ---
    def get_data_dir(self) -> str:
        # START OF MAJOR CHANGE - We no longer rely on QStandardPaths to avoid system-level path issues.
        # We will create the data directory relative to the project's root folder.
        try:
            # Path to the directory of the current file (config_manager.py) which is inside 'PyQtApp'
            pyqt_app_dir = os.path.dirname(os.path.abspath(__file__))
            # Path to the project root (one level up from 'PyQtApp')
            project_root_dir = os.path.dirname(pyqt_app_dir)
            # Define a stable, fallback data directory inside the project folder
            fallback_data_dir = os.path.join(project_root_dir, constants.DEFAULT_DATA_DIR_NAME)
        except Exception:
            # In case __file__ is not available, fall back to a path in the current working directory
            fallback_data_dir = os.path.join(os.getcwd(), constants.DEFAULT_DATA_DIR_NAME)

        # We still allow the user to override this path in the settings INI file if they choose to.
        # On first run, it will use our robust fallback_data_dir.
        return self.get_setting("Paths", "data_dir", fallback_data_dir, str)
        # END OF MAJOR CHANGE

    def get_db_path(self) -> str:
        return os.path.join(self.get_data_dir(), constants.DB_FILENAME)

    def get_log_filepath(self) -> str | None:
        if not self._log_filepath and self.data_dir: # اگر در init ست نشده بود (مثلا data_dir بعدا تغییر کرده)
            self._log_filepath = os.path.join(self.get_data_dir(), constants.LOG_FILE_NAME)
        return self._log_filepath

    # --- Getters برای تنظیمات سرویس ترجمه WebSocket ---
    def get_translation_service_websocket_uri(self) -> str:
        return self.get_setting("TranslationService", "websocket_uri", constants.DEFAULT_TRANSLATION_SERVICE_WEBSOCKET_URI, str)

    def get_translation_service_node_script_path(self) -> str:
        # مقدار پیش‌فرض از _default_node_service_script_path که در init محاسبه شده گرفته می‌شود
        return self.get_setting("TranslationService", "node_script_path", self._default_node_service_script_path, str)

    def get_node_executable_path(self) -> str:
        return self.get_setting("TranslationService", "node_executable_path", constants.DEFAULT_NODE_EXECUTABLE_PATH, str)

    def get_chrome_executable_path(self) -> str:
        # انتخاب پیش‌فرض مناسب سیستم عامل
        default_path = constants.DEFAULT_CHROME_EXECUTABLE_PATH
        # برای ویندوز، مسیر جایگزین را هم بررسی می‌کنیم اگر مسیر اصلی موجود نبود
        if sys.platform == "win32" and not os.path.exists(default_path) and hasattr(constants, 'ALT_CHROME_EXECUTABLE_PATH_WIN'):
            if os.path.exists(constants.ALT_CHROME_EXECUTABLE_PATH_WIN):
                default_path = constants.ALT_CHROME_EXECUTABLE_PATH_WIN
        
        return self.get_setting("TranslationService", "chrome_executable_path", default_path, str)

    def get_chrome_user_data_dir(self) -> str:
        default_user_data_dir = self._build_default_chrome_user_data_dir()
        # START OF MODIFICATION - Handle empty string case
        saved_value = self.get_setting("TranslationService", "chrome_user_data_dir", default_user_data_dir, str)
        # If the saved value is an empty string, use the default path instead.
        return saved_value if saved_value and saved_value.strip() else default_user_data_dir
        # END OF MODIFICATION
        
    def get_max_concurrent_ws_requests(self) -> int:
        return self.get_setting("TranslationService", "max_concurrent_requests", constants.DEFAULT_MAX_CONCURRENT_WS_REQUESTS_TO_NODE, int)

    # --- Getters برای URLهای مسیرهای ترجمه (اینها تغییری نکرده‌اند) ---
    def get_incoming_high_priority_gemini_url_config(self) -> str:
        return self.get_setting("TranslatorURLs", "IncomingHighPriority", constants.DEFAULT_TRANS_URL_INCOMING_HIGH, str)

    def get_incoming_low_priority_gemini_url_config(self) -> str:
        return self.get_setting("TranslatorURLs", "IncomingLowPriority", constants.DEFAULT_TRANS_URL_INCOMING_LOW, str)

    def get_outgoing_high_priority_gemini_url_config(self) -> str:
        return self.get_setting("TranslatorURLs", "OutgoingHighPriority", constants.DEFAULT_TRANS_URL_OUTGOING_HIGH, str)

    def get_outgoing_low_priority_gemini_url_config(self) -> str:
        return self.get_setting("TranslatorURLs", "OutgoingLowPriority", constants.DEFAULT_TRANS_URL_OUTGOING_LOW, str)

    # --- Getters/Setters برای تنظیمات ترجمه عمومی ---
    def get_target_lang_for_outgoing(self) -> str:
        return self.get_setting("Translation", "target_lang_outgoing", "en", str) # مثال پیش‌فرض "en"

    def set_target_lang_for_outgoing(self, value: str):
        self.set_setting("Translation", "target_lang_outgoing", value)

    def get_translate_outgoing_enabled(self) -> bool:
        return self.get_setting("Translation", constants.SETTING_TRANSLATE_OUTGOING_ENABLED, False, bool)

    def set_translate_outgoing_enabled(self, enabled: bool):
        self.set_setting("Translation", constants.SETTING_TRANSLATE_OUTGOING_ENABLED, enabled)

    # --- تنظیمات مدیر پروکسی خودکار تلگرام ---
    def get_telegram_proxy_mode(self) -> str:
        mode = self.get_setting("TelegramProxy", "mode", "manual", str).strip().lower()
        return mode if mode in {"manual", "automatic"} else "manual"

    def set_telegram_proxy_mode(self, mode: str):
        mode = str(mode).strip().lower()
        if mode not in {"manual", "automatic"}:
            raise ValueError("Telegram proxy mode must be manual or automatic.")
        self.set_setting("TelegramProxy", "mode", mode)

    def _get_proxy_json_setting(self, key: str, fallback):
        raw = self.get_setting("TelegramProxy", key, "", str)
        if not raw:
            return fallback
        try:
            return json.loads(raw)
        except (TypeError, ValueError, json.JSONDecodeError):
            self._log_message(
                f"Invalid TelegramProxy/{key} JSON; using a safe default.",
                constants.LOG_LEVEL_WARN,
            )
            return fallback

    def get_telegram_proxy_sources(self) -> list[dict]:
        value = self._get_proxy_json_setting(
            "sources_json",
            constants.DEFAULT_TELEGRAM_PROXY_SOURCES,
        )
        return value if isinstance(value, list) else list(constants.DEFAULT_TELEGRAM_PROXY_SOURCES)

    def set_telegram_proxy_sources(self, sources: list[dict]):
        self.set_setting(
            "TelegramProxy",
            "sources_json",
            json.dumps(sources, ensure_ascii=False, separators=(",", ":")),
        )

    def get_telegram_proxy_pool(self) -> list[dict]:
        value = self._get_proxy_json_setting("pool_json", [])
        return value if isinstance(value, list) else []

    def set_telegram_proxy_pool(self, proxies: list[dict]):
        self.set_setting(
            "TelegramProxy",
            "pool_json",
            json.dumps(proxies, ensure_ascii=False, separators=(",", ":")),
        )

    def get_telegram_proxy_active(self) -> dict | None:
        value = self._get_proxy_json_setting("active_proxy_json", None)
        return value if isinstance(value, dict) else None

    def set_telegram_proxy_active(self, endpoint: dict | None):
        serialized = (
            json.dumps(endpoint, ensure_ascii=False, separators=(",", ":"))
            if endpoint else ""
        )
        self.set_setting("TelegramProxy", "active_proxy_json", serialized)

    def get_telegram_proxy_failures(self) -> int:
        return max(0, self.get_setting("TelegramProxy", "consecutive_failures", 0, int))

    def set_telegram_proxy_failures(self, failures: int):
        self.set_setting("TelegramProxy", "consecutive_failures", max(0, int(failures)))

    def get_telegram_proxy_last_fetch(self) -> str:
        return self.get_setting("TelegramProxy", "last_fetch_at", "", str)

    def set_telegram_proxy_last_fetch(self, timestamp: str):
        self.set_setting("TelegramProxy", "last_fetch_at", str(timestamp or ""))

    def get_telegram_proxy_last_health_check(self) -> str:
        return self.get_setting("TelegramProxy", "last_health_check_at", "", str)

    def set_telegram_proxy_last_health_check(self, timestamp: str):
        self.set_setting("TelegramProxy", "last_health_check_at", str(timestamp or ""))

    def get_telegram_proxy_source_stats(self) -> list[dict]:
        value = self._get_proxy_json_setting("source_stats_json", [])
        return value if isinstance(value, list) else []

    def set_telegram_proxy_source_stats(self, stats: list[dict]):
        self.set_setting(
            "TelegramProxy",
            "source_stats_json",
            json.dumps(stats, ensure_ascii=False, separators=(",", ":")),
        )

    # --- تنظیمات موتور ترجمه محلی ---
    def get_local_model_path(self) -> str:
        """Optional user-supplied GGUF path; empty means auto-download the default model."""
        return self.get_setting("LocalTranslation", "model_path", "", str)

    def set_local_model_path(self, value: str):
        self.set_setting("LocalTranslation", "model_path", value)

    def get_local_model_threads(self) -> int:
        """Zero selects a conservative thread count automatically."""
        return self.get_setting(
            "LocalTranslation",
            "threads",
            constants.LOCAL_MODEL_DEFAULT_THREADS,
            int,
        )

    def set_local_model_threads(self, value: int):
        self.set_setting("LocalTranslation", "threads", value)

    def get_local_model_dir(self) -> str:
        return os.path.join(self.get_data_dir(), "models")

    # --- جدید: Getter و Setter برای chrome_profile_directory ---
    def get_chrome_profile_directory(self) -> str:
        """
        Retrieves the specified Chrome profile directory name (e.g., 'Profile 1', 'Default').
        """
        # START OF MODIFICATION - Handle empty string case
        default_profile_dir = "Default"  # The default profile name
        saved_value = self.get_setting("TranslationService", "chrome_profile_directory", default_profile_dir, str)
        # If the saved value is an empty string, use the default name instead.
        return saved_value if saved_value and saved_value.strip() else default_profile_dir
        # END OF MODIFICATION

    def set_chrome_profile_directory(self, value: str):
        """
        Sets the Chrome profile directory name.
        """
        self.set_setting("TranslationService", "chrome_profile_directory", value)

    # --- Setters برای تنظیمات اصلی مسیرها (data_dir) ---
    def set_data_dir(self, value: str):
        old_log_filepath = self._log_filepath
        self.set_setting("Paths", "data_dir", value)
        self.data_dir = value # به‌روزرسانی متغیر داخلی
        
        # به‌روزرسانی مسیرهای وابسته
        self.db_path = os.path.join(self.data_dir, constants.DB_FILENAME)
        new_log_filepath_candidate = os.path.join(self.data_dir, constants.LOG_FILE_NAME)
        
        if not os.path.exists(self.data_dir):
            try:
                os.makedirs(self.data_dir, exist_ok=True)
                self._log_message(f"Created data directory: {self.data_dir}", constants.LOG_LEVEL_INFO)
            except OSError as e:
                self._log_message(f"Could not create new data directory {self.data_dir}: {e}", constants.LOG_LEVEL_CRITICAL)
                self._log_filepath = old_log_filepath # بازگشت به مسیر لاگ قبلی اگر ایجاد پوشه جدید ناموفق بود
                return
        
        self._log_filepath = new_log_filepath_candidate
        if not os.path.exists(self._log_filepath) and self._log_filepath:
            try:
                with open(self._log_filepath, 'w', encoding='utf-8') as f_log:
                    f_log.write(f"Log file created/path updated by ConfigManager.set_data_dir at {datetime.datetime.now()}\n")
            except Exception as e:
                self._log_message(f"Could not create log file in new data_dir {self._log_filepath}: {e}. Reverting to old log path if possible.", constants.LOG_LEVEL_ERROR)
                self._log_filepath = old_log_filepath


    # --- Setters برای تنظیمات سرویس ترجمه و URL ها (اگر از SettingsDialog تنظیم می‌شوند) ---
    # این متدها باید توسط SettingsDialog فراخوانی شوند.
    def set_translation_service_websocket_uri(self, value: str):
        self.set_setting("TranslationService", "websocket_uri", value)

    def set_translation_service_node_script_path(self, value: str):
        self.set_setting("TranslationService", "node_script_path", value)

    def set_node_executable_path(self, value: str):
        self.set_setting("TranslationService", "node_executable_path", value)

    def set_chrome_executable_path(self, value: str):
        self.set_setting("TranslationService", "chrome_executable_path", value)

    def set_chrome_user_data_dir(self, value: str):
        self.set_setting("TranslationService", "chrome_user_data_dir", value)
        
    def set_max_concurrent_ws_requests(self, value: int):
        self.set_setting("TranslationService", "max_concurrent_requests", value)

    def set_incoming_high_priority_gemini_url_config(self, value: str):
        self.set_setting("TranslatorURLs", "IncomingHighPriority", value)

    def set_incoming_low_priority_gemini_url_config(self, value: str):
        self.set_setting("TranslatorURLs", "IncomingLowPriority", value)

    def set_outgoing_high_priority_gemini_url_config(self, value: str):
        self.set_setting("TranslatorURLs", "OutgoingHighPriority", value)

    def set_outgoing_low_priority_gemini_url_config(self, value: str):
        self.set_setting("TranslatorURLs", "OutgoingLowPriority", value)


    # --- حذف Setters برای ScriptPath های قدیمی (اگر دیگر استفاده نمی‌شوند) ---
    # def set_incoming_high_priority_script_path_config(self, value: str):
    #       self.settings.setValue("Translator/Incoming/HighPriority/ScriptPath", value)
    # ... و مشابه برای سایر ScriptPath ها ...


    def save_all_settings(self):
        """ QSettings معمولاً به صورت خودکار ذخیره می‌کند، اما sync اطمینان می‌دهد. """
        self.settings.sync()
        self._log_message("All settings synced to persistent storage (if changes were made).", constants.LOG_LEVEL_CONFIG)

    def get_effective_log_level(self): # این متد می‌تواند برای تعیین سطح لاگ برنامه استفاده شود
        # مثال: خواندن از تنظیمات
        # log_level_str = self.get_setting("Logging", "level", "DEBUG", str)
        # return getattr(constants, f"LOG_LEVEL_{log_level_str.upper()}", constants.LOG_LEVEL_DEBUG)
        return constants.LOG_LEVEL_DEBUG # فعلاً پیش‌فرض DEBUG