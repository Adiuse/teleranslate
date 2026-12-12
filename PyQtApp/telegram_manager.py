# PyQtApp/telegram_manager.py
import os
import asyncio
from telethon import TelegramClient, errors, types as telethon_types

# constants را برای دسترسی به سطوح لاگ import می‌کنیم (اگر در utils.py تعریف نشده‌اند)
# اگر سطوح لاگ (مانند LOG_LEVEL_INFO) در فایل دیگری (مثلا constants.py) تعریف شده‌اند،
# باید آن را import کنید یا سطوح لاگ را مستقیماً به عنوان رشته ارسال کنید.
# فرض می‌کنیم main_app یک callback می‌دهد که سطح لاگ را به عنوان رشته می‌پذیرد.
# از PyQtApp.constants وارد می‌کنیم
from . import constants # برای دسترسی به LOG_LEVEL_INFO و غیره

# logger ماژول دیگر در سطح بالا تعریف نمی‌شود
# logger = logging.getLogger(__name__)

class TelegramManagerError(Exception):
    """کلاس پایه برای خطاهای خاص TelegramManager."""
    pass

class AuthenticationError(TelegramManagerError):
    """خطا در هنگام احراز هویت."""
    pass

class ProxyError(TelegramManagerError):
    """خطا مربوط به پروکسی (در صورت شناسایی)."""
    pass

class TelegramManager:
    def __init__(self, api_id, api_hash, phone_number, session_name='my_telegram_session', proxy_config=None, logger_callback=None): # پارامتر جدید
        self._logger_callback = logger_callback # ذخیره callback
        self.log_prefix = "[TelegramManager]" # پیشوند برای لاگ‌های این کلاس

        try:
            self.api_id = int(api_id)
        except (ValueError, TypeError):
            self._log_message(f"Invalid api_id provided: {api_id}. It must be an integer.", constants.LOG_LEVEL_CRITICAL)
            raise ValueError("Invalid api_id provided.")

        self.api_hash = api_hash
        self.phone_number = phone_number
        self.session_name = session_name
        self.proxy_config = proxy_config
        self.me_user_id = None

        proxy_summary = self._proxy_log_summary()
        self._log_message(
            f"Initializing - API_ID: {self.api_id}, Phone: {self.phone_number}, "
            f"Session: {self.session_name}, Proxy: {proxy_summary}",
            constants.LOG_LEVEL_INFO,
        )

        if isinstance(self.proxy_config, dict) and "proxy_type" not in self.proxy_config:
            self._log_message(
                "Proxy config provided but 'proxy_type' key is missing.",
                constants.LOG_LEVEL_WARN,
            )

        try:
            # base_logger را None یا یک لاگر سازگار با Telethon قرار می‌دهیم
            # اگر logger_callback ما برای base_logger مناسب نیست، آن را None می‌گذاریم
            # یا یک wrapper می‌سازیم. فعلاً None می‌گذاریم تا لاگ‌های داخلی Telethon را جدا مدیریت کند.
            self.client = TelegramClient(
                session=self.session_name,
                api_id=self.api_id,
                api_hash=self.api_hash,
                proxy=self.proxy_config,
                # base_logger=None, # یا یک لاگر سازگار با Telethon اگر می‌خواهید لاگ‌هایش را بگیرید
                connection_retries=5
            )
            self._log_message("TelegramClient initialized successfully.", constants.LOG_LEVEL_INFO)
        except Exception as e:
            self._log_message(f"Failed to initialize TelegramClient: {e}", constants.LOG_LEVEL_CRITICAL)
            raise TelegramManagerError(f"Failed to initialize TelegramClient: {e}") from e

        self._is_connected = False
        self._loop = None

    def _proxy_log_summary(self) -> str:
        if not self.proxy_config:
            return "disabled"
        if isinstance(self.proxy_config, dict):
            protocol = str(self.proxy_config.get("proxy_type", "unknown"))
            host = str(self.proxy_config.get("addr", "unknown"))
            port = str(self.proxy_config.get("port", "unknown"))
            return f"{protocol}://{host}:{port} (credentials redacted)"
        if isinstance(self.proxy_config, (tuple, list)) and len(self.proxy_config) >= 3:
            proxy_type, host, port = self.proxy_config[:3]
            return f"type={proxy_type}, host={host}, port={port} (credentials redacted)"
        return "configured (details redacted)"

    def _log_message(self, message: str, level: str):
        """متد داخلی برای استفاده از logger_callback."""
        if self._logger_callback:
            # اضافه کردن پیشوند به پیام برای تشخیص منبع لاگ
            self._logger_callback(f"{self.log_prefix} {message}", level)
        else:
            # Fallback اگر logger_callback ارائه نشده باشد (نباید اتفاق بیفتد)
            print(f"[{level}] {self.log_prefix} {message} (logger_callback not set)")

    # --- سایر متدها باید به‌روز شوند تا از self._log_message استفاده کنند ---
    # مثال برای یک متد:
    async def _ensure_loop(self):
        if self._loop is None:
            try:
                self._loop = asyncio.get_running_loop()
            except RuntimeError:
                self._log_message("No running asyncio event loop found. This might cause issues if not managed externally (e.g., by qtinter).", constants.LOG_LEVEL_WARN)
        return self._loop

    def get_session_file_path(self) -> str:
        # ... (منطق این متد بدون تغییر، اما لاگ‌های داخلی آن باید self._log_message استفاده کنند) ...
        if self.client and hasattr(self.client, 'session') and self.client.session and hasattr(self.client.session, 'filename'):
            if isinstance(self.client.session.filename, str):
                if os.path.isabs(self.client.session.filename) or os.path.exists(os.path.dirname(self.client.session.filename) or "."):
                    return self.client.session.filename
        filename_with_extension = f"{self.session_name}.session"
        if os.path.isabs(self.session_name) and self.session_name.endswith(".session"):
            return self.session_name
        if os.path.isabs(filename_with_extension) and os.path.dirname(filename_with_extension):
             return filename_with_extension
        return os.path.join(os.getcwd(), filename_with_extension)


    def is_client_potentially_connected(self) -> bool:
        session_file = self.get_session_file_path()
        if os.path.exists(session_file):
            self._log_message(f"Session file found at '{session_file}'. Client has potentially connected before.", constants.LOG_LEVEL_INFO)
            return True
        else:
            self._log_message(f"Session file NOT found at '{session_file}'. Client likely needs full authentication.", constants.LOG_LEVEL_INFO)
            return False

    async def connect(self, phone_code_callback=None, password_callback=None):
        await self._ensure_loop()
        self._log_message("Attempting to connect to Telegram...", constants.LOG_LEVEL_INFO)
        if self.client is None:
             self._log_message("TelegramClient is not initialized.", constants.LOG_LEVEL_ERROR)
             raise TelegramManagerError("TelegramClient not initialized.")
        try:
            if not self.client.is_connected():
                self._log_message("Client not connected, calling client.connect()...", constants.LOG_LEVEL_DEBUG)
                await self.client.connect()
                self._log_message("client.connect() call finished.", constants.LOG_LEVEL_DEBUG)
            else:
                self._log_message("Client already connected.", constants.LOG_LEVEL_DEBUG)

            if not await self.client.is_user_authorized():
                self._log_message("User not authorized. Starting login process...", constants.LOG_LEVEL_INFO)
                await self.client.send_code_request(self.phone_number)
                self._log_message(f"Verification code sent to {self.phone_number}.", constants.LOG_LEVEL_INFO)

                if phone_code_callback is None:
                    self._log_message("phone_code_callback is missing for login.", constants.LOG_LEVEL_ERROR)
                    raise AuthenticationError("phone_code_callback is required for login.")
                try:
                    phone_code = await phone_code_callback()
                    if not phone_code:
                        self._log_message("Phone code not provided by user via callback.", constants.LOG_LEVEL_WARN)
                        raise AuthenticationError("Phone code not provided by user.")
                    self._log_message("Received phone code via callback.", constants.LOG_LEVEL_DEBUG)
                except Exception as e:
                    self._log_message(f"Error receiving phone code from callback: {e}", constants.LOG_LEVEL_ERROR)
                    raise AuthenticationError(f"Failed to get phone code from user: {e}") from e

                try:
                    await self.client.sign_in(phone=self.phone_number, code=phone_code)
                    self._log_message("Successfully signed in with phone code.", constants.LOG_LEVEL_INFO)
                except errors.SessionPasswordNeededError:
                    self._log_message("2FA password needed.", constants.LOG_LEVEL_INFO)
                    if password_callback is None:
                        self._log_message("password_callback is missing for 2FA.", constants.LOG_LEVEL_ERROR)
                        raise AuthenticationError("password_callback is required for 2FA.")
                    try:
                        password = await password_callback()
                        if not password:
                            self._log_message("Password not provided by user via callback.", constants.LOG_LEVEL_WARN)
                            raise AuthenticationError("Password not provided by user.")
                        self._log_message("Received 2FA password via callback.", constants.LOG_LEVEL_DEBUG)
                    except Exception as e:
                         self._log_message(f"Error receiving password from callback: {e}", constants.LOG_LEVEL_ERROR)
                         raise AuthenticationError(f"Failed to get password from user: {e}") from e
                    await self.client.sign_in(password=password)
                    self._log_message("Successfully signed in with 2FA password.", constants.LOG_LEVEL_INFO)
                except errors.PhoneCodeInvalidError:
                    self._log_message("Invalid phone code entered.", constants.LOG_LEVEL_ERROR)
                    raise AuthenticationError("Invalid phone code.")
                except errors.PhoneNumberUnoccupiedError:
                    self._log_message(f"Phone number {self.phone_number} is not registered on Telegram.", constants.LOG_LEVEL_ERROR)
                    raise AuthenticationError(f"Phone number {self.phone_number} is not registered.")
                except errors.FloodWaitError as e:
                    self._log_message(f"Flood wait error during sign-in: {e.seconds} seconds.", constants.LOG_LEVEL_ERROR)
                    raise ConnectionError(f"Too many sign-in attempts. Please wait {e.seconds} seconds.") from e
                except Exception as e:
                    self._log_message(f"An unexpected error occurred during sign-in: {type(e).__name__}: {e}", constants.LOG_LEVEL_ERROR)
                    raise AuthenticationError(f"Sign-in failed: {e}") from e
            
            self._is_connected = True
            me = await self.client.get_me()
            if me: self.me_user_id = me.id
            user_display = me.username if me and me.username else (me.first_name if me else "Unknown User")
            self._log_message(f"Successfully connected and authenticated as {user_display}.", constants.LOG_LEVEL_SUCCESS)
            return True

        except (errors.AuthKeyError, errors.AuthKeyUnregisteredError) as e:
             self._log_message(f"Authentication key error ({type(e).__name__}). Session might be invalid.", constants.LOG_LEVEL_ERROR)
             await self.disconnect()
             raise AuthenticationError(f"Invalid session or auth key ({type(e).__name__}). Please try restarting or re-logging in.")
        except (errors.RpcCallFailError, asyncio.TimeoutError) as e:
            self._log_message(
                f"Telethon connection/RPC error: {type(e).__name__}: {e}",
                constants.LOG_LEVEL_ERROR,
            )
            self._is_connected = False
            if self.proxy_config:
                raise ProxyError(
                    f"Telegram DC connection failed through the configured proxy: {type(e).__name__}"
                ) from e
            raise ConnectionError(f"Telegram connection/RPC failed: {e}") from e
        except ConnectionError as e:
            self._log_message(f"Connection error occurred: {e}", constants.LOG_LEVEL_ERROR)
            self._is_connected = False
            if self.proxy_config and "too many sign-in attempts" not in str(e).lower():
                raise ProxyError(
                    "Telegram connection failed through the configured proxy."
                ) from e
            raise
        except OSError as e:
            self._log_message(
                f"OS error during connection: {type(e).__name__}: {e}",
                constants.LOG_LEVEL_ERROR,
            )
            self._is_connected = False
            if self.proxy_config:
                raise ProxyError(
                    f"Proxy connection failed at OS level: {type(e).__name__}"
                ) from e
            raise ConnectionError(f"Network OS error: {e}") from e
        except AuthenticationError:
            self._is_connected = False; raise
        except Exception as e:
            self._log_message(f"An unexpected error occurred during connection: {type(e).__name__}: {e}", constants.LOG_LEVEL_CRITICAL)
            self._is_connected = False
            raise ConnectionError(f"Unexpected connection error: {e}") from e

    # ... (و به همین ترتیب برای سایر متدها مانند disconnect, get_me, get_dialogs و غیره،
    # تمام فراخوانی‌های logger.info, logger.error و ... را با self._log_message(..., constants.LOG_LEVEL_...) جایگزین کنید)

    async def disconnect(self):
        await self._ensure_loop()
        if self.client is not None:
            was_connected = self.client.is_connected()
            self._log_message(
                "Disconnecting from Telegram..." if was_connected else
                "Closing Telegram client/session resources...",
                constants.LOG_LEVEL_INFO if was_connected else constants.LOG_LEVEL_DEBUG,
            )
            try:
                # Telethon may hold the SQLite session open even when the network
                # connection is already down. Always call disconnect before a
                # replacement client opens the same session file.
                await self.client.disconnect()
                self._log_message("Telegram client/session closed.", constants.LOG_LEVEL_INFO)
            except Exception as e:
                self._log_message(
                    f"Error during Telegram client/session close: {type(e).__name__}: {e}",
                    constants.LOG_LEVEL_ERROR,
                )
                self._is_connected = False
                raise TelegramManagerError("Could not safely close Telegram client/session.") from e
        self._is_connected = False
        self.me_user_id = None

    def is_connected(self):
        return self._is_connected and self.client and self.client.is_connected()

    async def get_me(self):
        await self._ensure_loop()
        if not self.is_connected():
            self._log_message("Not connected when trying to get self info.", constants.LOG_LEVEL_WARN)
            raise ConnectionError("Client not connected. Call connect() first.")
        try:
            self._log_message("Fetching self user info...", constants.LOG_LEVEL_DEBUG)
            me = await self.client.get_me()
            if me: self.me_user_id = me.id
            self._log_message(f"Successfully fetched self info for user ID: {self.me_user_id}", constants.LOG_LEVEL_INFO)
            return me
        except errors.AuthKeyError:
             self._log_message("Auth key error during get_me. Session might be invalid.", constants.LOG_LEVEL_ERROR)
             await self.disconnect()
             raise AuthenticationError("Invalid session. Please restart and log in again.")
        except Exception as e:
            self._log_message(f"Error getting self info: {e}", constants.LOG_LEVEL_ERROR)
            raise TelegramManagerError(f"Could not get self info: {e}") from e
            
    async def get_me_id(self) -> int | None:
        if self.me_user_id: return self.me_user_id
        try:
            me = await self.get_me()
            return me.id if me else None
        except Exception: return None

    async def get_dialogs(self, limit=100):
        await self._ensure_loop()
        if not self.is_connected():
            self._log_message("Not connected when trying to get dialogs.", constants.LOG_LEVEL_WARN)
            raise ConnectionError("Client not connected. Call connect() first.")
        self._log_message(f"Fetching up to {limit if limit else 'all'} dialogs...", constants.LOG_LEVEL_INFO)
        dialogs_data = []
        try:
            async for dialog_telethon_obj in self.client.iter_dialogs(limit=limit):
                # ... (منطق استخراج dialog_info مانند قبل) ...
                entity = dialog_telethon_obj.entity
                chat_type = 'unknown'
                if isinstance(entity, telethon_types.User): chat_type = 'bot' if entity.bot else 'user'
                elif isinstance(entity, telethon_types.Chat): chat_type = 'group'
                elif isinstance(entity, telethon_types.Channel): chat_type = 'channel' if entity.broadcast else 'supergroup'
                has_photo = bool(hasattr(entity, 'photo') and entity.photo)
                dialog_info = {
                    'id': dialog_telethon_obj.id, 'name': dialog_telethon_obj.name,
                    'is_user': dialog_telethon_obj.is_user, 'is_group': dialog_telethon_obj.is_group,
                    'is_channel': dialog_telethon_obj.is_channel, 'unread_count': dialog_telethon_obj.unread_count,
                    'last_message_date': dialog_telethon_obj.date, 'type': chat_type,
                    'username': getattr(entity, 'username', None), 'message': dialog_telethon_obj.message,
                    'has_photo': has_photo 
                }
                dialogs_data.append(dialog_info)
            self._log_message(f"Successfully fetched {len(dialogs_data)} dialogs.", constants.LOG_LEVEL_INFO)
            return dialogs_data
        except errors.AuthKeyError:
             self._log_message("Auth key error during get_dialogs. Session might be invalid.", constants.LOG_LEVEL_ERROR)
             await self.disconnect(); raise AuthenticationError("Invalid session.")
        except Exception as e:
            self._log_message(f"Error fetching dialogs: {e}", constants.LOG_LEVEL_ERROR)
            raise TelegramManagerError(f"Could not fetch dialogs: {e}") from e

    async def download_profile_photo(self, entity_id, file_path: str, download_big: bool = False) -> str | None:
        await self._ensure_loop()
        if not self.is_connected():
            self._log_message(f"Not connected when trying to download profile photo for entity_id {entity_id}.", constants.LOG_LEVEL_WARN); return None
        self._log_message(f"Attempting to download profile photo for entity ID {entity_id} to {file_path}", constants.LOG_LEVEL_DEBUG)
        try:
            os.makedirs(os.path.dirname(file_path), exist_ok=True)
            entity = await self.client.get_entity(entity_id)
            result_path = await self.client.download_profile_photo(entity, file=file_path, download_big=download_big)
            if result_path: self._log_message(f"Successfully downloaded profile photo for {entity_id} to {result_path}", constants.LOG_LEVEL_INFO)
            else: self._log_message(f"Entity {entity_id} may have no downloadable profile photo.", constants.LOG_LEVEL_INFO)
            return result_path 
        except ValueError: self._log_message(f"Could not find entity for ID {entity_id} to download photo.", constants.LOG_LEVEL_ERROR); return None
        except errors.AuthKeyError: self._log_message(f"Auth key error during download_profile_photo for {entity_id}.", constants.LOG_LEVEL_ERROR); await self.disconnect(); return None
        except Exception as e: self._log_message(f"Error downloading profile photo for {entity_id}: {e}", constants.LOG_LEVEL_ERROR); return None

    async def get_chat_history(self, chat_id, limit=50, offset_id=0, min_id=0, max_id=0, add_offset=0, offset_date=None):
        await self._ensure_loop()
        if not self.is_connected():
            self._log_message(f"Not connected when trying to get chat history for {chat_id}.", constants.LOG_LEVEL_WARN); raise ConnectionError("Client not connected.")
        self._log_message(f"Fetching chat history for {chat_id} (L:{limit},OffID:{offset_id},MinID:{min_id})", constants.LOG_LEVEL_INFO)
        messages = []
        try:
            peer_entity = int(chat_id) if isinstance(chat_id, str) and chat_id.lstrip('-').isdigit() else chat_id
            async for message in self.client.iter_messages(entity=peer_entity, limit=limit, offset_id=offset_id, min_id=min_id, max_id=max_id, add_offset=add_offset, offset_date=offset_date):
                messages.append(message)
            self._log_message(f"Successfully fetched {len(messages)} messages for chat {chat_id}.", constants.LOG_LEVEL_INFO)
            return messages
        except (ValueError, errors.ChatIdInvalidError) as e: self._log_message(f"Invalid chat_id or entity not found: {chat_id} - {e}", constants.LOG_LEVEL_ERROR); raise TelegramManagerError(f"Invalid chat_id/entity: {e}") from e
        except errors.AuthKeyError: self._log_message(f"Auth key error during get_chat_history for {chat_id}.", constants.LOG_LEVEL_ERROR); await self.disconnect(); raise AuthenticationError("Invalid session.")
        except Exception as e: self._log_message(f"Error fetching chat history for {chat_id}: {e}", constants.LOG_LEVEL_ERROR); raise TelegramManagerError(f"Error fetching history: {e}") from e
            
    async def send_message(self, chat_id_or_username, message_text: str):
        await self._ensure_loop()
        if not self.is_connected():
            self._log_message(f"Not connected when trying to send message to {chat_id_or_username}.", constants.LOG_LEVEL_WARN); raise ConnectionError("Client not connected.")
        self._log_message(f"Attempting to send message to '{chat_id_or_username}': '{message_text[:50]}...'", constants.LOG_LEVEL_DEBUG)
        try:
            entity = await self.client.get_entity(chat_id_or_username)
            sent_message = await self.client.send_message(entity, message_text)
            self._log_message(f"Message successfully sent to '{chat_id_or_username}'. Message ID: {sent_message.id}", constants.LOG_LEVEL_INFO)
            return sent_message
        except (ValueError, errors.RPCError) as e: self._log_message(f"Error sending message to '{chat_id_or_username}': {e}", constants.LOG_LEVEL_ERROR); raise TelegramManagerError(f"Failed to send message: {e}") from e
        except Exception as e: self._log_message(f"Unexpected error sending message to '{chat_id_or_username}': {e}", constants.LOG_LEVEL_ERROR); raise TelegramManagerError(f"Unexpected send error: {e}") from e
            
    async def download_media_obj(self, media_obj_or_message, file_path: str, thumb_flag: bool = False) -> str | None:
        await self._ensure_loop()
        if not self.is_connected():
            self._log_message(f"Not connected when trying to download media to {file_path}.", constants.LOG_LEVEL_WARN); return None
        self._log_message(f"Attempting to download media to {file_path} (Thumbnail: {thumb_flag})", constants.LOG_LEVEL_DEBUG)
        try:
            os.makedirs(os.path.dirname(file_path), exist_ok=True)
            thumb_param = 's' if thumb_flag else None # 's' برای تامبنیل کوچک، یا می‌توانید انواع دیگر را هم مدیریت کنید
            downloaded_path = await self.client.download_media(media_obj_or_message, file=file_path, thumb=thumb_param)
            if downloaded_path: self._log_message(f"Successfully downloaded media/thumb to {downloaded_path}", constants.LOG_LEVEL_INFO)
            else: self._log_message(f"Media/thumb download returned no path for {file_path}.", constants.LOG_LEVEL_DEBUG)
            return downloaded_path
        except (errors.RPCError, asyncio.TimeoutError) as e: self._log_message(f"Error during media download to {file_path}: {e}", constants.LOG_LEVEL_ERROR); return None
        except Exception as e: self._log_message(f"Unexpected error downloading media to {file_path}: {e}", constants.LOG_LEVEL_ERROR); return None