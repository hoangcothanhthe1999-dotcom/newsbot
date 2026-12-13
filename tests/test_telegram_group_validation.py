import json
from urllib.parse import parse_qs, urlparse

import pytest

from scripts.validate_telegram_group import validate_group_destination


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return json.dumps(self.payload).encode("utf-8")


def test_valid_supergroup_is_accepted_and_chat_id_is_checked():
    seen = {}

    def opener(request, timeout):
        seen["url"] = request.full_url
        seen["timeout"] = timeout
        return FakeResponse({
            "ok": True,
            "result": {"id": -1001234567890, "type": "supergroup", "title": "News group"},
        })

    assert validate_group_destination("123:token", "-1001234567890", opener) == (
        "supergroup", "News group"
    )
    assert parse_qs(urlparse(seen["url"]).query)["chat_id"] == ["-1001234567890"]
    assert seen["timeout"] == 15


def test_basic_group_is_accepted():
    opener = lambda *_args, **_kwargs: FakeResponse({
        "ok": True, "result": {"id": -12345, "type": "group", "title": "News"},
    })
    assert validate_group_destination("123:token", "-12345", opener)[0] == "group"


@pytest.mark.parametrize("chat_id", ["", "9252737981", "@news_channel", "abc", "--123"])
def test_private_or_non_numeric_destination_is_rejected_before_api_call(chat_id):
    def unexpected_opener(*_args, **_kwargs):
        pytest.fail("Telegram API must not be called for an invalid destination.")

    with pytest.raises(ValueError, match="negative numeric"):
        validate_group_destination("123:token", chat_id, unexpected_opener)


def test_private_chat_returned_by_telegram_is_rejected():
    opener = lambda *_args, **_kwargs: FakeResponse({
        "ok": True, "result": {"id": 9252737981, "type": "private"},
    })
    with pytest.raises(ValueError, match="not a group/supergroup"):
        validate_group_destination("123:token", "-12345", opener)


def test_channel_is_rejected_when_destination_must_be_a_group():
    opener = lambda *_args, **_kwargs: FakeResponse({
        "ok": True, "result": {"id": -10012345, "type": "channel"},
    })
    with pytest.raises(ValueError, match="not a group/supergroup"):
        validate_group_destination("123:token", "-10012345", opener)


def test_telegram_api_failure_is_rejected():
    opener = lambda *_args, **_kwargs: FakeResponse({
        "ok": False, "description": "Bad Request: chat not found",
    })
    with pytest.raises(RuntimeError, match="chat not found"):
        validate_group_destination("123:token", "-12345", opener)


def test_missing_token_is_rejected_before_api_call():
    def unexpected_opener(*_args, **_kwargs):
        pytest.fail("Telegram API must not be called without a bot token.")

    with pytest.raises(ValueError, match="TELEGRAM_BOT_TOKEN"):
        validate_group_destination("", "-12345", unexpected_opener)
