"""Kiểm thử 31/12 (W46): chặn bài tổng hợp/hướng dẫn du lịch nhắc lại nghị định cũ (không có hành động mới,
sửa đổi, ban hành mới hay năm 2026–2027), nhưng vẫn giữ thông báo nghị định mới hoặc vụ bắt giữ/thu giữ thực tế.
"""

import filter_rules as fr


def test_w46_evergreen_prohibited_goods_list_is_dropped():
    """W46 31/12: msn.com đăng lại hướng dẫn danh mục cấm theo Nghị định 370 (ký 28/12/2023)."""
    it = {
        "title": "Cambodia's full prohibited goods list: vapes, fireworks and waste banned at the border",
        "desc": (
            "Cambodia bans vapes, e-cigarettes, fireworks and industrial waste under Anukret No. 370, "
            "covering items many travellers would not expect on a prohibited list."
        ),
        "source": "msn.com",
    }
    assert fr.is_evergreen_decree_explainer(it) is True
    assert fr.is_routine_daily_event(it) is True


def test_new_decree_or_enforcement_seizure_is_kept():
    new_decree = {
        "title": "Cambodia's full prohibited goods list updated under new sub-decree effective January 2027",
        "desc": "Government signed an amendment adding new items under Anukret No. 370.",
        "source": "Khmer Times",
    }
    seizure = {
        "title": "Cambodia customs seizes 5 tonnes of banned waste at border under Anukret No. 370",
        "desc": "Customs officers intercepted the shipment today.",
        "source": "Khmer Times",
    }
    assert fr.is_evergreen_decree_explainer(new_decree) is False
    assert fr.is_evergreen_decree_explainer(seizure) is False


def test_regular_sub_decree_news_is_kept():
    it = {
        "title": "Cambodia issues Sub-Decree on tax exemptions for border provinces",
        "desc": "The Royal Government issued a sub-decree aimed at supporting local businesses.",
        "source": "AKP",
    }
    assert fr.is_evergreen_decree_explainer(it) is False
