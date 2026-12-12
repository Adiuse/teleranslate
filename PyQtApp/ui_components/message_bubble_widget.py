# PyQtApp/ui_components/message_bubble_widget.py

import datetime
import os
import emoji
import json
from PyQt6.QtWidgets import QFrame, QVBoxLayout, QLabel, QSizePolicy, QHBoxLayout, QSpacerItem
from PyQt6.QtCore import Qt, QTimer, QSize, pyqtSlot # Added pyqtSlot
from PyQt6.QtGui import QPixmap, QMovie # Ensure QMovie is imported

# Assuming emoji data and directories are relative to this file
# In a real app, these should be central configurations passed e.g., via ConfigManager
BASE_DIR = os.path.dirname(__file__)
# Adjust these paths based on your project structure if necessary
# SVG_DIR will be used for static fallback images (PNG or SVG)
SVG_DIR = os.path.join(BASE_DIR, "twemoji_svg")
# GIF_DIR will be used for animated images (GIF or Animated PNG?)
GIF_DIR = os.path.join(BASE_DIR, "Animation_gif") # Assume animated PNGs are here too

MAX_IMAGE_HEIGHT = 250 # Maximum height for photos and previews

# Define media types (recommend: these should come from a shared constants file)
MEDIA_TYPE_PHOTO = "photo"
MEDIA_TYPE_VIDEO = "video"
MEDIA_TYPE_AUDIO = "audio"
MEDIA_TYPE_DOCUMENT = "document"

# Helper function to convert text with emojis to HTML
def text_with_emojis_to_html(text: str, emoji_size: int = 24) -> str:
    """
    Converts text containing emoji characters into HTML with <img> tags for inline display.
    Prioritizes finding image files in the following order for *static* display in QLabel:
    1. GIF from GIF_DIR (will display as static first frame in QLabel)
    2. PNG from SVG_DIR (assumed location for static PNGs like twemoji)
    3. SVG from SVG_DIR (original SVG fallback)
    If no image file found, falls back to the raw emoji character.
    emoji_size: The desired height and width for the inline emoji images in pixels.
    """
    if not text:
        return ""

    html_parts = []
    last_idx = 0
    emojis_found = list(emoji.emoji_list(text))

    for match in emojis_found:
        start, end = match['match_start'], match['match_end']
        emoji_char = match['emoji']

        # Append text before the emoji (HTML escaped and newlines converted to <br>)
        if start > last_idx:
            text_part = text[last_idx:start]
            escaped_text = text_part.replace('&', '&amp;') \
                                    .replace('<', '&lt;') \
                                    .replace('>', '&gt;') \
                                    .replace(' ', '&nbsp;') # Preserve multiple spaces
            escaped_text = escaped_text.replace('\n', '<br/>')
            html_parts.append(escaped_text)

        # Derive the unified code from the emoji character(s)
        unified_code = '-'.join([f'{ord(c):x}' for c in emoji_char]).lower()

        image_path = None
        # 1. Prioritize finding GIF from GIF_DIR (will be static in QLabel)
        gif_path = os.path.join(GIF_DIR, f"{unified_code}.gif")
        if os.path.exists(gif_path):
            image_path = gif_path

        # 2. If no GIF, check for static PNG in SVG_DIR (twemoji_svg)
        if not image_path:
             png_static_path = os.path.join(SVG_DIR, f"{unified_code}.png")
             if os.path.exists(png_static_path):
                  image_path = png_static_path

        # 3. If no PNG, check for static SVG in SVG_DIR (twemoji_svg) - Final image fallback
        if not image_path:
             svg_path = os.path.join(SVG_DIR, f"{unified_code}.svg")
             if os.path.exists(svg_path):
                  image_path = svg_path

        if image_path:
            # Append img tag with size and vertical alignment
            absolute_image_path = os.path.abspath(image_path).replace("\\", "/")
            img_tag = f'<img src="file:///{absolute_image_path}" height="{emoji_size}" width="{emoji_size}" style="vertical-align: middle;"/>'
            html_parts.append(img_tag)
        else:
            # Fallback to the original emoji character if no image found
            fallback_text = emoji_char.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
            html_parts.append(fallback_text)

        last_idx = end

    # Append any remaining text after the last emoji
    if last_idx < len(text):
        text_part = text[last_idx:]
        escaped_text = text_part.replace('&', '&amp;') \
                                .replace('<', '&lt;') \
                                .replace('>', '&gt;') \
                                .replace(' ', '&nbsp;')
        escaped_text = escaped_text.replace('\n', '<br/>')
        html_parts.append(escaped_text)

    final_html = "".join(html_parts)
    return final_html


class MessageBubbleWidget(QFrame):
    def __init__(self, message_data: dict, parent_width: int, parent=None):
        super().__init__(parent)
        self.parent_width = parent_width
        self.message_data: dict = {} # Initialize first
        self.is_effectively_outgoing = False
        self._init_ui_elements()
        # Attribute to hold the QMovie for single animated emoji
        self.media_label._current_movie: QMovie | None = None # Initialize movie reference

        self.update_content(message_data)

    def _init_ui_elements(self):
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setLineWidth(0)

        self.bubble_layout = QVBoxLayout(self)
        self.bubble_layout.setContentsMargins(8, 8, 8, 8)
        self.bubble_layout.setSpacing(5)

        self.sender_label = QLabel()
        self.sender_label.setTextFormat(Qt.TextFormat.RichText)
        self.bubble_layout.addWidget(self.sender_label)

        self.media_label = QLabel()
        self.media_label.setProperty("is_media_label", True)
        self.media_label.setVisible(False)
        # Use AlignHCenter | AlignVCenter to center the animated emoji if it's the main content
        self.media_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.media_label.setWordWrap(True) # Keep word wrap for media description if used
        self.bubble_layout.addWidget(self.media_label)

        self.original_qlabel = QLabel()
        self.original_qlabel.setTextFormat(Qt.TextFormat.RichText)
        self.original_qlabel.setWordWrap(True)
        self.original_qlabel.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.original_qlabel.setVisible(False)
        self.bubble_layout.addWidget(self.original_qlabel)

        self.translated_qlabel = QLabel()
        self.translated_qlabel.setTextFormat(Qt.TextFormat.RichText)
        self.translated_qlabel.setWordWrap(True)
        self.translated_qlabel.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.translated_qlabel.setVisible(False)
        self.bubble_layout.addWidget(self.translated_qlabel)

        self.ts_label = QLabel()
        self.ts_label.setStyleSheet("font-size: 7pt; color: gray;")
        self.ts_label.setVisible(False)
        self.bubble_layout.addWidget(self.ts_label)

        self.status_label = QLabel("")
        self.status_label.setStyleSheet("font-size: 7pt; color: #888888;")
        self.status_label.setVisible(False)
        self.bubble_layout.addWidget(self.status_label)

        self.setLayout(self.bubble_layout)

    def _load_and_display_pixmap(self, path: str) -> bool:
        """
        Loads and displays a static image (like photo thumbnail) in the media_label.
        Returns True if successful, False otherwise.
        """
        try:
            # Stop any existing movie before displaying a static pixmap
            if hasattr(self.media_label, '_current_movie') and self.media_label._current_movie:
                self.media_label._current_movie.stop()
                self.media_label._current_movie = None

            pixmap = QPixmap(path)
            if not pixmap.isNull():
                max_img_width_in_bubble = int(self.parent_width * 0.70) - 16 # 16 for bubble padding
                if max_img_width_in_bubble < 50: max_img_width_in_bubble = 50

                scaled_pixmap = pixmap.scaledToWidth(max_img_width_in_bubble, Qt.TransformationMode.SmoothTransformation)
                if scaled_pixmap.height() > MAX_IMAGE_HEIGHT:
                    scaled_pixmap = scaled_pixmap.scaledToHeight(MAX_IMAGE_HEIGHT, Qt.TransformationMode.SmoothTransformation)

                self.media_label.setPixmap(scaled_pixmap)
                self.media_label.setVisible(True)
                self.media_label.setText("") # Clear any previous text
                # Ensure media_label is styled correctly for image display
                self.media_label.setStyleSheet("""
                     QLabel[is_media_label="true"] {
                         padding: 0px; margin: 0px; border: none;
                         qproperty-alignment: 'AlignCenter'; # Center the image
                     }
                """)
                return True
            else:
                print(f"ERROR (MessageBubbleWidget): Failed to load QPixmap from file: {path} for GUMID: {self.message_data.get('gumid', 'N/A')}")
                return False
        except Exception as e:
            print(f"ERROR (MessageBubbleWidget): Exception processing image file {path} for GUMID {self.message_data.get('gumid', 'N/A')}: {e}")
            return False


    def update_content(self, message_data: dict):
        """
        Updates the content of the message bubble based on message_data.
        Handles display of single animated emojis vs. text with static emojis,
        and also displays primary media attachments.
        """
        self.message_data = message_data
        self.is_effectively_outgoing = message_data.get("direction", "").startswith("outgoing") or \
                                       message_data.get("sender", "").lower() == "me_pyqt"

        # Set bubble background and border color based on direction - This section is now handled by the if/else below

        # Set sender label text and alignment
        sender_name = self.message_data.get('sender', 'ناشناس')
        if self.message_data.get("sender", "").lower() == "me_pyqt":
            sender_display_name = ""
        elif self.is_effectively_outgoing and (self.message_data.get("direction") == "outgoing_to_telegram" or self.message_data.get("direction") == "outgoing"):
            sender_display_name = "از تلگرام"
        else:
            sender_display_name = sender_name

        sender_color = "#075E54" if self.is_effectively_outgoing else "#005C99"
        # Note: Sender label styling color is set here, but visibility/overall bubble style handled by setStyleSheet

        msg_text_val = self.message_data.get('message_text')
        orig_msg_val = self.message_data.get('original_message')

        if msg_text_val is not None:
            original_text = msg_text_val
        elif orig_msg_val is not None:
            original_text = orig_msg_val
        else:
            original_text = ''

        original_text = str(original_text)
        translated_text = self.message_data.get('translated_message', '')
        media_path = self.message_data.get('media_local_path')
        thumbnail_path = self.message_data.get('thumbnail_local_path')
        media_type = self.message_data.get('media_type')

        # --- Clear previously displayed content ---
        self.media_label.clear()
        self.media_label.setText("")
        self.media_label.setPixmap(QPixmap())
        # Stop any running movie
        if hasattr(self.media_label, '_current_movie') and self.media_label._current_movie:
             self.media_label._current_movie.stop()
             self.media_label._current_movie = None
        self.media_label.setVisible(False) # Hide media label by default

        self.original_qlabel.clear()
        self.original_qlabel.setVisible(False)

        self.translated_qlabel.clear()
        self.translated_qlabel.setVisible(False)
        # --- End clear ---

        animated_emoji_displayed = False
        primary_media_displayed = False

        # --- Check if the message is just a single emoji without other media/text ---
        emojis_in_text = list(emoji.emoji_list(original_text))
        is_single_emoji_message_without_media = (
            len(emojis_in_text) == 1 and
            len(original_text.strip()) == len(emojis_in_text[0]['emoji']) and
            not media_type # Only apply this special rendering if no primary media is displayed
        )

        # --- Apply Stylesheet based on content type (Emoji only vs. others) ---
        if is_single_emoji_message_without_media:
            # Apply transparent style for single emoji messages without bubble
            self.setStyleSheet("""
                MessageBubbleWidget {
                    background-color: transparent; /* No background */
                    border-radius: 0px; /* Optional: remove rounded corners */
                    padding: 0px; /* No padding around emoji */
                    margin-bottom: 4px; /* Keep margin between messages */
                    border: none; /* No border */
                }
                /* Ensure internal labels are also transparent */
                QLabel {
                    background-color: transparent;
                    color: black; /* Set text color, adjust if needed */
                }
                QLabel[is_media_label="true"] {
                     /* Specific styling for the media label when used for a large emoji */
                     padding: 0px; margin: 0px; border: none;
                     qproperty-alignment: 'AlignCenter';
                }
                /* Specific styling for sender, timestamp, status within a transparent bubble if they should be visible */
                /* Adjust visibility/styling as needed for the transparent case */
                QLabel#sender_label, QLabel#ts_label, QLabel#status_label {
                    background-color: transparent; /* Ensure they don't have background */
                }
            """)
            # Also set the sender label text here even if the style is transparent
            self.sender_label.setText(f"<b style='color:{sender_color};'>{sender_display_name}</b>")
            self.sender_label.setAlignment(Qt.AlignmentFlag.AlignLeft if not self.is_effectively_outgoing else Qt.AlignmentFlag.AlignRight)


        else:
            # Apply glassmorphism-like styles for other messages (text, media, multiple emojis)

            # Set bubble background and border color based on direction
            # These are the glassmorphism-like styles
            if self.is_effectively_outgoing:
                bg_color_rgba = "rgba(93, 109, 126, 50)" # Outgoing background with alpha
                border_color_rgba = "rgba(197, 225, 165, 80)" # Outgoing border with alpha
            else:
                bg_color_rgba = "rgba(162, 217, 206, 50)" # Incoming background with alpha
                border_color_rgba = "rgba(224, 224, 224, 80)" # Incoming border with alpha

            self.setStyleSheet(f"""
                MessageBubbleWidget {{
                    background-color: {bg_color_rgba};
                    border-radius: 8px;
                    padding: 6px;
                    margin-bottom: 4px;
                    border: 1px solid {border_color_rgba};
                }}
                QLabel {{
                    background-color: transparent;
                    color: black; /* Or color suitable for the bubble background */
                }}
                QLabel[is_media_label="true"] {{
                     /* Default styling for media_label */
                     padding: 0px; margin: 0px; border: none;
                     qproperty-alignment: 'AlignCenter'; # Ensure alignment is reset if needed
                }}
            """)
            # Set the sender label text here as well for non-transparent bubbles
            self.sender_label.setText(f"<b style='color:{sender_color};'>{sender_display_name}</b>")
            self.sender_label.setAlignment(Qt.AlignmentFlag.AlignLeft if not self.is_effectively_outgoing else Qt.AlignmentFlag.AlignRight)


        # --- Check for single animated emoji message without primary media ---
        # This block now runs AFTER setting the stylesheet, which is correct.
        # The visibility and content of labels are set here.
        if is_single_emoji_message_without_media:
             unified_code = '-'.join([f'{ord(c):x}' for c in emojis_in_text[0]['emoji']]).lower()
             animated_file_path = None

             # Try finding animated GIF first from GIF_DIR
             gif_path = os.path.join(GIF_DIR, f"{unified_code}.gif")
             if os.path.exists(gif_path):
                 animated_file_path = gif_path
                 # print(f"DEBUG (Bubble): Found animated GIF for single emoji: {gif_path}")

             # If no GIF, try finding animated PNG from GIF_DIR (assuming animated PNGs are stored here)
             png_animated_path = os.path.join(GIF_DIR, f"{unified_code}.png") # Check .png in the GIF directory
             if not animated_file_path and os.path.exists(png_animated_path):
                 # Note: QMovie support for animated PNGs (APNG) might vary across Qt versions.
                 animated_file_path = png_animated_path
                 # print(f"DEBUG (Bubble): Found potential animated PNG for single emoji: {png_animated_path}")

             if animated_file_path:
                 # Display the animation using media_label (repurposed for this case)
                 movie = QMovie(animated_file_path)
                 single_emoji_size = 64 # Adjust size as needed for the large emoji
                 movie.setScaledSize(QSize(single_emoji_size, single_emoji_size))

                 self.media_label.setMovie(movie)
                 movie.start()
                 self.media_label._current_movie = movie # Store reference to stop it later
                 self.media_label.setVisible(True)
                 animated_emoji_displayed = True # Mark that animated emoji is displayed

                 # In single emoji mode, original text label should typically be hidden
                 self.original_qlabel.setVisible(False)


        # --- Handle primary media attachment display ---
        # This block runs if it's NOT a single animated emoji displayed as the main content,
        # or if there is primary media displayed alongside text/emojis.
        if not animated_emoji_displayed and media_type: # Only process primary media if animated emoji wasn't the main content
             if media_type == MEDIA_TYPE_PHOTO:
                  if thumbnail_path and os.path.exists(thumbnail_path):
                      primary_media_displayed = self._load_and_display_pixmap(thumbnail_path)
                  if not primary_media_displayed and media_path and os.path.exists(media_path):
                      primary_media_displayed = self._load_and_display_pixmap(media_path)
                  if not primary_media_displayed:
                      self.media_label.setText(f"[عکس بارگذاری نشد]")
                      self.media_label.setVisible(True)
                      primary_media_displayed = True # Mark as displayed even if placeholder text
             elif media_type in [MEDIA_TYPE_VIDEO, MEDIA_TYPE_AUDIO, MEDIA_TYPE_DOCUMENT]:
                 if media_path and os.path.exists(media_path):
                     file_name = os.path.basename(media_path)
                     display_text = f"فایل: {file_name}"
                     if media_type == MEDIA_TYPE_VIDEO: display_text = f"ویدیو: {file_name}"
                     elif media_type == MEDIA_TYPE_AUDIO: display_text = f"صدا: {file_name}"
                     elif media_type == MEDIA_TYPE_DOCUMENT: display_text = f"سند: {file_name}"
                     self.media_label.setText(display_text)
                     self.media_label.setVisible(True)
                     primary_media_displayed = True
                 elif media_path:
                     self.media_label.setText(f"[{media_type.capitalize()} بارگذاری نشد]")
                     self.media_label.setVisible(True)
                     primary_media_displayed = True

             self.media_label.setVisible(primary_media_displayed) # Ensure visibility


        # --- Handle standard text/emoji rendering ---
        # This block executes if it's NOT a single animated emoji message
        # OR if there is primary media displayed (text might accompany media).
        # Standard text/emojis are displayed in original_qlabel below media_label (if visible).
        # This should run UNLESS a single animated emoji was successfully displayed as the *only* content.
        # The condition `not animated_emoji_displayed` here means: run this if no large animated emoji was shown.
        # However, we want to show original text even if media is present.
        # So, let's refine this: Show original text UNLESS it's a single emoji displayed as animated_emoji_displayed.
        if not (is_single_emoji_message_without_media and animated_emoji_displayed):
             if original_text:
                 # Convert original text with emojis to HTML (emojis will be static using text_with_emojis_to_html)
                 # Use a smaller size for inline emojis
                 original_html = text_with_emojis_to_html(original_text, emoji_size=24) # Define a smaller size for inline
                 self.original_qlabel.setText(original_html)
                 self.original_qlabel.setAlignment(Qt.AlignmentFlag.AlignLeft if not self.is_effectively_outgoing else Qt.AlignmentFlag.AlignRight)
                 self.original_qlabel.setVisible(True)
             # Note: original_qlabel is hidden if original_text is empty, already handled by the if block


        # --- Update translation display ---
        # The translated text should appear below the primary content (animated emoji, media, or original text)
        self.update_translation_display(translated_text) # This function uses text_with_emojis_to_html with small emojis


        # --- Handle Timestamp and Status ---
        # This logic applies regardless of content type and appears at the bottom
        timestamp_str = self.message_data.get('timestamp', '')
        if timestamp_str:
            time_display = ""
            try:
                if isinstance(timestamp_str, (int, float)):
                    # Convert Unix timestamp (float/int) to datetime object
                    dt_object = datetime.datetime.fromtimestamp(timestamp_str, datetime.timezone.utc)
                elif isinstance(timestamp_str, str):
                    # Attempt parsing ISO format with or without fractional seconds and timezone Z
                    if 'T' in timestamp_str:
                        timestamp_str_no_z = timestamp_str.replace("Z", "+00:00")
                        if '.' in timestamp_str_no_z:
                            parts = timestamp_str_no_z.split('.')
                            if len(parts) > 1:
                                # Truncate fractional seconds to 6 digits if more are present
                                fractional_seconds_part = parts[1].split('+')[0].split('-')[0]
                                if len(fractional_seconds_part) > 6:
                                    parts[1] = fractional_seconds_part[:6] + parts[1][len(fractional_seconds_part):]
                                    timestamp_str_no_z = parts[0] + '.' + parts[1]
                        dt_object = datetime.datetime.fromisoformat(timestamp_str_no_z)
                    else:
                         # Attempt parsing a common format like 'YYYY-MM-DD HH:MM:SS'
                         # Adjust the format string ('%Y-%m-%d %H:%M:%S') if your timestamp string format is different
                         try:
                             dt_object = datetime.datetime.strptime(timestamp_str, '%Y-%m-%d %H:%M:%S')
                         except ValueError:
                              # If known formats fail, set dt_object to None
                             dt_object = None
                             print(f"Warning (MessageBubbleWidget): Could not parse string timestamp with known formats: '{timestamp_str}'.")

                else:
                    dt_object = None
                    time_display = str(timestamp_str) # Display as is if format is unknown

                if dt_object:
                    # Convert to local timezone and format as HH:MM
                    time_display = dt_object.astimezone().strftime('%H:%M')
            except (ValueError, TypeError) as e_ts:
                print(f"Warning (MessageBubbleWidget): Could not parse timestamp '{timestamp_str}' (Type: {type(timestamp_str)}): {e_ts}.")
                time_display = str(timestamp_str) # Fallback to displaying raw string on error

            self.ts_label.setText(time_display)
            # Align timestamp label based on message direction
            if self.is_effectively_outgoing:
                # Timestamp/Status align left for outgoing messages
                self.ts_label.setAlignment(Qt.AlignmentFlag.AlignLeft)
                if hasattr(self, 'status_label'): self.status_label.setAlignment(Qt.AlignmentFlag.AlignLeft)
            else:
                # Timestamp/Status align right for incoming messages
                self.ts_label.setAlignment(Qt.AlignmentFlag.AlignRight)
                if hasattr(self, 'status_label'): self.status_label.setAlignment(Qt.AlignmentFlag.AlignRight)

            self.ts_label.setVisible(True)

            # Initial status label management for outgoing messages
            # The update_message_status_in_ui from MessageAreaWidget should be used
            # to set the final status ("ارسال شد", etc.).
            # This initial check sets a default status when the message is first added.
            if self.is_effectively_outgoing:
                # Check for the initial "در حال ارسال..." status
                if self.message_data.get("direction") == "outgoing_from_pyqt" and \
                   not self.message_data.get("telegram_message_id"):
                    self.set_status_display("در حال ارسال...", is_error=False)
                # The "ارسال شد" status will typically be set by update_message_status_in_ui later
                # when telegram_message_id is received.
                # Note: If you want to hide status for single animated emojis, add a check here
                elif hasattr(self, 'status_label') and not is_single_emoji_message_without_media:
                     # Hide status initially if it's outgoing but doesn't have the "در حال ارسال" state
                     # and it's not a single emoji message
                     self.status_label.hide()
                elif hasattr(self, 'status_label') and is_single_emoji_message_without_media:
                     # Explicitly hide status for single emoji messages if you don't want it
                     self.status_label.hide()

            # For incoming messages, status label is usually hidden unless explicitly set later (e.g. read status)
            # Note: If you want to hide status for single animated emojis (incoming), add a check here
            elif hasattr(self, 'status_label'):
                 self.status_label.hide()


        else: # If timestamp is not available
            self.ts_label.setText("")
            self.ts_label.setVisible(False)
            if hasattr(self, 'status_label'): self.status_label.hide()


        # --- Ensure max width and size policy are set ---
        # This should be done at the end after content visibility is determined
        max_bubble_width = int(self.parent_width * 0.80) if self.parent_width > 50 else 300
        self.setMaximumWidth(max_bubble_width)
        # Set size policy based on content (preferred height, maximum width)
        # Note: For the transparent emoji case, you might want a fixed size policy
        # if the emoji is the only content, but Preferred is generally flexible.
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)

        # Request a layout update to adjust sizes based on visible content
        self.updateGeometry()
        if self.parent():
             # Request parent to update its layout as well
             self.parent().updateGeometry()

    @pyqtSlot(str) # Added | None for type hinting translated_text can be None
    def update_translation_display(self, translated_text: str | None):
        """
        Updates the display of the translated message, including rendering emojis as images.
        Uses text_with_emojis_to_html with a smaller emoji size.
        """
        # Ensure any previous movie on media_label is stopped if translated text is displayed
        # This is handled in the main update_content clear section.

        if translated_text and translated_text.strip():
            # Convert translated text with emojis to HTML for display
            # Use a smaller emoji size for translation text
            translated_html = text_with_emojis_to_html(translated_text, emoji_size=20) # Using 20 as example small size

            # Apply styling based on content (e.g., status messages vs actual translation)
            if translated_text.startswith("[") and translated_text.endswith("]"):
                 display_html = f"<i style='color: #5C62D6;'>{translated_html}</i>" # Apply italic and gray color
            else:
                 display_html = f"<b style='color: #8e44ad;'>{translated_html}</b>" # Apply bold and dark color

            self.translated_qlabel.setText(display_html) # Set the generated HTML
            self.translated_qlabel.setAlignment(Qt.AlignmentFlag.AlignLeft if not self.is_effectively_outgoing else Qt.AlignmentFlag.AlignRight)
            self.translated_qlabel.setVisible(True)
        else:
            self.translated_qlabel.setText("")
            self.translated_qlabel.setVisible(False)


    @pyqtSlot(str, bool) # Added type hints
    def set_status_display(self, status_text: str, is_error: bool = False):
        """Sets the text and color of the status label."""
        # Ensure status_label is initialized before use
        if not hasattr(self, 'status_label') or not self.status_label:
            print(f"ERROR (MessageBubbleWidget): status_label not initialized for GUMID {self.message_data.get('gumid', 'N/A') if hasattr(self, 'message_data') else 'N/A'}")
            return

        self.status_label.setText(status_text)
        current_stylesheet = "font-size: 7pt; "
        if is_error:
            current_stylesheet += "color: red;"
        elif status_text in ["ارسال شد", "Sent"]: # Add more success statuses if needed
            current_stylesheet += "color: green;"
        else: # Other statuses like "Sending..."
            current_stylesheet += "color: #888888;"

        self.status_label.setStyleSheet(current_stylesheet)

        # Alignment is handled in update_content based on message direction
        # Ensure visibility is controlled by the caller or update_content logic
        self.status_label.setVisible(bool(status_text)) # Hide if status_text is empty