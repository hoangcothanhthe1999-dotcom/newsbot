import inspect

import bot
from sources import TOPICS


def _story(title, desc="", link="https://freshnews.com.kh/internationalnews/450839-2026-12-13-12-19-44-247"):
    return {
        "id": "068a7336",
        "title": title,
        "desc": desc,
        "domain": "freshnews.com.kh",
        "source": "Fresh News",
        "official": False,
        "ts": 1_797_141_584,
        "link": link,
        "lang": "km",
    }


def test_freshnews_international_trump_cuba_is_dropped_by_pre_decide():
    story = _story(
        "ប្រធានាធិបតីអាមេរិក ដូណាល់ ត្រាំ ថាមិនទាន់ពិចារណាប្រើកម្លាំងយោធាលើប្រទេសគុយបា នៅឡើយទេ",
        "",
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False
    for tag in bot.REGION_TAGS:
        assert bot.pre_decide(tag, story) is False


def test_freshnews_international_mentioning_cambodia_is_not_blocked():
    story = _story(
        "ប្រធានាធិបតីអាមេរិក ពិភាក្សាបញ្ហាសន្តិសុខជាមួយកម្ពុជា",
        "Washington and Phnom Penh discussed regional security.",
        link="https://freshnews.com.kh/internationalnews/450900-2026-12-13",
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False


def test_freshnews_international_mentioning_thailand_is_not_blocked():
    story = _story(
        "ថៃ បញ្ជាទិញប្រព័ន្ធការពារដែនអាកាសថ្មី",
        "Thailand approved a new air defense procurement package.",
        link="https://freshnews.com.kh/internationalnews/450901-2026-12-13",
    )
    assert bot.pre_decide(TOPICS["vukhi"]["name"], story) is not False


def test_ai_prompt_explicitly_drops_pure_international_news_on_kh_outlets():
    src = inspect.getsource(bot.ai_relevant)
    assert "Tin quốc tế thuần túy" in src and "báo Campuchia .kh" in src
