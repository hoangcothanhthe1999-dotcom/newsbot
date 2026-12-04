import sources


def _all_gnews_en():
    out = []
    for t in sources.TOPICS.values():
        out += t.get("gnews_en", [])
    return out


def test_xinhua_english_co_truy_van_google_news_rieng():
    assert "Cambodia site:english.news.cn" in _all_gnews_en()


def test_xinhua_english_khong_trung_truy_van():
    queries = _all_gnews_en()
    assert queries.count("Cambodia site:english.news.cn") == 1


def test_xinhua_english_mien_nam_trong_danh_sach_tin_cay():
    assert "news.cn" in sources.TRUSTED_DOMAINS
