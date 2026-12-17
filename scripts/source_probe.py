"""Thăm dò nguồn công khai bằng kết nối ghim IP đã kiểm tra; không gọi AI, Telegram hay secrets."""
from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
import sys
import time
import urllib.error
import xml.etree.ElementTree as ET
from urllib.parse import urljoin, urlsplit

UA = "Mozilla/5.0 (compatible; newsbot-source-probe/1.2)"
MAX_BYTES = 5_000_000
MAX_URLS = 25
MAX_REDIRECTS = 4
TOTAL_TIMEOUT = 60.0
# is_global trả True cho NAT64 (nhúng IPv4 bất kỳ, kể cả nội bộ) và site-local đã bị bãi bỏ.
EXTRA_BLOCKED_NETWORKS = (ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("fec0::/10"))


def _is_public(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return address.is_global and not any(address in network for network in EXTRA_BLOCKED_NETWORKS)


def _resolve_public_ip(host: str, port: int) -> str | None:
    """Resolve once and return only a public IP; reject mixed public/private DNS answers."""
    try:
        try:
            addresses = [ipaddress.ip_address(host)]
        except ValueError:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            addresses = [ipaddress.ip_address(info[4][0]) for info in infos]
        if not addresses or not all(_is_public(address) for address in addresses):
            return None
        return str(addresses[0])
    except (OSError, ValueError, TypeError):
        return None


def _resolve_target(url: str):
    """Validate URL and pin its hostname to the exact public IP used by the socket."""
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return None
        if parsed.username or parsed.password:
            return None
        default_port = 443 if parsed.scheme == "https" else 80
        port = parsed.port or default_port
        if port != default_port:
            return None
        ip = _resolve_public_ip(parsed.hostname, port)
        if not ip:
            return None
        return parsed, parsed.hostname, port, ip
    except (ValueError, TypeError):
        return None


def _public_url_ok(url: str) -> bool:
    return _resolve_target(url) is not None


def safe_display_url(url: str) -> str:
    """Chỉ in scheme + hostname + port; không ghi userinfo, path, query hoặc fragment."""
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or "invalid-host"
        port = f":{parsed.port}" if parsed.port else ""
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        return f"{parsed.scheme}://{host}{port}"
    except ValueError:
        return "(URL không hợp lệ)"


class PinnedHTTPConnection(http.client.HTTPConnection):
    """HTTP connection that connects to the already-validated IP, never resolving the hostname again."""

    def __init__(self, host: str, port: int, connect_ip: str, timeout: float):
        self.connect_ip = connect_ip
        super().__init__(host, port, timeout=timeout)

    def connect(self):
        self.sock = socket.create_connection((self.connect_ip, self.port), self.timeout)


class PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPS connection pinned to an IP while retaining hostname-based TLS SNI/certificate checks."""

    def __init__(self, host: str, port: int, connect_ip: str, timeout: float):
        self.connect_ip = connect_ip
        self.ssl_context: ssl.SSLContext = ssl.create_default_context()
        super().__init__(host, port, timeout=timeout, context=self.ssl_context)

    def connect(self):
        sock = socket.create_connection((self.connect_ip, self.port), self.timeout)
        self.sock = self.ssl_context.wrap_socket(sock, server_hostname=self.host)


def parse_urls(raw: str) -> list[str]:
    """Tách URL theo dấu phẩy/khoảng trắng; chỉ giữ HTTP(S), không userinfo, bỏ trùng và giới hạn số lượng."""
    out: list[str] = []
    for part in raw.replace(",", " ").split():
        if part.startswith(("http://", "https://")) and part not in out:
            try:
                parsed = urlsplit(part)
                if parsed.hostname and not parsed.username and not parsed.password:
                    _ = parsed.port  # urlsplit raises ValueError for an invalid port
                    out.append(part)
            except ValueError:
                continue
        if len(out) >= MAX_URLS:
            break
    return out


def count_feed_items(body: bytes) -> int | None:
    """Số mục <item> (RSS) hoặc <entry> (Atom); None nếu không phải XML."""
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return None
    n = 0
    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1].lower() if isinstance(el.tag, str) else ""
        if tag in ("item", "entry"):
            n += 1
    return n


def _host_header(host: str, port: int, scheme: str) -> str:
    display_host = f"[{host}]" if ":" in host and not host.startswith("[") else host
    default_port = 443 if scheme == "https" else 80
    return display_host if port == default_port else f"{display_host}:{port}"


def probe(url: str, timeout: float = 20.0) -> tuple[str, str]:
    current = url
    deadline = time.monotonic() + TOTAL_TIMEOUT
    for hop in range(MAX_REDIRECTS + 1):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return "ERR", "TotalTimeout"
        target = _resolve_target(current)
        if target is None:
            return "BLOCKED", "URL hoặc đích chuyển hướng không phải địa chỉ công khai"
        parsed, host, port, connect_ip = target
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        connection_type = PinnedHTTPSConnection if parsed.scheme == "https" else PinnedHTTPConnection
        conn = connection_type(host, port, connect_ip, min(timeout, remaining))
        try:
            conn.request("GET", path, headers={
                "Host": _host_header(host, port, parsed.scheme),
                "User-Agent": UA,
                "Connection": "close",
            })
            response = conn.getresponse()
            if response.status in (301, 302, 303, 307, 308):
                location = response.getheader("Location")
                if location and hop < MAX_REDIRECTS:
                    current = urljoin(current, location)
                    continue
                return str(response.status), "-"
            read1 = getattr(response, "read1", None)
            if read1 is None:  # đối tượng response tối giản không có read1: đọc một lần
                body = response.read(MAX_BYTES + 1)
            else:
                # read1 trả về sau mỗi lần nhận, nên server nhỏ giọt không giữ được quá deadline tổng.
                buffer = bytearray()
                while len(buffer) <= MAX_BYTES:
                    if time.monotonic() >= deadline:
                        return "ERR", "TotalTimeout"
                    chunk = read1(min(65536, MAX_BYTES + 1 - len(buffer)))
                    if not chunk:
                        break
                    buffer += chunk
                body = bytes(buffer)
            if len(body) > MAX_BYTES:
                return str(response.status), f"vượt giới hạn {MAX_BYTES} byte"
            items = count_feed_items(body)
            return str(response.status), "không phải RSS/Atom" if items is None else str(items)
        except (OSError, http.client.HTTPException, ssl.SSLError, urllib.error.URLError) as e:
            return "ERR", type(e).__name__
        except Exception as e:  # lỗi mạng/TLS/response; không in URL hoặc nội dung lỗi
            return "ERR", type(e).__name__
        finally:
            conn.close()
    return "ERR", "TooManyRedirects"


def main(argv: list[str]) -> int:
    urls = parse_urls(" ".join(argv))
    if not urls:
        print("Không có URL http(s) hợp lệ.")
        return 1
    print("HTTP\tSỐ MỤC\tHOST")
    for url in urls:
        status, items = probe(url)
        print(f"{status}\t{items}\t{safe_display_url(url)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
