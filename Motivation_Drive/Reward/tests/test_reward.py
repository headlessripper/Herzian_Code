from Motivation_Drive.Reward.reward import text_valence, RewardSignal


class Conf:
    def __init__(self, level): self.level = level


def test_text_valence_signs():
    assert text_valence("thanks, this is great") > 0
    assert text_valence("no this is wrong and terrible") < 0
    assert abs(text_valence("the sky is up there")) < 1e-9


def test_reward_positive_outcome_neutral_expectation():
    assert RewardSignal().evaluate(0.6) > 0            # good outcome, no expectation baseline


def test_reward_confident_but_flat_is_disappointing():
    r = RewardSignal().evaluate(0.0, Conf("high"))     # expected 0.3, got 0.0
    assert r < 0 and r >= -1.0


def test_reward_unconfident_but_good_is_pleasant_surprise():
    surprise = RewardSignal().evaluate(0.3, Conf("low"))   # 0.3 - (-0.3) = 0.6
    plain = RewardSignal().evaluate(0.3, Conf("medium"))   # 0.3 - 0.0   = 0.3
    assert surprise > plain


def test_reward_failsoft_on_garbage():
    assert RewardSignal().evaluate(None) == 0.0
    assert RewardSignal().evaluate("nope") == 0.0
    assert RewardSignal().evaluate(0.5, object()) == 0.5   # confidence with no .level -> expected 0


# ---- appraisal path (Task 4) -------------------------------------------------

def test_reward_uses_appraised_sentiment():
    from Motivation_Drive.Reward.reward import RewardSignal
    # profanity with no bag words still reads negative when sentiment is supplied
    assert RewardSignal().evaluate(outcome_valence=-0.8) < 0
