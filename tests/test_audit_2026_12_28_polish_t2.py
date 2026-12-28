"""Regression tests for 2026-12-28 polish fixes (ai_pipeline, final_gate, configs)."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import ai_pipeline
import final_gate

ROOT = Path(__file__).resolve().parents[1]


def test_ai_pipeline_strip_pub_date_does_not_eat_prefix_of_longer_date():
    """pub_date=2026-01-05 ('5/1') must not strip '5/1' from 'ngày 5/10' leaving '0'."""
    out = ai_pipeline.sanitize_ungrounded_pub_date(
        "Ngày 5/10, Bộ Tài chính công bố số liệu mới.",
        "Ministry of Finance releases new data.",
        date(2026, 1, 5),
    )
    assert "5/10" in out


def test_final_gate_numbers_preserves_hyphen_numeric_ranges():
    """Ranges like '5-6%' and '$10-15 million' must not be stripped as dates."""
    nums_pct = final_gate._numbers("GDP growth expected at 5-6% in 2026")
    assert 5.0 in nums_pct and 6.0 in nums_pct

    nums_usd = final_gate._numbers("Project costs $10-15 million")
    assert 10.0 in nums_usd and 15.0 in nums_usd

    # Actual dates should still be stripped
    nums_date = final_gate._numbers("Report on 12/05/2026 and 07-08-2026")
    assert nums_date == set()


def test_config_polish_ruff_gitignore_readme():
    """ruff.toml pins py311, .gitignore ignores *.pre-rollback.bak*, README matches 24/24 schedule."""
    assert 'target-version = "py311"' in (ROOT / "ruff.toml").read_text(encoding="utf-8")
    assert "*.pre-rollback.bak*" in (ROOT / ".gitignore").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "nghỉ từ 16:15 đến 20:00" not in readme
    assert "21:00" in readme
