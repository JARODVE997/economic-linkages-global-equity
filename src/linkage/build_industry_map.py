"""
Build NAICS 2017 -> ICIO industry, from the official concordance.

Why this can be nearly judgement-free
-------------------------------------
ICIO's 50 industries are ISIC Rev.4 aggregates and the Census concordance is at
ISIC 4-digit class level, so the chain is

    NAICS 6-digit  --(Census)-->  ISIC 4-digit  --(OECD readme)-->  ICIO industry

Both links are published by the bodies that define the classifications. My own
judgement enters only where a single NAICS code spans ISIC classes that ICIO puts
in DIFFERENT industries - and because ICIO is far coarser than ISIC, most
many-to-many correspondences collapse to one ICIO industry and the ambiguity
disappears. What remains is counted, not absorbed.

The two Census files are NOT an independent check - verified, not assumed
--------------------------------------------------------------------------
Census publishes ISIC->NAICS and NAICS->ISIC as separate downloads, and the plan
was to build the map from each and treat their disagreement as a sensitivity
measure. **They are the same table with the columns swapped.** Compared as sets
of (ISIC, NAICS) pairs: 1,652 in each, identical, zero on either side alone, and
even the partial-correspondence asterisks match on every row.

So the 100% agreement this script reports is a tautology and is labelled as one.
It is kept only as a guard: if a future Census release makes the two files
genuinely differ, the number stops being 100% and says so. It is NOT evidence
that the mapping is right, and the real sensitivity measure still has to come
from a second, independent route into industry - SIC, or a GICS consistency
check. See DEF-017.

Ambiguity is refused, not guessed
---------------------------------
A NAICS code implying two or more ICIO industries returns nothing, with basis
`ambiguous`. Assigning one of them would be a silent coin-flip on the axis the
whole study is about. Those firms fall through to the SIC route or stay unmapped,
and either way they are counted.

Usage
-----
    python src/linkage/build_industry_map.py
"""

from __future__ import annotations

import csv
import os
import re
import sys
from collections import Counter, defaultdict

import openpyxl

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config                                    # noqa: E402
from linkage import cell_map as cm               # noqa: E402

CONC = os.path.join(config.RAW_DIR, "concordance")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                   "reference", "naics_to_icio.csv")


_WIDTH_FMT = re.compile(r"^0+$")


class WidthError(ValueError):
    """An ISIC cell whose intended width the file does not state."""


def isic_code(cell):
    """ISIC code at the width the spreadsheet itself states.

    THIS IS THE FIX FOR DEF-018 AND IT IS NOT COSMETIC. Census stores ISIC codes
    as INTEGERS with a zero-padding number format, so ISIC 0610 (extraction of
    crude petroleum) arrives as the int 610. Stringify it naively and
    `map_industry_from_isic` truncates "610"[:2] -> "61" and returns
    J61 Telecommunications - a wrong answer that looks like a right one, because
    61 is a real ISIC division. Every ISIC division 01-09 fails this way:
    agriculture, forestry, fishing and all five mining divisions, which is the
    head of the production network and the part of it a linkage study most needs.

    The number format is the file's own statement of intended width: '0000' for a
    4-digit class, '000' for a 3-digit group. Where the file states no width this
    raises, because guessing is what produced the defect.
    """
    v = cell.value
    if v is None:
        return None
    s = re.sub(r"\D", "", str(v))
    if not s:
        return None
    if isinstance(v, str):
        return s                      # a string carries its own leading zeros
    fmt = (cell.number_format or "").strip()
    if not _WIDTH_FMT.match(fmt):
        raise WidthError(
            f"{cell.coordinate}: ISIC stored as a number ({v!r}) with "
            f"number_format {fmt!r}, which states no intended width. Refusing "
            f"to guess - see DEF-018.")
    width = len(fmt)
    if len(s) > width:
        raise WidthError(f"{cell.coordinate}: ISIC {v!r} is wider than its "
                         f"own format {fmt!r}")
    return s.zfill(width)


def read_pairs(path, isic_col, naics_col, part_isic_col, part_naics_col):
    """Return list of (isic, naics6, partial_isic, partial_naics).

    Read as cells, not values: the number format carries the leading zeros and
    values_only throws it away.
    """
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb.worksheets[0]
    out, widths = [], Counter()
    for row in ws.iter_rows(min_row=2):
        isic = isic_code(row[isic_col])
        nv = row[naics_col].value
        naics = re.sub(r"\D", "", str(nv)) if nv is not None else ""
        if not isic or len(naics) != 6:
            continue
        widths[len(isic)] += 1
        out.append((isic, naics,
                    str(row[part_isic_col].value or "").strip() == "*",
                    str(row[part_naics_col].value or "").strip() == "*"))
    wb.close()
    # ISIC Rev.4 has divisions (2), groups (3) and classes (4). Anything else
    # means the width logic above has drifted.
    bad = {w: c for w, c in widths.items() if w not in (2, 3, 4)}
    if bad:
        raise WidthError(f"{os.path.basename(path)}: ISIC codes at "
                         f"non-ISIC widths {bad}")
    print(f"  {os.path.basename(path)}: ISIC width histogram "
          f"{dict(sorted(widths.items()))}")
    return out


def to_icio(pairs, isic_index):
    """naics6 -> {icio industry}, plus the ISIC codes that could not be mapped."""
    m = defaultdict(set)
    unmapped_isic = Counter()
    for isic, naics, _pi, _pn in pairs:
        ind, basis = cm.map_industry_from_isic(isic, isic_index)
        if ind is None:
            unmapped_isic[f"{isic}:{basis}"] += 1
            continue
        m[naics].add(ind)
    return m, unmapped_isic


def main():
    a = os.path.join(CONC, "ISIC_4_to_2017_NAICS.xlsx")
    b = os.path.join(CONC, "2017_NAICS_to_ISIC_4.xlsx")
    for p in (a, b):
        if not os.path.exists(p):
            sys.exit(f"missing {p}\nrun: python src/fetch/fetch_concordance.py")

    _, isic_index = cm.load_industries()

    # column order differs between the two files - read each by its own layout
    pa = read_pairs(a, isic_col=1, naics_col=4, part_isic_col=0, part_naics_col=3)
    pb = read_pairs(b, isic_col=4, naics_col=1, part_isic_col=3, part_naics_col=0)
    print(f"pairs: ISIC->NAICS file {len(pa):,}   NAICS->ISIC file {len(pb):,}")

    ma, ua = to_icio(pa, isic_index)
    mb, ub = to_icio(pb, isic_index)
    print(f"NAICS codes covered: side A {len(ma):,}   side B {len(mb):,}")
    if ua or ub:
        tot = sum(ua.values()) + sum(ub.values())
        print(f"  ISIC codes that map to no ICIO industry: {tot:,} pair rows")
        for k, v in (ua + ub).most_common(6):
            print(f"    {k}  x{v}")

    # ---- the sensitivity measure -------------------------------------------
    both = set(ma) & set(mb)
    agree = sum(1 for n in both if ma[n] == mb[n])
    only_a, only_b = set(ma) - set(mb), set(mb) - set(ma)
    print("\nTWO-SIDED CHECK  (tautological - the two Census files are the same")
    print("  table column-swapped, verified pair-for-pair. Kept as a guard only.)")
    print(f"  NAICS in both files: {len(both):,}; identical ICIO set: {agree:,} "
          f"({agree / max(len(both), 1):.1%})")
    print(f"  in one file only: A {len(only_a):,}, B {len(only_b):,}")
    disagree = [n for n in both if ma[n] != mb[n]]
    for n in sorted(disagree)[:6]:
        print(f"    {n}: A={sorted(ma[n])}  B={sorted(mb[n])}")

    # ---- resolve -----------------------------------------------------------
    rows, stats = [], Counter()
    for n in sorted(set(ma) | set(mb)):
        sa, sb = ma.get(n, set()), mb.get(n, set())
        union = sa | sb
        if sa and sb and sa == sb and len(union) == 1:
            basis = "both_agree"
        elif len(union) == 1:
            basis = "one_side_only" if not (sa and sb) else "both_agree"
        else:
            basis = "ambiguous"
        ind = next(iter(union)) if len(union) == 1 else ""
        stats[basis] += 1
        rows.append({"naics": n, "icio_industry": ind, "basis": basis,
                     "n_candidates": len(union),
                     "candidates": "|".join(sorted(union)) if basis == "ambiguous" else ""})

    print(f"\nRESOLUTION of {len(rows):,} NAICS codes")
    for k, v in stats.most_common():
        print(f"  {k:<16}{v:>7,}{v / len(rows):>8.1%}")
    pa_set, pb_set = {p[:2] for p in pa}, {p[:2] for p in pb}
    print(f"  distinct (ISIC, NAICS) pairs: A {len(pa_set):,}  B {len(pb_set):,}  "
          f"identical {len(pa_set & pb_set):,}  "
          f"A-only {len(pa_set - pb_set):,}  B-only {len(pb_set - pa_set):,}")

    # ---- truncated fallbacks, by TRUE unanimity ----------------------------
    # Compustat sometimes carries fewer than six NAICS digits. A shorter code
    # inherits an ICIO industry only if EVERY six-digit descendant agrees, and
    # an AMBIGUOUS descendant counts as disagreement - it is the strongest
    # available evidence that the parent spans industries.
    #
    # DEF-019. The first version of this block built the vote only from children
    # that had already resolved, silently dropping the ambiguous ones. NAICS 3363
    # (motor vehicle parts) has eight children: seven ambiguous, spanning C22
    # through C302T309, and one resolved - 336370, motor vehicle metal stamping,
    # C25. The vote saw a single value, called it unanimous, and sent every
    # short-coded motor-vehicle-parts firm (444 of them) to fabricated metal.
    # Excluding the ambiguous cases inverted the rule: the more uncertain a
    # parent was, the more confident the fallback became.
    by_prefix = defaultdict(set)
    for r in rows:
        mark = "<ambiguous>" if r["basis"] == "ambiguous" else r["icio_industry"]
        if not mark:
            continue
        for L in (2, 3, 4, 5):
            by_prefix[r["naics"][:L]].add(mark)
    added = refused_amb = refused_split = 0
    for pref, inds in sorted(by_prefix.items()):
        if len(inds) == 1 and "<ambiguous>" not in inds:
            rows.append({"naics": pref, "icio_industry": next(iter(inds)),
                         "basis": f"prefix{len(pref)}_unanimous",
                         "n_candidates": 1, "candidates": ""})
            added += 1
        elif "<ambiguous>" in inds:
            refused_amb += 1
        else:
            refused_split += 1
    print(f"  prefix fallbacks added (unanimous over ALL children): {added:,}")
    print(f"  prefixes refused: {refused_amb:,} have an ambiguous child, "
          f"{refused_split:,} split across resolved industries")

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["naics", "icio_industry", "basis",
                                           "n_candidates", "candidates"])
        w.writeheader()
        w.writerows(rows)
    print(f"\nwrote {os.path.relpath(OUT, config.HERE)}  ({len(rows):,} entries)")

    # ROWS ARE NOT PAIRS, AND THE ARTEFACT PRINTED BOTH UNDER ONE NAME.
    # `pairs_a`/`pairs_b` counted ROWS - 4-tuples including the two
    # partial-correspondence asterisk flags - while the note beside them
    # counted DISTINCT (isic, naics) pairs, so the file said 1653 and 1,652
    # one key apart and both were right about different things. The comment
    # above the note says it was derived rather than typed precisely so that
    # DEF-014 could not happen again; deriving it from a different quantity
    # left the same contradiction in place. Both are now named for what they
    # are, and the difference is reported rather than left to be spotted.
    # DEF-093.
    set_a = set(q[:2] for q in pa)
    set_b = set(q[:2] for q in pb)
    shared = set_a & set_b
    summ = {"rows_a": len(pa), "rows_b": len(pb),
            "distinct_pairs_a": len(set_a), "distinct_pairs_b": len(set_b),
            "distinct_pairs_shared": len(shared),
            "pairs_only_in_a": len(set_a - set_b),
            "pairs_only_in_b": len(set_b - set_a),
            "duplicate_rows_a": len(pa) - len(set_a),
            "duplicate_rows_b": len(pb) - len(set_b),
            "naics_both_files": len(both), "naics_identical": agree,
            "agreement_rate": agree / max(len(both), 1),
            "agreement_is_tautological": True,
            "agreement_note": (f"the two Census files are the same "
                               f"correspondence column-swapped - "
                               f"{len(pa):,} and {len(pb):,} rows carrying "
                               f"{len(set_a):,} and {len(set_b):,} distinct "
                               f"(ISIC, NAICS) pairs, {len(shared):,} of them "
                               f"shared, {len(set_a - set_b):,} only in the "
                               f"first and {len(set_b - set_a):,} only in the "
                               f"second. This rate cannot be evidence of "
                               f"correctness."),
            "resolution": dict(stats), "prefix_entries": added,
            "prefix_refused_ambiguous_child": refused_amb,
            "prefix_refused_split": refused_split,
            "disagreements": {n: {"a": sorted(ma[n]), "b": sorted(mb[n])}
                              for n in sorted(disagree)[:40]}}
    p = os.path.join(config.RESULTS_DIR, "industry_map_build.json")
    config.write_json(summ, p, indent=2)
    print(f"wrote {os.path.basename(p)}")


if __name__ == "__main__":
    main()
