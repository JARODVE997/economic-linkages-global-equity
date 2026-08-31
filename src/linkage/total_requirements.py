"""
Total requirements: the Leontief inverse, computed rather than downloaded.

Why computed
------------
The 2025 extended readme lists what the OECD R objects contain:

    Intermediate use, Final demand, HFCE, NPISH, GGFC, GFCF, INVNT, DPABR,
    Value added, Output

Every one of those is a raw component of the published table. **No derived
matrix is listed** - no coefficients, no total requirements, no Leontief
inverse. So `ICIO2025econVB.zip` and its siblings are the same data reorganised
for R, not the inverse, and downloading ~600 MB on that assumption would have
been a wasted afternoon. See OBS-003.

Computing it locally is cheap anyway: 4050 x 4050 is a few seconds of LAPACK.

Direct versus total requirements, and why the study needs both
--------------------------------------------------------------
    A = Z / x            direct: what j buys from i to make one unit
    L = (I - A)^-1       total:  what j ultimately needs from i, counting the
                                 inputs of its inputs, to any depth

The distinction is the whole point of an input-output table rather than a trade
matrix. A German car maker may buy almost nothing from a Chilean copper mine
directly, while depending on it heavily through two intermediaries. Direct
linkage would score that edge at zero. If indirect effects exist because
investors under-react to information about economically related firms, the
edges investors are most likely to miss are exactly the ones no direct
relationship reveals.

Validation - AND WHAT IT IS NOT
--------------------------------
    L @ f  ==  x          total requirements applied to final demand
                          reproduces total output

**This is an identity, not a test, and this docstring used to claim the
opposite.** With A[i,j] = Z[i,j]/x[j] we have (Ax)_i = sum_j Z[i,j], so
(I-A)x = x - Z.1 = f WHENEVER the row identity holds - and `icio_structure.py`
has already verified that before this module runs. The residual is therefore
~1e-15 for any Z and f satisfying it, regardless of whether the
intermediate/final-demand boundary is in the right place. An independent
reviewer moved 90% of every row's final demand into the intermediate block -
the DEF-009 failure in its purest form - and measured mean L changing by a
factor of ten while the residual stayed at 2.6e-15.

The same argument disposes of the other two numbers printed below. With Z >= 0,
x > 0 and f >= 0 we get Ax < x, so rho(A) < 1 by the Collatz-Wielandt bound and
L = sum A^k >= 0 automatically. "No negative entries" is guaranteed, not found.

What the check DOES contain, and it is one line's worth: x here comes from the
OUT ROW while the row identity used the OUT COLUMN, so a non-zero residual
would mean those two disagree. That comparison deserves to be made directly
rather than smuggled through a 4050^3 inversion, and it is logged as open.

Read the printed residual as a smoke test on the solve, not as validation of
the parse. See REV-005.

Usage
-----
    python src/linkage/total_requirements.py --edition 2025 --year 2022 --prepare
    python src/linkage/total_requirements.py --edition 2025 --year 2022
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
import time
import zipfile

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config                                     # noqa: E402
from linkage.icio_structure import (              # noqa: E402
    ParseError, assess, find_member, split_label, FINAL_DEMAND, TAIL_ROWS,
)

CACHE = os.path.join(config.DATA_DIR, "derived", "cache")


def cache_paths(edition, year):
    os.makedirs(CACHE, exist_ok=True)
    stem = os.path.join(CACHE, f"icio_{edition}_{year}")
    return stem + "_Z.npy", stem + "_x.npy", stem + "_f.npy", stem + "_labels.json"


def prepare(edition, year):
    """Parse once, cache Z, x and f as .npy so the solve step fits in one run."""
    zp, xp, fp, lp = cache_paths(edition, year)
    zpath, member = find_member(edition, year)
    print(f"parsing {os.path.basename(zpath)} :: {member}")
    t0 = time.time()

    with zipfile.ZipFile(zpath) as z, z.open(member) as fh:
        rd = csv.reader(io.TextIOWrapper(fh, encoding="utf-8", newline=""))
        header = next(rd)
        col_labels = header[1:-1]
        is_fd = [split_label(l)[1] in FINAL_DEMAND for l in col_labels]
        n = is_fd.index(True) if True in is_fd else len(is_fd)
        if any(not v for v in is_fd[n:]):
            raise ParseError("intermediate columns are not contiguous")

        labels = col_labels[:n]
        Z = np.zeros((n, n), dtype=np.float32)
        f = np.zeros(n, dtype=np.float64)
        x = None
        seen = []
        for row in rd:
            lab = row[0]
            if lab == "OUT":
                x = np.array(row[1:1 + n], dtype=np.float64)
                continue
            if lab in TAIL_ROWS:
                continue
            i = len(seen)
            seen.append(lab)
            vals = np.array(row[1:-1], dtype=np.float64)
            Z[i, :] = vals[:n]
            f[i] = vals[n:].sum()

    if seen != labels:
        raise ParseError("row order does not match column order")
    if x is None:
        raise ParseError("no OUT row")

    np.save(zp, Z); np.save(xp, x); np.save(fp, f)
    config.write_json(labels, lp)
    print(f"  cached {n} x {n} in {time.time() - t0:.1f}s -> "
          f"{os.path.relpath(CACHE, config.HERE)}")


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--edition", default="2025")
    ap.add_argument("--year", type=int, default=2022)
    ap.add_argument("--prepare", action="store_true")
    args = ap.parse_args()

    zp, xp, fp, lp = cache_paths(args.edition, args.year)
    if args.prepare or not os.path.exists(zp):
        prepare(args.edition, args.year)
        if args.prepare:
            return

    Z = np.load(zp).astype(np.float64)
    x = np.load(xp)
    f = np.load(fp)
    labels = json.load(open(lp))
    n = len(labels)
    print(f"loaded {n} x {n}")

    # ---- A, then L ----------------------------------------------------------
    safe = np.where(x > 0, x, np.nan)
    A = np.nan_to_num(Z / safe[None, :])

    # A column sum above 1 means a sector's intermediate inputs exceed its
    # output, i.e. negative value added. That is unusual but real - heavily
    # subsidised or loss-making sectors do it - and it does NOT prevent the
    # inverse existing. Convergence is governed by the spectral radius of A, not
    # by its column sums; a column sum below 1 is sufficient, never necessary.
    # An earlier version of this line asserted the opposite, which would have
    # sent someone chasing a non-problem.
    colsum = A.sum(axis=0)
    n_gt1 = int((colsum >= 1).sum())
    print(f"  A: max column sum {colsum.max():.4f}, {n_gt1} of {n} columns >= 1 "
          "(negative value added; not an obstacle to inversion)")

    t0 = time.time()
    L = np.linalg.solve(np.eye(n) - A, np.eye(n))
    print(f"  L = (I - A)^-1 solved in {time.time() - t0:.1f}s")

    # A productive economy has a non-negative Leontief inverse. A materially
    # negative entry would mean the solve did not represent a real economy.
    print(f"  L: min entry {L.min():+.3e}, "
          f"{int((L < -1e-9).sum()):,} entries below -1e-9")

    # ---- validation against an identity L was not fitted to -----------------
    #
    # Reuse the SAME assessor as the structural gate rather than inventing a
    # threshold here. The first version of this check used a flat 1e-6 on the
    # median relative error and failed at 2.6e-6 - below the table's own
    # rounding floor. That is DEF-007's mistake for the third time, so the fix
    # is to stop writing thresholds per site and use the tested one: signed bias
    # on large cells, which distinguishes a systematic error from rounding.
    xhat = L @ f
    checks = [(labels[i], float(x[i]), float(xhat[i])) for i in range(n)]
    v = assess(checks, "cells (L @ f vs x)", "total-requirements")

    print(f"\n  VALIDATION  L @ f == x   ({v['n']:,} cells, "
          f"{v['n_excluded_nonpositive']} excluded for non-positive output)")
    print(f"    median |residual|   {v['median_abs']:.6f}")
    print(f"    signed bias, large  {v['median_signed_large']:+.3e}")
    print(f"    median rel, large   {v['median_rel_large']:.3e}")
    passed = v["passed"]
    print(f"    >>> {'PASS' if passed else 'FAIL'} - total requirements applied "
          "to final demand reproduce total output")
    if not passed:
        for fl in v["failures"]:
            print(f"        - {fl}")
        sys.exit(1)
    rel = np.abs(xhat[x > 0] - x[x > 0]) / x[x > 0]
    signed = v["median_signed_large"]

    # ---- direct vs total: does depth make the network more international? ---
    ctry = np.array([split_label(l)[0] for l in labels])
    same_c = ctry[:, None] == ctry[None, :]

    Lnd = L - np.diag(np.diag(L))       # strip own-cell requirement
    And = A - np.diag(np.diag(A))

    def dom_share(M):
        tot = M.sum()
        return float(M[same_c].sum() / tot) if tot else None

    d_direct, d_total = dom_share(And), dom_share(Lnd)
    print("\n  DOMESTIC SHARE OF LINKAGE WEIGHT")
    print(f"    direct   (A)   {d_direct:>7.1%}   cross-border {1 - d_direct:>6.1%}")
    print(f"    total    (L)   {d_total:>7.1%}   cross-border {1 - d_total:>6.1%}")
    print(f"    counting indirect paths moves "
          f"{(1 - d_total) - (1 - d_direct):+.1%} of the weight across borders")

    out = {
        "edition": str(args.edition), "year": int(args.year), "n_cells": n,
        "max_column_sum_A": float(A.sum(axis=0).max()),
        "validation_median_rel": float(np.median(rel)),
        "validation_signed_median": float(signed),
        "validation_passed": bool(passed),
        "domestic_share_direct": d_direct,
        "domestic_share_total": d_total,
    }
    sp = os.path.join(config.RESULTS_DIR, f"l1_total_requirements_{args.edition}.json")
    existing = {}
    if os.path.exists(sp):
        try:
            for r in json.load(open(sp, encoding="utf-8")):
                existing[r["year"]] = r
        except Exception:                                      # noqa: BLE001
            pass
    existing[out["year"]] = out
    # Atomic: a read-modify-write merge over every prepared year, so a
    # truncating write loses all of them. See config.write_json. REV-012.
    config.write_json([existing[y] for y in sorted(existing)], sp,
                      indent=2, allow_nan=False)
    np.save(os.path.join(CACHE, f"icio_{args.edition}_{args.year}_L.npy"),
            L.astype(np.float32))
    print(f"\n  wrote {os.path.basename(sp)} and cached L")


if __name__ == "__main__":
    main()
