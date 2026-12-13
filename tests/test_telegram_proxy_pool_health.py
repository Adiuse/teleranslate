import asyncio
import threading
import unittest

from PyQt6.QtCore import QCoreApplication

from PyQtApp.telegram_proxy_manager import (
    TelegramProxyManager,
    _wait_for_probe_operation,
    merge_proxy_pools_fairly,
)


class FakeProxyConfig:
    def __init__(self):
        self.active = None
        self.pool = []
        self.failures = 0
        self.last_check = ""
        self.last_fetch = ""
        self.sources = [
            {"name": "primary", "url": "https://raw.githubusercontent.com/a/b/main/p.txt", "protocol": "socks5", "enabled": True},
            {"name": "backup", "url": "https://raw.githubusercontent.com/c/d/main/p.txt", "protocol": "socks5", "enabled": True},
        ]
        self.stats = []
        self.save_count = 0

    def get_telegram_proxy_active(self): return self.active
    def get_telegram_proxy_pool(self): return self.pool
    def get_telegram_proxy_failures(self): return self.failures
    def get_telegram_proxy_last_health_check(self): return self.last_check
    def get_telegram_proxy_last_fetch(self): return self.last_fetch
    def get_telegram_proxy_source_stats(self): return self.stats
    def get_telegram_proxy_sources(self): return self.sources
    def set_telegram_proxy_active(self, value): self.active = value
    def set_telegram_proxy_pool(self, value): self.pool = value
    def set_telegram_proxy_failures(self, value): self.failures = value
    def set_telegram_proxy_last_health_check(self, value): self.last_check = value
    def set_telegram_proxy_last_fetch(self, value): self.last_fetch = value
    def set_telegram_proxy_source_stats(self, value): self.stats = value
    def set_telegram_proxy_sources(self, value): self.sources = value
    def save_all_settings(self): self.save_count += 1


def endpoint(host, source):
    return {"protocol": "socks5", "host": host, "port": 1080, "source": source}


class ProxyPoolFairMergeTests(unittest.TestCase):
    def test_round_robin_prevents_primary_source_from_starving_backup(self):
        primary = [endpoint(f"8.8.8.{i}", "primary") for i in range(1, 7)]
        backup = [endpoint(f"1.1.1.{i}", "backup") for i in range(1, 4)]
        merged = merge_proxy_pools_fairly(
            [],
            {"primary": primary, "backup": backup},
            {"primary", "backup"},
            [
                {"name": "primary", "enabled": True},
                {"name": "backup", "enabled": True},
            ],
            max_size=5,
        )
        self.assertEqual(
            [item["source"] for item in merged],
            ["primary", "backup", "primary", "backup", "primary"],
        )

    def test_successful_source_replaces_its_old_entries_failed_source_keeps_stale(self):
        old = [
            endpoint("8.8.8.8", "primary"),
            endpoint("1.1.1.1", "backup"),
            endpoint("9.9.9.9", "removed"),
        ]
        merged = merge_proxy_pools_fairly(
            old,
            {"primary": [endpoint("8.8.4.4", "primary")]},
            {"primary"},
            [
                {"name": "primary", "enabled": True},
                {"name": "backup", "enabled": True},
            ],
            max_size=10,
        )
        keys = {(item["host"], item["source"]) for item in merged}
        self.assertIn(("8.8.4.4", "primary"), keys)
        self.assertNotIn(("8.8.8.8", "primary"), keys)
        self.assertIn(("1.1.1.1", "backup"), keys)
        self.assertNotIn(("9.9.9.9", "removed"), keys)


class ProxyHealthGenerationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def make_manager(self):
        config = FakeProxyConfig()
        manager = TelegramProxyManager(config)
        manager._active_proxy = endpoint("8.8.8.8", "primary")
        manager._health_generation = 7
        manager._consecutive_failures = 1
        manager._health_timer.start()
        return manager, config

    def test_stale_generation_cannot_change_current_failure_counter(self):
        manager, config = self.make_manager()
        manager._handle_probe_completed({
            "healthy": False,
            "detail": "old result",
            "endpoint": dict(manager._active_proxy),
            "generation": 6,
        })
        self.assertEqual(manager._consecutive_failures, 1)
        self.assertEqual(config.failures, 0)
        self.assertEqual(config.last_check, "")

    def test_result_for_previous_proxy_is_ignored(self):
        manager, config = self.make_manager()
        manager._handle_probe_completed({
            "healthy": False,
            "detail": "old endpoint",
            "endpoint": endpoint("1.1.1.1", "backup"),
            "generation": 7,
        })
        self.assertEqual(manager._consecutive_failures, 1)
        self.assertEqual(config.last_check, "")

    def test_restarting_health_monitor_cancels_old_probe_and_resets_failure_window(self):
        manager, config = self.make_manager()

        class RunningProbe:
            mode = "probe"
            cancelled = False
            def isRunning(self): return True
            def cancel(self): self.cancelled = True

        probe = RunningProbe()
        manager._thread = probe
        manager._consecutive_failures = 2
        config.failures = 2
        generation = manager._health_generation

        manager.start_health_monitor(12345, "test-api-hash")

        self.assertTrue(probe.cancelled)
        self.assertEqual(manager._health_generation, generation + 1)
        self.assertTrue(manager._health_timer.isActive())
        self.assertEqual(manager._consecutive_failures, 0)
        self.assertEqual(config.failures, 0)
        manager.stop_health_monitor()

    def test_stopping_health_monitor_cancels_running_probe_and_invalidates_generation(self):
        manager, config = self.make_manager()

        class RunningProbe:
            mode = "probe"
            cancelled = False
            def isRunning(self): return True
            def cancel(self): self.cancelled = True

        probe = RunningProbe()
        manager._thread = probe
        generation = manager._health_generation
        manager.stop_health_monitor()
        self.assertTrue(probe.cancelled)
        self.assertEqual(manager._health_generation, generation + 1)
        self.assertFalse(manager._health_timer.isActive())

    def test_successful_health_check_resets_consecutive_failures(self):
        manager, config = self.make_manager()
        manager._handle_probe_completed({
            "healthy": True,
            "detail": "Telegram DC reachable",
            "endpoint": dict(manager._active_proxy),
            "generation": 7,
        })
        self.assertEqual(manager._consecutive_failures, 0)
        self.assertEqual(config.failures, 0)
        self.assertTrue(config.last_check)
        self.assertGreater(config.save_count, 0)

    def test_third_consecutive_failure_clears_active_proxy_and_requests_failover(self):
        manager, config = self.make_manager()
        manager._consecutive_failures = 2
        config.failures = 2
        requested = []
        manager.failover_requested.connect(requested.append)
        failed_endpoint = dict(manager._active_proxy)
        manager._handle_probe_completed({
            "healthy": False,
            "detail": "Telegram DC unreachable",
            "endpoint": failed_endpoint,
            "generation": 7,
        })
        self.assertEqual(manager._consecutive_failures, 0)
        self.assertIsNone(manager._active_proxy)
        self.assertIsNone(config.active)
        self.assertEqual(config.failures, 0)
        self.assertFalse(manager._health_timer.isActive())
        self.assertEqual(requested, [failed_endpoint])

    def test_health_check_due_is_deferred_while_another_operation_owns_thread(self):
        manager, _ = self.make_manager()

        class BusyOperation:
            mode = "fetch"
            def isRunning(self): return True

        manager._thread = BusyOperation()
        # A health probe requires the same credentials that
        # start_health_monitor() stores in production.
        manager._api_id = 12345
        manager._api_hash = "test-api-hash"
        manager._start_health_probe()
        self.assertTrue(manager._health_probe_due)

    def test_legacy_flat_fetch_payload_updates_its_source_pool(self):
        manager, config = self.make_manager()
        new_proxy = endpoint("8.8.4.4", "primary")

        manager._handle_fetch_completed({
            "proxies": [new_proxy],
            "stats": [],
            "fetched_at": "2026-12-13T00:00:00+00:00",
            "cancelled": False,
            "error": "",
        })

        self.assertIn(new_proxy, manager._pool)
        self.assertEqual(config.pool, manager._pool)

    def test_cancelled_partial_fetch_preserves_unvisited_source_pool_and_stats(self):
        manager, config = self.make_manager()
        old_backup = endpoint("1.1.1.1", "backup")
        new_primary = endpoint("8.8.4.4", "primary")
        manager._pool = [old_backup]
        config.pool = [old_backup]
        config.last_fetch = "previous-fetch"
        config.stats = [{
            "name": "backup",
            "records_read": 10,
            "valid": 5,
            "rejected": 5,
            "last_success_at": "previous-success",
        }]

        manager._handle_fetch_completed({
            "proxies": [new_primary],
            "proxies_by_source": {"primary": [new_primary]},
            "stats": [{
                "name": "primary",
                "url": "https://raw.githubusercontent.com/a/b/main/proxies.txt",
                "records_read": 1,
                "valid": 1,
                "rejected": 0,
                "duplicates": 0,
                "error": "",
            }],
            "fetched_at": "partial-fetch",
            "cancelled": True,
            "error": "",
        })

        self.assertIn(new_primary, manager._pool)
        self.assertIn(old_backup, manager._pool)
        backup_stats = next(item for item in config.stats if item["name"] == "backup")
        self.assertEqual(backup_stats["last_success_at"], "previous-success")
        self.assertEqual(config.last_fetch, "previous-fetch")

    def test_global_fetch_failure_is_reported_and_keeps_existing_pool(self):
        manager, config = self.make_manager()
        old_proxy = endpoint("1.1.1.1", "backup")
        manager._pool = [old_proxy]
        config.pool = [old_proxy]
        statuses = []
        log_records = []
        manager.status_changed.connect(statuses.append)
        manager.logger_callback = lambda message, level: log_records.append((message, level))

        untrusted_partial = endpoint("8.8.4.4", "primary")
        manager._handle_fetch_completed({
            "proxies": [untrusted_partial],
            "proxies_by_source": {"primary": [untrusted_partial]},
            "stats": [],
            "fetched_at": "",
            "cancelled": False,
            "error": "ConnectionError: upstream unavailable",
        })

        self.assertEqual(manager._pool, [old_proxy])
        self.assertNotIn(untrusted_partial, manager._pool)
        self.assertEqual(config.pool, [old_proxy])
        self.assertIn("واکشی منابع ناموفق بود", statuses[-1])
        self.assertEqual(log_records[-1][1], "ERROR")

    def test_current_failure_is_persisted(self):
        manager, config = self.make_manager()
        manager._handle_probe_completed({
            "healthy": False,
            "detail": "Telegram DC unreachable",
            "endpoint": dict(manager._active_proxy),
            "generation": 7,
        })
        self.assertEqual(manager._consecutive_failures, 2)
        self.assertEqual(config.failures, 2)
        self.assertTrue(config.last_check)
        self.assertGreater(config.save_count, 0)


class ProxyProbeCancellationTests(unittest.IsolatedAsyncioTestCase):
    async def test_cancel_event_interrupts_an_inflight_async_probe_step(self):
        cancel_event = threading.Event()

        async def slow_operation():
            await asyncio.sleep(5)
            return "finished"

        task = asyncio.create_task(
            _wait_for_probe_operation(slow_operation(), 10, cancel_event)
        )
        await asyncio.sleep(0.05)
        cancel_event.set()
        with self.assertRaises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=0.5)


if __name__ == "__main__":
    unittest.main()
