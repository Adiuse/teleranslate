"""Automatic SOCKS proxy discovery and Telegram connectivity checks.

The manager never opens the application's persistent Telethon session from
probe workers. Every probe uses an isolated in-memory session.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import ipaddress
import json
import re
import socket
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone
from urllib.parse import urlsplit

from PyQt6.QtCore import QObject, QThread, QTimer, pyqtSignal, pyqtSlot

from . import constants
from .log_sanitizer import sanitize_log_message


MAX_PROXY_WORKERS = constants.TELEGRAM_PROXY_WORKERS
FETCH_TIMEOUT_SECONDS = 15
PROBE_TIMEOUT_SECONDS = 9
MAX_SOURCE_BYTES = 2 * 1024 * 1024
MAX_PROXY_POOL_SIZE = 5000
SUPPORTED_PROXY_PROTOCOLS = {"socks5", "socks4", "http"}
_HOSTNAME_RE = re.compile(r"^(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)(?:\.(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?))*\.?$")


def default_proxy_sources() -> list[dict]:
    return [dict(source) for source in constants.DEFAULT_TELEGRAM_PROXY_SOURCES]


def validate_proxy_sources(sources) -> tuple[bool, str, list[dict]]:
    if not isinstance(sources, list):
        return False, "فهرست منابع باید یک آرایه JSON باشد.", []

    normalized = []
    names = set()
    urls = set()
    for index, source in enumerate(sources):
        if not isinstance(source, dict):
            return False, f"منبع شماره {index + 1} ساختار معتبری ندارد.", []
        name = str(source.get("name", "")).strip()
        url = str(source.get("url", "")).strip()
        protocol = str(source.get("protocol", "socks5")).strip().lower()
        enabled = source.get("enabled", True)
        if not name or len(name) > 120:
            return False, f"نام منبع شماره {index + 1} نامعتبر است.", []
        if name.casefold() in names:
            return False, f"نام منبع تکراری است: {name}", []
        if protocol not in SUPPORTED_PROXY_PROTOCOLS:
            return False, f"پروتکل منبع {name} پشتیبانی نمی‌شود.", []
        try:
            parsed = urlsplit(url)
            parsed_port = parsed.port
        except ValueError:
            return False, f"آدرس منبع {name} معتبر نیست.", []
        if (
            parsed.scheme.lower() != "https"
            or parsed.hostname != "raw.githubusercontent.com"
            or parsed.username
            or parsed.password
            or parsed_port not in (None, 443)
            or not parsed.path.strip("/")
            or parsed.query
            or parsed.fragment
        ):
            return False, (
                f"آدرس منبع {name} باید یک URL امن و مستقیم از "
                "raw.githubusercontent.com باشد."
            ), []
        if not isinstance(enabled, bool):
            return False, f"فیلد enabled منبع {name} باید true یا false باشد.", []
        if url in urls:
            return False, f"آدرس منبع تکراری است: {url}", []
        names.add(name.casefold())
        urls.add(url)
        normalized.append(
            {"name": name, "protocol": protocol, "url": url, "enabled": enabled}
        )

    if not any(item["enabled"] for item in normalized):
        return False, "حداقل یک منبع فعال لازم است.", []
    return True, "منابع معتبر هستند.", normalized


def sanitize_proxy_pool(pool) -> list[dict]:
    normalized = {}
    if not isinstance(pool, list):
        return []
    for endpoint in pool:
        if not isinstance(endpoint, dict):
            continue
        try:
            protocol = str(endpoint.get("protocol", "")).lower()
            host = str(endpoint.get("host", "")).strip()
            port = int(endpoint.get("port", 0))
            if protocol not in SUPPORTED_PROXY_PROTOCOLS:
                continue
            if not _valid_host(host, public_only=True) or not 1 <= port <= 65535:
                continue
            item = {
                "protocol": protocol,
                "host": host.lower().rstrip("."),
                "port": port,
                "source": str(endpoint.get("source", "persisted"))[:120],
            }
            normalized[proxy_endpoint_key(item)] = item
        except (ValueError, TypeError):
            continue
    return list(normalized.values())[:MAX_PROXY_POOL_SIZE]


def proxy_endpoint_key(endpoint: dict) -> tuple[str, str, int]:
    return (
        str(endpoint.get("protocol", "socks5")).lower(),
        str(endpoint.get("host", "")).strip().lower().rstrip("."),
        int(endpoint.get("port", 0)),
    )


def _valid_host(host: str, public_only: bool = False) -> bool:
    if not host or len(host) > 253:
        return False
    candidate = host.strip().rstrip(".")
    try:
        address = ipaddress.ip_address(candidate)
        return address.is_global if public_only else True
    except ValueError:
        if public_only and candidate.lower() in {"localhost"}:
            return False
        if public_only and candidate.lower().endswith((".localhost", ".local", ".lan", ".internal")):
            return False
        return bool(_HOSTNAME_RE.fullmatch(candidate))


class ProxyEndpointError(ValueError):
    """Raised when a proxy endpoint cannot be resolved and pinned safely."""


def _is_allowed_explicit_private_ip(address) -> bool:
    return bool(
        address.is_private or address.is_loopback or address.is_link_local
    ) and not (
        address.is_multicast or address.is_unspecified or address.is_reserved
    )


def _public_addresses_from_getaddrinfo(address_infos):
    addresses = []
    for item in address_infos:
        try:
            raw_address = str(item[4][0])
            if "%" in raw_address:
                raise ProxyEndpointError("Scoped proxy IP addresses are not supported.")
            address = ipaddress.ip_address(raw_address)
        except ProxyEndpointError:
            raise
        except (IndexError, TypeError, ValueError):
            continue
        if address not in addresses:
            addresses.append(address)

    if not addresses:
        raise ProxyEndpointError("Proxy hostname did not resolve to a usable IP address.")
    unsafe_addresses = [address for address in addresses if not address.is_global]
    if unsafe_addresses:
        rendered = ", ".join(str(address) for address in unsafe_addresses[:3])
        raise ProxyEndpointError(
            f"Proxy hostname resolved to a non-public or unsafe IP address: {rendered}"
        )
    return addresses


def resolve_proxy_host(
    host: str,
    port: int,
    *,
    allow_private_ip_literal: bool = False,
) -> str:
    """Resolve once, reject unsafe DNS answers, and return the exact IP to pin."""
    candidate = str(host or "").strip()
    if not _valid_host(candidate):
        raise ProxyEndpointError("Proxy host is invalid.")

    try:
        port = int(port)
    except (TypeError, ValueError) as error:
        raise ProxyEndpointError("Proxy port is invalid.") from error
    if not 1 <= port <= 65535:
        raise ProxyEndpointError("Proxy port must be between 1 and 65535.")

    if "%" in candidate:
        raise ProxyEndpointError("Scoped proxy IP addresses are not supported.")

    try:
        literal_address = ipaddress.ip_address(candidate)
    except ValueError:
        literal_address = None

    if literal_address is not None:
        if literal_address.is_global or (
            allow_private_ip_literal and _is_allowed_explicit_private_ip(literal_address)
        ):
            return str(literal_address)
        raise ProxyEndpointError(
            "A non-public proxy IP is not allowed unless it is an explicitly configured "
            "private IP literal in manual proxy mode."
        )

    # Hostnames are always required to resolve exclusively to public addresses.
    # Users who need a local manual proxy can configure its literal IP (e.g. 127.0.0.1).
    if not _valid_host(candidate, public_only=True):
        raise ProxyEndpointError("Proxy hostname is invalid or local-only.")

    try:
        address_infos = socket.getaddrinfo(
            candidate,
            port,
            family=socket.AF_UNSPEC,
            type=socket.SOCK_STREAM,
        )
    except OSError as error:
        raise ProxyEndpointError(
            f"Proxy DNS resolution failed: {type(error).__name__}: {error}"
        ) from error

    return str(_public_addresses_from_getaddrinfo(address_infos)[0])


async def _resolve_public_proxy_host_async(host: str, port: int) -> str:
    """Async equivalent used by proxy probes; returns the IP that will be dialed."""
    candidate = str(host or "").strip()
    if not _valid_host(candidate, public_only=True) or "%" in candidate:
        raise ProxyEndpointError("Proxy hostname or IP is invalid or non-public.")

    try:
        literal_address = ipaddress.ip_address(candidate)
    except ValueError:
        literal_address = None

    if literal_address is not None:
        if not literal_address.is_global:
            raise ProxyEndpointError("Proxy endpoint resolved to a non-public or unsafe IP address.")
        return str(literal_address)

    try:
        address_infos = await asyncio.wait_for(
            asyncio.get_running_loop().getaddrinfo(
                candidate,
                int(port),
                family=socket.AF_UNSPEC,
                type=socket.SOCK_STREAM,
            ),
            timeout=3,
        )
    except Exception as error:
        raise ProxyEndpointError(
            f"Proxy DNS resolution failed: {type(error).__name__}: {error}"
        ) from error

    return str(_public_addresses_from_getaddrinfo(address_infos)[0])


def parse_proxy_source(text: str, source: dict) -> tuple[list[dict], int, int]:
    protocol = str(source.get("protocol", "socks5")).strip().lower()
    if protocol not in SUPPORTED_PROXY_PROTOCOLS:
        return [], 0, 0

    proxies = {}
    rejected = 0
    records_read = 0
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        line = re.split(r"\s+#", line, maxsplit=1)[0].strip()
        if not line:
            continue
        records_read += 1

        host = ""
        port = None
        try:
            if "://" in line:
                parsed = urlsplit(line)
                if parsed.scheme.lower() != protocol:
                    rejected += 1
                    continue
                if parsed.username or parsed.password:
                    rejected += 1
                    continue
                if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
                    rejected += 1
                    continue
                host = parsed.hostname or ""
                port = parsed.port
            elif line.startswith("["):
                parsed = urlsplit(f"{protocol}://{line}")
                host = parsed.hostname or ""
                port = parsed.port
            else:
                host_part, separator, port_part = line.rpartition(":")
                if not separator or ":" in host_part:
                    rejected += 1
                    continue
                host = host_part.strip()
                port = int(port_part.strip())

            if not _valid_host(host, public_only=True) or port is None or not 1 <= int(port) <= 65535:
                rejected += 1
                continue
        except (ValueError, TypeError):
            rejected += 1
            continue

        endpoint = {
            "protocol": protocol,
            "host": host.lower().rstrip("."),
            "port": int(port),
            "source": str(source.get("name", "unknown")),
        }
        proxies[proxy_endpoint_key(endpoint)] = endpoint

    return list(proxies.values()), rejected, records_read


def merge_proxy_pools_fairly(
    existing_pool: list[dict],
    fetched_by_source: dict[str, list[dict]],
    successful_sources: set[str],
    enabled_sources: list[dict],
    *,
    max_size: int = MAX_PROXY_POOL_SIZE,
) -> list[dict]:
    """Merge source lists round-robin so one large source cannot starve backups."""
    existing_by_source: dict[str, list[dict]] = {}
    for endpoint in existing_pool or []:
        if not isinstance(endpoint, dict):
            continue
        name = str(endpoint.get("source", "")).casefold()
        existing_by_source.setdefault(name, []).append(endpoint)

    queues: list[list[dict]] = []
    for source in enabled_sources or []:
        if not isinstance(source, dict) or not source.get("enabled", True):
            continue
        name = str(source.get("name", "")).casefold()
        if not name:
            continue
        if name in successful_sources:
            candidates = (fetched_by_source or {}).get(name, [])
        else:
            # A failed/unfinished source keeps its last known-good entries.
            candidates = existing_by_source.get(name, [])

        source_queue = []
        source_seen = set()
        for endpoint in candidates or []:
            if not isinstance(endpoint, dict):
                continue
            try:
                sanitized = sanitize_proxy_pool([endpoint])
                if not sanitized:
                    continue
                candidate = sanitized[0]
                candidate["source"] = str(source.get("name", ""))[:120]
                key = proxy_endpoint_key(candidate)
            except (TypeError, ValueError, KeyError):
                continue
            if key not in source_seen:
                source_seen.add(key)
                source_queue.append(candidate)
        queues.append(source_queue)

    merged = []
    seen = set()
    while len(merged) < max(0, int(max_size)):
        progressed = False
        for source_queue in queues:
            while source_queue:
                candidate = source_queue.pop(0)
                key = proxy_endpoint_key(candidate)
                if key in seen:
                    continue
                seen.add(key)
                merged.append(candidate)
                progressed = True
                break
            if len(merged) >= max_size:
                break
        if not progressed:
            break
    return merged


async def _wait_for_probe_operation(
    awaitable,
    timeout_seconds: float,
    cancel_event: threading.Event | None,
):
    """Await a probe step with both a deadline and responsive thread-event cancellation."""
    operation = asyncio.create_task(awaitable)
    cancel_watcher = None
    if cancel_event is not None:
        async def watch_cancel():
            while not cancel_event.is_set():
                await asyncio.sleep(0.05)
        cancel_watcher = asyncio.create_task(watch_cancel())

    try:
        wait_set = {operation}
        if cancel_watcher is not None:
            wait_set.add(cancel_watcher)
        done, _ = await asyncio.wait(
            wait_set,
            timeout=timeout_seconds,
            return_when=asyncio.FIRST_COMPLETED,
        )
        if cancel_watcher is not None and cancel_watcher in done and cancel_event.is_set():
            operation.cancel()
            await asyncio.gather(operation, return_exceptions=True)
            raise asyncio.CancelledError()
        if operation in done:
            return await operation
        operation.cancel()
        await asyncio.gather(operation, return_exceptions=True)
        raise asyncio.TimeoutError()
    finally:
        if cancel_watcher is not None:
            cancel_watcher.cancel()
            await asyncio.gather(cancel_watcher, return_exceptions=True)


def build_telethon_proxy_config(
    protocol: str,
    host: str,
    port: int,
    username: str | None = None,
    password: str | None = None,
    *,
    resolved_host: str | None = None,
    allow_private_ip_literal: bool = False,
):
    """Build a Telethon proxy tuple pinned to a previously validated IP address."""
    protocol = str(protocol).strip().lower()
    if protocol not in SUPPORTED_PROXY_PROTOCOLS:
        raise ValueError(f"Unsupported proxy protocol: {protocol}")
    if not _valid_host(str(host).strip()):
        raise ProxyEndpointError("Proxy host is invalid.")
    try:
        port = int(port)
    except (TypeError, ValueError) as error:
        raise ProxyEndpointError("Proxy port is invalid.") from error
    if not 1 <= port <= 65535:
        raise ProxyEndpointError("Proxy port must be between 1 and 65535.")
    if bool(username) != bool(password):
        raise ValueError("Proxy username and password must either both be set or both be empty.")

    if resolved_host is None:
        pinned_host = resolve_proxy_host(
            host,
            port,
            allow_private_ip_literal=allow_private_ip_literal,
        )
    else:
        candidate_ip = str(resolved_host).strip()
        if "%" in candidate_ip:
            raise ProxyEndpointError("Scoped proxy IP addresses are not supported.")
        try:
            address = ipaddress.ip_address(candidate_ip)
        except ValueError as error:
            raise ProxyEndpointError(
                "The resolved proxy address must be a literal IP; hostnames are never passed to PySocks."
            ) from error
        if not address.is_global and not (
            allow_private_ip_literal and _is_allowed_explicit_private_ip(address)
        ):
            raise ProxyEndpointError("The pinned proxy IP is not public.")
        pinned_host = str(address)

    try:
        import socks
    except ImportError as error:
        raise RuntimeError(
            "برای استفاده از پروکسی SOCKS/HTTP، وابستگی PySocks را از "
            "PyQtApp/requirements-proxy.txt نصب کنید."
        ) from error

    proxy_types = {
        "socks5": socks.SOCKS5,
        "socks4": socks.SOCKS4,
        "http": socks.HTTP,
    }
    # PySocks receives a literal IP, not the original hostname. DNS therefore
    # cannot change between validation and the actual TCP connection.
    return (
        proxy_types[protocol],
        pinned_host,
        port,
        True,
        username or None,
        password or None,
    )


async def _probe_telegram_proxy_async(
    endpoint: dict,
    api_id: int,
    api_hash: str,
    cancel_event: threading.Event | None = None,
) -> tuple[bool, str]:
    from telethon import TelegramClient
    from telethon.sessions import MemorySession
    from telethon.tl.functions.help import GetConfigRequest

    if cancel_event is not None and cancel_event.is_set():
        return False, "Proxy probe cancelled."
    try:
        resolved_host = await _resolve_public_proxy_host_async(
            endpoint["host"],
            int(endpoint["port"]),
        )
    except ProxyEndpointError as error:
        return False, f"Proxy DNS/safety validation failed: {error}"

    if cancel_event is not None and cancel_event.is_set():
        return False, "Proxy probe cancelled."
    proxy = build_telethon_proxy_config(
        endpoint["protocol"],
        endpoint["host"],
        endpoint["port"],
        resolved_host=resolved_host,
    )
    client = TelegramClient(
        MemorySession(),
        int(api_id),
        str(api_hash),
        proxy=proxy,
        timeout=PROBE_TIMEOUT_SECONDS,
        connection_retries=1,
        request_retries=0,
        retry_delay=0,
        auto_reconnect=False,
    )
    try:
        await _wait_for_probe_operation(
            client.connect(),
            PROBE_TIMEOUT_SECONDS,
            cancel_event,
        )
        if cancel_event is not None and cancel_event.is_set():
            return False, "Proxy probe cancelled."
        if not client.is_connected():
            return False, "اتصال Telethon برقرار نشد."
        await _wait_for_probe_operation(
            client(GetConfigRequest()),
            PROBE_TIMEOUT_SECONDS,
            cancel_event,
        )
        if cancel_event is not None and cancel_event.is_set():
            return False, "Proxy probe cancelled."
        return True, "اتصال واقعی MTProto به Telegram DC موفق بود."
    except asyncio.CancelledError:
        return False, "Proxy probe cancelled."
    except Exception as error:
        return False, f"{type(error).__name__}: {str(error)[:240]}"
    finally:
        try:
            # Disconnect even after a failed connect attempt so partially-open
            # sockets/transports are not left behind in the probe thread.
            await asyncio.wait_for(client.disconnect(), timeout=3)
        except Exception:
            pass


def probe_telegram_proxy(
    endpoint: dict,
    api_id: int,
    api_hash: str,
    cancel_event: threading.Event | None = None,
) -> tuple[bool, str]:
    try:
        return asyncio.run(
            _probe_telegram_proxy_async(
                endpoint,
                api_id,
                api_hash,
                cancel_event,
            )
        )
    except Exception as error:
        return False, f"{type(error).__name__}: {str(error)[:240]}"


class _SameHostRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        try:
            target = urlsplit(new_url)
            target_port = target.port
        except ValueError:
            target = None
            target_port = -1
        if (
            target is None
            or target.scheme.lower() != "https"
            or target.hostname != "raw.githubusercontent.com"
            or target.username
            or target.password
            or target_port not in (None, 443)
        ):
            raise urllib.error.HTTPError(
                new_url,
                code,
                "Cross-host or insecure proxy-source redirect blocked.",
                headers,
                None,
            )
        return super().redirect_request(
            request, response, code, message, headers, new_url
        )


def _fetch_source(
    source: dict,
    cancel_event: threading.Event | None = None,
) -> tuple[dict, list[dict], int, int, str]:
    """Fetch one source with bounded reads and cooperative cancellation."""
    request = urllib.request.Request(
        source["url"],
        headers={
            "User-Agent": "teleranslate-telegram-proxy-manager/1.0",
            "Accept": "text/plain",
        },
    )
    opener = urllib.request.build_opener(_SameHostRedirectHandler())
    try:
        if cancel_event is not None and cancel_event.is_set():
            return source, [], 0, 0, "cancelled"
        payload = bytearray()
        with opener.open(request, timeout=FETCH_TIMEOUT_SECONDS) as response:
            while len(payload) <= MAX_SOURCE_BYTES:
                if cancel_event is not None and cancel_event.is_set():
                    return source, [], 0, 0, "cancelled"
                chunk = response.read(min(64 * 1024, MAX_SOURCE_BYTES + 1 - len(payload)))
                if not chunk:
                    break
                payload.extend(chunk)
        if cancel_event is not None and cancel_event.is_set():
            return source, [], 0, 0, "cancelled"
        if len(payload) > MAX_SOURCE_BYTES:
            raise ValueError("فایل منبع از حد مجاز ۲ مگابایت بزرگ‌تر است.")
        content = bytes(payload).decode("utf-8-sig", errors="strict")
        proxies, rejected, records_read = parse_proxy_source(content, source)
        if not proxies:
            reason = (
                "Source returned no proxy records; previous known-good entries were retained."
                if records_read == 0
                else "Source returned no valid proxy endpoints; previous known-good entries were retained."
            )
            return source, [], rejected, records_read, reason
        return source, proxies, rejected, records_read, ""
    except Exception as error:
        return source, [], 0, 0, f"{type(error).__name__}: {str(error)[:240]}"


class ProxyOperationThread(QThread):
    status_changed = pyqtSignal(str)
    fetch_completed = pyqtSignal(object)
    scan_progress = pyqtSignal(int, int, int)
    scan_completed = pyqtSignal(object, str)
    probe_completed = pyqtSignal(object)

    def __init__(
        self,
        mode: str,
        sources: list[dict] | None = None,
        proxies: list[dict] | None = None,
        api_id: int | None = None,
        api_hash: str | None = None,
        endpoint: dict | None = None,
        excluded_keys: set | None = None,
        probe_generation: int = 0,
        parent=None,
    ):
        super().__init__(parent)
        self.mode = mode
        self.sources = sources or []
        self.proxies = proxies or []
        self.api_id = api_id
        self.api_hash = api_hash
        self.endpoint = endpoint
        self.excluded_keys = excluded_keys or set()
        self.probe_generation = int(probe_generation)
        self.cancel_event = threading.Event()

    def cancel(self):
        self.cancel_event.set()

    def run(self):
        try:
            if self.mode == "fetch":
                self._run_fetch()
            elif self.mode == "scan":
                self._run_scan()
            elif self.mode == "probe":
                self._run_probe()
            else:
                raise ValueError(f"Unknown proxy operation: {self.mode}")
        except Exception as error:
            message = f"{type(error).__name__}: {str(error)[:300]}"
            self.status_changed.emit(f"خطای مدیر پروکسی: {message}")
            if self.mode == "fetch":
                self.fetch_completed.emit(
                    {"proxies": [], "stats": [], "fetched_at": "", "error": message}
                )
            elif self.mode == "scan":
                self.scan_completed.emit(None, message)
            elif self.mode == "probe":
                self.probe_completed.emit({"healthy": False, "detail": message, "endpoint": dict(self.endpoint or {}), "generation": self.probe_generation})

    def _run_fetch(self):
        enabled_sources = [source for source in self.sources if source.get("enabled", True)]
        self.status_changed.emit(
            f"در حال واکشی {len(enabled_sources)} منبع GitHub..."
        )
        stats = []
        results_by_name = {}
        futures = {}
        executor = None
        try:
            if enabled_sources:
                executor = concurrent.futures.ThreadPoolExecutor(
                    max_workers=min(4, len(enabled_sources)),
                    thread_name_prefix="TelegramProxyFetch",
                )
                futures = {
                    executor.submit(_fetch_source, source, self.cancel_event): source
                    for source in enabled_sources
                }
                for future in concurrent.futures.as_completed(futures):
                    if self.cancel_event.is_set():
                        break
                    source = futures[future]
                    try:
                        result = future.result()
                    except Exception as error:
                        result = (
                            source,
                            [],
                            0,
                            0,
                            f"{type(error).__name__}: {str(error)[:240]}",
                        )
                    if self.cancel_event.is_set():
                        break
                    source, proxies, rejected, records_read, error = result
                    if error == "cancelled" and self.cancel_event.is_set():
                        break
                    results_by_name[str(source["name"]).casefold()] = (
                        proxies,
                        rejected,
                        records_read,
                        error,
                    )
        finally:
            if self.cancel_event.is_set():
                for future in futures:
                    future.cancel()
            if executor is not None:
                executor.shutdown(wait=True, cancel_futures=True)

        proxies_by_source = {}
        collected = []
        for source in enabled_sources:
            source_name = str(source["name"]).casefold()
            result = results_by_name.get(source_name)
            if result is None:
                continue
            proxies, rejected, records_read, error = result
            proxies_by_source[source_name] = proxies if not error else []
            collected.extend(proxies)
            stats.append(
                {
                    "name": source["name"],
                    "url": source["url"],
                    "records_read": records_read,
                    "valid": len(proxies),
                    "rejected": rejected,
                    "duplicates": max(0, records_read - rejected - len(proxies)),
                    "error": error,
                }
            )
        unique = {}
        for endpoint in collected:
            unique.setdefault(proxy_endpoint_key(endpoint), endpoint)
        cancelled = self.cancel_event.is_set() and len(results_by_name) < len(enabled_sources)
        self.fetch_completed.emit(
            {
                "proxies": list(unique.values())[:MAX_PROXY_POOL_SIZE],
                "proxies_by_source": proxies_by_source,
                "stats": stats,
                "fetched_at": datetime.now(timezone.utc).isoformat(),
                "cancelled": cancelled,
                "error": "",
            }
        )

    def _run_scan(self):
        candidates = [
            endpoint
            for endpoint in self.proxies
            if proxy_endpoint_key(endpoint) not in self.excluded_keys
        ]
        if not candidates:
            self.scan_completed.emit(None, "هیچ پروکسی کاندیدای قابل آزمایشی در pool وجود ندارد.")
            return
        if self.api_id is None or not self.api_hash:
            self.scan_completed.emit(None, "API ID و API Hash تلگرام برای آزمایش واقعی لازم است.")
            return

        total = len(candidates)
        self.status_changed.emit(
            f"آزمایش {total} پروکسی با حداکثر {MAX_PROXY_WORKERS} Worker..."
        )
        winner = None
        completed = 0
        failure_reasons = {}
        active_workers = 0
        active_workers_lock = threading.Lock()

        def run_probe(endpoint):
            nonlocal active_workers
            with active_workers_lock:
                active_workers += 1
            try:
                return probe_telegram_proxy(
                    endpoint,
                    self.api_id,
                    self.api_hash,
                    self.cancel_event,
                )
            finally:
                with active_workers_lock:
                    active_workers -= 1

        executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=MAX_PROXY_WORKERS,
            thread_name_prefix="TelegramProxyProbe",
        )
        futures = {}
        try:
            # Submit inside the protected lifetime block: even a partial submit
            # failure must shut down the executor and release its worker threads.
            for endpoint in candidates:
                if self.cancel_event.is_set():
                    break
                future = executor.submit(run_probe, endpoint)
                futures[future] = endpoint

            for future in concurrent.futures.as_completed(futures):
                completed += 1
                endpoint = futures[future]
                try:
                    healthy, detail = future.result()
                except concurrent.futures.CancelledError:
                    healthy, detail = False, "Proxy probe cancelled."
                except Exception as error:
                    healthy = False
                    detail = f"{type(error).__name__}: {str(error)[:160]}"
                if not healthy:
                    reason = str(detail or "unknown failure")[:160]
                    failure_reasons[reason] = failure_reasons.get(reason, 0) + 1
                with active_workers_lock:
                    active = active_workers
                self.scan_progress.emit(completed, total, active)
                if self.cancel_event.is_set():
                    break
                if healthy:
                    winner = endpoint
                    self.cancel_event.set()
                    for pending in futures:
                        if pending is not future:
                            pending.cancel()
                    break
        finally:
            if self.cancel_event.is_set():
                for pending in futures:
                    pending.cancel()
            executor.shutdown(wait=True, cancel_futures=True)
            self.scan_progress.emit(completed, total, 0)

        if winner:
            self.scan_completed.emit(winner, "اولین پروکسی دارای اتصال واقعی به تلگرام پیدا شد.")
        elif self.cancel_event.is_set():
            self.scan_completed.emit(None, "اسکن پروکسی لغو شد.")
        else:
            common_reasons = sorted(
                failure_reasons.items(),
                key=lambda item: item[1],
                reverse=True,
            )[:3]
            detail = "؛ ".join(
                f"{reason} ({count})" for reason, count in common_reasons
            )
            message = "هیچ پروکسی با اتصال معتبر به Telegram DC پیدا نشد."
            if detail:
                message += f" علت‌های پرتکرار: {detail}"
            self.scan_completed.emit(None, message)

    def _run_probe(self):
        if not self.endpoint or self.api_id is None or not self.api_hash:
            healthy, detail = False, "اطلاعات لازم برای بررسی سلامت پروکسی کامل نیست."
        else:
            healthy, detail = probe_telegram_proxy(
                self.endpoint,
                self.api_id,
                self.api_hash,
                self.cancel_event,
            )
        self.probe_completed.emit(
            {
                "healthy": bool(healthy),
                "detail": str(detail),
                "endpoint": dict(self.endpoint or {}),
                "generation": self.probe_generation,
            }
        )


class TelegramProxyManager(QObject):
    status_changed = pyqtSignal(str)
    pool_updated = pyqtSignal(int, int, str)
    scan_progress = pyqtSignal(int, int, int)
    proxy_selected = pyqtSignal(dict)
    scan_completed = pyqtSignal(bool, str)
    fetch_completed = pyqtSignal(int, str)
    health_changed = pyqtSignal(bool, int, str)
    failover_requested = pyqtSignal(dict)
    shutdown_complete = pyqtSignal()

    def __init__(self, config_manager, logger_callback=None, parent=None):
        super().__init__(parent)
        self.config_manager = config_manager
        self.logger_callback = logger_callback
        self._thread: ProxyOperationThread | None = None
        self._pending_scan: tuple[int, str] | None = None
        self._shutdown_requested = False
        self._active_proxy = config_manager.get_telegram_proxy_active()
        self._pool = sanitize_proxy_pool(config_manager.get_telegram_proxy_pool())
        if self._active_proxy:
            safe_active = sanitize_proxy_pool([self._active_proxy])
            self._active_proxy = safe_active[0] if safe_active else None
            if self._active_proxy is None:
                config_manager.set_telegram_proxy_active(None)
        self._excluded_once: set[tuple[str, str, int]] = set()
        self._api_id: int | None = None
        self._api_hash: str | None = None
        self._consecutive_failures = config_manager.get_telegram_proxy_failures()
        self._health_timer = QTimer(self)
        self._health_timer.setInterval(constants.TELEGRAM_PROXY_HEALTH_INTERVAL_MS)
        self._health_timer.timeout.connect(self._start_health_probe)
        self._last_health_check = config_manager.get_telegram_proxy_last_health_check()
        self._health_generation = 0
        self._health_probe_due = False

    @property
    def is_busy(self) -> bool:
        return self._thread is not None and self._thread.isRunning()

    def get_pool_count(self) -> int:
        return len(self._pool)

    def get_active_proxy(self) -> dict | None:
        return dict(self._active_proxy) if self._active_proxy else None

    def get_status(self) -> str:
        last_check = self._last_health_check or "هنوز انجام نشده"
        stats = self.config_manager.get_telegram_proxy_source_stats()
        source_summary = "؛ ".join(
            (
                f"{item.get('name')}: {int(item.get('records_read', 0))} رکورد، "
                f"{int(item.get('valid', 0))} معتبر، "
                f"{int(item.get('rejected', 0))} ردشده، "
                f"آخرین موفقیت: {item.get('last_success_at') or 'ندارد'}"
                + (f"، خطا: {item.get('error')}" if item.get("error") else "")
            )
            for item in stats
            if isinstance(item, dict)
        )
        if self._active_proxy:
            status = (
                f"پروکسی فعال: {self._active_proxy.get('host')}:"
                f"{self._active_proxy.get('port')} | خطاهای متوالی: "
                f"{self._consecutive_failures}/3 | آخرین بررسی: {last_check}"
            )
        else:
            last_fetch = self.config_manager.get_telegram_proxy_last_fetch() or "هنوز واکشی نشده"
            status = f"Pool پروکسی: {len(self._pool)} مورد | آخرین واکشی: {last_fetch}"
        if source_summary:
            status += f" | آمار منابع: {source_summary}"
        return status

    @pyqtSlot(str)
    def _set_status(self, message: str, level: str = "INFO"):
        message = sanitize_log_message(message)
        self.status_changed.emit(message)
        if self.logger_callback:
            self.logger_callback(f"[TelegramProxyManager] {message}", level)

    def _start_thread(self, thread: ProxyOperationThread):
        if self._shutdown_requested or self.is_busy:
            # A constructed-but-never-started QThread is still a QObject child.
            # Schedule it for deletion to avoid leaks after repeated UI clicks.
            thread.deleteLater()
            return False
        self._thread = thread
        thread.status_changed.connect(self._set_status)
        thread.scan_progress.connect(self.scan_progress.emit)
        thread.fetch_completed.connect(self._handle_fetch_completed)
        thread.scan_completed.connect(self._handle_scan_completed)
        thread.probe_completed.connect(self._handle_probe_completed)
        thread.finished.connect(self._handle_thread_finished)
        thread.start()
        return True

    @pyqtSlot()
    def _handle_thread_finished(self):
        # A bound QObject slot ensures this callback is marshalled to the
        # controller's Qt thread rather than running in the worker thread.
        thread = self.sender()
        if thread is not None and self._thread is not thread:
            # A queued completion from an older QThread must not consume work
            # queued for a newer operation.
            thread.deleteLater()
            return
        if thread is not None:
            self._thread = None
            thread.deleteLater()
        if self._shutdown_requested:
            if self._thread is None or not self._thread.isRunning():
                self.shutdown_complete.emit()
            return
        if self._health_probe_due and self._health_timer.isActive() and self._active_proxy:
            self._health_probe_due = False
            QTimer.singleShot(0, self._start_health_probe)
            return
        if self._pending_scan:
            api_id, api_hash = self._pending_scan
            self._pending_scan = None
            QTimer.singleShot(
                0,
                lambda: self.refresh_proxies(
                    api_id,
                    api_hash,
                    queue_if_busy=True,
                ),
            )

    def fetch_proxies(self, sources: list[dict] | None = None) -> bool:
        if self._shutdown_requested:
            return False
        sources = sources if sources is not None else self.config_manager.get_telegram_proxy_sources()
        valid, message, normalized = validate_proxy_sources(sources)
        if not valid:
            self._set_status(message, "ERROR")
            return False
        self.config_manager.set_telegram_proxy_sources(normalized)
        self.config_manager.save_all_settings()
        thread = ProxyOperationThread("fetch", sources=normalized, parent=self)
        if not self._start_thread(thread):
            self._set_status("یک عملیات پروکسی دیگر در حال اجراست؛ واکشی جدید شروع نشد.", "WARN")
            return False
        return True

    def refresh_proxies(
        self,
        api_id: int | str,
        api_hash: str,
        queue_if_busy: bool = False,
    ) -> bool:
        if self._shutdown_requested:
            return False
        try:
            api_id = int(api_id)
        except (TypeError, ValueError):
            self._set_status("API ID تلگرام برای آزمایش پروکسی معتبر نیست.", "ERROR")
            return False
        if not api_hash:
            self._set_status("API Hash تلگرام برای آزمایش واقعی پروکسی خالی است.", "ERROR")
            return False
        if self.is_busy:
            if not queue_if_busy:
                self._set_status(
                    "یک عملیات واکشی/آزمایش در حال اجراست؛ اسکن تکراری شروع یا صف‌بندی نشد.",
                    "WARN",
                )
                return False
            if self._pending_scan is None:
                self._pending_scan = (api_id, str(api_hash))
            self._set_status("اسکن پس از پایان عملیات جاری در صف قرار گرفت.")
            return True

        candidates = [
            endpoint for endpoint in self._pool
            if proxy_endpoint_key(endpoint) not in self._excluded_once
        ]
        if not candidates:
            self._set_status("Pool پروکسی خالی است یا همه گزینه‌ها در این دور رد شده‌اند.", "WARN")
            self.scan_completed.emit(False, "ابتدا Fetch Proxies را اجرا کنید یا منابع را بررسی کنید.")
            self._excluded_once.clear()
            return False

        self._api_id = api_id
        self._api_hash = str(api_hash)
        thread = ProxyOperationThread(
            "scan",
            proxies=candidates,
            api_id=api_id,
            api_hash=str(api_hash),
            excluded_keys=self._excluded_once,
            parent=self,
        )
        if not self._start_thread(thread):
            if queue_if_busy and self._pending_scan is None:
                self._pending_scan = (api_id, str(api_hash))
            return False
        return True

    def reject_active_proxy(self, reason: str = "") -> dict | None:
        endpoint = self._active_proxy
        if not endpoint:
            return None
        self.stop_health_monitor()
        self._excluded_once.add(proxy_endpoint_key(endpoint))
        self._active_proxy = None
        self.config_manager.set_telegram_proxy_active(None)
        self.config_manager.set_telegram_proxy_failures(0)
        self.config_manager.save_all_settings()
        self._consecutive_failures = 0
        self._set_status(
            f"پروکسی {endpoint.get('host')}:{endpoint.get('port')} رد شد؛ "
            f"در حال یافتن جایگزین. {reason[:160]}",
            "WARN",
        )
        return endpoint

    def start_health_monitor(self, api_id: int | str, api_hash: str):
        if self._shutdown_requested:
            return
        try:
            self._api_id = int(api_id)
        except (TypeError, ValueError):
            self._set_status("پایش سلامت شروع نشد: API ID نامعتبر است.", "ERROR")
            return
        self._api_hash = str(api_hash or "")
        if self._active_proxy and self._api_hash:
            if (
                self._thread is not None
                and self._thread.isRunning()
                and self._thread.mode == "probe"
            ):
                self._thread.cancel()
            self._health_generation += 1
            self._health_probe_due = False
            # A successful real Telegram connection starts a new consecutive-failure window.
            self._consecutive_failures = 0
            self.config_manager.set_telegram_proxy_failures(0)
            self.config_manager.save_all_settings()
            self._health_timer.start()
            self._set_status("پایش سلامت پروکسی فعال شد؛ فاصله بررسی ۶۰ ثانیه است.")
        else:
            self.stop_health_monitor()

    def stop_health_monitor(self):
        self._health_generation += 1
        self._health_probe_due = False
        self._health_timer.stop()
        if (
            self._thread is not None
            and self._thread.isRunning()
            and self._thread.mode == "probe"
        ):
            self._thread.cancel()

    def _start_health_probe(self):
        if not self._active_proxy or self._shutdown_requested:
            return
        if self._api_id is None or not self._api_hash:
            return
        if self.is_busy:
            # Do not lose a scheduled health check just because a fetch/scan
            # temporarily owns the single operation thread.
            self._health_probe_due = True
            return
        thread = ProxyOperationThread(
            "probe",
            endpoint=dict(self._active_proxy),
            api_id=self._api_id,
            api_hash=self._api_hash,
            probe_generation=self._health_generation,
            parent=self,
        )
        self._start_thread(thread)

    @pyqtSlot(object)
    def _handle_fetch_completed(self, payload: dict):
        if self._shutdown_requested:
            return
        payload = payload if isinstance(payload, dict) else {}
        global_error = str(payload.get("error") or "").strip()
        new_proxies = payload.get("proxies", [])
        stats = payload.get("stats", [])
        fetched_at = payload.get("fetched_at", "")
        proxies_by_source = payload.get("proxies_by_source", {})
        if not isinstance(proxies_by_source, dict):
            proxies_by_source = {}
        previous_stats = {
            str(item.get("name", "")).casefold(): item
            for item in self.config_manager.get_telegram_proxy_source_stats()
            if isinstance(item, dict)
        }
        for item in stats:
            if not isinstance(item, dict):
                continue
            item["last_attempt_at"] = fetched_at
            previous = previous_stats.get(str(item.get("name", "")).casefold(), {})
            item["last_success_at"] = (
                previous.get("last_success_at", "")
                if item.get("error")
                else fetched_at
            )

        configured_sources = self.config_manager.get_telegram_proxy_sources()
        enabled_sources = [
            source for source in configured_sources
            if isinstance(source, dict) and source.get("enabled", True)
        ]
        fresh_source_names = {
            str(item.get("name", "")).casefold()
            for item in stats
            if isinstance(item, dict)
        }
        successful_sources = {
            str(item.get("name", "")).casefold()
            for item in stats
            if isinstance(item, dict) and not item.get("error")
        }
        # Preserve last-known statistics for sources not reached by a cancelled
        # or interrupted fetch; do not mistake those stale records for fresh data.
        stats_to_store = list(stats)
        for source in enabled_sources:
            name = str(source.get("name", "")).casefold()
            if name not in fresh_source_names and name in previous_stats:
                stats_to_store.append(dict(previous_stats[name]))
        if not proxies_by_source:
            # Backward compatibility for older operation payloads that only
            # returned a flat proxy list without per-source statistics.
            for endpoint in new_proxies:
                if isinstance(endpoint, dict):
                    name = str(endpoint.get("source", "")).casefold()
                    proxies_by_source.setdefault(name, []).append(endpoint)
        if not stats and not global_error:
            successful_sources.update(proxies_by_source)

        self._pool = merge_proxy_pools_fairly(
            self._pool,
            proxies_by_source,
            successful_sources,
            enabled_sources,
            max_size=MAX_PROXY_POOL_SIZE,
        )
        self.config_manager.set_telegram_proxy_pool(self._pool)
        if fetched_at and not payload.get("cancelled"):
            self.config_manager.set_telegram_proxy_last_fetch(fetched_at)
        self.config_manager.set_telegram_proxy_source_stats(stats_to_store)
        self.config_manager.save_all_settings()

        successful_count = len(successful_sources)
        unique_new_count = (
            0
            if global_error and not stats
            else len({
                proxy_endpoint_key(endpoint)
                for endpoint in new_proxies
                if isinstance(endpoint, dict)
            })
        )
        status = (
            f"واکشی تمام شد: {len(stats)} منبع بررسی شد؛ "
            f"{successful_count} منبع موفق؛ {unique_new_count} پروکسی یکتای جدید؛ "
            f"{len(self._pool)} مورد در Pool؛ زمان: {fetched_at or 'نامشخص'}."
        )
        if payload.get("cancelled"):
            status = "واکشی منابع لغو شد؛ داده‌های سالم قبلی حفظ شدند. " + status
        elif global_error and not stats:
            status = (
                "واکشی منابع ناموفق بود؛ Pool و آمار معتبر قبلی حفظ شدند. "
                f"خطا: {global_error}"
            )
        elif global_error:
            status = (
                "واکشی منابع با خطای داخلی/اجرایی پایان یافت؛ داده‌های معتبر قبلی حفظ شدند. "
                f"خطا: {global_error} " + status
            )
        source_summaries = [
            (
                f"{item.get('name')}: {int(item.get('records_read', 0))} رکورد، "
                f"{int(item.get('valid', 0))} معتبر، "
                f"{int(item.get('rejected', 0))} ردشده، "
                f"آخرین موفقیت: {item.get('last_success_at') or 'ندارد'}"
                + (f"، خطا: {item.get('error')}" if item.get("error") else "")
            )
            for item in stats_to_store
        ]
        if source_summaries:
            status += " جزئیات منابع: " + " | ".join(source_summaries)
        has_source_errors = any(item.get("error") for item in stats)
        status_level = (
            "ERROR"
            if global_error and not stats
            else "WARN"
            if (global_error or has_source_errors or payload.get("cancelled"))
            else "INFO"
        )
        self._set_status(status, status_level)
        self.pool_updated.emit(len(self._pool), len(stats), status)
        self.fetch_completed.emit(len(self._pool), status)

    @pyqtSlot(object, str)
    def _handle_scan_completed(self, endpoint, message: str):
        if self._shutdown_requested:
            return
        self._excluded_once.clear()
        if endpoint:
            self._active_proxy = dict(endpoint)
            self._consecutive_failures = 0
            self.config_manager.set_telegram_proxy_active(self._active_proxy)
            self.config_manager.set_telegram_proxy_failures(0)
            self.config_manager.save_all_settings()
            status = (
                f"پروکسی انتخاب شد: {endpoint.get('host')}:{endpoint.get('port')} "
                "(اتصال MTProto تأیید شد)."
            )
            self._set_status(status, "SUCCESS")
            self.proxy_selected.emit(dict(endpoint))
            self.scan_completed.emit(True, status)
        else:
            status = message or "پروکسی متصل پیدا نشد."
            if self._active_proxy:
                status += (
                    f" پروکسی فعال قبلی ({self._active_proxy.get('host')}:"
                    f"{self._active_proxy.get('port')}) حفظ شد."
                )
            else:
                self.config_manager.set_telegram_proxy_active(None)
                self.config_manager.save_all_settings()
            self._set_status(status, "ERROR")
            self.scan_completed.emit(False, status)

    @pyqtSlot(object)
    def _handle_probe_completed(self, result: dict):
        if self._shutdown_requested or not self._health_timer.isActive():
            return
        if not isinstance(result, dict):
            return
        endpoint = result.get("endpoint")
        try:
            result_key = proxy_endpoint_key(endpoint)
            active_key = proxy_endpoint_key(self._active_proxy or {})
        except (TypeError, ValueError, AttributeError):
            return
        # Ignore results from an old proxy or an earlier monitoring session.
        if (
            result.get("generation") != self._health_generation
            or not self._active_proxy
            or result_key != active_key
        ):
            self._set_status("نتیجه Health Check قدیمی نادیده گرفته شد.", "DEBUG")
            return

        healthy = bool(result.get("healthy"))
        detail = str(result.get("detail", ""))
        self._last_health_check = datetime.now(timezone.utc).isoformat()
        self.config_manager.set_telegram_proxy_last_health_check(self._last_health_check)
        if healthy:
            self._consecutive_failures = 0
            self.config_manager.set_telegram_proxy_failures(0)
            self.config_manager.save_all_settings()
            self.health_changed.emit(True, 0, detail)
            self._set_status(
                f"Health check موفق؛ آخرین بررسی: {self._last_health_check}.",
                "INFO",
            )
            return

        self._consecutive_failures += 1
        self.config_manager.set_telegram_proxy_failures(self._consecutive_failures)
        self.config_manager.save_all_settings()
        self.health_changed.emit(False, self._consecutive_failures, detail)
        self._set_status(
            f"Health check ناموفق ({self._consecutive_failures}/3): {detail[:180]}",
            "WARN",
        )
        if (
            self._consecutive_failures >= constants.TELEGRAM_PROXY_FAILURE_THRESHOLD
            and self._active_proxy
        ):
            failed_endpoint = dict(self._active_proxy)
            self._excluded_once.add(proxy_endpoint_key(failed_endpoint))
            self._active_proxy = None
            self.config_manager.set_telegram_proxy_active(None)
            self.config_manager.set_telegram_proxy_failures(0)
            self._consecutive_failures = 0
            self.stop_health_monitor()
            self.config_manager.save_all_settings()
            self._set_status("سه بررسی متوالی ناموفق بود؛ جایگزینی خودکار پروکسی آغاز می‌شود.", "WARN")
            self.failover_requested.emit(failed_endpoint)

    def shutdown(self) -> bool:
        self._shutdown_requested = True
        self.stop_health_monitor()
        self._pending_scan = None
        if self._thread and self._thread.isRunning():
            self._thread.cancel()
            return False
        return True
