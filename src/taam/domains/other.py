"""Every drink without a fitted profile yet (whisky, wine, cocktails, cider…).

No training data, so no profile: the vector is an intercept and zeros, and all
the learning happens through the group ("Islay single malt") and the item. That
is weak at first and honestly uncertain, which is the point. NVB-89 replaces it
for whisky.
"""

from __future__ import annotations

import numpy as np
from taam.domains.beer import Described, normalise


def describe(name: str, domain: str, style: str | None, abv: float | None,
             n_features: int) -> Described:
    x = np.zeros(n_features)
    x[0] = 1.0
    group = f"{domain}:{normalise(style)}" if style else ""
    return Described(x=x, group=group, style=style, abv=abv, source="neutral",
                     community=None, community_n=0, matched=None)
