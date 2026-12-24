from datetime import date

import event_reminder as er

TODAY = date(2026, 12, 24)


def test_records_only_future_and_merges_same_story():
    st = {}
    assert not er.record(st, "a", "Past meeting", "u", TODAY, "1", TODAY)
    assert not er.record(st, "a", "No date", "u", None, "1", TODAY)
    assert er.record(st, "a", "Cambodia Thailand JBC meeting in Phnom Penh", "u", date(2026, 12, 25), "1", TODAY)
    assert not er.record(st, "b", "Cambodia, Thailand JBC meeting set in Phnom Penh", "v", date(2026, 12, 25), "1", TODAY)
    assert len(st[er.KEY]) == 1


def test_due_once_per_chat_and_prunes_past():
    st = {}
    er.record(st, "a", "Naval exercise <start>", "u", date(2026, 12, 25), "1", TODAY)
    rows = er.due(st, "1", TODAY)
    assert len(rows) == 1
    assert "25/12" in er.message(rows, TODAY) and "&lt;start&gt;" in er.message(rows, TODAY)
    rows[0][1]["done"].append("1")
    assert er.due(st, "1", TODAY) == []
    assert er.due(st, "1", date(2026, 12, 26)) == [] and st[er.KEY] == {}


def test_bot_sends_once_and_respects_hours(monkeypatch):
    from datetime import datetime, timedelta

    import bot

    sent = []
    now = datetime(2026, 12, 24, 9, 0, tzinfo=bot.VN_TZ)
    state = {}
    er.record(state, "a", "JBC meeting", "https://x", now.date() + timedelta(days=1), "1", now.date())
    monkeypatch.setattr(bot, "STATE", state)
    monkeypatch.setattr(bot, "save_state", lambda: None)
    monkeypatch.setattr(bot, "send", lambda cid, text: sent.append(text) or True)
    bot.send_event_reminders({"1": {}}, now.replace(hour=3).timestamp())
    assert sent == []
    bot.send_event_reminders({"1": {}}, now.timestamp())
    bot.send_event_reminders({"1": {}}, now.timestamp())
    assert len(sent) == 1
