import importlib
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_abcDEF")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod


def _st(channels, meta=None):
    return {"channels": [dict(c) for c in channels], "meta": dict(meta or {})}


def test_first_run_marks_current_defaults_without_change(bot, monkeypatch):
    monkeypatch.setattr(bot, "DEFAULT_CHANNELS", [{"u": "A"}, {"u": "B"}])
    st = _st([{"u": "A"}], {"seed_channels": 1})
    assert bot.merge_default_channels(st) == []
    assert [c["u"] for c in st["channels"]] == ["A"]  # B đã bị gỡ trước đó, không tự quay lại
    assert st["meta"]["seeded_ch"] == ["a", "b"]


def test_new_default_channel_is_added_once(bot, monkeypatch):
    monkeypatch.setattr(bot, "DEFAULT_CHANNELS", [{"u": "A"}, {"u": "New", "official": True}])
    st = _st([{"u": "A"}], {"seeded_ch": ["a"]})
    assert bot.merge_default_channels(st) == ["New"]
    assert [c["u"] for c in st["channels"]] == ["A", "New"]
    st["channels"] = [c for c in st["channels"] if c["u"] != "New"]  # chủ bot gỡ kênh
    assert bot.merge_default_channels(st) == []
    assert [c["u"] for c in st["channels"]] == ["A"]


def test_no_duplicate_when_already_present_case_insensitive(bot, monkeypatch):
    monkeypatch.setattr(bot, "DEFAULT_CHANNELS", [{"u": "A"}, {"u": "NEW"}])
    st = _st([{"u": "A"}, {"u": "new"}], {"seeded_ch": ["a"]})
    assert bot.merge_default_channels(st) == []
    assert len(st["channels"]) == 2
    assert st["meta"]["seeded_ch"] == ["a", "new"]


def test_empty_defaults_is_noop(bot, monkeypatch):
    monkeypatch.setattr(bot, "DEFAULT_CHANNELS", [])
    st = _st([])
    assert bot.merge_default_channels(st) == []


def test_legacy_state_migration_adds_new_official_channels(bot, monkeypatch, tmp_path):
    import json

    state_path = tmp_path / "legacy-state.json"
    state_path.write_text(
        json.dumps({"channels": [{"u": "moi_news", "title": "MOI"}], "meta": {}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(bot, "STATE_FILE", str(state_path))

    st = bot.load_state()
    usernames = [c["u"].lower() for c in st["channels"]]
    expected = {"mcsgovkh", "mptcgovkh", "mmecambodiaofficial"}
    assert expected <= set(usernames)
    assert len(usernames) == len(set(usernames))
    assert st["meta"]["seed_official_channels_20261201"] == 1

    st_again = bot.load_state()
    usernames_again = [c["u"].lower() for c in st_again["channels"]]
    assert expected <= set(usernames_again)
    assert len(usernames_again) == len(set(usernames_again))


def test_legacy_state_migration_adds_gdi_and_mpwt_fallback_channels(bot, monkeypatch, tmp_path):
    import json

    state_path = tmp_path / "legacy-gdi-mpwt-state.json"
    state_path.write_text(
        json.dumps({"channels": [{"u": "moi_news", "title": "MOI"}], "meta": {}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(bot, "STATE_FILE", str(state_path))

    st = bot.load_state()
    usernames = [c["u"].lower() for c in st["channels"]]
    expected = {"gdiofficial", "mpwtnews"}
    assert expected <= set(usernames)
    assert len(usernames) == len(set(usernames))
    assert st["meta"]["seed_gdi_mpwt_channels_20261201"] == 1

    st_again = bot.load_state()
    usernames_again = [c["u"].lower() for c in st_again["channels"]]
    assert expected <= set(usernames_again)
    assert len(usernames_again) == len(set(usernames_again))


def test_legacy_state_migration_adds_ncct_channel(bot, monkeypatch, tmp_path):
    import json

    state_path = tmp_path / "legacy-ncct-state.json"
    state_path.write_text(
        json.dumps({"channels": [{"u": "moi_news", "title": "MOI"}], "meta": {}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(bot, "STATE_FILE", str(state_path))

    st = bot.load_state()
    usernames = [c["u"].lower() for c in st["channels"]]
    assert "ncctcambodia" in usernames
    assert len(usernames) == len(set(usernames))
    assert st["meta"]["seed_ncct_channel_20261201"] == 1


def test_legacy_state_migration_adds_police_and_ncdm_channels(bot, monkeypatch, tmp_path):
    import json

    state_path = tmp_path / "legacy-police-ncdm-state.json"
    state_path.write_text(
        json.dumps({"channels": [{"u": "moi_news", "title": "MOI"}], "meta": {}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(bot, "STATE_FILE", str(state_path))

    st = bot.load_state()
    usernames = [c["u"].lower() for c in st["channels"]]
    expected = {"gcnp_news", "ncdmcambodia"}
    assert expected <= set(usernames)
    assert len(usernames) == len(set(usernames))
    assert st["meta"]["seed_police_ncdm_channels_20261201"] == 1


def test_legacy_state_migration_adds_verified_media_channels(bot, monkeypatch, tmp_path):
    import json

    state_path = tmp_path / "legacy-mowram-phnompenh-state.json"
    state_path.write_text(
        json.dumps({"channels": [{"u": "moi_news", "title": "MOI"}], "meta": {}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(bot, "STATE_FILE", str(state_path))

    st = bot.load_state()
    usernames = [c["u"].lower() for c in st["channels"]]
    expected = {"thephnompenhpost", "kiripostmedia", "kiripostkhmer"}
    assert expected <= set(usernames)
    assert "mowramtelegram" not in usernames
    assert len(usernames) == len(set(usernames))
    assert st["meta"]["seed_media_channels_20261201"] == 1

    st_again = bot.load_state()
    usernames_again = [c["u"].lower() for c in st_again["channels"]]
    assert expected <= set(usernames_again)
    assert len(usernames_again) == len(set(usernames_again))


def test_legacy_state_migration_adds_rfi_khmer_channel_once(bot, monkeypatch, tmp_path):
    import json

    state_path = tmp_path / "legacy-rfi-state.json"
    state_path.write_text(
        json.dumps({"channels": [{"u": "moi_news", "title": "MOI"}], "meta": {}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(bot, "STATE_FILE", str(state_path))

    st = bot.load_state()
    usernames = [c["u"].lower() for c in st["channels"]]
    expected = {"rfi_km", "kohsantepheapdaily", "mefcambodia", "modgovkhm"}
    assert expected <= set(usernames)
    assert len(usernames) == len(set(usernames))
    assert st["meta"]["seed_khmer_media_channels_20261208"] == 1
    assert st["meta"]["seed_mef_mod_channels_20261208"] == 1

    st_again = bot.load_state()
    usernames_again = [c["u"].lower() for c in st_again["channels"]]
    assert all(usernames_again.count(username) == 1 for username in expected)
