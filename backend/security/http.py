"""Bounded outbound HTTP with public-address validation and DNS pinning.

Never attach provider credentials to arbitrary URLs. Redirect destinations are
validated independently and credentialled requests stay on the allowed hosts.
"""
from __future__ import annotations

import ipaddress
import socket
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from threading import BoundedSemaphore
from urllib.parse import urljoin, urlsplit

import requests
from requests.adapters import HTTPAdapter


_DOWNLOAD_WORKERS = 8
_download_pool = ThreadPoolExecutor(max_workers=_DOWNLOAD_WORKERS, thread_name_prefix='bounded-download')
_download_slots = BoundedSemaphore(_DOWNLOAD_WORKERS)


def public_destination(url: str, *, allowed_hosts: set[str] | None = None) -> tuple[str, int, str]:
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower().rstrip(".")
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError as exc:
        raise RuntimeError("Invalid outbound URL") from exc
    if (parsed.scheme not in {"http", "https"} or not host or parsed.username is not None
            or parsed.password is not None or parsed.fragment or port not in {80, 443}
            or any(ord(c) < 33 for c in url) or "\\" in url):
        raise RuntimeError("Only public HTTP/HTTPS URLs on standard ports are allowed")
    if allowed_hosts is not None and (parsed.scheme != "https" or host not in allowed_hosts):
        raise RuntimeError("URL is not an approved provider destination")
    try:
        addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as exc:
        raise RuntimeError("Could not resolve outbound URL") from exc
    ips = list(dict.fromkeys(str(row[4][0]) for row in addresses))
    if not ips or any(not ipaddress.ip_address(ip).is_global or ipaddress.ip_address(ip).is_multicast for ip in ips):
        raise RuntimeError("Private, loopback, link-local, and reserved destinations are blocked")
    return host, port, ips[0]


class _PinnedAdapter(HTTPAdapter):
    def __init__(self, host: str, port: int, ip: str) -> None:
        self.host, self.port, self.ip = host, port, ip
        super().__init__(max_retries=0)

    def get_connection_with_tls_context(self, request, verify, proxies=None, cert=None):
        scheme = urlsplit(request.url).scheme
        kwargs = {"assert_hostname": self.host, "server_hostname": self.host} if scheme == "https" else {}
        return self.poolmanager.connection_from_host(self.ip, self.port, scheme, pool_kwargs=kwargs)

    # Compatibility with requests 2.32.0, before the TLS-context hook was added.
    def get_connection(self, url, proxies=None):
        return self.get_connection_with_tls_context(type("Request", (), {"url": url})(), True)


def safe_get(url: str, *, max_bytes: int = 15 * 1024 * 1024, timeout: float = 30,
             headers: dict[str, str] | None = None, allowed_hosts: set[str] | None = None,
             max_redirects: int = 4) -> requests.Response:
    if not _download_slots.acquire(blocking=False):
        raise RuntimeError('Outbound download capacity is busy')
    deadline = time.monotonic() + timeout
    try:
        future = _download_pool.submit(_fetch, url, max_bytes=max_bytes, deadline=deadline, headers=headers, allowed_hosts=allowed_hosts, max_redirects=max_redirects)
    except BaseException:
        _download_slots.release()
        raise
    future.add_done_callback(lambda _: _download_slots.release())
    try:
        return future.result(timeout=max(0, deadline - time.monotonic()))
    except FutureTimeout:
        future.cancel()
        raise RuntimeError('Outbound request deadline exceeded') from None


def _fetch(url: str, *, max_bytes: int, deadline: float, headers: dict[str, str] | None,
           allowed_hosts: set[str] | None, max_redirects: int) -> requests.Response:
    current = url
    for hop in range(max_redirects + 1):
        if time.monotonic() >= deadline:
            raise RuntimeError("Outbound request deadline exceeded")
        host, port, ip = public_destination(current, allowed_hosts=allowed_hosts)
        if time.monotonic() >= deadline:
            raise RuntimeError('Outbound request deadline exceeded')
        with requests.Session() as session:
            session.trust_env = False  # Proxy environment variables must not bypass destination checks.
            session.mount(urlsplit(current).scheme + "://", _PinnedAdapter(host, port, ip))
            request_headers = dict(headers or {})
            request_headers["Host"] = host
            with session.get(current, headers=request_headers, timeout=max(.1, min(10, deadline - time.monotonic())), stream=True,
                             allow_redirects=False) as response:
                if response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("location")
                    if not location or hop == max_redirects:
                        raise RuntimeError("Invalid or excessive outbound redirects")
                    target = urljoin(current, location)
                    if headers and any(k.lower() in {"authorization", "x-goog-api-key"} for k in headers):
                        if urlsplit(target).hostname != urlsplit(current).hostname:
                            raise RuntimeError("Credentialled cross-host redirects are blocked")
                    current = target
                    continue
                chunks, total = [], 0
                for chunk in response.iter_content(65536):
                    if time.monotonic() >= deadline:
                        raise RuntimeError("Outbound request deadline exceeded")
                    total += len(chunk)
                    if total > max_bytes:
                        raise RuntimeError("Outbound response exceeds the download limit")
                    chunks.append(chunk)
                response._content = b"".join(chunks)
                response._content_consumed = True
                return response
    raise RuntimeError("Excessive outbound redirects")
