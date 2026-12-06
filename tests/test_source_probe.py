import socket
from pathlib import Path

import pytest

from scripts import source_probe as probe

WF = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "source-probe.yml"


class FakeResponse:
    def __init__(self, status=200, body=b"<rss><channel><item/></channel></rss>", headers=None):
        self.status = status
        self.body = body
        self.headers = headers or {}

    def getheader(self, name):
        return self.headers.get(name)

    def read(self, _size=-1):
        return self.body


def public_dns(_host, port, **_kwargs):
    return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("93.184.216.34", port))]


def test_parse_urls_splits_dedupes_and_drops_non_http():
    raw = "https://a.kh/rss, https://a.kh/rss\nftp://x  http://b.kh/feed javascript:alert(1)"
    assert probe.parse_urls(raw) == ["https://a.kh/rss", "http://b.kh/feed"]


def test_count_rss_and_atom_items():
    rss = b"<rss><channel><item/><item/><item/></channel></rss>"
    atom = b'<feed xmlns="http://www.w3.org/2005/Atom"><entry/><entry/></feed>'
    assert probe.count_feed_items(rss) == 3
    assert probe.count_feed_items(atom) == 2
    assert probe.count_feed_items(b"<html><body>not xml") is None


def test_workflow_is_manual_readonly_without_secrets():
    content = WF.read_text(encoding="utf-8")
    assert "workflow_dispatch" in content
    assert "contents: read" in content
    assert "secrets." not in content
    assert "${{ inputs.urls }}" not in content.split("run:", 1)[1]


def test_private_and_link_local_ip_are_rejected():
    assert probe._public_url_ok("http://127.0.0.1/feed") is False
    assert probe._public_url_ok("http://169.254.169.254/latest/meta-data") is False
    assert probe._public_url_ok("http://10.0.0.1/feed") is False


def test_mixed_public_and_private_dns_answers_fail_closed(monkeypatch):
    monkeypatch.setattr(probe.socket, "getaddrinfo", lambda *_a, **_k: [
        (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("93.184.216.34", 443)),
        (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("127.0.0.1", 443)),
    ])
    assert probe._public_url_ok("https://rebind.example/feed") is False


def test_userinfo_is_rejected_and_never_displayed():
    url = "https://user:password@example.com/private?token=secret#frag"
    assert probe._public_url_ok(url) is False
    assert probe.safe_display_url(url) == "https://example.com"


def test_display_url_drops_query_and_path_and_brackets_ipv6():
    assert probe.safe_display_url("https://example.com/rss?key=secret") == "https://example.com"
    assert probe.safe_display_url("https://[2606:4700:4700::1111]:8443/feed") == "https://[2606:4700:4700::1111]:8443"


def test_probe_uses_pinned_ip_and_preserves_host_header(monkeypatch):
    monkeypatch.setattr(probe.socket, "getaddrinfo", public_dns)
    seen = {}

    class FakeConnection:
        def __init__(self, host, port, connect_ip, timeout):
            seen.update(host=host, port=port, connect_ip=connect_ip, timeout=timeout)

        def request(self, method, path, headers):
            seen.update(method=method, path=path, headers=headers)

        def getresponse(self):
            return FakeResponse()

        def close(self):
            pass

    monkeypatch.setattr(probe, "PinnedHTTPSConnection", FakeConnection)
    assert probe.probe("https://rebind.example/feed?q=1", timeout=7) == ("200", "1")
    assert seen["connect_ip"] == "93.184.216.34"
    assert seen["host"] == "rebind.example"
    assert seen["headers"]["Host"] == "rebind.example"
    assert seen["path"] == "/feed?q=1"
    assert seen["timeout"] == 7


def test_probe_blocks_private_dns_before_opening_connection(monkeypatch):
    monkeypatch.setattr(probe.socket, "getaddrinfo", lambda *_a, **_k: [
        (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("10.0.0.8", 443))
    ])
    monkeypatch.setattr(probe, "PinnedHTTPSConnection", lambda *_a, **_k: pytest.fail("private target must not connect"))
    assert probe.probe("https://internal.example/") == (
        "BLOCKED", "URL hoặc đích chuyển hướng không phải địa chỉ công khai"
    )


def test_redirect_to_private_ip_is_blocked(monkeypatch):
    monkeypatch.setattr(probe.socket, "getaddrinfo", public_dns)
    calls = []

    class FakeConnection:
        def __init__(self, host, port, connect_ip, timeout):
            calls.append((host, connect_ip))

        def request(self, *_a, **_k):
            pass

        def getresponse(self):
            return FakeResponse(status=302, headers={"Location": "http://127.0.0.1/metadata"})

        def close(self):
            pass

    monkeypatch.setattr(probe, "PinnedHTTPSConnection", FakeConnection)
    assert probe.probe("https://public.example/start")[0] == "BLOCKED"
    assert calls == [("public.example", "93.184.216.34")]


def test_host_header_includes_non_default_port_and_ipv6_brackets():
    assert probe._host_header("example.com", 8443, "https") == "example.com:8443"
    assert probe._host_header("2606:4700:4700::1111", 443, "https") == "[2606:4700:4700::1111]"


def test_parse_urls_caps_input_count():
    raw = " ".join(f"https://host{i}.example/feed" for i in range(probe.MAX_URLS + 5))
    assert len(probe.parse_urls(raw)) == probe.MAX_URLS


def test_http_socket_connects_to_pinned_ip_not_hostname(monkeypatch):
    seen = {}
    monkeypatch.setattr(
        probe.socket, "create_connection",
        lambda address, timeout=None: (seen.update(address=address, timeout=timeout) or object()),
    )
    conn = probe.PinnedHTTPConnection("rebind.example", 80, "93.184.216.34", 3)
    conn.connect()
    assert seen["address"] == ("93.184.216.34", 80)
    assert seen["timeout"] == 3


def test_https_socket_pins_ip_but_keeps_hostname_for_tls_sni(monkeypatch):
    seen = {}

    class FakeContext:
        def wrap_socket(self, sock, server_hostname):
            seen["server_hostname"] = server_hostname
            return sock

    monkeypatch.setattr(
        probe.socket, "create_connection",
        lambda address, timeout=None: (seen.update(address=address, timeout=timeout) or object()),
    )
    conn = probe.PinnedHTTPSConnection("rebind.example", 443, "93.184.216.34", 5)
    monkeypatch.setattr(conn, "ssl_context", FakeContext())
    conn.connect()
    assert seen["address"] == ("93.184.216.34", 443)
    assert seen["server_hostname"] == "rebind.example"
    assert seen["timeout"] == 5


def test_probe_rejects_nonstandard_ports_before_dns(monkeypatch):
    monkeypatch.setattr(probe.socket, "getaddrinfo", lambda *_a, **_k: pytest.fail("must reject port before DNS"))
    assert probe._public_url_ok("https://example.com:8443/feed") is False
    assert probe._public_url_ok("http://example.com:8080/feed") is False



def test_probe_redirect_loop_is_bounded(monkeypatch):
    monkeypatch.setattr(probe.socket, "getaddrinfo", public_dns)
    calls = []

    class RedirectConnection:
        def __init__(self, host, port, connect_ip, timeout):
            calls.append((host, connect_ip))

        def request(self, *_args, **_kwargs):
            pass

        def getresponse(self):
            return FakeResponse(status=302, headers={"Location": "/same"})

        def close(self):
            pass

    monkeypatch.setattr(probe, "PinnedHTTPSConnection", RedirectConnection)
    assert probe.probe("https://public.example/start") == ("302", "-")
    assert len(calls) == probe.MAX_REDIRECTS + 1


def test_probe_caps_oversized_response(monkeypatch):
    monkeypatch.setattr(probe.socket, "getaddrinfo", public_dns)

    class LargeConnection:
        def __init__(self, *_args):
            pass

        def request(self, *_args, **_kwargs):
            pass

        def getresponse(self):
            return FakeResponse(status=200, body=b"x" * (probe.MAX_BYTES + 1))

        def close(self):
            pass

    monkeypatch.setattr(probe, "PinnedHTTPSConnection", LargeConnection)
    assert probe.probe("https://public.example/large") == (
        "200", f"vượt giới hạn {probe.MAX_BYTES} byte"
    )


def test_probe_preserves_server_error_status(monkeypatch):
    monkeypatch.setattr(probe.socket, "getaddrinfo", public_dns)

    class ErrorConnection:
        def __init__(self, *_args):
            pass

        def request(self, *_args, **_kwargs):
            pass

        def getresponse(self):
            return FakeResponse(status=500)

        def close(self):
            pass

    monkeypatch.setattr(probe, "PinnedHTTPSConnection", ErrorConnection)
    status, item_count = probe.probe("https://public.example/error")
    assert status == "500"
    assert item_count == "1"


def test_ipv6_literal_without_explicit_port_uses_https_default():
    target = probe._resolve_target("https://[2606:4700:4700::1111]/feed")
    assert target is not None
    parsed, host, port, connect_ip = target
    assert parsed.scheme == "https"
    assert host == "2606:4700:4700::1111"
    assert port == 443
    assert connect_ip == "2606:4700:4700::1111"


def test_unicode_hostname_is_pinned_without_second_dns_resolution(monkeypatch):
    seen = {}

    def unicode_dns(host, port, **_kwargs):
        seen.update(host=host, port=port)
        return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("93.184.216.34", port))]

    monkeypatch.setattr(probe.socket, "getaddrinfo", unicode_dns)
    target = probe._resolve_target("https://例え.テスト/feed")
    assert target is not None
    _, host, port, connect_ip = target
    assert host == "例え.テスト"
    assert port == 443
    assert connect_ip == "93.184.216.34"
    assert seen == {"host": "例え.テスト", "port": 443}
