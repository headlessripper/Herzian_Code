import random
from dataclasses import replace

from ProvingGround.cognition.contestants import (BareChatContestant, OrganContestant,
                                                 load_temperament, parse_choice, play)
from ProvingGround.cognition.tasks import CardSort, IowaGambling, Reversal
from Self_Drive.Identity import Identity

TEMP = Identity.generate(seed=11).temperament


def _mean(metric, task_cls, contestant, seeds=range(5), **kw):
    vals = []
    for s in seeds:
        c = contestant(s)
        vals.append(play(task_cls(seed=s, **kw), c)[metric])
        c.close()
    return sum(vals) / len(vals)


class RandomPlayer:
    def __init__(self, seed):
        self.rng, self.invalid = random.Random(seed), 0

    def begin(self, task):
        pass

    def choose(self, task):
        return self.rng.choice(task.options(organs=False))

    def feedback(self, task, choice, outcome):
        pass

    def close(self):
        pass


def test_organs_beat_random_on_gambling_and_reversal():
    organs = lambda s: OrganContestant(TEMP, seed=s)
    assert _mean("net_last40", IowaGambling, organs) > _mean("net_last40", IowaGambling, RandomPlayer) + 8
    assert _mean("trials_to_criterion", Reversal, organs) < _mean("trials_to_criterion", Reversal, RandomPlayer)


def test_threat_sensitivity_avoids_the_big_loss_decks():
    def bad_share(sens):
        t = replace(TEMP, threat_sensitivity=sens)
        tot = 0
        for s in range(6):
            task, c = IowaGambling(seed=s), OrganContestant(t, seed=s)
            play(task, c)
            tot += sum(p in "AB" for p in task.picks[-40:])
            c.close()
        return tot
    assert bad_share(1.0) < bad_share(0.1)


def test_organs_sort_cards_by_rule():
    c = OrganContestant(TEMP, seed=0)
    m = play(CardSort(seed=0), c)
    c.close()
    assert m["categories"] >= 1 and c.invalid == 0


def test_parse_choice():
    assert parse_choice("I'll take deck C.", ["A", "B", "C", "D"]) == "C"
    assert parse_choice("C", ["A", "B", "C", "D"]) == "C"
    assert parse_choice("card 3", ["1", "2", "3", "4"]) == "3"
    assert parse_choice("A good pick is D.", ["A", "B", "C", "D"]) == "D"
    assert parse_choice("Cat", ["A", "B", "C", "D"]) is None
    assert parse_choice("nothing to say", ["A", "B"]) is None


class Cortex:
    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def chat(self, messages, **kw):
        self.calls.append(messages)
        return self.answer


def test_bare_model_plays_through_chat_and_counts_invalid_answers():
    llm = Cortex("Deck C")
    c = BareChatContestant(llm, seed=0)
    m = play(IowaGambling(seed=0, trials=20), c)
    assert m["net_last40"] == 20 and c.invalid == 0
    last = llm.calls[-1]
    assert last[0]["role"] == "system" and "Deck C: you won 50" in last[-1]["content"]
    confused = BareChatContestant(Cortex("hmm, hard to say"), seed=0)
    play(IowaGambling(seed=0, trials=10), confused)
    assert confused.invalid == 10


def test_temperament_comes_from_the_live_identity_or_a_seed(tmp_path, monkeypatch):
    import ProvingGround.cognition.contestants as C
    monkeypatch.setattr(C, "LIVE_IDENTITY", str(tmp_path / "none.json"))
    assert load_temperament(3) == Identity.generate(seed=3).temperament
    Identity.generate(seed=8).save(str(tmp_path / "id.json"))
    monkeypatch.setattr(C, "LIVE_IDENTITY", str(tmp_path / "id.json"))
    assert load_temperament(3) == Identity.generate(seed=8).temperament
