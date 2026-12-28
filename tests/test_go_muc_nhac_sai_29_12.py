"""29/12: mục nhắc ghi trước PR #572 có ngày sai vẫn nằm trong state; phải gỡ mà không đụng mục đúng."""
from datetime import date

import event_reminder as er

TODAY = date(2026, 12, 29)


def _state(iso, summary, item=True):
    rec = {"date": iso, "title": "Tin", "link": "https://x.y/a", "chats": ["1"], "done": []}
    return {er.KEY: {"a": rec}, "items": {"a": {"summary": summary}} if item else {}}


def test_entry_whose_summary_never_mentions_the_day_is_removed_early():
    st = _state("2027-01-01", "Các khu lừa đảo chiếm đoạt khoảng 43 tỷ USD mỗi năm; luật mới có từ tháng 1 năm 2027.")
    assert er.due(st, "1", TODAY) == [] and st[er.KEY] == {}


def test_last_day_of_a_range_is_removed_but_first_day_stays():
    text = "Hội nghị diễn ra từ ngày {}-{}/1/2027 tại Phnôm Pênh."
    bad = _state("2027-01-05", text.format(3, 5))
    assert er.due(bad, "1", date(2027, 1, 4)) == [] and bad[er.KEY] == {}
    good = _state("2027-01-03", text.format(3, 5))
    assert [k for k, _r in er.due(good, "1", date(2027, 1, 2))] == ["a"]


def test_correct_or_uncheckable_entries_are_kept():
    for st in (_state("2027-01-04", "Kỳ họp thứ 7 diễn ra vào ngày 04/01/2027."), _state("2027-01-04", ""),
               _state("2027-01-04", "", item=False)):
        assert [k for k, _r in er.due(st, "1", date(2027, 1, 3))] == ["a"]


def test_range_written_without_the_word_ngay_is_understood():
    """Tin thật: lễ Ngày Hòa bình "kéo dài ba ngày từ 29 đến 31/12/2026"."""
    text = 'Lễ kỷ niệm 28 năm "Ngày Hòa bình" kéo dài ba ngày từ 29 đến 31/12/2026 tại Phnôm Pênh.'
    st = _state("2026-12-29", text)
    assert [k for k, _r in er.due(st, "1", date(2026, 12, 28))] == ["a"]
    assert er.confirmed_day(date(2026, 12, 31), text, date(2026, 12, 27)) == date(2026, 12, 29)
