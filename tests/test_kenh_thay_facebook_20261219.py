"""19/12 Boss: bù bài Facebook bằng kênh Telegram/YouTube chính chủ. Press OCM thêm kênh Telegram đã đối chiếu
từ trang pressocm.gov.kh; state cũ được nạp kênh mới qua merge_default_channels."""
import bot
import sources


def test_press_ocm_telegram_in_defaults():
    row = next(c for c in sources.DEFAULT_CHANNELS if c["u"] == "PressOCMOfficial")
    assert row["official"] is True and "Press OCM" in row["title"]


def test_existing_state_gets_press_ocm_once(monkeypatch):
    st = {"meta": {"seeded_ch": [str(c["u"]).lower() for c in sources.DEFAULT_CHANNELS if c["u"] != "PressOCMOfficial"]},
          "channels": [{"u": "TheAKP"}]}
    monkeypatch.setattr(bot, "DEFAULT_CHANNELS", sources.DEFAULT_CHANNELS)
    bot.merge_default_channels(st)
    assert any(c["u"] == "PressOCMOfficial" for c in st["channels"])
    st["channels"] = [c for c in st["channels"] if c["u"] != "PressOCMOfficial"]   # chủ bot gỡ kênh
    bot.merge_default_channels(st)
    assert not any(c["u"] == "PressOCMOfficial" for c in st["channels"])
