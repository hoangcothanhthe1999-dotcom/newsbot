import final_gate as fg


def test_prompt_keeps_thai_defense_org_reform_and_drops_foreign_moi():
    prompt = fg.build_prompt("TIN 1")
    assert "cải tổ tổ chức" in prompt
    assert "luật tổ chức Bộ Quốc phòng" in prompt
    assert "không cần nhắc Campuchia" in prompt
    assert "nhân sự tướng lĩnh" not in prompt      # ngoài phạm vi chủ đề quân sự Thái Lan đã duyệt
    assert "Bộ Nội vụ" in prompt and "nước ngoài" in prompt
    # Keep existing border/leader protections intact
    assert "Không áp dụng nếu tin có tác động tới xung đột biên giới" in prompt
    # Simulate the two real-world decisions once AI follows the updated rules
    assert fg.decide(
        {"rel": "yes", "ev": "new", "ref": 0, "fact": "", "kind": ""},
        "Công bố Luật Tổ chức Bộ Quốc phòng sửa đổi lần lớn (Thái Lan)",
        [],
        False,
    )[0] == fg.KEEP
    assert fg.decide(
        {"rel": "no", "ev": "new", "ref": 0, "fact": "", "kind": ""},
        "Hệ thống nhắn tin của Bộ Nội vụ Pháp bị tấn công mạng",
        [],
        False,
    )[0] == fg.DROP
