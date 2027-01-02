#!/usr/bin/env python3
"""NVB-115: fit the population prior and test it on drinkers it has never seen.

Question
--------
Given N of a person's ratings, how well can we rank what they drink next — and
does the profile model beat "average of my past ratings for that style" (B2)?

Method
------
BeerAdvocate histories (1996-2012), people split into disjoint fit / test sets.
For each test person: their first N ratings in time order are the history, the
next 30 are the exam. Community scores leave the person's own rating out.

Two item conditions, because the second is the one an Israeli menu presents:
  known   the beer's own flavour profile and community score are available
  cold    only style and ABV are; profile and community fall back to the style

    python scripts/build_model.py --evaluate     # the crossover table
    python scripts/build_model.py --write        # model.json + local catalog

`model.json` (style averages, prior) is aggregate and ships in the package. The
per-beer catalog goes to data/processed/, gitignored: the review dump states no
licence, so rows derived from it are not redistributed.

Data: see docs/05-data-sources.md. Needs data/raw/reviews_small.csv.gz and
data/raw/beer_profile_and_ratings.csv.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, replace

import numpy as np
import pandas as pd
from taam.preference.model import Prior, Ratings, fit_prior, predict

ROOT = pathlib.Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
MODEL_PATH = ROOT / "src" / "taam" / "domains" / "beer_model.json"
CATALOG_PATH = ROOT / "data" / "processed" / "catalog.db"

AXES = ["Astringency", "Body", "Alcohol", "Bitter", "Sweet", "Sour",
        "Salty", "Fruits", "Hoppy", "Spices", "Malty"]
FEATURES = ["intercept", "community", "abv", *[a.lower() for a in AXES]]
SHRINK_N = 10.0        # community score: pseudo-ratings pulling toward the style mean
TEST_LEN = 30
EXAM_NS = [0, 3, 5, 10, 20, 30, 50]
EXAM_COLUMNS = ["user", "n", "mae", "spearman", "pick", "random", "best", "inside"]

# Test-retest on the same dump: 11,636 pairs, same person, same beer, >30 days
# apart, give a noise variance of 0.219 on the 1-5 scale (NVB-84).
REPEAT_NOISE_VAR = 0.219

# BeerAdvocate renamed its styles between the two datasets.
STYLE_MAP = {
    "American Adjunct Lager": "Lager - Adjunct", "American Amber / Red Ale": "Red Ale - American Amber / Red",
    "American Amber / Red Lager": "Lager - American Amber / Red", "American Barleywine": "Barleywine - American",
    "American Black Ale": "IPA - Black / Cascadian Dark Ale", "American Blonde Ale": "Blonde Ale - American",
    "American Brown Ale": "Brown Ale - American", "American Dark Wheat Ale": "Wheat Beer - American Dark",
    "American Double / Imperial IPA": "IPA - Imperial", "American Double / Imperial Pilsner": "Pilsner - Imperial",
    "American Double / Imperial Stout": "Stout - American Imperial", "American IPA": "IPA - American",
    "American Malt Liquor": "Lager - Malt Liquor", "American Pale Ale (APA)": "Pale Ale - American",
    "American Pale Lager": "Lager - American", "American Pale Wheat Ale": "Wheat Beer - American Pale",
    "American Porter": "Porter - American", "American Stout": "Stout - American",
    "American Strong Ale": "Strong Ale - American", "American Wild Ale": "Wild Ale",
    "Baltic Porter": "Porter - Baltic", "Belgian Dark Ale": "Brown Ale - Belgian Dark",
    "Belgian IPA": "IPA - Belgian", "Belgian Pale Ale": "Pale Ale - Belgian",
    "Belgian Strong Dark Ale": "Strong Ale - Belgian Dark", "Belgian Strong Pale Ale": "Strong Ale - Belgian Pale",
    "Berliner Weissbier": "Sour - Berliner Weisse", "Bière de Garde": "Farmhouse Ale - Bière de Garde",
    "Bock": "Bock - Traditional", "Czech Pilsener": "Pilsner - Bohemian / Czech", "Doppelbock": "Bock - Doppelbock",
    "Dortmunder / Export Lager": "Lager - European / Dortmunder Export", "Dunkelweizen": "Wheat Beer - Dunkelweizen",
    "Eisbock": "Bock - Eisbock", "English Barleywine": "Barleywine - English", "English Bitter": "Bitter - English",
    "English Brown Ale": "Brown Ale - English", "English Dark Mild Ale": "Mild Ale - English Dark",
    "English India Pale Ale (IPA)": "IPA - English", "English Pale Ale": "Pale Ale - English",
    "English Pale Mild Ale": "Mild Ale - English Pale", "English Porter": "Porter - English",
    "English Stout": "Stout - English", "English Strong Ale": "Strong Ale - English",
    "Euro Dark Lager": "Lager - European Dark", "Euro Pale Lager": "Lager - European Pale",
    "Euro Strong Lager": "Lager - European Strong",
    "Extra Special / Strong Bitter (ESB)": "Bitter - English Extra Special / Strong Bitter (ESB)",
    "Faro": "Lambic - Faro", "Flanders Oud Bruin": "Sour - Flanders Oud Bruin",
    "Flanders Red Ale": "Sour - Flanders Red Ale", "Foreign / Export Stout": "Stout - Foreign / Export",
    "Fruit / Vegetable Beer": "Fruit and Field Beer", "German Pilsener": "Pilsner - German", "Gose": "Sour - Gose",
    "Gueuze": "Lambic - Gueuze", "Hefeweizen": "Wheat Beer - Hefeweizen", "Herbed / Spiced Beer": "Herb and Spice Beer",
    "Irish Dry Stout": "Stout - Irish Dry", "Irish Red Ale": "Red Ale - Irish",
    "Japanese Rice Lager": "Lager - Japanese Rice", "Keller Bier / Zwickel Bier": "Lager - Kellerbier / Zwickelbier",
    "Kristalweizen": "Wheat Beer - Kristallweizen", "Lambic - Unblended": "Lambic - Traditional",
    "Light Lager": "Lager - Light", "Maibock / Helles Bock": "Bock - Maibock",
    "Milk / Sweet Stout": "Stout - Sweet / Milk", "Munich Dunkel Lager": "Lager - Munich Dunkel",
    "Munich Helles Lager": "Lager - Helles", "Märzen / Oktoberfest": "Lager - Märzen / Oktoberfest",
    "Oatmeal Stout": "Stout - Oatmeal", "Pumpkin Ale": "Pumpkin Beer", "Rauchbier": "Lager - Rauchbier",
    "Roggenbier": "Rye Beer - Roggenbier", "Russian Imperial Stout": "Stout - Russian Imperial",
    "Sahti": "Farmhouse Ale - Sahti", "Saison / Farmhouse Ale": "Farmhouse Ale - Saison",
    "Schwarzbier": "Lager - Schwarzbier", "Scottish Gruit / Ancient Herbed Ale": "Gruit / Ancient Herbed Ale",
    "Vienna Lager": "Lager - Vienna", "Weizenbock": "Bock - Weizenbock", "Wheatwine": "Wheat Beer - Wheatwine",
    "Witbier": "Wheat Beer - Witbier",
}


@dataclass
class World:
    """Everything known about the beers, before any person is considered."""

    reviews: pd.DataFrame       # user, beer, style, y, time
    beers: pd.DataFrame         # per beer: name, style, abv, total, n, profile (z), has_profile
    styles: pd.DataFrame        # per style: profile (z), abv, community mean
    centre: pd.Series
    scale: pd.Series


def noise_ceiling() -> str:
    """How far apart one person's two ratings of the same beer are, >30 days apart."""
    rev = pd.read_csv(RAW / "reviews_small.csv.gz",
                      usecols=["review_profilename", "beer_beerid", "review_overall", "review_time"]
                      ).dropna().sort_values("review_time", kind="stable")
    pairs = rev.groupby(["review_profilename", "beer_beerid"]).agg(
        a=("review_overall", "first"), b=("review_overall", "last"),
        t0=("review_time", "min"), t1=("review_time", "max"))
    pairs = pairs[pairs.t1 - pairs.t0 > 30 * 86400]
    gap = pairs.a - pairs.b
    return (f"test-retest: {len(pairs)} pairs, MAE {gap.abs().mean():.3f}, "
            f"r {pairs.a.corr(pairs.b):.3f}, noise variance {(gap**2).mean() / 2:.3f}")


def load() -> World:
    labelled = pd.read_csv(RAW / "beer_profile_and_ratings.csv")
    centre, scale = labelled[AXES].mean(), labelled[AXES].std()
    z = ((labelled[AXES] - centre) / scale).clip(-3, 3)
    z["style"], z["full"] = labelled["Style"], labelled["Beer Name (Full)"]
    style_profile = z.groupby("style")[AXES].mean()

    rev = pd.read_csv(RAW / "reviews_small.csv.gz").dropna(
        subset=["review_profilename", "beer_name", "brewery_name", "beer_style"])
    rev = rev[rev.review_overall >= 1].sort_values("review_time", kind="stable")
    rev = rev.drop_duplicates(["review_profilename", "beer_beerid"], keep="last")
    rev = pd.DataFrame({
        "user": rev.review_profilename, "beer": rev.beer_beerid, "y": rev.review_overall,
        "time": rev.review_time, "abv": rev.beer_abv, "name": rev.beer_name,
        "maker": rev.brewery_name, "style": rev.beer_style.replace(STYLE_MAP)})
    rev = rev[rev["style"].isin(style_profile.index)]

    beers = rev.groupby("beer").agg(name=("name", "last"), maker=("maker", "last"),
                                    style=("style", "last"), abv=("abv", "last"),
                                    total=("y", "sum"), n=("y", "size"))
    beers = (beers.reset_index()
             .assign(full=lambda d: d.maker + " " + d.name)
             .merge(z.drop(columns="style").drop_duplicates("full"), on="full", how="left")
             .set_index("beer"))
    beers["has_profile"] = beers[AXES[0]].notna()
    styles = style_profile.join(rev.groupby("style").agg(community=("y", "mean")))
    styles["abv"] = labelled.groupby("Style")["ABV"].median()
    styles["community"] = styles["community"].fillna(rev.y.mean())
    return World(rev, beers, styles, centre, scale)


def features(w: World, rows: pd.DataFrame, cold: bool) -> np.ndarray:
    """One row per rating. `cold` hides everything but style and ABV."""
    b = w.beers.loc[rows.beer]
    s = w.styles.loc[rows["style"]]
    others_n = b.n.to_numpy() - 1
    shrunk = ((b.total.to_numpy() - rows.y.to_numpy() + SHRINK_N * s.community.to_numpy())
              / (others_n + SHRINK_N))
    own = b[AXES].to_numpy(dtype=float)
    profile = np.where(np.isnan(own) | cold, s[AXES].to_numpy(), own)
    community = s.community.to_numpy() if cold else shrunk
    abv = b.abv.fillna(pd.Series(s.abv.to_numpy(), index=b.index)).to_numpy()
    return np.column_stack([np.ones(len(rows)), community - 3.8, (abv - 6.5) / 2.0, profile])


def people(w: World, min_ratings: int) -> pd.DataFrame:
    counts = w.reviews.groupby("user").size()
    keep = counts.index[counts >= min_ratings]
    return w.reviews[w.reviews.user.isin(keep)]


def as_ratings(x: np.ndarray, rows: pd.DataFrame) -> Ratings:
    return Ratings(x, rows.y.to_numpy(), list(rows["style"]), [str(b) for b in rows.beer])


def fit(w: World, users: list[str], cap: int = 60) -> Prior:
    """Prior from each person's first `cap` ratings, so nobody dominates."""
    groups = w.reviews[w.reviews.user.isin(users)].groupby("user", sort=True)
    data = [as_ratings(features(w, g.head(cap), cold=False), g.head(cap)) for _, g in groups]
    first = fit_prior(data)
    share = min(REPEAT_NOISE_VAR / (first.item_var + first.noise_var), 0.95)
    return fit_prior(data, repeat_noise_share=share)


# --- predictors: (history rows, history x, exam rows, exam x) -> (mean, sd or None)

type Rows = pd.DataFrame
type Predictor = Callable[[Rows, np.ndarray, Rows, np.ndarray],
                     tuple[np.ndarray, np.ndarray | None]]


def predictors(prior: Prior, population_mean: float) -> dict[str, Predictor]:
    def own_mean(h: Rows, _hx: np.ndarray, e: Rows, _ex: np.ndarray):
        return np.full(len(e), h.y.mean() if len(h) else population_mean), None

    def community(_h: Rows, _hx: np.ndarray, _e: Rows, ex: np.ndarray):
        return ex[:, 1] + 3.8, None

    def style_average(h: Rows, _hx: np.ndarray, e: Rows, _ex: np.ndarray):
        base = h.y.mean() if len(h) else population_mean
        return e["style"].map(h.groupby("style").y.mean()).fillna(base).to_numpy(), None

    def ridge(h: Rows, hx: np.ndarray, _e: Rows, ex: np.ndarray):
        base = h.y.mean() if len(h) else population_mean
        if not len(h):
            return np.full(len(ex), base), None
        a = hx[:, 1:]
        coef = np.linalg.solve(a.T @ a + 5.0 * np.eye(a.shape[1]), a.T @ (h.y.to_numpy() - base))
        return base + ex[:, 1:] @ coef, None

    def model(h: Rows, hx: np.ndarray, e: Rows, ex: np.ndarray):
        p = predict(prior, as_ratings(hx, h), ex, list(e["style"]), [str(b) for b in e.beer])
        return p.mean, np.sqrt(p.sd**2 + prior.noise_var)

    return {"B0 own mean": own_mean, "B1 community": community,
            "B2 own style avg": style_average, "ridge, no prior": ridge, "taam model": model}


def spearman(a: np.ndarray, b: np.ndarray) -> float:
    ra, rb = pd.Series(a).rank(), pd.Series(b).rank()
    return 0.0 if ra.std() < 1e-9 or rb.std() < 1e-9 else float(ra.corr(rb))


def evaluate(w: World, prior: Prior, users: list[str], cold: bool, seed: int = 0) -> pd.DataFrame:
    """One row per (person, N, method)."""
    rng = np.random.default_rng(seed)
    out = []
    methods = predictors(prior, float(w.reviews.y.mean()))
    need = max(EXAM_NS) + TEST_LEN
    for user, g in w.reviews[w.reviews.user.isin(users)].groupby("user", sort=True):
        g = g.head(need)
        x, x_cold = features(w, g, cold=False), features(w, g, cold=True)
        menus = [rng.choice(TEST_LEN, 8, replace=False) for _ in range(20)]
        # the exam is the same 30 beers at every N, so columns differ only by history
        exam, exam_x = g.iloc[-TEST_LEN:], (x_cold if cold else x)[-TEST_LEN:]
        truth = exam.y.to_numpy()
        for n in EXAM_NS:
            hist, hist_x = g.iloc[max(EXAM_NS) - n:max(EXAM_NS)], x[max(EXAM_NS) - n:max(EXAM_NS)]
            for name, method in methods.items():
                mean, sd = method(hist, hist_x, exam, exam_x)
                jitter = mean + rng.normal(0, 1e-6, len(mean))   # ties broken at random
                out.append((user, n, np.abs(truth - mean).mean(), spearman(truth, mean),
                            np.mean([truth[m][np.argmax(jitter[m])] for m in menus]),
                            np.mean([truth[m].mean() for m in menus]),
                            np.mean([truth[m].max() for m in menus]),
                            np.nan if sd is None else np.mean(np.abs(truth - mean) <= sd), name))
    return pd.DataFrame(out, columns=[*EXAM_COLUMNS, "method"])


def interval(values: pd.Series, seed: int = 0) -> str:
    v = values.to_numpy()
    boot = np.random.default_rng(seed).choice(v, (500, len(v))).mean(axis=1)
    return f"{v.mean():+.3f} [{np.quantile(boot, .025):+.3f}, {np.quantile(boot, .975):+.3f}]"


def report(res: pd.DataFrame, title: str) -> None:
    print(f"\n=== {title} — {res.user.nunique()} unseen people, 1-5 scale")
    for metric in ("mae", "spearman", "pick"):
        print(f"\n{metric}")
        print(res.pivot_table(index="method", columns="n", values=metric, sort=False).round(3))
    print(f"\nmenu of 8: random pick {res.random.mean():.3f}, perfect pick {res.best.mean():.3f}")
    print("model 1-sigma coverage:",
          res[res.method == "taam model"].groupby("n").inside.mean().round(2).to_dict())
    for metric in ("mae", "spearman", "pick"):
        wide = res.pivot_table(index=["user", "n"], columns="method", values=metric)
        for rival in ("B1 community", "B2 own style avg"):
            diff = (wide["taam model"] - wide[rival]).unstack("n")
            print(f"{metric}: model - {rival}: "
                  + "  ".join(f"N={n} {interval(diff[n])}" for n in (0, 10, 50)))


def write(w: World, prior: Prior, n_people: int) -> None:
    MODEL_PATH.write_text(json.dumps({
        "version": "ba-eb-1", "fitted_on_people": n_people, "features": FEATURES,
        "rating_scale": [1, 5], "community_centre": 3.8, "abv_centre": 6.5, "abv_scale": 2.0,
        "community_shrink_n": SHRINK_N,
        "prior": {"mean": prior.mean.round(5).tolist(), "cov": prior.cov.round(6).tolist(),
                  "group_var": prior.group_var, "item_var": prior.item_var,
                  "noise_var": prior.noise_var},
        "styles": {str(s): {"community": round(float(r.community), 4), "abv": round(float(r.abv), 2),
                            "profile": [round(float(v), 4) for v in r[AXES]]}
                   for s, r in w.styles.iterrows()},
    }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    CATALOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CATALOG_PATH.unlink(missing_ok=True)
    keep = w.beers[(w.beers.n >= 5) | w.beers.has_profile]
    with sqlite3.connect(CATALOG_PATH) as con:
        con.execute("CREATE TABLE beer (name TEXT, maker TEXT, style TEXT, abv REAL,"
                    " community REAL, n INTEGER, profile TEXT)")
        con.executemany("INSERT INTO beer VALUES (?,?,?,?,?,?,?)", [
            (r.name_, r.maker, r.style, None if pd.isna(r.abv) else r.abv, r.total / r.n, r.n,
             json.dumps([round(getattr(r, a), 3) for a in AXES]) if r.has_profile else None)
            for r in keep.rename(columns={"name": "name_"}).itertuples()])
    print(f"wrote {MODEL_PATH.name} and {len(keep)} catalog beers")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--evaluate", action="store_true")
    p.add_argument("--write", action="store_true")
    p.add_argument("--loosen", type=float, default=1.0,
                   help="multiply the prior's spread, to test adapting faster")
    p.add_argument("--fit-people", type=int, default=3000)
    p.add_argument("--test-people", type=int, default=1000)
    args = p.parse_args()

    w = load()
    eligible = np.array(sorted(people(w, max(EXAM_NS) + TEST_LEN).user.unique()))
    np.random.default_rng(0).shuffle(eligible)
    test = list(eligible[:args.test_people])
    pool = np.array(sorted(set(people(w, 20).user.unique()) - set(test)))
    np.random.default_rng(1).shuffle(pool)
    prior = fit(w, list(pool[:args.fit_people]))
    print("prior mean:", dict(zip(FEATURES, prior.mean.round(3), strict=True)))
    print("prior sd:  ", dict(zip(FEATURES, np.sqrt(np.diag(prior.cov)).round(3), strict=True)))
    print(f"group sd {prior.group_var**.5:.3f}  item sd {prior.item_var**.5:.3f}  "
          f"noise sd {prior.noise_var**.5:.3f}")
    if args.loosen != 1.0:
        prior = replace(prior, cov=prior.cov * args.loosen, group_var=prior.group_var * args.loosen)
    if args.evaluate:
        print(noise_ceiling())
        report(evaluate(w, prior, test, cold=False), "known beers")
        report(evaluate(w, prior, test, cold=True), "cold beers: style and ABV only")
    if args.write:
        if args.loosen != 1.0:
            p.error("--loosen is for evaluation; it must not reach the shipped model")
        write(w, prior, min(args.fit_people, len(pool)))


if __name__ == "__main__":
    main()
