"""World Bank Cambodia News JSON API fetcher (free public search API).

Endpoint: https://search.worldbank.org/api/v2/news?format=json&count_exact=Cambodia&rows=10&srt=lnchdt&order=desc
Provides exact UTC publication timestamps (lnchdt) and canonical URLs without HTML scraping.
"""
from __future__ import annotations

import hashlib
import time
from typing import Any

import item_time

HOST = "search.worldbank.org"
API_URL = "https://search.worldbank.org/api/v2/news?format=json&count_exact=Cambodia&rows=10&srt=lnchdt&order=desc"


def is_wb_api(url: str) -> bool:
    return HOST in (url or "") and "/api/v2/news" in (url or "")


def _cdata_str(val: Any) -> str:
    if isinstance(val, dict):
        return str(val.get("cdata!") or "").strip()
    return str(val or "").strip()


def _normalize_url(url: str) -> str:
    u = str(url or "").strip()
    if u.startswith("http://www.worldbank.org/"):
        return "https://" + u[len("http://"):]
    return u


def _lang_code(lang_name: str) -> str:
    low = str(lang_name or "").strip().lower()
    if low == "khmer":
        return "km"
    if low == "english":
        return "en"
    if low == "french":
        return "fr"
    if low == "chinese":
        return "zh"
    return "en"


def parse_documents(payload: dict[str, Any], source_name: str = "Ngân hàng Thế giới – Campuchia (API)") -> list[dict[str, Any]]:
    """Parse World Bank v2 news JSON payload into Newsbot item dicts."""
    docs = payload.get("documents") if isinstance(payload, dict) else None
    if not isinstance(docs, dict):
        return []
    now = time.time()
    items: list[dict[str, Any]] = []
    for key, doc in docs.items():
        if key == "facets" or not isinstance(doc, dict):
            continue
        title = _cdata_str(doc.get("title"))
        link = _normalize_url(str(doc.get("url") or ""))
        if not title or not link.startswith(("http://", "https://")):
            continue
        descr = _cdata_str(doc.get("descr") or doc.get("abstract"))
        conttype = str(doc.get("conttype") or "").strip()
        desc = f"[{conttype}] {descr}".strip() if conttype and descr else (descr or conttype)
        raw_time = str(doc.get("lnchdt") or doc.get("upd_dt") or "").strip() or None
        it: dict[str, Any] = {
            "id": hashlib.sha1(link.encode("utf-8")).hexdigest()[:16],
            "title": title,
            "link": link,
            "desc": desc[:500],
            "source": source_name,
            "domain": "worldbank.org",
            "gnews": False,
            "vn": False,
            "lang": _lang_code(str(doc.get("lang") or "")),
            "official": True,
        }
        item_time.stamp_feed_entry(it, raw_time, None, now)
        items.append(it)
    return items


def fetch_items(http_get: Any, url: str = API_URL, source_name: str = "Ngân hàng Thế giới – Campuchia (API)") -> list[dict[str, Any]]:
    """Fetch World Bank Cambodia news items via public JSON API."""
    r = http_get(url, timeout=20, headers={"Accept": "application/json"})
    r.raise_for_status()
    return parse_documents(r.json(), source_name=source_name)
