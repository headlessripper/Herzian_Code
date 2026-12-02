"""The person's profile (first run, initials from the account) and a session's Chat / Work / Auto style."""
from herzian.core.router import Route
from herzian.server.profile import Profile, initials
from herzian.server.session import styled


def test_initials_and_profile(tmp_path):
    assert initials("nate great") == "NG" and initials("nate") == "N" and initials("") == "?"
    p = Profile(str(tmp_path / "profile.json"))
    v = p.view()
    assert not v["onboarded"] and v["name"] == v["systemName"]
    v = p.update({"name": "Ikenna Great", "callMe": "Nate"}, onboarded=True)
    assert v["initials"] == "IG" and v["callMe"] == "Nate" and Profile(str(tmp_path / "profile.json")).view()["onboarded"]


def test_a_pinned_style_overrides_the_router():
    talk, work = Route("chat", 0.9, "rules"), Route("execute", 0.9, "rules")
    assert styled(talk, "auto") is talk and styled(work, "auto") is work
    assert styled(talk, "work").mode == "execute" and styled(work, "chat").mode == "chat"
