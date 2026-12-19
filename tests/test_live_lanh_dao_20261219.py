"""3 sửa Boss duyệt 19/12: ưu tiên phát trực tiếp của Hun Manet, Hun Sen và tuyên bố chính phủ về biên giới;
miễn luật lễ hội/tặng quà/giới hạn 2 tin cho phát biểu của hai ông; soát trùng không loại bản trực tiếp."""
from datetime import datetime

import pytest

import bot
import filter_rules as fr

NOW = datetime(2026, 12, 19, 9, 0, tzinfo=bot.VN_TZ).timestamp()
CID = "4242"

BTV_LIVE = {"id": "fba50177", "source": "BTV News Cambodia", "link": "https://www.youtube.com/watch?v=T2E5rU2vJXo",
            "domain": "youtube.com", "desc": "",
            "title": "[LIVE] សេចក្តីថ្លែងការណ៍!! «ការវិវត្តនៃស្ថានភាពព្រំដែនកម្ពុជា-ថៃ និងព័ត៌មានផ្សេងទៀតពីរាជរដ្ឋាភិបាល»"}
PM_LIVE = {"id": "pm1", "source": "Samdech Thipadei Hun Manet", "link": "https://www.youtube.com/watch?v=a",
           "domain": "youtube.com", "desc": "",
           "title": "ផ្សាយបន្តផ្ទាល់៖ សម្ដេចមហាបវរធិបតី ហ៊ុន ម៉ាណែត អញ្ជើញជាអធិបតីក្នុងពិធីសម្ពោធផ្លូវ"}
PM_FESTIVAL = {"id": "pm2", "source": "Thủ tướng Hun Manet", "link": "https://t.me/Dr_Hunmanetofcambodia/1",
               "domain": "t.me", "desc": "",
               "title": "សម្ដេចធិបតី ៖ មានសន្តិភាព ទើបកម្ពុជាអាចរៀបចំបុណ្យសមុទ្រឡើងវិញ និងព្រឹត្តិការណ៍ផ្សេងៗបាន"}
HUN_SEN_LIVE = {"id": "hs1", "source": "Samdech Hun Sen", "link": "https://www.youtube.com/watch?v=b",
                "domain": "youtube.com", "desc": "", "title": "[LIVE] ពិធីចែកសញ្ញាបត្រ"}


@pytest.mark.parametrize("it", [BTV_LIVE, PM_LIVE, HUN_SEN_LIVE], ids=["btv-border", "pm", "hun-sen-channel"])
def test_leader_live_is_kept_without_ai(it):
    assert fr.is_leader_live_item(it)
    assert bot.pre_decide(bot.CAMBO_TAG, dict(it)) is True


@pytest.mark.parametrize("title,source", [
    ("Live stream finished (4 hours)", "Fresh News (Khmer)"),
    ("CNC TV 💜 LIVE ៖ IZE CONCERT FUN! 🎤⚡️", "CNC TV Cambodia"),
    ("[LIVE] ពិធីបុណ្យសមុទ្រ", "BTV News Cambodia"),
])
def test_other_live_streams_are_not_prioritised(title, source):
    assert not fr.is_leader_live_item({"title": title, "source": source, "desc": ""})


def test_leader_speech_at_festival_is_not_blocked_by_festival_rule():
    assert fr.is_top_leader_speech(PM_FESTIVAL)
    assert not fr.is_routine_kh_courtesy_event(PM_FESTIVAL)
    assert bot.pre_decide(bot.CAMBO_TAG, dict(PM_FESTIVAL)) is not False
    plain = {"title": "ភ្ញៀវទេសចរចូលរួមបុណ្យសមុទ្រ", "desc": ""}
    assert fr.is_routine_kh_courtesy_event(plain)


def test_live_label_and_ring():
    text = bot.fmt_item(dict(PM_LIVE, ts=NOW, title_vi="Trực tiếp: Thủ tướng Hun Manet khánh thành đường"), set(), False)
    assert "🔴 Trực tiếp" in text
    assert bot.should_ring({"notify": "hot", "quiet": True}, dict(PM_LIVE))


@pytest.fixture
def _state(monkeypatch):
    monkeypatch.setitem(bot.STATE, "items", {})
    monkeypatch.setattr(bot, "_summary_cache", {})


def test_leader_speeches_are_not_capped(_state):
    bot.STATE["items"]["o1"] = {"id": "o1", "title": "Hun Manet in Sihanoukville", "to": {CID: NOW - 3600}}
    bot.STATE["items"]["o2"] = {"id": "o2", "title": "Hun Manet visits Sihanoukville", "to": {CID: NOW - 1800}}
    speech = {"id": "s", "title": "Hun Manet: Sihanoukville must stay free of scams", "source": "t", "ts": NOW}
    visit = {"id": "v", "title": "Hun Manet tours Sihanoukville port", "source": "t", "ts": NOW}
    assert bot._leader_event_cap_ids(CID, [(speech, set()), (visit, set())], NOW) == {"v"}


def test_live_item_skips_final_dedupe(_state, monkeypatch):
    seen = []
    monkeypatch.setattr(bot, "_final_dedupe_ids", lambda cid, entries, now: seen.extend(e[0]["id"] for e in entries) or set())
    monkeypatch.setattr(bot, "_event_merge_ids", lambda cid, entries, now: set())
    entries = [(dict(PM_LIVE, ts=NOW), set()), ({"id": "x", "title": "Quốc hội họp", "source": "t", "ts": NOW}, set())]
    kept = bot._pre_send_screen(CID, {}, entries, NOW)
    assert [it["id"] for it, _ in kept] == ["pm1", "x"]
    assert seen == ["x"]
