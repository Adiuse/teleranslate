# PyQtApp/ui_components/chat_sidebar_widget.py

import os
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, 
    QSpacerItem, QSizePolicy 
)
from PyQt6.QtCore import Qt, pyqtSignal, QSize, pyqtSlot, QEvent, QObject, QDateTime, QTimeZone 
from PyQt6.QtGui import QIcon, QPixmap, QPainter, QPen, QColor, QFont 

from .rounded_image_label import RoundedImageLabel

try:
    from .. import constants
except ImportError:
    import constants 

# --- مسیر پوشه آیکون‌ها ---
try:
    current_dir = os.path.dirname(os.path.abspath(__file__))
    pyqt_app_dir = os.path.dirname(current_dir) 
    project_root_dir = os.path.dirname(pyqt_app_dir)
    ICONS_DIR = os.path.join(project_root_dir, "assets", "icons")
    if not os.path.exists(ICONS_DIR): 
        ICONS_DIR = os.path.join(pyqt_app_dir, "assets", "icons")

    print(f"[ChatSidebarWidget] مسیر محاسبه شده برای آیکون‌ها: {ICONS_DIR}")
    if not os.path.exists(ICONS_DIR):
        print(f"[ChatSidebarWidget] هشدار: پوشه آیکون‌ها در مسیر {ICONS_DIR} یافت نشد.")
except Exception as e:
    print(f"[ChatSidebarWidget] خطا در محاسبه مسیر آیکون‌ها: {e}")
    ICONS_DIR = ""


# --- ثابت‌های اندازه ---
PROFILE_PIC_SIZE = QSize(50, 50) 
DEFAULT_ICON_SIZE = QSize(30, 30)


class ChatListItemWidget(QWidget):
    """ویجت سفارشی برای نمایش هر آیتم در لیست چت."""
    profile_photo_clicked = pyqtSignal(str, str)

    def __init__(self, chat_id: str,
                 title: str,
                 profile_photo_path: str | None = None,
                 default_chat_type_icon_path: str | None = None,
                 last_message_preview: str | None = None,
                 unread_count: int = 0,
                 last_interaction_timestamp: int | None = None,
                 parent=None):
        super().__init__(parent)
        self._chat_id = chat_id
        self._profile_photo_path = profile_photo_path
        self._unread_count = unread_count
        self._last_interaction_timestamp = last_interaction_timestamp

        # --- شروع تغییرات پیشنهادی ---
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        # پس‌زمینه خود ChatListItemWidget را شفاف کنید تا رنگ انتخاب QListWidget دیده شود.
        # همچنین border:none برای جلوگیری از هرگونه کادر پیش‌فرض ناخواسته.
        self.setStyleSheet("ChatListItemWidget { background-color: transparent; border: none; }")
        self.setAutoFillBackground(False) # صراحتاً AutoFillBackground را غیرفعال کنید
        # --- پایان تغییرات پیشنهادی ---

        self.profile_pic_label = RoundedImageLabel(PROFILE_PIC_SIZE)
        self.profile_pic_label.installEventFilter(self)

        self.title_label = QLabel(title)
        self.title_label.setStyleSheet("font-weight: 500; font-size: 10pt; background-color: transparent;") # اطمینان از شفافیت لیبل

        self.preview_label = QLabel(last_message_preview if last_message_preview else "")
        self.preview_label.setStyleSheet("color: #555555; font-size: 8pt; background-color: transparent;") # اطمینان از شفافیت لیبل
        self.preview_label.setVisible(bool(last_message_preview))

        self.timestamp_label = QLabel()
        self.timestamp_label.setStyleSheet("font-size: 7pt; color: gray; background-color: transparent;") # اطمینان از شفافیت لیبل
        self.timestamp_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.timestamp_label.setVisible(False)

        self.unread_count_label = QLabel()
        self.unread_count_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        # استایل unread_count_label نیازی به background-color: transparent ندارد چون خودش پس‌زمینه رنگی دارد
        self.unread_count_label.setStyleSheet("""
            QLabel {
                background-color: #4CAF50;
                color: white;
                border-radius: 10px;
                padding: 2px 6px;
                font-size: 8pt;
                font-weight: bold;
                min-width: 20px;
                min-height: 20px;
            }
        """)
        self.unread_count_label.setVisible(False)

        text_v_layout = QVBoxLayout()
        text_v_layout.addWidget(self.title_label)
        text_v_layout.addWidget(self.preview_label)
        text_v_layout.setContentsMargins(0, 0, 0, 0)
        text_v_layout.setSpacing(2)

        time_count_h_layout = QHBoxLayout()
        time_count_h_layout.setContentsMargins(0, 0, 0, 0)
        time_count_h_layout.setSpacing(5)
        time_count_h_layout.addSpacerItem(QSpacerItem(10, 10, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum))
        time_count_h_layout.addWidget(self.timestamp_label)
        time_count_h_layout.addWidget(self.unread_count_label)

        right_v_layout = QVBoxLayout()
        right_v_layout.addLayout(time_count_h_layout)
        right_v_layout.addLayout(text_v_layout)
        right_v_layout.setContentsMargins(0, 0, 0, 0)
        right_v_layout.setSpacing(5)

        main_h_layout = QHBoxLayout(self)
        main_h_layout.addWidget(self.profile_pic_label)
        main_h_layout.addLayout(right_v_layout)
        main_h_layout.setContentsMargins(8, 6, 8, 6)
        main_h_layout.setSpacing(10)
        self.setLayout(main_h_layout)

        self.update_visuals(title=title, profile_photo_path=profile_photo_path, default_chat_type_icon_path=default_chat_type_icon_path,
                            last_message_preview=last_message_preview, unread_count=unread_count, last_interaction_timestamp=last_interaction_timestamp)

        # خطوطی که در بالا منتقل و اصلاح شدند:
        # self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        # self.setAutoFillBackground(True)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched == self.profile_pic_label and event.type() == QEvent.Type.MouseButtonPress:
            if event.button() == Qt.MouseButton.LeftButton:
                if self._profile_photo_path and os.path.exists(self._profile_photo_path):
                     self.profile_photo_clicked.emit(self._chat_id, self._profile_photo_path)
                     return True 
        return super().eventFilter(watched, event)

    def _set_photo(self, profile_photo_path: str | None, default_chat_type_icon_path: str | None):
        pixmap = None
        
        if profile_photo_path and os.path.exists(profile_photo_path):
            pixmap = QPixmap(profile_photo_path)
        elif default_chat_type_icon_path and os.path.exists(default_chat_type_icon_path):
            pixmap = QPixmap(default_chat_type_icon_path)

        self.profile_pic_label.setPixmap(pixmap)

    def paintEvent(self, event):
        super().paintEvent(event) 
        painter = QPainter(self)
        painter.setPen(QPen(QColor("#EEEEEE"), 1)) 
        left_padding = self.layout().contentsMargins().left()
        right_padding = self.layout().contentsMargins().right()
        painter.drawLine(left_padding, self.height() - 1, self.width() - right_padding, self.height() - 1)
        painter.end()

    def set_unread_count(self, count: int):
        self._unread_count = count
        if count > 0:
            self.unread_count_label.setText(str(count))
            self.unread_count_label.setVisible(True)
        else:
            self.unread_count_label.setText("") 
            self.unread_count_label.setVisible(False) 

    # --- به‌روزرسانی متد update_visuals برای دریافت و تنظیم تمام اطلاعات ---
    # این متد حالا تمام اطلاعات چت را مستقیماً می‌گیرد و نمایش می‌دهد.
    def update_visuals(self, title: str, profile_photo_path: str | None, default_chat_type_icon_path: str | None, 
                       last_message_preview: str | None, unread_count: int = 0, last_interaction_timestamp: int | None = None):
        """تمام عناصر بصری آیتم چت را با اطلاعات به‌روزرسانی شده، به‌روزرسانی می‌کند."""
        # ذخیره مسیر عکس برای استفاده در eventFilter
        self._profile_photo_path = profile_photo_path 
        self._unread_count = unread_count 
        self._last_interaction_timestamp = last_interaction_timestamp 

        self.title_label.setText(title)
        if last_message_preview:
            self.preview_label.setText(last_message_preview)
            self.preview_label.show()
        else:
            self.preview_label.setText("") 
            self.preview_label.hide()

        # به‌روزرسانی عکس پروفایل
        self._set_photo(profile_photo_path, default_chat_type_icon_path)
        
        # به‌روزرسانی تعداد پیام خوانده نشده
        self.set_unread_count(unread_count)

        # به‌روزرسانی زمان آخرین تعامل
        if last_interaction_timestamp is not None:
            try:
                dt_object = QDateTime.fromSecsSinceEpoch(last_interaction_timestamp, QTimeZone.systemTimeZone())
                time_display = dt_object.toString("HH:mm") 
                self.timestamp_label.setText(time_display)
                self.timestamp_label.setVisible(True)
            except Exception as e_ts_display:
                print(f"Error formatting timestamp {last_interaction_timestamp}: {e_ts_display}")
                self.timestamp_label.setText("")
                self.timestamp_label.setVisible(False)
        else:
            self.timestamp_label.setText("")
            self.timestamp_label.setVisible(False)
        
        # Bold کردن عنوان بر اساس تعداد خوانده نشده یا انتخاب شده بودن
        # این منطق در ChatSidebarWidget.highlight_chat مدیریت می‌شود.
        # اگر می‌خواهید صرف نظر از انتخاب، unread_count > 0 باعث Bold شدن شود:
        # font = self.title_label.font()
        # font.setBold(unread_count > 0)
        # self.title_label.setFont(font)


    # ------------------------------------------------------------------

    def set_title_bold(self, bold: bool):
        font = self.title_label.font()
        font.setBold(bold)
        self.title_label.setFont(font)


class ChatSidebarWidget(QWidget):
    chat_selected_signal = pyqtSignal(str, str)
    profile_photo_clicked_in_item = pyqtSignal(str, str)

    # --- متد جدید برای به‌روزرسانی کامل اطلاعات یک آیتم چت ---
    # این متد از main_app فراخوانی می‌شود و اطلاعات کامل چت را از DB می‌گیرد.
    def update_chat_item_full(self, chat_data: dict):
        """
        یک آیتم چت را در سایدبار با اطلاعات کامل (عنوان، پیش‌نمایش، شمارنده، زمان، عکس) به‌روزرسانی می‌کند.
        اگر آیتم وجود نداشته باشد، اضافه می‌شود (با add_to_top=True).
        """
        chat_id = str(chat_data.get("chat_id"))
        if not chat_id:
            print("[ChatSidebarWidget] Error: Received chat data without chat_id for update_chat_item_full.")
            return

        item = self.find_item_by_chat_id(chat_id)
        default_icon_path = self._get_default_icon_path_for_chat_type(chat_data.get("chat_type"))

        if item:
            custom_widget = self.chat_list_widget.itemWidget(item)
            if isinstance(custom_widget, ChatListItemWidget):
                # فراخوانی update_visuals با تمام اطلاعات به‌روز شده از chat_data
                custom_widget.update_visuals(
                    title=chat_data.get("title", "چت ناشناس"),
                    profile_photo_path=chat_data.get("profile_photo_local_path"),
                    default_chat_type_icon_path=default_icon_path,
                    last_message_preview=chat_data.get("last_message_preview"),
                    unread_count=chat_data.get("unread_count", 0),
                    last_interaction_timestamp=chat_data.get("last_interaction_timestamp")
                )
                # منطق Bold کردن عنوان بر اساس unread_count و انتخاب شده بودن توسط highlight_chat مدیریت می‌شود.
                # اگر نیاز دارید اینجا هم Bold را تنظیم کنید:
                # if chat_id != self._current_selected_chat_id and chat_data.get("unread_count", 0) > 0:
                #     custom_widget.set_title_bold(True)
                # elif chat_id != self._current_selected_chat_id and chat_data.get("unread_count", 0) == 0:
                #      custom_widget.set_title_bold(False)


            else:
                 print(f"[ChatSidebarWidget] Warning: Widget for chat ID {chat_id} is not ChatListItemWidget during full update.")

            # جابجایی آیتم به بالا (اختیاری، اگر تصمیم به فعال کردن مجدد جابجایی دارید)
            # منطق جابجایی در اینجا می‌تواند اضافه شود، اما به دلیل مشکلات پایداری، فعلا غیرفعال است.
            # اگر می‌خواهید جابجایی را دوباره امتحان کنید، کد move_chat_to_top را اینجا ادغام کنید.


        else: # اگر آیتم وجود نداشت (چت جدید یا چتی که در بارگذاری اولیه نبود)
            print(f"[ChatSidebarWidget] Chat ID {chat_id} not found in sidebar, adding as new item.")
            # از add_chat_item برای اضافه کردن آیتم جدید به بالا استفاده کن
            # توجه: add_chat_item خودش update_visuals را فراخوانی می‌کند.
            self.add_chat_item(
                chat_id=chat_id,
                title=chat_data.get("title", "چت ناشناس"),
                chat_type=chat_data.get("chat_type", constants.CHAT_TYPE_UNKNOWN),
                profile_photo_local_path=chat_data.get("profile_photo_local_path"),
                last_message_preview=chat_data.get("last_message_preview"),
                unread_count=chat_data.get("unread_count", 0),
                last_interaction_timestamp=chat_data.get("last_interaction_timestamp"), 
                select_item=False, 
                add_to_top=True 
            )
            # highlight_chat دوباره فراخوانی می‌شود تا هایلایت و Bold را تنظیم کند (اگر لازم باشد).
            # این احتمالا لازم نیست مگر اینکه چت فعال همان چت جدید باشد.
            # self.highlight_chat(self._current_selected_chat_id) 


        # پس از به‌روزرسانی آیتم (چه موجود و چه جدید)، مطمئن شوید که هایلایت بر اساس چت فعال صحیح است.
        self.highlight_chat(self._current_selected_chat_id) 


    # -------------------------------------------------------------------

    # --- به‌روزرسانی متد highlight_chat برای مدیریت Bold بر اساس unread_count ---
    def highlight_chat(self, chat_id: str | None):
        # (این متد بدون تغییر باقی می‌ماند و منطق Bold کردن را بر اساس unread_count مدیریت می‌کند)
        """آیتم چت داده شده را هایلایت می‌کند و Bold بودن عنوان را تنظیم می‌کند."""
        self._current_selected_chat_id = chat_id
        target_qlistwidget_item = None
        for i in range(self.chat_list_widget.count()):
            qlistwidget_item = self.chat_list_widget.item(i)
            if qlistwidget_item:
                item_chat_id = qlistwidget_item.data(Qt.ItemDataRole.UserRole)
                is_target = (item_chat_id == chat_id)
                
                qlistwidget_item.setSelected(is_target) 
                
                custom_widget = self.chat_list_widget.itemWidget(qlistwidget_item)
                if isinstance(custom_widget, ChatListItemWidget):
                    # اگر چت انتخاب شده است، عنوان Bold باشد
                    if is_target:
                        custom_widget.set_title_bold(True)
                    # اگر چت انتخاب نشده و unread_count > 0 است، عنوان Bold باشد
                    # _unread_count در custom_widget توسط update_visuals به‌روز شده است.
                    elif not is_target and custom_widget._unread_count > 0: 
                         custom_widget.set_title_bold(True)
                    else:
                         # در سایر موارد (انتخاب نشده و unread_count == 0) عنوان عادی باشد
                         custom_widget.set_title_bold(False)

                if is_target:
                    target_qlistwidget_item = qlistwidget_item

        if target_qlistwidget_item:
            self.chat_list_widget.setCurrentItem(target_qlistwidget_item)
            self.chat_list_widget.scrollToItem(target_qlistwidget_item, QListWidget.ScrollHint.EnsureVisible)
    # -----------------------------------------------------------------------


    def __init__(self, parent=None):
        super().__init__(parent)
        self._icon_paths_cache = {} 
        self._load_default_icons()
        self._init_ui()
        self._current_selected_chat_id = None

    def _init_ui(self):
        # (این متد بدون تغییر باقی می‌ماند)
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 5, 0, 0)
        main_layout.setSpacing(5)

        self.chat_list_widget = QListWidget()
        self.chat_list_widget.setObjectName("ChatListSidebar") 
        self.chat_list_widget.itemClicked.connect(self._on_chat_item_clicked)

        self.chat_list_widget.setStyleSheet("""
            QListWidget { border: none; background-color: #FDFDFD; }
            QListWidget::item { padding: 0px; margin: 0px; }
            QListWidget::item:selected { background-color: 4CAF50; }
            QListWidget::verticalScrollBar { width: 8px; }
            QListWidget::verticalScrollBar::handle { background: #CCCCCC; border-radius: 4px; }
            QListWidget::verticalScrollBar::handle:hover { background: #AAAAAA; }
            QListWidget::verticalScrollBar::add-line, QListWidget::verticalScrollBar::sub-line { height: 0px; }
        """)

        main_layout.addWidget(self.chat_list_widget)
        self.setLayout(main_layout)

        self.setMinimumWidth(280) 
        self.setMaximumWidth(450)

    def _load_default_icons(self):
        # (این متد بدون تغییر باقی می‌ماند)
        """مسیر فایل آیکون‌های پیش‌فرض نوع چت را بارگذاری و کش می‌کند."""
        icon_files = {
            constants.CHAT_TYPE_USER: "user_icon.svg", constants.CHAT_TYPE_GROUP: "group_icon.svg",
            constants.CHAT_TYPE_CHANNEL: "channel_icon.svg", constants.CHAT_TYPE_BOT: "bot_icon.svg",
            constants.CHAT_TYPE_UNKNOWN: "default_avatar.svg", constants.CHAT_TYPE_PRIVATE: "user_icon.svg",
            constants.CHAT_TYPE_SUPERGROUP: "group_icon.svg"
        }
        default_fallback_icon = "default_avatar.svg" 
        self._icon_paths_cache[constants.CHAT_TYPE_UNKNOWN] = os.path.join(ICONS_DIR, default_fallback_icon)
        if not os.path.exists(self._icon_paths_cache[constants.CHAT_TYPE_UNKNOWN]):
             print(f"[ChatSidebarWidget] CRITICAL: Fallback default icon not found: {self._icon_paths_cache[constants.CHAT_TYPE_UNKNOWN]}")
             self._icon_paths_cache[constants.CHAT_TYPE_UNKNOWN] = None 
        for chat_type, filename in icon_files.items():
            path = os.path.join(ICONS_DIR, filename)
            if os.path.exists(path):
                self._icon_paths_cache[chat_type] = path
            else:
                print(f"[ChatSidebarWidget] Warning: Icon file not found: {path}. Using fallback default.")
                self._icon_paths_cache[chat_type] = self._icon_paths_cache.get(constants.CHAT_TYPE_UNKNOWN)

    def _get_default_icon_path_for_chat_type(self, chat_type: str) -> str | None:
        # (این متد بدون تغییر باقی می‌ماند)
        """مسیر آیکون پیش‌فرض کش شده برای نوع چت داده شده را برمی‌گرداند."""
        mapped_type = chat_type
        if chat_type == constants.CHAT_TYPE_PRIVATE: mapped_type = constants.CHAT_TYPE_USER
        elif chat_type == constants.CHAT_TYPE_SUPERGROUP: mapped_type = constants.CHAT_TYPE_GROUP
        return self._icon_paths_cache.get(mapped_type, self._icon_paths_cache.get(constants.CHAT_TYPE_UNKNOWN))

    def add_chat_item(self, chat_id: str, title: str,
                      chat_type: str = constants.CHAT_TYPE_UNKNOWN,
                      profile_photo_local_path: str | None = None, 
                      last_message_preview: str | None = None,
                      unread_count: int = 0, 
                      last_interaction_timestamp: int | None = None, 
                      select_item: bool = False,
                      add_to_top: bool = False):
        # (این متد بدون تغییر باقی می‌ماند، بجز پاس دادن timestamp به سازنده)
        """یک چت جدید به لیست اضافه می‌کند یا یک چت موجود را با ویجت سفارشی به‌روزرسانی می‌کند."""
        existing_qlistwidget_item = self.find_item_by_chat_id(chat_id)
        default_icon_path = self._get_default_icon_path_for_chat_type(chat_type)

        if existing_qlistwidget_item:
            custom_widget = self.chat_list_widget.itemWidget(existing_qlistwidget_item)
            if isinstance(custom_widget, ChatListItemWidget):
                # فراخوانی update_visuals با تمام اطلاعات دریافتی
                custom_widget.update_visuals(
                    title=title,
                    profile_photo_path=profile_photo_local_path,
                    default_chat_type_icon_path=default_icon_path,
                    last_message_preview=last_message_preview,
                    unread_count=unread_count, 
                    last_interaction_timestamp=last_interaction_timestamp 
                )
        else: 
            qlistwidget_item = QListWidgetItem(self.chat_list_widget)
            qlistwidget_item.setData(Qt.ItemDataRole.UserRole, chat_id)
            qlistwidget_item.setData(Qt.ItemDataRole.UserRole + 1, chat_type)
            
            # پاس دادن تمام اطلاعات به سازنده ChatListItemWidget
            custom_widget = ChatListItemWidget(chat_id, title, profile_photo_local_path, default_icon_path, last_message_preview, unread_count, last_interaction_timestamp) 
            qlistwidget_item.setSizeHint(custom_widget.sizeHint()) 

            if add_to_top:
                self.chat_list_widget.insertItem(0, qlistwidget_item)
            else:
                self.chat_list_widget.addItem(qlistwidget_item)
            
            self.chat_list_widget.setItemWidget(qlistwidget_item, custom_widget)

        if select_item:
            self.highlight_chat(chat_id)

    # ---------------------------------------------------------------


    def populate_chats(self, chat_list_data: list[dict]):
        # (این متد بدون تغییر باقی می‌ماند)
        """لیست چت‌ها را با داده‌های اولیه پر می‌کند."""
        self.clear_items()
        for chat_data in chat_list_data:
            self.add_chat_item(
                chat_id=str(chat_data.get("chat_id")),
                title=chat_data.get("title", "چت ناشناس"),
                chat_type=chat_data.get("chat_type", constants.CHAT_TYPE_UNKNOWN),
                profile_photo_local_path=chat_data.get("profile_photo_local_path"), 
                last_message_preview=chat_data.get("last_message_preview"),
                unread_count=chat_data.get("unread_count", 0), 
                last_interaction_timestamp=chat_data.get("last_interaction_timestamp"), 
                select_item=False,
                add_to_top=False 
            )

    def find_item_by_chat_id(self, chat_id: str) -> QListWidgetItem | None:
        # (این متد بدون تغییر باقی می‌ماند)
        for i in range(self.chat_list_widget.count()):
            item = self.chat_list_widget.item(i)
            if item and item.data(Qt.ItemDataRole.UserRole) == chat_id:
                return item
        return None

    def clear_items(self):
        # (این متد بدون تغییر باقی می‌ماند)
        self.chat_list_widget.clear() 
        self._current_selected_chat_id = None

    @pyqtSlot(QListWidgetItem)
    def _on_chat_item_clicked(self, item: QListWidgetItem):
        # (این متد بدون تغییر باقی می‌ماند)
        """اسلات برای مدیریت کلیک بر روی آیتم در QListWidget."""
        if item:
            chat_id = item.data(Qt.ItemDataRole.UserRole)
            custom_widget = self.chat_list_widget.itemWidget(item)
            chat_title = "چت" 
            if isinstance(custom_widget, ChatListItemWidget):
                chat_title = custom_widget.title_label.text()
            
            if chat_id:
                 self.highlight_chat(chat_id)
                 self.chat_selected_signal.emit(chat_id, chat_title)

    def get_selected_chat_id(self) -> str | None:
        # (این متد بدون تغییر باقی می‌ماند)
        """chat_id چت فعال (انتخاب شده) را برمی‌گرداند."""
        return self._current_selected_chat_id

    # --- حذف متدهای update_chat_unread_count و move_chat_to_top ---
    # این متدها حذف می‌شوند.
    # def update_chat_unread_count(self, chat_id: str, count: int): ...
    # def move_chat_to_top(self, chat_id: str): ...
    # ----------------------------------------------------------