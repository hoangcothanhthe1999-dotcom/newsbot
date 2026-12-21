"""Soát 16:10 21/12 (Boss duyệt 5 đề xuất): bài cũ không ngày đăng, tin nước khác/Thái còn hở, việc thường ngày,
thông cáo không tiêu đề, bài đăng lại đã bị loại vì trùng. Tin dưới đây là tin thật đã gửi."""
from datetime import datetime

import pytest

import bot
import filter_rules as fr

NOW = datetime(2026, 12, 21, 7, 0, tzinfo=bot.VN_TZ).timestamp()

OLD = [
    "Bộ Quốc phòng Thái Lan yêu cầu tổ chức tuyển quân năm 2023 từ ngày 1 đến 20 tháng 4 năm 2023.",
    "Vào lúc 18h10 ngày 23/8, tại tỉnh Ubon Ratchathani, Thủ tướng Anutin đã thăm binh sĩ bị thương.",
]
FRESH = [
    "Ngày 20/12, Bộ Nội vụ ra thông cáo.",
    "Năm 2026, xuất khẩu tăng 20% so với năm 2025.",
    "Dự án khởi công năm 2023, năm 2027 sẽ hoàn thành.",
    "Ngân sách năm 2027 được thông qua.",
    "Nhắc lại vụ ngày 24/7, Bộ trưởng cho biết năm 2026 tình hình đã ổn.",
    "Đường dây nóng hoạt động 24/7.",
    "UN Comtrade công bố số liệu thương mại năm 2025 của Campuchia.",
    "Cuối tháng 11/2026 hai bên đàm phán; trong năm 2025 du lịch chiếm 9,4% GDP.",
]


def _undated(summary):
    return {"id": "x", "summary": summary, "time_basis": "state_first_seen"}


@pytest.mark.parametrize("summary", OLD)
def test_undated_old(summary):
    assert bot._undated_content_is_old(_undated(summary), NOW)


@pytest.mark.parametrize("summary", FRESH)
def test_undated_fresh_kept(summary):
    assert not bot._undated_content_is_old(_undated(summary), NOW)


ROUTINE = [
    "ឯកឧត្តម ឧត្តមសេនីយ៍ឯក ជា ពៅ ដឹកនាំក្រុមប្រចាំបញ្ជាវេនទី៤ ដើម្បីតាមដានសភាពការណ៍ តាមព្រំដែនកម្ពុជា-ថៃ",
    "🔴 លួច\u200bដុត\u200bធ្យូង\u200bលែង\u200bរួច\u200b! កម្លាំង\u200bចម្រុះ\u200bចុះ\u200bបង្ក្រាប និង\u200bវា.យ\u200bកម្ទេច\u200bឡធ្យូង\u200bខុសច្បាប់",
    "ប្រវត្តិរូបសង្ខេប ឯកឧត្តម វ៉ាង ហូនីង (Wang Huning)",
    "MISTI extends product registration campaign through 2027 as registrations surge",
    "កម្ពុជាធ្វើជាម្ចាស់ផ្ទះសន្និសីទអន្តរជាតិលើកទី១ ស្តីពីវេជ្ជសាស្ត្របុរាណ",
    "ធនាគារជាតិនៃកម្ពុជា បើកសិក្ខាសាលាផ្សព្វផ្សាយពីប្រាក់រៀល",
    "41 arrested in Pailin casino raid",
    "ชายแดนสุรินทร์คึกคัก นักท่องเที่ยวร่วมวิ่งรำลึกทหารกล้า",
]


@pytest.mark.parametrize("title", ROUTINE)
def test_routine_dropped(title):
    assert bot.pre_decide(bot.CAMBO_TAG, {"title": title, "desc": "", "domain": "t.me", "link": "https://t.me/a/1"}) is False


@pytest.mark.parametrize("title", [
    "Cambodia, Malaysia agree to expand military training",
    "នាយឧត្តមសេនីយ៍ ទៀ សីហា ទស្សនកិច្ចនៅក្រុមហ៊ុន MILDEF ដែលជាក្រុមហ៊ុនឧស្សាហកម្មការពារជាតិរបស់ម៉ាឡេស៊ី",
    "US sanctions casino operator after raid in Cambodia",
    "Hun Manet: traditional medicine is part of national strategy",
])
def test_not_dropped(title):
    it = {"title": title, "desc": "", "domain": "khmertimeskh.com", "source": "Khmer Times",
          "link": "https://www.khmertimeskh.com/1"}
    assert not fr.is_third_country_only_news(it)
    if "medicine" not in title:
        assert not fr.is_routine_minor_item(it)


@pytest.mark.parametrize("title", ["ម៉ាឡេស៊ី ដំឡើងកម្រិតប្រកាសអាសន្នសន្តិសុខសាយប័រ", "Malaysia opposition urges Anwar to dissolve parliament"])
def test_malaysia_domestic_dropped(title):
    assert fr.is_third_country_only_news({"title": title, "desc": "", "domain": "thmeythmey.com"})


def test_asean_alone_is_not_a_cambodia_anchor_for_thai_items():
    it = {"title": "SCGPรุกลงทุนในอาเซียน", "desc": "", "domain": "mgronline.com"}
    assert fr.thai_item_needs_cambodia_link(it)
    assert not fr.is_thai_domestic_only_news(it)      # vẫn tới AI, AI mạnh được nêu tác động


def test_generic_title_gets_body():
    title = fr.descriptive_title(["Press Release", "Unofficial Translation",
                                  "The Spokeswoman wishes to inform the public as follows: The CLG facilitated a visit for AOT-KH."])
    assert title == "Press Release: The CLG facilitated a visit for AOT-KH."
    assert fr.descriptive_title(["PM visits Kratie", "body"]) == "PM visits Kratie"
    assert fr.descriptive_title(["Press Release"]) == "Press Release"


def test_dup_title_key():
    a = {"title": "Chak Angre Krom–Prek Pra Bridge reaches 88% completion", "source": "Khmer Times", "link": "a"}
    assert bot._dup_title_key(a) == bot._dup_title_key(dict(a, link="b"))
    assert bot._dup_title_key({"title": "Press Release", "source": "x"}) == ""


def test_reposted_duplicate_is_dropped_without_ai(monkeypatch):
    monkeypatch.setattr(bot, "ai_available", lambda: False)
    title = "Chak Angre Krom–Prek Pra Bridge reaches 88% completion"
    first = {"id": "a1", "title": title, "source": "Khmer Times", "link": "https://t.me/k/1", "_event_duplicate": True}
    second = {"id": "a2", "title": title, "source": "Khmer Times", "link": "https://t.me/k/2"}
    cs = {}
    assert bot._pre_send_screen("1", cs, [(first, [])], NOW) == []
    assert bot._pre_send_screen("1", cs, [(second, [])], NOW + 3600) == []
