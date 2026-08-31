"""
What is actually in a "geographic" segment disclosure? Exhibit 1.

The premise of the L2 layer is that segment data says where a firm earns, and is
therefore a better guide to economic location than where it is registered. This
script asks whether the data can bear that weight, and the answer is only partly.

Three findings, none of them assumed in advance:

1. **Before FY1998 there are no region names at all.** 96.8% of 1976-1997
   geographic segment rows have a blank `snms`; the rows carry only the
   domestic/non-domestic flag in `geotp`. From 1998 the blank share is 0.1%.
   That is SFAS 131 showing up in the data exactly as documented, and it is a
   hard constraint: any exhibit about WHICH countries firms earn in can only
   begin in 1998, and this file's fifty-year span is misleading about that.

2. **Two fifths of "geographic" disclosure does not resolve to one country.**
   In 2010-2026, 59.2% of labels name a single ICIO economy.
   The rest: 18.2% multi-country regions ("Europe",
   "EMEA", "Asia Pacific") needing an allocation rule,
   12.8% not places at all ("Other", "International",
   "Eliminations"), 7.6% unmapped long tail,
   2.2% incorporation domiciles. In 1998-2009
   only 53.0% named a single economy.

   These are read from `results/segment_label_landscape.json`, which `main()`
   below writes. A previous version of this docstring quoted 58.7 / 18.0 / 12.7 /
   8.4 / 2.2 and 52.8 - numbers that came from the row-weighted EXHIBIT series,
   which stops at 2025 and was built against a 144-label crosswalk rather than
   today's 201. The module was describing an artefact it does not produce, and
   the window label was wrong too. REV-005.

   An earlier version of this said "a quarter" and 74.8%, from a local
   classifier that defaulted any unrecognised label to country-like - so
   "Oceania", "Emerging Markets" and "North Sea" all counted as countries. This
   module now classifies from `region_crosswalk.csv` alone. DEF-016.

3. **An incorporation domicile has climbed into the top dozen reported
   "geographies".** The Cayman Islands appear in ZERO rows before 1998, 346 in
   1998-2009 (rank 58), and 3,440 in 2010-2026 - **rank
   12**. Not "level with Japan", which is what this line used to
   say: Japan is 3,884 and Germany 3,664 in the
   same window, so Cayman is 11.4% below
   Japan and below Germany too. (This docstring read 3,436 / 3,883 / 11.5%
   until REV-012 - the pre-case-folding counts, contradicted by this
   module's own comment further down this file, which explains the difference and
   was added when the folding was.) What is true is the climb from zero to twelfth
   in twenty years, and the year-by-year series in the exhibit shows Cayman
   passing Japan in 2019 and Germany in 2020, and staying above both through
   2024 - neither recovers. REV-005.

On finding 3, and why the earlier version of it was wrong
---------------------------------------------------------
An earlier draft of this claim said Cayman appeared more often than Japan or
Germany. That came from the phase-0 probe, which read `comp.wrds_segmerged` -
2018-2026 only, 8,104 firms (DEF-013). On the full 1976-2026 record the static
comparison is false: Japan 7,465, Germany 6,603, Cayman 3,782. The trend above is
true, and is the stronger claim, but it is a different claim. See DEF-014.

Usage
-----
    python src/segments/label_landscape.py
"""

from __future__ import annotations

import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402

SEGMENTS = os.path.join(config.RAW_DIR, "wrds", "segments.csv.gz")

# ONE taxonomy, loaded from the crosswalk.
#
# This module used to carry its own REGION/NONGEO sets and default everything
# else to "country-like". Two independently hand-maintained taxonomies disagreed:
# 12,480 rows (5.6% of 2010-2026) that the local classifier called country-like
# are labels `region_crosswalk.csv` explicitly calls region or nongeo - "Europe,
# Middle East & Africa", "Others", "Other Americas", "Rest of the World". The
# published "a quarter of geographic disclosure is not geographic" understated
# it. See DEF-016.
CROSSWALK = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "region_crosswalk.csv")
HAVEN_LABELS = {"cayman islands", "bermuda", "british virgin islands",
                "jersey", "guernsey", "isle of man", "marshall islands"}

ERAS = [(1976, 1997, "pre-SFAS 131"), (1998, 2009, "1998-2009"),
        (2010, 2026, "2010-2026")]


def load_buckets():
    import csv
    with open(CROSSWALK, encoding="utf-8") as fh:
        return {r["label"].lower(): r["kind"] for r in csv.DictReader(fh)}


def bucket(label, kinds):
    """Classify from the crosswalk. Anything absent is UNMAPPED, not a country.

    Defaulting an unrecognised label to "country-like" is what inflated the
    earlier figure: "Oceania", "Emerging Markets" and "North Sea" all counted as
    countries because they were not in a hardcoded exclusion list.
    """
    s = str(label).lower().strip()
    if s == "":
        return "blank"
    k = kinds.get(s)
    if k is None:
        return "unmapped"
    return {"country": "country-like", "haven": "incorporation domicile",
            "region": "multi-country region",
            "domestic": "domestic (firm's own country)",
            "nongeo": "not a place"}.get(k, k)


SEGMENT_MIN_FIRMS = 20_000
SEGMENT_MAX_FIRST_YEAR = 1990


def coverage_problems(df):
    """The DEF-013 gate, applied where the extract is READ.

    `fetch_segments.py` refuses to FILE an extract whose history starts after
    1990 or which carries fewer than 20,000 firms, because the defect it was
    written for was an extract that "worked", matched the probe's row count,
    and covered 8 of 50 years. Nothing applied the same test to the file on
    disk - so this module and `build_exhibit.py`, which regenerates a COMMITTED
    exhibit, would run on any `segments.csv.gz` at all. Measured: against a
    920-row synthetic extract `build_exhibit.py` wrote both artefacts and
    reported "country-like 8.3%, Cayman passes Japan 2004" with no warning. A
    gate that runs only at acquisition does not protect a file that arrived any
    other way - by hand, from a different subscription, or from an interrupted
    run. The thresholds are the acquisition gate's, deliberately: two different
    numbers for one question is how they drift apart. REV-012.
    """
    out = []
    if "datadate" in df:
        first = str(df["datadate"].min())[:4]
        if first.isdigit() and int(first) > SEGMENT_MAX_FIRST_YEAR:
            out.append(
                f"history starts in {first}. The segment record begins in "
                f"1976 and SFAS 131 changed the disclosure regime in FY1998 - "
                f"a window starting after that cannot show the break.")
    n_firms = df["gvkey"].nunique() if "gvkey" in df else 0
    if n_firms < SEGMENT_MIN_FIRMS:
        out.append(
            f"only {n_firms:,} firms. Compustat North America carries ~58,000 "
            f"companies and the historical segment file ~30,000; a much "
            f"smaller count means a partial or current-only table.")
    return out


def refuse_partial(df, who):
    probs = coverage_problems(df)
    if not probs:
        return
    print(f"  COVERAGE CHECK FAILED - {who} not written")
    for pr in probs:
        print(f"    - {pr}")
    sys.exit("This extract does not cover the record these numbers describe. "
             "See DEF-013; re-run src/fetch/fetch_segments.py --survey to "
             "compare libraries before extracting.")


def main():
    if not os.path.exists(SEGMENTS):
        sys.exit(f"missing {SEGMENTS}\nrun: python src/fetch/fetch_segments.py")

    df = pd.read_csv(SEGMENTS, dtype=str, low_memory=False)
    refuse_partial(df, "segment_label_landscape.json")
    g = df[df["stype"] == "GEOSEG"]
    # Rows are restated and reappear across fiscal years. Keeping only the
    # originally-sourced row is the standard fix; it halves the file.
    gd = g[g["datadate"].astype(str) == g["srcdate"].astype(str)].copy()
    gd["lab"] = gd["snms"].fillna("").str.strip()
    gd["yr"] = pd.to_datetime(gd["datadate"], errors="coerce").dt.year
    kinds = load_buckets()
    gd["bucket"] = gd["lab"].map(lambda l: bucket(l, kinds))

    print(f"GEOSEG rows {len(g):,} -> {len(gd):,} after restatement dedupe "
          f"({len(gd) / len(g):.1%}), {gd['gvkey'].nunique():,} firms")

    out = {"n_geoseg_rows": int(len(g)), "n_deduped": int(len(gd)),
           "n_firms": int(gd["gvkey"].nunique()), "eras": {}}

    print("\n[1] THE BLANK-LABEL BREAK: no region names before FY1998")
    print(f"    {'era':<16}{'rows':>10}{'blank label':>14}{'country-like':>14}")
    for lo, hi, name in ERAS:
        m = gd["yr"].between(lo, hi)
        if not m.sum():
            continue
        sub = gd[m]
        blank = sub["lab"].eq("").mean()
        ctry = sub["bucket"].eq("country-like").mean()
        print(f"    {name:<16}{len(sub):>10,}{blank:>14.1%}{ctry:>14.1%}")
        out["eras"][name] = {"rows": int(len(sub)), "blank_share": float(blank)}
    print("    Pre-1998 rows carry only the domestic/non-domestic flag in geotp.")
    print("    A country-level exhibit CANNOT start before 1998.")

    print("\n[2] TWO FIFTHS OF 'GEOGRAPHIC' DISCLOSURE IS NOT ONE COUNTRY")
    for lo, hi, name in ERAS[1:]:
        sub = gd[gd["yr"].between(lo, hi)]
        # SAME GUARD AS LOOP [1], WHICH HAS ONE. Loop [1] skips an era with no
        # rows and so never creates its key; this loop assigned into that key
        # unconditionally, so an extract whose history does not reach an era -
        # exactly what DEF-013 is about, and what `fetch_segments.py` refuses
        # to file - raised KeyError here instead of reporting the gap. REV-012.
        if not len(sub):
            print(f"    {name}: no rows")
            continue
        vc = sub["bucket"].value_counts()
        print(f"    {name}")
        for k in ("country-like", "incorporation domicile",
                  "multi-country region", "not a place",
                  "domestic (firm's own country)", "unmapped", "blank"):
            v = int(vc.get(k, 0))
            if v:
                print(f"      {k:<32}{v:>9,}{v / len(sub):>8.1%}")
        out["eras"][name]["buckets"] = {k: int(vc.get(k, 0))
                                        for k in vc.index}

    print("\n[3] AN INCORPORATION DOMICILE IN THE TOP DOZEN 'GEOGRAPHIES'")
    print(f"    {'era':<16}{'Cayman rows':>13}{'rank':>7}"
          f"{'Japan':>9}{'Germany':>9}")
    for lo, hi, name in ERAS:
        sub = gd[gd["yr"].between(lo, hi)]
        if not len(sub):
            continue
        # CASE-INSENSITIVE, LIKE THE EXHIBIT. This counted `lab` exactly while
        # `build_exhibit.py` counts `lab.str.lower() == label.lower()`, so the
        # two modules published different counts for the same label on the
        # SAME rows: 3,436 Cayman here against 3,440 there, 3,883 Japan against
        # 3,884, Germany identical. `build_exhibit.py`'s docstring says it
        # exists so that "one taxonomy, one dedupe rule, one generator" is not
        # repeated - the taxonomy was unified after DEF-016 and the
        # tracked-label counter was not. Vendor labels are free text and their
        # capitalisation is not data; folding case is the right rule, and it is
        # the rule the published exhibit already used. DEF-093.
        lc = sub["lab"].str.lower()
        vcl = lc.value_counts()
        cay = int(vcl.get("cayman islands", 0))
        rank = (list(vcl.index).index("cayman islands") + 1
                if "cayman islands" in vcl.index else None)
        print(f"    {name:<16}{cay:>13,}{str(rank):>7}"
              f"{int(vcl.get('japan', 0)):>9,}{int(vcl.get('germany', 0)):>9,}")
        out["eras"][name].update({"cayman_rows": cay, "cayman_rank": rank,
                                  "japan_rows": int(vcl.get("japan", 0)),
                                  "germany_rows": int(vcl.get("germany", 0)),
                                  "label_match": "case-insensitive"})

    modern = gd[gd["yr"].between(2010, 2026)]
    hav = modern["lab"].str.lower().isin(HAVEN_LABELS)
    print(f"\n    All incorporation havens together, 2010-2026: "
          f"{int(hav.sum()):,} rows ({hav.mean():.1%} of the era)")
    out["haven_rows_2010_2026"] = int(hav.sum())

    print("\n[4] THE CROSSWALK PROBLEM, SIZED")
    # EXCLUDE the blank pseudo-label. It is 42.3% of all deduped rows and is
    # entirely pre-1998 (OBS-005) - counting it inflated "top 25 cover 82.6%"
    # while the same entry said pre-1998 rows have no names. DEF-016.
    vc = gd.loc[gd["lab"].ne(""), "lab"].value_counts()
    cum = vc.cumsum() / vc.sum()
    print(f"    {len(vc):,} distinct non-blank labels; "
          f"{int((vc == 1).sum()):,} appear once")
    # `cum.iloc[n - 1]` FOR n LARGER THAN THE VOCABULARY. On the real extract
    # there are tens of thousands of labels and this never fired; on any
    # smaller one - a partial extract, a fixture, a single library - it raised
    # IndexError BEFORE the artefact write below, so the module produced nothing at
    # all and `run_pit.ps1` step [6/8] exited 1 with a traceback rather than a
    # coverage number. The measurement is still exact: with fewer than n
    # labels the top n cover everything. REV-012.
    for n in (25, 100, 500):
        share = float(cum.iloc[min(n, len(cum)) - 1]) if len(cum) else 1.0
        note = "" if n <= len(cum) else f"  (only {len(cum):,} labels exist)"
        print(f"    top {n:>3} labels cover {share:.1%} of rows{note}")
    out["n_distinct_labels"] = int(len(vc))
    out["n_labels_appearing_once"] = int((vc == 1).sum())

    p = os.path.join(config.RESULTS_DIR, "segment_label_landscape.json")
    config.write_json(out, p, indent=2)
    print(f"\nwrote {os.path.basename(p)}")


if __name__ == "__main__":
    main()
