import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import bot
import sources


def test_monthly_tax_notice_dropped_across_cambo_and_region_tags():
    khmer_notice = {
        "id": "tax-kh-1",
        "title": "សេចក្តីជូនដំណឹងស្តីពីការប្រកាស និងបង់ពន្ធប្រចាំខែតុលា ឆ្នាំ២០២៦",
        "desc": "",
        "domain": "tax.gov.kh",
        "source": "Tổng cục Thuế",
        "official": True,
    }
    assert bot.pre_decide(bot.CAMBO_TAG, khmer_notice) is False
    kinhte_tag = sources.TOPICS["kinhte_taichinh"]["name"]
    assert bot.pre_decide(kinhte_tag, khmer_notice) is False


def test_summarize_prompt_forbids_country_guessing_and_extrapolation(monkeypatch):
    prompts = []
    monkeypatch.setattr(bot, "GEMINI_KEY", "test-key")
    monkeypatch.setattr(
        bot,
        "fetch_text",
        lambda _it: "Thông báo chính sách thuế mới áp dụng trên toàn quốc từ đầu năm tài chính tiếp theo với nhiều điều chỉnh quan trọng.",
    )
    monkeypatch.setattr(bot, "gemini", lambda p: prompts.append(p) or "[]")
    bot._summary_cache.clear()

    item = {
        "id": "sum-1",
        "title": "Notice on tax policy",
        "desc": "",
        "source": "Tổng cục Thuế",
    }
    bot.summarize([item])
    assert len(prompts) == 1
    p = prompts[0]
    assert "TUYỆT ĐỐI KHÔNG SUY DIỄN" in p
    assert "KHÔNG tự thêm tên nước" in p
    assert "kinh tế Việt Nam" not in p


def test_ai_relevant_prompt_enforces_macro_and_large_fdi_across_topics(monkeypatch):
    prompts = []
    monkeypatch.setattr(bot, "GEMINI_KEY", "test-key")
    monkeypatch.setattr(bot, "gemini", lambda p: prompts.append(p) or "[]")
    bot._relevance_cache.clear()

    item = {
        "id": "rel-macro-1",
        "title": "Chinese investor launches $500M industrial park in Kampong Speu",
        "desc": "",
        "domain": "khmertimeskh.com",
        "official": False,
    }
    bot.ai_relevant([(item, "chủ đề kinh tế")])
    assert len(prompts) == 1
    p = prompts[0]
    assert "trên MỌI chủ đề" in p
    assert "tầm quốc gia" in p
    assert "FDI" in p
    assert "Tuyệt đối không suy diễn" in p
