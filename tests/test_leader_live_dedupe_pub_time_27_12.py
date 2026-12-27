"""Regression tests for delayed leader livestream reposts (27/12/2026 audit: W17 vs W3)."""
from datetime import datetime

import pytest

import bot

CID = "4242"
PUB_W3 = datetime(2026, 12, 27, 8, 32, 39, tzinfo=bot.VN_TZ).timestamp()
SENT_W3 = datetime(2026, 12, 27, 8, 36, 1, tzinfo=bot.VN_TZ).timestamp()
PUB_W17 = datetime(2026, 12, 27, 8, 21, 45, tzinfo=bot.VN_TZ).timestamp()
NOW_W17 = datetime(2026, 12, 27, 15, 25, 14, tzinfo=bot.VN_TZ).timestamp()


@pytest.fixture
def _state(monkeypatch):
    monkeypatch.setitem(bot.STATE, "items", {})
    monkeypatch.setattr(bot, "_summary_cache", {})
    monkeypatch.delenv("LEADER_LIVE_DEDUPE", raising=False)


def _w3_sent():
    return {
        "id": "w3",
        "source": "Fresh News (Khmer)",
        "title": "ទូរទស្សន៍ព័ត៌មាន Fresh News ផ្សាយផ្ទាល់៖ សម្តេចបវរធិបតី ហ៊ុន ម៉ាណែត អញ្ជើញចូលរួមប្រជុំកំពូល LMC",
        "desc": "",
        "published_at": PUB_W3,
        "ts": PUB_W3,
        "link": "https://t.me/freshnewsasia/314792",
        "domain": "t.me",
        "to": {CID: SENT_W3},
    }


def _w17():
    return {
        "id": "w17",
        "source": "BTV News Cambodia",
        "title": "ផ្សាយផ្ទាល់ ! សម្តេចមហាបវរធិបតី ហ៊ុន ម៉ាណែត និងលោកជំទាវបណ្ឌិត ពេជ ចន្ទមុន្នី ហ៊ុន ម៉ាណែត",
        "desc": "",
        "published_at": PUB_W17,
        "ts": PUB_W17,
        "link": "https://www.youtube.com/watch?v=nQXRKHEjiFg",
        "domain": "youtube.com",
    }


def test_delayed_same_morning_leader_live_is_deduplicated_by_published_at(_state):
    bot.STATE["items"]["w3"] = _w3_sent()
    assert bot._leader_live_dup_ids(CID, [(_w17(), set())], NOW_W17) == {"w17"}


def test_separate_afternoon_leader_live_with_distant_published_at_is_kept(_state):
    bot.STATE["items"]["w3"] = _w3_sent()
    afternoon = _w17()
    afternoon["id"] = "pm_afternoon"
    afternoon["published_at"] = datetime(2026, 12, 27, 15, 20, 0, tzinfo=bot.VN_TZ).timestamp()
    afternoon["ts"] = afternoon["published_at"]
    assert bot._leader_live_dup_ids(CID, [(afternoon, set())], NOW_W17) == set()


def test_different_leader_live_with_close_published_at_is_kept(_state):
    bot.STATE["items"]["w3"] = _w3_sent()
    hun_sen = _w17()
    hun_sen["id"] = "hs"
    hun_sen["title"] = "ផ្សាយផ្ទាល់៖ សម្តេចតេជោ ហ៊ុន សែន"
    assert bot._leader_live_dup_ids(CID, [(hun_sen, set())], NOW_W17) == set()
