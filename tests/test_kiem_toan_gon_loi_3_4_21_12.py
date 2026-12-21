"""Kiểm toán gọn 21/12, Boss "Sửa luôn hết đi".
Lỗi 3: bản tin định kỳ cùng nguồn, cùng tiêu đề nhưng nội dung mới bị bỏ thẳng như bài đăng lại (không qua AI).
Lỗi 4: "traditional medicine" chặn nhầm tin ký MoU y học cổ truyền."""
from datetime import datetime

import pytest

import bot
import filter_rules as fr

NOW = datetime(2026, 12, 21, 7, 0, tzinfo=bot.VN_TZ).timestamp()

TITLE = "Daily update on the situation along the Cambodia-Thailand border"


def test_dup_title_key_depends_on_body():
    a = {"title": TITLE, "source": "MND", "desc": "On 20 December the situation remained calm along all sectors."}
    b = dict(a, desc="On 21 December Thai troops fired artillery near Preah Vihear temple.")
    assert bot._dup_title_key(a) != bot._dup_title_key(b)
    assert bot._dup_title_key(a) == bot._dup_title_key(dict(a, link="other"))


def test_periodic_bulletin_with_new_body_is_not_dropped_without_ai(monkeypatch):
    monkeypatch.setattr(bot, "ai_available", lambda: False)
    first = {"id": "b1", "title": TITLE, "source": "MND", "link": "https://t.me/m/1",
             "desc": "On 20 December the situation remained calm along all sectors.", "_event_duplicate": True}
    second = {"id": "b2", "title": TITLE, "source": "MND", "link": "https://t.me/m/2",
              "desc": "On 21 December Thai troops fired artillery near Preah Vihear temple."}
    cs = {}
    assert bot._pre_send_screen("1", cs, [(first, [])], NOW) == []
    kept = bot._pre_send_screen("1", cs, [(second, [])], NOW + 3600)
    assert [it["id"] for it, _t in kept] == ["b2"]


def test_exact_repost_still_dropped(monkeypatch):
    monkeypatch.setattr(bot, "ai_available", lambda: False)
    body = "The bridge reached 88 percent completion, the ministry said."
    first = {"id": "c1", "title": TITLE, "source": "KT", "link": "https://t.me/k/1", "desc": body,
             "_event_duplicate": True}
    second = {"id": "c2", "title": TITLE, "source": "KT", "link": "https://t.me/k/2", "desc": body}
    cs = {}
    assert bot._pre_send_screen("1", cs, [(first, [])], NOW) == []
    assert bot._pre_send_screen("1", cs, [(second, [])], NOW + 3600) == []


@pytest.mark.parametrize("title", [
    "Cambodia and China sign MoU on traditional medicine cooperation",
    "កម្ពុជា និងចិន ចុះហត្ថលេខាលើអនុស្សរណៈស្តីពីវេជ្ជសាស្ត្របុរាណ",
    "Health ministry launches national traditional medicine policy",
])
def test_traditional_medicine_policy_not_routine(title):
    assert not fr.is_routine_minor_item({"title": title})

