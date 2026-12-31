"""World Bank Cambodia official JSON API fetchers (free public APIs).

1. AEM Search API (primary live Cambodia news/releases/features/blogs — replaces frozen v2/news):
   POST https://webapi.worldbank.org/aemsite/everything/search
   Filter: countries/any(c: c eq 'Cambodia'), sorted by contentDate desc.
2. Documents & Reports API v3 (official Cambodia Publications & Research reports/briefs):
   GET https://search.worldbank.org/api/v3/wds?format=json&count_exact=Cambodia&majdocty=Publications+%26+Research&rows=10&srt=docdt&order=desc
"""
from __future__ import annotations

import datetime
import hashlib
import time
from typing import Any

import item_time

AEM_HOST = "webapi.worldbank.org"
AEM_API_URL = "https://webapi.worldbank.org/aemsite/everything/search"

WDS_HOST = "search.worldbank.org"
WDS_API_URL = (
    "https://search.worldbank.org/api/v3/wds"
    "?format=json&count_exact=Cambodia&majdocty=Publications+%26+Research&rows=10&srt=docdt&order=desc"
)

# Primary World Bank Cambodia News API (live AEM search; v2/news froze on 2026-06-26).
HOST = AEM_HOST
API_URL = AEM_API_URL

AEM_CAMBODIA_PAYLOAD: dict[str, Any] = {
    "search": "*",
    "top": 20,
    "orderby": "contentDate desc",
    "filter": "countries/any(c: c eq 'Cambodia')",
}

AEM_SKIP_CONTENT_TYPES = frozenset({"event", "wblive event"})

# Maximum gap (days) between document cover date (docdt) and disclosure_date to treat
# disclosure_date as the real publication date (e.g. October-dated report released Oct 20).
# Larger gaps indicate archival re-disclosures (e.g. 2019/2022 docs re-uploaded in 2026).
_WDS_MAX_DISCLOSURE_LAG_DAYS = 35


def is_wb_aem_api(url: str) -> bool:
    u = url or ""
    return AEM_HOST in u and "/aemsite/everything/search" in u


def is_wb_wds_api(url: str) -> bool:
    u = url or ""
    return WDS_HOST in u and "/api/v3/wds" in u


def is_wb_api(url: str) -> bool:
    u = url or ""
    return is_wb_aem_api(u) or is_wb_wds_api(u) or (WDS_HOST in u and "/api/v2/news" in u)


def _cdata_str(val: Any) -> str:
    if isinstance(val, dict):
        return str(val.get("cdata!") or "").strip()
    return str(val or "").strip()


def _normalize_url(url: str) -> str:
    u = str(url or "").strip()
    for prefix in ("http://www.worldbank.org/", "http://documents.worldbank.org/"):
        if u.startswith(prefix):
            return "https://" + u[len("http://"):]
    return u


def _lang_code(lang_name: str) -> str:
    low = str(lang_name or "").strip().lower()
    if low in ("km", "khmer"):
        return "km"
    if low in ("en", "english"):
        return "en"
    if low in ("fr", "french"):
        return "fr"
    if low in ("zh", "chinese"):
        return "zh"
    return "en"


def _parse_iso_utc(raw: str | None) -> datetime.datetime | None:
    if not raw:
        return None
    s = str(raw).strip()
    if not s:
        return None
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc)
    except Exception:
        return None


def _pick_wds_timestamp(docdt_raw: str | None, disclosure_raw: str | None) -> str | None:
    """Use disclosure_date when it represents a timely release of docdt; otherwise keep docdt."""
    doc_s = str(docdt_raw or "").strip() or None
    disc_s = str(disclosure_raw or "").strip() or None
    if not doc_s:
        return disc_s
    if not disc_s:
        return doc_s
    doc_dt = _parse_iso_utc(doc_s)
    disc_dt = _parse_iso_utc(disc_s)
    if doc_dt is not None and disc_dt is not None:
        lag_sec = (disc_dt - doc_dt).total_seconds()
        if 0 <= lag_sec <= _WDS_MAX_DISCLOSURE_LAG_DAYS * 86400:
            return disc_s
    return doc_s


def parse_aem_search(
    payload: dict[str, Any],
    source_name: str = "Ngân hàng Thế giới – Campuchia (API tin tức)",
) -> list[dict[str, Any]]:
    """Parse World Bank AEM everything/search JSON payload into Newsbot item dicts."""
    rows = payload.get("value") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return []
    now = time.time()
    items: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        conttype = str(row.get("contentType") or "").strip()
        if conttype.lower() in AEM_SKIP_CONTENT_TYPES:
            continue
        title = str(row.get("title") or row.get("pageTitle") or row.get("navTitle") or "").strip()
        link = _normalize_url(str(row.get("publishUrl") or row.get("documentUrl") or ""))
        if not title or not link.startswith(("http://", "https://")):
            continue
        descr = str(row.get("description") or "").strip()
        if not descr:
            descr = str(row.get("bodyContent") or "").strip()
        desc = f"[{conttype}] {descr}".strip() if conttype and descr else (descr or conttype)
        raw_time = str(row.get("contentDate") or row.get("disclosureDate") or "").strip() or None
        lang = _lang_code(str(row.get("languageCode") or row.get("language") or ""))
        it: dict[str, Any] = {
            "id": hashlib.sha1(link.encode("utf-8")).hexdigest()[:16],
            "title": title,
            "link": link,
            "desc": desc[:500],
            "source": source_name,
            "domain": "worldbank.org",
            "gnews": False,
            "vn": False,
            "lang": lang,
            "official": True,
        }
        item_time.stamp_feed_entry(it, raw_time, None, now)
        items.append(it)
    return items


def parse_wds_documents(
    payload: dict[str, Any],
    source_name: str = "Ngân hàng Thế giới – Campuchia (Báo cáo WDS)",
) -> list[dict[str, Any]]:
    """Parse World Bank v3 WDS Publications & Research JSON payload into Newsbot item dicts."""
    docs = payload.get("documents") if isinstance(payload, dict) else None
    if not isinstance(docs, dict):
        return []
    now = time.time()
    items: list[dict[str, Any]] = []
    for key, doc in docs.items():
        if key == "facets" or not isinstance(doc, dict):
            continue
        title = " ".join(_cdata_str(doc.get("display_title") or doc.get("title")).split())
        link = _normalize_url(str(doc.get("url") or doc.get("pdfurl") or ""))
        if not title or not link.startswith(("http://", "https://")):
            continue
        descr = " ".join(_cdata_str(doc.get("abstracts") or doc.get("descr") or doc.get("abstract")).split())
        docty = str(doc.get("docty") or doc.get("majdocty") or "").strip()
        desc = f"[{docty}] {descr}".strip() if docty and descr else (descr or docty)
        raw_time = _pick_wds_timestamp(doc.get("docdt"), doc.get("disclosure_date"))
        pdf_url = _normalize_url(str(doc.get("pdfurl") or ""))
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
        if pdf_url.startswith(("http://", "https://")):
            it["pdf"] = True
        item_time.stamp_feed_entry(it, raw_time, None, now)
        items.append(it)
    return items


def parse_documents(payload: dict[str, Any], source_name: str = "Ngân hàng Thế giới – Campuchia (API)") -> list[dict[str, Any]]:
    """Parse World Bank JSON payload (AEM search, WDS v3, or legacy v2 news) into Newsbot items."""
    if not isinstance(payload, dict):
        return []
    if isinstance(payload.get("value"), list):
        return parse_aem_search(payload, source_name=source_name)
    docs = payload.get("documents")
    if not isinstance(docs, dict):
        return []
    now = time.time()
    items: list[dict[str, Any]] = []
    for key, doc in docs.items():
        if key == "facets" or not isinstance(doc, dict):
            continue
        if "display_title" in doc and "lnchdt" not in doc:
            return parse_wds_documents(payload, source_name=source_name)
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


def fetch_items(
    http_get: Any,
    url: str = API_URL,
    source_name: str = "Ngân hàng Thế giới – Campuchia (API tin tức)",
    *,
    http_post: Any = None,
) -> list[dict[str, Any]]:
    """Fetch World Bank Cambodia items via live AEM search POST API or WDS v3 GET API."""
    if is_wb_aem_api(url):
        if http_post is None:
            raise ValueError("http_post is required for World Bank AEM search endpoint")
        r = http_post(
            url,
            timeout=20,
            headers={"Accept": "application/json", "Content-Type": "application/json"},
            json=AEM_CAMBODIA_PAYLOAD,
        )
        r.raise_for_status()
        return parse_aem_search(r.json(), source_name=source_name)
    r = http_get(url, timeout=20, headers={"Accept": "application/json"})
    r.raise_for_status()
    if is_wb_wds_api(url):
        return parse_wds_documents(r.json(), source_name=source_name)
    return parse_documents(r.json(), source_name=source_name)
