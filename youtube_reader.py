"""Đọc tin video mới từ các kênh YouTube Campuchia qua YouTube Data API v3 chính thức (tuân thủ robots.txt)."""
from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone

import requests

log = logging.getLogger("newsbot")

YOUTUBE_API_BASE = "https://www.googleapis.com/youtube/v3"

YOUTUBE_NEWS_CHANNELS: tuple[dict, ...] = (
    # Lãnh đạo cấp cao, Người phát ngôn & Quốc hội Campuchia
    {"handle": "@Dr.Hunmanetofcambodia", "name": "Samdech Thipadei Hun Manet", "official": True, "lang": "km"},
    {"handle": "@hunsencambodia", "name": "Samdech Hun Sen", "official": True, "lang": "km"},
    {"handle": "@cambodiaroyalgovernmentspo2555", "name": "RGC Spokesperson Unit", "official": True, "lang": "km"},
    {"handle": "@SenateCambodia", "name": "Senate of Cambodia", "official": True, "lang": "km"},
    {"handle": "@NationalAssemblyOfCambodia", "name": "National Assembly of Cambodia", "official": True, "lang": "km"},
    # Quốc phòng, Nội vụ, Ngoại giao & Thông tin Campuchia
    {"handle": "@modgovkhm", "name": "Ministry of National Defence Cambodia", "official": True, "lang": "km"},
    {"handle": "@moi_news", "name": "Ministry of Interior Cambodia", "official": True, "lang": "km"},
    {"handle": "@mfaiccambodia769", "name": "MFAIC Cambodia", "official": True, "lang": "km"},
    {"handle": "@informationcambodia", "name": "Ministry of Information Cambodia", "official": True, "lang": "km"},
    # Kinh tế, Tài chính, Hải quan, Ngân hàng, Đầu tư & Thương mại Campuchia
    {"handle": "@mef_cambodia", "name": "MEF Cambodia", "official": True, "lang": "km"},
    {"handle": "@cambodiacustoms", "name": "GDCE Cambodia", "official": True, "lang": "km"},
    {"handle": "@nationalbankofcambodia3967", "name": "National Bank of Cambodia", "official": True, "lang": "km"},
    {"handle": "@cdc.cambodia", "name": "CDC Cambodia", "official": True, "lang": "km"},
    {"handle": "@MinistryofCommerceCambodia", "name": "Ministry of Commerce Cambodia", "official": True, "lang": "km"},
    # Đài Quốc gia & Báo lớn Campuchia
    {"handle": "@tvkcambodia", "name": "TVK Cambodia", "official": False, "lang": "km"},
    {"handle": "@freshnewsvideo", "name": "Fresh News", "official": False, "lang": "km"},
    {"handle": "@btvnewstv", "name": "BTV News Cambodia", "official": False, "lang": "km"},
    {"handle": "@ThmeyThmeyMedia", "name": "ThmeyThmey Media", "official": False, "lang": "km"},
    {"handle": "@cnctvcambodia", "name": "CNC TV Cambodia", "official": False, "lang": "km"},
    # Cơ quan & Đài Thái Lan (Quân đội, Ngoại giao, Truyền thông nhà nước)
    {"handle": "@royalthaiarmyRTA", "name": "Royal Thai Army", "official": False, "lang": "th"},
    {"handle": "@MFAThailandChannel", "name": "MFA Thailand", "official": False, "lang": "th"},
    {"handle": "@NBTWorldOfficial", "name": "NBT World", "official": False, "lang": "en"},
    {"handle": "@ThaiPBSWorld", "name": "Thai PBS World", "official": False, "lang": "en"},
)

_UPLOADS_PLAYLIST_CACHE: dict[str, str] = {}


def _parse_iso_ts(value: str | None) -> float | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return None


def resolve_uploads_playlist(handle: str, api_key: str, *, http_get=None, timeout: int = 15) -> str:
    """Tra cứu và cache playlist ID chứa video mới nhất của kênh theo @handle (tốn 1 unit/kênh)."""
    clean_handle = str(handle or "").strip()
    if not clean_handle or not api_key:
        return ""
    cached = _UPLOADS_PLAYLIST_CACHE.get(clean_handle)
    if cached:
        return cached
    getter = http_get or requests.get
    r = getter(
        f"{YOUTUBE_API_BASE}/channels",
        params={"part": "contentDetails", "forHandle": clean_handle, "key": api_key},
        timeout=timeout,
    )
    if getattr(r, "status_code", 0) != 200:
        raise RuntimeError(f"YouTube channels HTTP {getattr(r, 'status_code', '?')}")
    items = (r.json() or {}).get("items") or []
    if not items:
        return ""
    uploads = ((items[0].get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads") or ""
    if uploads:
        _UPLOADS_PLAYLIST_CACHE[clean_handle] = str(uploads)
    return str(uploads)


_YT_LIVESTREAM_MARKERS = (
    "ផ្សាយផ្ទាល់",
    "ផ្សាយបន្តផ្ទាល់",
    "livestream",
    "live stream",
    "watch live",
    "[live]",
    "(live)",
    "🔴 live",
)

_YT_GENERIC_AGENCY_TITLES = frozenset({
    "អ្នកនាំពាក្យរាជរដ្ឋាភិបាល",
    "rgc spokesperson unit",
    "fresh news",
    "tvk cambodia",
})

_YT_IMPORTANT_LIVESTREAM_MARKERS = (
    "ហ៊ុន ម៉ាណែត",
    "ហ៊ុន សែន",
    "hun manet",
    "hun sen",
    "ព្រំដែន",
    "border",
    "ceasefire",
    "ក្រសួងការពារជាតិ",
    "កងទ័ព",
    "military",
    "សេដ្ឋកិច្ច",
    "economy",
    "gdp",
    "adb",
    "world bank",
    "imf",
    "tariff",
    "ពន្ធ",
    "គយ",
)


def _is_noise_youtube_title(title: str, source_name: str, *, official: bool = False) -> bool:
    """Loại tiêu đề cụt chỉ có tên kênh/cơ quan và livestream thường (giữ livestream chính thức/trọng yếu)."""
    norm = " ".join(title.split()).casefold()
    if not norm or norm in ("private video", "deleted video"):
        return True
    if norm == source_name.casefold() or norm in _YT_GENERIC_AGENCY_TITLES:
        return True
    if any(marker in norm for marker in _YT_LIVESTREAM_MARKERS):
        return not (official or any(sig in norm for sig in _YT_IMPORTANT_LIVESTREAM_MARKERS))
    return False


def fetch_channel_videos(
    channel: dict,
    api_key: str,
    *,
    max_results: int = 10,
    http_get=None,
    timeout: int = 15,
) -> list[dict]:
    """Lấy danh sách video mới từ playlist uploads của một kênh YouTube (1 unit/kênh)."""
    if not api_key:
        return []
    handle = str(channel.get("handle") or "").strip()
    playlist_id = str(channel.get("uploads_playlist_id") or "").strip()
    if not playlist_id:
        playlist_id = resolve_uploads_playlist(handle, api_key, http_get=http_get, timeout=timeout)
    if not playlist_id:
        return []
    getter = http_get or requests.get
    r = getter(
        f"{YOUTUBE_API_BASE}/playlistItems",
        # contentDetails không tốn thêm quota (playlistItems.list vẫn 1 unit), cho giờ đăng thật của video
        params={"part": "snippet,contentDetails", "playlistId": playlist_id, "maxResults": int(max_results),
                "key": api_key},
        timeout=timeout,
    )
    if getattr(r, "status_code", 0) != 200:
        raise RuntimeError(f"YouTube playlistItems HTTP {getattr(r, 'status_code', '?')}")

    out: list[dict] = []
    source_name = str(channel.get("name") or handle or "YouTube").strip()
    official = bool(channel.get("official"))
    lang = str(channel.get("lang") or "km")
    for row in (r.json() or {}).get("items") or []:
        snip = row.get("snippet") or {}
        vid = str(((snip.get("resourceId") or {}).get("videoId")) or "").strip()
        title = str(snip.get("title") or "").strip()
        if not vid or _is_noise_youtube_title(title, source_name, official=official):
            continue
        link = f"https://www.youtube.com/watch?v={vid}"
        # snippet.publishedAt là lúc video được THÊM vào playlist; giờ đăng video nằm ở contentDetails.videoPublishedAt
        details = row.get("contentDetails") or {}
        pub_raw = str(details.get("videoPublishedAt") or snip.get("publishedAt") or "").strip()
        ts = _parse_iso_ts(pub_raw)
        desc = " ".join(str(snip.get("description") or "").split())[:500]
        item_id = hashlib.sha1(f"yt:{vid}".encode()).hexdigest()[:16]
        out.append({
            "id": item_id,
            "title": title,
            "desc": desc,
            "link": link,
            "real_link": link,
            "source": source_name,
            "domain": "youtube.com",
            "published_raw": pub_raw,
            "published_at": ts,
            "ts": ts,
            "lang": lang,
            "official": official,
            "gnews": False,
            "vn": False,
        })
    return out


def fetch_all_youtube_news(
    api_key: str,
    *,
    channels: tuple[dict, ...] = YOUTUBE_NEWS_CHANNELS,
    max_results: int = 8,
    http_get=None,
) -> list[dict]:
    """Gom video mới từ các kênh YouTube Campuchia; lỗi từng kênh không làm rơi các kênh khác."""
    if not str(api_key or "").strip():
        return []
    merged: list[dict] = []
    seen: set[str] = set()
    errors = 0
    quota_errors = 0
    for ch in channels:
        try:
            for it in fetch_channel_videos(ch, api_key, max_results=max_results, http_get=http_get):
                if it["link"] not in seen:
                    seen.add(it["link"])
                    merged.append(it)
        except Exception as exc:
            errors += 1
            msg = str(exc)
            if "HTTP 403" in msg or "HTTP 429" in msg or "quota" in msg.lower():
                quota_errors += 1
            log.warning("YouTube API %s lỗi: %s", ch.get("handle") or ch.get("name"), type(exc).__name__)
    if channels and (errors == len(channels) or (quota_errors > 0 and errors > len(channels) // 2)):
        raise RuntimeError(f"YouTube channels failed ({errors}/{len(channels)}, quota={quota_errors})")
    return merged
