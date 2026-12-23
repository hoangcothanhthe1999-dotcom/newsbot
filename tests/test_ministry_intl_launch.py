import pytest

import bot
from filter_rules import CAMBO_TAG, is_ministry_intl_launch


@pytest.mark.parametrize("title", [
    "MISTI, UNCTAD launch consultations to address gender gaps in science and innovation",
    "ក្រសួងឧស្សាហកម្ម និងអង្គការ UNCTAD ពិគ្រោះយោបល់ ដើម្បីដោះស្រាយគម្លាតយេនឌ័រក្នុងវិស័យវិទ្យាសាស្ត្រ និងនវានុវត្តន៍",
    "Ministry of Commerce and UNDP launch digital trade project",
])
def test_launch_kept(title):
    it = {"id": "x", "title": title, "desc": "", "domain": "khmertimeskh.com", "link": "https://khmertimeskh.com/1"}
    assert is_ministry_intl_launch(it)
    assert bot.pre_decide(CAMBO_TAG, it) is True


@pytest.mark.parametrize("title", [
    "MISTI, UNIDO hold training workshop for women entrepreneurs",
    "ក្រសួង និង UNDP បើកសិក្ខាសាលាពិគ្រោះយោបល់",
    "Ministry and UNICEF celebrate anniversary, launch campaign",
    "MISTI reviews progress data for STI Roadmap 2030",
    "UNDP launches report on Cambodia",
    "Ministry of Commerce launches digital trade project",
    "MISTI, UNDP launch innovation workshop",
    "Cambodia policy update",
])
def test_routine_not_forced(title):
    assert not is_ministry_intl_launch({"title": title})


def test_unrelated_item_stays_blocked_by_earlier_rules():
    it = {"id": "y", "title": "Ministry of Commerce, UNDP launch project", "desc": "", "domain": "msn.com",
          "link": "https://www.msn.com/vi-vn/1"}
    assert bot.pre_decide(CAMBO_TAG, it) is False
