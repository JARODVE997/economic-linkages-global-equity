"""
Audit the firm universe against the ICIO cell map. Counts, not assertions.

Everything `cell_map.py` claims about coverage - how many firms ICIO cannot
model, how many are registered in an incorporation haven, whether the override
rescues them - is a hypothesis until it is counted against the real Compustat
universe. This script counts it.

Compustat gives three countries per firm and they answer different questions:

    fic       country of INCORPORATION  - legal registration, the haven problem
    loc       country of HEADQUARTERS   - where the company is run
    excntry   country of the EXCHANGE   - where the security trades (per security)

The mapping prefers incorporation and, for havens, uses headquarters instead.
There is no exchange fallback for havens (DEF-015). This script reports how often each route fires, so
the paper can state the composition instead of describing the rule.

Securities are collapsed to one row per gvkey first. A firm with listings in
Amsterdam, Frankfurt and London is one company in one ICIO cell, not three, and
counting securities would overweight cross-listed European names.

Usage
-----
    python src/linkage/audit_universe.py
    python src/linkage/audit_universe.py --equity-only
"""

from __future__ import annotations

import argparse
import os
import sys
from collections import Counter

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config                                    # noqa: E402
from linkage import cell_map as cm               # noqa: E402

UNIVERSE = os.path.join(config.RAW_DIR, "wrds", "universe.csv.gz")


def collapse_to_firms(df, equity_only):
    """One row per gvkey.

    Exchange country comes from the primary listing WHERE ONE IS FLAGGED. 37.2%
    of firms have no `epf == 'Y'` row at all, so for those `excntry` is whichever
    security sorts first - arbitrary, and stated here rather than implied.
    """
    if equity_only:
        before = df["gvkey"].nunique()
        df = df[df["tpci"].astype(str) == "0"]
        print(f"  common equity only: {df['gvkey'].nunique():,} of {before:,} firms")

    df = df.copy()
    df["_pri"] = (df.get("epf", "").astype(str).str.upper() == "Y").astype(int)
    df = df.sort_values(["gvkey", "_pri"], ascending=[True, False])
    firms = df.groupby("gvkey", as_index=False).first()
    return firms


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--equity-only", action="store_true",
                    help="restrict to common/ordinary issues (tpci == '0')")
    args = ap.parse_args()

    if not os.path.exists(UNIVERSE):
        sys.exit(f"missing {UNIVERSE}\nrun: python src/fetch/fetch_universe.py")

    df = pd.read_csv(UNIVERSE, dtype=str, low_memory=False)
    print(f"loaded {len(df):,} securities, {df['gvkey'].nunique():,} firms "
          f"({(df['arm'] == 'global').sum():,} global rows, "
          f"{(df['arm'] == 'na').sum():,} NA rows)")

    firms = collapse_to_firms(df, args.equity_only)
    n = len(firms)
    print(f"  collapsed to {n:,} firms\n")

    countries = cm.load_countries()
    _, isic_index = cm.load_industries()

    basis = Counter()
    row_by_country = Counter()
    haven_seen = Counter()
    haven_rescued = Counter()
    cells = Counter()

    for rec in firms.to_dict("records"):
        fic = rec.get("fic")
        loc = rec.get("loc")
        exc = rec.get("excntry")
        c, b = cm.map_country(incorporation=fic, exchange=exc,
                              headquarters=loc, countries=countries)
        basis[b] += 1
        # Derived from the CELL, not from one basis label. Keying on
        # `no_icio_entry` meant DEF-032 - which added Liberia, Mauritius and
        # five other registries to the haven list - deleted 121 firms from the
        # only report that enumerates the exclusion population. Mauritius
        # contributes 121 firms to ROW and would have ranked SEVENTH, above
        # Qatar - the example `cell_map.py`'s docstring names. (124 is
        # `havens_seen["MUS"]`, a different population; this comment said 124
        # and "ninth" in the same breath as 121. DEF-045.) Same correction DEF-033
        # applied to `share_row`, in this file, not applied here. DEF-043.
        if c == "ROW":
            row_by_country[str(fic).upper()] += 1
        if str(fic).upper() in cm.INCORPORATION_HAVENS:
            haven_seen[str(fic).upper()] += 1
            if b.startswith("haven_override"):
                haven_rescued[str(fic).upper()] += 1
        cells[c] += 1

    print("COUNTRY MAPPING")
    print(f"  {'basis':<32}{'firms':>9}{'share':>9}")
    for b, k in basis.most_common():
        print(f"  {b:<32}{k:>9,}{k / n:>9.1%}")

    modelled = n - sum(basis.get(k, 0) for k in cm.ROW_BASES)
    print(f"\n  firms ICIO can model: {modelled:,} of {n:,} ({modelled / n:.1%})")

    print("\n  Incorporation havens - does the override rescue them?")
    print(f"  {'haven':<8}{'firms':>9}{'rescued':>10}{'to ROW':>9}")
    for h, k in haven_seen.most_common(12):
        r = haven_rescued.get(h, 0)
        print(f"  {h:<8}{k:>9,}{r:>10,}{k - r:>9,}")
    th, tr = sum(haven_seen.values()), sum(haven_rescued.values())
    if th:
        print(f"  {'TOTAL':<8}{th:>9,}{tr:>10,}{th - tr:>9,}"
              f"   ({tr / th:.1%} rescued)")

    print("\n  Real economies ICIO does not model - largest contributors to ROW")
    print(f"  {'iso3':<8}{'firms':>9}")
    print("  (keyed on the assigned CELL, so a haven with no usable "
          "headquarters appears here too)")
    for c, k in row_by_country.most_common(15):
        print(f"  {c:<8}{k:>9,}")

    print("\nINDUSTRY CODE AVAILABILITY")
    for col in ("naics", "sic", "gind"):
        if col in firms.columns:
            have = firms[col].notna() & (firms[col].astype(str).str.strip() != "")
            print(f"  {col:<8}{have.sum():>9,}{have.mean():>9.1%}")
    both = (firms["naics"].notna() & firms["sic"].notna()).sum() \
        if {"naics", "sic"} <= set(firms.columns) else 0
    neither = n - (firms["naics"].notna() | firms["sic"].notna()).sum() \
        if {"naics", "sic"} <= set(firms.columns) else None
    print(f"  {'both':<8}{both:>9,}{both / n:>9.1%}")
    if neither is not None:
        print(f"  {'neither':<8}{neither:>9,}{neither / n:>9.1%}")
    print("\n  NOTE: this script reports COUNTRY only. The NAICS -> ISIC -> ICIO "
          "industry route\n  is built (build_industry_map.py) and applied in "
          "apply_cell_map.py, which is where\n  full-cell occupancy is measured. "
          "The SIC route is still open, so the planned\n  two-route sensitivity "
          "measure does not exist yet - see DEF-017 and DEF-021.")

    print("\nCOUNTRY OCCUPANCY")
    occupied = sum(1 for c in cells if c != "ROW")
    print(f"  {occupied} of 80 modelled ICIO countries have at least one listed firm")
    print(f"  ROW holds {cells['ROW']:,} of {n:,} firms "
          f"({cells['ROW'] / n:.1%}), via "
          + ", ".join(f"{k}={basis.get(k, 0):,}" for k in cm.ROW_BASES
                      if basis.get(k)))
    print(f"  top 10: {', '.join(f'{c}={k:,}' for c, k in cells.most_common(10))}")

    out = {
        "n_securities": int(len(df)),
        "n_firms": int(n),
        "equity_only": bool(args.equity_only),
        "country_basis": dict(basis),
        "share_modelled": modelled / n,
        "havens_seen": dict(haven_seen),
        "havens_rescued": dict(haven_rescued),
        "row_contributors": dict(row_by_country.most_common(40)),
        "countries_occupied": occupied,
        "firms_in_row": int(cells["ROW"]),
        "row_basis_breakdown": {k: int(basis.get(k, 0)) for k in cm.ROW_BASES
                                if basis.get(k)},
    }
    suffix = "_equity" if args.equity_only else ""
    p = os.path.join(config.RESULTS_DIR, f"universe_audit{suffix}.json")
    config.write_json(out, p, indent=2)
    print(f"\nwrote {os.path.basename(p)}")


if __name__ == "__main__":
    main()
