"""Đo cửa kiểm cuối bằng AI THẬT trên golden/final_gate_cases.jsonl (tin đã gửi 16-22/12, có nhãn).

Chạy: python scripts/eval_final_gate.py [--holdout | --set-2412 | (--set-2612 | --set-2912) [--extra-refs]] [--candidate | --second-look [--memo]] [--limit N] (cần khóa AI trong môi trường; khoảng 21 lời gọi).
Lượt gọi đi đúng lối bot dùng (bot._gate_ai). Đặt FINAL_GATE_TIERS="model:mức" để đo riêng một model.
In tỷ lệ chặn rác, chặn trùng, giữ tin ổn và model đã trả lời. Thoát mã 1 khi dưới ngưỡng hoặc AI chấm thiếu,
để dấu xanh luôn có nghĩa là đã đo và đạt.
"""
import argparse
import collections
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import bot
import final_gate

PATH = os.path.join(ROOT, "golden", "final_gate_cases.jsonl")          # bộ dùng để chỉnh câu hỏi
# Bộ xác nhận: nhãn đọc lại và chốt trước khi chạy AI, không chỉnh câu hỏi theo bộ này. final_gate_holdout.jsonl từng giữ
# vai này nhưng đã được xem để chỉnh câu hỏi (và có tin trùng bị gắn nhãn "ổn"), nên nay chỉ để tham khảo.
HOLDOUT = os.path.join(ROOT, "golden", "final_gate_confirm.jsonl")
# Tin bot đã gửi 24/12, nhãn theo buổi soát 21:10. Chỉ gồm tin trùng có bản gốc nằm trong danh sách so sánh.
SET_2412 = os.path.join(ROOT, "golden", "final_gate_cases_2412.jsonl")
# Tin bot đã gửi 25/12 - 27/12 06:10, nhãn theo buổi soát 21:50. refs = tin C bot đưa cho AI hôm đó, extra_refs = tin C thêm khi
# GATE_EXTRA_REFS=1, ages_h = số giờ từ lúc gửi từng tin C (refs rồi extra_refs). Gồm cả tin trùng không có bản gốc trong refs.
SET_2612 = os.path.join(ROOT, "golden", "final_gate_cases_2612.jsonl")
# Tin bot đã gửi 27/12 21:10 - 29/12 21:10, nhãn theo buổi soát 28 và 29/12 (tin 28/12 17:35 đổi từ "ổn" sang "trùng"), cùng dạng với
# bộ 2612. goc: bản gốc của tin trùng nằm trong refs, extra_refs hay không có. Không gồm tin cũ, tin lưng chừng, livestream lãnh đạo.
SET_2912 = os.path.join(ROOT, "golden", "final_gate_cases_2912.jsonl")
MIN = {"ổn": 0.90, "rác": 0.70, "trùng": 0.80}     # giữ tin ổn đứng đầu: không đổi rác lấy sót
MAX_UNJUDGED = 0.05


MIN_CASES = 60


def validate(cases):
    """Bộ ca thiếu hoặc sai dạng thì dừng: không để phép đo trên tệp hỏng ra kết quả đẹp."""
    if len(cases) < MIN_CASES or {c.get("label") for c in cases} != set(MIN):
        raise SystemExit(f"Bộ ca đo không hợp lệ: {len(cases)} ca, cần từ {MIN_CASES} ca và đủ nhãn {sorted(MIN)}.")
    if any(not c.get("title") or not isinstance(c.get("refs"), list) or (c["label"] == "trùng" and not c["refs"]) for c in cases):
        raise SystemExit("Bộ ca đo không hợp lệ: có ca thiếu tiêu đề hoặc ca trùng không có tin so sánh.")
    return cases


def load(path=PATH):
    with open(path, encoding="utf-8") as f:
        return validate([json.loads(x) for x in f if x.strip()])


class Patient:
    """Hỏi AI theo đúng lối của bot; chạm giới hạn mỗi phút thì chờ rồi hỏi lại. Hết trần thời gian chờ chung thì thôi chờ,
    để một model hỏng hẳn không kéo cả phép đo quá giờ. Mỗi lô không ai trả lời được in ra và tính là chưa chấm."""

    def __init__(self, tries=3, wait=65, max_wait=480):
        self.tries, self.wait, self.left = tries, wait, max_wait

    def __call__(self, prompt):
        for n in range(self.tries):
            if n:
                if self.left < self.wait:
                    break
                self.left -= self.wait
                time.sleep(self.wait)
            bot._tls.gemini_last_model = None      # threading.local: gán được dù chưa có thuộc tính
            out = bot._gate_ai(prompt)
            if out:
                return out
        print("Một lô không model nào trả lời: tính là chưa chấm.")
        return None


def judge(cases, ask, candidate=False):
    """[(ca, kết luận, lý do, model)]. ask(prompt) -> chữ AI trả. candidate: đo câu hỏi và luật bản thử."""
    out = []
    for start in range(0, len(cases), final_gate.BATCH):
        chunk = cases[start:start + final_gate.BATCH]
        blocks = [bot.gate_block(n, c, bot._gate_ai_text(c), c["refs"]) for n, c in enumerate(chunk, 1)]
        rows = final_gate.parse(bot.ai_json(ask(final_gate.build_prompt("\n\n".join(blocks), candidate))), [len(c["refs"]) for c in chunk])
        model = str(getattr(bot._tls, "gemini_last_model", None) or "dự phòng/không")
        for k, c in enumerate(chunk):
            verdict, why = final_gate.decide(
                rows.get(k), bot._gate_ai_text(c), c["refs"], bot._gate_protected(c),
                protected_no=bot._gate_rescue_no(c, rows.get(k)),
                title=bot._gate_title_vi(c) if candidate else None,
            )
            c["viec"] = (rows.get(k) or {}).get("viec", "")
            c["gate_row"] = rows.get(k)
            out.append((c, verdict, why, model, (rows.get(k) or {}).get("why", "")))
    return out


MEMO_BATCH = 20


def memo_refs(results, ask):
    """{chữ tin C: việc}. Chỉ hỏi cho tin C của những tin câu chính cho gửi, mỗi tin C một lần."""
    texts = list(dict.fromkeys(ref for c, verdict, *_x in results if verdict == final_gate.KEEP for ref in c["refs"]))
    out = {}
    for start in range(0, len(texts), MEMO_BATCH):
        chunk = texts[start:start + MEMO_BATCH]
        rows = final_gate.parse_viec(bot.ai_json(ask(final_gate.build_viec_prompt([t[:700] for t in chunk]))), len(chunk))
        out.update(zip(chunk, rows))
    print(f"Sổ việc: {sum(bool(v) for v in out.values())}/{len(texts)} tin C có việc")
    return out


def second_look(results, ask, memo=None):
    """Lần soát trùng thứ hai trên những tin câu chính cho gửi, đúng lối bot làm khi GATE_SECOND_LOOK=1.
    Bộ ca cũ không có ages_h thì không ghi giờ gửi của tin C."""
    os.environ["GATE_EVENT_MEMO"] = "0" if memo is None else "1"      # đi đúng đường mã bot chạy khi bật công tắc
    out = list(results)
    kept = [k for k, r in enumerate(results) if r[1] == final_gate.KEEP and r[0]["refs"]]
    for start in range(0, len(kept), final_gate.BATCH):
        chunk = kept[start:start + final_gate.BATCH]
        refs = [list(zip(results[k][0]["refs"], results[k][0].get("ages_h") or [None] * len(results[k][0]["refs"]))) for k in chunk]
        shown = [[(final_gate.with_viec(t, (memo or {}).get(t)), age) for t, age in r] for r in refs]
        blocks = [bot.gate_second_block(n, results[k][0], r) for n, (k, r) in enumerate(zip(chunk, shown), 1)]
        answer = bot.ai_json(ask(final_gate.build_second_look("\n\n".join(blocks), memo is not None)))
        for n, ref in final_gate.parse_second_look(answer, [len(r) for r in refs]).items():
            c, _verdict, _why, model, _ai = results[chunk[n]]
            if final_gate.update_beats_second_look(c.get("gate_row"), ref, refs[n][ref][0]):
                continue
            out[chunk[n]] = (c, final_gate.DROP, "second_look", model, f"trùng C{ref + 1}: {str(refs[n][ref][0])[:80]}")
    return out


def report(results):
    """(các dòng in, đạt?)"""
    right = {"ổn": final_gate.KEEP, "rác": final_gate.DROP, "trùng": final_gate.DROP}
    lines, ok = [], bool(results)
    lines.append("Model trả lời: " + ", ".join(f"{m} {n}" for m, n in collections.Counter(r[3] for r in results).most_common()))
    held = sum(r[1] == final_gate.HOLD for r in results)
    lines.append(f"Chưa chấm: {held}/{len(results)}")
    ok = ok and held <= MAX_UNJUDGED * len(results)
    for label, need in MIN.items():
        rows = [r for r in results if r[0]["label"] == label and r[1] != final_gate.HOLD]
        good = sum(r[1] == right[label] for r in rows)
        rate = good / len(rows) if rows else 0.0
        ok = ok and rate >= need
        lines.append(f"{'ĐẠT' if rate >= need else 'KHÔNG ĐẠT'} | {label}: đúng {good}/{len(rows)} ({rate:.0%}, cần {need:.0%})")
        for c, verdict, why, _m, ai_why in rows:
            if verdict != right[label]:
                lines.append(f"   sai: {verdict}/{why} | {ai_why} | {(c.get('title_vi') or c['title'])[:100]}")
    return lines, ok


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--holdout", action="store_true", help="đo trên bộ xác nhận; bộ này phải đạt mới được bật cửa cuối")
    ap.add_argument("--set-2412", action="store_true", help="đo trên tin đã gửi 24/12")
    ap.add_argument("--set-2612", action="store_true", help="đo trên tin đã gửi 25/12 - 27/12 06:10")
    ap.add_argument("--set-2912", action="store_true", help="đo trên tin đã gửi 27/12 21:10 - 29/12 21:10")
    ap.add_argument("--extra-refs", action="store_true", help="thêm tin C như khi GATE_EXTRA_REFS=1 (chỉ bộ 2612 và 2912 có dữ liệu này)")
    ap.add_argument("--second-look", action="store_true", help="đo thêm lần soát trùng thứ hai, in cả hai kết quả")
    ap.add_argument("--memo", action="store_true", help="kèm --second-look: đo thêm lần soát thứ hai có sổ việc, trên cùng kết quả câu chính")
    ap.add_argument("--candidate", action="store_true", help="đo câu hỏi bản thử, bot chưa dùng")
    a = ap.parse_args()
    if a.memo and not a.second_look:
        ap.error("--memo phải đi cùng --second-look")
    path, name = (HOLDOUT, "XÁC NHẬN") if a.holdout else (SET_2412, "TIN 24/12") if a.set_2412 else \
        (SET_2612, "TIN 25-27/12") if a.set_2612 else (SET_2912, "TIN 28-29/12") if a.set_2912 else (PATH, "CHỈNH")
    cases = load(path)
    if a.extra_refs:
        if path not in (SET_2612, SET_2912):
            ap.error("--extra-refs chỉ dùng với --set-2612 hoặc --set-2912")
        cases = [{**c, "refs": c["refs"] + c["extra_refs"]} for c in cases]
        print("Có thêm tin C tìm theo chữ gốc Latinh, chữ Khmer và Thủ tướng Thái Lan")
    print(f"Bộ ca: {name} | câu hỏi: {'BẢN THỬ' if a.candidate else 'ĐANG DÙNG'}")
    print("Bậc model: " + ", ".join(":".join(t) for t in bot._final_gate_tiers()))
    ask = Patient()
    results = judge(cases[:a.limit] if a.limit else cases, ask, a.candidate)
    if a.second_look:
        lines, _ok = report(results)
        print("--- CHỈ CÂU CHÍNH\n" + "\n".join(lines) + "\n--- THÊM LẦN SOÁT THỨ HAI")
        main_results = results
        results = second_look(main_results, ask)
        if a.memo:
            lines, _ok = report(results)
            print("\n".join(lines) + "\n--- SOÁT THỨ HAI CÓ SỔ VIỆC")
            results = second_look(main_results, ask, memo_refs(main_results, ask))
    for n, (c, verdict, why, model, _ai) in enumerate(results):
        print(f"CA|{n}|{c['label']}|{verdict}|{why}|{model}|{c.get('goc', '')}|{c['id']}")
    lines, ok = report(results)
    print("\n".join(lines))
    print("KẾT LUẬN: " + ("ĐẠT" if ok else "KHÔNG ĐẠT"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
