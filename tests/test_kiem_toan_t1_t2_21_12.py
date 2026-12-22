"""21/12 kiểm toán T1 (model hết lượt ngày không được gọi lại) và T2 (trần bản tin tính cho cả buổi sáng)."""
import time
from datetime import datetime

import bot


class _Resp:
    status_code = 429
    text = "Daily quota exceeded"

    def __init__(self):
        self.headers = {}


def test_model_het_luot_ngay_khong_bi_goi_lai(monkeypatch):
    calls = []
    monkeypatch.setattr(bot, "_gemini_keys", lambda: ["K1"])
    monkeypatch.setattr(bot, "_gem_key_cool", {})
    monkeypatch.setattr(bot, "_pref_model_cool", {})
    monkeypatch.setattr(bot, "model_candidates", lambda: ["gemini-a", "gemini-b"])
    monkeypatch.setitem(bot._models, "discovered", True)
    monkeypatch.setitem(bot.STATE, "gemini_model_cool", {})
    monkeypatch.setitem(bot.STATE, "gemini_key_cool", {})
    monkeypatch.setattr(bot.requests, "post", lambda url, **_k: calls.append(url) or _Resp())
    for _ in range(3):
        assert bot._gemini_call_keys("p", ["K1"], time.time() + 60) is None
    assert len(calls) == 2


def test_tran_ban_tin_tinh_ca_buoi_sang(monkeypatch):
    sent = []
    monkeypatch.setattr(bot, "drop_irrelevant", lambda e, held=None: (list(e), []))
    monkeypatch.setattr(bot, "_dedupe_morning_batch", lambda c, cs, e, n: list(e))
    monkeypatch.setattr(bot, "_ai_dedupe_morning_batch", lambda c, cs, e, n: list(e))
    monkeypatch.setattr(bot, "_pre_send_screen_impl", lambda c, cs, e, n: list(e))
    monkeypatch.setattr(bot, "translate_titles", lambda items: {str(i["id"]) for i in items})
    monkeypatch.setattr(bot, "news_target", lambda cid: cid)
    monkeypatch.setattr(bot, "_tg_chat_cooling", lambda to: False)
    monkeypatch.setattr(bot, "store_item", lambda *a: None)
    monkeypatch.setattr(bot, "intelligence_observe", lambda e: None)
    monkeypatch.setattr(bot, "_morning_digest_on", lambda: False)
    monkeypatch.setattr(bot, "format_item_batch_groups_marked",
                        lambda part, **k: [("m", list(part))] if part else [])

    def fake_send(to, msg, **k):
        sent.append(msg)
        return True

    monkeypatch.setattr(bot, "send", fake_send)
    cs = bot.chat_state("t2")
    cs.pop("morning_cap", None)
    cs.setdefault("pending", {})
    now = datetime(2026, 12, 22, 6, 5, tzinfo=bot.VN_TZ).timestamp()

    def batch(prefix):
        out = []
        for n in range(4):
            word = ["harbor", "rice", "airport", "tariff", "museum", "dam", "bank", "railway"][n + (4 if prefix == "b" else 0)]
            it = {"id": f"{prefix}{n}", "title": f"{word} {word}{n} {prefix}{word}",
                  "link": f"https://x/{prefix}{n}", "ts": now - 3600}
            cs["pending"][it["id"]] = {"item": it, "tags": [], "queued_at": now - 3600}
            out.append((it, set()))
        return out

    bot.deliver_deferred("t2", cs, batch("a"), now)
    bot.deliver_deferred("t2", cs, batch("b"), now + 600)
    assert cs["morning_cap"]["sent"] == 5
    assert not cs["pending"]
