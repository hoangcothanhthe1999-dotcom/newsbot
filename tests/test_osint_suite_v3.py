from __future__ import annotations

import io
from datetime import UTC, datetime

import forward_calendar
import narrative_diff
import pdf_intelligence
import silence_monitor
from intelligence_db import IntelligenceDB


def _make_sample_pdf_bytes(text: str = "Cambodia Statement at 23MSP Geneva") -> bytes:
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    page = writer.add_blank_page(width=400, height=200)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)}),
    })
    stream = DecodedStreamObject()
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream.set_data(f"BT /F1 12 Tf 10 100 Td ({escaped}) Tj ET".encode())
    page[NameObject("/Contents")] = writer._add_object(stream)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_pdf_intelligence_extracts_and_enriches_items():
    pdf_bytes = _make_sample_pdf_bytes("Cambodia 23MSP official statement on mine clearance")
    parsed = pdf_intelligence.extract_pdf_text(pdf_bytes)
    assert parsed["page_count"] == 1
    assert parsed["pages_extracted"] == 1
    assert "Cambodia 23MSP" in parsed["text"]

    items = [
        {
            "id": "pdf-1",
            "title": "Cambodia Statement",
            "link": "https://www.apminebanconvention.org/en/23msp/statement.pdf",
            "desc": "[AP_MINE_BAN] Primary source update",
        },
        {
            "id": "pdf-blocked",
            "title": "Blocked PDF",
            "link": "https://blocked.example/doc.pdf",
            "desc": "[TEST]",
        },
    ]
    count = pdf_intelligence.enrich_pdf_items(
        items,
        fetch_bytes=lambda _u: pdf_bytes,
        robots_check=lambda u: "blocked.example" not in u,
        public_check=lambda _u: True,
        max_items=5,
    )
    assert count == 1
    assert "Cambodia 23MSP" in items[0]["full_text"]
    assert items[0]["pdf_page_count"] == 1
    assert "full_text" not in items[1]


def test_forward_calendar_lookahead_combines_watchlist_and_recurring():
    now_dt = datetime(2026, 12, 10, 8, 0, tzinfo=UTC)
    now_ts = now_dt.timestamp()
    state = {
        "dynamic_watchlist": {
            "https://www.un.org/depts/los/index.htm": {
                "url": "https://www.un.org/depts/los/index.htm",
                "institution_id": "UNCLOS_DOALOS",
                "reason_title": "UNCLOS Conciliation Session",
                "event_start_ts": datetime(2026, 12, 14, 0, 0, tzinfo=UTC).timestamp(),
                "event_end_ts": datetime(2026, 12, 16, 23, 59, tzinfo=UTC).timestamp(),
            }
        }
    }
    entries = forward_calendar.build_forward_lookahead(state, now=now_ts, horizon_days=7)
    inst_ids = {e["institution_id"] for e in entries}
    assert "UNCLOS_DOALOS" in inst_ids
    assert "KH_GDCE" in inst_ids
    text = forward_calendar.format_lookahead_text(entries, horizon_days=7)
    assert "UNCLOS Conciliation Session" in text


def test_silence_monitor_flags_only_stale_strategic_sources():
    now = 1_700_000_000.0
    health = {
        "src:https://mef.gov.kh/": {"last_ok": now - 72 * 3600, "last_status": "err", "err_streak": 5, "err": "HTTP 503"},
        "src:https://www.nbc.gov.kh/": {"last_ok": now - 2 * 3600, "last_status": "ok", "err_streak": 0},
        "src:https://random-blog.example/": {"last_ok": now - 90 * 3600, "last_status": "err", "err_streak": 4},
    }
    alerts = silence_monitor.detect_silent_sources(health, now=now, min_silence_hours=48.0)
    assert len(alerts) == 1
    assert alerts[0]["source_key"] == "src:https://mef.gov.kh/"
    assert alerts[0]["silent_hours"] == 72.0
    report = silence_monitor.format_silence_report(alerts)
    assert "mef.gov.kh" in report


def test_narrative_diff_groups_cambodia_thailand_and_international(tmp_path):
    now = 1_700_000_000.0
    with IntelligenceDB(tmp_path / "intel.db") as idb:
        idb.upsert_source(source_id="src:akp.gov.kh", source_name="AKP", domain="akp.gov.kh", source_type="official")
        idb.upsert_source(source_id="src:nationthailand.com", source_name="The Nation", domain="nationthailand.com", source_type="press")
        idb.upsert_source(source_id="src:apminebanconvention.org", source_name="AP Mine Ban", domain="apminebanconvention.org", source_type="official")

        idb.ingest_article(
            {
                "id": "a-kh",
                "link": "https://akp.gov.kh/kh/post/detail/389534",
                "title": "Cambodia defends sovereignty at Geneva mine ban meeting",
                "desc": "Border and landmine dispute at 23MSP.",
                "source": "AKP",
                "domain": "akp.gov.kh",
                "ts": now - 3600,
            },
            source_type="official",
            now=now - 3600,
        )
        idb.ingest_article(
            {
                "id": "a-th",
                "link": "https://www.nationthailand.com/news/general/40074605",
                "title": "Thai military reports border mines and urges joint clearance",
                "desc": "Landmine allegations along border.",
                "source": "The Nation",
                "domain": "nationthailand.com",
                "ts": now - 1800,
            },
            source_type="press",
            now=now - 1800,
        )
        idb.ingest_article(
            {
                "id": "a-intl",
                "link": "https://www.apminebanconvention.org/en/23msp/report.pdf",
                "title": "23MSP Final Report on border mine compliance",
                "desc": "Official Geneva meeting record.",
                "source": "AP Mine Ban",
                "domain": "apminebanconvention.org",
                "ts": now - 900,
            },
            source_type="official",
            now=now - 900,
        )

        diff = narrative_diff.build_cross_side_diff(idb, query="mine", days=14, now=now)
        assert diff["has_cross_side"] is True
        assert set(diff["active_sides"]) == {"cambodia", "thailand", "international"}
        summary = narrative_diff.format_narrative_diff(diff)
        assert "Phía Campuchia" in summary
        assert "Phía Thái Lan" in summary
        assert "Nguồn quốc tế" in summary
