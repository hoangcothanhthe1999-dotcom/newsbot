"""Regression coverage for non-news calendar posts observed in the production ledger."""
import bot


def _calendar_story(title):
    return {
        "id": "calendar-only-post",
        "title": title,
        "desc": "",
        "domain": "t.me",
        "source": "Ministry of National Defence Cambodia",
        "official": True,
        "ts": 1_795_000_000,
        "link": "https://t.me/modgovkhm/8257",
        "lang": "km",
    }


def _date_title():
    return (
        "\u1790\u17d2\u1784\u17c3\u1785\u1793\u17d2\u1791 \u17e6\u179a\u17c4\u1785 "
        "\u1781\u17c2\u1780\u178f\u17d2\u178f\u17b7\u1780 \u1786\u17d2\u1793\u17b6\u17c6\u1798\u1798\u17b8 "
        "\u17a2\u178a\u17d2\u178b\u179f\u17d0\u1780 \u1796\u17bb\u1791\u17d2\u1792\u179f\u1780\u179a\u17b6\u1787 "
        "\u17e2\u17e5\u17e7\u17e0 \u178f\u17d2\u179a\u17bc\u179c\u1793\u17b9\u1784\u1790\u17d2\u1784\u17c3\u1791\u17b8\u17e3\u17e0 "
        "\u1781\u17c2\u179c\u17b7\u1785\u17d2\u1786\u17b7\u1780\u17b6 \u1786\u17d2\u1793\u17b6\u17c6\u17e2\u17e0\u17e2\u17e6"
    )


def test_standalone_khmer_buddhist_and_gregorian_date_is_not_news():
    assert bot.is_calendar_only_title(_calendar_story(_date_title())) is True


def test_news_headline_containing_the_same_calendar_date_is_not_dropped_by_guard():
    story = _calendar_story(_date_title() + " \u1780\u17d2\u179a\u179f\u17bd\u1784\u1780\u17b6\u179a\u1796\u17b6\u179a\u1787\u17b6\u178f\u17b7\u1794\u17d2\u179a\u1780\u17b6\u179f\u1796\u17d0\u178f\u17cc\u1798\u17b6\u1793\u1790\u17d2\u1798\u17b8")
    assert bot.is_calendar_only_title(story) is False


def test_calendar_only_post_is_dropped_before_ai_for_any_topic(monkeypatch):
    story = _calendar_story(_date_title())
    monkeypatch.setattr(
        bot,
        "ai_relevant",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("AI should not be called")),
    )
    kept, dropped = bot.drop_irrelevant([(story, {bot.CAMBO_TAG})])
    assert kept == []
    assert dropped == [story]
