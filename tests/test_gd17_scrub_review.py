"""PR219 GD17: independent review findings in ``userinfo_scrub`` (always on in ``bot.py``, shadow flag or not).

1. LEAK + text corruption: scheme spans and schemeless spans were removed as two separately ordered groups. When a
   schemeless ``user:pass@host`` came before a ``scheme://user:pass@host`` in the same string, the first removal
   shifted the indices of the second: its password stayed and unrelated characters were cut.
2. Availability: the scan was O(n^2) (18 KB of ``http://a@`` took 16 s); every RSS title, log line and state value
   goes through it, so one hostile feed title could stall the bot. Now O(n log n), same results (checked by
   differential fuzzing against the original algorithm with only fix 1 applied: 315,000 random strings, 0 diffs).
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest

import userinfo_scrub as us

ROOT = Path(__file__).resolve().parent.parent

# expected values pinned from the original algorithm with only the ordering fix (exact reference)
PINNED = [
    ("u:p@a.com http://x:y@b.com", "a.com http://b.com"),
    ("user:secretpw@a.com see https://bob:hunter2@b.com/x", "a.com see https://b.com/x"),
    ("http://x:y@b.com u:p@a.com", "http://b.com a.com"),
    ("src:u:p@a.com (https://k:v@c.org) =m:n@d.net", "src:a.com (https://c.org) =d.net"),
    ("Email:a@b.com https://u:p@x.com", "Email:a@b.com https://x.com"),
    ("x.http://u:p@h.com/p@q", "x.http://h.com/p@q"),
    ("https://u:p/x@y.com/z", "https://y.com/z"),
    ("http://a@http://b:c@d.com", "http://http://d.com"),
    ("C:\\users\\a@b.com https://u:p@h.com", "C:\\users\\a@b.com https://h.com"),
    ("ftp://u:p@[::1]:21/x u2:p2@127.0.0.1:8080/y", "ftp://[::1]:21/x 127.0.0.1:8080/y"),
    ("https://u:p@", "https://"),
    ("hội 12:30@hội u:p@ví-dụ.vn/x", "hội 12:30@hội ví-dụ.vn/x"),
]


@pytest.mark.parametrize(("raw", "expected"), PINNED)
def test_pinned_outputs(raw, expected):
    assert us.strip_userinfo_text(raw) == expected


@pytest.mark.parametrize("sep", [" ", "\n", " | ", "\t(", " và "])
def test_schemeless_before_scheme_never_leaks_the_second_password(sep):
    raw = f"admin:FirstPw1@intranet.example{sep}https://bob:SecondPw2@feed.example/rss"
    out = us.strip_userinfo_text(raw)
    assert "FirstPw1" not in out and "SecondPw2" not in out
    assert out == f"intranet.example{sep}https://feed.example/rss"            # nothing else cut


def test_state_and_log_paths_get_the_fix():
    """The same function backs save_state / decisions.jsonl (scrub_userinfo_obj) and the log formatter."""
    title = "Leak: ops:pw-one@a.example https://u:pw-two@b.example/x"
    state = {"chats": {"1": {"dropped": [{"t": title, "l": title}]}}, "health": {title: {"err": title}}}
    text = repr(us.scrub_userinfo_obj(state, report=us.new_scrub_report()))
    assert "pw-one" not in text and "pw-two" not in text


HOSTILE = {   # (fragment, repeat, suffix): built inside the child, the strings are too big for argv
    "scheme_and_at": ("http://a@", 5000, ""),
    "schemes_then_at": ("http://a", 5000, "@"),
    "delimited_creds": ("=u:p@x", 8000, ""),
    "long_scheme_run": ("a.", 50000, "://u:p@h.com"),
    "mixed": ("u:p@a.com/http://x:y@a.a.a.a.a.=v:", 1500, ""),
}


def test_hostile_inputs_finish_fast_in_a_subprocess():
    """Run in a child with a hard timeout so a regression to O(n^2) fails instead of hanging CI (old code: minutes)."""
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
    # Mã cũ O(n^2) mất hàng phút; 10 s là biên rộng cho CI chậm mà vẫn bắt được hồi quy.
    assert float(done.stdout) < 10.0, f"slowest hostile input took {float(done.stdout):.2f}s"


def test_normal_title_cost_is_tiny():
    title = "Thủ tướng Hun Manet tiếp đoàn đại biểu https://example.com/a?b=1 liên hệ info@example.com " * 20
    start = time.perf_counter()
    for _ in range(200):
        us.strip_userinfo_text(title)
    assert (time.perf_counter() - start) / 200 < 0.05   # biên 5x so với ngưỡng cũ 0.01 cho CI chậm
