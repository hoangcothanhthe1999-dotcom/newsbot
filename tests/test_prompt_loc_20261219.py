"""4 sửa prompt lọc Boss duyệt 19/12: cấp độ A chỉ giữ tin tầm quốc gia, loại lời kêu gọi chung của bộ trưởng,
8 lĩnh vực chỉ để phân loại, in điểm và lý do AI cho tin được giữ."""
import json
import logging

import bot


def _prompt(monkeypatch, title="ឯកឧត្តម អ៊ុច បូររិទ្ធ យើងត្រូវជំរុញបរិវត្តកម្មឌីជីថល"):
    seen = []
    monkeypatch.setattr(bot, "gemini", lambda p: seen.append(p))
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "_relevance_cache", {})
    monkeypatch.setattr(bot, "_relevance_cache_provider", {})
    bot.ai_relevant([({"id": "p1", "title": title, "desc": "", "source": "s", "link": "https://e.com/p1", "ts": 0},
                      "Campuchia")])
    return seen[0]


def test_level_a_requires_national_scope_not_just_location(monkeypatch):
    p = _prompt(monkeypatch)
    assert "TẦM QUỐC GIA" in p and "Campuchia chỉ là địa điểm của việc tỉnh/huyện, việc nhỏ => KHÔNG" in p
    assert "Campuchia là chủ thể/địa điểm/bên chính" not in p


def test_minister_generic_urging_is_dropped(monkeypatch):
    p = _prompt(monkeypatch)
    assert "loại lời kêu gọi/thúc đẩy chung (ជំរុញ/អំពាវនាវ" in p


def test_domains_are_only_for_classification(monkeypatch):
    p = _prompt(monkeypatch)
    assert "PHÂN LOẠI 8 LĨNH VỰC (chỉ để gán domain, KHÔNG phải lý do giữ)" in p
    assert len(p) < 5800


def test_ai_keep_logs_score_and_reason(monkeypatch, caplog):
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "_relevance_cache", {})
    monkeypatch.setattr(bot, "_relevance_cache_provider", {})
    monkeypatch.setattr(bot, "_relevance_audit", {})
    ans = [{"i": 1, "ok": True, "c": "hi", "s": 5, "level": "A", "domain": 3, "r": "Chính sách mới|toàn quốc"}]
    monkeypatch.setattr(bot, "gemini", lambda p: json.dumps(ans, ensure_ascii=False))
    it = {"id": "keep0001x", "title": "Cambodia approves new national budget law", "desc": "", "source": "s",
          "link": "https://e.com/k", "ts": 0}
    with caplog.at_level(logging.INFO, logger=bot.log.name):
        bot._log_ai_keep(it, [{"route_reason": "ai_relevant", "score": 5, "confidence": "hi", "level": "A",
                               "domain_cat": "3", "rationale": "Chính sách mới|toàn quốc"}])
    line = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("AI GIỮ|"))
    assert "|s=5|c=hi|level=A|domain=3|" in line and "Chính sách mới toàn quốc" in line and "keep0001" in line


def test_ai_keep_log_skips_rule_based_keeps(caplog):
    with caplog.at_level(logging.INFO, logger=bot.log.name):
        bot._log_ai_keep({"id": "x", "title": "t"}, [{"route_reason": "pre_decide_keep"}])
    assert not [r for r in caplog.records if r.getMessage().startswith("AI GIỮ|")]


# 5. Khâu lọc dùng model tốt hơn (Boss 19/12: lọc tốt nhất, không lo hạn mức), vẫn xoay key và dự phòng
class _Resp:
    def __init__(self, status, payload):
        self.status_code = status
        self._payload = payload
        self.text = json.dumps(payload)
        self.headers = {}

    def json(self):
        return self._payload


def _setup(monkeypatch, quota_out=()):
    monkeypatch.setattr(bot, "_gemini_keys", lambda: ["K1", "K2"])
    monkeypatch.setattr(bot, "_gem_key_cool", {})
    monkeypatch.setattr(bot, "_pref_model_cool", {})
    monkeypatch.setitem(bot.STATE, "gemini_key_cool", {})
    monkeypatch.setitem(bot.STATE, "gemini_model_cool", {})
    monkeypatch.setitem(bot._models, "discovered", True)
    monkeypatch.setitem(bot._models, "good", None)
    monkeypatch.setitem(bot._models, "list", [])
    monkeypatch.setitem(bot._models, "dead", set())
    monkeypatch.setattr(bot, "GEMINI_MODEL", "gemini-flash-lite-latest")
    calls = []

    def post(url, *, headers, **_k):
        model = url.split("models/")[1].split(":")[0]
        calls.append((headers["x-goog-api-key"], model))
        if model in quota_out:
            return _Resp(429, {"error": {"code": 429, "message": "Daily quota exceeded"}})
        return _Resp(200, {"candidates": [{"content": {"parts": [{"text": "[]"}]}}]})

    monkeypatch.setattr(bot.requests, "post", post)
    return calls


PRO, FLASH, LITE = "gemini-pro-latest", "gemini-flash-latest", "gemini-flash-lite-latest"


def _prefer(monkeypatch, models=None):
    # Chuỗi Pro -> Flash cố định để kiểm logic hạ bậc; mặc định thật (từ 21/12) chỉ còn Flash.
    monkeypatch.setattr(bot._tls, "gemini_prefer_models", models or (PRO, FLASH), raising=False)


def test_default_chain_is_flash_only():
    # 21/12 Boss duyệt: gói miễn phí không có Pro (429 ở mọi khóa ngay sau giờ đặt lại hạn mức) -> bỏ Pro.
    assert bot.RELEVANCE_GEMINI_MODELS == (FLASH,)
    assert bot.RELEVANCE_TIER_SEC == 35.0
    assert bot.RELEVANCE_TIER_SEC + 5 <= bot.GEMINI_BUDGET - bot.RELEVANCE_LITE_RESERVE_SEC


def test_relevance_uses_highest_model_without_changing_other_stages(monkeypatch):
    calls = _setup(monkeypatch)
    _prefer(monkeypatch)
    assert bot._gemini_call("p") == "[]"
    assert calls == [("K1", PRO)]
    assert bot._models["good"] is None                 # khâu khác vẫn dùng model mặc định
    monkeypatch.setattr(bot._tls, "gemini_prefer_models", None)
    bot._gemini_call("p")
    assert calls[-1] == ("K1", LITE)


def test_each_tier_is_used_on_every_key_before_stepping_down(monkeypatch):
    calls = _setup(monkeypatch, quota_out=(PRO, FLASH))
    _prefer(monkeypatch)
    assert bot._gemini_call("p") == "[]"
    assert calls == [("K1", PRO), ("K2", PRO), ("K1", FLASH), ("K2", FLASH), ("K1", LITE)]
    assert not bot._gem_key_cool and not bot.STATE["gemini_key_cool"]     # key không bị cho nghỉ
    bot._gemini_call("p")
    assert calls[-1] == ("K1", LITE)                                     # model đang nghỉ thì khỏi thử lại


def test_pro_not_in_free_tier_falls_to_flash(monkeypatch):
    calls = _setup(monkeypatch)
    _prefer(monkeypatch)

    def post(url, *, headers, **_k):
        model = url.split("models/")[1].split(":")[0]
        calls.append((headers["x-goog-api-key"], model))
        if model == PRO:
            return _Resp(403, {"error": {"code": 403, "message": "not available on free tier"}})
        return _Resp(200, {"candidates": [{"content": {"parts": [{"text": "[]"}]}}]})

    monkeypatch.setattr(bot.requests, "post", post)
    assert bot._gemini_call("p") == "[]"
    assert calls == [("K1", PRO), ("K2", PRO), ("K1", FLASH)]
    assert not bot._gem_key_cool


def test_pro_left_on_second_key_is_used_before_flash(monkeypatch):
    calls = _setup(monkeypatch)
    _prefer(monkeypatch)

    def post(url, *, headers, **_k):
        model = url.split("models/")[1].split(":")[0]
        key = headers["x-goog-api-key"]
        calls.append((key, model))
        if model == PRO and key == "K1":
            return _Resp(429, {"error": {"code": 429, "message": "Daily quota exceeded"}})
        return _Resp(200, {"candidates": [{"content": {"parts": [{"text": "[]"}]}}]})

    monkeypatch.setattr(bot.requests, "post", post)
    assert bot._gemini_call("p") == "[]"
    assert calls == [("K1", PRO), ("K2", PRO)]
    bot._gemini_call("p")
    assert calls[-1] == ("K2", PRO)                     # K1 hết Pro thì khỏi thử lại, dùng Pro của K2
    assert bot._tls.gemini_prefer_models == (PRO, FLASH)   # chuỗi ưu tiên được trả lại như lúc đặt


def test_slow_pro_is_skipped_for_all_keys(monkeypatch):
    calls = _setup(monkeypatch)
    _prefer(monkeypatch)

    def post(url, *, headers, **_k):
        model = url.split("models/")[1].split(":")[0]
        calls.append((headers["x-goog-api-key"], model))
        if model == PRO:
            raise bot.requests.Timeout()
        return _Resp(200, {"candidates": [{"content": {"parts": [{"text": "[]"}]}}]})

    monkeypatch.setattr(bot.requests, "post", post)
    monkeypatch.setattr(bot.time, "sleep", lambda s: None)
    assert bot._gemini_call("p") == "[]"
    assert calls == [("K1", PRO), ("K1", FLASH)]
    monkeypatch.setattr(bot, "_gemini_keys", lambda: ["K2"])
    bot._gemini_call("p")
    assert calls[-1] == ("K2", FLASH)


# 6. Log và RUNSUM cho biết model nào đã chấm (Boss 19/12)
def test_recorded_model_is_the_one_that_answered(monkeypatch):
    calls = _setup(monkeypatch, quota_out=(PRO,))
    _prefer(monkeypatch)
    monkeypatch.setattr(bot._tls, "ai_attempts", [], raising=False)
    bot.ai_track("gemini", bot._gemini_call, "p")
    assert calls[-1] == ("K1", FLASH)
    assert bot._tls.ai_attempts[-1]["model"] == FLASH


def test_keep_log_and_runsum_show_model(monkeypatch, caplog):
    monkeypatch.setitem(bot.SESSION_STATS, "rel_model", {})
    bot._count_rel_model(FLASH)
    bot._count_rel_model(FLASH)
    bot._count_rel_model(LITE)
    with caplog.at_level(logging.INFO, logger=bot.log.name):
        bot._log_ai_keep({"id": "m1", "title": "t"}, [{"route_reason": "ai_relevant", "score": 5, "confidence": "hi",
                                                     "level": "A", "domain_cat": "1", "model": FLASH, "rationale": "x"}])
        bot.log_run_ledger()
    msgs = [r.getMessage() for r in caplog.records]
    assert any(m.startswith("AI GIỮ|") and f"|model={FLASH}|" in m for m in msgs)
    runsum = json.loads(next(m for m in msgs if m.startswith("RUNSUM "))[7:])
    assert runsum["rel_model"] == {FLASH: 2, LITE: 1}
