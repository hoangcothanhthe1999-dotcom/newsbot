"""Báo cáo cuối ngày 3 phần (daily_digest): phần 1 chỉ sự kiện diễn ra đúng hôm nay, phần 2 sự kiện sắp tới,
phần 3 trang chính thức của tổ chức đứng sau các sự kiện đó, trừ trang bot đã đọc."""
import os
import sys
from datetime import date
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import daily_digest as dd

TODAY = date(2026, 12, 18)        # Thứ Sáu
VN = ZoneInfo("Asia/Ho_Chi_Minh")


def _row(title, text, pub=TODAY, **extra):
    item = {"title": title, "title_vi": title, "desc": text, "source": "AKP", "link": "https://akp.gov.kh/a", **extra}
    return item, pub, f"{title} {text}"


def _ans(i, d, q, **extra):
    return {"i": i, "d": d, "p": "day", "c": "hi", "q": q, **extra}


def test_today_only_event_happening_today_yesterday_dropped():
    rows = [_row("Họp báo biên giới", "Bộ Ngoại giao họp báo sáng nay"),
            _row("Thủ tướng tiếp đại sứ", "Thủ tướng tiếp đại sứ hôm qua"),
            _row("Hội chợ", "Hội chợ diễn ra từ 15 đến 20/12")]
    answers = [_ans(1, "2026-12-18", "sáng nay"), _ans(2, "2026-12-17", "hôm qua"),
               {"i": 3, "d": "2026-12-15", "d2": "2026-12-20", "p": "day", "c": "hi", "q": "từ 15 đến 20/12"}]
    out = dd.classify(answers, rows, TODAY)
    assert [e["item"]["title"] for e in out["today"]] == ["Họp báo biên giới"]
    assert out["upcoming"] == []


def test_upcoming_sorted_by_date_and_counts_days_left():
    rows = [_row("Họp UNCLOS", "Phiên họp ngày 5/1/2027 tại The Hague"),
            _row("Quốc hội họp", "Quốc hội họp phiên bất thường ngày 22/12")]
    answers = [_ans(1, "2027-01-05", "ngày 5/1/2027"), _ans(2, "2026-12-22", "ngày 22/12")]
    out = dd.classify(answers, rows, TODAY)
    assert [e["item"]["title"] for e in out["upcoming"]] == ["Quốc hội họp", "Họp UNCLOS"]
    text = dd.render(out, TODAY)
    assert "Thứ Ba 22/12 (còn 4 ngày)" in text
    assert "05/01/2027 (còn 18 ngày)" in text


def test_no_evidence_or_low_confidence_is_not_listed():
    rows = [_row("Tin A", "không nêu ngày"), _row("Tin B", "diễn ra hôm nay")]
    answers = [_ans(1, "2026-12-18", "sáng nay"),                     # câu bằng chứng không có trong bài
               {"i": 2, "d": "2026-12-18", "p": "day", "c": "lo", "q": "hôm nay"}]
    out = dd.classify(answers, rows, TODAY)
    assert out["today"] == [] and out["upcoming"] == []


def test_sources_come_from_event_organisers_and_skip_known_sites():
    rows = [_row("Họp UNCLOS", "Phiên họp ngày 5/1/2027"),
            _row("Quốc hội họp", "Quốc hội họp ngày 22/12"),
            _row("Bộ Y tế báo ca bệnh", "Bộ Y tế báo hôm nay")]
    answers = [_ans(1, "2027-01-05", "ngày 5/1/2027", org="Tòa Trọng tài Thường trực", site="https://www.pca-cpa.org/en/"),
               _ans(2, "2026-12-22", "ngày 22/12", org="Quốc hội Campuchia", site="national-assembly.org.kh"),
               _ans(3, "2026-12-18", "hôm nay", org="Bộ Y tế", site="news.moh.gov.kh")]
    out = dd.classify(answers, rows, TODAY, known_domains={"moh.gov.kh"})
    assert [e["site"] for e in out["sources"]] == ["national-assembly.org.kh", "pca-cpa.org"]
    text = dd.render(out, TODAY)
    assert "Tòa Trọng tài Thường trực (pca-cpa.org)" in text
    assert "moh.gov.kh" not in text.split("3. Nguồn")[1]


def test_bad_site_or_missing_org_not_suggested():
    rows = [_row("Sự kiện", "diễn ra hôm nay"), _row("Sự kiện 2", "diễn ra hôm nay nữa")]
    answers = [_ans(1, "2026-12-18", "hôm nay", org="X", site="javascript:alert(1)"),
               _ans(2, "2026-12-18", "hôm nay nữa", org="", site="good.org")]
    out = dd.classify(answers, rows, TODAY)
    assert out["sources"] == []


def test_same_merged_event_listed_once():
    rows = [_row("Họp báo A", "họp báo sáng nay", ev="e1"), _row("Họp báo B", "họp báo sáng nay", ev="e1")]
    answers = [_ans(1, "2026-12-18", "sáng nay"), _ans(2, "2026-12-18", "sáng nay")]
    assert len(dd.classify(answers, rows, TODAY)["today"]) == 1


def test_independent_event_shadow_verdicts_are_not_treated_as_same_event():
    rows = [_row(f"Sự kiện {i}", "họp báo sáng nay", ev={"999": {"v": "new"}}) for i in range(3)]
    answers = [_ans(i, "2026-12-18", "sáng nay") for i in range(1, 4)]
    assert len(dd.classify(answers, rows, TODAY)["today"]) == 3


def test_empty_sections_have_plain_lines_and_html_is_escaped():
    out = dd.classify([], [], TODAY)
    text = dd.render(out, TODAY)
    assert "TỔNG HỢP CUỐI NGÀY 18/12/2026" in text
    assert "1. Sự kiện nổi bật trong ngày" in text and "2. Sự kiện sắp tới" in text and "3. Nguồn nên thêm" in text
    rows = [_row("<b>x</b> & y", "diễn ra hôm nay", link='https://a.kh/?q="1"')]
    text = dd.render(dd.classify([_ans(1, "2026-12-18", "hôm nay")], rows, TODAY), TODAY)
    assert "&lt;b&gt;x&lt;/b&gt; &amp; y" in text and '&quot;1&quot;' in text


def test_long_report_drops_links_to_fit():
    long = "https://example.com/" + "a" * 800
    rows = [_row(f"Tin {n} " + "x" * 100, f"diễn ra hôm nay {n}", link=long) for n in range(6)]
    answers = [_ans(n + 1, "2026-12-18", f"hôm nay {n}") for n in range(6)]
    text = dd.render(dd.classify(answers, rows, TODAY), TODAY)
    assert len(text) <= dd.MAX_MESSAGE and "<a href" not in text


def test_prepare_uses_publish_date_and_caps_items():
    items = [{"title": f"t{n}", "ts": 1_797_580_800 + n} for n in range(dd.MAX_ITEMS + 5)]   # 18/12/2026 VN
    entries, rows = dd.prepare(items, VN, TODAY)
    assert len(entries) == dd.MAX_ITEMS == len(rows)
    assert rows[0][1] == date(2026, 12, 18)
    assert "Ngày đăng bài: 2026-12-18" in dd.build_prompt(entries)


def test_fallback_says_ai_failed():
    text = dd.fallback([{"title_vi": "Tin lớn", "source": "AKP", "link": "https://akp.gov.kh/x"}], TODAY)
    assert "AI không đọc được" in text and "Tin lớn" in text


def test_sources_show_added_and_rejected_with_reason():
    rows = [_row("Họp UNCLOS", "Phiên họp ngày 5/1/2027"), _row("Quốc hội họp", "Quốc hội họp ngày 22/12")]
    answers = [_ans(1, "2027-01-05", "ngày 5/1/2027", org="Tòa Trọng tài", site="pca-cpa.org"),
               _ans(2, "2026-12-22", "ngày 22/12", org="Quốc hội Campuchia", site="national-assembly.org.kh")]
    out = dd.classify(answers, rows, TODAY)
    out["sources"][0].update(status="added")
    out["sources"][1].update(status="rejected", why="trang chặn bot (robots.txt)")
    part3 = dd.render(out, TODAY).split("3. Nguồn")[1]
    assert "Quốc hội Campuchia (national-assembly.org.kh): ✅ đã tự thêm vào theo dõi" in part3
    assert "Tòa Trọng tài (pca-cpa.org): ❌ không thêm: trang chặn bot (robots.txt)" in part3


def test_undated_items_backfill_today_after_confirmed_and_past_stays_excluded():
    rows = [
        _row("Tin không ngày 1", "ADB hạ dự báo tăng trưởng GDP Campuchia", ev="u1"),
        _row("Sự kiện hôm qua", "Hội nghị diễn ra hôm qua"),
        _row("Biên giới hôm nay", "Cập nhật tình hình biên giới sáng nay", ev="t1"),
        _row("Tin không ngày trùng", "ADB cập nhật báo cáo tăng trưởng", ev="u1"),
        _row("Tin không ngày 2", "IMF khuyến nghị cải cách thuế", ev="u2"),
    ]
    answers = [
        {"i": 1, "d": None, "org": "ADB", "site": "adb.org"},
        _ans(2, "2026-12-17", "hôm qua"),
        _ans(3, "2026-12-18", "sáng nay"),
        {"i": 4, "d": None},
    ]
    out = dd.classify(answers, rows, TODAY)
    assert [e["item"]["title"] for e in out["today"]] == [
        "Biên giới hôm nay",
        "Tin không ngày 1",
        "Tin không ngày 2",
    ]
    assert out["today"][0].get("undated") is False
    assert out["today"][1].get("undated") is True
    assert out["today"][2].get("undated") is True
    text = dd.render(out, TODAY)
    assert "Sự kiện hôm qua" not in text
    assert "Tin không ngày 1" in text and "(chưa nêu ngày sự kiện)" in text
    # Undated items without ev must not crash section 3 rendering
    assert all(e["ev"] is not None for e in out["sources"])


def test_undated_items_are_capped_at_max_today():
    rows = [_row(f"Tin không ngày {i}", "Báo cáo kinh tế Campuchia") for i in range(dd.MAX_TODAY + 3)]
    answers = [{"i": i, "d": None} for i in range(1, dd.MAX_TODAY + 4)]
    out = dd.classify(answers, rows, TODAY)
    assert len(out["today"]) == dd.MAX_TODAY
    assert all(e["undated"] is True for e in out["today"])
