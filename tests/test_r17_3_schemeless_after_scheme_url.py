"""PR219 R17-3: a schemeless ``user:pass@host`` glued to a scheme URL in the SAME token was never removed.

``_strip_userinfo`` skipped every schemeless candidate that started anywhere inside a scheme URL's token, so
``http://x.com/p;g:h@i.com`` (no whitespace) kept ``g:h@``. Now only the scheme URL's own authority is skipped
(the scheme logic already handles it); a candidate in its path/query/fragment is judged like any schemeless one.
Query and fragment stay closed (GD13-E: ``?e=x:y@z.com`` is not userinfo). The candidate start rule is unchanged (it must follow whitespace, a quote or one of ``( [ < , ; =``), so a path
such as ``/@user`` or ``/a:b@c`` is never touched.
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest

import userinfo_scrub as us

ROOT = Path(__file__).resolve().parent.parent

# (input, expected): the first group FAILS on the module before the R17-3 fix (the password stays in the output).
LEAKS_CLOSED = [
    ("http://x.com/p;g:h@i.com", "http://x.com/p;i.com"),
    ("http://x.com/p,g:h@i.com", "http://x.com/p,i.com"),
    ("http://x.com/a(g:h@i.com)", "http://x.com/a(i.com)"),
    ("http://x.com/a=g:h@i.com", "http://x.com/a=i.com"),
    ("https://u:p@h.com/x;g:h@i.com", "https://h.com/x;i.com"),
    ("https://a.com/x;g:h@i.com/y;k:l@m.org", "https://a.com/x;i.com/y;m.org"),
    ("ftp://[::1]:21/p;g:h@i.com", "ftp://[::1]:21/p;i.com"),
    ("http://x.com/p;g:h@i.com u:p@a.com", "http://x.com/p;i.com a.com"),
]

# Unchanged by the fix (identical on old and new code).
UNCHANGED_BEHAVIOUR = [
    ("http://x.com/p?q=g:h@i.com", "http://x.com/p?q=g:h@i.com"),       # GD13-E: query is not userinfo
    ("http://x.com/p?a=1;g:h@i.com", "http://x.com/p?a=1;g:h@i.com"),
    ("http://x.com#f;g:h@i.com", "http://x.com#f;g:h@i.com"),           # ... nor is a fragment
    ("http://x.com/p#f,g:h@i.com", "http://x.com/p#f,g:h@i.com"),
    ("https://a.com;g:h@i.com", "https://i.com"),                       # candidate inside the authority
    ("http://x.com/p g:h@i.com", "http://x.com/p i.com"),               # whitespace split: already worked
    ("http://x.com/@user", "http://x.com/@user"),                       # '@' in a path, no ':' user
    ("https://medium.com/@u:x", "https://medium.com/@u:x"),
    ("https://x.com/a:b@c.com", "https://x.com/a:b@c.com"),             # '/' is not a candidate start
    ("http://x.com/p?to=mailto:a@b.com", "http://x.com/p?to=mailto:a@b.com"),   # contact label + bare email
    ("http://x.com/p;C:\\users\\a@b.com", "http://x.com/p;C:\\users\\a@b.com"),  # drive letter
    ("http://x.com/p;12:30@hội", "http://x.com/p;12:30@hội"),           # single bare word is not a host
    ("http://a@http://b:c@d.com", "http://http://d.com"),
    ("https://u:p@", "https://"),
    ("https://example.com/a?b=1 liên hệ info@example.com", "https://example.com/a?b=1 liên hệ info@example.com"),
]


@pytest.mark.parametrize(("raw", "expected"), LEAKS_CLOSED)
def test_schemeless_credentials_after_scheme_url_are_removed(raw, expected):
    out = us.strip_userinfo_text(raw)
    assert out == expected
    assert "g:h@" not in out and "k:l@" not in out and "u:p@a" not in out


@pytest.mark.parametrize(("raw", "expected"), UNCHANGED_BEHAVIOUR)
def test_everything_else_is_unchanged(raw, expected):
    assert us.strip_userinfo_text(raw) == expected


def test_state_and_log_paths_get_the_fix():
    title = "Leak http://feed.example/rss;ops:pw-one@a.example and https://u:pw-two@b.example/x;k:pw-three@c.example"
    state = {"chats": {"1": {"dropped": [{"t": title}]}}, "health": {title: {"err": title}}}
    text = repr(us.scrub_userinfo_obj(state, report=us.new_scrub_report()))
    assert "pw-one" not in text and "pw-two" not in text and "pw-three" not in text
    assert not us.has_userinfo(us.strip_userinfo_text(title))


def test_idempotent():
    for raw, _ in LEAKS_CLOSED + UNCHANGED_BEHAVIOUR:
        once = us.strip_userinfo_text(raw)
        assert us.strip_userinfo_text(once) == once


HOSTILE = {   # built inside the child (too big for argv): same hard-timeout check as the R17-2 test
    "path_candidates": ("http://a/;u:p@x", 6000, ""),
    "scheme_slash_candidates": ("http://a/,u:p@a.com", 5000, ""),
    "query_candidates": ("http://a.com/?q=u:p@a.com", 4000, ""),
    "path_then_query": ("http://a.com/;u:p@a.com?x=u:p@a.com#", 3000, ""),
    "scheme_and_at_slash": ("http://a@/", 5000, ";u:p@a.com"),
}


def test_hostile_inputs_finish_fast_in_a_subprocess():
    probe = (
        "import time, userinfo_scrub as us\n"
        f"cases = {HOSTILE!r}\n"
        "worst = 0.0\n"
        "for frag, n, tail in cases.values():\n"
        "    t = frag * n + tail\n"
        "    s = time.perf_counter(); us.strip_userinfo_text(t); worst = max(worst, time.perf_counter() - s)\n"
        "print(worst)\n"
    )
    done = subprocess.run([sys.executable, "-c", probe], cwd=str(ROOT), capture_output=True, text=True,
                          timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    assert float(done.stdout) < 3.0, f"slowest hostile input took {float(done.stdout):.2f}s"


def test_normal_title_cost_is_still_tiny():
    title = "Thủ tướng Hun Manet tiếp đoàn đại biểu https://example.com/a?b=1;c=2 liên hệ info@example.com " * 20
    start = time.perf_counter()
    for _ in range(200):
        us.strip_userinfo_text(title)
    assert (time.perf_counter() - start) / 200 < 0.01
