"""Global article discovery for Cambodia coverage.

Candidate discovery is intentionally separate from source reputation. This
module does not send messages or decide relevance; Newsbot's existing AI
relevance and event-deduplication pipeline remains authoritative.
"""
from __future__ import annotations

import hashlib
import time
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlencode, urlparse

import requests

import filter_rules
import item_time

GDELT_DOC_API = "https://api.gdeltproject.org/api/v2/doc/doc"
GDELT_QUERY = (
    '("Cambodia" OR "Cambodian" OR "Phnom Penh" OR "Hun Manet" OR "Hun Sen" '
    'OR "Cambodia Thailand" OR "Cambodia border" OR "Cambodia scam" '
    'OR "ADB Cambodia" OR "Asian Development Bank Cambodia" OR "World Bank Cambodia" '
    'OR "IMF Cambodia" OR "Cambodia economic outlook" OR "Cambodia GDP growth" '
    'OR "Cambodia trade statistics" OR "Cambodia exports" OR "Cambodia imports" '
    'OR "Cambodia total trade" OR "Cambodia customs trade" OR "GDCE Cambodia" '
    'OR "AIIB Cambodia" OR "Cambodia FDI" OR "CDC Cambodia investment" '
    'OR "Cambodia inflation" OR "Cambodia public debt" OR "National Bank of Cambodia" '
    'OR "កម្ពុជា" OR "កម្ពុជ" OR "ហ៊ុន ម៉ាណែត" '
    'OR "ក្រសួងការបរទេស" OR "ក្រសួងការពារជាតិ" OR "ព្រំដែនកម្ពុជា ថៃ" '
    'OR "ធនាគារអភិវឌ្ឍន៍អាស៊ី" OR "ធនាគារពិភពលោក" OR "ប្រាក់កម្ចី" '
    'OR "ការនាំចេញ" OR "ការនាំចូល" OR "ស្ថិតិពាណិជ្ជកម្ម" OR "កំណើនសេដ្ឋកិច្ច" '
    'OR "បទឈប់បាញ់" OR "ការឆបោកតាមអនឡាញ" '
    'OR "គយ និងរដ្ឋាករកម្ពុជា" OR "ធនាគារជាតិនៃកម្ពុជា" '
    'OR "กัมพูชา" OR "ฮุน มาเนต" OR "ชายแดนไทยกัมพูชา" '
    'OR "柬埔寨" OR "洪玛奈" OR "柬泰边境" '
    'OR "캄보디아" OR "훈 마넷" OR "カンボジア" OR "Cambodge" OR "Камбоджа")'
)

BING_NEWS_RSS_URL = "https://www.bing.com/news/search"
BING_NEWS_MARKETS = {
    "en": "en-US", "th": "th-TH", "zh": "zh-HK", "zh-tw": "zh-TW",
    "ko": "ko-KR", "ja": "ja-JP", "fr": "fr-FR", "ru": "ru-RU",
    "id": "id-ID", "ms": "ms-MY", "ar": "ar-SA",
}


def bing_news_url(query: str, lang: str = "en") -> str:
    """Build a Bing News RSS search URL; the bot still checks Bing robots.txt before fetching."""
    params = {
        "q": query,
        "format": "rss",
        "setmkt": BING_NEWS_MARKETS.get(lang, "en-US"),
    }
    return BING_NEWS_RSS_URL + "?" + urlencode(params)


def unwrap_bing_news_link(raw_url: str) -> str:
    """Unwrap Bing's RSS click URL to the publisher URL without making a redirect request."""
    try:
        parsed = urlparse(str(raw_url or "").strip())
        host = (parsed.hostname or "").lower()
        if host not in {"bing.com", "www.bing.com"} or parsed.path.lower() != "/news/apiclick.aspx":
            return str(raw_url or "")
        target = parse_qs(parsed.query).get("url", [""])[0]
        destination = urlparse(target)
        if destination.scheme not in {"http", "https"} or not destination.hostname:
            return ""
        if (destination.hostname or "").lower() in {"bing.com", "www.bing.com"}:
            return ""
        return target
    except (TypeError, ValueError):
        return ""


# Independent Google News editions. Khmer has no dedicated Google News
# edition in this project's EDITIONS map; Khmer-script searches therefore use
# the en-US edition as a query transport, not as a claim that results are English-only.
GOOGLE_NEWS_DISCOVERY_QUERIES = [
    ("en", '"Cambodia" OR "Cambodian" OR "Hun Manet" OR "Hun Sen" OR "Cambodia Thailand border" OR "Cambodia online scam" OR "កម្ពុជា"'),
    ("th", 'กัมพูชา OR ฮุน มาเนต OR ฮุน เซน OR ชายแดนไทยกัมพูชา OR สแกมเมอร์กัมพูชา'),
    ("zh", '柬埔寨 OR 洪玛奈 OR 洪森 OR 柬泰边境 OR 柬埔寨电信诈骗'),
    ("ko", '캄보디아 OR 훈 마넷 OR 훈 센 OR 캄보디아 태국 국경 OR 캄보디아 온라인 사기'),
    ("ja", 'カンボジア OR フン・マネット OR カンボジア タイ 国境 OR カンボジア 詐欺'),
    ("fr", 'Cambodge OR Hun Manet OR Hun Sen OR frontière Cambodge Thaïlande'),
    ("ru", 'Камбоджа OR Хун Манет OR граница Камбоджи и Таиланда'),
    ("id", 'Kamboja OR Hun Manet OR perbatasan Kamboja Thailand OR penipuan daring Kamboja'),
    ("ms", 'Kemboja OR Hun Manet OR sempadan Kemboja Thailand OR penipuan dalam talian'),
    ("ar", 'كمبوديا OR هون مانيت OR الحدود الكمبودية التايلاندية'),
    # National-level Thai political process can materially change the government and its regional posture.
    ("th", '"อภิปรายไม่ไว้วางใจ" OR "ลงมติไม่ไว้วางใจ" OR "ญัตติไม่ไว้วางใจ" OR "ลงมติไว้วางใจ" OR "ยุบสภา" OR "เลือกตั้งทั่วไป" OR "ปรับคณะรัฐมนตรี"'),
    ("en", 'Thailand "no-confidence vote" OR Thailand "vote of confidence" OR Thailand "dissolve parliament" OR Thailand "general election" OR Thailand "cabinet reshuffle" OR Thailand "prime minister resigns"'),
    ("zh", '泰国 不信任投票 OR 泰国 总理 信任投票 OR 泰国 解散国会 OR 泰国 大选 OR 泰国内阁 改组'),
]

# Search Khmer-language reporting as a separate query family. Google News does
# not expose a Khmer edition in the bot's EDITIONS map; these searches use
# en-US locale with Khmer-script terms so the query itself remains Khmer.
GOOGLE_NEWS_KHMER_DISCOVERY_QUERIES = [
    '"រាជរដ្ឋាភិបាលកម្ពុជា" OR "ក្រសួងការបរទេស" OR "ក្រសួងព័ត៌មាន"',
    '"ក្រសួងការពារជាតិ" OR "កងយោធពលខេមរភូមិន្ទ" OR "សន្តិសុខជាតិ"',
    '"ព្រំដែនកម្ពុជា ថៃ" OR "បទឈប់បាញ់" OR "កិច្ចប្រជុំ GBC" OR "កិច្ចប្រជុំ RBC"',
    '"ក្រសួងសេដ្ឋកិច្ច និងហិរញ្ញវត្ថុ" OR "ធនាគារជាតិនៃកម្ពុជា" OR "គយ និងរដ្ឋាករកម្ពុជា"',
    '"ក្រុមប្រឹក្សាអភិវឌ្ឍន៍កម្ពុជា" OR "ការវិនិយោគ" OR "តំបន់សេដ្ឋកិច្ចពិសេស" OR "វិទ្យាស្ថានជាតិស្ថិតិ"',
    '"ការឆបោកតាមអនឡាញ" OR "ការជួញដូរមនុស្ស" OR "ឧក្រិដ្ឋកម្មឆ្លងដែន"',
    '"ព្រះរាជក្រឹត្យ" OR "អនុក្រឹត្យ" OR "សេចក្តីប្រកាសព័ត៌មាន" OR "តែងតាំង"',
    '"កិច្ចសហប្រតិបត្តិការអន្តរជាតិ" OR "ទំនាក់ទំនងការទូត" OR "ជំនួយឥតសំណង" OR "ប្រាក់កម្ចី"',
]
GOOGLE_NEWS_DISCOVERY_QUERIES.extend(
    ("en", query) for query in GOOGLE_NEWS_KHMER_DISCOVERY_QUERIES
)

_LANGUAGE_CODES = {
    "english": "en", "thai": "th", "chinese": "zh", "simplified chinese": "zh",
    "traditional chinese": "zh-tw", "korean": "ko", "japanese": "ja",
    "khmer": "km", "french": "fr", "russian": "ru", "indonesian": "id",
    "malay": "ms", "arabic": "ar",
}


def _timestamp(value: object) -> int:
    value = str(value or "").strip()
    if not value:
        return 0
    try:
        parsed = datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            return 0
    return int(parsed.timestamp())


def normalize_gdelt_articles(payload):
    """Normalize GDELT DOC JSON records to the existing Newsbot item shape. `ts` is GDELT's
    first-seen timestamp, not a publisher-verified publication timestamp."""
    if not isinstance(payload, dict) or not isinstance(payload.get("articles"), list):
        raise TypeError("GDELT response has no articles array")
    items, seen = [], set()
    scan_now = time.time()
    for article in payload["articles"]:
        if not isinstance(article, dict):
            continue
        title = str(article.get("title") or "").strip()
        link = str(article.get("url") or "").strip()
        parsed = urlparse(link)
        if not title or parsed.scheme not in ("http", "https") or not parsed.hostname:
            continue
        if link in seen:
            continue
        seen.add(link)
        timestamp = _timestamp(article.get("seendate"))
        if timestamp <= 0:
            continue
        domain = str(article.get("domain") or parsed.hostname).lower().strip()
        raw_language = str(article.get("language") or "").strip().lower()
        item = {
            "id": hashlib.sha1(link.encode("utf-8")).hexdigest()[:16],
            "title": title,
            "link": link,
            "desc": "",
            "source": domain,
            "domain": domain,
            "ts": timestamp,
            "gnews": False,
            "vn": filter_rules.is_vn(domain),
            "lang": _LANGUAGE_CODES.get(raw_language, "unknown"),
            "discovery": "gdelt",
            "timestamp_type": "gdelt_seen",
        }
        # seendate = lúc GDELT chỉ mục thấy bài, KHÔNG phải giờ xuất bản: giữ làm mốc tuổi (giới hạn riêng, chặt hơn),
        # không thay bằng lúc bot quét để bài cũ mới được chỉ mục không biến thành tin mới.
        item_time.stamp_index_seen(item, timestamp, scan_now)
        items.append(item)
    return items


LAST_FETCH_ERROR = ""


def fetch_gdelt_articles(session=None):
    """Fetch a bounded recent candidate set; caller owns caching and health state."""
    global LAST_FETCH_ERROR
    LAST_FETCH_ERROR = ""
    client = session or requests
    response = client.get(
        GDELT_DOC_API,
        params={
            "query": GDELT_QUERY,
            "mode": "ArtList",
            "format": "json",
            # GDELT DOC 2.0 documents a hard maximum of 250 ArtList records.
            "maxrecords": 250,
            "sort": "DateDesc",
            "timespan": "24h",
        },
        headers={"User-Agent": "NewsbotGlobalDiscovery/1.0 (+public-news-index)"},
        timeout=(5, 30),
    )
    response.raise_for_status()
    try:
        payload = response.json()
    except ValueError:
        LAST_FETCH_ERROR = "non_json_http_200"
        return []   # GDELT đôi khi trả HTML/văn bản với mã 200
    return normalize_gdelt_articles(payload)
