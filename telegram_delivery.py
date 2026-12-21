"""Telegram message rendering and batch chunking helpers for Newsbot."""
from __future__ import annotations

import html
import logging
import re
from datetime import datetime

from ai_pipeline import (
    _CATEGORY_DEFAULT,
    _resolve_category,
    _valid_vietnamese_translation,
)
from filter_rules import has_pdf_attachment, is_leader_live_item

_BORDER_A = ("biên giới", "border", "ព្រំដែន", "ชายแดน", "边境", "边界", "frontière", "frontera")
_BORDER_B = (
    "thai", "ថៃ", "ไทย", "泰国", "泰國", "thailand", "siam",
    "campuchia", "cambodia", "កម្ពុជា", "柬埔寨",
)


# "Thái" (nước/quân Thái) theo ranh giới từ, không tính "thái độ", "sinh thái", "trạng thái"…
_THAI_VI_RE = re.compile(r"(?<!\w)(?<!sinh )(?<!trạng )(?<!hình )(?<!động )thái(?!\w)(?! độ)")


def is_border_news_item(it: dict) -> bool:
    """Tin biên giới Campuchia–Thái: có từ 'biên giới' (mọi ngôn ngữ) và nhắc tới Thái hoặc Campuchia."""
    text = (str(it.get("title", "")) + " " + str(it.get("desc", ""))[:300]).lower()
    return any(a in text for a in _BORDER_A) and (any(b in text for b in _BORDER_B) or bool(_THAI_VI_RE.search(text)))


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
) -> str:
    """Render category, publication time, publisher, title, optional summary, and original link."""
    e = html.escape
    info = item_info_fn(it)
    title = str(info.get("title_vi") or "").strip()
    if not _valid_vietnamese_translation(title, it.get("title", "")):
        raise ValueError(f"Chặn gửi tin chưa có tiêu đề tiếng Việt hợp lệ: {it.get('id', '')}")
    if len(title) > 600:
        title = title[:599] + "…"
    link = it.get("real_link") or it["link"]
    if len(link) > 1200:   # link quá dài: bỏ query/fragment, còn dài thì cắt
        link = re.split(r"[?#]", link, maxsplit=1)[0][:1200]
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
    ts_val = it.get("ts")
    if ts_val is None and it.get("published_at") is None:
        ts_val = it.get("first_discovered_at") or it.get("discovered_at")
    try:
        if ts_val is None or isinstance(ts_val, bool):
            raise TypeError("missing timestamp")
        ts_num = float(ts_val)
        _dt = datetime.fromtimestamp(ts_num, tz)
        published = f"{_dt.hour}h{_dt.minute:02d} ({short_ago_fn(ts_num)})"
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        published = "không rõ giờ"
    mark = "[Biên giới] " if is_border_fn(it) else ""
    if has_pdf_attachment(it):
        mark = "📄 Kèm PDF " + mark
    if is_leader_live_item(it):
        mark = "🔴 Trực tiếp " + mark
    sections = []
    category = _resolve_category(it, info)
    if category and category != _CATEGORY_DEFAULT:
        sections.append(e(category))
    sections.append(f"{mark}{published} {source_display} đăng tin: {e(title)}")
    if want_summary:
        summary = str(info.get("summary") or "").strip()
        if summary:
            sections.append(f"📰 Tóm tắt: {e(summary[:900])}")
        comment = str(info.get("comment") or "").strip()
        if comment:
            sections.append(f"💡 Nhận xét: {e(comment[:600])}")
    sections.append(e(link))
    return "\n\n".join(sections)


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
        try:
            item_text = fmt_fn(it, tags, want_summary)
        except Exception as exc:
            logging.getLogger("newsbot").warning("Bỏ một tin không định dạng được (%s): %s", it.get("id", ""), type(exc).__name__)
            continue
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


def render_morning_digest(
    entries: list,
    *,
    item_info_fn,
    importance_fn,
    is_border_fn,
    tz,
    want_summary: bool = False,
    top_n: int = 5,
    limit: int = 3800,
) -> list[tuple[str, list]]:
    """20/12: bản tin sáng 06:00 gom tin thu ban đêm thành MỘT tin nhắn (chỉ tách khi vượt giới hạn Telegram).
    Đầu bản tin là `top_n` tin quan trọng nhất (importance_fn lớn trước), phần còn lại xếp theo chủ đề.
    Mỗi tin một dòng: tiêu đề tiếng Việt có link, nguồn, giờ đăng. Trả [(văn bản, [(it, tags)...])] như
    batch_telegram_items, để chỉ đánh dấu đã gửi các tin nằm trong tin nhắn Telegram đã xác nhận."""
    e = html.escape
    rows = []
    for it, tags in entries:
        info = item_info_fn(it)
        title = str(info.get("title_vi") or "").strip()
        if not _valid_vietnamese_translation(title, it.get("title", "")):
            logging.getLogger("newsbot").warning("Bản tin sáng: bỏ tin chưa có tiêu đề tiếng Việt hợp lệ: %s", it.get("id", ""))
            continue
        rows.append((it, tags, info, title[:300]))
    if not rows:
        return []
    rows.sort(key=lambda r: importance_fn(r[0]), reverse=True)

    def line(it, info, title, rank=None):
        link = it.get("real_link") or it.get("link") or ""
        link = re.split(r"[?#]", link, maxsplit=1)[0][:1200] if len(link) > 1200 else link
        source = str(it.get("source") or it.get("domain") or "").strip()
        try:
            dt = datetime.fromtimestamp(float(it.get("ts")), tz)
            when = f", {dt.hour}h{dt.minute:02d}"
        except (TypeError, ValueError, OverflowError, OSError):
            when = ""
        mark = "[Biên giới] " if is_border_fn(it) else ""
        if has_pdf_attachment(it):
            mark = "📄 " + mark
        head = f"{rank}. " if rank else "• "
        shown = f'<a href="{e(link)}">{e(title)}</a>' if re.match(r"https?://[^\s]+$", link) else e(title)   # link hỏng: chỉ chữ
        text = f'{head}{mark}{shown} ({e(source)}{when})'
        if rank and want_summary:
            summary = str(info.get("summary") or "").strip()
            if summary:
                cut = summary if len(summary) <= 220 else summary[:219].rstrip() + "…"
                text += f"\n   <i>{e(cut)}</i>"
        return text

    blocks: list[tuple[str, list]] = []
    top, rest = rows[:top_n], rows[top_n:]
    if top:
        first = [f"<b>⭐ {len(top)} tin quan trọng nhất</b>"]
        for k, (it, tags, info, title) in enumerate(top, 1):
            blocks.append((("\n".join(first) + "\n" if k == 1 else "") + line(it, info, title, k), [(it, tags)]))
    groups: dict[str, list] = {}
    for it, tags, info, title in rest:
        cat = _resolve_category(it, info) or _CATEGORY_DEFAULT
        groups.setdefault(cat, []).append((it, tags, info, title))
    order = sorted(groups, key=lambda c: (c == _CATEGORY_DEFAULT, -len(groups[c]), c))
    for cat in order:
        name = "TIN KHÁC" if cat == _CATEGORY_DEFAULT else cat
        for k, (it, tags, info, title) in enumerate(groups[cat]):
            prefix = f"\n<b>{e(name)}</b>\n" if k == 0 else ""
            blocks.append((prefix + line(it, info, title), [(it, tags)]))
    header = f"🌙 <b>Bản tin đêm</b>: {len(rows)} tin thu từ chiều qua đến sáng nay\n"
    cont = "🌙 <b>Bản tin đêm (tiếp)</b>\n"
    out: list[tuple[str, list]] = []
    text, group = header, []
    for block, ents in blocks:
        if group and len(text) + 1 + len(block) > limit:
            out.append((text, group))
            text, group = cont, []
        if not group and text == cont:
            block = block.lstrip("\n")      # tin nhắn tiếp theo: không để dòng trống ngay sau tiêu đề
        text += "\n" + block
        group.extend(ents)
    if group:
        out.append((text, group))
    return out
