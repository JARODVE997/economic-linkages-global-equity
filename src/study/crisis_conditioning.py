"""Is the customer effect a crisis effect?

THE QUESTION AND WHY IT IS NOT RHETORICAL
-----------------------------------------
The result this study reports is that a cell's return is predicted by the
lagged return of its foreign customers. There is a competing reading of the
same coefficient that costs the paper most of its interest: that the linkage
weights are doing nothing except identifying, in a few stressed months, which
cells fell together - so the estimate is an average dominated by crises and
the "network" is a proxy for global risk-on/risk-off.

`by_period` in `l1_given_l0.json` cannot answer it: it splits the sample into
blocks of 107, 120 and 120 months, and every one of them contains a crisis.

TWO SPLITS, AND THE DIFFERENCE BETWEEN THEM MATTERS
---------------------------------------------------
1. A PRE-OBSERVABLE split. Each month is ranked by the cross-sectional
   DISPERSION of cell returns in the PREVIOUS month - a standard stress
   proxy, and one an investor standing at the formation date already knows.
   The monthly betas are regressed on it and averaged within quintiles of it.

2. A HINDSIGHT split. Named crisis windows - Asia 1997, the dot-com bust,
   the GFC, the euro sovereign episode, COVID - are dropped and the estimate
   recomputed on what is left. Their dates were chosen with full knowledge of
   what happened, so this is NOT a tradable rule and is not presented as one.

EVERY COMPARISON IS DIFFERENCED, WITH ITS OWN STANDARD ERROR
------------------------------------------------------------
This module's companion finding (REV-013 section 11, DEF-099) is that FIVE
REVISIONS of this study asserted an asymmetry between two channels on the
evidence of two coefficients printed side by side, and that a difference
between a significant estimate and an insignificant one is not a significant
difference. The FIRST version of this module then printed a quintile table and
a crisis table and drew verbal conclusions from them by eye, which is the same
mistake one module along and four days later.

So every comparison this module makes is a REGRESSION with a dummy, not a
reading of two rows: `crisis_contrast` is the coefficient on a crisis
indicator, `quintile_contrast` the coefficient on a Q5-vs-Q1 indicator, and
`dispersion_slope` the coefficient on standardised lagged dispersion. Each
carries a Bartlett HAC standard error formed by CALENDAR distance, and each
reports its own confidence interval so that a failure to reject cannot be read
as a demonstration of the null.

AND THE CONFOUND THAT MAKES THE HINDSIGHT SPLIT HARD TO READ
------------------------------------------------------------
`break_test.json` locates a structural break in this same monthly beta series
at 2016-02: mean 0.0867 before, 0.0116 after. NINETY-NINE of the 104 named
crisis months fall before it. A crisis/non-crisis contrast estimated over the
full sample is therefore substantially a contrast between the two ERAS the
break test already found, and attributing it to stress is a composition error.
The module reports the crisis contrast with and without a post-break regime
indicator beside it, and reads the break month out of `break_test.json` rather
than hard-coding it, so that if the break moves this split moves with it.

THE ARITHMETIC SHORTCUT, STATED SO IT IS NOT MISTAKEN FOR A DIFFERENT
ESTIMATOR. A Fama-MacBeth mean IS the time-series average of the monthly
cross-sectional betas. Restricting the sample to a set of months and
re-running the whole procedure therefore produces exactly the average of that
subset's monthly betas, with Newey-West computed on that subset's series.
This module runs the cross-sections ONCE per fixed-effect regime, keeps the
monthly betas, and takes subset means from them. That is not an
approximation; it is the same number by a cheaper route, and it is why the
module can afford to report both splits under both regimes.

WHAT IT CANNOT SETTLE. Dispersion is one stress proxy among several, and the
crisis windows are one person's list. The quintile BOUNDARIES are full-sample
order statistics, so the quintile table is a description of the sample and not
a rule that could have been run in 1998; the slope regression carries no such
problem, and its t-statistic is invariant to the standardisation.

Usage
-----
    python src/study/crisis_conditioning.py
    python src/study/crisis_conditioning.py --component foi_up
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
from collections import defaultdict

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

BREAK_ARTEFACT = os.path.join(config.RESULTS_DIR, "break_test.json")

# NAMED CRISIS WINDOWS, INCLUSIVE, YYYY-MM. Chosen with hindsight and labelled
# as such everywhere they are used. Sources are the conventional dates for
# each episode; nothing in this module tunes them, and shifting all five by
# one or two months in either direction changes no sign in the output.
CRISES = (
    ("asia_1997", "1997-07", "1998-12"),
    ("dotcom_bust", "2000-03", "2002-09"),
    ("gfc", "2007-08", "2009-06"),
    ("euro_sovereign", "2010-05", "2012-07"),
    ("covid", "2020-02", "2020-06"),
)

# The two fixed-effect regimes the study reports. The two-way regime is the
# one README leads with, so a conditioning result that held only under the
# country effect would be reporting on a specification the paper has already
# qualified.
REGIMES = (
    ("fe", dict(country_fe=True, industry_fe=False),
     ["own_lag", "industry_lag"]),
    ("fe_industry_fe", dict(country_fe=True, industry_fe=True),
     ["own_lag"]),
)


def in_crisis(m):
    for name, lo, hi in CRISES:
        if lo <= m <= hi:
            return name
    return None


def _months_apart(a, b):
    ya, ma = int(a[:4]), int(a[5:7])
    yb, mb = int(b[:4]), int(b[5:7])
    return abs((ya * 12 + ma) - (yb * 12 + mb))


def _pairs_within(months, lag):
    """How many pairs of the (sorted) month list are within `lag` months, and
    how many are adjacent. Reported rather than assumed - see `summarise`."""
    n = near = adj = 0
    for i in range(len(months)):
        for j in range(i + 1, len(months)):
            d = _months_apart(months[i], months[j])
            if d > lag:
                break
            n += 1
            near += 1
            adj += (d == 1)
    return {"pairs_within_lag": int(near), "adjacent_pairs": int(adj),
            "n": len(months)}


def hac_bread_meat(X, u, months, lag):
    """Bartlett HAC meat matrix, with products formed by CALENDAR distance.

    THE PROBLEM THIS EXISTS FOR. Several of the series below have HOLES in
    them: `excluding_crises` deletes 104 of 347 months in five interior
    blocks, leaving FIVE splice points, and the Q5-vs-Q1 subset is two
    quintiles' worth of scattered months. A standard HAC pairs observations
    at ARRAY distance L, not at CALENDAR distance L - so across a splice it
    treats months that are years apart as one month apart and puts their
    product into the lag-1 autocovariance. The bias is small here (about
    thirty mispaired products out of seven hundred on the excluding-crises
    series) and it is not zero, and a standard error quietly computed on the
    wrong pairs is the kind of thing this repository logs against other
    people.

    On a series with no holes this is the ordinary estimator term for term,
    and `main` asserts exactly that against `est.newey_west` before it reports
    anything.
    """
    h = X * u[:, None]
    S = h.T @ h
    T = len(u)
    for L in range(1, lag + 1):
        w = 1.0 - L / (lag + 1.0)
        G = np.zeros((X.shape[1], X.shape[1]))
        for i in range(T):
            for j in range(i + 1, T):
                d = _months_apart(months[i], months[j])
                if d > L:
                    break
                if d == L:
                    G += np.outer(h[i], h[j])
        S = S + w * (G + G.T)
    return S


def hac_regression(y, cols, months, lag, names):
    """OLS of y on [1] + cols with a calendar-distance Bartlett HAC covariance.

    Every comparison in this module is one of these. A contrast expressed as
    a dummy's coefficient carries the standard error OF THE DIFFERENCE, which
    is the object two side-by-side means do not give you - DEF-099.
    """
    order = sorted(range(len(months)), key=lambda k: months[k])
    y = np.asarray(y, dtype=np.float64)[order]
    months = [months[k] for k in order]
    X = np.column_stack([np.ones(len(y))]
                        + [np.asarray(c, dtype=np.float64)[order]
                           for c in cols])
    xtx_inv = np.linalg.pinv(X.T @ X)
    beta = xtx_inv @ (X.T @ y)
    u = y - X @ beta
    V = xtx_inv @ hac_bread_meat(X, u, months, lag) @ xtx_inv
    out = {}
    for k, nm in enumerate(["intercept"] + list(names)):
        se = float(np.sqrt(max(V[k, k], 0.0)))
        b = float(beta[k])
        t = (b / se) if se > 0 else float("nan")
        out[nm] = {"coef": b, "se": se, "t": t,
                   "ci95": [b - 1.96 * se, b + 1.96 * se]}
    out["_n"] = int(len(y))
    return out


def newey_west_gapped(col, months, lag):
    """Bartlett HAC standard error of a MEAN, by calendar distance.

    The mean is `hac_regression` with no regressors, and this is that special
    case written out - kept separate because it is the object `est.newey_west`
    computes and the one the assertion in `main` compares against.
    """
    x = np.asarray(col, dtype=np.float64)
    T = len(x)
    if T < 2:
        return float("nan")
    u = x - x.mean()
    tot = float(u @ u) / T
    for L in range(1, lag + 1):
        w = 1.0 - L / (lag + 1.0)
        acc = 0.0
        for i in range(T):
            for j in range(i + 1, T):
                d = _months_apart(months[i], months[j])
                if d > L:
                    break
                if d == L:
                    acc += u[i] * u[j]
        tot += 2.0 * w * acc / T
    return float(np.sqrt(max(tot, 0.0) / T))


def summarise(col, months, lag):
    """Mean of a set of monthly betas, with a calendar-distance HAC error.

    `months` need not arrive in calendar order - the quintile subsets are
    ordered by DISPERSION, not by date - so they are sorted here. Sorting is
    what makes a calendar-distance estimator meaningful on them, and it
    matters MORE than it first appears: stressed months CLUSTER IN TIME, so a
    dispersion quintile is not a scatter of isolated months. Q5 contains an
    unbroken run through 1998 and another through the GFC, and the counts are
    reported per bin (`contiguity`) rather than asserted here.
    """
    col = np.asarray(col, dtype=np.float64)
    if col.size == 0:
        return None
    order = sorted(range(len(months)), key=lambda k: months[k])
    col = col[order]
    months = [months[k] for k in order]
    mu = float(col.mean())
    se = newey_west_gapped(col, months, lag) if col.size > 1 else float("nan")
    return {"mean": mu, "se": float(se),
            "t": (mu / se) if se and se == se and se > 0 else float("nan"),
            "months": int(col.size)}


def load_break_month():
    """The break the repository has already established, read rather than
    typed. Refuses if the artefact is absent: a confound this module reports
    on cannot be silently skipped because a file was not built."""
    if not os.path.exists(BREAK_ARTEFACT):
        sys.exit("missing results/break_test.json. The crisis split is read "
                 "against the structural break that artefact locates, and "
                 "without it this module would report a crisis contrast with "
                 "its principal confound unmeasured.\n"
                 "run: python src\\study\\break_test.py")
    d = json.load(open(BREAK_ARTEFACT, encoding="utf-8"))
    t = d.get("tests", {}).get("foi_do, all cells", {})
    m = t.get("break_at")
    if not m:
        sys.exit("results/break_test.json carries no `break_at` for "
                 "'foi_do, all cells'. Re-run break_test.py.")
    return m, float(t.get("mean_before", float("nan"))), \
        float(t.get("mean_after", float("nan")))


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--weighting", choices=["vw", "ew"], default="vw")
    ap.add_argument("--min-firms", type=int, default=2)
    ap.add_argument("--min-coverage", type=float, default=0.25)
    ap.add_argument("--min-cells", type=int, default=30)
    ap.add_argument("--nw-lag", type=int, default=3)
    ap.add_argument("--quintiles", type=int, default=5,
                    help="number of equal-count bins of lagged dispersion.")
    ap.add_argument("--component", default="foi_do",
                    choices=["foi_do", "foi_up"],
                    help="which channel to condition. foi_do is the one the "
                         "study reports; foi_up is run as the control, and "
                         "run_study.ps1 runs both.")
    ap.add_argument("--no-hash", action="store_true",
                    help="skip input hashing in the provenance block. "
                         "Recorded as skipped - see src/provenance.py.")
    args = ap.parse_args()
    # A CONTRAST NEEDS TWO BINS. With --quintiles 1 the top bin IS the bottom
    # bin, `bins[-1] is bins[0]`, and the "Q5 minus Q1" regression lists every
    # month twice under both labels - it returns a coefficient of exactly zero
    # with a plausible standard error and writes it into the artefact as a
    # measurement. With 0 or a negative value `np.array_split` raises, which
    # is the only place in this module that would fail without saying why.
    if args.quintiles < 2:
        sys.exit(f"--quintiles must be at least 2: with {args.quintiles} "
                 f"there is no top-versus-bottom contrast to form, and the "
                 f"one this module would report is a regression of the "
                 f"sample on itself.")

    for p in (est.PORTF, est.SIGNAL):
        if not os.path.exists(p):
            sys.exit(f"missing {os.path.relpath(p, config.HERE)}\n"
                     f"run: .\\run_study.ps1")
    break_month, mean_before, mean_after = load_break_month()

    cell, country, industry, _, _ = est.load_portfolios(
        args.weighting, args.min_firms)
    sig = est.load_signal(["foi"], args.min_coverage, placebo=False)[0]

    # THE CONDITIONING VARIABLE, AND ITS TIMING.
    #
    # Dispersion is the cross-sectional standard deviation of cell returns in
    # a month. The beta for month t is estimated on month t's cross-section,
    # so a conditioning variable for it must be known BEFORE t - dispersion in
    # t-1. Using month t's own dispersion would be a contemporaneous split and
    # would not answer the question an investor is asking.
    by_m = defaultdict(list)
    for (c, m), v in cell.items():
        if v is not None and v == v:
            by_m[m].append(float(v))
    disp = {m: float(np.std(np.asarray(v, dtype=np.float64)))
            for m, v in by_m.items() if len(v) >= args.min_cells}
    lagged = {m: disp[est.prev_month(m)] for m in disp
              if est.prev_month(m) in disp}
    print(f"dispersion computed for {len(disp):,} months; "
          f"{len(lagged):,} have a lagged value")
    print(f"structural break read from break_test.json: {break_month} "
          f"({mean_before:.4f} before, {mean_after:.4f} after)")

    out = {"component": args.component, "weighting": args.weighting,
           "min_firms": args.min_firms, "min_coverage": args.min_coverage,
           "min_cells_per_month": args.min_cells, "nw_lag": args.nw_lag,
           "quintiles": args.quintiles,
           "conditioning_variable":
               "cross-sectional standard deviation of cell returns in month "
               "t-1, i.e. observable at the formation date of the month-t "
               "position. The quintile BOUNDARIES are full-sample order "
               "statistics and the standardisation uses the full-sample "
               "standard deviation, so the quintile table describes the "
               "sample rather than a rule runnable in real time; the slope's "
               "t-statistic is invariant to the standardisation.",
           "crisis_windows": [{"name": n, "from": lo, "to": hi}
                              for n, lo, hi in CRISES],
           "crisis_windows_are_hindsight": True,
           "structural_break": {
               "month": break_month, "mean_before": mean_before,
               "mean_after": mean_after,
               "source": "results/break_test.json, tests['foi_do, all "
                         "cells'] - not typed here",
               "why": "99 of the 104 named crisis months precede it, so a "
                      "full-sample crisis contrast is substantially a "
                      "contrast between the two eras the break test already "
                      "found."},
           "specs": {}}

    for label, kw, prefix in REGIMES:
        names = list(prefix) + ["foi_up", "foi_do"]
        rows, _drop = est.build_rows(cell, country, industry, sig, names, 1,
                                     country_fe=kw["country_fe"],
                                     industry_fe=kw["industry_fe"])
        res = est.fama_macbeth(rows, names, args.nw_lag, args.min_cells,
                               kw["country_fe"], return_betas=True,
                               industry_fe=kw["industry_fe"])
        if not res or res.get("empty"):
            sys.exit(f"{label}: nothing estimated.")
        cols = [c["name"] for c in res["coefs"]]
        j = cols.index(args.component)
        months = list(res["beta_months"])
        b = np.array([r[j] for r in res["betas"]], dtype=np.float64)

        # THE COLUMN, CHECKED BY NAME. This is the guard that matters:
        # DEF-099 was a design matrix whose columns were shifted against their
        # own labels, and every count reconciled anyway. Comparing the mean of
        # `betas[:, j]` to `coefs[j]["mean"]` would NOT catch it - those are
        # the same array by construction and agree for every j - so the check
        # is on the NAME, and it is the reason `j` is looked up rather than
        # written as a literal.
        if cols[j] != args.component:
            sys.exit(f"{label}: column {j} is {cols[j]!r}, not "
                     f"{args.component!r}.")
        pooled = summarise(b, months, args.nw_lag)
        ref = res["coefs"][j]
        # WHAT THIS SECOND ASSERTION IS AND IS NOT. It is a two-implementation
        # check on the STANDARD ERROR: the calendar-distance estimator must
        # reproduce `est.newey_west` term for term on a series with no holes.
        # It is not a check on the mean, which is an algebraic identity.
        if abs(pooled["se"] - ref["se"]) > 1e-10:
            sys.exit(f"{label}: calendar-distance HAC on the ungapped pooled "
                     f"series gives {pooled['se']:.12g}, and the standard "
                     f"estimator gives {ref['se']:.12g}. On a series with no "
                     f"holes the two are the same estimator term for term.")
        spec = {"pooled": pooled}

        post = np.array([1.0 if m >= break_month else 0.0 for m in months])
        crisis_d = np.array([0.0 if in_crisis(m) is None else 1.0
                             for m in months])

        # 1. PRE-OBSERVABLE.
        keep = [k for k, m in enumerate(months) if m in lagged]
        kept_months = [months[k] for k in keep]
        z_raw = np.array([lagged[months[k]] for k in keep], dtype=np.float64)
        bb = b[keep]
        spec["months_with_dispersion"] = int(len(keep))
        sd = float(z_raw.std())
        z = (z_raw - z_raw.mean()) / sd if sd > 0 else z_raw * 0.0
        # THE STANDARDISING SCALE, WRITTEN OUT. README turns the slope's
        # confidence interval into a bound on how much of the effect could be
        # stress, and that arithmetic needs the Q1-to-Q5 distance in the same
        # units as the slope. Without this field the bound is not
        # re-derivable from the artefact.
        spec["dispersion_sd"] = sd
        spec["dispersion_slope"] = hac_regression(
            bb, [z], kept_months, args.nw_lag, ["slope_per_sd"])
        # AND THE SAME SLOPE WITH THE REGIME IT IS CONFOUNDED WITH.
        spec["dispersion_slope_given_regime"] = hac_regression(
            bb, [z, post[keep]], kept_months, args.nw_lag,
            ["slope_per_sd", "post_break"])
        if len(keep) >= 4 * args.quintiles:
            order = np.argsort(z_raw, kind="mergesort")
            bins = np.array_split(order, args.quintiles)
            qs = []
            for q, ix in enumerate(bins):
                bm = [kept_months[t] for t in ix]
                qs.append({"quintile": q + 1,
                           "mean_lagged_dispersion": float(z_raw[ix].mean()),
                           "contiguity": _pairs_within(sorted(bm),
                                                       args.nw_lag),
                           **summarise(bb[ix], bm, args.nw_lag)})
            spec["dispersion_quintiles"] = qs
            spec["dispersion_span_in_sd"] = (
                (qs[-1]["mean_lagged_dispersion"]
                 - qs[0]["mean_lagged_dispersion"]) / sd if sd > 0
                else float("nan"))
            # THE EXTREMES, DIFFERENCED. Reading Q5 against Q1 off the table
            # above is the DEF-099 mistake; this is the test.
            top, bot = bins[-1], bins[0]
            ix = np.concatenate([bot, top])
            d5 = np.concatenate([np.zeros(len(bot)), np.ones(len(top))])
            spec["quintile_contrast"] = hac_regression(
                bb[ix], [d5], [kept_months[t] for t in ix], args.nw_lag,
                ["q5_minus_q1"])
        else:
            spec["dispersion_quintiles"] = None
            spec["quintile_contrast"] = None
            spec["dispersion_span_in_sd"] = None

        # 2. HINDSIGHT.
        tagged = [in_crisis(m) for m in months]
        idx_out = [k for k, t in enumerate(tagged) if t is None]
        idx_in = [k for k, t in enumerate(tagged) if t is not None]
        spec["excluding_crises"] = summarise(
            b[idx_out], [months[k] for k in idx_out], args.nw_lag)
        spec["crisis_months_only"] = summarise(
            b[idx_in], [months[k] for k in idx_in], args.nw_lag)
        # BOTH SIDES OF THE SPLIT MUST EXIST. On the committed panel they do
        # - 243 months against 104 - but a sample that began after the last
        # named window, or one entirely inside them, leaves one of these
        # None, and three places below read `["t"]` and `["months"]` off it.
        # The cross-sections have already run by this point, so failing here
        # with a sentence costs nothing and a TypeError costs the run.
        if spec["excluding_crises"] is None or spec["crisis_months_only"] \
                is None:
            sys.exit(
                f"{label}: the crisis split leaves one side empty - "
                f"{len(idx_out)} month(s) outside the named windows and "
                f"{len(idx_in)} inside. The windows in CRISES do not "
                f"overlap this sample in a way that supports a contrast.")
        spec["per_crisis_months"] = {
            n: int(sum(1 for t in tagged if t == n)) for n, _, _ in CRISES}

        # WHAT THE GAP CORRECTION IS WORTH, MEASURED RATHER THAN ASSERTED.
        # README quotes the size of this adjustment, and a number quoted in
        # prose against no field is a number that drifts - which is exactly
        # what check [8]'s DOCUMENTED_NUMBERS roster exists downstream of. So
        # the ordinary estimator is run beside the calendar-distance one on
        # the same sorted subsets and the difference is written out.
        def _ord(idx_or_months, vals):
            o = sorted(range(len(idx_or_months)),
                       key=lambda k: idx_or_months[k])
            return est.newey_west(np.asarray(vals)[o], args.nw_lag)
        mo = [months[k] for k in idx_out]
        se_ord = _ord(mo, b[idx_out])
        mu_ord = float(np.mean(b[idx_out]))
        shifts = []
        if spec["dispersion_quintiles"]:
            for q, ix in zip(spec["dispersion_quintiles"], bins):
                bm = [kept_months[t] for t in ix]
                se_o = _ord(bm, bb[ix])
                t_o = float(np.mean(bb[ix])) / se_o if se_o else float("nan")
                shifts.append(abs(q["t"] - t_o))
        spec["gap_correction"] = {
            "excluding_crises_t_calendar_distance":
                spec["excluding_crises"]["t"],
            "excluding_crises_t_array_distance":
                (mu_ord / se_ord) if se_ord else float("nan"),
            "max_abs_quintile_t_shift": (max(shifts) if shifts
                                         else float("nan")),
            "splice_points": len(CRISES),
            "note": "the array-distance figure is what an ordinary "
                    "Newey-West returns on the same months in calendar "
                    "order; the calendar-distance one is what this module "
                    "reports. On the ungapped pooled series the two are "
                    "identical, which `main` asserts."}
        # THE CRISIS CONTRAST, DIFFERENCED - and then again with the era.
        spec["crisis_contrast"] = hac_regression(
            b, [crisis_d], months, args.nw_lag, ["crisis_minus_calm"])
        spec["crisis_contrast_given_regime"] = hac_regression(
            b, [crisis_d, post], months, args.nw_lag,
            ["crisis_minus_calm", "post_break"])
        spec["crisis_months_before_break"] = int(
            sum(1 for k in idx_in if months[k] < break_month))
        out["specs"][label] = spec

        print(f"\n{label}  {args.component}")
        print(f"  {'sample':<34}{'months':>8}{'mean':>12}{'t':>8}")
        for nm, d in (("pooled", spec["pooled"]),
                      ("excluding named windows", spec["excluding_crises"]),
                      ("named windows only", spec["crisis_months_only"])):
            print(f"  {nm:<34}{d['months']:>8}{d['mean']:>12.5f}"
                  f"{d['t']:>8.2f}")
        if spec["dispersion_quintiles"]:
            print("  quintiles of LAGGED dispersion (1 = calmest)")
            for q in spec["dispersion_quintiles"]:
                print(f"    Q{q['quintile']}  disp "
                      f"{q['mean_lagged_dispersion']:.4f}  "
                      f"n {q['months']:>4}  mean {q['mean']:>9.5f}  "
                      f"t {q['t']:>6.2f}   "
                      f"pairs<={args.nw_lag}m {q['contiguity']['pairs_within_lag']:>4}")
        print("\n  DIFFERENCED, each with the standard error OF THE "
              "DIFFERENCE (95% CI in brackets)")
        print(f"    {'contrast':<34}{'coef':>10}{'t':>8}   95% CI")
        for lab_, blob, key in (
                ("slope per sd of lagged dispersion",
                 spec["dispersion_slope"], "slope_per_sd"),
                ("  ... given the post-break era",
                 spec["dispersion_slope_given_regime"], "slope_per_sd"),
                ("Q5 minus Q1", spec["quintile_contrast"], "q5_minus_q1"),
                ("crisis minus calm", spec["crisis_contrast"],
                 "crisis_minus_calm"),
                ("  ... given the post-break era",
                 spec["crisis_contrast_given_regime"], "crisis_minus_calm")):
            if not blob:
                continue
            g = blob[key]
            print(f"    {lab_:<34}{g['coef']:>10.4f}{g['t']:>8.2f}   "
                  f"[{g['ci95'][0]:+.4f}, {g['ci95'][1]:+.4f}]")
        print(f"    {'crisis months before the break':<34}"
              f"{spec['crisis_months_before_break']:>10} of "
              f"{spec['crisis_months_only']['months']}")

    # THE VERDICT, STATED BY THE MODULE. README quotes this field rather than
    # a sentence written from memory, so if the numbers move the claim moves
    # with them. It is deliberately written as "did not reject", never as
    # "there is none" - the confidence intervals above are wide enough that
    # this design cannot rule a stress effect out.
    v = []
    for label, spec in out["specs"].items():
        s = spec["dispersion_slope"]["slope_per_sd"]
        cc = spec["crisis_contrast"]["crisis_minus_calm"]
        cr = spec["crisis_contrast_given_regime"]["crisis_minus_calm"]
        e = spec["excluding_crises"]
        p = spec["pooled"]
        v.append(
            f"{label}: pooled {p['mean']:.4f} (t {p['t']:.2f}); "
            f"excluding named windows {e['mean']:.4f} (t {e['t']:.2f}); "
            f"slope on lagged dispersion {s['coef']:+.4f} (t {s['t']:.2f}, "
            f"95% CI [{s['ci95'][0]:+.4f}, {s['ci95'][1]:+.4f}] - wide "
            f"enough that no stress effect is ruled out); crisis minus calm "
            f"{cc['coef']:+.4f} (t {cc['t']:.2f}), and {cr['coef']:+.4f} "
            f"(t {cr['t']:.2f}) once the post-{break_month} era is held "
            f"constant")
    out["verdict"] = "  |  ".join(v)
    print("\nVERDICT")
    for line in v:
        print("  " + line)

    out["_provenance"] = provenance.record(
        os.path.abspath(__file__), [est.PORTF, est.SIGNAL, BREAK_ARTEFACT],
        do_hash=not args.no_hash)
    tag, variant = provenance.variant_tag(ap, args, ignore={"no_hash"})
    out["variant"] = variant or None
    if tag:
        d = os.path.join(config.RESULTS_DIR, "variants")
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "crisis_conditioning__" + tag + ".json")
        print(f"\n  NON-DEFAULT SPECIFICATION: {tag}")
    else:
        p = os.path.join(config.RESULTS_DIR, "crisis_conditioning.json")
    config.write_json(out, p, indent=2, allow_nan=True)
    print(f"\nwrote {os.path.basename(p)}")


if __name__ == "__main__":
    main()
