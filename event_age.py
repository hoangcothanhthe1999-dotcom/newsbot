"""Loại tin có sự kiện cũ hơn hôm qua (Boss duyệt 18/12/2026). Không gọi mạng, không gọi AI.

Quy tắc: khi xác định được ngày diễn ra sự kiện, chỉ giữ tin có ngày sự kiện từ HÔM QUA trở đi theo giờ
Việt Nam/Campuchia (UTC+7), không xét giờ. Hôm nay 18 thì giữ 17, 18 và ngày sắp tới; loại 16 trở về trước.
Không xác định được ngày thì giữ.

Hai lớp:
1. title_event_date: đọc ngày trong TIÊU ĐỀ (Anh, Việt, Khmer, Thái, Trung; số Khmer/Thái; năm Phật lịch),
   chạy trước khi gọi AI nên đỡ tốn lượt Gemini. Thận trọng: chỉ nhận ngày đầy đủ ngày + tháng, bỏ qua tiêu đề
   kỷ niệm/ngày lễ và ngày cách hơn TITLE_WINDOW_DAYS ngày (thường là mốc lịch sử, không phải sự việc mới).
2. ai_event_date: ngày sự việc chính do AI đọc trong lúc tóm tắt (cùng lượt gọi, không thêm lượt), chỉ nhận khi
   AI chắc chắn và câu bằng chứng có thật trong bài (soát bằng event_time.parse_entry).
"""
import re
from datetime import date, timedelta
from urllib.parse import urlparse

import event_time

KEEP_FROM_DAYS_AGO = 1      # giữ sự kiện từ hôm qua trở đi
MAX_BACK_YEARS = 3           # xa hơn nữa là mốc lịch sử, không phải bài cũ được lập chỉ mục lại
TITLE_WINDOW_DAYS = 45      # ngày trong tiêu đề cũ hơn mức này: coi là mốc lịch sử/bối cảnh, không dùng để loại
NOTICE_WINDOW_DAYS = 180     # riêng thông báo chính thức ghi rõ năm (giá xăng 01-11/11/2026): hết hạn lâu vẫn là tin cũ

_DIGITS = str.maketrans("០១២៣៤៥៦៧៨៩๐๑๒๓๔๕๖๗๘๙０１２３４５６７８９", "0123456789" * 3)

_EN_MONTHS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3, "april": 4, "apr": 4, "may": 5,
    "june": 6, "jun": 6, "july": 7, "jul": 7, "august": 8, "aug": 8, "september": 9, "sept": 9, "sep": 9,
    "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
}
_KM_MONTHS = {
    "មករា": 1, "កុម្ភៈ": 2, "កុម្ភះ": 2, "មីនា": 3, "មេសា": 4, "ឧសភា": 5, "មិថុនា": 6, "កក្កដា": 7,
    "សីហា": 8, "កញ្ញា": 9, "តុលា": 10, "វិច្ឆិកា": 11, "ធ្នូ": 12,
}
_TH_MONTHS = {
    "มกราคม": 1, "กุมภาพันธ์": 2, "มีนาคม": 3, "เมษายน": 4, "พฤษภาคม": 5, "มิถุนายน": 6, "กรกฎาคม": 7,
    "สิงหาคม": 8, "กันยายน": 9, "ตุลาคม": 10, "พฤศจิกายน": 11, "ธันวาคม": 12,
    "ม.ค.": 1, "ก.พ.": 2, "มี.ค.": 3, "เม.ย.": 4, "พ.ค.": 5, "มิ.ย.": 6, "ก.ค.": 7, "ส.ค.": 8, "ก.ย.": 9,
    "ต.ค.": 10, "พ.ย.": 11, "ธ.ค.": 12,
}


def _alt(names):
    return "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))


_EN_M = _alt(_EN_MONTHS)
_YEAR = r"(?:\s*,?\s*(\d{4}))?"
_PATTERNS = [
    # 16 December 2026 / 1-3 January 2027 / 16 Dec
    ("dmy_en", re.compile(rf"(?<![\w.])(\d{{1,2}})(?:st|nd|rd|th)?(?:\s*[-–]\s*(\d{{1,2}})(?:st|nd|rd|th)?)?\s+(?:of\s+)?({_EN_M})\.?(?![a-z]){_YEAR}", re.IGNORECASE)),
    # December 16, 2026 / January 1-3, 2027 / Dec. 16
    ("mdy_en", re.compile(rf"(?<![a-z])({_EN_M})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:\s*[-–]\s*(\d{{1,2}})(?:st|nd|rd|th)?)?(?!\d)(?!\s*%){_YEAR}", re.IGNORECASE)),
    # 16 tháng 12 năm 2026
    ("vi_words", re.compile(r"(?<!\d)(\d{1,2})\s+tháng\s+(\d{1,2})(?:\s+năm\s+(\d{4}))?(?!\d)", re.IGNORECASE)),
    # ថ្ងៃទី១៦ ខែធ្នូ ឆ្នាំ២០២៦ (đã đổi số Khmer)
    ("km", re.compile(rf"ទី\s*(\d{{1,2}})\s*ខែ\s*({_alt(_KM_MONTHS)})(?:\s*ឆ្នាំ\s*(?:[^\d\s]+\s*)?(\d{{4}}))?")),
    # 16 ธันวาคม 2569 / 16 ธ.ค. 69 (đã đổi qua thai_years_to_gregorian)
    ("th", re.compile(rf"(?<!\d)(\d{{1,2}})\s*({_alt(_TH_MONTHS)})(?:\s*(?:พ\.ศ\.\s*)?(\d{{4}}))?")),
    # 2026年12月16日 / 12月16日 / 1月1日至3日 / 1月1-3日
    ("zh", re.compile(r"(?:(\d{4})\s*年\s*)?(\d{1,2})\s*月\s*(\d{1,2})\s*日?(?:\s*(?:至|到|-|–)\s*(\d{1,2})\s*)?日")),
    # 2026-12-16
    ("iso", re.compile(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)")),
    # 16/12/2026, 16-12-2026, 16.12.2026, 16/12 (ngày/tháng; xem _numeric)
    ("num", re.compile(r"(?<![\d/.\-])(\d{1,2})[/.\-](\d{1,2})(?:[/.\-](\d{4}))?(?![\d/.\-])")),
]

# Tiêu đề kỷ niệm/ngày lễ: ngày trong tiêu đề là ngày gốc của sự kiện lịch sử, không phải ngày đưa tin.
_SKIP_WORDS = re.compile(
    r"anniversar|commemorat|memorial|kỷ niệm|tưởng niệm|ngày truyền thống|ខួប|រំលឹក|ครบรอบ|รำลึก|周年|纪念", re.IGNORECASE)


# 19/12 (soát mã): tiêu đề nói về diễn biến MỚI của một sự việc cũ ("bác cáo buộc vụ đụng độ ngày 8/12",
# "điều tra sau vụ…"): ngày trong tiêu đề là ngày sự việc cũ, không phải ngày đưa tin. Không loại theo tiêu đề;
# để bước tóm tắt (AI đọc cả bài, lấy ngày của diễn biến mới) quyết định.
# 20/12: bỏ các từ quá rộng (since/over/following, kể từ, ចាប់តាំងពី, ตั้งแต่, 以来) vì chúng làm tin cũ thường lọt.
_FOLLOWUP_WORDS = re.compile(
    r"\b(?:after|denies|denied|rejects|rejected|responds|condemns|investigat\w*|probe|verdict|"
    r"court|trial|sentenced|compensation|aftermath)\b"
    r"|sau vụ|sau khi|bác bỏ|phản bác|bác cáo buộc|phủ nhận|lên án|đáp trả|phản hồi|điều tra|xét xử|tuyên án|bồi thường"
    r"|ក្រោយ|បន្ទាប់ពី|បដិសេធ|ច្រានចោល|ឆ្លើយតប|ថ្កោលទោស|ស៊ើបអង្កេត|កាត់ទោស|សំណង"
    r"|หลังจาก|ปฏิเสธ|ตอบโต้|ประณาม|สอบสวน|ตัดสิน"
    r"|之后|否认|回应|谴责|调查|判决|赔偿",
    re.IGNORECASE)

# Báo cáo số liệu lũy kế/theo kỳ (11 tháng, YTD, quý, tính đến...): ngày kết thúc kỳ báo cáo trong bài
# không phải ngày diễn ra sự kiện cũ khi bài vừa được đăng mới.
_CUMULATIVE_PERIOD_RE = re.compile(
    r"\b(?:[1-9]|1[0-2])\s*months?\b|\bytd\b|\byear-to-date\b|\bas\s+of\b|\bq[1-4]\b|\bh[12]\b|"
    r"\bfirst\s+(?:half|quarter)\b|"
    r"\blũy\s*kế\b|\b(?:[1-9]|1[0-2])\s*tháng(?!\s*(?:1[0-2]|[1-9])\b)|\bquý\s*(?:[1-4]|i{1,3}|iv)\b|"
    r"រយៈពេល\s*(?:[1-9]|1[0-2])\s*ខែ|"
    r"(?<!ទី)(?<!\d)(?:[1-9]|1[0-2])\s*ខែ(?!\s*(?:" + _alt(_KM_MONTHS) + r"))|"
    r"前\s*(?:[1-9]|1[0-2])\s*个月|(?:[1-9]|1[0-2])\s*个月|"
    r"(?:[1-9]|1[0-2])\s*เดือน",
    re.IGNORECASE)


def is_cumulative_period_report(title):
    """True nếu tiêu đề mô tả báo cáo thống kê lũy kế/theo kỳ (vd 11 tháng, YTD, quý)."""
    return bool(_CUMULATIVE_PERIOD_RE.search(str(title or "").translate(_DIGITS)))


def is_prior_year_annual_tally(title, today):
    """True nếu bài đăng đầu tháng 1 tổng kết số liệu cả năm vừa qua (vd '柬埔寨2026年驱逐近6万名外籍人士' ngày 02/01/2027)."""
    if today is None or not (today.month == 1 and today.day <= 15):
        return False
    text = str(title or "").translate(_DIGITS)
    if title_event_date(text, today) is not None:
        return False  # tiêu đề ghi ngày sự kiện cụ thể -> không miễn
    prev_yr = today.year - 1
    prev_be = prev_yr + 543
    has_prev_year = bool(re.search(rf"(?<!\d)(?:{prev_yr}|{prev_be})(?!\d)", text))
    if not has_prev_year:
        return False
    # Phải có ít nhất một con số khác ngoài chính năm đó (số liệu thống kê/tổng kết)
    without_year = re.sub(rf"(?<!\d)(?:{prev_yr}|{prev_be})(?!\d)", " ", text)
    return bool(re.search(r"\d", without_year))


def _year(y):
    if not y:
        return None
    y = int(y)
    return y - 543 if y > 2400 else y


def _make(y, m, d, ref):
    """Dựng ngày; thiếu năm thì chọn năm để ngày gần ngày tham chiếu nhất."""
    try:
        m, d = int(m), int(d)
        if y is not None:
            return date(y, m, d)
        cands = []
        for yy in (ref.year - 1, ref.year, ref.year + 1):
            try:
                cands.append(date(yy, m, d))
            except ValueError:
                continue
        return min(cands, key=lambda x: abs((x - ref).days)) if cands else None
    except (ValueError, TypeError):
        return None


def _numeric(a, b, y, ref, prefixed):
    """Số kiểu 16/12: hiểu là ngày/tháng (Việt, Khmer, Anh-Anh). Nếu cũng đọc được tháng/ngày kiểu Mỹ ra ngày khác
    và không có chữ 'ngày'/'ថ្ងៃទី' đứng trước thì bỏ qua cho an toàn."""
    a, b = int(a), int(b)
    if not (1 <= b <= 12 and 1 <= a <= 31):
        return None
    if not prefixed and a <= 12 and a != b:
        return None
    if not prefixed and y is None:
        return None     # "16/12" trơ trọi trong tiêu đề dễ là tỉ số, số hiệu: chỉ nhận khi có năm hoặc chữ "ngày"
    return _make(_year(y), b, a, ref)


def _is_verb_not_month(text, match, word):
    """"3 may be missing", "troops march 3 km": may/march là động từ, không phải tháng."""
    if word.lower() not in ("may", "march"):
        return False
    # Tiêu đề viết thường hoàn toàn ("3 march 2026") vẫn là ngày; chỉ coi là động từ khi theo sau là từ chỉ động từ/đơn vị.
    return re.match(r"\s*(?:be|have|not|km|kilomet|days?\b|people)", text[match.end():], re.IGNORECASE) is not None


def title_dates(title, ref):
    """Mọi ngày đầy đủ (ngày + tháng) đọc được trong tiêu đề. ref: ngày tham chiếu để đoán năm còn thiếu."""
    text = thai_years_to_gregorian(
        str(title or "").replace("\u200b", "").replace("\u200c", "").replace("\ufeff", "").translate(_DIGITS)
    )
    out = []
    for kind, rx in _PATTERNS:
        for m in rx.finditer(text):
            g = m.groups()
            if kind in ("dmy_en", "mdy_en") and _is_verb_not_month(text, m, g[2] if kind == "dmy_en" else g[0]):
                continue
            d2 = None
            if kind == "dmy_en":
                d = _make(_year(g[3]), _EN_MONTHS[g[2].lower()], g[0], ref)
                if g[1]:
                    d2 = _make(_year(g[3]), _EN_MONTHS[g[2].lower()], g[1], ref)
            elif kind == "mdy_en":
                d = _make(_year(g[3]), _EN_MONTHS[g[0].lower()], g[1], ref)
                if g[2]:
                    d2 = _make(_year(g[3]), _EN_MONTHS[g[0].lower()], g[2], ref)
            elif kind == "vi_words":
                d = _make(_year(g[2]), g[1], g[0], ref)
            elif kind == "km":
                d = _make(_year(g[2]), _KM_MONTHS[g[1]], g[0], ref)
            elif kind == "th":
                d = _make(_year(g[2]), _TH_MONTHS[g[1]], g[0], ref)
            elif kind == "zh":
                d = _make(_year(g[0]), g[1], g[2], ref)
                if g[3]:
                    d2 = _make(_year(g[0]), g[1], g[3], ref)
            elif kind == "iso":
                d = _make(int(g[0]), g[1], g[2], ref)
            else:
                before = text[max(0, m.start() - 12):m.start()].casefold()
                prefixed = bool(re.search(r"(ngày|ថ្ងៃទី|ទី|วันที่)\s*$", before))
                d = _numeric(g[0], g[1], g[2], ref, prefixed)
            if d:
                out.append(d)
            if d2 and d2 != d:
                out.append(d2)
    return out


# 27/12: chỉ nới cho thông báo, không nới chung. Tin mới hay nhắc mốc cũ ("tôn trọng lệnh ngừng bắn 28/7",
# "thực thi tuyên bố chung 26/10"); nới chung lên 180 ngày thì các tin biên giới đó bị loại trước khi tới AI.
_NOTICE_RE = re.compile(r"^\W*(?:សេចក្[តដ]ីជូនដំណឹង|public\s+(?:notification|notice)\b)", re.IGNORECASE)
_DATED_RE = re.compile(r"ចុះ\s*ថ្ងៃ|\bdated\b", re.IGNORECASE)      # ngày ký văn bản được dẫn chiếu, không phải hạn thông báo


def _is_expired_notice_date(title, day, ref):
    text = str(title or "").translate(_DIGITS)
    return ((ref - day).days <= NOTICE_WINDOW_DAYS and bool(_NOTICE_RE.search(text)) and not _DATED_RE.search(text)
            and any(re.search(rf"(?<!\d){y}(?!\d)", text) for y in (day.year, day.year + 543)))


def title_event_date(title, ref):
    """Ngày muộn nhất trong tiêu đề còn nằm trong cửa sổ tin tức, hoặc None nếu không dùng được.
    Lấy ngày muộn nhất để khoảng ngày ('10–20/12') hay 'họp 22/12 sau vụ 10/12' không bị loại nhầm."""
    if _SKIP_WORDS.search(str(title or "")):
        return None
    dates = [d for d in title_dates(title, ref)
             if (ref - d).days <= TITLE_WINDOW_DAYS or _is_expired_notice_date(title, d, ref)]
    latest = max(dates) if dates else None
    if latest is not None and is_old(latest, ref) and _FOLLOWUP_WORDS.search(str(title or "")):
        return None        # diễn biến mới của sự việc cũ: để AI đọc cả bài quyết định
    return latest


def is_old(event_day, today):
    """True nếu ngày sự kiện cũ hơn hôm qua (so theo ngày, không xét giờ)."""
    return event_day is not None and event_day < today - timedelta(days=KEEP_FROM_DAYS_AGO)


def ai_event_date(d, pub, haystack):
    """d: dict AI trả trong lượt tóm tắt (event_date, event_quote, event_conf). Trả ngày (date) đã soát, hoặc None.
    Dùng lại event_time.parse_entry: phải chắc chắn ('hi'), có câu bằng chứng nằm trong bài, ngày hợp lý."""
    if not isinstance(d, dict) or d.get("event_date") in (None, "", "null"):
        return None
    row = {"d": d.get("event_date"), "p": "day", "c": d.get("event_conf"), "q": d.get("event_quote")}
    ev, why = event_time.parse_entry(row, pub, haystack)
    if why == "out_of_window":
        # 22/12: ngày càng cũ càng bị coi là "AI nhầm" (quá 90 ngày) rồi bỏ, nên bài tháng 7, tháng 8 thành "không rõ ngày"
        # và được gửi. Vẫn đòi chắc chắn + câu trích có thật, chỉ bỏ giới hạn lùi về quá khứ.
        day = stored_date(d.get("event_date"))
        if day is not None and date(pub.year - MAX_BACK_YEARS, 1, 1) <= day < pub:
            ev, why = event_time.parse_entry(row, day, haystack)
    if not ev or ev["prec"] != "day":
        return None
    return ev["end"]


def stored_date(value):
    """Đọc lại ngày đã lưu (chuỗi ISO) trong cache tóm tắt; hỏng thì None."""
    try:
        return date.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


# 22/12: tóm tắt do bot viết luôn mở đầu bằng ngày của sự việc chính ("Vào chiều ngày 14/12/2026 tại Singapore, ...").
# Chỉ nhận ngày nằm trong mệnh đề mở đầu; ngày ở giữa bài thường là bối cảnh.
_SUMMARY_LEAD_RE = re.compile(
    r"^\W*(?:vào\s+)?(?:lúc\s+[\dhg:]+\s*(?:phút\s*)?)?(?:rạng\s+sáng|sáng|trưa|chiều|tối|đêm)?\s*"
    r"(?:thứ\s+\w+,?\s*|chủ\s+nhật,?\s*)?(?:ngày|hôm)\s+(\d{1,2})\s*(?:/|\s+tháng\s+)\s*(\d{1,2})"
    r"(?:\s*(?:/|\s+năm\s+)\s*(20\d{2}))?(?!\d)(?!\s*(?:-|–|đến)\s*\d)", re.IGNORECASE)


def summary_lead_date(summary, today):
    """Ngày sự việc ở câu mở đầu của tóm tắt tiếng Việt; None nếu không mở đầu bằng ngày.
    Thiếu năm: lấy năm gần `today` nhất, nhưng ngày cách xa hơn 60 ngày tới thì là năm trước."""
    m = _SUMMARY_LEAD_RE.match(str(summary or ""))
    if not m:
        return None
    ev = _make(int(m[3]) if m[3] else None, m[2], m[1], today)
    if ev is not None and not m[3] and (ev - today).days > 60:
        ev = _make(ev.year - 1, m[2], m[1], today)
    return ev


_THAI_SHORT_BE_RE = re.compile(
    rf"(\d{{1,2}}\s*(?:{_alt(_TH_MONTHS)})\s*)(?:(25[5-9]\d)|([5-9]\d))(?!\d)(?!\s*[:.]\d)"
    r"(?!\s*(?:ล้าน|พัน|หมื่น|แสน|บาท|%|คน|ราย|วัน|ชั่วโมง|กม|เมตร|ปี))"
)


def thai_years_to_gregorian(text):
    """'16 ธ.ค.68' hoặc '16 ธันวาคม 2568' -> năm 2025. 22/12: AI đọc "68" thành 2026 nên bài cũ một năm thành tin mới."""
    def fix(m):
        year = int(m[2]) if m[2] else 2500 + int(m[3])
        return f"{m[1].rstrip()} {year - 543}"
    return _THAI_SHORT_BE_RE.sub(fix, str(text or ""))


def followup_safe_lead_date(title, summary, today):
    """Như summary_lead_date, nhưng tiêu đề nói về diễn biến mới của việc cũ ("sau vụ...", "điều tra...", "tuyên án...")
    hoặc kỷ niệm thì không dùng: câu mở đầu có thể là ngày của việc cũ."""
    text = str(title or "")
    if _SKIP_WORDS.search(text) or _FOLLOWUP_WORDS.search(text):
        return None
    return summary_lead_date(summary, today)


# 25/12: trang chép lời của Văn phòng Hội đồng Bộ trưởng đăng lại bài phát biểu sau nhiều tuần; ngày phát biểu chỉ nằm ở dòng
# nhãn "CMF: 28/11/2026" đầu thân bài. Chỉ nhận đúng nhãn này: ngày trần ở đầu bài có thể là số/ngày văn bản được dẫn.
_BODY_LABEL_DATE_RE = re.compile(r"(?<!\w)CMF\s*[:：]\s*(\d{1,2})\s*/\s*(\d{1,2})\s*/\s*(20\d{2})(?!\d)")
BODY_LEAD_CHARS = 300


def body_label_date(body):
    """Ngày sự việc ghi ở nhãn "CMF: dd/mm/yyyy" trong phần đầu thân bài; không có nhãn thì None."""
    m = _BODY_LABEL_DATE_RE.search(str(body or "").translate(_DIGITS)[:BODY_LEAD_CHARS])
    return _make(int(m[3]), m[2], m[1], None) if m else None


# 25/12 (SỔ LỖI #50 tái phát): Daily News chặn đọc bài, chỉ mục Bing ghi ngày đăng sai hoặc không có, nên bài tháng 7/2025 thành tin
# mới. Số bài trong link của báo này tăng dần theo thời gian, dùng chung cho /news/ và /articles/. Mốc lấy từ bài đã biết ngày.
# Chỉ nội suy tới mốc cuối: số bài lớn hơn mốc cuối luôn cho qua, nên bảng cũ đi cũng không chặn nhầm bài mới.
_DAILYNEWS_ANCHORS = ((4952495, date(2025, 7, 25)), (6456907, date(2026, 12, 22)))
_DAILYNEWS_PATH_RE = re.compile(r"^/(?:news|articles)/(\d{5,9})/?$")
URL_SERIAL_MARGIN_DAYS = 60      # nội suy lệch khoảng hai tuần giữa hai mốc; chừa rộng để không chặn bài gần đây


def url_serial_date(link):
    """Ngày đăng ước tính theo số bài trong link Daily News; None nếu là báo khác hoặc bài mới hơn mốc cuối."""
    try:
        p = urlparse(str(link or ""))
        host = (p.hostname or "").lower()
    except ValueError:
        return None
    m = _DAILYNEWS_PATH_RE.match(p.path or "") if host in ("dailynews.co.th", "www.dailynews.co.th") else None
    if not m:
        return None
    serial, (n0, d0), (n1, d1) = int(m[1]), *_DAILYNEWS_ANCHORS
    if serial >= n1:
        return None
    if serial <= n0:
        return d0        # cũ hơn hoặc bằng mốc đầu: chắc chắn không mới hơn ngày này
    return d0 + timedelta(days=round((serial - n0) * (d1 - d0).days / (n1 - n0)))


def url_serial_is_old(link, today):
    """True khi số bài cho thấy bài đăng cách `today` hơn URL_SERIAL_MARGIN_DAYS ngày."""
    day = url_serial_date(link)
    return day is not None and (today - day).days > URL_SERIAL_MARGIN_DAYS


# 28/12: bản tin ngắn tiếng Anh mở đầu bằng ngày đăng tường minh ("December 28, 2026 #National ...")
# nhưng nói việc chính xảy ra vào thứ trong tuần trước đó. "on Friday" một mình KHÔNG đủ: "convene in Manila on Friday",
# "takes effect on Friday" là việc sắp tới, còn "protested ... tree planting on Thursday" là phản ứng mới về việc cũ.
# Chỉ nhận ba khuôn chắc chắn là việc đã xong (_DESC_DONE_RE); thấy dấu hiệu tương lai, phản ứng, "today" hoặc
# trùng thứ của ngày đăng thì trả None để giữ tin.
_EN_WEEKDAYS = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
}
_EN_WD = _alt(_EN_WEEKDAYS)
_DESC_ANCHOR_EN_RE = re.compile(rf"^\s*({_EN_M})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b", re.IGNORECASE)
_DESC_ANY_WEEKDAY_RE = re.compile(rf"\b({_EN_WD})\b", re.IGNORECASE)
_DESC_UNSURE_RE = re.compile(
    r"\b(?:today|yesterday|tonight|this\s+(?:morning|afternoon|evening|week)"
    r"|will|would|shall|next|upcoming|coming|due|slated|scheduled|expected|planned|plans?\s+to|set\s+to|to\s+be|(?:is|are)\s+to|ahead\s+of"
    r"|protest\w*|condemn\w*|denounc\w*|demand\w*|reject\w*|den(?:y|ies|ied)|accus\w*|respon[ds]\w*|refut\w*)\b", re.IGNORECASE)
_DESC_DONE_RE = re.compile(
    # "The Ministry of Justice on Friday reviewed ..."
    rf"\bon\s+(?P<a>{_EN_WD})\s+(?:reviewed|met|held|hosted|chaired|signed|approved|adopted|launched|inaugurated|opened|received"
    rf"|visited|announced|issued|released|discussed|agreed|reaffirmed|presided)\b"
    # "..., according to a Ministry of Commerce statement on Saturday."
    # "..., according to a press release issued by the Ministry of Economy and Finance on Wednesday."
    rf"|\baccording\s+to\b[^.;]{{0,80}}\b(?:statement|announcement|press\s+release|release|report)\s+(?:(?:issued|released)\s+by\b[^.;]{{0,80}}\s+)?on\s+(?P<b>{_EN_WD})\b"
    # "... following talks on Friday."
    rf"|\bfollowing\s+(?:talks|a\s+meeting|meetings)\s+on\s+(?P<c>{_EN_WD})\b", re.IGNORECASE)


def desc_event_date(desc, title, ref):
    """Ngày sự việc đã xong suy từ thứ trong tuần khi mô tả mở đầu bằng ngày đăng tiếng Anh đầy đủ; không chắc thì None."""
    title_text = str(title or "")
    if _SKIP_WORDS.search(title_text) or _FOLLOWUP_WORDS.search(title_text):
        return None
    text = str(desc or "")
    m_anchor = _DESC_ANCHOR_EN_RE.match(text)
    if not m_anchor:
        return None
    anchor = _make(int(m_anchor.group(3)), _EN_MONTHS[m_anchor.group(1).lower()], m_anchor.group(2), ref)
    if anchor is None or (ref - anchor).days > TITLE_WINDOW_DAYS or anchor > ref + timedelta(days=1):
        return None
    lead = re.split(r"(?<=[.!?])\s+|\bREAD\s+HERE\b", text[m_anchor.end():], maxsplit=1)[0]
    if _DESC_UNSURE_RE.search(lead) or not _DESC_DONE_RE.search(lead):
        return None
    # Lấy thứ GẦN ngày đăng nhất trong câu; trùng thứ với ngày đăng nghĩa là có diễn biến ngay hôm đăng.
    back = min((anchor.weekday() - _EN_WEEKDAYS[m.group(1).lower()]) % 7 for m in _DESC_ANY_WEEKDAY_RE.finditer(lead))
    return anchor - timedelta(days=back) if back else None
