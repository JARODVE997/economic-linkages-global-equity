"""Did the cross-section growing from 809 cells to 2,066 kill the signal?

The customer channel is 0.109 (t 4.98) in 1996-2004 and 0.020 (t 1.26) in
2015-2024, and OBS-010 named three candidate explanations without testing any:
a small-sample or microstructure artefact in the early period, the channel
being arbitraged away, or DILUTION - the cross-section grew two and a half
times and the cells it grew into are thin, small and noisy, so the regression
is estimating the same thing through more static.

This module tests the third one, and only the third one.

The test
--------
Dilution is a claim about WHICH CELLS are in the late cross-section. If it is
right, restricting the late period to the cells that carried the early result
should bring the coefficient back. So:

    core   = cells occupied for at least `--core-months` cell-months in
             1996-2004 - the cross-section that existed when the signal did
    test   = re-estimate every period on `core` only

Restricting the sample also REMOVES observations, which widens standard errors.
So a coefficient that rises on the core cells while its t-statistic does not is
weak evidence, and the t-statistic is reported next to the observation count
for that reason.

The control that makes it a test rather than a story
-----------------------------------------------------
Any restriction shrinks the cross-section, and a smaller cross-section can move
a Fama-MacBeth estimate for reasons that have nothing to do with which cells
were kept - fewer observations per month, a different effective weighting, more
influence per cell. So EVERY period is also estimated on `--draws` RANDOM
subsets of its own cross-section, each the same size as that period's core
subset, and the core estimate is reported against that distribution.

The control ran on the late period only in the first version, on the reasoning
that the late period is where the question is live. The first run refuted that:
the largest core-vs-all gap turned up in 2005-2014, which had no control to
read it against. A comparison reported for one period and controlled for
another is not a comparison.

If the core estimate sits inside the random distribution, the restriction did
nothing that shrinking the cross-section at random would not have done, and
dilution is not supported. A test whose result cannot be distinguished from
its own size effect is not a test - this repository has already logged one of
those (DEF-073).

Usage
-----
    python src/study/dilution_test.py
    python src/study/dilution_test.py --core-months 60 --draws 200
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import sys
import zlib
from collections import Counter, defaultdict

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import config                                    # noqa: E402
import provenance                                # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "estimate_l1_given_l0", os.path.join(HERE, "estimate_l1_given_l0.py"))
est = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(est)

PERIODS = ((1996, 2004), (2005, 2014), (2015, 2024))


def core_set(keys, min_months):
    """Cells with at least `min_months` cell-months among `keys`.

    Counted on the keys that are ACTUALLY IN THE REGRESSION, not on cells that
    merely exist in the portfolio file: a cell whose lagged signal is always
    missing never contributed to the early result and has no business defining
    the cross-section that did. Factored out so the rule can be tested without
    a 90 MB panel - the rest of this module cannot be, and saying so is better
    than a test that loads nothing and asserts nothing.
    """
    n = Counter(c for c, _ in keys)
    return {c for c, k in n.items() if k >= min_months}


def pick(res, keep=("foi_up", "foi_do")):
    if not res or res.get("empty"):
        return None
    g = {c["name"]: c for c in res["coefs"]}
    return {k: {"mean": g[k]["mean"], "t": g[k]["t"]} for k in keep if k in g}


def fit(rows, names, nw_lag, min_cells):
    return est.fama_macbeth(list(rows), names, nw_lag, min_cells,
                            country_fe=True)


def line(tag, res, n):
    p = pick(res)
    if p is None:
        print(f"  {tag:<40}{'NOTHING ESTIMATED':>36}")
        return
    print(f"  {tag:<40}"
          + "".join(f"{p[k]['mean']:>10.4f} ({p[k]['t']:>5.2f})"
                    for k in ("foi_up", "foi_do"))
          + f"   n={n:,}")


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--weighting", choices=["vw", "ew"], default="vw")
    ap.add_argument("--min-firms", type=int, default=2)
    ap.add_argument("--min-coverage", type=float, default=0.25)
    ap.add_argument("--nw-lag", type=int, default=3)
    ap.add_argument("--min-cells", type=int, default=30)
    ap.add_argument("--core-months", type=int, default=36,
                    help="a cell joins the core set if it has at least this "
                         "many cell-months in 1996-2004. 36 of a possible 107 "
                         "is three years; the sensitivity to it is reported.")
    ap.add_argument("--draws", type=int, default=200,
                    help="random size-matched subsets of the late "
                         "cross-section, the control the core estimate is "
                         "read against.")
    ap.add_argument("--seed", type=int, default=20260824,
                    help="fixed so the random control is reproducible. A "
                         "control drawn from a fresh seed each run is a "
                         "control nobody can check.")
    ap.add_argument("--no-hash", action="store_true")
    args = ap.parse_args()

    for p in (est.PORTF, est.SIGNAL):
        if not os.path.exists(p):
            sys.exit(f"missing {os.path.relpath(p, config.HERE)}\n"
                     f"run: .\\run_study.ps1")

    cell, country, industry, thin, stale = est.load_portfolios(
        args.weighting, args.min_firms)
    sig = est.load_signal(["foi"], args.min_coverage, placebo=False)[0]
    names = ["own_lag", "industry_lag", "foi_up", "foi_do"]
    rows, _ = est.build_rows(cell, country, industry, sig, names,
                             country_fe=True, keyed=True)

    by_period = {f"{lo}-{hi}": [k for k in rows
                                if lo <= int(k[1][:4]) <= hi]
                 for lo, hi in PERIODS}

    # THE CORE SET. Counted on cell-months that are actually IN THE
    # REGRESSION, not on cells that merely existed: a cell present in the
    # portfolio file but always missing its lagged signal never contributed
    # to the early result and has no business defining the cross-section
    # that did.
    early = Counter(c for c, _ in by_period["1996-2004"])
    core = core_set(by_period["1996-2004"], args.core_months)
    print(f"core set: {len(core):,} cells with >={args.core_months} "
          f"cell-months in 1996-2004 "
          f"(of {len(early):,} that appear at all)")

    out = {"core_months": args.core_months, "draws": args.draws,
           "seed": args.seed, "core_cells": len(core),
           "early_cells_any": len(early), "periods": {}}
    print(f"\n  {'sample':<40}{'foi_up':>18}{'foi_do':>18}")
    for lab, keys in by_period.items():
        ck = [k for k in keys if k[0] in core]
        full = fit([rows[k] for k in keys], names, args.nw_lag,
                   args.min_cells)
        cor = fit([rows[k] for k in ck], names, args.nw_lag, args.min_cells)
        line(f"{lab}  all cells", full, len(keys))
        line(f"{lab}  core cells only", cor, len(ck))
        out["periods"][lab] = {"n_all": len(keys), "n_core": len(ck),
                               "all_cells": pick(full),
                               "core_cells": pick(cor),
                               "distinct_cells_all":
                                   len({c for c, _ in keys}),
                               "distinct_cells_core":
                                   len({c for c, _ in ck})}

    # THE SIZE-MATCHED RANDOM CONTROL, on every period. Each period's control
    # is drawn from ITS OWN cross-section at ITS OWN core size, because the
    # question "did keeping these cells do anything keeping any cells of the
    # same number would not" is a different question in each decade.
    out["random_control"] = {}
    print(f"\nRANDOM CONTROL  {args.draws} size-matched subsets per period, "
          f"seed {args.seed}")
    print(f"  {'period':<12}{'core foi_do':>13}{'core t':>9}"
          f"{'random mean':>13}{'5th':>9}{'95th':>9}{'core pctile':>13}")
    for lab, keys in by_period.items():
        # MATCHED ON OBSERVATIONS, NOT ON CELL COUNT. `k_core` counted
        # distinct CELLS in the first version. Core cells are selected for
        # having >=36 cell-months, so they are long-lived by construction and
        # a uniform draw of the same COUNT carried 10-24% fewer cell-months -
        # a noisier estimate, a wider band, and a core value that sits inside
        # it more easily. The match is now on cell-months. REV-008.
        #
        # THE SECOND HALF OF THAT FIX WAS ATTEMPTED AND ABANDONED, and this
        # comment claimed for a while that it had succeeded: it said the draw
        # now samples the COMPLEMENT and that the two sets "share no cells",
        # fifteen lines above the code that samples the whole period and the
        # comment explaining why it must. A reader who stopped at the first
        # comment would have read the reported percentiles as an independent
        # null; they are not one, and the measured overlap below says so.
        # See the block at the draw itself. DEF-093.
        per_cell = defaultdict(int)
        for c, _ in keys:
            per_cell[c] += 1
        core_here = sorted({c for c, _ in keys if c in core})
        pool = sorted(per_cell)
        n_core_obs = sum(per_cell[c] for c in core_here)
        if len(core_here) < 2 or len(pool) <= len(core_here):
            why = ("fewer than two core cells" if len(core_here) < 2
                   else "the period has no cells outside the core set")
            print(f"  {lab}: no random control ({why})")
            out["random_control"][lab] = {"not_run": why}
            continue
        # DRAWN FROM THE WHOLE PERIOD, NOT FROM THE COMPLEMENT, and the
        # attempt to do otherwise is worth recording. A disjoint control -
        # sampling only NON-core cells - is the sharper test and it is
        # infeasible here: the core cells hold the majority of every period's
        # cell-months (59,489 of 64,577 in 1996-2004), so the complement
        # cannot reach a matched size at all. Drawing from the full pool means
        # each subset overlaps the core set, which can only pull the random
        # estimate TOWARD the core estimate and so makes the comparison
        # CONSERVATIVE - it understates any real difference. The overlap is
        # measured and reported rather than left for a reader to infer.
        # A STREAM PER PERIOD, FROM A STABLE HASH. Seeding inside the loop
        # is right, and seeding all three periods from the SAME value made the
        # "200 subsets per period" three correlated controls rather than three
        # independent ones - so the period label is folded into the seed.
        #
        # It was folded in with the BUILT-IN `hash()`, which Python randomises
        # per process for `str` unless `$PYTHONHASHSEED` is set. Nothing here
        # sets it. So `--seed` did not fix the stream, this module's headline
        # statistic moved on every run, and the file recorded a seed that
        # could not reproduce it - the exact failure its own `--seed` help
        # text says the flag exists to prevent, and the one thing check [9]
        # cannot see, because that check compares input and script digests,
        # not numbers. Measured across three runs of the shipped code the
        # 2015-2024 percentile came out 83.5, 77.5 and 78.5; under two fixed
        # values of $PYTHONHASHSEED a period's percentile moved from the
        # 100th to the 70th, which is across the decision rule this module
        # prints four lines below. `zlib.crc32` is stable across processes,
        # versions and platforms. DEF-093.
        rng = np.random.default_rng(
            [args.seed, zlib.crc32(lab.encode()) % (2 ** 32)])
        draws, overlaps = [], []
        core_set_here = set(core_here)
        for _ in range(args.draws):
            perm = rng.permutation(len(pool))
            pickset, got = set(), 0
            for j in perm:
                c = pool[j]
                pickset.add(c)
                got += per_cell[c]
                if got >= n_core_obs:
                    break
            # ON CELL-MONTHS, like the match and like the estimator's own
            # weighting. Measuring it on CELLS understated the overlap by
            # 5-18 points, in the direction that made the control look more
            # independent than it is - the same cells-vs-cell-months error
            # DEF-086 fixed in the matching and did not carry into its own
            # diagnostic. DEF-088.
            ov = sum(per_cell[c] for c in pickset & core_set_here)
            overlaps.append(ov / max(got, 1))
            r = fit([rows[k] for k in keys if k[0] in pickset], names,
                    args.nw_lag, args.min_cells)
            p = pick(r)
            if p:
                draws.append((p["foi_do"]["mean"], p["foi_do"]["t"]))
        if not draws:
            print(f"  {lab}: no random control (every draw failed to "
                  f"estimate)")
            out["random_control"][lab] = {"not_run": "no draw estimated"}
            continue
        m = np.array([d[0] for d in draws])
        t = np.array([d[1] for d in draws])
        obs = out["periods"][lab]["core_cells"]
        # THE GUARD AND THE DEREFERENCE HAVE TO AGREE. `pct` was guarded on
        # `obs` being truthy and the print two lines below subscripted it
        # anyway, so the one state the guard exists for - a core-cell fit that
        # returned nothing, which `fama_macbeth` signals with `{"empty": True}`
        # - raised `TypeError` and wrote no artefact at all. Reachable with
        # `--core-months 100` or a high `--min-cells`: the period keeps two or
        # more core cells, so the earlier `not_run` branch does not fire, and
        # the fit still comes back empty. Guarded once, above both. REV-012.
        if not obs or "foi_do" not in obs:
            print(f"  {lab}: no random control (the core-cell fit for this "
                  f"period returned nothing to compare against)")
            out["random_control"][lab] = {
                "not_run": "the core-cell estimate for this period is empty"}
            continue
        pct = float((m < obs["foi_do"]["mean"]).mean())
        print(f"  {lab:<12}{obs['foi_do']['mean']:>13.4f}"
              f"{obs['foi_do']['t']:>9.2f}{m.mean():>13.4f}"
              f"{np.percentile(m, 5):>9.4f}{np.percentile(m, 95):>9.4f}"
              f"{pct:>12.0%}")
        out["random_control"][lab] = {
            "n_draws": len(draws),
            "matched_on": "cell-months",
            "core_cell_months": int(n_core_obs),
            "core_cells": len(core_here),
            "drawn_from": "all cells in the period",
            "cells_in_period": len(pool),
            "mean_overlap_with_core": float(np.mean(overlaps)),
            "note": ("a disjoint control is infeasible: the core cells hold "
                     "most of every period's cell-months, so the complement "
                     "cannot reach a matched size. The overlap makes this "
                     "comparison conservative."),
            "foi_do_mean": float(m.mean()),
            "foi_do_p5": float(np.percentile(m, 5)),
            "foi_do_p95": float(np.percentile(m, 95)),
            "t_mean": float(t.mean()),
            "t_p5": float(np.percentile(t, 5)),
            "t_p95": float(np.percentile(t, 95)),
            "core_percentile": pct}
    print("  A core estimate INSIDE its own random band did nothing that "
          "shrinking the")
    print("  cross-section at random would not also have done, and is not "
          "evidence of")
    print("  dilution. Only a core estimate ABOVE the 95th percentile is.")

    out["note"] = ("tests ONLY the dilution explanation from OBS-010 - that "
                   "the late cross-section is diluted by cells the early one "
                   "did not have. It says nothing about the other two "
                   "candidates (early-sample artefact, arbitrage), which "
                   "remain untested.")
    out["_provenance"] = provenance.record(
        os.path.abspath(__file__), [est.PORTF, est.SIGNAL],
        do_hash=not args.no_hash)
    path, variant, tag = provenance.result_path("dilution_test", ap, args)
    out["variant"] = variant
    if tag:
        print(f"\n  NON-DEFAULT SPECIFICATION: {tag}")
        print("  -> results/variants/, so the default result is not "
              "replaced.")
    config.write_json(out, path, indent=2, allow_nan=True)
    print(f"\nwrote {os.path.relpath(path, config.RESULTS_DIR)}")


if __name__ == "__main__":
    main()
