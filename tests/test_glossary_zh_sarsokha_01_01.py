import bot


def test_glossary_for_chinese_sar_sokha_title():
    # W6 (01/01/2027): "中国公安部部长邀请苏速卡" was mistranslated as "Sar Kheng".
    text = "中国公安部部长邀请苏速卡 出席全球公共安全合作论坛"
    got = bot.glossary_for(text)
    assert "苏速卡" in got
    assert "Sar Sokha" in got
    assert "Sar Kheng" in got


def test_glossary_for_chinese_sar_sokha_negative_case():
    # Unrelated Chinese text without 苏速卡 must not trigger the Sar Sokha rule.
    other = "柬埔寨磅通省拟建腰果工业园 推动农业产业升级转型"
    assert "苏速卡" not in bot.glossary_for(other)
