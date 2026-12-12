# PyQtApp/ui_components/message_area_widget.py

from PyQt6.QtWidgets import QWidget, QVBoxLayout, QScrollArea, QSpacerItem, QSizePolicy, QHBoxLayout
from PyQt6.QtCore import Qt, QTimer, pyqtSignal

# اطمینان از import صحیح MessageBubbleWidget
try:
    from .message_bubble_widget import MessageBubbleWidget
except ImportError:
    # این فال‌بک در صورتی است که فایل‌ها در ساختار متفاوتی باشند یا مستقیماً اجرا شوند
    from message_bubble_widget import MessageBubbleWidget # type: ignore


class MessageAreaWidget(QWidget):
    scrolled_to_top_requested_signal = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.displayed_message_widgets: dict[str, QWidget] = {} # QWidget کانتینر ردیف خواهد بود
        self._init_ui()
        self._initial_load_done = False
        self._currently_loading_more = False
        self._reached_history_end = False

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setStyleSheet("QScrollArea { border: none; background-color: #F0F0F0; }")

        self.scroll_area_content_widget = QWidget()
        self.scroll_area_content_widget.setStyleSheet("QWidget { background-color: #FFFFFF; }")
        self.messages_layout = QVBoxLayout(self.scroll_area_content_widget)
        self.messages_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.messages_layout.setContentsMargins(8, 8, 8, 8) 
        self.messages_layout.setSpacing(3) 

        self._top_spacer = QSpacerItem(10, 10, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)
        self.messages_layout.addSpacerItem(self._top_spacer)

        self.scroll_area.setWidget(self.scroll_area_content_widget)
        layout.addWidget(self.scroll_area)
        self.setLayout(layout)

        if self.scroll_area.verticalScrollBar():
            self.scroll_area.verticalScrollBar().valueChanged.connect(self._handle_scroll_value_changed)

    def _handle_scroll_value_changed(self, value: int):
        scrollbar = self.scroll_area.verticalScrollBar()
        if scrollbar:
            threshold = scrollbar.pageStep() * 0.2 
            if value <= threshold and not self._currently_loading_more and not self._reached_history_end:
                if self.messages_layout.count() > 1: 
                    self.scrolled_to_top_requested_signal.emit()
                    self._currently_loading_more = True 

    def set_loading_more_status(self, is_loading: bool):
        self._currently_loading_more = is_loading

    def set_reached_history_end(self, reached: bool):
        self._reached_history_end = reached
        if reached:
            self.set_loading_more_status(False) 

    def add_or_update_message(self, message_data: dict, on_load: bool = False, add_to_top: bool = False):
        gumid = message_data.get('gumid')
        if not gumid:
            self._log_error_simple(f"پیام بدون GUMID برای نمایش دریافت شد: {message_data}")
            return

        bubble_parent_width = self.scroll_area.viewport().width() - (2 * self.messages_layout.contentsMargins().left())
        if bubble_parent_width <= 50: bubble_parent_width = 300 

        if gumid in self.displayed_message_widgets:
            row_container_widget = self.displayed_message_widgets[gumid]
            bubble_widget = None
            if row_container_widget.layout() and row_container_widget.layout().count() > 0:
                for i in range(row_container_widget.layout().count()):
                    item_widget = row_container_widget.layout().itemAt(i).widget()
                    if isinstance(item_widget, MessageBubbleWidget):
                        bubble_widget = item_widget
                        break
            
            if bubble_widget:
                bubble_widget.parent_width = bubble_parent_width 
                bubble_widget.update_content(message_data)
            else:
                self._log_error_simple(f"Widget for GUMID {gumid} in dict but MessageBubbleWidget not found. Recreating.")
                self.remove_message_by_gumid(gumid) 
                self._create_and_add_new_message_widget(message_data, bubble_parent_width, add_to_top)
        else:
            self._create_and_add_new_message_widget(message_data, bubble_parent_width, add_to_top)

        if not on_load and not add_to_top: 
            QTimer.singleShot(100, self._scroll_to_bottom_if_near_bottom)


    def _create_and_add_new_message_widget(self, message_data: dict, bubble_parent_width: int, add_to_top: bool):
        gumid = message_data.get('gumid')
        
        bubble_widget = MessageBubbleWidget(message_data, bubble_parent_width)
        
        row_container_widget = QWidget()
        row_layout = QHBoxLayout(row_container_widget)
        row_layout.setContentsMargins(0, 1, 0, 1) 
        row_layout.setSpacing(0)

        if bubble_widget.is_effectively_outgoing:
            row_layout.addSpacerItem(QSpacerItem(40, 1, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum))
            row_layout.addWidget(bubble_widget, 0, Qt.AlignmentFlag.AlignRight)
        else:
            row_layout.addWidget(bubble_widget, 0, Qt.AlignmentFlag.AlignLeft)
            row_layout.addSpacerItem(QSpacerItem(40, 1, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum))
        
        if add_to_top:
            scrollbar = self.scroll_area.verticalScrollBar()
            old_scroll_value = scrollbar.value() if scrollbar else 0
            old_content_height = self.scroll_area_content_widget.height()
            
            if self.messages_layout.count() > 0 and self.messages_layout.itemAt(0).spacerItem() == self._top_spacer:
                self.messages_layout.takeAt(0) 
            
            self.messages_layout.insertWidget(0, row_container_widget)
            self.messages_layout.insertSpacerItem(0, self._top_spacer) 

            if scrollbar:
                QTimer.singleShot(50, lambda: 
                    scrollbar.setValue(old_scroll_value + (self.scroll_area_content_widget.height() - old_content_height))
                )
        else:
            if self.messages_layout.count() == 1 and self.messages_layout.itemAt(0).spacerItem() == self._top_spacer:
                self.messages_layout.insertWidget(0, row_container_widget) 
            else:
                 # قبل از اسپیسر بالایی اگر در layout وجود دارد، اضافه کن
                insert_index = self.messages_layout.count() -1 if self.messages_layout.count() > 0 and self.messages_layout.itemAt(self.messages_layout.count()-1).spacerItem() == self._top_spacer else self.messages_layout.count()
                self.messages_layout.insertWidget(insert_index, row_container_widget)


        self.displayed_message_widgets[gumid] = row_container_widget

    def remove_message_by_gumid(self, gumid: str) -> bool:
        if gumid in self.displayed_message_widgets:
            widget_to_remove = self.displayed_message_widgets.pop(gumid)
            if widget_to_remove: # اطمینان از اینکه ویجت هنوز وجود دارد
                widget_to_remove.deleteLater() 
            return True
        return False

    def _log_error_simple(self, message: str):
        print(f"ERROR (MessageAreaWidget): {message}")

    def scroll_to_bottom(self):
        if self.scroll_area and self.scroll_area.verticalScrollBar():
            self.scroll_area.verticalScrollBar().setValue(self.scroll_area.verticalScrollBar().maximum())

    def _scroll_to_bottom_if_near_bottom(self):
        scrollbar = self.scroll_area.verticalScrollBar()
        if scrollbar:
            threshold = scrollbar.pageStep() 
            if (scrollbar.maximum() - scrollbar.value()) < threshold or scrollbar.value() == scrollbar.maximum() :
                scrollbar.setValue(scrollbar.maximum())

    def clear_all_messages(self):
        self._initial_load_done = False
        self._currently_loading_more = False
        self._reached_history_end = False 
        
        for gumid_key in list(self.displayed_message_widgets.keys()): 
            widget_to_remove = self.displayed_message_widgets.pop(gumid_key)
            if widget_to_remove:
                widget_to_remove.deleteLater()
        
        while self.messages_layout.count() > 0:
            item = self.messages_layout.itemAt(0)
            if item.spacerItem() and item.spacerItem() == self._top_spacer:
                if self.messages_layout.count() == 1: 
                    break 
                else: 
                    item_to_delete = self.messages_layout.takeAt(1) 
            else: 
                item_to_delete = self.messages_layout.takeAt(0)

            if item_to_delete:
                if item_to_delete.widget():
                    item_to_delete.widget().deleteLater()
        
        self.displayed_message_widgets.clear()
        if self.messages_layout.count() == 0:
            self.messages_layout.addSpacerItem(self._top_spacer)

    def get_current_viewport_width(self) -> int:
        if self.scroll_area and self.scroll_area.viewport():
            return self.scroll_area.viewport().width() - (2 * self.messages_layout.contentsMargins().left())
        return self.width() - (2 * self.layout().contentsMargins().left()) if self.layout() else self.width()

    def set_initial_load_done(self):
        self._initial_load_done = True
        self._currently_loading_more = False 
        QTimer.singleShot(150, self.scroll_to_bottom)

    def get_oldest_message_data(self) -> dict | None:
        if self.messages_layout.count() > 1: 
            first_real_item_index = 0
            if self.messages_layout.itemAt(0).spacerItem() == self._top_spacer:
                first_real_item_index = 1 # اگر اسپیسر بالایی اولین آیتم باشد
            
            if self.messages_layout.count() > first_real_item_index: # اطمینان از وجود آیتم پیام
                first_message_container_item = self.messages_layout.itemAt(first_real_item_index)
                if first_message_container_item:
                    first_message_container_widget = first_message_container_item.widget()
                    if first_message_container_widget and first_message_container_widget.layout():
                        for i in range(first_message_container_widget.layout().count()):
                            potential_bubble_item = first_message_container_widget.layout().itemAt(i)
                            if potential_bubble_item and isinstance(potential_bubble_item.widget(), MessageBubbleWidget):
                                return potential_bubble_item.widget().message_data
        return None

    def update_message_translation_in_ui(self, gumid: str, translated_text: str):
        if gumid in self.displayed_message_widgets:
            row_container_widget = self.displayed_message_widgets[gumid]
            bubble_widget = None
            if row_container_widget.layout():
                for i in range(row_container_widget.layout().count()):
                    item_widget = row_container_widget.layout().itemAt(i).widget()
                    if isinstance(item_widget, MessageBubbleWidget):
                        bubble_widget = item_widget
                        break
            
            if bubble_widget:
                bubble_widget.update_translation_display(translated_text)
            else:
                self._log_error_simple(f"MessageBubbleWidget for GUMID {gumid} not found within its container during translation update.")
        else:
            print(f"WARNING (MessageAreaWidget): GUMID {gumid} not found in displayed_message_widgets for translation update. Message might not be visible.")

    # --- متد جدید برای به‌روزرسانی وضعیت پیام در UI ---
    def update_message_status_in_ui(self, gumid: str, status_text: str, is_error: bool = False):
        """
        وضعیت یک پیام خاص (مثلاً "ارسال شد", "ارسال ناموفق") را در رابط کاربری به‌روز می‌کند.
        """
        if gumid in self.displayed_message_widgets:
            row_container_widget = self.displayed_message_widgets[gumid]
            bubble_widget = None
            # جستجو برای یافتن MessageBubbleWidget در داخل کانتینر ردیف
            if row_container_widget.layout():
                for i in range(row_container_widget.layout().count()):
                    item_widget = row_container_widget.layout().itemAt(i).widget()
                    if isinstance(item_widget, MessageBubbleWidget):
                        bubble_widget = item_widget
                        break
            
            if bubble_widget:
                if hasattr(bubble_widget, 'set_status_display'):
                    bubble_widget.set_status_display(status_text, is_error)
                    # print(f"DEBUG (MessageAreaWidget): Status updated for GUMID {gumid} to '{status_text}'")
                else:
                    # این لاگ ممکن است زیاد تکرار شود اگر متد به اشتباه نامگذاری شده باشد
                    self._log_error_simple(f"MessageBubbleWidget for GUMID {gumid} does not have 'set_status_display' method.")
            else:
                # این حالت نباید رخ دهد اگر ویجت در displayed_message_widgets موجود است
                self._log_error_simple(f"MessageBubbleWidget for GUMID {gumid} not found within its container during status update.")
        else:
            # این حالت ممکن است رخ دهد اگر پیام دیگر در UI نمایش داده نمی‌شود
            # یا اگر پیام خیلی قدیمی است و هنوز در displayed_message_widgets بارگذاری نشده
            print(f"WARNING (MessageAreaWidget): GUMID {gumid} not found for status update ('{status_text}'). Message might not be visible.")
    # --- پایان متد جدید ---

    def replace_gumid_in_ui(self, old_gumid: str, new_gumid: str, new_timestamp: str | None = None):
        """
        GUMID یک ویجت پیام موجود را در UI (و در دیکشنری داخلی) با GUMID جدید جایگزین می‌کند.
        این متد پس از ارسال موفق پیام به تلگرام و دریافت شناسه تلگرامی، توسط LocalTranslatorApp فراخوانی می‌شود.
        همچنین timestamp پیام را نیز در صورت ارائه، به‌روز می‌کند.
        """
        if old_gumid in self.displayed_message_widgets:
            row_container_widget = self.displayed_message_widgets.pop(old_gumid) # حذف با کلید قدیمی
            self.displayed_message_widgets[new_gumid] = row_container_widget # افزودن با کلید جدید

            bubble_widget = None
            if row_container_widget.layout():
                for i in range(row_container_widget.layout().count()):
                    item_widget = row_container_widget.layout().itemAt(i).widget()
                    if isinstance(item_widget, MessageBubbleWidget):
                        bubble_widget = item_widget
                        break
            
            if bubble_widget:
                # به‌روزرسانی GUMID در خود داده‌های پیام ویجت
                bubble_widget.message_data['gumid'] = new_gumid 
                if new_timestamp:
                    bubble_widget.message_data['timestamp'] = new_timestamp
                # ممکن است بخواهید وضعیت "ارسال شد" را نیز اینجا ست کنید یا از طریق update_message_status_in_ui
                bubble_widget.update_content(bubble_widget.message_data) # برای اعمال تغییرات در نمایش (مثلا timestamp)
                self.update_message_status_in_ui(new_gumid, "ارسال شد", is_error=False) # وضعیت ارسال موفق
                # print(f"DEBUG (MessageAreaWidget): GUMID updated from {old_gumid} to {new_gumid}")
            else:
                self._log_error_simple(f"MessageBubbleWidget not found for GUMID {old_gumid} during GUMID replacement.")
        else:
            print(f"WARNING (MessageAreaWidget): Old GUMID {old_gumid} not found for replacement with {new_gumid}.")