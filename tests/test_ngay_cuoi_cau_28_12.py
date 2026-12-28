"""Ngày đăng do AI tự thêm vào tóm tắt phải được bỏ cả khi đứng ngay trước dấu chấm (kiểm toán 28/12)."""
from __future__ import annotations

from datetime import date

import pytest

import ai_pipeline


def _clean(summary: str, source: str = "Prime minister chairs meeting.") -> str:
    return ai_pipeline.sanitize_ungrounded_pub_date(summary, source, date(2026, 12, 5))


@pytest.mark.parametrize(
    ("summary", "expected"),
    [
        ("Ngày 5/12. Thủ tướng họp.", "Thủ tướng họp."),
        ("Thủ tướng họp vào ngày 5/12.", "Thủ tướng họp."),
        ("Thủ tướng họp vào ngày 5/12/2026. Ông nói thêm.", "Thủ tướng họp. Ông nói thêm."),
        ("Thủ tướng họp vào ngày 5 tháng 12.", "Thủ tướng họp."),
        ("Thủ tướng họp vào ngày 5/12; Bộ trưởng cùng dự.", "Thủ tướng họp; Bộ trưởng cùng dự."),
        ("Ngày 5/12, Thủ tướng họp.", "Thủ tướng họp."),
        ("Họp vào ngày 5/12, tại Phnom Penh.", "Họp tại Phnom Penh."),
    ],
)
def test_bo_ngay_tu_them(summary: str, expected: str) -> None:
    assert _clean(summary) == expected


@pytest.mark.parametrize(
    "summary",
    [
        "Họp vào ngày 5/12/2025 tại Phnom Penh.",
        "Họp vào ngày 5.12.2025 tại Phnom Penh.",
        "Họp vào ngày 5/12-7/12 tại Phnom Penh.",
        "Ngày 5/12/2025. Thủ tướng họp.",
    ],
)
def test_giu_ngay_khac_va_khoang_ngay(summary: str) -> None:
    assert _clean(summary) == summary


def test_giu_ngay_co_trong_nguon() -> None:
    summary = "Thủ tướng họp vào ngày 5/12."
    assert _clean(summary, "Meeting held on 5 December.") == summary
