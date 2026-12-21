"""21/12: các lỗi mức thấp còn lại của kiểm toán tuần."""
import bot


def test_http_khong_dung_proxy_moi_truong():
    assert bot.HTTP.trust_env is False


def test_tin_dai_gui_do_khong_lap_phan_da_toi(monkeypatch):
    sent, fail = [], {"on": True}

    def fake_tg(method, **kw):
        if fail["on"] and kw["text"].startswith("b"):
            return None
        sent.append(kw["text"][0])
        return {"message_id": 1}

    monkeypatch.setattr(bot, "tg", fake_tg)
    monkeypatch.setattr(bot, "_tg_wait", lambda s: True)
    monkeypatch.setattr(bot, "_sent_parts", {})
    text = "a" * 3000 + "\n" + "b" * 3000
    assert bot.send("1", text) is None
    fail["on"] = False
    assert bot.send("1", text)
    assert sent == ["a", "b"]
    assert not bot._sent_parts
