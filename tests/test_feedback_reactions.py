"""Chủ bot thả 👎 (rác/trùng) hoặc ❤ (quan trọng) lên tin gửi lẻ; nút cũ bị gỡ."""
import pytest

import bot


@pytest.fixture
def calls(monkeypatch):
    monkeypatch.setitem(bot.STATE, "items", {
        "abc123": {"id": "abc123", "title": "t", "mid": {"-100": 5}},
        "other": {"id": "other", "title": "u", "mid": {"-100": 6}},
    })
    monkeypatch.setattr(bot, "_owner_target", lambda: "77")
    monkeypatch.setattr(bot, "save_state", lambda: None)
    out = []
    monkeypatch.setattr(bot, "tg", lambda method, **kw: out.append((method, kw)) or True)
    return out


def _react(emojis, user=77, mid=5):
    bot.handle_reaction({"chat": {"id": -100}, "message_id": mid, "user": {"id": user},
                         "new_reaction": [{"type": "emoji", "emoji": e} for e in emojis]})


def test_dislike_marks_bad(calls):
    _react(["👎"])
    assert bot.STATE["items"]["abc123"]["fb"] == "bad"
    assert "fb" not in bot.STATE["items"]["other"]


@pytest.mark.parametrize("emoji", ["❤", "❤\ufe0f"])
def test_heart_marks_good(calls, emoji):
    _react([emoji])
    assert bot.STATE["items"]["abc123"]["fb"] == "good"


def test_removing_reaction_clears(calls):
    _react(["👎"])
    _react([])
    assert "fb" not in bot.STATE["items"]["abc123"]


def test_other_emoji_clears_label(calls):
    _react(["👎"])
    _react(["👍"])
    assert "fb" not in bot.STATE["items"]["abc123"]


def test_stranger_ignored(calls):
    _react(["👎"], user=999)
    assert "fb" not in bot.STATE["items"]["abc123"]


def test_anonymous_or_unknown_message_ignored(calls):
    bot.handle_reaction({"chat": {"id": -100}, "message_id": 5, "new_reaction": [{"type": "emoji", "emoji": "👎"}]})
    _react(["👎"], mid=999)
    assert all("fb" not in v for v in bot.STATE["items"].values())


def test_old_button_press_removes_keyboard(calls):
    bot.handle_callback({"id": "q", "data": "fb:j:abc123", "from": {"id": 77},
                         "message": {"message_id": 5, "chat": {"id": -100}}})
    methods = [m for m, _ in calls]
    assert "editMessageReplyMarkup" in methods and "answerCallbackQuery" in methods
    assert "fb" not in bot.STATE["items"]["abc123"]


def test_store_item_keeps_label_and_mid(monkeypatch):
    monkeypatch.setitem(bot.STATE, "items", {"x": {"id": "x", "fb": "bad", "mid": {"1": 2}}})
    monkeypatch.setattr(bot, "item_info", lambda it: {})
    bot.store_item({"id": "x", "title": "t", "link": "https://e.com/x", "source": "s", "ts": 1.0, "desc": ""}, "1", [])
    assert bot.STATE["items"]["x"]["fb"] == "bad" and bot.STATE["items"]["x"]["mid"] == {"1": 2}


# --- 20/12: học từ ❤/👎 (đề xuất luật tuần, quản trị viên ẩn danh, kiểm quyền quản trị) -------------------------

def test_anonymous_admin_in_news_group_counts(calls, monkeypatch):
    monkeypatch.setattr(bot, "NEWS_CHAT_ID", "-100")
    monkeypatch.setattr(bot, "_chat_migrated", lambda cid, now=None: None)
    bot.handle_reaction({"chat": {"id": -100}, "message_id": 5, "actor_chat": {"id": -100},
                         "new_reaction": [{"type": "emoji", "emoji": "❤"}]})
    assert bot.STATE["items"]["abc123"]["fb"] == "good"
    assert bot.STATE["items"]["abc123"]["fb_at"] > 0


def test_anonymous_actor_outside_news_group_ignored(calls, monkeypatch):
    monkeypatch.setattr(bot, "NEWS_CHAT_ID", "-200")
    monkeypatch.setattr(bot, "_chat_migrated", lambda cid, now=None: None)
    bot.handle_reaction({"chat": {"id": -100}, "message_id": 5, "actor_chat": {"id": -100},
                         "new_reaction": [{"type": "emoji", "emoji": "👎"}]})
    assert "fb" not in bot.STATE["items"]["abc123"]


def test_reaction_stats_counted(calls, monkeypatch):
    monkeypatch.setitem(bot.STATE, "reaction_stats", {})
    _react(["👎"])
    _react(["👎"], mid=999)
    rs = bot.STATE["reaction_stats"]
    assert rs["seen"] == 2 and rs["matched"] == 1


def test_check_reaction_access_alerts_once_when_not_admin(monkeypatch):
    sent = []
    monkeypatch.setattr(bot, "NEWS_CHAT_ID", "-100")
    monkeypatch.setattr(bot, "_owner_target", lambda: "77")
    monkeypatch.setattr(bot, "news_target", lambda cid: "-100")
    monkeypatch.setattr(bot, "save_state", lambda: None)
    monkeypatch.setattr(bot, "tg", lambda method, **kw: {"status": "member"} if method == "getChatMember" else True)
    monkeypatch.setattr(bot, "send", lambda cid, text, *a, **k: sent.append((cid, text)))
    monkeypatch.setitem(bot.STATE, "reaction_access", {})
    assert bot.check_reaction_access({"id": 5}) is False
    assert bot.check_reaction_access({"id": 5}) is False
    assert len(sent) == 1 and sent[0][0] == "77"
    assert bot.STATE["reaction_access"]["status"] == "member"


def test_check_reaction_access_admin_no_alert(monkeypatch):
    sent = []
    monkeypatch.setattr(bot, "NEWS_CHAT_ID", "-100")
    monkeypatch.setattr(bot, "_owner_target", lambda: "77")
    monkeypatch.setattr(bot, "news_target", lambda cid: "-100")
    monkeypatch.setattr(bot, "save_state", lambda: None)
    monkeypatch.setattr(bot, "tg", lambda method, **kw: {"status": "administrator"})
    monkeypatch.setattr(bot, "send", lambda *a, **k: sent.append(a))
    monkeypatch.setitem(bot.STATE, "reaction_access", {})
    assert bot.check_reaction_access({"id": 5}) is True
    assert not sent


def test_weekly_feedback_rules_only_propose(tmp_path):
    import json
    import subprocess
    import sys
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    items = {}
    for i in range(4):
        items[f"b{i}"] = {"id": f"b{i}", "title": "x", "title_vi": f"Giá vàng hôm nay tăng {i}", "source": "Báo Rác",
                          "to": {"1": 1797000000.0 + i}, "mid": {"-1": i}, "fb": "bad"}
    items["g"] = {"id": "g", "title": "y", "title_vi": "Hun Manet gặp Anutin", "source": "Báo Tốt",
                  "to": {"1": 1797000000.0}, "mid": {"-1": 9}, "fb": "good"}
    items["n"] = {"id": "n", "title": "z", "title_vi": "Tin thường", "source": "Báo Tốt", "to": {"1": 1797000000.0}}
    st = tmp_path / "state.json"
    st.write_text(json.dumps({"items": items, "reaction_stats": {"seen": 5, "matched": 5}}), encoding="utf-8")
    hist, out = tmp_path / "h" / "feedback.jsonl", tmp_path / "o" / "de_xuat.md"
    before = st.read_text(encoding="utf-8")
    subprocess.run([sys.executable, str(root / "scripts" / "feedback_rules.py"), "--state", str(st),
                    "--history", str(hist), "--out", str(out)], check=True)
    md = out.read_text(encoding="utf-8")
    assert "Báo Rác" in md and "giá vàng" in md and "Hun Manet gặp Anutin" in md
    assert "Báo Tốt" not in md.split("## Đề xuất")[1].split("## Tin")[0]
    assert len(hist.read_text(encoding="utf-8").splitlines()) == 5
    assert st.read_text(encoding="utf-8") == before      # không sửa state
    assert "filter_rules" not in (root / "scripts" / "feedback_rules.py").read_text(encoding="utf-8").split('"""', 2)[2]
