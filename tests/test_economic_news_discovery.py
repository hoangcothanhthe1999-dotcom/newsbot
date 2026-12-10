"""Regression coverage for high-priority Cambodia economic-news discovery."""

from global_discovery import GDELT_QUERY


def test_gdelt_query_covers_development_finance_and_trade():
    query = GDELT_QUERY.casefold()
    for marker in (
        "adb cambodia",
        "asian development bank cambodia",
        "world bank cambodia",
        "imf cambodia",
        "cambodia economic outlook",
        "cambodia trade statistics",
        "cambodia exports",
        "cambodia imports",
        "cambodia total trade",
        "gdce cambodia",
    ):
        assert marker in query


def test_gdelt_query_covers_khmer_economic_terms():
    for marker in (
        "ធនាគារអភិវឌ្ឍន៍អាស៊ី",
        "ធនាគារពិភពលោក",
        "ប្រាក់កម្ចី",
        "ការនាំចេញ",
        "ការនាំចូល",
        "ស្ថិតិពាណិជ្ជកម្ម",
        "កំណើនសេដ្ឋកិច្ច",
    ):
        assert marker in GDELT_QUERY
