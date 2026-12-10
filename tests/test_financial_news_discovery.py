"""Coverage tests for Cambodia development-finance discovery queries."""
from sources import TOPICS


def test_english_queries_cover_multilateral_development_finance():
    queries = TOPICS["campuchia"]["gnews_en"]
    joined = " ".join(queries).lower()
    for term in (
        "adb cambodia approved loan",
        "adb cambodia financing",
        "siem reap ring road adb",
        "cambodia aiib co-financing",
        "world bank cambodia approved loan grant",
        "jica cambodia grant project",
    ):
        assert term in joined


def test_thai_and_chinese_queries_cover_development_finance():
    thai = " ".join(TOPICS["campuchia"]["gnews_th"])
    chinese = " ".join(TOPICS["campuchia"]["gnews_zh"])
    assert "ADB กัมพูชา เงินกู้" in thai
    assert "กัมพูชา เงินทุน ADB" in thai
    assert "柬埔寨 亚行 贷款" in chinese
    assert "柬埔寨 亚洲开发银行 融资" in chinese
