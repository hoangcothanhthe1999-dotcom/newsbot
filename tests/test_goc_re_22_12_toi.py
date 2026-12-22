import pytest

import bot
import filter_rules as fr

WATCH = "👁 Phát biểu của Thủ tướng Hun Manet"


@pytest.mark.parametrize("title", [
    "ពូកែមែន! បេក្ខជន\u200bសិស្ស\u200bមន្ត្រី\u200bក្រមការ\u200b ៣៨នាក់ជាប់\u200bស្ថាពរ\u200b ក្នុង\u200bចំណោមបេក្ខជនចូលប្រឡងជាង\u200b១ម៉ឺននាក់",
    "ឯកឧត្តមឧបនាយករដ្ឋមន្រ្តី ហ៊ុន ម៉ានី ចុះពិនិត្យដំណើរការធ្វើជំរឿនមន្រ្តីជាក់ស្តែង នៃក្រសួងអប់រំ",
    "白马省全力推进高标准公共海滩度假区建设",
    "Huot Hak seeks help from US Embassy to promote Cambodian tourism destinations, events",
])
def test_tin_rac_22_12_bi_chan(title):
    assert bot.pre_decide(bot.CAMBO_TAG, {"title": title, "desc": ""}) is False


def test_tin_on_khong_bi_luat_moi_chan():
    it = {"title": "Cambodia faces prospect of US tariffs over trade practices", "desc": ""}
    assert not fr.is_routine_local_item(it)


def test_chu_de_theo_doi_hun_manet_can_nhac_ten():
    assert fr.is_offtopic_watch(WATCH, {"title": "38 candidates pass civil service exam"})
    assert not fr.is_offtopic_watch(WATCH, {"title": "សម្តេចធិបតី ហ៊ុន ម៉ាណែត ថ្លែង"})
    assert not fr.is_offtopic_watch(WATCH, {"title": "洪玛奈会见代表团"})
    assert not fr.is_offtopic_watch(bot.CAMBO_TAG, {"title": "38 candidates pass civil service exam"})


def test_flash_chi_nghi_ngan(monkeypatch):
    monkeypatch.setattr(bot, "_pref_slow_streak", {})
    assert bot._slow_cool_sec("m") == 300


def test_don_tin_thi_gom_danh_sach(monkeypatch):
    from test_danh_gia_24_11 import _deliver_env, ts_vn
    sent = []
    _deliver_env(monkeypatch, lambda cid, text, *a, **k: sent.append(text) or {"message_id": len(sent)})
    monkeypatch.setattr(bot, "BURST_LIST_AFTER", 3)
    words = ["alpha", "bravo", "cedar", "delta", "ember", "falcon"]
    entries = [({"id": f"b{i}", "title": f"{w} {w}xyz report", "link": f"http://x/{w}", "source": "s",
                 "ts": ts_vn(9)}, ["t"]) for i, w in enumerate(words)]
    cs = {"_id": "1", "titles": [], "sent": {}}
    bot.deliver("1", cs, {"summary": False, "topics": []}, entries, 0.0)
    assert len(sent) == 1 and len(cs["sent"]) == 6


def test_luat_moi_khong_chan_qua_tay():
    assert not fr.is_routine_local_item({"title": "បេក្ខជនគណបក្សប្រជាជនជាប់ឆ្នោត"})
    assert not fr.is_offtopic_watch(WATCH, {"title": "Prime Minister orders tariff talks"})
    assert not fr.is_offtopic_watch(WATCH, {"title": "សម្ដេចធិបតី ថ្លែងអំពីព្រំដែន"})
    assert fr.is_offtopic_watch(WATCH, {"title": "Deputy Prime Minister visits school"})
