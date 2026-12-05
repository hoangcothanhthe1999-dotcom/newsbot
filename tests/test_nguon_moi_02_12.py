"""Nguồn mới 02/12: en.kampucheathmey.com (báo Anh ngữ của Kampuchea Thmey) đọc trực tiếp, không chỉ qua truy vấn Google News."""
import sources


def test_en_kampucheathmey_la_nguon_truc_tiep_cua_chu_de_campuchia():
    feeds = sources.TOPICS["campuchia"]["feeds"]
    assert "src:https://en.kampucheathmey.com/" in feeds
    assert "src:https://www.kampucheathmey.com/" in feeds   # bản Khmer vẫn giữ


def test_khong_trung_nguon_truc_tiep():
    for t in sources.TOPICS.values():
        feeds = t.get("feeds", [])
        assert len(feeds) == len(set(feeds))


def test_en_kampucheathmey_la_bao_chinh_thong_tang_2():
    assert any("en.kampucheathmey.com".endswith(d) for d in sources.MAINSTREAM_KH)
