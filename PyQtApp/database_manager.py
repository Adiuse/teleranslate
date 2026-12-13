# PyQtApp/database_manager.py

import sqlite3
import datetime

from . import constants
from .log_sanitizer import sanitize_log_message

class DatabaseManager:
    def __init__(self, db_path: str, logger_callback=None):
        self.db_path = db_path
        self.db_conn = None
        self._logger_callback = logger_callback
        self._init_database()

    def _log(self, message, level=constants.LOG_LEVEL_INFO):
        safe_message = sanitize_log_message(message)
        if self._logger_callback:
            self._logger_callback(safe_message, level)
        else:
            timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            print(f"[{timestamp}] [{level}] [DBManager] {safe_message}")

    def _table_has_column(self, table_name: str, column_name: str) -> bool:
        if not self.db_conn:
            return False
        try:
            cursor = self.db_conn.cursor()
            cursor.execute(f"PRAGMA table_info({table_name})")
            columns = [info[1] for info in cursor.fetchall()]
            return column_name in columns
        except sqlite3.Error as e:
            self._log(f"خطا در بررسی ستون {column_name} در جدول {table_name}: {e}", constants.LOG_LEVEL_DB_ERROR)
            return False

    def _rename_column_if_exists(self, table_name: str, old_column_name: str, new_column_name: str):
        if not self.db_conn:
            return
        if self._table_has_column(table_name, old_column_name) and \
           not self._table_has_column(table_name, new_column_name):
            try:
                cursor = self.db_conn.cursor()
                cursor.execute(f"ALTER TABLE {table_name} RENAME COLUMN {old_column_name} TO {new_column_name}")
                self.db_conn.commit()
                self._log(f"ستون '{old_column_name}' با موفقیت به '{new_column_name}' در جدول '{table_name}' تغییر نام داده شد.", constants.LOG_LEVEL_DB_INIT)
            except sqlite3.Error as e:
                self._log(f"خطا در تغییر نام ستون '{old_column_name}' به '{new_column_name}' در جدول '{table_name}': {e}.", constants.LOG_LEVEL_DB_ERROR)

    def _add_column_if_not_exists(self, table_name: str, column_name: str, column_definition: str):
        if not self.db_conn:
            return
        if not self._table_has_column(table_name, column_name):
            try:
                cursor = self.db_conn.cursor()
                cursor.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_definition}")
                self.db_conn.commit()
                self._log(f"ستون '{column_name}' با موفقیت به جدول '{table_name}' اضافه شد.", constants.LOG_LEVEL_DB_INIT)
            except sqlite3.Error as e:
                self._log(f"خطا در اضافه کردن ستون '{column_name}' به جدول '{table_name}': {e}", constants.LOG_LEVEL_DB_ERROR)

    def _init_database(self):
        try:
            self.db_conn = sqlite3.connect(self.db_path, check_same_thread=False)
            cursor = self.db_conn.cursor()

            OLD_IMAGE_REFERENCE_COLUMN = "image_reference"
            MEDIA_LOCAL_PATH_COLUMN = "media_local_path"
            MEDIA_TYPE_COLUMN = "media_type"
            THUMBNAIL_LOCAL_PATH_COLUMN = "thumbnail_local_path"

            cursor.execute(f"""
                CREATE TABLE IF NOT EXISTS translations (
                    gumid TEXT PRIMARY KEY,
                    chat_id TEXT NOT NULL,
                    sender TEXT,
                    original_message TEXT,
                    {MEDIA_LOCAL_PATH_COLUMN} TEXT DEFAULT NULL,
                    {MEDIA_TYPE_COLUMN} TEXT DEFAULT NULL,
                    {THUMBNAIL_LOCAL_PATH_COLUMN} TEXT DEFAULT NULL,
                    translated_message TEXT,
                    direction TEXT,
                    timestamp TEXT,
                    source_lang TEXT,
                    target_lang TEXT,
                    translation_timestamp TEXT,
                    translation_provider TEXT DEFAULT NULL,
                    telegram_message_id INTEGER DEFAULT NULL,
                    last_updated INTEGER DEFAULT (strftime('%s', 'now'))
                )
            """)
            self.db_conn.commit()

            self._rename_column_if_exists("translations", OLD_IMAGE_REFERENCE_COLUMN, MEDIA_LOCAL_PATH_COLUMN)
            self._add_column_if_not_exists("translations", MEDIA_LOCAL_PATH_COLUMN, "TEXT DEFAULT NULL")
            self._add_column_if_not_exists("translations", MEDIA_TYPE_COLUMN, "TEXT DEFAULT NULL")
            self._add_column_if_not_exists("translations", THUMBNAIL_LOCAL_PATH_COLUMN, "TEXT DEFAULT NULL")
            self._add_column_if_not_exists("translations", "translation_provider", "TEXT DEFAULT NULL")
            self._add_column_if_not_exists("translations", "telegram_message_id", "INTEGER DEFAULT NULL")

            cursor.execute("CREATE INDEX IF NOT EXISTS idx_chat_id_timestamp ON translations (chat_id, timestamp)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_translations_telegram_message_id ON translations (chat_id, telegram_message_id)")

            cursor.execute(f"""
                CREATE TABLE IF NOT EXISTS {constants.CHAT_LIST_TABLE_NAME} (
                    chat_id TEXT PRIMARY KEY,
                    title TEXT,
                    chat_type TEXT DEFAULT '{constants.CHAT_TYPE_UNKNOWN}',
                    url TEXT DEFAULT NULL,
                    last_interaction_timestamp INTEGER,
                    last_message_preview TEXT,
                    unread_count INTEGER DEFAULT 0,
                    pinned INTEGER DEFAULT 0,
                    last_updated INTEGER DEFAULT (strftime('%s', 'now'))
                )
            """)
            # افزودن ستون‌های جدید برای جدول chat_list
            self._add_column_if_not_exists(constants.CHAT_LIST_TABLE_NAME, "url", "TEXT DEFAULT NULL")
            self._add_column_if_not_exists(constants.CHAT_LIST_TABLE_NAME, "profile_photo_local_path", "TEXT DEFAULT NULL") # <--- تغییر اضافه شده

            cursor.execute(f"CREATE INDEX IF NOT EXISTS idx_chat_list_last_interaction ON {constants.CHAT_LIST_TABLE_NAME} (last_interaction_timestamp DESC)")
            cursor.execute(f"CREATE INDEX IF NOT EXISTS idx_chat_list_title ON {constants.CHAT_LIST_TABLE_NAME} (title)")

            self.db_conn.commit()
            self._log(f"پایگاه داده SQLite در {self.db_path} با موفقیت باز/ایجاد شد.", constants.LOG_LEVEL_DB_INIT)
        except sqlite3.Error as e:
            error_msg = f"خطا در اتصال یا ایجاد جداول پایگاه داده SQLite ({self.db_path}): {e}"
            self._log(error_msg, constants.LOG_LEVEL_DB_ERROR)
            self.db_conn = None
            raise RuntimeError(error_msg)

    def execute_query(self, query: str, params: tuple = (), fetch_one: bool = False, fetch_all: bool = False, commit: bool = False):
        """
        یک کوئری SQL را اجرا می‌کند.
        اگر commit=True باشد، تعداد ردیف‌های تغییر یافته (برای UPDATE/DELETE) یا lastrowid (برای INSERT) را برمی‌گرداند.
        در صورت خطا None برمی‌گرداند.
        """
        if not self.db_conn:
            self._log("خطا: اتصال به پایگاه داده وجود ندارد. عملیات لغو شد.", constants.LOG_LEVEL_DB_ERROR)
            return None
        try:
            cursor = self.db_conn.cursor()
            cursor.execute(query, params)
            if commit:
                self.db_conn.commit()
                return cursor.rowcount
            if fetch_one:
                return cursor.fetchone()
            if fetch_all:
                return cursor.fetchall()
            return True
        except sqlite3.Error as e:
            # SQL parameters can contain message bodies, translations and private IDs.
            self._log(
                f"خطای SQLite هنگام اجرای عملیات پایگاه داده: {type(e).__name__}",
                constants.LOG_LEVEL_DB_ERROR,
            )
            return None

    def upsert_message_data(self, msg_data: dict) -> bool:
        required_keys = ["gumid", "chat_id"]
        for key in required_keys:
            if not msg_data.get(key):
                self._log(f"خطا: کلید ضروری '{key}' برای ذخیره پیام در DB موجود نیست. GUMID: {msg_data.get('gumid')}", constants.LOG_LEVEL_DB_ERROR)
                return False

        provider = msg_data.get("translation_provider")
        if provider is not None:
            provider = str(provider).strip().lower()
            if provider not in {"gemini", "local"}:
                self._log("Provider ترجمه نامعتبر است؛ ذخیره پیام انجام نشد.", constants.LOG_LEVEL_DB_ERROR)
                return False

        query = """
            INSERT INTO translations (
                gumid, chat_id, sender, original_message,
                media_local_path, media_type, thumbnail_local_path,
                translated_message, direction, timestamp, source_lang, target_lang,
                translation_timestamp, translation_provider, telegram_message_id, last_updated
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, strftime('%s', 'now'))
            ON CONFLICT(gumid) DO UPDATE SET
                chat_id = excluded.chat_id,
                sender = excluded.sender,
                original_message = COALESCE(excluded.original_message, original_message),
                media_local_path = COALESCE(excluded.media_local_path, media_local_path),
                media_type = COALESCE(excluded.media_type, media_type),
                thumbnail_local_path = COALESCE(excluded.thumbnail_local_path, thumbnail_local_path),
                translated_message = COALESCE(excluded.translated_message, translated_message),
                direction = excluded.direction,
                timestamp = excluded.timestamp,
                source_lang = COALESCE(excluded.source_lang, source_lang),
                target_lang = COALESCE(excluded.target_lang, target_lang),
                translation_timestamp = COALESCE(excluded.translation_timestamp, translation_timestamp),
                translation_provider = COALESCE(excluded.translation_provider, translation_provider),
                telegram_message_id = COALESCE(excluded.telegram_message_id, telegram_message_id),
                last_updated = strftime('%s', 'now')
        """
        params = (
            msg_data.get("gumid"), msg_data.get("chat_id"), msg_data.get("sender"),
            msg_data.get("message_text") or msg_data.get("original_message"),
            msg_data.get("media_local_path"), msg_data.get("media_type"), msg_data.get("thumbnail_local_path"),
            msg_data.get("translated_message"), msg_data.get("direction"), msg_data.get("timestamp"),
            msg_data.get("source_lang"), msg_data.get("target_lang"), msg_data.get("translation_timestamp"),
            provider, msg_data.get("telegram_message_id")
        )
        result_rowcount = self.execute_query(query, params, commit=True)

        if result_rowcount is not None:
            return True
        else:
            self._log(f"خطا در ذخیره/آپدیت پیام {msg_data.get('gumid')} در DB.", constants.LOG_LEVEL_DB_ERROR)
            return False

    def get_message_data_by_gumid(self, gumid: str) -> dict | None:
        if not gumid:
            self._log("GUMID برای get_message_data_by_gumid ارائه نشده.", constants.LOG_LEVEL_DB_ERROR)
            return None
        query = """
            SELECT chat_id, sender, original_message,
                   media_local_path, media_type, thumbnail_local_path,
                   translated_message, direction, timestamp,
                   source_lang, target_lang, translation_timestamp, translation_provider, telegram_message_id
            FROM translations WHERE gumid = ?
        """
        row = self.execute_query(query, (gumid,), fetch_one=True)
        if row:
            return {
                "gumid": gumid, "chat_id": row[0], "sender": row[1],
                "message_text": row[2], "original_message": row[2],
                "media_local_path": row[3], "media_type": row[4], "thumbnail_local_path": row[5],
                "translated_message": row[6], "direction": row[7], "timestamp": row[8],
                "source_lang": row[9], "target_lang": row[10], "translation_timestamp": row[11],
                "translation_provider": row[12], "telegram_message_id": row[13]
            }
        return None

    def get_messages_for_chat(self, chat_id: str,
                              limit: int = constants.MAX_MESSAGES_TO_LOAD_PER_CHAT,
                              offset: int = 0,
                              sort_order: str = "ASC") -> list[dict]:
        if not chat_id:
            self._log("chat_id برای get_messages_for_chat ارائه نشده.", constants.LOG_LEVEL_DB_ERROR)
            return []
        valid_sort_orders = ["ASC", "DESC"]
        if sort_order.upper() not in valid_sort_orders:
            sort_order = "ASC"
        query = f"""
            SELECT gumid, sender, original_message,
                   media_local_path, media_type, thumbnail_local_path,
                   translated_message, direction, timestamp,
                   source_lang, target_lang, translation_timestamp, translation_provider, telegram_message_id
            FROM translations
            WHERE chat_id = ?
            ORDER BY timestamp {sort_order}
            LIMIT ? OFFSET ?
        """
        rows = self.execute_query(query, (chat_id, limit, offset), fetch_all=True)
        messages = []
        if rows:
            for row in rows:
                messages.append({
                    "gumid": row[0], "chat_id": chat_id, "sender": row[1],
                    "message_text": row[2], "original_message": row[2],
                    "media_local_path": row[3], "media_type": row[4], "thumbnail_local_path": row[5],
                    "translated_message": row[6], "direction": row[7], "timestamp": row[8],
                    "source_lang": row[9], "target_lang": row[10], "translation_timestamp": row[11],
                    "translation_provider": row[12], "telegram_message_id": row[13]
                })
        elif rows is not None:
             self._log(f"هیچ پیامی برای چت {chat_id} با شرایط داده شده یافت نشد.", constants.LOG_LEVEL_DB_QUERY)
        return messages


    def update_gumid_and_telegram_id_after_send(self, old_gumid: str, new_gumid: str, telegram_message_id: int, new_timestamp: str) -> bool:
        """
        GUMID یک پیام را پس از ارسال موفق به تلگرام به‌روز می‌کند و شناسه پیام تلگرام و timestamp جدید را ثبت می‌کند.
        همچنین direction را به 'outgoing' تغییر می‌دهد اگر از قبل 'outgoing_from_pyqt' بوده باشد.
        """
        if not all([old_gumid, new_gumid, telegram_message_id, new_timestamp]):
            self._log("اطلاعات ناقص برای update_gumid_and_telegram_id_after_send.", constants.LOG_LEVEL_DB_ERROR)
            return False

        message_data = self.get_message_data_by_gumid(old_gumid)
        if not message_data:
            self._log(f"پیامی با GUMID قدیمی {old_gumid} برای به‌روزرسانی یافت نشد.", constants.LOG_LEVEL_WARN)
            return False
        
        chat_id_val = message_data.get("chat_id")
        current_direction = message_data.get("direction")
        
        new_direction = "outgoing" if current_direction == "outgoing_from_pyqt" else current_direction

        query = """
            UPDATE translations
            SET
                gumid = ?,
                telegram_message_id = ?,
                timestamp = ?,
                direction = ?,
                last_updated = strftime('%s', 'now')
            WHERE gumid = ? AND chat_id = ? 
        """
        params = (new_gumid, telegram_message_id, new_timestamp, new_direction, old_gumid, chat_id_val)
        
        updated_row_count = self.execute_query(query, params, commit=True)

        if updated_row_count is not None and updated_row_count > 0:
            self._log(f"پیام با GUMID قدیمی {old_gumid} به GUMID جدید {new_gumid} (ID تلگرام: {telegram_message_id}) در چت {chat_id_val} به‌روز شد.", constants.LOG_LEVEL_DB_ACTION)
            return True
        elif updated_row_count == 0:
            self._log(f"هیچ پیامی با GUMID قدیمی {old_gumid} و chat_id {chat_id_val} برای به‌روزرسانی یافت نشد (update_gumid_and_telegram_id_after_send).", constants.LOG_LEVEL_WARN)
            return False
        else:
            self._log(f"خطا در به‌روزرسانی GUMID از {old_gumid} به {new_gumid} (update_gumid_and_telegram_id_after_send).", constants.LOG_LEVEL_DB_ERROR)
            return False

    def update_message_gumid_and_status(self, update_data: dict) -> bool:
        old_gumid = update_data.get("old_gumid")
        new_gumid = update_data.get("new_gumid")
        telegram_message_id = update_data.get("telegram_message_id")
        chat_id_val = update_data.get("chat_id")
        new_timestamp = update_data.get("timestamp")
        new_direction = update_data.get("direction", "outgoing")

        if not all([old_gumid, new_gumid, telegram_message_id, chat_id_val, new_timestamp]):
            self._log("اطلاعات ناقص برای به‌روزرسانی GUMID و وضعیت پیام.", constants.LOG_LEVEL_DB_ERROR)
            return False
        query = """
            UPDATE translations
            SET
                gumid = ?,
                telegram_message_id = ?,
                timestamp = ?,
                direction = ?,
                last_updated = strftime('%s', 'now')
            WHERE gumid = ? AND chat_id = ?
        """
        params = (new_gumid, telegram_message_id, new_timestamp, new_direction, old_gumid, chat_id_val)
        
        updated_row_count = self.execute_query(query, params, commit=True)

        if updated_row_count is not None and updated_row_count > 0:
            self._log(f"پیام با GUMID قدیمی {old_gumid} به GUMID جدید {new_gumid} (ID تلگرام: {telegram_message_id}) به‌روز شد.", constants.LOG_LEVEL_DB_ACTION)
            return True
        elif updated_row_count == 0:
            self._log(f"هیچ پیامی با GUMID قدیمی {old_gumid} و chat_id {chat_id_val} برای به‌روزرسانی یافت نشد.", constants.LOG_LEVEL_WARN)
            return False
        else:
            self._log(f"خطا در به‌روزرسانی GUMID از {old_gumid} به {new_gumid}.", constants.LOG_LEVEL_DB_ERROR)
            return False

    def get_all_untranslated_messages_for_chat(self, chat_id: str) -> list[dict]:
        if not chat_id:
            self._log("chat_id برای get_all_untranslated_messages_for_chat ارائه نشده.", constants.LOG_LEVEL_DB_ERROR)
            return []
        query = """
            SELECT gumid, chat_id, sender, original_message,
                   media_local_path, media_type, thumbnail_local_path,
                   direction, timestamp, source_lang, target_lang, translation_provider, telegram_message_id
            FROM translations
            WHERE chat_id = ? AND (translated_message IS NULL OR translated_message = '')
                  AND (original_message IS NOT NULL AND original_message != '' OR media_local_path IS NOT NULL)
            ORDER BY timestamp ASC;
        """
        rows = self.execute_query(query, (chat_id,), fetch_all=True)
        messages = []
        if rows:
            for row in rows:
                messages.append({
                    "gumid": row[0], "chat_id": row[1], "sender": row[2],
                    "message_text": row[3], "original_message": row[3],
                    "media_local_path": row[4], "media_type": row[5], "thumbnail_local_path": row[6],
                    "direction": row[7], "timestamp": row[8], "source_lang": row[9],
                    "target_lang": row[10], "translation_provider": row[11], "telegram_message_id": row[12]
                })
            self._log(f"{len(messages)} پیام ترجمه نشده برای چت {chat_id} از DB بارگذاری شد.", constants.LOG_LEVEL_DB_QUERY)
        elif rows is not None:
             self._log(f"هیچ پیام ترجمه نشده‌ای برای چت {chat_id} یافت نشد.", constants.LOG_LEVEL_DB_QUERY)
        return messages

    def get_last_n_messages_for_chat_with_translation_status(self, chat_id: str, n: int) -> list[dict]:
        if not chat_id:
            self._log("chat_id برای get_last_n_messages_for_chat_with_translation_status ارائه نشده.", constants.LOG_LEVEL_DB_ERROR)
            return []
        query = """
            SELECT gumid, chat_id, sender, original_message,
                   media_local_path, media_type, thumbnail_local_path,
                   translated_message, direction, timestamp, source_lang, target_lang, translation_provider, telegram_message_id
            FROM translations
            WHERE chat_id = ?
            ORDER BY timestamp DESC
            LIMIT ?;
        """
        rows = self.execute_query(query, (chat_id, n), fetch_all=True)
        messages = []
        if rows:
            for row in rows:
                messages.append({
                    "gumid": row[0], "chat_id": row[1], "sender": row[2],
                    "message_text": row[3], "original_message": row[3],
                    "media_local_path": row[4], "media_type": row[5], "thumbnail_local_path": row[6],
                    "translated_message": row[7], "direction": row[8], "timestamp": row[9],
                    "source_lang": row[10], "target_lang": row[11],
                    "translation_provider": row[12], "telegram_message_id": row[13]
                })
            return messages[::-1]
        elif rows is not None:
            self._log(f"هیچ پیامی برای چت {chat_id} در DB یافت نشد (برای N پیام آخر).", constants.LOG_LEVEL_DB_QUERY)
        return []

    def delete_translations_for_chat(self, chat_id: str) -> bool:
        if not chat_id:
            self._log("خطا: chat_id برای پاکسازی ترجمه‌ها ارائه نشده.", constants.LOG_LEVEL_DB_ERROR)
            return False
        query = "DELETE FROM translations WHERE chat_id = ?"
        
        deleted_row_count = self.execute_query(query, (chat_id,), commit=True)

        if deleted_row_count is not None:
            self._log(f"{deleted_row_count} پیام از چت {chat_id} از جدول translations پاک شدند.", constants.LOG_LEVEL_DB_ACTION)
            return True
        else:
            self._log(f"خطا در پاکسازی پیام‌های چت {chat_id} از جدول translations.", constants.LOG_LEVEL_DB_ERROR)
            return False

    def upsert_chat_info(self, chat_id: str, title: str,
                         chat_type: str = constants.CHAT_TYPE_UNKNOWN,
                         url: str | None = None,
                         last_interaction_timestamp: int | None = None,
                         last_message_preview: str | None = None,
                         # unread_count همچنان به عنوان پارامتر پذیرفته می‌شود برای INSERT اولیه
                         unread_count: int = 0, 
                         pinned: int = 0,
                         profile_photo_local_path: str | None = None) -> bool:
        if not chat_id:
            self._log("خطا: chat_id برای upsert_chat_info ارائه نشده.", constants.LOG_LEVEL_DB_ERROR)
            return False
        current_ts = int(datetime.datetime.now(datetime.timezone.utc).timestamp())
        effective_last_interaction_timestamp = last_interaction_timestamp if last_interaction_timestamp is not None else current_ts
        
        # به‌روزرسانی کوئری برای شامل کردن ستون جدید profile_photo_local_path
        # و مهم‌تر از آن، اصلاح قسمت ON CONFLICT برای عدم به‌روزرسانی unread_count
        query = f"""
            INSERT INTO {constants.CHAT_LIST_TABLE_NAME} (
                chat_id, title, chat_type, url, last_interaction_timestamp, last_message_preview,
                unread_count, pinned, profile_photo_local_path, last_updated 
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, strftime('%s', 'now'))
            ON CONFLICT(chat_id) DO UPDATE SET
                title = CASE WHEN excluded.title IS NOT NULL AND excluded.title != '' THEN excluded.title ELSE title END,
                chat_type = CASE WHEN excluded.chat_type IS NOT NULL THEN excluded.chat_type ELSE chat_type END,
                url = CASE WHEN excluded.url IS NOT NULL THEN excluded.url ELSE url END,
                -- فقط اگر timestamp جدیدتر است، به‌روزرسانی کن
                last_interaction_timestamp = CASE WHEN excluded.last_interaction_timestamp IS NOT NULL AND excluded.last_interaction_timestamp > last_interaction_timestamp 
                                              THEN excluded.last_interaction_timestamp 
                                              ELSE last_interaction_timestamp END,
                last_message_preview = CASE WHEN excluded.last_message_preview IS NOT NULL THEN excluded.last_message_preview ELSE last_message_preview END,
                -- !!! مهم: unread_count را در قسمت UPDATESET رها کن !!!
                -- unread_count فقط باید توسط increment_chat_unread_count و reset_chat_unread_count به‌روز شود
                pinned = CASE WHEN excluded.pinned IS NOT NULL THEN excluded.pinned ELSE pinned END,
                profile_photo_local_path = CASE WHEN excluded.profile_photo_local_path IS NOT NULL THEN excluded.profile_photo_local_path ELSE profile_photo_local_path END,
                last_updated = strftime('%s', 'now')
            -- می‌توانید یک شرط WHERE هم برای UPDATE اضافه کنید اگر لازم باشد، اما ON CONFLICT روی chat_id کافی است
        """
        # پارامترها شامل unread_count هستند برای INSERT در صورتی که رکورد چت جدید باشد
        params = (chat_id, title, chat_type, url, effective_last_interaction_timestamp, last_message_preview, unread_count, pinned, profile_photo_local_path)
        
        result_rowcount = self.execute_query(query, params, commit=True)
        if result_rowcount is not None:
            self._log(f"اطلاعات چت {chat_id} ('{title}') در DB ذخیره/آپدیت شد (بدون تغییر unread_count در بخش آپدیت).", constants.LOG_LEVEL_DB_ACTION)
            return True
        else:
            self._log(f"خطا در ذخیره/آپدیت اطلاعات چت {chat_id} ('{title}') در DB.", constants.LOG_LEVEL_DB_ERROR)
            return False

    def increment_chat_unread_count(self, chat_id: str) -> int | None:
        """
        شمارنده پیام‌های خوانده نشده برای یک چت خاص را در DB یک واحد افزایش می‌دهد.
        تعداد جدید را برمی‌گرداند.
        """
        if not chat_id:
            self._log("خطا: chat_id برای increment_chat_unread_count ارائه نشده.", constants.LOG_LEVEL_DB_ERROR)
            return None

        try:
            cursor = self.db_conn.cursor()
            # ابتدا شمارنده فعلی را بخوان
            cursor.execute(f"SELECT unread_count FROM {constants.CHAT_LIST_TABLE_NAME} WHERE chat_id = ?", (chat_id,))
            row = cursor.fetchone()

            current_count = row[0] if row and row[0] is not None else 0
            new_count = current_count + 1

            # شمارنده را افزایش بده
            cursor.execute(f"""
                UPDATE {constants.CHAT_LIST_TABLE_NAME}
                SET unread_count = ?, last_updated = strftime('%s', 'now')
                WHERE chat_id = ?
            """, (new_count, chat_id))

            self.db_conn.commit()
            self._log(f"شمارنده خوانده نشده برای چت {chat_id} به {new_count} افزایش یافت.", constants.LOG_LEVEL_DB_ACTION)
            return new_count # برگرداندن تعداد جدید
        except sqlite3.Error as e:
            self._log(f"خطا در افزایش شمارنده unread_count برای چت {chat_id}: {e}", constants.LOG_LEVEL_DB_ERROR)
            return None
        except Exception as e:
            self._log(f"خطای غیرمنتظره در increment_chat_unread_count برای چت {chat_id}: {e}", constants.LOG_LEVEL_ERROR)
            return None
            
    def reset_chat_unread_count(self, chat_id: str) -> bool:
        """
        شمارنده پیام‌های خوانده نشده برای یک چت خاص را در DB صفر می‌کند.
        """
        if not chat_id:
            self._log("خطا: chat_id برای reset_chat_unread_count ارائه نشده.", constants.LOG_LEVEL_DB_ERROR)
            return False

        try:
            cursor = self.db_conn.cursor()
            cursor.execute(f"""
                UPDATE {constants.CHAT_LIST_TABLE_NAME}
                SET unread_count = 0, last_updated = strftime('%s', 'now')
                WHERE chat_id = ?
            """, (chat_id,))

            self.db_conn.commit()
            self._log(f"شمارنده خوانده نشده برای چت {chat_id} به صفر رسید.", constants.LOG_LEVEL_DB_ACTION)
            return True
        except sqlite3.Error as e:
            self._log(f"خطا در صفر کردن شمارنده unread_count برای چت {chat_id}: {e}", constants.LOG_LEVEL_DB_ERROR)
            return False
        except Exception as e:
            self._log(f"خطای غیرمنتظره در reset_chat_unread_count برای چت {chat_id}: {e}", constants.LOG_LEVEL_ERROR)
            return False

    def get_chat_info(self, chat_id: str) -> dict | None:
        if not chat_id:
            self._log("chat_id برای get_chat_info ارائه نشده.", constants.LOG_LEVEL_DB_ERROR)
            return None
        query = f"""
            SELECT chat_id, title, chat_type, url, last_interaction_timestamp, last_message_preview, unread_count, pinned, profile_photo_local_path
            FROM {constants.CHAT_LIST_TABLE_NAME}
            WHERE chat_id = ?
        """ # <--- ستون جدید اضافه شد
        row = self.execute_query(query, (chat_id,), fetch_one=True)
        if row:
            return {
                "chat_id": row[0], "title": row[1], "chat_type": row[2], "url": row[3],
                "last_interaction_timestamp": row[4], "last_message_preview": row[5],
                "unread_count": row[6], "pinned": row[7], "profile_photo_local_path": row[8] # <--- ستون جدید اضافه شد
            }
        return None

    def get_all_chats(self, order_by: str = "last_interaction_timestamp DESC", limit: int | None = None) -> list[dict]:
        query = f"SELECT chat_id, title, chat_type, url, last_interaction_timestamp, last_message_preview, unread_count, pinned, profile_photo_local_path FROM {constants.CHAT_LIST_TABLE_NAME}" # <--- ستون جدید اضافه شد
        allowed_order_columns = ["chat_id", "title", "chat_type", "url", "last_interaction_timestamp", "pinned", "unread_count", "profile_photo_local_path"] # <--- ستون جدید اضافه شد
        parts = order_by.strip().split()
        order_column = parts[0].lower()
        order_direction = "ASC"
        if len(parts) > 1 and parts[1].upper() == "DESC":
            order_direction = "DESC"
        if order_column not in allowed_order_columns:
            safe_order_by = "last_interaction_timestamp DESC"
        else:
            safe_order_by = f"{order_column} {order_direction}"
        query += f" ORDER BY {safe_order_by}"
        if limit is not None and isinstance(limit, int) and limit > 0:
            query += f" LIMIT {limit}"
        rows = self.execute_query(query, fetch_all=True)
        chats = []
        if rows:
            for row in rows:
                chats.append({
                    "chat_id": row[0], "title": row[1], "chat_type": row[2], "url": row[3],
                    "last_interaction_timestamp": row[4], "last_message_preview": row[5],
                    "unread_count": row[6], "pinned": row[7], "profile_photo_local_path": row[8] # <--- ستون جدید اضافه شد
                })
        elif rows is not None:
            self._log(f"هیچ چتی در جدول {constants.CHAT_LIST_TABLE_NAME} یافت نشد.", constants.LOG_LEVEL_DB_QUERY)
        return chats

    def update_chat_last_interaction(self, chat_id: str, timestamp: int | None = None, last_message_preview: str | None = None) -> bool:
        if not chat_id:
            self._log("chat_id برای update_chat_last_interaction ارائه نشده.", constants.LOG_LEVEL_DB_ERROR)
            return False
        current_ts_int = int(datetime.datetime.now(datetime.timezone.utc).timestamp())
        effective_timestamp = timestamp if timestamp is not None else current_ts_int
        fields_to_update = ["last_interaction_timestamp = ?", "last_updated = strftime('%s', 'now')"]
        params_list = [effective_timestamp]
        if last_message_preview is not None:
            fields_to_update.append("last_message_preview = ?")
            params_list.append(last_message_preview)
        params_list.append(chat_id)
        query = f"UPDATE {constants.CHAT_LIST_TABLE_NAME} SET {', '.join(fields_to_update)} WHERE chat_id = ?"
        
        result_rowcount = self.execute_query(query, tuple(params_list), commit=True)
        if result_rowcount is not None:
            return True
        else:
            self._log(f"خطا در به‌روزرسانی آخرین تعامل برای چت {chat_id}.", constants.LOG_LEVEL_DB_ERROR)
            return False

    def close_connection(self):
        if self.db_conn:
            try:
                self.db_conn.close()
                self._log("اتصال به پایگاه داده با موفقیت بسته شد.", constants.LOG_LEVEL_DB_INIT)
                self.db_conn = None
            except sqlite3.Error as e:
                self._log(f"خطا هنگام بستن اتصال پایگاه داده: {e}", constants.LOG_LEVEL_DB_ERROR)