"""
The firm -> ICIO cell map, per YEAR instead of once.

What changes and what cannot
----------------------------
`apply_cell_map.py` assigns each firm one cell for all time, from header fields.
This module assigns a cell PER YEAR. Only half of it can be fixed:

  INDUSTRY  point-in-time, from `funda.naicsh` via the panel (DEF-047..DEF-053)
  COUNTRY   STILL STATIC, and not fixable. `fic` and `loc` are back-filled -
            exactly 0 of 62,615 firms change either value across 39 years, so
            there is no dated country of incorporation to be had. DEF-051.

So a cell here is a point-in-time industry crossed with a country that is
today's answer. That is a real improvement and it is not the whole fix, and the
output labels it rather than letting a "pit" filename imply more than it is.

The fallback question, which is the whole design
------------------------------------------------
75.4% of the universe has a dated industry. For the rest the tempting move is to
fall back to the header - it costs nothing and coverage looks better.

**It is not done.** The header is the value this entire phase exists to remove,
and its error is 2.7x larger for survivors (measured, see `pit_panel.json`).
Substituting it silently would reintroduce the leak into the artefact named for
having removed it, and no downstream consumer could tell which rows were which.

Instead both are emitted side by side - `industry_pit` and `industry_static` -
with `industry` carrying only the point-in-time value and `industry_basis`
saying why it is missing when it is. A study that wants the fallback opts in
explicitly, in code a reader can see, and can report the two coverage numbers
separately. Refusing to choose on the user's behalf is the point.

Usage
-----
    python src/linkage/build_cell_panel.py
"""

from __future__ import annotations

import csv
import gzip
import os
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config                                    # noqa: E402
from linkage import cell_map as cm               # noqa: E402

PANEL = os.path.join(config.DATA_DIR, "derived", "pit_firm_year.csv.gz")
STATIC = os.path.join(config.DATA_DIR, "derived", "firm_cells.csv.gz")
OUT = os.path.join(config.DATA_DIR, "derived", "firm_cell_year.csv.gz")

# A cell holding one firm cannot support a cross-sectional signal. Tracked per
# year because the answer moves: the early sample is much thinner, and a study
# that reports one occupancy number for 1996-2024 is averaging over that.
MIN_YEARS_REPORTED = 6


def main():
    for p in (PANEL, STATIC):
        if not os.path.exists(p):
            sys.exit(f"missing {p}\nrun: .\\run_pit.ps1")

    countries = cm.load_countries()
    by_code, _ = cm.load_industries()

    # country comes from the static map and stays there - see the docstring
    static = {}
    with gzip.open(STATIC, "rt", encoding="utf-8") as fh:
        for d in csv.DictReader(fh):
            static[d["gvkey"]] = (d["country"], d["country_basis"],
                                  d["industry"])
    print(f"static map: {len(static):,} firms")

    rows = []
    ind_basis = Counter()
    cells_by_year = defaultdict(Counter)
    placed_by_year, seen_by_year = Counter(), Counter()
    no_static = Counter()       # firm-years whose gvkey is not in firm_cells

    with gzip.open(PANEL, "rt", encoding="utf-8") as fh:
        for d in csv.DictReader(fh):
            g, year = d["gvkey"], int(d["year"])
            # A GVKEY WITH NO ROW IN `firm_cells.csv.gz` IS COUNTED, NOT
            # DEFAULTED SILENTLY. `map_country` returns a non-empty string on
            # every one of its branches and `apply_cell_map` writes it
            # unconditionally, so an empty country here means one thing only:
            # this gvkey is not in the static map at all. The two populations
            # are not guaranteed to nest - `apply_cell_map` restricts to
            # `tpci == "0"` (common equity) and `fetch_pit_classification`
            # does not - and the firm-year then loses its cell AND its country
            # with nothing recording it: downstream it enters the industry
            # portfolio, neither the country nor any cell portfolio, and is
            # indistinguishable in `cell_panel.json` from a legitimate ROW
            # exclusion. A broken join looking like a coverage result is this
            # repository's own recurring finding; a counter is what makes it a
            # number. REV-012.
            if g not in static:
                no_static[year] += 1
            country, cbasis, st_ind = static.get(g, ("", "", ""))
            pit = d["icio_industry"]
            seen_by_year[year] += 1
            ind_basis[d["basis"] if not pit else "pit"] += 1
            cell = f"{country}_{pit}" if (pit and country and country != "ROW") else ""
            if cell:
                cells_by_year[year][cell] += 1
                placed_by_year[year] += 1
            rows.append({
                "gvkey": g, "year": year, "as_of": d["as_of"],
                "country": country, "country_basis": cbasis,
                "country_is_point_in_time": 0,     # DEF-051, always. Not a bug.
                "industry": pit,
                "industry_pit": pit,
                "industry_static": st_ind,
                "industry_sic": d.get("sic_industry", ""),
                "industry_basis": "pit" if pit else d["basis"],
                "differs_from_static": d["differs"],
                "cell": cell,
            })

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with config.open_gz_write(OUT) as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    n_cells = (len(countries) - 1) * len(by_code)
    print(f"\nFIRM-YEAR CELLS  {len(rows):,} rows")
    for k, v in ind_basis.most_common(6):
        print(f"  {k:<22}{v:>10,}{v / len(rows):>8.1%}")

    print(f"\nOCCUPANCY BY YEAR  (of {n_cells:,} possible firm cells, "
          f"ROW excluded)")
    print(f"  {'year':<7}{'placed':>9}{'cells':>8}{'occupancy':>11}"
          f"{'singletons':>12}")
    yrs = sorted(cells_by_year)
    for y in yrs[::4] + ([yrs[-1]] if yrs[-1] % 4 else []):
        c = cells_by_year[y]
        singles = sum(1 for v in c.values() if v == 1)
        print(f"  {y:<7}{placed_by_year[y]:>9,}{len(c):>8,}"
              f"{len(c) / n_cells:>10.1%}{singles / max(len(c),1):>11.1%}")

    # The number a study actually needs: how many cells are usable for a
    # cross-sectional signal, and for how long. A cell that is occupied in one
    # year and empty the next cannot carry a time-series either.
    persistent = Counter()
    for y, c in cells_by_year.items():
        for cell, n in c.items():
            if n >= 2:
                persistent[cell] += 1
    usable = sum(1 for v in persistent.values() if v >= MIN_YEARS_REPORTED)
    print(f"\n  cells with >=2 firms in >={MIN_YEARS_REPORTED} years: "
          f"{usable:,} of {n_cells:,} ({usable / n_cells:.1%})")
    # UPPER BOUND, NOT THE ANSWER. This line used to read "the cross-sectional
    # signal can only live in these", and README.md quoted it. It is a bound
    # computed from the cell map alone: a firm with no return series cannot
    # enter a cross-section whatever its cell says, and
    # `build_return_panel.coverage_trade()` measures the intersection -
    # `usable_cells_with_returns` is 1,386 against this 1,568. Two modules in
    # this directory were publishing different answers to the same question
    # and the README quoted the larger one. DEF-093.
    print("  <- an UPPER BOUND on where the cross-sectional signal can live; "
          "the binding figure is `usable_cells_with_returns` in "
          "results/return_panel.json, which intersects this with the cells "
          "that actually have returns")

    if sum(no_static.values()):
        print(f"\n  {sum(no_static.values()):,} firm-year(s) whose gvkey has "
              f"no row in firm_cells.csv.gz: no country, therefore no cell, "
              f"and NOT a ROW exclusion. REV-012.")
    summ = {
        "firm_years": len(rows),
        "industry_basis": dict(ind_basis),
        "firm_years_not_in_static_map": sum(no_static.values()),
        "firm_years_not_in_static_map_by_year": {str(y): no_static[y]
                                                 for y in yrs if no_static[y]},
        "static_map_note": ("a gvkey with no row in firm_cells.csv.gz has no "
                            "country here, so it can have no cell. It is not "
                            "a ROW exclusion and is counted separately: "
                            "apply_cell_map.py restricts to common equity "
                            "(tpci == '0') and fetch_pit_classification.py "
                            "does not, so the two gvkey sets need not nest. "
                            "REV-012."),
        "cells_possible": n_cells,
        "country_is_point_in_time": False,
        "country_note": ("`fic`/`loc` are back-filled header fields with zero "
                         "observed changes in 39 years; no dated country of "
                         "incorporation exists in this subscription. DEF-051."),
        "fallback_note": ("`industry` carries the point-in-time value only. The "
                          "header value is in `industry_static` and is NOT "
                          "substituted, because its error is 2.7x larger for "
                          "survivors and silently reintroducing it would defeat "
                          "the purpose of this file."),
        "by_year": {str(y): {"placed": placed_by_year[y],
                             "cells": len(cells_by_year[y]),
                             "singletons": sum(1 for v in cells_by_year[y].values()
                                               if v == 1)}
                    for y in yrs},
        "cells_usable_cross_section": usable,
        "min_years_for_usable": MIN_YEARS_REPORTED,
    }
    p = os.path.join(config.RESULTS_DIR, "cell_panel.json")
    config.write_json(summ, p, indent=2)
    print(f"\nwrote {os.path.basename(p)} and "
          f"data/derived/{os.path.basename(OUT)}")


if __name__ == "__main__":
    main()
