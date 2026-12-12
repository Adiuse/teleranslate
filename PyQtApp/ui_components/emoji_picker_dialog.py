# PyQtApp/ui_components/emoji_picker_dialog.py
import os
import json
from PyQt6.QtWidgets import (QDialog, QGridLayout, QPushButton, QScrollArea, QTabWidget, QLabel,
                             QWidget, QVBoxLayout, QHBoxLayout, QSizePolicy)
from PyQt6.QtCore import pyqtSignal, Qt, pyqtSlot, QSize
from PyQt6.QtGui import QFont, QIcon # QIcon تکراری بود، یکبار کافی است
# import emoji # این ایمپورت به نظر می‌رسد در کد استفاده نشده و EMOJI_DATA از emoji.unicode_codes و emoji وارد شده
from functools import partial
# from emoji.unicode_codes import EMOJI_DATA # EMOJI_DATA مستقیما از emoji.EMOJI_DATA استفاده می‌شود
from emoji import EMOJI_DATA as EMOJI_FULL # تغییر نام برای وضوح بیشتر، اگرچه EMOJI_DATA هم کار می‌کرد
from collections import defaultdict

# SAMPLE_EMOJIS is no longer used. You can remove this list entirely if you wish.
# SAMPLE_EMOJIS = [...]


class EmojiPickerDialog(QDialog):
    """
    A dialog to pick emojis from a grid.
    Emits the selected emoji character. The dialog behaves as a popup and
    typically closes when focus is lost or an outside click occurs.
    A separate button is provided to close the dialog explicitly.
    """
    emoji_selected = pyqtSignal(str)

    def __init__(self, parent=None):
        """
        Initializes the EmojiPickerDialog.
        Sets up the main layout, tab widget, close button, and populates emojis.
        The dialog is configured as a Popup.
        """
        super().__init__(parent, Qt.WindowType.Popup)  # Changed: Use Qt.Popup flag
        # self.setModal(True) # Removed: Qt.Popup handles interaction and modality implicitly or differently
        
        # Optional: Keep the popup on top of other windows of this application
        # self.setWindowFlags(self.windowFlags() | Qt.WindowStaysOnTopHint)

        self.setWindowTitle("انتخاب ایموجی") # May not be visible on all platforms for Popups

        # Create main vertical layout
        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(5, 5, 5, 5) # Margins for the main dialog content

        # Create tab widget for emoji categories
        self.tab_widget = QTabWidget(self)
        self.tab_widget.setTabPosition(QTabWidget.TabPosition.North)
        self.main_layout.addWidget(self.tab_widget)

        # Populate the tabs with emojis
        self.populate_emojis()

        # Add a Close button at the bottom
        self.close_button = QPushButton("بستن")
        self.close_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)

        # Connect the close button click to the accept method to close the dialog
        self.close_button.clicked.connect(self.accept) # accept() closes the dialog

        # Horizontal layout to center the close button
        button_layout = QHBoxLayout()
        button_layout.addStretch(1)  # Flexible space before the button
        button_layout.addWidget(self.close_button)
        button_layout.addStretch(1)  # Flexible space after the button

        # Add the button layout to the main layout
        self.main_layout.addLayout(button_layout)

        # Set initial dialog size
        self.resize(450, 300)

    def populate_emojis(self):
        """
        Loads emojis from emoji.json, prioritizing animated GIFs if available.
        Falls back to PNG icons when necessary from the 'twemoji_svg' directory.
        Emojis are grouped into tabs by category.
        Includes error handling for individual emoji button creation.
        """
        base_path = os.path.dirname(__file__)
        json_path = os.path.join(base_path, "emoji.json")
        # Keep the directory name consistent, although it will now contain PNGs
        png_dir = os.path.join(base_path, "twemoji_svg") # Changed variable name to png_dir, but path remains 'twemoji_svg'
        gif_dir = os.path.join(base_path, "animation_gif")
        recent_path = os.path.join(base_path, "recent_emojis.json")

        # ✅ Log paths
        print(f"📁 json path: {json_path}")
        # Log the PNG directory path
        print(f"📁 png dir exists: {os.path.exists(png_dir)}")
        print(f"📁 gif dir exists: {os.path.exists(gif_dir)}")
        print(f"📄 emoji.json exists: {os.path.exists(json_path)}")

        try:
            with open(json_path, "r", encoding="utf-8") as f:
                emoji_data = json.load(f)
            print(f"📊 Total emojis loaded from JSON: {len(emoji_data)}")
        except Exception as e:
            print(f"❌ Error reading emoji.json: {e}")
            return

        categorized = defaultdict(list)
        emoji_count = 0

        # 🔄 Read "Recent" tab from file (if exists), otherwise use initial list
        if os.path.exists(recent_path):
            try:
                with open(recent_path, "r", encoding="utf-8") as f:
                    recent_emojis_codes = json.load(f)
            except Exception as e:
                print("⚠️ Could not load recent_emojis.json:", e)
                recent_emojis_codes = []
        else:
            recent_emojis_codes = [
                "1f602", "2764", "1f60d", "1f44d", "1f618", "1f44f", "1f622", "1f609", "1f62d"
            ]

        categorized["🕓"] = []
        for code in recent_emojis_codes:
            unified_code_lower = code.lower() # Ensure lowercase for path
            gif_path = os.path.join(gif_dir, f"{unified_code_lower}.gif")
            # Check for PNG in the specified directory
            png_path = os.path.join(png_dir, f"{unified_code_lower}.png")

            if os.path.exists(gif_path):
                categorized["🕓"].append(("gif", gif_path, unified_code_lower))
            # Fallback to PNG
            elif os.path.exists(png_path):
                categorized["🕓"].append(("png", png_path, unified_code_lower))


        # 💾 Categorize the rest of the emojis
        for emoji_item in emoji_data:
            category = emoji_item.get("category", "Other")
            unified = emoji_item["unified"].lower() # Ensure lowercase for path
            gif_path = os.path.join(gif_dir, f"{unified}.gif")
            # Check for PNG in the specified directory
            png_path = os.path.join(png_dir, f"{unified}.png")

            if os.path.exists(gif_path):
                categorized[category].append(("gif", gif_path, unified))
                emoji_count += 1
            # Fallback to PNG
            elif os.path.exists(png_path):
                categorized[category].append(("png", png_path, unified))
                emoji_count += 1

        # Log total emojis available (gif or png)
        print(f"✅ Total emojis available (gif or png): {emoji_count}")
        print(f"📂 Categories found: {list(categorized.keys())}")

        if emoji_count == 0 and not categorized["🕓"]: # Check if any emoji is available at all
            print("⚠️ No emojis found to display. Check paths and files.")
            # Optionally, display a message in the dialog itself
            no_emoji_label = QLabel("هیچ ایموجی برای نمایش یافت نشد.")
            no_emoji_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.main_layout.insertWidget(0, no_emoji_label) # Insert at the top
            return


        # ✅ Preferred tab order (like Telegram)
        preferred_order = [
            "🕓",
            "Smileys & Emotion",
            "People & Body",
            "Animals & Nature",
            "Food & Drink",
            "Travel & Places",
            "Activities",
            "Objects",
            "Symbols",
            "Flags",
            "Component", # This category might be empty or not very user-facing
            "Other"      # Catch-all for emojis not fitting elsewhere
        ]
        
        # Ensure all found categories are in sorted_categories, even if not in preferred_order
        sorted_categories = [c for c in preferred_order if c in categorized and categorized[c]] # Ensure category has emojis
        for cat_key in categorized:
            if cat_key not in sorted_categories and categorized[cat_key]: # Ensure category has emojis
                sorted_categories.append(cat_key)


        # 🔲 Create tabs and arrange emoji buttons
        for category in sorted_categories:
            # This check is now implicitly handled by the sorted_categories list comprehension above
            # if not categorized[category]: # Skip creating tab if category is empty after filtering
            #      print(f"ℹ️ Skipping empty category tab: {category}")
            #      continue

            tab = QWidget()
            scroll_area = QScrollArea(tab)
            scroll_area.setWidgetResizable(True)
            # Remove border from scroll area for a cleaner popup look
            scroll_area.setStyleSheet("QScrollArea { border: none; }")


            container = QWidget()
            grid = QGridLayout(container)
            grid.setSpacing(2) # Spacing between emoji buttons
            grid.setContentsMargins(4, 4, 4, 4) # Margins inside the grid container

            row, col = 0, 0
            emojis_in_category_count = 0 # Counter for emojis actually added to grid

            for item_type, path, unified_code in categorized[category]:
                try: # Add try-except block here
                    button = QPushButton()
                    button.setFixedSize(30, 30) # Standard size for emoji buttons
                    button.setCursor(Qt.CursorShape.PointingHandCursor)
                    button.setStyleSheet("""
                        QPushButton {
                            border: none;
                            background-color: transparent;
                            padding: 0px;
                        }
                        QPushButton:hover {
                            background-color: #e0e0e0; /* Light gray hover */
                            border-radius: 5px; /* Rounded corners on hover */
                        }
                    """)

                    if item_type == "gif":
                        # For GIF, we use a QLabel inside a button structure if QMovie is needed
                        # Simpler for now: if QMovie is complex, treat as PNG or show static
                        # For popups, heavy animations might be distracting.
                        # Using QIcon for GIFs if it loads the first frame:
                        icon = QIcon(path)
                        if not icon.isNull():
                            button.setIcon(icon)
                            button.setIconSize(QSize(26, 26))
                        else: # Fallback if QIcon can't load GIF (e.g. for static display)
                            # Or skip this GIF if QMovie setup is too complex for here
                            print(f"⚠️ Could not load GIF as QIcon: {path}")
                            continue # Skip this emoji
                    
                    elif item_type == "png":
                        button.setIcon(QIcon(path))
                        button.setIconSize(QSize(26, 26)) # Icon size within the button

                    button.clicked.connect(partial(self.select_emoji, unified_code))

                    grid.addWidget(button, row, col)
                    emojis_in_category_count += 1 # Increment counter only if button creation succeeded
                    col += 1
                    if col >= 12: # 15 columns per row
                        col = 0
                        row += 1

                except Exception as e:
                    # Log the specific error for the failed emoji
                    print(f"❌ Error creating button for emoji '{unified_code}' in category '{category}' with path '{path}': {e}")
                    # Continue to the next emoji even if one fails


            scroll_area.setWidget(container)

            layout = QVBoxLayout(tab)
            layout.setContentsMargins(0, 0, 0, 0) # No margins for the tab's own layout
            layout.addWidget(scroll_area)

            # Only add the tab if it actually contains emojis
            if emojis_in_category_count > 0:
                self.tab_widget.addTab(tab, category)
                print(f"✅ Added tab for category '{category}' with {emojis_in_category_count} emojis.")
            else:
                 print(f"ℹ️ Category '{category}' had no valid emojis to display, skipping tab.")


    @pyqtSlot(str)
    def select_emoji(self, unified_code: str):
        """
        Converts a unified code to actual emoji character, emits it,
        and stores it in recent_emojis.json for later use.
        The dialog might close after this if focus shifts away due to popup behavior.
        """
        try:
            # Ensure the unified code is in the correct format (e.g., 1f600 instead of 1F600)
            unified_code_lower = unified_code.lower()
            # Convert unified code to emoji character
            emoji_char = "".join([chr(int(part, 16)) for part in unified_code_lower.split('-')])

            self.emoji_selected.emit(emoji_char)
            self.update_recent_emojis(unified_code_lower) # Store lowercase unified code
            
            # As a popup, the dialog might close if focus shifts away after this signal.
            # If explicit close after selection is desired:
            # self.accept()
        except Exception as e:
            print("❌ Error converting emoji code or updating recents:", unified_code, e)


    def update_recent_emojis(self, unified_code: str):
        """
        Updates recent_emojis.json to include the selected emoji code.
        Maintains max 20 unique items, most recent first.
        """
        base_path = os.path.dirname(__file__)
        recent_path = os.path.join(base_path, "recent_emojis.json")

        try:
            if os.path.exists(recent_path):
                with open(recent_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            else:
                data = []
        except Exception as e:
            print("❌ Error reading recent_emojis.json:", e)
            data = []

        # Ensure the code being added is lowercase for consistency
        unified_code_lower = unified_code.lower()

        if unified_code_lower in data:
            data.remove(unified_code_lower)
        data.insert(0, unified_code_lower)
        data = data[:20] # Keep only the 20 most recent

        try:
            with open(recent_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print("❌ Error writing recent_emojis.json:", e)

    # Override closeEvent to ensure accept() is called if closed by other means (e.g. Esc on popup)
    # QDialog.reject() is usually called on Esc or system close for popups.
    # We can map reject to accept if the distinction is not important for this dialog.
    def reject(self):
        """
        Override reject to perform the same action as accept for this popup,
        ensuring it closes cleanly.
        """
        super().accept() # Or super().done(QDialog.DialogCode.Rejected) if specific code needed

    # Note: For Qt.Popup, focusOutEvent might also be a place to call self.close() or self.accept()
    # if Qt's default handling isn't sufficient, but usually Qt.Popup handles this.
    # For example:
    # from PyQt6.QtGui import QFocusEvent
    # def focusOutEvent(self, event: QFocusEvent):
    #     super().focusOutEvent(event)
    #     if self.isActiveWindow(): # Check if it's still supposed to be active
    #        # If it loses focus for reasons other than a child popup, close it
    #        if event.reason() not in [Qt.FocusReason.PopupFocusReason, Qt.FocusReason.ActiveWindowFocusReason]:
    #             self.accept() # Close the dialog