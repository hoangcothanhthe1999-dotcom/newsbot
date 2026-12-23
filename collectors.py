"""Collection, metadata extraction, and cross-source enrichment helpers for Newsbot."""
from __future__ import annotations

import html
import json
import re
from datetime import datetime
from html.parser import HTMLParser

from schedule_hours import NIGHT_END_HOUR, NIGHT_START_HOUR


class _MetaAndJsonLdParser(HTMLParser):
    """Extract meta descriptions and JSON-LD script bodies from HTML safely."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta_descriptions: list[str] = []
        self._in_ld_json = False
        self._ld_chunks: list[str] = []
        self.ld_scripts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs if k}
        if t == "meta":
            name = (attr_map.get("name") or attr_map.get("property") or "").strip().lower()
            if name in ("og:description", "description", "twitter:description"):
                content = re.sub(r"\s+", " ", html.unescape(attr_map.get("content", ""))).strip()
                if content:
                    self.meta_descriptions.append(content)
        elif t == "script" and attr_map.get("type", "").strip().lower() == "application/ld+json":
            self._in_ld_json = True
            self._ld_chunks = []

    def handle_data(self, data: str) -> None:
        if self._in_ld_json and data:
            self._ld_chunks.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "script" and self._in_ld_json:
            self._in_ld_json = False
            joined = "".join(self._ld_chunks).strip()
            if joined:
                self.ld_scripts.append(joined)
            self._ld_chunks = []


def _walk_json_ld_text(obj: object) -> list[str]:
    out: list[str] = []
    if isinstance(obj, dict):
        for key in ("articleBody", "description"):
            val = obj.get(key)
            if isinstance(val, str) and val.strip():
                out.append(re.sub(r"\s+", " ", html.unescape(val)).strip())
        for val in obj.values():
            if isinstance(val, (dict, list)):
                out.extend(_walk_json_ld_text(val))
    elif isinstance(obj, list):
        for elem in obj:
            out.extend(_walk_json_ld_text(elem))
    return out


def extract_html_meta_description(raw_html: str, max_chars: int = 1200) -> str:
    """Fallback extractor when trafilatura yields empty/too-short text on JS/SPA pages."""
    if not raw_html or not isinstance(raw_html, str):
        return ""
    parser = _MetaAndJsonLdParser()
    try:
        parser.feed(raw_html[:250_000])
        parser.close()
    except Exception:
        return ""

    candidates: list[str] = []
    for raw_ld in parser.ld_scripts[:5]:
        try:
            parsed = json.loads(raw_ld)
        except Exception:
            continue
        candidates.extend(_walk_json_ld_text(parsed))
    candidates.extend(parser.meta_descriptions)

    best = max((c for c in candidates if len(c) >= 40), key=len, default="")
    return best[:max_chars] if best else ""


def enrich_short_descriptions_from_fetched(
    fetched: dict[str, list[dict]],
    title_tokens_fn,
    similar_fn,
) -> int:
    """Reuse longer descriptions from public `tgch:` items for matching short-desc web items."""
    if not isinstance(fetched, dict):
        return 0
    tg_candidates: list[tuple[set[str], str]] = []
    for key, items in fetched.items():
        if not str(key).startswith("tgch:"):
            continue
        for it in items or []:
            desc = str(it.get("desc") or "").strip()
            title = str(it.get("title") or "").strip()
            if len(desc) >= 80 and title:
                toks = title_tokens_fn(title)
                if toks:
                    tg_candidates.append((toks, desc[:500]))
    if not tg_candidates:
        return 0

    enriched_count = 0
    for key, items in fetched.items():
        if str(key).startswith("tgch:"):
            continue
        for it in items or []:
            if len(str(it.get("desc") or "").strip()) >= 80:
                continue
            title = str(it.get("title") or "").strip()
            if not title:
                continue
            toks = title_tokens_fn(title)
            if not toks:
                continue
            for tg_toks, tg_desc in tg_candidates:
                if similar_fn(toks, tg_toks):
                    it["desc"] = tg_desc
                    enriched_count += 1
                    break
    return enriched_count


def is_night_timestamp(ts: float | None, tz) -> bool:
    """True if timestamp falls in overnight quiet window (21:00 - 06:00 VN time)."""
    if ts is None:
        return False
    try:
        h = datetime.fromtimestamp(float(ts), tz).hour
        return h >= NIGHT_START_HOUR or h < NIGHT_END_HOUR
    except (TypeError, ValueError, OSError, OverflowError):
        return False
