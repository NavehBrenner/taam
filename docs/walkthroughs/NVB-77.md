# NVB-77 — M1, profile space structure

*2026-09-04 · closes ROADMAP M1 items 1–3 · the kill criterion had to be
rewritten before it could fire*

## The question

How many independent directions are there in a beer's flavour vector? The 11
descriptor axes are obviously collinear — hoppy with bitter, malty with sweet
with body — and every axis we can drop is a parameter the preference model does
not have to estimate from tens of ratings. This is the cheapest available fix
for the small-N problem, so the answer sets the shape of M3.

Secondary, and the reason the answer is believable: *is that structure just the
style menu in disguise?*

## What we actually did

Correlation PCA on the **labelled** Kaggle descriptor vectors, all 3,197 rows,
plus k-means in the same space. Four things worth naming:

1. **Labels, not profiler predictions.** NVB-96 measured the profiler's
   within-style signal as thin; PCA on predicted vectors would inherit that
   thinness and report it as the shape of taste rather than the shape of our
   regressor. All 3,197 rows are used — the `Notes:` trap that cost M0 40% of
   the set does not apply, because the labels do not come from the description.
2. **The kill criterion was restated before the run, not after.** As written in
   `ROADMAP.md` it read "variance spread flat across 12+ components", from when
   D-003 assumed a ~16-axis vocabulary. There are 11 axes. It could not fire.
   Rescaled on the same logic — a flat spectrum over p axes needs ⌈0.8p⌉
   components, 13 of 16 then, 9 of 11 now, and the old bar sat one below flat —
   the bar is **≥8 of 11 components for 80%**. Derivation is in `ROADMAP.md` M1
   so the next session can argue with it.
3. **Four baselines, not one.** Flat spectrum, broken-stick, a 200-refit
   column-permutation null, and a PCA of the 111 style means alone. Spread from
   200 bootstrap resamples, on the variance ratios, on the component count, and
   on the component *directions*.
4. Deliberately not done: no autoencoder (D-003 option C is triggered by a test,
   and the test came out negative — see below), no supervised reduction (D-003
   option D needs ratings that do not exist yet), no bootstrap of the k
   selection in the clustering.

## What we found

**Taste is about five-dimensional, and that is a pass at the bottom of the
passing range.**

| | value | baseline |
|---|---|---|
| components for 80% | **5 of 11** (bootstrap CI 5–5) | 9 if the spectrum were flat |
| effective dimensionality (Σλ)²/Σλ² | **5.90 of 11** | 11.0 if flat |
| components clearing the permutation null | **3**, carrying 66% | — |
| unexplained after 4 components | **24.8%** | D-003 triggers option C at >30% |
| covariance PCA (robustness) | 4 | — |

The kill criterion did not fire — 5 is well clear of 8. But the compression is
**real and modest**: 11 → 5, not 11 → 3. The pre-run expectation of "3–5
components" was right at its pessimistic end.

The count depends on which question you ask, and the two honest answers differ.
"How many for 80%?" is 5. "How many are more than noise?" is 3: PC1–PC3 clear
the permutation null by 8–12 points, while PC4 (9.2%) sits just under its p95
(9.5%). **So the answer is an interval, 3–5, not a number**, and D-003 now
carries an open sub-question about which one M3 spends.

| PC | var % | 95% CI | cum % | stick % | perm p95 | bootstrap \|cos\| |
|---|---|---|---|---|---|---|
| 1 | 25.5 | 24.4–26.9 | 25.5 | 27.5 | 10.2 | 0.981 |
| 2 | 22.1 | 21.0–23.6 | 47.6 | 18.4 | 9.8 | 0.977 |
| 3 | 18.4 | 17.7–19.3 | 66.1 | 13.8 | 9.7 | 0.990 |
| 4 | 9.2 | 8.3–11.4 | 75.2 | 10.8 | 9.5 | 0.937 |
| 5 | 7.7 | 7.0–8.2 | 83.0 | 8.5 | 9.3 | — |

**Naming them: the prediction was half right.**

- **PC1 (25.5%) is rich-and-dark ↔ thin-and-light** — Malty .53, Body .51,
  Bitter .42, Sweet .36. Japanese happoshu at the bottom, oatmeal and espresso
  stouts at the top. Exactly as predicted, and stable (0.981 \|cos\| across
  bootstraps).
- **PC2 (22.1%) is sourness — Sour .58, Fruits .58, Astringency .41 — not hop
  character.** The issue predicted PC2 ≈ bitter/hoppy ↔ sweet/malty. That is
  wrong. Gueuze, fruit lambic and wild ale at one end, roggenbier and eisbock at
  the other. Hop character is only **PC3** (Hoppy .53, Bitter .42).
- **`Bitter` loads 0.42 on PC1 *and* 0.42 on PC3.** Roast bitterness travels
  with body and malt; hop bitterness with hoppiness and astringency. The
  vocabulary's single bitter column is averaging two flavours a drinker almost
  certainly separates.
- PC4 is Salty .69 + Spices .63 — stable in direction, but below the noise bar.

**It is not a laundered style label.** 58% of the axis variance is between
styles, so this needed checking, and the check is the most reassuring number in
the run:

| | components for 80% | effective dim |
|---|---|---|
| all 3,197 beers | 5 | 5.90 |
| the 111 style means alone | 4 | 4.55 |
| within-style residual | 6 | 5.92 |

The style means alone are *slightly* more compressible and the within-style
residual slightly less, which is the expected direction and a small effect. More
to the point, the **directions agree**: each of the full-set top three lies
0.98–0.99 inside the top-4 subspace of the style-mean PCA *and* of the residual
PCA, where a random direction would score 0.36. The style menu and the beers
inside a style vary along the same axes; styles just spread further along them.
PC4 (salty/spices) is the exception at 0.66 — the least style-shaped direction
we have.

**Clustering: real structure, soft.** Silhouette peaks at k = 7 at 0.230 against
a structureless null of 0.102, so it beats chance everywhere and 0.23 in
absolute terms is a continuum with dense regions, not seven islands. NMI against
the style label is 0.32 (null 0.035) — the clusters know about style without
being style. The seven are nameable:

| | share | tastes like | mostly |
|---|---|---|---|
| 0 | 5% | Spices +3.2 | pumpkin, smoked, chile |
| 1 | 20% | Body +1.2, Malty +1.2 | stouts, porters, brown ales |
| 2 | 15% | Hoppy +1.7, Bitter +1.2 | IPAs, English bitters |
| 3 | 8% | Sour +2.7, Fruits +1.8 | lambics, Flanders reds, wild ales |
| 4 | 10% | Salty +1.6, Astringency +1.1 | German pilsners, helles, kölsch |
| 5 | 25% | everything low | adjunct/light lagers, hefeweizen |
| 6 | 17% | Alcohol +1.5, Sweet +1.3 | dubbels, quads, Scotch ales |

Cluster 4 is almost word-for-word the readout `docs/06` said the good output
would look like — "crisp, low-bitter, light-bodied, mostly lagers and pilsners"
— arrived at from flavour and not from the style name.

## What surprised us

**Sourness is a bigger axis of variation than bitterness.** Nobody predicted
that, and it is not a small effect — PC2 is 22.1%, the whole hop dimension is
18.4%. It is probably a fact about *this catalog* (US craft data, well stocked
with lambics and wild ales) rather than about beer, and it is worth suspicion
for that reason. But if it holds, "how sour do you like it" is a better second
question to ask a drinker than "how hoppy".

**PC1 fails the broken-stick test and this is not a bug.** Broken-stick hands
the first stick 27.5%; PC1 gets 25.5% and PC2/PC3 pass their bars comfortably.
That is a statement about the *shape* of the top of the spectrum — three
near-equal leaders rather than one dominant factor — and not a claim that the
largest component is noise. Nearly recorded it as the latter.

**Cluster 5 is a quarter of the catalog and is defined by the absence of
everything.** Either a real region of beer or the place thin descriptions go.

## What this moved

- **D-003's lean stays B (PCA), now with evidence, and option C stays
  untriggered by its own pre-registered test** — 24.8% unexplained after four
  components against a >30% bar. Five points of margin: unbought, not falsified.
- **D-003 gained a new open sub-question**: does M3 consume 3 components (what
  clears the noise null), 4 (D-003's own test) or 5 (the 80% rule)? No lean;
  recommendation recorded there is to carry 4 and report 3 and 5 as sensitivity.
- **Option A ("no reduction") looks better than it did** and is explicitly not
  falsified — 11 → 5 is a smaller prize than the register assumed.
- **D-001's `salty` sub-question gained evidence for option A** (keep it, let
  the model shrink it): salty is the dominant loading of a bootstrap-stable
  component and defines a whole cluster, so dropping it deletes a direction
  rather than a constant. Still not a lean — that component is below the noise
  bar.
- **D-001 gained a new open sub-question with three options**: is `bitter` one
  axis or two (leave it / split it at profiling time / let the PCA carry it)?
- **ROADMAP M1 items 1–3 close**, and the M1 kill criterion is rewritten in
  place with its derivation. M1 is now fully run.
- **Nothing moved to `DEAD-ENDS.md`.** Nothing was falsified.
- Code: `scripts/m1_profile_space.py` and `tests/test_m1_harness.py`, matching
  the M0 harness's shape — a positive control, an isotropic control that must
  fire the kill, and a third asserting the *baselines* sit where the restated
  criterion assumes.

## What we tried that failed

**The first version compared components pairwise and would have reported a
disagreement that does not exist.** Full-set PC1 against style-mean PC1 scores
0.43 by cosine, which reads as "the style-level structure is different". It is
not: PC2 and PC3 are 22.1% and 18.4%, near enough to degenerate that which comes
out first is close to arbitrary, so a pairwise cosine measures that arbitrariness
rather than the structure. Replaced with a subspace projection, which says 0.98
against a 0.36 chance level. Caught before the numbers were recorded, but it
would have inverted the headline conclusion of the style-mean check.

**The isotropic control was wrong the first time.** Generating 11 latent factors
looked like "no structure" and is not — random loading matrices give a
Wishart-shaped spectrum with a visible tilt, and the harness correctly reported
5 components on it. The real control is uncorrelated axes, which returns exactly
9 and fires the kill. Only the second version proves the instrument can say
"stop".

Same family as the three bugs the M0 harness produced: all four were in the
*reporting*, not the model.

## Still open

- **How much of this is label noise?** The components are built from the same
  aggregate Kaggle labels NVB-96 could not find a denominator for. **NVB-84**
  is still the cheapest high-value run and would now supply the missing
  denominator for two milestones instead of one.
- **Does the sourness result generalise beyond US craft data?** Untestable on
  what we have.
- **Which component count M3 spends** — D-003's new sub-question, and it blocks
  nothing until M3 starts.
- Unaffected and still worth running: **NVB-97** (sentence encoder), **NVB-98**
  (non-linear head).

## Where to push back

**My weakest claim: "5 components carry 80%, so the profile vector is
five-dimensional."** The 80% threshold is arbitrary and this spectrum is
unusually unkind to it — 4 components give 75.2%, 5 give 83.0%, so the answer
straddles the bar and a threshold of 0.78 or 0.85 would return a different
number. The interval framing (3–5) is what I would defend; the point estimate is
a convention, and it is doing real work in the verdict because the ROADMAP bar is
stated as a count.

Second-weakest: **PC4 is "at the noise bar" is softer than the table makes it
look.** A permutation null cannot be read independently per component — both
spectra sum to 100%, so a real spectrum with strong leaders is *forced* below the
null further down. That is the known downward bias in Horn's parallel analysis.
The strong statement is only the positive one: PC1–PC3 are more than noise.
"PC4 is not" should be read as "unproven", which weakens the case for 3 as the
component count.

Third: **k = 7 is a reading of a shallow curve.** k = 6, 7 and 8 are within 0.02
silhouette of each other and I did not bootstrap the selection. Nothing
downstream should treat "seven clusters" as a fact.

Decisions that are yours:

1. **Does the 80% convention stay the M1 bar, or does the interval replace it?**
   Recommendation: keep 80% as the recorded criterion (it is what was
   pre-registered, and moving a bar after seeing the data is how experiments
   rot), and carry the 3–5 interval into D-003 as the thing M3 actually reasons
   about.
2. **Is `bitter`-as-two-axes worth an issue now, or does it wait for M3?**
   Recommendation: wait. It costs nothing to leave open, and if M3 consumes
   components rather than axes (option C) the question dissolves.
3. **Does NVB-84 (noise ceiling) now jump the queue for real?** Recommendation:
   yes — it was the recommendation after NVB-96, it did not happen, and it is
   now the missing denominator under both M0's and M1's numbers.
