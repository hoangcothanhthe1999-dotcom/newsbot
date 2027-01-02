"""Kiểm nhanh 1 run của bot: in tối đa 30 dòng, chỉ phần bất thường. Không gọi AI.

Cách dùng:
  python check_run.py RUN_ID            # lấy log qua gh (cần gh đã đăng nhập), repo mặc định hoangcothanhthe1999-dotcom/newsbot
  python check_run.py --file log.txt    # đọc log đã có sẵn
  Thêm --all để in cả các dòng LEDGER của bài đã gửi.
  python check_run.py --day [YYYY-MM-DD]  # gom MỌI phiên đã xong của cửa sổ 16:15 hôm trước -> 16:15 ngày đó
                                         # (giờ VN, mặc định hôm nay; gồm cả phiên đêm từ 20:00) thành ~30 dòng
"""
import io
import json
import re
import subprocess
import sys
import zipfile
from datetime import datetime, timedelta, timezone

REPO = "hoangcothanhthe1999-dotcom/newsbot"
SENT_FLOOD = 15      # gửi nhiều hơn ngưỡng này trong 1 phiên là đáng ngờ
SRC_FAIL_WARN = 15   # số nguồn không đọc được
MAX_LINES = 30


def join_log_files(files):
    """files = {tên tệp trong zip: bytes}. Zip log của GitHub chứa MỖI job hai lần (0_job.txt ở gốc và
    job/<bước>.txt); nối cả hai làm mọi dòng bị đếm đôi (báo trùng giả). Có tệp ở gốc thì chỉ dùng chúng."""
    txt = [n for n in files if n.endswith(".txt")]
    top = [n for n in txt if "/" not in n]
    return "\n".join(files[n].decode("utf-8", "replace") for n in (top or txt))


def get_log(run_id):
    jobs = subprocess.run(["gh", "api", f"repos/{REPO}/actions/runs/{run_id}/logs"], capture_output=True, check=True).stdout
    with zipfile.ZipFile(io.BytesIO(jobs)) as z:
        return join_log_files({n: z.read(n) for n in z.namelist()})


def analyse(text, show_all=False):
    out = []
    sums = []
    ledger = []
    for ln in text.splitlines():
        m = re.search(r"RUNSUM (\{.*\})", ln)
        if m:
            try:
                sums.append(json.loads(m.group(1)))
            except ValueError:
                pass
        m = re.search(r"LEDGER\|(.*)", ln)
        if m:
            ledger.append(m.group(1).split("|"))
    if "Traceback" in text:
        out.append("🔴 Có Traceback trong log")
    if not sums:
        out.append("🟡 Không thấy dòng RUNSUM (run cũ hơn bản có sổ trong log, hoặc phiên thoát sớm)")
    for s in sums[-1:]:
        def g(k, s=s):
            return s.get(k, "?")
        out.append(f"ℹ gửi={g('sent')} AI-loại-lạc-đề={g('ai_offtopic')} AI-trùng={g('ai_dup')} quá-tuổi={g('stale')} nguồn-lỗi={g('src_fail')}/{g('src_total')}"
                   + (f" (lấy-bù={s['src_fallback']} chập-chờn={s['src_flaky']})" if "src_flaky" in s else ""))
        if s.get("sent", 0) > SENT_FLOOD:
            out.append(f"🔴 Gửi {s['sent']} tin trong 1 phiên (ngưỡng {SENT_FLOOD}): nghi lọt bộ lọc")
        if s.get("src_fail", 0) >= SRC_FAIL_WARN:
            out.append(f"🟡 {s['src_fail']} nguồn không đọc được: {', '.join(s.get('src_fail_names', []))}")
        if s.get("flags"):
            out.append("🚩 Cờ: " + ", ".join(s["flags"]))
        if s.get("ai"):
            out.append("ℹ AI: " + "; ".join(f"{k} {v['ok']}/{v['calls']} lượt, {v['sec']}s" for k, v in s["ai"].items()))
        if s.get("ledger_cut"):
            out.append("🟡 Sổ LEDGER bị cắt ở giới hạn, có thể thiếu dòng")
    # LEDGER (bot.trace): r = [mã tin, nguồn, khâu, TRẠNG THÁI, lý do, tiêu đề]. Lý do "sent" chỉ có ở tin gửi lẻ;
    # hàng sáng là "sent_morning_queue", danh sách gom là "sent_overflow_list"..., nên phải xét trạng thái.
    seen = {}
    for r in ledger:
        if len(r) >= 6 and r[3] == "sent":     # mọi đường gửi (lẻ, hàng sáng, danh sách gom), không chỉ tin lẻ
            seen[r[0]] = seen.get(r[0], 0) + 1
    dup = [t for t, n in seen.items() if n > 1]
    if dup:
        out.append(f"🔴 Gửi trùng cùng tid: {', '.join(dup[:5])}")
    errs = [r for r in ledger if len(r) >= 6 and r[4] == "send_error"]
    for r in errs[:5]:
        out.append(f"🟡 gửi lỗi: {r[1]} | {r[5]}")
    if show_all:
        for r in ledger:
            if len(r) >= 6 and r[4] == "sent":
                out.append(f"  gửi: {r[1]} | {r[5]}")
    return out[:MAX_LINES]


def parse_runs(text):
    """Trả về (danh sách RUNSUM, danh sách dòng LEDGER) của 1 log."""
    sums, ledger = [], []
    for ln in text.splitlines():
        m = re.search(r"RUNSUM (\{.*\})", ln)
        if m:
            try:
                sums.append(json.loads(m.group(1)))
            except ValueError:
                pass
        m = re.search(r"LEDGER\|(.*)", ln)
        if m:
            ledger.append(m.group(1).split("|"))
    return sums, ledger


def _norm_tokens(title):
    if re.search(r"[\u0e00-\u0e7f\u1780-\u17ff\u3040-\u30ff\u4e00-\u9fff]", title):
        t = re.sub(r"[\s\u200b\u200c]+", "", title.lower())   # chữ viết liền: cặp ký tự, như title_tokens của bot.py
        return {t[i:i + 2] for i in range(len(t) - 1)}
    return {w for w in re.findall(r"\w+", title.lower()) if len(w) > 2}


def find_dup_sent(titles, thr=0.8):
    """Cặp tin ĐÃ GỬI trong ngày có tiêu đề gần như giống nhau (Jaccard >= thr). Không gọi AI."""
    toks = [(t, _norm_tokens(t)) for t in titles]
    pairs = []
    for i in range(len(toks)):
        for j in range(i + 1, len(toks)):
            a, b = toks[i][1], toks[j][1]
            if len(a) >= 3 and len(b) >= 3 and len(a & b) / len(a | b) >= thr:
                pairs.append((toks[i][0], toks[j][0]))
    return pairs


DROP_RATE_WARN = 0.9   # loại hơn 90% số tin vào bước AI là bất thường
DROP_MIN_N = 20


def drop_rate(day_runs):
    """(số tin vào bộ lọc AI, số bị loại) theo dòng DEC của cả ngày; (0, 0) nếu log không có DEC."""
    seen = {}
    for _rid, text in day_runs:
        for ln in text.splitlines():
            m = re.search(r"DEC\|([^|]*)\|(ai_relevance|relevance)\|(dropped|passed)\|", ln)
            if m:
                seen[m.group(1)] = m.group(3)
    return len(seen), sum(1 for v in seen.values() if v == "dropped")


def summarize_day(day_runs):
    """day_runs: list of (run_id, text). Gom cả ngày thành tối đa MAX_LINES dòng. Không gọi AI."""
    out = []
    n_runs = len(day_runs)
    sent_titles, flags, src_fail_runs, ai_tot, lowconf = [], {}, {}, {}, {}
    no_sum, tb = 0, 0
    sent_total = fetched_total = 0
    for rid, text in day_runs:
        sums, ledger = parse_runs(text)
        if "Traceback" in text:
            tb += 1
        if not sums:
            no_sum += 1
            continue
        s = sums[-1]
        sent_total += s.get("sent", 0)
        fetched_total += s.get("fetched", 0)
        for f in s.get("flags", []):
            flags[f] = flags.get(f, 0) + 1
        for n in s.get("src_fail_names", []):
            src_fail_runs[n] = src_fail_runs.get(n, 0) + 1
        for k, v in (s.get("ai") or {}).items():
            t = ai_tot.setdefault(k, [0, 0, 0.0])
            t[0] += v["calls"]
            t[1] += v["ok"]
            t[2] += v["sec"]
        for r in ledger:
            if len(r) >= 6 and r[3] == "sent":
                sent_titles.append(f"{r[1]} | {r[5]}")
            if len(r) >= 6 and r[4].endswith("_lowconf"):
                lowconf[r[0]] = ("loại" if r[3] == "dropped" else "giữ", r[1], r[5])
    out.append(f"📅 {n_runs} phiên; gửi {sent_total} tin; đọc {fetched_total} bài" + (f"; {no_sum} phiên thiếu RUNSUM" if no_sum else ""))
    if tb:
        out.append(f"🔴 {tb} phiên có Traceback")
    dups = find_dup_sent([t.split(" | ", 1)[-1] for t in sent_titles])
    if dups:
        out.append(f"🔴 {len(dups)} cặp tin gửi trong ngày có tiêu đề gần giống nhau, ví dụ: {dups[0][0][:60]} ~ {dups[0][1][:60]}")
    n_in, n_drop = drop_rate(day_runs)
    if n_in >= DROP_MIN_N and n_drop / n_in > DROP_RATE_WARN:
        out.append(f"🟡 Bộ lọc loại {n_drop}/{n_in} tin ({n_drop * 100 // n_in}%): nghi lọc quá tay")
    if flags:
        out.append("🚩 Cờ: " + ", ".join(f"{k}×{v}" for k, v in sorted(flags.items(), key=lambda kv: -kv[1])))
    chronic = sorted(((n, c) for n, c in src_fail_runs.items() if c >= max(2, n_runs // 2)), key=lambda x: -x[1])
    if chronic:
        out.append("🟡 Nguồn lỗi kéo dài: " + ", ".join(f"{n}({c}/{n_runs})" for n, c in chronic[:10]))
    if ai_tot:
        out.append("ℹ AI: " + "; ".join(f"{k} {v[1]}/{v[0]} lượt {round(v[2])}s" for k, v in ai_tot.items()))
    if lowconf:
        out.append(f"❓ {len(lowconf)} quyết định lưng chừng (Boss chấm đúng/sai):")
        for tid, (act, src, title) in list(lowconf.items())[:10]:
            out.append(f"  [{tid}] AI {act}: {src} | {title}")
    for t in sent_titles[:12]:
        out.append("  gửi: " + t)
    if len(sent_titles) > 12:
        out.append(f"  … và {len(sent_titles) - 12} tin nữa")
    return out[:MAX_LINES]


NEWSBOT_WORKFLOW = "newsbot.yml"
RUNS_PAGE_SIZE = 100
RUNS_MAX_PAGES = 10


def list_newsbot_runs(start_utc, end_utc):
    """Run đã xong của workflow NewsBot có created_at trong [start_utc, end_utc) (datetime có múi giờ), theo thứ tự thời gian.
    Gọi riêng workflow newsbot.yml (không gọi actions/runs của mọi workflow: CI, review... đẩy run NewsBot cũ ra khỏi 100 mục đầu)
    và phân trang, để ngày/cửa sổ cũ vẫn lấy được đủ run."""
    rng = f"{start_utc.astimezone(timezone.utc):%Y-%m-%dT%H:%M:%SZ}..{end_utc.astimezone(timezone.utc):%Y-%m-%dT%H:%M:%SZ}"
    found = []
    for page in range(1, RUNS_MAX_PAGES + 1):
        url = (f"repos/{REPO}/actions/workflows/{NEWSBOT_WORKFLOW}/runs"
               f"?per_page={RUNS_PAGE_SIZE}&status=completed&created={rng}&page={page}")
        raw = subprocess.run(["gh", "api", url], capture_output=True, check=True).stdout
        payload = json.loads(raw)
        runs = payload.get("workflow_runs", []) if isinstance(payload, dict) else []
        if not isinstance(runs, list):
            break
        for r in runs:
            if not isinstance(r, dict) or not isinstance(r.get("id"), int) or r.get("name", "NewsBot") != "NewsBot":
                continue
            if r.get("conclusion") == "cancelled":
                continue  # cron 5 phút hủy khi phiên trước đang chạy: không có log (HTTP 404)
            try:
                created = datetime.strptime(r["created_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            except (KeyError, TypeError, ValueError):
                continue
            if start_utc <= created < end_utc:     # máy chủ đã lọc theo created=; kiểm lại phòng khi bị bỏ qua
                found.append((created, r["id"]))
        if len(runs) < RUNS_PAGE_SIZE:
            break
    return [rid for _, rid in sorted(found)]


def list_day_run_ids(day):
    """Run đã xong của `day` (YYYY-MM-DD) theo created_at: cửa sổ 16:15 hôm trước -> 16:15 ngày đó, giờ VN.

    Cùng cửa sổ với daily_table.window(): báo cáo chạy 16:35 nên lấy theo ngày lịch 00:00-24:00 sẽ làm phiên đêm
    (tạo sau 16:35, từ 20:00) không lọt vào báo cáo nào."""
    import daily_table  # nhập muộn: daily_table nhập check_run ở đầu tệp
    start, end = daily_table.window(day)
    return list_newsbot_runs(start, end)


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    if argv[1] == "--day":
        day = argv[2] if len(argv) > 2 else (datetime.now(timezone.utc) + timedelta(hours=7)).strftime("%Y-%m-%d")
        runs = []
        ids = list(list_day_run_ids(day))
        for rid in ids:
            try:
                runs.append((rid, get_log(rid)))
            except Exception:
                pass
        lines = summarize_day(runs)
        failed = len(ids) - len(runs)
        if failed:
            mark = "🔴" if not runs else "🟡"
            lines.append(f"{mark} Không tải được log của {failed}/{len(ids)} phiên")
        print("\n".join(lines))
        return 0
    show_all = "--all" in argv
    args = [a for a in argv[1:] if a != "--all"]
    if args[0] == "--file":
        with open(args[1], encoding="utf-8") as f:
            text = f.read()
    else:
        text = get_log(args[0])
    print("\n".join(analyse(text, show_all)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
