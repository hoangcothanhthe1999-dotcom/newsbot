"""GĐ 7 Cambodia Entity Graph: canonical multilingual entities, evidenced relations, and entity profiles.

Every relation edge MUST cite an explicit ``evidence_id`` and ``article_id`` plus
optional temporal validity (``valid_from``, ``valid_to``). Mere co-occurrence in an
article never creates a relation edge.
"""
from __future__ import annotations

import re
import time
import unicodedata
from typing import Any

from intelligence_db import IntelligenceDB, item_vn_date, stable_id

SEED_ENTITIES: tuple[dict[str, Any], ...] = (
    {
        "id": "ent_kh_gov", "type": "state", "name": "Royal Government of Cambodia",
        "desc": "Chính phủ Hoàng gia Campuchia",
        "aliases": [("Cambodia", "en"), ("Campuchia", "vi"), ("RGC", "en"), ("កម្ពុជា", "km"), ("រាជរដ្ឋាភិបាលកម្ពុជា", "km"), ("กัมพูชา", "th"), ("柬埔寨", "zh")],
    },
    {
        "id": "ent_hun_manet", "type": "person", "name": "Hun Manet",
        "desc": "Thủ tướng Campuchia",
        "aliases": [("Hun Manet", "en"), ("ហ៊ុន ម៉ាណែត", "km"), ("ฮุน มาเนต", "th"), ("洪玛奈", "zh")],
    },
    {
        "id": "ent_hun_sen", "type": "person", "name": "Hun Sen",
        "desc": "Chủ tịch Thượng viện Campuchia",
        "aliases": [("Hun Sen", "en"), ("ហ៊ុន សែន", "km"), ("ฮุน เซน", "th"), ("洪森", "zh")],
    },
    {
        "id": "ent_ocm", "type": "agency", "name": "Office of the Council of Ministers (OCM)",
        "desc": "Văn phòng Hội đồng Bộ trưởng Campuchia",
        "aliases": [("OCM", "en"), ("pressocm.gov.kh", "en"), ("ទីស្តីការគណៈរដ្ឋមន្ត្រី", "km")],
    },
    {
        "id": "ent_mfaic", "type": "agency", "name": "Ministry of Foreign Affairs and International Cooperation (MFAIC)",
        "desc": "Bộ Ngoại giao và Hợp tác Quốc tế Campuchia",
        "aliases": [("MFAIC", "en"), ("mfaic.gov.kh", "en"), ("ក្រសួងការបរទេស", "km"), ("Bộ Ngoại giao Campuchia", "vi")],
    },
    {
        "id": "ent_mod", "type": "agency", "name": "Ministry of National Defense (MOD)",
        "desc": "Bộ Quốc phòng Campuchia",
        "aliases": [("MOD", "en"), ("mod.gov.kh", "en"), ("ក្រសួងការពារជាតិ", "km"), ("Bộ Quốc phòng Campuchia", "vi")],
    },
    {
        "id": "ent_mef", "type": "agency", "name": "Ministry of Economy and Finance (MEF)",
        "desc": "Bộ Kinh tế và Tài chính Campuchia",
        "aliases": [("MEF", "en"), ("mef.gov.kh", "en"), ("ក្រសួងសេដ្ឋកិច្ច និងហិរញ្ញវត្ថុ", "km"), ("Bộ Kinh tế và Tài chính", "vi")],
    },
    {
        "id": "ent_nbc", "type": "agency", "name": "National Bank of Cambodia (NBC)",
        "desc": "Ngân hàng Quốc gia Campuchia",
        "aliases": [("NBC", "en"), ("nbc.gov.kh", "en"), ("National Bank of Cambodia", "en"), ("ធនាគារជាតិនៃកម្ពុជា", "km")],
    },
    {
        "id": "ent_gdce", "type": "agency", "name": "General Department of Customs and Excise (GDCE)",
        "desc": "Tổng cục Hải quan và Thuế tiêu thụ đặc biệt Campuchia",
        "aliases": [("GDCE", "en"), ("customs.gov.kh", "en"), ("stats.customs.gov.kh", "en"), ("គយ និងរដ្ឋាករកម្ពុជា", "km")],
    },
    {
        "id": "ent_cdc", "type": "agency", "name": "Council for the Development of Cambodia (CDC)",
        "desc": "Hội đồng Phát triển Campuchia",
        "aliases": [("CDC", "en"), ("cdc.gov.kh", "en"), ("ក្រុមប្រឹក្សាអភិវឌ្ឍន៍កម្ពុជា", "km")],
    },
    {
        "id": "ent_ncct", "type": "agency", "name": "National Committee for Counter Trafficking (NCCT)",
        "desc": "Ủy ban Quốc gia phòng chống buôn người Campuchia",
        "aliases": [("NCCT", "en"), ("ncct.gov.kh", "en")],
    },
    {
        "id": "ent_adb", "type": "organization", "name": "Asian Development Bank (ADB)",
        "desc": "Ngân hàng Phát triển châu Á",
        "aliases": [("ADB", "en"), ("Asian Development Bank", "en"), ("ធនាគារអភិវឌ្ឍន៍អាស៊ី", "km"), ("亚洲开发银行", "zh"), ("亚行", "zh")],
    },
    {
        "id": "ent_wb", "type": "organization", "name": "World Bank",
        "desc": "Ngân hàng Thế giới",
        "aliases": [("World Bank", "en"), ("Ngân hàng Thế giới", "vi"), ("ធនាគារពិភពលោក", "km"), ("世界银行", "zh")],
    },
    {
        "id": "ent_imf", "type": "organization", "name": "International Monetary Fund (IMF)",
        "desc": "Quỹ Tiền tệ Quốc tế",
        "aliases": [("IMF", "en"), ("International Monetary Fund", "en")],
    },
    {
        "id": "ent_thailand", "type": "state", "name": "Thailand",
        "desc": "Thái Lan",
        "aliases": [("Thailand", "en"), ("Thái Lan", "vi"), ("ថៃ", "km"), ("ประเทศไทย", "th"), ("ไทย", "th"), ("泰国", "zh")],
    },
    {
        "id": "ent_china", "type": "state", "name": "China",
        "desc": "Trung Quốc",
        "aliases": [("China", "en"), ("Trung Quốc", "vi"), ("ចិន", "km"), ("จีน", "th"), ("中国", "zh")],
    },
    {
        "id": "ent_asean", "type": "organization", "name": "ASEAN",
        "desc": "Hiệp hội các quốc gia Đông Nam Á",
        "aliases": [("ASEAN", "en"), ("អាស៊ាន", "km"), ("อาเซียน", "th"), ("东盟", "zh")],
    },
    {
        "id": "ent_funan", "type": "project", "name": "Funan Techo Canal",
        "desc": "Dự án kênh đào Funan Techo",
        "aliases": [("Funan Techo", "en"), ("ព្រែកជីកហ្វូណន", "km"), ("德崇扶南", "zh")],
    },
    {
        "id": "ent_preah_vihear", "type": "location", "name": "Preah Vihear",
        "desc": "Khu vực biên giới Preah Vihear",
        "aliases": [("Preah Vihear", "en"), ("ព្រះវិហារ", "km"), ("พระวิหาร", "th")],
    },
)

_EXPLICIT_RELATION_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("leads", re.compile(r"\b(?:leads?(?!\s+(?:to|into)\b)|chairs?|heads?(?!\s+(?:to|for|into|back)\b)|directs|presides over)\b|លេខាធិការ|ដឹកនាំ|chủ trì|lãnh đạo", re.IGNORECASE)),
    ("appointed_to", re.compile(r"\b(?:appointed|named|promoted)\b|តែងតាំង|bổ nhiệm", re.IGNORECASE)),
    ("issued_document", re.compile(r"\b(?:issued|enacted|promulgated|released)\b.*\b(?:decree|sub-decree|prakas|statement|directive|report)\b|ប្រកាស|អនុក្រឹត្យ|ព្រះរាជក្រឹត្យ|ban hành", re.IGNORECASE)),
    ("financed_or_loaned", re.compile(r"\b(?:approves?|approved|grants?|granted|disburses?|disbursed|finances?|loan|credit)\b|ប្រាក់កម្ចី|ជំនួយឥតសំណង|phê duyệt khoản vay|tài trợ|giải ngân", re.IGNORECASE)),
    ("signed_agreement_with", re.compile(r"\b(?:signed|ratified|concluded)\b.*\b(?:agreement|memorandum|mou|treaty|pact|deal)\b|ចុះហត្ថលេខា|ký kết", re.IGNORECASE)),
    ("cooperates_with", re.compile(r"\b(?:cooperates?|cooperation|joint exercise|joint patrol|bilateral talks|met with)\b|កិច្ចសហប្រតិបត្តិការ|hợp tác|hội đàm", re.IGNORECASE)),
)


def _norm_alias(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip().lower())


# Ngữ cảnh Campuchia bắt buộc cho từ viết tắt ngắn (CDC, NBC, MOD...) vốn trùng tên tổ chức nước khác.
_KH_CONTEXT_RE = re.compile(
    r"cambodia|cambodian|campuchia|khmer|kampuchea|phnom penh|\.kh(?![a-z0-9])|[\u1780-\u17ff]|กัมพูชา|柬埔寨|金边"
)
# Tiền tố/hậu tố chỉ rõ tổ chức khác: "US CDC", "China CDC", "UK MOD", "NBC News".
_FOREIGN_ACRONYM_PREFIX_RE = re.compile(
    r"(?<![a-z0-9])(?:u\.?s\.?a?|u\.?k\.?|american|british|thai|thailand|china|chinese|africa|african|"
    r"europe|european|india|indian|nigeria|taiwan)\.?['’]?s?[\s-]*$"
)
_FOREIGN_ACRONYM_SUFFIX_RE = re.compile(r"^[\s-]*(?:news|universal|sports|nightly)(?![a-z0-9])")


def _is_latin_alias(anorm: str) -> bool:
    return all(ch.isascii() or not ch.isalpha() or "LATIN" in unicodedata.name(ch, "") for ch in anorm)


def _alias_position(anorm: str, low: str, has_kh_context: bool) -> int:
    """Vị trí đầu tiên alias khớp hợp lệ trong ``low`` (đã lower), -1 nếu không khớp.

    Alias chữ Latin (mọi độ dài) phải khớp trọn từ ("Indochina" không khớp "China"); từ viết tắt ASCII <=4 ký tự
    còn cần ngữ cảnh Campuchia và bị loại khi có tiền tố/hậu tố chỉ tổ chức nước khác. Alias chữ Khmer/Thái/Hán
    (không có khoảng trắng giữa từ) giữ cách tìm chuỗi con."""
    if not anorm:
        return -1
    if not _is_latin_alias(anorm):
        return low.find(anorm)
    acronym = len(anorm) <= 4 and anorm.isascii() and anorm.isalnum()
    if acronym and not has_kh_context:
        return -1
    for m in re.finditer(rf"(?<!\w){re.escape(anorm)}(?!\w)", low):
        if acronym and (
            _FOREIGN_ACRONYM_PREFIX_RE.search(low[max(0, m.start() - 24):m.start()])
            or _FOREIGN_ACRONYM_SUFFIX_RE.match(low[m.end():m.end() + 16])
        ):
            continue
        return m.start()
    return -1


def ensure_seed_entities(db: IntelligenceDB, *, now: float | None = None) -> int:
    if getattr(db, "_seed_entities_conn", None) is db.conn:
        return 0
    ts = float(now if now is not None else time.time())
    added = 0
    with db._lock:
        for spec in SEED_ENTITIES:
            cur = db.conn.execute("SELECT 1 FROM entity WHERE entity_id = ?", (spec["id"],)).fetchone()
            if cur is None:
                db.conn.execute(
                    "INSERT INTO entity(entity_id, entity_type, canonical_name, description, created_at) VALUES (?, ?, ?, ?, ?)",
                    (spec["id"], spec["type"], spec["name"], spec["desc"], ts),
                )
                added += 1
            for alias, lang in spec["aliases"]:
                anorm = _norm_alias(alias)
                aid = stable_id("als", spec["id"], anorm)
                db.conn.execute(
                    """
                    INSERT OR IGNORE INTO entity_alias(alias_id, entity_id, alias, alias_normalized, language)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (aid, spec["id"], alias, anorm, lang),
                )
        db.conn.commit()
        try:
            db._seed_entities_conn = db.conn  # pyright: ignore[reportAttributeAccessIssue]
        except AttributeError:
            pass
    return added


def resolve_entity_id(db: IntelligenceDB, name_or_alias: str) -> str | None:
    norm = _norm_alias(name_or_alias)
    if not norm:
        return None
    with db._lock:
        row = db.conn.execute(
            "SELECT entity_id FROM entity_alias WHERE alias_normalized = ? LIMIT 1", (norm,)
        ).fetchone()
        if row:
            return str(row["entity_id"])
        row2 = db.conn.execute(
            "SELECT entity_id FROM entity WHERE lower(canonical_name) = ? LIMIT 1", (norm,)
        ).fetchone()
        return str(row2["entity_id"]) if row2 else None


def add_evidenced_relation(
    db: IntelligenceDB,
    *,
    src_entity_id: str,
    predicate: str,
    dst_entity_id: str,
    evidence_id: str,
    article_id: str,
    valid_from: str | None = None,
    valid_to: str | None = None,
    confidence: float = 0.85,
    now: float | None = None,
) -> str:
    """Persist a knowledge graph edge ONLY when backed by real evidence_id + article_id."""
    if not str(evidence_id or "").strip() or not str(article_id or "").strip():
        raise ValueError("Entity Graph relation requires non-empty evidence_id and article_id")
    if src_entity_id == dst_entity_id:
        raise ValueError("Self-loop relation refused")
    ts = float(now if now is not None else time.time())
    rel_id = stable_id("rel", src_entity_id, predicate, dst_entity_id, article_id)
    with db._lock:
        db.conn.execute(
            """
            INSERT OR IGNORE INTO relation(relation_id, src_entity_id, predicate, dst_entity_id,
                                           evidence_id, article_id, valid_from, valid_to, confidence, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                rel_id, src_entity_id, predicate, dst_entity_id,
                evidence_id, article_id, valid_from, valid_to, float(confidence), ts,
            ),
        )
        db.conn.commit()
    return rel_id


def extract_entities_and_relations(
    db: IntelligenceDB,
    item: dict[str, Any],
    *,
    article_id: str,
    evidence_id: str,
    now: float | None = None,
) -> dict[str, Any]:
    """Identify canonical entities mentioned in text and extract ONLY explicitly evidenced relations."""
    ensure_seed_entities(db, now=now)
    text = f"{item.get('title') or ''} {item.get('desc') or ''}"
    low = text.lower()

    with db._lock:
        alias_rows = db.conn.execute(
            """
            SELECT ea.entity_id, ea.alias, ea.alias_normalized, e.entity_type, e.canonical_name
            FROM entity_alias ea JOIN entity e ON e.entity_id = ea.entity_id
            """
        ).fetchall()

    ctx = " ".join(str(item.get(k) or "") for k in ("domain", "link", "real_link", "source")).lower()
    has_kh_context = bool(_KH_CONTEXT_RE.search(low) or _KH_CONTEXT_RE.search(ctx))
    matched: dict[str, dict[str, Any]] = {}
    first_pos: dict[str, int] = {}
    for r in alias_rows:
        anorm = str(r["alias_normalized"])
        pos = _alias_position(anorm, low, has_kh_context)
        if pos >= 0:
            eid = str(r["entity_id"])
            matched[eid] = {
                "entity_id": eid,
                "entity_type": str(r["entity_type"]),
                "canonical_name": str(r["canonical_name"]),
            }
            if eid not in first_pos or pos < first_pos[eid]:
                first_pos[eid] = pos

    ordered_ids = sorted(matched, key=lambda eid: first_pos[eid])
    relations_created: list[dict[str, str]] = []

    if len(ordered_ids) >= 2:
        valid_from = item_vn_date(item)   # YYYY-MM-DD theo giờ VN từ epoch, không cắt chuỗi published_raw
        for predicate, pat in _EXPLICIT_RELATION_RULES:
            if not pat.search(text):
                continue
            src_id = ordered_ids[0]
            dst_id = ordered_ids[1]
            # Prefer person/organization/agency as subject when financing/appointing/leading
            if predicate == "financed_or_loaned":
                # Infer direction from the financing clause, not entity mention
                # order alone. "receives ... from ADB" reverses the headline order.
                receive = re.search(r"\b(?:receives?|secured?)\b.*?\bfrom\b", low)
                if receive:
                    lenders = [eid for eid in ordered_ids if first_pos[eid] > receive.end()
                               and matched[eid]["entity_type"] in ("organization", "agency")]
                    recipients = [eid for eid in ordered_ids if first_pos[eid] < receive.start()]
                    if lenders and recipients:
                        src_id, dst_id = lenders[0], recipients[0]
                else:
                    verbs = list(re.finditer(r"\b(?:approves?|approved|grants?|granted|disburses?|disbursed|finances?|loan|credit)\b", low))
                    if verbs:
                        verb_pos = verbs[0].start()
                        funders = [eid for eid in ordered_ids if first_pos[eid] <= verb_pos
                                   and matched[eid]["entity_type"] in ("organization", "agency", "state")]
                        tail_target = re.search(r"\b(?:for|to)\b", low[verb_pos:])
                        if tail_target:
                            target_pos = verb_pos + tail_target.end()
                            targets = [eid for eid in ordered_ids if first_pos[eid] >= target_pos and eid not in funders]
                            if targets:
                                targets = [targets[-1]]  # deepest named beneficiary (e.g. MEF after Cambodia)
                        else:
                            targets = [eid for eid in ordered_ids if eid not in funders]
                        if funders and targets:
                            src_id, dst_id = funders[0], targets[0]
            if src_id != dst_id:
                rel_id = add_evidenced_relation(
                    db,
                    src_entity_id=src_id,
                    predicate=predicate,
                    dst_entity_id=dst_id,
                    evidence_id=evidence_id,
                    article_id=article_id,
                    valid_from=valid_from,
                    now=now,
                )
                relations_created.append({
                    "relation_id": rel_id,
                    "src": src_id,
                    "predicate": predicate,
                    "dst": dst_id,
                })
            break

    return {
        "entities": [matched[eid] for eid in ordered_ids],
        "relations": relations_created,
    }


def query_entity_profile(db: IntelligenceDB, name_or_alias: str) -> dict[str, Any] | None:
    """Query full Knowledge Graph profile for an agency, leader, state, or project."""
    eid = resolve_entity_id(db, name_or_alias)
    if not eid:
        return None
    with db._lock:
        ent = db.conn.execute("SELECT * FROM entity WHERE entity_id = ?", (eid,)).fetchone()
        if not ent:
            return None
        aliases = [dict(r) for r in db.conn.execute("SELECT * FROM entity_alias WHERE entity_id = ?", (eid,)).fetchall()]
        outgoing = [
            dict(r)
            for r in db.conn.execute(
                """
                SELECT r.*, e2.canonical_name AS target_name, e2.entity_type AS target_type,
                       a.title AS evidence_title, a.canonical_url AS evidence_url
                FROM relation r
                JOIN entity e2 ON e2.entity_id = r.dst_entity_id
                JOIN article a ON a.article_id = r.article_id
                WHERE r.src_entity_id = ?
                ORDER BY r.created_at DESC
                """,
                (eid,),
            ).fetchall()
        ]
        incoming = [
            dict(r)
            for r in db.conn.execute(
                """
                SELECT r.*, e1.canonical_name AS source_name, e1.entity_type AS source_type,
                       a.title AS evidence_title, a.canonical_url AS evidence_url
                FROM relation r
                JOIN entity e1 ON e1.entity_id = r.src_entity_id
                JOIN article a ON a.article_id = r.article_id
                WHERE r.dst_entity_id = ?
                ORDER BY r.created_at DESC
                """,
                (eid,),
            ).fetchall()
        ]
        claims = [
            dict(r)
            for r in db.conn.execute(
                """
                SELECT c.*, a.canonical_url, a.title AS article_title
                FROM claim c JOIN article a ON a.article_id = c.article_id
                WHERE c.subject_entity_id = ? OR lower(c.subject_name) = lower(?)
                ORDER BY c.reported_at DESC LIMIT 30
                """,
                (eid, ent["canonical_name"]),
            ).fetchall()
        ]
        events = [
            dict(r)
            for r in db.conn.execute(
                """
                SELECT DISTINCT ev.* FROM event ev
                JOIN timeline t ON t.event_id = ev.event_id
                JOIN relation r ON r.article_id = t.article_id
                WHERE r.src_entity_id = ? OR r.dst_entity_id = ?
                ORDER BY ev.last_updated_at DESC LIMIT 20
                """,
                (eid, eid),
            ).fetchall()
        ]

    leaders = [r for r in incoming if r["predicate"] in ("leads", "appointed_to")]
    documents = [r for r in outgoing if r["predicate"] == "issued_document"]
    partners = [
        r for r in (outgoing + incoming)
        if r["predicate"] in ("cooperates_with", "signed_agreement_with", "financed_or_loaned")
    ]
    return {
        "entity": dict(ent),
        "aliases": aliases,
        "leaders": leaders,
        "issued_documents": documents,
        "cooperating_orgs": partners,
        "related_events": events,
        "recorded_claims": claims,
        "outgoing_relations": outgoing,
        "incoming_relations": incoming,
    }
