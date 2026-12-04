"""Thăm dò nguồn công khai: HTTP status và số mục RSS/Atom; không gọi AI, Telegram hay secrets."""
from __future__ import annotations

import ipaddress
import socket
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit

UA = "Mozilla/5.0 (compatible; newsbot-source-probe/1.1)"
MAX_BYTES = 5_000_000
MAX_URLS = 25


def _public_url_ok(url: str) -> bool:
    """Chỉ cho HTTP(S) tới hostname/IP công khai; chặn userinfo, loopback, private, link-local, metadata."""
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return False
        if parsed.username or parsed.password:
            return False
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        try:
            addresses = [ipaddress.ip_address(parsed.hostname)]
        except ValueError:
            addresses = [
                ipaddress.ip_address(info[4][0])
                for info in socket.getaddrinfo(parsed.hostname, port, type=socket.SOCK_STREAM)
            ]
        return bool(addresses) and all(address.is_global for address in addresses)
    except (OSError, ValueError, TypeError):
        return False


def safe_display_url(url: str) -> str:
    """Chỉ in scheme + hostname + port; không ghi userinfo, path, query hoặc fragment."""
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or "invalid-host"
        port = f":{parsed.port}" if parsed.port else ""
        return f"{parsed.scheme}://{host}{port}"
    except ValueError:
        return "(URL không hợp lệ)"


class PublicRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Không theo redirect nếu đích không còn là địa chỉ công khai."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _public_url_ok(newurl):
            raise urllib.error.URLError("redirect target is not a public HTTP(S) address")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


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


def probe(url: str, timeout: float = 20.0) -> tuple[str, str]:
    if not _public_url_ok(url):
        return "BLOCKED", "URL không hợp lệ hoặc không phải địa chỉ công khai"
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    opener = urllib.request.build_opener(PublicRedirectHandler())
    try:
        with opener.open(req, timeout=timeout) as resp:
            if not _public_url_ok(resp.geturl()):
                return "BLOCKED", "redirect cuối không phải địa chỉ công khai"
            status = str(resp.status)
            body = resp.read(MAX_BYTES)
    except urllib.error.HTTPError as e:
        return str(e.code), "-"
    except Exception as e:  # mạng, TLS, timeout hoặc redirect bị chặn
        return "ERR", type(e).__name__
    items = count_feed_items(body)
    return status, "không phải RSS/Atom" if items is None else str(items)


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
