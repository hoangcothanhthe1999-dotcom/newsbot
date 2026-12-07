"""Conservative regression tests for courtesy and routine Red Cross filtering."""
import importlib
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    sys.path.remove(ROOT)


def item(title, desc=""):
    return {"title": title, "desc": desc, "domain": "example.org", "source": "Example"}


@pytest.mark.parametrize(
    "title",
    [
        "Hun Sen sends congratulations to Lao counterpart on National Day",
        "Hun Sen congratulates Lao leader on unanimous National Day re-election",
        "Japan sends a congratulatory message to Cambodia on Independence Day",
        "ថ្នាក់ដឹកនាំផ្ញើសារអបអរសាទរថ្ងៃបុណ្យជាតិ",
        "ส่งสารแสดงความยินดีเนื่องในวันชาติ",
        "中国领导人向柬埔寨致贺电庆祝国庆",
        "Thủ tướng gửi thư cảm ơn nhân dịp Quốc khánh",
        "Hun Sen congratulates Lao leader on unanimous re-election",
    ],
)
def test_pure_ceremonial_courtesy_is_hard_dropped(bot, title):
    it = item(title)
    assert bot.is_pure_courtesy_title(it) is True
    assert bot.pre_decide(bot.CAMBO_TAG, it) is False
    assert bot.fallback_ok(it) is False


@pytest.mark.parametrize(
    "title",
    [
        "US congratulates Cambodia on cracking down on scams ahead of Khmer New Year",
        "Hun Manet congratulates Trump on re-election, asks for tariff relief",
        "Japan PM sends congratulatory message to Hun Manet, announces $200 million loan",
        "Thủ tướng Campuchia gửi thư cảm ơn Việt Nam hỗ trợ phân giới biên giới",
        "特朗普向洪玛奈致贺电 宣布下调柬埔寨关税",
        "Campuchia khánh thành nhà máy thủy điện mừng Quốc khánh",
        "The parties reached accordance with the investment agreement",
    ],
)
def test_courtesy_wording_does_not_drop_substantive_or_false_match_titles(bot, title):
    it = item(title)
    assert bot.is_pure_courtesy_title(it) is False
    assert bot.pre_decide(bot.CAMBO_TAG, it) is not False


def test_boss_confirmed_red_cross_hiv_aids_notice_is_dropped(bot):
    title = (
        "សម្តេចកិត្តិព្រឹទ្ធបណ្ឌិត ប៊ុន រ៉ានី ហ៊ុនសែន ប្រធានកាកបាទក្រហមកម្ពុជា "
        "ឆ្លើយតបមេរោគអេដស៍ ជំងឺអេដស៍ និងការអភិវឌ្ឍនៅកម្ពុជា"
    )
    it = item(title)
    assert bot.is_routine_red_cross_activity(it) is True
    assert bot.pre_decide(bot.CAMBO_TAG, it) is False


def test_boss_confirmed_thanks_letter_is_dropped(bot):
    it = item(
        "លិខិតថ្លែងអំណរគុណរបស់សម្តេច ហ៊ុន សែន ជូនប្រធានព្រឹទ្ធសភានៃសាធារណរដ្ឋ"
    )
    assert bot.is_pure_courtesy_title(it) is True
    assert bot.pre_decide(bot.CAMBO_TAG, it) is False


def test_fuel_price_story_is_kept_by_ai_fallback(bot):
    it = item("Fuel prices drop in Cambodia starting today")
    assert bot.pre_decide(bot.CAMBO_TAG, it) is not False
    assert bot.fallback_ok(it) is True


def test_international_tourist_arrival_statistics_survive_hard_drop_gate(bot):
    it = item(
        "Cambodia's international tourist arrivals plunge 42.6 per cent to 2.72 million in Jan-Oct 2026"
    )
    assert bot.pre_decide(bot.CAMBO_TAG, it) is None
    assert bot.fallback_ok(it) is True


def test_courtesy_headline_with_substantive_excerpt_goes_to_ai(bot):
    it = item(
        "Japan sends a congratulatory message to Hun Manet on National Day",
        "The message also announces a new $200 million loan for Cambodia.",
    )
    assert bot.is_pure_courtesy_title(it) is False
    assert bot.pre_decide(bot.CAMBO_TAG, it) is not False


def test_zero_width_characters_do_not_bypass_courtesy_filter(bot):
    it = item("Hun Sen sends greetings\u200b on National Day")
    assert bot.is_pure_courtesy_title(it) is True
    assert bot.pre_decide(bot.CAMBO_TAG, it) is False


@pytest.mark.parametrize(
    "title",
    [
        "Red Cross holds a blood donation drive in Phnom Penh",
        "Cambodian Red Cross organizes a charity fundraising event",
        "កាកបាទក្រហមកម្ពុជារៀបចំកម្មវិធីបរិច្ចាគឈាម",
    ],
)
def test_routine_red_cross_activity_is_hard_dropped(bot, title):
    it = item(title)
    assert bot.is_routine_red_cross_activity(it) is True
    assert bot.pre_decide(bot.CAMBO_TAG, it) is False
    assert bot.fallback_ok(it) is False


@pytest.mark.parametrize(
    "title",
    [
        "Red Cross visits Cambodian prisoners of war held in Thailand",
        "ICRC visits 18 Cambodian soldiers detained by Thailand",
        "Cambodian Red Cross donates relief supplies to Cambodian soldiers",
        "កាកបាទក្រហមអន្តរជាតិចុះសួរសុខទុក្ខទាហានកម្ពុជាដែលថៃឃុំខ្លួន",
        "Cambodian Red Cross distributes relief to displaced border villagers",
    ],
)
def test_red_cross_security_and_border_reporting_is_not_hard_dropped(bot, title):
    it = item(title)
    if title.startswith("ICRC "):
        assert "icrc" in bot.RED_CROSS_MARKERS
        assert any(marker in (it["title"] + " " + it["desc"]).casefold()
                   for marker in bot.RED_CROSS_MARKERS)
    assert bot.is_routine_red_cross_activity(it) is False
    assert bot.pre_decide(bot.CAMBO_TAG, it) is not False
    assert bot.fallback_ok(it) is True


def test_golden_sets_have_stable_unique_ids_and_expected_sizes():
    expected = {"golden_set.jsonl": 38, "golden_holdout.jsonl": 10}
    for filename, expected_count in expected.items():
        path = os.path.join(ROOT, "golden", filename)
        with open(path, encoding="utf-8") as handle:
            rows = [json.loads(line) for line in handle if line.strip()]
        ids = [row["id"] for row in rows]
        assert len(rows) == expected_count
        assert len(ids) == len(set(ids))


def test_no_keep_labeled_golden_item_is_hard_dropped_by_pre_decide(bot):
    for filename in ("golden_set.jsonl", "golden_holdout.jsonl"):
        path = os.path.join(ROOT, "golden", filename)
        with open(path, encoding="utf-8") as handle:
            rows = [json.loads(line) for line in handle if line.strip()]
        for row in rows:
            if row["label"] != "keep":
                continue
            item_data = {
                "id": row["id"],
                "title": row["title"],
                "desc": row.get("desc", ""),
                "domain": row["domain"],
                "source": row["domain"],
                "link": "",
            }
            assert bot.pre_decide(bot.CAMBO_TAG, item_data) is not False, (
                f"hard gate dropped keep-labeled golden item {row['id']}: {row['title']}"
            )

def test_senate_committee_congratulatory_letter_on_cultural_heritage_is_dropped(bot):
    it = item(
        "សារលិខិតអបអរសាទររបស់លោកជំទាវបណ្ឌិត ចាន់ សុទ្ធាវី ប្រធានគណៈកម្មការទី៦ព្រឹទ្ធសភា "
        "ជូនរាជរដ្ឋាភិបាល និងប្រជាជនកម្ពុជា ដែល អាពាហ៍ពិពាហ៍ខ្មែរ ត្រូវបានទទួលស្គាល់ជាបេតិកភណ្ឌ"
    )
    assert bot.is_pure_courtesy_title(it) is True
    assert bot.pre_decide(bot.CAMBO_TAG, it) is False
    assert bot.fallback_ok(it) is False


@pytest.mark.parametrize(
    "title",
    [
        (
            "Cambodian National Police warns citizens to stay vigilant against "
            "fraudulent recruitment for overseas jobs promising high salaries"
        ),
        (
            "Cambodian authorities urge the public to be vigilant about fake overseas "
            "job offers and recruitment scams"
        ),
        (
            "ព្រមានប្រជាពលរដ្ឋឱ្យប្រុងប្រយ័ត្នចំពោះការជ្រើសរើសពលករទៅធ្វើការនៅក្រៅប្រទេស "
            "ដោយសន្យាប្រាក់ខែខ្ពស់"
        ),
    ],
)
def test_generic_overseas_recruitment_warning_is_dropped(bot, title):
    it = item(title)
    assert bot.is_generic_recruitment_warning(it) is True
    assert bot.pre_decide(bot.CAMBO_TAG, it) is False
    assert bot.fallback_ok(it) is False


@pytest.mark.parametrize(
    "title",
    [
        "Cambodian police rescue 32 workers from an overseas recruitment scam",
        "Cambodia opens an investigation into a cross-border recruitment fraud network",
        "Cambodia adopts new licensing rules for overseas recruitment agencies",
        "Official statistics show 240 Cambodian workers repatriated after recruitment fraud",
    ],
)
def test_substantive_recruitment_developments_are_not_generic_warnings(bot, title):
    it = item(title)
    assert bot.is_generic_recruitment_warning(it) is False
