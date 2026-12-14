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
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

DEFAULT_TTL_SECONDS = 14 * 86400
MAX_TTL_SECONDS = 30 * 86400
POST_EVENT_GRACE_SECONDS = 7 * 86400
MAX_WATCHLIST_ENTRIES = 15
MAX_CHECKS_PER_CYCLE = 2
MAX_SEEN_LINKS = 60
BLOCKED_RETRY_SECONDS = 7 * 86400
MAX_ERROR_BACKOFF_SECONDS = 86400

_TRACKING_PARAMS = frozenset({
    "fbclid", "gclid", "mc_cid", "mc_eid", "ref", "source",
})

_TRUSTED_TLDS = (".int", ".gov", ".gov.kh", ".edu")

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
    parsed = urlparse(raw)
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

        article_id = str(item.get("id") or "")
        for entry in matched_entries:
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
                })

    return list(candidates.values())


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
            rec["last_signal_at"] = ts_now
            rec["expires_at"] = max(float(rec.get("expires_at") or 0), ts_now + ttl)
            continue
        if len(watchlist) >= max_entries:
            break
        watchlist[canon] = {
            "url": canon,
            "domain": str(cand.get("domain") or _strip_www(urlparse(canon).hostname or "")),
            "institution_id": str(cand.get("institution_id") or "UNKNOWN"),
            "source_name": str(cand.get("source_name") or cand.get("domain") or canon),
            "reason_title": str(cand.get("reason_title") or "")[:200],
            "reason_article_id": str(cand.get("reason_article_id") or ""),
            "discovery_method": str(cand.get("discovery_method") or "institution_registry"),
            "status": "shadow",
            "created_at": ts_now,
            "last_signal_at": ts_now,
            "last_checked_at": 0.0,
            "last_changed_at": 0.0,
            "next_check_at": ts_now,
            "expires_at": ts_now + ttl,
            "event_start_ts": cand.get("event_start_ts"),
            "event_end_ts": cand.get("event_end_ts"),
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
    """Return newly discovered links as normalized NewsBot items and update seen_links."""
    ts_now = float(now if now is not None else time.time())
    seen_set = set(rec.get("seen_links") or [])
    is_initial = len(seen_set) == 0 and float(rec.get("last_checked_at") or 0) == 0

    new_links = [entry for entry in links if entry["url"] not in seen_set]
    updated_seen = list(rec.get("seen_links") or [])
    for entry in new_links:
        if entry["url"] not in seen_set:
            updated_seen.append(entry["url"])
    rec["seen_links"] = updated_seen[-MAX_SEEN_LINKS:]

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

    due = [
        rec for rec in watchlist.values()
        if rec.get("status") in ("shadow", "active")
        and not rec.get("robots_blocked")
        and float(rec.get("next_check_at") or 0) <= ts_now
    ]
    due.sort(key=lambda r: float(r.get("next_check_at") or 0))

    discovered_items: list[dict[str, Any]] = []
    for rec in due[:max_checks]:
        url = str(rec.get("url") or "")
        if not url or not public_check(url):
            rec["consecutive_errors"] = int(rec.get("consecutive_errors") or 0) + 1
            rec["last_checked_at"] = ts_now
            rec["next_check_at"] = ts_now + compute_poll_interval(rec, now=ts_now)
            continue
        if not robots_check(url):
            rec["robots_blocked"] = True
            rec["status"] = "blocked"
            rec["last_checked_at"] = ts_now
            rec["next_check_at"] = ts_now + BLOCKED_RETRY_SECONDS
            continue

        try:
            html_text = fetch_html(url)
            links = extract_event_page_links(html_text, url)
            new_items = diff_page_links(rec, links, now=ts_now)
            rec["consecutive_errors"] = 0
            rec["last_checked_at"] = ts_now
            if new_items:
                rec["last_changed_at"] = ts_now
                discovered_items.extend(new_items)
        except Exception:
            rec["consecutive_errors"] = int(rec.get("consecutive_errors") or 0) + 1
            rec["last_checked_at"] = ts_now

        rec["next_check_at"] = ts_now + compute_poll_interval(rec, now=ts_now)

    return discovered_items
