"""Coverage checks for high-value Cambodian official sources added in the 2026-12-01 audit."""
import sources


def test_priority_official_agency_sources_are_configured():
    urls = {row["url"] for row in sources.OFFICIAL_SITES}
    required = {
        "https://mowram.gov.kh/",
        "https://moe.gov.kh/",
        "https://www.mrd.gov.kh/",
        "https://digitallibrary.moj.gov.kh/",
        "https://www.treasury.gov.kh/",
        "https://nis.gov.kh/",
        "https://civilaviation.gov.kh/",
        "https://www.cmaa.gov.kh/en",
        "https://cmac.gov.kh/news/",
        "https://www.nsc.go.th/en/",
        "https://www.customs.go.th/",
        "https://www.bot.or.th/",
        "https://www.ncct.gov.kh/",
    }
    assert required <= urls


def test_verified_official_telegram_channels_are_configured():
    usernames = {row["u"].lower() for row in sources.DEFAULT_CHANNELS}
    assert {"mcsgovkh", "mptcgovkh", "mmecambodiaofficial", "gdiofficial", "mpwtnews", "ncctcambodia", "gcnp_news", "ncdmcambodia"} <= usernames


def test_official_google_news_fallback_covers_blocked_or_unavailable_thai_sources():
    en = sources.TOPICS["campuchia"]["gnews_en"]
    th = sources.TOPICS["campuchia"]["gnews_th"]
    assert any("site:rta.mi.th" in q and "site:dsi.go.th" in q for q in en)
    assert any("site:moc.go.th" in q and "site:mof.go.th" in q for q in en)
    assert any("site:rta.mi.th" in q and "site:dsi.go.th" in q for q in th)
    assert any("site:moc.go.th" in q and "site:mof.go.th" in q for q in th)
