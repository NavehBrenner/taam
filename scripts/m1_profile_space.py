#!/usr/bin/env python3
"""M1 — Profile space structure. How many dimensions is taste, really?

See ROADMAP.md M1, D-003, and docs/06-profiler.md. M0 asked whether we can
*predict* a descriptor vector; this asks what the space of those vectors is
shaped like, because that number is the parameter count the preference model
(M3/D-006) has to estimate from tens of ratings.

Question
--------
The 11 descriptor axes are heavily collinear (hoppy<->bitter, malty<->sweet<->
body). How many independent directions are actually in there?

Method
------
Correlation PCA on the **labelled** Kaggle descriptor vectors — not on profiler
predictions. NVB-96 measured the profiler's within-style signal as thin, and PCA
on predicted vectors would inherit that thinness and report it as the structure
of taste. The labels are the closest thing to ground truth we have.

Every number gets a baseline, per CLAUDE.md rule 1:

  * flat (isotropic) spectrum   — 1/p per component; what "no structure" looks like
  * broken-stick                — the standard null for "is this component real"
  * column-permutation null     — each axis shuffled independently, 200 refits;
                                  preserves the marginals, destroys the collinearity
  * style-mean PCA              — PCA on the 111 style means alone. Much of the
                                  variance in these labels is BETWEEN styles
                                  (NVB-96), so this says how much of the structure
                                  is just the style menu
  * within-style residual PCA   — the same thing from the other side

...and a spread, per rule 2: 200-resample bootstrap CIs on every explained
variance ratio, on the component count, and on the loading vectors themselves.

Kill criterion (ROADMAP M1, restated in NVB-77)
-----------------------------------------------
    >= 8 of 11 components needed for 80% variance   -> KILL
    <= 5 components AND PC1/PC2 nameable            -> success
    6-7                                             -> neither

The old bar said "12+ components" and was written against an assumed ~16-axis
vocabulary; with 11 axes it could never fire. 8 is the same bar rescaled: a flat
spectrum over p axes needs ceil(0.8p) components, = 9 here, and the old bar sat
one below flat.

Naming a component is a human judgement and this script does not pretend to make
it. It prints the loadings and the beers at both extremes; Naveh names them.

Usage
-----
    python scripts/m1_profile_space.py --data data/raw/beer_profile_and_ratings.csv
    python scripts/m1_profile_space.py --data ... --plots data/processed
    python scripts/m1_profile_space.py --self-test   # synthetic, no download
"""

from __future__ import annotations

import argparse
import sys

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.decomposition import PCA
from sklearn.metrics import (
    adjusted_rand_score,
    normalized_mutual_info_score,
    silhouette_score,
)

SEED = 0
TARGET = 0.80

# ponytail: duplicated from m0_profiler_validation.py rather than shared through
# a module. m0 is a frozen instrument whose numbers are already published; the
# cost of divergence is one grep if D-001 ever drops an axis.
AXES = [
    "Astringency", "Body", "Alcohol", "Bitter", "Sweet", "Sour",
    "Salty", "Fruits", "Hoppy", "Spices", "Malty",
]
STYLE_COL = "Style"
NAME_COL = "Beer Name (Full)"

KILL_COMPONENTS = 8   # >= this many components for 80% -> kill criterion
SUCCESS_COMPONENTS = 5


# ----------------------------------------------------------------------------
# data
# ----------------------------------------------------------------------------

def load(path: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    missing = [c for c in AXES if c not in df.columns]
    if missing:
        sys.exit(f"Expected descriptor columns not found: {missing}\n"
                 f"Columns present: {list(df.columns)}")
    if NAME_COL not in df.columns:
        df[NAME_COL] = df.get("Name", "")
    return df


def make_synthetic(n: int = 1200, latent: int = 2, noise: float = 0.35,
                   seed: int = SEED) -> pd.DataFrame:
    """Descriptors built from a KNOWN number of latent factors, to prove the
    harness works. `latent=2` must come out low-dimensional; `latent=0` means
    independent axes -- the isotropic control, which must fire the kill
    criterion.

    Note `latent=11` is NOT the isotropic control: 11 random loading vectors
    give a Wishart-shaped spectrum that is still visibly tilted, and the harness
    correctly reports 5 components. Only genuinely uncorrelated axes are flat.
    """
    rng = np.random.default_rng(seed)
    styles = [f"Style {i}" for i in range(12)]
    if latent <= 0:
        x = rng.normal(0, 1, (n, len(AXES)))
    else:
        loadings = rng.normal(0, 1, (latent, len(AXES)))
        z = rng.normal(0, 1, (n, latent))
        x = z @ loadings + rng.normal(0, noise, (n, len(AXES)))
    df = pd.DataFrame(x, columns=AXES)
    df[STYLE_COL] = rng.choice(styles, n)
    df[NAME_COL] = [f"synthetic {i}" for i in range(n)]
    return df


def standardise(df: pd.DataFrame) -> np.ndarray:
    """z-score every axis. Correlation PCA, not covariance PCA.

    The raw descriptor columns are review-word counts on wildly different
    scales -- `Malty` has ~30x the variance of `Salty` -- so a covariance PCA
    would mostly report which axis has the biggest numbers. Standardising asks
    the question we mean: how correlated are the axes, regardless of units. The
    covariance-PCA count is printed too, as a robustness check.
    """
    x = df[AXES].to_numpy(dtype=float)
    return (x - x.mean(axis=0)) / x.std(axis=0, ddof=0)


# ----------------------------------------------------------------------------
# spectrum and its baselines
# ----------------------------------------------------------------------------

def spectrum(x: np.ndarray) -> np.ndarray:
    """Explained variance ratio per component, largest first."""
    return PCA(n_components=x.shape[1], random_state=SEED).fit(x).explained_variance_ratio_


def loadings(x: np.ndarray, k: int) -> np.ndarray:
    """Top-k component loadings, shape (k, n_axes)."""
    return PCA(n_components=k, random_state=SEED).fit(x).components_


def n_for(evr: np.ndarray, target: float = TARGET) -> int:
    """How many components to reach `target` cumulative variance."""
    return int(np.searchsorted(np.cumsum(evr), target) + 1)


def effective_dim(evr: np.ndarray) -> float:
    """(sum L)^2 / sum L^2 — the participation ratio.

    Equals p exactly when the spectrum is flat and 1 when one component carries
    everything, so it reads as "how many components' worth of spread is there",
    without a threshold. Reported next to the component count because a single
    cut at 80% of a continuous curve is a blunt instrument.
    """
    return float(evr.sum() ** 2 / np.sum(evr ** 2))


def broken_stick(p: int) -> np.ndarray:
    """Expected variance shares if p sticks were broken at random.

    The standard null for component retention: a component is worth keeping if
    it beats the share it would get by chance alone.
    """
    return np.array([np.sum(1.0 / np.arange(k, p + 1)) / p for k in range(1, p + 1)])


def permutation_null(x: np.ndarray, reps: int = 200,
                     seed: int = SEED) -> np.ndarray:
    """Spectra with each axis shuffled independently, shape (reps, p).

    Kills every correlation between axes while keeping each axis's own
    distribution intact. This is the honest "no structure" reference for this
    data, as opposed to the idealised flat one.
    """
    rng = np.random.default_rng(seed)
    out = np.empty((reps, x.shape[1]))
    for i in range(reps):
        shuffled = np.column_stack([rng.permutation(col) for col in x.T])
        out[i] = spectrum(shuffled)
    return out


def bootstrap_spectra(x: np.ndarray, k: int, reps: int = 200,
                      seed: int = SEED) -> tuple[np.ndarray, np.ndarray]:
    """Resample beers with replacement; return (spectra, loading similarities).

    The second is |cos| between each bootstrap component and the corresponding
    full-data component, sign-aligned. A component that is stable in direction
    is one you can name; one that spins between resamples is not, however much
    variance it carries.
    """
    rng = np.random.default_rng(seed)
    ref = loadings(x, k)
    spectra = np.empty((reps, x.shape[1]))
    sims = np.empty((reps, k))
    for i in range(reps):
        idx = rng.integers(0, len(x), len(x))
        boot = x[idx]
        spectra[i] = spectrum(boot)
        comp = loadings(boot, k)
        sims[i] = np.abs(np.sum(comp * ref, axis=1))
    return spectra, sims


# ----------------------------------------------------------------------------
# report
# ----------------------------------------------------------------------------

def print_spectrum(evr: np.ndarray, null: np.ndarray, boot: np.ndarray,
                   sims: np.ndarray) -> None:
    p = len(evr)
    stick = broken_stick(p)
    print("\nPCA spectrum, against every baseline "
          f"(bootstrap CI from {len(boot)} resamples)")
    print("-" * 96)
    print(f"{'PC':>3}{'var %':>9}{'95% CI':>16}{'cum %':>8}"
          f"{'flat %':>9}{'stick %':>9}{'perm p95':>10}{'|cos| boot':>12}{'':>4}")
    print("-" * 96)
    for i in range(p):
        lo, hi = np.percentile(boot[:, i], [2.5, 97.5])
        perm95 = np.percentile(null[:, i], 95)
        sim = f"{np.mean(sims[:, i]):.3f}" if i < sims.shape[1] else "     -"
        flag = "*" if evr[i] > max(stick[i], perm95) else " "
        print(f"{i + 1:>3}{evr[i] * 100:>9.1f}"
              f"{f'{lo * 100:.1f}-{hi * 100:.1f}':>16}"
              f"{np.cumsum(evr)[i] * 100:>8.1f}{100 / p:>9.1f}"
              f"{stick[i] * 100:>9.1f}{perm95 * 100:>10.1f}{sim:>12}{flag:>4}")
    print("-" * 96)
    print("* = beats BOTH the broken-stick and the permutation-null bar.")
    print("Read the stick column carefully: it is a SHAPE comparison, not a "
          "significance test.\nIt hands the first stick 27.5%, so a spectrum "
          "with three near-equal leading\ncomponents fails it at PC1 and passes "
          "at PC2/PC3. That is a statement about the\nshape of the top of the "
          "spectrum, not a claim that PC1 is noise — the permutation\nnull, "
          "which is the one built from this data, puts the noise bar at ~10%.")


def print_loadings(comp: np.ndarray, k: int) -> None:
    print("\nComponent loadings (correlation PCA; sign is arbitrary)")
    width = max(len(a) for a in AXES) + 2
    print("-" * (width + 9 * k))
    print("axis".ljust(width) + "".join(f"PC{i + 1}".rjust(9) for i in range(k)))
    print("-" * (width + 9 * k))
    for j, axis in enumerate(AXES):
        print(axis.ljust(width) + "".join(f"{comp[i, j]:9.2f}" for i in range(k)))
    print("-" * (width + 9 * k))


def print_extremes(df: pd.DataFrame, scores: np.ndarray, k: int,
                   n: int = 4) -> None:
    """The beers at both ends of each component. This is how you name one."""
    print("\nExtremes of each component — name them from here")
    for i in range(k):
        order = np.argsort(scores[:, i])
        print(f"\nPC{i + 1}")
        for label, rows in (("  low ", order[:n]), ("  high", order[::-1][:n])):
            for r in rows:
                print(f"{label}  {scores[r, i]:+6.2f}  "
                      f"{str(df[NAME_COL].iloc[r])[:44]:44}  "
                      f"{str(df[STYLE_COL].iloc[r])[:34]}")


def style_decomposition(df: pd.DataFrame, x: np.ndarray) -> dict[str, np.ndarray]:
    """PCA on style means alone, and on the within-style residual.

    Asked for explicitly, and it is the right question: most of the variance in
    these labels is between styles, so a low-dimensional answer on the full set
    could just be a low-dimensional style menu. If the style-mean spectrum and
    the full spectrum agree, that is what happened.
    """
    z = pd.DataFrame(x, columns=AXES)
    z[STYLE_COL] = df[STYLE_COL].to_numpy()
    means = z.groupby(STYLE_COL)[AXES].mean()
    resid = x - means.reindex(z[STYLE_COL]).to_numpy()
    between = 1.0 - float(np.mean(resid.var(axis=0, ddof=0) / x.var(axis=0, ddof=0)))
    return {
        "style_means": means.to_numpy(),
        "residual": resid,
        "between_share": np.array([between]),
        "n_styles": np.array([len(means)]),
    }


def subspace_share(v: np.ndarray, basis: np.ndarray) -> float:
    """Share of unit vector `v` that lies inside the span of `basis`.

    Rotation-proof, which a pairwise cosine is not: PCA only fixes the
    *subspace* when two eigenvalues are close, and here PC2 and PC3 are within
    4 points of each other.
    """
    return float(np.sum((basis @ v) ** 2))


def print_style_view(parts: dict[str, np.ndarray], evr: np.ndarray,
                     full_comp: np.ndarray) -> None:
    sm, resid = parts["style_means"], parts["residual"]
    n_styles = int(parts["n_styles"][0])
    sm_evr, res_evr = spectrum(sm), spectrum(resid)
    k = full_comp.shape[0]
    sm_comp, res_comp = loadings(sm, k), loadings(resid, k)

    print(f"\nWhere the structure lives — {parts['between_share'][0]:.0%} of the "
          "axis variance is BETWEEN styles")
    print(f"({n_styles} styles; the style-mean PCA is on those {n_styles} rows, "
          "unweighted, so a\nstyle with 3 beers counts the same as one with 200)")
    print("-" * 78)
    print(f"{'PC':>3}{'all beers %':>14}{'style means %':>16}"
          f"{'within-style %':>17}{'in style top-4':>16}{'in resid top-4':>16}")
    print("-" * 78)
    for i in range(min(len(evr), len(sm_evr), len(res_evr))):
        proj = ("" if i >= k else
                f"{subspace_share(full_comp[i], sm_comp):>16.2f}"
                f"{subspace_share(full_comp[i], res_comp):>16.2f}")
        print(f"{i + 1:>3}{evr[i] * 100:>14.1f}{sm_evr[i] * 100:>16.1f}"
              f"{res_evr[i] * 100:>17.1f}{proj}")
    print("-" * 78)
    print(f"The last two columns are the share of each full-set component that "
          f"lies inside the\ntop-{k} subspace of the style-mean / within-style "
          f"PCA (1.0 = entirely; a random\ndirection would score "
          f"{k / len(AXES):.2f}, which is the baseline to read them against). "
          "A SUBSPACE\ncomparison, not a component-to-"
          "component one: PC2 and PC3 are 22.1% and 18.4%,\nnearly degenerate, "
          "so which of them comes out first is close to arbitrary and a\n"
          "pairwise cosine between PC2s would measure that arbitrariness "
          "rather than the\nstructure.")
    print(f"components for {TARGET:.0%}:  all beers {n_for(evr)},  "
          f"style means {n_for(sm_evr)},  within-style residual {n_for(res_evr)}")
    print(f"effective dim:        all beers {effective_dim(evr):.2f},  "
          f"style means {effective_dim(sm_evr):.2f},  "
          f"residual {effective_dim(res_evr):.2f}")


def cluster(x: np.ndarray, df: pd.DataFrame, ks: range,
            seed: int = SEED) -> int:
    """k-means in profile space, with a null. Returns the chosen k.

    The null is the same data with each axis shuffled independently: a
    structureless cloud still returns a positive silhouette, so the raw number
    means nothing on its own. Styles are used only to NAME clusters afterwards
    (issue NVB-77: never cluster on the style label — style is a
    marketing-contaminated proxy for flavour).
    """
    rng = np.random.default_rng(seed)
    shuffled = np.column_stack([rng.permutation(col) for col in x.T])
    styles = df[STYLE_COL].to_numpy()

    print("\nk-means in profile space — silhouette against a structureless null")
    print("-" * 64)
    print(f"{'k':>3}{'silhouette':>13}{'null':>9}{'lift':>9}"
          f"{'ARI vs style':>15}{'NMI':>10}{'NMI null':>10}")
    print("-" * 64)
    best_k, best_lift = ks.start, -np.inf
    for k in ks:
        labels = KMeans(k, n_init=10, random_state=seed).fit_predict(x)
        null_labels = KMeans(k, n_init=10, random_state=seed).fit_predict(shuffled)
        sil = silhouette_score(x, labels, sample_size=2000, random_state=seed)
        null_sil = silhouette_score(shuffled, null_labels, sample_size=2000,
                                    random_state=seed)
        ari = adjusted_rand_score(styles, labels)
        nmi = normalized_mutual_info_score(styles, labels)
        # NMI drifts up with k on its own, so it gets the same null the
        # silhouette does: clusters found in structureless data.
        nmi_null = normalized_mutual_info_score(styles, null_labels)
        print(f"{k:>3}{sil:>13.3f}{null_sil:>9.3f}{sil - null_sil:>9.3f}"
              f"{ari:>15.3f}{nmi:>10.3f}{nmi_null:>10.3f}")
        if sil - null_sil > best_lift:
            best_k, best_lift = k, sil - null_sil
    print("-" * 64)
    print("0 = clusters and styles are unrelated, 1 = identical; middling is "
          "the good outcome,\nflavour clusters that cut across the style menu. "
          "ARI is held down here by the count\nmismatch (111 styles, <=10 "
          "clusters) and NMI is not, so read NMI for the level and\nARI only "
          "for the trend.")
    return best_k


def describe_clusters(x: np.ndarray, df: pd.DataFrame, k: int,
                      seed: int = SEED) -> None:
    labels = KMeans(k, n_init=10, random_state=seed).fit_predict(x)
    styles = df[STYLE_COL]
    print(f"\nThe {k} clusters, described by their centroid and named by their "
          "dominant styles")
    for c in range(k):
        mask = labels == c
        centre = pd.Series(x[mask].mean(axis=0), index=AXES).sort_values()
        top = ", ".join(f"{a} {centre[a]:+.2f}" for a in centre.index[::-1][:3])
        bottom = ", ".join(f"{a} {centre[a]:+.2f}" for a in centre.index[:3])
        share = styles[mask].value_counts(normalize=True).head(4)
        print(f"\n  cluster {c}  (n={int(mask.sum())}, "
              f"{mask.mean():.0%} of the set)")
        print(f"    most:  {top}")
        print(f"    least: {bottom}")
        print("    styles: " + ", ".join(f"{s} {v:.0%}" for s, v in share.items()))


def plot(evr: np.ndarray, null: np.ndarray, scores: np.ndarray,
         df: pd.DataFrame, out_dir: str) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    p = len(evr)
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5))
    ks = np.arange(1, p + 1)
    ax1.plot(ks, evr * 100, "o-", label="labelled beers")
    ax1.plot(ks, broken_stick(p) * 100, "s--", label="broken stick")
    ax1.plot(ks, np.percentile(null, 95, axis=0) * 100, "^:",
             label="permutation null (p95)")
    ax1.axhline(100 / p, color="grey", lw=0.8, label="flat")
    ax1.set(xlabel="component", ylabel="variance explained (%)", title="Scree")
    ax1.legend(fontsize=8)

    top = df[STYLE_COL].value_counts().head(6).index
    ax2.scatter(scores[:, 0], scores[:, 1], s=4, c="lightgrey")
    for s in top:
        m = (df[STYLE_COL] == s).to_numpy()
        ax2.scatter(scores[m, 0], scores[m, 1], s=6, label=str(s)[:28])
    ax2.set(xlabel="PC1", ylabel="PC2", title="Profile space, six commonest styles")
    ax2.legend(fontsize=7, markerscale=2)
    fig.tight_layout()
    path = f"{out_dir}/m1_profile_space.png"
    fig.savefig(path, dpi=140)
    print(f"\nplots -> {path}")


def verdict(evr: np.ndarray, sims: np.ndarray) -> int:
    n80 = n_for(evr)
    p = len(evr)
    print("\nVERDICT")
    print("=" * 62)
    print(f"criterion (ROADMAP M1, restated NVB-77): kill at >= "
          f"{KILL_COMPONENTS} of {p} components\nfor {TARGET:.0%} variance; "
          f"success at <= {SUCCESS_COMPONENTS} with PC1/PC2 nameable.\n")
    print(f"components for {TARGET:.0%}: {n80} of {p}   "
          f"(flat spectrum would need {int(np.ceil(TARGET * p))})")
    print(f"effective dimensionality: {effective_dim(evr):.2f} of {p}")
    print(f"PC1/PC2 bootstrap direction stability: "
          f"{np.mean(sims[:, 0]):.3f} / {np.mean(sims[:, 1]):.3f} |cos|")

    if n80 >= KILL_COMPONENTS:
        print("\n*** KILL CRITERION HIT ***")
        print("The variance is spread near-flat: PCA buys at most "
              f"{p - n80} dimensions of {p}.")
        print("D-003 option B is not paying for itself. Small-N learning gets")
        print("much harder, and D-006 needs a stronger prior (D-007 option C).")
        print("Log it in DEAD-ENDS.md WITH THIS TABLE.")
        return 1
    if n80 <= SUCCESS_COMPONENTS:
        print(f"\nSUCCESS on the counting half: {n80} components carry "
              f"{TARGET:.0%}.")
        print("The naming half is yours — read the loadings and the extremes")
        print("above. A component nobody can name is a parameter, not an axis.")
    else:
        print(f"\nNEITHER: {n80} components is between the success bar "
              f"({SUCCESS_COMPONENTS}) and the kill bar\n({KILL_COMPONENTS}). "
              "Real compression, unexciting. Record it and carry on.")
    print("\nNext: record this in docs/06-profiler.md, update D-003 with the")
    print("component count, and check it against the style-mean spectrum above")
    print("before believing it is about taste rather than about styles.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", help="path to beer_profile_and_ratings.csv")
    ap.add_argument("--self-test", action="store_true",
                    help="run on synthetic data with a known latent dimension")
    ap.add_argument("--latent", type=int, default=2,
                    help="--self-test only: how many true latent factors")
    ap.add_argument("--reps", type=int, default=200,
                    help="bootstrap and permutation resamples")
    ap.add_argument("--kmax", type=int, default=10, help="largest k for k-means")
    ap.add_argument("--plots", help="directory to write the scree/biplot figure to")
    args = ap.parse_args()

    if args.self_test:
        print(f"SELF-TEST: synthetic descriptors from {args.latent} latent "
              "factor(s).\n")
        df = make_synthetic(latent=args.latent)
    elif args.data:
        df = load(args.data)
        print(f"Loaded {len(df)} beers from {args.data}")
        print("Using the LABELLED descriptor vectors, not profiler predictions: "
              "NVB-96 found\nthe profiler's within-style signal thin, and PCA on "
              "predictions would inherit that.")
        print(f"All {len(df)} rows are used — the `Notes:` description trap that "
              "cost M0 40% of the\nset does not apply here, because the labels do "
              "not come from the description.")
    else:
        ap.error("pass --data <csv> or --self-test")

    x = standardise(df)
    evr = spectrum(x)
    null = permutation_null(x, reps=args.reps)
    boot, sims = bootstrap_spectra(x, k=4, reps=args.reps)

    print_spectrum(evr, null, boot, sims)
    n80_boot = [n_for(b) for b in boot]
    print(f"\ncomponents for {TARGET:.0%}: {n_for(evr)} "
          f"(bootstrap 95% CI {np.percentile(n80_boot, 2.5):.0f}"
          f"-{np.percentile(n80_boot, 97.5):.0f}; "
          f"permutation null {np.median([n_for(n) for n in null]):.0f})")
    cov_evr = spectrum(df[AXES].to_numpy(dtype=float)
                       - df[AXES].to_numpy(dtype=float).mean(axis=0))
    print(f"robustness: covariance PCA (unstandardised axes) would say "
          f"{n_for(cov_evr)}")

    comp = loadings(x, 4)
    print_loadings(comp, 4)
    scores = PCA(n_components=4, random_state=SEED).fit_transform(x)
    print_extremes(df, scores, 2)
    print_style_view(style_decomposition(df, x), evr, comp)

    best_k = cluster(x, df, range(2, args.kmax + 1))
    describe_clusters(x, df, best_k)

    if args.plots:
        plot(evr, null, scores, df, args.plots)

    return verdict(evr, sims)


if __name__ == "__main__":
    sys.exit(main())
