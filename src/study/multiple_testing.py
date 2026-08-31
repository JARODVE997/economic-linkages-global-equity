"""How many tests were run before the reported one was reported?

This study estimates one coefficient it defends - `foi_do`, the downstream
input-output channel, at a one-month horizon, under the country x month fixed
effect - and reports it with a t-statistic of about 5.3. It also estimates
several hundred other coefficients: five specifications, three horizons, four
subsamples, a five-point coverage grid, three placebos. Every one of those was
a chance for something to clear 1.96. A t of 5.3 that was selected out of six
hundred is not the same evidence as a t of 5.3 that was the only test run, and
until this module existed the README gave a reader no way to tell which it
was.

WHAT IS PRIMARY, SAID OUT LOUD
------------------------------
The primary test is `foi_do`, horizon 1, full sample 1996-2024, coverage screen
0.25, under the country x month fixed effect - `results/variants/
l1_given_l0__country_fe=True.json`, the specification README.md headlines.

It was NOT preregistered. Nothing in this repository was: the fixed effect
became the headline in OBS-016, after the country-lag control it replaced was
found to be the weak one, which is a specification chosen partly in response to
what the data said. Designating it primary now does not undo that, and this
module does not pretend otherwise. What it can do is show the whole family the
choice was made from, and report what the headline p-value becomes when the
family is charged for.

THE FAMILY, AT FIVE NESTED DEFINITIONS
--------------------------------------
There is no single right family, so five are reported and the reader can pick:

  F1  the primary test alone                                        (1 test)
  F2  the headline row of every specification: horizon 1, full
      sample, both network channels
  F3  F2 plus every decade and every horizon actually estimated
  F4  F3 plus the coverage-screen grid
  F5  F4 plus the placebo channels and the L0 control coefficients -
      every t-statistic any committed run produced

F5 is the widest defensible family and the most conservative. F2 is the
narrowest that is not just the answer. The placebo channels are separated out
rather than folded in because a placebo's job is to FAIL: a significant one
would have refuted the study, not been reported as its finding, so it is not a
test the headline could have been selected from. Excluding them makes the
correction more lenient, which is why both views are printed.

WHY BONFERRONI-TYPE CORRECTIONS ARE THE WRONG ANSWER HERE, AND WHAT ELSE
------------------------------------------------------------------------
Holm-Bonferroni assumes nothing about dependence, and these tests are about as
dependent as tests get: the five specifications differ by one control or one
screen and share almost every observation, the decades partition the same
months, the coverage grid is the same signal at five thresholds. Charging 600
independent shots for what is closer to a dozen is a correction so conservative
it stops being informative.

So a bootstrap reality check is run alongside it: Romano-Wolf (2005) stepdown,
with a stationary block bootstrap over MONTHS applied jointly to every
hypothesis at once, so the resampling carries the cross-hypothesis dependence
instead of assuming it away. It controls the same family-wise error rate Holm
does, and on strongly dependent families it is much less conservative. It is
run on the largest family whose members share one month set - full sample,
horizon 1, every specification and every coverage - because a stepdown needs
the hypotheses resampled together and month sets that differ cannot be.

Benjamini-Hochberg is reported too, controlling a different thing (the false
discovery rate, not the family-wise error rate), because for a family of
sensitivities "how many of my significant results are wrong" is often the
question actually being asked.

BOTH ADJUSTED AND RAW ARE REPORTED, EVERYWHERE
----------------------------------------------
Every table carries the raw p-value beside the adjusted one. A correction that
is only ever seen after it has been applied cannot be argued with.

WHAT NO FAMILY HERE CONTAINS, AND THIS IS THE REAL LIMIT
--------------------------------------------------------
Every family below is a family of TESTS THAT WERE COMPUTED. The larger
degrees of freedom in this study were never tests at all, so no correction on
this page charges for them:

  * the unit of observation - country x industry cells, rather than firms,
    industries, or countries;
  * value weighting, a two-firm minimum, and a 0.25 weight-coverage screen as
    the defaults the grid is centred on;
  * total requirements rather than direct requirements as the linkage;
  * the 2025 ICIO edition, and 1996 as the start of the sample;
  * the choice to report `foi` decomposed up and down rather than as one
    number.

Each of those was settled once, by argument recorded in APPENDIX_process.md,
and each could have gone another way. A Holm correction over 364 t-statistics
says nothing about them. The honest summary is that this module bounds ONE
kind of selection - the visible, countable kind - and that the other kind is
bounded only by the process log and the reader's judgement of it.

AND THE TWO CORRECTIONS BRACKET RATHER THAN AGREE
-------------------------------------------------
Romano-Wolf is the tighter procedure but runs on the narrower family: it needs
one shared month set, which excludes the decades and the two- and three-month
horizons - and those are exactly the marginal cells. Holm runs on everything
and is far too conservative. So the pair brackets: RW is the favourable end,
Holm over F5 the punitive end, and a result that clears both has cleared the
bracket rather than one convenient point in it.

Usage
-----
    python src/study/multiple_testing.py
    python src/study/multiple_testing.py --rw-draws 5000
"""

from __future__ import annotations

import argparse
import importlib.util
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import config                                    # noqa: E402
import provenance                                # noqa: E402


def _load(name):
    spec = importlib.util.spec_from_file_location(
        name, os.path.join(HERE, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


est = _load("estimate_l1_given_l0")
# ONE LIST OF SPECIFICATIONS, NOT TWO. `nw_lag_sweep` already enumerates the
# five committed specifications and already checks that list against what is
# on disk. A second copy here would be a second thing to keep in step, and
# this repository's own history says the second copy is the one that goes
# stale.
sweep = _load("nw_lag_sweep")
SPECS = sweep.SPECS

DECADES = sweep.DECADES
HORIZONS = (1, 2, 3)
DEFAULT_COV = 0.25
COV_GRID = (0.0, 0.10, 0.25, 0.50, 0.75)
PLACEBOS = ("perm", "capw", "flat")
NETWORK = ("foi_up", "foi_do")
CONTROLS = ("intercept", "own_lag", "country_lag", "industry_lag")

PRIMARY = {"spec": "fe", "horizon": 1, "subsample": "1996-2024",
           "coverage": DEFAULT_COV, "coef": "foi_do", "model": "main"}


def two_sided_p(t):
    """P(|Z| >= |t|) for a standard normal. `math.erfc` is exact for this.

    The normal and not Student-t: the Fama-MacBeth standard error is a
    Newey-West HAC estimate whose own sampling distribution is asymptotic, so
    a t-distribution's finite-sample correction would be false precision on
    top of it. With 347 months the two differ in the fourth decimal. The
    repository's 1.96 rule is the normal's, and this keeps the p-values
    consistent with the verdicts stated everywhere else.
    """
    if t != t:
        return float("nan")
    return float(math.erfc(abs(float(t)) / math.sqrt(2.0)))


def holm(ps):
    """Holm-Bonferroni step-down adjusted p-values, in the input order.

    Adjusted p for the j-th smallest raw p is max over i <= j of
    (m - i + 1) * p_(i), capped at 1 - the running maximum is what makes it
    monotone, and leaving it out is the classic way to produce an "adjusted"
    p-value smaller than one that was already more significant.
    """
    ps = list(ps)
    out = [float("nan")] * len(ps)
    # NaN p-values are not members. A coefficient whose standard error came
    # back non-finite was not a test that could have been reported, and
    # counting it would make every other member's correction harsher for a
    # test nobody could read.
    order = sorted((i for i in range(len(ps)) if ps[i] == ps[i]),
                   key=lambda i: ps[i])
    m = len(order)
    run = 0.0
    for j, i in enumerate(order):
        run = max(run, (m - j) * ps[i])
        out[i] = min(1.0, run)
    return out


def benjamini_hochberg(ps):
    """BH step-up adjusted p-values (q-values), in the input order."""
    ps = list(ps)
    m = len(ps)
    order = sorted((i for i in range(m) if ps[i] == ps[i]),
                   key=lambda i: ps[i], reverse=True)
    out = [float("nan")] * m
    run = 1.0
    for j, i in enumerate(order):
        rank = len(order) - j
        run = min(run, len(order) * ps[i] / rank)
        out[i] = min(1.0, run)
    return out


def nw_se_columns(M, lag):
    """Newey-West standard error of the mean, for every COLUMN of M at once.

    The same Bartlett formula as `estimate_l1_given_l0.newey_west`, applied
    across columns so a bootstrap draw costs one pass rather than one pass per
    hypothesis. `cross_checks` in tests/verify_estimators.py checks the
    single-column version against statsmodels; `main` below checks THIS
    against the single-column version on the real data before using it.
    """
    M = np.asarray(M, dtype=np.float64)
    n = M.shape[0]
    e = M - M.mean(axis=0, keepdims=True)
    s = (e * e).sum(axis=0) / n
    for L in range(1, min(lag, n - 1) + 1):
        w = 1.0 - L / (lag + 1.0)
        s += 2.0 * w * (e[L:] * e[:-L]).sum(axis=0) / n
    return np.sqrt(np.maximum(s, 0.0) / n)


def block_indices(T, rng, mean_block):
    """Stationary-bootstrap month indices - one draw, shared by every column.

    SHARED IS THE POINT. Resampling each hypothesis independently would
    destroy exactly the cross-hypothesis dependence this bootstrap exists to
    carry, and would give a max-t null far too wide.
    """
    out = np.empty(T, dtype=np.int64)
    p = 1.0 / mean_block
    j = int(rng.integers(T))
    for i in range(T):
        out[i] = j
        j = int(rng.integers(T)) if rng.random() < p else (j + 1) % T
    return out


def romano_wolf(M, lag, draws, rng, mean_block):
    """Stepdown max-t adjusted p-values for the columns of M.

    M is months x hypotheses of monthly Fama-MacBeth coefficients, all on the
    SAME month set. Null: each column has mean zero.

    Each draw resamples month indices once and applies them to every column,
    then studentises against the column's own bootstrap standard error and
    recentres on its sample mean - so the draw is a sample from a world where
    the null holds and the dependence is the data's.

    The stepdown: hypotheses are ordered by |t| descending; the most extreme
    is compared against the maximum over ALL of them, the second against the
    maximum over all but the first, and so on. Adjusted p-values are forced
    monotone in that order, which is what makes the procedure control the
    family-wise error rate rather than merely look like it does.
    """
    M = np.asarray(M, dtype=np.float64)
    T, H = M.shape
    mu = M.mean(axis=0)
    se = nw_se_columns(M, lag)
    t = np.divide(mu, se, out=np.full(H, np.nan), where=se > 0)
    boot = np.empty((draws, H))
    for d in range(draws):
        idx = block_indices(T, rng, mean_block)
        S = M[idx]
        m = S.mean(axis=0)
        s = nw_se_columns(S, lag)
        boot[d] = np.abs(np.divide(m - mu, s, out=np.full(H, np.nan),
                                   where=s > 0))
    # NaN |t| LAST, not first. `abs` before `nan_to_num` matters: taking the
    # absolute value of a -inf sentinel turns it into +inf and puts the
    # unreadable hypotheses at the HEAD of the stepdown, where they would set
    # the running maximum for everything after them.
    order = list(np.argsort(-np.nan_to_num(np.abs(t), nan=-np.inf)))
    adj = np.full(H, np.nan)
    remaining = list(order)
    run = 0.0
    for h in order:
        col = boot[:, remaining]
        mx = np.nanmax(col, axis=1)
        p = (float((mx >= abs(t[h])).sum()) + 1.0) / (draws + 1.0)
        run = max(run, p)
        adj[h] = min(1.0, run)
        remaining.remove(h)
    return {"t": t, "se": se, "mean": mu, "adjusted": adj,
            "raw": np.array([two_sided_p(x) for x in t]),
            "draws": draws}


def names_for(spec):
    return sweep.names_for(spec)


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--weighting", choices=["vw", "ew"], default="vw")
    ap.add_argument("--min-firms", type=int, default=2)
    ap.add_argument("--min-cells", type=int, default=30)
    ap.add_argument("--nw-lag", type=int, default=3)
    ap.add_argument("--rw-draws", type=int, default=2000,
                    help="stationary-bootstrap draws for the Romano-Wolf "
                         "stepdown.")
    ap.add_argument("--block", type=float, default=6.0,
                    help="mean block length in months for the Romano-Wolf "
                         "bootstrap. Matches break_test.py's default, and for "
                         "the same reason: the monthly coefficient series is "
                         "resampled in blocks so that whatever dependence it "
                         "has survives the resampling.")
    ap.add_argument("--seed", type=int, default=20260827)
    ap.add_argument("--no-hash", action="store_true",
                    help="skip input hashing in the provenance block. "
                         "Recorded as skipped - see src/provenance.py.")
    args = ap.parse_args()

    if args.block <= 1:
        sys.exit(f"--block {args.block} is a mean block of one observation, "
                 f"which is an i.i.d. bootstrap. Every figure this module "
                 f"reports comes from a blocked resample, so an i.i.d. one "
                 f"would not be comparable to any of them. Use --block > 1.")

    for p in (est.PORTF, est.SIGNAL):
        if not os.path.exists(p):
            sys.exit(f"missing {os.path.relpath(p, config.HERE)}\n"
                     f"run: .\\run_study.ps1")

    port_cache, sig_cache = {}, {}

    def portfolios(max_stale):
        if max_stale not in port_cache:
            port_cache[max_stale] = est.load_portfolios(
                args.weighting, args.min_firms, max_stale)
        return port_cache[max_stale]

    def signal(components, placebo, cov):
        key = (tuple(components), placebo, cov)
        if key not in sig_cache:
            sig_cache[key] = est.load_signal(list(components), cov,
                                             placebo=placebo)[0]
        return sig_cache[key]

    tests = []

    def add(spec, model, horizon, cov, sub, cols, B, idx):
        for j, nm in enumerate(cols):
            col = B[idx, j]
            mu = float(col.mean())
            se = est.newey_west(col, args.nw_lag)
            t = (mu / se) if se and se == se else float("nan")
            kind = ("network" if nm in NETWORK else
                    "control" if nm in CONTROLS else
                    "placebo" if any(nm.startswith(p + "_")
                                     for p in PLACEBOS) else
                    "other_channel")
            tests.append({"spec": spec, "model": model, "horizon": horizon,
                          "coverage": cov, "subsample": sub, "coef": nm,
                          "kind": kind, "n_months": len(idx),
                          "mean": mu, "se": float(se), "t": float(t),
                          "p_raw": two_sided_p(t)})

    def estimate(spec, cov, horizon, names, model="main"):
        cell, country, industry, _, _ = portfolios(spec["max_stale"])
        sig = signal(spec["components"], spec["placebo"], cov)
        rows, _ = est.build_rows(cell, country, industry, sig, names,
                                 horizon, spec["country_fe"],
                                 industry_fe=spec.get("industry_fe", False))
        r = est.fama_macbeth(rows, names, args.nw_lag, args.min_cells,
                             spec["country_fe"], return_betas=True,
                             industry_fe=spec.get("industry_fe", False))
        if r.get("empty"):
            return None
        cols = names if spec["country_fe"] else ["intercept"] + names
        return (cols, np.array(r["betas"], dtype=np.float64),
                list(r["beta_months"]))

    # THE GRID THAT WAS ACTUALLY COMPUTED, not a rectangle over every
    # dimension. `estimate_l1_given_l0.py` runs decades at horizon 1 and the
    # default coverage only, horizons 2 and 3 on the full sample only, and the
    # coverage grid on the full sample at horizon 1 only. Enumerating a full
    # cross product here would charge the study for hundreds of tests nobody
    # ran, which overstates the correction as surely as omitting them
    # understates it.
    full_h1 = {}                       # (spec, cov) -> column vectors, for RW
    for spec in SPECS:
        names = names_for(spec)
        lab = spec["label"]
        got = estimate(spec, DEFAULT_COV, 1, names)
        if got is None:
            sys.exit(f"specification {lab} produced no estimate at all.")
        cols, B, months = got
        idx_all = list(range(len(months)))
        add(lab, "main", 1, DEFAULT_COV, "1996-2024", cols, B, idx_all)
        full_h1[(lab, DEFAULT_COV)] = (cols, B, months)
        for sublab, lo, hi in DECADES:
            idx = [i for i, m in enumerate(months) if lo <= int(m[:4]) <= hi]
            if len(idx) >= 3:
                add(lab, "main", 1, DEFAULT_COV, sublab, cols, B, idx)
        for h in HORIZONS:
            if h == 1:
                continue
            g = estimate(spec, DEFAULT_COV, h, names)
            if g:
                c2, B2, m2 = g
                add(lab, "main", h, DEFAULT_COV, "1996-2024", c2, B2,
                    list(range(len(m2))))
        for cov in COV_GRID:
            if cov == DEFAULT_COV:
                continue
            g = estimate(spec, cov, 1, names)
            if g:
                c2, B2, m2 = g
                add(lab, "main", 1, cov, "1996-2024", c2, B2,
                    list(range(len(m2))))
                full_h1[(lab, cov)] = (c2, B2, m2)
        if spec["placebo"]:
            for pre in PLACEBOS:
                pn = names + [f"{pre}_foi_{d}" for d in ("up", "do")]
                g = estimate(spec, DEFAULT_COV, 1, pn, model=f"placebo:{pre}")
                if g:
                    c2, B2, m2 = g
                    add(lab, f"placebo:{pre}", 1, DEFAULT_COV,
                        "1996-2024", c2, B2, list(range(len(m2))))

    # THE VECTORISED HAC IS CHECKED AGAINST THE ONE THE STUDY PUBLISHES WITH,
    # on the real data, before any bootstrap uses it.
    chk_cols, chk_B, _ = full_h1[(PRIMARY["spec"], DEFAULT_COV)]
    ref = np.array([est.newey_west(chk_B[:, j], args.nw_lag)
                    for j in range(chk_B.shape[1])])
    got = nw_se_columns(chk_B, args.nw_lag)
    rel = float(np.max(np.abs(got - ref) / np.maximum(np.abs(ref), 1e-300)))
    if not (rel < 1e-12):
        sys.exit(f"nw_se_columns disagrees with estimate_l1_given_l0."
                 f"newey_west by {rel:g} relative; the Romano-Wolf null would "
                 f"be studentised by a different standard error than the "
                 f"study reports.")

    prim = [i for i, x in enumerate(tests)
            if all(x[k] == PRIMARY[k] for k in PRIMARY)]
    if len(prim) != 1:
        sys.exit(f"the primary test matched {len(prim)} rows of the family, "
                 f"not exactly one. PRIMARY names "
                 f"{PRIMARY}; the family is built by the loop above and the "
                 f"two have gone out of step.")
    prim = prim[0]

    def fam(pred):
        return [i for i, x in enumerate(tests) if pred(x)]

    families = [
        ("F1 primary test alone",
         lambda x: all(x[k] == PRIMARY[k] for k in PRIMARY)),
        ("F2 headline row, every specification",
         lambda x: (x["kind"] == "network" and x["model"] == "main"
                    and x["horizon"] == 1 and x["coverage"] == DEFAULT_COV
                    and x["subsample"] == "1996-2024")),
        ("F3 + every decade and horizon estimated",
         lambda x: (x["kind"] == "network" and x["model"] == "main"
                    and x["coverage"] == DEFAULT_COV)),
        ("F4 + the coverage-screen grid",
         lambda x: x["kind"] == "network" and x["model"] == "main"),
        ("F5 + placebo channels and L0 controls",
         lambda x: True),
    ]

    out = {"primary": dict(PRIMARY), "nw_lag": args.nw_lag,
           "n_tests_total": len(tests),
           "preregistered": False,
           "not_in_any_family":
               ["the cell as the unit of observation", "value weighting",
                "the two-firm minimum", "the 0.25 weight-coverage default",
                "total rather than direct requirements",
                "the 2025 ICIO edition", "1996 as the start of the sample",
                "reporting foi decomposed up and down rather than as one "
                "number"],
           "not_in_any_family_note":
               "every family below is a family of tests that were COMPUTED. "
               "The choices listed here were settled once, by argument "
               "recorded in APPENDIX_process.md, and were never tests - so no "
               "correction here charges for them. This module bounds the "
               "visible, countable kind of selection only.",
           "preregistration_note":
               "no hypothesis in this repository was preregistered. The "
               "fixed-effect specification became the headline in OBS-016, "
               "after the country-lag control it replaced was found to be the "
               "weak one - a specification chosen partly in response to the "
               "data. The families below show what that choice was made from.",
           "families": {}, "tests": tests}

    print(f"{len(tests)} t-statistics recorded across "
          f"{len({(x['spec'], x['model']) for x in tests})} estimated models")
    print(f"\nPRIMARY  {PRIMARY['coef']}, horizon {PRIMARY['horizon']}, "
          f"{PRIMARY['subsample']}, coverage {PRIMARY['coverage']}, "
          f"specification '{PRIMARY['spec']}'")
    pt = tests[prim]
    print(f"         mean {pt['mean']:+.6f}  se {pt['se']:.6f}  "
          f"t {pt['t']:.3f}  raw p {pt['p_raw']:.3g}")
    print("\n  family                                     m    "
          "Holm p    BH q   n sig raw  n sig Holm")
    for label, pred in families:
        members = fam(pred)
        ps = [tests[i]["p_raw"] for i in members]
        hp, bq = holm(ps), benjamini_hochberg(ps)
        j = members.index(prim)
        rec = {"m": len(members),
               "primary_p_raw": tests[prim]["p_raw"],
               "primary_p_holm": hp[j], "primary_q_bh": bq[j],
               "n_significant_raw": int(sum(p <= 0.05 for p in ps
                                            if p == p)),
               "n_significant_holm": int(sum(p <= 0.05 for p in hp
                                             if p == p)),
               "n_significant_bh": int(sum(q <= 0.05 for q in bq if q == q)),
               "members": [{"spec": tests[i]["spec"],
                            "model": tests[i]["model"],
                            "horizon": tests[i]["horizon"],
                            "coverage": tests[i]["coverage"],
                            "subsample": tests[i]["subsample"],
                            "coef": tests[i]["coef"], "t": tests[i]["t"],
                            "p_raw": tests[i]["p_raw"],
                            "p_holm": hp[k], "q_bh": bq[k]}
                           for k, i in enumerate(members)]}
        out["families"][label] = rec
        print(f"  {label:<40}{len(members):>4}  {hp[j]:>9.3g} "
              f"{bq[j]:>9.3g}   {rec['n_significant_raw']:>8} "
              f"{rec['n_significant_holm']:>11}")

    # ROMANO-WOLF, on the largest family sharing ONE month set.
    #
    # THE MONTH SET IS THE PRIMARY'S, not whichever key sorted first. The
    # stale-price screen and the coverage screen both drop cell-months, and a
    # month that loses its last cell disappears from that specification's
    # series - so the five specifications do NOT all run over the same 347
    # months. A stepdown resamples month INDICES jointly, which is only
    # meaningful when the columns are indexed by the same months; anchoring on
    # the primary and skipping the rest is the honest version, and the number
    # skipped is reported rather than quietly absorbed.
    keys, cols_rw = [], []
    ref_months = full_h1[(PRIMARY["spec"], DEFAULT_COV)][2]
    skipped = []
    for (lab, cov), (cols, B, months) in sorted(full_h1.items()):
        if months != ref_months:
            skipped.append({"spec": lab, "coverage": cov,
                            "n_months": len(months)})
            continue
        for j, nm in enumerate(cols):
            if nm in NETWORK:
                keys.append({"spec": lab, "coverage": cov, "coef": nm,
                             "horizon": 1, "subsample": "1996-2024"})
                cols_rw.append(B[:, j])
    M = np.column_stack(cols_rw)
    rng = np.random.default_rng(args.seed)
    print(f"\nROMANO-WOLF stepdown   {M.shape[1]} hypotheses, "
          f"{M.shape[0]} months, {args.rw_draws} block-bootstrap draws")
    rw = romano_wolf(M, args.nw_lag, args.rw_draws, rng, args.block)
    rows_rw = []
    for i, k in enumerate(keys):
        rows_rw.append({**k, "mean": float(rw["mean"][i]),
                        "t": float(rw["t"][i]),
                        "p_raw": float(rw["raw"][i]),
                        "p_romano_wolf": float(rw["adjusted"][i])})
    rows_rw.sort(key=lambda r: -abs(r["t"]))
    print(f"  {'specification':<24}{'cov':>6}{'coef':>9}{'t':>8}"
          f"{'raw p':>11}{'RW p':>9}")
    for r in rows_rw[:14]:
        print(f"  {r['spec']:<24}{r['coverage']:>6.2f}{r['coef']:>9}"
              f"{r['t']:>8.2f}{r['p_raw']:>11.3g}{r['p_romano_wolf']:>9.3g}")
    if len(rows_rw) > 14:
        print(f"  ... {len(rows_rw) - 14} more, all in the artefact")
    pr = [r for r in rows_rw
          if r["spec"] == PRIMARY["spec"] and r["coef"] == PRIMARY["coef"]
          and r["coverage"] == DEFAULT_COV]

    # THE ADJUSTED P HAS A FLOOR AND IT IS REPORTED. With B draws the
    # smallest attainable value is 1/(B+1); a stepdown p equal to it means
    # "no draw reached the observed statistic", not "0.0005". Reporting the
    # floor beside the value is the difference between a bound and a
    # measurement.
    floor = 1.0 / (args.rw_draws + 1.0)
    at_floor = [r["spec"] + "/" + r["coef"] + f"@{r['coverage']:.2f}"
                for r in rows_rw
                if abs(r["p_romano_wolf"] - floor) < 1e-12]
    out["romano_wolf"] = {
        "n_hypotheses": int(M.shape[1]), "n_months": int(M.shape[0]),
        "draws": args.rw_draws, "block": args.block, "seed": args.seed,
        "resolution": floor,
        "at_resolution_floor": at_floor,
        "floor_note": "an adjusted p equal to `resolution` is a BOUND: no "
                      "bootstrap draw reached the observed statistic, so the "
                      "true value is at most 1/(draws+1) and this procedure "
                      "cannot say how much smaller",
        "family": "full sample, horizon 1, every specification x every "
                  "coverage, both network channels - the largest family whose "
                  "members share one month set",
        "primary": pr[0] if pr else None,
        "n_significant_raw": int(sum(r["p_raw"] <= 0.05 for r in rows_rw)),
        "n_significant_rw": int(sum(r["p_romano_wolf"] <= 0.05
                                    for r in rows_rw)),
        "rows": rows_rw,
        "skipped_different_month_set": skipped,
        "reference_months": len(ref_months),
        "nw_se_columns_max_rel_diff": rel}
    if pr:
        bound = " (the resolution floor - a bound, not a measurement)" \
            if abs(pr[0]["p_romano_wolf"] - floor) < 1e-12 else ""
        print(f"\n  primary under Romano-Wolf: raw p {pr[0]['p_raw']:.3g}, "
              f"adjusted p {pr[0]['p_romano_wolf']:.3g}{bound}")
    print(f"  significant at 5%: {out['romano_wolf']['n_significant_raw']} raw"
          f", {out['romano_wolf']['n_significant_rw']} after adjustment")
    if skipped:
        print(f"  {len(skipped)} specification-coverage pair(s) left OUT of "
              f"the stepdown for running over a different month set than the "
              f"primary's {len(ref_months)}:")
        for sk in skipped:
            print(f"    {sk['spec']:<24} coverage {sk['coverage']:.2f}  "
                  f"{sk['n_months']} months")

    out["_provenance"] = provenance.record(
        os.path.abspath(__file__), [est.PORTF, est.SIGNAL],
        do_hash=not args.no_hash)
    path, variant, tag = provenance.result_path("multiple_testing", ap, args)
    out["variant"] = variant
    if tag:
        print(f"\n  NON-DEFAULT SPECIFICATION: {tag}")
        print("  -> results/variants/, so the default result is not replaced.")
    config.write_json(out, path, indent=2, allow_nan=True)
    print(f"\nwrote {os.path.relpath(path, config.RESULTS_DIR)}")


if __name__ == "__main__":
    main()
