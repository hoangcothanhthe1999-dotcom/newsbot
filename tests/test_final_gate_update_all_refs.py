"""25/12: Kiểm tra update không chỉ so với tin C được AI trỏ tới mà còn với các tin C khác cùng sự kiện trong refs.

Ca thật 24/12:
- W22 (NBC giới hạn 500 USD / 2 tuần qua KHQR): C1=W6 đã có đủ 500 USD/2 tuần/KHQR, C2=W4 rỗng tóm tắt; AI trỏ C2 -> lọt update.
- W15 (Cảnh sát Hàn Quốc trục xuất 146 tội phạm): C1 là tin cùng lô không có 146, C2=W14 đã có 146; AI trỏ C1 -> lọt update.
"""
import final_gate as fg


def _update_row(ref_idx, fact, kind):
    return {"rel": "yes", "ev": "update", "ref": ref_idx, "why": "", "fact": fact, "kind": kind}


def test_w22_update_dropped_when_number_already_in_another_same_event_ref():
    w6 = (
        "Hệ thống ngân hàng trong nước, khu vực và toàn cầu hứng chịu tấn công mạng cấp độ cao, "
        "Ngân hàng Quốc gia Campuchia quyết định điều chỉnh tạm thời dịch vụ ngân hàng di động — "
        "Ngân hàng Quốc gia Campuchia ban hành các biện pháp phòng ngừa tạm thời kéo dài 2 tuần tính từ ngày 25/12/2026. "
        "Theo đó, các giao dịch chuyển tiền và thanh toán xuyên tổ chức qua mã KHQR bị giới hạn không quá 500 USD mỗi giao dịch."
    )
    w4 = "Ngân hàng Quốc gia Campuchia | Thông báo về việc điều chỉnh tạm thời dịch vụ thanh toán di động và biện pháp phòng ngừa cho công chúng"
    w22 = (
        "NBC ban hành biện pháp trong 2 tuần, giới hạn chuyển khoản và thanh toán xuyên cơ sở qua KHQR không quá 500 USD mỗi giao dịch — "
        "Trước tình trạng hệ thống ngân hàng bị tấn công mạng cấp độ cao, Ngân hàng Quốc gia Campuchia ban hành các biện pháp tạm thời trong 2 tuần, "
        "giới hạn chuyển khoản và thanh toán qua KHQR tối đa 500 USD mỗi giao dịch."
    )
    row = _update_row(1, "giới hạn chuyển khoản qua KHQR không quá 500 USD", "số liệu")
    assert fg.decide(row, w22, [w6, w4], False) == (fg.DROP, "update_without_new_fact")


def test_w15_update_dropped_when_number_already_in_second_ref():
    c1_dropped = "Cảnh sát Hàn Quốc khen thưởng lực lượng đặc nhiệm triệt phá tội phạm tại Campuchia"
    w14 = (
        "Hàn Quốc hồi hương 146 tội phạm trốn chạy nước ngoài trong chiến dịch quy mô lớn — "
        "Từ ngày 23/11 đến 22/12/2026, lực lượng cảnh sát Hàn Quốc phối hợp với nhà chức trách 7 quốc gia "
        "đã thực hiện chiến dịch trục xuất và đưa về nước 146 đối tượng trốn truy nã quốc tế."
    )
    w15 = (
        "Cảnh sát Hàn Quốc vinh danh lực lượng trục xuất kỷ lục 146 tội phạm quốc tế — "
        "Cảnh sát Hàn Quốc đã tổ chức buổi gặp mặt vào ngày 24/12/2026 để biểu dương lực lượng tham gia "
        "chiến dịch trục xuất kỷ lục 146 tội phạm trốn truy nã quốc tế từ 7 quốc gia trong vòng một tháng qua."
    )
    row = _update_row(0, "trục xuất kỷ lục 146 tội phạm quốc tế", "số liệu")
    assert fg.decide(row, w15, [c1_dropped, w14], False) == (fg.DROP, "update_without_new_fact")


def test_decision_already_in_another_same_event_ref_is_dropped():
    ref_full = (
        "Bộ Nội vụ, Ngân hàng Quốc gia và Tổng cục Cảnh sát Quốc gia công bố đường dây nóng 1245 "
        "và ứng dụng Crime Tip để người dân báo cáo tội phạm trực tuyến ngay lập tức."
    )
    ref_short = "Bộ Nội vụ và Ngân hàng Quốc gia họp bàn giải pháp phòng chống lừa đảo trực tuyến."
    dup = (
        "Cơ quan chức năng công bố đường dây nóng 1245 và ứng dụng Crime Tip báo cáo tội phạm trực tuyến — "
        "Bộ Nội vụ, Ngân hàng Quốc gia và Tổng cục Cảnh sát Quốc gia đưa vào vận hành đường dây nóng 1245 và ứng dụng Crime Tip."
    )
    row = _update_row(1, "công bố đường dây nóng 1245 và ứng dụng Crime Tip", "quyết định")
    assert fg.decide(row, dup, [ref_full, ref_short], False) == (fg.DROP, "update_without_new_fact")


def test_legit_update_kept_even_when_unrelated_ref_contains_same_number():
    ref_meeting = "Hội đồng Phát triển Campuchia (CDC) họp xem xét các dự án đầu tư mới trong tháng 12."
    unrelated = "Du lịch Siem Reap đón 3.000 du khách quốc tế trong tuần lễ hội văn hóa cuối năm."
    w48 = (
        "CDC xem xét các dự án đầu tư trị giá 391 triệu USD dự kiến tạo ra 3.000 việc làm — "
        "Hội đồng Phát triển Campuchia (CDC) vừa xem xét các dự án đầu tư với tổng vốn 391 triệu USD, "
        "dự kiến sẽ tạo ra khoảng 3.000 việc làm cho người lao động."
    )
    row = _update_row(0, "dự kiến tạo ra 3.000 việc làm", "số liệu")
    assert fg.decide(row, w48, [ref_meeting, unrelated], False) == (fg.KEEP, "update")


def test_w6_legit_first_detail_update_over_empty_summary_ref_is_kept():
    w4 = "Ngân hàng Quốc gia Campuchia | Thông báo về việc điều chỉnh tạm thời dịch vụ thanh toán di động và biện pháp phòng ngừa cho công chúng"
    other_bank = "Hiệp hội Ngân hàng Campuchia lên kế hoạch tăng cường an ninh mạng cho các ngân hàng thành viên."
    w6 = (
        "Hệ thống ngân hàng hứng chịu tấn công mạng, Ngân hàng Quốc gia Campuchia điều chỉnh tạm thời dịch vụ di động — "
        "Ngân hàng Quốc gia Campuchia ban hành biện pháp tạm thời kéo dài 2 tuần, giới hạn chuyển khoản qua mã KHQR tối đa 500 USD."
    )
    row = _update_row(0, "giới hạn chuyển khoản qua mã KHQR tối đa 500 USD", "số liệu")
    assert fg.decide(row, w6, [w4, other_bank], False) == (fg.KEEP, "update")


def test_dropped_same_batch_ref_does_not_block_next_item():
    """Tin A cùng lô bị loại (ref_eligible=False) chứa số 146 KHÔNG được chặn tin B cùng sự kiện đến sau."""
    dropped_a = (
        "Cảnh sát Hàn Quốc hồi hương 146 tội phạm trốn chạy nước ngoài trong chiến dịch quy mô lớn — "
        "Lực lượng cảnh sát Hàn Quốc phối hợp với 7 quốc gia trục xuất 146 đối tượng trốn truy nã quốc tế."
    )
    old_sent = "Hàn Quốc mở chiến dịch truy bắt tội phạm trốn chạy nước ngoài tại nhiều quốc gia."
    item_b = (
        "Cảnh sát Hàn Quốc vinh danh lực lượng trục xuất kỷ lục 146 tội phạm quốc tế — "
        "Cảnh sát Hàn Quốc biểu dương lực lượng tham gia chiến dịch trục xuất kỷ lục 146 tội phạm trốn truy nã quốc tế từ 7 quốc gia."
    )
    row = _update_row(1, "trục xuất kỷ lục 146 tội phạm quốc tế", "số liệu")
    assert fg.decide(row, item_b, [dropped_a, old_sent], False, ref_eligible=[False, True]) == (fg.KEEP, "update")
    assert fg.decide(row, item_b, [dropped_a, old_sent], False, ref_eligible=[True, True]) == (fg.DROP, "update_without_new_fact")


def test_bot_final_gate_verdicts_ignores_dropped_same_batch_ref_and_uses_kept(monkeypatch):
    """Đo thẳng bot._final_gate_verdicts: tin A cùng lô bị drop không chặn tin B; nếu A được keep thì chặn B."""
    import json
    import time

    import bot

    now = time.time()
    past_item = {
        "id": "past1",
        "title": "Korea launches campaign against overseas fugitives",
        "title_vi": "Hàn Quốc mở chiến dịch truy bắt tội phạm trốn chạy nước ngoài",
        "summary": "Cảnh sát Hàn Quốc phối hợp với nhiều quốc gia triển khai chiến dịch truy bắt tội phạm lừa đảo xuyên quốc gia.",
        "source": "Example",
        "ts": now - 3600,
        "to": {"111": now - 3600},
    }
    item_a = {
        "id": "batch_a",
        "title": "Korea repatriates 146 fugitives",
        "title_vi": "Hàn Quốc hồi hương 146 tội phạm trốn chạy nước ngoài trong chiến dịch quy mô lớn",
        "summary": "Cảnh sát Hàn Quốc phối hợp 7 quốc gia trục xuất 146 tội phạm trốn truy nã quốc tế trong chiến dịch quy mô lớn.",
        "source": "Example A",
        "ts": now - 20,
    }
    item_b = {
        "id": "batch_b",
        "title": "Korea police honor team for 146 fugitives",
        "title_vi": "Cảnh sát Hàn Quốc vinh danh lực lượng trục xuất kỷ lục 146 tội phạm quốc tế",
        "summary": "Cảnh sát Hàn Quốc biểu dương lực lượng tham gia chiến dịch trục xuất kỷ lục 146 tội phạm trốn truy nã quốc tế từ 7 quốc gia.",
        "source": "Example B",
        "ts": now - 10,
    }

    def _run_case(a_rel):
        monkeypatch.setitem(bot.STATE, "items", {"past1": dict(past_item)})
        monkeypatch.setitem(bot.STATE, "final_gate_seen", {})
        # Trong chunk=[item_a, item_b], item_b thấy C1=item_a (cùng lô) và C2=past_item (hoặc ngược lại).
        # Tìm đúng vị trí past_item trong prompt để AI trỏ vào past_item (chưa có 146).
        def _fake_gate_ai(prompt):
            b_block = prompt.split("TIN 2")[1]
            c_lines = [l.strip() for l in b_block.splitlines() if l.strip().startswith("C")]
            past_c = next(l.split(".")[0] for l in c_lines if "mở chiến dịch truy bắt" in l)
            return json.dumps([
                {"i": 1, "viec": "trục xuất 146 tội phạm", "rel": a_rel, "why": "test", "ev": "new"},
                {"i": 2, "viec": "trục xuất 146 tội phạm", "rel": "yes", "why": "test", "ev": "update",
                 "of": past_c, "fact": "trục xuất kỷ lục 146 tội phạm quốc tế", "kind": "số liệu"},
            ], ensure_ascii=False)

        monkeypatch.setattr(bot, "_gate_ai", _fake_gate_ai)
        monkeypatch.setattr(bot, "ai_track", lambda _p, fn, *a, **kw: fn(*a, **kw))
        monkeypatch.setattr(bot, "_count_ai_stage", lambda _s: None)
        return bot._final_gate_verdicts("111", [(dict(item_a), set()), (dict(item_b), set())], now)

    verdicts_a_dropped = _run_case("no")
    assert verdicts_a_dropped["batch_a"][0] == fg.DROP
    assert verdicts_a_dropped["batch_b"] == (fg.KEEP, "update")

    verdicts_a_kept = _run_case("yes")
    assert verdicts_a_kept["batch_a"][0] == fg.KEEP
    assert verdicts_a_kept["batch_b"] == (fg.DROP, "update_without_new_fact")
