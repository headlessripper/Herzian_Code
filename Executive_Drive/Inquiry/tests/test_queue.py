from Executive_Drive.Inquiry.queue import SILENCE_S, InquiryQueue


def _q(tmp_path, on=True):
    return InquiryQueue(str(tmp_path / "q.sqlite"), enabled=lambda: on)


def test_curiosity_is_due_now_and_unanswered_waits(tmp_path):
    q = _q(tmp_path)
    q.curious("tidal locking", now=100)
    q.curious("bees", "Do bees sleep?", awaiting=True, now=100)
    first = q.next_due(100)
    assert (first.subject, first.origin, first.question) == ("tidal locking", "curiosity",
                                                            "What is tidal locking?")
    q.done(first.id)
    assert q.next_due(100) is None
    assert q.next_due(100 + SILENCE_S).question == "Do bees sleep?"
    q.close()


def test_user_reply_cancels_only_unanswered(tmp_path):
    q = _q(tmp_path)
    q.curious("bees", "Do bees sleep?", awaiting=True, now=0)
    q.curious("tides", now=0)
    q.user_spoke(now=1)
    assert q.next_due(10_000).subject == "tides"
    assert {r["subject"]: r["status"] for r in q.rows()}["bees"] == "cancelled"
    q.close()


def test_recent_subjects_are_not_repeated(tmp_path):
    q = _q(tmp_path)
    assert q.add("Tides", "q", "curiosity", now=0) is not None
    assert q.add("tides", "q", "curiosity", now=60) is None
    assert q.add("tides", "q", "curiosity", now=8 * 86400) is not None
    q.close()


def test_retry_backs_off_then_drops(tmp_path):
    q = _q(tmp_path)
    i = q.add("x", "q", "curiosity", now=0)
    q.retry(i, now=0)
    assert q.next_due(60) is None and q.next_due(120).id == i
    q.retry(i, now=0)
    q.retry(i, now=0)
    assert q.next_due(10**9) is None
    assert q.rows()[0]["status"] == "dropped"
    q.close()


def test_lower_depth_first_and_disabled_is_a_no_op(tmp_path):
    q = _q(tmp_path)
    q.add("deep", "q", "follow_up", depth=1, now=0)
    q.add("shallow", "q", "curiosity", depth=0, now=5)
    assert q.next_due(10).subject == "shallow"
    q.close()
    off = InquiryQueue(str(tmp_path / "off.sqlite"), enabled=lambda: False)
    assert off.curious("anything") is None and off.next_due(10**9) is None
    off.close()
