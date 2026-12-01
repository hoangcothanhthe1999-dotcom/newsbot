"""Coverage checks for high-value Cambodian official sources added in the 2026-12-01 audit."""
import sources


def test_priority_official_agency_sources_are_configured():
    urls = {row["url"] for row in sources.OFFICIAL_SITES}
    required = {
        "https://moe.gov.kh/",
        "https://www.mrd.gov.kh/",
        "https://digitallibrary.moj.gov.kh/",
        "https://www.treasury.gov.kh/",
        "https://nis.gov.kh/",
        "https://civilaviation.gov.kh/",
        "https://www.cmaa.gov.kh/en",
        "https://cmac.gov.kh/news/",
        "https://www.customs.go.th/",
        "https://www.bot.or.th/",
        "https://www.ncct.gov.kh/",
        "https://mowa.gov.kh/en/",
        "https://inspection.gov.kh/",
        "https://ncdm.gov.kh/public/news",
    }
    assert required <= urls


def test_verified_official_telegram_channels_are_configured():
    usernames = {row["u"].lower() for row in sources.DEFAULT_CHANNELS}
    assert {"mcsgovkh", "mptcgovkh", "mmecambodiaofficial", "gdiofficial", "mpwtnews", "ncctcambodia", "gcnp_news", "ncdmcambodia", "thephnompenhpost", "kiripostmedia", "kiripostkhmer"} <= usernames
    assert "mowramtelegram" not in usernames


def test_official_google_news_fallback_covers_blocked_or_unavailable_thai_sources():
    en = sources.TOPICS["campuchia"]["gnews_en"]
    th = sources.TOPICS["campuchia"]["gnews_th"]
    assert any("site:rta.mi.th" in q and "site:dsi.go.th" in q for q in en)
    assert any("site:moc.go.th" in q and "site:mof.go.th" in q for q in en)
    assert any("site:rta.mi.th" in q and "site:dsi.go.th" in q for q in th)
    assert any("site:nsc.go.th" in q for q in en)
    assert any("site:amlo.go.th" in q for q in en)
    assert any("site:nsc.go.th" in q for q in th)
    assert any("site:amlo.go.th" in q for q in th)
    assert any("site:moc.go.th" in q and "site:mof.go.th" in q for q in th)


def test_search_only_official_agencies_are_trusted_without_direct_polling():
    domains = {"mosvy.gov.kh", "mcs.gov.kh", "moi.go.th", "isoc.go.th", "rta.mi.th", "dsi.go.th", "mowram.gov.kh", "nacd.gov.kh", "nsc.go.th", "phnompenhpost.com", "kiripo.st"}
    for domain in domains:
        assert domain in sources.TRUSTED_DOMAINS
    assert {"moi.go.th", "isoc.go.th"} <= set(sources.OFFICIAL_DOMAINS)
    direct = {row["url"] for row in sources.OFFICIAL_SITES}
    assert "https://mosvy.gov.kh/" not in direct
    assert "https://www.mcs.gov.kh/" not in direct
    assert "https://fad-cmsmoi.moi.go.th/news" not in direct
    assert not any(any(domain in url for domain in ("mowram.gov.kh", "nacd.gov.kh", "nsc.go.th")) for url in direct)
    assert "src:https://www.phnompenhpost.com/" not in sources.TOPICS["campuchia"]["feeds"]
    assert "src:https://kiripost.com/" not in sources.TOPICS["campuchia"]["feeds"]
    en = sources.TOPICS["campuchia"]["gnews_en"]
    th = sources.TOPICS["campuchia"]["gnews_th"]
    assert any("site:mowram.gov.kh" in q for q in en)
    assert any("site:nacd.gov.kh" in q for q in en)
    assert any("site:phnompenhpost.com" in q for q in en)
    assert any("site:kiripost.com" in q for q in en)
    assert any("site:kiripost.com" in q for q in th)
    assert any("site:mowram.gov.kh" in q for q in th)
    assert any("site:nacd.gov.kh" in q for q in th)
    assert any("site:mosvy.gov.kh" in q and "site:ncdm.gov.kh" in q for q in en)
    assert any("site:moi.go.th" in q and "site:isoc.go.th" in q for q in en)
    assert any("site:moi.go.th" in q and "site:isoc.go.th" in q for q in th)
