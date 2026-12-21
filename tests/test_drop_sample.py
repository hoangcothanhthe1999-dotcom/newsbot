"""21/12: lấy mẫu tin bị loại để đo loại nhầm."""
from scripts import drop_sample as d


def _log(*rows):
    return "\n".join(f"DEC|{t}|{st}|{s}|{r}|src|Tiêu đề {t}|https://example.org/{t}" for t, st, s, r in rows)


def test_chi_lay_tin_bi_loai_va_chia_theo_nhom():
    log = _log(("a", "collect", "dropped", "keyword_mismatch"), ("b", "send", "dropped", "morning_queue_capped"),
               ("c", "collect", "dropped", "keyword_mismatch"), ("d", "send", "sent", "sent"),
               ("e", "send", "dropped", "already_sent"))
    items = d.dropped_items([log])
    assert {x["tid"] for x in items} == {"a", "b", "c"}
    picked = d.sample(items, 2, "2026-12-21")
    assert {g for g, _ in picked} == {"tran_sang", "tu_khoa"}
    assert d.sample(items, 2, "2026-12-21") == picked


def test_khong_co_dec_thi_bao_chua_do_duoc(tmp_path, capsys):
    p = tmp_path / "r.log"
    p.write_text("không có gì", encoding="utf-8")
    assert d.main(["--file", str(p)]) == 1
    assert "chưa đo được" in capsys.readouterr().out
