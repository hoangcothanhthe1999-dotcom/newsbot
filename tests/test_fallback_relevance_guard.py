"""Regression tests for fallback AI relevance quality and persistent cache isolation."""
import importlib
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_abcDEF")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setenv("DECISIONS_FILE", str(tmp_path / "decisions.jsonl"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    monkeypatch.setattr(mod.time, "sleep", lambda _s: None)
    mod._trace_seen.clear()
    mod._relevance_cache.clear()
    mod._relevance_cache_provider.clear()
    mod._relevance_pending.clear()
    mod._relevance_lowconf.clear()
    mod._relevance_audit.clear()
    mod._gem_cool[0] = 0.0
    mod.AI["disabled_until"] = 0.0
    mod._groq.update(off_until=0.0, last=0.0)
    mod._cerebras.update(off_until=0.0, last=0.0)
    mod._orr.update(off_until=0.0, last=0.0)
    mod._cf.update(off_until=0.0, last=0.0)
    yield mod
    sys.path.remove(ROOT)


def _story(item_id, title, domain="jianhuadaily.com", source="Jianhua Daily", desc=""):
    return {
        "id": item_id,
        "title": title,
        "desc": desc,
        "domain": domain,
        "source": source,
        "link": f"https://{domain}/{item_id}",
        "ts": 1_795_000_000,
    }


def _mock_fallback_cloudflare(bot, monkeypatch, payload_fn):
    monkeypatch.setattr(bot, "GEMINI_KEY", "gem-key")
    monkeypatch.setattr(bot, "GROQ_KEY", "")
    monkeypatch.setattr(bot, "CEREBRAS_KEY", "")
    monkeypatch.setattr(bot, "OPENROUTER_KEY", "")
    monkeypatch.setattr(bot, "CF_KEY", "cf-key")
    monkeypatch.setattr(bot, "_gemini_call", lambda _prompt: None)
    monkeypatch.setattr(bot, "_cf_call", payload_fn)


def test_fallback_duplicate_rationale_across_distinct_items_is_held_for_review(bot, monkeypatch):
    trade_fair = _story(
        "item-trade-fair",
        "France-Cambodia Trade Fair Showcases Business Opportunities",
        domain="en.kampucheathmey.com",
        source="Kampucheathmey Daily",
    )
    chinese_domestic = _story(
        "item-chinese-domestic",
        "Multi-ministry plans next year domestic work focus",
        domain="www.jianhuadaily.com",
        source="Jianhua Daily",
    )
    thai_oncb = _story(
        "item-oncb-rehab",
        # 21/12: tin nội bộ Thái (ONCB) nay bị luật is_thai_domestic_only_news loại trước AI; dùng tin Lào
        # để vẫn kiểm đường AI chép lý do cho 3 tin khác nhau.
        "Lao drug control office visits CBTx drug rehab patients in Vientiane",
        domain="kpl.gov.la",
        source="KPL",
    )
    copied_rationale = "Trade fair between Cambodia and France, national-level economic engagement"
    _mock_fallback_cloudflare(
        bot,
        monkeypatch,
        lambda _prompt: json.dumps([
            {"i": 1, "ok": True, "c": "hi", "s": 5, "level": "A", "domain": 3, "r": copied_rationale},
            {"i": 2, "ok": True, "c": "hi", "s": 5, "level": "A", "domain": 3, "r": copied_rationale + "."},
            {"i": 3, "ok": True, "c": "hi", "s": 5, "level": "A", "domain": 3, "r": copied_rationale},
        ]),
    )

    review_candidates = []
    kept, dropped = bot.drop_irrelevant(
        [
            (trade_fair, {bot.CAMBO_TAG}),
            (chinese_domestic, {bot.CAMBO_TAG}),
            (thai_oncb, {bot.CAMBO_TAG}),
        ],
        review_candidates=review_candidates,
    )

    assert kept == []
    assert [it["id"] for it in dropped] == ["item-trade-fair", "item-chinese-domestic", "item-oncb-rehab"]
    assert len(review_candidates) == 3
    assert all(flag is True for _it, _tags, flag in review_candidates)
    crit = bot.tag_criterion(bot.CAMBO_TAG)
    for item_id in ("item-trade-fair", "item-chinese-domestic", "item-oncb-rehab"):
        assert (item_id, crit) in bot._relevance_pending
        assert bot.ai_pipeline.lookup_persisted_rel(bot.STATE, item_id, crit) is None


def test_fallback_empty_rationale_on_keep_is_held_for_review(bot, monkeypatch):
    ambiguous = _story("item-empty-rat", "Regional agency reviews quarterly operations")
    _mock_fallback_cloudflare(
        bot,
        monkeypatch,
        lambda _prompt: json.dumps([
            {"i": 1, "ok": True, "c": "hi", "s": 5, "level": "A", "domain": 3, "r": " ... "},
        ]),
    )
    review_candidates = []
    kept, dropped = bot.drop_irrelevant([(ambiguous, {bot.CAMBO_TAG})], review_candidates=review_candidates)

    assert kept == []
    assert dropped == [ambiguous]
    assert len(review_candidates) == 1
    assert review_candidates[0][2] is True


def test_fallback_keep_does_not_poison_persistent_cache_or_block_gemini_recovery(bot, monkeypatch):
    offtopic = _story(
        "item-trump-g20",
        "Trump urges respect for Putin at G20 summit",
        domain="t.me",
        source="Fresh News",
    )
    crit = bot.tag_criterion(bot.CAMBO_TAG)
    _mock_fallback_cloudflare(
        bot,
        monkeypatch,
        lambda _prompt: json.dumps([
            {"i": 1, "ok": True, "c": "hi", "s": 5, "level": "A", "domain": 1, "r": "Hallucinated Cambodia G20 link"},
        ]),
    )

    ok_fallback, unknown_fallback = bot.ai_relevant([(offtopic, crit)])
    assert (offtopic["id"], crit) in ok_fallback
    assert not unknown_fallback
    # Must NOT persist fallback decision across runs.
    assert bot.ai_pipeline.lookup_persisted_rel(bot.STATE, offtopic["id"], crit) is None

    # Simulate Gemini recovering within the same session (cooldown expired).
    gemini_calls = []

    def healthy_gemini(_prompt):
        gemini_calls.append(True)
        return json.dumps([
            {"i": 1, "ok": False, "c": "hi", "s": 1, "level": "C", "domain": 8, "r": "Tin quốc tế ngoài phạm vi Campuchia."},
        ])

    bot._gem_cool[0] = 0.0
    bot.AI["disabled_until"] = 0.0
    monkeypatch.setattr(bot, "_gemini_call", healthy_gemini)

    ok_recovered, unknown_recovered = bot.ai_relevant([(offtopic, crit)])
    assert gemini_calls == [True]
    assert ok_recovered == set()
    assert unknown_recovered == set()
    assert bot.ai_pipeline.lookup_persisted_rel(bot.STATE, offtopic["id"], crit) is False


def test_fallback_same_item_multiple_criteria_same_rationale_is_not_flagged_as_batch_copy(bot, monkeypatch):
    border_news = _story(
        "item-same-multi-crit",
        "Cambodia and Thailand hold border security talks",
        domain="akp.gov.kh",
        source="AKP",
    )
    _mock_fallback_cloudflare(
        bot,
        monkeypatch,
        lambda _prompt: json.dumps([
            {"i": 1, "ok": True, "c": "hi", "s": 5, "level": "A", "domain": 2, "r": "Đàm phán an ninh biên giới Campuchia - Thái Lan."},
            {"i": 2, "ok": True, "c": "hi", "s": 5, "level": "A", "domain": 2, "r": "Đàm phán an ninh biên giới Campuchia - Thái Lan."},
        ]),
    )

    ok, unknown = bot.ai_relevant([
        (border_news, "criterion-a"),
        (border_news, "criterion-b"),
    ])

    assert ok == {("item-same-multi-crit", "criterion-a"), ("item-same-multi-crit", "criterion-b")}
    assert unknown == set()
    # Still must not persist fallback decisions into durable state cache.
    assert bot.ai_pipeline.lookup_persisted_rel(bot.STATE, "item-same-multi-crit", "criterion-a") is None


def test_gemini_primary_duplicate_rationale_still_kept_and_persisted(bot, monkeypatch):
    a = _story("item-gem-1", "Hun Sen meets former Vietnamese PM", domain="akp.gov.kh", source="AKP")
    b = _story("item-gem-2", "Senate President receives former Vietnamese PM", domain="khmertimeskh.com", source="Khmer Times")
    monkeypatch.setattr(bot, "GEMINI_KEY", "gem-key")
    monkeypatch.setattr(
        bot,
        "_gemini_call",
        lambda _prompt: json.dumps([
            {"i": 1, "ok": True, "c": "hi", "s": 5, "level": "A", "domain": 1, "r": "Chủ tịch Thượng viện Hun Sen tiếp nguyên Thủ tướng Việt Nam."},
            {"i": 2, "ok": True, "c": "hi", "s": 5, "level": "A", "domain": 1, "r": "Chủ tịch Thượng viện Hun Sen tiếp nguyên Thủ tướng Việt Nam."},
        ]),
    )

    crit = bot.tag_criterion(bot.CAMBO_TAG)
    ok, unknown = bot.ai_relevant([(a, crit), (b, crit)])

    assert ok == {("item-gem-1", crit), ("item-gem-2", crit)}
    assert unknown == set()
    assert bot.ai_pipeline.lookup_persisted_rel(bot.STATE, "item-gem-1", crit) is True
    assert bot.ai_pipeline.lookup_persisted_rel(bot.STATE, "item-gem-2", crit) is True


def test_fallback_mixed_batch_keeps_unique_and_holds_copied_ignoring_bool_index(bot, monkeypatch):
    valid_unique = _story("item-uniq", "GDCE signs customs mutual assistance pact", domain="customs.gov.kh", source="GDCE")
    copied_a = _story("item-copy-a", "Domestic social column A", domain="jianhuadaily.com", source="Jianhua")
    copied_b = _story("item-copy-b", "Domestic social column B", domain="jianhuadaily.com", source="Jianhua")
    _mock_fallback_cloudflare(
        bot,
        monkeypatch,
        lambda _prompt: json.dumps([
            {"i": True, "ok": False, "c": "hi", "s": 1, "r": "Bool index must be ignored"},
            {"i": 1, "ok": True, "c": "hi", "s": 5, "level": "A", "domain": 3, "r": "Thỏa thuận hợp tác hải quan GDCE Campuchia."},
            {"i": 2, "ok": True, "c": "hi", "s": 5, "level": "A", "domain": 3, "r": "Copied generic rationale"},
            {"i": 3, "ok": True, "c": "hi", "s": 5, "level": "A", "domain": 3, "r": "Copied generic rationale"},
        ]),
    )

    review_candidates = []
    kept, dropped = bot.drop_irrelevant(
        [
            (valid_unique, {bot.CAMBO_TAG}),
            (copied_a, {bot.CAMBO_TAG}),
            (copied_b, {bot.CAMBO_TAG}),
        ],
        review_candidates=review_candidates,
    )

    assert [it["id"] for it, _tags in kept] == ["item-uniq"]
    assert [it["id"] for it in dropped] == ["item-copy-a", "item-copy-b"]
    assert [it["id"] for it, _tags, _flag in review_candidates] == ["item-copy-a", "item-copy-b"]
