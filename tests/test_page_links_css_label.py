"""21/12: trang SSCA (civilaviation.gov.kh, dựng bằng Mantine) có <style> trong thẻ a; bản tin sáng hiện mã CSS làm tiêu đề."""
import bot

BASE = "https://civilaviation.gov.kh/"
STYLE = "<style>.__m__-_R_1m{font-size:calc(0.8125rem * var(--mantine-scale));}</style>"


def test_style_block_removed_from_label():
    html = f'<a href="/en/news/ssca-signs-air-services-agreement-with-laos">{STYLE}SSCA signs air services agreement with Laos</a>'
    assert bot._page_links(html, BASE) == {
        "https://civilaviation.gov.kh/en/news/ssca-signs-air-services-agreement-with-laos":
            "SSCA signs air services agreement with Laos"}


def test_category_listing_link_skipped():
    href = "/en/industry/search-and-rescue?article_category_title=x&amp;article_type=search_and_rescue&amp;article_category_id=ba3f"
    html = f'<a href="{href}">{STYLE}Search and Rescue operations</a>'
    assert bot._page_links(html, BASE) == {}


def test_label_with_css_left_is_skipped():
    html = '<a href="/en/news/item-one">.x{font-size:calc(1rem * var(--mantine-scale));} Legislation page</a>'
    assert bot._page_links(html, BASE) == {}
