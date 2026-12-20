"""19/12 Boss: buổi phát trực tiếp có Hun Manet/Hun Sen vẫn giữ, nhưng mỗi buổi chỉ ra nhóm một lần;
ưu tiên trang chính chủ, không có thì giữ tin đến trước. So bằng luật, không gọi AI."""
from datetime import datetime

import pytest

import bot

NOW = datetime(2026, 12, 19, 9, 0, tzinfo=bot.VN_TZ).timestamp()
CID = "4242"


@pytest.fixture
def _state(monkeypatch):
    monkeypatch.setitem(bot.STATE, "items", {})
    monkeypatch.setattr(bot, "_summary_cache", {})
    monkeypatch.delenv("LEADER_LIVE_DEDUPE", raising=False)


def _live(i, source, title, link=None, ts=NOW):
    return {"id": i, "source": source, "title": title, "desc": "", "ts": ts,
            "link": link or f"https://example.com/{i}", "domain": "youtube.com"}


PM_OWN = _live("own", "Samdech Thipadei Hun Manet",
               "ផ្សាយបន្តផ្ទាល់៖ សម្ដេចមហាបវរធិបតី ហ៊ុន ម៉ាណែត អញ្ជើញជាអធិបតីក្នុងពិធីសម្ពោធផ្លូវ ខេត្តកំពត",
               "https://www.youtube.com/watch?v=AAAAAAAAAAA", NOW - 30)
PM_FRESH = _live("fresh", "Fresh News",
                 "ផ្សាយផ្ទាល់៖ សម្ដេចធិបតី ហ៊ុន ម៉ាណែត ក្នុងពិធីសម្ពោធផ្លូវ នៅខេត្តកំពត",
                 "https://www.youtube.com/watch?v=BBBBBBBBBBB", NOW - 60)
PM_BTV = _live("btv", "BTV News Cambodia",
               "[LIVE] សម្ដេចធិបតី ហ៊ុន ម៉ាណែត អញ្ជើញសម្ពោធផ្លូវ ខេត្តកំពត",
               "https://www.youtube.com/watch?v=CCCCCCCCCCC", NOW - 10)


def _ids(entries):
    return bot._leader_live_dup_ids(CID, [(it, set()) for it in entries], NOW)


def test_same_live_from_three_pages_keeps_only_owner_page(_state):
    assert _ids([PM_FRESH, PM_BTV, PM_OWN]) == {"fresh", "btv"}


def test_without_owner_page_keeps_first_arrival(_state):
    assert _ids([PM_BTV, PM_FRESH]) == {"btv"}


def test_live_already_sent_blocks_later_copies(_state):
    bot.STATE["items"]["sent1"] = dict(PM_FRESH, id="sent1", to={CID: NOW - 1800})
    assert _ids([PM_OWN]) == {"own"}


def test_sent_more_than_three_hours_ago_does_not_block(_state):
    bot.STATE["items"]["sent1"] = dict(PM_FRESH, id="sent1", to={CID: NOW - 4 * 3600})
    assert _ids([PM_OWN]) == set()


def test_different_province_or_leader_are_different_lives(_state):
    siem_reap = _live("sr", "Fresh News", "ផ្សាយផ្ទាល់៖ សម្ដេចធិបតី ហ៊ុន ម៉ាណែត នៅខេត្តសៀមរាប",
                      "https://www.youtube.com/watch?v=DDDDDDDDDDD")
    hun_sen = _live("hs", "Fresh News", "ផ្សាយផ្ទាល់៖ សម្តេចតេជោ ហ៊ុន សែន នៅខេត្តកំពត",
                    "https://www.youtube.com/watch?v=EEEEEEEEEEE")
    assert _ids([PM_FRESH, siem_reap, hun_sen]) == set()


def test_same_youtube_video_is_one_live_even_with_other_link_form(_state):
    a = _live("a", "Fresh News", "ផ្សាយផ្ទាល់៖ សម្ដេចធិបតី ហ៊ុន ម៉ាណែត", "https://www.youtube.com/watch?v=FFFFFFFFFFF")
    b = _live("b", "CNC", "[LIVE] Hun Manet speech", "https://youtu.be/FFFFFFFFFFF", NOW - 5)
    assert _ids([a, b]) == {"a"}


def test_distinct_government_border_lives_without_leader_are_kept(_state):
    ministry = _live(
        "ministry",
        "Fresh News",
        "ផ្សាយបន្តផ្ទាល់៖ សេចក្តីថ្លែងការណ៍របស់ក្រសួងការពារជាតិអំពីព្រំដែន",
        "https://www.youtube.com/watch?v=GGGGGGGGGGG",
    )
    government = _live(
        "government",
        "BTV News Cambodia",
        "ផ្សាយបន្តផ្ទាល់៖ សេចក្តីថ្លែងការណ៍របស់រាជរដ្ឋាភិបាលអំពីព្រំដែន",
        "https://www.youtube.com/watch?v=HHHHHHHHHHH",
        NOW - 60,
    )
    assert bot.is_leader_live_item(ministry)
    assert bot.is_leader_live_item(government)
    assert _ids([ministry, government]) == set()


def test_same_government_live_video_is_still_deduplicated(_state):
    first = _live(
        "gov-first",
        "Fresh News",
        "ផ្សាយបន្តផ្ទាល់៖ សេចក្តីថ្លែងការណ៍របស់រាជរដ្ឋាភិបាលអំពីព្រំដែន",
        "https://www.youtube.com/watch?v=IIIIIIIIIII",
        NOW - 120,
    )
    copy = _live(
        "gov-copy",
        "BTV News Cambodia",
        "ផ្សាយបន្តផ្ទាល់៖ សេចក្តីថ្លែងការណ៍អំពីព្រំដែន",
        "https://youtu.be/IIIIIIIIIII",
        NOW - 60,
    )
    assert bot.is_leader_live_item(first)
    assert bot.is_leader_live_item(copy)
    assert _ids([first, copy]) == {"gov-copy"}


def test_non_live_items_are_untouched(_state):
    speech = {"id": "s", "source": "Fresh News", "title": "សម្ដេចធិបតី ៖ ត្រូវរួមគ្នា នៅខេត្តកំពត", "desc": "",
              "ts": NOW, "link": "https://example.com/s"}
    assert _ids([PM_OWN, speech]) == set()


def test_can_be_disabled(_state, monkeypatch):
    monkeypatch.setenv("LEADER_LIVE_DEDUPE", "0")
    assert _ids([PM_FRESH, PM_BTV, PM_OWN]) == set()


def test_pre_send_screen_drops_duplicate_live(_state, monkeypatch):
    monkeypatch.setattr(bot, "ai_available", lambda: False)
    monkeypatch.setattr(bot, "log_dropped", lambda *a, **k: None)
    cs = {"sent": {}, "pending": {}, "translation_pending": {}}
    kept = bot._pre_send_screen(CID, cs, [(PM_FRESH, set()), (PM_OWN, set())], NOW)
    assert [it["id"] for it, _t in kept] == ["own"]
    assert "fresh" in cs["sent"]
