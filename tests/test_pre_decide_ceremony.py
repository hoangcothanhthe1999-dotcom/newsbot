from bot import CAMBO_TAG, pre_decide


def _it(title, desc=""):
    return {"title": title, "desc": desc, "link": "https://example.com/a"}


def test_leader_ceremony_goes_to_ai():
    it = _it("Hun Manet attends pagoda inauguration in Cambodia")
    assert pre_decide(CAMBO_TAG, it) is None


def test_minister_charity_goes_to_ai():
    it = _it("Cambodian minister donates rice at charity event")
    assert pre_decide(CAMBO_TAG, it) is None


def test_leader_policy_goes_to_ai_instead_of_keyword_auto_keep():
    it = _it("Hun Manet announces new investment policy for Cambodia")
    assert pre_decide(CAMBO_TAG, it) is None


def test_border_story_with_junk_word_still_kept():
    it = _it("Cambodia border: tourism halted after ceasefire violation")
    assert pre_decide(CAMBO_TAG, it) is True
