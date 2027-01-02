"""Canh gác: báo Telegram cho chủ bot khi bot im quá 4 giờ trong giờ chạy.

Giờ chạy: bot chạy 24/24 (từ 23/12; ban đêm 21:00-06:00 chỉ quét và gom tin), nên không có giờ nghỉ.
Chạy bởi .github/workflows/watchdog.yml (mỗi giờ). Không chạm vào bot.py, không đọc/ghi state.
Chỉ báo MỘT lần cho mỗi đợt im: dựa vào lần chạy watchdog THÀNH CÔNG gần nhất (prev_run), không dựa vào cửa sổ giờ cố định
(cron GitHub có thể trễ/bỏ lượt). Token/ID không bao giờ in ra log.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

VN = timezone(timedelta(hours=7))
END_MIN = 16 * 60 + 15        # 16:15: phiên ngày dừng (END_TIME_VN)
NIGHT_START_H = 20            # 20:00: mở lại phiên đêm (NIGHT_START_VN), chạy liền tới 16:15 hôm sau
SILENT_AFTER = timedelta(hours=4)
FAIL_WINDOW = timedelta(minutes=65)  # chỉ dùng khi không biết lần watchdog thành công trước (prev_run=None)


def active_since(now: datetime) -> datetime | None:
    """Bot chạy 24/24 (chỉ gom tin đêm 21:00-06:00, không tắt máy), nên luôn trong giờ canh."""
    return now.astimezone(VN)


def decide(now: datetime, last_activity: datetime | None, prev_run: datetime | None = None) -> str | None:
    """Trả về nội dung cảnh báo, hoặc None nếu không cần báo.

    last_activity = thời điểm gần nhất bot còn hoạt động (một phiên đang chạy, hoặc vừa kết thúc).
    prev_run = lúc bắt đầu lần chạy watchdog THÀNH CÔNG gần nhất trước lần này (None nếu không biết).
    """
    n = now.astimezone(VN)
    if last_activity is None:
        if prev_run is not None:
            return None   # lần chạy thành công trước cũng không thấy phiên nào: đã báo rồi, không báo lặp mỗi giờ
        return "⚠️ Bot im trong giờ chạy (chưa có phiên nào được ghi nhận). Kiểm tra máy canh/Actions."
    ref = last_activity.astimezone(VN)
    gap = n - ref
    if prev_run is not None and prev_run - ref >= SILENT_AFTER:
        return None   # lần chạy watchdog thành công trước đã thấy bot im đủ lâu -> đã báo rồi, không báo lặp
    if gap >= SILENT_AFTER:   # không chặn trên: cron trễ/bỏ lượt vẫn báo; chống lặp nhờ prev_run ở trên
        hrs = gap.total_seconds() / 3600
        when = f"phiên gần nhất {ref:%H:%M}"
        return f"⚠️ Bot im khoảng {hrs:.1f} giờ trong giờ chạy ({when}). Kiểm tra máy canh/Actions."
    return None


def last_activity_from_runs(runs: list[dict]) -> datetime | None:
    best = None
    for r in runs:
        status = r.get("status")
        if status == "in_progress":
            ts = r.get("run_started_at") or r.get("created_at")
            if not ts:
                continue
            t = datetime.now(timezone.utc)  # chỉ coi phiên thực sự đang chạy là hoạt động ngay bây giờ
        elif status == "completed":
            if r.get("conclusion") != "success":
                continue
            ts = r.get("updated_at")
            if not ts:
                continue
            t = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        else:
            continue  # queued / waiting / pending / requested không phải đang chạy
        if best is None or t > best:
            best = t
    return best


ALERT_FAIL_CONCLUSIONS = frozenset({"failure", "timed_out", "startup_failure"})
MAX_ALERT_CHARS = 3500


def failed_runs_alert(now: datetime, runs: list[dict], prev_run: datetime | None = None) -> str | None:
    """Báo run vừa kết thúc với conclusion=failure/timed_out/startup_failure (vd. bước 'Lưu trạng thái' lỗi → run sau gửi trùng tin, 25/11).

    Không phụ thuộc giờ trong ngày. Xét run kết thúc SAU lần watchdog thành công trước (prev_run), để cron trễ hay
    một lần watchdog lỗi không làm sót run lỗi; không biết prev_run thì chỉ xét FAIL_WINDOW gần nhất (tránh báo lặp).
    """
    lines = []
    for r in runs:
        conclusion = r.get("conclusion")
        if r.get("status") != "completed" or conclusion not in ALERT_FAIL_CONCLUSIONS or not r.get("updated_at"):
            continue
        t = datetime.fromisoformat(r["updated_at"].replace("Z", "+00:00"))
        if t > now:
            continue
        if prev_run is not None:
            if t <= prev_run:
                continue   # run lỗi này đã nằm trước lần watchdog thành công trước: đã báo
        elif now - t > FAIL_WINDOW:
            continue
        tag = f" ({conclusion})" if conclusion != "failure" else ""
        lines.append(f"#{r.get('run_number', '?')}{tag} lúc {t.astimezone(VN):%H:%M}: {r.get('html_url', '')}")
    if not lines:
        return None
    header = "❌ Run bot lỗi (xem log; nếu lỗi ở bước lưu state thì run kế tiếp có thể gửi trùng tin):\n"
    kept: list[str] = []
    used = len(header)
    for line in lines:
        extra = len(line) + (1 if kept else 0)
        if kept and used + extra + 40 > MAX_ALERT_CHARS:
            break
        kept.append(line)
        used += extra
    omitted = len(lines) - len(kept)
    if omitted > 0:
        kept.append(f"… và {omitted} run lỗi nữa.")
    return header + "\n".join(kept)


def _get(url: str, token: str) -> dict:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}",
                                               "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def owner_id_from_env() -> str | None:
    """Return a positive ASCII Telegram user ID; reject group/channel IDs."""
    owner = os.environ.get("TELEGRAM_OWNER_ID", "").strip()
    if not owner or not owner.isascii() or not owner.isdigit() or owner[0] == "0" or int(owner) <= 0:
        return None
    return owner


def previous_run_time(runs: list[dict], current_run_id: str | None, now: datetime) -> datetime | None:
    """Thời điểm bắt đầu của lần chạy watchdog THÀNH CÔNG gần nhất TRƯỚC lần này (bỏ qua chính run hiện tại).

    Lần watchdog lỗi (vd. gửi Telegram lỗi) chưa chắc đã báo: không tính, để lần sau báo lại.
    """
    best = None
    for r in runs:
        if str(r.get("id")) == str(current_run_id) or r.get("status") != "completed" or r.get("conclusion") != "success":
            continue
        ts = r.get("run_started_at") or r.get("created_at")
        if not ts:
            continue
        t = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if t < now and (best is None or t > best):
            best = t
    return best


def send_telegram(token, chat_id, text, attempts=3):
    """Gửi 1 tin; thử lại khi Telegram trả 429 (theo retry_after). Lỗi khác không thử lại để khỏi gửi trùng."""
    body = urllib.parse.urlencode({"chat_id": chat_id, "text": text}).encode()
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data=body, timeout=30):
                return
        except urllib.error.HTTPError as exc:
            if exc.code != 429 or attempt == attempts:
                raise
            try:
                wait = int(json.loads(exc.read())["parameters"]["retry_after"])
            except (ValueError, KeyError, TypeError):
                wait = 5
            time.sleep(min(max(wait, 1), 60))


def _merge_runs(*groups: list[dict]) -> list[dict]:
    merged: list[dict] = []
    seen_ids: set[str] = set()
    for grp in groups:
        for r in grp or []:
            rid = r.get("id")
            if rid is not None:
                key = str(rid)
                if key in seen_ids:
                    continue
                seen_ids.add(key)
            merged.append(r)
    return merged


def main() -> int:
    repo, gh_token = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"]
    data = _get(f"https://api.github.com/repos/{repo}/actions/workflows/newsbot.yml/runs?per_page=100", gh_token)
    recent_runs = data.get("workflow_runs", [])
    # Cron 5 phút tạo ~66 run cancelled trong 1 phiên 330 phút -> chỉ ~2h50m là run success cuối bị đẩy khỏi 100 mục đầu.
    # Truy vấn thêm status=success để luôn xác định đúng mốc hoạt động cuối cùng.
    success_runs: list[dict] = []
    try:
        succ = _get(f"https://api.github.com/repos/{repo}/actions/workflows/newsbot.yml/runs?per_page=10&status=success", gh_token)
        success_runs = succ.get("workflow_runs", [])
    except Exception as exc:
        print(f"Không đọc được danh sách run thành công: {type(exc).__name__}")
    all_runs = _merge_runs(recent_runs, success_runs)
    last = last_activity_from_runs(all_runs)
    now = datetime.now(timezone.utc)
    prev = None
    try:
        own = _get(f"https://api.github.com/repos/{repo}/actions/workflows/watchdog.yml/runs?per_page=10", gh_token)
        prev = previous_run_time(own.get("workflow_runs", []), os.environ.get("GITHUB_RUN_ID"), now)
    except Exception as exc:   # không lấy được lịch sử: vẫn báo (thà báo thừa còn hơn sót)
        print(f"Không đọc được lịch sử watchdog: {type(exc).__name__}")
    parts = [m for m in (decide(now, last, prev), failed_runs_alert(now, recent_runs, prev)) if m]
    msg = "\n\n".join(parts)
    if not msg:
        print("Bot bình thường (hoặc ngoài giờ/ngoài cửa sổ báo): không gửi gì.")
        return 0
    tg = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    owner = owner_id_from_env()
    if not tg or not owner:
        print("::error::Thiếu token hoặc owner, không gửi được cảnh báo.")
        return 1
    send_telegram(tg, owner, msg)
    print("Đã gửi cảnh báo bot im.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
