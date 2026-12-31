"""Kiểm thử 31/12 (W20, W52, W50): chặn rò chữ ngoại ngữ (Hangul tiếng Hàn, chữ Hán CJK, chữ Bengal)
trong summary và title_vi ở ai_pipeline và bot.summarize, nhưng vẫn giữ tên gốc hợp lệ nằm trong ngoặc đơn.
"""

import ai_pipeline
import bot


def test_has_foreign_script_leak_catches_korean_cjk_bengali():
    # W52: summary 100% tiếng Hàn
    assert ai_pipeline.has_foreign_script_leak(
        "캄보디아에서 구금됐던 경주시 소속 공무원과 통역사 등 한국인 2명이 18일 만에 석방되어 불구속 상태로 현지 재판을 받을 예정이라고 경주시가 31일 밝혔다."
    ) is True
    # W20: rò chữ Hán giữa tên riêng phiên âm
    assert ai_pipeline.has_foreign_script_leak(
        "Ngài Theng Chan桑var, Quốc vụ khanh kiêm Trưởng nhóm công tác pháp lý, đã chủ trì cuộc họp."
    ) is True
    # W50: rò chữ Bengal
    assert ai_pipeline.has_foreign_script_leak("Quốc সচিব Bộ Thông tin phát biểu tổng kết.") is True


def test_has_foreign_script_leak_allows_clean_vietnamese_and_parenthetical_originals():
    assert ai_pipeline.has_foreign_script_leak(
        "Thủ tướng Campuchia gặp Đại sứ Hàn Quốc tại Phnom Penh (ប្រាសាទព្រះវិហារ)."
    ) is False
    assert ai_pipeline.has_foreign_script_leak(
        "Công chức thành phố Gyeongju (경주시) đã được thả sau 18 ngày."
    ) is False


def test_valid_vietnamese_translation_rejects_korean_and_bengali():
    assert ai_pipeline._valid_vietnamese_translation(
        "캄보디아 구금 경주시 공무원 등 한국인 2명 18일 만에 석방",
        "South Korean officials released in Cambodia",
    ) is False
    assert ai_pipeline._valid_vietnamese_translation(
        "Phát biểu của Quốc সচিব Bộ Thông tin Campuchia",
        "Cambodia Ministry of Information statement",
    ) is False


def test_summarize_strips_korean_and_cjk_leaked_summary(monkeypatch):
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "fetch_text", lambda _it: "A" * 200)
    monkeypatch.setattr(bot, "_summary_cache", {})
    monkeypatch.setattr(bot, "_summary_cache_title", {})
    monkeypatch.setattr(bot, "STATE", {"items": {}, "sum_cache": {}})
    monkeypatch.setattr(bot, "gemini", lambda _p: "ok")
    monkeypatch.setattr(bot, "ai_json", lambda _r: [
        {
            "i": 1,
            "summary": "캄보디아에서 구금됐던 경주시 소속 공무원 등 한국인 2명이 석방됐다.",
            "hot": 3,
            "title_vi": "Hai người Hàn Quốc được thả tại Campuchia",
            "category": "NGOẠI GIAO",
        },
        {
            "i": 2,
            "summary": "Ngài Theng Chan桑var đã chủ trì cuộc họp dự thảo Luật Đất đai.",
            "hot": 3,
            "title_vi": "Ngài Theng Chanphalk chủ trì cuộc họp dự thảo Luật Đất đai",
            "category": "PHÁP LUẬT",
        },
        {
            "i": 3,
            "summary": "Thủ tướng Campuchia chủ trì cuộc họp nội các về ngân sách quốc gia.",
            "hot": 4,
            "title_vi": "Thủ tướng Campuchia chủ trì họp nội các về ngân sách",
            "category": "CHÍNH TRỊ",
        },
    ])

    items = [
        {"id": "w52", "source": "fnnews.com", "domain": "fnnews.com", "title": "캄보디아 구금", "link": "https://www.fnnews.com/news/202612312008478060"},
        {"id": "w20", "source": "MLMUPC", "domain": "t.me", "title": "ឯកឧត្តម ថេង ច័ន្ទសង្វារ", "link": "https://t.me/MLMUPCofCambodia/53010"},
        {"id": "ok1", "source": "AKP", "domain": "akp.gov.kh", "title": "PM chairs cabinet meeting", "link": "https://akp.gov.kh/1"},
    ]
    bot.summarize(items)

    assert bot._summary_cache["w52"]["summary"] == ""
    assert bot._summary_cache["w52"]["title_vi"] == "Hai người Hàn Quốc được thả tại Campuchia"
    assert bot._summary_cache["w20"]["summary"] == ""
    assert bot._summary_cache["ok1"]["summary"] == "Thủ tướng Campuchia chủ trì cuộc họp nội các về ngân sách quốc gia."
