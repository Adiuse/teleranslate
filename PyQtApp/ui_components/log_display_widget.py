# PyQtApp/ui_components/log_display_widget.py

from PyQt6.QtWidgets import QWidget, QVBoxLayout, QTextBrowser, QGroupBox
from PyQt6.QtGui import QFont
from PyQt6.QtCore import Qt, pyqtSlot

class LogDisplayWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._init_ui()

    def _init_ui(self):
        # استفاده از QGroupBox برای گروه‌بندی بصری
        group_box = QGroupBox("لاگ عملیات و خطاهای برنامه", self)
        main_layout = QVBoxLayout(self) # Layout اصلی ویجت LogDisplayWidget
        main_layout.setContentsMargins(0,0,0,0)
        main_layout.addWidget(group_box)

        log_layout = QVBoxLayout(group_box) # Layout داخلی GroupBox

        self.log_browser = QTextBrowser()
        self.log_browser.setFont(QFont("Consolas", 9)) # فونت مناسب برای لاگ
        self.log_browser.setReadOnly(True)
        self.log_browser.setLineWrapMode(QTextBrowser.LineWrapMode.WidgetWidth) # جلوگیری از شکستن خطوط طولانی لاگ (اختیاری)
        # self.log_browser.setMaximumHeight(150) # ارتفاع حداکثر در فایل اصلی شما بود، می‌توان آن را قابل تنظیم کرد

        log_layout.addWidget(self.log_browser)
        # self.setLayout(main_layout) # Layout اصلی ویجت قبلاً تنظیم شده است

    @pyqtSlot(str) # اسلات برای دریافت پیام لاگ از main_app (از طریق سیگنال)
    def append_log_message(self, log_entry: str):
        """یک پیام لاگ جدید به QTextBrowser اضافه می‌کند."""
        self.log_browser.append(log_entry)
        self.log_browser.ensureCursorVisible() # اسکرول خودکار به آخرین پیام

    def set_maximum_height(self, height: int):
        """تنظیم ارتفاع حداکثر برای ویجت لاگ."""
        self.log_browser.setMaximumHeight(height)