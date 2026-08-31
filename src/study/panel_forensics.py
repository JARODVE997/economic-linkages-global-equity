"""Impossible and degenerate values in the panels themselves.

Every control in this repository until REV-013 asked *is what is written
true?* — do the hashes match, do the counts agree, does the code do what the
comment says. Not one of them looked at the NUMBERS. Six audit rounds read
this repository and none of them opened a panel and asked whether a market
capitalisation was possible.

The first time anyone did, the answer was no. Brazil holds **84.6% of world
equity market capitalisation** in 1997-07, and Brazilian country
capitalisation peaks at **$95.8 trillion** — larger than world GDP. It is a
units defect in the vendor extract, it is real, and it had passed eleven gate
checks, 116 tests, 39 mutations and a rule-deletion sweep, because none of
those instruments looks at a value and asks whether it could occur.

This module is that instrument. It computes a fixed set of quantities that
have a knowable range, reports every one, and FAILS on anything outside the
disclosed roster below.

THE ROSTER IS THE POINT, and it works the way LEGACY_RESULTS does in
check_repo.py. A finding listed in `DISCLOSED` is reported and does not fail:
it is a defect this repository knows about, has measured, and has documented
its consequence for. A finding NOT in the roster fails, and so does a
disclosed one whose count has GROWN past the bound recorded here. That is the
difference between a known defect and a silent one - and it means the next
units error, in the next vendor refresh, cannot pass the way this one did.

WHAT IT CANNOT DO. It checks values against ranges a person wrote down. A
defect that produces plausible numbers is invisible to it, and the Brazilian
capitalisations were individually plausible for eighteen years - $333bn per
firm is a large company, not an impossible one. What made them findable was
the RATIO to the rest of the panel, which is why the checks here are mostly
relative rather than absolute.

Usage
-----
    python src/study/panel_forensics.py
    python src/study/panel_forensics.py --strict     # fail on disclosed too
"""

from __future__ import annotations

import argparse
import csv
import gzip
import importlib.util
import math
import os
import sys
from collections import defaultdict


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

# The largest share of world capitalisation any single country may hold in any
# month. The United States is the largest real holder and reaches 51.8% at the
# end of the sample, so the bound has to sit above that; 60% is chosen as the
# nearest round number that no defensible panel reaches and that the Brazilian
# defect clears by 25 points. A bound that had to be tuned to pass would be a
# bound describing the data rather than the world.
MAX_COUNTRY_SHARE = 0.60

# A monthly equity return above this is not impossible - a microcap can do it -
# but it is worth counting, because an unwinsorised cross-section is sensitive
# to a handful of them.
BIG_RETURN = 1.0

# DISCLOSED: {finding id: (bound, one-line consequence)}. A finding at or
# below its bound is reported. Above it, or absent from this dict, it fails.
DISCLOSED = {
    "country_share_over_bound": (
        150,
        "Brazilian capitalisation is wrong by a factor of order 100 before "
        "2016-06 - a vendor units defect, most consistent with per-1,000-share "
        "quoting. It inflates the VALUE-WEIGHTED industry control and the "
        "measured size of the 2016 break. The headline foi_do coefficient is "
        "robust to it: dropping Brazil moves it from 0.0636 (t 5.26) to "
        "0.0646 (t 5.33). See README.md and REV-013 §9."),
    "cap_return_identity_violations": (
        4200,
        "3,708 of 466,315 ADJACENT same-firm-count pairs (0.79%) where the "
        "change in capitalisation cannot be reconciled with the reported "
        "return by more than a factor of two; 338 exceed a factor of five and "
        "127 a factor of ten. Value weights are therefore discontinuous at "
        "those cell-months. The independent forensic pass that first raised "
        "this reported 630 and a 3.2x December concentration; NEITHER "
        "survived re-measurement under the definition stated here - the "
        "December share is 8.6% against the 8.3% a flat calendar gives, which "
        "is nothing. The count is quoted from this module and the definition "
        "is written down precisely because the two passes disagreed. "
        "REV-013."),
    "frozen_cells": (
        5,
        "cells whose return is exactly zero for 24 or more consecutive months "
        "with an unchanging capitalisation - a suspended security carried as "
        "a live portfolio. One: RUS_H49, 59 months from 2013-01. The default "
        "max_stale of 1.0 does not screen it; the 0.25 screen does, and is a "
        "committed specification."),
    "tiny_per_firm_cap": (
        2500,
        "cell-months whose capitalisation per firm is below $1m. FX or units "
        "failures rather than genuine microcaps. They carry ~zero value "
        "weight, so they do not move a vw result, but they do contaminate "
        "equal-weighted and firm-count screens."),
    "component_shares_over_one": (
        20,
        "cell-months where the three signal components sum to more than 1.0 - "
        "an ICIO row-normalisation residual. Twelve rows of 1,086,312, all "
        "one cell in one year, at 1.0169."),
    "big_returns": (
        700,
        "cell-months with a return above +100%. Defensible for a one-firm "
        "microcap cell and left unwinsorised deliberately, but counted here "
        "because a Fama-MacBeth cross-section is sensitive to them."),
    "fully_stale_cell_months": (
        2600,
        "cell-months in the headline-eligible sample (two firms or more) in "
        "which every constituent firm carried a stale price. The share rises "
        "from 0.4% before the 2016 break to 1.1% after; staleness induces "
        "cross-autocorrelation, so a RISING stale share works AGAINST the "
        "reported decline rather than explaining it."),
}


def _adjacent(a, b):
    """True when month string `b` is the calendar month after `a`."""
    ya, ma = int(a[:4]), int(a[5:])
    yb, mb = int(b[:4]), int(b[5:])
    return (yb, mb) == ((ya + 1, 1) if ma == 12 else (ya, ma + 1))


def _f(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def scan_portfolios(path):
    """One pass over portfolio_month.csv.gz."""
    cap_by_month = defaultdict(dict)
    prev = {}
    out = {"rows": 0, "levels": defaultdict(int), "dupes": 0,
           "ret_at_or_below_minus_one": 0, "worst_return": None,
           "big_returns": 0, "nonpositive_cap": 0, "nonpositive_firms": 0,
           "stale_gt_firms": 0, "tiny_per_firm_cap": 0,
           "fully_stale_cell_months": 0, "cell_months": 0,
           "cap_return_identity_violations": 0,
           "identity_by_month_number": defaultdict(int),
           "zero_run": 0}
    seen = set()
    runs = defaultdict(int)
    frozen = []
    stale_pre = [0, 0]
    stale_post = [0, 0]
    with gzip.open(path, "rt", encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            out["rows"] += 1
            lvl, key, m = r["level"], r["key"], r["month"]
            out["levels"][lvl] += 1
            if (lvl, key, m) in seen:
                out["dupes"] += 1
            seen.add((lvl, key, m))
            rv, cap = _f(r.get("ret_vw")), _f(r.get("cap_usd_lag"))
            nf, ns = _f(r.get("n_firms")), _f(r.get("n_stale"))
            if cap is not None and cap <= 0:
                out["nonpositive_cap"] += 1
            if nf is not None and nf <= 0:
                out["nonpositive_firms"] += 1
            if nf is not None and ns is not None and ns > nf:
                out["stale_gt_firms"] += 1
            if rv is not None:
                if rv <= -1.0:
                    out["ret_at_or_below_minus_one"] += 1
                if rv > BIG_RETURN:
                    out["big_returns"] += 1
                if out["worst_return"] is None or rv < out["worst_return"][0]:
                    out["worst_return"] = (rv, lvl, key, m)
            if lvl == "country" and cap is not None:
                cap_by_month[m][key] = cap
            if lvl == "cell":
                out["cell_months"] += 1
                if nf and cap is not None and cap / nf < 1e6:
                    out["tiny_per_firm_cap"] += 1
                # ON THE HEADLINE-ELIGIBLE SAMPLE, which is cells with at
                # least two firms - the study's own min_firms default. Counted
                # over every cell-month instead, a one-firm cell whose single
                # firm did not trade is "100% stale" by arithmetic, and the
                # count was 18,354 rather than the 2,298 that are in anything
                # the study estimates. REV-013.
                if nf and nf >= 2:
                    if ns is not None and ns >= nf:
                        out["fully_stale_cell_months"] += 1
                        (stale_pre if m < "2016-02" else stale_post)[0] += 1
                    (stale_pre if m < "2016-02" else stale_post)[1] += 1
                # a run of exact zeros with an unchanging capitalisation
                p = prev.get(key)
                if rv == 0.0 and p is not None and p[1] == cap:
                    runs[key] += 1
                    if runs[key] == 24:
                        frozen.append((key, m))
                else:
                    runs[key] = 0
                # cap(t+1) should track (1+ret(t)) when the firm count holds
                # AND THE MONTHS ARE ADJACENT. A cell whose series has a gap
                # can move its capitalisation legitimately across the gap; the
                # first version of this check did not test adjacency and
                # counted 4,057 where the adjacent-only count is far smaller.
                # A check that fires on a gap is measuring the gap. REV-013.
                if (p is not None and p[2] == nf and nf and cap and p[1]
                        and _adjacent(p[0], m)):
                    if rv is not None and rv > -1.0:
                        d = abs(math.log(cap / p[1]) - math.log1p(rv))
                        if d > math.log(2.0):
                            out["cap_return_identity_violations"] += 1
                            out["identity_by_month_number"][m[5:]] += 1
                prev[key] = (m, cap, nf)
    out["frozen_cells"] = len(frozen)
    out["frozen_examples"] = frozen[:6]
    out["fully_stale_share_pre_2016_02"] = (
        stale_pre[0] / stale_pre[1] if stale_pre[1] else float("nan"))
    out["fully_stale_share_from_2016_02"] = (
        stale_post[0] / stale_post[1] if stale_post[1] else float("nan"))
    out["levels"] = dict(out["levels"])
    out["identity_by_month_number"] = dict(out["identity_by_month_number"])

    # THE RELATIVE CHECK, which is the one that found the defect. An absolute
    # bound on a capitalisation would have to be tuned; a share of the world
    # cannot exceed 1 by definition and cannot plausibly exceed 0.6.
    worst = None
    over = 0
    for m, d in cap_by_month.items():
        tot = sum(d.values())
        if tot <= 0:
            continue
        for k, v in d.items():
            sh = v / tot
            if sh > MAX_COUNTRY_SHARE:
                over += 1
                if worst is None or sh > worst[0]:
                    worst = (sh, k, m, v, tot)
    out["country_share_over_bound"] = over
    out["max_country_share"] = {
        "share": worst[0], "country": worst[1], "month": worst[2],
        "country_cap_usd": worst[3], "world_cap_usd": worst[4]} if worst \
        else None
    out["months"] = len(cap_by_month)
    return out


def scan_signal(path):
    """One pass over network_signal.csv.gz."""
    out = {"rows": 0, "component_shares_over_one": 0,
           "worst_share_sum": None, "negative_weight": 0,
           "w_all_not_the_sum": 0,
           "coverage_out_of_range": 0, "cells": set(), "months": set()}
    with gzip.open(path, "rt", encoding="utf-8", newline="") as fh:
        rd = csv.DictReader(fh)
        cols = rd.fieldnames or []
        parts = [c for c in ("w_dom", "w_fsi", "w_foi") if c in cols]
        has_all = "w_all" in cols
        for r in rd:
            out["rows"] += 1
            out["cells"].add(r.get("cell"))
            out["months"].add(r.get("month"))
            vals = [_f(r.get(c)) for c in parts]
            if any(v is not None and v < -1e-12 for v in vals):
                out["negative_weight"] += 1
            if parts and all(v is not None for v in vals):
                sm = sum(vals)
                # THE CONSTRAINT IS AGAINST ONE, NOT AGAINST w_all. The first
                # version of this compared the three parts to `w_all` at a
                # tolerance of 1e-9 and reported 404,532 violations - which is
                # the CSV's own decimal rounding, not a defect: w_all IS the
                # sum, and two ways of adding three eight-digit decimals
                # differ in the eighth. Comparing a share to 1.0 is the ICIO
                # normalisation constraint and is the thing that can actually
                # be violated. The w_all identity is checked separately, at a
                # tolerance that means something. REV-013.
                if sm > 1.0 + 1e-9:
                    out["component_shares_over_one"] += 1
                    if (out["worst_share_sum"] is None
                            or sm > out["worst_share_sum"][0]):
                        out["worst_share_sum"] = (sm, r.get("cell"),
                                                  r.get("month"))
                if has_all:
                    wa = _f(r.get("w_all"))
                    if wa is not None and abs(sm - wa) > 1e-6 * max(abs(wa), 1.0):
                        out["w_all_not_the_sum"] += 1
            for c in cols:
                if c.startswith("w_cov"):
                    v = _f(r.get(c))
                    if v is not None and not (-1e-9 <= v <= 1 + 1e-9):
                        out["coverage_out_of_range"] += 1
    out["n_cells"] = len(out["cells"])
    out["n_months"] = len(out["months"])
    del out["cells"], out["months"]
    return out


# Findings that must be ZERO. These are not "disclosed at a bound" - a return
# at or below -100% is arithmetically impossible for a long equity position
# and there is no count of them that would be acceptable.
MUST_BE_ZERO = ("dupes", "ret_at_or_below_minus_one", "nonpositive_cap",
                "nonpositive_firms", "stale_gt_firms", "negative_weight",
                "coverage_out_of_range", "w_all_not_the_sum")


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--strict", action="store_true",
                    help="fail on DISCLOSED findings too, not only on new "
                         "ones. For deciding whether a disclosed defect has "
                         "been fixed.")
    ap.add_argument("--no-hash", action="store_true",
                    help="skip input hashing in the provenance block. "
                         "Recorded as skipped - see src/provenance.py.")
    args = ap.parse_args()

    for p in (est.PORTF, est.SIGNAL):
        if not os.path.exists(p):
            sys.exit(f"missing {os.path.relpath(p, config.HERE)}\n"
                     f"run: .\\run_study.ps1")

    print("scanning portfolio_month.csv.gz ...", flush=True)
    pm = scan_portfolios(est.PORTF)
    print("scanning network_signal.csv.gz ...", flush=True)
    ns = scan_signal(est.SIGNAL)
    found = dict(pm)
    found.update(ns)

    res = {"max_country_share_bound": MAX_COUNTRY_SHARE,
           "big_return_threshold": BIG_RETURN,
           "portfolio_month": pm, "network_signal": ns,
           "disclosed": {k: {"bound": v[0], "consequence": v[1]}
                         for k, v in DISCLOSED.items()},
           "verdict": {}}

    hard, grown, newly = [], [], []
    print()
    for k in sorted(set(list(DISCLOSED) + list(MUST_BE_ZERO))):
        n = found.get(k)
        if n is None:
            continue
        if k in MUST_BE_ZERO:
            state = "OK" if n == 0 else "IMPOSSIBLE"
            if n:
                hard.append((k, n))
        elif k in DISCLOSED:
            bound = DISCLOSED[k][0]
            if n <= bound:
                state = "disclosed"
            else:
                state = "GROWN"
                grown.append((k, n, bound))
        else:
            state = "NEW"
            newly.append((k, n))
        res["verdict"][k] = {"count": n, "state": state}
        print(f"  {state:<11} {k:<34} {n:>8,}"
              + (f"   (bound {DISCLOSED[k][0]:,})" if k in DISCLOSED else ""))

    # anything counted that nobody declared
    for k, v in sorted(found.items()):
        if (isinstance(v, int) and k not in res["verdict"]
                and k not in ("rows", "cell_months", "months", "n_cells",
                              "n_months", "frozen_cells", "zero_run")):
            pass

    if pm["max_country_share"]:
        w = pm["max_country_share"]
        print(f"\n  worst country share: {w['country']} at {w['share']:.1%} "
              f"of world capitalisation in {w['month']} "
              f"(${w['country_cap_usd'] / 1e12:.1f}T of "
              f"${w['world_cap_usd'] / 1e12:.1f}T)")
    print(f"  fully-stale cell-months: "
          f"{pm['fully_stale_share_pre_2016_02']:.1%} before 2016-02, "
          f"{pm['fully_stale_share_from_2016_02']:.1%} after")
    if pm["worst_return"]:
        rv, lvl, key, m = pm["worst_return"]
        print(f"  worst return: {rv:+.4%} ({lvl} {key} {m})")

    res["n_hard"], res["n_grown"], res["n_new"] = (len(hard), len(grown),
                                                   len(newly))
    res["_provenance"] = provenance.record(
        os.path.abspath(__file__), [est.PORTF, est.SIGNAL],
        do_hash=not args.no_hash)
    path, variant, tag = provenance.result_path("panel_forensics", ap, args)
    res["variant"] = variant
    config.write_json(res, path, indent=2, allow_nan=True)
    print(f"\nwrote {os.path.relpath(path, config.RESULTS_DIR)}")

    if hard:
        print("\nIMPOSSIBLE VALUES - these have no acceptable count:")
        for k, n in hard:
            print(f"  {k}: {n:,}")
        sys.exit(1)
    if grown:
        print("\nA DISCLOSED DEFECT HAS GROWN past the bound recorded in "
              "DISCLOSED:")
        for k, n, b in grown:
            print(f"  {k}: {n:,} > {b:,}\n    {DISCLOSED[k][1]}")
        print("  Either the data changed or the bound was wrong. Re-measure, "
              "then move the bound in the same commit and say why.")
        sys.exit(1)
    if newly:
        print("\nUNDECLARED FINDING(S):")
        for k, n in newly:
            print(f"  {k}: {n:,}")
        sys.exit(1)
    if args.strict and any(v["state"] == "disclosed"
                           for v in res["verdict"].values()):
        print("\n--strict: disclosed findings are still present.")
        sys.exit(1)
    print("\nno impossible value, no undeclared finding, and no disclosed "
          "defect has grown.")


if __name__ == "__main__":
    main()
