"""21/12 kiểm toán T4, T5: bộ dò bí mật và diff soát. Token giả được ghép chuỗi để cổng CI không bắt nhầm tệp này."""
from pathlib import Path

import pytest

from scripts import build_review_diff, groq_review, openrouter_review

FAKES = [
    "https://api.telegram.org/bot" + "123456789" + ":" + "A" * 35 + "/getMe",
    "url=bot" + "123456789" + ":" + "B" * 34 + "-",
    "AI" + "za" + "C" * 34 + "-",
    "session = 1" + "Ab3_" * 88,
    "cf_api" + "_token: " + "d" * 40,
]


@pytest.mark.parametrize("text", FAKES)
@pytest.mark.parametrize("module", [openrouter_review, groq_review])
def test_bo_do_bi_mat(module, text):
    assert any(p.search(text) for p in module.SECRET_PATTERNS)


def test_chan_tep_session_va_quet_tep_nhi_phan():
    assert build_review_diff.is_forbidden_review_path("data/bot.session")
    assert '"--text"' in Path(build_review_diff.__file__).read_text(encoding="utf-8")
