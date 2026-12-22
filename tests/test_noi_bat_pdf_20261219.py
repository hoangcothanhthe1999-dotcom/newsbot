"""19/12 Boss: không cần đọc nội dung PDF, chỉ cần nhận ra bài kèm PDF và gửi nổi bật (nhãn 📄);
nguồn chính thức kèm PDF không bị AI loại vì chú thích ngắn; lọc tin cũ theo ngày vẫn giữ nguyên."""
from datetime import datetime
from types import SimpleNamespace

import pytest

import bot
import filter_rules as fr
import web_reader

NOW = datetime(2026, 12, 19, 9, 0, tzinfo=bot.VN_TZ).timestamp()


@pytest.mark.parametrize("it,expected", [
    ({"pdf": True}, True),
    ({"link": "https://mod.gov.kh/wp-content/uploads/2026/12/1-2.pdf"}, True),
    ({"link": "https://e.com/a", "desc": "Xem toàn văn: https://mef.gov.kh/files/report.PDF?v=2 ."}, True),
    ({"link": "https://e.com/pdf-guide", "desc": "pdf là định dạng tài liệu"}, False),
])
def test_has_pdf_attachment(it, expected):
    assert fr.has_pdf_attachment(it) is expected


def test_pdf_does_not_bypass_filters():
    # 19/12 Boss: chỉ làm nổi bật tin đã được gửi; bài kèm PDF vẫn qua luật rác và AI như mọi tin.
    statement = {"title": "សេចក្តីប្រកាសព័ត៌មាន ស្តីពីការពង្រឹងសន្តិសុខព្រំដែន", "desc": "", "official": True,
                 "pdf": True, "link": "https://t.me/modgovkhm/1", "domain": "t.me", "source": "Bộ Quốc phòng"}
    assert bot.pre_decide(bot.CAMBO_TAG, dict(statement)) is not True
    gift = dict(statement, title="ឯកឧត្តម នាំយកអំណោយជូនកងកម្លាំង")
    assert bot.pre_decide(bot.CAMBO_TAG, gift) is False


def test_pdf_label_in_message():
    it = {"id": "p1", "title": "Báo cáo", "title_vi": "Bộ Kinh tế công bố báo cáo ngân sách", "pdf": True,
          "link": "https://t.me/mefcambodia/9", "source": "Bộ Kinh tế", "ts": NOW, "official": True}
    assert "📄 Kèm PDF" in bot.fmt_item(it, set(), False)


def test_telegram_web_reader_keeps_pdf_without_caption(monkeypatch):
    html = ('<div class="tgme_widget_message_wrap"><div class="tgme_widget_message" data-post="mefcambodia/77">'
            '<div class="tgme_widget_message_document_wrap"><div class="tgme_widget_message_document_title" dir="auto">'
            'Budget_Report_2027.pdf</div></div>'
            '<time datetime="2026-12-19T08:00:00+07:00" class="time">08:00</time></div></div>')
    monkeypatch.setattr(web_reader.requests, "get",
                        lambda *a, **k: SimpleNamespace(status_code=200, text=html, headers={}, raise_for_status=lambda: None))
    msgs = web_reader.fetch("mefcambodia", 5)
    assert msgs and msgs[0]["pdf"] is True and msgs[0]["text"] == "Budget_Report_2027.pdf"


@pytest.mark.parametrize("html,page_url,expected", [
    (
        '<div><a href="/sites/default/files/publication/12345/gms-private-sector.pdf">Download PDF</a></div>',
        "https://www.adb.org/publications/private-sector-gms",
        True,
    ),
    (
        '<a href="https://data.adb.org/reports/gms-2026.PDF?v=1">Full report</a>',
        "https://www.adb.org/publications/private-sector-gms",
        True,
    ),
    (
        '<a href="https://ads.example.com/promo.pdf">Ad</a>',
        "https://www.adb.org/publications/private-sector-gms",
        False,
    ),
    (
        '<a href="/legal/privacy-policy.pdf">Privacy</a>',
        "https://www.adb.org/publications/private-sector-gms",
        False,
    ),
    (
        "<p>Xem hướng dẫn định dạng file.pdf trong mục trợ giúp</p>",
        "https://www.adb.org/publications/private-sector-gms",
        False,
    ),
])
def test_html_has_pdf_link(html, page_url, expected):
    assert fr.html_has_pdf_link(html, page_url) is expected


def test_fetch_text_marks_item_pdf_when_html_contains_pdf_link(monkeypatch):
    html = (
        "<html><body><article>"
        + "Private sector participation in the Greater Mekong Subregion expands regional trade and growth. " * 3
        + '<a href="/sites/default/files/publication/999/gms-report.pdf">Download PDF</a>'
        "</article></body></html>"
    )
    resp = SimpleNamespace(
        status_code=200,
        headers={"Content-Type": "text/html; charset=utf-8"},
        text=html,
        content=html.encode("utf-8"),
        url="https://www.adb.org/publications/gms-report",
        encoding="utf-8",
    )
    monkeypatch.setattr(bot, "FETCH_FULLTEXT", 1)
    monkeypatch.setattr(bot, "_article_block", {})
    monkeypatch.setattr(bot, "_robots", {"www.adb.org": (True, 9999999999.0)})
    monkeypatch.setattr(bot, "robots_allows", lambda u: True)
    monkeypatch.setattr(bot, "robots_get", lambda *a, **k: resp)
    monkeypatch.setattr(bot, "_read_capped", lambda *a, **k: None)
    it = {
        "id": "adb-1",
        "title": "Private Sector Participation in GMS",
        "link": "https://www.adb.org/publications/gms-report",
        "real_link": "https://www.adb.org/publications/gms-report",
    }
    text = bot.fetch_text(it)
    assert text
    assert it.get("pdf") is True
    assert fr.has_pdf_attachment(it) is True
