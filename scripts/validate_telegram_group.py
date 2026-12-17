"""Fail-closed preflight for the NewsBot Telegram news destination."""

from __future__ import annotations

import json
import os
import re
from urllib.parse import quote
from urllib.request import Request, urlopen


class PreflightError(ValueError):
    """Lỗi do chính script này nêu: thông điệp không chứa URL hay token nên in ra được."""


def validate_group_destination(token: str, chat_id: str, opener=urlopen) -> tuple[str, str]:
    token = str(token or "").strip()
    chat_id = str(chat_id or "").strip()
    if not token:
        raise PreflightError("TELEGRAM_BOT_TOKEN is missing.")
    if not re.fullmatch(r"[0-9A-Za-z:_-]+", token):
        raise PreflightError("TELEGRAM_BOT_TOKEN contains unexpected characters.")
    if not re.fullmatch(r"-\d+", chat_id):
        raise PreflightError("NEWS_CHAT_ID must be a negative numeric Telegram group/supergroup ID.")

    url = f"https://api.telegram.org/bot{token}/getChat?chat_id={quote(chat_id, safe='')}"
    request = Request(url, headers={"User-Agent": "NewsBot destination preflight"})
    with opener(request, timeout=15) as response:
        payload = json.loads(response.read().decode("utf-8"))

    if not isinstance(payload, dict) or payload.get("ok") is not True:
        description = payload.get("description", "Telegram getChat failed.") if isinstance(payload, dict) else "Invalid Telegram response."
        raise RuntimeError(description)

    result = payload.get("result")
    if not isinstance(result, dict):
        raise TypeError("Telegram getChat returned no chat object.")
    chat_type = str(result.get("type") or "")
    if chat_type not in {"group", "supergroup"}:
        raise PreflightError(f"NEWS_CHAT_ID resolves to Telegram type '{chat_type}', not a group/supergroup.")
    return chat_type, str(result.get("title") or "")


def main() -> int:
    try:
        chat_type, title = validate_group_destination(
            os.environ.get("TELEGRAM_BOT_TOKEN", ""),
            os.environ.get("NEWS_CHAT_ID", ""),
        )
    except Exception as exc:
        detail = str(exc) if isinstance(exc, PreflightError) else type(exc).__name__
        raise SystemExit(f"Telegram group destination validation failed: {detail}") from None

    safe_title = title.replace("\n", " ").strip()[:100]
    print(f"Telegram news destination validated: type={chat_type}; title={safe_title!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
