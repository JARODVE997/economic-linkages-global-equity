"""
Read one ICIO year and prove we understand its shape before using it.

A misread input-output table does not raise; it silently yields plausible
coefficients. So this module does not merely parse - it tries to fail.

Two independent identities, and the second one is the point
-----------------------------------------------------------
ROW identity      sum over ALL columns of row i  ==  OUT_i
COLUMN identity   sum over SECTOR ROWS of intermediate column j
                  + TLS_j + VA_j                  ==  OUT_j

The row identity checks that we read every cell and aligned the OUT column. It
cannot check anything else: the intermediate and final-demand blocks together
are every column, so the row sum is **invariant to where the boundary between
them falls**. Misclassify all 486 final-demand columns as intermediate and the
row identity still passes to 1e-6 - while the coefficient matrix, which is
defined by exactly that boundary, is garbage. That was a real hole in this gate
until DEF-009.

The column identity is the one that depends on the split. It holds only for
intermediate columns, because only they are produced by a sector and therefore
decompose into inputs plus taxes plus value added. A final-demand column
misfiled as intermediate fails it immediately.

Rounding, and why the tolerance is signed
-----------------------------------------
Cells are published rounded to 2-4 decimals, so each row sums 4,536 rounded
numbers and inherits an absolute error of order 0.01 - negligible against a row
of 52,000, and 0.1% of a row of 9. A flat relative tolerance therefore fails the
smallest sectors on a perfect parse (DEF-007), and gating on the *trend* in
absolute error fails too, because published precision tracks magnitude
(DEF-008).

What actually discriminates is the SIGN. A misparse drops a systematic fraction
of every row, so (sum - OUT)/OUT acquires a consistent sign of that magnitude.
Rounding is symmetric noise and cancels in the median.

Layout, read from the 2025 SML files rather than assumed:

    column 0            V1, the row label
    columns 1..4050     intermediate demand, <ISO3>_<ISIC>
    next 486            final demand, <ISO3>_<CAT>, CAT in FINAL_DEMAND
    last column         OUT
    rows                <ISO3>_<ISIC>, then TLS, VA, OUT

Usage
-----
    python src/linkage/icio_structure.py --edition 2025 --year 1995
    python src/linkage/icio_structure.py --edition 2025 --all-years

Exit status is 1 if any assessed year fails, so this can gate a pipeline.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import statistics as st
import sys
import zipfile
from collections import OrderedDict

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402

FINAL_DEMAND = ("HFCE", "NPISH", "GGFC", "GFCF", "INVNT", "DPABR")
TAIL_ROWS = ("TLS", "VA", "OUT")

# Enforced. See the module docstring for why signed, and why on large rows only.
MAX_SIGNED_BIAS_LARGE = 1e-5
MAX_REL_LARGE = 1e-4
MAX_MEDIAN_ABS = 0.10
MAX_NONPOSITIVE_OUT_FRAC = 0.05

# A TAIL statistic, added after mutation testing showed every enforced number
# above is a MEDIAN - i.e. a majority vote. A defect confined to a minority of
# rows or columns is invisible to all four: at 49% of rows short by 10% the gate
# reported median_abs = 0.010, which is inside the range every real year
# produces, and 50 of 4,050 rows halved passed with no failure recorded at all.
# That is the shape of a block misalignment, a truncated read, or one country's
# fifty sectors going missing.
#
# The division of labour is deliberate and it is what makes both halves
# defensible:
#
#   the SIGNED MEDIAN catches a defect that touches EVERY entry a little
#                     (a dropped column moves 4,536 rows by 1/4,536 each)
#   the TAIL          catches a defect that touches FEW entries a lot
#                     (a misaligned block moves 50 rows by 50% each)
#
# Neither can do the other's job, and the gap between them - a defect touching
# few entries by less than the data's own noise - is unreachable by any test on
# this file and is stated as a limit rather than papered over.
#
# An entry is an outlier only if BOTH hold:
#   (1) its absolute residual exceeds ABS_OUTLIER_MULT x the TABLE'S OWN median
#       residual. Self-calibrating, so it carries no assumption about units,
#       magnitude, or how many cells were summed - DEF-007 and DEF-011's lesson.
#   (2) its RELATIVE residual exceeds OUTLIER_REL. Condition (1) alone fires on
#       real data: 24 to 128 entries per year clear it, and they are structured
#       rather than random - 56 of 81 real-estate rows (`_L`) in 2022 miss the
#       row identity by a systematic +6.5e-5, some 250x the table-wide bias
#       of -2.55e-7 in that year.
#       That is the publisher's own balancing of imputed rents, not a parse
#       defect, and a gate that fails on it is a gate nobody will keep. OBS-007.
#
# OUTLIER_REL IS CALIBRATED, NOT CHOSEN. Measured across all 28 reference years
# of the 2025 edition: the largest relative residual among condition-(1)
# outliers is 8.65e-04 (1998). 5e-3 is 5.8x that, and zero entries in 28 years
# clear both conditions - which is why the tolerance below is zero rather than a
# fraction. Re-measure before touching either number.
ABS_OUTLIER_MULT = 50.0
OUTLIER_REL = 5e-3
MAX_OUTLIER_FRAC = 0.0

# Reported, never enforced. Absolute rounding error grows sub-linearly with row
# size on a perfect parse because precision tracks magnitude - DEF-008.
DECILE_TREND_ADVISORY = 4.0


class ParseError(RuntimeError):
    """The file does not have the shape this module knows how to read."""


def find_member(edition, year):
    root = os.path.join(config.RAW_DIR, "icio", str(edition))
    if not os.path.isdir(root):
        raise ParseError(f"no raw ICIO for edition {edition} at {root}")
    for fn in sorted(os.listdir(root)):
        if not fn.endswith(".zip"):
            continue
        path = os.path.join(root, fn)
        try:
            with zipfile.ZipFile(path) as z:
                for m in z.namelist():
                    # ONE implementation of the naming rule, shared with
                    # --all-years discovery. Two copies of it disagreed:
                    # `find_member` learned the 2021 convention and discovery
                    # did not, so an edition the parser could read reported
                    # zero years. Same family as DEF-078/080/081 - a rule
                    # written twice.
                    if year_of_member(m) == int(year):
                        return path, m
        except zipfile.BadZipFile:
            print(f"  [warn] {fn} is not a readable zip - skipped")
    raise ParseError(f"year {year} not found in any zip under {root}")


MEMBER_YEAR_RX = re.compile(r"^(?:(\d{4})_|icio\d{4}_(\d{4})\.)", re.I)


def year_of_member(member):
    """Reference year from a zip member name, across both OECD conventions.

    `2013_SML.csv` -> 2013 and `ICIO2021_2013.csv` -> 2013. Returns None for
    anything else rather than guessing, so a readme or an annex inside the
    same zip is skipped rather than becoming a year.
    """
    base = os.path.basename(member)
    if not base.lower().endswith(".csv"):
        return None
    m = MEMBER_YEAR_RX.match(base)
    if not m:
        return None
    return int(m.group(1) or m.group(2))


SPLIT_OK_RX = re.compile(r"[A-Z]{3}|[A-Z]{2}[0-9]")


def split_label(lab):
    """'AGO_A01' -> ('AGO', 'A01'). Raises rather than guessing.

    An unsplittable label used to fall through into the intermediate block,
    putting None into the country and industry lists and silently inflating the
    matrix. A label we cannot parse means we do not understand the file.
    """
    country, sep, rest = lab.partition("_")
    # THREE LETTERS, OR THE SPLIT-ECONOMY SHAPE. The 2021 edition keeps
    # OECD's China and Mexico splits as separate entries - CN1, CN2, MX1,
    # MX2 - so an `isalpha()` guard rejected every 2021 file at the first
    # Mexican column. The first fix relaxed it to "three upper-case
    # alphanumerics starting with a letter", which was far too wide: `A01_02`,
    # `C17_18` and `J62_63` are real ICIO INDUSTRY codes and all three then
    # parsed as countries `A01`, `C17`, `J62`. This function is the boundary
    # detector for the intermediate/final-demand split, so a label that
    # silently parses the wrong way does not raise anywhere - it moves a
    # column into the wrong block. DEF-084.
    #
    # The admissible shapes are exactly two: an ISO3 code, or two letters and
    # one digit. Nothing else.
    ok = bool(SPLIT_OK_RX.fullmatch(country))
    if not sep or not ok:
        raise ParseError(
            f"cannot parse column/row label {lab!r} as <ISO3>_<CODE>. The "
            "vocabulary of this edition differs from the 2025 SML files; "
            "extend the parser rather than letting this label be bucketed.")
    return country, rest


def assess(values, label, kind):
    """Signed-bias assessment of an identity residual.

    `values` is a list of (name, reference, computed). Returns a dict with the
    same keys whether it passes, fails, or has too little data - a short-circuit
    that omits keys turns the worst input into the least informative output.
    """
    blank = {
        "kind": kind, "label": label, "n": 0, "n_excluded_nonpositive": 0,
        "median_abs": None, "median_rel_large": None, "median_signed_large": None,
        "decile_trend": None, "ref_min": None, "ref_max": None, "deciles": [],
        "n_outliers": 0, "outlier_frac": None, "outlier_bound": None,
        "worst": [], "passed": False, "failures": [],
    }

    usable = [(n, r, c) for n, r, c in values if r > 0]
    excluded = len(values) - len(usable)
    blank["n"] = len(usable)
    blank["n_excluded_nonpositive"] = excluded

    if len(usable) < 100:
        blank["failures"] = [f"only {len(usable)} usable {label} to assess"]
        return blank

    frac_excluded = excluded / max(len(values), 1)
    pos = sorted(usable, key=lambda t: t[1])
    n = len(pos)

    deciles = []
    for k in range(10):
        chunk = pos[k * n // 10:(k + 1) * n // 10]
        deciles.append({
            "median_ref": st.median([t[1] for t in chunk]),
            "median_abs": st.median([abs(t[2] - t[1]) for t in chunk]),
        })
    lo, hi = deciles[0]["median_abs"], deciles[-1]["median_abs"]
    trend = (hi / lo) if lo > 0 else None

    median_abs = st.median([abs(t[2] - t[1]) for t in pos])
    large = pos[n // 2:]
    signed = [(t[2] - t[1]) / t[1] for t in large]
    median_signed_large = st.median(signed)
    median_rel_large = st.median([abs(x) for x in signed])

    # the tail. See ABS_OUTLIER_MULT above.
    bound = max(ABS_OUTLIER_MULT * median_abs, 1e-9 * pos[-1][1])
    resid = [(abs(t[2] - t[1]), t[0], t[1], t[2]) for t in pos]
    outliers = [r for r in resid if r[0] > bound and r[0] / r[2] > OUTLIER_REL]
    outlier_frac = len(outliers) / n
    worst = [{"name": r[1], "reference": r[2], "computed": r[3],
              "abs_residual": r[0]}
             for r in sorted(resid, reverse=True)[:5]]

    failures = []
    if outlier_frac > MAX_OUTLIER_FRAC:
        # `outliers` inherits `pos`, which is sorted by REFERENCE ascending, so
        # outliers[0] is the smallest-reference offender - the operator was
        # shown the least informative example under the word "Worst".
        w = max(outliers)
        failures.append(
            f"{label}: {len(outliers):,} of {n:,} ({outlier_frac:.2%}) entries "
            f"are off by more than {OUTLIER_REL:.2%} AND by more than "
            f"{ABS_OUTLIER_MULT:.0f}x this table's median residual "
            f"({bound:.4g}) - a LOCALISED defect, which every median statistic "
            f"in this gate is blind to by construction. Worst: {w[1]} "
            f"reference {w[2]:.4f} computed {w[3]:.4f} "
            f"({(w[3] - w[2]) / w[2]:+.2%})")
    if abs(median_signed_large) > MAX_SIGNED_BIAS_LARGE:
        failures.append(
            f"{label}: large entries are systematically {median_signed_large:+.2e} "
            "off - a signed bias means a block is missing or double counted, "
            "which rounding cannot produce")
    if median_rel_large > MAX_REL_LARGE:
        failures.append(f"{label}: relative error on large entries "
                        f"{median_rel_large:.2e} exceeds {MAX_REL_LARGE:.0e}")
    if median_abs > MAX_MEDIAN_ABS:
        failures.append(f"{label}: median absolute error {median_abs:.4f} "
                        f"exceeds {MAX_MEDIAN_ABS}")
    if frac_excluded > MAX_NONPOSITIVE_OUT_FRAC:
        failures.append(f"{label}: {frac_excluded:.1%} of entries have "
                        "non-positive OUT and were excluded - a parse that "
                        "zeroed a block would hide here rather than fail")

    blank.update({
        "median_abs": median_abs,
        "median_rel_large": median_rel_large,
        "median_signed_large": median_signed_large,
        "decile_trend": trend,
        "ref_min": pos[0][1], "ref_max": pos[-1][1],
        "deciles": deciles,
        "n_outliers": len(outliers),
        "outlier_frac": outlier_frac,
        "outlier_bound": bound,
        "worst": worst,
        "passed": not failures,
        "failures": failures,
    })
    return blank


def parse_year(edition, year, verbose=True):
    zpath, member = find_member(edition, year)
    if verbose:
        print(f"reading {os.path.basename(zpath)} :: {member}")

    with zipfile.ZipFile(zpath) as z, z.open(member) as fh:
        rd = csv.reader(io.TextIOWrapper(fh, encoding="utf-8", newline=""))
        header = next(rd)
        ncol = len(header)

        # TWO DIALECTS. The 2023 and 2025 SML files open with `V1` and close
        # with `OUT`; the 2021 edition quotes every field, opens with an EMPTY
        # corner cell and closes with `TOTAL`. `csv.reader` strips the quotes,
        # so only the two sentinels differ - but rejecting them made the 2021
        # edition unreadable, and the error named the header rather than the
        # dialect. Accept both and record which one was seen, because a file
        # that silently matched neither and was bucketed anyway is the failure
        # this exception exists to prevent.
        if header[0] == "V1" and header[-1] == "OUT":
            dialect = "sml"                       # 2023, 2025
        elif header[0] in ("", "V1") and header[-1] == "TOTAL":
            dialect = "icio2021"                  # 2021
        else:
            raise ParseError(
                f"unexpected header: starts {header[0]!r}, ends "
                f"{header[-1]!r}. Known dialects are 'V1'...'OUT' (2023, "
                f"2025 SML) and ''...'TOTAL' (2021). Extend the parser "
                f"rather than letting an unknown layout through.")

        col_labels = header[1:-1]
        inter_idx, fd_idx = [], []
        for j, lab in enumerate(col_labels):
            _, part = split_label(lab)
            (fd_idx if part in FINAL_DEMAND else inter_idx).append(j)

        inter_names = [col_labels[j] for j in inter_idx]
        fd_names = [col_labels[j] for j in fd_idx]
        countries = list(OrderedDict.fromkeys(split_label(l)[0] for l in inter_names))
        industries = list(OrderedDict.fromkeys(split_label(l)[1] for l in inter_names))
        fd_countries = list(OrderedDict.fromkeys(split_label(l)[0] for l in fd_names))
        fd_cats = list(OrderedDict.fromkeys(split_label(l)[1] for l in fd_names))

        inter_pos = np.array(inter_idx, dtype=np.int64)

        # ---- one streaming pass, accumulating both identities ---------------
        sector_rows = []
        row_check = []
        colacc = np.zeros(ncol - 2, dtype=np.float64)
        tail = {}

        for row in rd:
            if len(row) != ncol:
                raise ParseError(
                    f"ragged row {row[0]!r}: {len(row)} fields, expected {ncol}. "
                    "Every downstream index would be shifted.")
            lab = row[0]
            vals = np.array([v if v else "0" for v in row[1:-1]], dtype=np.float64)
            out = float(row[-1] or 0.0)

            if lab in TAIL_ROWS:
                tail[lab] = vals
                continue

            country, part = split_label(lab)
            if part in industries and country in countries:
                sector_rows.append(lab)
                row_check.append((lab, out, float(vals.sum())))
                colacc += vals
            else:
                raise ParseError(f"row {lab!r} is neither a known sector nor "
                                 f"one of {TAIL_ROWS}")

    # ---- structural assertions ---------------------------------------------
    structural = []
    if len(sector_rows) != len(inter_idx):
        structural.append(f"intermediate block is not square: {len(sector_rows)} "
                          f"rows vs {len(inter_idx)} columns")
    if sector_rows != inter_names:
        structural.append("row labels do not match column labels in order - "
                          "the matrix would be transposed or permuted")
    if len(inter_idx) != len(countries) * len(industries):
        structural.append(f"intermediate columns {len(inter_idx)} != countries x "
                          f"industries ({len(countries)} x {len(industries)})")
    if len(fd_idx) != len(fd_countries) * len(fd_cats):
        structural.append(f"final demand columns {len(fd_idx)} != countries x "
                          f"categories ({len(fd_countries)} x {len(fd_cats)})")
    if set(fd_cats) != set(FINAL_DEMAND):
        structural.append(f"final demand categories {fd_cats} differ from the "
                          f"expected {list(FINAL_DEMAND)}")
    for r in TAIL_ROWS:
        if r not in tail:
            structural.append(f"missing tail row {r}")

    # ---- the two identities -------------------------------------------------
    row_ident = assess([(l, o, t) for l, o, t in row_check], "rows", "row")

    col_check = []
    if all(r in tail for r in TAIL_ROWS):
        tls, va, outrow = tail["TLS"], tail["VA"], tail["OUT"]
        computed = colacc[inter_pos] + tls[inter_pos] + va[inter_pos]
        reference = outrow[inter_pos]
        col_check = [(inter_names[k], float(reference[k]), float(computed[k]))
                     for k in range(len(inter_pos))]
    col_ident = assess(col_check, "intermediate columns", "column")

    failures = structural + row_ident["failures"] + col_ident["failures"]
    passed = not failures

    result = {
        "edition": str(edition), "year": int(year), "dialect": dialect,
        "zip": os.path.basename(zpath), "member": member,
        "n_columns_total": ncol,
        "n_intermediate_cols": len(inter_idx),
        "n_final_demand_cols": len(fd_idx),
        "n_countries": len(countries), "n_industries": len(industries),
        "countries": countries, "industries": industries,
        "final_demand_categories": fd_cats,
        "n_sector_rows": len(sector_rows),
        "tail_rows": sorted(tail),
        "structural_failures": structural,
        "identity_row": row_ident,
        "identity_column": col_ident,
        "passed": passed,
        "failures": failures,
    }

    if verbose:
        print(f"  countries          {len(countries)}")
        print(f"  industries         {len(industries)}")
        print(f"  intermediate block {len(sector_rows)} x {len(inter_idx)}")
        print(f"  final demand       {len(fd_idx)} = {len(fd_countries)} x "
              f"{len(fd_cats)} {fd_cats}")
        print(f"  tail rows          {sorted(tail)}")
        print(f"  structural checks  {'all pass' if not structural else structural}")
        for ident in (row_ident, col_ident):
            print(f"\n  {ident['kind'].upper()} IDENTITY  ({ident['label']})")
            print(f"    entries checked         {ident['n']:,}"
                  + (f"   ({ident['n_excluded_nonpositive']:,} excluded, "
                     "non-positive reference)"
                     if ident["n_excluded_nonpositive"] else ""))
            if ident["median_abs"] is None:
                print("    not assessable")
                continue
            print(f"    median |residual|       {ident['median_abs']:.6f}  "
                  f"(limit {MAX_MEDIAN_ABS})")
            print(f"    signed bias, large      {ident['median_signed_large']:+.3e}  "
                  f"(limit {MAX_SIGNED_BIAS_LARGE:.0e})")
            print(f"    median rel err, large   {ident['median_rel_large']:.3e}  "
                  f"(limit {MAX_REL_LARGE:.0e})")
            if ident["decile_trend"] is not None:
                # THE ADVISORY LEVEL IS PRINTED WITH THE NUMBER. This line
                # read "(advisory only)" and named no threshold, while
                # `DECILE_TREND_ADVISORY` sat unused at the top of the file -
                # a constant that gated nothing, in a module whose whole
                # subject is stated gates. A reader could not tell whether
                # 2.48x was ordinary or alarming. It is still advisory and it
                # still fails nothing; it now says what it is advisory
                # against, and marks the value when it is over. REV-012.
                over = ident["decile_trend"] > DECILE_TREND_ADVISORY
                print(f"    decile trend            {ident['decile_trend']:.2f}x  "
                      f"(advisory, over {DECILE_TREND_ADVISORY:.0f}x is worth "
                      f"a look)" + ("  <- over" if over else ""))
        print()
        if passed:
            print("  >>> PASS - both identities hold, including the column identity, "
                  "which is the one that depends on the intermediate/final-demand "
                  "split.")
        else:
            print("  >>> FAIL")
            for f in failures:
                print(f"      - {f}")

    return result


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--edition", default="2025")
    ap.add_argument("--year", type=int, default=1995)
    ap.add_argument("--all-years", action="store_true")
    args = ap.parse_args()

    years = [args.year]
    if args.all_years:
        root = os.path.join(config.RAW_DIR, "icio", str(args.edition))
        # THE DIRECTORY MAY NOT BE THERE, AND DISCOVERY MAY FIND NOTHING.
        # DEF-084 named the `years[0]` IndexError below and fixed the cause it
        # had in front of it - a member-naming rule that matched one edition's
        # convention - without adding the guard. Two states still reached it:
        # a fresh clone, where `data/` is git-ignored and `os.listdir` raises
        # `FileNotFoundError`; and a directory holding archives this parser
        # does not recognise, where discovery returns an empty set and
        # `years[0]` raises `IndexError`. Both are raw tracebacks out of a
        # command README.md tells a reader to run first. A fix that removes
        # one route to a crash is not a fix for the crash. REV-012.
        if not os.path.isdir(root):
            print(f"no ICIO archives for edition {args.edition}: {root} does "
                  f"not exist.\n  The OECD zips cannot be fetched by a "
                  f"script - see the Data section of README.md, then:\n"
                  f"  python src\\fetch\\ingest_icio_manual.py --edition "
                  f"{args.edition}")
            sys.exit(1)
        found = set()
        for fn in sorted(os.listdir(root)):
            if fn.endswith(".zip"):
                try:
                    with zipfile.ZipFile(os.path.join(root, fn)) as z:
                        for m in z.namelist():
                            # BOTH NAMING CONVENTIONS, or --all-years cannot
                            # see an edition `find_member` can read. The 2023
                            # and 2025 blocks are `<year>_SML.csv`; the 2021
                            # edition is `ICIO2021_<year>.csv`. Matching only
                            # the first made discovery return an EMPTY year
                            # list for 2021 and then die on `years[0]` with a
                            # bare IndexError - so the structural gate, the
                            # thing that proves a table is readable before it
                            # is used, could not be run over the one edition
                            # the parser had just been extended for. DEF-084.
                            y = year_of_member(m)
                            if y is not None:
                                found.add(y)
                except zipfile.BadZipFile:
                    pass
        years = sorted(found)
        if not years:
            names = [f for f in sorted(os.listdir(root)) if f.endswith(".zip")]
            print(f"no reference year could be read from any archive under "
                  f"{root}.\n  {len(names)} .zip file(s) present"
                  + (f": {', '.join(names[:6])}" if names else "")
                  + "\n  `year_of_member` recognises `<year>_SML.csv` and "
                  "`ICIO<edition>_<year>.csv` for any four-digit edition; "
                  "nothing here\n  matches either. Re-file the edition "
                  "with\n"
                  f"  python src\\fetch\\ingest_icio_manual.py --edition "
                  f"{args.edition}")
            sys.exit(1)
        print(f"{len(years)} years present: {years[0]}-{years[-1]}\n")

    out, failed = [], 0
    for y in years:
        try:
            r = parse_year(args.edition, y)
        except ParseError as exc:
            print(f"  >>> PARSE ERROR for {y}: {exc}")
            r = {"edition": str(args.edition), "year": int(y), "passed": False,
                 "failures": [f"ParseError: {exc}"]}
        failed += 0 if r["passed"] else 1
        out.append(r)
        print()

    # Merge, never clobber: assessing one year must not erase the others.
    path = os.path.join(config.RESULTS_DIR, f"icio_structure_{args.edition}.json")
    existing, dropped = {}, []
    if os.path.exists(path):
        try:
            for rec in json.load(open(path, encoding="utf-8")):
                # A record produced by a superseded gate is not a current
                # result. The column identity did not exist before DEF-009, so
                # anything lacking it was passed by a test that could not see
                # the intermediate/final-demand split. Drop rather than display.
                if "identity_column" not in rec:
                    dropped.append(rec.get("year"))
                    continue
                existing[rec["year"]] = rec
        except Exception:                                      # noqa: BLE001
            print(f"  [warn] {os.path.basename(path)} unreadable - starting fresh")
    if dropped:
        print(f"  [note] discarded {len(dropped)} record(s) from the pre-DEF-009 "
              f"gate: {', '.join(str(y) for y in dropped)} - re-run those years")
    for rec in out:
        existing[rec["year"]] = rec
    merged = [existing[y] for y in sorted(existing)]
    # Atomic: a read-modify-write merge over all 28 reference years, and
    # `allow_nan=False` makes a mid-serialisation raise a real possibility
    # rather than a hypothetical. See config.write_json. REV-012.
    config.write_json(merged, path, indent=2, allow_nan=False, default=str)
    print(f"wrote {os.path.basename(path)}  ({len(merged)} year(s): "
          f"{', '.join(str(r['year']) for r in merged)})")

    if len(merged) > 1:
        print("\n  year  countries  industries  passed")
        for r in merged:
            print(f"  {r['year']}  {r.get('n_countries', '?'):>9}  "
                  f"{r.get('n_industries', '?'):>10}  "
                  f"{str(r.get('passed', '?')):>6}")

    if failed:
        print(f"\n{failed} of {len(out)} year(s) FAILED - exiting 1")
        sys.exit(1)


if __name__ == "__main__":
    main()
