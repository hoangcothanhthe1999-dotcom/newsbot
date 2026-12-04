"""Nguồn mới 03/12 (T8b): bảng thô 16:25 có 2 tin ĐÁNG GỬI bot không thấy (Yonhap, SCMP); cả hai miền đã nằm trong
TRUSTED_DOMAINS nhưng chưa có truy vấn site: riêng (SCMP chỉ nằm trong một truy vấn OR nhiều miền)."""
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


def test_hai_mien_la_nguon_tin_cay():
    assert "yna.co.kr" in sources.TRUSTED_DOMAINS
    assert "scmp.com" in sources.TRUSTED_DOMAINS


def test_khong_trung_truy_van():
    for key in ("gnews_en", "gnews_th"):
        for t in sources.TOPICS.values():
            q = t.get(key, [])
            assert len(q) == len(set(q)), key
