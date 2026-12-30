"""Đo câu hỏi cửa cuối bằng AI THẬT trên các tin lưng chừng do chính Boss chấm (golden/final_gate_boss.jsonl), nhiều vòng.

Chạy: python scripts/eval_boss_labels.py [--rounds 3]. Ngưỡng đặt trước khi đo: đúng từ 80% ở CẢ hai phía giữ và bỏ.
Các tin này đã được dùng để viết câu hỏi, nên kết quả chỉ chứng minh AI hiểu luật, không đo được tin mới.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eval_final_gate as ev

PATH = os.path.join(ev.ROOT, "golden", "final_gate_boss.jsonl")
MIN_RIGHT = 0.80


def load():
    with open(PATH, encoding="utf-8") as f:
        return [json.loads(x) for x in f if x.strip()]


def score(results):
    """{nhãn: (số đúng, tổng)}. Tin AI chưa chấm (hold) tính là sai để thiếu lượt gọi không thành "đạt"."""
    out = {}
    for case, verdict, *_rest in results:
        good, total = out.get(case["label"], (0, 0))
        out[case["label"]] = (good + (verdict == ("keep" if case["label"] == "ổn" else "drop")), total + 1)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rounds", type=int, default=3)
    rounds = max(1, ap.parse_args().rounds)
    ask, results = ev.Patient(), []
    for n in range(rounds):
        for row in ev.judge(load(), ask):
            results.append(row)
            print(f"BOSS|{n + 1}|{row[0]['label']}|{row[1]}|{row[2]}|{row[0]['title_vi'][:80]}|{row[4]}")
    ok = True
    for label, (good, total) in sorted(score(results).items()):
        print(f"{'GIỮ' if label == 'ổn' else 'BỎ'}: đúng {good}/{total}")
        ok &= good / total >= MIN_RIGHT
    print("KẾT LUẬN: " + ("ĐẠT" if ok else "KHÔNG ĐẠT"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
