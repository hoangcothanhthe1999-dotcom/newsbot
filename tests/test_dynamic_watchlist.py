from __future__ import annotations

import time

import dynamic_watchlist as dw


def test_extract_watchlist_candidates_matches_unclos_and_ap_mine_ban():
    items = [
        {
            "id": "art-1",
            "title": "Cambodia will attend upcoming UNCLOS conciliation session",
            "desc": "Officials confirmed Cambodia delegation will participate next month.",
            "link": "https://phnompenhpost.com/national/unclos-story",
        },
        {
            "id": "art-2",
            "title": "លទ្ធផលកិច្ចប្រជុំលើកទី២៣ នៃអនុសញ្ញាអូតាវ៉ា (23MSP)",
            "desc": "Minister Ly Thuch briefed on 23MSP.",
            "link": "https://t.me/ministryofinformation/199859",
        },
        {
            "id": "art-3",
            "title": "Local rice harvest increases in Battambang",
            "desc": "Farmers report good weather.",
            "link": "https://akp.gov.kh/kh/post/detail/1",
        },
    ]

    candidates = dw.extract_watchlist_candidates(items)
    urls = {c["url"] for c in candidates}
    assert "https://www.un.org/depts/los/index.htm" in urls
    assert "https://www.apminebanconvention.org/en/meetings-of-the-states-parties/" in urls
    assert all("akp.gov.kh" not in u for u in urls)


def test_extract_watchlist_candidates_strips_tracking_from_cited_urls():
    items = [
        {
            "id": "art-cite",
            "title": "Cambodia to attend upcoming 23MSP meeting",
            "desc": (
                "Details at https://www.apminebanconvention.org/en/meetings-of-the-states-parties/23msp?utm_source=chatgpt.com "
                "and ignore https://example.com/photo.jpg"
            ),
            "link": "https://phnompenhpost.com/national/23msp",
        }
    ]
    candidates = dw.extract_watchlist_candidates(items)
    urls = {c["url"] for c in candidates}
    assert "https://www.apminebanconvention.org/en/meetings-of-the-states-parties/23msp" in urls
    assert all("utm_source" not in u for u in urls)
    assert all("photo.jpg" not in u for u in urls)


def test_extract_and_diff_event_page_links_only_emits_new_updates():
    base_url = "https://www.apminebanconvention.org/en/meetings-of-the-states-parties/23msp"
    html_v1 = """
    <html><body>
      <a href="/en/meetings-of-the-states-parties/23msp/statement-cambodia.pdf">Cambodia Statement</a>
      <a href="/en/news-and-events/press-release-opening">Opening Press Release</a>
      <a href="/images/banner.png">Banner</a>
      <a href="https://other-site.com/news/1">External</a>
    </body></html>
    """
    links_v1 = dw.extract_event_page_links(html_v1, base_url)
    assert [entry["url"] for entry in links_v1] == [
        "https://www.apminebanconvention.org/en/meetings-of-the-states-parties/23msp/statement-cambodia.pdf",
        "https://www.apminebanconvention.org/en/news-and-events/press-release-opening",
    ]

    state: dict = {}
    dw.register_watchlist_candidates(
        state,
        [{"url": base_url, "institution_id": "AP_MINE_BAN", "source_name": "AP Mine Ban"}],
        now=1000.0,
    )
    rec = state["dynamic_watchlist"][base_url]

    first_items = dw.diff_page_links(rec, links_v1, now=1000.0)
    assert len(first_items) == 2
    assert all(it["is_watchlist_primary"] for it in first_items)
    rec["last_checked_at"] = 1000.0

    # Same HTML -> zero new items
    assert dw.diff_page_links(rec, links_v1, now=2000.0) == []

    # New PDF added -> only the new PDF is emitted
    html_v2 = html_v1 + '<a href="/en/meetings-of-the-states-parties/23msp/final-report.pdf">Final Report</a>'
    links_v2 = dw.extract_event_page_links(html_v2, base_url)
    second_items = dw.diff_page_links(rec, links_v2, now=3000.0)
    assert len(second_items) == 1
    assert second_items[0]["link"].endswith("final-report.pdf")
    assert second_items[0]["title"] == "Final Report"


def test_adaptive_polling_and_ttl_expiration():
    now = 1_700_000_000.0
    in_window = {"event_start_ts": now - 3600, "event_end_ts": now + 3600, "consecutive_errors": 0}
    assert dw.compute_poll_interval(in_window, now=now) == 2 * 3600

    pre_window = {"event_start_ts": now + 3 * 86400, "event_end_ts": now + 5 * 86400, "consecutive_errors": 0}
    assert dw.compute_poll_interval(pre_window, now=now) == 6 * 3600

    state: dict = {}
    dw.register_watchlist_candidates(
        state,
        [{"url": "https://www.icj-cij.org/cases", "institution_id": "ICJ"}],
        now=now,
        ttl_seconds=86400,
    )
    assert len(state["dynamic_watchlist"]) == 1
    removed = dw.prune_expired_watchlist(state, now=now + 86400 + 1)
    assert removed == 1
    assert state["dynamic_watchlist"] == {}


def test_poll_watchlist_due_respects_robots_and_public_url_checks():
    now = 1_700_000_000.0
    state: dict = {}
    dw.register_watchlist_candidates(
        state,
        [
            {"url": "https://www.icj-cij.org/cases", "institution_id": "ICJ"},
            {"url": "https://pca-cpa.org/en/cases/", "institution_id": "PCA"},
        ],
        now=now,
    )
    fetched_urls: list[str] = []

    def fake_fetch(url: str) -> str:
        fetched_urls.append(url)
        return '<a href="/en/cases/cambodia-case-update">Case Update</a>'

    items = dw.poll_watchlist_due(
        state,
        fetch_html=fake_fetch,
        robots_check=lambda url: "icj-cij.org" not in url,
        public_check=lambda _url: True,
        now=now,
        max_checks=5,
    )
    assert fetched_urls == ["https://pca-cpa.org/en/cases/"]
    assert state["dynamic_watchlist"]["https://www.icj-cij.org/cases"]["robots_blocked"] is True
    assert state["dynamic_watchlist"]["https://www.icj-cij.org/cases"]["status"] == "blocked"
    assert len(items) == 1
    assert items[0]["watchlist_institution"] == "PCA"


def test_bot_run_dynamic_watchlist_observes_without_touching_telegram(monkeypatch):
    import bot

    monkeypatch.setattr(bot, "public_url_ok", lambda _u: True)
    monkeypatch.setattr(bot, "robots_allows", lambda _u: True)
    monkeypatch.setattr(bot.pdf_intelligence, "enrich_pdf_items", lambda _items, **_kw: 0)
    monkeypatch.setattr(
        bot,
        "_fetch_watchlist_html",
        lambda _u: '<a href="/en/cases/unclos-hearing-2026.pdf">UNCLOS Hearing PDF</a>',
    )
    observed: list = []
    monkeypatch.setattr(bot, "intelligence_observe", lambda entries: observed.extend(entries))
    telegram_calls: list = []   # gián điệp: bất kỳ lời gọi Telegram nào cũng bị ghi lại (và không ra mạng)
    monkeypatch.setattr(bot, "tg", lambda method, **params: telegram_calls.append(("tg", method)) or {})
    monkeypatch.setattr(bot, "send", lambda *a, **k: telegram_calls.append(("send", a[:1])) or {})
    monkeypatch.setitem(bot.STATE, "dynamic_watchlist", {})

    now = time.time()
    new_items = bot.run_dynamic_watchlist(
        [
            {
                "id": "a1",
                "title": "Cambodia to participate in UNCLOS conciliation",
                "desc": "Upcoming session",
                "link": "https://akp.gov.kh/en/post/1",
            }
        ],
        now=now,
    )
    assert any(it["link"].endswith("unclos-hearing-2026.pdf") for it in new_items)
    assert len(observed) == len(new_items)
    assert "https://www.un.org/depts/los/index.htm" in bot.STATE["dynamic_watchlist"]
    assert telegram_calls == []


def test_extract_event_window_and_broad_institution_gating():
    from datetime import UTC, datetime

    start_ts, end_ts = dw.extract_event_window(
        "The 23MSP will be held from 30 November to 4 December 2026 in Geneva."
    )
    assert start_ts == datetime(2026, 11, 30, 0, 0, 0, tzinfo=UTC).timestamp()
    assert end_ts == datetime(2026, 12, 4, 23, 59, 59, tzinfo=UTC).timestamp()

    s2, e2 = dw.extract_event_window("Intersessional meetings 15–18 June 2026.")
    assert s2 == datetime(2026, 6, 15, 0, 0, 0, tzinfo=UTC).timestamp()
    assert e2 == datetime(2026, 6, 18, 23, 59, 59, tzinfo=UTC).timestamp()

    # Broad institution without event signal should NOT occupy watchlist slot
    casual = [{"id": "c1", "title": "ASEAN trade volume rose last year", "desc": "Opinion piece", "link": "https://x.com/1"}]
    assert dw.extract_watchlist_candidates(casual) == []

    # Broad institution WITH event signal should be captured with extracted window
    upcoming = [{
        "id": "c2",
        "title": "Cambodia PM will attend upcoming ASEAN Summit",
        "desc": "Scheduled for 15–18 June 2026.",
        "link": "https://x.com/2",
    }]
    cands = dw.extract_watchlist_candidates(upcoming)
    assert len(cands) == 1
    assert cands[0]["institution_id"] == "ASEAN"
    assert cands[0]["event_start_ts"] == s2
    assert cands[0]["event_end_ts"] == e2


def test_two_hop_subpage_resolution_adds_23msp_without_infinite_recursion():
    now = 1_700_000_000.0
    parent_url = "https://www.apminebanconvention.org/en/meetings-of-the-states-parties/"
    subpage_url = "https://www.apminebanconvention.org/en/meetings-of-the-states-parties/23msp"
    state: dict = {}
    dw.register_watchlist_candidates(
        state,
        [{
            "url": parent_url,
            "institution_id": "AP_MINE_BAN",
            "source_name": "AP Mine Ban",
            "reason_title": "Cambodia delegation briefing on 23MSP",
        }],
        now=now,
    )

    def fake_fetch(url: str) -> str:
        if url == parent_url:
            return '<a href="/en/meetings-of-the-states-parties/23msp">23rd Meeting of the States Parties</a>'
        return (
            '<a href="/en/meetings-of-the-states-parties/23msp/cambodia-statement.pdf">Cambodia Statement</a>'
            '<a href="/en/meetings-of-the-states-parties/24msp">24MSP</a>'
        )

    dw.poll_watchlist_due(
        state,
        fetch_html=fake_fetch,
        robots_check=lambda _u: True,
        public_check=lambda _u: True,
        now=now,
        max_checks=2,
    )
    assert subpage_url in state["dynamic_watchlist"]
    assert state["dynamic_watchlist"][subpage_url]["is_two_hop"] is True

    # Polling the two-hop subpage emits PDF but does NOT spawn a 3rd-hop subpage
    items = dw.poll_watchlist_due(
        state,
        fetch_html=fake_fetch,
        robots_check=lambda _u: True,
        public_check=lambda _u: True,
        now=now,
        max_checks=5,
    )
    assert any(it["link"].endswith("cambodia-statement.pdf") for it in items)
    assert "https://www.apminebanconvention.org/en/meetings-of-the-states-parties/24msp" not in state["dynamic_watchlist"]


def test_discover_unlisted_official_urls_verifies_domain_and_content():
    items = [{
        "id": "u1",
        "title": "Cambodia to attend Mekong River Commission Joint Committee",
        "desc": "Scheduled for 15–18 June 2026.",
        "link": "https://phnompenhpost.com/national/mrc",
    }]

    def fake_search(_q: str) -> list[str]:
        return [
            "https://random-blog.com/mrc",
            "https://www.mrcmekong.org/news-and-events/press-releases/joint-committee-2026/",
        ]

    verified = dw.discover_unlisted_official_urls(
        items,
        search_fn=fake_search,
        fetch_html=lambda _u: "<html>Mekong River Commission Joint Committee session</html>",
        robots_check=lambda _u: True,
        public_check=lambda _u: True,
    )
    assert len(verified) == 1
    assert verified[0]["domain"] == "mrcmekong.org"
    assert verified[0]["discovery_method"] == "verified_open_discovery"
    assert verified[0]["event_start_ts"] is not None
