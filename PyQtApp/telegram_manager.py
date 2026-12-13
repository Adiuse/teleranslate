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
from .log_sanitizer import sanitize_log_message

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

class TelegramNetworkError(TelegramManagerError):
    """A network failure not proven to be caused by the configured proxy."""
    pass

class TelegramRPCError(TelegramManagerError):
    """A Telegram RPC/server-side failure, including rate limits and FloodWait."""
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
            f"Initializing Telegram client; API_ID configured; phone/session redacted; "
            f"proxy={proxy_summary}.",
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
        safe_message = sanitize_log_message(message)
        if self._logger_callback:
            self._logger_callback(f"{self.log_prefix} {safe_message}", level)
        else:
            print(f"[{level}] {self.log_prefix} {safe_message} (logger_callback not set)")

    @staticmethod
    def _contains_socks_proxy_error(error: BaseException) -> bool:
        try:
            import socks
            proxy_error_type = socks.ProxyError
        except (ImportError, AttributeError):
            return False
        pending, visited = [error], set()
        while pending:
            current = pending.pop()
            if not isinstance(current, BaseException) or id(current) in visited:
                continue
            visited.add(id(current))
            if isinstance(current, proxy_error_type):
                return True
            for nested in (getattr(current, "__cause__", None), getattr(current, "__context__", None)):
                if isinstance(nested, BaseException):
                    pending.append(nested)
            pending.extend(arg for arg in getattr(current, "args", ()) if isinstance(arg, BaseException))
        return False

    @staticmethod
    def _is_transport_error(error: BaseException) -> bool:
        return isinstance(error, (OSError, ConnectionError, asyncio.TimeoutError))

    @staticmethod
    def _is_authentication_rpc_error(error: BaseException) -> bool:
        """Recognize common Telegram login/session RPC failures separately from rate limits."""
        error_names = (
            "PhoneNumberInvalidError",
            "PhoneNumberBannedError",
            "PhoneCodeInvalidError",
            "PhoneCodeExpiredError",
            "PhoneNumberUnoccupiedError",
            "PasswordHashInvalidError",
            "SessionExpiredError",
            "SessionRevokedError",
        )
        error_types = []
        for name in error_names:
            error_type = getattr(errors, name, None)
            if isinstance(error_type, type):
                error_types.append(error_type)
        return bool(error_types) and isinstance(error, tuple(error_types))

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
            self._log_message("Session file exists; client may have connected before.", constants.LOG_LEVEL_INFO)
            return True
        else:
            self._log_message("Session file not found; full authentication may be required.", constants.LOG_LEVEL_INFO)
            return False

    async def connect(self, phone_code_callback=None, password_callback=None):
        await self._ensure_loop()
        self._log_message("Attempting to connect to Telegram...", constants.LOG_LEVEL_INFO)
        if self.client is None:
            raise TelegramManagerError("TelegramClient not initialized.")

        # Isolate transport establishment: later RPC/auth errors must never be
        # misclassified as evidence that the configured proxy is broken.
        if not self.client.is_connected():
            try:
                await self.client.connect()
            except asyncio.CancelledError:
                raise
            except (errors.AuthKeyError, errors.AuthKeyUnregisteredError) as error:
                self._is_connected = False
                raise AuthenticationError(
                    f"Invalid session or auth key ({type(error).__name__}). Please re-authenticate."
                ) from error
            except errors.RPCError as error:
                self._is_connected = False
                if self._is_authentication_rpc_error(error):
                    raise AuthenticationError(
                        f"Telegram authentication failed: {type(error).__name__}"
                    ) from error
                raise TelegramRPCError(
                    f"Telegram RPC error during transport setup: {type(error).__name__}: {error}"
                ) from error
            except Exception as error:
                self._is_connected = False
                if self.proxy_config and self._contains_socks_proxy_error(error):
                    raise ProxyError(f"PySocks proxy transport failed: {type(error).__name__}: {error}") from error
                if self._is_transport_error(error):
                    # An OS/network error alone does not prove the proxy is faulty.
                    raise TelegramNetworkError(f"Telegram network connection failed: {type(error).__name__}: {error}") from error
                raise TelegramManagerError(f"Telegram transport setup failed: {type(error).__name__}: {error}") from error

        try:
            if not await self.client.is_user_authorized():
                await self.client.send_code_request(self.phone_number)
                if phone_code_callback is None:
                    raise AuthenticationError("phone_code_callback is required for login.")
                try:
                    phone_code = await phone_code_callback()
                except asyncio.CancelledError:
                    raise
                except Exception as error:
                    raise AuthenticationError(
                        f"Failed to get phone code from user: {type(error).__name__}"
                    ) from error
                if not phone_code:
                    raise AuthenticationError("Phone code not provided by user.")
                try:
                    await self.client.sign_in(phone=self.phone_number, code=phone_code)
                except errors.SessionPasswordNeededError:
                    if password_callback is None:
                        raise AuthenticationError("password_callback is required for 2FA.")
                    try:
                        password = await password_callback()
                    except asyncio.CancelledError:
                        raise
                    except Exception as error:
                        raise AuthenticationError(
                            f"Failed to get 2FA password from user: {type(error).__name__}"
                        ) from error
                    if not password:
                        raise AuthenticationError("Password not provided by user.")
                    await self.client.sign_in(password=password)
                except (errors.PhoneCodeInvalidError, errors.PhoneNumberUnoccupiedError) as error:
                    raise AuthenticationError(f"Telegram authentication failed: {type(error).__name__}") from error

            me = await self.client.get_me()
            if me:
                self.me_user_id = me.id
            self._is_connected = bool(self.client.is_connected())
            self._log_message("Successfully connected and authenticated to Telegram.", constants.LOG_LEVEL_SUCCESS)
            return True
        except asyncio.CancelledError:
            raise
        except AuthenticationError:
            self._is_connected = bool(self.client.is_connected())
            raise
        except (errors.AuthKeyError, errors.AuthKeyUnregisteredError) as error:
            self._is_connected = False
            try:
                await self.disconnect()
            except Exception as close_error:
                self._log_message(f"Could not close invalid session: {type(close_error).__name__}: {close_error}", constants.LOG_LEVEL_WARN)
            raise AuthenticationError(f"Invalid session or auth key ({type(error).__name__}). Please re-authenticate.") from error
        except errors.RPCError as error:
            self._is_connected = bool(self.client.is_connected())
            if self._is_authentication_rpc_error(error):
                raise AuthenticationError(
                    f"Telegram authentication failed: {type(error).__name__}"
                ) from error
            raise TelegramRPCError(
                f"Telegram RPC request failed: {type(error).__name__}: {error}"
            ) from error
        except Exception as error:
            self._is_connected = bool(self.client.is_connected())
            if self.proxy_config and self._contains_socks_proxy_error(error):
                raise ProxyError(f"PySocks reported a proxy transport failure: {type(error).__name__}: {error}") from error
            if self._is_transport_error(error):
                raise TelegramNetworkError(f"Telegram network failure after transport setup: {type(error).__name__}: {error}") from error
            raise TelegramManagerError(f"Telegram operation failed: {type(error).__name__}: {error}") from error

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
            self._log_message("Successfully fetched Telegram self information.", constants.LOG_LEVEL_INFO)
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
            self._log_message("Not connected when trying to download Telegram profile photo.", constants.LOG_LEVEL_WARN); return None
        self._log_message("Attempting to download Telegram profile photo.", constants.LOG_LEVEL_DEBUG)
        try:
            os.makedirs(os.path.dirname(file_path), exist_ok=True)
            entity = await self.client.get_entity(entity_id)
            result_path = await self.client.download_profile_photo(entity, file=file_path, download_big=download_big)
            if result_path: self._log_message("Successfully downloaded Telegram profile photo.", constants.LOG_LEVEL_INFO)
            else: self._log_message("Telegram entity may have no downloadable profile photo.", constants.LOG_LEVEL_INFO)
            return result_path 
        except ValueError: self._log_message("Could not find Telegram entity to download profile photo.", constants.LOG_LEVEL_ERROR); return None
        except errors.AuthKeyError: self._log_message("Auth key error during profile photo download.", constants.LOG_LEVEL_ERROR); await self.disconnect(); return None
        except Exception as e: self._log_message(f"Error downloading Telegram profile photo: {type(e).__name__}.", constants.LOG_LEVEL_ERROR); return None

    async def get_chat_history(self, chat_id, limit=50, offset_id=0, min_id=0, max_id=0, add_offset=0, offset_date=None):
        await self._ensure_loop()
        if not self.is_connected():
            self._log_message("Not connected when trying to get chat history.", constants.LOG_LEVEL_WARN); raise ConnectionError("Client not connected.")
        self._log_message(
            f"Fetching chat history (limit={limit}, offset_id={offset_id}, min_id={min_id}).",
            constants.LOG_LEVEL_INFO,
        )
        messages = []
        try:
            peer_entity = int(chat_id) if isinstance(chat_id, str) and chat_id.lstrip('-').isdigit() else chat_id
            async for message in self.client.iter_messages(entity=peer_entity, limit=limit, offset_id=offset_id, min_id=min_id, max_id=max_id, add_offset=add_offset, offset_date=offset_date):
                messages.append(message)
            self._log_message(f"Successfully fetched {len(messages)} Telegram messages.", constants.LOG_LEVEL_INFO)
            return messages
        except (ValueError, errors.ChatIdInvalidError) as e: self._log_message(f"Invalid Telegram chat/entity reference: {type(e).__name__}.", constants.LOG_LEVEL_ERROR); raise TelegramManagerError("Invalid chat_id/entity.") from e
        except errors.AuthKeyError: self._log_message("Auth key error during chat history retrieval.", constants.LOG_LEVEL_ERROR); await self.disconnect(); raise AuthenticationError("Invalid session.")
        except Exception as e: self._log_message(f"Error fetching Telegram chat history: {type(e).__name__}.", constants.LOG_LEVEL_ERROR); raise TelegramManagerError("Error fetching Telegram history.") from e
            
    async def send_message(self, chat_id_or_username, message_text: str):
        await self._ensure_loop()
        if not self.is_connected():
            self._log_message("Not connected when trying to send a Telegram message.", constants.LOG_LEVEL_WARN); raise ConnectionError("Client not connected.")
        self._log_message(
            f"Attempting to send Telegram message; destination redacted; payload_length={len(message_text)}.",
            constants.LOG_LEVEL_DEBUG,
        )
        try:
            entity = await self.client.get_entity(chat_id_or_username)
            sent_message = await self.client.send_message(entity, message_text)
            self._log_message("Telegram message sent successfully; destination and message ID redacted.", constants.LOG_LEVEL_INFO)
            return sent_message
        except (ValueError, errors.RPCError) as e: self._log_message(f"Error sending Telegram message: {type(e).__name__}.", constants.LOG_LEVEL_ERROR); raise TelegramManagerError("Failed to send Telegram message.") from e
        except Exception as e: self._log_message(f"Unexpected Telegram send error: {type(e).__name__}.", constants.LOG_LEVEL_ERROR); raise TelegramManagerError("Unexpected Telegram send error.") from e
            
    async def download_media_obj(self, media_obj_or_message, file_path: str, thumb_flag: bool = False) -> str | None:
        await self._ensure_loop()
        if not self.is_connected():
            self._log_message("Not connected when trying to download Telegram media.", constants.LOG_LEVEL_WARN); return None
        self._log_message(
            f"Attempting Telegram media download (thumbnail={bool(thumb_flag)}).",
            constants.LOG_LEVEL_DEBUG,
        )
        try:
            os.makedirs(os.path.dirname(file_path), exist_ok=True)
            thumb_param = 's' if thumb_flag else None # 's' برای تامبنیل کوچک، یا می‌توانید انواع دیگر را هم مدیریت کنید
            downloaded_path = await self.client.download_media(media_obj_or_message, file=file_path, thumb=thumb_param)
            if downloaded_path: self._log_message("Successfully downloaded Telegram media/thumbnail; path redacted.", constants.LOG_LEVEL_INFO)
            else: self._log_message("Telegram media/thumbnail download returned no path.", constants.LOG_LEVEL_DEBUG)
            return downloaded_path
        except (errors.RPCError, asyncio.TimeoutError) as e: self._log_message(f"Error during Telegram media download: {type(e).__name__}.", constants.LOG_LEVEL_ERROR); return None
        except Exception as e: self._log_message(f"Unexpected Telegram media download error: {type(e).__name__}.", constants.LOG_LEVEL_ERROR); return None