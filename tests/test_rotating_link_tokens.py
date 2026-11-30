"""Hồi quy SỔ LỖI #2: link trang cơ quan có mã xoay vòng (?key=<ngẫu nhiên>, ?<md5>=<số bài>) bị coi là tin mới
mỗi lần mã đổi, nên thông báo cũ được gửi lại sau khi bộ nhớ tiêu đề 48 giờ hết hạn. Test offline, không gọi mạng."""
import time

import pytest

import bot

PAGE = "https://www.example.gov.kh/"
LABEL_A = "Thong bao ve viec khai va nop thue phuong tien van tai"
LABEL_B = "Huong dan cung ung khong chiu thue doi voi dich vu nha khoa"
LABEL_C = "Thong bao moi ve bieu mau hoa don dien tu nam hai nghin"


class _Resp:
    status_code = 200
    url = PAGE

    def __init__(self, text):
        self.text = text

    def raise_for_status(self):
        return None


class _Http:
    def __init__(self):
        self.html = ""

    def get(self, *_a, **_k):
        return _Resp(self.html)


def _html(pairs):
    return "<html><title>Trang thu nghiem</title><body>" + "".join(
        f'<a href="{href}">{label}</a>' for href, label in pairs) + "</body></html>"


@pytest.fixture
def page(monkeypatch):
    http = _Http()
    monkeypatch.setattr(bot, "HTTP", http)
    monkeypatch.setattr(bot, "robots_allows", lambda _u: True)
    monkeypatch.setitem(bot.STATE, "pg", {})
    monkeypatch.setitem(bot.STATE, "pg_sig", {})
    return http


def _ts_by_label(items):
    return {i["title"]: i["ts"] for i in items}


# ---------------------------------------------------------------- page_link_signature
def test_signature_ignores_rotating_key_but_keeps_label():
    a = bot.page_link_signature("https://www.tax.gov.kh/kh/article?key=5t5nc218484296U0145", LABEL_A)
    b = bot.page_link_signature("https://www.tax.gov.kh/kh/article?key=n74Cxw22704298072x1", LABEL_A)
    c = bot.page_link_signature("https://www.tax.gov.kh/kh/article?key=n74Cxw22704298072x1", LABEL_B)
    assert a is not None
    assert a == b
    assert a != c   # hai bài khác nhau cùng đường dẫn vẫn tách được nhờ tiêu đề


def test_signature_ignores_rotating_parameter_name_but_keeps_article_number():
    a = bot.page_link_signature("https://acu.gov.kh/index.php?02e74f10e0327ad868d138f2b4fdd6f0=2186", LABEL_A)
    b = bot.page_link_signature("https://acu.gov.kh/index.php?34173cb38f07f89ddbebc2ac9128303f=2186", LABEL_A)
    c = bot.page_link_signature("https://acu.gov.kh/index.php?34173cb38f07f89ddbebc2ac9128303f=2187", LABEL_A)
    assert a is not None
    assert a == b
    assert a != c   # số bài khác nhau là bài khác nhau


@pytest.mark.parametrize("link", [
    "https://www.khmertimeskh.com/502063469/cambodia-maintains-2029-ldc-graduation-target/",
    "https://example.gov.kh/news?id=2186",
    "https://example.gov.kh/news?page=2&lang=kh",
    "https://example.gov.kh/news?utm_source=newsletter",
    "https://example.gov.kh/news?slug=cambodia-economy-2026",
])
def test_signature_is_none_for_ordinary_links(link):
    assert bot.page_link_signature(link, LABEL_A) is None


# ---------------------------------------------------------------- fetch_page
def test_same_articles_with_new_tokens_keep_first_seen_time(page, monkeypatch):
    def run(tokens):
        page.html = _html([(f"/kh/article?key={tokens[0]}", LABEL_A), (f"/kh/article?key={tokens[1]}", LABEL_B),
                           (f"/kh/article?key={tokens[2]}", LABEL_C)])
        return _ts_by_label(bot.fetch_page(PAGE))

    now = time.time()
    first = run(["5t5nc218484296U0145", "5xhjc9Ui0q41969L166", "G785c5262x4270Y41w7"])
    assert all(ts <= now - 2 * 86400 for ts in first.values())   # lần đầu theo dõi trang: coi như tin cũ

    later = time.time() + 3 * 86400
    monkeypatch.setattr(bot.time, "time", lambda: later)
    second = run(["n74Cxw22704298072x1", "bdesx5924Y419612x42", "HXAUR1iix442707389L"])   # mã đổi, bài giữ nguyên
    assert second == first, "bài cũ đổi mã link không được thành tin mới"


def test_truly_new_article_with_rotating_token_is_fresh_once(page, monkeypatch):
    page.html = _html([("/kh/article?key=5t5nc218484296U0145", LABEL_A), ("/kh/article?key=5xhjc9Ui0q41969L166", LABEL_B),
                       ("/kh/article?key=G785c5262x4270Y41w7", LABEL_C)])
    bot.fetch_page(PAGE)

    t1 = time.time() + 3600
    monkeypatch.setattr(bot.time, "time", lambda: t1)
    new_label = "Thong bao hoan toan moi ve chinh sach thue nam hai nghin hai muoi bay"
    page.html = _html([("/kh/article?key=AAAA1111bbbb2222", new_label), ("/kh/article?key=n74Cxw22704298072x1", LABEL_A),
                       ("/kh/article?key=bdesx5924Y419612x42", LABEL_B), ("/kh/article?key=HXAUR1iix442707389L", LABEL_C)])
    got = _ts_by_label(bot.fetch_page(PAGE))
    assert got[new_label] == int(t1)               # bài thật sự mới: tính là mới
    assert got[LABEL_A] < t1 - 86400               # bài cũ đổi mã: vẫn cũ

    t2 = t1 + 2 * 86400
    monkeypatch.setattr(bot.time, "time", lambda: t2)
    page.html = _html([("/kh/article?key=ZZZZ9999yyyy8888", new_label), ("/kh/article?key=Q1w2E3r4T5y6U7", LABEL_A),
                       ("/kh/article?key=Q1w2E3r4T5y6U8", LABEL_B), ("/kh/article?key=Q1w2E3r4T5y6U9", LABEL_C)])
    again = _ts_by_label(bot.fetch_page(PAGE))
    assert again[new_label] == int(t1), "bài mới chỉ được tính mới một lần, mã đổi sau đó không làm nó mới lại"


def test_existing_page_memory_is_migrated_without_flooding_old_articles(page):
    now = time.time()
    legacy = "https://www.example.gov.kh/kh/article?key=5t5nc218484296U0145"
    bot.STATE["pg"][PAGE] = {legacy: now - 86400}   # trạng thái cũ: đã theo dõi trang nhưng chưa có khóa ổn định
    page.html = _html([("/kh/article?key=5t5nc218484296U0145", LABEL_A), ("/kh/article?key=5xhjc9Ui0q41969L166", LABEL_B),
                       ("/kh/article?key=G785c5262x4270Y41w7", LABEL_C)])
    got = _ts_by_label(bot.fetch_page(PAGE))
    assert got[LABEL_A] == int(now - 86400)                              # link đã thấy: giữ giờ cũ
    assert got[LABEL_B] <= now - 2 * 86400 and got[LABEL_C] <= now - 2 * 86400   # mã đổi lần đầu sau khi triển khai: không đổ tin


def test_ordinary_links_behave_as_before(page, monkeypatch):
    page.html = _html([("/news/101", LABEL_A), ("/news/102", LABEL_B), ("/news/103", LABEL_C)])
    first = _ts_by_label(bot.fetch_page(PAGE))
    assert all(ts <= time.time() - 2 * 86400 for ts in first.values())

    t1 = time.time() + 3600
    monkeypatch.setattr(bot.time, "time", lambda: t1)
    page.html = _html([("/news/104", "Bai moi hoan toan khong lien quan toi ba bai kia"), ("/news/101", LABEL_A),
                       ("/news/102", LABEL_B), ("/news/103", LABEL_C)])
    got = _ts_by_label(bot.fetch_page(PAGE))
    assert got["Bai moi hoan toan khong lien quan toi ba bai kia"] == int(t1)
    assert got[LABEL_A] == first[LABEL_A]
    assert bot.STATE["pg_sig"][PAGE] == {}   # link thường không tạo khóa ổn định


# ---------------------------------------------------------------- prune_state
def test_prune_state_keeps_recent_signatures_and_drops_stale_or_vietnamese(monkeypatch):
    now = time.time()
    day = 86400
    monkeypatch.setitem(bot.STATE, "pg_sig", {
        PAGE: {"fresh": [now - 40 * day, now - day], "stale": [now - 60 * day, now - 31 * day], "bad": "x"},
        "https://baomoi.vn/": {"x": [now, now]},
    })
    bot.prune_state()
    assert set(bot.STATE["pg_sig"]) == {PAGE}
    assert set(bot.STATE["pg_sig"][PAGE]) == {"fresh"}
