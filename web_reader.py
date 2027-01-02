"""
Đọc KÊNH TELEGRAM CÔNG KHAI qua trang web t.me/s/<tên kênh> – không cần tài khoản phụ,
không cần api_id / api_hash / session. Chỉ đọc được kênh công khai (kênh riêng tư thì không).

Trả về cùng dạng với tg_reader.Reader.fetch(): danh sách dict
  {"id": số bài, "ts": giờ (epoch) hoặc None nếu Telegram không cho giờ hợp lệ, "published_raw": chuỗi giờ gốc, "text": nội dung, "photo": có ảnh/tệp không, "channel": tên kênh}
"""
import html
import logging
import re
import threading
import time
from datetime import datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse

import requests

log = logging.getLogger("newsbot")
_WEB_SEM = threading.Semaphore(4)


class WebReaderRateLimitError(RuntimeError):
    """Lỗi HTTP 429 từ t.me/s/, kèm retry_after để mark_fail giãn cách đúng."""

    def __init__(self, message, retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after


def _parse_retry_after(headers):
    if not headers or not hasattr(headers, "get"):
        return None
    raw = str(headers.get("Retry-After") or headers.get("retry-after") or "").strip()
    if not raw:
        return None
    try:
        return max(0.0, float(raw))
    except ValueError:
        try:
            dt = parsedate_to_datetime(raw)
            return max(0.0, dt.timestamp() - time.time())
        except Exception:
            return None

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/124.0 Safari/537.36")

_WRAP = re.compile(r'<div class="tgme_widget_message_wrap')
_POST = re.compile(r'data-post="([^"/]+)/(\d+)"')
# bỏ div trích dẫn bài được trả lời (js-message_reply_text), nếu không tin trả lời mang nội dung bài cũ
_TEXT = re.compile(r'<div class="tgme_widget_message_text(?![^"]*reply_text)[^"]*"[^>]*>(.*?)</div>', re.DOTALL)
_TIME = re.compile(r'<time[^>]*datetime="([^"]+)"')
_TITLE = re.compile(r'<div class="tgme_channel_info_header_title"[^>]*>(.*?)</div>', re.DOTALL)
_DOC_TITLE = re.compile(r'tgme_widget_message_document_title[^>]*>([^<]+)<')
_MEDIA = re.compile(r'tgme_widget_message_(?:photo_wrap|video|document|roundvideo)')

_LINK = re.compile(r'<a\b[^>]*href=["\'](https?://[^"\']+)["\']', re.IGNORECASE)
_PREFERRED_LINK_DOMAINS = {
    "kiripostmedia": ("kiripo.st", "kiripost.com"),
    "kiripostkhmer": ("kiripo.st", "kiripost.com"),
    "thephnompenhpost": ("phnompenhpost.com",),
}


def _preferred_article_link(text_html, username):
    """Return a publisher article link from the Telegram post, not the t.me post URL."""
    domains = _PREFERRED_LINK_DOMAINS.get(username.lower(), ())
    if not domains:
        return None
    for raw_url in _LINK.findall(text_html or ""):
        url = html.unescape(raw_url).strip()
        try:
            host = (urlparse(url).hostname or "").lower()
        except ValueError:
            continue
        if any(host == domain or host == "www." + domain for domain in domains):
            return url
    return None



def _clean(frag):
    frag = re.sub(r"<br\s*/?>", "\n", frag)
    frag = re.sub(r"<[^>]+>", "", frag)
    frag = html.unescape(frag)
    return "\n".join(l.strip() for l in frag.splitlines()).strip()


def fetch(username, limit=25, timeout=20):
    """Tải trang t.me/s/<username> và trả về tối đa `limit` bài mới nhất (cũ -> mới)."""
    username = username.lstrip("@")
    with _WEB_SEM:
        r = requests.get(f"https://t.me/s/{username}", headers={"User-Agent": UA}, timeout=timeout)
    if r.status_code == 429:
        retry_after = _parse_retry_after(getattr(r, "headers", None))
        raise WebReaderRateLimitError(f"t.me/s/{username} trả về HTTP 429", retry_after=retry_after)
    if r.status_code != 200:
        raise RuntimeError(f"t.me/s/{username} trả về HTTP {r.status_code}")
    page = r.text
    m = _TITLE.search(page)
    channel = _clean(m.group(1)) if m else username
    parts = _WRAP.split(page)[1:]
    if not parts:
        # kênh riêng tư / không có bản xem trước công khai
        raise RuntimeError(f"@{username}: không có bản xem trước công khai (kênh riêng tư hoặc không tồn tại)")
    out = []
    for block in parts:
        pm = _POST.search(block)
        if not pm or pm.group(1).lower() != username.lower():
            continue
        tm = _TEXT.search(block)
        text = _clean(tm.group(1)) if tm else ""
        dm = _DOC_TITLE.search(block)
        doc_title = _clean(dm.group(1)) if dm else ""
        is_pdf = doc_title.lower().endswith(".pdf")
        if not text and is_pdf:
            text = doc_title   # 19/12: tệp PDF không chú thích vẫn được nhận, tên tệp làm tiêu đề
        if not text:
            continue
        t = _TIME.search(block)
        # Giờ đăng do Telegram cung cấp (ISO có múi giờ). Thiếu/sai/không có múi giờ -> ts = None để bot dùng lúc phát hiện;
        # không tự đoán múi giờ máy chủ và không thay bằng giờ hiện tại ở đây.
        raw_time = t.group(1) if t else None
        ts = None
        if raw_time:
            try:
                parsed = datetime.fromisoformat(raw_time)
                ts = parsed.timestamp() if parsed.tzinfo is not None else None
            except ValueError:
                ts = None
        item = {"id": int(pm.group(2)), "ts": ts, "published_raw": raw_time, "text": text, "photo": bool(_MEDIA.search(block)),
                "pdf": is_pdf, "channel": channel, "verified": False}
        article_url = _preferred_article_link(tm.group(1), username) if tm else None
        if article_url:
            item["url"] = article_url
        out.append(item)
    return out[-limit:]
