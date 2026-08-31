"""Is the customer effect a currency effect? - on the SAME cell-months.

THE CONFOUND
------------
Everything in the headline is in USD. The country x month fixed effect absorbs
a cell's OWN country's FX move at t exactly - every cell in a country shares a
currency, so the group mean removes it. What it does NOT absorb is the LAGGED
FX moves of a cell's PARTNER countries, and those are precisely what
`foi_do(t-1)` is built from: a linkage-weighted average of foreign cells'
returns, each carrying its own currency's move against the dollar. Customer
mixes differ across industries inside a country, so that basket differs across
cells within a country-month and survives the fixed effect.

A pure FX-exposure story therefore predicts a positive `foi_do` with no
production-network content at all, and it even predicts the direction, since a
firm invoices in its customers' currency. DEF-062 called currency "a confound
aligned with the treatment". It was never tested, because until REV-013 no
downstream module could read the local-currency panel `build_cell_returns.py`
had been able to write since REV-006.

THE TRAP THIS MODULE EXISTS FOR
-------------------------------
The local-currency panel is not the USD panel with the currency taken out. It
is a DIFFERENT SAMPLE: a firm with no `ret_local` is dropped, so the local
panel holds 508,118 cell-months against the USD panel's 509,938, and the
estimable rows differ again after listwise deletion on the signal.

So a coefficient that moves between numeraires has two candidate explanations,
and running the two side by side cannot tell them apart:

  1. the FX content of the signal was doing some of the work, or
  2. the cell-months present in one panel and not the other were.

The second is a statement about composition and has nothing to do with
currency. This module intersects the two keyed builds and re-estimates BOTH on
the shared rows - same cells, same months, one difference: the numeraire the
returns and the signal are denominated in. That is the only version of this
comparison that means anything, and it is the discipline
`same_sample_decomposition.py` already applies to `dom` and `fsi`.

WHAT IT CANNOT SETTLE
---------------------
Stripping the currency from the signal removes the FX channel; it does not
prove the remainder is a production network. It rules out one alternative -
the one aligned with the treatment - and leaves the others where they were.

Usage
-----
    python src/study/numeraire_comparison.py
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

_spec = importlib.util.spec_from_file_location(
    "estimate_l1_given_l0", os.path.join(HERE, "estimate_l1_given_l0.py"))
est = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(est)

# The two fixed-effect regimes the study reports, and the L0 prefix each one
# leaves in the design. Taken from the estimator's own table rather than
# written out again - a rule implemented twice is one edit away from
# disagreeing with itself (DEF-078).
# `country_fe` is TRUE for both and is not a free parameter here: the
# comparison is between numeraires, and the no-fixed-effect specification
# carries a `country_lag` that a numeraire change moves for reasons that have
# nothing to do with the network. The first version carried `country_fe` in
# this table anyway while `build` and `fit` hardcoded True, so a third entry
# with `country_fe=False` would have been LABELLED as such and ESTIMATED with
# the effect - DEF-078's shape, in the file whose header says it is avoiding
# DEF-078's shape. The key is gone; the constant is asserted below.
REGIMES = (("fe", dict(industry_fe=False)),
           ("fe_industry_fe", dict(industry_fe=True)))
COUNTRY_FE = True


def paths_for(numeraire):
    tag = "" if numeraire == "usd" else f"numeraire={numeraire}"
    return (provenance.variant_data_path(est.PORTF, tag),
            provenance.variant_data_path(est.SIGNAL, tag))


def build(numeraire, kw, args):
    portf, signal = paths_for(numeraire)
    cell, country, industry, _, _ = est.load_portfolios(
        args.weighting, args.min_firms, path=portf)
    sig = est.load_signal(["foi"], args.min_coverage, placebo=False,
                          path=signal)[0]
    names = est.L0_PREFIX[(COUNTRY_FE, bool(kw["industry_fe"]))] + \
        ["foi_up", "foi_do"]
    rows, _drop = est.build_rows(cell, country, industry, sig, names, 1,
                                 country_fe=COUNTRY_FE, keyed=True,
                                 industry_fe=kw["industry_fe"])
    return rows, names


def fit(rows, names, kw, args):
    return est.fama_macbeth(list(rows), names, args.nw_lag, args.min_cells,
                            COUNTRY_FE, industry_fe=kw["industry_fe"])


def pick(res):
    g = {c["name"]: c for c in res["coefs"]}
    return {k: {"mean": g[k]["mean"], "se": g[k]["se"], "t": g[k]["t"]}
            for k in ("foi_up", "foi_do") if k in g}


def line(tag, res):
    p = pick(res)
    cells = "".join(f"{p[k]['mean']:>11.5f} ({p[k]['t']:>5.2f})"
                    for k in ("foi_up", "foi_do"))
    print(f"    {tag:<34}{cells}   n={res['total_obs']:,}")


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--weighting", choices=["vw", "ew"], default="vw")
    ap.add_argument("--min-firms", type=int, default=2)
    ap.add_argument("--min-coverage", type=float, default=0.25)
    ap.add_argument("--nw-lag", type=int, default=3)
    ap.add_argument("--min-cells", type=int, default=30)
    ap.add_argument("--no-hash", action="store_true",
                    help="skip input hashing in the provenance block. "
                         "Recorded as skipped - see src/provenance.py.")
    args = ap.parse_args()

    inputs = []
    for n in ("usd", "local"):
        for p in paths_for(n):
            if not os.path.exists(p):
                sys.exit(
                    f"missing {os.path.relpath(p, config.HERE)}\n"
                    + ("run: .\\run_study.ps1" if n == "usd" else
                       "run: .\\py.ps1 src\\study\\build_cell_returns.py "
                       "--numeraire local, then the same for "
                       "build_network_signal.py"))
            inputs.append(p)

    out = {"weighting": args.weighting, "min_firms": args.min_firms,
           "min_coverage": args.min_coverage, "nw_lag": args.nw_lag,
           "min_cells_per_month": args.min_cells,
           "question": "does the customer coefficient survive denominating "
                       "the returns AND the network signal in local currency, "
                       "on the cell-months both panels share?",
           "regimes": {}}

    for label, kw in REGIMES:
        ru, nu = build("usd", kw, args)
        rl, nl = build("local", kw, args)
        # NOT `assert nu == nl`. That was the first version, and it could not
        # fire: both name lists are derived from the same `kw` three lines
        # apart, so they are equal by construction - a tautology dressed as a
        # cross-panel check, and stripped entirely under `python -O`.
        #
        # The hazard it LOOKED like it covered is real and was unguarded: if
        # the local signal file is missing a component's columns,
        # `load_signal` omits it silently and `build_rows` counts the rows
        # away under `missing:foi_do`, leaving a comparison between a full
        # panel and an empty one. Row counts are the thing to check, and they
        # are checked. REV-013.
        if not ru or not rl:
            sys.exit(f"{label}: one numeraire produced no usable rows "
                     f"(usd {len(ru):,}, local {len(rl):,}). The most likely "
                     f"cause is a signal file built for one direction or one "
                     f"component only - see the `missing:` counters that "
                     f"build_rows prints.")
        thin = min(len(ru), len(rl)) / max(len(ru), len(rl))
        if thin < 0.5:
            sys.exit(f"{label}: the two numeraires differ by more than half "
                     f"their rows (usd {len(ru):,}, local {len(rl):,}). That "
                     f"is a difference in panel CONSTRUCTION, not in "
                     f"currency, and the same-sample comparison below would "
                     f"be reporting it as one.")
        common = sorted(set(ru) & set(rl))
        if not common:
            sys.exit(f"{label}: the two numeraires share no cell-months.")
        print(f"\n{label}   usd {len(ru):,}  local {len(rl):,}  "
              f"common {len(common):,}")
        print(f"    {'specification':<34}{'foi_up':>19}{'foi_do':>19}")
        fu = fit(ru.values(), nu, kw, args)
        fl = fit(rl.values(), nl, kw, args)
        su = fit([ru[k] for k in common], nu, kw, args)
        sl = fit([rl[k] for k in common], nl, kw, args)
        line("USD, full sample", fu)
        line("local, full sample", fl)
        line("USD, SAME sample", su)
        line("local, SAME sample", sl)

        # THE NUMBER THIS MODULE IS FOR, and it is the SAME-SAMPLE pair.
        # Subtracting the two full-sample rows mixes the numeraire with the
        # composition, which is the whole mistake this file exists to
        # prevent - and both pairs sit in the table above, so the wrong
        # subtraction is one glance away.
        a = pick(su)["foi_do"]["mean"]
        b = pick(sl)["foi_do"]["mean"]
        # A RATIO IS THE WRONG STATISTIC FOR A SIGNED COEFFICIENT, and this
        # one is rostered in check [11] and quoted in README. With a = -0.010
        # and b = -0.005 the coefficient has RISEN by 0.005 and `b/a - 1`
        # reports -50%. foi_do is positive in every committed run, but the
        # two-way arm sits at 0.0223 and a variant can reach zero. The
        # difference is always right; the percentage is reported only when
        # the base is positive, and is null otherwise. REV-013.
        diff = b - a
        chg = (b / a - 1.0) if a > 0 else None
        print(f"    foi_do change from USD to local, holding the sample "
              f"fixed: {diff:+.5f}"
              + (f" ({chg:+.1%})" if chg is not None else
                 "  (no percentage: the USD coefficient is not positive)"))
        out["regimes"][label] = {
            "n_usd": len(ru), "n_local": len(rl), "n_common": len(common),
            "usd_full": pick(fu), "local_full": pick(fl),
            "usd_same": pick(su), "local_same": pick(sl),
            "foi_do_change_same_sample": chg,
            "foi_do_difference_same_sample": diff,
            "usd_same_obs": su["total_obs"], "local_same_obs": sl["total_obs"],
        }

    # THE VERDICT, STATED BY THE MODULE. README quotes this field rather than
    # a sentence written from memory. It is deliberately phrased around the
    # SAME-SAMPLE pair and around 1.96, the threshold this study uses
    # everywhere.
    v = []
    for label, r in out["regimes"].items():
        u = r["usd_same"]["foi_do"]
        l = r["local_same"]["foi_do"]
        v.append(
            f"{label}: on the {r['usd_same_obs']:,} shared cell-months the "
            f"two fits actually used - {r['n_common']:,} intersect, and the "
            f"country effect drops singleton country-months from both - "
            "foi_do is "
            f"{u['mean']:.4f} (t {u['t']:.2f}) in USD and {l['mean']:.4f} "
            f"(t {l['t']:.2f}) in local currency - "
            + ("both clear 1.96" if min(abs(u['t']), abs(l['t'])) >= 1.96
               else "neither clears 1.96"
               if max(abs(u['t']), abs(l['t'])) < 1.96
               else ("only the LOCAL one clears 1.96"
                     if abs(l['t']) >= 1.96 else
                     "only the USD one clears 1.96"))
            + "; stripping the currency moves it "
            + (f"{r['foi_do_change_same_sample']:+.1%}"
               if r['foi_do_change_same_sample'] is not None
               else f"by {r['foi_do_difference_same_sample']:+.5f}"))
    out["verdict"] = "  |  ".join(v)
    print("\nVERDICT")
    for x in v:
        print("  " + x)

    out["_provenance"] = provenance.record(
        os.path.abspath(__file__), inputs, do_hash=not args.no_hash)
    tag, variant = provenance.variant_tag(ap, args, ignore={"no_hash"})
    out["variant"] = variant or None
    p = (os.path.join(config.RESULTS_DIR, "variants",
                      "numeraire_comparison__" + tag + ".json") if tag
         else os.path.join(config.RESULTS_DIR, "numeraire_comparison.json"))
    if tag:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        print(f"\n  NON-DEFAULT SPECIFICATION: {tag}")
    config.write_json(out, p, indent=2, allow_nan=True)
    print(f"\nwrote {os.path.basename(p)}")


if __name__ == "__main__":
    main()
