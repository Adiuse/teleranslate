# PyQtApp/ui_components/input_area_widget.py

import datetime
import os
import emoji # Import emoji library
import json
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout,
                             QPushButton, QSizePolicy, QLabel, QTextEdit) # Removed QGroupBox, QLineEdit
from PyQt6.QtCore import pyqtSignal, Qt, QEvent, QObject, QSize # Added QSize, Qt.Key, Qt.KeyboardModifier
from PyQt6.QtGui import QFont, QIcon # Removed QPixmap, it was not used directly here
from .. import constants # Assuming constants is in the parent directory

# --- مسیرهای پوشه‌های ایموجی را دوباره در اینجا محاسبه می‌کنیم ---
# BASE_DIR = os.path.dirname(__file__) # این خط نیاز به فعال‌سازی دارد
# EMOJI_SVG_DIR = os.path.join(BASE_DIR, "twemoji_svg") # این خط نیاز به فعال‌سازی دارد
# EMOJI_GIF_DIR = os.path.join(BASE_DIR, "Animation_gif") # این خط نیاز به فعال‌سازی دارد
# EMOJI_BUTTON_ICON_PATH = os.path.join(BASE_DIR, "icons", "emoji.png") # این خط نیاز به فعال‌سازی دارد
# --- پایان محاسبه مسیرهای ایموجی در اینجا ---


class InputAreaWidget(QWidget):
    """
    A widget that provides an input field for typing messages,
    an emoji button, and a send button.
    """
    send_message_requested = pyqtSignal(str)
    # Original signal emitted when the emoji button is clicked
    emoji_button_clicked = pyqtSignal()
    # NEW signal emitted when the mouse hovers over the emoji button
    emoji_button_hovered = pyqtSignal()

    # *********************************************************************************
    # **تغییر در اینجا: سازنده دوباره فقط parent را می‌پذیرد و مسیرها را خودش محاسبه می‌کند**
    # *********************************************************************************
    def __init__(self, parent=None): # مسیرهای ایموجی دیگر ورودی اجباری نیستند
        """Initializes the InputAreaWidget."""
        super().__init__(parent)

        # --- محاسبه و ذخیره مسیرها در سازنده ---
        # مسیر دایرکتوری فعلی که فایل input_area_widget.py در آن قرار دارد
        BASE_DIR = os.path.dirname(os.path.abspath(__file__)) # فعال‌سازی و استفاده مجدد از منطق قبلی
        self.emoji_svg_dir = os.path.join(BASE_DIR, "twemoji_svg") # ذخیره در self
        self.emoji_gif_dir = os.path.join(BASE_DIR, "Animation_gif") # ذخیره در self
        self.emoji_button_icon_path = os.path.join(BASE_DIR, "icons", "emoji.png") # ذخیره در self
        # --- پایان محاسبه و ذخیره مسیرها ---


        # Check if parent exists and has _log method before using it
        if parent and hasattr(parent, '_log') and callable(parent._log):
             parent._log("Starting InputAreaWidget.__init__...", constants.LOG_LEVEL_DEBUG)
             # لاگ کردن مسیرهای محاسبه شده در اینجا
             parent._log(f"Calculated Emoji SVG Dir (in InputAreaWidget): {self.emoji_svg_dir}", constants.LOG_LEVEL_DEBUG)
             parent._log(f"Calculated Emoji GIF Dir (in InputAreaWidget): {self.emoji_gif_dir}", constants.LOG_LEVEL_DEBUG)
             parent._log(f"Calculated Emoji Button Icon Path (in InputAreaWidget): {self.emoji_button_icon_path}", constants.LOG_LEVEL_DEBUG)
        else:
             # Fallback print if parent logger is not available
             print("DEBUG: Starting InputAreaWidget.__init__ (no parent logger)")
             print(f"DEBUG: Calculated Emoji SVG Dir (in InputAreaWidget): {self.emoji_svg_dir}")
             print(f"DEBUG: Calculated Emoji GIF Dir (in InputAreaWidget): {self.emoji_gif_dir}")
             print(f"DEBUG: Calculated Emoji Button Icon Path (in InputAreaWidget): {self.emoji_button_icon_path}")
        # *********************************************************************************


        self._init_ui()

        # Apply QSS after UI is initialized
        self.setStyleSheet(self._get_qss())

        if parent and hasattr(parent, '_log') and callable(parent._log):
            parent._log("Finished InputAreaWidget.__init__.", constants.LOG_LEVEL_DEBUG)
        else:
            print("DEBUG: Finished InputAreaWidget.__init__ (no parent logger)")


    def _init_ui(self):
        """Initializes the UI components of the input area."""
        parent_logger = None
        if self.parent() and hasattr(self.parent(), '_log') and callable(self.parent()._log):
             parent_logger = self.parent()._log

        if parent_logger: parent_logger("Starting InputAreaWidget._init_ui...", constants.LOG_LEVEL_DEBUG)
        else: print("DEBUG: Starting InputAreaWidget._init_ui (no parent logger)")

        # Use QVBoxLayout for the main layout of this widget
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(10, 10, 10, 10) # Add some padding around the whole area
        main_layout.setSpacing(5)

        # Add a QLabel for the title, centered
        title_label = QLabel("ارسال پیام جدید")
        title_label.setObjectName("title_label") # Set object name for QSS
        title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        main_layout.addWidget(title_label)

        # Use a QWidget as a container for the horizontal layout of input elements
        # This replaces the QGroupBox for better styling flexibility
        input_container = QWidget(self)
        input_container.setObjectName("input_container") # Set object name for QSS
        hbox_layout = QHBoxLayout(input_container)
        hbox_layout.setContentsMargins(0, 0, 0, 0) # No padding inside the container
        hbox_layout.setSpacing(5) # Spacing between elements

        # Create the emoji button
        self.emoji_button = QPushButton() # Start with no text
        self.emoji_button.setObjectName("emoji_button") # Set object name for QSS
        if parent_logger: parent_logger(f"Emoji button instantiated: {self.emoji_button is not None}", constants.LOG_LEVEL_DEBUG)
        else: print(f"DEBUG: Emoji button instantiated: {self.emoji_button is not None}")

        # --- Set Emoji Button Icon ---
        # Check if the icon file exists and set the icon, fallback to text if not found
        # Use the path calculated and stored in self.emoji_button_icon_path
        if os.path.exists(self.emoji_button_icon_path):
            emoji_icon = QIcon(self.emoji_button_icon_path)
            self.emoji_button.setIcon(emoji_icon)
            # Adjust icon size - might need experimentation
            self.emoji_button.setIconSize(QSize(24, 24)) # Example size, adjust as needed
            self.emoji_button.setToolTip("افزودن ایموجی") # Tooltip is good even with icon
        else:
            # Fallback to unicode text if icon file is missing
            self.emoji_button.setText("😀")
            self.emoji_button.setToolTip("افزودن ایموجی")
            # Optionally set a font for the fallback text emoji
            emoji_font = QFont()
            emoji_font.setPointSize(12) # Adjust size for the text emoji
            self.emoji_button.setFont(emoji_font)
            if parent_logger: parent_logger(f"Warning: Emoji button icon not found at {self.emoji_button_icon_path}, falling back to text.", constants.LOG_LEVEL_WARNING)
            else: print(f"Warning: Emoji button icon not found at {self.emoji_button_icon_path}, falling back to text.")
        # --- End Set Emoji Button Icon ---


        self.emoji_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.emoji_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

        # Connect the original clicked signal
        self.emoji_button.clicked.connect(self.emoji_button_clicked)

        # Install this widget as an event filter to detect hover events
        self.emoji_button.installEventFilter(self)

        # --- Replace QLineEdit with QTextEdit ---
        self.message_input_edit = QTextEdit() # Use QTextEdit for rich text (inline emojis)
        self.message_input_edit.setObjectName("message_input_edit") # Set object name for QSS
        self.message_input_edit.setPlaceholderText("پیام خود را بنویسید...")

        # *********************************************************************************
        # **کد مجدد اضافه شده: تنظیم تراز متن (و Placeholder) به سمت راست**
        # **این خط برای راست‌چین کردن Placeholder ضروری است.**
        # *********************************************************************************
        self.message_input_edit.setAlignment(Qt.AlignmentFlag.AlignRight)
        # *********************************************************************************


        # --- Set layout direction for right-to-left languages ---
        self.message_input_edit.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        # -------------------------------------------------------

        # QTextEdit doesn't have returnPressed, handle Enter key via eventFilter
        self.message_input_edit.installEventFilter(self) # Install event filter on QTextEdit

        # Adjust size policy for QTextEdit
        self.message_input_edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred) # Allow it to grow vertically
        self.message_input_edit.setMinimumHeight(30) # Set a minimum height
        self.message_input_edit.setMaximumHeight(100) # Set a maximum height before scrollbar appears

        # Add widgets to the horizontal layout container
        if parent_logger: parent_logger("Attempting to add emoji_button, message_input_edit, and send_button to hbox_layout...", constants.LOG_LEVEL_DEBUG)
        else: print("DEBUG: Attempting to add emoji_button, message_input_edit, and send_button to hbox_layout.")

        # Add the emoji button FIRST
        hbox_layout.addWidget(self.emoji_button)

        # Then add the text editor
        hbox_layout.addWidget(self.message_input_edit)

        if parent_logger: parent_logger("emoji_button and message_input_edit added to hbox_layout.", constants.LOG_LEVEL_DEBUG)
        else: print("DEBUG: emoji_button and message_input_edit added to hbox_layout.")

        self.send_button = QPushButton("ارسال")
        self.send_button.setObjectName("send_button") # Set object name for QSS
        self.send_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.send_button.clicked.connect(self._on_send_button_clicked)
        hbox_layout.addWidget(self.send_button) # Add send button last

        # Set the layout for the input container
        input_container.setLayout(hbox_layout)

        # Add the input container to the main vertical layout
        main_layout.addWidget(input_container)

        # Set the main layout for the InputAreaWidget itself
        self.setLayout(main_layout)

        # Note: setStyleSheet is typically called in __init__ after _init_ui

        if parent_logger: parent_logger("Finished InputAreaWidget._init_ui.", constants.LOG_LEVEL_DEBUG)
        else: print("DEBUG: Finished InputAreaWidget._init_ui.")

    def _get_qss(self) -> str:
        """Returns the QSS string for styling the input area."""
        # Define relative paths within the QSS if needed for background images etc.
        # For simplicity, using object names for styling most elements here.

        qss = """
        /* Style the main input area widget container */
        InputAreaWidget {
            border: 1px solid #cccccc; /* Subtle border around the whole input area */
            border-radius: 8px;
            background-color: #f8f8f8; /* Very light gray background */
            padding: 0px; /* Padding is handled by the main_layout margins */
        }

        /* Style the title label */
        QLabel#title_label { /* Using object name for specific styling */
            color: #333333;
            font-size: 10pt;
            font-weight: bold;
            margin-bottom: 5px; /* Space below the title */
            /* Alignment is set in code, QSS alignment can be tricky for QLabel in layouts */
        }

        /* Style the container holding the input elements */
        QWidget#input_container {
             background-color: transparent; /* Make the container transparent */
             border: none;
             padding: 0px;
        }


        /* Style the text input field (QTextEdit) */
        QTextEdit#message_input_edit { /* Using object name for specific styling */
            border: 1px solid #cccccc;
            border-radius: 4px;
            padding: 5px; /* Internal padding */
            background-color: #ffffff; /* White background */
            selection-background-color: #a8c9ff; /* Highlight color */
            font-family: "B Homa", sans-serif; /* Apply B Homa, fallback to generic sans-serif */
            font-size: 10pt; /* Slightly larger font */
             /* Adjust line height if needed */
             /* line-height: 1.5; */
        }

        /* Style the buttons */
        QPushButton {
            border: 1px solid #cccccc;
            border-radius: 4px;
            padding: 5px 10px; /* Vertical and horizontal padding */
            background-color: #e0e0e0; /* Light gray background */
            color: #333333; /* Dark gray text */
            font-family: "B Homa", sans-serif; /* Apply B Homa font */
            font-size: 9pt; /* Adjust font size */
            outline: none; /* Remove focus outline */
        }

        QPushButton:hover {
            background-color: #d5d5d5; /* Slightly darker on hover */
        }

        QPushButton:pressed {
            background-color: #cccccc; /* Even darker when pressed */
        }

        /* Style the emoji button specifically */
        QPushButton#emoji_button { /* Using object name for specific styling */
             /* The icon is set via setIcon, but padding/size/border can be styled */
             padding: 5px; /* Square padding for icon button */
             min-width: 30px; /* Ensure minimum size */
             max-width: 30px;
             min-height: 30px;
             max-height: 30px;
             border-radius: 4px; /* Keep border radius */
             border: 1px solid #cccccc; /* Keep border */
             background-color: #e0e0e0; /* Match other button background */
        }
         QPushButton#emoji_button:hover {
            background-color: #d5d5d5;
        }
         QPushButton#emoji_button:pressed {
            background-color: #cccccc;
        }


        /* Style the send button specifically */
        QPushButton#send_button {
            font-weight: bold;
            background-color: #4CAF50; /* Green background (Material Design Green A700) */
            color: white; /* White text */
            border: 1px solid #4CAF50;
             min-width: 60px; /* Give the send button a minimum width */
        }

        QPushButton#send_button:hover {
            background-color: #45a049; /* Darker green on hover */
            border-color: #45a049;
        }

        QPushButton#send_button:pressed {
            background-color: #39843d; /* Even darker green when pressed */
            border-color: #39843d;
        }
        """
        return qss


    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        """
        Filters events for watched objects. Used here to detect mouse enter
        events on the emoji button and Enter key press in the QTextEdit.
        """
        # Handle emoji button hover event
        if obj is self.emoji_button and event.type() == QEvent.Type.Enter:
            self.emoji_button_hovered.emit()
            return False # Allow other event processing (like tooltip)

        # Handle Enter key press in QTextEdit for sending message
        # Check if the object is the message_input_edit (QTextEdit)
        if obj is self.message_input_edit and event.type() == QEvent.Type.KeyPress:
            key_event = event # The event object can be treated as a QKeyEvent

            # Check for Enter or Return key
            if key_event.key() == Qt.Key.Key_Return or key_event.key() == Qt.Key.Key_Enter:
                # Check if Shift modifier is pressed (for new line)
                if key_event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                    # Shift+Enter: Allow default handling (insert a newline)
                    return False
                else:
                    # Only Enter: Send the message
                    self._on_send_button_clicked()
                    return True # Consume the event to prevent newline after sending

            return False # Allow other key presses to be processed normally

        # For all other objects or event types, pass the event to the base class filter
        return super().eventFilter(obj, event)


    def _on_send_button_clicked(self):
        """Handles the send button click or return press in the input field."""
        # Get plain text from QTextEdit
        message_text = self.message_input_edit.toPlainText().strip()

        if message_text:
            self.send_message_requested.emit(message_text)
            # Clearing input is typically handled by the parent (main_app)
            # self.clear_input() # Call clear_input from parent after successful send


    def get_message_text(self) -> str:
        """Returns the current plain text from the message input field."""
        if hasattr(self, 'message_input_edit') and self.message_input_edit:
            # Return plain text from QTextEdit
            return self.message_input_edit.toPlainText()
        return ""


    def clear_input(self):
        """Clears the message input field."""
        if hasattr(self, 'message_input_edit') and self.message_input_edit:
            # Clear the QTextEdit content
            self.message_input_edit.clear()

    # This method is primarily for inserting emojis selected from an emoji picker
    # Direct typing of emojis will appear as unicode characters in QTextEdit
    def insert_text_at_cursor(self, text_to_insert: str):
            """
            Inserts the given text (e.g., an emoji) at the current cursor
            position in the message input field as plain text.
            Removes the logic for inserting emojis as images to ensure
            toPlainText() returns the actual emoji characters.
            """
            if not (hasattr(self, 'message_input_edit') and self.message_input_edit):
                 # Log a warning if the text edit widget is not available
                 parent_logger = None
                 if self.parent() and hasattr(self.parent(), '_log') and callable(self.parent()._log):
                      parent_logger = self.parent()._log
                 if parent_logger: parent_logger("Warning: message_input_edit not available in insert_text_at_cursor.", constants.LOG_LEVEL_WARN)
                 else: print("Warning: message_input_edit not available in insert_text_at_cursor.")
                 return

            cursor = self.message_input_edit.textCursor()
            if not cursor.isNull():
                # *********************************************************************************
                # **تغییر در اینجا: همیشه متن اصلی (text_to_insert) را درج کنید و منطق درج تصویر را حذف کنید**
                # **این تضمین می‌کند که QTextEdit متن ساده ایموجی را نگه دارد و toPlainText() کاراکتر واقعی را برگرداند.**
                # *********************************************************************************
                # حذف کل منطق پیدا کردن فایل تصویر (emoji_list, os.path.join, os.path.exists, QPixmap, etc.)
                # و حذف منطق درج HTML img tag

                # فقط این خط برای درج متن ساده باقی می‌ماند:
                cursor.insertText(text_to_insert)
                # *********************************************************************************

                self.message_input_edit.setFocus() # Return focus to the input field
            else:
                 # Log a warning if the cursor is null
                 parent_logger = None
                 if self.parent() and hasattr(self.parent(), '_log') and callable(self.parent()._log):
                      parent_logger = self.parent()._log
                 if parent_logger: parent_logger("Warning: Text cursor is null in insert_text_at_cursor.", constants.LOG_LEVEL_WARN)
                 else: print("Warning: Text cursor is null in insert_text_at_cursor.")


    def set_enabled_input(self, enabled: bool):
        """Enables or disables the input field and associated buttons."""
        if hasattr(self, 'message_input_edit'):
            self.message_input_edit.setEnabled(enabled)
        if hasattr(self, 'send_button'):
            self.send_button.setEnabled(enabled)
        if hasattr(self, 'emoji_button'):
            self.emoji_button.setEnabled(enabled)

        if hasattr(self, 'message_input_edit'):
            if not enabled:
                self.message_input_edit.setPlaceholderText("منتظر اتصال یا فعال شدن چت...")
            else:
                self.message_input_edit.setPlaceholderText("پیام خود را بنویسید...")