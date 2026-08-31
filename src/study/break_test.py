"""Is the death of the customer channel a BREAK or a DECLINE?

`foi_do` is 0.109 (t 4.98) in 1996-2004, 0.066 (t 3.09) in 2005-2014 and 0.020
(t 1.26) in 2015-2024, under the country x month fixed effect this module
estimates. OBS-018 ruled dilution out as the explanation for the post-2014
death - the same cells stop predicting - and left two candidates: the channel
was arbitraged away as global data got cheaper, or something about the
post-2014 regime broke the mapping between a cell's customers and its return.
(It did NOT rule dilution out everywhere: 2005-2014's core estimate sits at the
99th percentile of its own random band, above the 95th this module's companion
prints as its decision rule. The middle decade was never the question.)

Those two predict different SHAPES. Arbitrage is a process that grinds a
premium down as more capital learns it; it predicts a decline. A regime change
predicts a level shift at a date. Three decade averages cannot tell them apart
- any monotone series looks like both - so this works on the month-by-month
Fama-MacBeth coefficient series, which has 347 observations rather than 3.

What is tested
--------------
1. A single unknown break in the MEAN of the monthly coefficient series, by
   sup-Wald over every candidate date with 15% trimming at each end.
2. Whether a break fits better than a LINEAR TREND on the same series. This is
   the actual question. A break test run alone will happily report a
   significant break in a series that is simply trending, because a step is a
   crude approximation to a slope, so a significant sup-Wald is necessary and
   nowhere near sufficient.

How the null is built, and why not from a table
------------------------------------------------
The sup-Wald statistic does not have a standard chi-square distribution -
the break date is estimated, so the maximum is taken over many correlated
tests. Andrews (1993) gives asymptotic critical values. This module does not
use them: it bootstraps the null instead, with a stationary block bootstrap
that preserves whatever autocorrelation the series has, because a critical
value quoted from memory is a number nobody in this repository can check.

THE NULL IS IMPOSED. Earlier revisions resampled the raw series, whose blocks
straddle the very break being tested, so the reference distribution came from
a process that contained a break - too wide, and the p-value too large.
`break_pvalue` now resamples the residuals of the fitted break model, which
have no step in them by construction, exactly as `shape_pvalue` has always
resampled the residuals of the fitted trend. Both p-values are reported. See
`break_pvalue`.

AND THE SERIES TURNS OUT NOT TO BE AUTOCORRELATED. Every earlier revision of
this docstring justified the block bootstrap by asserting that "the monthly
coefficient series is autocorrelated enough that the i.i.d. version would be
wrong anyway". `size_power_check` now measures it, and the first-order
autocorrelation of the no-break residuals is about -0.04 - indistinguishable
from zero at 347 observations. The assertion was never checked and is false.
The block bootstrap stays, because it is valid whether or not there is
dependence and because a mean block of six costs nothing here, but it is now
insurance against dependence rather than a correction for measured dependence,
and `ar1_rho` in the artefact is the measurement. REV-013.

And the whole procedure's SIZE is measured rather than assumed:
`size_power_check` runs the test several hundred times on data whose answer is
known - AR(1) with the real residuals' persistence and no break, i.i.d. with
no break, and AR(1) plus a step of the observed size - and reports how often
each null rejects. A 5% test that rejects 5% of the time on no-break data is
the claim; this is the measurement of it.

The controls
------------
A test that finds a break in anything is not a test. Two null series are run
through the identical procedure:

  * the SHUFFLED coefficient series - same values, no time order, so any break
    it finds is the procedure inventing one;
  * the `foi_up` series, which this study has concluded is noise.

Usage
-----
    python src/study/break_test.py
    python src/study/break_test.py --draws 4000 --trim 0.15
"""

from __future__ import annotations

import argparse
import importlib.util
import math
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
dil = _load("dilution_test")

NAMES = ["own_lag", "industry_lag", "foi_up", "foi_do"]


def monthly_series(rows_by_month, names, min_cells, nw_lag):
    """One Fama-MacBeth coefficient vector per month.

    Calls the estimator's own `fama_macbeth` on a SINGLE month at a time
    rather than reimplementing the cross-sectional regression. Over one month
    its reported `mean` IS that month's coefficient, and its standard error is
    meaningless and unused. This costs 347 function calls and buys the
    guarantee that the series being tested here and the coefficient reported
    in the README came out of the same code - a second implementation that
    agrees today is DEF-078 waiting to happen.
    """
    months, series = [], defaultdict(list)
    for m in sorted(rows_by_month):
        r = est.fama_macbeth(rows_by_month[m], names, nw_lag, min_cells,
                             country_fe=True)
        if not r or r.get("empty"):
            continue
        g = {c["name"]: c["mean"] for c in r["coefs"]}
        months.append(m)
        for k in names:
            series[k].append(g[k])
    return months, {k: np.array(v) for k, v in series.items()}


def sup_wald(b, trim):
    """(stat, index, all_stats) for a single break in the mean of `b`.

    Welch rather than pooled: the two segments have different lengths and
    there is no reason to assume equal variance across a regime change, which
    is the thing being tested.
    """
    T = len(b)
    lo, hi = int(np.floor(trim * T)), int(np.ceil((1 - trim) * T))
    stats = np.full(T, np.nan)
    for k in range(max(lo, 2), min(hi, T - 2)):
        a, c = b[:k], b[k:]
        va, vc = a.var(ddof=1) / len(a), c.var(ddof=1) / len(c)
        d = va + vc
        if d > 0:
            stats[k] = (a.mean() - c.mean()) ** 2 / d
    if np.all(np.isnan(stats)):
        return float("nan"), None, stats
    k = int(np.nanargmax(stats))
    return float(stats[k]), k, stats


def block_bootstrap(b, rng, mean_block):
    """Stationary bootstrap (Politis-Romano): geometric block lengths.

    Resampling months independently would destroy the autocorrelation in the
    coefficient series and give a null that is too tight, which would make a
    break look significant when it is not.
    """
    T = len(b)
    out = np.empty(T)
    i = 0
    p = 1.0 / mean_block
    j = rng.integers(T)
    while i < T:
        out[i] = b[j]
        i += 1
        j = rng.integers(T) if rng.random() < p else (j + 1) % T
    return out


def break_residuals(b, k):
    """`b` with the fitted single-break mean removed - a series with no break.

    Two segment means, subtracted from their own segments. This is the
    unrestricted fit that `sup_wald` chose `k` to maximise, so whatever step
    is in `b` is gone from the result by construction.
    """
    e = np.asarray(b, dtype=np.float64).copy()
    e[:k] -= e[:k].mean()
    e[k:] -= e[k:].mean()
    return e


def break_pvalue(b, trim, draws, rng, mean_block, sw=None):
    """sup-Wald p-value against a null in which there is NO break.

    THE FIRST VERSION RESAMPLED `b` ITSELF, WHICH IS NOT THE NULL. A
    stationary block bootstrap draws contiguous runs out of the series it is
    given and glues them together. Given `foi_do`, whose pre-2016 mean is
    about three times its post-2016 mean, every draw is a shuffle of blocks
    that came from two different regimes - so the "null" distribution was
    generated by a process that CONTAINS the break being tested for. Blocks
    from opposite sides of 2016 differ in level, the glued series has steps in
    it, and sup-Wald fires on those steps. The reference distribution was
    therefore too wide, and the p-value too large: the old procedure was
    CONSERVATIVE, not anti-conservative, and the direction is worth stating
    because a conservative error is the kind that gets left in.

    Demeaning `b` first does not fix it. sup-Wald is location-invariant - the
    numerator is a difference of two means and the denominator is a sum of two
    variances, so adding a constant to every observation changes neither -
    which means block-bootstrapping `b - b.mean()` gives exactly the same
    distribution of the statistic as block-bootstrapping `b`. The step is in
    the residuals of the CONSTANT model too. The only fit that removes it is
    the break fit.

    So the null is imposed the way `shape_pvalue`, forty lines below, has
    always imposed its own: fit the model the null asserts, resample ITS
    residuals with the same block bootstrap, and run the whole procedure -
    date search included - on the result. That the break test did not do this
    while its own companion did is REV-013's sharpest finding: the correct
    pattern was already in the file.

    Both p-values are reported. `p` is the imposed null and is the one this
    study quotes; `p_unimposed` is what the previous version computed, kept so
    the change is visible and the older figure traceable rather than
    disappeared. `size_power_check` below measures what each of them actually
    does under a DGP whose answer is known.
    """
    sw = sw or sup_wald
    stat, k, _ = sw(b, trim)
    if k is None:
        return {"stat": stat, "index": None, "p": float("nan"), "draws": 0}
    e = break_residuals(b, k)
    imposed, unimposed = [], []
    for _ in range(draws):
        s, _, _ = sw(block_bootstrap(e, rng, mean_block), trim)
        if s == s:
            imposed.append(s)
        s, _, _ = sw(block_bootstrap(b, rng, mean_block), trim)
        if s == s:
            unimposed.append(s)

    # (1 + #{null >= stat}) / (1 + draws). Without the add-one a bootstrap
    # p-value can print an exact 0.000, which asserts a certainty 2,000 draws
    # cannot support, and is anti-conservative by 1/(draws+1) everywhere else.
    # DEF-088.
    def _p(null):
        null = np.asarray(null, dtype=np.float64)
        if not len(null):
            return float("nan"), None
        return ((float((null >= stat).sum()) + 1.0) / (len(null) + 1.0),
                float(np.percentile(null, 95)))

    p_i, q_i = _p(imposed)
    p_u, q_u = _p(unimposed)
    return {"stat": stat, "index": k, "draws": int(len(imposed)),
            "null": "no-break residuals, resampled in blocks",
            "p": p_i, "null_p95": q_i,
            "p_unimposed": p_u, "null_p95_unimposed": q_u,
            "draws_unimposed": int(len(unimposed))}


def sup_wald_prefix(b, trim):
    """`sup_wald`, computed from prefix sums instead of 243 slices.

    Identical formula - Welch, ddof=1, same trimming, same candidate range -
    evaluated in three numpy passes rather than a Python loop. It exists only
    so that `size_power_check` below can afford several hundred thousand
    evaluations; nothing this study publishes is computed with it.

    IT IS NOT TRUSTED. `size_power_check` refuses to run unless this function
    reproduces `sup_wald`'s statistic to 1e-9 relative AND its break index
    exactly, on the real series and on twenty-five simulated ones. A faster
    second implementation that quietly disagreed would corrupt the very
    calibration numbers that are supposed to police the first one, which is
    the failure mode this repository has recorded under three separate defect
    numbers. REV-013.
    """
    b = np.asarray(b, dtype=np.float64)
    T = len(b)
    stats = np.full(T, np.nan)
    lo, hi = int(np.floor(trim * T)), int(np.ceil((1 - trim) * T))
    k0, k1 = max(lo, 2), min(hi, T - 2)
    if k1 <= k0:
        return float("nan"), None, stats
    S = np.concatenate(([0.0], np.cumsum(b)))
    Q = np.concatenate(([0.0], np.cumsum(b * b)))
    ki = np.arange(k0, k1)
    na = ki.astype(np.float64)
    nc = float(T) - na
    sa, sc = S[ki], S[T] - S[ki]
    qa, qc = Q[ki], Q[T] - Q[ki]
    va = (qa - sa * sa / na) / (na - 1.0)
    vc = (qc - sc * sc / nc) / (nc - 1.0)
    d = va / na + vc / nc
    with np.errstate(divide="ignore", invalid="ignore"):
        st = np.where(d > 0, (sa / na - sc / nc) ** 2 / d, np.nan)
    stats[ki] = st
    if np.all(np.isnan(stats)):
        return float("nan"), None, stats
    k = int(np.nanargmax(stats))
    return float(stats[k]), k, stats


def _ar1_fit(e):
    """(rho, sigma) of an AR(1) fitted to `e` by least squares."""
    e = np.asarray(e, dtype=np.float64)
    x, y = e[:-1], e[1:]
    den = float(x @ x)
    rho = float(x @ y) / den if den > 0 else 0.0
    r = y - rho * x
    return rho, float(np.sqrt(float(r @ r) / max(len(r) - 1, 1)))


def _ar1_draw(T, rho, sigma, rng, burn=200):
    """One AR(1) path of length T, started from its stationary distribution."""
    n = T + burn
    z = rng.normal(0.0, sigma, size=n)
    y = np.empty(n)
    y[0] = z[0] / math.sqrt(max(1.0 - rho * rho, 1e-12))
    for t in range(1, n):
        y[t] = rho * y[t - 1] + z[t]
    return y[burn:]


def size_power_check(b, k_obs, trim, reps, draws, rng, mean_block):
    """What the two nulls actually DO, under data whose truth is known.

    A p-value is a claim about a long run that nobody ever runs. This runs it.
    Three data-generating processes, each with a known answer:

      * AR(1) with the persistence and scale of the real series' own no-break
        residuals, and NO break. A 5%-level test should reject 5% of the time.
        This is the calibration claim, and it covers the whole procedure -
        block bootstrap, 15% trimming, add-one correction - not just the null.
      * i.i.d. Gaussian, same scale, no break. The block bootstrap is there to
        handle persistence; on data with none it should not over-correct.
      * AR(1) plus a step of the SIZE AND DATE observed in the real series.
        Here a test should reject often, and the two nulls part company:
        under the alternative the unimposed null resamples blocks that
        straddle the break, widens, and loses power. This case measures how
        much.

    Under the first two DGPs the two nulls should agree closely - there is no
    break for the unimposed resampling to pick up - so agreement there is a
    check on this function, and the gap in the third case is the finding.

    Monte Carlo error is not ignorable and is reported: a rejection rate near
    5% estimated from `reps` replications carries a standard error of about
    sqrt(0.05 * 0.95 / reps), which is 1.1 points at 400 replications. Rates
    are printed with that band beside them so nobody reads 6.2% as evidence of
    anything.
    """
    b = np.asarray(b, dtype=np.float64)
    T = len(b)
    e = break_residuals(b, k_obs)
    rho, sigma = _ar1_fit(e)
    # THE RAW SERIES' AUTOCORRELATION TOO, because the two bootstraps resample
    # different things: the imposed null resamples `e`, the unimposed one
    # resamples `b`. A step in the mean induces positive autocorrelation in
    # `b` that is not dependence at all, and the gap between these two numbers
    # is that artefact, measured.
    rho_raw, _sigma_raw = _ar1_fit(b - float(np.mean(b)))
    step = float(b[k_obs:].mean() - b[:k_obs].mean())

    # THE FAST SUP-WALD IS CHECKED BEFORE IT IS USED, not after.
    probes = [b] + [_ar1_draw(T, rho, sigma, rng) for _ in range(25)]
    worst, n_probe = 0.0, 0
    for y in probes:
        s1, k1, _ = sup_wald(y, trim)
        s2, k2, _ = sup_wald_prefix(y, trim)
        if k1 != k2:
            sys.exit(f"sup_wald_prefix picked break index {k2} where sup_wald "
                     f"picked {k1}; the fast path is not the same test.")
        worst = max(worst, abs(s1 - s2) / max(abs(s1), 1e-300))
        n_probe += 1
    if not (worst < 1e-9):
        sys.exit(f"sup_wald_prefix disagrees with sup_wald by {worst:g} "
                 f"relative over {n_probe} series; the calibration would be "
                 f"measuring a different statistic than the study reports.")

    out = {"reps": reps, "draws": draws, "ar1_rho": rho, "ar1_sigma": sigma,
           "ar1_rho_raw_series": rho_raw,
           "observed_step": step, "break_index": k_obs, "n_months": T,
           "fast_sup_wald_max_rel_diff": worst,
           "fast_sup_wald_series_checked": n_probe,
           "mc_se_at_5pct": float(math.sqrt(0.05 * 0.95 / max(reps, 1))),
           "cases": {}}
    for name, r, st in (("ar1_no_break", rho, 0.0),
                        ("iid_no_break", 0.0, 0.0),
                        ("ar1_with_observed_break", rho, step)):
        pi, pu = [], []
        for _ in range(reps):
            y = _ar1_draw(T, r, sigma, rng)
            if st:
                y[k_obs:] += st
            res = break_pvalue(y, trim, draws, rng, mean_block,
                               sw=sup_wald_prefix)
            if res["p"] == res["p"]:
                pi.append(res["p"])
            if res.get("p_unimposed") == res.get("p_unimposed"):
                pu.append(res["p_unimposed"])
        rec = {"rho": r, "step": st, "n": len(pi)}
        for lab, arr in (("imposed", pi), ("unimposed", pu)):
            a = np.asarray(arr, dtype=np.float64)
            rec[lab] = {
                "reject_05": float((a <= 0.05).mean()) if len(a) else float("nan"),
                "reject_10": float((a <= 0.10).mean()) if len(a) else float("nan"),
                "median_p": float(np.median(a)) if len(a) else float("nan"),
                # THE WHOLE NULL DISTRIBUTION OF THE P-VALUE, not two points
                # on it. A rejection rate at 5% says whether the test is
                # calibrated AT 5%; the p-values themselves let a reader
                # size-correct any observed p, which is what `size_adjusted`
                # below does for the one this module reports.
                "null_p_values": [float(v) for v in a]}
        out["cases"][name] = rec
        print(f"  {name:<26} imposed {rec['imposed']['reject_05']:6.1%} "
              f"/ {rec['imposed']['reject_10']:6.1%}    "
              f"unimposed {rec['unimposed']['reject_05']:6.1%} "
              f"/ {rec['unimposed']['reject_10']:6.1%}   "
              f"(reject at 5% / 10%, n={rec['n']})")

    # THE OBSERVED P-VALUE, SIZE-CORRECTED. The imposed null rejects a little
    # more often than it claims - `ar1_no_break` above is the measurement - so
    # a nominal p read off it is optimistic. This converts it: the fraction of
    # no-break replications whose p came out at least as small as the observed
    # one IS a p-value, and it is calibrated by construction because the
    # replications were generated under a null that is true. Its resolution is
    # 1/(reps+1), so it cannot report anything below about 1/401 = 0.0025 and
    # is reported with that floor stated rather than implied.
    #
    # AND IT IS RECOMPUTED AT THE REPLICATIONS' OWN DRAW COUNT. The null
    # distribution above is a distribution of p-values computed from `draws`
    # bootstrap draws each; a p-value computed from --draws (2000) has a finer
    # grid and a different distribution, so comparing the two would be
    # comparing a statistic against the null of a different statistic. The
    # headline p in `tests` stays at --draws; this one is its size-check
    # counterpart and is labelled as such.
    obs = break_pvalue(b, trim, draws, rng, mean_block, sw=sup_wald_prefix)
    adj = {"p_imposed_at_size_check_draws": obs["p"],
           "p_unimposed_at_size_check_draws": obs["p_unimposed"],
           "draws_used": draws,
           "reference_dgp": "ar1_no_break",
           "resolution": 1.0 / (reps + 1.0)}
    for lab, key in (("imposed", "p"), ("unimposed", "p_unimposed")):
        null = np.asarray(out["cases"]["ar1_no_break"][lab]["null_p_values"],
                          dtype=np.float64)
        o = obs[key]
        adj[f"size_adjusted_p_{lab}"] = (
            (float((null <= o).sum()) + 1.0) / (len(null) + 1.0)
            if len(null) and o == o else float("nan"))
    out["size_adjusted"] = adj
    print(f"  size-corrected against ar1_no_break (both at {draws} draws): "
          f"imposed {adj['p_imposed_at_size_check_draws']:.3f} -> "
          f"{adj['size_adjusted_p_imposed']:.3f}, "
          f"unimposed {adj['p_unimposed_at_size_check_draws']:.3f} -> "
          f"{adj['size_adjusted_p_unimposed']:.3f} "
          f"(resolution {adj['resolution']:.4f})")
    return out


def fits(b, k):
    """BIC for constant, linear trend and single break at `k`.

    Same series, same likelihood, three mean functions - so the comparison is
    between SHAPES and not between models of different data.

    THE BREAK MODEL IS CHARGED THREE PARAMETERS, NOT TWO. `k` was chosen by
    `sup_wald` to minimise the break model's residual sum over 243 candidate
    dates. It is a fitted parameter and the first version of this function did
    not count it, which made the comparison the module's own docstring calls
    "the actual question" a rigged one. Simulating from a PURE LINEAR TREND
    with this series' own fitted slope and residual scale, the uncharged
    version chose `break` **75% of the time** and `trend` 5%. Charging the
    date takes that to 9% and 42%. See DEF-083.

    Even charged, BIC alone cannot settle this - the penalty is a constant
    where the cost of searching 243 dates is not. `shape_pvalue` below is the
    test; this function is its statistic.
    """
    T = len(b)
    t = np.arange(T, dtype=float)
    out = {}
    for name, X, kp in (("constant", np.ones((T, 1)), 1),
                        ("trend", np.column_stack([np.ones(T), t / T]), 2),
                        ("break", np.column_stack([np.ones(T),
                                                   (t >= k).astype(float)]), 3)):
        beta, *_ = np.linalg.lstsq(X, b, rcond=None)
        resid = b - X @ beta
        rss = float(resid @ resid)
        out[name] = {"rss": rss, "k": kp,
                     "bic": float(T * np.log(rss / T) + kp * np.log(T))}
    # A SERIES WITH NO VARIANCE HAS NO SHAPE. On a constant input all three
    # residual sums are floating-point noise around 1e-28, and `min` then
    # returns whichever model's rounding error happened to be smallest - a
    # confident answer read off the last bits of a mantissa. Refuse instead.
    # It cannot arise for a real coefficient series, which is exactly why it
    # would never have been noticed if the comparison were ever pointed at
    # something degenerate.
    tss = float(((b - b.mean()) ** 2).sum())
    if not np.isfinite(tss) or tss <= 1e-24 * max(1.0, float(b.mean() ** 2)):
        out["best"] = "degenerate"
        out["why"] = ("the series has no variance to explain, so the three "
                      "mean functions fit it equally and the comparison is "
                      "undefined")
        return out
    out["best"] = min(("constant", "trend", "break"),
                      key=lambda n: out[n]["bic"])
    return out


def shape_pvalue(b, trim, draws, rng, mean_block):
    """Does a BREAK beat a TREND by more than a trend alone would produce?

    The question the study needs answered is not "is there a break" - a step
    approximates a slope, so sup-Wald fires on any trending series - but
    "does a break fit BETTER THAN A TREND, by more than chance". BIC cannot
    answer that on its own, because its penalty does not know that the break
    date was chosen by searching.

    So: fit the trend, resample its residuals with the same stationary block
    bootstrap used for the break test, regenerate a series that IS a pure
    trend by construction, and run the WHOLE procedure - date search included
    - on it. The p-value is the fraction of those trend-only series whose
    BIC advantage for `break` over `trend` is at least as large as the
    observed one. Nothing in it depends on the penalty being calibrated,
    because the same penalty is applied on both sides.
    """
    T = len(b)
    t = np.arange(T, dtype=float)
    X = np.column_stack([np.ones(T), t / T])
    beta, *_ = np.linalg.lstsq(X, b, rcond=None)
    resid = b - X @ beta
    _, k0, _ = sup_wald(b, trim)
    if k0 is None:
        return {"p": float("nan"), "draws": 0}
    f0 = fits(b, k0)
    obs = f0["trend"]["bic"] - f0["break"]["bic"]      # >0 favours break
    ge = n = 0
    for _ in range(draws):
        y = X @ beta + block_bootstrap(resid, rng, mean_block)
        _, k, _ = sup_wald(y, trim)
        if k is None:
            continue
        f = fits(y, k)
        n += 1
        if (f["trend"]["bic"] - f["break"]["bic"]) >= obs:
            ge += 1
    return {"observed_bic_gain": float(obs), "draws": int(n),
            "p": ((ge + 1.0) / (n + 1.0)) if n else float("nan")}


def run(tag, months, b, args, rng, res):
    r = break_pvalue(b, args.trim, args.draws, rng, args.block)
    k = r["index"]
    r["break_after"] = months[k - 1] if k else None
    r["break_at"] = months[k] if k else None
    if k:
        r["mean_before"] = float(b[:k].mean())
        r["mean_after"] = float(b[k:].mean())
        r["fit"] = fits(b, k)
        r["shape"] = shape_pvalue(b, args.trim, args.draws, rng, args.block)
    res[tag] = r
    if k is None:
        print(f"  {tag:<26}  no admissible break point")
        return
    print(f"  {tag:<26}  supW {r['stat']:>7.2f}  p {r['p']:>6.3f}  "
          f"(unimposed null {r['p_unimposed']:.3f})  "
          f"break at {r['break_at']}  "
          f"{r['mean_before']:+.4f} -> {r['mean_after']:+.4f}  "
          f"best fit: {r['fit']['best']}  "
          f"break-beats-trend p {r['shape']['p']:.3f}")


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--weighting", choices=["vw", "ew"], default="vw")
    ap.add_argument("--min-firms", type=int, default=2)
    ap.add_argument("--min-coverage", type=float, default=0.25)
    ap.add_argument("--min-cells", type=int, default=30)
    # DOES NOT AFFECT THE SERIES. It is handed to `fama_macbeth` for each
    # single-month fit, whose standard error this module never reads; only the
    # `mean` is taken. Kept so the call is identical to the estimator's, which
    # is the point of calling it at all, and documented so nobody reasons
    # about the bootstrap from it. REV-012.
    ap.add_argument("--nw-lag", type=int, default=3,
                    help="passed to the per-month fit for call-compatibility "
                         "with the estimator; the one-month standard error is "
                         "unused, so this does not affect the series, the "
                         "bootstrap, or any published number.")
    ap.add_argument("--core-months", type=int, default=36)
    ap.add_argument("--trim", type=float, default=0.15,
                    help="fraction of the sample excluded at each end. A break "
                         "in the first or last few months is estimated from "
                         "almost no data and dominates an untrimmed maximum.")
    ap.add_argument("--draws", type=int, default=2000)
    ap.add_argument("--block", type=float, default=6.0,
                    help="mean block length, months, for the stationary "
                         "bootstrap. Must be greater than 1. Two earlier "
                         "justifications for this flag were both wrong and "
                         "are recorded rather than deleted: it does NOT have "
                         "to exceed --nw-lag, which does not touch the series "
                         "at all (REV-012), and the series is NOT measurably "
                         "autocorrelated - the fitted AR(1) coefficient is "
                         "about -0.04 (REV-013).")
    ap.add_argument("--size-reps", type=int, default=400,
                    help="replications for the size and power check. 0 skips "
                         "it. The Monte Carlo standard error on a 5%% "
                         "rejection rate is sqrt(.05*.95/reps), about 1.1 "
                         "points at 400, and is reported with the rates.")
    ap.add_argument("--size-draws", type=int, default=300,
                    help="bootstrap draws INSIDE each size-check replication. "
                         "Smaller than --draws on purpose: the quantity being "
                         "estimated is a rejection RATE over replications, "
                         "and replications buy more precision per second than "
                         "draws do.")
    ap.add_argument("--seed", type=int, default=20260824)
    ap.add_argument("--no-hash", action="store_true")
    args = ap.parse_args()

    # A MEAN BLOCK OF 1 IS AN I.I.D. BOOTSTRAP, and the docstring at the top
    # of this file argues at length that an i.i.d. bootstrap would be the
    # wrong null here. `--block 1` was accepted without a word.
    #
    # THE FIRST VERSION OF THIS GUARD REFUSED `--block <= --nw-lag`, quoting
    # the flag's own help - "must exceed the Newey-West lag the coefficients
    # are summarised with". That sentence is false for this module.
    # `monthly_series` calls `fama_macbeth` one month at a time and its own
    # docstring says a one-month standard error "is meaningless and unused";
    # `--nw-lag` therefore has no effect whatever on the series being
    # resampled, and the guard refused legitimate configurations for a reason
    # that does not apply. Writing the check is what exposed the claim.
    # REV-012.
    if args.block <= 1:
        sys.exit(f"--block {args.block} is a mean block of one observation, "
                 f"which is an i.i.d. bootstrap.\n"
                 f"  Every published figure in this module comes from a "
                 f"blocked resample, so an i.i.d. one would not be\n"
                 f"  comparable to any of them. Use --block > 1. (The old "
                 f"wording here said the series IS autocorrelated\n"
                 f"  enough for an i.i.d. bootstrap to be wrong; "
                 f"size_power_check measures the first-order\n"
                 f"  autocorrelation at about -0.04, so that reason was "
                 f"false. REV-013.)")

    for p in (est.PORTF, est.SIGNAL):
        if not os.path.exists(p):
            sys.exit(f"missing {os.path.relpath(p, config.HERE)}\n"
                     f"run: .\\run_study.ps1")

    cell, country, industry, _, _ = est.load_portfolios(
        args.weighting, args.min_firms)
    sig = est.load_signal(["foi"], args.min_coverage, placebo=False)[0]
    rows, _ = est.build_rows(cell, country, industry, sig, NAMES,
                             country_fe=True, keyed=True)
    early = [k for k in rows if 1996 <= int(k[1][:4]) <= 2004]
    core = dil.core_set(early, args.core_months)

    by_all, by_core = defaultdict(list), defaultdict(list)
    for (c, m), r in rows.items():
        by_all[m].append(r)
        if c in core:
            by_core[m].append(r)

    print(f"core set: {len(core):,} cells")
    months, sa = monthly_series(by_all, NAMES, args.min_cells, args.nw_lag)
    mc, sc = monthly_series(by_core, NAMES, args.min_cells, args.nw_lag)
    print(f"monthly coefficients: {len(months)} months "
          f"({months[0]} to {months[-1]}), core {len(mc)} months")

    rng = np.random.default_rng(args.seed)
    res = {"trim": args.trim, "draws": args.draws, "block": args.block,
           "seed": args.seed, "months": len(months),
           "first": months[0], "last": months[-1],
           "core_cells": len(core), "tests": {}}
    print(f"\nSINGLE BREAK IN THE MEAN  (sup-Wald, {args.trim:.0%} trim, "
          f"{args.draws} stationary-bootstrap draws)")
    run("foi_do, all cells", months, sa["foi_do"], args, rng, res["tests"])
    run("foi_do, core cells", mc, sc["foi_do"], args, rng, res["tests"])

    print("\nCONTROLS  a procedure that finds a break in anything is not a test")
    shuf = sa["foi_do"].copy()
    rng.shuffle(shuf)
    run("foi_do SHUFFLED", months, shuf, args, rng, res["tests"])
    run("foi_up, all cells", months, sa["foi_up"], args, rng, res["tests"])

    # THE SERIES, STORED AS A START AND A LENGTH. Writing out 347 month
    # LABELS trips check [2], which flags a long list of short strings as a
    # vendor field roster - and it is right to, because that is what such a
    # list usually is. The fix is the artefact, not the check: an exemption
    # for this file would be one more place the rule does not apply, and a
    # rule with enough exemptions stops being a rule. The labels are redundant
    # anyway, since the months are contiguous - which is asserted here rather
    # than assumed, because a compact encoding that quietly drops a gap is a
    # lie about the data.
    def _compact(ms, **arrays):
        step = [ms[0]]
        for m in ms[1:]:
            y, mm = int(step[-1][:4]), int(step[-1][5:])
            nxt = f"{y + 1}-01" if mm == 12 else f"{y}-{mm + 1:02d}"
            if m != nxt:
                sys.exit(f"month series is not contiguous at {m} (expected "
                         f"{nxt}); the compact encoding would misstate it.")
            step.append(m)
        return {"first_month": ms[0], "n_months": len(ms),
                "cadence": "monthly, contiguous",
                **{k: [float(v) for v in v_] for k, v_ in arrays.items()}}

    res["series"] = _compact(months, foi_do_all=sa["foi_do"],
                             foi_up_all=sa["foi_up"])
    res["series_core"] = _compact(mc, foi_do_core=sc["foi_do"])
    # WHAT THE TEST DOES UNDER DATA WHOSE ANSWER IS KNOWN. Every p-value
    # above is a claim about a long run nobody runs; this runs it. It is in
    # the default path, and not behind a flag, because a calibration nobody
    # regenerates is a calibration that goes stale in silence - and because a
    # test whose size has never been measured is a convention, not a result.
    # REV-013.
    if args.size_reps > 0:
        print(f"\nSIZE AND POWER  ({args.size_reps} replications x "
              f"{args.size_draws} draws, MC s.e. on a 5% rate "
              f"{math.sqrt(0.05 * 0.95 / args.size_reps):.3f})")
        k_obs = res["tests"]["foi_do, all cells"]["index"]
        if k_obs:
            res["size_power"] = size_power_check(
                sa["foi_do"], k_obs, args.trim, args.size_reps,
                args.size_draws, rng, args.block)
        else:
            print("  skipped: no admissible break point in the real series")
    else:
        print("\nSIZE AND POWER  skipped (--size-reps 0)")

    res["note"] = ("tests the SHAPE of the decline, not its cause. A break "
                   "date is not evidence for any particular event at that "
                   "date - naming one would be the same error OBS-015 "
                   "recorded.")
    res["_provenance"] = provenance.record(
        os.path.abspath(__file__), [est.PORTF, est.SIGNAL],
        do_hash=not args.no_hash)
    path, variant, tag = provenance.result_path("break_test", ap, args)
    res["variant"] = variant
    if tag:
        print(f"\n  NON-DEFAULT SPECIFICATION: {tag}")
        print("  -> results/variants/, so the default result is not "
              "replaced.")
    config.write_json(res, path, indent=2,
              allow_nan=True)
    print(f"\nwrote {os.path.relpath(path, config.RESULTS_DIR)}")


if __name__ == "__main__":
    main()
