"""Soát 16:10 22/12 (Boss duyệt cả 4 đề xuất): tin quốc tế không neo Campuchia, bài chỉ có "ngày d/m" cũ dù có
published_at, việc thường ngày lọt qua tag 👁, "update" không có số liệu mới. Tin dưới đây là tin thật đã gửi."""
from datetime import datetime

import pytest

import bot
import filter_rules as fr

NOW = datetime(2026, 12, 22, 16, 0, tzinfo=bot.VN_TZ).timestamp()
ALL_TAGS = ["👁 Phát biểu của Thủ tướng Hun Manet", "🔎 Campuchia: chính trị – quân sự – ngoại giao – kinh tế"]


def _item(title, link, desc="", **kw):
    return {"title": title, "link": link, "desc": desc, **kw}


FOREIGN = [
    _item("សមាជិកសភាអាមេរិក អនុម័តសេចក្តីព្រាងច្បាប់ ...", "https://dap-news.com/international/2026/12/22/656274/",
          "វ៉ាស៊ីនតោន ៖ សមាជិកសភាសហរដ្ឋអាមេរិក Trump chip"),
    _item("ទំហំពាណិជ្ជកម្មវៀតណាម ត្រូវបានព្យាករថានឹងឈានដល់កំណត់ត្រាថ្មី ១.២៥ ទ្រីលានដុល្លារនៅឆ្នាំនេះ",
          "https://dap-news.com/international/2026/12/22/656351/", "វៀតណាម៖ ទំហំនាំចេញ-នាំចូលសរុប"),
]
FOREIGN_KEPT = [
    _item("Hun Sen on US sanctions", "https://dap-news.com/international/2026/12/22/1/", "sanction"),
    _item("អាមេរិកដាក់ទណ្ឌកម្មលើក្រុមហ៊ុនកម្ពុជា", "https://dap-news.com/international/2026/12/22/2/", ""),
    _item("Thai PM to attend Mekong-Lancang meeting", "https://dap-news.com/international/2026/12/22/3/", "แม่โขง-ล้านช้าง"),
    _item("ថៃ បញ្ជាទិញប្រព័ន្ធការពារដែនអាកាសថ្មី", "https://freshnews.com.kh/international/1", "Thailand approved a new air defense package"),
    _item("US chip law", "https://dap-news.com/national/2026/12/22/4/", ""),      # không ở mục quốc tế
]
DAILY = [
    "[MPWT] - សិក្ខាសាលាឆ្លុះបញ្ចាំងប្រចាំឆ្នាំស្តីពីការអនុវត្តគម្រោងធ្វើឱ្យប្រសើរឡើងនៃការគ្រប់គ្រងសំរាម",
    "អាជ្ញាធរទន្លេសាប ហាមចាក់ត្រី ឬសំណល់ត្រី ដែលសេសសល់ពីការធ្វើអាជីវកម្មឡូត៍ដាយ ចូលក្នុងទឹកទន្លេសាប",
    "លោក យក់ ចំរើនឫទ្ធិ ប្តេជ្ញាជំរុញកំណើនវិស័យធានារ៉ាប់រងនៅកម្ពុជា បន្ទាប់ពីបោះឆ្នោតជ្រើសរើសជាប្រធានសមាគមធានារ៉ាប់រង",
    "ថ្នាក់ដឹកនាំសមាគមអតីតយុទ្ធជនទស្សនកិច្ចនៅក្រុមហ៊ុនវិនិយោគក្នុងវិស័យផលិតផលជលផល នៅប្រទេសវៀតណាម",
    "ការស្តារព្រៃឈើនៅតំបន់អូរដាំដែក ខេត្តកំពង់ធំ កំពុងមានវឌ្ឍនភាពល្អប្រសើរ",
    "Sea Festival Draws Over 468,000 Visitors in Sihanoukville",
]
DAILY_KEPT = [
    "Sea Festival opening: Hun Manet announces tourism policy",
    "Annual review workshop: World Bank approves USD 50 million loan for waste management",
    "ការស្តារព្រៃឈើ ចុះហត្ថលេខាកិច្ចព្រមព្រៀង",
    "នាយឧត្តមសេនីយ៍ ទៀ សីហា ទស្សនកិច្ចនៅក្រុមហ៊ុន MILDEF ដែលជាក្រុមហ៊ុនឧស្សាហកម្មការពារជាតិរបស់ម៉ាឡេស៊ី",
]


@pytest.mark.parametrize("it", FOREIGN)
def test_foreign_international_without_anchor_is_blocked_on_all_tags(it):
    assert fr.is_foreign_only_without_cambodia_anchor(it)
    for tag in ALL_TAGS + [bot.CAMBO_TAG]:
        assert bot.pre_decide(tag, it) is False


@pytest.mark.parametrize("it", FOREIGN_KEPT)
def test_foreign_exceptions_are_kept(it):
    assert not fr.is_foreign_only_without_cambodia_anchor(it)


@pytest.mark.parametrize("title", DAILY)
def test_routine_daily_event_blocked_even_on_leader_tag(title):
    it = {"title": title, "link": "https://akp.gov.kh/x", "desc": ""}
    assert fr.is_routine_daily_event(it)
    assert bot.pre_decide(ALL_TAGS[0], it) is False


@pytest.mark.parametrize("title", DAILY_KEPT)
def test_routine_daily_event_exceptions(title):
    assert not fr.is_routine_daily_event({"title": title, "link": "https://akp.gov.kh/x", "desc": ""})


def _dated(summary):
    return {"id": "x", "summary": summary, "published_at": NOW - 1000, "time_basis": "source"}


def test_daymonth_only_old_event_with_wrong_published_at_is_old():
    # W61 dailynews.co.th 22/12: bài tháng 7 có published_at do nguồn ghi sai
    assert bot._undated_content_is_old(_dated("Vào ngày 25/7, Quân đội Hoàng gia Thái Lan đã sơ tán khẩn cấp hơn 60.000 người."), NOW)


@pytest.mark.parametrize("summary", [
    "Ngày 20/12, Bộ Nội vụ ra thông cáo.",
    "Nhắc lại vụ ngày 24/7, Bộ trưởng cho biết năm 2026 tình hình đã ổn.",
    "Sự việc ngày 25/7/2026 được xét xử hôm nay.",
    "Vào ngày 25/10 (cách đây hai tháng) có thỏa thuận mới.",
    "",
])
def test_daymonth_only_recent_or_mixed_is_not_old_when_dated(summary):
    assert not bot._undated_content_is_old(_dated(summary), NOW)


def test_replay_or_repeated_figures_update_is_duplicate_candidate():
    ref = "Trợ lý Ngoại trưởng Mỹ gặp Thủ tướng: 12 người dự, 30 hợp đồng"
    assert bot._update_lacks_new_facts("ផ្សាយឡើងវិញ ៖ ព័ត៌មានជាតិ ម៉ោង ៧យប់", ref)
    assert bot._update_lacks_new_facts("Trợ lý Ngoại trưởng Mỹ: 30 hợp đồng, 12 người", ref)
    assert not bot._update_lacks_new_facts("Hai bên ký thêm khoản vay 450 triệu USD, 30 hợp đồng", ref)
    assert not bot._update_lacks_new_facts("Thái Lan mở lại một phần cửa khẩu", ref)
