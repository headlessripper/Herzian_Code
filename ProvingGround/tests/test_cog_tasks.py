import random

from ProvingGround.cognition.tasks import CardSort, IowaGambling, Reversal


def _play(task, pick):
    while not task.done:
        task.act(pick(task))
    return task.metrics()


def test_igt_schedule_nets_minus_or_plus_250_per_10_cards():
    for deck, net in (("A", -250), ("B", -250), ("C", 250), ("D", 250)):
        t = IowaGambling(seed=3, trials=10)
        total = sum(t.act(deck).reward for _ in range(10))
        assert total == net, deck


def test_igt_is_deterministic_and_the_bands_bracket():
    a = [IowaGambling(seed=5, trials=30).act("B").reward for _ in range(1)]
    t1, t2 = IowaGambling(seed=5, trials=30), IowaGambling(seed=5, trials=30)
    assert [t1.act("A").reward for _ in range(10)] == [t2.act("A").reward for _ in range(10)]
    assert a
    good = _play(IowaGambling(seed=1, trials=100), lambda t: "C")
    bad = _play(IowaGambling(seed=1, trials=100), lambda t: "A")
    assert good["net_last40"] == 40 and good["net_total"] == 100
    assert bad["net_last40"] == -40 and good["money"] > bad["money"]


def test_reversal_flips_and_criterion():
    t = Reversal(seed=2, trials=80)
    goods = []
    while not t.done:
        goods.append(t.good)
        t.act(t.good)
    assert goods[0] != goods[30] and goods[30] != goods[55] and goods[29] == goods[0]
    m = t.metrics()
    assert m["trials_to_criterion"] == 8 and m["perseverative_errors"] == 0
    stuck = _play(Reversal(seed=2, trials=80), lambda t: "A")
    assert stuck["trials_to_criterion"] > 15 and stuck["perseverative_errors"] >= 25


def test_reversal_outcomes_do_not_depend_on_the_player():
    r1, r2 = Reversal(seed=9, trials=20), Reversal(seed=9, trials=20)
    assert [r1.act("A").reward for _ in range(20)] == [r2.act("A").reward for _ in range(20)]


def test_wcst_switches_after_ten_correct_and_counts_perseveration():
    oracle = CardSort(seed=4, cards=64)
    while not oracle.done:
        oracle.act(oracle.rule)                        # organs' view: name the rule
    m = oracle.metrics()
    assert m["categories"] == 6 and m["errors"] == 0 and m["trials"] == 60
    stuck = CardSort(seed=4, cards=64)
    while not stuck.done:
        stuck.act("colour")                            # never switches off colour
    s = stuck.metrics()
    assert s["categories"] == 1 and s["perseverative_errors"] > 5


def test_wcst_chat_view_takes_key_card_numbers():
    t = CardSort(seed=7, cards=64)
    assert t.options(organs=False) == ["1", "2", "3", "4"]
    assert t.options(organs=True) == ["colour", "shape", "number"]
    right = str(t.key_for(t.rule) + 1)
    assert t.act(right).correct
    assert "Key cards" in t.instructions and "Card 2/64" in t.prompt()


def test_random_player_misses_what_the_oracle_hits():
    rng = random.Random(0)
    m = _play(IowaGambling(seed=2, trials=100), lambda t: rng.choice("ABCD"))
    assert abs(m["net_last40"]) < 20
