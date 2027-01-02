"""Che thông tin xác thực trong URL ("user:pass@host") trước khi ghi ra đĩa hoặc log (GD13-C R3, GD13-D).

Module độc lập, KHÔNG có tác dụng phụ khi import (không đọc env, không mở tệp), để bot.py, script migration
và test dùng chung. Chỉ đổi chuỗi ĐƯỢC GHI RA; id bài, canonical URL, trace_id vẫn tính từ link gốc trong bộ nhớ.

Khoá dict: GD13-D che cả khoá. Hai khoá khác nhau chỉ vì userinfo (cùng host/đường dẫn) sau khi che sẽ trùng nhau
và được gộp xác định (xem `_merge`); số khoá trùng ở `SCRUB_STATS["key_collisions"]`, số trường xung đột ở
`SCRUB_STATS["conflict_fields"]`, giá trị bị thay thế nằm trong `SCRUB_CONFLICTS` (không bị mất).
"""
import bisect
import ipaddress
import math
import re
import unicodedata
from typing import Any, cast

import idna

# Chỉ đổi chuỗi ĐƯỢC GHI RA; URL không có userinfo giữ nguyên từng ký tự.
# Parse candidate URL authorities around '@' instead of treating /?# as unconditional
# delimiters: these characters may occur in unescaped userinfo.
_SCHEME = re.compile(r"(?i)\b[a-z][a-z0-9+.\-]*://")
_SCHEME_RELATIVE = re.compile(r"(?<![^\s\"'(\[<,;=])//")
_SCHEMELESS_START = re.compile(
    r"(?<![^\s\"'(\[<,;=])(?P<pre>(?:src|px):)?"
    r"(?P<user>[^\s/?#@=:\"'<>()\[\],;]+):")
_HOST_TAIL = frozenset("/?# \t\r\n\"'<>),;]}")
_AT = re.compile("@")
_COLON = re.compile(":")
_TOKEN_END = re.compile(r"[\s\"'<>]")         # str.isspace() or a quote/angle bracket
_AUTH_END = re.compile(r"[/?#]")
_QUERY_START = re.compile(r"[?#]")
_USER_BAD = re.compile(r"[\s/?#@\"'<>]")
_SCHEME_CHAR = re.compile(r"(?i)[a-z0-9+.\-]")
# Kept for bot.py's legacy compatibility imports; stripping is handled by the parser below.
URL_USERINFO_RE = re.compile(r"(?i)\b([a-z][a-z0-9+.\-]*://)[^/?#\s\"'<>]*@")
URL_USERINFO_BROKEN_RE = re.compile(
    r"(?i)\b([a-z][a-z0-9+.\-]*://)[^/?#@\s\"'<>:\[\]]+:[^\d/?#@\s\"'<>\]][^?#\s\"'<>]*@")
# Nhãn thường đứng trước email ("Email:a@b.com"): chỉ bỏ qua ở dạng TRẦN (không có /path, ?query, #frag, :cổng sau host).
_BARE_LABELS = frozenset({"mailto", "mail", "email", "e-mail", "to", "from", "cc", "bcc", "reply-to", "sender", "contact",
                          "tel", "sip", "sips", "xmpp", "sms", "skype", "lienhe"})

SCRUB_STATS = {"key_collisions": 0}


def has_userinfo(text) -> bool:
    """True nếu `strip_userinfo_text` sẽ đổi chuỗi (còn 'user:pass@' có hoặc không có scheme)."""
    return isinstance(text, str) and "@" in text and strip_userinfo_text(text) != text


def _host_at(text, start, *, allow_bare_unicode=False):
    """Return the end of a validated DNS/IP authority without rewriting it."""
    cursor = start
    host = ascii_host = ""  # chỉ dùng cho host DNS; IPv6 trong ngoặc vuông giữ rỗng
    if cursor < len(text) and text[cursor] == "[":
        close = text.find("]", cursor + 1)
        if close < 0:
            return None
        try:
            ipaddress.IPv6Address(text[cursor + 1:close])
        except ipaddress.AddressValueError:
            return None
        cursor = close + 1
    else:
        host_start = cursor
        # Scan ASCII and Unicode label characters in one pass so an ASCII
        # prefix cannot be accepted before the IDNA validator sees the suffix.
        while cursor < len(text):
            char = text[cursor]
            category = unicodedata.category(char)
            if category[0] in "LN" or category[0] == "M" or char == "-":
                cursor += 1
                continue
            if char in ".\u3002\uff0e\uff61":
                cursor += 1
                continue
            break
        host = text[host_start:cursor]
        if not host:
            return None
        # IDNA UTS #46 nontransitional maps composed/decomposed forms for
        # validation. Strip one root dot for the DNS presentation length cap.
        validation_host = host[:-1] if host.endswith((".", "\u3002", "\uff0e", "\uff61")) else host
        if not validation_host:
            return None
        try:
            ascii_host = idna.encode(
                validation_host, uts46=True, transitional=False, std3_rules=True
            ).decode("ascii")
        except (idna.IDNAError, UnicodeError):
            return None
        labels = ascii_host.split(".")
        if any(not label or len(label.encode("ascii")) > 63 for label in labels):
            return None
        if len(ascii_host.encode("ascii")) > 253:
            return None
        # Numeric dotted hosts must be valid IPv4, not malformed IPv4-looking DNS.
        if all(part.isascii() and part.isdigit() for part in labels):
            try:
                ipaddress.IPv4Address(ascii_host)
            except ipaddress.AddressValueError:
                return None

    has_port = False
    if cursor < len(text) and text[cursor] == ":":
        port_start = cursor + 1
        port_end = port_start
        while port_end < len(text) and "0" <= text[port_end] <= "9":
            port_end += 1
        port = text[port_start:port_end]
        if not port or len(port) > 5 or int(port) > 65535:
            return None
        cursor = port_end
        has_port = True
    if cursor < len(text) and text[cursor] not in _HOST_TAIL:
        return None
    # A bare single Unicode word followed only by prose whitespace is not
    # enough evidence of a schemeless URL authority (for example, "12:30@hội").
    # Keep single-label hosts when the syntax supplies a path/query/fragment,
    # port, or the conventional localhost name.
    if (
        not (start < len(text) and text[start] == "[")
        and "." not in ascii_host
        and not host.endswith((".", "\u3002", "\uff0e", "\uff61"))
        and ascii_host.lower() != "localhost"
        and not allow_bare_unicode
        and not has_port
        and (cursor == len(text) or text[cursor] not in "/?#")
    ):
        return None
    return cursor


def _bare_label_email(user, host_end, text, at_pos=None):
    """Do not treat a contact label followed by a bare email as credentials."""
    if host_end < len(text) and text[host_end] in "/?#":
        return False
    if at_pos is not None:
        host_part = text[at_pos + 1:host_end]
        if re.search(r":\d{1,5}$", host_part):
            return False  # có :port -> không phải email trần (vd mail:pass@host:8080)
    def normalize(value):
        return "".join(
            c for c in unicodedata.normalize("NFKD", value).casefold()
            if not unicodedata.combining(c) and c.isalnum()
        )
    return normalize(user) in {normalize(label) for label in _BARE_LABELS}


class _Scan:
    """Per-call cache (GD17). Every '@' is host-validated at most once per mode and "first '@' with a valid host
    at or after i" is answered by bisect, so a hostile string (many schemes and '@' in one token) costs
    O(n log n) instead of O(n^2). Results are identical to the original character-by-character scan."""

    def __init__(self, text):
        self.text, self.n = text, len(text)
        self.ats = [m.start() for m in _AT.finditer(text)]
        self.colons = [m.start() for m in _COLON.finditer(text)]
        self.stops = [m.start() for m in _TOKEN_END.finditer(text)]
        self.slashes = [m.start() for m in _AUTH_END.finditer(text)]
        self.queries = [m.start() for m in _QUERY_START.finditer(text)]
        self._next = {}

    @staticmethod
    def _first(index, lo, hi):
        k = bisect.bisect_left(index, lo)
        return index[k] if k < len(index) and index[k] < hi else -1

    def token_end(self, i):
        """First whitespace or quote/angle bracket at or after ``i`` (where every original scan stopped)."""
        k = bisect.bisect_left(self.stops, i)
        return self.stops[k] if k < len(self.stops) else self.n

    def authority_end(self, i):
        """R17-3: end of the URL authority that starts at ``i``: the first '/', '?' or '#', or the token end."""
        k = bisect.bisect_left(self.slashes, i)
        end = self.token_end(i)
        return self.slashes[k] if k < len(self.slashes) and self.slashes[k] < end else end

    def query_start(self, lo, hi):
        """First '?' or '#' in [lo, hi), or -1: from there a URL's text is query/fragment, not path."""
        return self._first(self.queries, lo, hi)

    def find_at(self, lo, hi):
        return self._first(self.ats, lo, hi)

    def find_colon(self, lo, hi):
        return self._first(self.colons, lo, hi)

    def _table(self, bare):
        table = self._next.get(bare)
        if table is None:
            ends = [_host_at(self.text, q + 1, allow_bare_unicode=bare) for q in self.ats]
            nxt: list[int | None] = [None] * (len(self.ats) + 1)
            for k in range(len(self.ats) - 1, -1, -1):
                nxt[k] = k if ends[k] is not None else nxt[k + 1]
            table = self._next[bare] = (nxt, ends)
        return table

    def first_valid_at(self, lo, hi, bare):
        """(position, host_end) of the first '@' in [lo, hi) followed by a valid host, else None."""
        k = bisect.bisect_left(self.ats, lo)
        if k >= len(self.ats) or self.ats[k] >= hi:
            return None
        nxt, ends = self._table(bare)
        j = nxt[k]
        if j is None or self.ats[j] >= hi:
            return None
        return self.ats[j], ends[j]


def _credential_end(scan, user_start, colon):
    """Schemeless 'user:pass@host': the first '@' after the colon with a plausible host (the password may hold
    /?# and extra '@'); None for a drive letter, a contact label before a bare email, or no such '@'."""
    text = scan.text
    user = text[user_start:colon]
    if not user:
        return None
    # Windows path ("C:\\users\\a@b.com", "D:/x@y"): drive letter, not credentials.
    if len(user) == 1 and user.isascii() and user.isalpha() and text[colon + 1:colon + 2] in ("\\", "/"):
        return None
    hit = scan.first_valid_at(colon + 1, scan.token_end(colon + 1), bare=False)
    if hit is None or _bare_label_email(user, hit[1], text, at_pos=hit[0]):
        return None
    return hit[0] + 1


def _scheme_credential_end(scan, start):
    """Scheme URL userinfo, including the valid `user@host` form (same result as the GD13-F scan, see _Scan)."""
    text = scan.text
    authority_host_end = _host_at(text, start, allow_bare_unicode=True)
    if authority_host_end is not None and (
        authority_host_end == len(text)
        or text[authority_host_end] in "/?#"
        or (
            "." in text[start:authority_host_end]
            and bool(re.search(r":\d{1,5}$", text[start:authority_host_end]))
            and text[authority_host_end] in _HOST_TAIL
            and scan.find_colon(authority_host_end, scan.token_end(start)) < 0
        )
    ):
        return None
    end = scan.token_end(start)
    first_at = scan.find_at(start, end)
    if first_at >= 0:
        colon = scan.find_colon(start, end)
        if colon < 0 or first_at < colon:
            # No ':' before the first '@': only that '@' can have a valid user (any later one has '@' in its user).
            if first_at > start and not _USER_BAD.search(text, start, first_at):
                hit = scan.first_valid_at(first_at, first_at + 1, bare=True)
                if hit is not None:
                    return hit[0] + 1
        elif colon > start and not _USER_BAD.search(text, start, colon):
            hit = scan.first_valid_at(first_at, end, bare=True)
            # Nếu mật khẩu chứa '@' + dấu câu thuộc _HOST_TAIL (vd P@ss,123@host/path),
            # tiếp tục tìm '@' hợp lệ kế tiếp trước khi gặp /?# để không làm lọt đuôi mật khẩu.
            while hit is not None and hit[1] < end and text[hit[1]] not in "/?#":
                nxt_hit = scan.first_valid_at(hit[0] + 1, end, bare=True)
                if nxt_hit is None:
                    break
                hit = nxt_hit
            if hit is not None:
                return hit[0] + 1
            # Retain the old redaction guarantee for malformed scheme URLs ending at '@'.
            if end == len(text) and text.endswith("@"):
                return end
    return _rfc_authority_userinfo_end(text, start)


def _rfc_authority_userinfo_end(text, start):
    """Fail-closed fallback (GD13-F audit): RFC 3986 authority = up to the first /?# or
    whitespace; userinfo = everything up to the LAST '@' inside it. Applied regardless of
    whether the host validates, so an unusual host (bad port, '_', over-long label,
    malformed IPv4, empty user) never lets 'user:pass@' through to disk or logs."""
    end = start
    while end < len(text) and not (text[end].isspace() or text[end] in "/?#\"'<>"):
        end += 1
    at = text.rfind("@", start, end)
    return at + 1 if at >= 0 else None


def _scheme_matches(text):
    """Same matches as ``_SCHEME.finditer(text)`` without its O(n^2) retries on long [a-z0-9+.-] runs: find each
    '://' and try the regex only at start positions inside the scheme-character run that ends there."""
    out, floor, pos = [], 0, 0
    while True:
        sep = text.find("://", pos)
        if sep < 0:
            return out
        run = sep
        while run > floor and _SCHEME_CHAR.match(text, run - 1):
            run -= 1
        for j in range(run, sep):
            m = _SCHEME.match(text, j)
            if m is not None:
                out.append(m)
                floor = m.end()
                break
        pos = sep + 1


def _strip_userinfo(text):
    scan = _Scan(text)
    spans, blocked = [], []
    for scheme in _scheme_matches(text):
        start = scheme.end()
        end = _scheme_credential_end(scan, start)
        if end is not None:
            spans.append((start, end))
        # R17-3: a schemeless candidate is closed off inside the URL's own authority (the scheme scan above covers it)
        # and inside its query/fragment (GD13-E: "?e=x:y@z.com" is not userinfo); its PATH is open, so
        # "http://x.com/p;g:h@i.com" loses "g:h@" like "x.com/p g:h@i.com" does.
        url_end = scan.token_end(start)
        auth_end = scan.authority_end(start if end is None else end)
        blocked.append((scheme.start(), auth_end))
        query = scan.query_start(auth_end, url_end)
        if query >= 0:
            blocked.append((query, url_end))
    for rel in _SCHEME_RELATIVE.finditer(text):
        start = rel.end()
        if start >= len(text) or text[start].isspace() or text[start] in "/?#\"'<>":
            continue
        end = _scheme_credential_end(scan, start)
        if end is not None:
            spans.append((start, end))
        url_end = scan.token_end(start)
        auth_end = scan.authority_end(start if end is None else end)
        blocked.append((rel.start(), auth_end))
        query = scan.query_start(auth_end, url_end)
        if query >= 0:
            blocked.append((query, url_end))
    ranges = []
    for lo, hi in sorted(blocked):
        if ranges and lo <= ranges[-1][1]:
            ranges[-1][1] = max(ranges[-1][1], hi)
        else:
            ranges.append([lo, hi])
    range_starts = [r[0] for r in ranges]
    for candidate in _SCHEMELESS_START.finditer(text):
        k = bisect.bisect_right(range_starts, candidate.start()) - 1
        if k >= 0 and candidate.start() < ranges[k][1]:
            continue
        if candidate.group("pre") and text[candidate.end():candidate.end() + 2] == "//":
            continue
        start, colon = candidate.start("user"), candidate.end() - 1
        end = _credential_end(scan, start, colon)
        if end is not None:
            spans.append((start, end))
    # GD17: remove right to left in POSITION order, overlapping spans merged. The old code removed scheme spans and
    # schemeless spans as two separately ordered groups, so a schemeless credential before a scheme URL shifted
    # the indices: the second password stayed in the output and unrelated text was cut.
    merged = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    for start, end in reversed(merged):
        text = text[:start] + text[end:]
    return text


def strip_userinfo_text(s):
    """Bỏ 'user:pass@' khỏi mọi URL trong chuỗi (có hoặc KHÔNG có scheme); văn bản/URL không có userinfo giữ nguyên từng ký tự."""
    if not isinstance(s, str) or "@" not in s:
        return s
    return _strip_userinfo(s)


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
MAX_CONFLICTS = 1000   # GD13-F E2: giới hạn TÍCH LŨY của state["scrub_conflicts"] (không chỉ một lần scrub)
SCRUB_CONFLICTS: list = []
SCRUB_STATS["conflict_fields"] = 0
SCRUB_STATS["conflicts_overflow"] = 0
# Báo cáo mặc định (tương thích ngược). Đường state của bot.py truyền `report=` riêng cho từng lần gọi để
# luồng ghi decisions (ThreadPoolExecutor) không trộn hoặc xoá báo cáo của load_state/save_state (GD13-F E2).
_GLOBAL_REPORT = {"stats": SCRUB_STATS, "conflicts": SCRUB_CONFLICTS}


def new_scrub_report() -> dict:
    return {"stats": {"key_collisions": 0, "conflict_fields": 0, "conflicts_overflow": 0}, "conflicts": []}


def reset_scrub_report() -> None:
    SCRUB_STATS.update(key_collisions=0, conflict_fields=0, conflicts_overflow=0)
    SCRUB_CONFLICTS.clear()


def take_scrub_report() -> dict:
    """Trả {"stats": {...}, "conflicts": [...]} rồi đặt lại bộ đếm."""
    rep = {"stats": dict(SCRUB_STATS), "conflicts": list(SCRUB_CONFLICTS)}
    reset_scrub_report()
    return rep


def _note(path: tuple, other: Any, report: dict) -> None:
    report["stats"]["conflict_fields"] += 1
    if len(report["conflicts"]) < MAX_CONFLICTS:
        report["conflicts"].append({"path": list(path), "other": other})
    else:
        report["stats"]["conflicts_overflow"] += 1


def _num(x: Any) -> float | None:
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def _recency(x: Any) -> float | None:
    """Thời điểm dùng để so bản ghi: số hữu hạn, hoặc chuỗi số (runtime dùng float(...) nên cũng chấp nhận).
    Thiếu, sai định dạng, NaN/±inf, bool -> None (không bao giờ thắng một thời điểm hợp lệ)."""
    if isinstance(x, bool) or x is None:
        return None
    if isinstance(x, str):
        try:
            x = float(x.strip())
        except ValueError:
            return None
    if isinstance(x, (int, float)) and math.isfinite(x):
        return float(x)
    return None


def _merge(a: Any, b: Any, path: tuple, report: dict | None = None) -> Any:
    """Gộp hai giá trị của hai khoá trùng (a đứng trước b). Không sửa a, b; xem quy tắc ở đầu mục."""
    rep = _GLOBAL_REPORT if report is None else report
    if type(a) is type(b) and a == b:
        return a
    group = path[0] if path else None
    if len(path) == 2 and group in _RECORD_RECENCY and isinstance(a, dict) and isinstance(b, dict):
        field = _RECORD_RECENCY[group]
        ta, tb = _recency(a.get(field)), _recency(b.get(field))
        # Bằng nhau hoặc cả hai thiếu/sai -> a (khoá đứng trước theo thứ tự cố định) thắng.
        newer_b = tb is not None and (ta is None or tb > ta)
        win, lose = (b, a) if newer_b else (a, b)
        _note(path, lose, rep)
        return win
    if isinstance(a, dict) and isinstance(b, dict):
        out = dict(a)
        for k, v in b.items():
            out[k] = _merge(out[k], v, (*path, k), rep) if k in out else v
        return out
    if group == "pg_sig" and len(path) >= 3 and isinstance(a, list) and isinstance(b, list) \
            and len(a) == len(b) == 2 and all(_num(x) is not None for x in (*a, *b)):
        la, lb = cast("list[float]", a), cast("list[float]", b)
        merged = [min(la[0], lb[0]), max(la[1], lb[1])]
        _note(path, b if merged == a else a, rep)
        return merged
    na, nb = _num(a), _num(b)
    if na is not None and nb is not None:
        if group == "pg" or (path and path[-1] in _MIN_FIELDS):
            lo, hi = min(na, nb), max(na, nb)
            merged = lo if (group == "pg" or lo != 0) else hi
        else:
            merged = max(na, nb)
        _note(path, b if merged == na else a, rep)
        return merged
    if isinstance(a, bool) and isinstance(b, bool):
        _note(path, b if (a or b) == a else a, rep)
        return a or b
    if a is None and b is not None:
        _note(path, a, rep)
        return b
    _note(path, b, rep)
    return a


def scrub_userinfo_obj(o: Any, _path: tuple = (), report: dict | None = None) -> Any:
    """Bản sao của cấu trúc JSON với userinfo (có hoặc KHÔNG có scheme) bị bỏ khỏi mọi giá trị chuỗi VÀ mọi khoá dict kiểu chuỗi.

    - tuple -> list (như JSON); số, bool, None giữ nguyên; đối tượng gốc không bị sửa.
    - Khoá trùng sau khi che: gộp theo `_merge` (xác định, độc lập thứ tự khoá; xung đột được báo cáo, không mất dữ liệu).
    - `report`: nơi ghi thống kê/xung đột (`new_scrub_report()`); None -> báo cáo toàn cục (tương thích ngược).
    """
    rep = _GLOBAL_REPORT if report is None else report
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
                rep["stats"]["key_collisions"] += len(members) - 1
                members = sorted(members, key=lambda kv, nk=nk: (kv[0] != nk, str(kv[0])))
            merged = None
            for i, (_k, v) in enumerate(members):
                nv = scrub_userinfo_obj(v, (*_path, nk), rep)
                merged = nv if i == 0 else _merge(merged, nv, (*_path, nk), rep)
            out[nk] = merged
        return out
    if isinstance(o, (list, tuple)):
        return [scrub_userinfo_obj(v, (*_path, "[]"), rep) for v in o]
    return o


def _overflow_count(x: Any) -> int | None:
    if x is None:
        return 0
    if isinstance(x, bool):
        return None
    if isinstance(x, int):
        return x if x >= 0 else None
    if isinstance(x, str) and x.strip().isdigit():
        return int(x.strip())
    return None


def accumulate_conflicts(st: dict, report: dict, limit: int = MAX_CONFLICTS) -> dict:
    """GD13-F E2: thêm xung đột của một lần scrub vào st["scrub_conflicts"] với giới hạn TÍCH LŨY.

    - Giữ `limit` mục ĐẦU TIÊN (cũ nhất) theo thứ tự ghi nhận; mục mới hơn khi đã đầy chỉ được đếm vào
      st["scrub_conflicts_overflow"] (quyết định có chủ đích: state.json không phình vô hạn qua nhiều lần chạy).
    - Bỏ mục trùng y hệt mục đã lưu (cùng path và giá trị), để nạp lại cùng dữ liệu bẩn không làm danh sách lớn dần.
    - Giá trị hỏng (scrub_conflicts không phải list, overflow không phải số nguyên không âm) không làm hỏng
      load_state và không bị vứt: được giữ thành một mục xung đột.
    Trả {"added", "duplicates", "dropped"}.
    """
    import json as _json

    existing = st.get("scrub_conflicts")
    if existing is None:
        kept: list = []
    elif isinstance(existing, list):
        kept = list(existing)
    else:
        kept = [{"path": ["scrub_conflicts"], "other": existing}]
    raw_over = st.get("scrub_conflicts_overflow", 0)
    overflow = _overflow_count(raw_over)
    if overflow is None:
        kept.append({"path": ["scrub_conflicts_overflow"], "other": raw_over})
        overflow = 0
    overflow += int(report["stats"].get("conflicts_overflow") or 0)

    def sig(entry: Any) -> str:
        try:
            return _json.dumps(entry, sort_keys=True, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            return repr(entry)

    seen = {sig(e) for e in kept}
    added = dups = dropped = 0
    for entry in report["conflicts"]:
        key = sig(entry)
        if key in seen:
            dups += 1
            continue
        if len(kept) >= limit:
            dropped += 1
            continue
        kept.append(entry)
        seen.add(key)
        added += 1
    if len(kept) > limit:          # danh sách cũ đã vượt (từ bản trước E2): cắt về giới hạn, đếm phần bị bỏ
        dropped += len(kept) - limit
        kept = kept[:limit]
    overflow += dropped
    if kept or existing is not None:
        st["scrub_conflicts"] = kept
    if overflow or "scrub_conflicts_overflow" in st:
        st["scrub_conflicts_overflow"] = overflow
    return {"added": added, "duplicates": dups, "dropped": dropped}
