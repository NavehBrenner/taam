# 06 — The Profiler

**Job:** turn everything we know about an item into a fixed-length sensory vector.

This is the highest-risk component in the project. If profiles are noise, nothing
downstream can work, and no amount of clever modelling will rescue it. Hence M0
exists to try to break it before anything else is built.

> **No API provides descriptors.** Not Untappd, not catalog.beer, not anyone.
> That is why this component exists: the labels come from the Kaggle set, the
> model is ours, and a catalog contributes only the description string and the
> hard numerics that go in the top of it.

## Inputs

Never description-only. The structured fields are *measured facts* and inferring
them from prose when they can be looked up is strictly worse.

```
hard numerics   ABV, IBU, SRM            exact, use directly
categorical     style, maker, country    one-hot / embedded
text            description, ingredients  sentence embedding
```

## Option A — supervised regressor  *(current lean as primary)*

```
[ sentence_embedding(description)  ⊕  ABV, IBU, SRM  ⊕  style one-hot ]
                        │
                     small MLP / ridge
                        ▼
              descriptor vector (13–16 axes)
```

Trained on the ~3.2k labelled Kaggle beers.

**For:** deterministic forever, runs locally, free, auditable, and directly
scoreable against held-out labels. It is exactly "a model whose specialty is
profiling from a description", which is the thing we actually want.

**Against:** needs a description to exist; degrades on items unlike its training
distribution — which is precisely the Israeli beers we care most about. This is
the reason the chain has a second link.

**Open:** which sentence encoder (**NVB-97**); whether a non-linear head buys
anything over ridge (**NVB-98** — every profiler number reported so far came from
`RidgeCV`, and that was an untested assumption rather than a finding); whether to
predict all axes jointly or independently.

## Option B — LLM profiler  *(current lean as fallback)*

Covers anything with a name. The instability concern is real, but it is a
**variance** problem, and variance is cheap to engineer down:

| Technique | What it fixes |
|---|---|
| temperature 0 + JSON schema output | most run-to-run jitter |
| k=5 samples, per-axis **median** | residual noise, as 1/√k — and the spread is a free confidence signal |
| 8–10 fixed anchor exemplars with known vectors in every prompt | **scale drift — the biggest failure mode.** Turns invention into interpolation |
| pinned model id + `profiler_version` on every row | silent re-scaling when a model is upgraded, which is worse than jitter |
| profile once, never re-profile | cross-call inconsistency becomes irrelevant by construction |

The last one deserves emphasis: *the worry "ask twice, get two answers" only
matters if you ask twice.* Write the profile to the DB and never ask again.

**Against:** unverifiable on out-of-distribution items (no labels there, by
definition); costs money; needs network; changes under you.

## Option C — manual
A 60-second form. Perfectly accurate for you, doesn't scale, always available.
The floor of the chain.

## Option D — the chain  *(current lean overall)*

```
regressor (if description exists and item is in-distribution)
   ↓ else
LLM ensemble (t=0, anchored)
   ↓ else
manual form
```

Every profile records which link produced it, so per-source quality can be
tracked separately forever.

### The main risk with the chain

**Scale consistency across sources.** If the regressor's "7 bitter" and the
LLM's "7 bitter" mean different things, the model learns on a warped space and
nobody notices. Mitigation: a **calibration set** of ~100 items profiled by
*every* source, with cross-source per-axis correlation and mean/variance offsets
reported. If offsets are stable, correct them; if they aren't, the chain is not
viable and we fall back to one source (probably B, for coverage).

## The validation experiment

> This is M0 and it is the first thing to build.

1. Hold out 200 beers from the Kaggle set (labels hidden).
2. Profile them with: regressor, LLM ensemble, and a **style-average baseline**
   (just the mean profile of that style).
3. Report per-axis Pearson r for each method.

**Interpretation:**

| Result | Meaning |
|---|---|
| r > 0.7 on bitter / sweet / body | Good. Proceed. |
| some axis at r < 0.4 | Drop that axis from the vocabulary (D-001). |
| **nothing beats style-average** | **Kill criterion.** The "profile" is a laundered style label; the content-based premise is in trouble. Re-open D-001/D-002 and consider that the honest project is style-based. |

That third row is the one to actually watch for. It is the cheapest possible way
to find out the project doesn't work, and finding that out in a day is a win.

### What M0 actually returned (2026-09-01, NVB-76)

Data: the Kaggle set, 3,197 beers. Method: 20 random 400-beer holdouts, per-axis
Pearson r, mean ± sd. Reproduce with

```bash
python scripts/m0_profiler_validation.py --data data/raw/beer_profile_and_ratings.csv
```

| axis | style-average | numerics-only | text+numerics | lift over baseline | reliable? |
|---|---|---|---|---|---|
| Astringency | 0.661 ± 0.030 | 0.662 ± 0.030 | **0.681 ± 0.027** | +0.020 | 20/20 ✅ |
| Body | 0.787 ± 0.022 | 0.786 ± 0.023 | **0.797 ± 0.022** | +0.010 | 17/20 |
| Alcohol | 0.695 ± 0.031 | 0.748 ± 0.069 | **0.787 ± 0.060** | +0.092 | 18/20 |
| Bitter | 0.765 ± 0.021 | 0.766 ± 0.022 | **0.807 ± 0.020** | +0.042 | 20/20 ✅ |
| Sweet | 0.681 ± 0.031 | 0.687 ± 0.055 | **0.703 ± 0.058** | +0.022 | 17/20 |
| Sour | 0.835 ± 0.020 | 0.834 ± 0.020 | **0.849 ± 0.017** | +0.014 | 18/20 |
| Salty | **0.532 ± 0.204** | 0.531 ± 0.200 | 0.504 ± 0.160 | −0.001 | 11/20 |
| Fruits | 0.790 ± 0.022 | 0.789 ± 0.027 | **0.803 ± 0.028** | +0.013 | 17/20 |
| Hoppy | 0.756 ± 0.022 | 0.757 ± 0.022 | **0.787 ± 0.018** | +0.031 | 20/20 ✅ |
| Spices | 0.747 ± 0.045 | 0.750 ± 0.044 | **0.788 ± 0.034** | +0.041 | 20/20 ✅ |
| Malty | 0.773 ± 0.018 | 0.772 ± 0.019 | **0.787 ± 0.020** | +0.014 | 17/20 |

"Reliable" = the lift over style-average was positive on every one of the 20
splits. On pure noise that is p ≈ 2·10⁻⁶ per axis, so it is a real bar, and the
negative control in `tests/test_m0_harness.py` still fires the kill criterion.

**The kill criterion did not fire.** Four axes beat style-average reliably, and
all three headline axes clear r = 0.7. The project's premise survives.

**But read the size of the lift, not just its sign.** The largest reliable lift
is **+0.042** (Bitter). Not one axis reaches the +0.05 materiality bar. The
honest summary:

> Style-average, which reads no text at all, is worth r ≈ 0.53–0.84 on its own.
> Everything the description and the numerics add on top of it is about +0.03.

#### …and read it on both scales, because r hides the size

`r` is Pearson correlation between prediction and label, **not** R². The identity
`R² = r²` you may be carrying from a statistics class is a property of OLS
evaluated *in-sample*; out of sample the two come apart, because `r` is invariant
to any affine transform of the prediction and R² is not. A model with the right
shape at the wrong scale scores r ≈ 1 and R² < 0, and only R² notices.

On this data they happen to agree to ≈ 0.01, because both predictors are
near-calibrated (regressing truth on prediction gives slopes of 0.91–1.07). That
is a *measured fact about these predictors*, not a property of the metric, which
is why the harness now prints both.

It matters, because r compresses near the top of its range and made the result
look smaller than it is. Same numbers, second scale — the model column is
whichever of numerics-only / text+numerics has the higher mean r:

| axis | Δr | ΔR² | R² base → model | share of *remaining* variance explained | reliable? |
|---|---|---|---|---|---|
| Astringency | +0.020 | +0.027 | 0.433 → 0.460 | 4.7% | 20/20 ✅ |
| Body | +0.010 | +0.016 | 0.617 → 0.633 | 3.8% | 17/20 |
| Alcohol | +0.092 | +0.121 | 0.479 → 0.599 | 22.9% | 18/20 |
| Bitter | +0.042 | +0.066 | 0.584 → 0.649 | **15.8%** | 20/20 ✅ |
| Sweet | +0.022 | +0.022 | 0.460 → 0.482 | 4.1% | 17/20 |
| Sour | +0.014 | +0.022 | 0.692 → 0.714 | 6.6% | 18/20 |
| Salty | −0.001 | +0.001 | 0.304 → 0.305 | −0.6% | 11/20 |
| Fruits | +0.013 | +0.020 | 0.622 → 0.643 | 5.3% | 17/20 |
| Hoppy | +0.031 | +0.048 | 0.568 → 0.616 | **11.0%** | 20/20 ✅ |
| Spices | +0.041 | +0.062 | 0.553 → 0.615 | **13.1%** | 20/20 ✅ |
| Malty | +0.014 | +0.022 | 0.594 → 0.616 | 5.2% | 17/20 |

"+0.042 r on Bitter" and "style-average explains 58% of the holdout variance,
text explains 65%, so the description kills **16% of what the baseline left on
the table**" are the same fact. The second is the more useful one for deciding
whether the profiler earns its keep. Across the four reliable axes the text kills
**5–16%** of residual variance, with bootstrap intervals that stay positive
(Bitter [+9.8, +19.8], Hoppy [+5.3, +17.0], Spices [+1.2, +21.4], Astringency
[+1.3, +8.4]).

Two limits on that framing, so it does not oversell in the other direction:

- **Share-of-remaining-variance flatters a strong baseline.** It divides by
  `1 − R²_base`, so the better the baseline, the bigger the same absolute gain
  looks. ΔR² is the neutral column; both are printed.
- **Alcohol's 22.9% is noise wearing a large number** — its interval is
  [−48.7, +41.8] and it is positive on only 18/20 splits. Only the four ✅ axes
  have intervals clear of zero.

The verdict bars stay stated in `r` (the 0.40 drop bar, the sign test) because
that is what D-001 is written in; R² and ΔR² are reported alongside so the size
of a lift cannot be misread again.

#### 42% of the beers have no description, and it halved the measured lift

Every description in the Kaggle set begins with the literal string `Notes:`. For
**1,347 of 3,197 beers — 42% — that is the entire field.** There is no
description, only the prefix. An empty-string check passes them, which is how
they went unnoticed: the text path was dead weight on two beers in five, and the
lift above is that dilution averaged in.

Rerun on the 1,850 beers that have at least one word of description
(`--text-only`; the split is clean, 1,850 have ≥ 1 word and 1,347 have exactly
zero, so there is no judgement call at the boundary):

| axis | Δr | ΔR² | R² base → model | resid killed | reliable? |
|---|---|---|---|---|---|
| Astringency | +0.030 | +0.054 | 0.389 → 0.443 | 8.5% | 20/20 ✅ |
| Body | +0.019 | +0.030 | 0.625 → 0.656 | 7.8% | 19/20 |
| **Alcohol** | **+0.167** | **+0.252** | 0.443 → 0.695 | **44.7%** | 20/20 ✅ |
| **Bitter** | **+0.072** | **+0.113** | 0.538 → 0.651 | **24.5%** | 20/20 ✅ |
| Sweet | +0.069 | +0.100 | 0.430 → 0.530 | 17.2% | 19/20 |
| Sour | +0.021 | +0.036 | 0.709 → 0.745 | 11.2% | 20/20 ✅ |
| Salty | +0.002 | +0.024 | 0.240 → 0.264 | 2.0% | 12/20 |
| Fruits | +0.032 | +0.053 | 0.619 → 0.671 | 13.5% | 20/20 ✅ |
| **Hoppy** | **+0.066** | **+0.103** | 0.516 → 0.619 | **21.3%** | 20/20 ✅ |
| **Spices** | **+0.054** | **+0.081** | 0.528 → 0.610 | **17.3%** | 20/20 ✅ |
| Malty | +0.016 | +0.026 | 0.613 → 0.639 | 6.7% | 19/20 |

**The result roughly doubles.** Reliable lift goes from 4 axes to **7**, and the
materiality bar — which nothing cleared on the full set — is now cleared by
**four axes**: Alcohol, Bitter, Hoppy, Spices. Bitter's description kills a
quarter of the variance style-average leaves behind; Alcohol's kills nearly half.

Two things to keep straight about this comparison:

- **The baseline weakens too.** The subset is 1,850 beers rather than 3,197, so
  style means are estimated from fewer exemplars — Bitter's base R² falls
  0.584 → 0.538. Part of the wider gap is a noisier baseline, not only a stronger
  model. The direction is not in doubt, the exact magnitude is.
- **This is the honest number for our actual use case.** A beer we want to
  profile either has a description or it does not. On the ones that do, this
  table is what the text is worth; on the ones that do not, the text path
  contributes nothing by construction and the chain falls through to its next
  link. Averaging the two together answers a question nobody asks.

`Salty` collapses further here (base R² 0.240) and remains unreliable at 12/20 —
consistent with it being near-constant rather than hard.

Three things follow, none of which close a decision:

1. **Style is not a poor proxy for flavour — it is a very good one**, at least on
   US-craft data with clean style labels. The warning in "Clustering" below still
   stands for the *readout*, but as a *predictor* the style label is strong.
2. **Numerics alone add essentially nothing over style** (ABV/IBU are largely
   determined by style; only Alcohol, unsurprisingly, moves). The lift is coming
   from the description text, which is the good news for the premise and the bad
   news for D-002's Hebrew fork.
3. **`Salty` is the unstable one**, but not in the way D-001 predicted. Its mean
   r of 0.532 clears the 0.40 bar, so it is not dropped — yet its sd of **0.204**
   is 7× any other axis. It is near-constant in the data (D-001 option A already
   flagged this), so a handful of outliers dominate the correlation and the
   number swings wildly by split. Treat r = 0.53 on Salty as not measured rather
   than as measured-and-fine.

#### The single-split trap, and what it cost

The first run of this experiment used one 200-beer holdout, as originally
specified above. It reported *"WORKS on 3/11 axes: Alcohol, Sweet, Spices"*.
That verdict is **wrong**: over 20 splits, Alcohol and Sweet are not reliable at
all, and it missed Bitter, Hoppy and Astringency entirely. Three of the four
names changed.

A 0.05 margin on one 400-beer holdout sits inside the split-to-split noise
(sd ≈ 0.02–0.06 per axis). The harness now averages over 20 splits and requires
the lift to be positive on every one; `--seeds 1` reproduces the old behaviour if
you ever want to see it fail. This is the second time a control caught a bug in
this harness's verdict logic — see the header of `tests/test_m0_harness.py`.

### Within-style discrimination (2026-09-02, NVB-96)

Everything above scores **descriptor reconstruction**: given a beer, how close is
the predicted vector to the labelled one. Style-average wins that task nearly by
construction, because most of the variance in the labels is *between* styles.

That is not the task the recommender does. The recommender is usually choosing
between beers that are already similar — six on a menu, four IPAs on a shelf. So
the sharper question is: **can the profiler tell two beers of the same style
apart?** Style-average scores exactly zero on that, by construction, because it
gives every beer of a style the identical vector.

Two changes to the harness answer it, both in `--within-style`:

1. **Centre every axis on the TRAIN style mean**, in train and holdout alike, and
   rerun the same three methods against the residual. Style-average now predicts
   a constant, so its R² is ~0 and any lift is genuine within-style signal.
2. **Same-style pairwise ranking accuracy** — of two holdout beers of the same
   style, how often is the predicted order right? 0.5 is chance, and
   style-average scores exactly 0.5 because every same-style pair is a tie. This
   metric is printed in both modes; centring cannot change an order *inside* a
   style, so it means the same thing either way.

The pot being fished in is not small. On the text-bearing subset the share of
each axis's variance that lives within a style rather than between:

| Astringency | Body | Alcohol | Bitter | Sweet | Sour | Salty | Fruits | Hoppy | Spices | Malty |
|---|---|---|---|---|---|---|---|---|---|---|
| 49% | 34% | 48% | 41% | 50% | 24% | 47% | 33% | 41% | 39% | 35% |

Reproduce with:

```bash
python scripts/m0_profiler_validation.py --data data/raw/beer_profile_and_ratings.csv \
    --within-style --text-only
```

1,850 beers with a description, 20 random 400-beer holdouts, mean ± sd:

| axis | r on residual, numerics-only | r on residual, text+numerics | R² on residual | pair acc., numerics | pair acc., **text** |
|---|---|---|---|---|---|
| Astringency | 0.029 ± 0.046 | 0.081 ± 0.057 | 0.003 | 0.523 | 0.545 |
| Body | 0.088 ± 0.042 | 0.129 ± 0.068 | 0.014 | 0.549 | 0.556 |
| **Alcohol** | 0.395 ± 0.071 | **0.451 ± 0.119** | **0.183** | 0.656 | **0.659** |
| **Bitter** | −0.029 ± 0.043 | **0.299 ± 0.132** | 0.034 | 0.489 | **0.608** |
| Sweet | 0.186 ± 0.063 | 0.223 ± 0.084 | 0.045 | 0.576 | 0.588 |
| Sour | 0.052 ± 0.042 | 0.103 ± 0.069 | 0.007 | 0.520 | 0.551 |
| Salty | 0.005 ± 0.046 | 0.034 ± 0.045 | −0.005 | 0.507 | 0.509 |
| Fruits | 0.108 ± 0.046 | 0.147 ± 0.075 | 0.018 | 0.551 | 0.565 |
| Hoppy | 0.052 ± 0.045 | 0.151 ± 0.122 | 0.026 | 0.523 | 0.566 |
| Spices | 0.116 ± 0.035 | 0.177 ± 0.112 | 0.032 | 0.558 | 0.566 |
| Malty | 0.073 ± 0.054 | 0.112 ± 0.076 | 0.011 | 0.536 | 0.557 |

**The lift is not concentrated within style. It is mostly between styles.** Only
**Alcohol** clears the r = 0.40 bar on the residual, and it is the one axis where
the text is nearly irrelevant — numerics-only already gets r = 0.395 and pair
accuracy 0.656, because ABV is a measured fact and alcohol warmth is what it
measures. Strip the style label out and the other ten axes land between r = 0.03
and r = 0.30.

**The one place the description is the only source of signal is `Bitter`.**
Numerics-only scores r = −0.029 and pair accuracy **0.489 — below chance**; the
ABV/IBU numbers say nothing about how bitter one IPA is versus another. Add the
description and it goes to r = 0.299 and **0.608**. `Hoppy` is the same story,
weaker (0.523 → 0.566). So the text is doing real within-style work, on exactly
the axes a beer description talks about, and nowhere else.

**But read the size.** 0.608 means: shown two beers of the same style, the
profiler puts the bitterer one first about three times in five. A coin does it
one in two. That is a genuine signal and a poor ranker.

**A dataset fact that changes how the `numerics-only` column reads: `Min IBU`
and `Max IBU` are the *style's* range, not the beer's measurement.** Zero of 111
styles show any variation in either column. So inside a style the numerics block
is an **ABV-only model**, which is why it can do `Alcohol` and nothing else, and
why "the numerics cannot rank bitterness" is a statement about this dataset
rather than about IBU. A real catalog entry or bottle label often carries a
measured IBU that does vary within style; if we can get it, the within-style
bitterness number above is a **lower bound**. Whether catalog.beer or the Israeli
brewery pages publish per-beer IBU is unchecked.

This also retro-explains M0's "numerics add essentially nothing over style": two
of the three numerics *are* the style.

Two caveats, in both directions:

- **r and R² come apart badly here**, unlike the raw-label case where the doc
  above measured them agreeing to ≈0.01. Bitter scores r = 0.299 but R² = 0.034,
  where a per-split optimal affine rescale would give ≈0.107. On the residual the
  ridge predictions are mis-scaled, not merely small. A calibration step would
  recover most of that gap, and would not change the pair accuracy at all —
  another reason to lead with the ranking metric for this question.
- **Some of the residual is unlearnable and we do not know how much.** The Kaggle
  descriptor labels are themselves aggregates, so part of the within-style spread
  is label noise rather than flavour. Nothing here separates "the profiler cannot
  see it" from "there is nothing to see". NVB-84 (the rating noise ceiling) is the
  same question one level up, and would give the missing denominator.

**What it means for D-002 option E.** The question the issue posed was whether
style-average is the honest floor or a strawman. The answer is *floor, on 9 of 11
axes*. What the profiler adds over the style label, on beers with a description,
is: a real ability to rank bitterness and hoppiness within a style, an alcohol
number that ABV already gave us, and close to nothing else.

## Dimensionality reduction (D-003)

The axes are heavily collinear — hoppy↔bitter, malty↔sweet↔body. Compressing
them is the cheapest available fix for the small-N problem in `07`.

**PCA first**, because it is three lines and interpretable. Expectation, written
before the run: 3–5 components carry 80%+ of the variance, PC1 ≈ light/crisp ↔
dark/rich, PC2 ≈ bitter/hoppy ↔ sweet/malty.

An autoencoder (D-003 option C) is only worth it if PCA leaves a lot on the
table. At 3.2k rows and ~16 dimensions, that would be surprising.

### What M1 returned (2026-09-04, NVB-77)

`scripts/m1_profile_space.py`, controls in `tests/test_m1_harness.py`.
Correlation PCA on the **labelled** Kaggle vectors — all 3,197 rows, since the
labels do not come from the description and the `Notes:` trap that cost M0 40%
of the set does not apply. Not on profiler predictions: NVB-96 measured the
profiler's within-style signal as thin, and PCA on predictions would inherit
that thinness and report it as the shape of taste.

**The kill criterion did not fire, and it is now a criterion that could have.**
As written in `ROADMAP.md` it said "variance spread flat across 12+ components",
against an assumed ~16-axis vocabulary; with 11 axes that is arithmetically
impossible. Restated before the run — see the M1 section of `ROADMAP.md` for the
derivation — the bar is **≥ 8 of 11 components for 80%**, one below the 9 a flat
spectrum would need.

| PC | var % | 95% CI | cum % | flat % | broken stick % | perm null p95 | bootstrap \|cos\| |
|---|---|---|---|---|---|---|---|
| 1 | 25.5 | 24.4–26.9 | 25.5 | 9.1 | 27.5 | 10.2 | 0.981 |
| 2 | 22.1 | 21.0–23.6 | 47.6 | 9.1 | 18.4 | 9.8 | 0.977 |
| 3 | 18.4 | 17.7–19.3 | 66.1 | 9.1 | 13.8 | 9.7 | 0.990 |
| 4 | 9.2 | 8.3–11.4 | 75.2 | 9.1 | 10.8 | 9.5 | 0.937 |
| 5 | 7.7 | 7.0–8.2 | 83.0 | 9.1 | 8.5 | 9.3 | — |
| 6 | 6.6 | 6.2–6.8 | 89.6 | 9.1 | 6.7 | 9.2 | — |
| 7 | 4.0 | 3.7–4.2 | 93.5 | 9.1 | 5.2 | 9.1 | — |
| 8 | 2.9 | 2.7–3.1 | 96.4 | 9.1 | 3.9 | 8.9 | — |
| 9–11 | 1.4 / 1.2 / 1.0 | | 100.0 | 9.1 | | | — |

CIs and \|cos\| from 200 bootstrap resamples of the beers; the permutation null
is 200 refits with each axis shuffled independently.

**Headline: 5 of 11 components carry 80%** (bootstrap CI 5–5; a flat spectrum
would need 9; covariance PCA on the unstandardised axes says 4). Effective
dimensionality — (Σλ)²/Σλ², which needs no threshold — is **5.90 of 11**.

That is a pass at the bottom of the passing range, and it is worth saying
plainly: the compression is **real but modest**. It halves the parameter count
for D-006; it does not collapse it. The pre-run expectation of 3–5 was right at
its pessimistic end.

**The count depends on which question you ask, and the two answers differ:**

- *"How many for 80% of the variance?"* → **5**. This is the ROADMAP bar.
- *"How many are more than noise?"* → **3**, carrying 66%. PC1–PC3 clear the
  permutation null by 8–12 points; PC4 (9.2%) sits *below* its p95 (9.5%).
- *D-003's own pre-registered test* — option C is triggered only if PCA leaves
  >30% unexplained in the first four components — comes out at **24.8%**. Not
  triggered, and not comfortably: 5 points of margin.

So the honest answer is an interval, 3–5, not a number. M3 should carry 4 as the
working value with 3 and 5 as the sensitivity check.

One caution on that middle bullet, because it is the sort of thing that quietly
corrupts a table: a permutation null cannot be read independently per component.
Both spectra sum to 100%, so a real spectrum with strong leading components is
*forced* to fall below the null further down — the same known downward bias
Horn's parallel analysis has. "PC4 is at the noise bar" is therefore a soft
statement, and the strong one is only the positive direction: PC1–PC3 are
comfortably more than noise.

The broken-stick column reads oddly and it is not an error. PC1 fails it (25.5
vs 27.5) while PC2 and PC3 pass. Broken-stick hands the first stick 27.5% and
this spectrum has three near-equal leaders rather than one dominant factor, so
failing at PC1 is a statement about the *shape* of the top of the spectrum, not
a claim that PC1 is noise.

#### Naming them — the prediction was half right

| | loadings | bottom of the axis | top of the axis |
|---|---|---|---|
| **PC1** (25.5%) | Malty .53, Body .51, Bitter .42, Sweet .36, Alcohol .28 | Happoshu (Sapporo, Asahi, Orion) | oatmeal / imperial stouts |
| **PC2** (22.1%) | Sour .58, Fruits .58, Astringency .41, Sweet .30 | roggenbier, eisbock, sahti | gueuze, fruit lambic, wild ale |
| **PC3** (18.4%) | Hoppy .53, Bitter .42, Astringency .36, Alcohol −.37, Sweet −.30 | | |
| **PC4** (9.2%) | Salty .69, Spices .63 | | |

- **PC1 is "rich and dark ↔ thin and light"** — as predicted, and the extremes
  are textbook: Japanese happoshu at one end, oatmeal and espresso stouts at the
  other. Bootstrap direction stability 0.981 \|cos\|.
- **PC2 is sourness, not hop character.** The prediction said PC2 ≈
  bitter/hoppy ↔ sweet/malty. It is wrong: **sour/fruity/funky** is the second
  axis, and hop character is only PC3. In this catalog, sourness spans a wider
  range than bitterness does. Stability 0.977.
- **"Bitter" is two different things.** It loads 0.42 on PC1 *and* 0.42 on PC3 —
  roast bitterness travels with body and malt, hop bitterness with hoppiness and
  astringency. A single `Bitter` axis is averaging two flavours that a palate
  almost certainly separates. See the new sub-question under D-001.
- **PC4 is Salty + Spices**, bootstrap-stable at 0.937 but below the noise bar,
  so: suggestive, not established. It is also what `salty` does in this data —
  see D-001's open sub-question.

#### Where the structure lives: between styles or within them?

58% of the axis variance is between styles, so a low-dimensional answer on the
full set could just be a low-dimensional *style menu*. It is not:

| | components for 80% | effective dim |
|---|---|---|
| all 3,197 beers | 5 | 5.90 |
| the 111 style means alone | 4 | 4.55 |
| within-style residual | 6 | 5.92 |

And the directions are the *same* directions. The share of each full-set
component lying inside the top-4 subspace of the style-mean PCA and of the
residual PCA (a random direction would score 4/11 = 0.36):

| PC | in style-mean top-4 | in residual top-4 |
|---|---|---|
| 1 | 0.99 | 0.99 |
| 2 | 0.98 | 0.98 |
| 3 | 0.98 | 0.98 |
| 4 | 0.66 | 0.78 |

Read that as: **the style menu and the beers inside a style vary along the same
three directions** — styles simply spread further along them. The residual
cannot contain any style information by construction, so this is the check that
the PCA is not laundering the style label, and it passes. Within-style variation
is very slightly *less* compressible (6 components vs 5), which is the expected
direction and a small effect.

A subspace comparison rather than a component-by-component one on purpose: PC2
and PC3 are 22.1% and 18.4%, near enough to degenerate that which one comes out
first is close to arbitrary, and a pairwise cosine would measure that
arbitrariness rather than the structure. Measured pairwise, PC1-to-PC1 scores
0.43 and looks like a disagreement; it is not one.

## Clustering, and one warning

Clusters give the "you like X" readout. But **cluster in profile space, then
name clusters by their dominant styles** — do not cluster on style labels.
Style is a marketing-contaminated proxy for flavour. The useful output looks
like *"crisp, low-bitter, light-bodied — mostly lagers and pilsners, plus some
wheat beers"*, which is a truer statement about a palate than "you like lagers"
and is arrived at honestly.

### What the clustering returned (2026-09-04, NVB-77)

k-means on the standardised axes, k = 2…10, each k scored against the same data
with every axis shuffled independently — because a structureless cloud still
returns a positive silhouette and the raw number alone means nothing.

| k | silhouette | null | lift | ARI vs style | NMI | NMI null |
|---|---|---|---|---|---|---|
| 5 | 0.212 | 0.093 | 0.119 | 0.031 | 0.274 | 0.025 |
| 6 | 0.226 | 0.102 | 0.123 | 0.035 | 0.297 | 0.030 |
| **7** | **0.230** | 0.102 | **0.128** | 0.040 | 0.316 | 0.035 |
| 8 | 0.208 | 0.103 | 0.105 | 0.043 | 0.327 | 0.039 |
| 10 | 0.210 | 0.107 | 0.103 | 0.055 | 0.365 | 0.051 |

**The structure is real and soft.** Silhouette peaks at k = 7 and beats its null
everywhere, so it is not nothing — but 0.23 in absolute terms is a continuum
with dense regions, not seven islands. The PC1/PC2 scatter says the same thing
by eye: styles occupy overlapping neighbourhoods (`data/processed/`, produced by
`--plots`). Anything downstream that assumes a beer belongs to one cluster is
overstating this.

NMI against the style label is 0.32 at k = 7 against a null of 0.035: the
clusters carry real style information and are a long way from *being* the style
label, which is the outcome the issue asked for. (ARI is held down by the count
mismatch — 111 styles, 7 clusters — so read NMI for the level and ARI for the
trend.)

The seven, named by centroid and by the styles that dominate them:

| | share | tastes like | mostly |
|---|---|---|---|
| 0 | 5% | Spices +3.2, low hop | pumpkin, smoked, chile beers |
| 1 | 20% | Body +1.2, Malty +1.2, Bitter +0.8 | stouts, porters, brown ales |
| 2 | 15% | Hoppy +1.7, Bitter +1.2 | IPAs, English bitters |
| 3 | 8% | Sour +2.7, Fruits +1.8, Astringency +1.6 | lambics, Flanders reds, wild ales |
| 4 | 10% | Salty +1.6, Astringency +1.1, low sweet | German pilsners, helles, kölsch |
| 5 | 25% | everything low; Body −0.8, Malty −0.8 | adjunct/light lagers, hefeweizen |
| 6 | 17% | Alcohol +1.5, Sweet +1.3, Fruits +0.6 | dubbels, quads, Scotch ales |

Cluster 4 is the "crisp, low-bitter, light-bodied — mostly lagers and pilsners"
readout the doc asked for, arrived at from flavour rather than from the style
name. Cluster 5, a quarter of the catalog, is the one to watch: it is defined by
the *absence* of everything, which is either a real region of beer or the place
where thin descriptions go.

**k = 7 is chosen but not established.** The silhouette differences between
k = 6, 7 and 8 are 0.02 and the selection was not bootstrapped, so k is a
reading of a shallow curve. Nothing downstream should treat "seven clusters" as
a fact about beer.
