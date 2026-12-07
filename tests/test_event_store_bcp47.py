"""H6 language tags: BCP-47 validity against the vendored IANA registry snapshot.

Pure-function tests plus a static read of bot.py's own language codes (bot.py is parsed, not
imported or changed). The registry snapshot is data, not a live lookup: a subtag registered after
REGISTRY_FILE_DATE is refused until the data module is regenerated.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

import event_store_bcp47_data as data
from event_store_text import language_tag_problem, validate_language_tag

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("tag", [
    "km", "KM", "km-KH", "km-Khmr-KH", "vi", "en-US", "th", "lo", "my", "zh-tw", "zh-Hant-TW", "zh-Hans-CN",
    "und", "mul", "zxx", "sr-Latn-RS", "es-419", "de-CH-1996", "en-US-u-ca-gregory", "x-local", "en-x-a1",
    "qaa", "en-QM", "i-default", "yue",
])
def test_valid_tags_are_accepted_and_stored_as_given(tag):
    assert language_tag_problem(tag) is None
    assert validate_language_tag(tag) == tag


@pytest.mark.parametrize(("tag", "reason"), [
    ("khm", "not registered"),            # ISO 639-2 Khmer; BCP-47 requires km
    ("vie", "not registered"),
    ("iw", "use 'he'"),
    ("in", "use 'id'"),
    ("en-BU", "use 'MM'"),
    ("zh-yue", "use 'yue'"),
    ("ar-aao", "use 'aao'"),
    ("zh-min-nan", "use 'nan'"),
    ("en-GB-oed", "deprecated"),
    ("sgn-BR", "use 'bzs'"),
    ("en-ZQ", "region subtag 'zq' is not registered"),
    ("en-Abcd", "script subtag 'abcd' is not registered"),
    ("de-1996-1996", "duplicate variant"),
    ("en-a-bb-a-cc", "duplicate extension singleton"),
    ("en-a", "empty extension"),
    ("en-x", "empty private-use"),
    ("abcd", "malformed primary language"),
    ("k", "malformed primary language"),
    ("not a tag", "malformed"),
    ("en-", "malformed"),
    ("en_US", "malformed"),
    ("tiếng", "ASCII"),
    ("", "ASCII"),
])
def test_invalid_or_non_preferred_tags_are_refused_with_a_reason(tag, reason):
    problem = language_tag_problem(tag)
    assert problem is not None and reason in problem
    with pytest.raises(ValueError, match="BCP-47"):
        validate_language_tag(tag, "article.language")


def test_registry_snapshot_is_present_and_dated():
    assert data.REGISTRY_FILE_DATE == "2025-08-25"
    assert len(data.LANGUAGE) > 8000 and len(data.REGION) > 300 and len(data.SCRIPT) > 200
    assert {"km", "vi", "th", "lo", "en", "und"} <= data.LANGUAGE and "khm" not in data.LANGUAGE
    assert {"khmr", "latn", "thai", "laoo"} <= data.SCRIPT and {"kh", "vn", "th", "la"} <= data.REGION


def _bot_language_codes() -> set[str]:
    tree = ast.parse((ROOT / "bot.py").read_text(encoding="utf-8"))
    codes: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in {"_SCRIPTS", "LANG_NAMES", "EDITIONS"} for t in node.targets):
            value = ast.literal_eval(node.value)
            if isinstance(value, dict):
                codes |= set(value)
                codes |= {v[0] for v in value.values() if isinstance(v, tuple)}  # EDITIONS hl, e.g. zh-Hant
            else:
                codes |= {row[0] for row in value}
    return codes


def test_every_language_code_the_bot_emits_is_accepted():
    codes = _bot_language_codes()
    assert {"km", "vi", "en", "th", "zh-tw", "zh-Hant", "en-US"} <= codes
    assert {code: language_tag_problem(code) for code in codes if language_tag_problem(code)} == {}
