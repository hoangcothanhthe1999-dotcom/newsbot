import filter_rules as f


def test_national_drug_agency_summary_kept_cases_still_dropped():
    keep = "National Anti-Drug Authority annual review: 20,000 drug suspects arrested in 2026"
    drop = "Police arrest two men and seize drugs in Kandal"
    assert not f.is_routine_drug_enforcement({"title": keep, "desc": ""})
    assert f.is_routine_drug_enforcement({"title": drop, "desc": ""})
