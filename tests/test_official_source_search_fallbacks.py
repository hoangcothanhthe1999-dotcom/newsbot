"""Regression tests for official ministry source discovery fallbacks.

These tests are offline and do not access Telegram, production state, or external services.
"""
from sources import TOPICS


def test_blocked_or_unreadable_official_domains_have_cambodia_scoped_search_fallbacks():
    queries = TOPICS["campuchia"]["gnews_en"]
    grouped = next(
        query for query in queries
        if "site:mef.gov.kh" in query
        and "site:interior.gov.kh" in query
        and "site:mod.gov.kh" in query
        and "site:mpwt.gov.kh" in query
        and "site:akp.gov.kh" in query
    )
    assert grouped.startswith("Cambodia ")
    assert " OR " in grouped


def test_thai_official_financial_sources_have_cambodia_scoped_search_fallback():
    queries = TOPICS["campuchia"]["gnews_en"]
    query = next(
        query for query in queries
        if "site:bot.or.th" in query and "site:amlo.go.th" in query
    )
    assert query.startswith("Cambodia ")
