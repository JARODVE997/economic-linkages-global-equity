"""
Build SIC 1987 -> ICIO industry, through the published Census NAICS chain.

Why a second route exists at all
--------------------------------
This repository has never had a genuine sensitivity measure for the industry
assignment. The plan was two independent routes whose disagreement rate would
be the measure; the two Census ISIC files turned out to be one table with the
columns swapped, so their "100% agreement" is a tautology (DEF-017), and the
GICS cross-check that stood in for it is a tripwire whose plausible-set was
revised after seeing what it flagged (DEF-021).

Compustat hands us the real thing for free: `sich` and `naicsh` sit on the SAME
fiscal-year record, and 73.1% of firm-years carry both. Two classifications, one
firm, one date. Their disagreement is a measurement, not an artefact.

The chain, and what it costs
----------------------------
SIC does not reach ICIO in one step:

    sich (1987 SIC) -> NAICS 2002 -> 2007 -> 2012 -> 2017 -> ISIC -> ICIO

Four Census hops before the ISIC map this repository already has. Every hop is
published by the body that defines the classification, so no judgement is added
- but every hop is many-to-many and the ambiguity COMPOUNDS. Attrition is
reported at each one, because a disagreement rate computed over a chain that
silently dropped half its inputs is measuring the chain, not the classifications.

Ambiguity is refused, not resolved
----------------------------------
A SIC code whose chain reaches two or more ICIO industries returns nothing, with
basis `ambiguous`. Same rule as `build_industry_map.py`, for the same reason:
picking one would be a silent coin-flip on the axis being measured.

Usage
-----
    python src/linkage/build_sic_map.py
"""

from __future__ import annotations

import csv
import os
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config                                    # noqa: E402

CONC = os.path.join(config.RAW_DIR, "concordance")
NAICS_MAP = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "reference", "naics_to_icio.csv")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                   "reference", "sic_to_icio.csv")

# file, header row index, from-column, to-column
CHAIN = [
    ("1987_SIC_to_2002_NAICS.xls", 0, 0, 2),
    ("2002_to_2007_NAICS.xls",     2, 0, 2),
    ("2007_to_2012_NAICS.xls",     2, 0, 2),
    ("2012_to_2017_NAICS.xlsx",    2, 0, 2),
]


def _norm(v):
    """Cell to string, without the float artefact.

    xlrd returns every numeric cell as a float, so SIC 0111 arrives as 111.0
    and NAICS 111110 as 111110.0. Stripping non-digits from the STRING gives
    "1110" and "1111400" - the decimal point's trailing zero silently becomes
    part of the code. Convert through int first.
    """
    if v is None:
        return ""
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    return str(v).strip()


def load_sheet(name):
    path = os.path.join(CONC, name)
    if not os.path.exists(path):
        sys.exit(f"missing {path}\nrun: .\\py.ps1 src\\fetch\\fetch_concordance.py")
    if name.endswith(".xlsx"):
        import openpyxl
        wb = openpyxl.load_workbook(path, data_only=True)
        ws = wb.worksheets[0]
        rows = [[_norm(c) for c in row] for row in ws.iter_rows(values_only=True)]
        wb.close()
        return rows
    import xlrd
    wb = xlrd.open_workbook(path)
    sh = wb.sheet_by_index(0)
    return [[_norm(sh.cell_value(r, c)) for c in range(sh.ncols)]
            for r in range(sh.nrows)]


def sic4(code):
    """SIC is ALWAYS four digits. 0111 arrives as 111 and must be padded.

    89 of the 2,164 codes in the Census file are three digits, and they are not
    a different level of the hierarchy - SIC has no three-digit codes. They are
    0111 through 0999: agriculture, forestry and fishing, which is the head of
    the production network and the same range DEF-018 destroyed in the ISIC
    file. Unlike ISIC, where 3-digit groups and 4-digit classes both exist and
    the width had to be read from the cell format, here the rule is
    unambiguous - so it is asserted rather than inferred.
    """
    if not code.isdigit():
        return None
    if len(code) > 4:
        return None
    return code.zfill(4)


def read_hop(name, hdr, ci, co, width_fix=None):
    """Return {from_code: {to_code}} plus the rows that could not be read."""
    rows = load_sheet(name)
    m, skipped = defaultdict(set), Counter()
    for r in rows[hdr + 1:]:
        a = r[ci] if ci < len(r) else ""
        b = r[co] if co < len(r) else ""
        if width_fix:
            a = width_fix(a) or ""
        if not a or not b.isdigit():
            if a or b:
                skipped[f"{a[:12] or '-'} -> {b[:12] or '-'}"] += 1
            continue
        m[a].add(b)
    return m, skipped


def main():
    print("SIC 1987 -> ICIO, via the published Census NAICS chain\n")

    hops, all_skipped = [], []
    for i, (name, hdr, ci, co) in enumerate(CHAIN):
        fix = sic4 if i == 0 else None
        m, skipped = read_hop(name, hdr, ci, co, fix)
        hops.append((name, m))
        all_skipped.append((name, skipped))
        widths = Counter(len(k) for k in m)
        print(f"  {name:<28}{len(m):>6,} source codes  widths "
              f"{dict(sorted(widths.items()))}"
              + (f"  ({sum(skipped.values())} rows skipped)" if skipped else ""))
        if i == 0:
            padded = sum(1 for k in m if k.startswith("0"))
            print(f"    {padded} SIC codes begin with 0 after padding - "
                  f"agriculture, forestry and fishing. See DEF-058.")

    # ---- walk the chain, measuring attrition at every hop -------------------
    print("\nCHAIN ATTRITION  (a code that reaches nothing is dropped, and the")
    print("drop is reported - a disagreement rate over a silently truncated")
    print("chain measures the chain, not the classifications)")
    current = {k: set(v) for k, v in hops[0][1].items()}
    print(f"  after {CHAIN[0][0]:<28}{len(current):>6,} SIC codes carry "
          f"{sum(len(v) for v in current.values()):>7,} NAICS 2002 codes")
    for (name, m), (label, _, _, _) in zip(hops[1:], CHAIN[1:]):
        nxt, lost = {}, 0
        for sic, codes in current.items():
            mapped = set()
            for c in codes:
                mapped |= m.get(c, set())
            if mapped:
                nxt[sic] = mapped
            else:
                lost += 1
        current = nxt
        print(f"  after {label:<28}{len(current):>6,} SIC codes carry "
              f"{sum(len(v) for v in current.values()):>7,} codes"
              + (f"   ({lost} SIC codes lost here)" if lost else ""))

    # ---- NAICS 2017 -> ICIO, reusing the map already built ------------------
    with open(NAICS_MAP, encoding="utf-8") as fh:
        naics_icio = {r["naics"]: r["icio_industry"]
                      for r in csv.DictReader(fh)
                      if r["icio_industry"] and r["basis"] != "ambiguous"}

    rows, stats = [], Counter()
    for sic in sorted(current):
        inds = {naics_icio[n] for n in current[sic] if n in naics_icio}
        if not inds:
            stats["unmapped"] += 1
            basis, ind = "unmapped", ""
        elif len(inds) == 1:
            stats["resolved"] += 1
            basis, ind = "resolved", next(iter(inds))
        else:
            stats["ambiguous"] += 1
            basis, ind = "ambiguous", ""
        rows.append({"sic": sic, "icio_industry": ind, "basis": basis,
                     "n_candidates": len(inds),
                     "candidates": "|".join(sorted(inds)) if len(inds) > 1 else "",
                     "n_naics2017": len(current[sic])})

    print(f"\nRESOLUTION of {len(rows):,} SIC codes that survived the chain")
    for k, v in stats.most_common():
        print(f"  {k:<12}{v:>7,}{v / len(rows):>8.1%}")

    # 2-digit major-group fallback, unanimous only - same rule as the NAICS map
    by_mg = defaultdict(set)
    for r in rows:
        by_mg[r["sic"][:2]].add(r["icio_industry"] or "<none>")
    added = 0
    for mg, inds in sorted(by_mg.items()):
        if len(inds) == 1 and "<none>" not in inds:
            rows.append({"sic": mg, "icio_industry": next(iter(inds)),
                         "basis": "majorgroup_unanimous", "n_candidates": 1,
                         "candidates": "", "n_naics2017": 0})
            added += 1
    print(f"  2-digit major groups added (unanimous over all children): {added}")

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["sic", "icio_industry", "basis",
                                           "n_candidates", "candidates",
                                           "n_naics2017"])
        w.writeheader()
        w.writerows(rows)
    print(f"\nwrote {os.path.relpath(OUT, config.HERE)}  ({len(rows):,} entries)")

    summ = {"chain": [c[0] for c in CHAIN],
            "sic_codes_in": len(hops[0][1]),
            "sic_codes_surviving_chain": len(current),
            "resolution": dict(stats), "majorgroup_entries": added,
            "skipped_rows": {n: dict(s) for n, s in all_skipped if s},
            "note": ("SIC codes are zero-padded to four digits: 89 arrive from "
                     "Census as three digits, which are 0111-0999 and not a "
                     "separate level. See DEF-058.")}
    p = os.path.join(config.RESULTS_DIR, "sic_map_build.json")
    config.write_json(summ, p, indent=2)
    print(f"wrote {os.path.basename(p)}")


if __name__ == "__main__":
    main()
