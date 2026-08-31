"""
Build `exhibit_segment_geography.html` from the segment extract.

Why this file exists at all
---------------------------
It did not, until REV-005. The exhibit and its backing JSON were hand-made: an
audit grepped the whole repository and found **zero** references to
`exhibit_segment_geography` in any `.py`, `.md` or `.ps1`. In a repository whose
stated purpose is that every number is traceable to the code that produced it,
the one visual deliverable was the one artefact with no code behind it - and
`check_repo.py` could not notice, because check [3] reads only `manifest_raw_*`
and check [4] hashes only Python.

It had already drifted. The page said the crosswalk covers 144 labels; the
committed `region_crosswalk.csv` has 201. Reconciling the exhibit's series
against `segment_label_landscape.json` showed the exhibit carrying 1,073 FEWER
rows and 1,725 MORE unmapped - impossible unless the crosswalk had grown between
the two runs, which it had. `label_landscape.py`'s own docstring was quoting the
exhibit's stale numbers back rather than the JSON its own `main()` writes.

So: one taxonomy, one dedupe rule, one generator. This module imports
`label_landscape` rather than re-implementing `bucket()`, because two
independently maintained classifiers disagreeing by 12,480 rows is DEF-016 and
it is not being repeated for the sake of a chart.

The final year is checked for completeness
------------------------------------------
Compustat restates and backfills, so the most recent fiscal year in an extract
is usually short. The previous page took its headline KPIs from the last year in
the series with no check: 2025 carried 12,501 rows against 13,258 in 2024, 5.7%
down, and both headline numbers were drawn from it. This module marks a final
year that falls more than PROVISIONAL_DROP below its predecessor, says so on the
page, and takes the KPIs from the last year it believes is complete.

Usage
-----
    python src/segments/build_exhibit.py
"""

from __future__ import annotations

import json
import os
import sys
from collections import Counter

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config                                    # noqa: E402
from segments import label_landscape as ll       # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(HERE, "exhibit_template.html")
OUT_HTML = os.path.join(config.HERE, "exhibit_segment_geography.html")
OUT_JSON = os.path.join(config.RESULTS_DIR, "exhibit_segment_geography.json")

FIRST_YEAR = 1998          # SFAS 131. Before this the labels are blank - OBS-005.
KEYS = ["country-like", "incorporation domicile", "multi-country region",
        "not a place", "unmapped"]
TRACKED = ["Cayman Islands", "Japan", "Germany"]
PROVISIONAL_DROP = 0.03
MAX_PROVISIONAL = 2


def crossing_year(years, a, b):
    """First year in which series `a` exceeds series `b`, or None."""
    for y, x, z in zip(years, a, b):
        if x > z:
            return y
    return None


def main():
    if not os.path.exists(ll.SEGMENTS):
        sys.exit(f"missing {ll.SEGMENTS}\nrun: python src/fetch/fetch_segments.py")

    df = pd.read_csv(ll.SEGMENTS, dtype=str, low_memory=False)
    # THE SAME GATE THE ACQUISITION PATH APPLIES. This module OVERWRITES a
    # committed exhibit and a committed JSON from whatever is on disk. REV-012.
    ll.refuse_partial(df, "exhibit_segment_geography.html/.json")
    g = df[df["stype"] == "GEOSEG"]
    gd = g[g["datadate"].astype(str) == g["srcdate"].astype(str)].copy()
    dedupe_removed = 1 - len(gd) / len(g)
    gd["lab"] = gd["snms"].fillna("").str.strip()
    gd["yr"] = pd.to_datetime(gd["datadate"], errors="coerce").dt.year
    kinds = ll.load_buckets()
    gd["bucket"] = gd["lab"].map(lambda l: ll.bucket(l, kinds))

    pre = gd[gd["yr"] < FIRST_YEAR]
    blank_pre = (pre["bucket"] == "blank").mean() if len(pre) else 0.0

    # The series stops at the last year with data. Whether that year is COMPLETE
    # is a separate question and is answered below rather than assumed.
    panel = gd[gd["yr"] >= FIRST_YEAR]
    years = sorted(int(y) for y in panel["yr"].dropna().unique())
    rows_total, comp, counts = [], {k: [] for k in KEYS}, {k: [] for k in TRACKED}
    for y in years:
        sl = panel[panel["yr"] == y]
        n = len(sl)
        rows_total.append(int(n))
        b = Counter(sl["bucket"])
        for k in KEYS:
            comp[k].append(round(100.0 * b.get(k, 0) / n, 2) if n else 0.0)
        lc = sl["lab"].str.lower()
        for t in TRACKED:
            counts[t].append(int((lc == t.lower()).sum()))

    # Walk back while each year is materially short of the three before it.
    # One step is not enough: 2026 is 92% down (obviously partial) and 2025 a
    # further 5.7%, which is the ordinary Compustat backfill lag rather than a
    # fact about the world.
    #
    # The test is deliberately WEAK, and the cap is doing real work. This series
    # is not smooth - 10 of its 29 years fall more than 3% below the median of
    # the prior three (eight of them not counting the two provisional years),
    # including four consecutive years in 2015-2018 - so the
    # rule cannot distinguish "incomplete" from "genuinely smaller" on its own.
    # MAX_PROVISIONAL bounds how far it can walk, and the page states which
    # years it excluded and why, so a reader can disagree with the judgement
    # rather than having it hidden in a KPI.
    prov_years = []
    last_i = len(years) - 1
    while last_i >= 3 and len(prov_years) < MAX_PROVISIONAL:
        base = sorted(rows_total[last_i - 3:last_i])[1]      # median of prior 3
        if rows_total[last_i] >= base * (1 - PROVISIONAL_DROP):
            break
        prov_years.append(years[last_i])
        last_i -= 1
    provisional = bool(prov_years)
    last_year = years[last_i]

    nonblank = gd[gd["bucket"] != "blank"]
    coverage = (nonblank["bucket"] != "unmapped").mean()
    n_labels = nonblank["lab"].nunique()
    once = int((nonblank["lab"].value_counts() == 1).sum())

    data = {"years": years, "composition": comp, "counts": counts,
            "rows_total": rows_total,
            "last_complete_year": int(last_year),
            "provisional_years": [int(y) for y in prov_years],
            "kpi_index": int(last_i)}
    config.write_json(data, OUT_JSON, indent=1)

    xj = crossing_year(years, counts["Cayman Islands"], counts["Japan"])
    xg = crossing_year(years, counts["Cayman Islands"], counts["Germany"])
    prov_note = ""
    if provisional:
        detail = "; ".join(
            f"{y} {rows_total[years.index(y)]:,} rows"
            for y in sorted(prov_years))
        norm = sorted(rows_total[last_i - 2:last_i + 1])[1]
        prov_note = (f" {detail} - against about {norm:,} a year through "
                     f"{last_year}. Compustat backfills, so the most recent "
                     f"fiscal years in any extract are short; they are plotted "
                     f"and every headline figure on this page is taken from "
                     f"{last_year}, the last year believed complete.")

    html = open(TEMPLATE, encoding="utf-8").read()
    for token, value in {
        "DATA": json.dumps(data, separators=(",", ":")),
        "LASTYEAR": str(last_year),
        "PROVISIONAL": prov_note,
        "XJAPAN": str(xj or "never"),
        "XGERMANY": str(xg or "never"),
        "JPNLAST": f"{counts['Japan'][last_i]:,}",
        "NLABELS": f"{n_labels:,}",
        "NONCE": f"{once:,}",
        "BLANKPRE": f"{blank_pre:.1%}",
        "DEDUPE": f"{dedupe_removed:.1%}",
        "CROSSWALKN": f"{len(kinds):,}",
        "COVERAGE": f"{coverage:.1%}",
        "NOTCOUNTRY": f"{100 - comp['country-like'][last_i]:.0f}%",
    }.items():
        html = html.replace("{{" + token + "}}", value)
    if "{{" in html:
        sys.exit(f"unreplaced template token(s): "
                 f"{sorted(set(__import__('re').findall(r'{{[A-Z]+}}', html)))}")
    # ATOMIC, like the JSON sibling written above. This one line truncated a
    # committed artefact before writing it and leaked the handle, in the same
    # function whose JSON write had already been converted - the conversion
    # pass matched `json.dump(..., open(...))` and this is a plain `.write`.
    # A sweep that matches a pattern finds what matches the pattern.
    # REV-012.
    config.write_text(html, OUT_HTML)

    print(f"years {years[0]}-{years[-1]}  rows {sum(rows_total):,}")
    print(f"  provisional (incomplete) years: {prov_years or 'none'}")
    print(f"  headline year {last_year}: country-like "
          f"{comp['country-like'][last_i]:.1f}%, Cayman "
          f"{counts['Cayman Islands'][last_i]:,}, Japan "
          f"{counts['Japan'][last_i]:,}, Germany {counts['Germany'][last_i]:,}")
    print(f"  Cayman passes Japan {xj}, Germany {xg}")
    print(f"  crosswalk {len(kinds):,} labels; coverage of non-blank rows "
          f"{coverage:.1%}; {n_labels:,} distinct labels, {once:,} appear once")
    print(f"\nwrote {os.path.basename(OUT_HTML)} and {os.path.basename(OUT_JSON)}")


if __name__ == "__main__":
    main()
