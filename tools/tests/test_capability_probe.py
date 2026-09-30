from tools.capability_probe import capability_delta


def test_delta_scores_help_neutral_hurt():
    on = {"a": True, "b": True, "c": False}
    off = {"a": False, "b": True, "c": True}
    d = capability_delta(on, off)
    assert d == {"a": 1, "b": 0, "c": -1}


def test_delta_ignores_unmatched_keys():
    assert capability_delta({"a": True}, {}) == {"a": 0}


class _WS:
    """Minimal workspace double exposing the three recall paths."""
    def __init__(self, appraiser):
        self.appraiser = appraiser
        self.controller = None
        self._last_bridge_acts = ["stale"]

    def _recall_concepts(self, cue):
        self._last_bridge_acts = [0.6]
        return ["proof by cofactor expansion"]

    def _recall_semantic(self, cue):
        return ["flat semantic hit"]

    def _recall_episodes(self, cue):
        return []


def test_workspace_recall_follows_the_organ_toggle():
    from tools.capability_probe import _workspace_recall
    on_recalled, on_bridge = _workspace_recall(_WS(appraiser=object()), "q")
    off_recalled, off_bridge = _workspace_recall(_WS(appraiser=None), "q")
    assert on_recalled == ["proof by cofactor expansion"] and on_bridge == [0.6]
    # organ off: concept-spread never runs, so no (stale) bridged activations leak
    assert off_recalled == ["flat semantic hit"] and off_bridge == []
