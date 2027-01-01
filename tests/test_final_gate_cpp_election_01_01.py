"""Hồi quy 01/01/2027: quy tắc loại họp hành chính của NEC trong final_gate không được
mở rộng thành 'họp bầu cử/NEC' đè lên mảng CPP và chuẩn bị bầu cử xã 2027 (ca c7b12d71).
"""
import final_gate


def test_final_gate_prompt_does_not_override_cpp_commune_election_2027():
    prompt = final_gate.build_prompt("TIN 1: Bộ trưởng Keo Rottanak gặp hơn 300 ứng viên hội đồng xã nhiệm kỳ VI năm 2027\n")
    # Không còn cụm quá rộng 'họp bầu cử/NEC' ở nhánh + no vốn ghi đè mảng bầu cử xã 2027
    assert "họp bầu cử/NEC" not in prompt
    # Vẫn giữ loại phát biểu khai mạc / họp hành chính của NEC không có số liệu hay mốc mới
    assert "NEC" in prompt and "khai mạc" in prompt
    # Làm rõ ngoại lệ giữ cho hoạt động CPP / lãnh đạo / bộ trưởng chuẩn bị bầu cử xã 2027 ngay tại mục + no
    no_section = prompt.split("+ no:", 1)[1]
    assert "bầu cử xã 2027" in no_section


def test_final_gate_decide_keeps_cpp_election_and_drops_routine_nec():
    refs = ["Thông báo về việc tuyển chọn thành phần Ủy ban Bầu cử Thủ đô và Tỉnh"]
    cpp_row = {"rel": "yes", "ev": "new", "ref": None, "why": "CPP chuẩn bị bầu cử xã 2027", "viec": "", "fact": "", "kind": ""}
    nec_row = {"rel": "no", "ev": "new", "ref": None, "why": "Họp khai mạc NEC không có mốc mới", "viec": "", "fact": "", "kind": ""}
    assert final_gate.decide(cpp_row, "Keo Rottanak gặp 300 ứng viên hội đồng xã 2027", refs, protected=False) == (final_gate.KEEP, "ok")
    assert final_gate.decide(nec_row, "Phát biểu khai mạc họp hành chính NEC", refs, protected=False) == (final_gate.DROP, "not_relevant")
