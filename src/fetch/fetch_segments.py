"""
Extract Compustat geographic segment disclosures - the L2 layer, and exhibit 1.

What this is for
----------------
A firm's ICIO cell is currently assigned from one country: incorporation, or
headquarters where incorporation is a haven. Segment data says where the revenue
actually comes from, and it can therefore do two things nothing else in this
repository can:

1. **Test the cell map.** DEF-012 moved 1,027 haven-registered firms out of Hong
   Kong's (826) and the United States' (201) ICIO cells into China's, on the
   argument that headquarters beats exchange as a proxy for economic location.
   That argument is testable: do those firms report their revenue from China?
   A rule that survives its own data is worth more than a rule that merely
   sounds right. (The figure was written here as 1,142 for some time. 1,142 is
   the total CHN swing across ALL exchanges; the two named exchanges are 1,027.
   DEF-016 corrected it in two other files and missed this one.)

2. **Produce the exhibit.** RETRACTED, AND KEPT VISIBLE. This paragraph used to
   read: "the probe's label frequencies already show `Cayman Islands` in 4,988
   geographic-segment rows - more than Japan (3,618) or Germany (3,483)". Those
   are real numbers from the WRONG TABLE - the current-only `comp` copy of
   wrds_segmerged, eight years of history instead of fifty (DEF-013). On the
   full 1976-2026 record it is false: Japan 7,465, Germany 6,603, Cayman 3,782.
   DEF-014 retracted the claim and DEF-016 said the third copy of it had been
   fixed; this was the fourth.

   The true finding is the TREND, and it is still a good exhibit: Cayman is
   absent from geographic-segment labels before 1998, 346 rows in 1998-2009, and
   3,440 in 2010-2026, overtaking Japan in 2019. (3,436 until REV-012 re-ran
   `label_landscape.py` against its own case-folding fix; the trend is the
   claim and it is unaffected.) An incorporation domicile
   climbing into the top dozen of a revenue-GEOGRAPHY field over twenty years is
   the legible illustration of why listing geography is not economic exposure.
   It is a weaker sentence than the retracted one, and it has the advantage of
   being true.

Known messiness, all of it real and none of it handled here
-----------------------------------------------------------
This script EXTRACTS. It deliberately does not clean, because the cleaning
choices are the research and belong where they can be measured.

  * `snms` is free text with no controlled vocabulary: "Europe", "EMEA",
    "Europe & Middle East", "International", "Foreign", "Other". Many firms
    report nothing finer than domestic/foreign.
  * The same country appears under several strings - "China" (5,827 rows) and
    "People's Republic of China" (1,969) are one country.
  * Rows are RESTATED and appear across multiple fiscal years. The standard
    fix is to keep only `datadate == srcdate`; applying it at extract time
    would destroy the evidence for how much restatement there is, so both are
    kept and the filter happens downstream.
  * **SFAS 131, effective FY1998**, replaced the industry-and-geography scheme
    with the management approach. Segment definitions, granularity and
    geographic detail change discontinuously around 1998, and geographic
    disclosure quality FELL for many US multinationals. Any time series that
    crosses 1998 must say so.
  * `geotp`: 1 = Total Foreign (legacy, rare), 2 = Domestic, 3 = Non-domestic.

North America only. Compustat Historical Segments attaches to Compustat NA, not
Global - so this layer is a US-listed arm and the paper says so in the abstract,
not in a footnote.

Usage
-----
    python src/fetch/fetch_segments.py
    python src/fetch/fetch_segments.py --geoseg-only
"""

from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402
from fetch import download as dl              # noqa: E402

RAW = os.path.join(config.RAW_DIR, "wrds")

WANTED = [
    "gvkey", "datadate", "srcdate", "sid", "stype", "snms", "geotp",
    "sales", "oiadp", "ias", "emp", "capxs", "ptincs", "atseg", "dvseg",
    "sics1", "naicss1", "soptp1", "curcds", "tic", "conm", "sic", "naics",
    "loc", "fic", "costat",
]


def resolve_user(supplied):
    if supplied:
        return supplied.strip()
    env = os.environ.get("WRDS_USER", "").strip()
    if env:
        return env
    path = os.path.join(config.HERE, "wrds_user.txt")
    if os.path.exists(path):
        u = open(path, encoding="utf-8").read().strip()
        if u:
            return u
    return input("WRDS username (not your password): ").strip()


def survey(db, table):
    """Compare every library holding `table`, on the axes that actually differ.

    The `comp` library's copy covers 2018 onwards for 8,104 firms and drops every
    company identifier; `compseg` is the library named for historical segments.
    Defaulting to `comp` produced a file that looked complete, parsed cleanly and
    silently covered eight years instead of fifty - which is the failure mode this
    whole repository is about. So the library is chosen from measurements.
    """
    libs = [l for l in db.list_libraries() if "seg" in l or l == "comp"]
    print(f"surveying {table} across {len(libs)} candidate libraries\n")
    print(f"  {'library':<22}{'rows':>12}{'firms':>9}  {'datadate range':<26}"
          f"{'cols':>5}")
    print("  " + "-" * 76)
    for lib in sorted(libs):
        try:
            tabs = db.list_tables(library=lib)
        except Exception:                                      # noqa: BLE001
            continue
        if table not in tabs:
            continue
        try:
            d = db.describe_table(library=lib, table=table)
            ncol = len(d) if hasattr(d, "__len__") else "?"
            q = db.raw_sql(
                f"SELECT COUNT(*) AS n, COUNT(DISTINCT gvkey) AS f, "
                f"MIN(datadate) AS lo, MAX(datadate) AS hi FROM {lib}.{table}")
            r = q.iloc[0]
            print(f"  {lib:<22}{int(r['n']):>12,}{int(r['f']):>9,}  "
                  f"{str(r['lo']):<12} to {str(r['hi']):<12}{ncol:>5}")
        except Exception as exc:                               # noqa: BLE001
            print(f"  {lib:<22}{'unreadable':>12}  {type(exc).__name__}")
    print("\n  Pick the library with the history you need, then re-run with "
          "--library <name>.")


IDENT_RX = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _ident(name, what):
    """A schema or table name reaches SQL as an identifier, not as a value.

    `--library` and `--table` are free strings interpolated straight into an
    f-string query, with no `choices` and no quoting. The realistic impact is
    small - the values come from the operator's own shell against a read-only
    WRDS account - but "the caller is trusted" is the argument every
    interpolation defect is made of, and this is the only unparameterised
    interpolation of user-controlled text left in `src/fetch/`. Identifiers
    cannot be bound as parameters, so they are validated instead. DEF-093.
    """
    if not IDENT_RX.match(name or ""):
        sys.exit(f"{what} must be a plain SQL identifier (letters, digits and "
                 f"underscores, not starting with a digit); got {name!r}")
    return name


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--user", default="")
    ap.add_argument("--library", default="compseg",
                    help="compseg holds the full 1976-2026 history (2,855,759 "
                         "rows, 30,068 firms). The `comp` copy covers 2018 "
                         "onwards for 8,104 firms and is NOT the historical "
                         "file - see DEF-013. `comp_segments_hist_daily` is "
                         "byte-identical to compseg.")
    ap.add_argument("--table", default="wrds_segmerged")
    ap.add_argument("--survey", action="store_true",
                    help="do not extract. Report coverage of every library that "
                         "holds this table, so the right one is CHOSEN rather "
                         "than defaulted into. See DEF-013.")
    ap.add_argument("--force", action="store_true",
                    help="replace an extract that is already filed. Without "
                         "this the script refuses, because the recorded hash "
                         "is the only record of what was there.")
    ap.add_argument("--geoseg-only", action="store_true",
                    help="only STYPE='GEOSEG'. Off by default: the business and "
                         "operating segments are the comparison that shows how "
                         "much of segment reporting is geographic at all.")
    args = ap.parse_args()
    _ident(args.library, "--library")
    _ident(args.table, "--table")

    user = resolve_user(args.user)
    if not user:
        sys.exit("no WRDS username")

    os.makedirs(RAW, exist_ok=True)
    print(f"connecting to WRDS as {user} ...")
    db = dl.wrds_module().Connection(wrds_username=user)

    if args.survey:
        survey(db, args.table)
        try:
            db.close()
        except Exception:                                      # noqa: BLE001
            pass
        return

    try:
        d = db.describe_table(library=args.library, table=args.table)
        have = set(d["name"]) if hasattr(d, "columns") and "name" in d else set()
        cols = [c for c in WANTED if c in have]
        missing = [c for c in WANTED if c not in have]
        if missing:
            print(f"  not present, skipped: {missing}")
        print(f"  selecting {len(cols)} columns")

        where = " WHERE stype = 'GEOSEG'" if args.geoseg_only else ""
        df = db.raw_sql(
            f"SELECT {', '.join(cols)} FROM {args.library}.{args.table}{where}")
    finally:
        try:
            db.close()
        except Exception:                                      # noqa: BLE001
            pass

    print(f"  {len(df):,} rows, {df['gvkey'].nunique():,} firms")
    if "stype" in df:
        print("  by stype: " + ", ".join(
            f"{k}={v:,}" for k, v in df["stype"].value_counts().items()))
    if "datadate" in df:
        print(f"  datadate range: {df['datadate'].min()} to {df['datadate'].max()}")
    if {"datadate", "srcdate"} <= set(df.columns):
        same = (df["datadate"].astype(str) == df["srcdate"].astype(str)).sum()
        print(f"  datadate == srcdate: {same:,} of {len(df):,} "
              f"({same / len(df):.1%}) - the rest are restatements")

    # DEF-013 in code. The previous extract "worked", matched the probe's row
    # count, and silently covered 8 of 50 years. A prose lesson would not have
    # stopped the next one; this does.
    problems = []
    if "datadate" in df:
        first = str(df["datadate"].min())[:4]
        if first.isdigit() and int(first) > 1990:
            problems.append(
                f"history starts in {first}. The segment record begins in 1976 "
                "and SFAS 131 changed the disclosure regime in FY1998 - a window "
                "starting after that cannot show the break.")
    n_firms = df["gvkey"].nunique()
    if n_firms < 20_000:
        problems.append(
            f"only {n_firms:,} firms. Compustat North America carries ~58,000 "
            "companies and the historical segment file ~30,000; a much smaller "
            "count means a partial or current-only table.")
    if problems:
        print("\n  COVERAGE CHECK FAILED")
        for pr in problems:
            print(f"    - {pr}")
        print("    Run --survey to compare libraries before extracting.")
        sys.exit(1)
    print("  coverage check passed: history and firm count look like the "
          "full record")

    out = os.path.join(RAW, "segments.csv.gz")
    dl.refuse_overwrite(out, args.force)
    df.to_csv(out, index=False, compression="gzip")
    dl.write_wrds_sidecar(out, f"{args.library}.{args.table}",
                          rows=len(df), columns=list(df.columns),
                          extra={"geoseg_only": bool(args.geoseg_only)})
    dl.write_manifest("wrds")
    print(f"\nwrote {os.path.relpath(out, config.HERE)}")
    print("Under data/, which is git-ignored. No vendor bytes reach the repo.")


if __name__ == "__main__":
    main()
