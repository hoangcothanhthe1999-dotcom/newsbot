"""20/12: tin thu ban đêm ra MỘT bản tin sáng gom theo chủ đề, 5 tin quan trọng nhất lên đầu, có link."""
from datetime import datetime

import pytest

import bot
import telegram_delivery as td

NOW = datetime(2026, 12, 21, 6, 0, tzinfo=bot.VN_TZ).timestamp()


def _it(n, hot=1, cat="CHÍNH TRỊ", title_vi=None, **kw):
    it = {"id": f"i{n}", "title": f"Original title {n}", "title_vi": title_vi or f"Tin số {n} về Campuchia",
          "source": f"Báo {n}", "link": f"https://e.com/{n}", "ts": NOW - 3600 * (n % 10), "hot": hot,
          "category": cat, "desc": ""}
    it.update(kw)
    return it


@pytest.fixture(autouse=True)
def _iso(monkeypatch):
    monkeypatch.setitem(bot.STATE, "items", {})
    monkeypatch.setattr(bot, "_summary_cache", {})


def _digest(entries, **kw):
    return bot.format_morning_digest([(it, ["t"]) for it in entries], **kw)


def test_one_message_with_top5_first_then_topics():
    items = [_it(1, hot=1, cat="KINH TẾ - THƯƠNG MẠI"), _it(2, hot=5), _it(3, hot=2, cat="KINH TẾ - THƯƠNG MẠI"), _it(4, hot=4),
             _it(5, hot=3), _it(6, hot=1), _it(7, hot=0, cat="XÃ HỘI"), _it(8, hot=4, cat="XÃ HỘI")]
    out = _digest(items)
    assert len(out) == 1
    text, group = out[0]
    assert text.startswith("🌙 <b>Bản tin đêm</b>: 8 tin")
    assert "<b>⭐ 5 tin quan trọng nhất</b>" in text
    top = text.split("⭐")[1].split("\n\n")[0]
    assert [ln[:2] for ln in top.splitlines()[1:]] == ["1.", "2.", "3.", "4.", "5."]
    assert top.index("Tin số 2") < top.index("Tin số 4") < top.index("Tin số 5")
    rest = text.split("\n\n", 1)[1]
    assert "<b>KINH TẾ - THƯƠNG MẠI</b>" in rest and "<b>CHÍNH TRỊ</b>" in rest and "<b>XÃ HỘI</b>" in rest
    assert '<a href="https://e.com/7">Tin số 7 về Campuchia</a>' in rest
    assert sorted(it["id"] for it, _t in group) == sorted(it["id"] for it in items)


def test_splits_only_over_telegram_limit_and_keeps_every_item():
    items = [_it(n, title_vi=f"Tin dài số {n} " + "chữ " * 60, hot=n % 5) for n in range(1, 61)]
    out = _digest(items)
    assert len(out) > 1
    assert all(len(text) <= 3800 for text, _g in out)
    assert out[1][0].startswith("🌙 <b>Bản tin đêm (tiếp)</b>")
    assert sum(len(g) for _t, g in out) == 60
    assert "⭐" in out[0][0] and "⭐" not in out[1][0]


def test_untranslated_item_left_out():
    bad = _it(9, title_vi="Original title 9")
    out = _digest([_it(1), bad])
    assert [it["id"] for it, _t in out[0][1]] == ["i1"]


def test_summary_only_on_top_items():
    items = [_it(n, hot=5 - n, summary=f"Tóm tắt {n}") for n in range(1, 8)]
    text = _digest(items, want_summary=True)[0][0]
    assert "<i>Tóm tắt 1</i>" in text and "<i>Tóm tắt 6</i>" not in text


def test_html_escaped():
    text = _digest([_it(1, title_vi="Tin <b> & \"x\" về Campuchia")])[0][0]
    assert "Tin &lt;b&gt; &amp; &quot;x&quot; về Campuchia" in text


def test_night_list_goes_out_as_digest_and_live_kept(monkeypatch):
    sent = []
    monkeypatch.setattr(bot, "send", lambda to, text, *a, **k: sent.append(text) or {"message_id": 1})
    monkeypatch.setattr(bot, "_try_claim_send", lambda cs, it: True)
    for name in ("complete_send_claim", "store_item", "release_send_claim", "trace"):
        monkeypatch.setattr(bot, name, lambda *a, **k: None)
    monkeypatch.setattr(bot, "is_leader_live_item", lambda it: it["id"] == "live")
    monkeypatch.delenv("MORNING_DIGEST", raising=False)
    entries = [(_it(1), ["t"]), (_it(2), ["t"]), (_it(3, id="live"), ["t"])]
    entries[2][0]["id"] = "live"
    bot._grant_send_permits("1", entries, bot.time.time())
    bot.send_batch_groups("-1", "1", {"summary": False}, entries, NOW, True, "sent_night_list", "send_error")
    assert len(sent) == 2
    assert sent[1].startswith("🌙 <b>Bản tin đêm</b>: 2 tin")
    assert "Bản tin đêm" not in sent[0] and "Tin số 3" in sent[0]


def test_kill_switch_keeps_old_night_list(monkeypatch):
    sent = []
    monkeypatch.setattr(bot, "send", lambda to, text, *a, **k: sent.append(text) or {"message_id": 1})
    monkeypatch.setattr(bot, "_try_claim_send", lambda cs, it: True)
    for name in ("complete_send_claim", "store_item", "release_send_claim", "trace"):
        monkeypatch.setattr(bot, name, lambda *a, **k: None)
    monkeypatch.setenv("MORNING_DIGEST", "0")
    bot._grant_send_permits("1", [(_it(1), ["t"])], bot.time.time())
    bot.send_batch_groups("-1", "1", {"summary": False}, [(_it(1), ["t"])], NOW, True, "sent_night_list", "send_error")
    assert sent and "Bản tin đêm" not in sent[0] and sent[0].startswith("\U0001f319")


def test_render_is_pure():
    out = td.render_morning_digest([], item_info_fn=dict, importance_fn=lambda it: 0, is_border_fn=lambda it: False,
                                   tz=bot.VN_TZ)
    assert out == []
