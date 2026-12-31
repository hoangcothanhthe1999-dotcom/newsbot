"""Bank of Thailand (BOT) official AEM JSON news fetcher (free public API).

BOT's news listing pages (/en/news-and-media/news.html, /th/news-and-media/news.html)
render via React from AEM selector JSON endpoints allowed by bot.or.th/robots.txt:
- EN: /content/bot/en/news-and-media/news/jcr:content/root/container/newslisting_copy.newsListingResults.10.p0.descending.0.sk0.true.json
- TH: /content/bot/th/news-and-media/news/jcr:content/root/container/newslisting.newsListingResults.10.p0.descending.0.sk0.true.json
Year selector `0` is year-agnostic (returns newest items across all years).
"""
from __future__ import annotations

import hashlib
import re
import time
from typing import Any

import item_time

HOST = "www.bot.or.th"
API_URL_EN = (
    "https://www.bot.or.th/content/bot/en/news-and-media/news/jcr:content/root/container/"
    "newslisting_copy.newsListingResults.10.p0.descending.0.sk0.true.json"
)
API_URL_TH = (
    "https://www.bot.or.th/content/bot/th/news-and-media/news/jcr:content/root/container/"
    "newslisting.newsListingResults.10.p0.descending.0.sk0.true.json"
)

_EN_MONTHS: dict[str, int] = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

_TH_MONTHS: dict[str, int] = {
    "ม.ค.": 1, "มกราคม": 1,
    "ก.พ.": 2, "กุมภาพันธ์": 2,
    "มี.ค.": 3, "มีนาคม": 3,
    "เม.ย.": 4, "เมษายน": 4,
    "พ.ค.": 5, "พฤษภาคม": 5,
    "มิ.ย.": 6, "มิถุนายน": 6,
    "ก.ค.": 7, "กรกฎาคม": 7,
    "ส.ค.": 8, "สิงหาคม": 8,
    "ก.ย.": 9, "กันยายน": 9,
    "ต.ค.": 10, "ตุลาคม": 10,
    "พ.ย.": 11, "พฤศจิกายน": 11,
    "ธ.ค.": 12, "ธันวาคม": 12,
}

_DATE_RE = re.compile(r"^\s*(\d{1,2})\s+([^\s]+)\s+(\d{4})\s*$")


def is_bot_th_api(url: str) -> bool:
    u = url or ""
    return "bot.or.th" in u and ".newsListingResults." in u


def _normalize_url(raw: str) -> str:
    u = str(raw or "").strip()
    if u.startswith("/content/bot/"):
        u = "https://www.bot.or.th/" + u[len("/content/bot/"):]
    elif u.startswith("/"):
        u = "https://www.bot.or.th" + u
    elif u.startswith("http://www.bot.or.th/"):
        u = "https://" + u[len("http://"):]
    return u


def parse_issue_date(raw: str | None) -> str | None:
    """Convert '30 Dec 2026' or Thai Buddhist '30 ธ.ค. 2569' into ISO 'YYYY-MM-DD'."""
    if not raw:
        return None
    s = " ".join(str(raw).strip().split())
    m = _DATE_RE.match(s)
    if not m:
        return None
    day = int(m.group(1))
    mon_token = m.group(2)
    year = int(m.group(3))
    month = _EN_MONTHS.get(mon_token.lower()) or _TH_MONTHS.get(mon_token)
    if not month:
        return None
    if year >= 2400:
        year -= 543
    if not (1990 <= year <= 2100 and 1 <= day <= 31):
        return None
    return f"{year:04d}-{month:02d}-{day:02d}"


def parse_results(
    payload: dict[str, Any],
    source_name: str = "Ngân hàng Trung ương Thái Lan (BOT)",
    *,
    lang: str = "en",
) -> list[dict[str, Any]]:
    """Parse Bank of Thailand AEM newsListingResults JSON into Newsbot item dicts."""
    rows = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return []
    now = time.time()
    items: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        title = " ".join(str(row.get("listingTitle") or row.get("title") or "").split())
        link = _normalize_url(str(row.get("pagePath") or row.get("url") or ""))
        if not title or not link.startswith(("http://", "https://")):
            continue
        rel_no = str(row.get("releaseNumber") or "").strip()
        descr = " ".join(str(row.get("description") or "").split())
        parts = [p for p in (f"Release {rel_no}" if rel_no else "", descr) if p]
        desc = " — ".join(parts) if parts else f"Ngân hàng Trung ương Thái Lan ({str(row.get('issueDt') or '').strip()})"
        iso_date = parse_issue_date(str(row.get("issueDt") or ""))
        it: dict[str, Any] = {
            "id": hashlib.sha1(link.encode("utf-8")).hexdigest()[:16],
            "title": title,
            "link": link,
            "desc": desc[:500],
            "source": source_name,
            "domain": "bot.or.th",
            "gnews": False,
            "vn": False,
            "lang": lang,
            "official": True,
        }
        item_time.stamp_feed_entry(it, iso_date, None, now)
        items.append(it)
    return items


def fetch_items(
    http_get: Any,
    url: str = API_URL_EN,
    source_name: str = "Ngân hàng Trung ương Thái Lan (BOT)",
) -> list[dict[str, Any]]:
    """Fetch Bank of Thailand news items via public AEM JSON endpoint."""
    lang = "th" if "/content/bot/th/" in (url or "") else "en"
    r = http_get(url, timeout=20, headers={"Accept": "application/json"})
    r.raise_for_status()
    return parse_results(r.json(), source_name=source_name, lang=lang)
