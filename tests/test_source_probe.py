from http.client import HTTPMessage
from io import BytesIO
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request

import pytest

from scripts import source_probe as probe

WF = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "source-probe.yml"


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


def test_private_ip_is_rejected_without_network():
    assert probe._public_url_ok("http://127.0.0.1/feed") is False
    assert probe._public_url_ok("http://169.254.169.254/latest/meta-data") is False
    assert probe._public_url_ok("http://10.0.0.1/feed") is False


def test_userinfo_is_rejected_and_never_displayed():
    url = "https://user:password@example.com/private?token=secret#frag"
    assert probe._public_url_ok(url) is False
    assert probe.safe_display_url(url) == "https://example.com"


def test_display_url_drops_query_and_path():
    assert probe.safe_display_url("https://example.com/rss?key=secret") == "https://example.com"


def test_probe_blocks_private_target_before_request(monkeypatch):
    monkeypatch.setattr(probe, "_public_url_ok", lambda _url: False)
    monkeypatch.setattr(probe.urllib.request, "build_opener", lambda *_a, **_k: pytest.fail("must not build opener"))
    assert probe.probe("http://127.0.0.1/") == ("BLOCKED", "URL không hợp lệ hoặc không phải địa chỉ công khai")


def test_redirect_handler_rejects_private_destination(monkeypatch):
    monkeypatch.setattr(probe, "_public_url_ok", lambda url: not url.startswith("http://127.0.0.1"))
    handler = probe.PublicRedirectHandler()
    with pytest.raises(URLError, match="not a public"):
        handler.redirect_request(Request("https://public.example/"), BytesIO(), 302, "Found", HTTPHTTPMessage(), "http://127.0.0.1/metadata")


def test_parse_urls_caps_input_count():
    raw = " ".join(f"https://host{i}.example/feed" for i in range(probe.MAX_URLS + 5))
    assert len(probe.parse_urls(raw)) == probe.MAX_URLS
