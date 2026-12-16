from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
import time
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

from .tools import html_to_text, trim

USER_AGENT = "ContactTargetsResearchBot"
MAX_BYTES = 1_000_000
MAX_REDIRECTS = 5


class PublicWebError(Exception):
    pass


def _request(url: str, timeout: float) -> tuple[int, dict[str, str], bytes]:
    deadline = time.monotonic() + timeout
    try:
        parsed = urlsplit(url)
        if (
            parsed.scheme not in ("http", "https") or not parsed.hostname
            or parsed.username is not None or parsed.password is not None
            or parsed.port not in (None, 80 if parsed.scheme == "http" else 443)
        ):
            raise PublicWebError("Only public HTTP(S) URLs on standard ports are allowed.")
        host = parsed.hostname
        if host == "linkedin.com" or host.endswith(".linkedin.com"):
            raise PublicWebError("LinkedIn pages are not fetched; use another authorized public source.")
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        if not addresses or any(not ipaddress.ip_address(info[4][0]).is_global for info in addresses):
            raise PublicWebError("Refusing to fetch a non-public address.")
        ip = addresses[0][4][0]
        sock = socket.create_connection((ip, port), timeout=timeout)
        if parsed.scheme == "https":
            try:
                sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
            except Exception:
                sock.close()
                raise
        connection = http.client.HTTPConnection(host, port, timeout=timeout)
        connection.sock = sock
        path = urlunsplit(("", "", parsed.path or "/", parsed.query, ""))
        try:
            connection.request("GET", path, headers={"User-Agent": USER_AGENT, "Accept": "text/html,text/plain"})
            response = connection.getresponse()
            chunks: list[bytes] = []
            size = 0
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise PublicWebError("Page retrieval timed out.")
                sock.settimeout(remaining)
                chunk = response.read1(min(65536, MAX_BYTES + 1 - size))
                if not chunk:
                    break
                chunks.append(chunk)
                size += len(chunk)
                if size > MAX_BYTES:
                    raise PublicWebError("Page exceeds the download size limit.")
                if response.isclosed():
                    break
            return response.status, {key.lower(): value for key, value in response.getheaders()}, b"".join(chunks)
        finally:
            connection.close()
    except (ValueError, OSError, http.client.HTTPException) as exc:
        raise PublicWebError(f"Could not retrieve public page ({type(exc).__name__}).") from exc


def _check_robots(url: str, timeout: float) -> None:
    parsed = urlsplit(url)
    robots_url = urlunsplit((parsed.scheme, parsed.netloc, "/robots.txt", "", ""))
    status, _, body = _request(robots_url, timeout)
    if status in (404, 410):
        return
    if status != 200:
        raise PublicWebError(f"Cannot establish robots.txt permission (HTTP {status}).")
    parser = RobotFileParser()
    parser.parse(body.decode("utf-8", errors="replace").splitlines())
    if not parser.can_fetch(USER_AGENT, url):
        raise PublicWebError("robots.txt disallows this page.")


def fetch_public_page(url: str, *, timeout: float, max_chars: int) -> tuple[str, str, str]:
    current = url
    deadline = time.monotonic() + timeout
    for _ in range(MAX_REDIRECTS + 1):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise PublicWebError("Page retrieval timed out.")
        _check_robots(current, remaining)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise PublicWebError("Page retrieval timed out.")
        status, headers, body = _request(current, remaining)
        if status in (301, 302, 303, 307, 308):
            location = headers.get("location")
            if not location:
                raise PublicWebError("Redirect has no location.")
            current = urljoin(current, location)
            continue
        if status != 200:
            raise PublicWebError(f"Page returned HTTP {status}.")
        if "html" not in headers.get("content-type", "").lower():
            raise PublicWebError("Only HTML pages are supported.")
        title, text = html_to_text(body.decode("utf-8", errors="replace"))
        if not text.strip():
            raise PublicWebError("Page has no accessible text.")
        return current, title, trim(text, max_chars)
    raise PublicWebError("Too many redirects.")
