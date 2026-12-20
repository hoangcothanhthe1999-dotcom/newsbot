"""20/12/2026: nguồn hỏng kéo dài (WAF, robots 403, timeout, trang JS 0 bài) được gỡ và thay bằng
kênh Telegram do chính website của họ dẫn tới, hoặc truy vấn Google News theo tên miền."""
import source_intelligence as si
from sources import (
    DEFAULT_CHANNELS,
    LANG_SOURCES,
    OFFICIAL_SITES,
    PROBATION_URLS,
    TOPICS,
)

REMOVED = {
    "https://www.senate.gov.kh/", "https://ccc.gov.kh/", "https://mlmupc.gov.kh/", "https://misti.gov.kh/",
    "https://www.cmaa.gov.kh/en", "https://akp.gov.kh/post/category/9", "https://www.mod.go.th/",
    "https://www.customs.go.th/", "https://www.customs.go.th/th/what-s-new", "https://www.thaigov.go.th/",
    "https://pm.gc.ca/en/news.rss", "https://kohsantepheapdaily.com.kh/", "https://news.sabay.com.kh/",
}


def _all_source_urls():
    urls = {x["url"] for x in OFFICIAL_SITES}
    urls |= {x["url"] for rows in LANG_SOURCES.values() for x in rows}
    urls |= {f[4:] for t in TOPICS.values() for f in t.get("feeds", []) if f.startswith("src:")}
    return urls | set(PROBATION_URLS)


def test_nguon_hong_da_go():
    assert not (REMOVED & _all_source_urls())


def test_kenh_telegram_thay_the_co_mat():
    chans = {c["u"].lower(): c for c in DEFAULT_CHANNELS}
    for u in ("sabaydigital", "cmaa_cambodia", "mlmupcofcambodia", "kohsantepheapdaily"):
        assert u in chans
    assert chans["cmaa_cambodia"]["official"] and chans["mlmupcofcambodia"]["official"]
    assert not chans["sabaydigital"]["official"]


def test_google_news_bu_cho_trang_bi_chan():
    en = TOPICS["campuchia"]["gnews_en"]
    th = TOPICS["campuchia"]["gnews_th"]
    assert any("site:senate.gov.kh" in q and "site:ccc.gov.kh" in q and "site:misti.gov.kh" in q for q in en)
    assert any("site:mod.go.th" in q and "site:customs.go.th" in q for q in en)
    assert any("site:mod.go.th" in q and "site:customs.go.th" in q for q in th)
    assert any("site:thaigov.go.th" in q for q in en)
    assert "Cambodia site:pm.gc.ca" in en


def test_khong_con_chuoi_du_phong_cho_nguon_da_go():
    for key in si.FALLBACK_CHAINS:
        assert key[4:] not in REMOVED
