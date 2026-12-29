"""Hồi quy: link trang cơ quan có mã xoay vòng (?key=<ngẫu nhiên>, ?<md5>=<số bài>) bị coi là tin mới
mỗi lần mã đổi, nên thông báo cũ được gửi lại sau khi bộ nhớ tiêu đề 48 giờ hết hạn. Test offline, không gọi mạng."""
import time

import pytest

import bot

PAGE = "https://www.tax.gov.kh/"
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
        self.url = PAGE

    def get(self, *_a, **_k):
        response = _Resp(self.html)
        response.url = self.url
        return response


def tok(n):
    """Mã xoay vòng giả cùng dạng tax.gov.kh ?key= (19 ký tự chữ-số trộn, đôi khi có @)."""
    base = "5t5nc218484296U0145"
    return f"{n:03d}" + base[3:-1] + ("@" if n % 7 == 0 else "x")


def _html(pairs):
    return "<html><title>Trang thu nghiem</title><body>" + "".join(
        f'<a href="{href}">{label}</a>' for href, label in pairs) + "</body></html>"


@pytest.fixture
def page(monkeypatch):
    http = _Http()
    monkeypatch.setattr(bot, "HTTP", http)
    monkeypatch.setattr(bot, "public_url_ok", lambda _u: True)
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


def test_signature_ignores_tracking_params_alongside_rotating_token():
    first = bot.page_link_signature(
        "https://acu.gov.kh/index.php?02e74f10e0327ad868d138f2b4fdd6f0=2186&utm_source=facebook",
        LABEL_A,
    )
    second = bot.page_link_signature(
        "https://acu.gov.kh/index.php?utm_source=telegram&34173cb38f07f89ddbebc2ac9128303f=2186",
        LABEL_A,
    )
    assert first is not None
    assert first == second


@pytest.mark.parametrize("link", [
    "https://www.khmertimeskh.com/502063469/cambodia-maintains-2029-ldc-graduation-target/",
    "https://example.gov.kh/news?id=2186",
    "https://example.gov.kh/news?page=2&lang=kh",
    "https://example.gov.kh/news?utm_source=newsletter",
    "https://example.gov.kh/news?slug=cambodia-economy-2026",
    "https://example.gov.kh/news?id=507f1f77bcf86cd799439011",                  # ObjectId/hash thuần hex: mã bài ổn định
    "https://example.gov.kh/news?uuid=550e8400-e29b-41d4-a716-446655440000",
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
    page.html = _html([(f"/kh/article?key={tok(1)}", LABEL_A), (f"/kh/article?key={tok(2)}", LABEL_B),
                       (f"/kh/article?key={tok(3)}", LABEL_C)])
    bot.fetch_page(PAGE)

    t1 = time.time() + 3600
    monkeypatch.setattr(bot.time, "time", lambda: t1)
    new_label = "Thong bao hoan toan moi ve chinh sach thue nam hai nghin hai muoi bay"
    page.html = _html([(f"/kh/article?key={tok(7)}", new_label), (f"/kh/article?key={tok(4)}", LABEL_A),
                       (f"/kh/article?key={tok(5)}", LABEL_B), (f"/kh/article?key={tok(6)}", LABEL_C)])
    got = _ts_by_label(bot.fetch_page(PAGE))
    assert got[new_label] == int(t1)               # bài thật sự mới: tính là mới
    assert got[LABEL_A] < t1 - 86400               # bài cũ đổi mã: vẫn cũ

    t2 = t1 + 2 * 86400
    monkeypatch.setattr(bot.time, "time", lambda: t2)
    page.html = _html([(f"/kh/article?key={tok(11)}", new_label), (f"/kh/article?key={tok(8)}", LABEL_A),
                       (f"/kh/article?key={tok(9)}", LABEL_B), (f"/kh/article?key={tok(10)}", LABEL_C)])
    again = _ts_by_label(bot.fetch_page(PAGE))
    assert again[new_label] == int(t1), "bài mới chỉ được tính mới một lần, mã đổi sau đó không làm nó mới lại"


def test_existing_page_memory_is_migrated_without_flooding_old_articles(page):
    now = time.time()
    legacy = f"https://www.tax.gov.kh/kh/article?key={tok(1)}"
    bot.STATE["pg"][PAGE] = {legacy: now - 86400}   # trạng thái cũ: đã theo dõi trang nhưng chưa có khóa ổn định
    page.html = _html([(f"/kh/article?key={tok(1)}", LABEL_A), (f"/kh/article?key={tok(2)}", LABEL_B),
                       (f"/kh/article?key={tok(3)}", LABEL_C)])
    got = _ts_by_label(bot.fetch_page(PAGE))
    assert got[LABEL_A] == int(now - 86400)                              # link đã thấy: giữ giờ cũ
    assert got[LABEL_B] <= now - 2 * 86400 and got[LABEL_C] <= now - 2 * 86400   # mã đổi lần đầu sau khi triển khai: không đổ tin


def test_title_change_on_rotating_link_is_a_new_candidate(page, monkeypatch):
    page.html = _html([
        (f"/kh/article?key={tok(1)}", LABEL_A),
        (f"/kh/article?key={tok(10)}", "Filler article one"),
        (f"/kh/article?key={tok(11)}", "Filler article two"),
    ])
    bot.fetch_page(PAGE)

    now = time.time() + 3600
    monkeypatch.setattr(bot.time, "time", lambda: now)
    updated_title = "Thong bao cap nhat noi dung chinh sach thue moi"
    page.html = _html([
        (f"/kh/article?key={tok(2)}", updated_title),
        (f"/kh/article?key={tok(10)}", "Filler article one"),
        (f"/kh/article?key={tok(11)}", "Filler article two"),
    ])

    got = _ts_by_label(bot.fetch_page(PAGE))
    assert got[updated_title] == int(now)


def test_ordinary_links_behave_as_before(page, monkeypatch):
    ordinary_page = "https://www.example.gov.kh/"
    page.url = ordinary_page
    page.html = _html([("/news/101", LABEL_A), ("/news/102", LABEL_B), ("/news/103", LABEL_C)])
    first = _ts_by_label(bot.fetch_page(ordinary_page))
    assert all(ts <= time.time() - 2 * 86400 for ts in first.values())

    t1 = time.time() + 3600
    monkeypatch.setattr(bot.time, "time", lambda: t1)
    page.html = _html([("/news/104", "Bai moi hoan toan khong lien quan toi ba bai kia"), ("/news/101", LABEL_A),
                       ("/news/102", LABEL_B), ("/news/103", LABEL_C)])
    got = _ts_by_label(bot.fetch_page(ordinary_page))
    assert got["Bai moi hoan toan khong lien quan toi ba bai kia"] == int(t1)
    assert got[LABEL_A] == first[LABEL_A]
    assert bot.STATE["pg_sig"][ordinary_page] == {}   # link thường không tạo khóa ổn định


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


def test_signature_keeps_encoded_query_delimiters_unambiguous():
    first = "https://www.tax.gov.kh/kh/article?key=5t5nc218484296U0145&meta=x%26y%3Dz"
    second = "https://www.tax.gov.kh/kh/article?key=n74Cxw22704298072x1&meta=x&y=z"
    assert bot.page_link_signature(first, LABEL_A) != bot.page_link_signature(second, LABEL_A)


def test_random_looking_stable_ids_on_other_domains_are_not_collapsed():
    first = "https://news.example.com/article?id=Abc123def456ghi789"
    second = "https://news.example.com/article?id=Zyx987uvw654rst321"
    title = "Same headline"
    assert bot.page_link_signature(first, title) is None
    assert bot.page_link_signature(second, title) is None


def test_random_looking_key_on_unverified_domain_is_not_treated_as_rotating():
    link = "https://other.gov.kh/article?key=5t5nc218484296U0145"
    assert bot.page_link_signature(link, LABEL_A) is None


def test_rotating_token_detection_does_not_match_lookalike_host():
    link = "https://tax.gov.kh.attacker.example/article?key=5t5nc218484296U0145"
    assert bot.page_link_signature(link, LABEL_A) is None


def test_signature_recognises_tokens_with_at_sign():
    assert bot.page_link_signature("https://www.tax.gov.kh/kh/article?key=CP@Adnj029431370340", LABEL_A) is not None
    assert bot.page_link_signature("https://www.tax.gov.kh/kh/article?key=Y1R9R5553543043142Y", LABEL_A) is not None


def test_signature_recognises_tax_rotating_hex_only_keys():
    # Real rotating tax.gov.kh keys that randomly contained only hex letters + digits.
    hex_upper = "https://www.tax.gov.kh/kh/article?key=5334A75271434587478"
    hex_lower = "https://www.tax.gov.kh/kh/article?key=af5c523391433644726"
    mixed = "https://www.tax.gov.kh/kh/article?key=5t5nc218484296U0145"
    sig_upper = bot.page_link_signature(hex_upper, LABEL_A)
    sig_lower = bot.page_link_signature(hex_lower, LABEL_A)
    sig_mixed = bot.page_link_signature(mixed, LABEL_A)
    assert sig_upper is not None
    assert sig_lower is not None
    assert sig_upper == sig_lower == sig_mixed
    assert sig_upper != bot.page_link_signature(hex_upper, LABEL_B)
    # Short numeric IDs on tax.gov.kh stay untouched, and hex ObjectIds on other hosts stay None.
    assert bot.page_link_signature("https://www.tax.gov.kh/kh/article?key=2186", LABEL_A) is None
    assert bot.page_link_signature("https://example.gov.kh/news?id=507f1f77bcf86cd799439011", LABEL_A) is None


def test_signature_recognises_tax_rotating_digit_only_keys():
    # Mã 19 ký tự có khi bốc trúng toàn chữ số (khoảng 1/18.000 mã, trang có hơn 40 link mỗi lần đọc).
    digits = bot.page_link_signature("https://www.tax.gov.kh/kh/article?key=5334075271434587478", LABEL_A)
    assert digits is not None
    assert digits == bot.page_link_signature("https://www.tax.gov.kh/kh/article?key=5t5nc218484296U0145", LABEL_A)
    assert bot.page_link_signature("https://example.gov.kh/news?key=5334075271434587478", LABEL_A) is None


def test_tax_hex_rotating_key_keeps_old_article_old_and_new_article_fresh_once(page, monkeypatch):
    t0 = time.time()
    monkeypatch.setattr(bot.time, "time", lambda: t0)
    page.html = _html([
        ("/kh/article?key=af5c523391433644726", LABEL_A),
        ("/kh/article?key=5t5nc218484296U0145", LABEL_B),
        ("/kh/article?key=5xhjc9Ui0q41969L166", LABEL_C),
    ])
    first = _ts_by_label(bot.fetch_page(PAGE))
    assert first[LABEL_A] <= t0 - 2 * 86400

    # 5 days later the same old article reappears with another hex-only rotating key, alongside a genuinely new title.
    t1 = t0 + 5 * 86400
    monkeypatch.setattr(bot.time, "time", lambda: t1)
    new_label = "Thong bao moi ve du thao hiep dinh tranh danh thue hai lan"
    page.html = _html([
        ("/kh/article?key=5334A75271434587478", LABEL_A),
        ("/kh/article?key=1234ABCD56789012345", new_label),
        ("/kh/article?key=n74Cxw22704298072x1", LABEL_B),
        ("/kh/article?key=bdesx5924Y419612x42", LABEL_C),
    ])
    second = _ts_by_label(bot.fetch_page(PAGE))
    assert second[LABEL_A] == first[LABEL_A]
    assert second[new_label] == int(t1)

    t2 = t1 + 3 * 86400
    monkeypatch.setattr(bot.time, "time", lambda: t2)
    page.html = _html([
        ("/kh/article?key=abcdef0123456789012", new_label),
        ("/kh/article?key=9876543210ABCDEF123", LABEL_A),
        ("/kh/article?key=HXAUR1iix442707389L", LABEL_B),
    ])
    third = _ts_by_label(bot.fetch_page(PAGE))
    assert third[new_label] == int(t1)
    assert third[LABEL_A] == first[LABEL_A]


# ---------------------------------------------------------------- trang đầy 800 mục (lỗi do soát độc lập phát hiện)
def _rotating_page(page, labels, run_no):
    page.html = _html([(f"/kh/article?key={tok(run_no * 100 + i)}", label) for i, label in enumerate(labels)])
    return _ts_by_label(bot.fetch_page(PAGE))


def test_old_articles_stay_old_when_seen_is_full_and_tokens_change_every_load(page, monkeypatch):
    labels = [f"Thong bao so {i:02d} cua co quan thue ve bieu mau hoa don" for i in range(25)]
    t0 = time.time()
    monkeypatch.setattr(bot.time, "time", lambda: t0)
    first = _rotating_page(page, labels, 0)
    assert all(ts <= t0 - 2 * 86400 for ts in first.values())
    fresh_label = "Thong bao hoan toan moi xuat hien sau khi da theo doi trang nhieu gio"
    for run_no in range(1, 60):   # >32 lần đọc: `seen` đầy 800 mục và liên tục bị cắt
        now = t0 + run_no * 300
        monkeypatch.setattr(bot.time, "time", lambda now=now: now)
        got = _rotating_page(page, labels + ([fresh_label] if run_no >= 40 else []), run_no)
        for label in labels:
            assert got[label] <= t0 - 2 * 86400, f"lần {run_no}: bài cũ '{label}' thành tin mới"
        if run_no >= 40:
            assert got[fresh_label] == int(t0 + 40 * 300), f"lần {run_no}: bài mới phải giữ giờ thấy lần đầu"
    assert len(bot.STATE["pg"][PAGE]) <= 800


def test_first_run_after_deploy_with_full_seen_does_not_flood(page, monkeypatch):
    t0 = time.time()
    monkeypatch.setattr(bot.time, "time", lambda: t0)
    bot.STATE["pg"][PAGE] = {f"https://www.tax.gov.kh/kh/article?key={tok(900 + i)}": t0 - 3600 - i for i in range(800)}
    labels = [f"Thong bao dang hien thi so {i:02d} cua co quan thue" for i in range(25)]
    got = _rotating_page(page, labels, 5)
    assert all(ts <= t0 - 2 * 86400 for ts in got.values()), "triển khai lên trạng thái đã đầy không được đổ tin cũ"


def test_full_legacy_memory_migrates_mixed_links_without_flooding(page, monkeypatch):
    t0 = time.time()
    monkeypatch.setattr(bot.time, "time", lambda: t0)
    acu_page = "https://acu.gov.kh/"
    page.url = acu_page
    legacy = {
        f"https://acu.gov.kh/?{900 + i:032x}={900 + i}": t0 - 86400 - i
        for i in range(790)
    }
    legacy.update({f"https://acu.gov.kh/news/{i}": t0 - 2 * 86400 - i for i in range(10)})
    bot.STATE["pg"][acu_page] = legacy

    new_ordinary = "Bai thuong moi tren trang co quan thue"
    page.html = _html([
        (f"/?{900:032x}=900", LABEL_A),
        (f"/?{9000:032x}=9000", LABEL_B),
        ("/news/0", LABEL_C),
        ("/news/new", new_ordinary),
    ])
    first = _ts_by_label(bot.fetch_page(acu_page))
    assert first[LABEL_A] == int(t0 - 86400)
    assert first[LABEL_B] <= t0 - 2 * 86400  # conservative one-time migration avoids flooding
    assert first[LABEL_C] == int(t0 - 2 * 86400)
    assert first[new_ordinary] == int(t0)

    t1 = t0 + 3600
    monkeypatch.setattr(bot.time, "time", lambda: t1)
    new_rotating = "Thong bao xoay ma moi sau khi da migrate"
    page.html = _html([
        (f"/?{9001:032x}=900", LABEL_A),
        (f"/?{9002:032x}=9000", LABEL_B),
        ("/news/0", LABEL_C),
        (f"/?{9003:032x}=9999", new_rotating),
    ])
    second = _ts_by_label(bot.fetch_page(acu_page))
    assert second[LABEL_A] == int(t0 - 86400)
    assert second[LABEL_B] <= t0 - 2 * 86400
    assert second[new_rotating] == int(t1)


def test_first_token_link_on_page_with_ordinary_links_is_genuinely_new(page, monkeypatch):
    t0 = time.time()
    monkeypatch.setattr(bot.time, "time", lambda: t0)
    bot.STATE["pg"][PAGE] = {f"https://www.tax.gov.kh/kh/article?id={i}": t0 - 86400 for i in range(5)}   # chưa từng có link mã xoay vòng
    page.html = _html([(f"/kh/article?key={tok(3)}", LABEL_A), (f"/kh/article?key={tok(4)}", LABEL_B),
                       (f"/kh/article?key={tok(5)}", LABEL_C)])
    got = _ts_by_label(bot.fetch_page(PAGE))
    assert got[LABEL_C] == int(t0)   # bài thật sự mới (lần đầu có mã) vẫn được báo
