"""Primary PDF text extraction and item enrichment for official/watchlist documents."""
from __future__ import annotations

import inspect
import io
import re
from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse

MAX_PDF_BYTES = 5 * 1024 * 1024
MAX_PDF_PAGES = 5
MAX_PDF_CHARS = 4000

_PDF_URL_RE = re.compile(r"\.pdf(?:$|\?)", re.IGNORECASE)


def is_pdf_url(url: str) -> bool:
    """Return True when the URL points to a PDF document."""
    raw = (url or "").strip()
    if not raw:
        return False
    try:
        parsed = urlparse(raw)
    except ValueError:
        return False
    return parsed.scheme.lower() in ("http", "https") and bool(_PDF_URL_RE.search(parsed.path))


def extract_pdf_text(
    pdf_bytes: bytes,
    *,
    max_pages: int = MAX_PDF_PAGES,
    max_chars: int = MAX_PDF_CHARS,
) -> dict[str, Any]:
    """Extract clean text and page-level excerpts from PDF bytes."""
    if not pdf_bytes:
        return {"text": "", "page_count": 0, "pages_extracted": 0, "citations": []}
    try:
        from pypdf import PdfReader
    except ImportError:
        return {"text": "", "page_count": 0, "pages_extracted": 0, "citations": []}

    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
        if getattr(reader, "is_encrypted", False):
            return {"text": "", "page_count": 0, "pages_extracted": 0, "citations": []}
        total_pages = len(reader.pages)
    except Exception:
        return {"text": "", "page_count": 0, "pages_extracted": 0, "citations": []}

    chunks: list[str] = []
    citations: list[dict[str, Any]] = []
    total_len = 0

    for idx, page in enumerate(reader.pages[:max_pages], start=1):
        try:
            raw_text = (page.extract_text() or "").strip()
        except Exception:
            continue
        clean_text = " ".join(raw_text.split())
        if not clean_text:
            continue
        remaining = max_chars - total_len
        if remaining <= 0:
            break
        excerpt = clean_text[:remaining]
        chunks.append(f"[p.{idx}] {excerpt}")
        citations.append({"page": idx, "excerpt": excerpt[:280]})
        total_len += len(excerpt)

    return {
        "text": "\n".join(chunks),
        "page_count": total_pages,
        "pages_extracted": len(citations),
        "citations": citations,
    }


def _accepts_max_bytes(fetch_bytes: Callable[..., bytes]) -> bool:
    """True when the fetch callback takes an optional ``max_bytes`` keyword (so it can stop early)."""
    try:
        params = inspect.signature(fetch_bytes).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(
        p.kind is inspect.Parameter.VAR_KEYWORD
        or (p.name == "max_bytes" and p.kind in (inspect.Parameter.KEYWORD_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD))
        for p in params
    )


def enrich_pdf_items(
    items: list[dict[str, Any]],
    *,
    fetch_bytes: Callable[..., bytes],
    robots_check: Callable[[str], bool],
    public_check: Callable[[str], bool],
    max_items: int = 2,
    max_bytes: int = MAX_PDF_BYTES,
) -> int:
    """Enrich PDF items with extracted primary-document text while respecting robots.txt."""
    enriched = 0
    attempts = 0
    max_attempts = max_items * 3   # PDF lỗi cũng tốn thời gian tải
    # Pass the size cap to callbacks that support it so oversized PDFs are not fully downloaded;
    # plain fetch_bytes(url) callbacks keep working and are still checked after download.
    pass_cap = _accepts_max_bytes(fetch_bytes)
    for item in items:
        if enriched >= max_items or attempts >= max_attempts:
            break
        if not isinstance(item, dict):
            continue
        url = str(item.get("link") or "").strip()
        if not is_pdf_url(url):
            continue
        if item.get("full_text"):
            continue
        if not public_check(url) or not robots_check(url):
            continue
        attempts += 1
        try:
            raw = fetch_bytes(url, max_bytes=max_bytes) if pass_cap else fetch_bytes(url)
        except Exception:
            continue
        if not raw or len(raw) > max_bytes:
            continue
        try:
            parsed = extract_pdf_text(raw)
        except Exception:
            continue
        text = str(parsed.get("text") or "").strip()
        if not text:
            continue
        item["full_text"] = text
        item["pdf_page_count"] = int(parsed.get("page_count") or 0)
        item["pdf_citations"] = parsed.get("citations") or []
        desc = str(item.get("desc") or "").strip()
        if not desc or desc.startswith("["):
            item["desc"] = text[:500]
        enriched += 1
    return enriched
