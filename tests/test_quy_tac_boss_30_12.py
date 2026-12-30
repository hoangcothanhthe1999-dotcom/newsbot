"""Boss chấm 16 tin lưng chừng 30/12. AI có làm đúng hay không thì chỉ EvalGolden (gate_tiers=boss) mới đo được."""
import importlib
import os
import sys

import final_gate as fg

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
eb = importlib.import_module("eval_boss_labels")


def test_cau_hoi_neu_du_quyet_dinh_30_12():
    rule = fg.build_prompt("TIN 1").split("Người đọc chốt 30/12")[1].split("- unsure:")[0]
    yes, no = rule.split("+ no:")
    for phrase in ("chào xã giao", "dù chưa ký", "phân tích quan hệ, ngừng bắn", "kể cả dịp lễ", "người tản cư", "ngày lễ quốc gia",
                   "lập trường về xung đột quốc tế", "bị giam giữ", "dù chưa có số", "tăng thương mại"):
        assert phrase in yes
    for phrase in ("bảo vệ tài khoản", "phụ cấp", "FMIS", "cấp tỉnh đi kiểm tra", "Funan Techo", "trái cây"):
        assert phrase in no


def test_bo_ca_boss_va_cach_cham():
    cases = eb.load()
    assert len({c["id"] for c in cases}) == len(cases) == 16
    assert [n for n, c in enumerate(cases, 1) if c["label"] == "rác"] == [8, 12, 13, 14, 15]
    assert eb.score([(cases[0], "keep"), (cases[1], "hold"), (cases[7], "drop"), (cases[11], "keep")]) == {"ổn": (1, 2), "rác": (1, 2)}
