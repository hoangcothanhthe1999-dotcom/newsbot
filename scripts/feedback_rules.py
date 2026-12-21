"""Học từ các lần Boss thả ❤ (quan trọng) / 👎 (rác, trùng) trên tin bot gửi vào nhóm Telegram.

Chạy mỗi tuần (workflow FeedbackRules). Chỉ ĐỀ XUẤT luật lọc dưới dạng tệp Markdown để C/Boss duyệt;
KHÔNG sửa filter_rules.py, KHÔNG đổi state, KHÔNG gọi AI, KHÔNG gửi Telegram.

  python scripts/feedback_rules.py --state runtime-state/state.json --history phan_hoi/feedback.jsonl \
      --out de_xuat_luat_loc/2026-12-27.md

- state.json chỉ giữ tin khoảng 8 ngày, nên mỗi lần chạy gộp nhãn mới vào --history (JSONL, mỗi tin một dòng,
  nhãn mới nhất thắng) để việc học cộng dồn qua các tuần.
- Nhãn: "bad" (👎), "good" (❤); nhãn cũ từ nút đã gỡ ("junk", "dup") được tính là "bad".
"""
import argparse
import json
import os
import re
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from itertools import pairwise

VN_TZ = timezone(timedelta(hours=7))
BAD_LABELS = {"bad", "junk", "dup", "trung", "rac"}
GOOD_LABELS = {"good"}
MIN_BAD = 3            # cần ít nhất ngần này tin 👎 mới đề xuất một luật
MIN_BAD_SHARE = 0.6    # và tỉ lệ 👎 trong số tin đã gửi có dấu hiệu đó phải từ mức này
_STOP = {"của", "và", "các", "cho", "với", "trong", "tại", "về", "được", "những", "một", "này", "theo", "đã", "là",
         "có", "không", "sẽ", "từ", "khi", "để", "người", "năm", "ngày", "the", "and", "for", "with", "from"}


def label_of(fb):
    fb = str(fb or "").strip().lower()
    if fb in BAD_LABELS:
        return "bad"
    if fb in GOOD_LABELS:
        return "good"
    return None


def _sent_at(it):
    to = it.get("to") if isinstance(it.get("to"), dict) else {}
    vals = [float(v) for v in to.values() if isinstance(v, (int, float))]
    return min(vals) if vals else None


def _record(it, label):
    return {"id": str(it.get("id") or ""), "label": label, "fb_at": it.get("fb_at"),
            "sent_at": _sent_at(it), "source": str(it.get("source") or "")[:80],
            "domain": str(it.get("domain") or "")[:80], "category": str(it.get("category") or "")[:60],
            "title": str(it.get("title") or "")[:300], "title_vi": str(it.get("title_vi") or "")[:300],
            "link": str(it.get("link") or "")[:500], "hot": it.get("hot")}


def load_history(path):
    out = {}
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    rec = json.loads(ln)
                except json.JSONDecodeError:
                    continue
                if isinstance(rec, dict) and rec.get("id"):
                    out[rec["id"]] = rec
    return out


def merge(state, history):
    """Gộp nhãn đang có trong state vào lịch sử. Tin đã gỡ nhãn trong state thì gỡ khỏi lịch sử."""
    items = state.get("items") if isinstance(state.get("items"), dict) else {}
    new = 0
    for it in items.values():
        if not isinstance(it, dict) or not it.get("id"):
            continue
        iid = str(it["id"])
        label = label_of(it.get("fb"))
        if label:
            if history.get(iid, {}).get("label") != label:
                new += 1
            history[iid] = _record(it, label)
        elif iid in history and it.get("mid"):
            history.pop(iid)           # tin còn trong state, Boss đã bỏ thả biểu tượng
    return new


def _terms(text):
    words = [w for w in re.findall(r"\w+", str(text or "").lower()) if not w.isdigit()]
    out = set()
    for a, b in pairwise(words):
        if a in _STOP or b in _STOP:
            continue
        out.add(f"{a} {b}")
    return out


def propose(history, state):
    """Trả danh sách đề xuất (dict). Mẫu số là các tin đã gửi trong state + lịch sử, để không đề xuất chặn nguồn
    hay cụm từ mà phần lớn tin vẫn tốt."""
    items = state.get("items") if isinstance(state.get("items"), dict) else {}
    sent = {}
    for it in items.values():
        if isinstance(it, dict) and it.get("id") and _sent_at(it):
            sent[str(it["id"])] = {"source": str(it.get("source") or ""), "category": str(it.get("category") or ""),
                                   "terms": _terms(it.get("title_vi") or it.get("title")), "label": label_of(it.get("fb"))}
    for iid, rec in history.items():
        sent[iid] = {"source": rec.get("source", ""), "category": rec.get("category", ""),
                     "terms": _terms(rec.get("title_vi") or rec.get("title")), "label": rec.get("label")}
    props = []
    for field in ("source", "category"):
        tot, bad, good = Counter(), Counter(), Counter()
        for r in sent.values():
            key = r[field]
            if not key:
                continue
            tot[key] += 1
            bad[key] += r["label"] == "bad"
            good[key] += r["label"] == "good"
        for key, nb in bad.items():
            if nb >= MIN_BAD and nb / tot[key] >= MIN_BAD_SHARE:
                props.append({"kind": field, "value": key, "bad": nb, "good": good[key], "total": tot[key]})
    tot, bad, good = Counter(), Counter(), Counter()
    for r in sent.values():
        for t in r["terms"]:
            tot[t] += 1
            bad[t] += r["label"] == "bad"
            good[t] += r["label"] == "good"
    for t, nb in bad.items():
        if nb >= MIN_BAD and good[t] == 0 and nb / tot[t] >= MIN_BAD_SHARE:
            props.append({"kind": "term", "value": t, "bad": nb, "good": 0, "total": tot[t]})
    props.sort(key=lambda p: (-p["bad"], -p["bad"] / max(1, p["total"]), p["kind"], p["value"]))
    return props


def _fmt_time(ts):
    try:
        return datetime.fromtimestamp(float(ts), VN_TZ).strftime("%d/%m %H:%M")
    except (TypeError, ValueError, OverflowError, OSError):
        return "-"


def report(history, props, state, new, today):
    labels = Counter(r["label"] for r in history.values())
    rs = state.get("reaction_stats") if isinstance(state.get("reaction_stats"), dict) else {}
    ra = state.get("reaction_access") if isinstance(state.get("reaction_access"), dict) else {}
    kind_vi = {"source": "Nguồn", "category": "Chuyên mục", "term": "Cụm từ trong tiêu đề (bản dịch)"}
    lines = [f"# Đề xuất luật lọc từ ❤/👎 — {today}", "",
             "Tệp này chỉ là ĐỀ XUẤT. Bot không tự áp dụng; C kiểm từng dòng rồi mới sửa luật lọc nếu đáng.", "",
             "## Dữ liệu", "",
             f"- Nhãn cộng dồn: {labels.get('bad', 0)} tin 👎, {labels.get('good', 0)} tin ❤ (mới trong tuần: {new}).",
             (f"- Telegram đã báo {int(rs.get('seen') or 0)} lần thả biểu tượng, khớp được {int(rs.get('matched') or 0)} tin"
              f" (lần gần nhất {_fmt_time(rs.get('last_at'))})."),
             ]
    if ra:
        ok = "có" if ra.get("ok") else "KHÔNG"
        lines.append(f"- Bot {ok} là quản trị viên nhóm nhận tin (kiểm lúc {_fmt_time(ra.get('at'))}, trạng thái "
                     f"{ra.get('status') or '?'}). Không là quản trị viên thì Telegram không báo các lần thả.")
    lines += ["", "## Đề xuất", ""]
    if not props:
        lines.append(f"Chưa đủ dữ liệu: cần ít nhất {MIN_BAD} tin 👎 chung một dấu hiệu, chiếm từ "
                     f"{int(MIN_BAD_SHARE * 100)}% số tin đã gửi có dấu hiệu đó.")
    for p in props[:30]:
        lines.append(f"- {kind_vi[p['kind']]}: **{p['value']}** — {p['bad']} 👎 / {p['total']} tin đã gửi"
                     f" ({p['good']} ❤).")
    bad = sorted((r for r in history.values() if r["label"] == "bad"), key=lambda r: -(r.get("sent_at") or 0))
    good = sorted((r for r in history.values() if r["label"] == "good"), key=lambda r: -(r.get("sent_at") or 0))
    lines += ["", "## Tin 👎 gần đây (tối đa 20)", ""]
    lines += [f"- {_fmt_time(r.get('sent_at'))} · {r['source'][:30]} · {(r.get('title_vi') or r['title'])[:110]}"
              for r in bad[:20]] or ["(chưa có)"]
    lines += ["", "## Tin ❤ gần đây (tối đa 20) — ứng viên thêm vào bộ tin chuẩn đo bỏ sót", ""]
    lines += [f"- {_fmt_time(r.get('sent_at'))} · {r['source'][:30]} · {(r.get('title_vi') or r['title'])[:110]}"
              for r in good[:20]] or ["(chưa có)"]
    return "\n".join(lines) + "\n"


def _write_atomic(path, text):
    """Ghi qua tệp tạm + fsync + os.replace: bị ngắt giữa chừng cũng không để tệp đích cụt."""
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


def main(argv=None):
    ap = argparse.ArgumentParser(description="Đề xuất luật lọc từ ❤/👎 (không tự áp dụng)")
    ap.add_argument("--state", required=True)
    ap.add_argument("--history", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    with open(a.state, encoding="utf-8") as f:
        state = json.load(f)
    if not isinstance(state, dict):
        print("state.json không phải object", file=sys.stderr)
        return 1
    history = load_history(a.history)
    new = merge(state, history)
    props = propose(history, state)
    today = datetime.fromtimestamp(time.time(), VN_TZ).strftime("%d/%m/%Y")
    for path in (a.history, a.out):
        d = os.path.dirname(path)
        if d:
            os.makedirs(d, exist_ok=True)
    _write_atomic(a.history, "".join(
        json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n"
        for rec in sorted(history.values(), key=lambda r: r["id"])
    ))
    _write_atomic(a.out, report(history, props, state, new, today))
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        try:
            reconfigure(errors="backslashreplace")
        except (OSError, ValueError):
            pass
    print(f"Nhãn: {len(history)} (mới {new}); đề xuất: {len(props)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
