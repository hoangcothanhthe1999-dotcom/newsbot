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


def test_gui_bu_phan_giua_van_tra_message_id_phan_cuoi(monkeypatch):
    """Kiểm toán 22/12: phần giữa lỗi, phần cuối đã tới; lượt gửi bù phải trả message_id của phần cuối."""
    ids, fail = iter(range(101, 110)), {"on": True}

    def fake_tg(method, **kw):
        if fail["on"] and kw["text"].startswith("b"):
            bot._last_tg_error[0] = "Bad Request"
            return None
        bot._last_tg_error[0] = None
        return {"message_id": next(ids), "text": kw["text"][0]}

    monkeypatch.setattr(bot, "tg", fake_tg)
    monkeypatch.setattr(bot, "_tg_wait", lambda s: True)
    monkeypatch.setattr(bot, "_sent_parts", {})
    text = "\n".join(c * 3000 for c in "abc")
    assert bot.send("1", text) is None
    fail["on"] = False
    assert bot.send("1", text) == {"message_id": 102, "text": "c"}
    assert not bot._sent_parts
