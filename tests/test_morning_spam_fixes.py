"""Kiểm thử hồi quy FAIL -> FIX -> PASS cho sự cố xả tin rác sáng 16/12/2026."""
from types import SimpleNamespace

import pytest

import bot
import filter_rules
import youtube_reader


@pytest.fixture(autouse=True)
def _legacy_morning_format(monkeypatch):
    """Các kiểm thử này đo cách xả tin đêm cũ (MORNING_DIGEST=0); bản tin sáng gom: tests/test_morning_digest.py."""
    monkeypatch.setenv("MORNING_DIGEST", "0")


def test_youtube_reader_drops_livestreams_and_generic_agency_titles():
    youtube_reader._UPLOADS_PLAYLIST_CACHE.clear()

    def fake_get(_url, params=None, timeout=15):
        return SimpleNamespace(
            status_code=200,
            json=lambda: {
                "items": [
                    {
                        "snippet": {
                            "title": "ទូរទស្សន៍ព័ត៌មាន Fresh News ផ្សាយផ្ទាល់៖ កម្មវិធីសិល្បៈ និងកីឡា",
                            "description": "Live stream",
                            "publishedAt": "2026-12-16T00:00:00Z",
                            "resourceId": {"videoId": "live1"},
                        }
                    },
                    {
                        "snippet": {
                            "title": "ទូរទស្សន៍ព័ត៌មាន Fresh News ផ្សាយផ្ទាល់៖ សម្តេចមហាបវរធិបតី ហ៊ុន ម៉ាណែត ថ្លែងសុន្ទរកថាបើកសន្និសីទសេដ្ឋកិច្ច",
                            "description": "Important PM speech live stream",
                            "publishedAt": "2026-12-16T00:00:00Z",
                            "resourceId": {"videoId": "live_important"},
                        }
                    },
                    {
                        "snippet": {
                            "title": "អ្នកនាំពាក្យរាជរដ្ឋាភិបាល",
                            "description": "",
                            "publishedAt": "2026-12-16T00:00:00Z",
                            "resourceId": {"videoId": "gen1"},
                        }
                    },
                    {
                        "snippet": {
                            "title": "ADB backs $74 million climate-resilient road project in Cambodia",
                            "description": "Official announcement",
                            "publishedAt": "2026-12-16T00:00:00Z",
                            "resourceId": {"videoId": "ok1"},
                        }
                    },
                ]
            },
        )

    ch = {
        "handle": "@freshnewsvideo",
        "name": "Fresh News",
        "uploads_playlist_id": "UU_TEST_1",
        "official": False,
        "lang": "km",
    }
    items = youtube_reader.fetch_channel_videos(ch, "fake-key", http_get=fake_get)
    assert [it["title"] for it in items] == [
        "ទូរទស្សន៍ព័ត៌មាន Fresh News ផ្សាយផ្ទាល់៖ សម្តេចមហាបវរធិបតី ហ៊ុន ម៉ាណែត ថ្លែងសុន្ទរកថាបើកសន្និសីទសេដ្ឋកិច្ច",
        "ADB backs $74 million climate-resilient road project in Cambodia",
    ]

    official_ch = {
        "handle": "@Dr.Hunmanetofcambodia",
        "name": "Samdech Thipadei Hun Manet",
        "uploads_playlist_id": "UU_TEST_2",
        "official": True,
        "lang": "km",
    }
    official_items = youtube_reader.fetch_channel_videos(official_ch, "fake-key", http_get=fake_get)
    assert any(it["link"].endswith("live1") for it in official_items)


def test_youtube_non_cambodia_gov_channels_are_not_marked_official():
    by_name = {ch["name"]: ch for ch in youtube_reader.YOUTUBE_NEWS_CHANNELS}
    for name in ("NBT World", "Royal Thai Army", "MFA Thailand", "TVK Cambodia"):
        assert by_name[name]["official"] is False


def test_clear_non_news_noise_blocks_morning_spam_without_blocking_cambodia_news():
    spam_items = [
        {
            "title": "Thai Defence Ministry issues 11 social media rules for troops, bans feeding secrets into unapproved AI tools",
            "desc": "Thai defence personnel must keep sensitive data out of unapproved AI tools.",
        },
        {
            "title": "Foreign minister says more than 20 Thais recruited as mercenaries for Russia",
            "desc": "Foreign Affairs Minister Sihasak Phuangketkeow confirmed Thai nationals recruited for Russia.",
        },
        {
            "title": "THAILAND APPROVES THB450 MULTI-ENTRY TOURIST FEE WITH INSURANCE",
            "desc": "Tourism fee update in Thailand.",
        },
        {
            "title": "Tech rally lifts Asian stocks at start of week",
            "desc": "Asian equities rose led by semiconductor shares.",
        },
        {
            "title": "ทรัมป์ฉลุยดีลใหญ่เวียดนาม! ซื้อโบอิง-ยุทโธปกรณ์-ยกเลิกภาษี",
            "desc": "US Vietnam trade deal update.",
        },
    ]
    for it in spam_items:
        assert filter_rules.is_clear_non_news_noise(it) is True, f"Should drop: {it['title']}"

    valid_items = [
        {
            "title": "ADB backs $74 million climate-resilient road project in Cambodia's Siem Reap",
            "desc": "ADB financing for Cambodia infrastructure.",
        },
        {
            "title": "Cambodia-Thailand border ceasefire talks resume in Sa Kaeo",
            "desc": "Border committee meeting between Thailand and Cambodia.",
        },
    ]
    for it in valid_items:
        assert filter_rules.is_clear_non_news_noise(it) is False, f"Must keep: {it['title']}"


def test_morning_queue_sends_excess_as_compact_list(monkeypatch):
    """Chủ repo chốt 17/12/2026: quá trần thì phần dư gửi dạng gọn, không bỏ âm thầm (trước đây bỏ 10/35 tin)."""
    monkeypatch.setattr(bot, "save_state", lambda: None)
    monkeypatch.setattr(bot, "drop_irrelevant", lambda entries, held=None: (list(entries), []))
    monkeypatch.setattr(bot, "news_target", lambda cid: cid)
    monkeypatch.setattr(bot, "claim_send", lambda *_a, **_k: True)
    monkeypatch.setattr(bot, "complete_send_claim", lambda *_a, **_k: None)
    monkeypatch.setattr(bot, "store_item", lambda *_a, **_k: None)
    monkeypatch.setattr(bot, "trace", lambda *_a, **_k: None)
    monkeypatch.setattr(bot, "item_tier", lambda _it: 2)
    monkeypatch.setattr(bot, "is_border_news", lambda _it: False)
    monkeypatch.setattr(bot, "is_priority_economic_item", lambda _it: False)
    monkeypatch.setattr(
        bot,
        "translate_titles",
        lambda items: {it.update(title_vi=f"Tin {it['id']}") or it["id"] for it in items},
    )
    sent_items = []
    monkeypatch.setattr(
        bot,
        "format_item_batch_groups_marked",
        lambda entries, want_summary=False, **_k: [("day du" if want_summary else "gon", list(entries))] if entries else [],
    )
    messages = []
    monkeypatch.setattr(
        bot,
        "send",
        lambda _to, msg, **kwargs: messages.append((msg, kwargs.get("silent"))) or {"message_id": 1},
    )
    orig_complete = bot.complete_send_claim
    monkeypatch.setattr(
        bot,
        "complete_send_claim",
        lambda cs, it, now: (sent_items.append(it["id"]), orig_complete(cs, it, now)),
    )

    cs = {"_id": "123", "sent": {}, "titles": [], "pending": {}}
    entries = []
    for idx in range(35):
        it = {
            "id": f"q-{idx}",
            "title": f"Cambodia story {idx}",
            "link": f"https://example.com/{idx}",
            "real_link": f"https://example.com/{idx}",
            "source": "Example",
            "ts": 1_700_000_000.0 + idx,
            "desc": "Cambodia news",
        }
        entries.append((it, {"campuchia"}))
        cs["pending"][it["id"]] = {"item": it, "tags": ["campuchia"], "queued_at": 1_700_000_000.0}

    bot.deliver_deferred("123", cs, entries, 1_700_010_000.0)
    assert messages == [("day du", True), ("gon", True)]
    assert len(sent_items) == len(set(sent_items)) == 35
    # tin ưu tiên (ở đây: mới nhất) nằm trong phần đầy đủ, phần dư đi sau
    assert set(sent_items[bot.MORNING_QUEUE_MAX_SEND:]) == {f"q-{i}" for i in range(10)}
    assert cs["pending"] == {}
