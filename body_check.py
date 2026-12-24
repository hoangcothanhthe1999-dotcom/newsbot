"""Thân bài đọc được có đúng là của tiêu đề không (thuần, không mạng).

19/12: ba tin Fresh News bị gắn tóm tắt của bài đứng đầu trang (Lễ hội Biển) vì bộ tách nội dung lấy nhầm khối.
"""
import re
import unicodedata

DOMAINS = ("freshnews.com.kh", "freshnewsasia.com")
MIN_SHARE = 0.12      # tỷ lệ cụm 5 ký tự của tiêu đề có trong thân bài; hai bài khác nhau thường < 0,1


def _squash(value):
    return re.sub(r"[\s\u200b-\u200d\ufeff]+", "", unicodedata.normalize("NFKC", str(value or "")).casefold())


def matches_title(title, text):
    """False khi thân bài gần như không chứa chữ nào của tiêu đề: nhiều khả năng là nội dung bài khác."""
    t, body = _squash(title), _squash(text)
    grams = {t[i:i + 5] for i in range(len(t) - 4)}
    if len(grams) < 20 or not body:
        return True      # tiêu đề quá ngắn: không đủ căn cứ
    return sum(g in body for g in grams) / len(grams) >= MIN_SHARE
