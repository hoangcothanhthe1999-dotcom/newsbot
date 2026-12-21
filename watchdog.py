"""Canh gác: báo Telegram cho chủ bot khi bot im quá 4 giờ trong giờ chạy.

Giờ chạy (giờ VN): phiên đêm 20:00-06:00 nối liền phiên ngày 06:00-16:15 (newsbot.yml đặt NIGHT_START_VN=20:00,
END_TIME_VN=16:15; bot.py chỉ thoát ngay trong 16:15-20:00). Giờ nghỉ 16:15-20:00 không báo.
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
    """Mốc 20:00 VN mở khoảng chạy hiện tại (20:00 -> 16:15 hôm sau), hoặc None nếu đang giờ nghỉ 16:15-20:00."""
    n = now.astimezone(VN)
    minutes = n.hour * 60 + n.minute
    if END_MIN < minutes < NIGHT_START_H * 60:
        return None
    start = n.replace(hour=NIGHT_START_H, minute=0, second=0, microsecond=0)
    return start if minutes >= NIGHT_START_H * 60 else start - timedelta(days=1)


def decide(now: datetime, last_activity: datetime | None, prev_run: datetime | None = None) -> str | None:
    """Trả về nội dung cảnh báo, hoặc None nếu không cần báo.

    last_activity = thời điểm gần nhất bot còn hoạt động (một phiên đang chạy, hoặc vừa kết thúc).
    prev_run = lúc bắt đầu lần chạy watchdog THÀNH CÔNG gần nhất trước lần này (None nếu không biết).
    Mốc tính im lặng không sớm hơn 20:00 mở khoảng chạy hiện tại (16:15-20:00 bot nghỉ là bình thường).
    """
    start = active_since(now)
    if start is None:
        return None
    n = now.astimezone(VN)
    ref = start if last_activity is None else max(last_activity.astimezone(VN), start)
    gap = n - ref
    if prev_run is not None and prev_run - ref >= SILENT_AFTER:
        return None   # lần chạy watchdog thành công trước đã thấy bot im đủ lâu -> đã báo rồi, không báo lặp
    if gap >= SILENT_AFTER:   # không chặn trên: cron trễ/bỏ lượt vẫn báo; chống lặp nhờ prev_run ở trên
        hrs = gap.total_seconds() / 3600
        when = f"chưa có phiên nào từ {start:%H:%M %d/%m}" if last_activity is None or last_activity.astimezone(VN) < start \
            else f"phiên gần nhất {last_activity.astimezone(VN):%H:%M}"
        return f"⚠️ Bot im khoảng {hrs:.1f} giờ trong giờ chạy ({when}). Kiểm tra máy canh/Actions."
    return None


def last_activity_from_runs(runs: list[dict]) -> datetime | None:
    best = None
    for r in runs:
        if r.get("status") != "completed":
            ts = r.get("run_started_at") or r.get("created_at")  # đang chạy/xếp hàng = còn sống
            if r.get("status") == "queued":
                continue
        else:
            if r.get("conclusion") != "success":
                continue
            ts = r.get("updated_at")
        if not ts:
            continue
        t = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if r.get("status") != "completed":
            t = datetime.now(timezone.utc)  # phiên đang chạy: coi là hoạt động ngay bây giờ
        if best is None or t > best:
            best = t
    return best


def failed_runs_alert(now: datetime, runs: list[dict], prev_run: datetime | None = None) -> str | None:
    """Báo run vừa kết thúc với conclusion=failure (vd. bước 'Lưu trạng thái' lỗi → run sau gửi trùng tin, 25/11).

    Không phụ thuộc giờ trong ngày. Xét run kết thúc SAU lần watchdog thành công trước (prev_run), để cron trễ hay
    một lần watchdog lỗi không làm sót run lỗi; không biết prev_run thì chỉ xét FAIL_WINDOW gần nhất (tránh báo lặp).
    """
    lines = []
    for r in runs:
        if r.get("status") != "completed" or r.get("conclusion") != "failure" or not r.get("updated_at"):
            continue
        t = datetime.fromisoformat(r["updated_at"].replace("Z", "+00:00"))
        if t > now:
            continue
        if prev_run is not None:
            if t <= prev_run:
                continue   # run lỗi này đã nằm trước lần watchdog thành công trước: đã báo
        elif now - t > FAIL_WINDOW:
            continue
        lines.append(f"#{r.get('run_number', '?')} lúc {t.astimezone(VN):%H:%M}: {r.get('html_url', '')}")
    if not lines:
        return None
    return ("❌ Run bot lỗi (xem log; nếu lỗi ở bước lưu state thì run kế tiếp có thể gửi trùng tin):\n"
            + "\n".join(lines))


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


def main() -> int:
    repo, gh_token = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"]
    data = _get(f"https://api.github.com/repos/{repo}/actions/workflows/newsbot.yml/runs?per_page=20", gh_token)
    last = last_activity_from_runs(data.get("workflow_runs", []))
    now = datetime.now(timezone.utc)
    prev = None
    try:
        own = _get(f"https://api.github.com/repos/{repo}/actions/workflows/watchdog.yml/runs?per_page=10", gh_token)
        prev = previous_run_time(own.get("workflow_runs", []), os.environ.get("GITHUB_RUN_ID"), now)
    except Exception as exc:   # không lấy được lịch sử: vẫn báo (thà báo thừa còn hơn sót)
        print(f"Không đọc được lịch sử watchdog: {type(exc).__name__}")
    parts = [m for m in (decide(now, last, prev), failed_runs_alert(now, data.get("workflow_runs", []), prev)) if m]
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
