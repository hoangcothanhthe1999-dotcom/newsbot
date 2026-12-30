"""Krungthep Turakij (bangkokbiznews.com): đọc Google News sitemap khai trong robots.txt.

Trang chủ trả HTTP 403 cho runner; /sitemap/latest là kênh toà soạn công bố cho crawler và có giờ đăng chính xác.
"""
from __future__ import annotations

import hashlib
import html
import time
import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import urlparse

import item_time

SITEMAP_URL = "https://www.bangkokbiznews.com/sitemap/latest"
DOMAIN = "bangkokbiznews.com"
MAX_ITEMS = 120
MAX_BYTES = 5_000_000
_NS = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9", "n": "http://www.google.com/schemas/sitemap-news/0.9"}


def is_news_sitemap(url: str) -> bool:
    return (url or "") == SITEMAP_URL


def parse_items(content: bytes, source_name: str) -> list[dict[str, Any]]:
    if len(content) > MAX_BYTES or b"<!DOCTYPE" in content or b"<!ENTITY" in content:
        raise ValueError("sitemap quá lớn hoặc chứa DTD")
    try:
        root = ET.fromstring(content)
    except ET.ParseError as e:
        raise ValueError("sitemap không phải XML hợp lệ") from e
    now = time.time()
    items: list[dict[str, Any]] = []
    for node in root.findall("s:url", _NS):
        link = (node.findtext("s:loc", "", _NS) or "").strip()
        title = " ".join(html.unescape(node.findtext("n:news/n:title", "", _NS) or "").split())
        try:
            host = (urlparse(link).hostname or "").lower()
        except ValueError:
            continue
        if not title or not link.startswith("https://") or host not in (DOMAIN, "www." + DOMAIN):
            continue
        it: dict[str, Any] = {
            "id": hashlib.sha1(link.encode("utf-8")).hexdigest()[:16],
            "title": title, "link": link, "desc": "", "source": source_name,
            "domain": DOMAIN, "gnews": False, "vn": False, "lang": "th",
        }
        raw = (node.findtext("n:news/n:publication_date", "", _NS) or "").strip() or None
        item_time.stamp_feed_entry(it, raw, None, now)
        items.append(it)
        if len(items) >= MAX_ITEMS:
            break
    if not items:
        raise ValueError("sitemap không có bài news hợp lệ")
    return items


def fetch_items(http_get: Any, url: str = SITEMAP_URL, source_name: str = "Krungthep Turakij") -> list[dict[str, Any]]:
    r = http_get(url, timeout=20, headers={"Accept": "application/xml,text/xml"})
    r.raise_for_status()
    return parse_items(r.content, source_name)
