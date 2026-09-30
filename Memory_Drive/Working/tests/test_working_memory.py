from Memory_Drive.Working.working_memory import WorkingMemory


def test_add_and_recent_preserve_order():
    wm = WorkingMemory(capacity=8)
    wm.add("user", "hi")
    wm.add("alpha", "hello")
    assert [t.text for t in wm.recent()] == ["hi", "hello"]


def test_capacity_evicts_oldest_turns():
    wm = WorkingMemory(capacity=1)  # keep 2*capacity = 2 turns
    wm.add("user", "one")
    wm.add("alpha", "two")
    wm.add("user", "three")
    assert [t.text for t in wm.recent()] == ["two", "three"]


def test_as_context_formats_dialogue():
    wm = WorkingMemory()
    wm.add("user", "how are you")
    wm.add("alpha", "good")
    assert wm.as_context() == "User: how are you\nAlpha: good"


def test_blank_text_ignored():
    wm = WorkingMemory()
    wm.add("user", "   ")
    assert wm.recent() == []


def test_clear_empties_buffer():
    wm = WorkingMemory()
    wm.add("user", "x")
    wm.clear()
    assert wm.recent() == []
