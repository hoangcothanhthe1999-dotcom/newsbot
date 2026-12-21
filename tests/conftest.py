"""Global offline test guard: fail any test that attempts real external DNS or HTTP/socket calls.

Cũng cô lập cả phiên test khỏi cây làm việc thật: bot.py khi import đọc STATE_FILE, ghi DECISIONS_FILE (mặc định
decisions.jsonl ở CWD), nạp <repo>/.env và main() xoá tệp đánh dấu quét. Phần cô lập chạy NGAY khi pytest nạp
conftest này (trước khi bất kỳ module test nào import bot), nên mọi đường dẫn đó trỏ vào thư mục tạm của phiên.
"""
from __future__ import annotations

import ipaddress
import os
import re
import shutil
import socket
import sys
import tempfile
import urllib.request
from collections.abc import Mapping
from pathlib import Path

import pytest
from urllib3.util import connection as urllib3_conn

# ---- Cô lập khỏi cây làm việc thật (chạy lúc nạp conftest, trước khi module test nào import bot) ----
_SESSION_DIR = Path(tempfile.mkdtemp(prefix="newsbot-pytest-"))
_ISOLATED_ENV = {
    "STATE_FILE": str(_SESSION_DIR / "state.json"),
    "DECISIONS_FILE": str(_SESSION_DIR / "decisions.jsonl"),
    "NEWSBOT_SCAN_MARKER": str(_SESSION_DIR / "newsbot-scan-completed.marker"),
    "NEWSBOT_LOG_FILE": "",          # rỗng = không ghi newsbot.log vào thư mục repo
    "NEWSBOT_DISABLE_DOTENV": "1",   # không nạp <repo>/.env (khoá thật) vào os.environ
}
# Credential/cấu hình thật mà bot.py (và tg_reader) đọc từ môi trường: bỏ khỏi cả phiên test. Test cần giá trị giả
# tự đặt bằng monkeypatch.setenv/os.environ.setdefault (setdefault chỉ chạy được khi biến KHÔNG tồn tại, nên phải
# pop chứ không gán chuỗi rỗng).
_SESSION_SECRET_ENV = (
    "TELEGRAM_BOT_TOKEN", "TELEGRAM_OWNER_ID", "NEWS_CHAT_ID", "ALLOWED_USERS",
    "GEMINI_API_KEY", "GEMINI_API_KEYS", "GEMINI_API_KEYS_EXTRA", "GROQ_API_KEY", "CEREBRAS_API_KEY", "OPENROUTER_API_KEY",
    "CF_API_TOKEN", "CF_ACCOUNT_ID", "YOUTUBE_API_KEY",
    "APPS_PROXY_URL", "APPS_PROXY_KEY",
    "TG_API_ID", "TG_API_HASH", "TG_SESSION",
    "NEWSBOT_STATE_TOKEN", "GITHUB_TOKEN", "GH_TOKEN",
    # Kho SQLite thật của phiên chạy bot: test tự đặt đường dẫn tạm khi cần.
    "NEWSBOT_INTELLIGENCE_DB", "NEWSBOT_EVENT_STORE_SHADOW_DB",
)
# Proxy HTTP(S) trong môi trường (vd agent proxy ở 127.0.0.1) biến kết nối loopback "hợp lệ" thành đường ra Internet
# mà bộ chặn DNS không thấy (requests không tự phân giải tên khi đi qua proxy): bỏ cho cả phiên.
_SESSION_PROXY_ENV = tuple(
    name for name in os.environ
    if name.lower() in ("http_proxy", "https_proxy", "all_proxy", "ftp_proxy", "ws_proxy", "wss_proxy")
)
os.environ.update(_ISOLATED_ENV)
for _name in (*_SESSION_SECRET_ENV, *_SESSION_PROXY_ENV):
    os.environ.pop(_name, None)


def pytest_unconfigure(config):
    shutil.rmtree(_SESSION_DIR, ignore_errors=True)


# ---- Môi trường cho tiến trình con: không bao giờ chuyển tiếp khoá/token thật ----
_SECRET_ENV_NAME_RE = re.compile(
    r"(_API_KEYS?|_KEYS?|_TOKEN|_SECRET|_PASSWORD|_PASSWD|_API_HASH|_SESSION|_CREDENTIALS?)$|SECRET|PASSWORD",
    re.IGNORECASE,
)
_SECRET_ENV_EXTRA = frozenset(_SESSION_SECRET_ENV)


def is_secret_env_name(name: str) -> bool:
    return name in _SECRET_ENV_EXTRA or bool(_SECRET_ENV_NAME_RE.search(name))


def scrub_secret_env(env: Mapping[str, str] | None = None, **overrides: str) -> dict[str, str]:
    """Bản sao môi trường (mặc định os.environ) đã bỏ mọi biến *_API_KEY/*_TOKEN/secret; overrides áp sau cùng.

    Dùng thay cho {**os.environ, ...} khi truyền env cho subprocess: `from conftest import scrub_secret_env`.
    """
    base = os.environ if env is None else env
    clean = {k: v for k, v in base.items() if not is_secret_env_name(k)}
    clean.update(overrides)
    return clean


# ---- Chặn mạng thật: chỉ cho phép loopback (127.0.0.0/8, ::1, localhost) ----
_ORIG_GETADDRINFO = socket.getaddrinfo
_ORIG_CREATE_CONNECTION = urllib3_conn.create_connection
_ORIG_SOCKET_CREATE_CONNECTION = socket.create_connection
_ORIG_SOCKET_CONNECT = socket.socket.connect
_ORIG_SOCKET_CONNECT_EX = socket.socket.connect_ex
_ORIG_URLOPEN = urllib.request.urlopen
_INET_FAMILIES = (socket.AF_INET, socket.AF_INET6)


def _is_loopback_host(host: object) -> bool:
    if host is None:
        return True   # getaddrinfo(None, ...) = địa chỉ cục bộ để bind, không có DNS
    text = host.decode("ascii", "ignore") if isinstance(host, bytes) else str(host)
    text = text.strip().strip("[]").split("%", 1)[0]
    if not text or text.lower().rstrip(".") == "localhost":
        return True   # "" = INADDR_ANY (chính máy này)
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return False  # tên miền khác localhost => DNS/kết nối ra ngoài
    mapped = getattr(ip, "ipv4_mapped", None)
    return (mapped or ip).is_loopback


def _is_ip_literal(host: object) -> bool:
    text = host.decode("ascii", "ignore") if isinstance(host, bytes) else str(host or "")
    try:
        ipaddress.ip_address(text.strip().strip("[]").split("%", 1)[0])
        return True
    except ValueError:
        return False


def _address_host(address):
    if isinstance(address, tuple) and address:
        return address[0]
    return address


@pytest.fixture(autouse=True)
def _block_real_network(monkeypatch):
    blocked: list[str] = []

    def guarded_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
        if _is_loopback_host(host):
            return _ORIG_GETADDRINFO(host, port, family, type, proto, flags)
        if _is_ip_literal(host):
            # IP công khai/riêng dạng số (test SSRF): chỉ đổi chuỗi -> địa chỉ, ép AI_NUMERICHOST nên không có DNS;
            # kết nối tới IP đó vẫn bị chặn ở socket.connect/create_connection bên dưới.
            return _ORIG_GETADDRINFO(host, port, family, type, proto, flags | socket.AI_NUMERICHOST)
        blocked.append(f"DNS:{host}:{port}")
        raise OSError(f"Blocked external DNS in offline test: {host}")

    def guarded_create_connection(address, *args, **kwargs):
        if _is_loopback_host(_address_host(address)):
            return _ORIG_CREATE_CONNECTION(address, *args, **kwargs)
        blocked.append(f"TCP:{address}")
        raise OSError(f"Blocked external TCP connection in offline test: {address}")

    def guarded_socket_create_connection(address, *args, **kwargs):
        if _is_loopback_host(_address_host(address)):
            return _ORIG_SOCKET_CREATE_CONNECTION(address, *args, **kwargs)
        blocked.append(f"TCP:{address}")
        raise OSError(f"Blocked external TCP connection in offline test: {address}")

    def _socket_target_allowed(sock, address) -> bool:
        # AF_UNIX/socketpair… không ra mạng; chỉ kiểm soát IPv4/IPv6.
        if getattr(sock, "family", None) not in _INET_FAMILIES:
            return True
        return _is_loopback_host(_address_host(address))

    def guarded_socket_connect(self, address):
        if _socket_target_allowed(self, address):
            return _ORIG_SOCKET_CONNECT(self, address)
        blocked.append(f"SOCKET:{address}")
        raise OSError(f"Blocked external socket connect in offline test: {address}")

    def guarded_socket_connect_ex(self, address):
        if _socket_target_allowed(self, address):
            return _ORIG_SOCKET_CONNECT_EX(self, address)
        blocked.append(f"SOCKET:{address}")
        raise OSError(f"Blocked external socket connect_ex in offline test: {address}")

    def guarded_urlopen(url, *args, **kwargs):
        target = getattr(url, "full_url", url)
        blocked.append(f"URL:{target}")
        raise OSError(f"Blocked external urlopen in offline test: {target}")

    monkeypatch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)
    monkeypatch.setattr(urllib3_conn, "create_connection", guarded_create_connection)
    monkeypatch.setattr(socket, "create_connection", guarded_socket_create_connection)
    monkeypatch.setattr(socket.socket, "connect", guarded_socket_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", guarded_socket_connect_ex)
    monkeypatch.setattr(urllib.request, "urlopen", guarded_urlopen)
    yield
    assert blocked == [], f"Test attempted real network/DNS call(s) without mocking: {blocked}"


@pytest.fixture(autouse=True)
def _reset_persisted_ai_marks():
    """Dấu nhớ qua lần chạy (key Gemini hết lượt, chat đã nâng cấp, kết luận không trùng) không được rò sang test khác."""
    yield
    st = getattr(sys.modules.get("bot"), "STATE", None)
    if isinstance(st, dict):
        for k in ("gemini_key_cool", "tg_migrated", "final_dedupe_ok"):
            st.pop(k, None)
