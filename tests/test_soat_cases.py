"""Hồi quy trên tin thật đã soát (golden/soat_cases.jsonl), không gọi AI. Thêm ca: scripts/soat_cases.py.

Chỉ kiểm phần tất định: bước chọn ứng viên soát trùng và luật chặn cứng. Phán quyết của AI không nằm ở đây.
"""
from scripts import soat_cases as sc

ROWS = sc.load()


def _kind(kind):
    return [r for r in ROWS if r["kind"] == kind]


def test_fixture_valid():
    assert _kind("dup") and _kind("junk") and _kind("ok")
    for r in _kind("dup"):
        assert r["dup"] and r["orig"] and isinstance(r["found"], bool)
    for r in _kind("junk") + _kind("ok"):
        assert r["item"].get("title") and isinstance(r["blocked"], bool)


def test_dedupe_candidates_still_find_known_originals():
    lost = [r["dup"][:110] for r in _kind("dup") if r["found"] and not sc.found(r, ROWS)]
    assert not lost, "Bước chọn ứng viên không còn thấy bản gốc của:\n" + "\n".join(lost)


def test_junk_already_blocked_stays_blocked():
    leaked = [r["item"]["title"][:110] for r in _kind("junk") if r["blocked"] and not sc.blocked(r)]
    assert not leaked, "Tin rác từng bị luật cứng chặn nay lọt:\n" + "\n".join(leaked)


def test_hard_rules_do_not_start_blocking_good_news():
    hit = [r["item"]["title"][:110] for r in _kind("ok") if not r["blocked"] and sc.blocked(r)]
    assert not hit, "Luật cứng mới chặn nhầm tin ổn:\n" + "\n".join(hit)
