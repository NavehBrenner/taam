"""The preference model against cases whose answer is known in advance."""

from __future__ import annotations

import numpy as np
from taam.preference.model import Prior, Ratings, fit_prior, predict, weights

PRIOR = Prior(mean=np.array([3.0, 0.0]), cov=np.diag([0.1, 0.5]), group_var=0.1, item_var=0.1,
              noise_var=0.2)
NOTHING = Ratings(np.empty((0, 2)), np.empty(0), [], [])


def test_no_ratings_returns_the_population() -> None:
    p = predict(PRIOR, NOTHING, np.array([[1.0, 2.0]]), ["a"], ["i"])
    assert p.mean[0] == 3.0
    assert np.isclose(p.sd[0] ** 2, 0.1 + 4 * 0.5 + 0.2)
    assert np.array_equal(weights(PRIOR, NOTHING)[0], PRIOR.mean)


def test_ratings_move_the_weight_and_shrink_the_doubt() -> None:
    x = np.column_stack([np.ones(20), np.linspace(-2, 2, 20)])
    seen = Ratings(x, 3 + 1.0 * x[:, 1], [f"g{i}" for i in range(20)], [str(i) for i in range(20)])
    mean, cov = weights(PRIOR, seen)
    assert 0.7 < mean[1] <= 1.0
    assert cov[1, 1] < PRIOR.cov[1, 1] / 5


def test_group_and_item_effects_stay_where_they_belong() -> None:
    x = np.array([[1.0, 0.0]] * 4)
    seen = Ratings(x, np.array([4.5] * 4), ["liked"] * 4, ["fav"] * 4)
    p = predict(PRIOR, seen, x, ["liked", "liked", "other", ""], ["fav", "new", "new2", ""])
    assert p.mean[0] > p.mean[1] > p.mean[2]
    assert np.isclose(p.mean[2], p.mean[3])      # an unknown group matches no group
    assert p.sd[0] < p.sd[1] < p.sd[2]


def test_unknown_labels_do_not_match_each_other() -> None:
    x = np.array([[1.0, 0.0]])
    blank = predict(PRIOR, Ratings(x, np.array([5.0]), [""], [""]), x, [""], [""])
    named = predict(PRIOR, Ratings(x, np.array([5.0]), ["a"], ["a"]), x, ["b"], ["b"])
    assert np.isclose(blank.mean[0], named.mean[0])
    assert np.isclose(blank.sd[0], named.sd[0])


def test_noisier_ratings_count_for_less() -> None:
    x = np.array([[1.0, 1.0]])
    sure = predict(PRIOR, Ratings(x, np.array([5.0]), ["a"], ["a"]), x, ["a"], ["a"])
    vague = predict(PRIOR, Ratings(x, np.array([5.0]), ["a"], ["a"], np.array([4.0])), x, ["a"], ["a"])
    assert 3.0 < vague.mean[0] < sure.mean[0]


def test_fit_prior_recovers_a_known_population() -> None:
    rng = np.random.default_rng(0)
    crowd = []
    for _ in range(400):
        theta = rng.normal([3.5, 0.3], [0.3, 0.5])
        x = np.column_stack([np.ones(30), rng.normal(size=30)])
        groups = [f"g{g}" for g in rng.integers(0, 6, 30)]
        effect = {g: rng.normal(0, 0.4) for g in set(groups)}
        y = x @ theta + [effect[g] for g in groups] + rng.normal(0, 0.5, 30)
        crowd.append(Ratings(x, y, groups, [str(i) for i in range(30)]))
    p = fit_prior(crowd, repeat_noise_share=1.0)
    assert np.allclose(p.mean, [3.5, 0.3], atol=0.08)
    assert np.allclose(np.sqrt(np.diag(p.cov)), [0.3, 0.5], atol=0.08)
    assert np.isclose(p.group_var ** 0.5, 0.4, atol=0.06)
    assert np.isclose(p.noise_var ** 0.5, 0.5, atol=0.04)
