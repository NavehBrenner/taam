# Roadmap

Ordered by **risk retired per hour spent**, not by what's satisfying to build.

The project is expected to hit dead ends. Each milestone therefore has explicit
**kill criteria** — the observation that would tell us this path is wrong. Hitting
one is a success: it means we learned something cheaply. Record it in
`DEAD-ENDS.md` and pick a different option from `DECISIONS.md`.

---

## M0 — Profiler validation (the falsification experiment)

**Do this first.** It is the highest-risk component and it can be settled in a day.
Everything downstream is worthless if item profiles are garbage.

> **Status: RUN. The kill criterion did not fire (2026-09-01, NVB-76).**
> Table and full reading in `docs/06-profiler.md`; leans moved in D-001 and
> D-002. Headline: all three headline axes clear r = 0.7, four axes beat the
> style-average baseline on all 20 splits — **but the largest lift is +0.042 and
> none is material.** Style-average alone is worth r = 0.53–0.84. The premise
> survives; the profiler is not the star of the show.
>
> Also fixed here: the verdict was being read off a *single* holdout, which named
> three axes wrong. It now averages 20 splits and requires the lift to be
> positive on every one.
>
> **And 42% of the Kaggle beers turn out to have no description at all** (the
> field is the bare string `Notes:`). On the 1,850 that do have text
> (`--text-only`), the lift roughly doubles: reliable on 7 of 11 axes, material
> on four. The headline above is the full-set number and understates what a
> description is worth when there is one. This withdrew D-002's Hebrew lean and
> opened NVB-96 and NVB-97.
>
> `scripts/m0_profiler_validation.py`, controls in `tests/test_m0_harness.py`.
> It runs a style-average baseline, a numerics-only ridge, and a
> TF-IDF-text + numerics ridge, then prints per-axis Pearson r and a verdict.
>
> TF-IDF rather than sentence embeddings deliberately: no model download, fully
> deterministic, and a fair fight at ~3k rows. If it beats the baseline,
> swapping in a sentence encoder is a tuning step, not a rescue.

1. Download the Kaggle Beer Profile set (~3.2k beers, labelled descriptor vectors).
2. Hold out 200 beers.
3. Profile them **three ways**, from name + brewery + style + description only:
   - a trained regressor (sentence embedding ⊕ structured fields → descriptors)
   - a temperature-0 LLM with anchor exemplars, k=5, per-axis median
   - style-average baseline (the profile of the average beer of that style)
4. Report per-axis Pearson r for each method against the labels.

**Success:** at least one method gets r > 0.7 on bitterness, sweetness, body.
**Kill criteria:** no method beats the style-average baseline on any axis. If the
style average is as good as everything else, then "profile" is just a laundered
style label — and the whole content-based premise is in trouble. Go read D-001
and D-002 again, and consider that the honest project might be style-based.

**Also produced here:** the per-axis correlation table decides which axes survive
into the vector at all. Drop anything under r ≈ 0.4.

---

## M1 — Profile space structure

> **Status: RUN. The kill criterion did not fire (2026-09-04, NVB-77)** — and
> it is now a criterion that *could* have; see the restatement below. Table in
> `docs/06-profiler.md`, reading in `docs/walkthroughs/NVB-77.md`, leans moved
> in D-003 and D-001.
>
> Headline: **5 of 11 components carry 80%**, effective dimensionality 5.90 of
> 11, against 9 for a flat spectrum. A pass at the bottom of the passing range —
> the compression is real but modest, 11 → 5 rather than 11 → 3. Only the first
> **three** components clear a permutation null, and they carry 66%, so the
> honest answer is an interval of 3–5 and D-003 gained a sub-question about
> which one M3 spends.
>
> PC1 is rich/dark ↔ thin/light, as predicted. **PC2 is sourness, not hop
> character** — that half of the prediction was wrong, and hop character is only
> PC3. `Bitter` loads equally on PC1 and PC3, i.e. the vocabulary's one bitter
> axis is averaging roast and hop bitterness (new D-001 sub-question).
>
> Run on the **labelled** vectors, not on profiler predictions: NVB-96 measured
> the profiler's within-style signal as thin and PCA on predictions would
> inherit that. Checked against a PCA of the style means alone, since 58% of the
> variance is between styles — the top three components come out as the same
> directions within style as between, so the reduction is not a laundered style
> label.
>
> `scripts/m1_profile_space.py`, controls in `tests/test_m1_harness.py`.

1. ~~PCA the labelled profile vectors. How many components for 80% variance?~~
   **RUN: 5 of 11.**
2. ~~Try to name the components. Look at the extremes of each.~~ **RUN: PC1–PC3
   named, PC2 not the one we expected.**
3. ~~k-means in profile space; check which styles dominate each cluster.~~
   **RUN: 7 soft clusters, silhouette 0.230 against a null of 0.102.** Real
   structure, but a continuum with dense regions rather than islands.
4. ~~**New, from M0:** score *within-style* discrimination.~~
   **RUN (2026-09-02, NVB-96). The +0.03 does not live there.** Scored on the
   residual after the style mean is removed, only `Alcohol` clears r = 0.40
   within style, and ABV alone already carries it. The description is the sole
   source of within-style signal on `Bitter` (same-style pair accuracy 0.489
   without it, 0.608 with) and `Hoppy` (0.523 → 0.566); the remaining eight axes
   are between r = 0.03 and 0.22. **D-002 option E is the honest floor, not a
   strawman.** Table in `docs/06-profiler.md`, reading in
   `docs/walkthroughs/NVB-96.md`. Items 1–3 (PCA, naming, clustering) are still
   open.

**Success:** ≤5 components explain ≥80%, and at least PC1 and PC2 are nameable.
This directly sets the parameter count for M3.

**Kill criteria (restated 2026-09-04, NVB-77 — the old bar could not fire).**
It was written as *"variance spread flat across 12+ components"* when D-003
assumed a ~16-axis vocabulary. The Kaggle set ships **11** scoreable axes, so
"12+ components" is arithmetically impossible: as stated, the experiment could
not fail. Restated on the same logic, rescaled to p = 11:

> **Kill: 8 or more of the 11 components are needed to reach 80% of the
> variance.**

Where 8 comes from: a perfectly flat (isotropic) spectrum over p axes needs
⌈0.8p⌉ components for 80% — 13 of 16 under the old assumption, **9 of 11** here.
The old bar sat one component below flat; so does this one. At 8+, PCA has
bought at most 3 dimensions out of 11 and D-003 option B is not paying for
itself: the taste space is effectively high-dimensional, small-N learning gets
much harder, and D-003/D-006 need rethinking (probably toward a stronger prior,
D-007 option C).

6–7 components is deliberately neither success nor kill — a real but unexciting
compression, which is an answer and not a verdict.

Reported alongside but **not** gating, because one threshold on a continuous
spectrum is a blunt instrument: **effective dimensionality**
n_eff = (Σλ)²/Σλ² (= p exactly when flat, = 1 when one component carries
everything), and every component against a **broken-stick and column-permutation
null** — "is this component more than noise" has an actual baseline and should be
answered with it rather than by eye.

---

## M2 — Catalog and logging (the boring, essential part)

> **Status: logging is live (NVB-80).** `scripts/checkin.py` +
> `src/taam/storage/db.py`. Items 1, 4 and 5 are done; the manual path (3) exists
> as typed entry, without OCR. The catalog clients (2) are not written, and are
> now the least urgent part of M2: NVB-78 measured catalog.beer at 10 Israeli
> beers with no descriptions, so for local beer there is nothing to fetch.

1. Schema per `docs/04-data-model.md`. SQLite.
2. catalog.beer client, cached permanently to local disk (CC BY 4.0 permits it —
   verified in NVB-78). Untappd client **on demand only**, holding nothing past
   its 24h cache window; its terms forbid a permanent store.
3. Manual-entry path (D-005 option C) — this is not optional garnish, and
   NVB-78 promoted it further: catalog.beer carries 10 Israeli beers with no
   descriptions, and beer.db carries none at all (DE-001). For local beer the
   label *is* the catalog.
4. Check-in flow: rating + questions + **context/mood tags**.
5. **Start logging beers immediately, before any model exists.**

The single most valuable thing in the whole roadmap is *starting to collect data
early*, including context you cannot yet use. There is no way to backfill it.

**Kill criteria:** none. This has to happen regardless of which modelling path wins.

---

> **NVB-115 (2026-12-31) cut a vertical slice through M3–M6:** the preference model
> with its population prior, M4's evaluation on 1,000 other drinkers, menu
> ranking, moods 1 and 3, and an MCP server with follow-ups. **M4's kill
> criterion did not fire on them. It is still open for Naveh**, who has logged
> nothing yet, and only he can close it.

## M3 — Preference model v1

1. Implement the decomposition: `α·community + w·profile + b`.
2. Bayesian linear regression on the reduced axes from M1.
3. Report posterior mean and uncertainty for every prediction.
4. Palate readout: the weight vector, in words.

**Kill criteria:** see M4. v1 is not allowed to be called working until M4 runs.

---

## M4 — Evaluation (the moment of truth)

Held-out error at N = 10, 20, 30, 50, against three baselines:

- global mean rating
- community score alone (`α`=1, `w`=0)
- style-average of your own past ratings ← **the one that usually wins**

**The number this project exists to find:** the N at which the personal model
overtakes the best baseline. Estimate: somewhere between 25 and 60 for beer.

**Kill criteria:** at N=60 the model still hasn't beaten the style-average
baseline. That is a real, publishable-to-yourself result: it would mean your
palate is well described by style preference alone, and the honest product is a
much simpler thing. Write it up in `DEAD-ENDS.md` and be pleased.

---

## M5 — Recommendation surfaces

1. Menu pick: "here are 6 options, rank them for me."
2. Shelf pick: photo → OCR → candidates → rank.
3. Explore: Thompson sampling over the catalog.
4. Recall: "what did I like that was like this?"

## M6 — Mood conditioning

Build in order: filters (mechanism 1) → objective/exploration swaps
(mechanism 3) → learned offsets (mechanism 2, only once there are ≥15 check-ins
in a given context).

**Kill criteria for mechanism 2:** per-mood offsets stay statistically
indistinguishable from zero at N=30 per context. Then mood is genuinely just
filters and objectives, which is a fine answer and much cheaper.

## M7 — Whisky

The real test of the architecture. If adding whisky requires touching anything in
`preference/` or `recommend/`, the abstraction was wrong.

**The interesting experiment:** does the beer-derived shared-axis weight vector
predict whisky ratings better than chance, before any whisky is logged?

## M8 — Wine, and anything else

Should be nearly free by then. If it isn't, M7 didn't actually succeed.

---

## Deliberately not on the roadmap

- Social features, friends, feeds. Untappd exists.
- Anything multi-user. This is an N-of-1 system by design.
- A mobile app before M4. Building UI before knowing the model works is the
  classic way to spend three months and learn nothing.
