"""Che thông tin xác thực trong URL ("user:pass@host") trước khi ghi ra đĩa hoặc log (GD13-C R3, GD13-D).

Module độc lập, KHÔNG có tác dụng phụ khi import (không đọc env, không mở tệp), để bot.py, script migration
và test dùng chung. Chỉ đổi chuỗi ĐƯỢC GHI RA; id bài, canonical URL, trace_id vẫn tính từ link gốc trong bộ nhớ.

Khoá dict: GD13-D che cả khoá. Hai khoá khác nhau chỉ vì userinfo (cùng host/đường dẫn) sau khi che sẽ trùng nhau
và được gộp xác định (xem `_merge`); số khoá trùng ở `SCRUB_STATS["key_collisions"]`, số trường xung đột ở
`SCRUB_STATS["conflict_fields"]`, giá trị bị thay thế nằm trong `SCRUB_CONFLICTS` (không bị mất).
"""
import re
from typing import Any, cast

# Chỉ đổi chuỗi ĐƯỢC GHI RA; URL không có userinfo giữ nguyên từng ký tự.
URL_USERINFO_RE = re.compile(r"(?i)\b([a-z][a-z0-9+.\-]*://)[^/?#\s\"'<>]*@")
# URL hỏng: mật khẩu chứa "/" chưa mã hoá làm urlparse cắt sai (phần "user:pa" bị coi là host:port không hợp lệ)
URL_USERINFO_BROKEN_RE = re.compile(
    r"(?i)\b([a-z][a-z0-9+.\-]*://)[^/?#@\s\"'<>:\[\]]+:[^\d/?#@\s\"'<>\]][^?#\s\"'<>]*@")

# URL KHÔNG scheme (GD13-E1): "user:pass@host/path", "user:pass@host:8443", "src:user:pass@host/x".
# Chỉ nhận khi MỌI điều kiện sau đúng (để không đụng văn bản thường, email, "medium.com/@abc", "mailto:a@b.c"):
#  - bắt đầu ở đầu chuỗi hoặc sau khoảng trắng / dấu nháy / "(" "[" "<" "," ";" (KHÔNG sau "=", nên tham số query không bị chạm);
#  - có dạng "user:pass@" (BẮT BUỘC có ":"; "user", "pass" không chứa khoảng trắng và "/" "?" "#"; "pass" được chứa nhiều "@");
#  - sau "@" cuối cùng là một HOST hợp lệ (tên miền có dấu chấm, localhost, IPv4, [IPv6], hoặc "tên:cổng"), rồi ranh giới từ.
# Tiền tố khoá nội bộ "src:" / "px:" được giữ nguyên.
_HOST = (r"(?:\[[0-9A-Fa-f:.]+\](?::\d{1,5})?"
         r"|(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.)+[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?::\d{1,5})?"
         r"|localhost(?::\d{1,5})?"
         r"|[A-Za-z][A-Za-z0-9-]*:\d{1,5})")
URL_USERINFO_SCHEMELESS_RE = re.compile(
    r"(?<![^\s\"'(\[<,;])(?P<pre>(?:src|px):)?"
    r"(?P<user>[^\s/?#@:\"'<>()\[\],;]+):(?P<pw>[^\s/?#\"'<>]*)@"
    r"(?=(?P<host>" + _HOST + r")(?![\w@-]))")
# Nhãn thường đứng trước email ("Email:a@b.com"): chỉ bỏ qua ở dạng TRẦN (không có /path, ?query, #frag, :cổng sau host).
_BARE_LABELS = frozenset({"mailto", "mail", "email", "e-mail", "to", "from", "cc", "bcc", "reply-to", "sender", "contact",
                          "tel", "sip", "sips", "xmpp", "sms", "skype", "lienhe"})

SCRUB_STATS = {"key_collisions": 0}


def has_userinfo(text) -> bool:
    """True nếu `strip_userinfo_text` sẽ đổi chuỗi (còn 'user:pass@' có hoặc không có scheme)."""
    return isinstance(text, str) and "@" in text and strip_userinfo_text(text) != text


def _schemeless_sub(m):
    text = m.string
    has_tail = (m.end() < len(text) and text[m.end()] in "/?#") or ":" in m.group("host").rpartition("]")[2]
    if not has_tail:
        user = m.group("user").lower()
        if user in _BARE_LABELS or (len(user) == 1 and user.isalpha() and m.group("pw").startswith("\\")):
            return m.group(0)          # "Email:a@b.com", "C:\\x@host" -> không phải userinfo
    return m.group("pre") or ""


def strip_userinfo_text(s):
    """Bỏ 'user:pass@' khỏi mọi URL trong chuỗi (có hoặc KHÔNG có scheme); văn bản/URL không có userinfo giữ nguyên từng ký tự."""
    if not isinstance(s, str) or "@" not in s:
        return s
    s = URL_USERINFO_RE.sub(r"\1", s)
    s = URL_USERINFO_BROKEN_RE.sub(r"\1", s)
    return URL_USERINFO_SCHEMELESS_RE.sub(_schemeless_sub, s)


# ---- Gộp khoá trùng sau khi che (GD13-E2) -----------------------------------------------------------------------
# Hai khoá khác nhau chỉ vì userinfo trở thành MỘT khoá. Quy tắc (xác định, KHÔNG phụ thuộc thứ tự khoá, không ghi nhận giá trị nhạy cảm):
#  1. Thứ tự xử lý: khoá vốn đã sạch trước, rồi theo thứ tự chữ của khoá gốc.
#  2. Hai giá trị bằng nhau -> giữ một. Hai dict -> hợp khoá, đệ quy (không khoá nào bị mất).
#  3. Xung đột theo nhóm state đã biết (đường dẫn bắt đầu bằng tên nhóm):
#       health / resolved: mỗi giá trị là MỘT bản ghi nguyên khối -> bản có `last_attempt` / `at` mới hơn thắng (không trộn trường);
#       pg  (link -> giờ thấy lần đầu): lấy giờ SỚM nhất (bài đã thấy không trở thành "mới hơn");
#       pg_sig (sig -> [born, last_seen]): [min born, max last_seen];
#       số khác: `since` lấy nhỏ nhất khác 0, còn lại lấy lớn nhất; bool: OR; None thua giá trị thật.
#  4. Mọi xung đột lá còn lại hoặc khác kiểu: giữ giá trị của khoá đứng trước, KHÔNG xoá giá trị kia.
# Mỗi lần giá trị bị thay thế đều được ghi vào `SCRUB_CONFLICTS` ({"path": [...], "other": giá trị thua}) và đếm trong
# `SCRUB_STATS["conflict_fields"]`; người gọi (load_state) lưu lại để không mất dữ liệu. Đường dẫn gồm khoá ĐÃ che.
_RECORD_RECENCY = {"health": "last_attempt", "resolved": "at"}
_MIN_FIELDS = frozenset({"since"})
MAX_CONFLICTS = 1000
SCRUB_CONFLICTS: list = []
SCRUB_STATS["conflict_fields"] = 0
SCRUB_STATS["conflicts_overflow"] = 0


def reset_scrub_report() -> None:
    SCRUB_STATS.update(key_collisions=0, conflict_fields=0, conflicts_overflow=0)
    SCRUB_CONFLICTS.clear()


def take_scrub_report() -> dict:
    """Trả {"stats": {...}, "conflicts": [...]} rồi đặt lại bộ đếm."""
    rep = {"stats": dict(SCRUB_STATS), "conflicts": list(SCRUB_CONFLICTS)}
    reset_scrub_report()
    return rep


def _note(path: tuple, other: Any) -> None:
    SCRUB_STATS["conflict_fields"] += 1
    if len(SCRUB_CONFLICTS) < MAX_CONFLICTS:
        SCRUB_CONFLICTS.append({"path": list(path), "other": other})
    else:
        SCRUB_STATS["conflicts_overflow"] += 1


def _num(x: Any) -> float | None:
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def _merge(a: Any, b: Any, path: tuple) -> Any:
    """Gộp hai giá trị của hai khoá trùng (a đứng trước b). Không sửa a, b; xem quy tắc ở đầu mục."""
    if type(a) is type(b) and a == b:
        return a
    group = path[0] if path else None
    if len(path) == 2 and group in _RECORD_RECENCY and isinstance(a, dict) and isinstance(b, dict):
        field = _RECORD_RECENCY[group]
        ta, tb = _num(a.get(field)), _num(b.get(field))
        newer_b = tb is not None and (ta is None or tb > ta)
        win, lose = (b, a) if newer_b else (a, b)
        _note(path, lose)
        return win
    if isinstance(a, dict) and isinstance(b, dict):
        out = dict(a)
        for k, v in b.items():
            out[k] = _merge(out[k], v, (*path, k)) if k in out else v
        return out
    if group == "pg_sig" and len(path) >= 3 and isinstance(a, list) and isinstance(b, list) \
            and len(a) == len(b) == 2 and all(_num(x) is not None for x in (*a, *b)):
        la, lb = cast("list[float]", a), cast("list[float]", b)
        merged = [min(la[0], lb[0]), max(la[1], lb[1])]
        _note(path, b if merged == a else a)
        return merged
    na, nb = _num(a), _num(b)
    if na is not None and nb is not None:
        if group == "pg" or (path and path[-1] in _MIN_FIELDS):
            lo, hi = min(na, nb), max(na, nb)
            merged = lo if (group == "pg" or lo != 0) else hi
        else:
            merged = max(na, nb)
        _note(path, b if merged == na else a)
        return merged
    if isinstance(a, bool) and isinstance(b, bool):
        _note(path, b if (a or b) == a else a)
        return a or b
    if a is None and b is not None:
        _note(path, a)
        return b
    _note(path, b)
    return a


def scrub_userinfo_obj(o: Any, _path: tuple = ()) -> Any:
    """Bản sao của cấu trúc JSON với userinfo (có hoặc KHÔNG có scheme) bị bỏ khỏi mọi giá trị chuỗi VÀ mọi khoá dict kiểu chuỗi.

    - tuple -> list (như JSON); số, bool, None giữ nguyên; đối tượng gốc không bị sửa.
    - Khoá trùng sau khi che: gộp theo `_merge` (xác định, độc lập thứ tự khoá; xung đột được báo cáo, không mất dữ liệu).
    """
    if isinstance(o, str):
        return strip_userinfo_text(o)
    if isinstance(o, dict):
        groups: dict = {}
        for k, v in o.items():
            nk = strip_userinfo_text(k) if isinstance(k, str) else k
            groups.setdefault(nk, []).append((k, v))
        out = {}
        for nk, members in groups.items():
            if len(members) > 1:
                SCRUB_STATS["key_collisions"] += len(members) - 1
                members = sorted(members, key=lambda kv, nk=nk: (kv[0] != nk, str(kv[0])))
            merged = None
            for i, (_k, v) in enumerate(members):
                nv = scrub_userinfo_obj(v, (*_path, nk))
                merged = nv if i == 0 else _merge(merged, nv, (*_path, nk))
            out[nk] = merged
        return out
    if isinstance(o, (list, tuple)):
        return [scrub_userinfo_obj(v, (*_path, "[]")) for v in o]
    return o
