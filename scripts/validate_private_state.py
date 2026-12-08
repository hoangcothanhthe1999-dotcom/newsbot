"""Fail-closed validation for NewsBot's private runtime state file."""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any


class StateValidationError(ValueError):
    """Raised when runtime state is missing or has an unsupported structure."""


def validate_state(path: str | Path) -> dict[str, Any]:
    state_path = Path(path)
    try:
        raw = state_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise StateValidationError("state file is missing or unreadable") from exc
    try:
        state = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise StateValidationError("state file is not valid JSON") from exc
    if not isinstance(state, dict):
        raise StateValidationError("state root must be a JSON object")

    required_types: dict[str, tuple[type, ...]] = {
        "offset": (int, float),
        "owner": (str, int, type(None)),
        "chats": (dict,),
        "items": (dict,),
        "meta": (dict,),
        "channels": (list,),
    }
    for key, expected_types in required_types.items():
        if key not in state or type(state[key]) not in expected_types:
            raise StateValidationError(f"state field has invalid structure: {key}")
    if type(state["offset"]) is float and (not math.isfinite(state["offset"]) or not state["offset"].is_integer()):
        raise StateValidationError("state field has invalid structure: offset")
    _validate_inner(state)
    return state


# Kiểu bắt buộc của các trường con mà bot.py thao tác trực tiếp (chat_state() không tự sửa các trường này).
_CHAT_FIELD_TYPES: dict[str, type | tuple[type, ...]] = {
    "sent": dict,
    "titles": list,
}


def _validate_inner(state: dict[str, Any]) -> None:
    for chat_id, chat in state["chats"].items():
        if not isinstance(chat, dict):
            raise StateValidationError(f"state chat record has invalid structure: {chat_id}")
        for field, expected in _CHAT_FIELD_TYPES.items():
            if field in chat and not isinstance(chat[field], expected):
                raise StateValidationError(f"state chat field has invalid structure: {chat_id}.{field}")
    for item_id, item in state["items"].items():
        if not isinstance(item, dict):
            raise StateValidationError(f"state item record has invalid structure: {item_id}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", required=True)
    args = parser.parse_args()
    try:
        validate_state(args.state)
    except StateValidationError as exc:
        print(f"Private state validation failed: {exc}", file=sys.stderr)
        return 1
    print("Private state JSON and core structure: valid.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
