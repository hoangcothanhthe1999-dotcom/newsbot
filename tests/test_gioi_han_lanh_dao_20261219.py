"""Soát mã 19/12: vá 2 lỗ hổng của giới hạn 2 tin/ngày cùng (lãnh đạo, tỉnh).
1. Dấu ":"/"៖" ở bất kỳ đâu trong tiêu đề không còn làm tin thành "phát biểu" (miễn giới hạn); chỉ tính khi dấu
   đứng ngay sau tên/danh xưng lãnh đạo (lời trích dẫn), giữ đúng quyết định 19/12 miễn giới hạn cho phát biểu.
2. Tiêu đề chỉ ghi danh xưng (សម្ដេចធិបតី, សម្តេចតេជោ…) vẫn được đếm vào giới hạn."""
from datetime import datetime

import pytest

import bot
import filter_rules as fr

NOW = datetime(2026, 12, 19, 9, 0, tzinfo=bot.VN_TZ).timestamp()
CID = "4242"

# Tiêu đề thật bot đã gửi sáng 19/12 (DAP News): lời trích dẫn của Thủ tướng -> vẫn là phát biểu, không bị giới hạn.
QUOTE_1912 = "ព័ត៌មានជាតិ សម្ដេចធិបតី ៖ ត្រូវរួមគ្នាដាច់ខាតកុំឱ្យស្រមោលខ្មៅ ពពកខ្មៅ ត្រឡប់មកវិញនៅក្នុងក្រុងព្រះសីហនុ"


@pytest.fixture
def _state(monkeypatch):
    monkeypatch.setitem(bot.STATE, "items", {})
    monkeypatch.setattr(bot, "_summary_cache", {})


def _it(i, title, ts=NOW):
    return {"id": i, "title": title, "source": "t", "link": f"https://example.com/{i}", "ts": ts, "desc": ""}


@pytest.mark.parametrize("title", [
    "ព័ត៌មានជាតិ៖ សម្ដេចធិបតី ហ៊ុន ម៉ាណែត អញ្ជើញទស្សនាកំពង់ផែក្រុងព្រះសីហនុ",
    "Sihanoukville: PM Hun Manet tours the port",
    "Fresh News: Hun Manet visits Sea Festival in Sihanoukville",
])
def test_colon_elsewhere_is_not_a_speech(title):
    assert not fr.is_top_leader_speech(_it("x", title))


@pytest.mark.parametrize("title", [
    QUOTE_1912,
    "សម្ដេចធិបតី ៖ មានសន្តិភាព ទើបកម្ពុជាអាចរៀបចំបុណ្យសមុទ្រឡើងវិញ",
    "Hun Manet: Sihanoukville must stay free of scams",
    "PM Hun Manet Says Scam Crackdown Slowed Sihanoukville's Economy",
])
def test_leader_quote_or_speech_verb_is_still_a_speech(title):
    assert fr.is_top_leader_speech(_it("x", title))


def test_honorific_only_titles_are_counted(_state):
    bot.STATE["items"]["o1"] = {"id": "o1", "title": "សម្ដេចធិបតី អញ្ជើញទៅក្រុងព្រះសីហនុ", "to": {CID: NOW - 3600}}
    bot.STATE["items"]["o2"] = {"id": "o2", "title": "សម្តេចធិបតី ជួបពលរដ្ឋនៅខេត្តព្រះសីហនុ", "to": {CID: NOW - 1800}}
    third = _it("c", "សម្ដេចមហាបវរធិបតី អញ្ជើញទស្សនាបុណ្យសមុទ្រ ខេត្តព្រះសីហនុ")
    assert bot._leader_event_cap_ids(CID, [(third, set())], NOW) == {"c"}


def test_hun_sen_honorific_is_counted(_state):
    batch = [(_it(str(n), "សម្តេចតេជោ អញ្ជើញទៅខេត្តសៀមរាប", NOW - 60 + n), set()) for n in range(3)]
    assert bot._leader_event_cap_ids(CID, batch, NOW) == {"2"}


def test_colon_prefix_title_is_capped_but_quote_is_not(_state):
    bot.STATE["items"]["o1"] = {"id": "o1", "title": "Hun Manet in Sihanoukville", "to": {CID: NOW - 3600}}
    bot.STATE["items"]["o2"] = {"id": "o2", "title": "Hun Manet visits Sihanoukville", "to": {CID: NOW - 1800}}
    prefixed = _it("p", "ព័ត៌មានជាតិ៖ សម្ដេចធិបតី ហ៊ុន ម៉ាណែត អញ្ជើញទស្សនាកំពង់ផែក្រុងព្រះសីហនុ", NOW - 20)
    quote = _it("q", QUOTE_1912, NOW - 10)
    assert bot._leader_event_cap_ids(CID, [(prefixed, set()), (quote, set())], NOW) == {"p"}
