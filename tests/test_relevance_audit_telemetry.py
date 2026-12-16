"""Regression tests for structured relevance-audit telemetry."""
import importlib
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_abcDEF")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, ROOT)
    monkeypatch.delitem(sys.modules, "bot", raising=False)   # sau test trả module bot cũ lại sys.modules
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(mod, "DECISIONS_FILE", str(tmp_path / "decisions.jsonl"))
    monkeypatch.setattr(mod, "save_state", lambda: None)
    mod._trace_seen.clear()
    mod._relevance_cache.clear()
    mod._relevance_lowconf.clear()
    mod._relevance_pending.clear()
    mod._relevance_audit.clear()
    yield mod
    sys.path.remove(ROOT)


@pytest.mark.parametrize(
    ("decision", "confidence", "provider", "provider_chain", "expected_stage", "expected_reason",
     "title", "description", "rationale", "score"),
    [
        (True, "hi", "gemini", ["gemini"], "relevance", "ai_relevant",
         "Cambodia announces nationwide investment policy changes",
         "The new policy revises approval rules for foreign investment across the country.",
         "Công bố thay đổi chính sách đầu tư áp dụng toàn quốc.", 5),
        (False, "lo", "groq", ["gemini", "groq"], "ai_relevance", "ai_irrelevant_lowconf",
         "Cambodia publishes routine internal office notice",
         "The notice reminds staff to submit monthly administrative forms.",
         "Thông báo nội bộ thường kỳ, không có thay đổi chính sách.", 2),
    ],
)
def test_relevance_decision_records_input_model_score_confidence_and_rationale(
    bot, monkeypatch, decision, confidence, provider, provider_chain, expected_stage, expected_reason,
    title, description, rationale, score
):
    monkeypatch.setattr(bot, "GEMINI_KEY", "test-gemini-key")
    monkeypatch.setattr(bot, "GROQ_KEY", "test-groq-key")
    monkeypatch.setattr(bot, "OPENROUTER_KEY", "")
    monkeypatch.setattr(bot, "CF_KEY", "")
    monkeypatch.setitem(bot._models, "good", "test-gemini-model")
    monkeypatch.setattr(bot, "GROQ_MODEL", "test-groq-model")

    story = {
        "id": f"relevance-audit-{decision}-{confidence}",
        "title": title,
        "desc": description,
        "domain": "khmertimeskh.com",
        "source": "Khmer Times",
        "link": "https://khmertimeskh.com/relevance-audit-test",
    }
    response = json.dumps([{
        "i": 1,
        "ok": decision,
        "c": confidence,
        "s": score,
        "r": rationale,
    }])

    def fake_gemini(prompt):
        if provider == "groq":
            bot.ai_track("gemini", lambda _: None, prompt)
            return bot.ai_track("groq", lambda _: response, prompt)
        return bot.ai_track("gemini", lambda _: response, prompt)

    monkeypatch.setattr(bot, "gemini", fake_gemini)
    kept, dropped = bot.drop_irrelevant([(story, {bot.CAMBO_TAG})])

    assert bool(kept) is decision
    assert bool(dropped) is (not decision)

    with open(bot.DECISIONS_FILE, encoding="utf-8") as stream:
        records = [json.loads(line) for line in stream if line.strip()]
    record = next(row for row in records if row["stage"] == expected_stage)
    review = record["relevance_reviews"][0]

    assert record["audit_version"] == 1
    assert record["review_input"]["title"] == story["title"]
    assert record["review_input"]["description"] == story["desc"]
    assert review["decision"] == ("review" if decision and confidence != "hi" else
                                  "keep" if decision else "drop")
    assert review["score"] == score
    assert review["confidence"] == confidence
    assert review["rationale"] == rationale
    assert review["provider"] == provider
    assert review["model"] == ("test-groq-model" if provider == "groq" else "test-gemini-model")
    assert [call["provider"] for call in review["provider_chain"]] == provider_chain
    assert record["reason"] == expected_reason
    assert "prompt" not in record
    assert "api_key" not in json.dumps(record).lower()



def test_positive_low_confidence_ai_decision_is_held_for_review(bot, monkeypatch):
    monkeypatch.setattr(bot, "GEMINI_KEY", "test-gemini-key")
    story = {
        "id": "low-confidence-positive",
        "title": "Cambodia ministry holds an unclear administrative progress meeting",
        "desc": "The ministry reviewed routine progress without a policy decision.",
        "domain": "khmertimeskh.com",
        "source": "Khmer Times",
        "link": "https://khmertimeskh.com/low-confidence-positive",
    }
    response = json.dumps([{
        "i": 1,
        "ok": True,
        "c": "lo",
        "s": 3,
        "r": "Chưa đủ căn cứ xác định nội dung thực chất.",
    }])
    monkeypatch.setattr(bot, "gemini", lambda _prompt: response)
    review_candidates = []

    kept, dropped = bot.drop_irrelevant(
        [(story, {bot.CAMBO_TAG})],
        review_candidates=review_candidates,
    )

    assert kept == []
    assert dropped == [story]
    assert len(review_candidates) == 1
    assert review_candidates[0][0] == story
    assert bot._relevance_cache.get((story["id"], bot.tag_criterion(bot.CAMBO_TAG))) is None
    assert (story["id"], bot.tag_criterion(bot.CAMBO_TAG)) in bot._relevance_pending


def test_positive_ai_decision_without_valid_confidence_is_held_for_review(bot, monkeypatch):
    monkeypatch.setattr(bot, "GEMINI_KEY", "test-gemini-key")
    story = {
        "id": "missing-confidence-positive",
        "title": "Cambodia ministry reviews an unclear administrative matter",
        "desc": "No concrete policy or outcome is described.",
        "domain": "khmertimeskh.com",
        "source": "Khmer Times",
        "link": "https://khmertimeskh.com/missing-confidence-positive",
    }
    response = json.dumps([{
        "i": 1,
        "ok": True,
        "s": 3,
        "r": "The supplied text does not establish a substantive development.",
    }])
    monkeypatch.setattr(bot, "gemini", lambda _prompt: response)
    review_candidates = []

    kept, dropped = bot.drop_irrelevant(
        [(story, {bot.CAMBO_TAG})],
        review_candidates=review_candidates,
    )

    assert kept == []
    assert dropped == [story]
    assert len(review_candidates) == 1
    assert review_candidates[0][0] == story
    assert bot._relevance_cache.get((story["id"], bot.tag_criterion(bot.CAMBO_TAG))) is None
    assert (story["id"], bot.tag_criterion(bot.CAMBO_TAG)) in bot._relevance_pending


def test_negative_low_confidence_ai_decision_is_dropped_not_held(bot, monkeypatch):
    monkeypatch.setattr(bot, "GEMINI_KEY", "test-gemini-key")
    story = {
        "id": "low-confidence-negative",
        "title": "Cambodia announces an unclear border security measure",
        "desc": "The report may contain a new measure but the available description is incomplete.",
        "domain": "khmertimeskh.com",
        "source": "Khmer Times",
        "link": "https://khmertimeskh.com/low-confidence-negative",
    }
    response = json.dumps([{
        "i": 1,
        "ok": False,
        "c": "lo",
        "s": 2,
        "r": "Không đủ dữ liệu để kết luận đây là tin ngoài phạm vi.",
    }])
    monkeypatch.setattr(bot, "gemini", lambda _prompt: response)

    ok, unknown = bot.ai_relevant([(story, bot.tag_criterion(bot.CAMBO_TAG))])

    assert ok == set()
    assert unknown == set()
    assert bot._relevance_cache[(story["id"], bot.tag_criterion(bot.CAMBO_TAG))] is False
    assert (story["id"], bot.tag_criterion(bot.CAMBO_TAG)) not in bot._relevance_pending


def test_high_confidence_retry_clears_stale_low_confidence_state(bot, monkeypatch):
    monkeypatch.setattr(bot, "GEMINI_KEY", "test-gemini-key")
    story = {
        "id": "retry-after-low-confidence",
        "title": "Cambodia signs a substantive border security agreement",
        "desc": "The agreement establishes a concrete joint mechanism.",
        "domain": "khmertimeskh.com",
        "source": "Khmer Times",
        "link": "https://khmertimeskh.com/retry-after-low-confidence",
    }
    key = (story["id"], bot.tag_criterion(bot.CAMBO_TAG))
    bot._relevance_pending.add(key)
    bot._relevance_lowconf.add(key)
    bot._relevance_audit[key] = {"decision": "review", "confidence": "lo"}
    monkeypatch.setattr(
        bot,
        "gemini",
        lambda _prompt: json.dumps([{"i": 1, "ok": True, "c": "hi", "s": 5, "r": "Agreement is substantive."}]),
    )

    ok, unknown = bot.ai_relevant([(story, bot.tag_criterion(bot.CAMBO_TAG))])

    assert key in ok
    assert key not in unknown
    assert key not in bot._relevance_pending
    assert key not in bot._relevance_lowconf
    assert bot._relevance_audit[key]["decision"] == "keep"


def test_ai_outage_does_not_release_an_existing_review_hold(bot, monkeypatch):
    for name in ("GEMINI_KEY", "GROQ_KEY", "OPENROUTER_KEY", "CF_KEY"):
        monkeypatch.setattr(bot, name, "")
    story = {
        "id": "held-during-ai-outage",
        "title": "Cambodia ministry considers a new national security measure",
        "desc": "The first AI pass marked this as relevant but low confidence.",
        "domain": "khmertimeskh.com",
        "source": "Khmer Times",
        "link": "https://khmertimeskh.com/held-during-ai-outage",
    }
    key = (story["id"], bot.tag_criterion(bot.CAMBO_TAG))
    bot._relevance_pending.add(key)
    review_candidates = []

    kept, dropped = bot.drop_irrelevant(
        [(story, {bot.CAMBO_TAG})],
        review_candidates=review_candidates,
    )

    assert kept == []
    assert dropped == [story]
    assert key in bot._relevance_pending
    assert len(review_candidates) == 1
    assert review_candidates[0][0] == story


def test_persisted_review_hold_is_restored_for_active_cambodia_topic(bot):
    criterion = bot.tag_criterion(bot.CAMBO_TAG)
    bot.restore_ai_review_hold(
        "persisted-low-confidence",
        {"positive_low_confidence": True},
        {bot.CAMBO_TAG},
    )
    assert ("persisted-low-confidence", criterion) in bot._relevance_pending

    bot._relevance_pending.clear()
    bot.restore_ai_review_hold(
        "ordinary-ai-review",
        {"positive_low_confidence": False},
        {bot.CAMBO_TAG},
    )
    assert ("ordinary-ai-review", criterion) not in bot._relevance_pending
