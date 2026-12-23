import source_lag

NOW = 1_800_000_000.0


def test_summarize_reports_newest_and_lag():
    fetched = {
        "u1": [{"domain": "akp.gov.kh", "source": "AKP", "published_at": NOW - 8 * 3600},
               {"domain": "akp.gov.kh", "source": "AKP", "published_at": NOW - 7.5 * 3600},
               {"domain": "akp.gov.kh", "source": "AKP", "published_at": None}],
        "u2": [{"domain": "example.com", "source": "Khác", "published_at": NOW}],
    }
    out = source_lag.summarize(fetched, NOW)
    assert len(out) == 1
    assert out[0].startswith("LAG_NGUỒN|akp.gov.kh|bài=3|có giờ=2|mới nhất=")
    assert out[0].endswith("cách bây giờ=7.5 giờ")


def test_summarize_no_timed_items_and_bad_input():
    fetched = {"u": [{"domain": "www.worldbank.org", "source": "x"}, "rác", None]}
    assert source_lag.summarize(fetched, NOW) == ["LAG_NGUỒN|worldbank.org|bài=1|có giờ=0|mới nhất=không có giờ"]
    assert source_lag.summarize({}, NOW) == []


def test_candidate_line_truncates_and_escapes():
    line = source_lag.candidate_line("abc", ["A|B", "x" * 200, "c", "d"])
    assert line.startswith("GATE_CAND|abc|n=4|A/B ; ")
    assert line.count(" ; ") == 2      # chỉ 3 tiêu đề đầu
    assert source_lag.candidate_line("abc", []) == "GATE_CAND|abc|n=0|"
