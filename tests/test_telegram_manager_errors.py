import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from telethon import errors

from PyQtApp.telegram_manager import (
    AuthenticationError,
    ProxyError,
    TelegramManager,
    TelegramManagerError,
    TelegramNetworkError,
    TelegramRPCError,
)


class FakeSocksProxyError(OSError):
    pass


class FakeFloodWaitError(errors.RPCError):
    def __init__(self):
        super().__init__(None, "FLOOD_WAIT_60")


class FakePhoneNumberInvalidError(errors.RPCError):
    def __init__(self):
        super().__init__(None, "PHONE_NUMBER_INVALID")


class FakePhoneCodeExpiredError(errors.RPCError):
    def __init__(self):
        super().__init__(None, "PHONE_CODE_EXPIRED")


class FakeSessionPasswordNeededError(errors.RPCError):
    def __init__(self):
        super().__init__(None, "SESSION_PASSWORD_NEEDED")


class FakePasswordHashInvalidError(errors.RPCError):
    def __init__(self):
        super().__init__(None, "PASSWORD_HASH_INVALID")


class FakeClient:
    def __init__(self, connect_error=None, request_error=None, sign_in_error=None):
        self.connect_error = connect_error
        self.request_error = request_error
        self.sign_in_errors = [sign_in_error] if sign_in_error else []
        self.connected = False

    async def connect(self):
        if self.connect_error:
            raise self.connect_error
        self.connected = True

    def is_connected(self):
        return self.connected

    async def is_user_authorized(self):
        return False

    async def send_code_request(self, phone_number):
        if self.request_error:
            raise self.request_error

    async def sign_in(self, **kwargs):
        if self.sign_in_errors:
            raise self.sign_in_errors.pop(0)

    async def get_me(self):
        return None

    async def disconnect(self):
        self.connected = False


class TelegramManagerErrorClassificationTests(unittest.IsolatedAsyncioTestCase):
    def make_manager(self, client, proxy=True):
        proxy_config = (5, "8.8.8.8", 1080, True, None, None) if proxy else None
        with patch("PyQtApp.telegram_manager.TelegramClient", return_value=client):
            return TelegramManager(
                api_id=12345,
                api_hash="test-hash",
                phone_number="+10000000000",
                session_name="test-session",
                proxy_config=proxy_config,
                logger_callback=lambda *_: None,
            )

    async def test_explicit_socks_transport_failure_is_proxy_error(self):
        fake_socks = SimpleNamespace(ProxyError=FakeSocksProxyError)
        manager = self.make_manager(FakeClient(connect_error=FakeSocksProxyError("proxy refused")))
        with patch.dict(sys.modules, {"socks": fake_socks}):
            with self.assertRaises(ProxyError):
                await manager.connect()

    async def test_generic_os_error_with_proxy_is_not_proxy_error(self):
        manager = self.make_manager(FakeClient(connect_error=OSError("network down")))
        with self.assertRaises(TelegramNetworkError):
            await manager.connect()

    async def test_direct_transport_failure_is_network_error(self):
        manager = self.make_manager(FakeClient(connect_error=OSError("network down")), proxy=False)
        with self.assertRaises(TelegramNetworkError):
            await manager.connect()

    async def test_rpc_rate_limit_during_send_code_is_not_proxy_error(self):
        manager = self.make_manager(FakeClient(request_error=FakeFloodWaitError()))
        with self.assertRaises(TelegramRPCError) as caught:
            await manager.connect()
        self.assertNotIsInstance(caught.exception, ProxyError)

    async def test_invalid_phone_rpc_during_send_code_is_authentication_error(self):
        with patch.object(errors, "PhoneNumberInvalidError", FakePhoneNumberInvalidError, create=True):
            manager = self.make_manager(
                FakeClient(request_error=FakePhoneNumberInvalidError())
            )
            with self.assertRaises(AuthenticationError):
                await manager.connect()

    async def test_expired_phone_code_rpc_is_authentication_error(self):
        async def provide_code():
            return "12345"

        with patch.object(errors, "PhoneCodeExpiredError", FakePhoneCodeExpiredError, create=True):
            manager = self.make_manager(
                FakeClient(sign_in_error=FakePhoneCodeExpiredError())
            )
            with self.assertRaises(AuthenticationError):
                await manager.connect(phone_code_callback=provide_code)

    async def test_invalid_two_factor_password_is_authentication_error(self):
        async def provide_code():
            return "12345"

        async def provide_password():
            return "incorrect-password"

        client = FakeClient(
            sign_in_error=FakeSessionPasswordNeededError()
        )
        client.sign_in_errors.append(FakePasswordHashInvalidError())
        with patch.object(errors, "SessionPasswordNeededError", FakeSessionPasswordNeededError, create=True):
            with patch.object(errors, "PasswordHashInvalidError", FakePasswordHashInvalidError, create=True):
                manager = self.make_manager(client)
                with self.assertRaises(AuthenticationError):
                    await manager.connect(
                        phone_code_callback=provide_code,
                        password_callback=provide_password,
                    )

    async def test_missing_auth_callback_is_authentication_error(self):
        manager = self.make_manager(FakeClient())
        with self.assertRaises(AuthenticationError) as caught:
            await manager.connect()
        self.assertNotIsInstance(caught.exception, ProxyError)

    async def test_credential_callback_exceptions_do_not_echo_submitted_secrets(self):
        async def provide_code():
            raise RuntimeError("private-phone-code-12345")

        manager = self.make_manager(FakeClient())
        with self.assertRaises(AuthenticationError) as caught:
            await manager.connect(phone_code_callback=provide_code)
        self.assertNotIn("private-phone-code-12345", str(caught.exception))

    async def test_unexpected_transport_setup_error_is_not_proxy_error(self):
        manager = self.make_manager(FakeClient(connect_error=RuntimeError("unexpected")))
        with self.assertRaises(TelegramManagerError) as caught:
            await manager.connect()
        self.assertNotIsInstance(caught.exception, ProxyError)


if __name__ == "__main__":
    unittest.main()
