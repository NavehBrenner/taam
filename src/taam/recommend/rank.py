"""Order candidates given a prediction and what the person is in the mood for.

Moods are filters and objectives (docs/08 mechanisms 1 and 3), not learned
offsets. Filters are soft: on a short menu, the closest thing with a caveat
beats an empty answer. Domain-agnostic: strength is the only item fact used.

Everything here is on the model's own rating scale.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

# Hand-set, not learned: how much one point of ABV outside the asked range costs.
STRENGTH_PENALTY = 0.15


@dataclass(frozen=True)
class Mood:
    """`explore` weighs uncertainty: positive seeks it, negative avoids it."""

    explore: float = 0.0
    min_abv: float | None = None
    max_abv: float | None = None


MOODS = {
    "best": Mood(),
    "safe": Mood(explore=-1.0),
    "explore": Mood(explore=1.0),
    "light": Mood(max_abv=5.0),
    "strong": Mood(min_abv=7.0),
}


@dataclass(frozen=True)
class Ranked:
    index: int
    utility: float
    off_mood: bool


def rank(mean: Sequence[float], sd: Sequence[float], abv: Sequence[float | None],
         mood: Mood) -> list[Ranked]:
    """Best first. An unknown strength is not penalised, only knowable facts are."""
    out = []
    for i, (m, s, a) in enumerate(zip(mean, sd, abv, strict=True)):
        miss = 0.0
        if a is not None:
            miss = max((mood.min_abv or a) - a, a - (mood.max_abv or a), 0.0)
        out.append(Ranked(i, m + mood.explore * s - STRENGTH_PENALTY * miss, miss > 0))
    return sorted(out, key=lambda r: -r.utility)


def chance_better(mean_a: float, sd_a: float, mean_b: float, sd_b: float) -> float:
    """P(a truly beats b), treating the two as independent."""
    spread = math.hypot(sd_a, sd_b)
    return 0.5 if spread < 1e-9 else 0.5 * (1 + math.erf((mean_a - mean_b) / (spread * math.sqrt(2))))


def drivers(weight_mean: np.ndarray, x: np.ndarray, reference: np.ndarray,
            names: Sequence[str], top: int = 3) -> list[tuple[str, float]]:
    """Which axes move this item away from the reference item, largest first."""
    effect = weight_mean * (x - reference)
    order = np.argsort(-np.abs(effect))[:top]
    return [(names[i], float(effect[i])) for i in order if abs(effect[i]) >= 0.01]
