"""Báo chủ bot NGAY khi lượt NewsBot không nối được lượt kế (Watchdog theo lịch GitHub chạy rất trễ, 22/12)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import daily_alert


def main() -> int:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    owner = daily_alert.load_owner()
    if not token or not owner:
        print("::error::Thiếu token hoặc owner, không gửi được cảnh báo đứt chuỗi.")
        return 1
    text = ("⚠️ Chuỗi chạy bot bị đứt: lượt vừa rồi không kích được lượt kế (lỗi sớm hoặc GitHub từ chối). "
            f"Bot có thể im. Xem: {os.environ.get('RUN_URL', '')}")
    daily_alert.send_telegram(token, owner, text)
    print("Đã báo đứt chuỗi.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
