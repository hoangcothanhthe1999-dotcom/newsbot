"""19/12 -> 31/12/2026: @PressOCMOfficial đã bỏ hoang từ 31/05/2026 nên đã gỡ khỏi DEFAULT_CHANNELS;
giữ kiểm tra merge_default_channels chỉ nạp 1 lần cho kênh chính thức mới (ví dụ @mocnewsfeed)."""
import bot
import sources


def test_press_ocm_web_remains_while_abandoned_tg_channel_retired():
    assert any(s["url"] == "https://pressocm.gov.kh/" for s in sources.OFFICIAL_SITES)
    assert not any(c["u"].lower() == "pressocmofficial" for c in sources.DEFAULT_CHANNELS)


def test_existing_state_gets_default_channel_once(monkeypatch):
    sample_u = "mocnewsfeed"
    st = {"meta": {"seeded_ch": [str(c["u"]).lower() for c in sources.DEFAULT_CHANNELS if c["u"] != sample_u]},
          "channels": [{"u": "TheAKP"}]}
    monkeypatch.setattr(bot, "DEFAULT_CHANNELS", sources.DEFAULT_CHANNELS)
    bot.merge_default_channels(st)
    assert any(c["u"] == sample_u for c in st["channels"])
    st["channels"] = [c for c in st["channels"] if c["u"] != sample_u]   # chủ bot gỡ kênh
    bot.merge_default_channels(st)
    assert not any(c["u"] == sample_u for c in st["channels"])
