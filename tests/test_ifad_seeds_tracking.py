"""Kiểm thử cấu hình theo dõi báo cáo IFAD và dự án SEEDS tại Campuchia.

Kiểm chứng thực tế ngày 31/12/2026:
- ifad.org: robots.txt cho phép nhưng HTTP 403 khi đọc trực tiếp -> dùng truy vấn Google News `site:ifad.org`
  và ghi nhận tên miền chính thức / tổ chức quốc tế.
- aspirekh.org, cambodhrra.org, growasia.org: robots.txt cho phép và có RSS thật -> đưa vào `filtered_feeds`
  để chỉ lấy bài liên quan Campuchia (tránh nhiễu từ các nước ASEAN khác).
"""

import filter_rules
import sources


def test_ifad_domain_registered_as_official_without_direct_403_site():
    assert "ifad.org" in sources.OFFICIAL_DOMAINS
    assert "ifad.org" in sources.FOREIGN_OFFICIAL_DOMAINS
    official_urls = [row["url"] for row in sources.OFFICIAL_SITES]
    assert not any("ifad.org" in url for url in official_urls)


def test_cambodia_topic_has_ifad_seeds_rss_and_gnews_coverage():
    filtered = sources.TOPICS["campuchia"]["filtered_feeds"]
    assert "https://aspirekh.org/feed/" in filtered
    assert "https://cambodhrra.org/feed/" in filtered
    assert "https://www.growasia.org/blog-feed.xml" in filtered

    gnews_en = sources.TOPICS["campuchia"]["gnews_en"]
    assert any("site:ifad.org" in q for q in gnews_en)
    assert any("IFAD" in q and "SEEDS" in q for q in gnews_en)


def test_ifad_origin_and_protected_signal_for_cambodia_report():
    cambodia_report = {
        "title": "IFAD hands over SEEDS project completion report to Cambodia",
        "desc": "Smallholder Economic Empowerment through Digital Solutions trained 5,037 farmers in Cambodia.",
        "source": "IFAD",
        "domain": "ifad.org",
        "link": "https://www.ifad.org/en/w/publications/seeds-cambodia-completion-report",
    }
    assert filter_rules._source_country_context(cambodia_report) == "Tổ chức quốc tế / khu vực"
    assert filter_rules.has_protected_news_signal(cambodia_report) is True
    assert filter_rules.is_protected_timely_report(cambodia_report) is True


def test_ifad_protected_signal_excludes_unrelated_other_country_report():
    other_country_report = {
        "title": "IFAD releases project completion report for rural farmers in Indonesia",
        "desc": "Digital farming training in East Java.",
        "source": "IFAD",
        "domain": "ifad.org",
        "link": "https://www.ifad.org/en/w/publications/indonesia-report",
    }
    assert filter_rules.has_protected_news_signal(other_country_report) is False
    assert filter_rules.is_protected_timely_report(other_country_report) is False
