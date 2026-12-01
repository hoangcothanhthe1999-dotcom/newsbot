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
    }
    assert required <= urls


def test_verified_official_telegram_channels_are_configured():
    usernames = {row["u"].lower() for row in sources.DEFAULT_CHANNELS}
    assert {"mcsgovkh", "mptcgovkh", "mmecambodiaofficial"} <= usernames
