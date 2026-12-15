"""Telegram message rendering and batch chunking helpers for Newsbot."""
from __future__ import annotations

import html
from datetime import datetime
from urllib.parse import urlparse

import event_time
from ai_pipeline import (
    _CATEGORY_DEFAULT,
    _resolve_category,
    _valid_vietnamese_translation,
)

_BORDER_A = ("biên giới", "border", "ព្រំដែន", "ชายแดน", "边境", "边界", "frontière", "frontera")
_BORDER_B = (
    "thái", "thai", "ថៃ", "ไทย", "泰国", "泰國", "thailand", "siam",
    "campuchia", "cambodia", "កម្ពុជា", "柬埔寨",
)


def is_border_news_item(it: dict) -> bool:
    """Tin biên giới Campuchia–Thái: có từ 'biên giới' (mọi ngôn ngữ) và nhắc tới Thái hoặc Campuchia."""
    text = (str(it.get("title", "")) + " " + str(it.get("desc", ""))[:300]).lower()
    return any(a in text for a in _BORDER_A) and any(b in text for b in _BORDER_B)


def _publisher_time_zone_label(it: dict) -> str:
    host = (urlparse(str(it.get("real_link") or it.get("link") or "")).hostname or "").lower()
    if host.endswith(".kh"):
        return "giờ Campuchia"
    if host.endswith(".th"):
        return "giờ Thái Lan"
    if host.endswith(".vn"):
        return "giờ Việt Nam"
    return "giờ VN"


def render_telegram_item(
    it: dict,
    tags,
    want_summary: bool,
    *,
    item_info_fn,
    item_tier_fn,
    short_ago_fn,
    is_border_fn,
    tz,
    event_cache=None,
    pub_date_fn=None,
) -> str:
    """Render title, verified publisher-page source time, event time, summary, and original link."""
    e = html.escape
    info = item_info_fn(it)
    title = str(info.get("title_vi") or "").strip()
    if not _valid_vietnamese_translation(title, it.get("title", "")):
        raise ValueError(f"Chặn gửi tin chưa có tiêu đề tiếng Việt hợp lệ: {it.get('id', '')}")
    link = it.get("real_link") or it["link"]
    source = str(it.get("source") or it.get("domain") or "Nguồn không xác định").strip()
    prefixes = ("Báo ", "Hãng tin ", "News agency ")
    if item_tier_fn(it) != 1 and not source.casefold().startswith(tuple(p.casefold() for p in prefixes)):
        source = "Báo " + source
    merged = info.get("merged_sources") or it.get("_merged_sources") or []
    merged_names = []
    for m in merged:
        name = m.get("source") if isinstance(m, dict) else m
        name = str(name or "").strip()
        if name and name.casefold() != source.casefold() and name not in merged_names:
            merged_names.append(name)
    source_display = f"{e(source)} (+ {', '.join(e(n) for n in merged_names[:4])})" if merged_names else e(source)
    mark = "[Biên giới] " if is_border_fn(it) else ""
    sections = []
    category = _resolve_category(it, info)
    if category and category != _CATEGORY_DEFAULT:
        sections.append(e(category))
    sections.append(f"{mark}{e(title)}")
    source_line = f"Nguồn: {source_display}"
    publisher_time = it.get("publisher_published_at")
    publisher_date = it.get("publisher_published_date")
    if isinstance(publisher_time, (int, float)) and not isinstance(publisher_time, bool):
        try:
            dt = datetime.fromtimestamp(float(publisher_time), tz)
            source_line += (
                f" 🕒 Đăng tin: {dt:%d/%m/%Y}, {dt.hour:02d}:{dt.minute:02d} "
                f"({_publisher_time_zone_label(it)})"
            )
        except (ValueError, OverflowError, OSError):
            pass
    elif publisher_date:
        try:
            day = datetime.fromisoformat(str(publisher_date)).date()
            source_line += f" 🕒 Đăng tin: {day:%d/%m/%Y} (nguồn chỉ ghi ngày)"
        except ValueError:
            pass
    sections.append(source_line)
    if event_cache and pub_date_fn:
        pub_date = pub_date_fn(it)
        if pub_date and event_cache.get(it.get("id")):
            event_line = event_time.format_line(event_cache[it["id"]], pub_date, datetime.now(tz).date())
            if event_line:
                sections.append(e(event_line))
    if want_summary:
        summary = str(info.get("summary") or "").strip()
        if summary:
            sections.append(f"📝 Tóm tắt: {e(summary[:900])}")
        comment = str(info.get("comment") or "").strip()
        if comment:
            sections.append(f"💡 Nhận xét: {e(comment[:600])}")
    sections.append(e(link))
    return "\n".join(sections)


def batch_telegram_items(
    entries: list,
    *,
    fmt_fn,
    limit: int = 3600,
    night: bool = False,
    want_summary: bool = False,
) -> list[tuple[str, list]]:
    """Group formatted Telegram items into <= `limit` char messages, returning (text, group)."""
    groups: list[tuple[str, list]] = []
    current_entries: list = []
    current = ""
    for it, tags in entries:
        item_text = fmt_fn(it, tags, want_summary)
        if night:
            header, sep, link = item_text.partition("\n")
            item_text = f"\U0001f319 {header}\n{link}" if sep else f"\U0001f319 {header}"
        separator = "\n\n" if current else ""
        if current and len(current) + len(separator) + len(item_text) > limit:
            groups.append((current, current_entries))
            current_entries, current = [], ""
            separator = ""
        current += separator + item_text
        current_entries.append((it, tags))
    if current:
        groups.append((current, current_entries))
    return groups
