"""Đo độ trễ listing của nguồn chính thức (23/12, Boss duyệt; chỉ ĐO, không đổi hành vi bot).

Soát 23/12 thấy bài trên akp.gov.kh về tới bot trễ ~7 giờ (12/17 bài trễ 7,06-7,9 giờ), trong khi bài từ kênh Telegram
TheAKP trễ 0,11 giờ. Mỗi vòng quét ghi một dòng cho mỗi nguồn theo dõi: bài mới nhất trên listing đăng lúc nào, cách bây giờ
bao lâu. Nếu "cách bây giờ" của akp.gov.kh luôn ≥ 7 giờ dù AKP vừa đăng thì listing hiện bài muộn (giả thuyết cần chứng minh).
Hàm thuần: không mạng, không AI.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

VN_TZ = timezone(timedelta(hours=7))
WATCH_DOMAINS = ("akp.gov.kh", "worldbank.org")
WATCH_SOURCE_WORDS = ("AKP", "Ngân hàng Thế giới", "World Bank")


def _key(item) -> str | None:
    dom = str(item.get("domain") or "").lower()
    for w in WATCH_DOMAINS:
        if dom == w or dom.endswith("." + w):
            return w
    src = str(item.get("source") or "")
    for w in WATCH_SOURCE_WORDS:
        if w in src:
            return src[:40]
    return None


def summarize(fetched: dict, now: float) -> list[str]:
    """Mỗi nguồn theo dõi một dòng: số bài, số bài có giờ đăng, bài mới nhất (giờ VN), cách bây giờ (giờ)."""
    agg: dict[str, dict] = {}
    for items in (fetched or {}).values():
        for it in items or []:
            if not isinstance(it, dict):
                continue
            k = _key(it)
            if k is None:
                continue
            a = agg.setdefault(k, {"n": 0, "timed": 0, "newest": None})
            a["n"] += 1
            p = it.get("published_at")
            if isinstance(p, (int, float)) and not isinstance(p, bool) and p > 0:
                a["timed"] += 1
                if a["newest"] is None or p > a["newest"]:
                    a["newest"] = p
    out = []
    for k in sorted(agg):
        a = agg[k]
        if a["newest"] is None:
            out.append(f"LAG_NGUỒN|{k}|bài={a['n']}|có giờ=0|mới nhất=không có giờ")
            continue
        when = datetime.fromtimestamp(a["newest"], VN_TZ).strftime("%d/%m %H:%M")
        out.append(f"LAG_NGUỒN|{k}|bài={a['n']}|có giờ={a['timed']}|mới nhất={when} VN|cách bây giờ={(now - a['newest']) / 3600:.1f} giờ")
    return out


def candidate_line(item_id: str, ref_titles: list[str], limit: int = 3) -> str:
    """Dòng log danh sách tin đã gửi được đưa vào cửa cuối làm ứng viên cùng sự kiện (để biết vì sao không nhận ra bản gốc)."""
    shown = " ; ".join(t.replace("|", "/").replace("\n", " ")[:70] for t in ref_titles[:limit])
    return f"GATE_CAND|{item_id}|n={len(ref_titles)}|{shown}"
