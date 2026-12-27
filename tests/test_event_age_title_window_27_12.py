"""Regression tests for stale official notice titles older than 45 days (27/12/2026 audit)."""
from datetime import date

import pytest

import event_age as ea

TODAY = date(2026, 12, 27)


@pytest.mark.parametrize("title, expected", [
    (
        "សេចក្តីជូនដំណឹង៖ ស្តីពីថ្លៃលក់រាយប្រេងឥន្ធនៈនៅតាមស្ថានីយសម្រាប់ការអនុវត្តចាប់ពីវេលាម៉ោង ១ រសៀលថ្ងៃទី១ ដល់ថ្ងៃទី១១ ខែវិច្ឆិកា ឆ្នាំ២០២៦ ថ្ងៃទី០១ ខែវិច្ឆិកា ឆ្នាំ២០២៦ អានបន្ថែម",
        date(2026, 11, 11),
    ),
    (
        "សេចក្តីជូនដំណឹង៖ ស្តីពីថ្លៃលក់រាយប្រេងឥន្ធនៈនៅតាមស្ថានីយសម្រាប់ការអនុវត្តចាប់ពីវេលាម៉ោង ១ រសៀលថ្ងៃទី២១ ខែតុលា ដល់ថ្ងៃទី១ ខែវិច្ឆិកា ឆ្នាំ២០២៦ ថ្ងៃទី២១ ខែតុលា ឆ្នាំ២០២៦ អានបន្ថែម",
        date(2026, 11, 1),
    ),
    (
        "សេចក្តីជូនដំណឹងស្តីពី៖ ការចូលរួមរបស់ព្រះរាជាណាចក្រកម្ពុជា ក្នុងពិព័រណ៍ SIAL Paris 2026 ថ្ងៃទី១៧ ដល់ថ្ងៃទី២១ ខែតុលា ឆ្នាំ២០២៦",
        date(2026, 10, 21),
    ),
    (
        "Public Notification On Resolving Issues Related on Internet Services Usage Escalation, 20 August 2026",
        date(2026, 8, 20),
    ),
])
def test_stale_notice_titles_between_46_and_180_days_are_flagged_old(title, expected):
    ev = ea.title_event_date(title, TODAY)
    assert ev == expected
    assert ea.is_old(ev, TODAY)


def test_current_future_ending_notice_stays_kept():
    title = (
        "សេចក្តីជូនដំណឹង៖ ស្តីពីថ្លៃលក់រាយប្រេងឥន្ធនៈនៅតាមស្ថានីយសម្រាប់ការអនុវត្តចាប់ពីថ្ងៃទី២១ ខែធ្នូ ឆ្នាំ២០២៦ "
        "ដល់ថ្ងៃទី១ ខែមករា ឆ្នាំ២០២៧ ថ្ងៃទី២១ ខែធ្នូ ឆ្នាំ២០២៦ អានបន្ថែម"
    )
    ev = ea.title_event_date(title, TODAY)
    assert ev == date(2027, 1, 1)
    assert not ea.is_old(ev, TODAY)


@pytest.mark.parametrize("title", [
    "Remembering the 17 April 1975 evacuation",
    "Cambodia marks 47th anniversary of 7 January 1979",
    "Cambodia rejects Thai claims about 17 September 2026 clash",
    "UN report recalls 10 October 2025 border talks in anniversary note",
])
def test_historical_anniversary_and_followup_titles_stay_unblocked(title):
    assert ea.title_event_date(title, TODAY) is None


@pytest.mark.parametrize("title", [
    "Cambodia urges Thailand to honour 28 July ceasefire",
    "Cambodia calls on Thailand to implement October 26 Joint Declaration",
    "18 Cambodian soldiers captured on July 29 return home",
    "កម្ពុជាអំពាវនាវឱ្យថៃគោរពកិច្ចព្រមព្រៀងឈប់បាញ់ថ្ងៃទី២៨ ខែកក្កដា",
    "กัมพูชาเรียกร้องไทยปฏิบัติตามปฏิญญาร่วม 26 ตุลาคม",
    "柬埔寨呼吁泰国遵守7月28日停火协议",
    "Cambodia to implement law promulgated on 20 October 2026",
    "Public Notification on enforcement of the sub-decree dated 3 October 2026",
    "សេចក្តីជូនដំណឹង ស្តីពីការអនុវត្តអនុក្រឹត្យ ចុះថ្ងៃទី៣ ខែតុលា ឆ្នាំ២០២៦",
    "Public Notification on the 28 July ceasefire",
])
def test_new_story_citing_older_date_is_not_flagged_old(title):
    """Mốc cũ 46-180 ngày trong tin mới (ngừng bắn 28/7, tuyên bố chung 26/10, ngày ký văn bản) không phải ngày đưa tin."""
    assert ea.title_event_date(title, TODAY) is None
