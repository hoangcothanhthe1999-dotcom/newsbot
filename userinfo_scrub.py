"""Che thông tin xác thực trong URL ("user:pass@host") trước khi ghi ra đĩa hoặc log (GD13-C R3, GD13-D).

Module độc lập, KHÔNG có tác dụng phụ khi import (không đọc env, không mở tệp), để bot.py, script migration
và test dùng chung. Chỉ đổi chuỗi ĐƯỢC GHI RA; id bài, canonical URL, trace_id vẫn tính từ link gốc trong bộ nhớ.

Khoá dict: GD13-D che cả khoá. Hai khoá khác nhau chỉ vì userinfo (cùng host/đường dẫn) sau khi che sẽ trùng nhau
và được gộp (xem `scrub_userinfo_obj`); số lần gộp nằm ở `SCRUB_STATS["key_collisions"]`.
"""
import re
from typing import Any

# Chỉ đổi chuỗi ĐƯỢC GHI RA; URL không có userinfo giữ nguyên từng ký tự.
URL_USERINFO_RE = re.compile(r"(?i)\b([a-z][a-z0-9+.\-]*://)[^/?#\s\"'<>]*@")
# URL hỏng: mật khẩu chứa "/" chưa mã hoá làm urlparse cắt sai (phần "user:pa" bị coi là host:port không hợp lệ)
URL_USERINFO_BROKEN_RE = re.compile(
    r"(?i)\b([a-z][a-z0-9+.\-]*://)[^/?#@\s\"'<>:\[\]]+:[^\d/?#@\s\"'<>\]][^?#\s\"'<>]*@")

SCRUB_STATS = {"key_collisions": 0}


def strip_userinfo_text(s):
    """Bỏ 'user:pass@' khỏi mọi URL trong chuỗi; URL không có userinfo giữ nguyên từng ký tự."""
    if not isinstance(s, str) or "@" not in s:
        return s
    s = URL_USERINFO_RE.sub(r"\1", s)
    return URL_USERINFO_BROKEN_RE.sub(r"\1", s)


def _merge(a: Any, b: Any) -> Any:
    """Gộp hai giá trị của hai khoá trùng sau khi che: dict gộp đệ quy, các trường hợp khác giữ `a` (không mất khoá nào)."""
    if isinstance(a, dict) and isinstance(b, dict):
        for k, v in b.items():
            a[k] = _merge(a[k], v) if k in a else v
    return a


def scrub_userinfo_obj(o: Any) -> Any:
    """Bản sao của cấu trúc JSON với userinfo bị bỏ khỏi mọi giá trị chuỗi VÀ mọi khoá dict kiểu chuỗi.

    - tuple → list (như JSON); số, bool, None giữ nguyên; đối tượng gốc không bị sửa.
    - Khoá trùng sau khi che: giá trị gộp (dict gộp đệ quy; xung đột lá giữ bản của khoá vốn đã sạch, nếu không thì bản đến trước).
    """
    if isinstance(o, str):
        return strip_userinfo_text(o)
    if isinstance(o, dict):
        out, clean = {}, {}
        for k, v in o.items():
            nk = strip_userinfo_text(k) if isinstance(k, str) else k
            nv = scrub_userinfo_obj(v)
            if nk in out:
                SCRUB_STATS["key_collisions"] += 1
                if k == nk and not clean[nk]:   # khoá này vốn sạch → ưu tiên giá trị của nó
                    out[nk], clean[nk] = _merge(nv, out[nk]), True
                else:
                    out[nk] = _merge(out[nk], nv)
            else:
                out[nk], clean[nk] = nv, k == nk
        return out
    if isinstance(o, (list, tuple)):
        return [scrub_userinfo_obj(v) for v in o]
    return o
