"""Where in the customer signal does the predictive power actually sit?

REV-013 established that `foi_do` barely survives an industry x month fixed
effect: 0.0636 at t 5.26 under a country effect alone, 0.0243 at t 1.73 with
sector absorbed the same way. (0.018 at t 0.92 was that specification's first,
mislabelled estimate - DEF-099 - and is quoted nowhere as a result.)

AND "BARELY" IS DOING WORK THERE. Both figures are in US dollars. Rebuilt in
local currency and compared on the cell-months both panels share, the two-way
coefficient is 0.0306 at t 2.16 - above the same threshold the dollar figure
is below. See results/numeraire_comparison.json. This module runs on the
DOLLAR panel, so what it decomposes is the specification that does not clear
1.96; a reader should not take its verdict as settling the local-currency arm,
which is not decomposed here. That is a limitation of this module, stated
rather than left to be discovered.

That is a fact about a coefficient. It is not an
explanation, and README.md briefly asserted one - that the surviving content is
"the part common to an industry across countries" - with nothing behind it.
An unverified explanation in a public document is the exact defect class this
repository exists to catch, so this module computes the thing that sentence
claims.

THE DECOMPOSITION
-----------------
Within each month, `foi_do` is split by a two-way analysis of variance into
four additive pieces that sum back to it exactly:

    foi_do(c,i)  =  grand mean  +  industry effect(i)
                                +  country effect(c)
                                +  cell residual(c,i)

The industry effect is what a cell's customer signal has in common with every
other cell in its industry, whatever country it is in. The country effect is
what it has in common with every other cell in its country. The residual is
what is left: *this* country's chemicals and *its* particular foreign
customers, which is the only piece a production-network claim can rest on -
the other two are, by construction, a sector story and a country story.

Country and industry are not nested, so the split is by alternating
projections, the same routine `fama_macbeth` uses for the two-way fixed
effect. It is run to convergence and the reconstruction is asserted, not
assumed: `sum of parts - foi_do` is reported and the module refuses if it
exceeds 1e-10.

THE TEST
--------
All three pieces go into one cross-sectional regression, month by month,
Fama-MacBeth with Newey-West at lag 3, beside the same `own_lag` control the
study uses. An intercept is carried and NO fixed effect is applied - a country
effect would annihilate the country piece and an industry effect would
annihilate the industry piece, which would make the regression unable to
answer its own question.

Three coefficients come out. If the industry piece carries the predictive
power and the residual does not, the customer result is a global
cross-industry lead-lag and the network adds nothing beyond sector. If the
residual carries it, the two-way fixed effect was over-controlling and the
network claim survives. The point of the module is that this is now decided by
a number rather than by whichever reading was written down first.

WHAT IT DOES NOT SETTLE. A decomposition is an accounting identity, not an
identification strategy. It says where the variance that predicts is located;
it does not say what generates it. A cell residual that predicted would still
have to face the currency and product-market-similarity alternatives that
REV-013 leaves open.

Usage
-----
    python src/study/signal_decomposition.py
    python src/study/signal_decomposition.py --component foi_up
"""

from __future__ import annotations

import argparse
import importlib.util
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

DECADES = (("1996-2004", 1996, 2004),
           ("2005-2014", 2005, 2014),
           ("2015-2024", 2015, 2024))


def two_way_split(x, cg, ig, iters=200, tol=1e-14):
    """(grand, industry effect, country effect, residual) for one month.

    Alternating projections. Country and industry are not nested, so there is
    no closed form that removes both in one pass; the limit of alternately
    removing each margin's means is the two-way least-squares fit, and on a
    panel this dense it converges in a few dozen sweeps. The loop exits on the
    sweep-to-sweep change rather than on a fixed count, and the caller checks
    the reconstruction.
    """
    x = np.asarray(x, dtype=np.float64)
    grand = float(x.mean())
    r = x - grand
    a = np.zeros(len(x))          # accumulated industry effect
    b = np.zeros(len(x))          # accumulated country effect
    idx_i = defaultdict(list)
    idx_c = defaultdict(list)
    for k, g in enumerate(ig):
        idx_i[g].append(k)
    for k, g in enumerate(cg):
        idx_c[g].append(k)
    for _ in range(iters):
        before = r.copy()
        for ii in idx_i.values():
            m = r[ii].mean()
            a[ii] += m
            r[ii] -= m
        for ii in idx_c.values():
            m = r[ii].mean()
            b[ii] += m
            r[ii] -= m
        if float(np.max(np.abs(r - before))) < tol:
            break
    return grand, a, b, r


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--weighting", choices=["vw", "ew"], default="vw")
    ap.add_argument("--min-firms", type=int, default=2)
    ap.add_argument("--min-coverage", type=float, default=0.25)
    ap.add_argument("--min-cells", type=int, default=30)
    ap.add_argument("--nw-lag", type=int, default=3)
    ap.add_argument("--component", default="foi_do",
                    choices=["foi_do", "foi_up"],
                    help="which channel to decompose. foi_do is the one the "
                         "study reports; foi_up is run as the control.")
    ap.add_argument("--no-hash", action="store_true",
                    help="skip input hashing in the provenance block. "
                         "Recorded as skipped - see src/provenance.py.")
    args = ap.parse_args()

    for p in (est.PORTF, est.SIGNAL):
        if not os.path.exists(p):
            sys.exit(f"missing {os.path.relpath(p, config.HERE)}\n"
                     f"run: .\\run_study.ps1")

    names = ["own_lag", "industry_lag", "foi_up", "foi_do"]
    cell, country, industry, _, _ = est.load_portfolios(
        args.weighting, args.min_firms)
    sig = est.load_signal(["foi"], args.min_coverage, placebo=False)[0]
    rows = est.build_rows(cell, country, industry, sig, names, 1,
                          country_fe=True, keyed=True)[0]

    by = defaultdict(list)
    for (key, m), r in rows.items():
        c, _, ind = key.partition("_")
        by[m].append((r[1], np.asarray(r[2], dtype=np.float64), c, ind))

    j_own = names.index("own_lag")
    j_sig = names.index(args.component)
    parts = ["industry_component", "country_component", "cell_residual"]
    labels = ["own_lag"] + parts
    betas, months, worst_recon, nobs = [], [], 0.0, 0
    thin = 0
    for m in sorted(by):
        obs = by[m]
        if len(obs) < args.min_cells:
            thin += 1
            continue
        Y = np.array([o[0] for o in obs], dtype=np.float64)
        X = np.array([o[1] for o in obs], dtype=np.float64)
        cg = [o[2] for o in obs]
        ig = [o[3] for o in obs]
        x = X[:, j_sig]
        grand, a, b, e = two_way_split(x, cg, ig)
        recon = float(np.max(np.abs((grand + a + b + e) - x)))
        worst_recon = max(worst_recon, recon)
        # THE GRAND MEAN GOES NOWHERE. It is constant within the month, so it
        # is collinear with the intercept; attaching it to the industry piece
        # would hand that piece a level the intercept already carries and make
        # its coefficient a function of an arbitrary choice.
        D = np.column_stack([np.ones(len(Y)), X[:, j_own], a, b, e])
        if np.linalg.matrix_rank(D) < D.shape[1]:
            thin += 1
            continue
        beta, *_ = np.linalg.lstsq(D, Y, rcond=None)
        betas.append(beta[1:])
        months.append(m)
        nobs += len(Y)

    if worst_recon > 1e-10:
        sys.exit(f"the two-way split does not reconstruct the signal: worst "
                 f"|grand + industry + country + residual - {args.component}| "
                 f"is {worst_recon:g}. The decomposition is an identity or it "
                 f"is nothing.")
    if not betas:
        sys.exit("no month produced an estimate.")

    B = np.array(betas)

    def summarise(idx):
        out = []
        for k, nm in enumerate(labels):
            col = B[idx, k]
            mu = float(col.mean())
            se = est.newey_west(col, args.nw_lag)
            out.append({"name": nm, "mean": mu, "se": float(se),
                        "t": (mu / se) if se and se == se else float("nan")})
        return out

    allidx = list(range(len(months)))
    res = {"component": args.component, "weighting": args.weighting,
           "min_firms": args.min_firms, "min_coverage": args.min_coverage,
           "nw_lag": args.nw_lag, "months": len(months),
           "observations": nobs, "months_skipped": thin,
           "max_reconstruction_error": worst_recon,
           "identity": f"{args.component} = grand mean + industry effect + "
                       f"country effect + cell residual, within each month",
           "note": "no fixed effect is applied: a country effect would "
                   "annihilate the country piece and an industry effect the "
                   "industry piece, and the regression could not then answer "
                   "its own question. An intercept absorbs the grand mean.",
           "pooled": summarise(allidx), "by_period": {}}

    # variance shares, because a coefficient on a small piece and a
    # coefficient on a large one are not comparable as evidence
    shares = defaultdict(list)
    for m in sorted(by):
        obs = by[m]
        if len(obs) < args.min_cells:
            continue
        X = np.array([o[1] for o in obs], dtype=np.float64)
        x = X[:, j_sig]
        v = float(x.var())
        if v <= 0:
            continue
        _g, a, b, e = two_way_split(x, [o[2] for o in obs],
                                    [o[3] for o in obs])
        shares["industry_component"].append(float(a.var()) / v)
        shares["country_component"].append(float(b.var()) / v)
        shares["cell_residual"].append(float(e.var()) / v)
    res["variance_shares"] = {k: float(np.mean(v)) for k, v in shares.items()}

    print(f"{args.component}: {len(months)} months, {nobs:,} observations, "
          f"reconstruction error {worst_recon:.2e}")
    print(f"\nshare of the within-month cross-sectional variance of "
          f"{args.component}:")
    for k, v in res["variance_shares"].items():
        print(f"  {k:<22}{v:7.1%}")
    print(f"\nall three pieces in one cross-section, Fama-MacBeth, "
          f"Newey-West lag {args.nw_lag}")
    print(f"  {'piece':<22}{'coef':>12}{'se':>12}{'t':>8}")
    for c in res["pooled"]:
        print(f"  {c['name']:<22}{c['mean']:>12.5f}{c['se']:>12.5f}"
              f"{c['t']:>8.2f}")

    for lab, lo, hi in DECADES:
        idx = [i for i, m in enumerate(months) if lo <= int(m[:4]) <= hi]
        if len(idx) >= 3:
            res["by_period"][lab] = summarise(idx)
            print(f"\n  {lab}")
            for c in res["by_period"][lab]:
                print(f"    {c['name']:<20}{c['mean']:>12.5f}"
                      f"{c['t']:>8.2f}")

    # THE VERDICT, STATED BY THE MODULE RATHER THAN BY A READER. README.md
    # quotes this field; if the numbers ever move, the sentence moves with
    # them instead of being re-asserted from memory.
    g = {c["name"]: c for c in res["pooled"]}
    ind_sig = abs(g["industry_component"]["t"]) >= 1.96
    res_sig = abs(g["cell_residual"]["t"]) >= 1.96
    if ind_sig and not res_sig:
        verdict = ("the predictive content is in the piece COMMON TO AN "
                   "INDUSTRY across countries, and the cell-specific residual "
                   "does not carry it - a global cross-industry lead-lag, not "
                   "a production-network effect beyond sector")
    elif res_sig and not ind_sig:
        verdict = ("the predictive content is in the CELL-SPECIFIC residual, "
                   "which is where a production-network claim has to live - "
                   "the two-way fixed effect was over-controlling")
    elif res_sig and ind_sig:
        verdict = ("both the industry piece and the cell-specific residual "
                   "carry predictive power; the network adds something beyond "
                   "sector and sector also matters")
    else:
        verdict = ("neither the industry piece nor the cell-specific residual "
                   "is significant at the 5% level; this decomposition does "
                   "not locate the predictive content")
    res["verdict"] = verdict
    res["industry_component_significant"] = bool(ind_sig)
    res["cell_residual_significant"] = bool(res_sig)
    print(f"\nVERDICT: {verdict}")

    res["_provenance"] = provenance.record(
        os.path.abspath(__file__), [est.PORTF, est.SIGNAL],
        do_hash=not args.no_hash)
    path, variant, tag = provenance.result_path("signal_decomposition", ap,
                                                args)
    res["variant"] = variant
    if tag:
        print(f"\n  NON-DEFAULT SPECIFICATION: {tag}")
        print("  -> results/variants/, so the default result is not replaced.")
    config.write_json(res, path, indent=2, allow_nan=True)
    print(f"\nwrote {os.path.relpath(path, config.RESULTS_DIR)}")


if __name__ == "__main__":
    main()
