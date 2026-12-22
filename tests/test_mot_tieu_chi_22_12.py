"""22/12 (PR 4/5 sửa gốc): một câu hỏi liên quan cho một chủ đề; model mạnh dành cho cửa cuối; tin cũ là nhóm riêng khi soát."""
import json
from datetime import datetime

import pytest

import bot
from scripts import soat_cases

NAME = bot.CAMBO_TAG.split(" ", 1)[1]


def test_keyword_equal_to_topic_name_is_the_same_criterion():
    assert bot.single_criterion_tags({bot.CAMBO_TAG, "🔎 " + NAME}) == {bot.CAMBO_TAG}
    assert bot.single_criterion_tags({"🔎 " + NAME}) == {bot.CAMBO_TAG}
    other = {"🔎 kênh đào Funan", "👁 Phát biểu của Thủ tướng Hun Manet"}
    assert bot.single_criterion_tags(other) == other


def _run(monkeypatch, gate):
    monkeypatch.setenv("FINAL_GATE", gate)
    asked, prefs = [], []
    it = {"id": "zz" + gate, "title": "Campuchia công bố số liệu thương mại quý ba", "desc": "", "source": "Báo A", "domain": "a.com",
          "link": "https://a.com/1", "ts": 1.0, "lang": "vi"}

    def fake(prompt):
        prefs.append(getattr(bot._tls, "gemini_prefer_models", None))
        n = prompt.split('"r":"..."},...]')[-1].count("Theo dõi: «")
        asked.append(n)
        return json.dumps([{"i": i + 1, "ok": True, "c": "hi", "s": 5, "level": "A", "r": "x"} for i in range(n)])
    monkeypatch.setattr(bot, "gemini", fake)
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "pre_decide", lambda t, i: None)
    monkeypatch.setattr(bot, "strong_match", lambda t, i: False)
    kept, _dropped = bot.drop_irrelevant([(it, {bot.CAMBO_TAG, "🔎 " + NAME})])
    return kept, sum(asked), prefs


@pytest.mark.parametrize("gate,questions", [("1", 1), ("0", 2)])
def test_asks_once_with_plain_model_when_final_gate_is_on(monkeypatch, gate, questions):
    kept, asked, prefs = _run(monkeypatch, gate)
    assert kept and asked == questions
    assert all(p == (None if gate == "1" else bot.RELEVANCE_GEMINI_MODELS) for p in prefs)


def test_soat_cases_reads_stale_group():
    at = datetime(2026, 12, 22, 15, 0, tzinfo=soat_cases.VN).timestamp()
    items = {str(i): {"id": str(i), "title": f"Tin {i}", "title_vi": f"Tin {i}", "to": {"1": at + i}, "tags": {"1": [bot.CAMBO_TAG]},
                      "summary": "Vào ngày 25/7, quân đội sơ tán dân." if i == 1 else ""} for i in range(3)}
    report = ("# x\n\n## 22/12/2026 (khung 16:10 21/12 – 16:10 22/12 giờ VN)\n- Tổng 3 tin: ...\n- Rác: W0\n- Cũ: W1\n- Lưng chừng: W2\n")
    rows = soat_cases.build(report, {"items": items}, "22/12/2026")
    assert [(r["kind"], r["blocked"]) for r in rows if r["kind"] == "stale"] == [("stale", True)]
    assert not any(r["kind"] == "ok" for r in rows)
