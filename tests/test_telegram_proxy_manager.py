import socket
import sys
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from PyQtApp.telegram_proxy_manager import (
    default_proxy_sources,
    parse_proxy_source,
    proxy_endpoint_key,
    sanitize_proxy_pool,
    validate_proxy_sources,
    ProxyEndpointError,
    build_telethon_proxy_config,
    resolve_proxy_host,
    _fetch_source,
    ProxyOperationThread,
)


class TelegramProxyParsingTests(unittest.TestCase):
    def test_default_sources_are_valid_and_use_raw_github(self):
        valid, message, sources = validate_proxy_sources(default_proxy_sources())
        self.assertTrue(valid, message)
        self.assertEqual(len(sources), 2)
        self.assertTrue(all(source["protocol"] == "socks5" for source in sources))

    def test_rejects_non_github_or_insecure_source_urls(self):
        invalid_sources = [
            {"name": "http", "protocol": "socks5", "url": "http://raw.githubusercontent.com/a/b/main/p.txt"},
            {"name": "external", "protocol": "socks5", "url": "https://example.com/proxies.txt"},
            {"name": "credentials", "protocol": "socks5", "url": "https://user:pass@raw.githubusercontent.com/a/b/main/p.txt"},
        ]
        for source in invalid_sources:
            valid, _, _ = validate_proxy_sources([source])
            self.assertFalse(valid)

    def test_rejects_malformed_url_port_without_raising(self):
        source = {
            "name": "bad-port",
            "protocol": "socks5",
            "url": "https://raw.githubusercontent.com:99999/a/b/main/proxies.txt",
            "enabled": True,
        }
        valid, _, _ = validate_proxy_sources([source])
        self.assertFalse(valid)

    def test_rejects_duplicate_source_names_and_urls(self):
        source = default_proxy_sources()[0]
        duplicate_name = dict(source, url="https://raw.githubusercontent.com/other/repo/main/proxies.txt")
        duplicate_url = dict(source, name="another-name")
        self.assertFalse(validate_proxy_sources([source, duplicate_name])[0])
        self.assertFalse(validate_proxy_sources([source, duplicate_url])[0])

    def test_parses_host_port_and_socks5_url_and_deduplicates(self):
        source = {
            "name": "unit-test",
            "protocol": "socks5",
            "url": "https://raw.githubusercontent.com/test/test/main/proxies.txt",
            "enabled": True,
        }
        text = """
# public proxy list
8.8.8.8:1080
socks5://8.8.8.8:1080
example.org:9050
bad-host:99999
socks4://wrong-scheme:1080
user:pass@host.example:1080
"""
        proxies, rejected, records_read = parse_proxy_source(text, source)
        self.assertEqual(len(proxies), 2)
        self.assertGreaterEqual(rejected, 3)
        self.assertEqual(records_read, 6)
        self.assertEqual(
            {proxy_endpoint_key(item) for item in proxies},
            {
                ("socks5", "8.8.8.8", 1080),
                ("socks5", "example.org", 9050),
            },
        )

    def test_parses_bracketed_ipv6(self):
        source = {"name": "ipv6", "protocol": "socks5"}
        proxies, rejected, records_read = parse_proxy_source("[2606:4700:4700::1111]:1080", source)
        self.assertEqual(rejected, 0)
        self.assertEqual(records_read, 1)
        self.assertEqual(len(proxies), 1)
        self.assertEqual(proxies[0]["host"], "2606:4700:4700::1111")

    def test_pool_sanitizer_removes_private_invalid_and_duplicate_entries(self):
        pool = [
            {"protocol": "socks5", "host": "8.8.8.8", "port": 1080, "source": "a"},
            {"protocol": "socks5", "host": "8.8.8.8", "port": 1080, "source": "b"},
            {"protocol": "socks5", "host": "127.0.0.1", "port": 1080, "source": "a"},
            {"protocol": "mtproto", "host": "8.8.4.4", "port": 443, "source": "a"},
            {"protocol": "socks5", "host": "8.8.4.4", "port": 70000, "source": "a"},
        ]
        sanitized = sanitize_proxy_pool(pool)
        self.assertEqual(len(sanitized), 1)
        self.assertEqual(sanitized[0]["host"], "8.8.8.8")

    def test_private_and_loopback_ip_literals_are_rejected(self):
        source = {"name": "private", "protocol": "socks5"}
        proxies, rejected, records_read = parse_proxy_source(
            "127.0.0.1:1080\n10.0.0.1:1080\n192.168.1.1:1080",
            source,
        )
        self.assertEqual(proxies, [])
        self.assertEqual(rejected, 3)
        self.assertEqual(records_read, 3)

    def test_dns_hostname_is_resolved_and_returned_as_literal_ip(self):
        result = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 1080))]
        with patch("PyQtApp.telegram_proxy_manager.socket.getaddrinfo", return_value=result):
            self.assertEqual(resolve_proxy_host("proxy.example", 1080), "8.8.8.8")

    def test_mixed_public_and_private_dns_answers_are_rejected(self):
        result = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 1080)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 1080)),
        ]
        with patch("PyQtApp.telegram_proxy_manager.socket.getaddrinfo", return_value=result):
            with self.assertRaises(ProxyEndpointError):
                resolve_proxy_host("proxy.example", 1080)

    def test_manual_private_ip_literal_is_allowed_but_private_dns_is_not(self):
        self.assertEqual(resolve_proxy_host("127.0.0.1", 1080, allow_private_ip_literal=True), "127.0.0.1")
        result = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.10", 1080))]
        with patch("PyQtApp.telegram_proxy_manager.socket.getaddrinfo", return_value=result):
            with self.assertRaises(ProxyEndpointError):
                resolve_proxy_host("local-proxy.example", 1080, allow_private_ip_literal=True)

    def test_telethon_proxy_tuple_contains_pinned_ip_not_hostname(self):
        result = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.1.1.1", 1080))]
        fake_socks = SimpleNamespace(SOCKS5=5, SOCKS4=4, HTTP=3)
        with patch.dict(sys.modules, {"socks": fake_socks}):
            with patch("PyQtApp.telegram_proxy_manager.socket.getaddrinfo", return_value=result):
                proxy = build_telethon_proxy_config("socks5", "proxy.example", 1080)
        self.assertEqual(proxy[1], "1.1.1.1")
        self.assertNotEqual(proxy[1], "proxy.example")

    def test_empty_source_is_not_treated_as_successful_refresh(self):
        source = {
            "name": "unit-test",
            "protocol": "socks5",
            "url": "https://raw.githubusercontent.com/test/test/main/proxies.txt",
            "enabled": True,
        }

        class EmptyResponse:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, size=-1): return b""

        class FakeOpener:
            def open(self, request, timeout): return EmptyResponse()

        with patch("PyQtApp.telegram_proxy_manager.urllib.request.build_opener", return_value=FakeOpener()):
            result = _fetch_source(source)

        self.assertEqual(result[1], [])
        self.assertEqual(result[2], 0)
        self.assertEqual(result[3], 0)
        self.assertIn("no proxy records", result[4])

    def test_source_with_only_invalid_records_is_not_treated_as_successful_refresh(self):
        source = {
            "name": "unit-test",
            "protocol": "socks5",
            "url": "https://raw.githubusercontent.com/test/test/main/proxies.txt",
            "enabled": True,
        }

        class InvalidResponse:
            def __init__(self): self.sent = False
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, size=-1):
                if self.sent: return b""
                self.sent = True
                return b"not-a-proxy\n"

        class FakeOpener:
            def open(self, request, timeout): return InvalidResponse()

        with patch("PyQtApp.telegram_proxy_manager.urllib.request.build_opener", return_value=FakeOpener()):
            result = _fetch_source(source)

        self.assertEqual(result[1], [])
        self.assertEqual(result[2], 1)
        self.assertEqual(result[3], 1)
        self.assertIn("no valid proxy endpoints", result[4])

    def test_source_read_stops_cooperatively_when_cancelled(self):
        source = {
            "name": "unit-test",
            "protocol": "socks5",
            "url": "https://raw.githubusercontent.com/test/test/main/proxies.txt",
            "enabled": True,
        }
        cancel_event = threading.Event()

        class CancellingResponse:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, size=-1):
                cancel_event.set()
                return b"8.8.8.8:1080\n"

        class FakeOpener:
            def open(self, request, timeout): return CancellingResponse()

        with patch("PyQtApp.telegram_proxy_manager.urllib.request.build_opener", return_value=FakeOpener()):
            result = _fetch_source(source, cancel_event)

        self.assertEqual(result[1], [])
        self.assertEqual(result[4], "cancelled")

    def test_scan_uses_at_most_16_workers_and_reports_active_count(self):
        lock = threading.Lock()
        active = 0
        peak_active = 0

        def fake_probe(endpoint, api_id, api_hash, cancel_event):
            nonlocal active, peak_active
            with lock:
                active += 1
                peak_active = max(peak_active, active)
            try:
                time.sleep(0.02)
                return False, "simulated unavailable proxy"
            finally:
                with lock:
                    active -= 1

        candidates = [
            {"protocol": "socks5", "host": f"8.8.8.{index}", "port": 1080}
            for index in range(1, 33)
        ]
        worker = ProxyOperationThread(
            "scan",
            proxies=candidates,
            api_id=12345,
            api_hash="test-api-hash",
        )
        progress = []
        worker.scan_progress.connect(
            lambda completed, total, active_count: progress.append(active_count)
        )

        with patch("PyQtApp.telegram_proxy_manager.probe_telegram_proxy", side_effect=fake_probe):
            worker._run_scan()

        self.assertEqual(peak_active, 16)
        self.assertTrue(progress)
        self.assertTrue(all(0 <= count <= 16 for count in progress))
        self.assertEqual(progress[-1], 0)

    def test_scan_executor_is_shutdown_if_task_submission_fails(self):
        class BrokenExecutor:
            def __init__(self, **kwargs):
                self.shutdown_called = False
            def submit(self, *args, **kwargs):
                raise RuntimeError("simulated submit failure")
            def shutdown(self, wait=True, cancel_futures=False):
                self.shutdown_called = True

        created = []

        def build_executor(**kwargs):
            executor = BrokenExecutor(**kwargs)
            created.append(executor)
            return executor

        worker = ProxyOperationThread(
            "scan",
            proxies=[{"protocol": "socks5", "host": "8.8.8.8", "port": 1080}],
            api_id=12345,
            api_hash="test-api-hash",
        )
        completed = []
        worker.scan_completed.connect(lambda *args: completed.append(args))
        with patch(
            "PyQtApp.telegram_proxy_manager.concurrent.futures.ThreadPoolExecutor",
            side_effect=build_executor,
        ):
            worker.run()

        self.assertTrue(created[0].shutdown_called)
        self.assertEqual(len(completed), 1)
        self.assertIsNone(completed[0][0])

    def test_invalid_host_and_empty_lines_are_ignored(self):
        source = {"name": "invalid", "protocol": "socks5"}
        proxies, rejected, records_read = parse_proxy_source(
            "\n# comment\nnot a proxy\nbad host:1080\nhost.example:0\n",
            source,
        )
        self.assertEqual(proxies, [])
        self.assertEqual(records_read, 3)
        self.assertGreaterEqual(rejected, 2)


if __name__ == "__main__":
    unittest.main()
