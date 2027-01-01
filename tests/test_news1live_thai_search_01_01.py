"""Hồi quy 01/01/2027: bổ sung site:news1live.com vào truy vấn báo Thái trong gnews_th
để phủ tin phản biện biên giới Campuchia–Thái (ca hàng rào Chanthaburi / 800 rai).
"""
import bot
import sources


def test_news1live_added_to_thai_search_queries_and_not_vietnamese():
    th = sources.TOPICS["campuchia"]["gnews_th"]
    assert any("site:news1live.com" in q for q in th)
    # Vẫn giữ nguyên các báo Thái hiện có cùng nhóm
    assert any("site:mgronline.com" in q and "site:komchadluek.net" in q for q in th)
    # Không phải nguồn tiếng Việt
    assert bot.is_vn("news1live.com") is False


def test_topic_gnews_emits_news1live_search_url():
    urls = bot.topic_gnews("campuchia", intl=True)
    assert any("news1live.com" in u for u in urls)
    # Không thêm news1live vào OFFICIAL_SITES (chỉ đọc qua truy vấn tìm kiếm tin tức)
    assert not any("news1live.com" in s.get("url", "") for s in sources.OFFICIAL_SITES)
