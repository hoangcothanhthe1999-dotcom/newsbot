"""Global offline test guard: fail any test that attempts real external DNS or HTTP/socket calls."""
from __future__ import annotations

import ipaddress
import socket
import urllib.request

import pytest
from urllib3.util import connection as urllib3_conn

_ORIG_GETADDRINFO = socket.getaddrinfo
_ORIG_CREATE_CONNECTION = urllib3_conn.create_connection
_ORIG_URLOPEN = urllib.request.urlopen


def _is_loopback_or_ip_literal(host: str | bytes | None) -> bool:
    if host is None:
        return True
    text = host.decode("ascii", "ignore") if isinstance(host, bytes) else str(host)
    text = text.strip().strip("[]")
    if not text or text.lower() == "localhost":
        return True
    try:
        ipaddress.ip_address(text)
        return True
    except ValueError:
        return False


@pytest.fixture(autouse=True)
def _block_real_network(monkeypatch):
    blocked: list[str] = []

    def guarded_getaddrinfo(host, port, *args, **kwargs):
        if _is_loopback_or_ip_literal(host):
            return _ORIG_GETADDRINFO(host, port, *args, **kwargs)
        blocked.append(f"DNS:{host}:{port}")
        raise OSError(f"Blocked external DNS in offline test: {host}")

    def guarded_create_connection(address, *args, **kwargs):
        host = address[0] if isinstance(address, tuple) and address else None
        if host in ("127.0.0.1", "::1", "localhost"):
            return _ORIG_CREATE_CONNECTION(address, *args, **kwargs)
        blocked.append(f"TCP:{address}")
        raise OSError(f"Blocked external TCP connection in offline test: {address}")

    def guarded_urlopen(url, *args, **kwargs):
        target = getattr(url, "full_url", url)
        blocked.append(f"URL:{target}")
        raise OSError(f"Blocked external urlopen in offline test: {target}")

    monkeypatch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)
    monkeypatch.setattr(urllib3_conn, "create_connection", guarded_create_connection)
    monkeypatch.setattr(urllib.request, "urlopen", guarded_urlopen)
    yield
    assert blocked == [], f"Test attempted real network/DNS call(s) without mocking: {blocked}"
