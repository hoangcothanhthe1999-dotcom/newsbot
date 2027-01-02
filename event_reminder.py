"""Nhắc trước một ngày các sự kiện sắp diễn ra, lấy từ tin bot đã gửi (Boss duyệt 24/12/2026).

Chỉ làm việc trên state truyền vào, không tự gửi Telegram. Người gọi giữ khóa state.
"""
from __future__ import annotations

import html
import re
from datetime import date, timedelta
from typing import Any

KEY = "upcoming_events"
MAX_KEPT = 200
MAX_PER_MESSAGE = 8
SEND_FROM_HOUR, SEND_UNTIL_HOUR = 6, 21     # giờ VN, cùng khung gửi tin nóng


def _words(title: str) -> set[str]:
    return set(re.findall(r"\w{3,}", str(title).lower()))


def _same_story(a: str, b: str) -> bool:
    wa, wb = _words(a), _words(b)
    return bool(wa and wb) and len(wa & wb) / min(len(wa), len(wb)) >= 0.6


_RANGE_RE = re.compile(r"(?:từ\s+(?:ngày\s+)?|ngày\s+)(\d{1,2})(?:/(\d{1,2}))?(?:/(\d{4}))?\s*(?:-|–|đến(?:\s+ngày)?)\s*(\d{1,2})/(\d{1,2})(?:/(\d{4}))?", re.IGNORECASE)


def confirmed_day(day: date | None, summary: str, today: date) -> date | None:
    """Ngày dùng để nhắc. Khoảng ngày thì lấy ngày BẮT ĐẦU; tóm tắt không ghi đủ ngày/tháng (chỉ "tháng 1 năm 2027") thì không nhắc.
    28/12: 3/3 mục nhắc cho 29/12 sai vì lấy ngày cuối của hội nghị 27-29/12."""
    if day is None:
        return None
    for m in _RANGE_RE.finditer(summary):
        d1, m1, y1, d2, m2, year = m.groups()
        if (int(d2), int(m2)) != (day.day, day.month):
            continue
        end_year = int(year or day.year)
        start_month = int(m1 or m2)
        if y1:
            start_year = int(y1)
        elif m1 and int(m1) > int(m2):
            start_year = end_year - 1   # khoảng vắt năm: 30/12 đến 02/01 -> tháng 12 thuộc năm trước
        else:
            start_year = end_year
        try:
            start = date(start_year, start_month, int(d1))
        except ValueError:
            return None
        return start if today < start <= day else None
    explicit = re.search(rf"(?<!\d)0?{day.day}(?:/|\s+tháng\s+)0?{day.month}(?!\d)", summary)
    return day if explicit else None


def _wrong_day(day: date, summary: str) -> bool:
    """True nếu tóm tắt cho thấy ngày nhắc sai: là ngày CUỐI của một khoảng, hoặc ngày/tháng đó không hề được nhắc tới."""
    for m in _RANGE_RE.finditer(summary):
        d1, m1, _y1, d2, m2, _year = m.groups()
        if (int(d1), int(m1 or m2)) == (day.day, day.month):
            return False
        if (int(d2), int(m2)) == (day.day, day.month):
            return True
    return not re.search(rf"(?<!\d)0?{day.day}(?:/|\s+tháng\s+)0?{day.month}(?!\d)", summary)


def record(state: dict[str, Any], item_id: str, title: str, link: str, day: date | None,
           chat: str, today: date) -> bool:
    """Ghi sự kiện ở TƯƠNG LAI. Cùng ngày và tiêu đề gần giống thì chỉ giữ một."""
    if day is None or day <= today or not title:
        return False
    book = state.setdefault(KEY, {})
    iso = day.isoformat()
    for rec in book.values():
        if rec["date"] == iso and _same_story(rec["title"], title):
            if chat not in rec["chats"]:
                rec["chats"].append(chat)
            return False
    book[str(item_id)] = {"date": iso, "title": title, "link": link, "chats": [chat], "done": []}
    for key in sorted(book, key=lambda k: book[k]["date"])[MAX_KEPT:]:
        del book[key]
    return True


def due(state: dict[str, Any], chat: str, today: date) -> list[tuple[str, dict[str, Any]]]:
    """Sự kiện diễn ra NGÀY MAI mà chat này chưa được nhắc. Xóa luôn sự kiện đã qua.
    29/12: xóa cả mục ghi TRƯỚC khi có confirmed_day mà tóm tắt không ủng hộ ngày nhắc (bài The Diplomat bị ghi 01/01/2027).
    Tin đã bị dọn khỏi state hoặc không có tóm tắt thì không kiểm được, giữ nguyên."""
    book = state.get(KEY) or {}
    items = state.get("items") or {}
    for key, rec in list(book.items()):
        summary = str((items.get(key) or {}).get("summary") or "")
        if rec["date"] < today.isoformat() or (summary and _wrong_day(date.fromisoformat(rec["date"]), summary)):
            del book[key]
    tomorrow = (today + timedelta(days=1)).isoformat()
    return [(k, r) for k, r in book.items()
            if r["date"] == tomorrow and chat in r["chats"] and chat not in r["done"]][:MAX_PER_MESSAGE]


def message(rows: list[tuple[str, dict[str, Any]]], today: date) -> str:
    day = today + timedelta(days=1)
    lines = [f"🗓 Ngày mai {day.day:02d}/{day.month:02d} (theo tin đã gửi):"]
    for _, rec in rows:
        lines.append(f"• {html.escape(rec['title'])}\n{html.escape(rec['link'])}")
    return "\n".join(lines)
