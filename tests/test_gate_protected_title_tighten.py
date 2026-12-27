"""Regression tests: _gate_protected_title does not force-keep rel=no for non-territorial
'cross-border'/'xuyên biên giới' or talkshow/evening-news roundup promos (W42 25/12; W22, W23 26/12)."""
import importlib
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_abcDEF")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    sys.path.remove(ROOT)


def _judge_one(bot, monkeypatch, item, rel="no", why="Không liên quan"):
    now = 1_798_270_000.0
    monkeypatch.setitem(bot.STATE, "items", {})
    monkeypatch.setitem(bot.STATE, "final_gate_seen", {})
    ai_reply = json.dumps([{"i": 1, "viec": "tin kiểm thử", "rel": rel, "why": why, "ev": "new"}])
    monkeypatch.setattr(bot, "_gate_ai", lambda _p: ai_reply)
    return bot._final_gate_verdicts("123", [(dict(item), set())], now)[item["id"]]


@pytest.mark.parametrize(
    "item",
    [
        {
            "id": "w42_2512",
            "title": "ไทย-จีน ลงนามกรอบความร่วมมือแม่โขง-ล้านช้าง ดัน 3 โครงการน้ำข้ามพรมแดน",
            "title_vi": "Thái Lan - Trung Quốc ký thỏa thuận Mekong - Lan Thương, thúc đẩy 3 dự án nước xuyên biên giới",
            "desc": "",
            "summary": "Thỏa thuận hợp tác quản lý nguồn nước xuyên biên giới Thái Lan - Trung Quốc.",
            "source": "Thai PBS",
            "link": "https://www.thaipbs.or.th/news/content/574794",
            "ts": 1_798_270_000.0,
        },
        {
            "id": "w22_2612",
            "title": "FRESH TALK វេទិកាតុមូលប្រចាំសប្តាហ៍៖ ប្រធានបទ «តើការព្យាយាមរក្សាទំនាក់ទំនង មានន័យដូចម្តេចក្នុងដំណើរដោះស្រាយជម្លោះព្រំដែនរវាងកម្ពុជា និងថៃ?»",
            "title_vi": "FRESH TALK Tọa đàm hàng tuần: Chủ đề 'Nỗ lực duy trì quan hệ có ý nghĩa gì trong tiến trình giải quyết tranh chấp biên giới giữa Campuchia và Thái Lan?'",
            "desc": "",
            "summary": "Chương trình tọa đàm hàng tuần Fresh Talk phát sóng trực tiếp thứ Bảy.",
            "source": "Fresh News",
            "link": "https://www.youtube.com/watch?v=oWFy02tJQZM",
            "ts": 1_798_270_000.0,
        },
        {
            "id": "w23_2612",
            "title": 'จับตาชายแดน "ไทย-กัมพูชา" ปี 2570 ภัยคุกคามยังไม่สิ้นสุด ?',
            "title_vi": "Theo dõi biên giới 'Thái Lan - Campuchia' năm 2027: Mối đe dọa vẫn chưa kết thúc?",
            "desc": "",
            "summary": "Bản tin tối cảnh báo tình hình biên giới năm 2027.",
            "source": "Thai PBS",
            "link": "https://www.thaipbs.or.th/program/EveningNews/watch/mlds5w0d2d6r",
            "ts": 1_798_270_000.0,
        },
    ],
)
def test_non_territorial_or_roundup_rel_no_is_dropped(bot, monkeypatch, item):
    assert _judge_one(bot, monkeypatch, item, rel="no") == ("drop", "not_relevant")


def test_real_border_and_official_live_and_conflict_cross_border_still_protected(bot, monkeypatch):
    # Cross-border truce violation must still be protected even if AI wrongly says rel=no.
    truce = {
        "id": "truce_cross_border",
        "title": "Thailand: Cambodia violated truce with cross-border 'accident'",
        "title_vi": "Thái Lan: Campuchia vi phạm lệnh ngừng bắn với sự cố xuyên biên giới",
        "desc": "",
        "summary": "",
        "source": "msn.com",
        "link": "https://www.msn.com/en/test",
        "ts": 1_798_270_000.0,
    }
    assert _judge_one(bot, monkeypatch, truce, rel="no") == ("keep", "ok")

    # Official RGC Spokesperson live border briefing must still be protected.
    rgc_live = {
        "id": "w5_2612",
        "title": "ទូរទស្សន៍ Fresh News ផ្សាយបន្តផ្ទាល់៖ អង្គភាពអ្នកនាំពាក្យរាជរដ្ឋាភិបាលកម្ពុជា រៀបចំការផ្សាយផ្ទាល់ពិសេស «បច្ចុប្បន្នភាពស្តីពីការវិវត្តន៍ស្ថានការណ៍នៅព្រំដែនកម្ពុជា-ថៃ»",
        "title_vi": "Truyền hình Fresh News phát trực tiếp: Đơn vị phát ngôn viên Chính phủ Campuchia cập nhật diễn biến tình hình biên giới Campuchia - Thái Lan",
        "desc": "",
        "summary": "",
        "source": "Fresh News (Khmer)",
        "link": "https://t.me/freshnewsasia/314725",
        "ts": 1_798_270_000.0,
    }
    assert _judge_one(bot, monkeypatch, rgc_live, rel="no") == ("keep", "ok")

    # Regular border talks remain protected.
    talks = {
        "id": "talks_ok",
        "title": "Cambodia-Thailand border talks resume",
        "title_vi": "Đàm phán biên giới Campuchia - Thái Lan nối lại",
        "desc": "",
        "summary": "",
        "source": "AKP",
        "link": "https://akp.gov.kh/post/detail/999",
        "ts": 1_798_270_000.0,
    }
    assert _judge_one(bot, monkeypatch, talks, rel="no") == ("keep", "ok")

    # rel=unsure on non-territorial cross-border still uses _gate_protected (unchanged).
    w42_unsure = {
        "id": "w42_unsure",
        "title": "ไทย-จีน ลงนามกรอบความร่วมมือแม่โขง-ล้านช้าง ดัน 3 โครงการน้ำข้ามพรมแดน",
        "title_vi": "Thái Lan - Trung Quốc ký thỏa thuận Mekong - Lan Thương, thúc đẩy 3 dự án nước xuyên biên giới",
        "desc": "",
        "summary": "",
        "source": "Thai PBS",
        "link": "https://www.thaipbs.or.th/news/content/574794",
        "ts": 1_798_270_000.0,
    }
    assert _judge_one(bot, monkeypatch, w42_unsure, rel="unsure") == ("keep", "ok")


@pytest.mark.parametrize(
    "title",
    [
        "Thai cross-border shelling kills two Cambodian villagers",
        "Cambodia condemns cross-border drone incursion",
        "Cross-border artillery fire hits Cambodian village",
        "Thailand, Cambodia trade cross-border gunfire",
        "Pháo kích xuyên biên giới vào làng Campuchia",
        "Thái Lan nổ súng xuyên biên giới vào Campuchia",
        "Máy bay không người lái xâm nhập xuyên biên giới Campuchia",
        "Thái Lan và Campuchia nối lại thương mại xuyên biên giới",
    ],
)
def test_cross_border_conflict_or_both_countries_stays_protected(bot, title):
    assert bot._gate_protected_title({"id": "x", "title": title, "title_vi": title, "link": "https://example.com/1"})


@pytest.mark.parametrize(
    "title",
    [
        "Thái Lan - Trung Quốc thúc đẩy 3 dự án nước xuyên biên giới trên sông của mình",
        "Thái Lan bàn xâm nhập mặn và nguồn nước xuyên biên giới",
        "Cambodia joins ASEAN cross-border payment scheme",
    ],
)
def test_cross_border_without_conflict_or_both_countries_not_protected(bot, title):
    assert not bot._gate_protected_title({"id": "x", "title": title, "title_vi": title, "link": "https://example.com/1"})
