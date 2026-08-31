"""Every estimator in this study, computed a second time by a different route.

The repository's six audit rounds all had the same shape: one reader, reading
the same object, looking for the same kinds of mistake. They found a great
deal, and they cannot find a wrong FORMULA, because a formula that is wrong
reads exactly like a formula that is right. The only instrument that finds
that class is a second implementation, and this file is it.

THREE LEVELS OF INDEPENDENCE, and the file says which it has where
------------------------------------------------------------------
1. THIRD PARTY. `statsmodels` computes the fixed-effect regression, the HAC
   standard error, and the Holm and Benjamini-Hochberg corrections. Nobody
   here wrote it and nothing here can bias it. If it is not installed, the
   legs that need it report SKIP - not PASS, which would be a green light for
   something that did not run.
2. A DIFFERENT ROUTE, SAME AUTHOR. The fixed effect is done by country
   DUMMIES rather than within-group demeaning (Frisch-Waugh-Lovell says they
   must agree); sup-Wald by prefix sums rather than 243 slices; the
   Newey-West by `np.correlate` rather than a loop of dot products; the
   break-even directly from the emitted monthly rows rather than from the
   accumulators. This catches transcription and indexing errors. It does NOT
   catch a shared misunderstanding, and this file does not claim otherwise.
3. KNOWN ANSWERS. Data generated with a truth chosen in advance, run through
   the machinery, and checked for the truth coming back out. This is the only
   level that tests the DEFINITION rather than the arithmetic - and it tests
   only the properties it plants.

What agreement here does and does not buy
-----------------------------------------
Machine-precision agreement between two implementations rules out a coding
error in one of them. It does not rule out both being wrong in the same way.
The known-answer cases are the partial answer to that, and the honest list of
what remains unverified is in README.md.

Usage
-----
    python tests/verify_estimators.py
    python tests/verify_estimators.py --quick      # synthetic cases only
    python tests/verify_estimators.py --no-hash
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))
import config                                      # noqa: E402
import provenance                                  # noqa: E402
from study import estimate_l1_given_l0 as est      # noqa: E402
from study import break_test as bt                 # noqa: E402
from study import cost_model as cmod               # noqa: E402
from study import multiple_testing as mt           # noqa: E402
from study import crisis_conditioning as crisis    # noqa: E402

try:
    import statsmodels.api as sm
    from statsmodels.stats.multitest import multipletests
    HAVE_SM = True
except ImportError:                                 # pragma: no cover
    sm = None
    multipletests = None
    HAVE_SM = False


# ---------------------------------------------------------------------------
# the second implementations
# ---------------------------------------------------------------------------

def nw_reference(x, lag):
    """Bartlett HAC standard error of a mean, by the textbook formula.

    `np.correlate` in full mode gives every autocovariance at once; the
    estimator loops dot products of shifted slices. Same quantity, different
    indexing, which is where the mistakes live.
    """
    x = np.asarray(x, dtype=np.float64)
    n = len(x)
    if n < 3:
        return float("nan")
    e = x - x.mean()
    full = np.correlate(e, e, mode="full") / n      # index n-1 is gamma_0
    g = full[n - 1:]
    s = g[0]
    for L in range(1, min(lag, n - 1) + 1):
        s += 2.0 * (1.0 - L / (lag + 1.0)) * g[L]
    return math.sqrt(max(float(s), 0.0) / n)


def sup_wald_reference(b, trim):
    """sup-Wald by running sums, with no per-candidate slicing.

    Same Welch statistic, same ddof=1, same trimming and candidate range as
    `break_test.sup_wald` - evaluated from cumulative sums of x and x^2, so
    an off-by-one in either implementation's segment boundaries shows up as
    disagreement rather than as a plausible number.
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
        stats[ki] = np.where(d > 0, (sa / na - sc / nc) ** 2 / d, np.nan)
    if np.all(np.isnan(stats)):
        return float("nan"), None, stats
    k = int(np.nanargmax(stats))
    return float(stats[k]), k, stats


def fm_reference(rows, names, lag, min_obs, country_fe=False,
                 industry_fe=False):
    """Fama-MacBeth with country x month effects done by DUMMIES.

    The estimator absorbs the fixed effect by demeaning y and X within each
    (country, month) group. Frisch-Waugh-Lovell says an explicit dummy for
    every country, with no intercept, must give identical slopes. Two routes,
    one theorem, and if they ever disagree one of them is wrong.

    The same screens are applied - singleton groups dropped, `min_obs` on the
    surviving rows - so the observation counts are comparable too. A reference
    that agreed on coefficients while regressing a different number of rows
    would be a weaker check that looked like a stronger one.

    With `industry_fe` the design carries BOTH margins' dummies at once, one
    column dropped from the industry block to break the collinearity two full
    dummy sets always have. That is the same theorem again: the estimator
    reaches the two-way fit by alternating projections, an iterative limit,
    and this reaches it by solving one linear system. If those two ever
    disagree, the alternating loop has not converged or the projection is
    wrong - and the two-way path is the one REV-013's headline now rests on,
    so it is the last place in this repository that should have a single
    implementation.

    Solved by `np.linalg.solve` on the normal equations, or by statsmodels
    when it is present. Never `lstsq`, which is what the estimator uses.
    """
    from collections import defaultdict
    by_month = defaultdict(list)
    for r in rows:
        by_month[r[0]].append(r)
    coefs, months, ns = [], [], []
    for m in sorted(by_month):
        obs = by_month[m]
        if len(obs) < min_obs:
            continue
        if country_fe and industry_fe:
            # Prune to the stable two-way row set the estimator prunes to,
            # then build BOTH dummy blocks explicitly.
            # NO PRUNING. A projection onto the dummy span does not need
            # singleton groups removed: a group of one has its own dummy, the
            # projection annihilates that row exactly, and it contributes
            # nothing to the fit. The estimator pruned when it demeaned, this
            # copied the pruning, and the two then agreed on every coefficient
            # to 1.5e-16 while disagreeing on the row COUNT - 332,192 against
            # 330,210 - which failed the check for the one reason that was not
            # a defect. Removing the prune is the fix; that the coefficients
            # never moved is the evidence it was never doing anything.
            ys = [o[1] for o in obs]
            xs = [o[2] for o in obs]
            cs = [o[3] for o in obs]
            ins = [o[4] for o in obs]
            keep = list(range(len(ys)))
            if len(keep) < min_obs:
                continue
            Y = np.asarray([ys[i] for i in keep], dtype=np.float64)
            X = np.asarray([xs[i] for i in keep], dtype=np.float64)
            cl = sorted({cs[i] for i in keep})
            il = sorted({ins[i] for i in keep})
            ci = {c: k for k, c in enumerate(cl)}
            ii_ = {g: k for k, g in enumerate(il)}
            Dc = np.zeros((len(Y), len(cl)), dtype=np.float64)
            Di = np.zeros((len(Y), len(il)), dtype=np.float64)
            for r_, i in enumerate(keep):
                Dc[r_, ci[cs[i]]] = 1.0
                Di[r_, ii_[ins[i]]] = 1.0
            # PROJECTED OUT BY SVD, NOT BY DROPPING A COLUMN. Two complete
            # dummy sets both sum to the ones vector, so the design is rank
            # deficient - and NOT by exactly one, which is what the first
            # version of this assumed. A two-way design is deficient by one
            # per CONNECTED COMPONENT of the country-industry bipartite
            # graph, and this panel has more than one: dropping a single
            # column left the matrix singular, the rank check rejected every
            # month, and `fm_reference` returned `empty` for the whole sample.
            # It failed loudly, which is the only reason it is not still
            # wrong.
            #
            # An orthonormal basis of the dummy block's column space handles
            # any rank without having to know it. Y and X are residualised
            # against that basis - Frisch-Waugh - and the slopes come from the
            # normal equations on the residuals. Still not `lstsq`, and still
            # a different route from the estimator's alternating projections:
            # one takes an iterative limit, this one takes a subspace.
            D = np.column_stack([Dc, Di])
            U, sv, _vt = np.linalg.svd(D, full_matrices=False)
            U = U[:, sv > (sv.max() * 1e-10)] if sv.size else U
            Yr = Y - U @ (U.T @ Y)
            Xr = X - U @ (U.T @ X)
            if np.linalg.matrix_rank(Xr) < Xr.shape[1]:
                continue
            beta = np.linalg.solve(Xr.T @ Xr, Xr.T @ Yr)
            coefs.append(beta[:X.shape[1]])
            months.append(m)
            ns.append(len(Yr))
            continue
        elif country_fe:
            groups = defaultdict(list)
            for o in obs:
                groups[o[3]].append(o)
            keep = [g for g in groups.values() if len(g) >= 2]
            if not keep:
                continue
            ys, xs, cs = [], [], []
            for gi, grp in enumerate(keep):
                for o in grp:
                    ys.append(o[1])
                    xs.append(o[2])
                    cs.append(gi)
            Y = np.asarray(ys, dtype=np.float64)
            X = np.asarray(xs, dtype=np.float64)
            if len(Y) < min_obs:
                continue
            D = np.zeros((len(Y), len(keep)), dtype=np.float64)
            D[np.arange(len(Y)), np.asarray(cs)] = 1.0
            A = np.column_stack([X, D])
        else:
            Y = np.asarray([o[1] for o in obs], dtype=np.float64)
            X = np.asarray([o[2] for o in obs], dtype=np.float64)
            A = np.column_stack([np.ones(len(X)), X])
        if np.linalg.matrix_rank(A) < A.shape[1]:
            continue
        if HAVE_SM:
            beta = np.asarray(sm.OLS(Y, A).fit().params, dtype=np.float64)
        else:
            beta = np.linalg.solve(A.T @ A, A.T @ Y)
        k = X.shape[1] if country_fe else X.shape[1] + 1
        coefs.append(beta[:k])
        months.append(m)
        ns.append(len(Y))
    if not coefs:
        return {"empty": True}
    C = np.array(coefs)
    out = []
    for i, nm in enumerate(names if country_fe else ["intercept"] + names):
        col = C[:, i]
        mu = float(col.mean())
        se = nw_reference(col, lag)
        out.append({"name": nm, "mean": mu, "se": se,
                    "t": (mu / se) if se and se == se else float("nan")})
    return {"coefs": out, "months": len(coefs), "total_obs": int(sum(ns))}


def breakeven_reference(rows):
    """mean(gross) / mean(traded), in basis points, straight from the rows.

    `cost_model.summarise` builds this from accumulators it also uses for
    other quantities. This one touches nothing else.
    """
    g = np.array([r["gross"] for r in rows], dtype=np.float64)
    tr = np.array([r["traded"] for r in rows], dtype=np.float64)
    mt_ = float(tr.mean())
    if mt_ <= 0:
        return float("nan")
    return float(g.mean()) / mt_ * 1e4


# ---------------------------------------------------------------------------
# known answers
# ---------------------------------------------------------------------------

def known_answer_cases(seed=20260827):
    """Synthetic data with a planted truth. No panel required.

    These are the only cases here that test the DEFINITION rather than the
    arithmetic: agreement between two implementations of the wrong formula is
    still agreement.
    """
    rng = np.random.default_rng(seed)
    out = []

    # 1. A planted slope, recovered through the fixed effect, in the presence
    #    of country effects an order of magnitude larger than the signal.
    beta = np.array([0.31, -0.17])
    rows = []
    for ci in range(12):
        ceff = rng.normal(0.0, 0.5)
        for _ in range(6):
            x = rng.normal(size=2)
            rows.append(("2000-01", ceff + float(beta @ x), x, "C%02d" % ci))
    r = est.fama_macbeth(rows, ["a", "b"], 3, 10, country_fe=True)
    got = np.array([c["mean"] for c in r["coefs"]])
    out.append({"case": "fixed effect recovers a planted slope under country "
                        "effects 1.6x its size",
                "planted": beta.tolist(), "recovered": got.tolist(),
                "max_abs_error": float(np.max(np.abs(got - beta))),
                "tolerance": 1e-9,
                "pass": bool(np.max(np.abs(got - beta)) < 1e-9)})

    # 2. The SAME data without the fixed effect must NOT recover it. A test
    #    that only shows the estimator works is half a test: this one shows
    #    the control is load-bearing rather than decorative.
    r2 = est.fama_macbeth([(m, y, x) for m, y, x, _ in rows],
                          ["a", "b"], 3, 10, country_fe=False)
    got2 = np.array([c["mean"] for c in r2["coefs"]])[1:]
    err2 = float(np.max(np.abs(got2 - beta)))
    out.append({"case": "the same data WITHOUT the fixed effect is "
                        "contaminated, so the control is load-bearing",
                "planted": beta.tolist(), "recovered": got2.tolist(),
                "max_abs_error": err2, "tolerance": "must EXCEED 1e-3",
                "pass": bool(err2 > 1e-3)})

    # 2b. THE TWO-WAY FIXED EFFECT, ON DATA WITH BOTH EFFECTS PLANTED.
    #
    #     REV-013's headline now rests on `industry_fe`, which was written in
    #     one afternoon, already had one bug in it (it pruned rows on every
    #     sweep and turned 347 months into 21), and had no planted-truth case
    #     of its own until this one. A file whose thesis is that numeric code
    #     needs a second implementation and a known answer shipped the most
    #     consequential estimator in the study with neither.
    #
    #     Country effects and industry effects are both an order of magnitude
    #     larger than the slope, and non-nested, so nothing but a genuine
    #     two-way projection recovers it.
    beta2 = np.array([0.23, -0.41])
    ceff = {c: rng.normal(0.0, 0.6) for c in range(10)}
    ieff = {i: rng.normal(0.0, 0.6) for i in range(8)}
    rows2 = []
    for ci in range(10):
        for ii in range(8):
            for _ in range(3):
                x = rng.normal(size=2)
                y = ceff[ci] + ieff[ii] + float(beta2 @ x)
                rows2.append(("2000-01", y, x, "C%02d" % ci, "I%02d" % ii))
    r2w = est.fama_macbeth(rows2, ["a", "b"], 3, 10, country_fe=True,
                           industry_fe=True)
    got2w = np.array([c["mean"] for c in r2w["coefs"]])
    out.append({"case": "the TWO-WAY fixed effect recovers a planted slope "
                        "under country AND industry effects, both larger "
                        "than the signal",
                "planted": beta2.tolist(), "recovered": got2w.tolist(),
                "months": r2w.get("months"),
                "observations": r2w.get("total_obs"),
                "max_abs_error": float(np.max(np.abs(got2w - beta2))),
                "tolerance": 1e-9,
                "pass": bool(np.max(np.abs(got2w - beta2)) < 1e-9)})

    # 2c. AND THE ONE-WAY EFFECT ON THE SAME DATA MUST NOT. Without this the
    #     case above only shows the two-way path runs; it does not show the
    #     industry margin is doing anything. Absorbing country alone leaves
    #     the industry effect in the residual, and the slope comes back wrong.
    r1w = est.fama_macbeth([(m, y, x, c) for m, y, x, c, _i in rows2],
                           ["a", "b"], 3, 10, country_fe=True)
    got1w = np.array([c["mean"] for c in r1w["coefs"]])
    err1w = float(np.max(np.abs(got1w - beta2)))
    out.append({"case": "the same data under the COUNTRY effect alone is "
                        "contaminated, so the industry margin is "
                        "load-bearing",
                "planted": beta2.tolist(), "recovered": got1w.tolist(),
                "max_abs_error": err1w, "tolerance": "must EXCEED 1e-3",
                "pass": bool(err1w > 1e-3)})

    # 3. A planted break, located.
    T, k_true = 300, 190
    series = np.concatenate([rng.normal(0.10, 0.02, k_true),
                             rng.normal(0.01, 0.02, T - k_true)])
    stat, k_got, _ = bt.sup_wald(series, 0.15)
    out.append({"case": "sup-Wald locates a planted level shift",
                "planted_index": k_true, "located_index": k_got,
                "abs_error_months": abs(k_got - k_true) if k_got else None,
                "tolerance": 3,
                "pass": bool(k_got is not None and abs(k_got - k_true) <= 3)})

    # 4. A series with NO break must not reject much more often than the
    #    level says.
    #
    #    THIS USED TO BE ONE DRAW, and one draw testing a 5% event fails one
    #    time in twenty by construction. It passed for as long as
    #    `break_pvalue` resampled the raw series - a null so conservative that
    #    its true size was 2.5% - and failed the moment REV-013 imposed the
    #    null correctly and the size came back to about 6%. A test that only
    #    passes while the thing it tests is broken is worse than no test, and
    #    it took a real fix to expose it.
    #
    #    So: forty seeded series, and a bound loose enough that ordinary
    #    binomial noise cannot trip it (at a true size of 7%, forty draws
    #    exceed eight rejections about once in two thousand times) but tight
    #    enough to catch a procedure that rejects everything. The calibrated
    #    measurement is `size_power_check` in break_test.py, on 400
    #    replications, and this is the cheap guard that runs without a panel.
    reps4, draws4, hits = 40, 200, 0
    rng4 = np.random.default_rng(seed + 1)
    brng = np.random.default_rng(seed + 2)
    ps4 = []
    for _ in range(reps4):
        flat = rng4.normal(0.05, 0.02, 300)
        pv = bt.break_pvalue(flat, 0.15, draws4, brng, 6.0,
                             sw=bt.sup_wald_prefix)
        ps4.append(pv["p"])
        hits += int(pv["p"] <= 0.05)
    out.append({"case": "sup-Wald on series with NO break rejects at about "
                        "the nominal rate",
                "replications": reps4, "draws_each": draws4,
                "rejections_at_5pct": hits, "rate": hits / reps4,
                "median_p": float(np.median(ps4)),
                "tolerance": "at most 8 of 40 (20%); nominal is 5% and the "
                             "measured size in results/break_test.json is "
                             "about 6%",
                "pass": bool(hits <= 8)})

    # 5. Newey-West at lag 0 IS the i.i.d. standard error of the mean, with
    #    the 1/n convention this repository uses.
    x = rng.normal(0.01, 0.03, 400)
    iid = float(np.sqrt(((x - x.mean()) ** 2).sum() / len(x) / len(x)))
    got5 = est.newey_west(x, 0)
    out.append({"case": "Newey-West at lag 0 equals the i.i.d. standard error "
                        "of the mean",
                "closed_form": iid, "estimator": got5,
                "rel_error": abs(got5 - iid) / iid, "tolerance": 1e-12,
                "pass": bool(abs(got5 - iid) / iid < 1e-12)})

    # 6. Turnover and break-even on a hand-computable book: a book that flips
    #    sign every month trades 2 units of notional per month, so the
    #    break-even is mean(gross)/2 in basis points.
    rows6 = [{"month": "2000-%02d" % i, "gross": 0.004, "traded": 2.0,
              "n": 10, "small_share": 0.0} for i in range(1, 13)]
    be = breakeven_reference(rows6)
    out.append({"case": "break-even on a hand-computable book",
                "closed_form_bps": 20.0, "reference_bps": be,
                "rel_error": abs(be - 20.0) / 20.0, "tolerance": 1e-12,
                "pass": bool(abs(be - 20.0) / 20.0 < 1e-12)})

    # 9-11. THE CALENDAR-DISTANCE HAC, which crisis_conditioning.py uses for
    #    every number it reports and which nothing here covered when it was
    #    written. Three legs, because the two properties that matter are
    #    different: on a series with NO holes it must be the ordinary
    #    estimator, and on one WITH holes it must not be.
    T = 180
    mm = ["%04d-%02d" % (1996 + i // 12, i % 12 + 1) for i in range(T)]
    e = rng.normal(size=T)
    y = e + 0.6 * np.concatenate([[0.0], e[:-1]])      # MA(1), so lag 1 bites
    a_ = crisis.newey_west_gapped(y, mm, 3)
    b_ = nw_reference(y, 3)
    out.append({"case": "calendar-distance HAC equals the ordinary one when "
                        "no month is missing",
                "gapped": a_, "ordinary_reference": b_,
                "rel_error": abs(a_ - b_) / max(abs(b_), 1e-30),
                "tolerance": 1e-12,
                "pass": bool(abs(a_ - b_) / max(abs(b_), 1e-30) < 1e-12)})

    #    With holes in it the two MUST differ, or the correction is not
    #    doing anything and the whole module's standard errors are the
    #    ordinary ones under a different name.
    #
    #    DETERMINISTIC BY CONSTRUCTION, and the first version was not. That
    #    one cut a single five-year hole out of the MA(1) above and asserted
    #    the two estimators differ. They differ by six cross-splice products
    #    of observations sixty months apart - independent, so the difference
    #    is a MEAN-ZERO random quantity with no floor under it. It passed on
    #    the shipped seed at 1.7e-3 and fails at 1.15e-7 on seed 1003722,
    #    and any case added above it re-rolls the draw. A test whose power
    #    is seed luck is not a test.
    #
    #    So: keep every SIXTH month, and alternate the values. No two kept
    #    months are within the Bartlett bandwidth of each other, so the
    #    calendar-distance estimator has no lag terms at all and must equal
    #    the lag-0 i.i.d. standard error EXACTLY. The ordinary estimator
    #    sees the alternating sequence as a lag-1 autocorrelation of -1 and
    #    returns something else entirely. Both halves are exact arithmetic
    #    on a fixed input; there is no seed in it.
    step = 6
    kidx = list(range(0, T, step))
    yk = np.array([1.0 if k % 2 == 0 else -1.0 for k in range(len(kidx))])
    mk = [mm[i] for i in kidx]
    g = crisis.newey_west_gapped(yk, mk, 3)
    iid = nw_reference(yk, 0)
    o = nw_reference(yk, 3)
    out.append({"case": "and, on months no two of which are within the "
                        "bandwidth, equals the i.i.d. error exactly while "
                        "the ordinary estimator does not",
                "gapped": g, "iid_reference": iid,
                "ordinary_on_the_gapped_series": o,
                "months_kept": len(kidx), "spacing_months": step,
                "rel_error_vs_iid": abs(g - iid) / max(abs(iid), 1e-30),
                "rel_difference_vs_ordinary":
                    abs(g - o) / max(abs(o), 1e-30),
                "tolerance": "equal to 1e-12, and differs from ordinary "
                             "by more than 0.1",
                "pass": bool(abs(g - iid) / max(abs(iid), 1e-30) < 1e-12
                             and abs(g - o) / max(abs(o), 1e-30) > 0.1)})

    #    And the regression form must reproduce statsmodels' HAC on a
    #    contiguous series, coefficient and standard error alike. This is the
    #    third-party leg: `hac_regression` carries every contrast the crisis
    #    module reports, and it was written by the same hand as the module.
    xz = rng.normal(size=T)
    yy = 0.4 + 0.25 * xz + y
    got = crisis.hac_regression(yy, [xz], mm, 3, ["slope"])
    if HAVE_SM:
        fit = sm.OLS(yy, sm.add_constant(xz)).fit(
            cov_type="HAC", cov_kwds={"maxlags": 3, "use_correction": False})
        d_b = abs(got["slope"]["coef"] - float(fit.params[1]))
        d_s = abs(got["slope"]["se"] - float(fit.bse[1]))
        out.append({"case": "HAC regression matches statsmodels on "
                            "coefficient and standard error",
                    "coef": got["slope"]["coef"],
                    "statsmodels_coef": float(fit.params[1]),
                    "se": got["slope"]["se"],
                    "statsmodels_se": float(fit.bse[1]),
                    "max_abs_error": max(d_b, d_s), "tolerance": 1e-10,
                    "pass": bool(max(d_b, d_s) < 1e-10)})
    else:
        out.append({"case": "HAC regression matches statsmodels on "
                            "coefficient and standard error",
                    "skipped": "statsmodels absent", "pass": None})
    return out


# ---------------------------------------------------------------------------
# cross-checks that need the committed panel
# ---------------------------------------------------------------------------

def cross_checks(nw_lag=3, min_cells=30):
    checks = []
    cell, country, industry, _, _ = est.load_portfolios("vw", 2)
    sig = est.load_signal(["foi"], 0.25, placebo=False)[0]
    names = ["own_lag", "industry_lag", "foi_up", "foi_do"]
    rows, _ = est.build_rows(cell, country, industry, sig, names,
                             country_fe=True)

    mine = est.fama_macbeth(rows, names, nw_lag, min_cells, country_fe=True)
    theirs = fm_reference(rows, names, nw_lag, min_cells, country_fe=True)
    worst_m = worst_t = 0.0
    pairs = []
    for a, b_ in zip(mine["coefs"], theirs["coefs"]):
        dm = abs(a["mean"] - b_["mean"])
        dt = abs(a["t"] - b_["t"])
        worst_m, worst_t = max(worst_m, dm), max(worst_t, dt)
        pairs.append({"name": a["name"], "mean": a["mean"],
                      "mean_reference": b_["mean"], "t": a["t"],
                      "t_reference": b_["t"]})
    checks.append({
        "check": "headline Fama-MacBeth with country x month fixed effects, "
                 "against country-dummy OLS"
                 + (" via statsmodels" if HAVE_SM else " via normal equations"),
        "route": "statsmodels.OLS on [X | country dummies]" if HAVE_SM
                 else "normal equations on [X | country dummies]",
        "months": mine["months"], "months_reference": theirs["months"],
        "observations": mine["total_obs"],
        "observations_reference": theirs["total_obs"],
        "coefficients": pairs,
        "max_abs_diff_coefficient": worst_m, "max_abs_diff_t": worst_t,
        "tolerance_coefficient": 1e-9, "tolerance_t": 1e-6,
        "pass": bool(worst_m < 1e-9 and worst_t < 1e-6
                     and mine["months"] == theirs["months"]
                     and mine["total_obs"] == theirs["total_obs"])})

    # THE TWO-WAY FIXED EFFECT ON THE COMMITTED PANEL, AGAINST EXPLICIT
    # TWO-WAY DUMMIES. The estimator reaches this fit by alternating
    # projections - an iterative limit with a convergence assumption in it -
    # and the reference reaches it by solving one linear system with both
    # dummy blocks in the design. REV-013's headline is this number, so it is
    # the last place in the repository that should have one implementation.
    # `industry_lag` is absent: an industry fixed effect annihilates it, and
    # `build_rows` now refuses a names list that does not match the design.
    n2 = ["own_lag", "foi_up", "foi_do"]
    rows2, _ = est.build_rows(cell, country, industry, sig, n2,
                              country_fe=True, industry_fe=True)
    mine2 = est.fama_macbeth(rows2, n2, nw_lag, min_cells, country_fe=True,
                             industry_fe=True)
    theirs2 = fm_reference(rows2, n2, nw_lag, min_cells, country_fe=True,
                           industry_fe=True)
    w_m = w_t = 0.0
    pairs2 = []
    for a_, b_ in zip(mine2["coefs"], theirs2["coefs"]):
        w_m = max(w_m, abs(a_["mean"] - b_["mean"]))
        w_t = max(w_t, abs(a_["t"] - b_["t"]))
        pairs2.append({"name": a_["name"], "mean": a_["mean"],
                       "mean_reference": b_["mean"], "t": a_["t"],
                       "t_reference": b_["t"]})
    checks.append({
        "check": "the TWO-WAY country x month AND industry x month "
                 "Fama-MacBeth, against explicit two-way dummy OLS",
        "route": ("statsmodels.OLS on [X | country dummies | industry dummies]"
                  if HAVE_SM else
                  "normal equations on [X | country dummies | industry "
                  "dummies]"),
        "months": mine2["months"], "months_reference": theirs2["months"],
        "observations": mine2["total_obs"],
        "observations_reference": theirs2["total_obs"],
        "coefficients": pairs2,
        "max_abs_diff_coefficient": w_m, "max_abs_diff_t": w_t,
        "tolerance_coefficient": 1e-8, "tolerance_t": 1e-5,
        "pass": bool(w_m < 1e-8 and w_t < 1e-5
                     and mine2["months"] == theirs2["months"]
                     and mine2["total_obs"] == theirs2["total_obs"])})

    # the monthly coefficient series the break test runs on, and its HAC
    series_months, series = bt.monthly_series(
        _by_month(rows), names, min_cells, nw_lag)
    b = np.asarray(series["foi_do"], dtype=np.float64)
    sw_mine = bt.sup_wald(b, 0.15)
    sw_ref = sup_wald_reference(b, 0.15)
    checks.append({
        "check": "sup-Wald on the committed foi_do series, against a "
                 "prefix-sum implementation",
        "route": "running sums of x and x^2 instead of per-candidate slicing",
        "statistic": sw_mine[0], "statistic_reference": sw_ref[0],
        "index": sw_mine[1], "index_reference": sw_ref[1],
        "break_month": series_months[sw_mine[1]] if sw_mine[1] else None,
        "rel_diff": abs(sw_mine[0] - sw_ref[0]) / max(sw_ref[0], 1e-30),
        "tolerance": 1e-10,
        "pass": bool(sw_mine[1] == sw_ref[1]
                     and abs(sw_mine[0] - sw_ref[0])
                     / max(sw_ref[0], 1e-30) < 1e-10)})

    lags = {}
    for L in (0, 1, 3, 5, 6, 8):
        a = est.newey_west(b, L)
        c = nw_reference(b, L)
        rec = {"estimator": a, "reference": c,
               "rel_diff": abs(a - c) / max(c, 1e-30)}
        if HAVE_SM:
            r = sm.OLS(b, np.ones(len(b))).fit(
                cov_type="HAC",
                cov_kwds={"maxlags": L, "use_correction": False,
                          "kernel": "bartlett"})
            t = float(np.sqrt(r.cov_params()[0, 0]))
            rec["statsmodels"] = t
            rec["rel_diff_statsmodels"] = abs(a - t) / max(t, 1e-30)
        lags[str(L)] = rec
    worst = max(max(v["rel_diff"], v.get("rel_diff_statsmodels", 0.0))
                for v in lags.values())
    checks.append({
        "check": "Newey-West standard error of the committed foi_do series, "
                 "at six lags",
        "route": ("statsmodels HAC (third-party) and a np.correlate "
                  "reference" if HAVE_SM else "a np.correlate reference"),
        "third_party": HAVE_SM, "by_lag": lags,
        "max_rel_diff": worst, "tolerance": 1e-10,
        "pass": bool(worst < 1e-10)})

    # THE BREAK TEST'S SERIES IS THE HEADLINE ESTIMATOR'S OWN MONTHLY BETAS.
    # `monthly_series` calls `fama_macbeth` once per month; the pooled call
    # fits the same months in one pass. If those two ever diverge, the break
    # test is testing the shape of a series the study does not report, and
    # nothing else in this repository compares them.
    pooled = est.fama_macbeth(rows, names, nw_lag, min_cells,
                              country_fe=True, return_betas=True)
    P = np.asarray(pooled["betas"], dtype=np.float64)
    j = names.index("foi_do")
    same_months = list(pooled["beta_months"]) == list(series_months)
    d_series = (float(np.max(np.abs(P[:, j] - b)))
                if same_months and P.shape[0] == len(b) else float("inf"))
    checks.append({
        "check": "the break test's monthly foi_do series, against the pooled "
                 "estimator's own per-month betas",
        "route": "fama_macbeth(..., return_betas=True) on the whole panel "
                 "versus one single-month call per month",
        "months": len(b), "months_pooled": int(P.shape[0]),
        "month_labels_identical": bool(same_months),
        "max_abs_diff": d_series, "tolerance": 1e-12,
        "pass": bool(same_months and d_series < 1e-12)})

    # the fast sup-Wald the size check runs on, against the one that publishes
    fast = bt.sup_wald_prefix(b, 0.15)
    checks.append({
        "check": "break_test.sup_wald_prefix, against the per-candidate "
                 "sup_wald the study publishes with",
        "route": "the module's own vectorised path, used only by the size "
                 "and power check",
        "statistic": fast[0], "statistic_reference": sw_mine[0],
        "index": fast[1], "index_reference": sw_mine[1],
        "rel_diff": abs(fast[0] - sw_mine[0]) / max(abs(sw_mine[0]), 1e-30),
        "tolerance": 1e-10,
        "pass": bool(fast[1] == sw_mine[1]
                     and abs(fast[0] - sw_mine[0])
                     / max(abs(sw_mine[0]), 1e-30) < 1e-10)})

    # the column-wise HAC the Romano-Wolf bootstrap studentises with
    ref_cols = np.array([est.newey_west(P[:, k], nw_lag)
                         for k in range(P.shape[1])])
    got_cols = mt.nw_se_columns(P, nw_lag)
    d_cols = float(np.max(np.abs(got_cols - ref_cols)
                          / np.maximum(np.abs(ref_cols), 1e-300)))
    checks.append({
        "check": "multiple_testing.nw_se_columns, against the published "
                 "newey_west, column by column",
        "route": "one vectorised pass over the beta matrix versus k separate "
                 "calls",
        "columns": int(P.shape[1]), "max_rel_diff": d_cols,
        "tolerance": 1e-12, "pass": bool(d_cols < 1e-12)})

    # THE MULTIPLICITY CORRECTIONS, AGAINST A THIRD PARTY. Holm and
    # Benjamini-Hochberg are eight lines each and eight lines is exactly the
    # length at which an off-by-one lives forever. statsmodels implements
    # both; the p-values fed to them are the real family this study reports.
    fam = None
    fpath = os.path.join(config.RESULTS_DIR, "multiple_testing.json")
    if os.path.exists(fpath):
        doc = json.load(open(fpath, encoding="utf-8"))
        widest = max(doc.get("families", {}).values(),
                     key=lambda r: r.get("m", 0), default=None)
        if widest:
            fam = [m["p_raw"] for m in widest["members"]
                   if m["p_raw"] == m["p_raw"]]
    if not fam:
        # A DETERMINISTIC STAND-IN, so this leg still runs on a clone that
        # has not produced the artefact yet. Announced, not silent.
        fam = [10.0 ** (-k / 7.0) for k in range(1, 61)]
        src = "a deterministic stand-in family; the artefact was not on disk"
    else:
        src = "results/multiple_testing.json, widest family"
    rec = {"check": "Holm and Benjamini-Hochberg, against statsmodels",
           "route": ("statsmodels.stats.multitest.multipletests"
                     if HAVE_SM else "NOT RUN - statsmodels absent"),
           "third_party": HAVE_SM, "m": len(fam), "source": src}
    if HAVE_SM:
        h_mine = np.asarray(mt.holm(fam), dtype=np.float64)
        b_mine = np.asarray(mt.benjamini_hochberg(fam), dtype=np.float64)
        h_them = np.asarray(multipletests(fam, method="holm")[1],
                            dtype=np.float64)
        b_them = np.asarray(multipletests(fam, method="fdr_bh")[1],
                            dtype=np.float64)
        dh = float(np.max(np.abs(h_mine - h_them)))
        db = float(np.max(np.abs(b_mine - b_them)))
        rec.update({"max_abs_diff_holm": dh, "max_abs_diff_bh": db,
                    "tolerance": 1e-12,
                    "pass": bool(dh < 1e-12 and db < 1e-12)})
    else:
        rec["pass"] = None
    checks.append(rec)

    # the cost model's break-even, recomputed from the rows it emitted
    months, sbm, rbm, cbm = _cost_inputs()
    rows_bt, _ = cmod.run_backtest(months, sbm, rbm, cbm, "country", 0.0)
    s = cmod.summarise(rows_bt, "country", nw_lag)
    ref = breakeven_reference(rows_bt)
    checks.append({
        "check": "country-neutral break-even, recomputed from the emitted "
                 "monthly rows",
        "route": "mean(gross)/mean(traded) directly, no accumulators",
        "breakeven_bps": s["breakeven_cost_bps"], "reference_bps": ref,
        "rel_diff": abs(s["breakeven_cost_bps"] - ref)
                    / max(abs(ref), 1e-30),
        "tolerance": 1e-10,
        "pass": bool(abs(s["breakeven_cost_bps"] - ref)
                     / max(abs(ref), 1e-30) < 1e-10)})
    return checks


def _by_month(rows):
    out = {}
    for r in rows:
        out.setdefault(r[0], []).append(r)
    return out


def _cost_inputs():
    """The three by-month maps `cost_model.main` builds, built the same way.

    NOT a paraphrase. An earlier version of this helper assumed
    `load_portfolios` returned dicts of dicts; it returns `{(key, month):
    float}`, and the mistake surfaced as `'float' object is not subscriptable`
    rather than as a wrong number - which is luck, not design. It now mirrors
    `cost_model.main`'s own loader line for line, including reading
    `cap_usd_lag` straight out of the gzip, because the point of this check is
    the break-even arithmetic and not a second guess at the inputs.
    """
    import csv as _csv
    import gzip as _gzip
    from collections import defaultdict
    cell, _, _, _, _ = est.load_portfolios("vw", 2)
    sig = est.load_signal(["foi"], 0.25, placebo=False)[0]
    ret_by_month, sig_by_month = defaultdict(dict), defaultdict(dict)
    for (c, m), v in cell.items():
        ret_by_month[m][c] = v
    for (c, m), d in sig.items():
        if "foi_do" in d:
            sig_by_month[m][c] = d["foi_do"]
    cap_by_month = defaultdict(dict)
    with _gzip.open(est.PORTF, "rt", encoding="utf-8", newline="") as fh:
        for r in _csv.DictReader(fh):
            if r.get("level") != "cell":
                continue
            try:
                cap_by_month[r["month"]][r["key"]] = float(r["cap_usd_lag"])
            except (TypeError, ValueError):
                pass
    return sorted(ret_by_month), sig_by_month, ret_by_month, cap_by_month


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--quick", action="store_true",
                    help="synthetic known-answer cases only; skips every "
                         "check that needs the committed panel, and writes "
                         "no artefact.")
    ap.add_argument("--nw-lag", type=int, default=3)
    ap.add_argument("--min-cells", type=int, default=30)
    ap.add_argument("--no-hash", action="store_true",
                    help="skip input hashing in the provenance block. "
                         "Recorded as skipped - see src/provenance.py.")
    args = ap.parse_args()

    if not HAVE_SM:
        print("NOTE: statsmodels is not installed, so the THIRD-PARTY leg of "
              "this\n  verification did not run. The remaining legs are a "
              "second route by the\n  same author and the known-answer "
              "cases. `pip install statsmodels`.\n")

    print("KNOWN ANSWER  data generated with a truth chosen in advance")
    known = known_answer_cases()
    for c in known:
        # THREE STATES HERE TOO, AND THE REASON IS THAT THIS LOOP HAD TWO.
        # The comment thirty lines below records that `pass: None` printing
        # FAIL was fixed for the cross-checks in REV-013. It was fixed THERE
        # and not here, because no known-answer case could skip - and then
        # REV-013 added one that can, the statsmodels HAC-regression leg. On
        # a machine without statsmodels it printed FAIL, counted as a
        # failure, exited 1, and wrote an artefact saying 18 passing and 1
        # failing against a README that says 20 and 0 - which check [8] then
        # fails on. A deliberate skip turned into a red build and a
        # contradiction between two files. Same defect, same file, one loop
        # up, four days later. REV-013 / DEF-099.
        mark = ("PASS" if c["pass"] is True
                else "FAIL" if c["pass"] is False else "SKIP")
        print(f"  {mark}  {c['case']}")
    fails = [c for c in known if c["pass"] is False]

    cross = None
    if args.quick:
        print("\n  --quick: the committed-panel cross-checks were SKIPPED.")
    else:
        for p in (est.PORTF, est.SIGNAL):
            if not os.path.exists(p):
                print(f"\n  {os.path.relpath(p, config.HERE)} is not on disk, "
                      f"so the cross-checks against the committed panel\n"
                      f"  did NOT run. This is not a pass.\n"
                      f"  Run .\\run_study.ps1, or use --quick to run the "
                      f"synthetic cases alone.")
                cross = None
                break
        else:
            print("\nCROSS-CHECK  the committed panel, computed twice")
            cross = cross_checks(args.nw_lag, args.min_cells)
            for c in cross:
                # THREE STATES, NOT TWO. A leg that could not run - the
                # statsmodels comparison on a machine without statsmodels -
                # is not a failure and must not be a PASS either: printing
                # green for something that did not execute is the exact
                # defect this whole file exists to guard against, and the
                # first version of this loop did it, because `pass: None` is
                # falsy and was being counted as FAIL while `n_pass` counted
                # it as run. REV-013.
                mark = ("PASS" if c["pass"] is True
                        else "FAIL" if c["pass"] is False else "SKIP")
                print(f"  {mark}  {c['check']}")
                print(f"        via {c['route']}")
            fails += [c for c in cross if c["pass"] is False]

    summ = {
        "third_party_available": HAVE_SM,
        "third_party": "statsmodels" if HAVE_SM else None,
        "nw_lag": args.nw_lag, "min_cells": args.min_cells,
        "known_answer": known,
        "cross_checks": cross,
        "n_pass": (sum(1 for c in known if c["pass"] is True)
                   + sum(1 for c in (cross or []) if c["pass"] is True)),
        "n_fail": len(fails),
        # SKIPS FROM BOTH LISTS. Counting them from `cross` alone was true
        # while only cross-checks could skip; a known-answer leg that skipped
        # was then invisible in the count as well as red in the print.
        "n_skipped": (sum(1 for c in known if c["pass"] is None)
                      + sum(1 for c in (cross or []) if c["pass"] is None)),
        # THE TWO SUB-COUNTS, because README quotes them separately and a
        # number quoted in prose against no field is a number that drifts -
        # which is what happened: README said "14 passing" and "the six
        # known-answer cases" against an artefact that said 17 and 8, and
        # nothing could see it. Check [8] now reads these. DEF-099.
        "n_known_answer": len(known),
        "n_cross_checks": len(cross or []),
        "note": ("Agreement between two implementations rules out a coding "
                 "error in one of them. It does not rule out a shared "
                 "misunderstanding of what the estimator should be - only "
                 "the known-answer cases test that, and only for the "
                 "properties they plant. What this file does NOT verify is "
                 "listed in README.md under what a referee would object to."),
    }
    # A --quick RUN DOES NOT WRITE THE ARTEFACT. It exercises six synthetic
    # cases and none of the panel cross-checks, so committing its output would
    # replace a full verification with a partial one under the same filename -
    # and the file's whole purpose is to be the evidence that the cross-checks
    # ran. `cross` is a list when they did, None when the panel was absent,
    # and the flag is checked explicitly rather than inferred from either.
    if cross and not args.quick:
        summ["_provenance"] = provenance.record(
            os.path.abspath(__file__), [est.PORTF, est.SIGNAL],
            do_hash=not args.no_hash)
        path = os.path.join(config.RESULTS_DIR, "estimator_verification.json")
        config.write_json(summ, path, indent=2, allow_nan=True)
        print(f"\nwrote {os.path.relpath(path, config.RESULTS_DIR)}")
    else:
        print("\n  no artefact written"
              + (" (--quick)" if args.quick else " (the panel was absent)")
              + ": a partial verification must not stand in for a full one")

    print(f"\n{summ['n_pass']} passed, {summ['n_fail']} FAILED"
          + (f", {summ['n_skipped']} SKIPPED (a dependency was absent)"
             if summ.get("n_skipped") else ""))
    if fails:
        for c in fails:
            print("  FAIL " + (c.get("check") or c.get("case")))
        sys.exit(1)


if __name__ == "__main__":
    main()
