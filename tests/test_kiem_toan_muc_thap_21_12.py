"""21/12 kiểm toán T6, T7 và lỗi mức thấp."""
import time

import bot


def test_du_phong_duoc_lam_moi_khi_nguon_nghi(monkeypatch):
    key = "src:https://example.org/"
    monkeypatch.setattr(bot, "health", lambda k: {"skip_until": time.time() + 3600})
    monkeypatch.setattr(bot, "_fallback_empty_at", {})
    monkeypatch.setitem(bot._feed_cache, key, {"items": [{"id": "cu"}], "at": 0})
    monkeypatch.setattr(bot, "_fetch_fallback_items", lambda k, reason="": [{"id": "moi"}])
    assert bot.fetch_source("https://example.org/") == [{"id": "moi"}]


def test_google_bi_chan_thi_tu_khoa_dung_bing(monkeypatch):
    monkeypatch.setattr(bot, "google_news_temporarily_blocked", lambda: True)
    monkeypatch.setattr(bot, "kw_expansion", lambda kw: {"smart": True, "gq": ["a"], "en": ["b"], "vi": []})
    monkeypatch.setattr(bot, "kw_translations", lambda kw, langs: {})
    urls = bot.keyword_gnews_urls("kw-t7")
    assert urls and all("bing.com" in u for u in urls)


def test_tin_dung_gioi_han_khong_bi_tach():
    assert len(bot.split_message("a" * 1899 + "\n" + "b" * 1900)) == 1


def test_tu_nhat_chi_co_kanji():
    assert bot.clean_term("国境紛争", "ja") == "国境紛争"
