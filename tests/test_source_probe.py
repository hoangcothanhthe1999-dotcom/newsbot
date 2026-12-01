from pathlib import Path

from scripts.source_probe import count_feed_items, parse_urls

WF = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "source-probe.yml"


def test_parse_urls_splits_dedupes_and_drops_non_http():
    raw = "https://a.kh/rss, https://a.kh/rss\nftp://x  http://b.kh/feed javascript:alert(1)"
    assert parse_urls(raw) == ["https://a.kh/rss", "http://b.kh/feed"]


def test_count_rss_and_atom_items():
    rss = b"<rss><channel><item/><item/><item/></channel></rss>"
    atom = b'<feed xmlns="http://www.w3.org/2005/Atom"><entry/><entry/></feed>'
    assert count_feed_items(rss) == 3
    assert count_feed_items(atom) == 2
    assert count_feed_items(b"<html><body>not xml") is None


def test_workflow_is_manual_readonly_without_secrets():
    content = WF.read_text(encoding="utf-8")
    assert "workflow_dispatch" in content
    assert "contents: read" in content
    assert "secrets." not in content
    assert "${{ inputs.urls }}" not in content.split("run:", 1)[1]  # URL đi qua env, không chèn vào shell
