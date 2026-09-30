import random
import statistics
from Self_Drive.Identity.traits import BigFive, TRAITS, _phi, _Z_CLAMP


def test_no_trait_is_a_caricature_across_many_seeds():
    lo, hi = _phi(-_Z_CLAMP), _phi(_Z_CLAMP)
    for seed in range(2000):
        p = BigFive.sample(random.Random(seed))
        for t in TRAITS:
            v = getattr(p, t)
            assert lo - 0.05 <= v <= hi + 0.05, f"{t}={v} out of band on seed {seed}"


def test_the_old_caricature_seed_is_now_in_band():
    # This seed produced neuroticism 98.9 under the unbounded sampler.
    p = BigFive.sample(random.Random(458386250078941754))
    assert p.neuroticism <= _phi(_Z_CLAMP) + 0.05


def test_individuality_is_preserved():
    # Traits must still spread widely clamping tails must not collapse variance.
    ns = [getattr(BigFive.sample(random.Random(s)), "openness") for s in range(1000)]
    assert statistics.pstdev(ns) > 12.0  # still a broad population, not all ~50


def test_correlation_sign_preserved_neuroticism_vs_conscientiousness():
    # N is negatively tied to C; the sign must survive clamping.
    xs, ys = [], []
    for s in range(1500):
        p = BigFive.sample(random.Random(s))
        xs.append(p.neuroticism); ys.append(p.conscientiousness)
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / len(xs)
    assert cov < 0.0
