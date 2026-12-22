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


def norm(text) -> str:
    return unicodedata.normalize("NFKC", str(text or "")).casefold()


def features(text) -> set[str]:
    """Từ và cặp từ liền nhau (tiếng Việt cần cặp từ mới đủ nghĩa: "thủy điện", "lãi suất")."""
    words = [w for w in WORD_RE.findall(norm(text)) if len(w) > 1 or w.isdigit()]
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
