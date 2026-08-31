"""Does the customer channel survive its own siblings - on the SAME cell-months?

`foi` is the cross-country, cross-industry component of the network, and the
only one orthogonal to both L0 controls. The other two are not: `dom` is same
country, other industry, and `fsi` is other country, same industry. The
estimator's docstring names adding them as the test that separates a network
effect from a country or sector bet.

The trap this module exists for
-------------------------------
Adding regressors also SHRINKS the sample. Listwise deletion on five names
keeps 332,191 cell-months; on nine it keeps 255,972. So a coefficient that
falls when `dom` and `fsi` are added has two candidate explanations, and the
run that adds them cannot tell them apart:

  1. the new regressors took content that was really theirs, or
  2. the 76,219 dropped cell-months were the ones carrying the result.

The second is a statement about composition and has nothing to do with the
controls. Reporting the fall without ruling it out would be comparing two
samples and calling it a comparison of two specifications.

So the baseline is re-estimated on the ENLARGED specification's exact sample.
Same rows, same months, one difference: the extra regressors. That is the only
version of this comparison that means anything.

It runs under both country controls, because which one is used changes the
answer - see OBS-016.

Usage
-----
    python src/study/same_sample_decomposition.py
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import config                                    # noqa: E402
import provenance                                # noqa: E402

# Imported by PATH rather than as a package: `src/` has no __init__.py and the
# estimator inserts its own parent on sys.path at import time. Importing it
# gives this module the SAME build_rows and the SAME fama_macbeth the headline
# table came from. A second implementation of either would make this file a
# test of itself.
_spec = importlib.util.spec_from_file_location(
    "estimate_l1_given_l0", os.path.join(HERE, "estimate_l1_given_l0.py"))
est = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(est)



def names_for(comps, country_fe):
    base = (["own_lag", "industry_lag"] if country_fe
            else ["own_lag", "country_lag", "industry_lag"])
    return base + [f"{c}_{d}" for c in comps for d in ("up", "do")]


def fit(rows, names, country_fe, nw_lag, min_cells):
    return est.fama_macbeth(list(rows), names, nw_lag, min_cells, country_fe)


def pick(res, keep=("foi_up", "foi_do")):
    g = {c["name"]: c for c in res["coefs"]}
    return {k: {"mean": g[k]["mean"], "t": g[k]["t"]} for k in keep if k in g}


def line(tag, res):
    p = pick(res)
    cells = "".join(f"{p[k]['mean']:>10.4f} ({p[k]['t']:>5.2f})"
                    for k in ("foi_up", "foi_do"))
    print(f"  {tag:<32}{cells}   n={res['total_obs']:,}")


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--weighting", choices=["vw", "ew"], default="vw")
    ap.add_argument("--min-firms", type=int, default=2)
    ap.add_argument("--min-coverage", type=float, default=0.25)
    ap.add_argument("--nw-lag", type=int, default=3)
    ap.add_argument("--min-cells", type=int, default=30)
    ap.add_argument("--no-hash", action="store_true",
                    help="skip input hashing in the provenance block.")
    args = ap.parse_args()

    for p in (est.PORTF, est.SIGNAL):
        if not os.path.exists(p):
            sys.exit(f"missing {os.path.relpath(p, config.HERE)}\n"
                     f"run: .\\run_study.ps1")

    cell, country, industry, thin, stale = est.load_portfolios(
        args.weighting, args.min_firms)
    sig1 = est.load_signal(["foi"], args.min_coverage, placebo=False)[0]
    sig3 = est.load_signal(["foi", "dom", "fsi"], args.min_coverage,
                           placebo=False)[0]

    out = {"weighting": args.weighting, "min_firms": args.min_firms,
           "min_coverage": args.min_coverage, "nw_lag": args.nw_lag,
           "regimes": {}}
    for fe in (False, True):
        regime = "country_month_fe" if fe else "country_lag_control"
        n1, n3 = names_for(["foi"], fe), names_for(["foi", "dom", "fsi"], fe)
        r1, _ = est.build_rows(cell, country, industry, sig1, n1,
                               country_fe=fe, keyed=True)
        r3, _ = est.build_rows(cell, country, industry, sig3, n3,
                               country_fe=fe, keyed=True)
        common = sorted(set(r1) & set(r3))
        if not common:
            sys.exit("the two specifications share no cell-months, so there "
                     "is nothing to compare. A signal file built for one "
                     "component only will do this.")
        print(f"\n{'COUNTRY-MONTH FE' if fe else 'COUNTRY-LAG CONTROL'}"
              f"   foi-only {len(r1):,}  +dom+fsi {len(r3):,}  "
              f"common {len(common):,}")
        print(f"  {'specification':<32}{'foi_up':>18}{'foi_do':>18}")
        full = fit(r1.values(), n1, fe, args.nw_lag, args.min_cells)
        same = fit([r1[k] for k in common], n1, fe, args.nw_lag,
                   args.min_cells)
        both = fit([r3[k] for k in common], n3, fe, args.nw_lag,
                   args.min_cells)
        line("foi only, full sample", full)
        line("foi only, SAME sample", same)
        line("+ dom + fsi, same sample", both)
        # The fall that matters is SAME -> BOTH. Printing it rather than
        # leaving it to the reader, because the full-sample number sits in the
        # same table and subtracting the wrong pair is the whole mistake this
        # module exists to prevent.
        b0, s0 = pick(both)["foi_do"]["mean"], pick(same)["foi_do"]["mean"]
        d = (b0 / s0 - 1.0) if s0 else float("nan")
        print(f"  foi_do change from adding dom and fsi, holding the sample "
              f"fixed: {d:+.1%}")
        # BY PERIOD, on the same intersection. The pooled row can hide a
        # reversal inside one decade, and this study already has one:
        # `foi_up` is insignificant pooled under every specification but
        # reaches t = 2.45 in 1996-2004 when `dom` and `fsi` are added on
        # that run's own (smaller) sample. Estimating the periods on the
        # INTERSECTION is what says whether that is the regressors or the
        # 76,219 cell-months the enlarged specification drops.
        periods = {}
        print(f"  {'by period, same sample':<32}{'foi_up':>18}{'foi_do':>18}")
        for lo, hi in ((1996, 2004), (2005, 2014), (2015, 2024)):
            keys = [k for k in common if lo <= int(k[1][:4]) <= hi]
            if not keys:
                continue
            ps = fit([r1[k] for k in keys], n1, fe, args.nw_lag,
                     args.min_cells)
            pb = fit([r3[k] for k in keys], n3, fe, args.nw_lag,
                     args.min_cells)
            line(f"  {lo}-{hi}  foi only", ps)
            line(f"  {lo}-{hi}  + dom + fsi", pb)
            periods[f"{lo}-{hi}"] = {"foi_only_same_sample": pick(ps),
                                     "with_dom_fsi_same_sample": pick(pb)}
        out["regimes"][regime] = {
            "by_period_same_sample": periods,
            "n_foi_only": len(r1), "n_with_dom_fsi": len(r3),
            "n_common": len(common),
            "foi_only_full_sample": pick(full),
            "foi_only_same_sample": pick(same),
            "with_dom_fsi_same_sample": pick(both),
            "foi_do_relative_change": d,
            "all_coefficients_same_sample": {
                c["name"]: {"mean": c["mean"], "t": c["t"]}
                for c in both["coefs"]}}

    out["note"] = ("every `same_sample` row is estimated on the intersection "
                   "of the two specifications' cell-months, so the only "
                   "difference between the second and third rows of each "
                   "block is the regressors. The full-sample row is printed "
                   "for reference and must NOT be differenced against the "
                   "third.")
    out["_provenance"] = provenance.record(
        os.path.abspath(__file__), [est.PORTF, est.SIGNAL],
        do_hash=not args.no_hash)
    path, variant, tag = provenance.result_path("same_sample_decomposition", ap, args)
    out["variant"] = variant
    if tag:
        print(f"\n  NON-DEFAULT SPECIFICATION: {tag}")
        print("  -> results/variants/, so the default result is not "
              "replaced.")
    config.write_json(out, path, indent=2, allow_nan=True)
    print(f"\nwrote {os.path.relpath(path, config.RESULTS_DIR)}")


if __name__ == "__main__":
    main()
