"""Boss chốt 27/12: thêm nguồn thông cáo EU, chỉ lấy tin nhắc Campuchia. Tuyên bố của EU ngày 26/12 về ngừng bắn chỉ tới bot
qua Fresh News: truy vấn cũ gộp EU với 5 trang khác nên bài EU mới dễ bị đẩy ra ngoài danh sách kết quả."""
import sources


def test_eeas_co_truy_van_rieng_va_chi_lay_tin_nhac_campuchia():
    queries = [q for t in sources.TOPICS.values() for q in t.get("gnews_en", [])]
    eu_only = [q for q in queries if "site:eeas.europa.eu" in q and " OR " not in q]
    assert eu_only and all("Cambodia" in q for q in eu_only)
    assert "eeas.europa.eu" in sources.OFFICIAL_DOMAINS
