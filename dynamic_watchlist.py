"""Event-Driven Dynamic Watchlist for primary international/official sources.

Detects forward-looking or active international/legal/diplomatic event signals
in approved NewsBot articles, maps them to verified official institution portals
or cited authoritative URLs, tracks page/PDF link diffs with adaptive polling
and TTL expiration, and runs safely in shadow/intelligence mode by default.
"""
from __future__ import annotations

import hashlib
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

DEFAULT_TTL_SECONDS = 14 * 86400
MAX_TTL_SECONDS = 30 * 86400
POST_EVENT_GRACE_SECONDS = 7 * 86400
MAX_WATCHLIST_ENTRIES = 15
MAX_CHECKS_PER_CYCLE = 2
# Must cover a whole page of relevant links: a smaller cap made old links reappear as "new" on every poll.
MAX_SEEN_LINKS = 500
MAX_TWO_HOP_PER_PARENT = 3
BLOCKED_RETRY_SECONDS = 7 * 86400
MAX_ERROR_BACKOFF_SECONDS = 86400

_TRACKING_PARAMS = frozenset({
    "fbclid", "gclid", "mc_cid", "mc_eid", "ref", "source",
})

_TRUSTED_TLDS = (".int", ".gov", ".gov.kh", ".edu")
_DISCOVERY_TRUSTED_TLDS = _TRUSTED_TLDS + (".org",)
_UNTRUSTED_ORG_DOMAINS = frozenset({"wikipedia.org", "wikimedia.org", "archive.org", "change.org", "wordpress.org"})
_BROAD_INSTITUTIONS = frozenset({"ASEAN", "UNESCO_WHC", "WTO", "UN_OHCHR"})
_DOC_EXT_RE = re.compile(r"\.(?:pdf|docx?|rtf)(?:$|\?)", re.IGNORECASE)
_TWO_HOP_CORE_RE = re.compile(r"(?:cambodia|thailand|\b\d{2}msp\b)", re.IGNORECASE)
_STOPWORDS = frozenset({
    "cambodia", "will", "attend", "upcoming", "meeting", "session", "with", "from",
    "that", "this", "states", "parties", "official", "report", "news", "next", "month",
})

_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6,
    "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
_MON_PAT = "|".join(_MONTHS)
_RANGE_CROSS_MONTH_RE = re.compile(
    rf"\b(\d{{1,2}})\s+({_MON_PAT})\s*(?:to|[-–—])\s*(\d{{1,2}})\s+({_MON_PAT}),?\s*(20\d{{2}})\b",
    re.IGNORECASE,
)
_RANGE_SAME_MONTH_DM_RE = re.compile(
    rf"\b(\d{{1,2}})\s*(?:to|[-–—])\s*(\d{{1,2}})\s+({_MON_PAT}),?\s*(20\d{{2}})\b",
    re.IGNORECASE,
)
_RANGE_SAME_MONTH_MD_RE = re.compile(
    rf"\b({_MON_PAT})\s+(\d{{1,2}})\s*(?:to|[-–—])\s*(\d{{1,2}}),?\s*(20\d{{2}})\b",
    re.IGNORECASE,
)
_SINGLE_DMY_RE = re.compile(rf"\b(\d{{1,2}})\s+({_MON_PAT}),?\s*(20\d{{2}})\b", re.IGNORECASE)
_SINGLE_MDY_RE = re.compile(rf"\b({_MON_PAT})\s+(\d{{1,2}}),?\s*(20\d{{2}})\b", re.IGNORECASE)
_SINGLE_ISO_RE = re.compile(r"\b(20\d{2})-(\d{2})-(\d{2})\b")

_EVENT_SIGNAL_RE = re.compile(
    r"(?:"
    r"\b(?:will\s+attend|to\s+attend|will\s+participate|to\s+participate|scheduled|upcoming|"
    r"conciliation|arbitration|hearing|tribunal|states\s+parties|meeting\s+of\s+the\s+states|"
    r"summit|plenipotentiary|conference|23msp|24msp|25msp|unclos|icj|itlos|pca)\b"
    r"|នឹងចូលរួម|នឹងប្រព្រឹត្តទៅ|គ្រោងនឹង|កិច្ចប្រជុំ|សវនាការ|សន្និសីទ|អនុសញ្ញា|មជ្ឈត្តការ"
    r")",
    re.IGNORECASE,
)

_RELEVANT_LINK_RE = re.compile(
    r"(?:\.(?:pdf|docx?|rtf)(?:$|\?)|"
    r"/(?:press|statement|statements|news|release|releases|case|cases|meeting|meetings|"
    r"msp|23msp|24msp|report|reports|document|documents|doc|decision|order|communique|"
    r"hearing|conciliation|arbitration|event|events)\b)",
    re.IGNORECASE,
)

_NON_PAGE_EXT_RE = re.compile(
    r"\.(?:jpg|jpeg|png|gif|svg|webp|ico|css|js|woff2?|ttf|mp3|mp4|zip)$",
    re.IGNORECASE,
)

_URL_IN_TEXT_RE = re.compile(r"https?://[^\s<>\"'\]\)]+", re.IGNORECASE)


@dataclass(frozen=True)
class InstitutionEntry:
    """Known international or regional institution with authoritative portals."""

    institution_id: str
    name: str
    domains: tuple[str, ...]
    aliases: tuple[str, ...]
    seed_urls: tuple[str, ...]
    trust_tier: str = "official"


INSTITUTION_REGISTRY: tuple[InstitutionEntry, ...] = (
    InstitutionEntry(
        institution_id="AP_MINE_BAN",
        name="AP Mine Ban Convention (Ottawa Convention)",
        domains=("apminebanconvention.org",),
        aliases=(
            "ap mine ban convention",
            "anti-personnel mine ban convention",
            "ottawa convention",
            "23msp",
            "24msp",
            "25msp",
            "meeting of the states parties",
            "អនុសញ្ញាអូតាវ៉ា",
            "អនុសញ្ញអូតាវ៉ា",
            "ហាមឃាត់មីន",
        ),
        seed_urls=(
            "https://www.apminebanconvention.org/en/meetings-of-the-states-parties/",
            "https://www.apminebanconvention.org/en/news-and-events/",
        ),
    ),
    InstitutionEntry(
        institution_id="UNCLOS_DOALOS",
        name="UNCLOS / UN Division for Ocean Affairs and the Law of the Sea",
        domains=("un.org",),
        aliases=(
            "unclos",
            "law of the sea",
            "doalos",
            "conciliation commission",
            "ហ្សឺណែវ" if False else "សន្ធិសញ្ញាសមុទ្រ",
            "នីតិសមុទ្រ",
        ),
        seed_urls=("https://www.un.org/depts/los/index.htm",),
    ),
    InstitutionEntry(
        institution_id="ITLOS",
        name="International Tribunal for the Law of the Sea",
        domains=("itlos.org",),
        aliases=("itlos", "tribunal for the law of the sea"),
        seed_urls=(
            "https://www.itlos.org/en/main/cases/",
            "https://www.itlos.org/en/main/latest-news/",
        ),
    ),
    InstitutionEntry(
        institution_id="PCA",
        name="Permanent Court of Arbitration",
        domains=("pca-cpa.org",),
        aliases=(
            "permanent court of arbitration",
            "pca",
            "មជ្ឈត្តការអចិន្ត្រៃយ៍",
        ),
        seed_urls=(
            "https://pca-cpa.org/en/cases/",
            "https://pca-cpa.org/en/news/",
        ),
    ),
    InstitutionEntry(
        institution_id="ICJ",
        name="International Court of Justice",
        domains=("icj-cij.org",),
        aliases=(
            "international court of justice",
            "icj",
            "តុលាការយុត្តិធម៌អន្តរជាតិ",
        ),
        seed_urls=(
            "https://www.icj-cij.org/cases",
            "https://www.icj-cij.org/press-releases",
        ),
    ),
    InstitutionEntry(
        institution_id="ASEAN",
        name="ASEAN Secretariat",
        domains=("asean.org",),
        aliases=("asean summit", "asean ministerial", "asean secretariat", "កិច្ចប្រជុំកំពូលអាស៊ាន"),
        seed_urls=("https://asean.org/category/news/",),
    ),
    InstitutionEntry(
        institution_id="UNESCO_WHC",
        name="UNESCO World Heritage Centre",
        domains=("whc.unesco.org", "unesco.org"),
        aliases=("world heritage committee", "unesco world heritage", "គណៈកម្មាធិការបេតិកភណ្ឌពិភពលោក"),
        seed_urls=("https://whc.unesco.org/en/news/",),
    ),
    InstitutionEntry(
        institution_id="WTO",
        name="World Trade Organization",
        domains=("wto.org",),
        aliases=("world trade organization", "wto dispute", "wto ministerial", "អង្គការពាណិជ្ជកម្មពិភពលោក"),
        seed_urls=("https://www.wto.org/english/news_e/news_e.htm",),
    ),
    InstitutionEntry(
        institution_id="UN_OHCHR",
        name="UN Human Rights (OHCHR Cambodia)",
        domains=("ohchr.org",),
        aliases=("ohchr", "human rights council", "universal periodic review", "upr cambodia"),
        seed_urls=("https://www.ohchr.org/en/countries/cambodia",),
    ),
)

_REGISTRY_DOMAIN_MAP: dict[str, InstitutionEntry] = {
    dom: entry
    for entry in INSTITUTION_REGISTRY
    for dom in entry.domains
}


class _AnchorParser(HTMLParser):
    """Extract (href, anchor_text) pairs from HTML."""

    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, str]] = []
        self._current_href: str | None = None
        self._text_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a":
            return
        href = next((val for key, val in attrs if key.lower() == "href" and val), None)
        if href:
            self._current_href = href.strip()
            self._text_parts = []

    def handle_data(self, data: str) -> None:
        if self._current_href is not None:
            self._text_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a" and self._current_href is not None:
            text = " ".join("".join(self._text_parts).split())
            self.links.append((self._current_href, text))
            self._current_href = None
            self._text_parts = []


def canonicalize_url(url: str) -> str:
    """Normalize HTTP/HTTPS URL and strip tracking query parameters."""
    raw = (url or "").strip()
    if not raw:
        return ""
    try:
        parsed = urlparse(raw)
        _ = parsed.port   # cổng sai hoặc IPv6 hỏng ném ValueError
    except ValueError:
        return ""
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        return ""
    if parsed.username or parsed.password:
        return ""
    clean_query = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_PARAMS
    ]
    netloc = parsed.hostname.lower()
    if parsed.port and parsed.port not in (80, 443):
        netloc = f"{netloc}:{parsed.port}"
    return urlunparse((
        parsed.scheme.lower(),
        netloc,
        parsed.path or "/",
        "",
        urlencode(clean_query),
        "",
    ))


def _strip_www(host: str) -> str:
    return host.lower().removeprefix("www.")


def _domain_matches(host: str, domain: str) -> bool:
    h = _strip_www(host)
    d = _strip_www(domain)
    return h == d or h.endswith("." + d)


def _match_registry_institution(text: str) -> list[InstitutionEntry]:
    lowered = text.lower()
    matched: list[InstitutionEntry] = []
    for entry in INSTITUTION_REGISTRY:
        for alias in entry.aliases:
            a = alias.lower()
            if a.isascii() and len(a) <= 5:
                if re.search(rf"\b{re.escape(a)}\b", lowered):
                    matched.append(entry)
                    break
            elif a in lowered:
                matched.append(entry)
                break
    return matched


def _is_trusted_cited_url(url: str) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    if any(_domain_matches(host, dom) for dom in _REGISTRY_DOMAIN_MAP):
        return True
    return host.endswith(_TRUSTED_TLDS)


def _day_bounds_utc(year: int, month: int, day: int) -> tuple[float, float] | None:
    try:
        start = datetime(year, month, day, 0, 0, 0, tzinfo=UTC).timestamp()
        end = datetime(year, month, day, 23, 59, 59, tzinfo=UTC).timestamp()
        return start, end
    except ValueError:
        return None


def extract_event_window(text: str) -> tuple[float | None, float | None]:
    """Extract (event_start_ts, event_end_ts) in UTC from common date/range strings."""
    blob = text or ""
    if m := _RANGE_CROSS_MONTH_RE.search(blob):
        d1, m1, d2, m2, yr = int(m.group(1)), _MONTHS[m.group(2).lower()], int(m.group(3)), _MONTHS[m.group(4).lower()], int(m.group(5))
        b1, b2 = _day_bounds_utc(yr, m1, d1), _day_bounds_utc(yr, m2, d2)
        if b1 and b2 and b1[0] <= b2[1]:
            return b1[0], b2[1]
    if m := _RANGE_SAME_MONTH_DM_RE.search(blob):
        d1, d2, mo, yr = int(m.group(1)), int(m.group(2)), _MONTHS[m.group(3).lower()], int(m.group(4))
        b1, b2 = _day_bounds_utc(yr, mo, d1), _day_bounds_utc(yr, mo, d2)
        if b1 and b2 and b1[0] <= b2[1]:
            return b1[0], b2[1]
    if m := _RANGE_SAME_MONTH_MD_RE.search(blob):
        mo, d1, d2, yr = _MONTHS[m.group(1).lower()], int(m.group(2)), int(m.group(3)), int(m.group(4))
        b1, b2 = _day_bounds_utc(yr, mo, d1), _day_bounds_utc(yr, mo, d2)
        if b1 and b2 and b1[0] <= b2[1]:
            return b1[0], b2[1]
    if m := _SINGLE_DMY_RE.search(blob):
        b = _day_bounds_utc(int(m.group(3)), _MONTHS[m.group(2).lower()], int(m.group(1)))
        if b:
            return b
    if m := _SINGLE_MDY_RE.search(blob):
        b = _day_bounds_utc(int(m.group(3)), _MONTHS[m.group(1).lower()], int(m.group(2)))
        if b:
            return b
    if m := _SINGLE_ISO_RE.search(blob):
        b = _day_bounds_utc(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if b:
            return b
    return None, None


def extract_watchlist_candidates(
    items: list[dict[str, Any]],
    *,
    existing_domains: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Infer official/authoritative watchlist URLs from approved event items."""
    known = {_strip_www(d) for d in (existing_domains or set()) if d}
    candidates: dict[str, dict[str, Any]] = {}

    for item in items:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        desc = str(item.get("desc") or "").strip()
        link = str(item.get("link") or "").strip()
        blob = f"{title}\n{desc}".strip()
        if not blob:
            continue

        matched_entries = _match_registry_institution(blob)
        has_signal = bool(_EVENT_SIGNAL_RE.search(blob))
        if not matched_entries and not has_signal:
            continue

        start_ts, end_ts = extract_event_window(blob)
        article_id = str(item.get("id") or "")
        for entry in matched_entries:
            if entry.institution_id in _BROAD_INSTITUTIONS and not has_signal:
                continue
            for seed_url in entry.seed_urls:
                canon = canonicalize_url(seed_url)
                if not canon:
                    continue
                host = _strip_www(urlparse(canon).hostname or "")
                if host in known:
                    continue
                candidates.setdefault(canon, {
                    "url": canon,
                    "domain": host,
                    "institution_id": entry.institution_id,
                    "source_name": entry.name,
                    "reason_title": title[:200],
                    "reason_article_id": article_id,
                    "discovery_method": "institution_registry",
                    "event_start_ts": start_ts,
                    "event_end_ts": end_ts,
                })

        if has_signal:
            for raw_url in _URL_IN_TEXT_RE.findall(blob):
                canon = canonicalize_url(raw_url.rstrip(".,;:"))
                if not canon or canon == canonicalize_url(link):
                    continue
                if _NON_PAGE_EXT_RE.search(urlparse(canon).path):
                    continue
                if not _is_trusted_cited_url(canon):
                    continue
                host = _strip_www(urlparse(canon).hostname or "")
                if host in known:
                    continue
                matched_dom = next(
                    (e for dom, e in _REGISTRY_DOMAIN_MAP.items() if _domain_matches(host, dom)),
                    None,
                )
                candidates.setdefault(canon, {
                    "url": canon,
                    "domain": host,
                    "institution_id": matched_dom.institution_id if matched_dom else "CITED_AUTHORITATIVE",
                    "source_name": matched_dom.name if matched_dom else host,
                    "reason_title": title[:200],
                    "reason_article_id": article_id,
                    "discovery_method": "cited_url",
                    "event_start_ts": start_ts,
                    "event_end_ts": end_ts,
                })

    return list(candidates.values())


def _unwrap_gnews_url(raw_url: str) -> str:
    """Decode legacy base64 Google News RSS article links into publisher URLs when present."""
    import base64
    u = str(raw_url or "").strip()
    if "news.google.com" not in u.lower():
        return u
    m = re.search(r"/articles/([A-Za-z0-9_-]+)", u)
    if not m:
        return u
    token = m.group(1)
    pad = "=" * ((4 - len(token) % 4) % 4)
    try:
        raw_bytes = base64.urlsafe_b64decode(token + pad)
        m_url = re.search(rb"https?://[^\x00-\x20\"'<>\\]+", raw_bytes)
        if m_url:
            return m_url.group(0).decode("utf-8", "ignore")
    except Exception:
        pass
    return u


def discover_unlisted_official_urls(
    items: list[dict[str, Any]],
    *,
    search_fn: Callable[[str], list[str]],
    fetch_html: Callable[[str], str],
    robots_check: Callable[[str], bool],
    public_check: Callable[[str], bool],
    existing_domains: set[str] | None = None,
    max_queries: int = 2,
    unwrap_url: Callable[[str], str] | None = None,
) -> list[dict[str, Any]]:
    """Verified open discovery for unlisted international commissions/events."""
    known = {_strip_www(d) for d in (existing_domains or set()) if d}
    verified: dict[str, dict[str, Any]] = {}
    queries_used = 0

    for item in items:
        if queries_used >= max_queries:
            break
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        desc = str(item.get("desc") or "").strip()
        blob = f"{title}\n{desc}".strip()
        if not blob or not _EVENT_SIGNAL_RE.search(blob):
            continue
        if _match_registry_institution(blob) or _URL_IN_TEXT_RE.search(blob):
            continue

        tokens = [
            tok for tok in re.findall(r"[A-Za-z0-9]{4,}", title)
            if tok.lower() not in _STOPWORDS
        ]
        if not tokens:
            continue
        query = " ".join(tokens[:5])
        queries_used += 1
        start_ts, end_ts = extract_event_window(blob)

        try:
            found_urls = list(search_fn(query))
        except Exception:
            continue
        for raw_url in found_urls:
            resolved_url = unwrap_url(raw_url) if unwrap_url is not None else _unwrap_gnews_url(raw_url)
            canon = canonicalize_url(resolved_url or raw_url)
            if not canon or _NON_PAGE_EXT_RE.search(urlparse(canon).path):
                continue
            if not _is_trusted_cited_url(canon):
                host_check = _strip_www(urlparse(canon).hostname or "")
                if not host_check.endswith(".org") or any(
                    _domain_matches(host_check, bad) for bad in _UNTRUSTED_ORG_DOMAINS
                ):
                    continue
            host = _strip_www(urlparse(canon).hostname or "")
            if host in known or canon in verified:
                continue
            try:
                if not public_check(canon) or not robots_check(canon):
                    continue
            except Exception:
                continue
            try:
                page_text = fetch_html(canon)
            except Exception:
                continue
            lowered_page = (page_text or "").lower()
            if not any(tok.lower() in lowered_page for tok in tokens[:4]):
                continue
            verified[canon] = {
                "url": canon,
                "domain": host,
                "institution_id": "DISCOVERED_OFFICIAL",
                "source_name": host,
                "reason_title": title[:200],
                "reason_article_id": str(item.get("id") or ""),
                "discovery_method": "verified_open_discovery",
                "event_start_ts": start_ts,
                "event_end_ts": end_ts,
            }
            break

    return list(verified.values())


def ensure_watchlist_state(state: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Normalize STATE['dynamic_watchlist'] in-place and return it."""
    raw = state.get("dynamic_watchlist")
    if not isinstance(raw, dict):
        raw = {}
    cleaned: dict[str, dict[str, Any]] = {}
    for url, rec in raw.items():
        if not isinstance(url, str) or not isinstance(rec, dict):
            continue
        canon = canonicalize_url(url)
        if not canon:
            continue
        seen = rec.get("seen_links")
        if not isinstance(seen, list):
            seen = []
        rec["seen_links"] = [str(x) for x in seen if x][-MAX_SEEN_LINKS:]
        rec.setdefault("url", canon)
        rec.setdefault("domain", _strip_www(urlparse(canon).hostname or ""))
        rec.setdefault("status", "shadow")
        cleaned[canon] = rec
    state["dynamic_watchlist"] = cleaned
    return cleaned


def register_watchlist_candidates(
    state: dict[str, Any],
    candidates: list[dict[str, Any]],
    *,
    now: float | None = None,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
    max_entries: int = MAX_WATCHLIST_ENTRIES,
) -> int:
    """Register newly inferred watchlist URLs into state with TTL and cap."""
    ts_now = float(now if now is not None else time.time())
    ttl = max(86400, min(int(ttl_seconds), MAX_TTL_SECONDS))
    prune_expired_watchlist(state, now=ts_now)
    watchlist = ensure_watchlist_state(state)

    added = 0
    for cand in candidates:
        canon = canonicalize_url(str(cand.get("url") or ""))
        if not canon:
            continue
        if canon in watchlist:
            rec = watchlist[canon]
            # A parent re-poll is not a new signal: renewing two-hop children kept them forever.
            if not cand.get("is_two_hop"):
                rec["last_signal_at"] = ts_now
                rec["expires_at"] = max(float(rec.get("expires_at") or 0), ts_now + ttl)
            if rec.get("event_start_ts") is None and cand.get("event_start_ts") is not None:
                rec["event_start_ts"] = cand.get("event_start_ts")
            if rec.get("event_end_ts") is None and cand.get("event_end_ts") is not None:
                rec["event_end_ts"] = cand.get("event_end_ts")
            continue
        if len(watchlist) >= max_entries:
            continue   # đầy: không thêm mới, nhưng URL cũ phía sau vẫn được gia hạn
        if cand.get("is_two_hop"):
            parent_url = str(cand.get("parent_url") or "")
            children = sum(
                1 for r in watchlist.values()
                if r.get("is_two_hop") and r.get("parent_url") == parent_url
            )
            if children >= MAX_TWO_HOP_PER_PARENT:
                continue  # keep slots free for new article-driven candidates
        raw_start = cand.get("event_start_ts")
        raw_end = cand.get("event_end_ts")
        # An article referencing a historical date must not immediately expire a freshly registered watchlist URL.
        if raw_end is not None:
            try:
                if float(raw_end) + POST_EVENT_GRACE_SECONDS <= ts_now:
                    raw_start, raw_end = None, None
            except (TypeError, ValueError):
                raw_start, raw_end = None, None
        watchlist[canon] = {
            "url": canon,
            "domain": str(cand.get("domain") or _strip_www(urlparse(canon).hostname or "")),
            "institution_id": str(cand.get("institution_id") or "UNKNOWN"),
            "source_name": str(cand.get("source_name") or cand.get("domain") or canon),
            "reason_title": str(cand.get("reason_title") or "")[:200],
            "reason_article_id": str(cand.get("reason_article_id") or ""),
            "discovery_method": str(cand.get("discovery_method") or "institution_registry"),
            "is_two_hop": bool(cand.get("is_two_hop")),
            "parent_url": str(cand.get("parent_url") or ""),
            "status": "shadow",
            "created_at": ts_now,
            "last_signal_at": ts_now,
            "last_checked_at": 0.0,
            "last_changed_at": 0.0,
            "next_check_at": ts_now,
            "expires_at": ts_now + ttl,
            "event_start_ts": raw_start,
            "event_end_ts": raw_end,
            "consecutive_errors": 0,
            "robots_blocked": False,
            "seen_links": [],
        }
        added += 1
    return added


def prune_expired_watchlist(state: dict[str, Any], *, now: float | None = None) -> int:
    """Remove expired entries from dynamic_watchlist."""
    ts_now = float(now if now is not None else time.time())
    watchlist = ensure_watchlist_state(state)
    removed = 0
    for url, rec in list(watchlist.items()):
        expires_at = float(rec.get("expires_at") or 0)
        end_ts = rec.get("event_end_ts")
        if end_ts is not None:
            try:
                grace_end = float(end_ts) + POST_EVENT_GRACE_SECONDS
                expires_at = min(expires_at, grace_end) if expires_at > 0 else grace_end
            except (TypeError, ValueError):
                pass
        if expires_at > 0 and ts_now >= expires_at:
            watchlist.pop(url, None)
            removed += 1
    return removed


def compute_poll_interval(rec: dict[str, Any], *, now: float | None = None) -> int:
    """Compute adaptive polling interval (seconds) based on event window and errors."""
    ts_now = float(now if now is not None else time.time())
    if rec.get("robots_blocked"):
        return BLOCKED_RETRY_SECONDS
    errs = int(rec.get("consecutive_errors") or 0)
    if errs > 0:
        return min(MAX_ERROR_BACKOFF_SECONDS, 3600 * (2 ** min(errs, 5)))

    start_ts = rec.get("event_start_ts")
    end_ts = rec.get("event_end_ts")
    try:
        if start_ts is not None and end_ts is not None:
            s_val, e_val = float(start_ts), float(end_ts)
            if s_val <= ts_now <= e_val:
                return 2 * 3600
            if 0 < s_val - ts_now <= 7 * 86400:
                return 6 * 3600
            if ts_now > e_val:
                return 24 * 3600
    except (TypeError, ValueError):
        pass
    return 12 * 3600


def extract_event_page_links(html_text: str, base_url: str) -> list[dict[str, str]]:
    """Extract relevant document/press/case sublinks and PDFs from an event page."""
    parser = _AnchorParser()
    parser.feed(html_text or "")
    parser.close()

    base_canon = canonicalize_url(base_url)
    base_host = (urlparse(base_canon).hostname or "").lower()
    seen: set[str] = set()
    extracted: list[dict[str, str]] = []

    for raw_href, anchor_text in parser.links:
        if not raw_href or raw_href.startswith(("#", "mailto:", "javascript:", "tel:")):
            continue
        abs_url = canonicalize_url(urljoin(base_canon, raw_href))
        if not abs_url or abs_url == base_canon or abs_url in seen:
            continue
        parsed = urlparse(abs_url)
        host = (parsed.hostname or "").lower()
        if not _domain_matches(host, base_host):
            continue
        if _NON_PAGE_EXT_RE.search(parsed.path):
            continue
        if not _RELEVANT_LINK_RE.search(abs_url):
            continue
        seen.add(abs_url)
        title = anchor_text.strip() or parsed.path.rsplit("/", 1)[-1] or abs_url
        extracted.append({"url": abs_url, "title": title[:240]})
    return extracted


def diff_page_links(
    rec: dict[str, Any],
    links: list[dict[str, str]],
    *,
    now: float | None = None,
) -> list[dict[str, Any]]:
    """Return newly discovered links as normalized NewsBot items and update seen_links.

    seen_links keeps every link of the current page (first MAX_SEEN_LINKS) plus older history, so a
    page with many relevant links never re-emits old links as new.
    """
    ts_now = float(now if now is not None else time.time())
    prev_seen = [str(x) for x in (rec.get("seen_links") or []) if x]
    seen_set = set(prev_seen)
    # baseline = lần ĐỌC ĐƯỢC đầu tiên; lần lỗi hoặc bị robots chặn trước đó không tính
    is_initial = not seen_set and not rec.get("baseline_done")
    rec["baseline_done"] = True

    page_links = links[:MAX_SEEN_LINKS]
    new_links = [entry for entry in page_links if entry["url"] not in seen_set]
    page_urls = list(dict.fromkeys(entry["url"] for entry in page_links))
    page_set = set(page_urls)
    # Current page last, so trimming only drops old history, never links still on the page.
    history = [u for u in prev_seen if u not in page_set]
    rec["seen_links"] = (history + page_urls)[-MAX_SEEN_LINKS:]

    # On initial baseline crawl, emit at most 3 latest relevant links so we don't flood.
    emit = new_links[:3] if is_initial else new_links
    source_name = str(rec.get("source_name") or rec.get("domain") or "Watchlist")
    institution_id = str(rec.get("institution_id") or "WATCHLIST")
    items: list[dict[str, Any]] = []
    for entry in emit:
        url = entry["url"]
        item_id = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
        items.append({
            "id": item_id,
            "title": entry["title"],
            "link": url,
            "desc": f"[{institution_id}] Primary source update detected on {rec.get('url')}",
            "ts": ts_now,
            "source": source_name,
            "is_watchlist_primary": True,
            "watchlist_institution": institution_id,
        })
    return items


def _is_two_hop_target(link_entry: dict[str, str], parent_rec: dict[str, Any]) -> bool:
    """Identify subpages (not raw documents) worth following one hop deeper."""
    url = link_entry.get("url") or ""
    if not url or _DOC_EXT_RE.search(urlparse(url).path):
        return False
    combined = f"{url} {link_entry.get('title') or ''}".lower()
    if _TWO_HOP_CORE_RE.search(combined):
        return True
    reason = str(parent_rec.get("reason_title") or "").lower()
    reason_tokens = {
        tok for tok in re.findall(r"[a-z0-9]{4,}", reason)
        if tok not in _STOPWORDS
    }
    path_lower = urlparse(url).path.lower()
    return any(tok in path_lower for tok in reason_tokens)


def poll_watchlist_due(
    state: dict[str, Any],
    *,
    fetch_html: Callable[[str], str],
    robots_check: Callable[[str], bool],
    public_check: Callable[[str], bool],
    now: float | None = None,
    max_checks: int = MAX_CHECKS_PER_CYCLE,
) -> list[dict[str, Any]]:
    """Poll due dynamic_watchlist entries while respecting robots.txt and rate limits."""
    ts_now = float(now if now is not None else time.time())
    prune_expired_watchlist(state, now=ts_now)
    watchlist = ensure_watchlist_state(state)

    # Blocked entries are retried once next_check_at (BLOCKED_RETRY_SECONDS) passes: robots_check
    # also returns False on transient robots.txt timeouts/5xx, so a block must not be permanent.
    due = [
        rec for rec in watchlist.values()
        if rec.get("status") in ("shadow", "active", "blocked")
        and float(rec.get("next_check_at") or 0) <= ts_now
    ]
    due.sort(key=lambda r: float(r.get("next_check_at") or 0))

    discovered_items: list[dict[str, Any]] = []
    two_hop_candidates: list[dict[str, Any]] = []
    for rec in due[:max_checks]:
        url = str(rec.get("url") or "")
        try:
            is_public = bool(url) and public_check(url)
            robots_ok = is_public and robots_check(url)
        except Exception:
            is_public = robots_ok = False
        if not is_public:
            rec["consecutive_errors"] = int(rec.get("consecutive_errors") or 0) + 1
            rec["last_checked_at"] = ts_now
            rec["next_check_at"] = ts_now + compute_poll_interval(rec, now=ts_now)
            continue
        if not robots_ok:
            if rec.get("status") != "blocked":
                rec["status_before_block"] = rec.get("status") or "shadow"
            rec["robots_blocked"] = True
            rec["status"] = "blocked"
            rec["last_checked_at"] = ts_now
            rec["next_check_at"] = ts_now + BLOCKED_RETRY_SECONDS
            continue
        if rec.get("robots_blocked") or rec.get("status") == "blocked":
            rec["robots_blocked"] = False
            rec["status"] = rec.pop("status_before_block", None) or "shadow"

        try:
            html_text = fetch_html(url)
            links = extract_event_page_links(html_text, url)
            new_items = diff_page_links(rec, links, now=ts_now)
            rec["consecutive_errors"] = 0
            rec["last_checked_at"] = ts_now
            if new_items:
                rec["last_changed_at"] = ts_now
                discovered_items.extend(new_items)
            if not rec.get("is_two_hop"):
                for entry in links:
                    if _is_two_hop_target(entry, rec):
                        two_hop_candidates.append({
                            "url": entry["url"],
                            "domain": rec.get("domain"),
                            "institution_id": rec.get("institution_id"),
                            "source_name": rec.get("source_name"),
                            "reason_title": rec.get("reason_title"),
                            "reason_article_id": rec.get("reason_article_id"),
                            "discovery_method": "two_hop_subpage",
                            "is_two_hop": True,
                            "parent_url": url,
                            "event_start_ts": rec.get("event_start_ts"),
                            "event_end_ts": rec.get("event_end_ts"),
                        })
        except Exception:
            rec["consecutive_errors"] = int(rec.get("consecutive_errors") or 0) + 1
            rec["last_checked_at"] = ts_now

        rec["next_check_at"] = ts_now + compute_poll_interval(rec, now=ts_now)

    if two_hop_candidates:
        register_watchlist_candidates(state, two_hop_candidates, now=ts_now)

    return discovered_items
