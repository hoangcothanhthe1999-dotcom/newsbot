"""30/12: luật biên giới không cứu tọa đàm, bản tin gộp, NGO, đánh giá chung, việc nội bộ Thái khi AI chấm rel=no;
bài phân tích biên giới thì Boss chốt GIỮ. Tiêu đề và lý do AI chép từ log thật 26-30/12."""
import importlib
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOW = 1_798_270_000.0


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


def _judge(bot, monkeypatch, title, title_vi, why, rel="no", **extra):
    item = {"id": "x1", "title": title, "title_vi": title_vi, "desc": "", "summary": "", "source": "msn.com",
            "link": "https://www.msn.com/th-th/x", "ts": NOW, **extra}
    monkeypatch.setitem(bot.STATE, "items", {})
    monkeypatch.setitem(bot.STATE, "final_gate_seen", {})
    reply = json.dumps([{"i": 1, "viec": "tin kiểm thử", "rel": rel, "why": why, "ev": "new"}])
    monkeypatch.setattr(bot, "_gate_ai", lambda _p: reply)
    return bot._final_gate_verdicts("123", [(item, set())], NOW)["x1"]


MOU = ("เปลี่ยนกรอบเจรจา แต่ปัญหายังไม่จบ! อนาคตเขตแดนไทย-กัมพูชากับ MOU 43-44",
       "Thay đổi khung đàm phán nhưng vấn đề chưa kết thúc! Tương lai biên giới Thái Lan - Campuchia với MOU 43-44")
TAK = ("ตร.-ปกครอง-ทหาร สนธิกำลังคุมเข้มชายแดนตาก สกัดแก๊งค้าอาวุธสงครามข้ามชาติ",
       "Cảnh sát, chính quyền và quân đội Thái Lan phối hợp kiểm soát chặt biên giới Tak, ngăn chặn băng nhóm buôn lậu vũ khí")
NGO = ("លោក សួន សេរីរដ្ឋា៖ ខ្សែបន្ទាត់ព្រំដែនអន្តរជាតិមិនអាចកំណត់ដោយរបងលួស ឬកម្លាំងទ័ពឡើយ ខណៈកម្ពុជាប្រើផ្លូវច្បាប់",
       "Ông Suon Serey Ratha: Đường biên giới quốc tế không thể bị xác định bởi hàng rào thép gai, Campuchia sử dụng con đường pháp lý")
MLC_GENERAL = ("កិច្ចសហប្រតិបត្តិការមេគង្គ-ឡានឆាង ផ្តល់ប្រយោជន៍ច្រើនដល់ការអភិវឌ្ឍកម្ពុជា ទាំងទំនាក់ទំនង និង...",
               "Hợp tác Mekong-Lan Thương mang lại nhiều lợi ích cho sự phát triển của Campuchia, cả về quan hệ và vấn đề biên giới")


@pytest.mark.parametrize("titles, why", [
    (TAK, "Vụ việc nội bộ Thái Lan, không liên quan Campuchia."),
    (NGO, "Chỉ là phát biểu của lãnh đạo tổ chức phi chính phủ."),
    (MLC_GENERAL, "Chỉ là đánh giá chung, không có việc mới."),
])
def test_real_leaks_are_dropped(bot, monkeypatch, titles, why):
    item = {"title": titles[0], "title_vi": titles[1], "source": "msn.com", "link": "https://www.msn.com/th-th/x"}
    assert bot._gate_protected_title(item)      # đúng là lối cứu cũ đã cho lọt
    assert _judge(bot, monkeypatch, titles[0], titles[1], why) == ("drop", "not_relevant")


def test_border_analysis_is_kept_boss_30_12(bot, monkeypatch):
    assert _judge(bot, monkeypatch, MOU[0], MOU[1], "Bài phân tích tổng hợp, không có việc mới.") == ("keep", "ok")


def test_ai_cannot_call_a_cambodia_border_title_thai_internal(bot, monkeypatch):
    got = _judge(bot, monkeypatch, "Thai troops fire at Cambodian border village",
                 "Quân Thái nổ súng vào làng biên giới Campuchia", "Việc nội bộ Thái Lan, không liên quan Campuchia.")
    assert got == ("keep", "ok")


def test_other_reasons_official_and_unsure_keep_old_behaviour(bot, monkeypatch):
    talks = ("Cambodia-Thailand border talks resume", "Đàm phán biên giới Campuchia - Thái Lan nối lại")
    assert _judge(bot, monkeypatch, talks[0], talks[1], "Không đủ tầm quốc gia") == ("keep", "ok")
    assert _judge(bot, monkeypatch, NGO[0], NGO[1], "Tổ chức phi chính phủ", official=True) == ("keep", "ok")
    assert _judge(bot, monkeypatch, NGO[0], NGO[1], "Tổ chức phi chính phủ", rel="unsure") == ("keep", "ok")
