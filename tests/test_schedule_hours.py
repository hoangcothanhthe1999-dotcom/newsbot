"""Mốc giờ chỉ khai báo một chỗ (schedule_hours.py); cron và các nơi dùng phải khớp."""
import re
from pathlib import Path

import schedule_hours as sh

ROOT = Path(__file__).resolve().parents[1]


def test_daily_report_cron_matches_night_start():
    wf = (ROOT / ".github/workflows/daily-report.yml").read_text(encoding="utf-8")
    m = re.search(r'cron:\s*"(\d+) (\d+) \* \* \*"', wf)
    assert m and int(m[1]) == 0
    assert (int(m[2]) + sh.UTC_OFFSET_HOURS) % 24 == sh.NIGHT_START_HOUR


def test_all_users_share_the_constants():
    import bot
    import collectors
    import daily_alert
    assert bot.NIGHT_START_HOUR == sh.NIGHT_START_HOUR and bot.NIGHT_END_HOUR == sh.NIGHT_END_HOUR
    ts = lambda h: __import__("datetime").datetime(2026, 12, 23, h, 30, tzinfo=bot.VN_TZ).timestamp()
    assert collectors.is_night_timestamp(ts(sh.NIGHT_START_HOUR), bot.VN_TZ)
    assert not collectors.is_night_timestamp(ts(sh.NIGHT_START_HOUR - 1), bot.VN_TZ)
    assert daily_alert.report_day(__import__("datetime").datetime(2026, 12, 23, sh.NIGHT_START_HOUR, 0, tzinfo=bot.VN_TZ)) == "2026-12-23"
