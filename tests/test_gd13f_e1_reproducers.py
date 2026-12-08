"""GD13-F E1 reproducers. Inputs use synthetic credentials only."""

import pytest

import userinfo_scrub

_HOST_253 = ".".join(("a" * 63, "b" * 63, "c" * 63, "d" * 61))
_HOST_254 = ".".join(("a" * 63, "b" * 63, "c" * 63, "d" * 62))


@pytest.mark.parametrize(
    ("value", "expected", "should_detect"),
    [
        pytest.param(
            "https://alice:p/ass@news.example/a?keep=1#part",
            "https://news.example/a?keep=1#part",
            True,
            id="scheme-password-slash",
        ),
        pytest.param(
            "alice:p/ass@news.example/a?keep=1#part",
            "news.example/a?keep=1#part",
            True,
            id="schemeless-password-slash",
        ),
        pytest.param(
            "https://alice:p?ass@news.example/a?keep=1#part",
            "https://news.example/a?keep=1#part",
            True,
            id="scheme-password-question-mark",
        ),
        pytest.param(
            "https://alice:p#ass@news.example/a?keep=1#part",
            "https://news.example/a?keep=1#part",
            True,
            id="scheme-password-hash",
        ),
        pytest.param(
            "alice:pass@news.example/a?keep=1#part",
            "news.example/a?keep=1#part",
            True,
            id="schemeless-url",
        ),
        pytest.param(
            "https://alice:pass@news.example/a?keep=1#part",
            "https://news.example/a?keep=1#part",
            True,
            id="scheme-url",
        ),
        pytest.param(
            "url=alice:pass@news.example/a?keep=1#part",
            "url=news.example/a?keep=1#part",
            True,
            id="assignment-schemeless-url",
        ),
        pytest.param(
            "alice:pass@intranet/a?keep=1#part",
            "intranet/a?keep=1#part",
            True,
            id="single-label-internal-host",
        ),
        pytest.param(
            "Liên-hệ:abc@x.com",
            "Liên-hệ:abc@x.com",
            False,
            id="negative-vietnamese-contact-label",
        ),
        pytest.param(
            "contact:john@example.com and https://example.com/p?q=1#frag",
            "contact:john@example.com and https://example.com/p?q=1#frag",
            False,
            id="negative-email-and-ordinary-url",
        ),
        pytest.param(
            "https://alice:synthetic@例え.テスト/đường?q=á#f",
            "https://例え.テスト/đường?q=á#f",
            True,
            id="unicode-hostname-scheme-url",
        ),
        pytest.param(
            "alice:synthetic@例え.テスト/đường?q=á#f",
            "例え.テスト/đường?q=á#f",
            True,
            id="unicode-hostname-schemeless-url",
        ),
        pytest.param(
            "url=alice:synthetic@例え.テスト/đường?q=á#f",
            "url=例え.テスト/đường?q=á#f",
            True,
            id="unicode-hostname-url-assignment",
        ),
        pytest.param(
            "https://alice:synthetic@例え.テスト:8443/đường?q=á#f",
            "https://例え.テスト:8443/đường?q=á#f",
            True,
            id="unicode-hostname-port",
        ),
        pytest.param(
            "https://例え.テスト/đường?q=á#f",
            "https://例え.テスト/đường?q=á#f",
            False,
            id="unicode-hostname-without-userinfo",
        ),
        pytest.param(
            "Liên hệ: josé@例え.テスト và văn bản tiếng Việt",
            "Liên hệ: josé@例え.テスト và văn bản tiếng Việt",
            False,
            id="unicode-email-and-non-url-text",
        ),
        pytest.param(
            "Tỷ số 1:2@3 lúc 12:30@hội nghị",
            "Tỷ số 1:2@3 lúc 12:30@hội nghị",
            False,
            id="vietnamese-prose-time-and-at-sign",
        ),
        pytest.param(
            "https://u:p@café.example/path?q=1#f",
            "https://café.example/path?q=1#f",
            True,
            id="composed-idn",
        ),
        pytest.param(
            "https://u:p@cafe\u0301.example/path?q=1#f",
            "https://cafe\u0301.example/path?q=1#f",
            True,
            id="decomposed-idn-preserved",
        ),
        pytest.param(
            "https://u:p@ascii-café.example/path",
            "https://ascii-café.example/path",
            True,
            id="ascii-prefix-unicode-suffix",
        ),
        pytest.param(
            "https://u:p@例え.テスト.世界/path",
            "https://例え.テスト.世界/path",
            True,
            id="multi-label-idn",
        ),
        pytest.param(
            "https://u:p@xn--caf-dma.example/path",
            "https://xn--caf-dma.example/path",
            True,
            id="valid-punycode",
        ),
        pytest.param(
            "https://u:p@mixed-例.example/path",
            "https://mixed-例.example/path",
            True,
            id="mixed-ascii-unicode-label",
        ),
        pytest.param(
            "https://café.example/path?q=1#f",
            "https://café.example/path?q=1#f",
            False,
            id="idn-without-userinfo-preserved",
        ),
        pytest.param(
            f"https://u:p@{'a' * 63}.example/path",
            f"https://{'a' * 63}.example/path",
            True,
            id="label-63-octets",
        ),
        pytest.param(
            f"https://u:p@{'a' * 64}.example/path",
            f"https://{'a' * 64}.example/path",
            True,
            id="label-64-octets-still-redacted",
        ),
        pytest.param(
            f"https://u:p@{_HOST_253}/path",
            f"https://{_HOST_253}/path",
            True,
            id="hostname-253-octets",
        ),
        pytest.param(
            f"https://u:p@{_HOST_254}/path",
            f"https://{_HOST_254}/path",
            True,
            id="hostname-254-octets-still-redacted",
        ),
        pytest.param(
            f"https://u:p@{_HOST_253}./path",
            f"https://{_HOST_253}./path",
            True,
            id="hostname-253-octets-trailing-dot",
        ),
        pytest.param("https://u:p@example.test:0/p", "https://example.test:0/p", True, id="port-0"),
        pytest.param("https://u:p@example.test:1/p", "https://example.test:1/p", True, id="port-1"),
        pytest.param("https://u:p@example.test:443/p", "https://example.test:443/p", True, id="port-443"),
        pytest.param("https://u:p@example.test:65535/p", "https://example.test:65535/p", True, id="port-65535"),
        pytest.param("https://u:p@example.test:65536/p", "https://example.test:65536/p", True, id="port-65536-still-redacted"),
        pytest.param("https://u:p@example.test:/p", "https://example.test:/p", True, id="empty-port-still-redacted"),
        pytest.param("https://u:p@example.test:123456/p", "https://example.test:123456/p", True, id="long-port-still-redacted"),
        pytest.param("https://u:p@example.test:44x/p", "https://example.test:44x/p", True, id="nonnumeric-port-still-redacted"),
        pytest.param("https://u:p@192.0.2.10:443/p", "https://192.0.2.10:443/p", True, id="ipv4-port"),
        pytest.param("https://u:p@[2001:db8::1]:443/p", "https://[2001:db8::1]:443/p", True, id="ipv6-port"),
        pytest.param("https://u:p@[2001:db8::1]/p", "https://[2001:db8::1]/p", True, id="ipv6-without-port"),
        pytest.param("https://u:p@999.1.1.1/p", "https://999.1.1.1/p", True, id="invalid-ipv4-still-redacted"),
        pytest.param(
            "contact:john@example.com; https://u:p@例え.テスト/a?x=1#f, https://v:w@news.example/b.",
            "contact:john@example.com; https://例え.テスト/a?x=1#f, https://news.example/b.",
            True,
            id="email-and-multiple-urls-preserve-punctuation",
        ),
        pytest.param(
            "https://u:p/ass@café.example/a?x=1#f",
            "https://café.example/a?x=1#f",
            True,
            id="password-slash-with-idn",
        ),
        pytest.param(
            "https://u:p?ass@café.example/a?x=1#f",
            "https://café.example/a?x=1#f",
            True,
            id="password-question-with-idn",
        ),
        pytest.param(
            "https://u:p#ass@café.example/a?x=1#f",
            "https://café.example/a?x=1#f",
            True,
            id="password-fragment-char-with-idn",
        ),
        pytest.param(
            "https://u:p@@ss@café.example/a?x=1#f",
            "https://café.example/a?x=1#f",
            True,
            id="password-multiple-at-signs-with-idn",
        ),
        pytest.param(
            "url=u:p@café.example/a?x=1#f",
            "url=café.example/a?x=1#f",
            True,
            id="url-prefix-with-idn",
        ),
    ],
)
def test_gd13f_e1_userinfo_detection_reproducer(value, expected, should_detect):
    """Scrub only URL credentials, preserving the safe URL suffix and ordinary text."""
    actual = userinfo_scrub.strip_userinfo_text(value)

    assert actual == expected
    assert userinfo_scrub.has_userinfo(value) is should_detect


# Audit note: the '*-still-redacted' cases above were '*-rejected' (credentials kept) in Step 3G;
# changed because redaction of a scheme URL must fail closed.
# ---- GD13-F E1 independent audit (C, 2026-12-08): fail-closed regressions found in Step 3G ----
# Step 3G validated the host before stripping; an unusual host made scheme URLs keep
# their credentials. Redaction must fail closed: the RFC 3986 userinfo is removed
# whether or not the host validates.
@pytest.mark.parametrize("raw", [
    "https://:FakePass1@example.com/a",
    "https://fakeuser:FakePass1@example.com:99999/x",
    "https://fakeuser:FakePass1@exa_mple.com/x",
    "https://fakeuser:FakePass1@-bad.example/x",
    "https://fakeuser:FakePass1@" + "a" * 64 + ".com/x",
    "https://fakeuser:FakePass1@1.2.3.999/x",
    "https://fakeuser:FakePass1@\u0661\u0662\u0663.example/x",
    "https://fakeuser:FakePass1@" + "\u00e9" * 70 + ".com",
])
def test_audit_scheme_url_with_invalid_host_still_redacted(raw):
    out = userinfo_scrub.strip_userinfo_text(raw)
    assert "FakePass1" not in out
    assert userinfo_scrub.has_userinfo(raw)


@pytest.mark.parametrize("text", ["C:\\users\\a@b.com", "D:/data/x@y.com"])
def test_audit_windows_drive_path_not_treated_as_credentials(text):
    assert userinfo_scrub.strip_userinfo_text(text) == text
