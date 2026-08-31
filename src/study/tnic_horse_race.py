"""Is the customer effect product-market similarity? - and can TNIC even ask?

THE OBJECTION
-------------
A referee's standard alternative to a production-network result is that the
linkage weights are proxying for PRODUCT-MARKET SIMILARITY: firms that trade
with each other also make related things, related firms comove, and the
input-output table is picking that up rather than any supply relationship.
Hoberg-Phillips TNIC is the instrument the literature uses to test it - a
pairwise similarity score built from the text of 10-K product descriptions.

This repository fetched 388 MB of it in REV-002 and, until REV-013, no module
read a byte. It sat in `results/manifest_raw_tnic.csv` as a promise.

THE ANSWER THIS MODULE GIVES FIRST, BEFORE ESTIMATING ANYTHING
--------------------------------------------------------------
TNIC is built from 10-K filings, so it covers firms that file 10-Ks: US
registrants. `foi_do` is by construction the FOREIGN, CROSS-INDUSTRY channel -
the linkage-weighted return of cells in a DIFFERENT country AND a DIFFERENT
industry. The two objects barely intersect, and this module measures by how
little rather than asserting it:

  * how many of the study's firms TNIC covers, and in which countries;
  * TNIC density per cell - the share of a cell's firms TNIC can see - for US
    cells against every other cell;
  * and the decisive one: of all TNIC cell-pair weight, what share falls on a
    pair that is BOTH cross-country and cross-industry, which is the only kind
    of pair `foi_do` is built from.

If that last share is negligible, **TNIC cannot test the objection as posed**,
and reporting a horse race against `foi_do` anyway would be reporting a
comparison between a signal and a near-empty control. The module refuses to
call such a race decisive and says why, in the artefact.

THE RACE IT CAN RUN
-------------------
What TNIC can speak to is the part of the cross-section where it has real
coverage: US cells. There it builds `tnic_lag` - the similarity-weighted
lagged return of a cell's TNIC rivals, normalised like every other channel in
this study - and puts it in the same cross-section as `foi_do`, on the SAME
cell-months with and without it. That is a narrower question than the referee
asked, and the artefact says so in the field a reader reaches first.

TIMING, AND WHY IT IS LAGGED A YEAR
-----------------------------------
A TNIC snapshot for year Y is computed from 10-Ks filed during Y, which are
not all public until well into Y. Using year Y for months in year Y would let
a December filing inform a January return. The default is therefore the Y-1
snapshot, the same one-year convention `build_network_signal.py` applies to
ICIO, and it is a flag rather than a constant.

WHAT IT CANNOT SETTLE
---------------------
A null result here says TNIC-measured similarity among US rivals does not
subsume the customer channel on US cells. It does not say product-market
similarity is absent from the foreign channel - nothing in this repository can
say that, because no database measures product similarity between a US firm
and its Japanese customers. That gap is the finding, not a caveat on it.

Usage
-----
    python src/study/tnic_horse_race.py
    python src/study/tnic_horse_race.py --min-density 0.10
"""

from __future__ import annotations

import argparse
import collections
import csv
import gzip
import importlib.util
import io
import os
import sys
import zipfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import config                                    # noqa: E402
import provenance                                # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "estimate_l1_given_l0", os.path.join(HERE, "estimate_l1_given_l0.py"))
est = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(est)

DERIVED = os.path.join(config.DATA_DIR, "derived")
TNIC_ZIP = os.path.join(config.DATA_DIR, "raw", "tnic", "tnic3_data.zip")
TNIC_MEMBER = "tnic3_data.txt"
FIRM_YEAR = os.path.join(DERIVED, "firm_cell_year.csv.gz")

# Below this share of TNIC cell-pair weight falling on cross-country AND
# cross-industry pairs, a horse race against `foi_do` compares a signal with a
# control that is not there. The number is a threshold on a MEASUREMENT, and
# the measurement is written into the artefact either way.
DECISIVE_SHARE = 0.05


def load_firm_cells_by_year():
    """(year, gvkey) -> cell, from the POINT-IN-TIME map.

    `firm_cells.csv.gz` is the static classification, and this repository has
    a section measuring the look-ahead that carries. TNIC is annual, so the
    year-varying map is the one that matches it.
    """
    out = collections.defaultdict(dict)
    with gzip.open(FIRM_YEAR, "rt", encoding="utf-8", newline="") as fh:
        for d in csv.DictReader(fh):
            if d["cell"]:
                out[int(d["year"])][str(int(d["gvkey"]))] = d["cell"]
    return out


def cell_pair_weights(by_year, years_needed):
    """year -> {(cellA, cellB): summed TNIC score}, plus coverage counters.

    Streamed, because the file is 27 million rows and 0.68 GB uncompressed.
    """
    W = collections.defaultdict(lambda: collections.defaultdict(float))
    covered = collections.defaultdict(set)
    # THREE COUNTERS, AND THE FIRST VERSION REPORTED THE WRONG ONE.
    #
    # `seen_all` is every gvkey anywhere in the file - TNIC-3 runs 1989-2023
    # and this study runs 1996-2024, so six years of rows that no month can
    # ever use were feeding the coverage table. The file also stores
    # self-pairs, so a firm with no rival at all counted as "covered".
    #
    # `seen_gv` is the honest object: a gvkey that appears in a year this
    # study uses, in a pair with a DIFFERENT firm. It is what `dens`,
    # `by_country` and every coverage number in the artefact are computed
    # from now. `covered` (per year, and restricted to firms with a cell) was
    # computed by the first version too - and then never read.
    seen_all, seen_gv, pairs = set(), set(), 0
    z = zipfile.ZipFile(TNIC_ZIP)
    with z.open(TNIC_MEMBER) as raw:
        fh = io.TextIOWrapper(raw, encoding="utf-8")
        head = fh.readline().split()
        if head[:4] != ["year", "gvkey1", "gvkey2", "score"]:
            sys.exit(f"{TNIC_MEMBER}: unexpected header {head[:4]}. This "
                     f"module reads year/gvkey1/gvkey2/score and will not "
                     f"guess at a different layout.")
        for line in fh:
            p = line.split("\t")
            if len(p) < 4:
                continue
            pairs += 1
            y = int(p[0])
            seen_all.add(p[1])
            if y not in years_needed or p[1] == p[2]:
                continue
            seen_gv.add(p[1])
            seen_gv.add(p[2])
            m = by_year.get(y)
            if not m:
                continue
            a, b = m.get(p[1]), m.get(p[2])
            if a:
                covered[y].add(p[1])
            if not a or not b or a == b:
                continue
            try:
                sc = float(p[3])
            except ValueError:
                continue
            if sc > 0:
                W[y][(a, b)] += sc
    return W, covered, seen_gv, seen_all, pairs


def classify(a, b):
    ca, ia = a.split("_", 1)
    cb, ib = b.split("_", 1)
    return ("same_country" if ca == cb else "cross_country",
            "same_industry" if ia == ib else "cross_industry")


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--weighting", choices=["vw", "ew"], default="vw")
    ap.add_argument("--min-firms", type=int, default=2)
    ap.add_argument("--min-coverage", type=float, default=0.25)
    ap.add_argument("--min-cells", type=int, default=30)
    ap.add_argument("--nw-lag", type=int, default=3)
    ap.add_argument("--tnic-lag", type=int, default=1,
                    help="calendar years between the TNIC snapshot and the "
                         "months it is applied to. 1 by default: a snapshot "
                         "for year Y is built from 10-Ks filed during Y and "
                         "is not fully public until well into it.")
    ap.add_argument("--min-density", type=float, default=0.25,
                    help="a cell needs at least this share of its firms "
                         "covered by TNIC before its tnic_lag is treated as a "
                         "measurement rather than as a handful of firms.")
    ap.add_argument("--no-hash", action="store_true",
                    help="skip input hashing in the provenance block. "
                         "Recorded as skipped - see src/provenance.py.")
    args = ap.parse_args()

    for p in (est.PORTF, est.SIGNAL, TNIC_ZIP, FIRM_YEAR):
        if not os.path.exists(p):
            sys.exit(f"missing {os.path.relpath(p, config.HERE)}\n"
                     + ("run: .\\run_phase0.ps1  (TNIC is a manual download - "
                        "see Data in README.md)" if "tnic" in p
                        else "run: .\\run_study.ps1"))

    cell, country, industry, _, _ = est.load_portfolios(
        args.weighting, args.min_firms)
    months = sorted({m for (_c, m) in cell})
    years_needed = {int(m[:4]) - args.tnic_lag for m in months}
    by_year = load_firm_cells_by_year()
    print(f"months {months[0]}-{months[-1]}; TNIC snapshots "
          f"{min(years_needed)}-{max(years_needed)} (lag {args.tnic_lag})")

    W, covered, seen_gv, seen_all, pairs = cell_pair_weights(
        by_year, years_needed)
    print(f"TNIC-3: {pairs:,} pairs, {len(seen_all):,} distinct gvkeys in "
          f"the file, {len(seen_gv):,} in a non-self pair inside "
          f"{min(years_needed)}-{max(years_needed)}")

    # ---- COVERAGE, MEASURED BEFORE ANYTHING IS ESTIMATED -----------------
    # DENSITY IS PER CELL AND PER YEAR, NOT PER CELL.
    #
    # The first version flattened `by_year` with `static.update(...)` in
    # ascending order, so each firm kept its LAST cell and every month was
    # gated on one whole-sample number. That reintroduces exactly the
    # look-ahead `load_firm_cells_by_year` is loaded to avoid - and with
    # last-observation-wins, which is the worse direction. It also mattered:
    # the gate moves the rostered `tnic_lag` t across 1.96 depending on where
    # the bar sits, so which cells clear it is not a detail. REV-013.
    dens_year = {}
    for y, m in by_year.items():
        fbc = collections.defaultdict(set)
        for g, c in m.items():
            fbc[c].add(g)
        dens_year[y] = {c: len(gs & seen_gv) / len(gs)
                        for c, gs in fbc.items() if gs}
    # The reported table is still one number per cell, because a coverage
    # TABLE has to be; it is the mean over the years the cell exists, and the
    # GATE below uses the year's own value.
    per_cell = collections.defaultdict(list)
    for y, dd in dens_year.items():
        for c, v in dd.items():
            per_cell[c].append(v)
    dens = {c: sum(v) / len(v) for c, v in per_cell.items()}
    static = {}
    for y in sorted(by_year):
        static.update(by_year[y])
    firms_by_cell = collections.defaultdict(set)
    for g, c in static.items():
        firms_by_cell[c].add(g)
    us = [d for c, d in dens.items() if c.startswith("USA_")]
    non = [d for c, d in dens.items() if not c.startswith("USA_")]
    by_country = collections.Counter(
        c.split("_", 1)[0] for c, gs in firms_by_cell.items()
        for _g in (gs & seen_gv))

    shares = collections.Counter()
    total_w = 0.0
    for y, d in W.items():
        for (a, b), w in d.items():
            shares[classify(a, b)] += w
            total_w += w
    share = {f"{k[0]}__{k[1]}": (v / total_w if total_w else float("nan"))
             for k, v in shares.items()}
    decisive = share.get("cross_country__cross_industry", 0.0)

    print("\nCOVERAGE")
    print(f"  study firms with a cell        {len(static):,}")
    print(f"  of those, seen by TNIC-3       {len(set(static) & seen_gv):,} "
          f"({len(set(static) & seen_gv)/max(len(static),1):.1%})")
    print(f"  covered firms, top countries   "
          f"{by_country.most_common(6)}")
    print(f"  TNIC density, USA cells        mean {np.mean(us):.3f} "
          f"(n={len(us)})")
    print(f"  TNIC density, non-USA cells    mean {np.mean(non):.4f} "
          f"(n={len(non)}), {sum(1 for d in non if d > 0)} with any coverage")
    print("\n  TNIC cell-pair weight, by the classification foi_do uses:")
    for k in sorted(share, key=lambda k: -share[k]):
        print(f"    {k:<34}{share[k]:>8.2%}")
    print(f"\n  cross-country AND cross-industry - the only kind of pair "
          f"foi_do is built from - is {decisive:.2%}")
    if decisive < DECISIVE_SHARE:
        print(f"  -> BELOW {DECISIVE_SHARE:.0%}. TNIC cannot test the "
              f"product-similarity objection against foi_do: the control "
              f"would be nearly empty on exactly the pairs the signal uses.")

    # NESTED, AND NOT FOR TIDINESS. A flat block of thirty identifier-like
    # keys is what a committed VENDOR FIELD DICTIONARY looks like, and check
    # [2] flags exactly that shape - correctly, because it cannot tell a
    # roster of column names from a roster of parameters by looking. The fix
    # is the artefact, not an exemption: an exemption would be one more place
    # the rule does not apply, and a rule with enough exemptions stops being
    # a rule. REV-013.
    out = {"tnic_edition": "TNIC-3",
           "params": {"tnic_lag": args.tnic_lag, "weighting": args.weighting,
                      "min_firms": args.min_firms,
                      "min_coverage": args.min_coverage,
                      "nw_lag": args.nw_lag,
                      "min_cells_per_month": args.min_cells,
                      "min_density": args.min_density},
           "coverage": {
               "tnic_pairs": pairs, "tnic_gvkeys": len(seen_gv),
               "study_firms_with_cell": len(static),
               "study_firms_in_tnic": len(set(static) & seen_gv),
               "covered_firms_by_country": dict(by_country.most_common(12)),
               "density_usa_mean": float(np.mean(us)),
               "density_non_usa_mean": float(np.mean(non)),
               "n_cells_usa": len(us), "n_cells_non_usa": len(non),
               "non_usa_cells_with_any_coverage":
                   int(sum(1 for d in non if d > 0)),
               "pair_weight_shares": share,
               "cross_country_cross_industry_share": decisive,
               "decisive_share_threshold": DECISIVE_SHARE,
               "can_test_foi_do": bool(decisive >= DECISIVE_SHARE),
               "why": "foi_do is the linkage-weighted return of cells in a "
                      "DIFFERENT country and a DIFFERENT industry. TNIC is "
                      "built from 10-K filings, so it sees US registrants. "
                      "The share of TNIC pair weight falling on "
                      "cross-country, cross-industry cell pairs is the share "
                      "of foi_do's construction TNIC can speak to at all."}}

    # ---- THE SIGNAL, AND THE RACE TNIC CAN RUN ---------------------------
    ret_by_month = collections.defaultdict(dict)
    for (c, m), v in cell.items():
        ret_by_month[m][c] = v
    tnic = {}
    thin = 0
    for m in months:
        y = int(m[:4]) - args.tnic_lag
        d = W.get(y)
        if not d:
            continue
        rm = ret_by_month[m]
        num = collections.defaultdict(float)
        den = collections.defaultdict(float)
        for (a, b), w in d.items():
            r = rm.get(b)
            if r is None:
                continue
            num[a] += w * r
            den[a] += w
        dy = dens_year.get(y, {})
        for a, dd in den.items():
            if dd > 0 and dy.get(a, 0.0) >= args.min_density:
                tnic[(a, m)] = num[a] / dd
            else:
                thin += 1
    print(f"\ntnic_lag built for {len(tnic):,} cell-months "
          f"({thin:,} skipped below --min-density {args.min_density:.0%})")
    out["signal"] = {"tnic_lag_cell_months": len(tnic),
                     "tnic_lag_skipped_thin": thin}

    sig = est.load_signal(["foi"], args.min_coverage, placebo=False)[0]
    for k, v in tnic.items():
        if k in sig:
            sig[k]["tnic_lag"] = v

    base = ["own_lag", "industry_lag", "foi_up", "foi_do"]
    with_t = base + ["tnic_lag"]
    r_base, _ = est.build_rows(cell, country, industry, sig, base, 1,
                               country_fe=True, keyed=True)
    r_with, _ = est.build_rows(cell, country, industry, sig, with_t, 1,
                               country_fe=True, keyed=True)
    common = sorted(set(r_base) & set(r_with))
    print(f"\nrows: base {len(r_base):,}  with tnic_lag {len(r_with):,}  "
          f"common {len(common):,}")
    out["signal"].update({"rows_base": len(r_base),
                          "rows_with_tnic": len(r_with),
                          "rows_common": len(common)})
    # THE GUARD, IN THE UNITS OF THE THING IT GUARDS.
    #
    # The first version compared `len(common)` - cell-MONTHS - against
    # `10 * min_cells`, a per-month cross-section minimum. 300 cell-months
    # over 347 months is under one observation per month, so the threshold
    # could not certify that any month reached 30. `--min-density 0.9` walked
    # straight through it into a `fama_macbeth` that returned `{"empty":
    # True}` and a `KeyError: 'coefs'` - after streaming 27 million rows.
    # The right question is how many MONTHS have a usable cross-section.
    by_month = collections.Counter(m for (_c, m) in common)
    usable_months = sum(1 for n in by_month.values() if n >= args.min_cells)
    print(f"months with at least {args.min_cells} cells: {usable_months} of "
          f"{len(by_month)}")
    if usable_months < 24:
        # AND IT REFUSES RATHER THAN WRITING A HALF-ARTEFACT.
        #
        # The first version set `race: None` and wrote the file, treating "no
        # race was estimable" as a self-documented outcome. Check [11]
        # rosters five cells into `race/...`, so that artefact failed the
        # gate as five missing headline numbers - the module calling it a
        # legitimate state and the gate calling it a defect, with no way for
        # both to be right. A run that cannot answer its question does not
        # get to overwrite the answer to it. REV-013.
        sys.exit(
            f"only {usable_months} month(s) reach {args.min_cells} cells "
            f"with both foi_do and a tnic_lag above "
            f"{args.min_density:.0%} density, so no horse race is "
            f"estimable and nothing was written.\n"
            f"TNIC covers "
            f"{out['coverage']['study_firms_in_tnic']:,} of "
            f"{out['coverage']['study_firms_with_cell']:,} study firms and "
            f"{decisive:.2%} of its cell-pair weight is cross-country AND "
            f"cross-industry, which is the only kind of pair foi_do uses.\n"
            f"Lower --min-density, or accept that the 388 MB cannot answer "
            f"the question it was fetched for.")
    else:
        def fit(rows, names):
            return est.fama_macbeth([rows[k] for k in common], names,
                                    args.nw_lag, args.min_cells, True)
        fb = fit(r_base, base)
        fw = fit(r_with, with_t)
        # SAME ROWS IS NOT SAME MONTHS. `fit` hands both designs the same
        # `common` keys, but `fama_macbeth` drops a month per design when
        # THAT design is rank-deficient - and the five-column one can be
        # while the four-column one is not. The verdict claims "same rows",
        # so the claim is checked rather than asserted, and the counts are
        # written out either way. REV-013.
        if fb.get("months") != fw.get("months"):
            sys.exit(f"the two designs were fitted on different month sets - "
                     f"{fb.get('months')} without tnic_lag against "
                     f"{fw.get('months')} with it. A month where the wider "
                     f"design is rank-deficient is dropped from one and not "
                     f"the other, and the comparison would not be like for "
                     f"like.")

        def pick(res, keep):
            g = {c["name"]: c for c in res["coefs"]}
            return {k: {"mean": g[k]["mean"], "se": g[k]["se"],
                        "t": g[k]["t"]} for k in keep if k in g}
        pb = pick(fb, ("foi_up", "foi_do"))
        pw = pick(fw, ("foi_up", "foi_do", "tnic_lag"))
        print(f"\n  {'specification':<28}{'foi_do':>20}{'tnic_lag':>20}")
        print(f"  {'without tnic_lag':<28}"
              f"{pb['foi_do']['mean']:>12.5f} ({pb['foi_do']['t']:>5.2f})"
              f"{'-':>20}")
        print(f"  {'with tnic_lag':<28}"
              f"{pw['foi_do']['mean']:>12.5f} ({pw['foi_do']['t']:>5.2f})"
              f"{pw['tnic_lag']['mean']:>12.5f} "
              f"({pw['tnic_lag']['t']:>5.2f})")
        # The difference is always reported; the percentage only when the
        # base is positive. A ratio on a signed coefficient that can cross
        # zero reports a rise as a fall - the same defect the numeraire
        # module carried. REV-013.
        dif = pw["foi_do"]["mean"] - pb["foi_do"]["mean"]
        chg = ((pw["foi_do"]["mean"] / pb["foi_do"]["mean"] - 1.0)
               if pb["foi_do"]["mean"] > 0 else None)
        print(f"  foi_do change from adding tnic_lag, same rows: {dif:+.5f}"
              + (f" ({chg:+.1%})" if chg is not None else
                 "  (no percentage: the base is not positive)"))
        out["race"] = {"without_tnic": pb, "with_tnic": pw,
                       "foi_do_change": chg,
                       "foi_do_difference": dif,
                       "months": fw["months"],
                       "months_without_tnic": fb["months"],
                       "usable_months": usable_months,
                       "median_cross_section": fw["median_cross_section"],
                       "observations": fw["total_obs"]}
        out["verdict"] = (
            f"On the {len(common):,} cell-months that carry both, adding a "
            f"similarity-weighted rival return moves foi_do "
            + (f"{chg:+.1%}" if chg is not None else f"by {dif:+.5f}")
            + f" to {pw['foi_do']['mean']:.4f} "
            f"(t {pw['foi_do']['t']:.2f}); tnic_lag itself is "
            f"{pw['tnic_lag']['mean']:.4f} (t {pw['tnic_lag']['t']:.2f}). "
            f"This is a test on cells where TNIC has coverage, and "
            f"{decisive:.2%} of TNIC pair weight is cross-country AND "
            f"cross-industry - so it does NOT test the objection against the "
            f"foreign channel, which no database in this repository can.")
        print("\nVERDICT\n  " + out["verdict"])

    out["_provenance"] = provenance.record(
        os.path.abspath(__file__), [est.PORTF, est.SIGNAL, TNIC_ZIP,
                                    FIRM_YEAR], do_hash=not args.no_hash)
    tag, variant = provenance.variant_tag(ap, args, ignore={"no_hash"})
    out["variant"] = variant or None
    p = (os.path.join(config.RESULTS_DIR, "variants",
                      "tnic_horse_race__" + tag + ".json") if tag
         else os.path.join(config.RESULTS_DIR, "tnic_horse_race.json"))
    if tag:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        print(f"\n  NON-DEFAULT SPECIFICATION: {tag}")
    config.write_json(out, p, indent=2, allow_nan=True)
    print(f"\nwrote {os.path.basename(p)}")


if __name__ == "__main__":
    main()
