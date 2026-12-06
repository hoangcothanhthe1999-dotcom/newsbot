"""Coverage checks for Yonhap and SCMP query discovery without a source trust allowlist."""
import sources


def _all(key):
    out = []
    for t in sources.TOPICS.values():
        out += t.get(key, [])
    return out


def test_yonhap_va_scmp_co_truy_van_site_rieng():
    en = _all("gnews_en")
    assert "Cambodia site:en.yna.co.kr" in en
    assert "Cambodia site:scmp.com" in en


def test_yonhap_va_scmp_duoc_ghi_nhan_trong_metadata_nguon():
    assert "yna.co.kr" in sources.TRUSTED_DOMAINS
    assert "scmp.com" in sources.TRUSTED_DOMAINS
    assert "Cambodia site:en.yna.co.kr" in _all("gnews_en")
    assert "Cambodia site:scmp.com" in _all("gnews_en")


def test_khong_trung_truy_van():
    for key in ("gnews_en", "gnews_th"):
        for t in sources.TOPICS.values():
            q = t.get(key, [])
            assert len(q) == len(set(q)), key
