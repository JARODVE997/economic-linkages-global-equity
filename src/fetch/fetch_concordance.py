"""
Fetch the official ISIC Rev.4 <-> NAICS 2017 concordance.

Why this is a download and not a hand-built table
-------------------------------------------------
ICIO's 50 industries are defined in ISIC Rev.4. Compustat carries NAICS and SIC.
Bridging them is the last thing standing between this repository and an ICIO
INDUSTRY for every firm - without it the cell map assigns a country and nothing
else, and the 4050-cell occupancy cannot be measured.

Hand-rolling that bridge is exactly the undocumented judgement `cell_map.py`
exists to prevent: several hundred decisions, none of them recorded, all of them
mine. The US Census Bureau publishes the concordance the two classification
authorities agreed on. Using it makes the mapping citable, and confines my own
judgement to the places where the official table is genuinely ambiguous - which
can then be counted.

Sources
-------
    https://www.census.gov/naics/concordances/ISIC_4_to_2017_NAICS.xlsx
    https://www.census.gov/naics/concordances/2017_NAICS_to_ISIC_4.xlsx

Both directions are fetched, and the reason has been RETRACTED. This module used
to say the two files are "not inverses of each other" and that their
disagreement rate is the sensitivity measure the proposal promised. They are the
same table with the columns swapped: 1,653 rows each, reducing to the same
1,652 distinct (ISIC, NAICS) pairs on both sides, identical, zero on either side alone, and even the
partial-correspondence asterisks match on every row. The agreement rate
`build_industry_map.py` reports is therefore 100% BY CONSTRUCTION and is
evidence of nothing. See DEF-017.

Both are still fetched, as a guard: if a future Census release makes them
genuinely differ, the number stops being 100% and says so. The real sensitivity
measure needs a second, independent route into industry, and it does not exist
yet.

Usage
-----
    python src/fetch/fetch_concordance.py
"""

from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))
# ITS OWN DIRECTORY TOO. Run as a script, Python puts src/fetch on the path for
# free and `from download import ...` resolves; imported as
# `fetch.<module>` it does not, and the module raises ModuleNotFoundError. A
# module that can only be imported as __main__ cannot be tested, which is how
# the DEF-079 branch went untested - and the fix was applied to
# ingest_icio_manual.py and to none of its three siblings. DEF-093.
sys.path.insert(0, _HERE)
import config                                    # noqa: E402
from download import fetch, write_manifest, CloudflareBlocked   # noqa: E402

SOURCES = {
    "ISIC_4_to_2017_NAICS.xlsx":
        "https://www.census.gov/naics/concordances/ISIC_4_to_2017_NAICS.xlsx",
    "2017_NAICS_to_ISIC_4.xlsx":
        "https://www.census.gov/naics/concordances/2017_NAICS_to_ISIC_4.xlsx",

    # --- THE SIC CHAIN ------------------------------------------------------
    # Compustat's dated industry code comes in two flavours on the same
    # firm-year record: `naicsh` and `sich`. 73.1% of firm-years carry BOTH,
    # which is the first genuinely independent second route into industry this
    # repository has had - the two Census ISIC files turned out to be one table
    # twice (DEF-017) and the GICS cross-check is a tripwire tuned in-sample
    # (DEF-021).
    #
    # SIC does not reach ICIO in one step. The published chain is:
    #
    #   sich (1987 SIC) -> NAICS 2002 -> 2007 -> 2012 -> 2017 -> ISIC -> ICIO
    #
    # Four Census hops before the ISIC map this repository already has. Every
    # hop is a table published by the body that defines the classification, so
    # no judgement is added - but every hop is also many-to-many, and the
    # ambiguity COMPOUNDS. That is not a reason to avoid the chain; it is the
    # thing to measure, per hop, and the builder reports attrition at each one.
    #
    # Read the resulting disagreement rate carefully: some of it is genuine
    # disagreement between two classifications of the same firm, and some is
    # chain attrition. Those are different quantities and conflating them would
    # overstate the sensitivity measure this route exists to provide.
    "1987_SIC_to_2002_NAICS.xls":
        "https://www.census.gov/naics/concordances/1987_SIC_to_2002_NAICS.xls",
    "2002_to_2007_NAICS.xls":
        "https://www.census.gov/naics/concordances/2002_to_2007_NAICS.xls",
    "2007_to_2012_NAICS.xls":
        "https://www.census.gov/naics/concordances/2007_to_2012_NAICS.xls",
    "2012_to_2017_NAICS.xlsx":
        "https://www.census.gov/naics/concordances/2012_to_2017_NAICS.xlsx",
}


def inspect(path):
    """Report the sheet structure so the builder is written against the real
    file rather than an assumed layout.

    HANDLES BOTH FORMATS. openpyxl reads .xlsx only, and three of the four
    Census SIC-chain files are legacy .xls (BIFF). The first version tried
    openpyxl on everything and reported "cannot open as xlsx - the download may
    be an HTML error page", which for a perfectly good .xls is a diagnostic
    that lies about its own failure. A survey tool that misreports WHY it could
    not read something is worse than one that cannot read it, because the
    reader acts on the reason. See DEF-056.
    """
    ext = os.path.splitext(path)[1].lower()
    with open(path, "rb") as fh:
        head = fh.read(8)
    if head.lstrip()[:9].lower().startswith((b"<html", b"<!doctype")):
        print("      this is an HTML document, not a spreadsheet - the "
              "download is an error page")
        return

    if ext == ".xlsx" and head.startswith(b"PK"):
        try:
            import openpyxl
        except ImportError:
            print("      (pip install openpyxl to see the sheet structure)")
            return
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        sheets = [(ws.title, ws.max_row, ws.max_column,
                   list(ws.iter_rows(values_only=True, max_row=6)))
                  for ws in wb.worksheets]
        wb.close()
    elif head.startswith(b"\xd0\xcf\x11\xe0"):
        try:
            import xlrd
        except ImportError:
            print("      legacy .xls (BIFF) - `pip install xlrd` to see the "
                  "sheet structure. The FILE IS FINE; this is a reader "
                  "limitation, not a bad download.")
            return
        wb = xlrd.open_workbook(path)
        sheets = [(sh.name, sh.nrows, sh.ncols,
                   [tuple(sh.row_values(r)) for r in range(min(6, sh.nrows))])
                  for sh in wb.sheets()]
    else:
        print(f"      unrecognised format: first bytes {head!r}")
        return

    for title, nrow, ncol, rows in sheets:
        print(f"      sheet {title!r}: {nrow} rows x {ncol} cols")
        for row in rows:
            vals = ["" if v is None else str(v).strip() for v in row]
            if any(vals):
                print("        " + " | ".join(v[:34] for v in vals[:6]))


def main():
    print("US Census Bureau concordances: ISIC Rev.4 <-> NAICS 2017,\n"
          "plus the 1987 SIC -> NAICS 2002 -> 2007 -> 2012 -> 2017 chain")
    ok, bad = [], []
    for name, url in SOURCES.items():
        try:
            ok.append(fetch(url, group="concordance", filename=name))
        except CloudflareBlocked:
            print(f"  [BLOCKED] {name}: bot management - download it in a browser "
                  f"and drop it in data/raw/concordance/")
            bad.append(name)
        except Exception as exc:                               # noqa: BLE001
            print(f"  [FAIL] {name}: {type(exc).__name__}: {exc}")
            bad.append(name)

    print()
    for p in ok:
        print(f"  [look] {os.path.basename(p)}")
        inspect(p)
        print()

    if ok:
        write_manifest("concordance")
    if bad:
        print(f"\n{len(bad)} file(s) failed: {bad}")
        print("If these are 403s the host is filtering; download from")
        print("  https://www.census.gov/naics/concordances/")
        print(f"and place them in {os.path.join(config.RAW_DIR, 'concordance')}")
        sys.exit(1)
    print("\nNext: python src/linkage/build_industry_map.py")


if __name__ == "__main__":
    main()
