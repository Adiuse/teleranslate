"""Startup selector for the translation engine."""

from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QRadioButton,
    QVBoxLayout,
)


class TranslationEngineDialog(QDialog):
    """Require an explicit engine choice for every application run."""

    def __init__(self, last_used_engine: str = "gemini", parent=None):
        super().__init__(parent)
        self.setWindowTitle("انتخاب موتور ترجمه")
        self.setMinimumWidth(440)
        self.setModal(True)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("برای این اجرا، موتور ترجمه را انتخاب کنید:"))

        self.gemini_radio = QRadioButton("Gemini — ترجمه آنلاین")
        self.local_radio = QRadioButton("مدل محلی — اجرا روی CPU و بدون GPU")
        self.gemini_radio.setToolTip(
            "از سرویس فعلی Gemini و تنظیمات Node.js/Chrome استفاده می‌کند."
        )
        self.local_radio.setToolTip(
            "برای اجرا، runtime سازگار llama-cpp-python و وابستگی‌های محلی باید یک‌بار نصب باشند. "
            "فایل Hy-MT3 در اولین استفاده دانلود می‌شود؛ پس از آن ترجمه آفلاین است."
        )
        layout.addWidget(self.gemini_radio)
        layout.addWidget(self.local_radio)

        if (last_used_engine or "").strip().lower() == "local":
            self.local_radio.setChecked(True)
        else:
            self.gemini_radio.setChecked(True)

        layout.addWidget(
            QLabel(
                "انتخاب فقط برای نشست فعلی اعمال می‌شود. "
                "می‌توانید در اجرای بعدی موتور دیگری انتخاب کنید."
            )
        )

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @property
    def selected_engine(self) -> str:
        return "local" if self.local_radio.isChecked() else "gemini"
