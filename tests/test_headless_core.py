import inspect


def test_alpha_imports_headless_without_pyside6():
    from Core import Alpha  # must not raise (currently NameError on QObject)
    # the dangling GUI helpers are gone
    for name in ("_ReplySignals", "_ReplyWorker", "UISignals", "_LoaderShim"):
        assert not hasattr(Alpha, name), f"{name} should have been deleted"
    # no PySide6 import survives in the module source
    src = inspect.getsource(Alpha)
    assert "PySide6" not in src, "Alpha.py must not import PySide6"


def test_brain_has_no_window_param_and_does_not_block_on_init():
    from Core import Alpha
    params = inspect.signature(Alpha.Brain.__init__).parameters
    assert "window" not in params, "Brain.__init__ must not take a window"
    # __init__ must not block on the voice loop
    init_src = inspect.getsource(Alpha.Brain.__init__)
    assert "asyncio.run(self.short())" not in init_src, \
        "Brain.__init__ must not start the blocking voice assistant loop"


def test_event_sink_routes_and_is_failsoft():
    from Core import Alpha
    got = []
    Alpha.set_event_sink(lambda name, value: got.append((name, value)))
    try:
        Alpha._ui("thought", "hello")
        assert ("thought", "hello") in got
        # a raising sink is swallowed (no exception escapes _ui)
        Alpha.set_event_sink(lambda n, v: (_ for _ in ()).throw(RuntimeError("boom")))
        Alpha._ui("state", "thinking")  # must not raise
        # unset -> silent no-op
        Alpha.set_event_sink(None)
        Alpha._ui("thought", "ignored")  # must not raise, not recorded
    finally:
        Alpha.set_event_sink(None)
    assert ("thought", "ignored") not in got
