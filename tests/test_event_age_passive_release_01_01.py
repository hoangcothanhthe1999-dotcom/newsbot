from datetime import date

import event_age


def test_desc_event_date_passive_press_release_issued_by_old():
    # W12 (01/01/2027): "press release issued by the Ministry of Economy and Finance on Wednesday" -> 30/12/2026
    desc = (
        "January 01, 2027 #Business The government and private-sector leaders have made progress "
        "in addressing longstanding tax, customs and regulatory challenges affecting businesses, "
        "with several proposals accepted for further review, according to a press release issued "
        "by the Ministry of Economy and Finance on Wednesday. READ HERE: https://example.com/article"
    )
    title = "Public-private sector dialogue advances tax, trade reforms"
    ev = event_age.desc_event_date(desc, title, date(2027, 1, 1))
    assert ev == date(2026, 12, 30)
    assert event_age.is_old(ev, date(2027, 1, 1))


def test_desc_event_date_keeps_same_day_and_future_and_followup():
    # Same weekday as anchor -> keep (None)
    same_day = (
        "January 01, 2027 #Business Officials announced new rules, "
        "according to a press release issued by the Ministry of Economy and Finance on Friday."
    )
    assert event_age.desc_event_date(same_day, "New rules", date(2027, 1, 1)) is None

    # Future wording -> keep (None)
    future = (
        "January 01, 2027 #Business The ministry will implement reforms, "
        "according to a statement released by the ministry on Wednesday."
    )
    assert event_age.desc_event_date(future, "Reforms", date(2027, 1, 1)) is None

    # Follow-up/reaction title -> keep (None)
    assert (
        event_age.desc_event_date(
            "January 01, 2027 #National Officials clarified, according to a statement issued by the ministry on Wednesday.",
            "Ministry rejects claims over tax rules",
            date(2027, 1, 1),
        )
        is None
    )
