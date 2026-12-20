"""Đo bỏ sót hằng tuần trên bộ tin chuẩn do_bo_sot/recall_gold.jsonl của newsbot-ops (29 tin từ đợt đo 20/12).

Bộ tin chuẩn để ở kho riêng newsbot-ops (không để trong golden/ của repo này: AI soát PR từ chối diff đụng golden/).

Không gọi AI, không gửi Telegram, không ghi state. Hai phần:
1. Bộ lọc hiện tại: đưa tiêu đề mẫu của từng tin chuẩn qua cổng từ khóa (bot.collect_keyword với từ khóa và ngôn
   ngữ thật của chat chủ bot trong state.json) và luật rác rõ ràng. Tin chuẩn từng qua mà nay bị chặn = bot yếu đi.
2. Dữ liệu thật: tìm tin chuẩn trong kho thu thập (shadow.db, nhánh shadow-state) và kho tin đã gửi (state.json,
   chỉ giữ khoảng 8 ngày). Tin cũ hơn phạm vi dữ liệu ghi "hết dữ liệu", không tính là lọt.

  python scripts/weekly_recall.py --state state.json --gold recall_gold.jsonl [--shadow shadow.db] --out do_bo_sot/2026-12-27.md
Mã thoát luôn 0 khi chạy xong (đây là báo cáo, không phải cổng CI).
"""
import argparse
import json
import os
import re
import sqlite3
import sys
import time
from datetime import date, datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VN_TZ = timezone(timedelta(hours=7))
WINDOW_BEFORE, WINDOW_AFTER = 1, 4      # ngày: tin chuẩn được tìm trong [date-1, date+4)


def load_gold(path):
    with open(path, encoding="utf-8") as f:
        rows = [json.loads(ln) for ln in f if ln.strip()]
    for r in rows:
        re.compile(r["pattern"])
        date.fromisoformat(r["date"])
    return rows


def _window(g):
    d = date.fromisoformat(g["date"])
    lo = datetime.combine(d - timedelta(days=WINDOW_BEFORE), datetime.min.time(), timezone.utc)
    hi = datetime.combine(d + timedelta(days=WINDOW_AFTER), datetime.min.time(), timezone.utc)
    return lo.timestamp(), hi.timestamp()


def _iso_ts(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _fmt(ts):
    return datetime.fromtimestamp(ts, VN_TZ).strftime("%d/%m %H:%M") if ts else "-"


def _as_list(x):
    return list(x.values()) if isinstance(x, dict) else list(x or [])


def gate_check(gold, state):
    """Trả {id: 'qua' | 'chặn: cổng từ khóa' | 'chặn: luật rác' | 'không có tiêu đề mẫu'}."""
    os.environ.setdefault("TELEGRAM_BOT_TOKEN", "0:recall")
    sys.path.insert(0, ROOT)
    import bot
    import filter_rules as fr

    # Start from the runtime's initialized schema, then overlay the supplied snapshot.
    # This keeps required default maps present for later calls in the same process.
    bot.STATE.update({k: v for k, v in state.items()})
    for key in ("kx", "tr", "kt", "glossary"):
        if not isinstance(bot.STATE.get(key), dict):
            bot.STATE[key] = {}
    owner = str(state.get("owner") or "")
    chat = (state.get("chats") or {}).get(owner) or next(iter((state.get("chats") or {}).values()), {})
    kws = list(dict.fromkeys(list(chat.get("keywords") or []) + list(chat.get("watch_topics") or [])))
    langs = tuple(chat.get("langs") or ())
    saved = (bot.trace, bot.keyword_gnews_urls, bot.fresh)
    bot.trace = lambda *a, **k: None
    bot.keyword_gnews_urls = lambda *a, **k: []
    bot.fresh = lambda it, now, max_age=None: True     # chỉ đo cổng từ khóa, không đo tuổi tin
    out = {}
    try:
        for g in gold:
            title = g.get("sample_title")
            if not title:
                out[g["id"]] = "không có tiêu đề mẫu"
                continue
            url = g.get("sample_url") or "https://example.invalid/" + g["id"]
            it = {"id": g["id"], "title": title, "desc": g.get("sample_desc") or "", "vn": False, "link": url, "real_link": url,
                  "domain": fr.domain_of(url), "source": g.get("sample_source") or g.get("source") or "",
                  "lang": g.get("lang") or bot.detect_lang(title), "ts": time.time()}
            if g.get("sample_gnews"):
                out[g["id"]] = "qua (Google News, không qua cổng từ khóa)"
                continue
            ch = re.match(r"https://t\.me/(?:s/)?([A-Za-z0-9_]+)/", url)
            if ch:
                conf = next((c for c in _as_list(state.get("channels"))
                             if isinstance(c, dict) and str(c.get("u", "")).lower() == ch.group(1).lower()), None)
                it["official"] = bool(conf and conf.get("official"))
            fetched_one = {"u": [dict(it)]}
            passed = any(bot.collect_keyword(kw, fetched_one, time.time(), langs=langs,
                                             allow_khmer_outlets=bool(chat.get("khmer_keyword_gate")))
                         for kw in kws)
            topics = chat.get("topics") or (["campuchia"] if not kws else [])
            if not passed and "campuchia" in bot.eff_topics({**chat, "topics": topics}):
                passed = bool(bot.collect_topic("campuchia", fetched_one, time.time(), langs=langs))
            if not passed:
                out[g["id"]] = "không đo được (kênh Telegram đi đường riêng)" if ch else "chặn: cổng từ khóa"
            elif fr.is_clear_non_news_noise(it):
                out[g["id"]] = "chặn: luật rác"
            else:
                out[g["id"]] = "qua"
    finally:
        bot.trace, bot.keyword_gnews_urls, bot.fresh = saved
    return out


def data_check(gold, state, shadow_path=None):
    items = [x for x in (state.get("items") or {}).values() if isinstance(x, dict)]
    state_lo = min((float(x.get("ts") or 0) for x in items if x.get("ts")), default=None)
    rows, shadow_lo = [], None
    if shadow_path and os.path.exists(shadow_path):
        con = sqlite3.connect(f"file:{shadow_path}?mode=ro", uri=True)
        try:
            rows = list(con.execute("select ingested_at, title_original, original_url from article"))
        finally:
            con.close()
        shadow_lo = min((t for t in (_iso_ts(r[0]) for r in rows) if t), default=None)
    out = {}
    for g in gold:
        rx = re.compile(g["pattern"], re.IGNORECASE)
        lo, hi = _window(g)
        got = [t for t in (_iso_ts(r[0]) for r in rows
                           if rx.search(r[1] or "") or rx.search(r[2] or "")) if t and lo <= t < hi]
        sent = []
        for x in items:
            ts = float(x.get("ts") or 0)
            if lo <= ts < hi and (rx.search(str(x.get("title") or "")) or rx.search(str(x.get("title_vi") or ""))
                                  or rx.search(str(x.get("link") or ""))):
                to = [float(v) for v in (x.get("to") or {}).values() if isinstance(v, (int, float))]
                if to:
                    sent.append(min(to))
        first_got, first_sent = (min(got) if got else None), (min(sent) if sent else None)
        if first_sent:
            status = "gửi"
        elif state_lo and lo >= state_lo:
            status = "thu, chưa gửi" if first_got else ("không thu" if shadow_lo and lo >= shadow_lo else "không gửi")
        else:
            status = "hết dữ liệu"
        delay = (first_sent - first_got) / 3600 if first_sent and first_got and first_sent >= first_got else None
        out[g["id"]] = {"status": status, "got": first_got, "sent": first_sent, "delay_h": delay}
    return out, state_lo, shadow_lo


def build_report(gold, gate, data, state_lo, shadow_lo, today):
    n = len(gold)
    passed = sum(1 for g in gold if str(gate.get(g["id"], "")).startswith("qua"))
    with_title = sum(1 for g in gold if str(gate.get(g["id"], "")).startswith(("qua", "chặn")))
    checkable = [g for g in gold if data[g["id"]]["status"] != "hết dữ liệu"]
    sent = [g for g in checkable if data[g["id"]]["status"] == "gửi"]
    delays = sorted(d["delay_h"] for d in data.values() if d["delay_h"] is not None)
    med = delays[len(delays) // 2] if delays else None
    lines = [f"# Đo bỏ sót hằng tuần — {today}", "",
             (f"- **Bộ lọc hiện tại:** {passed}/{with_title} tin chuẩn có tiêu đề mẫu qua được cổng từ khóa và luật rác"
              f" ({sum(1 for v in gate.values() if str(v).startswith('chặn'))} bị chặn)."),
             (f"- **Dữ liệu thật:** gửi {len(sent)}/{len(checkable)} tin còn trong phạm vi dữ liệu"
              f" ({n - len(checkable)} tin đã quá phạm vi lưu).")
             + (f" Trễ trung vị từ lúc thu tới lúc gửi: {med:.1f} giờ." if med is not None else ""),
             f"- Phạm vi dữ liệu: kho tin đã gửi từ {_fmt(state_lo)}, kho thu thập từ {_fmt(shadow_lo)}.",
             "", "Tin bị chặn ở bộ lọc hiện tại là dấu hiệu bot yếu đi: C cần xem ngay.", "",
             "| Mã | Ngày | Tin | Bộ lọc | Dữ liệu | Thu | Gửi |", "|---|---|---|---|---|---|---|"]
    for g in gold:
        d = data[g["id"]]
        lines.append(f"| {g['id']} | {g['date'][8:10]}/{g['date'][5:7]} | {g['label'][:60]} | {gate.get(g['id'], '-')} "
                     f"| {d['status']} | {_fmt(d['got'])} | {_fmt(d['sent'])} |")
    lines += ["", "Thêm tin chuẩn: thêm một dòng vào do_bo_sot/recall_gold.jsonl (ngày, mô tả, mẫu regex, tiêu đề mẫu)."]
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Đo bỏ sót hằng tuần trên bộ tin chuẩn")
    ap.add_argument("--state", required=True)
    ap.add_argument("--shadow")
    ap.add_argument("--gold", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    with open(a.state, encoding="utf-8") as f:
        state = json.load(f)
    gold = load_gold(a.gold)
    gate = gate_check(gold, json.loads(json.dumps(state)))
    data, state_lo, shadow_lo = data_check(gold, state, a.shadow)
    today = datetime.now(VN_TZ).strftime("%d/%m/%Y")
    d = os.path.dirname(a.out)
    if d:
        os.makedirs(d, exist_ok=True)
    md = build_report(gold, gate, data, state_lo, shadow_lo, today)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(md)
    print(md.split("\n\n")[1])
    return 0


if __name__ == "__main__":
    sys.exit(main())
