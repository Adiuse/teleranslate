# PyQtApp/ui_components/top_bar_widget.py

import os
from PyQt6.QtWidgets import (QWidget, QHBoxLayout, QVBoxLayout, QLabel, QPushButton, QSpacerItem, QSizePolicy)
from PyQt6.QtCore import pyqtSignal, Qt, QSize, pyqtSlot
from PyQt6.QtGui import QPixmap

try:
    from .. import constants
except ImportError:
    import constants # type: ignore

current_dir = os.path.dirname(os.path.abspath(__file__))
pyqt_app_dir = os.path.dirname(current_dir)
ICONS_DIR = os.path.join(pyqt_app_dir, "assets", "icons")


class TopBarWidget(QWidget):
    settings_button_clicked = pyqtSignal()
    translate_last_visible_messages_requested = pyqtSignal(int)
    translate_bulk_recent_untranslated_requested = pyqtSignal()
    translate_all_chat_untranslated_requested = pyqtSignal()
    clear_chat_translations_requested = pyqtSignal()
    connect_telegram_button_clicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._init_ui()
        self._current_chat_type = constants.CHAT_TYPE_UNKNOWN
        # Apply the new stylesheet after UI initialization
        self.setStyleSheet(self._get_qss())
        # Set initial state of lights to OFF (Red)
        self._update_status_light(self.telegram_status_light, False)
        self._update_status_light(self.gemini_status_light, False)

    def _get_qss(self) -> str:
        """
        Returns a QSS string to style the TopBarWidget, ensuring its buttons
        match the modern, flat style of the InputAreaWidget.
        """
        return """
        TopBarWidget {
            background-color: #f5f7fa;
            border-bottom: 1px solid #e1e5eb;
            padding: 5px;
        }
        QPushButton {
            border: none; border-radius: 5px; padding: 6px 12px;
            font-family: "B Homa", sans-serif; font-size: 9pt; font-weight: bold;
            background-color: #e9e9f0; color: #333;
        }
        QPushButton:hover { background-color: #dcdfe6; }
        QPushButton:pressed { background-color: #c8cde0; }
        QPushButton:disabled { background-color: #f5f5f5; color: #b0b0b0; }

        QPushButton#ConnectTelegramButton {
            background-color: #007aff; color: white;
        }
        QPushButton#ConnectTelegramButton:hover { background-color: #006ee6; }
        
        QPushButton#ConnectTelegramButton[connected="true"] {
            background-color: #4CAF50; color: white;
        }
        QPushButton#ConnectTelegramButton[connected="true"]:hover {
            background-color: #45a049;
        }

        QPushButton#ClearChatButton {
            background-color: #e74c3c; color: white;
        }
        QPushButton#ClearChatButton:hover { background-color: #c0392b; }
        
        QLabel#ActiveChatLabel {
            color: #333; font-weight: bold; font-size: 11pt; padding-left: 5px;
        }

        /* Style for the status light labels */
        QLabel#TelegramStatusLight, QLabel#GeminiStatusLight {
            min-width: 64px; max-width: 64px;
            min-height: 64px; max-height: 64px;
        }
        """
    
    def _init_ui(self):
        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(5, 5, 5, 5)
        main_layout.setSpacing(10)

        # --- Connection Status Section (Button + Lights) ---
        connection_status_container = QWidget()
        connection_v_layout = QVBoxLayout(connection_status_container)
        connection_v_layout.setContentsMargins(0, 0, 0, 0)
        connection_v_layout.setSpacing(4)
        connection_v_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.connect_telegram_button = QPushButton("اتصال به تلگرام")
        self.connect_telegram_button.setObjectName("ConnectTelegramButton")
        self.connect_telegram_button.setToolTip("اتصال یا قطع اتصال از حساب تلگرام")
        self.connect_telegram_button.clicked.connect(self.connect_telegram_button_clicked)
        connection_v_layout.addWidget(self.connect_telegram_button)

        lights_h_layout = QHBoxLayout()
        lights_h_layout.setSpacing(8)
        lights_h_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        self.gemini_status_light = QLabel()
        self.gemini_status_light.setObjectName("GeminiStatusLight")
        self.gemini_status_light.setToolTip("وضعیت سرویس ترجمه (Gemini)")
        lights_h_layout.addWidget(self.gemini_status_light)

        self.telegram_status_light = QLabel()
        self.telegram_status_light.setObjectName("TelegramStatusLight")
        self.telegram_status_light.setToolTip("وضعیت اتصال به تلگرام")
        lights_h_layout.addWidget(self.telegram_status_light)

        connection_v_layout.addLayout(lights_h_layout)
        main_layout.addWidget(connection_status_container)

        # --- Active Chat Info Section ---
        self.chat_type_icon_label = QLabel()
        self.chat_type_icon_label.setObjectName("ChatTypeIconLabel")
        self.chat_type_icon_label.setFixedSize(QSize(18, 18))
        self.chat_type_icon_label.setScaledContents(True)
        self.chat_type_icon_label.setToolTip("نوع چت فعال")
        main_layout.addWidget(self.chat_type_icon_label)

        self.active_chat_label = QLabel("چت فعال: مشخص نیست")
        self.active_chat_label.setObjectName("ActiveChatLabel")
        self.active_chat_label.setWordWrap(False)
        main_layout.addWidget(self.active_chat_label, 1)

        main_layout.addSpacerItem(QSpacerItem(20, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum))

        # --- Action Buttons Section ---
        self.translate_last_button = QPushButton("ترجمه آخرین")
        self.translate_last_button.setObjectName("TranslateLastButton")
        self.translate_last_button.setToolTip("ترجمه آخرین پیام(های) نمایش داده شده که ترجمه نشده‌اند")
        self.translate_last_button.clicked.connect(lambda: self.translate_last_visible_messages_requested.emit(1))
        self.translate_last_button.setEnabled(False)
        main_layout.addWidget(self.translate_last_button)

        num_recent_for_bulk = constants.NUM_RECENT_MESSAGES_FOR_BULK_TRANSLATE
        self.translate_bulk_recent_button = QPushButton(f"ترجمه {num_recent_for_bulk} پیام")
        self.translate_bulk_recent_button.setObjectName("TranslateBulkRecentButton")
        self.translate_bulk_recent_button.setToolTip(f"ترجمه {num_recent_for_bulk} پیام آخر ترجمه نشده این چت")
        self.translate_bulk_recent_button.clicked.connect(self.translate_bulk_recent_untranslated_requested)
        self.translate_bulk_recent_button.setEnabled(False)
        main_layout.addWidget(self.translate_bulk_recent_button)

        self.translate_all_chat_button = QPushButton("ترجمه همه چت")
        self.translate_all_chat_button.setObjectName("TranslateAllChatButton")
        self.translate_all_chat_button.setToolTip("ترجمه تمام پیام‌های ترجمه نشده این چت (ممکن است زمان‌بر باشد)")
        self.translate_all_chat_button.clicked.connect(self.translate_all_chat_untranslated_requested)
        self.translate_all_chat_button.setEnabled(False)
        main_layout.addWidget(self.translate_all_chat_button)

        self.clear_chat_button = QPushButton("پاکسازی چت")
        self.clear_chat_button.setObjectName("ClearChatButton")
        self.clear_chat_button.setToolTip("پاکسازی تمام پیام‌های ذخیره شده برای این چت")
        self.clear_chat_button.clicked.connect(self.clear_chat_translations_requested)
        self.clear_chat_button.setEnabled(False)
        main_layout.addWidget(self.clear_chat_button)

        self.settings_button = QPushButton("تنظیمات")
        self.settings_button.setObjectName("SettingsButton")
        self.settings_button.clicked.connect(self.settings_button_clicked)
        main_layout.addWidget(self.settings_button)

        self.setLayout(main_layout)
        self._update_chat_type_icon(None)

    def _update_status_light(self, light_label: QLabel, is_on: bool):
        """Sets the pixmap for a status light label based on its state."""
        icon_name = "green_light.svg" if is_on else "red_light.svg"
        icon_path = os.path.join(ICONS_DIR, icon_name)
        pixmap = QPixmap(icon_path)
        if pixmap.isNull():
            icon_path_png = icon_path.replace(".svg", ".png")
            pixmap = QPixmap(icon_path_png)
        
        light_label.setPixmap(pixmap.scaled(QSize(64, 64), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))

    @pyqtSlot(bool)
    def update_gemini_status(self, is_ready: bool):
        """Public slot to update the Gemini status light from the main app."""
        self._update_status_light(self.gemini_status_light, is_ready)

    def update_active_chat(self, chat_title: str | None, chat_type: str | None):
        self._current_chat_type = chat_type if chat_type else constants.CHAT_TYPE_UNKNOWN
        if chat_title:
            display_title = chat_title 
            self.active_chat_label.setText(f"{display_title}")
            self.active_chat_label.setToolTip(f"{chat_title}\nType: {self._current_chat_type}")
            self._update_chat_type_icon(self._current_chat_type)
        else:
            self.active_chat_label.setText("چت فعال: مشخص نیست")
            self.active_chat_label.setToolTip("")
            self._update_chat_type_icon(None)

    def _update_chat_type_icon(self, chat_type: str | None):
        icon_filename = None
        tooltip_text = "نوع چت: "
        effective_chat_type = chat_type
        if chat_type == constants.CHAT_TYPE_PRIVATE:
            effective_chat_type = constants.CHAT_TYPE_USER
        elif chat_type == constants.CHAT_TYPE_SUPERGROUP:
            effective_chat_type = constants.CHAT_TYPE_GROUP
        
        if effective_chat_type == constants.CHAT_TYPE_USER:
            icon_filename = "user_icon.svg"; tooltip_text += "کاربر"
        elif effective_chat_type == constants.CHAT_TYPE_GROUP:
            icon_filename = "group_icon.svg"; tooltip_text += "گروه"
        elif effective_chat_type == constants.CHAT_TYPE_CHANNEL:
            icon_filename = "channel_icon.svg"; tooltip_text += "کانال"
        elif effective_chat_type == constants.CHAT_TYPE_BOT:
            icon_filename = "bot_icon.svg"; tooltip_text += "بات"
        else: 
            icon_filename = "unknown_icon.svg"; tooltip_text += "نامشخص"

        if icon_filename:
            icon_path = os.path.join(ICONS_DIR, icon_filename)
            if os.path.exists(icon_path):
                pixmap = QPixmap(icon_path)
                self.chat_type_icon_label.setPixmap(pixmap)
            else:
                icon_path_png = os.path.join(ICONS_DIR, icon_filename.replace(".svg", ".png"))
                if os.path.exists(icon_path_png):
                    pixmap = QPixmap(icon_path_png)
                    self.chat_type_icon_label.setPixmap(pixmap)
                else:
                    self.chat_type_icon_label.clear() 
            self.chat_type_icon_label.setToolTip(tooltip_text)
            self.chat_type_icon_label.setVisible(True)
        else: 
            self.chat_type_icon_label.clear()
            self.chat_type_icon_label.setToolTip("نوع چت مشخص نیست")
            self.chat_type_icon_label.setVisible(False)

    def set_chat_control_buttons_enabled(self, enabled: bool):
        self.translate_last_button.setEnabled(enabled)
        self.translate_bulk_recent_button.setEnabled(enabled)
        self.translate_all_chat_button.setEnabled(enabled)
        self.clear_chat_button.setEnabled(enabled)

    def update_telegram_button_status(self, is_connected: bool, username: str | None = None):
        self._update_status_light(self.telegram_status_light, is_connected)
        self.connect_telegram_button.setProperty("connected", is_connected)
        
        if is_connected:
            text = f"متصل ({username or 'کاربر'})"
            tooltip = "برای قطع اتصال از تلگرام کلیک کنید"
            self.connect_telegram_button.setText(text)
            self.connect_telegram_button.setToolTip(tooltip)
        else:
            self.connect_telegram_button.setText("اتصال به تلگرام")
            self.connect_telegram_button.setToolTip("برای اتصال به حساب تلگرام خود کلیک کنید")
            
        self.style().unpolish(self.connect_telegram_button)
        self.style().polish(self.connect_telegram_button)

    @pyqtSlot(bool)
    def set_bulk_translation_buttons_enabled_based_on_queue(self, enabled: bool):
        self.translate_bulk_recent_button.setEnabled(enabled)
        self.translate_all_chat_button.setEnabled(enabled)
        if enabled:
            self.translate_bulk_recent_button.setToolTip(f"ترجمه {constants.NUM_RECENT_MESSAGES_FOR_BULK_TRANSLATE} پیام آخر ترجمه نشده این چت")
            self.translate_all_chat_button.setToolTip("ترجمه تمام پیام‌های ترجمه نشده این چت (ممکن است زمان‌بر باشد)")
        else:
            tooltip_busy = "صف ترجمه در حال پردازش است. لطفاً منتظر بمانید..."
            self.translate_bulk_recent_button.setToolTip(tooltip_busy)
            self.translate_all_chat_button.setToolTip(tooltip_busy)