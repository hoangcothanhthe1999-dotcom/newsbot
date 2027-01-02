"""
Đọc tin từ KÊNH TELEGRAM công khai (Thủ tướng, Bộ Ngoại giao, Bộ Quốc phòng, Fresh News…).

Bot Telegram thường không đọc được kênh của người khác, nên phần này dùng thư viện Telethon với
một TÀI KHOẢN TELEGRAM PHỤ đóng vai "người đọc" (chỉ đọc, không nhắn tin cho ai).

Cài đặt 1 lần:
  1. Vào https://my.telegram.org -> API development tools -> tạo app -> lấy api_id, api_hash
  2. Ghi vào file .env:  TG_API_ID=...   TG_API_HASH=...
  3. Nháy đúp DANG_NHAP_TELEGRAM.bat, nhập số điện thoại tài khoản phụ + mã Telegram gửi về
     -> tạo file 3x_reader.session (giữ kín file này, ai có nó là đọc được tài khoản phụ).
"""
import asyncio
import contextlib
import logging
import os
import threading
import time
from typing import Any, cast

log = logging.getLogger("newsbot")

try:
    from telethon import TelegramClient, functions, types
    from telethon.sessions import StringSession
    HAVE_TELETHON = True
except Exception:  # chưa cài telethon
    HAVE_TELETHON = False
    # Mọi chỗ dùng đều đã chặn bằng HAVE_TELETHON; đặt None để Pyright không báo "possibly unbound".
    TelegramClient = functions = types = StringSession = cast(Any, None)


class Reader:
    def __init__(self, api_id, api_hash, session):
        self.api_id, self.api_hash, self.session = int(api_id), api_hash, session
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True, name="tg-reader").start()
        self.client: Any = None
        self.ok = False
        self.error = ""
        self._ents = {}

    def _run(self, coro, timeout: float = 60):
        fut = asyncio.run_coroutine_threadsafe(coro, self.loop)
        try:
            return fut.result(timeout)
        except TimeoutError:
            fut.cancel()   # không để coroutine chạy tiếp sau khi bên gọi đã bỏ
            raise

    async def _connect(self):
        old = self.client
        new_client: Any = TelegramClient(self.session, self.api_id, self.api_hash)
        try:
            await new_client.connect()
            auth = await new_client.is_user_authorized()
        except Exception:
            with contextlib.suppress(Exception):
                await new_client.disconnect()
            raise
        self.client = new_client
        if old is not None and old is not new_client:
            try:
                await old.disconnect()
            except Exception as e:
                log.debug("Không ngắt được client Telegram cũ: %s", type(e).__name__)
        return auth

    def connect(self):
        try:
            self.ok = self._run(self._connect(), 60)
            if not self.ok:
                self.error = "tài khoản phụ chưa đăng nhập – chạy DANG_NHAP_TELEGRAM.bat"
        except Exception as e:
            self.ok, self.error = False, str(e)[:150]
        return self.ok

    async def _entity(self, username, client=None):
        c = client or self.client
        if c is None:
            raise RuntimeError("Telegram client not connected")
        if username not in self._ents:
            self._ents[username] = await c.get_entity(username)
        return self._ents[username]

    async def _fetch(self, username, limit):
        client = self.client
        if client is None:
            raise RuntimeError("Telegram client not connected")
        ent = await self._entity(username, client=client)
        msgs = await client.get_messages(ent, limit=limit)
        out = []
        for m in msgs:
            text = (m.message or "").strip()
            f = getattr(m, "file", None)
            fname = str(getattr(f, "name", "") or "")
            is_pdf = bool(m.document) and (str(getattr(f, "mime_type", "") or "").lower() == "application/pdf"
                                           or fname.lower().endswith(".pdf"))
            if not text and is_pdf:
                text = fname or "Tài liệu PDF"   # 19/12: thông cáo/báo cáo gửi dạng PDF không chú thích vẫn được nhận
            if not text:
                continue
            out.append({"id": m.id, "ts": m.date.timestamp() if m.date and m.date.tzinfo else None,
                        "published_raw": m.date.isoformat() if m.date and m.date.tzinfo else None, "text": text,
                        "photo": bool(m.photo or m.document), "pdf": is_pdf,
                        "channel": getattr(ent, "title", username), "verified": bool(getattr(ent, "verified", False))})
        return out

    def fetch(self, username, limit=25):
        return self._run(self._fetch(username.lstrip("@"), limit), 60)

    async def _search(self, q):
        client = self.client
        if client is None:
            raise RuntimeError("Telegram client not connected")
        res = await client(functions.contacts.SearchRequest(q=q, limit=25))
        out = []
        for ch in res.chats:
            if isinstance(ch, types.Channel) and ch.broadcast and ch.username:
                out.append({"username": ch.username, "title": ch.title, "verified": bool(ch.verified),
                            "members": getattr(ch, "participants_count", None) or 0})
        out.sort(key=lambda x: (not x["verified"], -x["members"]))
        return out

    def search(self, q):
        return self._run(self._search(q), 60)

    async def _info(self, username):
        client = self.client
        if client is None:
            raise RuntimeError("Telegram client not connected")
        ent = await self._entity(username, client=client)
        full = await client(functions.channels.GetFullChannelRequest(ent))
        return {"username": username, "title": ent.title, "verified": bool(getattr(ent, "verified", False)),
                "members": getattr(full.full_chat, "participants_count", 0) or 0}

    def info(self, username):
        return self._run(self._info(username.lstrip("@")), 60)


_reader = None
_lock = threading.Lock()
_last_try = [0.0]
_LOCK_WAIT = 5.0   # luồng khác đang connect() (tới 60 giây): không xếp hàng chờ


def get_reader():
    """Trả về Reader đã đăng nhập, hoặc None nếu chưa cấu hình (không ảnh hưởng phần còn lại của bot)."""
    global _reader
    api_id, api_hash = os.environ.get("TG_API_ID", "").strip(), os.environ.get("TG_API_HASH", "").strip()
    if not (HAVE_TELETHON and api_id and api_hash):
        return None
    if not _lock.acquire(timeout=_LOCK_WAIT):
        r = _reader
        return r if r is not None and r.ok else None
    try:
        if _reader is None:
            base = os.path.dirname(os.path.abspath(__file__))
            session = os.environ.get("TG_SESSION", "").strip()
            if len(session) > 60 and HAVE_TELETHON:   # chuỗi phiên (GitHub Secrets) thay cho file .session
                session = StringSession(session)
            else:
                session = os.path.join(base, session or "3x_reader")
            _reader = Reader(api_id, api_hash, session)
            if _reader.connect():
                log.info("Đã kết nối tài khoản đọc kênh Telegram")
            else:
                log.warning("Chưa đọc được kênh Telegram: %s", _reader.error)
        elif not _reader.ok and time.time() - _last_try[0] > 600:   # thử kết nối lại mỗi 10 phút
            _last_try[0] = time.time()
            _reader.connect()
    finally:
        _lock.release()
    return _reader if _reader.ok else None


def status():
    if not HAVE_TELETHON:
        return "chưa cài thư viện telethon (chạy lại run_windows.bat để tự cài)"
    if not (os.environ.get("TG_API_ID") and os.environ.get("TG_API_HASH")):
        return "chưa cấu hình (thiếu TG_API_ID / TG_API_HASH trong .env)"
    r = get_reader()
    return "đang hoạt động" if r else (_reader.error if _reader else "lỗi")


if __name__ == "__main__":
    # Đăng nhập lần đầu: python tg_reader.py
    import sys
    base = os.path.dirname(os.path.abspath(__file__))
    if os.path.exists(os.path.join(base, ".env")):
        with open(os.path.join(base, ".env"), encoding="utf-8") as fh:
            for line in fh:
                if "=" in line and not line.strip().startswith("#"):
                    k, v = line.strip().split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"'))
    if not HAVE_TELETHON:
        print("Thiếu thư viện telethon. Chạy: pip install telethon")
        sys.exit(1)
    api_id, api_hash = os.environ.get("TG_API_ID"), os.environ.get("TG_API_HASH")
    if "--string" in sys.argv and not (api_id and api_hash):
        api_id = input("Nhập api_id: ").strip()
        api_hash = input("Nhập api_hash: ").strip()
    if not api_id or not api_hash:
        print("Hãy điền TG_API_ID và TG_API_HASH (lấy ở https://my.telegram.org) vào file .env trước.")
        sys.exit(1)
    if "--string" in sys.argv:   # tạo chuỗi phiên để dán vào GitHub Secrets (TG_SESSION), không tạo file
        print("ĐĂNG NHẬP TÀI KHOẢN PHỤ - nhập số điện thoại + mã Telegram gửi về")
        with TelegramClient(StringSession(), int(api_id), api_hash) as c:
            st = c.session.save()
            try:   # chép sẵn vào clipboard (Windows) để Quản lý dán thẳng vào GitHub Secrets
                import subprocess
                subprocess.run("clip", input=st.encode("utf-16le"), check=True)
                print("\nXONG. Chuỗi phiên đã được CHÉP SẴN vào clipboard (giữ kín, không dán vào chat).")
            except Exception:
                print("\nCHUỖI PHIÊN (giữ kín, chỉ dán vào GitHub Secrets TG_SESSION):\n" + st)
        sys.exit(0)
    session = os.path.join(base, os.environ.get("TG_SESSION", "").strip() or "3x_reader")
    print("ĐĂNG NHẬP TÀI KHOẢN TELEGRAM PHỤ (chỉ dùng để đọc kênh tin)")
    with TelegramClient(session, int(api_id), api_hash) as c:
        me = c.get_me()
        print(f"Xong! Đã đăng nhập: {me.first_name} ({me.phone}). File phiên: {session}.session")
