"""Nguồn chính thức (OFFICIAL_SITES) lỗi liên tục phải có đường bù Google News `site:<tên miền>`,
giống các nguồn nằm trong `feeds` của chủ đề. Trước đây topic_gnews chỉ duyệt t["feeds"] nên MEF / Nội vụ /
Bộ Công chính… (403, timeout 2/2 run mỗi ngày) không bao giờ có đường bù."""
import importlib
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MEF = "src:https://mef.gov.kh/"


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_abcDEF")
    monkeypatch.setenv("DECISIONS_FILE", str(tmp_path / "d.jsonl"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    mod.STATE["health"].pop(MEF, None)
    yield mod
    mod.STATE["health"].pop(MEF, None)
    sys.path.remove(ROOT)


def _site_queries(urls, domain):
    return [u for u in urls if f"site%3A{domain}" in u]


def test_nguon_chinh_thuc_loi_co_truy_van_site(bot):
    assert MEF in bot.official_urls()   # tiên quyết: MEF là nguồn chính thức của chủ đề Campuchia
    bot.mark_fail(MEF, "HTTP 403 (bị từ chối)")
    bot.mark_fail(MEF, "HTTP 403 (bị từ chối)")
    assert bot.is_unhealthy(MEF)
    assert _site_queries(bot.topic_gnews("campuchia"), "mef.gov.kh")


def test_nguon_chinh_thuc_khoe_khong_them_truy_van(bot):
    assert not _site_queries(bot.topic_gnews("campuchia"), "mef.gov.kh")


@pytest.mark.parametrize(
    ("source", "domain"),
    [
        ("src:https://www.mpwt.gov.kh/", "mpwt.gov.kh"),
        ("src:https://www.interior.gov.kh/en", "interior.gov.kh"),
        ("src:https://immigration.gov.kh/", "immigration.gov.kh"),
        ("src:https://misti.gov.kh/", "misti.gov.kh"),
        ("src:https://www.mod.go.th/", "mod.go.th"),
        ("src:https://www.thailand.go.th/", "thailand.go.th"),
        ("src:https://kh.usembassy.gov/", "kh.usembassy.gov"),
    ],
)
def test_blocked_official_sources_get_dynamic_site_fallback(bot, source, domain):
    assert source in bot.official_urls()
    bot.mark_fail(source, "robots blocked")
    bot.mark_fail(source, "robots blocked")
    assert bot.is_unhealthy(source)
    assert _site_queries(bot.topic_gnews("campuchia"), domain)


def test_nguon_chinh_thuc_loi_mot_lan_chua_them(bot):
    bot.mark_fail(MEF, "HTTP 403 (bị từ chối)")
    assert not bot.is_unhealthy(MEF)
    assert not _site_queries(bot.topic_gnews("campuchia"), "mef.gov.kh")


# ---- đường bù phải THỰC SỰ tới người nhận: scope_ok không được chặn bài theo tên miền.
# Metadata uy tín chỉ phục vụ nhận diện nguồn, không phải danh sách cho phép.
SCOPE = {"vn": True, "intl": True, "trusted": True}


def _gnews_item(domain):
    return {"vn": False, "gnews": True, "domain": domain, "title": "Cambodia ministry statement", "source": domain,
            "link": "https://news.google.com/rss/articles/x", "desc": "", "ts": 0}


@pytest.mark.parametrize("domain", ["mef.gov.kh", "interior.gov.kh", "mpwt.gov.kh", "immigration.gov.kh"])
def test_tin_gnews_cua_trang_chinh_thuc_campuchia_qua_scope(bot, domain):
    assert bot.scope_ok(_gnews_item(domain), SCOPE)


@pytest.mark.parametrize(
    "domain",
    [
        "random-blog.example",
        "evilmef.gov.kh",
        "mef.gov.kh.evil.example",
        "adb.org.evil.example",
        "worldbank.org.evil.example",
        "asean.org.evil.example",
        "opendevelopmentcambodia.net",
    ],
)
def test_tin_gnews_nguon_chua_xac_minh_hoac_domain_gia_ma_van_duoc_thu_thap(bot, domain):
    assert bot.scope_ok(_gnews_item(domain), SCOPE)


@pytest.mark.parametrize(
    "domain",
    [
        "mod.go.th",
        "thaigov.go.th",
        "thailand.prd.go.th",
        "kh.usembassy.gov",
        "asean.org",
        "adb.org",
        "worldbank.org",
        "bot.or.th",
    ],
)
def test_tin_gnews_tu_nguon_chinh_thuc_quoc_te_qua_scope(bot, domain):
    assert bot.scope_ok(_gnews_item(domain), SCOPE)


def test_cai_dat_trusted_khong_anh_huong_quyen_thu_thap(bot):
    item = _gnews_item("random-blog.example")
    assert bot.scope_ok(item, {"vn": True, "intl": True, "trusted": False})
    assert bot.scope_ok(item, {"vn": True, "intl": True, "trusted": True})



@pytest.mark.parametrize(
    ("source", "domain"),
    [
        (MEF, "mef.gov.kh"),
        ("src:https://www.interior.gov.kh/en", "interior.gov.kh"),
        ("src:https://www.bot.or.th/", "bot.or.th"),
    ],
)
def test_keyword_only_chat_gets_official_site_fallback_after_two_failures(bot, source, domain):
    bot.STATE["health"].clear()
    chat = {
        "scope": {"intl": True},
        "langs": [],
        "topics": [],
        "keywords": ["Cambodia border"],
        "sources": [],
    }

    bot.mark_fail(source, "HTTP 403 (bị từ chối)")
    assert not _site_queries(bot.chat_urls(chat), domain)

    bot.mark_fail(source, "HTTP 403 (bị từ chối)")
    assert _site_queries(bot.chat_urls(chat), domain)


def test_non_official_odc_aggregator_does_not_get_official_site_fallback(bot):
    bot.STATE["health"].clear()
    source = "src:https://opendevelopmentcambodia.net/en/public_announcement_source/government"
    chat = {
        "scope": {"intl": True},
        "langs": [],
        "topics": [],
        "keywords": ["Cambodia border"],
        "sources": [],
    }
    bot.mark_fail(source, "HTTP 403 (bị từ chối)")
    bot.mark_fail(source, "HTTP 403 (bị từ chối)")
    assert not _site_queries(bot.chat_urls(chat), "opendevelopmentcambodia.net")
