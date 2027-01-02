"""Controls for the M1 profile-space harness.

M1 is allowed to say "the taste space is high-dimensional, go rethink D-003 and
D-006" (ROADMAP.md M1). Same standard as the M0 harness, and for the same
reason: an instrument that can only return good news is not an experiment.

    python tests/test_m1_harness.py        # or: pytest tests/

Positive control:  descriptors built from 2 latent factors. The harness MUST
                   report a low component count and MUST NOT fire the kill.
Isotropic control: independent axes, no structure at all. The harness MUST fire
                   the kill criterion, at exactly the flat-spectrum count.
Baseline control:  the reference points the verdict is defined against — flat,
                   broken-stick, and the permutation null — must actually sit
                   where the restated criterion assumes they do. The verdict
                   inherits its meaning from them, so an error here silently
                   moves the bar.

The third one is the one that matters most here. NVB-77 restated the kill
criterion arithmetically (8 of 11, one below the flat-spectrum 9), and a
restated bar that nobody checked is just a different way to be wrong.
"""

from __future__ import annotations

import importlib.util
import pathlib
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]

REPS = 30  # ponytail: 30 not 200, so the controls stay fast. Both controls sit
           # several components clear of their bar, nowhere near resample noise.


def _load_m1():
    spec = importlib.util.spec_from_file_location(
        "m1", ROOT / "scripts" / "m1_profile_space.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run(m1, latent):
    df = m1.make_synthetic(latent=latent, seed=1)
    x = m1.standardise(df)
    evr = m1.spectrum(x)
    _, sims = m1.bootstrap_spectra(x, k=4, reps=REPS)
    return evr, m1.verdict(evr, sims)


def test_positive_control():
    """Two latent factors -> the harness must see a low-dimensional space."""
    m1 = _load_m1()
    evr, rc = _run(m1, latent=2)
    assert rc == 0, "kill criterion fired on data with known 2-factor structure"
    assert m1.n_for(evr) <= 3, m1.n_for(evr)
    assert m1.effective_dim(evr) < 4, m1.effective_dim(evr)


def test_isotropic_control():
    """No structure at all -> the harness must refuse to endorse a compression."""
    m1 = _load_m1()
    evr, rc = _run(m1, latent=0)
    assert rc == 1, "kill criterion did NOT fire on uncorrelated axes"
    # Exactly the flat-spectrum count, which is where the restated bar was
    # derived from. If this drifts, the bar means something else.
    assert m1.n_for(evr) == int(np.ceil(m1.TARGET * len(m1.AXES))), m1.n_for(evr)


def test_baselines_sit_where_the_verdict_assumes():
    """The references the verdict is defined against, checked rather than trusted."""
    m1 = _load_m1()
    p = len(m1.AXES)
    flat = np.full(p, 1.0 / p)

    assert abs(m1.broken_stick(p).sum() - 1.0) < 1e-9
    assert m1.broken_stick(p)[0] > m1.broken_stick(p)[-1], "stick must decrease"
    assert abs(m1.effective_dim(flat) - p) < 1e-9, "flat spectrum must give n_eff = p"
    assert m1.n_for(flat) == int(np.ceil(m1.TARGET * p)) == 9

    # The permutation null must land ON the flat reference, not near it: that is
    # the claim "shuffling the columns destroys all the structure".
    x = m1.standardise(m1.make_synthetic(latent=2, seed=1))
    null = m1.permutation_null(x, reps=REPS)
    assert int(np.median([m1.n_for(n) for n in null])) == 9

    # ...and the kill bar must sit one component below flat, as restated.
    assert m1.KILL_COMPONENTS == 8

    # subspace_share: 1.0 inside the span, 0.0 orthogonal to it.
    basis = np.eye(p)[:4]
    assert abs(m1.subspace_share(np.eye(p)[0], basis) - 1.0) < 1e-9
    assert abs(m1.subspace_share(np.eye(p)[9], basis)) < 1e-9


if __name__ == "__main__":
    failures = 0
    for name, fn in [("positive", test_positive_control),
                     ("isotropic", test_isotropic_control),
                     ("baselines", test_baselines_sit_where_the_verdict_assumes)]:
        try:
            fn()
            print(f"\n{name} control: PASS")
        except AssertionError as exc:
            failures += 1
            print(f"\n{name} control: FAIL — {exc}")
    sys.exit(1 if failures else 0)
