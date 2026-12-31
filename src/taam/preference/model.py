"""Bayesian preference model: a population prior, updated by one person's ratings.

    rating = theta . x  +  group effect  +  item effect  +  noise
    theta ~ N(mu, Sigma)        the population's spread of tastes
    group ~ N(0, group_var)     "I like this group more than its features say"
    item  ~ N(0, item_var)      "I like this exact item more than that"

`x` is an intercept, a community score and the item's profile. Everything is
jointly Gaussian, so the posterior is one linear solve and N=0 needs no special
case: with no ratings the answer is simply the population's.

Domain-agnostic on purpose (CLAUDE.md rule 6): this module never learns what an
axis means or what a group is.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

Array = np.ndarray


@dataclass(frozen=True)
class Prior:
    """What is believed about a person before they have rated anything."""

    mean: Array
    cov: Array
    group_var: float
    item_var: float
    noise_var: float


@dataclass(frozen=True)
class Ratings:
    """One person's history. `noise` scales the noise variance per row (1 = normal)."""

    x: Array
    y: Array
    groups: Sequence[str]
    items: Sequence[str]
    noise: Array | None = None


@dataclass(frozen=True)
class Prediction:
    """Predicted rating per candidate, and the sd of the *true* liking (no rating noise)."""

    mean: Array
    sd: Array


def _same(a: Sequence[str], b: Sequence[str]) -> Array:
    """1 where labels match. The empty label means "unknown" and matches nothing."""
    left, right = np.asarray(a, dtype=object), np.asarray(b, dtype=object)
    return ((left[:, None] == right[None, :]) & (left[:, None] != "")).astype(float)


def _solve(prior: Prior, r: Ratings) -> tuple[Array, Array]:
    """(K^-1, K^-1 (y - X mu)) for the marginal covariance K of the observed ratings."""
    noise = np.ones(len(r.y)) if r.noise is None else np.asarray(r.noise, dtype=float)
    k = (r.x @ prior.cov @ r.x.T
         + prior.group_var * _same(r.groups, r.groups)
         + prior.item_var * _same(r.items, r.items)
         # an unlabelled item still has its own effect; it just shares it with nothing
         + np.diag([0.0 if i else prior.item_var for i in r.items])
         + np.diag([0.0 if g else prior.group_var for g in r.groups])
         + np.diag(prior.noise_var * noise))
    k_inv = np.linalg.inv(k)
    return k_inv, k_inv @ (r.y - r.x @ prior.mean)


def predict(prior: Prior, history: Ratings, x: Array, groups: Sequence[str],
            items: Sequence[str]) -> Prediction:
    """Posterior predictive for candidates, with honest uncertainty."""
    mean = x @ prior.mean
    var = np.einsum("ij,jk,ik->i", x, prior.cov, x) + prior.group_var + prior.item_var
    if len(history.y):
        k_inv, alpha = _solve(prior, history)
        cross = (x @ prior.cov @ history.x.T
                 + prior.group_var * _same(groups, history.groups)
                 + prior.item_var * _same(items, history.items))
        mean = mean + cross @ alpha
        var = var - np.einsum("ij,jk,ik->i", cross, k_inv, cross)
    return Prediction(mean=mean, sd=np.sqrt(np.maximum(var, 1e-9)))


def weights(prior: Prior, history: Ratings) -> tuple[Array, Array]:
    """Posterior mean and covariance of theta — the readable palate."""
    if not len(history.y):
        return prior.mean, prior.cov
    k_inv, alpha = _solve(prior, history)
    sx = prior.cov @ history.x.T
    return prior.mean + sx @ alpha, prior.cov - sx @ k_inv @ sx.T


def fit_prior(people: Sequence[Ratings], repeat_noise_share: float = 0.5,
              iterations: int = 30) -> Prior:
    """Empirical-Bayes EM over many people's histories.

    Item effect and noise only separate when someone rates the same item twice,
    which population data almost never has. EM therefore estimates their sum and
    `repeat_noise_share` says how much of it is noise.
    """
    d = people[0].x.shape[1]
    every_y = np.concatenate([p.y for p in people])
    mean = np.zeros(d)
    mean[0] = every_y.mean()
    cov, group_var, resid_var = np.eye(d) * 0.1, 0.05, float(every_y.var())
    for _ in range(iterations):
        prior = Prior(mean, cov, group_var, 0.0, resid_var)
        thetas, theta_cov = [], np.zeros((d, d))
        group_sum, group_n, resid_sum = 0.0, 0, 0.0
        for p in people:
            k_inv, alpha = _solve(prior, p)
            sx = cov @ p.x.T
            thetas.append(mean + sx @ alpha)
            theta_cov += cov - sx @ k_inv @ sx.T
            # one row per distinct group; the group effect's posterior second moment
            names = sorted(set(p.groups) - {""})
            z = _same(names, p.groups)
            g_var = group_var - group_var**2 * np.einsum("ij,jk,ik->i", z, k_inv, z)
            group_sum += float(np.sum((group_var * (z @ alpha))**2 + g_var))
            group_n += len(names)
            resid_sum += float(np.sum((resid_var * alpha)**2
                                      + resid_var - resid_var**2 * np.diag(k_inv)))
        stacked = np.array(thetas)
        mean = stacked.mean(axis=0)
        centred = stacked - mean
        cov = (centred.T @ centred + theta_cov) / len(people)
        group_var = group_sum / max(group_n, 1)
        resid_var = resid_sum / len(every_y)
    noise = resid_var * repeat_noise_share
    return Prior(mean, cov, group_var, resid_var - noise, noise)
