"""Báo cáo cuối ngày tự động (không gọi AI): chạy check_run.py --day, chỉ gửi Telegram khi có điều bất thường.

Mỗi báo cáo gom 24 giờ 16:15 hôm trước -> 16:15 hôm nay (giờ VN), gồm cả phiên đêm từ 20:00 hôm trước.

Chạy bởi .github/workflows/daily-report.yml. Token/ID không bao giờ in ra log.
Bất thường = dòng 🔴 (Traceback, gửi trùng, gửi quá nhiều), dòng 🚩 (cờ RUNSUM), hoặc ngày gửi 0 tin.
Nguồn lỗi kéo dài (🟡) KHÔNG gửi Telegram: chỉ nằm trong báo cáo để C xử lý, tránh ồn.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import quality_metrics
from schedule_hours import NIGHT_START_HOUR

MAX_CHARS = 900
VN_TZ = ZoneInfo("Asia/Ho_Chi_Minh")


def report_day(now: datetime | None = None) -> str:
    """Ngày của cửa sổ báo cáo vừa khép (16:15 hôm trước -> 16:15 ngày đó, giờ VN, xem daily_table.window).

    Trước 16:15 thì cửa sổ hôm nay chưa khép nên lấy hôm qua. Datetime không múi giờ được hiểu là giờ VN.
    """
    if now is None:
        now = datetime.now(timezone.utc)
    local_now = now.replace(tzinfo=VN_TZ) if now.tzinfo is None else now.astimezone(VN_TZ)
    if (local_now.hour, local_now.minute) < (NIGHT_START_HOUR, 0):
        local_now -= timedelta(days=1)
    return local_now.date().isoformat()


def build_alert(report: str) -> str | None:
    """Từ bản tóm tắt ngày, trả về nội dung cảnh báo (hoặc None nếu ngày bình thường)."""
    lines = [ln for ln in report.splitlines() if ln.strip()]
    if not lines:
        return "⚠️ Báo cáo cuối ngày trống: không có phiên nào hoặc không đọc được log."
    bad = [ln for ln in lines if ln.lstrip().startswith(("🔴", "🚩"))]
    m = re.search(r"gửi (\d+) tin", lines[0])
    if m and int(m.group(1)) == 0:
        bad.insert(0, lines[0])
    if not bad:
        return None
    return ("⚠️ Cuối ngày: có bất thường\n" + "\n".join(bad))[:MAX_CHARS]


def load_owner():
    """Owner lấy từ TELEGRAM_OWNER_ID (workflow đọc từ kho state riêng tư newsbot-ops, giống watchdog).
    state.json ở thư mục gốc chỉ còn là dự phòng cho chạy tay: sau migration repo mã không còn file này."""
    owner = os.environ.get("TELEGRAM_OWNER_ID", "").strip()
    if owner:
        return owner if _valid_owner(owner) else None
    for path in (os.environ.get("NEWSBOT_STATE_PATH", ""), ".newsbot-state/runtime-state/state.json", "state.json"):
        if not path:
            continue
        try:
            with open(path, encoding="utf-8") as f:
                owner = json.load(f).get("owner")
        except (OSError, ValueError, AttributeError):
            continue
        if owner and _valid_owner(owner):
            return owner
    return None


def _valid_owner(owner) -> bool:
    s = str(owner)
    return s.isascii() and s.isdigit() and int(s) > 0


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


def quality_report(day: str) -> str:
    """Phép đo cũ/trùng trên tin đã gửi (quality_metrics.py). Không đọc được state thì báo rõ, không coi là bình thường."""
    path = os.environ.get("NEWSBOT_STATE_PATH", "") or ".newsbot-state/runtime-state/state.json"
    try:
        with open(path, encoding="utf-8") as f:
            state = json.load(f)
        return "\n".join(quality_metrics.report_lines(quality_metrics.measure(state, *quality_metrics.window(day))))
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        return f"🔴 Không đo được chất lượng tin đã gửi ({type(exc).__name__})"


def main() -> int:
    day = report_day()
    try:
        out = subprocess.run([sys.executable, "check_run.py", "--day", day], capture_output=True, text=True, timeout=600, check=False)
    except subprocess.TimeoutExpired:
        report = "🔴 Báo cáo lỗi: check_run.py chạy quá 600 giây, chưa có số liệu ngày này."
    else:
        report = out.stdout.strip()
        if out.returncode != 0:
            print(f"::warning::check_run.py thoát mã {out.returncode}")
            err_line = f"🔴 Báo cáo lỗi: check_run.py thoát mã {out.returncode}, số liệu ngày này chưa đầy đủ."
            report = f"{err_line}\n{report}".strip() if report else err_line
    report = "\n".join(x for x in (report, quality_report(day)) if x)
    print(report)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write("```\n" + report + "\n```\n")
    msg = build_alert(report)
    if not msg:
        print("Ngày bình thường: không gửi Telegram.")
        return 0
    tg = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    owner = load_owner()
    if not tg or not owner:
        print("::error::Thiếu token hoặc owner, không gửi được cảnh báo.")
        return 1
    send_telegram(tg, owner, msg)
    print("Đã gửi cảnh báo cuối ngày.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
