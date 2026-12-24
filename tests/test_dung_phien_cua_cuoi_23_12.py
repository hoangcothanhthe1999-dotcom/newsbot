"""23/12: phiên đang dừng thì cửa cuối không gọi AI thêm, để kịp ghi số cuối phiên."""
import threading

import pytest

import bot


@pytest.fixture
def gate(monkeypatch):
    stop = threading.Event()
    calls = []
    monkeypatch.setattr(bot, "STOP", stop)
    monkeypatch.setattr(bot, "_final_gate_tiers", lambda: [("m1", ""), ("m2", "")])
    monkeypatch.setattr(bot, "_active_gemini_keys", lambda: ["k1", "k2"])
    monkeypatch.setattr(bot, "_gemini_model_is_cooled", lambda *_a: False)
    return stop, calls


def test_stopping_session_starts_no_call(gate, monkeypatch):
    stop, calls = gate
    stop.set()
    monkeypatch.setattr(bot, "_gate_tier_call", lambda *a: calls.append(a) or ("x", "ok"))
    assert bot._gate_ai("p") is None
    assert calls == []


@pytest.mark.parametrize("outcome", ["busy", "next_key", "stop"])
def test_stop_during_call_prevents_retries(gate, monkeypatch, outcome):
    stop, calls = gate

    def call(*args):
        calls.append(args)
        stop.set()
        return None, outcome

    monkeypatch.setattr(bot, "_gate_tier_call", call)
    assert bot._gate_ai("p") is None
    assert len(calls) == 1


def test_shutdown_wait_covers_a_hung_gate_call():
    assert bot.STOP_WORKER_TIMEOUT_SEC >= bot.FINAL_GATE_TIMEOUT_SEC + 120


def test_blocked_send_news_clears_stale_telegram_error_flags(monkeypatch):
    import bot
    bot._tg_error_ctx.perm, bot._tg_error_ctx.timeout, bot._tg_error_ctx.rate_limited = True, True, True
    assert bot.send_news("1", "c", "x", [({"id": "no-permit"}, [])]) is None
    assert not bot._is_last_tg_permanent_error()
    assert not bot._is_last_tg_timeout() and not bot._is_last_tg_rate_limited()
