"""Regression tests: find Khmer-language duplicates via Khmer 6-char shingles under GATE_EXTRA_REFS
when Vietnamese title/summary phrasing diverges (28/12/2026 audit: W29<-W28, W19<-W18)."""
import json
import time

import bot
import event_match

NOW = time.time()
TRILAT_OLD = {
    "id": "pm_trilat",
    "title": "ចូលរួមកិច្ចប្រជុំត្រីភាគី កម្ពុជា-ចិន-ថៃ ជាមួយឯកឧត្តម Li Qiang",
    "title_vi": "Tham gia cuộc họp tam phương Campuchia - Trung Quốc - Thái Lan",
    "summary": "",
    "desc": "ចូលរួមកិច្ចប្រជុំត្រីភាគី កម្ពុជា-ចិន-ថៃ នារសៀលថ្ងៃចន្ទ ទី២៨ ធ្នូ ២០២៦",
}
TRILAT_NEW = {
    "id": "fn_trilat",
    "title": "នាយករដ្ឋមន្ត្រីកម្ពុជា ថៃ និងចិន ជួបប្រជុំពិភាក្សាលើជម្លោះព្រំដែនកម្ពុជា-ថៃ",
    "title_vi": "Họp thảo luận về tranh chấp biên giới",
    "summary": "Thảo luận tranh chấp biên giới.",
    "desc": "ចូលរួមកិច្ចប្រជុំត្រីភាគី កម្ពុជា-ចិន-ថៃ ពិភាក្សាលើជម្លោះព្រំដែនកម្ពុជា-ថៃ",
}


def _fillers():
    return [
        {
            "id": f"fill{n}",
            "title": f"filler {n}",
            "title_vi": f"Họp thảo luận về tranh chấp biên giới số {n}",
            "summary": "Thảo luận tranh chấp biên giới, giữ ổn định khu vực.",
            "desc": f"អត្ថបទផ្សេងគ្នា {n}",
        }
        for n in range(12)
    ]


def _prompt(monkeypatch, on):
    sent = [{**TRILAT_OLD, "ts": NOW - 300, "to": {"1": NOW - 300}}]
    sent += [{**f, "ts": NOW - 50 * 3600, "to": {"1": NOW - 50 * 3600}} for f in _fillers()]
    monkeypatch.setitem(bot.STATE, "items", {i["id"]: i for i in sent})
    monkeypatch.setitem(bot.STATE, "final_gate_seen", {})
    monkeypatch.setenv("GATE_EXTRA_REFS", "1" if on else "0")
    monkeypatch.delenv("GATE_SECOND_LOOK", raising=False)
    prompts = []
    monkeypatch.setattr(bot, "_gate_ai", lambda p: prompts.append(p) or json.dumps([{"i": 1, "rel": "yes", "ev": "new", "why": "x"}]))
    monkeypatch.setattr(bot, "ai_track", lambda _p, fn, *a, **kw: fn(*a, **kw))
    monkeypatch.setattr(bot, "_count_ai_stage", lambda _s: None)
    bot._final_gate_verdicts("1", [({**TRILAT_NEW, "ts": NOW}, set())], NOW)
    return prompts[0]


def test_khmer_extra_finds_divergent_vietnamese_translation(monkeypatch):
    assert TRILAT_OLD["title_vi"] not in _prompt(monkeypatch, False)
    assert TRILAT_OLD["title_vi"] in _prompt(monkeypatch, True)


def test_khmer_shingles_ignore_unrelated_or_short_text():
    a = event_match.khmer_shingles("សួស្តី")
    b = event_match.khmer_shingles("កិច្ចប្រជុំពិសេសលើកទី៣ របស់គណៈកម្មាធិការព្រំដែនទូទៅ")
    c = event_match.khmer_shingles("សេដ្ឋកិច្ចឌីជីថល និងការនាំចេញផលិតផលកសិកម្ម")
    assert event_match.khmer_shingles("បាទ") == set()
    assert event_match.khmer_extra(a, [a], set()) == []
    assert event_match.khmer_extra(b, [c], set()) == []
    assert event_match.khmer_extra(b, [b], {0}) == []
    assert event_match.khmer_extra(b, [b], set()) == [0]
