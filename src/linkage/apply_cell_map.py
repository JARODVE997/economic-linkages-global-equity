"""
Assign every firm a full ICIO cell (country, industry) and measure occupancy.

This is the first point at which a firm has both halves of a cell, so it is the
first point at which the 4050-cell grid can be checked against reality rather
than described.

Industry routes, in order, each tagged so the composition is reportable:
  1. NAICS 6-digit via the Census concordance
  2. NAICS truncated to 5/4/3/2 digits, but only where every child agrees
  3. nothing - `ambiguous` NAICS codes and firms with no NAICS are left unmapped
     rather than guessed

A GICS cross-check runs alongside. GICS is an independent classification with no
part in building this map, so where a NAICS-derived ICIO industry contradicts the
firm's GICS sector that is a real signal, not a definitional one - unlike the two
Census files, which turned out to be the same table twice (DEF-017).

Usage
-----
    python src/linkage/apply_cell_map.py
"""

from __future__ import annotations

import csv
import os
import re
import sys
from collections import Counter

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config                                    # noqa: E402
from linkage import cell_map as cm               # noqa: E402

UNIVERSE = os.path.join(config.RAW_DIR, "wrds", "universe.csv.gz")
NAICS_MAP = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "reference", "naics_to_icio.csv")

# GICS sector -> the ICIO industries that are plausible for it.
#
# READ THIS BEFORE QUOTING THE CONTRADICTION RATE. This table was REVISED AFTER
# seeing which contradictions the first version produced, so the rate it now
# reports is in-sample and is not an out-of-sample validation statistic. What
# happened, in order, because the sequence is the whole point:
#
#   27.2%  first table, before the ISIC leading-zero fix (DEF-018)
#   20.6%  same table, after DEF-018 and DEF-019 were fixed
#    -     this table
#
# The first table was written from sector NAMES and was far too tight. Reading
# the contradictions it flagged, the large classes were not mapping errors at
# all but real ICIO/GICS boundary differences: NAICS 511210 Software Publishers
# is ISIC 5820, which ICIO puts in J58T60 publishing while GICS puts it in
# Information Technology; NAICS 236117 homebuilding is ICIO F construction and
# GICS Consumer Discretionary; NAICS 611310 colleges is ICIO P education and
# GICS Consumer Discretionary. Those are two classifications drawing a line in
# different places, which is exactly what a contradiction detector must not
# count.
#
# Every industry below is here because a NAMED GICS sub-industry reaches it, and
# the comment says which. That is the discipline that stops "widen until the
# number is small". The detector's remaining value is as a REGRESSION gate: a
# future change to the industry route that pushes the rate materially above the
# frozen baseline has broken something, and MAX_GICS_CONTRADICTION below makes
# that a failure rather than a printed number.
GICS_PLAUSIBLE = {
    # 10 Energy: drilling, equipment & services, integrated, E&P, refining &
    # marketing (G, petroleum wholesale), storage & transportation (H49
    # pipelines, H50 marine), coal & consumable fuels. C28 is oil & gas field
    # machinery, the Energy Equipment sub-industry.
    "10": {"B05", "B06", "B07", "B08", "B09", "C19", "C28", "D", "G",
           "H49", "H50"},
    # 15 Materials: chemicals, construction materials, containers & packaging
    # (C22 plastics, C17_18 paperboard), metals & mining, paper & forest
    # products (A02 forestry, C16 wood). E covers recycling.
    "15": {"A02", "B05", "B07", "B08", "B09", "C16", "C17_18", "C20", "C22",
           "C23", "C24A", "C24B", "C25", "E"},
    # 20 Industrials: aerospace & defence (C302T309), marine (C301), building
    # products, construction & engineering (F), machinery, electrical
    # equipment, trading companies & distributors (G), commercial services &
    # supplies (N, E waste management, C17_18 commercial printing),
    # professional services (M), and the whole transport block.
    "20": {"C16", "C17_18", "C23", "C24A", "C25", "C26", "C27", "C28", "C29",
           "C301", "C302T309", "C31T33", "E", "F", "G", "H49", "H50", "H51",
           "H52", "H53", "M", "N"},
    # 25 Consumer Discretionary: autos & components, household durables
    # including homebuilding (F), leisure products, textiles & apparel,
    # hotels/restaurants/leisure (I, R), diversified consumer services
    # including education (P) and marketing (M), distributors and all retail
    # (G), consumer rental (N).
    "25": {"C10T12", "C13T15", "C16", "C22", "C25", "C26", "C27", "C29",
           "C31T33", "F", "G", "I", "J58T60", "M", "N", "P", "R", "S"},
    # 30 Consumer Staples: food & staples retailing (G), beverages, food
    # products, tobacco, household products (C20 detergents, C17_18 tissue,
    # C22 plastic housewares), personal products (C20, C21 vitamins).
    "30": {"A01", "A02", "A03", "C10T12", "C13T15", "C17_18", "C20", "C21",
           "C22", "G", "S"},
    # 35 Health Care: equipment & supplies (C26 instruments, C31T33 - ISIC
    # 3250 medical and dental instruments sits in ICIO's other-manufacturing
    # aggregate), providers & services (Q), health care distributors (G),
    # health care technology (J62_63), managed care (K, insurance),
    # biotechnology (C20, C21), life sciences tools & services (M, ISIC 72).
    "35": {"C20", "C21", "C26", "C31T33", "G", "J62_63", "K", "M", "Q"},
    # 40 Financials: banks, insurance, capital markets, consumer finance (K).
    # L and F are here because GICS held real estate INSIDE Financials until
    # the 2016 restructuring and this universe runs from 1993.
    "40": {"F", "K", "L"},
    # 45 Information Technology: software (J58T60 - ISIC 5820 software
    # publishing - and J62_63), IT services (J62_63, M), semiconductors and
    # semiconductor equipment (C26, C28), hardware, electronic components and
    # their distributors (G).
    "45": {"C26", "C27", "C28", "G", "J58T60", "J62_63", "M"},
    # 50 Communication Services: telecom (J61), media - advertising is ISIC
    # 7310, which ICIO puts in M - broadcasting and publishing (J58T60),
    # interactive media (J62_63), entertainment and gaming (R, N).
    "50": {"J58T60", "J61", "J62_63", "M", "N", "R"},
    # 55 Utilities: electric, gas, multi-utilities (D); water utilities are
    # ISIC 36, which ICIO puts in E.
    "55": {"D", "E"},
    # 60 Real Estate: equity REITs and real estate management & development
    # (L), development and construction (F), facilities management (N).
    "60": {"F", "L", "N"},
}

# Regression gate. Frozen at the rate this table produces on the current
# universe, plus room for genuine composition drift. Raising it requires the
# same thing every other threshold in this repo requires: a reason written down.
MAX_GICS_CONTRADICTION = 0.08

# Two floors, because a gate on the contradiction RATE alone is satisfied by
# having no data. If `gsector` were dropped from the extract - it is an optional
# column, removed with a printed note if the schema does not report it - then
# `gics_checked` is zero, the rate is 0/1 = 0.0, and the run passes having
# checked nothing. The asymmetry was stark: a missing `naics` crashes the script,
# while the one input the only quantitative gate depends on could vanish
# silently. And industry coverage itself was gated by nothing at all: DEF-019
# moved it 72.1% -> 61.5% and no check noticed, while a regression that dropped
# it to 20% would also LOWER the contradiction rate, because unmapped firms
# leave the denominator. See DEF-035.
MIN_GICS_CHECKED_FRAC = 0.40
MIN_INDUSTRY_COVERAGE = 0.50


def load_naics_map():
    with open(NAICS_MAP, encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    exact, prefix, ambiguous = {}, {}, set()
    for r in rows:
        if r["basis"] == "ambiguous":
            ambiguous.add(r["naics"]); continue
        if not r["icio_industry"]:
            continue
        (exact if r["basis"] in ("both_agree", "one_side_only") else prefix)[
            r["naics"]] = r["icio_industry"]
    return exact, prefix, ambiguous


def map_industry(naics, exact, prefix, ambiguous):
    if not naics:
        return None, "no_naics"
    n = re.sub(r"\D", "", str(naics))
    if not n:
        return None, "no_naics"
    # A code LONGER than six digits - Compustat occasionally carries one, and a
    # float round-trip manufactures them ("336370.0" -> "3363700") - skipped the
    # six-digit exact map entirely and fell into the truncation loop, which
    # starts at five. The answer was right by luck wherever the five-digit
    # parent agreed and the basis label named a truncation that did not happen.
    # Same class as DEF-020, one branch over. DEF-034.
    if len(n) > 6:
        if n[:6] in exact:
            return exact[n[:6]], "naics6"
        if n[:6] in ambiguous:
            return None, "naics_ambiguous"
        n = n[:6]
    if n in exact:
        return exact[n], "naics6"
    if n in ambiguous:
        return None, "naics_ambiguous"
    # A Compustat NAICS shorter than six digits is not a truncation - it is the
    # code the vendor supplied. Looking it up directly and labelling the result
    # by its own length keeps the two cases apart; the earlier loop reported
    # `naics5_unanimous` for a four-digit code, because "3363"[:5] == "3363".
    if len(n) < 6 and n in prefix:
        return prefix[n], f"naics{len(n)}_as_given"
    for L in (5, 4, 3, 2):
        if L < len(n) and n[:L] in prefix:
            return prefix[n[:L]], f"naics{L}_truncated"
    return None, "naics_unmapped"


def main():
    countries = cm.load_countries()
    by_code, _ = cm.load_industries()
    exact, prefix, ambiguous = load_naics_map()
    print(f"NAICS map: {len(exact):,} exact, {len(prefix):,} prefix, "
          f"{len(ambiguous):,} ambiguous")

    uni = pd.read_csv(UNIVERSE, dtype=str, low_memory=False)
    uni = uni[uni["tpci"].astype(str) == "0"].copy()
    uni["_p"] = (uni.get("epf", "").astype(str).str.upper() == "Y").astype(int)
    # `.first()` IS A PER-COLUMN COALESCE, NOT "the first row". pandas takes
    # the first NON-NULL value in each column independently, so this row is
    # assembled from the primary security (`epf == 'Y'`, sorted first) with
    # any field it leaves empty filled from a sibling security of the same
    # company. That is what is wanted here - `fic` and `loc` are
    # company-level and identical across siblings, and `excntry`, which is
    # `map_country`'s last resort, is better taken from a sibling than left
    # blank - but it is not what "one row each" says, and the printed line
    # said it for three rounds. One row each is true of the COUNT. REV-012.
    firms = (uni.sort_values(["gvkey", "_p"], ascending=[True, False])
             .groupby("gvkey", as_index=False).first())
    n = len(firms)
    print(f"firms (common equity, {n:,} gvkeys; each row is the primary "
          f"security with empty fields coalesced from its siblings)\n")

    cb, ib, cells = Counter(), Counter(), Counter()
    gics_checked = gics_flag = 0
    gics_classes, gics_example = Counter(), {}
    unmapped_sectors = Counter()
    rows = []
    for r in firms.to_dict("records"):
        c, cbasis = cm.map_country(r.get("fic"), r.get("excntry"), r.get("loc"),
                                   countries)
        i, ibasis = map_industry(r.get("naics"), exact, prefix, ambiguous)
        cb[cbasis] += 1
        ib[ibasis] += 1
        if i and c != "ROW":
            cells[f"{c}_{i}"] += 1
        gs = str(r.get("gsector") or "").strip()
        if i and gs in GICS_PLAUSIBLE:
            gics_checked += 1
            if i not in GICS_PLAUSIBLE[gs]:
                gics_flag += 1
                gics_classes[f"{gs}->{i}"] += 1
                gics_example.setdefault(f"{gs}->{i}",
                                        f"naics {r.get('naics')} {r.get('conm')}")
        if ibasis == "naics_unmapped":
            unmapped_sectors[re.sub(r"\D", "", str(r.get("naics") or ""))[:2]] += 1
        rows.append({"gvkey": r["gvkey"], "country": c, "country_basis": cbasis,
                     "industry": i or "", "industry_basis": ibasis,
                     "cell": f"{c}_{i}" if (i and c != "ROW") else ""})

    print("INDUSTRY ROUTE")
    for k, v in ib.most_common():
        print(f"  {k:<20}{v:>9,}{v / n:>8.1%}")
    have_ind = sum(v for k, v in ib.items() if k.startswith("naics")
                   and "unmapped" not in k and "ambiguous" not in k)
    print(f"  -> firms with an ICIO industry: {have_ind:,} ({have_ind / n:.1%})")

    placed = sum(cells.values())
    print("\nFULL CELL ASSIGNMENT")
    print(f"  firms with BOTH country and industry (country != ROW): "
          f"{placed:,} ({placed / n:.1%})")
    print(f"  cells occupied: {len(cells):,} of {len(countries) - 1} x "
          f"{len(by_code)} = {(len(countries) - 1) * len(by_code):,} "
          f"({len(cells) / ((len(countries) - 1) * len(by_code)):.1%})")
    print(f"  median firms per occupied cell: "
          f"{sorted(cells.values())[len(cells) // 2] if cells else 'n/a'}")
    print("  largest cells: " + ", ".join(
        f"{k}={v:,}" for k, v in cells.most_common(6)))
    singles = sum(1 for v in cells.values() if v == 1)
    print(f"  cells with exactly one firm: {singles:,} "
          f"({singles / len(cells) if cells else 0:.1%})"
          "  <- a linkage signal cannot be cross-sectional in these")

    rate = gics_flag / max(gics_checked, 1)
    checked_frac = gics_checked / n if n else 0.0
    # A NAICS revision the 2017 concordance has never heard of shows up here as
    # a whole 2-digit sector unmapped at once: the 2022 restructuring of retail
    # (44-45) and information (51) leaves no surviving prefix, so those firms
    # are refused rather than mis-mapped - correct, but it would otherwise read
    # as Compustat coverage rather than a vintage mismatch. See DEF-036.
    if unmapped_sectors:
        print("\n  unmapped NAICS by 2-digit sector (a whole sector here is a "
              "NAICS-vintage mismatch, not missing data):")
        print("    " + ", ".join(f"{k or '??'}={v:,}"
                                 for k, v in unmapped_sectors.most_common(8)))

    print("\nGICS CROSS-CHECK  (independent classification, not used to build the map)")
    print(f"  firms checkable: {gics_checked:,}; NAICS-derived ICIO industry "
          f"outside the GICS sector's plausible set: {gics_flag:,} ({rate:.1%})")
    print("  largest contradiction classes (a fat one is a bug, a thin tail is "
          "two classifications disagreeing):")
    for k, v in gics_classes.most_common(8):
        print(f"    {k:<16}{v:>6}  e.g. {gics_example[k]}")

    # GATE FIRST, THEN WRITE. Both artefacts used to be written above the three
    # exits below, so a failing run left a complete, well-formed
    # `firm_cells.csv.gz` and a `firm_cell_assignment.json` with no verdict in
    # it - indistinguishable from a good one to anything downstream. Nothing
    # invokes this script from `run_phase0.ps1`, so the artefact IS the
    # interface. See DEF-035.
    failures = []
    if checked_frac < MIN_GICS_CHECKED_FRAC:
        failures.append(
            f"the GICS cross-check ran on {checked_frac:.1%} of firms, below "
            f"the {MIN_GICS_CHECKED_FRAC:.0%} floor. A contradiction rate "
            f"computed on almost nothing is not a passing grade - check that "
            f"`gsector` survived the extract. (If industry coverage is also "
            f"low, that is the cause and this is the symptom: `gics_checked` "
            f"can never exceed the number of firms with an industry.)")
    if have_ind / n < MIN_INDUSTRY_COVERAGE:
        failures.append(
            f"only {have_ind / n:.1%} of firms received an ICIO industry, "
            f"below the {MIN_INDUSTRY_COVERAGE:.0%} floor. Refusing to guess "
            f"is correct; refusing this often means the NAICS map no longer "
            f"fits the extract - check the vintage of the `naics` column "
            f"against the 2017 concordance.")
    if rate > MAX_GICS_CONTRADICTION:
        failures.append(
            f"GICS contradiction rate {rate:.1%} exceeds the "
            f"{MAX_GICS_CONTRADICTION:.0%} gate. Something in the industry "
            f"route has moved. Read the contradiction classes above: a single "
            f"fat class is a mapping bug, which is how DEF-018 was found.")

    summ = {"passed": not failures, "failures": failures,
            "n_firms": n, "country_basis": dict(cb), "industry_basis": dict(ib),
            "firms_with_industry": have_ind, "firms_fully_placed": placed,
            "cells_occupied": len(cells), "cells_possible":
                (len(countries) - 1) * len(by_code),
            "cells_with_one_firm": singles,
            "gics_checked": gics_checked, "gics_contradictions": gics_flag,
            "gics_contradiction_rate": rate,
            "gics_checked_frac": checked_frac,
            "gics_gate": MAX_GICS_CONTRADICTION,
            "gics_rate_is_in_sample": True,
            "gics_note": ("GICS_PLAUSIBLE was revised after inspecting the "
                          "contradictions the first version produced, so this "
                          "rate is in-sample. It is a regression gate, not a "
                          "validation statistic. History: 27.2% before DEF-018, "
                          "20.6% after DEF-018 and DEF-019, then this table. An "
                          "audit showed it cannot detect a permutation of the "
                          "transport industries at all - read it as a "
                          "regression tripwire, not as validation."),
            "gics_largest_classes": dict(gics_classes.most_common(25)),
            "unmapped_by_naics_sector": dict(unmapped_sectors.most_common(15)),
            "largest_cells": dict(cells.most_common(20))}
    p = os.path.join(config.RESULTS_DIR, "firm_cell_assignment.json")
    config.write_json(summ, p, indent=2)

    if failures:
        for f in failures:
            print(f"\nFAIL: {f}")
        # Not writing is not enough. A CSV from the last GOOD run sits there
        # with a plausible mtime and no verdict inside it, and every downstream
        # consumer reads the file, not this exit code - nothing invokes this
        # script from a runner. So the stale artefact is removed. DEF-045.
        out = os.path.join(config.DATA_DIR, "derived", "firm_cells.csv.gz")
        removed = ""
        if os.path.exists(out):
            os.remove(out)
            removed = (" and the previous run's copy was DELETED, because a "
                       "stale cell assignment with a fresh-looking mtime is "
                       "worse than none")
        print(f"\nwrote {os.path.basename(p)} with passed=false. "
              f"data/derived/firm_cells.csv.gz was not written{removed}.")
        sys.exit(1)

    out = os.path.join(config.DATA_DIR, "derived", "firm_cells.csv.gz")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    # THROUGH `config.open_gz_write`, LIKE EVERY OTHER DERIVED PANEL.
    # `to_csv(..., compression="gzip")` stamps the current time into the gzip
    # header, so this file's bytes differed on every run of identical inputs -
    # the exact non-reproducibility DEF-093 removed everywhere else, left in
    # the one derived `.csv.gz` written by pandas. `lineterminator` is pinned
    # because pandas defaults it to `os.linesep` and this repository
    # content-addresses its files. REV-012.
    with config.open_gz_write(out) as fh:
        pd.DataFrame(rows).to_csv(fh, index=False, lineterminator="\n")
    print(f"\nwrote {os.path.basename(p)} and data/derived/firm_cells.csv.gz")


if __name__ == "__main__":
    main()
