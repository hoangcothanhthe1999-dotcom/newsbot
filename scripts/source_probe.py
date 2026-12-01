"""Thăm dò nguồn: in mã HTTP và số mục RSS/Atom cho từng URL. Không gọi AI, không gửi Telegram."""
from __future__ import annotations

import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

UA = "Mozilla/5.0 (compatible; newsbot-source-probe/1.0)"
MAX_BYTES = 5_000_000


def parse_urls(raw: str) -> list[str]:
    """Tách danh sách URL theo dấu phẩy, khoảng trắng hoặc xuống dòng; chỉ giữ http(s), bỏ trùng."""
    out: list[str] = []
    for part in raw.replace(",", " ").split():
        if part.startswith(("http://", "https://")) and part not in out:
            out.append(part)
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
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = str(resp.status)
            body = resp.read(MAX_BYTES)
    except urllib.error.HTTPError as e:
        return str(e.code), "-"
    except Exception as e:  # mạng, TLS, timeout
        return "ERR", type(e).__name__
    items = count_feed_items(body)
    return status, "không phải RSS/Atom" if items is None else str(items)


def main(argv: list[str]) -> int:
    urls = parse_urls(" ".join(argv))
    if not urls:
        print("Không có URL http(s) hợp lệ.")
        return 1
    print("HTTP\tSỐ MỤC\tURL")
    for url in urls:
        status, items = probe(url)
        print(f"{status}\t{items}\t{url}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
