"""R&D-02 Source Intelligence: registry, health monitoring, fallback, verification, and coverage.

Designed to integrate cleanly with ``sources.py`` and ``bot.py`` without altering
existing delivery formats, ``event_store*.py`` (PR #219), or Project 220 contracts.
"""
from __future__ import annotations

import re
import time
from typing import Any
from urllib.parse import urlparse

import sources

ACCESS_STATES = (
    "HEALTHY",
    "DEGRADED",
    "FAILED",
    "STALE",
    "BLOCKED",
    "NOT_VERIFIED",
)

SOURCE_TYPES = (
    "official",
    "press",
    "research",
    "opinionated",
    "aggregator",
    "intermediary",
    "unverified",
)

RESEARCH_DOMAINS: tuple[str, ...] = (
    "cdri.org.kh",
    "asianvision.org",
    "iseas.edu.sg",
    "fulcrum.sg",
    "lowyinstitute.org",
    "eastasiaforum.org",
    "csis.org",
    "stimson.org",
    "usip.org",
    "brookings.edu",
    "chathamhouse.org",
)

OPINIONATED_DOMAINS: tuple[str, ...] = (
    "rfa.org",
    "voacambodia.com",
    "voakhmer.com",
)

_INDEPENDENCE_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("kh_state_akp", ("akp.gov.kh", "theakp")),
    ("kh_freshnews", ("freshnewsasia.com", "freshnews.com.kh", "freshnewsinternational")),
    ("kh_khmertimes", ("khmertimeskh.com", "khmertimesbreakingnews")),
    ("kh_phnompenhpost", ("phnompenhpost.com", "thephnompenhpost", "postkhmer")),
    ("kh_kiripost", ("kiripost.com", "kiripostmedia", "kiripostkhmer")),
    ("kh_mef", ("mef.gov.kh", "data.mef.gov.kh", "mefcambodia")),
    ("kh_mod", ("mod.gov.kh", "modgovkhm")),
    ("kh_mfaic", ("mfaic.gov.kh", "mfaicnews")),
    ("kh_interior", ("interior.gov.kh", "moi_news", "gcnp_news")),
    ("kh_gdce", ("customs.gov.kh", "stats.customs.gov.kh")),
    ("kh_cdc", ("cdc.gov.kh",)),
    ("kh_nbc", ("nbc.gov.kh",)),
    ("kh_ocm", ("pressocm.gov.kh",)),
    ("intl_adb", ("adb.org", "feeds.feedburner.com")),
    ("intl_wb", ("worldbank.org", "search.worldbank.org", "webapi.worldbank.org", "documents.worldbank.org")),
    ("intl_imf", ("imf.org",)),
    ("intl_un_comtrade", ("comtradeapi.un.org", "comtradeplus.un.org")),
)

_BLOCKED_RE = re.compile(
    r"(?:http\s*(?:401|403|429)|robots|bị từ chối|request rejected|tường lửa|waf|forbidden|blocked)",
    re.IGNORECASE,
)

_CREDENTIAL_RE = re.compile(r"(https?://)([^/?#\s]+@)", re.IGNORECASE)
_TOKEN_PARAM_RE = re.compile(r"([?&](?:k|key|token|access_token|auth|sig|signature|api_key|apikey|secret)=)[^&\s'\")]+", re.IGNORECASE)
_BOT_TOKEN_RE = re.compile(r"(/bot)\d+:[\w-]+")

# Explicit fallback chains for high-priority sources.
# Each fallback entry specifies target_id, method, trust_tier, and note.
FALLBACK_CHAINS: dict[str, list[dict[str, str]]] = {
    "src:https://mef.gov.kh/": [
        {"source_id": "tgch:mefcambodia", "method": "telegram_web", "trust": "official", "note": "Official MEF Telegram channel"},
        {"source_id": "src:https://opendevelopmentcambodia.net/en/public_announcement_source/government", "method": "html_page", "trust": "aggregator", "note": "ODC government announcements"},
        {"source_id": "gnews:site:mef.gov.kh", "method": "search_fallback", "trust": "official", "note": "Google News domain query"},
    ],
    "src:https://data.mef.gov.kh/": [
        {"source_id": "tgch:mefcambodia", "method": "telegram_web", "trust": "official", "note": "Official MEF Telegram channel"},
        {"source_id": "gnews:site:data.mef.gov.kh", "method": "search_fallback", "trust": "official", "note": "Google News domain query"},
    ],
    "src:https://www.mfaic.gov.kh/": [
        {"source_id": "tgch:MFAICNEWS", "method": "telegram_web", "trust": "official", "note": "Official MFAIC Telegram channel"},
        {"source_id": "gnews:site:mfaic.gov.kh", "method": "search_fallback", "trust": "official", "note": "Google News domain query"},
    ],
    "src:https://www.mod.gov.kh/": [
        {"source_id": "tgch:modgovkhm", "method": "telegram_web", "trust": "official", "note": "Official MOD Telegram channel"},
        {"source_id": "gnews:site:mod.gov.kh", "method": "search_fallback", "trust": "official", "note": "Google News domain query"},
    ],
    "src:https://www.interior.gov.kh/en": [
        {"source_id": "tgch:moi_news", "method": "telegram_web", "trust": "official", "note": "Official Ministry of Interior Telegram"},
        {"source_id": "gnews:site:interior.gov.kh", "method": "search_fallback", "trust": "official", "note": "Google News domain query"},
    ],
    "src:https://www.nbc.gov.kh/": [
        {"source_id": "gnews:site:nbc.gov.kh", "method": "search_fallback", "trust": "official", "note": "Google News domain query"},
        {"source_id": "tgch:TheAKP", "method": "telegram_web", "trust": "official", "note": "State news agency AKP cross-check"},
    ],
    "src:https://www.customs.gov.kh/": [
        {"source_id": "tgch:gdcecambodia", "method": "telegram_web", "trust": "official", "note": "Official GDCE Telegram channel"},
        {"source_id": "src:https://stats.customs.gov.kh/en", "method": "gdce_api", "trust": "official", "note": "GDCE trade statistics API"},
        {"source_id": "gnews:site:customs.gov.kh", "method": "search_fallback", "trust": "official", "note": "Google News domain query"},
    ],
    "src:https://stats.customs.gov.kh/en": [
        {"source_id": "tgch:gdcecambodia", "method": "telegram_web", "trust": "official", "note": "Official GDCE Telegram channel"},
        {"source_id": "src:https://www.customs.gov.kh/", "method": "html_page", "trust": "official", "note": "GDCE main portal"},
        {"source_id": "gnews:site:customs.gov.kh", "method": "search_fallback", "trust": "official", "note": "Google News domain query"},
    ],
    "src:https://www.cdc.gov.kh/": [
        {"source_id": "tgch:cdc_cambodia", "method": "telegram_web", "trust": "official", "note": "Verified official CDC Telegram channel"},
        {"source_id": "src:https://cdc.gov.kh/recent-news/", "method": "html_page", "trust": "official", "note": "CDC recent-news listing"},
        {"source_id": "gnews:site:cdc.gov.kh", "method": "search_fallback", "trust": "official", "note": "Google News domain query"},
    ],
    "src:https://cdc.gov.kh/recent-news/": [
        {"source_id": "tgch:cdc_cambodia", "method": "telegram_web", "trust": "official", "note": "Verified official CDC Telegram channel"},
        {"source_id": "src:https://www.cdc.gov.kh/", "method": "html_page", "trust": "official", "note": "CDC homepage"},
        {"source_id": "gnews:site:cdc.gov.kh", "method": "search_fallback", "trust": "official", "note": "Google News domain query"},
    ],
    "src:https://www.moc.gov.kh/": [
        {"source_id": "tgch:mocnewsfeed", "method": "telegram_web", "trust": "official", "note": "Verified official MOC Telegram channel"},
        {"source_id": "gnews:site:moc.gov.kh", "method": "search_fallback", "trust": "official", "note": "Google News domain query"},
    ],
    "src:https://nis.gov.kh/": [
        {"source_id": "gnews:site:nis.gov.kh", "method": "search_fallback", "trust": "official", "note": "Google News domain query"},
    ],
    "src:https://akp.gov.kh/": [
        {"source_id": "rss:https://akp.gov.kh/rss.xml", "method": "rss", "trust": "official", "note": "AKP official RSS feed"},
        {"source_id": "tgch:TheAKP", "method": "telegram_web", "trust": "official", "note": "Official AKP Telegram channel"},
    ],
    "src:https://www.ncct.gov.kh/": [
        {"source_id": "tgch:ncctcambodia", "method": "telegram_web", "trust": "official", "note": "Official NCCT Telegram channel"},
        {"source_id": "gnews:site:ncct.gov.kh", "method": "search_fallback", "trust": "official", "note": "Google News domain query"},
    ],
    "src:https://www.adb.org/where-we-work/cambodia": [
        {"source_id": "src:https://feeds.feedburner.com/adb_news", "method": "rss", "trust": "official", "note": "ADB official news RSS"},
        {"source_id": "src:https://feeds.feedburner.com/adb_publications", "method": "rss", "trust": "official", "note": "ADB official publications RSS"},
        {"source_id": "gnews:Cambodia site:adb.org", "method": "search_fallback", "trust": "official", "note": "Search fallback ADB Cambodia"},
    ],
    "src:https://feeds.feedburner.com/adb_news": [
        {"source_id": "src:https://feeds.feedburner.com/adb_publications", "method": "rss", "trust": "official", "note": "Cross-failover to ADB official publications RSS"},
        {"source_id": "gnews:Cambodia site:adb.org", "method": "search_fallback", "trust": "official", "note": "Search fallback ADB Cambodia"},
    ],
    "src:https://feeds.feedburner.com/adb_publications": [
        {"source_id": "src:https://feeds.feedburner.com/adb_news", "method": "rss", "trust": "official", "note": "Cross-failover to ADB official news RSS"},
        {"source_id": "gnews:Cambodia site:adb.org", "method": "search_fallback", "trust": "official", "note": "Search fallback ADB Cambodia"},
    ],
    "src:https://www.worldbank.org/en/country/cambodia": [
        {"source_id": "api:worldbank_cambodia", "method": "json_api", "trust": "official", "note": "World Bank AEM everything/search JSON API"},
        {"source_id": "api:worldbank_cambodia_reports", "method": "json_api", "trust": "official", "note": "World Bank WDS v3 Publications & Research API"},
        {"source_id": "gnews:Cambodia site:worldbank.org", "method": "search_fallback", "trust": "official", "note": "Search fallback World Bank Cambodia"},
    ],
    "src:https://webapi.worldbank.org/aemsite/everything/search": [
        {"source_id": "api:worldbank_cambodia_reports", "method": "json_api", "trust": "official", "note": "Cross-failover to World Bank WDS v3 API"},
        {"source_id": "src:https://www.worldbank.org/en/country/cambodia", "method": "html_page", "trust": "official", "note": "World Bank Cambodia country page"},
        {"source_id": "gnews:Cambodia site:worldbank.org", "method": "search_fallback", "trust": "official", "note": "Search fallback World Bank Cambodia"},
    ],
    "src:https://search.worldbank.org/api/v3/wds?format=json&count_exact=Cambodia&majdocty=Publications+%26+Research&rows=10&srt=docdt&order=desc": [
        {"source_id": "api:worldbank_cambodia", "method": "json_api", "trust": "official", "note": "Cross-failover to World Bank AEM news API"},
        {"source_id": "src:https://www.worldbank.org/en/country/cambodia", "method": "html_page", "trust": "official", "note": "World Bank Cambodia country page"},
        {"source_id": "gnews:Cambodia site:worldbank.org", "method": "search_fallback", "trust": "official", "note": "Search fallback World Bank Cambodia"},
    ],
    "src:https://www.imf.org/en/Countries/KHM": [
        {"source_id": "gnews:site:imf.org", "method": "search_fallback", "trust": "official", "note": "Google News IMF Cambodia"},
    ],
    "src:https://www.bot.or.th/": [
        {"source_id": "api:bot_th_en", "method": "json_api", "trust": "official", "note": "Bank of Thailand AEM English news JSON API"},
        {"source_id": "api:bot_th_th", "method": "json_api", "trust": "official", "note": "Bank of Thailand AEM Thai news JSON API"},
        {"source_id": "gnews:site:bot.or.th", "method": "search_fallback", "trust": "official", "note": "Search fallback for BOT"},
    ],
    "src:https://www.mfa.go.th/en/page/news": [
        {"source_id": "src:https://www.mfa.go.th/en/content-category/press-release", "method": "html_page", "trust": "official", "note": "MFA Thailand press release listing"},
        {"source_id": "gnews:site:mfa.go.th", "method": "search_fallback", "trust": "official", "note": "Search fallback for MFA Thailand"},
    ],
    "src:https://www.thairath.co.th/": [
        {"source_id": "rss:https://www.thairath.co.th/rss/news", "method": "rss", "trust": "press", "note": "Thai Rath official news RSS"},
        {"source_id": "gnews:site:thairath.co.th", "method": "search_fallback", "trust": "press", "note": "Search fallback for Thai Rath"},
    ],
    "src:https://www.freshnewsasia.com/": [
        {"source_id": "tgch:freshnewsasia", "method": "telegram_web", "trust": "press", "note": "Fresh News Khmer Telegram"},
        {"source_id": "tgch:freshnewsinternational", "method": "telegram_web", "trust": "press", "note": "Fresh News English Telegram"},
        {"source_id": "gnews:site:freshnewsasia.com", "method": "search_fallback", "trust": "press", "note": "Google News domain query"},
    ],
    "src:https://www.khmertimeskh.com/": [
        {"source_id": "tgch:khmertimesbreakingnews", "method": "telegram_web", "trust": "press", "note": "Khmer Times Telegram"},
        {"source_id": "gnews:site:khmertimeskh.com", "method": "search_fallback", "trust": "press", "note": "Google News domain query"},
    ],
    "src:https://www.phnompenhpost.com/": [
        {"source_id": "tgch:thephnompenhpost", "method": "telegram_web", "trust": "press", "note": "Phnom Penh Post Telegram"},
        {"source_id": "gnews:site:phnompenhpost.com", "method": "search_fallback", "trust": "press", "note": "Google News domain query"},
    ],
    "src:https://kiripost.com/": [
        {"source_id": "tgch:kiripostmedia", "method": "telegram_web", "trust": "press", "note": "Kiripost English Telegram"},
        {"source_id": "tgch:kiripostkhmer", "method": "telegram_web", "trust": "press", "note": "Kiripost Khmer Telegram"},
        {"source_id": "gnews:site:kiripost.com", "method": "search_fallback", "trust": "press", "note": "Google News domain query"},
    ],
    "src:https://immigration.gov.kh/": [
        {"source_id": "tgch:GDIOfficial", "method": "telegram_web", "trust": "official", "note": "Official GDI Telegram channel"},
        {"source_id": "gnews:site:immigration.gov.kh", "method": "search_fallback", "trust": "official", "note": "Google News domain query"},
    ],
    "src:https://mptc.gov.kh/": [
        {"source_id": "tgch:mptcgovkh", "method": "telegram_web", "trust": "official", "note": "Official MPTC Telegram channel"},
        {"source_id": "gnews:site:mptc.gov.kh", "method": "search_fallback", "trust": "official", "note": "Google News domain query"},
    ],
    "src:https://www.mpwt.gov.kh/": [
        {"source_id": "tgch:mpwtnews", "method": "telegram_web", "trust": "press", "note": "MPWT news Telegram channel"},
        {"source_id": "gnews:site:mpwt.gov.kh", "method": "search_fallback", "trust": "official", "note": "Google News domain query"},
    ],
    "src:https://kh.usembassy.gov/": [
        {"source_id": "gnews:site:kh.usembassy.gov", "method": "search_fallback", "trust": "official", "note": "Google News domain query"},
    ],
    "src:https://ncdm.gov.kh/public/news": [
        {"source_id": "tgch:ncdmcambodia", "method": "telegram_web", "trust": "official", "note": "Official NCDM Telegram channel"},
        {"source_id": "gnews:site:ncdm.gov.kh", "method": "search_fallback", "trust": "official", "note": "Google News domain query"},
    ],
    "src:https://www.thailand.go.th/": [
        {"source_id": "rss:https://thailand.go.th/issue-rss", "method": "rss", "trust": "official", "note": "Thai Government Issue Focus RSS"},
        {"source_id": "gnews:site:thailand.go.th", "method": "search_fallback", "trust": "official", "note": "Google News domain query"},
    ],
    "src:https://www.amlo.go.th/index.php/th/news": [
        {"source_id": "gnews:site:amlo.go.th", "method": "search_fallback", "trust": "official", "note": "Google News AMLO Thailand query"},
    ],
}

# Topic coverage definitions for evaluating source coverage gaps.
TOPIC_DEFINITIONS: dict[str, dict[str, Any]] = {
    "macro_economy": {
        "label": "Macroeconomics & Monetary Policy",
        "expected_domains": ["nbc.gov.kh", "mef.gov.kh", "nis.gov.kh", "imf.org", "worldbank.org", "adb.org"],
        "data_types": ["news", "statistics", "report"],
    },
    "trade_customs": {
        "label": "Trade & Customs Statistics",
        "expected_domains": ["customs.gov.kh", "stats.customs.gov.kh", "moc.gov.kh", "comtradeapi.un.org", "asean.org"],
        "data_types": ["statistics", "news", "report"],
    },
    "fiscal_budget": {
        "label": "Fiscal Policy, Tax & Public Debt",
        "expected_domains": ["mef.gov.kh", "data.mef.gov.kh", "tax.gov.kh", "treasury.gov.kh", "imf.org"],
        "data_types": ["legal_doc", "statistics", "press_release"],
    },
    "investment_fdi": {
        "label": "FDI, QIP & Special Economic Zones",
        "expected_domains": ["cdc.gov.kh", "moc.gov.kh", "misti.gov.kh", "aiib.org", "adb.org"],
        "data_types": ["press_release", "statistics", "project_list"],
    },
    "development_finance": {
        "label": "Multilateral Loans, Grants & Infrastructure",
        "expected_domains": ["adb.org", "worldbank.org", "imf.org", "aiib.org", "mpwt.gov.kh"],
        "data_types": ["press_release", "project_list", "report"],
    },
    "defense_border": {
        "label": "Defense, Security & Cambodia-Thailand Border",
        "expected_domains": ["mod.gov.kh", "interior.gov.kh", "mod.go.th", "mfa.go.th", "thailand.prd.go.th", "nsc.go.th"],
        "data_types": ["press_release", "news"],
    },
    "diplomacy": {
        "label": "Foreign Affairs & Bilateral/ASEAN Diplomacy",
        "expected_domains": ["mfaic.gov.kh", "pressocm.gov.kh", "asean.org", "mfa.go.th", "kh.usembassy.gov"],
        "data_types": ["press_release", "news"],
    },
    "scam_trafficking": {
        "label": "Cyber Scams, AML & Human Trafficking",
        "expected_domains": ["ncct.gov.kh", "interior.gov.kh", "amlo.go.th", "dsi.go.th", "oncb.go.th"],
        "data_types": ["press_release", "news"],
    },
    "legislation_personnel": {
        "label": "Royal Decrees, Sub-decrees & Senior Appointments",
        "expected_domains": ["pressocm.gov.kh", "senate.gov.kh", "nac.org.kh", "akp.gov.kh", "info.gov.kh"],
        "data_types": ["legal_doc", "press_release"],
    },
    "research_analysis": {
        "label": "Think Tanks, Policy Research & Strategic Briefs",
        "expected_domains": ["cdri.org.kh", "asianvision.org", "iseas.edu.sg", "fulcrum.sg", "opendevelopmentcambodia.net"],
        "data_types": ["report", "analysis"],
    },
}


def redact_secret_text(value: Any) -> str:
    """Strip credentials, tokens, or secret query parameters before logging."""
    s = str(value or "")
    s = _CREDENTIAL_RE.sub(r"\1***@", s)
    s = _TOKEN_PARAM_RE.sub(r"\1***", s)
    s = _BOT_TOKEN_RE.sub(r"\1***", s)
    s = re.sub(r"/macros/s/[\w-]+", "/macros/s/***", s)
    return s


def _domain_of(url: str) -> str:
    try:
        return (urlparse(str(url or "")).hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""


def _infer_country(domain: str, name: str = "") -> str:
    dom = domain.lower()
    low = name.lower()
    if dom.endswith(".kh") or dom in ("cambodianess.com", "cambojanews.com", "kiripost.com", "opendevelopmentcambodia.net"):
        return "KH"
    if dom.endswith(".th") or dom in ("bangkokpost.com", "nationthailand.com", "thaipbsworld.com", "thestandard.co", "mgronline.com"):
        return "TH"
    if dom.endswith(".la"):
        return "LA"
    if dom.endswith(".cn") or "xinhua" in low or "people's daily" in low:
        return "CN"
    if dom in ("adb.org", "worldbank.org", "imf.org", "aiib.org", "asean.org", "un.org", "comtradeapi.un.org", "gdeltproject.org", "feedburner.com"):
        return "INTL"
    if dom.endswith((".gov", ".mil")):
        return "US"
    if dom.endswith(".fr") or "francophonie" in dom:
        return "FR"
    if dom.endswith(".ca"):
        return "CA"
    return "INTL"


def _infer_priority_tier(domain: str, source_type: str, country: str) -> str:
    if source_type == "official" and country == "KH":
        return "P1"
    if any(k in domain for k in ("adb.org", "feedburner.com", "worldbank.org", "imf.org", "aiib.org")):
        return "P2"
    if any(k in domain for k in ("asean.org", "aseanstats", "un.org", "gdelt", "unodc", "ohchr", "fatf")):
        return "P3"
    if source_type == "official":
        return "P2" if country in ("INTL", "US", "FR", "CA") else "P1"
    return "P4"


def _infer_topics(domain: str, name: str) -> list[str]:
    text = f"{domain} {name}".lower()
    topics: list[str] = []
    if any(k in text for k in ("nbc", "mef", "imf", "worldbank", "bot.or.th")) or re.search(r"(?<![a-z])nis(?![a-z])", text):
        topics.append("macro_economy")
    if any(k in text for k in ("customs", "moc.", "comtrade")):
        topics.append("trade_customs")
    if any(k in text for k in ("mef", "tax.", "treasury", "acu.")):
        topics.append("fiscal_budget")
    if any(k in text for k in ("cdc.", "misti", "investment")):
        topics.append("investment_fdi")
    if any(k in text for k in ("adb", "aiib", "worldbank", "mpwt")):
        topics.append("development_finance")
    if any(k in text for k in ("mod.", "interior", "prd.", "thailand.go.th", "rta.", "nsc.", "cmaa", "cmac", "royalcambodianarmy")):
        topics.append("defense_border")
    if any(k in text for k in ("mfa", "asean", "usembassy", "elysee", "francophonie", "pm.gc.ca", "pressocm")):
        topics.append("diplomacy")
    if any(k in text for k in ("ncct", "amlo", "dsi", "oncb", "police", "immigration")):
        topics.append("scam_trafficking")
    if any(k in text for k in ("pressocm", "senate", "nac.", "akp", "info.gov", "information.gov", "moj.")):
        topics.append("legislation_personnel")
    if any(d == domain or domain.endswith("." + d) for d in RESEARCH_DOMAINS):
        topics.append("research_analysis")
    return topics or ["general_politics"]


def infer_independence_group(domain: str, source_id: str = "") -> str:
    """Map mirrored/syndicated endpoints (e.g. web + Telegram + RSS) to one origin group."""
    target = f"{domain} {source_id}".lower()
    for group, markers in _INDEPENDENCE_GROUPS:
        if any(m in target for m in markers):
            return group
    clean_dom = _domain_of(domain) or domain.lower().removeprefix("www.")
    return f"dom:{clean_dom}" if clean_dom else "unknown"


def base_trust_score(source_type: str, tier: str) -> int:
    """Deterministic baseline source reliability score (0..100)."""
    base = {
        "official": 90,
        "research": 82,
        "press": 72,
        "opinionated": 55,
        "aggregator": 62,
        "intermediary": 50,
        "unverified": 35,
    }.get(source_type, 50)
    if tier == "P1":
        base += 5
    elif tier == "P4":
        base -= 5
    return max(0, min(100, base))


_API_SOURCE_HEALTH_KEYS: dict[str, str] = {
    "api:worldbank_cambodia": "src:https://webapi.worldbank.org/aemsite/everything/search",
    "api:worldbank_cambodia_reports": "src:https://search.worldbank.org/api/v3/wds",
    "api:bot_th_en": "src:https://www.bot.or.th/content/bot/en/news-and-media/news/jcr:content/root/container/newslisting_copy.newsListingResults.10.p0.descending.0.sk0.true.json",
    "api:bot_th_th": "src:https://www.bot.or.th/content/bot/th/news-and-media/news/jcr:content/root/container/newslisting.newsListingResults.10.p0.descending.0.sk0.true.json",
    "api:un_comtrade_cambodia": "src:https://comtradeapi.un.org/public/v1/preview/C/A/HS",
}


def _lookup_health(
    source_id: str,
    health_state: dict[str, dict[str, Any]],
    *,
    official_url: str = "",
) -> dict[str, Any]:
    """Tra cứu bản ghi health khớp với khóa lưu thật trong STATE['health'] (hỗ trợ rss:, src:, api:)."""
    candidates = [
        source_id.removeprefix("rss:"),
        source_id,
    ]
    mapped = _API_SOURCE_HEALTH_KEYS.get(source_id)
    if mapped:
        candidates.append(mapped)
    if official_url:
        candidates.append("src:" + official_url)
    for k in candidates:
        rec = health_state.get(k)
        if rec:
            return rec
    return {}


def _infer_collection_method(source_id: str, url: str) -> str:
    if source_id.startswith("tgch:"):
        return "telegram_web"
    if source_id.startswith("px:"):
        return "proxy"
    if source_id.startswith("gdelt:"):
        return "json_api"
    if source_id.startswith("rss:") or any(p in url.lower() for p in ("rss", "feed", ".xml", "feedburner")):
        return "rss"
    if "stats.customs.gov.kh" in url:
        return "gdce_api"
    if source_id.startswith("api:") or any(
        p in url.lower()
        for p in ("webapi.worldbank.org", "search.worldbank.org/api/", "newslistingresults", "comtradeapi.un.org")
    ):
        return "json_api"
    return "html_page"


def build_source_registry() -> list[dict[str, Any]]:
    """Build normalized Source Registry from ``sources.py`` configuration."""
    registry: dict[str, dict[str, Any]] = {}

    def register(
        source_id: str,
        name: str,
        official_url: str,
        source_type: str,
        method: str | None = None,
        country: str | None = None,
        update_frequency: str = "daily",
    ) -> None:
        if source_id in registry:
            return
        dom = _domain_of(official_url)
        ctry = country or _infer_country(dom, name)
        if source_type == "press":
            if any(dom == d or dom.endswith("." + d) for d in RESEARCH_DOMAINS):
                source_type = "research"
            elif any(dom == d or dom.endswith("." + d) for d in OPINIONATED_DOMAINS):
                source_type = "opinionated"
        tier = _infer_priority_tier(dom, source_type, ctry)
        fallbacks = [f["source_id"] for f in FALLBACK_CHAINS.get(source_id, [])]
        registry[source_id] = {
            "source_id": source_id,
            "source_name": name,
            "official_url": official_url,
            "domain": dom,
            "priority_tier": tier,
            "source_type": source_type,
            "collection_method": method or _infer_collection_method(source_id, official_url),
            "country": ctry,
            "topics": _infer_topics(dom, name),
            "update_frequency": update_frequency,
            "fallback_sources": fallbacks,
            "independence_group": infer_independence_group(dom, source_id),
            "trust_score": base_trust_score(source_type, tier),
        }

    for site in sources.OFFICIAL_SITES:
        url = str(site["url"])
        sid = "src:" + url
        stype = "aggregator" if "opendevelopmentcambodia.net" in url else "official"
        register(sid, str(site["name"]), url, stype)

    for topic in sources.TOPICS.values():
        for raw in topic.get("feeds", []):
            s = str(raw)
            if s.startswith("px:"):
                register(s, s[3:], "https://script.google.com/", "intermediary", method="proxy", country="INTL")
            elif s.startswith("src:"):
                u = s[4:]
                register(s, _domain_of(u) or u, u, "press")
            else:
                register("rss:" + s, _domain_of(s) or s, s, "press", method="rss")
        for raw in topic.get("filtered_feeds", []):
            s = str(raw)
            register("rss:" + s, _domain_of(s) or s, s, "press", method="rss")

    for lang_pack in sources.LANG_SOURCES.values():
        for entry in lang_pack:
            u = str(entry["url"])
            register("src:" + u, str(entry["name"]), u, "press")

    for ch in sources.DEFAULT_CHANNELS:
        uname = str(ch["u"]).strip()
        stype = "official" if ch.get("official") else "press"
        register("tgch:" + uname, str(ch.get("title") or "@" + uname), f"https://t.me/s/{uname}", stype, method="telegram_web", country="KH")

    register("gdelt:cambodia", "GDELT DOC 2.0 (Cambodia)", "https://api.gdeltproject.org/api/v2/doc/doc", "aggregator", method="json_api", country="INTL", update_frequency="hourly")
    for api_id, api_name, api_url, api_type, api_country, api_freq in (
        ("api:worldbank_cambodia", "World Bank Cambodia News API (AEM)", "https://webapi.worldbank.org/aemsite/everything/search", "official", "INTL", "daily"),
        ("api:worldbank_cambodia_reports", "World Bank Cambodia Reports API (WDS v3)", "https://search.worldbank.org/api/v3/wds", "official", "INTL", "daily"),
        ("api:bot_th_en", "Bank of Thailand News API (EN)", "https://www.bot.or.th/content/bot/en/news-and-media/news/jcr:content/root/container/newslisting_copy.newsListingResults.10.p0.descending.0.sk0.true.json", "official", "TH", "daily"),
        ("api:bot_th_th", "Bank of Thailand News API (TH)", "https://www.bot.or.th/content/bot/th/news-and-media/news/jcr:content/root/container/newslisting.newsListingResults.10.p0.descending.0.sk0.true.json", "official", "TH", "daily"),
        ("api:un_comtrade_cambodia", "UN Comtrade Public Preview API", "https://comtradeapi.un.org/public/v1/preview/C/A/HS", "aggregator", "INTL", "monthly"),
    ):
        # Nếu URL API đã được đăng ký qua OFFICIAL_SITES dưới dạng src:<url>, không nhân đôi thành bản ghi api:* NOT_VERIFIED giả.
        if ("src:" + api_url) not in registry:
            register(api_id, api_name, api_url, api_type, method="json_api", country=api_country, update_frequency=api_freq)
    register("src:https://cdri.org.kh/", "CDRI – Cambodia Development Resource Institute", "https://cdri.org.kh/", "research", country="KH", update_frequency="weekly")
    register("src:https://www.asianvision.org/", "AVI – Asian Vision Institute", "https://www.asianvision.org/", "research", country="KH", update_frequency="weekly")
    register("src:https://fulcrum.sg/", "ISEAS Fulcrum (Southeast Asia Analysis)", "https://fulcrum.sg/", "research", country="INTL", update_frequency="daily")

    return sorted(registry.values(), key=lambda r: (r["priority_tier"], r["source_id"]))


def classify_access_status(
    health_record: dict[str, Any] | None,
    *,
    now: float | None = None,
    stale_seconds: float = 24 * 3600,
    disabled: bool = False,
) -> str:
    """Classify a source into HEALTHY / DEGRADED / FAILED / STALE / BLOCKED / NOT_VERIFIED.

    Never conflates ``no_new_items`` (valid fetch with 0 new items) with ``FAILED``.
    """
    if disabled:
        return "NOT_VERIFIED"
    h = health_record or {}
    now = float(now if now is not None else time.time())
    last_attempt = float(h.get("last_attempt") or 0)
    if last_attempt <= 0:
        return "NOT_VERIFIED"

    err = str(h.get("err") or "")
    fail = int(h.get("fail") or 0)
    ok = int(h.get("ok") or 0)
    last_ok = float(h.get("last_ok") or 0)
    last_status = str(h.get("last_status") or "")

    if err and _BLOCKED_RE.search(err) and fail > 0:
        return "BLOCKED"

    if now - last_attempt > stale_seconds:
        return "STALE"

    if last_status == "not_reported":
        return "DEGRADED"

    if fail > 0:
        if last_ok > 0 and (last_attempt - last_ok) <= stale_seconds:
            return "DEGRADED"
        return "FAILED"

    if ok > 0:
        return "HEALTHY"

    return "NOT_VERIFIED"


def evaluate_source_health(
    registry_entry: dict[str, Any],
    health_state: dict[str, dict[str, Any]],
    *,
    now: float | None = None,
    stale_seconds: float = 24 * 3600,
) -> dict[str, Any]:
    """Produce a full 16-field Source Health Monitoring record for one registry entry."""
    sid = registry_entry["source_id"]
    h = _lookup_health(sid, health_state, official_url=str(registry_entry.get("official_url") or ""))
    status = classify_access_status(h, now=now, stale_seconds=stale_seconds)
    err = redact_secret_text(h.get("err") or "")
    fallbacks = registry_entry.get("fallback_sources") or []
    return {
        "source_id": sid,
        "source_name": registry_entry["source_name"],
        "official_url": registry_entry["official_url"],
        "source_type": registry_entry["source_type"],
        "collection_method": registry_entry["collection_method"],
        "access_status": status,
        "http_status_or_error": err or ("OK" if status == "HEALTHY" else "NOT_VERIFIED"),
        "last_attempt": float(h.get("last_attempt") or 0),
        "last_successful_fetch": float(h.get("last_ok") or 0),
        "last_published_item": h.get("last_published_item"),
        "items_retrieved": h.get("last_items"),
        "update_frequency": registry_entry.get("update_frequency", "daily"),
        "consecutive_failures": int(h.get("fail") or 0),
        "failure_reason": err if status in ("FAILED", "BLOCKED", "DEGRADED") else "",
        "fallback_source": fallbacks[0] if fallbacks else "",
        "evidence": redact_secret_text(h.get("last_note") or h.get("first_err") or ""),
    }


def build_health_report(
    health_state: dict[str, dict[str, Any]],
    *,
    now: float | None = None,
    stale_seconds: float = 24 * 3600,
) -> dict[str, Any]:
    """Generate an aggregate health report across the entire Source Registry."""
    registry = build_source_registry()
    rows = [evaluate_source_health(entry, health_state, now=now, stale_seconds=stale_seconds) for entry in registry]
    counts = {state: sum(1 for r in rows if r["access_status"] == state) for state in ACCESS_STATES}
    return {
        "total_sources": len(rows),
        "counts": counts,
        "rows": rows,
    }


def resolve_fallback_plan(source_id: str, health_state: dict[str, dict[str, Any]]) -> list[dict[str, str]]:
    """Return ordered fallback candidates for ``source_id``, annotated with current health."""
    chain = FALLBACK_CHAINS.get(source_id, [])
    plan: list[dict[str, str]] = []
    for cand in chain:
        cid = cand["source_id"]
        h = _lookup_health(cid, health_state)
        plan.append({
            **cand,
            "current_status": classify_access_status(h),
        })
    return plan


def summarize_fallback_execution(
    plan: list[dict[str, str]],
    attempted_ids: list[str],
    succeeded_ids: list[str],
    *,
    skipped_ids: list[str] | None = None,
    items_retrieved: int = 0,
    reason: str = "",
    timestamp: float | None = None,
) -> dict[str, Any]:
    """Distinguish configured, attempted, skipped, and succeeded fallback candidates."""
    configured_ids = [str(c.get("source_id") or "") for c in (plan or []) if c.get("source_id")]
    attempted = list(dict.fromkeys(str(x) for x in (attempted_ids or []) if x))
    succeeded = list(dict.fromkeys(str(x) for x in (succeeded_ids or []) if x))
    skipped = list(dict.fromkeys(str(x) for x in (skipped_ids or []) if x))
    return {
        "configured": configured_ids,
        "attempted": attempted,
        "skipped": skipped,
        "succeeded": succeeded,
        "configured_count": len(configured_ids),
        "attempted_count": len(attempted),
        "skipped_count": len(skipped),
        "succeeded_count": len(succeeded),
        "items_retrieved": int(items_retrieved or 0),
        "reason": redact_secret_text(reason)[:160],
        "at": float(timestamp if timestamp is not None else time.time()),
    }


def aggregate_fallback_telemetry(records: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Aggregate fallback execution telemetry across primary sources."""
    by_primary = dict(records or {})
    return {
        "chains_triggered": len(by_primary),
        "configured_total": sum(int(r.get("configured_count") or 0) for r in by_primary.values()),
        "attempted_total": sum(int(r.get("attempted_count") or 0) for r in by_primary.values()),
        "skipped_total": sum(int(r.get("skipped_count") or 0) for r in by_primary.values()),
        "succeeded_total": sum(int(r.get("succeeded_count") or 0) for r in by_primary.values()),
        "items_retrieved_total": sum(int(r.get("items_retrieved") or 0) for r in by_primary.values()),
        "by_primary": by_primary,
    }


def classify_content_nature(item: dict[str, Any]) -> str:
    """Distinguish official_statement vs press_report vs analysis_or_commentary."""
    dom = str(item.get("domain") or "").lower().removeprefix("www.") or _domain_of(str(item.get("link") or ""))
    title = str(item.get("title") or "").lower()
    if item.get("official") or any(dom == d or dom.endswith("." + d) for d in sources.OFFICIAL_DOMAINS):
        return "official_statement"
    if any(k in title for k in ("opinion", "commentary", "editorial", "analysis", "op-ed", "វិភាគ", "ទស្សនៈ")):
        return "analysis_or_commentary"
    return "press_report"


def build_provenance(
    item: dict[str, Any],
    *,
    initial_discovery_source: str = "",
    verification_source: str = "",
    original_document_url: str = "",
    retrieved_at: float | None = None,
) -> dict[str, Any]:
    """Build Source Verification & Provenance metadata without mutating item delivery fields."""
    link = str(item.get("link") or "")
    dom = str(item.get("domain") or _domain_of(link))
    nature = classify_content_nature(item)
    is_official = nature == "official_statement"
    if is_official:
        ver_status = "verified_official"
    elif verification_source or original_document_url:
        ver_status = "verified_with_official_doc"
    elif item.get("discovery") == "gdelt" or item.get("gnews"):
        ver_status = "aggregator_unverified"
    else:
        ver_status = "verified_press"

    return {
        "original_url": link,
        "published_at": item.get("published_at") or item.get("effective_published_at") or item.get("ts"),
        "published_raw": item.get("published_raw"),
        "retrieved_at": float(retrieved_at if retrieved_at is not None else item.get("discovered_at") or time.time()),
        "publisher_agency": str(item.get("source") or dom),
        "content_nature": nature,
        "initial_discovery_source": initial_discovery_source or str(item.get("discovery") or item.get("source") or dom),
        "verification_source": verification_source or (dom if is_official else ""),
        "verification_status": ver_status,
        "original_document_url": original_document_url or (link if is_official else ""),
    }


def build_coverage_matrix() -> list[dict[str, Any]]:
    """Evaluate topic coverage across configured sources and identify blind spots."""
    registry = build_source_registry()
    matrix: list[dict[str, Any]] = []
    for topic_id, spec in TOPIC_DEFINITIONS.items():
        matched = [r for r in registry if topic_id in r["topics"]]
        official_count = sum(1 for r in matched if r["source_type"] == "official")
        press_count = sum(1 for r in matched if r["source_type"] == "press")
        methods = sorted({r["collection_method"] for r in matched})
        countries = sorted({r["country"] for r in matched})
        configured_domains = {r["domain"] for r in matched}
        missing_domains = [d for d in spec["expected_domains"] if not any(cd == d or cd.endswith("." + d) for cd in configured_domains)]
        matrix.append({
            "topic_id": topic_id,
            "topic_label": spec["label"],
            "total_sources": len(matched),
            "official_sources": official_count,
            "press_sources": press_count,
            "collection_methods": methods,
            "countries": countries,
            "data_types": spec["data_types"],
            "missing_expected_domains": missing_domains,
            "coverage_risk": "HIGH" if official_count == 0 else ("MEDIUM" if missing_domains else "LOW"),
        })
    return matrix


def detect_dead_sources(
    health_state: dict[str, dict[str, Any]],
    *,
    now: float | None = None,
    min_consecutive_failures: int = 5,
    max_stale_hours: float = 72.0,
) -> list[dict[str, Any]]:
    """Identify chronically failing/stale endpoints and propose cross-check alternatives."""
    ts_now = float(now if now is not None else time.time())
    registry = build_source_registry()
    dead: list[dict[str, Any]] = []
    for entry in registry:
        row = evaluate_source_health(entry, health_state, now=ts_now, stale_seconds=max_stale_hours * 3600.0)
        status = row["access_status"]
        fails = row["consecutive_failures"]
        last_ok = row["last_successful_fetch"]
        stale_hours = round((ts_now - last_ok) / 3600.0, 1) if last_ok > 0 else None
        is_dead = (
            (status in ("FAILED", "BLOCKED") and fails >= min_consecutive_failures)
            or (status == "STALE" and (stale_hours is None or stale_hours >= max_stale_hours))
        )
        if not is_dead:
            continue
        dead.append({
            "source_id": entry["source_id"],
            "source_name": entry["source_name"],
            "source_type": entry["source_type"],
            "access_status": status,
            "consecutive_failures": fails,
            "stale_hours": stale_hours,
            "crosscheck_candidates": suggest_crosscheck_sources(entry["source_id"], registry=registry),
        })
    return dead


def suggest_crosscheck_sources(
    source_id: str,
    *,
    registry: list[dict[str, Any]] | None = None,
    limit: int = 5,
) -> list[dict[str, str]]:
    """Recommend independent sources covering the same topics from different origin groups."""
    reg = registry or build_source_registry()
    target = next((r for r in reg if r["source_id"] == source_id), None)
    if target is None:
        return []
    target_topics = set(target.get("topics") or [])
    target_group = target.get("independence_group")
    scored: list[tuple[int, dict[str, str]]] = []
    for cand in reg:
        if cand["source_id"] == source_id:
            continue
        if cand.get("independence_group") == target_group:
            continue
        overlap = len(target_topics & set(cand.get("topics") or []))
        if overlap <= 0:
            continue
        priority_bonus = 2 if cand.get("source_type") == "official" else (1 if cand.get("source_type") == "research" else 0)
        scored.append((overlap * 10 + priority_bonus, {
            "source_id": cand["source_id"],
            "source_name": cand["source_name"],
            "source_type": cand["source_type"],
            "independence_group": str(cand.get("independence_group") or ""),
        }))
    scored.sort(key=lambda pair: (-pair[0], pair[1]["source_id"]))
    return [item for _, item in scored[:limit]]


_FEED_LINK_RE = re.compile(
    r"<link\b[^>]*rel=[\"'][^\"']*alternate[^\"']*[\"'][^>]*>",
    re.IGNORECASE,
)
_HREF_RE = re.compile(r"href=[\"']([^\"']+)[\"']", re.IGNORECASE)
_TYPE_RE = re.compile(r"type=[\"']([^\"']+)[\"']", re.IGNORECASE)


def discover_candidate_endpoints(html_text: str, base_url: str) -> list[dict[str, str]]:
    """Extract RSS/Atom/JSON feed endpoints advertised in an HTML page (offline-safe)."""
    from urllib.parse import urljoin

    found: list[dict[str, str]] = []
    seen: set[str] = set()
    for tag in _FEED_LINK_RE.findall(str(html_text or "")):
        m_type = _TYPE_RE.search(tag)
        m_href = _HREF_RE.search(tag)
        if not m_type or not m_href:
            continue
        ctype = m_type.group(1).lower()
        if not any(k in ctype for k in ("rss", "atom", "xml", "feed+json", "application/json")):
            continue
        url = urljoin(base_url, m_href.group(1).strip())
        if url in seen or not url.startswith(("http://", "https://")):
            continue
        seen.add(url)
        found.append({"url": url, "content_type": ctype})
    return found
