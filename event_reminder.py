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
    """Sự kiện diễn ra NGÀY MAI mà chat này chưa được nhắc. Xóa luôn sự kiện đã qua."""
    book = state.get(KEY) or {}
    for key in [k for k, r in book.items() if r["date"] < today.isoformat()]:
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
