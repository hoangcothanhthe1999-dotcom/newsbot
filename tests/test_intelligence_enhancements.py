import time
from datetime import datetime

import ai_pipeline
import bot
import telegram_delivery


def test_cross_source_merge_in_dedupe_and_render():
    now = time.time()
    keeper = {
        "id": "k1",
        "title": "ADB approves 30M USD loan for Cambodia grid",
        "source": "AKP",
        "link": "https://example.com/akp",
        "ts": now,
        "desc": "ADB approved a 30M USD loan for rural grid expansion.",
    }
    dup = {
        "id": "d1",
        "title": "ADB lends Cambodia $30m for rural power",
        "source": "Khmer Times",
        "link": "https://example.com/kt",
        "ts": now,
        "desc": "Khmer Times highlights rural electrification targets.",
    }
    orig_avail = bot.ai_available
    orig_gemini = bot.gemini
    orig_ai_json = bot.ai_json
    try:
        bot.ai_available = lambda: True
        bot.gemini = lambda prompt: '[{"i": 1, "dup": false}, {"i": 2, "dup": true, "of": "B1"}]'
        bot.ai_json = lambda raw: [{"i": 1, "dup": False}, {"i": 2, "dup": True, "of": "B1"}]
        kept, dropped = bot.ai_dedupe([(keeper, []), (dup, [])], [])
    finally:
        bot.ai_available = orig_avail
        bot.gemini = orig_gemini
        bot.ai_json = orig_ai_json

    assert len(kept) == 1
    assert len(dropped) == 1
    assert keeper["_merged_sources"][0]["source"] == "Khmer Times"

    rendered = telegram_delivery.render_telegram_item(
        {
            **keeper,
            "title_vi": "ADB phê duyệt khoản vay 30 triệu USD cho lưới điện Campuchia",
            "summary": "ADB thông qua khoản vay 30 triệu USD.",
            "comment": "Cả AKP và Khmer Times đều đưa tin.",
        },
        [],
        True,
        item_info_fn=lambda it: it,
        item_tier_fn=lambda it: 1,
        short_ago_fn=lambda ts: "vừa xong",
        is_border_fn=lambda it: False,
        tz=bot.VN_TZ,
    )
    assert "AKP (+ Khmer Times) đăng tin:" in rendered
    assert "📰 Tóm tắt:" in rendered
    assert "💡 Nhận xét:" in rendered


def test_comment_history_context_includes_48h_escalation_signal():
    now = time.time()
    orig_items = bot.STATE.get("items")
    try:
        bot.STATE["items"] = {
            "p1": {
                "id": "p1",
                "title_vi": "ADB cho Campuchia vay 20 triệu USD làm đường",
                "summary": "Khoản vay giao thông nông thôn.",
                "ts": now - 10 * 3600,
                "category": "KINH TẾ - THƯƠNG MẠI",
            },
            "p2": {
                "id": "p2",
                "title_vi": "ADB tài trợ Campuchia 15 triệu USD nước sạch",
                "summary": "Dự án cấp nước sạch.",
                "ts": now - 24 * 3600,
                "category": "KINH TẾ - THƯƠNG MẠI",
            },
        }
        ctx = bot._comment_history_context([
            {"id": "new1", "title_vi": "ADB duyệt vay 30 triệu USD cho Campuchia"}
        ])
    finally:
        bot.STATE["items"] = orig_items

    assert "TÍN HIỆU TẦN SUẤT: Đã có 2 tin liên quan trong 48h qua" in ctx
    prompt = ai_pipeline.build_summarize_prompt("", ["### BÀI 1\n..."], history_context=ctx)
    assert "TÍN HIỆU TẦN SUẤT" in prompt
    assert "ĐA NGUỒN CÙNG ĐƯA TIN" in prompt


def test_daily_briefing_runs_once_at_16h_vn():
    now_15 = datetime(2026, 12, 13, 15, 55, tzinfo=bot.VN_TZ)
    now_16 = datetime(2026, 12, 13, 16, 5, tzinfo=bot.VN_TZ)
    sent_messages = []

    orig_chats = bot.STATE.get("chats")
    orig_items = bot.STATE.get("items")
    orig_day = bot.STATE.get("briefing_day")
    orig_send = bot.send
    orig_save = bot.save_state
    orig_avail = bot.ai_available
    orig_gemini = bot.gemini
    try:
        bot.STATE["chats"] = {
            "c_active": {"paused": False, "revoked": False, "topics": [], "keywords": [], "watch_topics": [], "init": {}},
            "c_paused": {"paused": True, "revoked": False, "topics": [], "keywords": [], "watch_topics": [], "init": {}},
        }
        bot.STATE["items"] = {
            "i1": {
                "id": "i1",
                "title_vi": "ADB tài trợ hạ tầng Campuchia 30 triệu USD",
                "summary": "Khoản vay mới cho lưới điện.",
                "source": "AKP",
                "category": "KINH TẾ - THƯƠNG MẠI",
                "hot": 4,
                "ts": now_16.timestamp() - 3600,
            }
        }
        bot.STATE["briefing_day"] = ""
        bot.send = lambda cid, text, *a, **kw: sent_messages.append((cid, text)) or True
        bot.save_state = lambda: None
        bot.ai_available = lambda: True
        bot.gemini = lambda prompt: '[{"i": 1, "d": "2026-12-13", "p": "day", "c": "hi", "q": "Khoản vay mới"}]'

        assert bot.daily_briefing(now=now_15) is False
        assert sent_messages == []

        assert bot.daily_briefing(now=now_16) is True
        assert len(sent_messages) == 1
        assert sent_messages[0][0] == "c_active"
        assert "TỔNG HỢP CUỐI NGÀY 13/12/2026" in sent_messages[0][1]
        part1 = sent_messages[0][1].split("2. Sự kiện sắp tới")[0]
        assert "ADB tài trợ hạ tầng Campuchia" in part1

        # Same day must not send a second time
        assert bot.daily_briefing(now=now_16) is False
    finally:
        bot.STATE["chats"] = orig_chats
        bot.STATE["items"] = orig_items
        bot.STATE["briefing_day"] = orig_day
        bot.send = orig_send
        bot.save_state = orig_save
        bot.ai_available = orig_avail
        bot.gemini = orig_gemini


def test_hoi_and_sukien_fallback_to_state_items():
    now = time.time()
    orig_items = bot.STATE.get("items")
    orig_avail = bot.ai_available
    orig_gemini = bot.gemini
    try:
        bot.STATE["items"] = {
            "h1": {
                "id": "h1",
                "title_vi": "ADB phê duyệt khoản vay 30 triệu USD cho Campuchia",
                "summary": "Nâng cấp lưới điện nông thôn.",
                "source": "AKP",
                "link": "https://example.com/1",
                "ts": now - 7200,
            }
        }
        bot.ai_available = lambda: True
        bot.gemini = lambda prompt: "Theo tin đã lưu từ AKP, ADB đã duyệt khoản vay 30 triệu USD."

        tl = bot._answer_from_state_items("/sukien", "ADB")
        assert "Các mốc tin liên quan:" in tl
        assert "30 triệu USD" in tl

        ans = bot._answer_from_state_items("/hoi", "ADB vay bao nhiêu?")
        assert "30 triệu USD" in ans
        assert "Các mốc tin liên quan:" in ans
    finally:
        bot.STATE["items"] = orig_items
        bot.ai_available = orig_avail
        bot.gemini = orig_gemini


def test_setup_profile_registers_hoi_in_menu():
    calls = []
    orig_tg = bot.tg
    try:
        def fake_tg(method, **kwargs):
            calls.append((method, kwargs))
            if method == "getMyName":
                return {"name": bot.BOT_NAME}
            return True
        bot.tg = fake_tg
        bot.setup_profile()
    finally:
        bot.tg = orig_tg

    cmd_call = next((kw for m, kw in calls if m == "setMyCommands"), None)
    assert cmd_call is not None
    names = [c["command"] for c in cmd_call["commands"]]
    assert "hoi" in names
    assert "sukien" not in names

