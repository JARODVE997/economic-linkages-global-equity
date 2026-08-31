"""
Build the L1 production-network edges from one ICIO year.

Two directed weightings, both standard, both derived from the intermediate block
Z and total output x:

    upstream    A[i, j] = Z[i, j] / x[j]     share of j's inputs bought from i
    downstream  B[i, j] = Z[i, j] / x[i]     share of i's output sold to j

An upstream edge says "news about i is news about j's cost base". A downstream
edge says "news about j is news about i's order book". They are different
questions and the study needs both.

Self-edges (i == j) are dropped: a cell's dependence on itself is not a linkage,
it is the cell.

What this script is really for
------------------------------
The paper's question is L1 GIVEN L0 - whether the production network adds
anything once a stock already borrows from its own country and its own industry.
That question has a cheap first answer available right here, before a single
return is touched: **how much of the linkage weight is domestic?** If a cell buys
overwhelmingly from its own country, then an L1 signal is mostly a country signal
wearing a costume, and the incremental claim is weak before it is tested.

So the diagnostics are the deliverable of this step, not a by-product.

Usage
-----
    python src/linkage/build_edges.py --edition 2025 --year 2022
    python src/linkage/build_edges.py --edition 2025 --year 2022 --top-k 50
    python src/linkage/build_edges.py --years 1995-2022 --skip-existing
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
import zipfile

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config                                     # noqa: E402
from linkage.icio_structure import (              # noqa: E402
    ParseError, find_member, split_label, FINAL_DEMAND, TAIL_ROWS,
)

DERIVED = os.path.join(config.DATA_DIR, "derived")


def load_intermediate(edition, year):
    """Return (labels, Z, x). Z is float32, cells in ICIO units.

    Only the intermediate block is materialised. The final-demand block is read
    and discarded, and the OUT row supplies x - taking total output from the
    table rather than recomputing it, so that a disagreement between them
    remains detectable by icio_structure.py rather than being defined away here.
    """
    zpath, member = find_member(edition, year)
    print(f"reading {os.path.basename(zpath)} :: {member}")

    with zipfile.ZipFile(zpath) as z, z.open(member) as fh:
        rd = csv.reader(io.TextIOWrapper(fh, encoding="utf-8", newline=""))
        header = next(rd)
        col_labels = header[1:-1]

        is_fd = []
        for lab in col_labels:
            _, part = split_label(lab)
            is_fd.append(part in FINAL_DEMAND)

        n_inter = is_fd.index(True) if True in is_fd else len(is_fd)
        if any(not f for f in is_fd[n_inter:]):
            raise ParseError(
                "the intermediate columns are not contiguous at the start of "
                "the header; this loader slices by position and would mix "
                "final demand into Z. Use an index-based gather instead.")

        labels = col_labels[:n_inter]
        Z = np.zeros((n_inter, n_inter), dtype=np.float32)
        x = None
        seen = []

        for row in rd:
            lab = row[0]
            if lab == "OUT":
                x = np.array(row[1:1 + n_inter], dtype=np.float64)
                continue
            if lab in TAIL_ROWS:
                continue
            i = len(seen)
            seen.append(lab)
            Z[i, :] = np.array(row[1:1 + n_inter], dtype=np.float32)

        if seen != labels:
            raise ParseError("row order does not match column order")
        if x is None:
            raise ParseError("no OUT row found")

    return labels, Z, x


def summarise(labels, W, direction, countries, industries):
    """Domestic vs foreign concentration of the weight, which is the question."""
    ctry = np.array([split_label(l)[0] for l in labels])
    ind = np.array([split_label(l)[1] for l in labels])

    same_c = ctry[:, None] == ctry[None, :]
    same_i = ind[:, None] == ind[None, :]

    total = W.sum()
    dom = W[same_c].sum()
    # NOT same_c & same_i: each (country, industry) cell is unique, so that
    # condition is exactly the self-edge, which is zeroed. It would report 0.0%
    # forever under a label that sounds informative. The informative split of
    # the CROSS-BORDER weight is whether it stays within the industry.
    xborder_same_ind = W[(~same_c) & same_i].sum()
    xborder_diff_ind = W[(~same_c) & (~same_i)].sum()

    # per target (columns for upstream, rows for downstream already oriented)
    colsum = W.sum(axis=0)
    dom_col = np.where(same_c, W, 0).sum(axis=0)
    frac_dom = np.divide(dom_col, colsum, out=np.zeros_like(colsum),
                         where=colsum > 0)

    # Herfindahl of each target's weight vector: how few partners carry it
    share = np.divide(W, colsum, out=np.zeros_like(W), where=colsum > 0)
    hhi = (share ** 2).sum(axis=0)

    return {
        "direction": direction,
        "total_weight": float(total),
        "domestic_share": float(dom / total) if total else None,
        "foreign_share": float(1 - dom / total) if total else None,
        "foreign_same_industry_share": float(xborder_same_ind / total) if total else None,
        "foreign_other_industry_share": float(xborder_diff_ind / total) if total else None,
        # LIVE CELLS ONLY, like the two statistics below it. `np.divide(...,
        # out=np.zeros_like(colsum), where=colsum > 0)` writes 0.0 for a cell
        # that buys or sells NOTHING - 121 upstream and 123 downstream cells
        # in 2011 - and those zeros were entering the percentiles as a
        # MEASURED 0% domestic share, widening the published p10-p90 band and
        # overstating cross-border dispersion at the bottom. The HHI two lines
        # below already filtered them, so the same object was being summarised
        # two different ways in one dict. Measured on 2011: p10 upstream
        # 0.4071 -> 0.4467, downstream 0.2292 -> 0.2978. The matrix TOTALS
        # (`domestic_share` and the two foreign shares, which are what
        # build_network_signal consumes) are unaffected. DEF-093.
        "cells_with_weight": int((colsum > 0).sum()),
        "median_domestic_share_per_cell": float(np.median(frac_dom[colsum > 0])),
        "p10_domestic_share_per_cell": float(np.percentile(frac_dom[colsum > 0], 10)),
        "p90_domestic_share_per_cell": float(np.percentile(frac_dom[colsum > 0], 90)),
        "median_partner_hhi": float(np.median(hhi[colsum > 0])),
        "median_effective_partners": float(np.median(1.0 / hhi[colsum > 0])),
    }


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--edition", default="2025")
    ap.add_argument("--year", type=int, default=2022)
    ap.add_argument("--years", help="a range, e.g. 1995-2022. The network is "
                                    "not a constant: a study that applies one "
                                    "year's table to a thirty-year panel is "
                                    "asserting that supply chains did not "
                                    "move, which is the opposite of the "
                                    "premise. Overrides --year.")
    ap.add_argument("--top-k", type=int, default=50,
                    help="edges kept per target cell in the written edge list")
    ap.add_argument("--skip-existing", action="store_true",
                    help="leave years whose edge file is already on disk")
    args = ap.parse_args()

    if args.years:
        try:
            a, b = (int(v) for v in args.years.split("-"))
        except ValueError:
            sys.exit(f"--years wants a range like 1995-2022, got {args.years!r}")
        years = list(range(a, b + 1))
    else:
        years = [args.year]

    failures = []
    for i, y in enumerate(years, 1):
        out = os.path.join(DERIVED, f"l1_edges_{args.edition}_{y}.csv.gz")
        if args.skip_existing and os.path.exists(out):
            print(f"[{i}/{len(years)}] {y}  [skip] already on disk")
            continue
        print(f"\n[{i}/{len(years)}] {args.edition} reference year {y}")
        try:
            build_year(args.edition, y, args.top_k)
        except (ParseError, FileNotFoundError, KeyError) as exc:
            # One missing year must not silently shorten the panel. Collected
            # and re-raised at the end so the run reports every gap at once
            # rather than stopping on the first.
            print(f"    FAILED: {type(exc).__name__}: {exc}")
            failures.append((y, f"{type(exc).__name__}: {exc}"))
    if failures:
        print(f"\n{len(failures)} of {len(years)} year(s) FAILED:")
        for y, why in failures:
            print(f"  {y}  {why}")
        sys.exit(1)


def build_year(edition, year, top_k):
    """One reference year: edges to disk, diagnostics to stdout and JSON."""
    labels, Z, x = load_intermediate(edition, year)
    n = len(labels)
    countries = sorted({split_label(l)[0] for l in labels})
    industries = sorted({split_label(l)[1] for l in labels})
    print(f"  intermediate block {n} x {n}  "
          f"({len(countries)} countries x {len(industries)} industries)")

    Zf = Z.astype(np.float64)
    np.fill_diagonal(Zf, 0.0)                      # self-edges are not linkages

    safe_x = np.where(x > 0, x, np.nan)
    A = Zf / safe_x[None, :]                       # upstream: column-normalised
    Bm = Zf / safe_x[:, None]                      # downstream: row-normalised
    A = np.nan_to_num(A)
    Bm = np.nan_to_num(Bm)

    print(f"  cells with non-positive output: {(x <= 0).sum()} of {n}")

    up = summarise(labels, A, "upstream", countries, industries)
    dn = summarise(labels, Bm.T, "downstream", countries, industries)

    print("\n  How much of the linkage weight is DOMESTIC?")
    print("  (if it is nearly all domestic, an L1 signal is a country signal in "
          "disguise)")
    print(f"    {'':<34}{'upstream':>12}{'downstream':>13}")
    for k, lab in (("domestic_share", "same country, other industry"),
                   ("foreign_share", "cross-border, total"),
                   ("foreign_same_industry_share", "  of which same industry"),
                   ("foreign_other_industry_share", "  of which other industry")):
        print(f"    {lab:<34}{up[k]:>11.1%}{dn[k]:>13.1%}")
    print(f"    {'median per cell, domestic':<34}"
          f"{up['median_domestic_share_per_cell']:>11.1%}"
          f"{dn['median_domestic_share_per_cell']:>13.1%}")
    print(f"    {'p10 - p90 per cell':<34}"
          f"{up['p10_domestic_share_per_cell']:>10.0%}-"
          f"{up['p90_domestic_share_per_cell']:.0%}"
          f"{dn['p10_domestic_share_per_cell']:>11.0%}-"
          f"{dn['p90_domestic_share_per_cell']:.0%}")
    print(f"    {'median effective partners (1/HHI)':<34}"
          f"{up['median_effective_partners']:>11.1f}"
          f"{dn['median_effective_partners']:>13.1f}")

    # ---- write the edge list, top-k per target -----------------------------
    os.makedirs(DERIVED, exist_ok=True)
    out_path = os.path.join(
        DERIVED, f"l1_edges_{edition}_{year}.csv.gz")
    k = min(top_k, n - 1)
    written = 0
    with config.open_gz_write(out_path) as fh:
        w = csv.writer(fh)
        w.writerow(["direction", "source", "target", "weight"])
        for name, M in (("upstream", A), ("downstream", Bm.T)):
            idx = np.argpartition(-M, k, axis=0)[:k]
            for j in range(n):
                col = idx[:, j]
                vals = M[col, j]
                keep = vals > 0
                for i, v in zip(col[keep], vals[keep]):
                    w.writerow([name, labels[i], labels[j], f"{v:.8g}"])
                    written += 1
    print(f"\n  wrote {os.path.relpath(out_path, config.HERE)}  "
          f"({written:,} edges, top {k} per target per direction)")

    summ = {"edition": str(edition), "year": int(year),
            "n_cells": n, "n_countries": len(countries),
            "n_industries": len(industries),
            "n_cells_nonpositive_output": int((x <= 0).sum()),
            "top_k": k, "edges_written": written,
            "upstream": up, "downstream": dn}
    sp = os.path.join(config.RESULTS_DIR,
                      f"l1_edge_summary_{edition}.json")
    existing = {}
    if os.path.exists(sp):
        try:
            for r in json.load(open(sp, encoding="utf-8")):
                existing[r["year"]] = r
        except Exception:                                      # noqa: BLE001
            pass
    existing[summ["year"]] = summ
    # ATOMIC, AND THIS ONE MOST OF ALL. This is a read-modify-write MERGE:
    # every previously accumulated year is read back, this year is added,
    # and the whole list is written out. `json.dump(..., open(p, "w"))`
    # truncates first, so an exception part-way through destroys 28 years of
    # accumulated summaries rather than one. REV-012.
    config.write_json([existing[y] for y in sorted(existing)], sp,
                      indent=2, allow_nan=False)
    print(f"  wrote {os.path.basename(sp)}")


if __name__ == "__main__":
    main()
