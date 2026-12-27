"""Regression tests: official daily press releases whose 200-char truncated title shares the
same prefix as yesterday's release must not be dropped by title_dedupe when their explicit
'គិតត្រឹម...' / 'as of ...' report date is newer than the matched item's VN day."""
import importlib
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VN = timezone(timedelta(hours=7))


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_abcDEF")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(mod, "save_state", lambda: None)
    monkeypatch.setattr(mod, "trace", lambda *a, **k: None)
    monkeypatch.setattr(mod, "drop_irrelevant", lambda entries, _rc: (entries, []))
    monkeypatch.setattr(mod, "_final_gate_owns_dedupe", lambda: True)
    yield mod
    sys.path.remove(ROOT)


PREFIX_200 = (
    "English Below ក្រសួងមហាផ្ទៃ នៃរាជរដ្ឋាភិបាលកម្ពុជា "
    "ចេញសេចក្ដីប្រកាសព័ត៌មានស្ដីពីការបន្តកាន់កាប់ដែនដីកម្ពុជាដោយខុសច្បាប់ "
    "ការរារាំងជនភៀសសឹកមិនឱ្យវិលចូលលំនៅឋាន និងវិនាសកម្មសង្គម ប្រព្រឹត្តដោយយោធាថៃ គិតត្"
)


def _make_state(bot, sent_ts):
    return {
        "_id": "123",
        "titles": [[sorted(bot.title_tokens(PREFIX_200)), sent_ts, PREFIX_200]],
        "sent": {},
        "pending": {},
    }


def _moi_item(item_id, desc, ts, *, official=True):
    return {
        "id": item_id,
        "title": PREFIX_200,
        "desc": desc,
        "source": "Bộ Nội vụ Campuchia",
        "link": f"https://t.me/moi_news/{item_id}",
        "official": official,
        "ts": ts,
    }


def test_newer_day_official_daily_release_bypasses_title_dedupe(bot, monkeypatch):
    dec25 = datetime(2026, 12, 25, 17, 26, tzinfo=VN).timestamp()
    dec26 = datetime(2026, 12, 26, 18, 26, tzinfo=VN).timestamp()
    cs = _make_state(bot, dec25)
    it = _moi_item(
        "19296",
        "The Ministry of Interior issues a press release on continued occupation as of 26 December 2026. "
        "គិតត្រឹមថ្ងៃទី២៦ ខែធ្នូ ឆ្នាំ២០២៦។",
        dec26,
    )
    monkeypatch.setattr(bot, "recent_titles", lambda _cs: [PREFIX_200])
    out = bot.filter_new(cs, {}, [(it, {"tag"})], dec26)
    assert [x[0]["id"] for x in out] == ["19296"]


def test_same_day_and_older_and_unofficial_still_deduped(bot, monkeypatch):
    dec25 = datetime(2026, 12, 25, 17, 26, tzinfo=VN).timestamp()
    dec26 = datetime(2026, 12, 26, 18, 26, tzinfo=VN).timestamp()
    monkeypatch.setattr(bot, "recent_titles", lambda _cs: [PREFIX_200])

    # Same report date (Dec 25) arriving on Dec 26 morning -> still duplicate.
    cs1 = _make_state(bot, dec25)
    late_dec25 = _moi_item("late25", "Press release as of 25 December 2026.", dec26)
    assert bot.filter_new(cs1, {}, [(late_dec25, {"tag"})], dec26) == []

    # Same VN day (Dec 26 release matched against Dec 26 sent) -> still duplicate.
    cs2 = _make_state(bot, dec26 - 3600)
    dup_dec26 = _moi_item("dup26", "Press release as of 26 December 2026.", dec26)
    assert bot.filter_new(cs2, {}, [(dup_dec26, {"tag"})], dec26) == []

    # Unofficial source with newer date -> still duplicate.
    cs3 = _make_state(bot, dec25)
    unoff = _moi_item("unoff26", "Press release as of 26 December 2026.", dec26, official=False)
    assert bot.filter_new(cs3, {}, [(unoff, {"tag"})], dec26) == []


def test_repeat_of_today_release_still_deduped_when_yesterday_also_in_history(bot, monkeypatch):
    dec25 = datetime(2026, 12, 25, 17, 26, tzinfo=VN).timestamp()
    dec26 = datetime(2026, 12, 26, 18, 26, tzinfo=VN).timestamp()
    monkeypatch.setattr(bot, "recent_titles", lambda _cs: [PREFIX_200])
    desc = "Press release as of 26 December 2026."

    # Both days already sent: a repost of the Dec 26 release is a duplicate.
    cs1 = _make_state(bot, dec25)
    cs1["titles"].append([sorted(bot.title_tokens(PREFIX_200)), dec26, PREFIX_200])
    repeat = _moi_item("rep26", desc, dec26 + 900)
    assert bot.filter_new(cs1, {}, [(repeat, {"tag"})], dec26 + 1800) == []

    # Two copies of the Dec 26 release in one batch: only the first passes.
    cs2 = _make_state(bot, dec25)
    batch = [(_moi_item("first26", desc, dec26), {"tag"}), (_moi_item("second26", desc, dec26 + 60), {"tag"})]
    out = bot.filter_new(cs2, {}, batch, dec26 + 1800)
    assert [x[0]["id"] for x in out] == ["first26"]
