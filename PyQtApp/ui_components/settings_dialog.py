# PyQtApp/ui_components/settings_dialog.py

import os
import sys
import json
from PyQt6.QtWidgets import (
    QDialog, QFormLayout, QLineEdit, QPushButton, QHBoxLayout,
    QFileDialog, QMessageBox, QSizePolicy, QSpacerItem, QLabel, QPlainTextEdit,
    QGroupBox, QVBoxLayout, QCheckBox, QComboBox, QSpinBox
)
from PyQt6.QtCore import QStandardPaths, pyqtSignal

from .. import constants
from ..telegram_proxy_manager import validate_proxy_sources

class SettingsDialog(QDialog):
    settings_saved_signal = pyqtSignal()

    def __init__(
        self,
        config_manager,
        parent=None,
        proxy_controller=None,
        translation_engine="gemini",
    ):
        super().__init__(parent)
        self.config_manager = config_manager
        self.proxy_controller = proxy_controller
        self.translation_engine = (translation_engine or "gemini").strip().lower()
        if self.translation_engine not in {"gemini", "local"}:
            raise ValueError(f"Unknown translation engine: {translation_engine}")
        self._init_ui()
        self._load_settings()

    def _init_ui(self):
        self.setWindowTitle("تنظیمات مترجم محلی")
        self.setMinimumWidth(600) # ممکن است به عرض بیشتری نیاز باشد

        main_dialog_layout = QVBoxLayout(self)

        # --- گروه تنظیمات عمومی ---
        general_group = QGroupBox("تنظیمات عمومی برنامه") # عنوان کمی تغییر کرد
        general_form_layout = QFormLayout(general_group)

        self.data_dir_edit = QLineEdit()
        browse_data_btn = QPushButton("انتخاب پوشه...")
        browse_data_btn.clicked.connect(self._browse_data_dir)
        data_dir_hbox = QHBoxLayout()
        data_dir_hbox.addWidget(self.data_dir_edit)
        data_dir_hbox.addWidget(browse_data_btn)
        general_form_layout.addRow("پوشه داده‌های برنامه:", data_dir_hbox)
        main_dialog_layout.addWidget(general_group)

        # --- گروه تنظیمات ترجمه (عمومی) ---
        translation_options_group = QGroupBox("تنظیمات عمومی ترجمه")
        translation_options_form_layout = QFormLayout(translation_options_group)

        self.target_lang_edit = QLineEdit()
        self.target_lang_edit.setPlaceholderText("مثلاً zh، fa، en یا کد زبان دلخواه")
        translation_options_form_layout.addRow("کد زبان مقصد (پیام‌های خروجی):", self.target_lang_edit)

        self.translate_outgoing_checkbox = QCheckBox("ترجمه پیام‌های خروجی من فعال باشد")
        self.translate_outgoing_checkbox.setToolTip(
            "اگر فعال باشد، پیام‌هایی که ارسال می‌کنید قبل از ارسال به زبان مقصد بالا ترجمه می‌شوند."
        )
        translation_options_form_layout.addRow("", self.translate_outgoing_checkbox)
        main_dialog_layout.addWidget(translation_options_group)

        # --- گروه تنظیمات سرویس ترجمه Node.js و مرورگر ---
        translation_service_group = QGroupBox("تنظیمات سرویس ترجمه و مرورگر (پیشرفته)")
        translation_service_form_layout = QFormLayout(translation_service_group)

        self.websocket_uri_edit = QLineEdit()
        self.websocket_uri_edit.setPlaceholderText(constants.DEFAULT_TRANSLATION_SERVICE_WEBSOCKET_URI)
        translation_service_form_layout.addRow("آدرس WebSocket سرویس ترجمه:", self.websocket_uri_edit)

        self.node_executable_path_edit = QLineEdit()
        self.node_executable_path_edit.setPlaceholderText(f"پیش‌فرض: '{constants.DEFAULT_NODE_EXECUTABLE_PATH}' (باید در PATH باشد)")
        browse_node_exec_btn = QPushButton("انتخاب فایل...")
        browse_node_exec_btn.clicked.connect(lambda: self._browse_executable_file(self.node_executable_path_edit, "انتخاب فایل اجرایی Node.js"))
        node_exec_hbox = QHBoxLayout()
        node_exec_hbox.addWidget(self.node_executable_path_edit)
        node_exec_hbox.addWidget(browse_node_exec_btn)
        translation_service_form_layout.addRow("مسیر فایل اجرایی Node.js:", node_exec_hbox)
        
        self.node_script_path_edit = QLineEdit()
        browse_node_script_btn = QPushButton("انتخاب فایل...")
        browse_node_script_btn.clicked.connect(lambda: self._browse_specific_script_file(self.node_script_path_edit, "انتخاب اسکریپت سرویس Node.js", "NodeJsTranslator"))
        node_script_hbox = QHBoxLayout()
        node_script_hbox.addWidget(self.node_script_path_edit)
        node_script_hbox.addWidget(browse_node_script_btn)
        translation_service_form_layout.addRow("مسیر اسکریپت سرویس Node.js:", node_script_hbox)

        self.chrome_executable_path_edit = QLineEdit()
        browse_chrome_exec_btn = QPushButton("انتخاب فایل...")
        browse_chrome_exec_btn.clicked.connect(lambda: self._browse_executable_file(self.chrome_executable_path_edit, "انتخاب فایل اجرایی Google Chrome"))
        chrome_exec_hbox = QHBoxLayout()
        chrome_exec_hbox.addWidget(self.chrome_executable_path_edit)
        chrome_exec_hbox.addWidget(browse_chrome_exec_btn)
        translation_service_form_layout.addRow("مسیر فایل اجرایی Chrome:", chrome_exec_hbox)

        self.chrome_user_data_dir_edit = QLineEdit()
        browse_chrome_profile_btn = QPushButton("انتخاب پوشه...")
        browse_chrome_profile_btn.clicked.connect(lambda: self._browse_specific_directory(self.chrome_user_data_dir_edit, "انتخاب پوشه پروفایل Chrome برای Gemini"))
        chrome_profile_hbox = QHBoxLayout()
        chrome_profile_hbox.addWidget(self.chrome_user_data_dir_edit)
        chrome_profile_hbox.addWidget(browse_chrome_profile_btn)
        translation_service_form_layout.addRow("مسیر پوشه پروفایل Chrome (UserDataDir):", chrome_profile_hbox)

        # 1. 🔧 اضافه کردن فیلد در UI (در متد _init_ui)
        self.chrome_profile_directory_edit = QLineEdit()
        self.chrome_profile_directory_edit.setPlaceholderText("مثلاً Profile 8")
        translation_service_form_layout.addRow("نام پوشه پروفایل Chrome:", self.chrome_profile_directory_edit)
        
        self.max_concurrent_ws_requests_spinbox = QSpinBox()
        self.max_concurrent_ws_requests_spinbox.setRange(1, 10)
        self.max_concurrent_ws_requests_spinbox.setToolTip("حداکثر تعداد درخواست‌های همزمانی که به سرویس Node.js ارسال می‌شود.")
        translation_service_form_layout.addRow("حداکثر درخواست‌های همزمان به سرویس:", self.max_concurrent_ws_requests_spinbox)

        main_dialog_layout.addWidget(translation_service_group)


        # --- گروه URLهای مترجم Gemini (برای مسیرهای مختلف) ---
        # فیلدهای مسیر اسکریپت از این بخش‌ها حذف شده‌اند.
        gemini_urls_group = QGroupBox("تنظیمات URL های مترجم Gemini/Bard برای مسیرهای مختلف")
        gemini_urls_form_layout = QFormLayout(gemini_urls_group)

        self.incoming_high_priority_gemini_url_edit = QLineEdit()
        gemini_urls_form_layout.addRow("URL مترجم (ورودی - اولویت بالا):", self.incoming_high_priority_gemini_url_edit)

        self.incoming_low_priority_gemini_url_edit = QLineEdit()
        gemini_urls_form_layout.addRow("URL مترجم (ورودی - اولویت پایین):", self.incoming_low_priority_gemini_url_edit)

        self.outgoing_high_priority_gemini_url_edit = QLineEdit()
        gemini_urls_form_layout.addRow("URL مترجم (خروجی - اولویت بالا):", self.outgoing_high_priority_gemini_url_edit)

        self.outgoing_low_priority_gemini_url_edit = QLineEdit()
        gemini_urls_form_layout.addRow("URL مترجم (خروجی - اولویت پایین):", self.outgoing_low_priority_gemini_url_edit)
        main_dialog_layout.addWidget(gemini_urls_group)


        # --- گروه تنظیمات اتصال به تلگرام (بدون تغییر زیاد) ---
        telegram_group = QGroupBox("تنظیمات اتصال به تلگرام")
        telegram_form_layout = QFormLayout(telegram_group)
        self.tg_api_id_edit = QLineEdit()
        self.tg_api_id_edit.setPlaceholderText("شناسه عددی API تلگرام (از my.telegram.org)")
        telegram_form_layout.addRow("API ID تلگرام:", self.tg_api_id_edit)
        self.tg_api_hash_edit = QLineEdit()
        self.tg_api_hash_edit.setPlaceholderText("رشته هش API تلگرام (از my.telegram.org)")
        telegram_form_layout.addRow("API Hash تلگرام:", self.tg_api_hash_edit)
        self.tg_phone_edit = QLineEdit()
        self.tg_phone_edit.setPlaceholderText("شماره تلفن با کد کشور (مثلا +989123456789)")
        telegram_form_layout.addRow("شماره تلفن تلگرام:", self.tg_phone_edit)
        main_dialog_layout.addWidget(telegram_group)

        # --- انتخاب حالت مدیر پروکسی ---
        proxy_mode_group = QGroupBox("حالت مدیریت پروکسی تلگرام")
        proxy_mode_layout = QFormLayout(proxy_mode_group)
        self.proxy_mode_combo = QComboBox()
        self.proxy_mode_combo.addItem("دستی (تنظیمات فعلی)", "manual")
        self.proxy_mode_combo.addItem("خودکار (منابع GitHub و ۱۶ Worker)", "automatic")
        proxy_mode_layout.addRow("روش مدیریت پروکسی:", self.proxy_mode_combo)
        main_dialog_layout.addWidget(proxy_mode_group)

        # --- گروه مدیریت خودکار پروکسی ---
        self.auto_proxy_group = QGroupBox("مدیریت خودکار پروکسی تلگرام")
        auto_proxy_layout = QVBoxLayout(self.auto_proxy_group)
        auto_proxy_layout.addWidget(QLabel(
            "هر منبع یک فایل متنی SOCKS/HTTP با یک endpoint در هر خط است. "
            "برای امنیت، فقط HTTPS از raw.githubusercontent.com پذیرفته می‌شود."
        ))
        self.proxy_sources_edit = QPlainTextEdit()
        self.proxy_sources_edit.setMinimumHeight(120)
        self.proxy_sources_edit.setPlaceholderText(
            '[{"name":"source","protocol":"socks5","url":"https://raw.githubusercontent.com/owner/repo/main/proxies.txt","enabled":true}]'
        )
        auto_proxy_layout.addWidget(self.proxy_sources_edit)

        proxy_actions_layout = QHBoxLayout()
        self.fetch_proxies_button = QPushButton("Fetch Proxies")
        self.refresh_proxies_button = QPushButton("Refresh")
        self.fetch_proxies_button.clicked.connect(self._fetch_proxy_sources)
        self.refresh_proxies_button.clicked.connect(self._refresh_proxy_pool)
        proxy_actions_layout.addWidget(self.fetch_proxies_button)
        proxy_actions_layout.addWidget(self.refresh_proxies_button)
        auto_proxy_layout.addLayout(proxy_actions_layout)

        self.proxy_status_label = QLabel("وضعیت مدیر پروکسی آماده است.")
        self.proxy_status_label.setWordWrap(True)
        auto_proxy_layout.addWidget(self.proxy_status_label)
        main_dialog_layout.addWidget(self.auto_proxy_group)

        if self.proxy_controller is not None:
            self.proxy_controller.status_changed.connect(self._update_proxy_status)
            self.proxy_controller.pool_updated.connect(self._handle_proxy_pool_updated)
            self.proxy_controller.scan_progress.connect(self._handle_proxy_scan_progress)
            self.proxy_controller.proxy_selected.connect(self._handle_proxy_selected)
            self.proxy_controller.health_changed.connect(self._handle_proxy_health)
            self.proxy_status_label.setText(self.proxy_controller.get_status())
        else:
            self.fetch_proxies_button.setEnabled(False)
            self.refresh_proxies_button.setEnabled(False)

        self.proxy_mode_combo.currentIndexChanged.connect(self._update_proxy_mode_ui)

        # --- تنظیمات دستی موجود حفظ می‌شود ---
        self.proxy_group_box = QGroupBox("تنظیمات پروکسی دستی تلگرام (اختیاری)")
        self.proxy_group_box.setCheckable(True)
        self.proxy_group_box.setObjectName("ProxySettingsGroup")
        proxy_form_layout = QFormLayout(self.proxy_group_box)
        self.proxy_type_combo = QComboBox()
        self.proxy_type_combo.addItems(["socks5", "socks4", "http"])
        proxy_form_layout.addRow("نوع پروکسی:", self.proxy_type_combo)
        self.proxy_address_edit = QLineEdit()
        self.proxy_address_edit.setPlaceholderText("مثلا 127.0.0.1 یا آدرس دامنه")
        proxy_form_layout.addRow("آدرس پروکسی:", self.proxy_address_edit)
        self.proxy_port_edit = QLineEdit()
        self.proxy_port_edit.setPlaceholderText("مثلا 1080 یا 8080")
        proxy_form_layout.addRow("پورت پروکسی:", self.proxy_port_edit)
        self.proxy_username_edit = QLineEdit()
        self.proxy_username_edit.setPlaceholderText("(اختیاری)")
        proxy_form_layout.addRow("نام کاربری پروکسی:", self.proxy_username_edit)
        self.proxy_password_edit = QLineEdit()
        self.proxy_password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.proxy_password_edit.setPlaceholderText("(اختیاری)")
        proxy_form_layout.addRow("رمز عبور پروکسی:", self.proxy_password_edit)
        main_dialog_layout.addWidget(self.proxy_group_box)

        main_dialog_layout.addStretch(1)

        # --- دکمه‌های پایین دیالوگ ---
        buttons_hbox = QHBoxLayout()
        save_btn = QPushButton("ذخیره تنظیمات")
        save_btn.setObjectName("SaveSettingsButton")
        save_btn.clicked.connect(self._save_settings)
        cancel_btn = QPushButton("انصراف")
        cancel_btn.setObjectName("CancelSettingsButton")
        cancel_btn.clicked.connect(self.reject)
        buttons_hbox.addSpacerItem(QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum))
        buttons_hbox.addWidget(save_btn)
        buttons_hbox.addWidget(cancel_btn)
        main_dialog_layout.addLayout(buttons_hbox)

        self.setLayout(main_dialog_layout)

    def _load_settings(self):
        """بارگذاری تنظیمات فعلی در فیلدهای دیالوگ از ConfigManager."""
        # تنظیمات عمومی
        self.data_dir_edit.setText(self.config_manager.get_data_dir())
        
        # تنظیمات ترجمه عمومی
        default_outgoing_language = "zh" if self.translation_engine == "local" else "en"
        self.target_lang_edit.setText(
            self.config_manager.get_target_lang_for_outgoing(default_outgoing_language)
        )
        self.translate_outgoing_checkbox.setChecked(self.config_manager.get_translate_outgoing_enabled())

        # تنظیمات سرویس ترجمه Node.js و مرورگر
        self.websocket_uri_edit.setText(self.config_manager.get_translation_service_websocket_uri())
        self.node_executable_path_edit.setText(self.config_manager.get_node_executable_path())
        self.node_script_path_edit.setText(self.config_manager.get_translation_service_node_script_path())
        self.chrome_executable_path_edit.setText(self.config_manager.get_chrome_executable_path())
        self.chrome_user_data_dir_edit.setText(self.config_manager.get_chrome_user_data_dir())

        # 2. 📥 بارگذاری مقدار از QSettings (در متد _load_settings)
        self.chrome_profile_directory_edit.setText(self.config_manager.get_setting("TranslationService", "chrome_profile_directory", "Profile 8", str))
        
        self.max_concurrent_ws_requests_spinbox.setValue(self.config_manager.get_max_concurrent_ws_requests())


        # بارگذاری URLهای مترجم (مسیرهای اسکریپت دیگر اینجا نیستند)
        self.incoming_high_priority_gemini_url_edit.setText(self.config_manager.get_incoming_high_priority_gemini_url_config())
        self.incoming_low_priority_gemini_url_edit.setText(self.config_manager.get_incoming_low_priority_gemini_url_config())
        self.outgoing_high_priority_gemini_url_edit.setText(self.config_manager.get_outgoing_high_priority_gemini_url_config())
        self.outgoing_low_priority_gemini_url_edit.setText(self.config_manager.get_outgoing_low_priority_gemini_url_config())

        # حذف بارگذاری مسیرهای اسکریپت قدیمی
        # self.incoming_high_priority_script_path_edit.setText(self.config_manager.get_incoming_high_priority_script_path_config())
        # ... و برای سایر مسیرهای اسکریپت ...

        # بارگذاری تنظیمات تلگرام
        self.tg_api_id_edit.setText(self.config_manager.get_setting("Telegram", "api_id", "", type_hint=str))
        self.tg_api_hash_edit.setText(self.config_manager.get_setting("Telegram", "api_hash", "", type_hint=str))
        self.tg_phone_edit.setText(self.config_manager.get_setting("Telegram", "phone_number", "", type_hint=str))

        # بارگذاری تنظیمات مدیر پروکسی
        proxy_mode = self.config_manager.get_telegram_proxy_mode()
        mode_index = self.proxy_mode_combo.findData(proxy_mode)
        self.proxy_mode_combo.setCurrentIndex(max(0, mode_index))
        self.proxy_sources_edit.setPlainText(
            json.dumps(
                self.config_manager.get_telegram_proxy_sources(),
                ensure_ascii=False,
                indent=2,
            )
        )
        self._update_proxy_mode_ui()

        # بارگذاری تنظیمات پروکسی دستی
        proxy_is_enabled = self.config_manager.get_setting("TelegramProxy", "enabled", False, type_hint=bool)
        self.proxy_group_box.setChecked(proxy_is_enabled)
        self.proxy_type_combo.setCurrentText(self.config_manager.get_setting("TelegramProxy", "type", "socks5", type_hint=str))
        self.proxy_address_edit.setText(self.config_manager.get_setting("TelegramProxy", "address", "127.0.0.1", type_hint=str))
        self.proxy_port_edit.setText(self.config_manager.get_setting("TelegramProxy", "port", "1080", type_hint=str))
        self.proxy_username_edit.setText(self.config_manager.get_setting("TelegramProxy", "username", "", type_hint=str))
        self.proxy_password_edit.setText(self.config_manager.get_setting("TelegramProxy", "password", "", type_hint=str))

    def _update_proxy_mode_ui(self, *_):
        automatic = self.proxy_mode_combo.currentData() == "automatic"
        self.auto_proxy_group.setVisible(automatic)
        self.proxy_group_box.setEnabled(not automatic)

    def _update_proxy_status(self, message: str):
        self.proxy_status_label.setText(str(message))

    def _handle_proxy_pool_updated(self, count: int, source_count: int, message: str):
        self.proxy_status_label.setText(
            f"{message}\nPool فعلی: {count} پروکسی از {source_count} منبع."
        )

    def _handle_proxy_scan_progress(self, completed: int, total: int, active: int):
        self.proxy_status_label.setText(
            f"در حال آزمایش پروکسی‌های تلگرام: {completed}/{total} بررسی‌شده؛ "
            f"{active} Worker فعال (حداکثر ۱۶)."
        )

    def _handle_proxy_selected(self, endpoint: dict):
        self.proxy_status_label.setText(
            f"پروکسی انتخاب‌شده: {endpoint.get('host')}:{endpoint.get('port')} "
            f"({endpoint.get('protocol')}). اتصال MTProto تأیید شده است."
        )

    def _handle_proxy_health(self, healthy: bool, failures: int, detail: str):
        state = "سالم" if healthy else f"ناموفق ({failures}/3)"
        self.proxy_status_label.setText(f"Health check: {state}. {detail}")

    def _read_proxy_sources_from_editor(self) -> tuple[bool, str, list[dict]]:
        try:
            raw_sources = json.loads(self.proxy_sources_edit.toPlainText())
        except json.JSONDecodeError as error:
            return False, f"JSON منابع پروکسی نامعتبر است: {error}", []
        return validate_proxy_sources(raw_sources)

    def _fetch_proxy_sources(self):
        if self.proxy_controller is None:
            QMessageBox.warning(self, "مدیر پروکسی", "مدیر پروکسی در دسترس نیست.")
            return
        valid, message, sources = self._read_proxy_sources_from_editor()
        if not valid:
            QMessageBox.warning(self, "منابع پروکسی نامعتبر", message)
            return
        self.config_manager.set_telegram_proxy_sources(sources)
        self.config_manager.save_all_settings()
        if not self.proxy_controller.fetch_proxies(sources):
            self.proxy_status_label.setText("واکشی شروع نشد؛ عملیات دیگری در حال اجراست یا منابع نامعتبرند.")

    def _refresh_proxy_pool(self):
        if self.proxy_controller is None:
            QMessageBox.warning(self, "مدیر پروکسی", "مدیر پروکسی در دسترس نیست.")
            return
        api_id = self.tg_api_id_edit.text().strip()
        api_hash = self.tg_api_hash_edit.text().strip()
        if not api_id.isdigit() or not api_hash:
            QMessageBox.warning(
                self,
                "اطلاعات تلگرام ناقص است",
                "برای آزمایش واقعی اتصال به Telegram DC، ابتدا API ID و API Hash را وارد و ذخیره کنید.",
            )
            return
        valid, message, sources = self._read_proxy_sources_from_editor()
        if not valid:
            QMessageBox.warning(self, "منابع پروکسی نامعتبر", message)
            return
        self.config_manager.set_telegram_proxy_sources(sources)
        self.config_manager.save_all_settings()
        if not self.proxy_controller.refresh_proxies(api_id, api_hash):
            self.proxy_status_label.setText("اسکن شروع نشد؛ pool خالی است یا عملیات دیگری در حال اجراست.")

    def _browse_data_dir(self): # برای انتخاب پوشه داده‌های برنامه
        self._browse_specific_directory(self.data_dir_edit, "انتخاب پوشه داده‌های برنامه")

    def _browse_specific_directory(self, target_line_edit: QLineEdit, dialog_title: str):
        current_path = target_line_edit.text().strip()
        start_path = current_path if os.path.isdir(current_path) else QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        directory = QFileDialog.getExistingDirectory(self, dialog_title, start_path)
        if directory:
            target_line_edit.setText(directory)

    def _browse_executable_file(self, target_line_edit: QLineEdit, dialog_title: str):
        current_path = target_line_edit.text().strip()
        initial_dir = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.ApplicationsLocation)
        if os.path.isfile(current_path):
            initial_dir = os.path.dirname(current_path)
        
        filter_str = "All files (*)"
        if sys.platform == "win32":
            filter_str = "Executable files (*.exe);;All files (*)"
            
        file_name, _ = QFileDialog.getOpenFileName(self, dialog_title, initial_dir, filter_str)
        if file_name:
            target_line_edit.setText(file_name)

    def _browse_specific_script_file(self, target_line_edit: QLineEdit, dialog_title: str, default_sub_dir: str = ""):
        current_path = target_line_edit.text().strip()
        initial_path_dir = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)

        # تلاش برای یافتن پوشه پروژه یا پوشه اسکریپت‌ها
        try:
            # فرض بر این است که ConfigManager در پوشه PyQtApp و SettingsDialog در PyQtApp/ui_components است
            config_file_path = os.path.abspath(self.config_manager.__class__.__module__.split('.')[0]) # PyQtApp
            project_root_dir = os.path.dirname(config_file_path) # ریشه پروژه

            if default_sub_dir: # مانند NodeJsTranslator
                potential_scripts_dir = os.path.join(project_root_dir, default_sub_dir)
                if os.path.isdir(potential_scripts_dir):
                    initial_path_dir = potential_scripts_dir
        except Exception:
            pass # اگر مسیرها به درستی پیدا نشدند، از پیش‌فرض DocumentsLocation استفاده می‌شود
            
        if os.path.isfile(current_path):
            initial_path_dir = os.path.dirname(current_path)
        elif current_path and os.path.isdir(current_path): # اگر کاربر یک پوشه را دستی وارد کرده
             initial_path_dir = current_path

        file_name, _ = QFileDialog.getOpenFileName(self, dialog_title, initial_path_dir, "JavaScript files (*.js);;All files (*.*)")
        if file_name:
            target_line_edit.setText(file_name)


    def _validate_inputs(self, settings_data: dict) -> tuple[bool, str]:
        # اعتبارسنجی برای پوشه داده‌ها
        if not settings_data["data_dir"] or not os.path.isdir(settings_data["data_dir"]):
            return False, "مسیر پوشه داده‌های برنامه نامعتبر است یا وجود ندارد."

        # اعتبارسنجی برای زبان خروجی
        lang_out = settings_data["target_lang_outgoing"]
        if lang_out and not (len(lang_out) == 2 or (len(lang_out) == 5 and lang_out[2] == '-')): # مثال: en, en-US
            return False, "کد زبان مقصد پیام‌های خروجی نامعتبر است (مثال: en, pt-BR، یا خالی بگذارید)."

        # Local mode must not depend on Node.js, Chrome or Gemini URL settings.
        if self.translation_engine == "gemini":
            # اعتبارسنجی برای تنظیمات سرویس ترجمه
            ws_uri = settings_data["websocket_uri"]
            if not (ws_uri.startswith("ws://") or ws_uri.startswith("wss://")):
                return False, "آدرس WebSocket سرویس ترجمه باید با ws:// یا wss:// شروع شود."
            
            # node_exec = settings_data["node_executable_path"] # اگر خالی باشد، یعنی از PATH استفاده می‌شود، که معمولاً مشکلی نیست.
            # if node_exec and not os.path.isfile(node_exec):
            #     return False, f"مسیر فایل اجرایی Node.js نامعتبر است: {node_exec}"

            node_script = settings_data["node_script_path"]
            if not node_script or not os.path.isfile(node_script) or not node_script.lower().endswith(".js"):
                return False, f"مسیر اسکریپت سرویس Node.js نامعتبر است یا فایل .js نیست: {node_script}"

            # chrome_exec = settings_data["chrome_executable_path"] # اگر خالی باشد، کاربر باید دستی تنظیم کند یا پیش‌فرض معتبر باشد
            # if not chrome_exec or not os.path.isfile(chrome_exec):
            #     return False, f"مسیر فایل اجرایی Google Chrome نامعتبر است: {chrome_exec}"

            # chrome_profile = settings_data["chrome_user_data_dir"] # اگر خالی باشد، Puppeteer ممکن است پروفایل موقت ایجاد کند یا خطا دهد
            # if not chrome_profile or not os.path.isdir(chrome_profile): # باید پوشه باشد
            #    return False, f"مسیر پوشه پروفایل Chrome نامعتبر است یا وجود ندارد: {chrome_profile}"

            # 4. (اختیاری) اعتبارسنجی (در _validate_inputs)
            profile_dir = settings_data["chrome_profile_directory"]
            if profile_dir and not profile_dir.lower().startswith("profile "):
                # Allow "Default" as a valid profile name too
                if profile_dir.lower() != "default":
                    return False, "نام پوشه پروفایل باید با 'Profile ' شروع شود (مثلاً: Profile 8) یا 'Default' باشد."


            # اعتبارسنجی URLهای مترجم (فقط پیشوند http/https)
            url_fields = [
                ("incoming_high_priority_gemini_url", "URL مترجم (ورودی - بالا)"),
                ("incoming_low_priority_gemini_url", "URL مترجم (ورودی - پایین)"),
                ("outgoing_high_priority_gemini_url", "URL مترجم (خروجی - بالا)"),
                ("outgoing_low_priority_gemini_url", "URL مترجم (خروجی - پایین)"),
            ]
            for key, label in url_fields:
                value = settings_data[key]
                if value and not (value.startswith("http://") or value.startswith("https://")):
                    return False, f"{label} باید با http:// یا https:// شروع شود."
            
        # حذف اعتبارسنجی مسیرهای اسکریپت قدیمی

        # اعتبارسنجی تنظیمات تلگرام (بدون تغییر)
        if settings_data["tg_api_id"].strip(): 
            if not settings_data["tg_api_id"].isdigit(): return False, "API ID تلگرام باید فقط شامل اعداد باشد."
            if not settings_data["tg_api_hash"].strip(): return False, "API Hash تلگرام نمی‌تواند خالی باشد اگر API ID وارد شده است."
            if not settings_data["tg_phone"].strip(): return False, "شماره تلفن تلگرام نمی‌تواند خالی باشد اگر API ID وارد شده است."
            if not settings_data["tg_phone"].startswith("+") or not all(c.isdigit() for c in settings_data["tg_phone"][1:]):
                return False, "شماره تلفن تلگرام باید با '+' شروع شود و بقیه آن شامل اعداد باشد (مثلا +989123456789)."

        # اعتبارسنجی حالت و منابع مدیر پروکسی
        if settings_data["proxy_mode"] not in {"manual", "automatic"}:
            return False, "حالت مدیریت پروکسی نامعتبر است."
        valid_sources, source_message, _ = validate_proxy_sources(settings_data["proxy_sources"])
        if settings_data["proxy_mode"] == "automatic" and not valid_sources:
            return False, source_message

        # اعتبارسنجی پروکسی دستی؛ در حالت خودکار این فیلدها فقط برای حفظ تنظیمات قبلی نگهداری می‌شوند.
        if settings_data["proxy_mode"] == "manual" and settings_data["proxy_enabled"]:
            if not settings_data["proxy_address"].strip(): return False, "آدرس پروکسی نمی‌تواند خالی باشد زمانی که پروکسی فعال است."
            try:
                proxy_p = int(settings_data["proxy_port_str"])
                if not (1 <= proxy_p <= 65535): raise ValueError("پورت خارج از محدوده است")
            except ValueError: return False, "پورت پروکسی باید یک عدد صحیح بین 1 و 65535 باشد."
            if bool(settings_data["proxy_username"]) != bool(settings_data["proxy_password"]):
                return False, "نام کاربری و رمز عبور پروکسی باید هر دو تکمیل شوند یا هر دو خالی باشند."
            
        return True, "اعتبارسنجی موفقیت‌آمیز بود."

    def _save_settings(self):
        valid_sources, source_message, parsed_sources = self._read_proxy_sources_from_editor()
        if not valid_sources and self.proxy_mode_combo.currentData() == "automatic":
            QMessageBox.warning(self, "منابع پروکسی نامعتبر", source_message)
            return
        if not valid_sources:
            parsed_sources = self.config_manager.get_telegram_proxy_sources()

        current_settings_data = {
            # عمومی
            "data_dir": self.data_dir_edit.text().strip(),
            # ترجمه عمومی
            "target_lang_outgoing": self.target_lang_edit.text().strip().lower(),
            constants.SETTING_TRANSLATE_OUTGOING_ENABLED: self.translate_outgoing_checkbox.isChecked(),
            
            # سرویس ترجمه و مرورگر
            "websocket_uri": self.websocket_uri_edit.text().strip(),
            "node_executable_path": self.node_executable_path_edit.text().strip(),
            "node_script_path": self.node_script_path_edit.text().strip(),
            "chrome_executable_path": self.chrome_executable_path_edit.text().strip(),
            "chrome_user_data_dir": self.chrome_user_data_dir_edit.text().strip(),

            # 3. 💾 ذخیره مقدار در QSettings (در متد _save_settings)
            "chrome_profile_directory": self.chrome_profile_directory_edit.text().strip(),

            "max_concurrent_ws_requests": self.max_concurrent_ws_requests_spinbox.value(),

            # URL های مترجم
            "incoming_high_priority_gemini_url": self.incoming_high_priority_gemini_url_edit.text().strip(),
            "incoming_low_priority_gemini_url": self.incoming_low_priority_gemini_url_edit.text().strip(),
            "outgoing_high_priority_gemini_url": self.outgoing_high_priority_gemini_url_edit.text().strip(),
            "outgoing_low_priority_gemini_url": self.outgoing_low_priority_gemini_url_edit.text().strip(),
            
            # حذف مسیرهای اسکریپت قدیمی از دیکشنری ذخیره
            # "incoming_high_priority_script_path": self.incoming_high_priority_script_path_edit.text().strip(),
            # ... و برای سایر script_path ها ...
            
            # تلگرام
            "tg_api_id": self.tg_api_id_edit.text().strip(),
            "tg_api_hash": self.tg_api_hash_edit.text().strip(),
            "tg_phone": self.tg_phone_edit.text().strip(),
            # پروکسی
            "proxy_mode": self.proxy_mode_combo.currentData(),
            "proxy_sources": parsed_sources,
            "proxy_enabled": self.proxy_group_box.isChecked(),
            "proxy_type": self.proxy_type_combo.currentText(),
            "proxy_address": self.proxy_address_edit.text().strip(),
            "proxy_port_str": self.proxy_port_edit.text().strip(),
            "proxy_username": self.proxy_username_edit.text().strip(),
            "proxy_password": self.proxy_password_edit.text()
        }

        is_valid, message = self._validate_inputs(current_settings_data)
        if not is_valid:
            QMessageBox.warning(self, "خطا در ورودی‌ها", message)
            return

        # ذخیره تنظیمات عمومی
        self.config_manager.set_data_dir(current_settings_data["data_dir"])
        # ذخیره تنظیمات ترجمه عمومی
        self.config_manager.set_target_lang_for_outgoing(current_settings_data["target_lang_outgoing"])
        self.config_manager.set_translate_outgoing_enabled(current_settings_data[constants.SETTING_TRANSLATE_OUTGOING_ENABLED])

        # ذخیره تنظیمات سرویس ترجمه و مرورگر
        self.config_manager.set_translation_service_websocket_uri(current_settings_data["websocket_uri"])
        self.config_manager.set_node_executable_path(current_settings_data["node_executable_path"])
        self.config_manager.set_translation_service_node_script_path(current_settings_data["node_script_path"])
        self.config_manager.set_chrome_executable_path(current_settings_data["chrome_executable_path"])
        self.config_manager.set_chrome_user_data_dir(current_settings_data["chrome_user_data_dir"])

        # 3. 💾 ذخیره مقدار در QSettings (در متد _save_settings)
        self.config_manager.set_setting("TranslationService", "chrome_profile_directory", current_settings_data["chrome_profile_directory"])

        self.config_manager.set_max_concurrent_ws_requests(current_settings_data["max_concurrent_ws_requests"])

        # ذخیره URLهای مترجم
        self.config_manager.set_incoming_high_priority_gemini_url_config(current_settings_data["incoming_high_priority_gemini_url"])
        self.config_manager.set_incoming_low_priority_gemini_url_config(current_settings_data["incoming_low_priority_gemini_url"])
        self.config_manager.set_outgoing_high_priority_gemini_url_config(current_settings_data["outgoing_high_priority_gemini_url"])
        self.config_manager.set_outgoing_low_priority_gemini_url_config(current_settings_data["outgoing_low_priority_gemini_url"])

        # حذف ذخیره مسیرهای اسکریپت قدیمی
        # self.config_manager.set_incoming_high_priority_script_path_config(...)
        # ...

        # ذخیره تنظیمات تلگرام
        self.config_manager.set_setting("Telegram", "api_id", current_settings_data["tg_api_id"])
        self.config_manager.set_setting("Telegram", "api_hash", current_settings_data["tg_api_hash"])
        self.config_manager.set_setting("Telegram", "phone_number", current_settings_data["tg_phone"])

        # ذخیره حالت مدیر پروکسی و registry منابع
        self.config_manager.set_telegram_proxy_mode(current_settings_data["proxy_mode"])
        self.config_manager.set_telegram_proxy_sources(current_settings_data["proxy_sources"])

        # ذخیره تنظیمات دستی پروکسی؛ حتی در حالت خودکار، مقادیر قبلی را حفظ کن.
        self.config_manager.set_setting("TelegramProxy", "enabled", current_settings_data["proxy_enabled"])
        if current_settings_data["proxy_enabled"]:
            self.config_manager.set_setting("TelegramProxy", "type", current_settings_data["proxy_type"])
            self.config_manager.set_setting("TelegramProxy", "address", current_settings_data["proxy_address"])
            self.config_manager.set_setting("TelegramProxy", "port", current_settings_data["proxy_port_str"]) # ذخیره به عنوان رشته
            self.config_manager.set_setting("TelegramProxy", "username", current_settings_data["proxy_username"])
            self.config_manager.set_setting("TelegramProxy", "password", current_settings_data["proxy_password"])
        
        self.config_manager.save_all_settings() # اطمینان از ذخیره نهایی
        QMessageBox.information(self, "ذخیره تنظیمات", "تنظیمات با موفقیت ذخیره شد.")
        self.settings_saved_signal.emit()
        self.accept()