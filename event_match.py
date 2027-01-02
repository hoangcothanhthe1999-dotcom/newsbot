"""Tìm trong các tin đã gửi những tin gần giống một tin mới (thuần, không mạng, không AI).

22/12: đo trên 203 cặp trùng có nhãn, cách này thấy bản gốc (hoặc một bản trùng gửi trước) ở 94% cặp, cách cũ 90%.
"""
from __future__ import annotations

import math
import re
import unicodedata
from itertools import pairwise

CANDIDATES = 8
SAME_DAY_LEADER_EXTRA = 3
HISTORY_SEC = 7 * 86400       # 72 giờ cũ để lọt bản gốc gửi 76-79 giờ trước

STOP_TEXT = (
    "campuchia cambodia thái lan vào ngày tại của và với các cho trong được đã có những một này năm tháng ông bà theo về từ đến "
    "chính phủ hoàng gia bộ trưởng thủ tướng phó tỉnh việc nhằm để là không cùng trên sẽ khi samdech thipadei moha borvor ngài")
STOP = frozenset(STOP_TEXT.split())
WORD_RE = re.compile(r"\w+")
_VI_ALIASES = (
    (re.compile(r"\blý khường\b"), "lý cường"),
    (re.compile(r"\bsong lập\b"), "song phương"),
    (re.compile(r"\btam phương\b"), "ba bên"),
    (re.compile(r"\bguangxi\b"), "quảng tây"),
    (re.compile(r"\bguilin\b"), "quế lâm"),
)
_VI_FILLER_RE = re.compile(
    r"(?:^|(?<=[.!?]))\s*(?:tuyên bố|sự kiện|cuộc họp|cuộc gặp|động thái|cam kết|quyết định|thông tin|thỏa thuận|bước đi|chính sách|chuyến thăm|báo cáo|hoạt động|hội nghị)"
    r"(?:\s+này)?\s+(?:được\s+đưa\s+ra|diễn\s+ra|được\s+tổ\s+chức)\s+trong\s+bối\s+cảnh[^.!?\n]*[.!?]?",
    re.IGNORECASE,
)


def norm(text) -> str:
    return unicodedata.normalize("NFKC", str(text or "")).replace("\u200b", "").replace("\u200c", "").replace("\ufeff", "").casefold()


def features(text) -> set[str]:
    """Từ và cặp từ liền nhau (tiếng Việt cần cặp từ mới đủ nghĩa: "thủy điện", "lãi suất")."""
    s = _VI_FILLER_RE.sub(" ", norm(text))
    for rx, rep in _VI_ALIASES:
        s = rx.sub(rep, s)
    words = [w for w in WORD_RE.findall(s) if len(w) > 1 or w.isdigit()]
    pairs = {f"{a} {b}" for a, b in pairwise(words) if not (a in STOP and b in STOP)}
    return {w for w in words if w not in STOP} | pairs


def candidates(texts, history, keys=None, history_keys=None, limit=CANDIDATES):
    """Với mỗi tin mới: chỉ số các tin gần giống nhất trong history + tin đứng trước trong loạt.
    keys/history_keys: khóa (lãnh đạo, ngày) hoặc None; cùng khóa thì thêm tối đa SAME_DAY_LEADER_EXTRA tin mới nhất,
    vì nhiều báo trích các ý khác nhau của cùng một bài phát biểu nên ít chữ chung."""
    pool = list(history) + list(texts)
    pool_keys = list(history_keys or [None] * len(history)) + list(keys or [None] * len(texts))
    feats = [features(t) for t in pool]
    df: dict[str, int] = {}
    for fs in feats:
        for x in fs:
            df[x] = df.get(x, 0) + 1
    out = []
    for k in range(len(texts)):
        me = len(history) + k
        scored = []
        for j in range(me):
            shared = feats[me] & feats[j]
            if len(shared) >= 2:
                score = sum(math.log(1 + len(pool) / df[x]) for x in shared) / math.sqrt(len(feats[j]) + 1)
                scored.append((-score, -j))
        picked = [-j for _s, j in sorted(scored)[:limit]]
        if pool_keys[me]:
            extra = [j for j in range(me - 1, -1, -1) if pool_keys[j] == pool_keys[me] and j not in picked]
            picked += extra[:SAME_DAY_LEADER_EXTRA]
        out.append(picked)
    return out


# ---- Tìm thêm bản gốc cho cửa cuối (27/12). Tóm tắt tiếng Việt hay bỏ mất tên riêng (RBC, Choam–Sa Ngam),
# nên so thêm chữ Latinh ở tiêu đề và mô tả GỐC. Chỉ THÊM ứng viên, không thay tin mà candidates() đã chọn.
SOURCE_EXTRA = 3
KHMER_EXTRA = 2
SOURCE_HISTORY_SEC = 4 * 86400
_BOILER_RE = re.compile(r"https?://\S+|#\w+|(?:read here|read more|join channel|join us|the post |connect with |📖).*", re.IGNORECASE | re.DOTALL)
_LATIN_RE = re.compile(r"[a-z][a-z0-9]{2,}")
_KHMER_SPAN_RE = re.compile(r"[\u1780-\u17ff]{6,}")
_SOURCE_STOP = STOP | frozenset(
    ["the", "and", "for", "with", "from", "that", "this", "are", "was", "were", "has", "have", "had", "will", "its", "into", "over", "under", "after", "before", "more", "than", "been", "their", "which", "while", "about", "between", "not", "but", "who", "also", "said", "says", "per", "new", "year", "january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "news", "national", "business", "cambodian", "thailand", "thai", "minister", "prime", "phnom", "penh", "khmer", "watch", "video", "live", "full", "press", "inside", "times", "post", "daily"])


def source_text(title, desc, limit=600) -> str:
    """Tiêu đề + mô tả gốc, bỏ link, thẻ # và câu mời theo dõi kênh."""
    return " ".join(_BOILER_RE.sub(" ", f"{title or ''} {str(desc or '')[:limit]}").split())


def source_words(text) -> set[str]:
    return {w for w in _LATIN_RE.findall(norm(text)) if w not in _SOURCE_STOP}


def source_extra(words, history_words, skip, limit=SOURCE_EXTRA):
    """Chỉ số các tin trong history chung ít nhất hai từ Latinh hiếm với tin đang xét, trừ những tin đã có trong skip."""
    df: dict[str, int] = {}
    for ws in history_words:
        for w in ws:
            df[w] = df.get(w, 0) + 1
    scored = []
    for j, ws in enumerate(history_words):
        shared = words & ws
        if j not in skip and len(shared) >= 2:
            score = sum(math.log(1 + (len(history_words) + 1) / df[w]) for w in shared) / math.sqrt(len(ws) + 5)
            scored.append((-score, -j))
    return [-j for _s, j in sorted(scored)[:limit]]


def khmer_shingles(text, size=6) -> set[str]:
    """Chuỗi con Khmer liên tiếp `size` ký tự (tách riêng với từ Latinh để độ dài không làm loãng điểm IDF)."""
    out: set[str] = set()
    for span in _KHMER_SPAN_RE.findall(norm(text)):
        for i in range(len(span) - size + 1):
            out.add(span[i:i + size])
    return out


def khmer_extra(shingles, history_shingles, skip, limit=KHMER_EXTRA):
    """Chỉ số các tin trong history chung ít nhất 4 chuỗi Khmer hiếm, trừ những tin đã có trong skip."""
    if len(shingles) < 4:
        return []
    df: dict[str, int] = {}
    for ws in history_shingles:
        for w in ws:
            df[w] = df.get(w, 0) + 1
    scored = []
    for j, ws in enumerate(history_shingles):
        if j in skip or len(ws) < 4:
            continue
        shared = shingles & ws
        if len(shared) >= 4:
            score = sum(math.log(1 + (len(history_shingles) + 1) / df[w]) for w in shared) / math.sqrt(len(ws) + 10)
            scored.append((-score, -j))
    return [-j for _s, j in sorted(scored)[:limit]]
