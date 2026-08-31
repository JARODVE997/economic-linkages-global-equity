"""
The L1 signal, decomposed into the three places it can come from.

For a target cell c and month m, the linked-portfolio return is

    L1(c, m) = sum_s  w(s -> c) * r_s(m) / sum_s w(s -> c)

over source cells s != c. That number on its own is not evidence for anything,
because most of the weight sits where the L0 controls already are. So it is
never emitted whole. Every row carries it split three ways:

    dom   same country, different industry   - inside the country control
    fsi   different country, same industry   - inside the sector control
    foi   different country, different industry

**`foi` is the study.** It is the only component orthogonal to both L0 controls
by construction, and it is the smallest: 20.9% of upstream weight in 1995 and
27.9% in 2022 (OBS-010). If the L1 channel is real and not a repackaged country
or sector bet, it has to show up there.

Both directions are built. `upstream` weights a source by how much of the
target's input bill it supplies; `downstream` weights it by how much of the
target's output it buys. Cost base and order book are different economic claims
and the literature does not agree on which dominates, so the panel carries both.

Why this reads the matrix and not the edge list
------------------------------------------------
The first version summed `l1_edges_<edition>_<year>.csv.gz`, which is the top 50
sources per target. Foreign cross-industry edges are individually the smallest,
so truncation removes them first - and measuring the cost showed the top-50 list
holds **15.9% of upstream weight in `foi` against 24.8% in the full matrix.**
Truncation was discarding 36% of the one component the study exists to measure,
and biasing what remained toward the largest foreign partners.

So the signal is computed from the full 4,050 x 4,050 requirement matrix. It
costs one GEMM per component per direction per year - the months of a year go
through together as columns - and nothing is dropped. The edge lists remain what
they were built to be: something a person can read. See DEF-067.

Weight coverage is a column, not an assumption
-----------------------------------------------
A target's linked weight points at up to 4,049 source cells, and most of them
hold no listed firm - in 1996 barely a quarter of ICIO cells hold two.
Renormalising over whatever happens to be present makes a quarter-observed
signal and a fully observed one look identical.

`w_cov_*` records the share of each component's weight that had a return. It is
the difference between "the suppliers did nothing" and "we could not see the
suppliers", and the two must not be pooled.

The look-ahead that is NOT fixed here
--------------------------------------
`--icio-lag` sets how far back the table comes from: calendar year T uses ICIO
reference year T - lag, default 1. That is the literature's convention and it
still has a publication look-ahead, because the OECD releases a reference year
roughly three years late.

It is left at 1 deliberately. Every table here comes from the 2025 EDITION,
which is the OECD's current reconstruction of 2009 rather than the 2009 table
anyone could read in 2009 (OBS-010). Tightening the reference-year lag while
that is true would be precision on the second-order term with the first-order
term unaddressed - a rule standing in for something it has stopped standing
for, which is the failure this repository has logged three times. Fix the
edition problem and the lag becomes worth arguing about; the switch is there
for when it does.

Usage
-----
    python src/study/build_network_signal.py
    python src/study/build_network_signal.py --direction upstream --icio-lag 4
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import os
import random
import sys
from collections import Counter, defaultdict

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config                                    # noqa: E402
import provenance                             # noqa: E402
from linkage.build_edges import load_intermediate  # noqa: E402
from linkage.icio_structure import (                # noqa: E402
    ParseError, find_member, split_label)

DERIVED = os.path.join(config.DATA_DIR, "derived")
PORTF = os.path.join(DERIVED, "portfolio_month.csv.gz")
OUT = os.path.join(DERIVED, "network_signal.csv.gz")

COMPONENTS = ("dom", "fsi", "foi", "all")
# The permutation placebo is built for `foi` only - the component the study is
# about - because it costs a GEMM and answers one question.
PERMUTED = "foi"
FIELDS = (["cell", "month", "direction", "icio_year"]
          + [f"{p}_{c}" for c in COMPONENTS
             for p in ("ret", "w", "w_cov", "n", "retf")]
          + ["retp_foi", "retc_foi"])


def opengz(p):
    return gzip.open(p, "rt", encoding="utf-8", newline="")


def load_cell_returns(weighting, path=None, min_firms=1, verbose=True):
    """cell -> {month: (return, start-of-month cap)}, `cell` level only.

    `min_firms` screens the SOURCE cells, and it was missing. The estimator
    drops cell-months with fewer than two firms from the left-hand side, on the
    stated ground that a one-stock cell is not a portfolio - but the signal was
    built from every cell-month regardless, so single stocks entered the
    regressor at full weight. 36.7% of occupied cells are singletons in 1996
    against 23.0% in 2024, so the leak is concentrated in exactly the decade
    that carries the result, and cross-autocorrelation with individual illiquid
    small caps is the non-synchronous-trading story the screen exists to
    prevent. Source and target now use the same bar. See DEF-075.

    The cap comes along because of the third placebo. See `signal_block`.
    """
    col = "ret_vw" if weighting == "vw" else "ret_ew"
    ret = defaultdict(dict)
    thin = 0
    with opengz(path or PORTF) as fh:
        for d in csv.DictReader(fh):
            if d["level"] != "cell" or not d[col]:
                continue
            if min_firms > 1 and int(d.get("n_firms") or 0) < min_firms:
                thin += 1
                continue
            cap = d.get("cap_usd_lag")
            ret[sys.intern(d["key"])][d["month"]] = (
                float(d[col]), float(cap) if cap else 0.0)
    if verbose and thin:
        print(f"  {thin:,} source cell-months dropped for <{min_firms} firms")
    return ret


def masks(labels):
    """Boolean (source, target) masks for the three components.

    Built from the labels of the year being processed rather than once, because
    nothing guarantees two ICIO reference years order their cells identically
    and a mask silently applied to the wrong ordering would mislabel every
    edge without changing a single total.
    """
    parts = [split_label(x) for x in labels]
    country = np.array([p[0] for p in parts])
    industry = np.array([p[1] for p in parts])
    same_c = country[:, None] == country[None, :]
    same_i = industry[:, None] == industry[None, :]
    return {"dom": same_c, "fsi": (~same_c) & same_i,
            "foi": (~same_c) & (~same_i),
            "all": np.ones_like(same_c)}


def weight_matrices(edition, year):
    """(labels, {direction: M}) where M[i, j] is source i's weight for target j.

    Identical construction to `build_edges.py`, deliberately: the diagnostics
    in `l1_edge_summary_<edition>.json` and the signal here have to be two
    views of one object, or a disagreement between them is unattributable.
    """
    labels, Z, x = load_intermediate(edition, year)
    Zf = Z.astype(np.float32)
    np.fill_diagonal(Zf, 0.0)                    # a cell is not its own linkage
    safe = np.where(x > 0, x, np.nan).astype(np.float32)
    up = np.nan_to_num(Zf / safe[None, :])       # share of target's input bill
    dn = np.nan_to_num(Zf / safe[:, None]).T     # share of target's output sold
    return labels, {"upstream": up, "downstream": dn}


def signal_block(M, msk, R, P, perm=None, C=None):
    """num, den, tot and the flat placebo, per component.

    `num[c][j, k]` is the weight-return product for target j in month k over
    component c, `den[c][j, k]` the weight that had a return, and `tot[c][j]`
    the weight that exists whether or not it was observable. The signal is
    num/den; the coverage is den/tot; the two are different questions and
    keeping both is the whole point of returning them separately.

    TWO PLACEBOS, because one of them is weak and saying so is cheaper than
    letting a reader assume otherwise.

    `flat[c]` is the same average over the same source cells with every linkage
    weight replaced by 1. It asks whether "the production network predicts
    returns" is distinguishable from "lagged foreign returns predict returns" -
    a `foi` signal is, before anything else, an average of returns in other
    countries and other industries. **Its weakness: averaged over roughly 860
    source cells, the flat signal barely varies across targets within a month**
    - it is nearly a global constant, which the month's intercept absorbs. A
    small coefficient on it is therefore close to guaranteed and proves little.
    (This said "roughly 1,700" for two rounds. The count is the `n_foi` column
    this module writes: mean 861 upstream and 855 downstream, median ~945, max
    1,223 - and the panel's ceiling is `cells_with_returns` = 1,569 over the
    whole 29 years, so no month can average over 1,700. The measured dispersion
    reported beside the regressions, 0.0046 for `flat_foi_do` against 0.0207
    for `foi_do`, is what actually supports the sentence; the count was
    decoration and it was wrong. DEF-093.)

    `perm` keeps each target's FOI weight vector - the same concentration
    among foreign cross-industry partners - and permutes which of those cells
    the weights land on. Cross-sectional dispersion survives; the identity of
    the partners does not. If the weighted signal beats a random rewiring of
    the same network, the coefficient is not merely about concentration. Seeded
    from the reference year, so a re-run reproduces it exactly.

    `capw` closes the hole `perm` leaves open. A permutation sends each
    target's weights to RANDOM cells, and random cells are small, thin and
    badly covered, while a firm's real input-output partners are
    disproportionately large and liquid. So `perm` is not matched on partner
    quality, and a linkage signal could beat it while measuring nothing more
    than "the lagged returns of big foreign cells". `capw` weights the same
    source set by each partner's start-of-month capitalisation instead of by
    its input-output share. Racing the two asks the sharp question: given that
    you are averaging large foreign cells, do the specific production weights
    add anything? If they do not, the honest conclusion is that the signal is a
    size-weighted foreign average and the OECD table is not doing the work.
    """
    num, den, tot, flat = {}, {}, {}, {}
    for c in COMPONENTS:
        Mc = M * msk[c]
        num[c] = Mc.T @ R
        den[c] = Mc.T @ P
        # float64: this is a sum over 4,049 terms and it is the denominator of
        # a coverage ratio, so float32 rounding shows up as components that do
        # not add to the total. 4.2e-05 relative, measured, not guessed.
        tot[c] = Mc.sum(axis=0, dtype=np.float64)
        B = (msk[c] & (M > 0)).astype(np.float32)
        flat[c] = (B.T @ R, B.T @ P)
    # MASK FIRST, THEN PERMUTE. The first version permuted rows of the FULL
    # matrix and masked afterwards, so a target's permuted foi weights were
    # drawn from its whole weight vector - which is 63-76% DOMESTIC. Since foi
    # covers ~97% of rows, almost all of that domestic mass landed inside the
    # placebo, giving it a handful of enormous weights: median effective
    # partners fell from ~130 to ~24 on a synthetic check and the placebo's
    # cross-sectional dispersion came out 2.5x the real signal's (0.048 vs
    # 0.019 in the committed run - the signature is visible in the output).
    # The docstring's claim of "the same concentration" was false, and a
    # far noisier placebo makes its own null close to guaranteed. See DEF-075.
    Mf = M * msk[PERMUTED]
    # AND MASKED AGAIN AFTER THE PERMUTATION, which is what makes this a
    # SUBSET of the source's weight vector rather than that vector relocated.
    # The second mask is deliberate - without it a permuted row donates weight
    # to (target, source) pairs that are not `foi` at all, and the placebo
    # stops being a placebo for the `foi` component - but it means the stated
    # invariant "same concentration, random partners" is not exactly what the
    # code produces: a source whose `foi` support does not overlap its
    # permuted target's contributes less than its own vector's mass. The
    # normalisation by observed weight absorbs most of that, and the
    # dispersion column reports what is left (0.0221 permuted against 0.0174
    # real upstream at REV-012, a ratio of 1.3 rather than the 2.5 DEF-075
    # fixed). Stated because a placebo whose stated construction differs from
    # its actual one is exactly the defect DEF-075 was. REV-012.
    Mp = Mf[perm, :] * msk[PERMUTED] if perm is not None else None
    permuted = (Mp.T @ R, Mp.T @ P) if Mp is not None else None
    capw = None
    if C is not None:
        B = (msk[PERMUTED] & (M > 0)).astype(np.float32)
        CP = C * P                       # cap where a return exists, else 0
        capw = (B.T @ (CP * R), B.T @ CP)
    return num, den, tot, flat, permuted, capw


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--edition", default="2025")
    ap.add_argument("--icio-lag", type=int, default=1)
    ap.add_argument("--no-hash", action="store_true",
                    help="skip input hashing in the provenance block. Recorded as skipped - see src/provenance.py.")
    ap.add_argument("--direction", choices=["upstream", "downstream"],
                    action="append")
    ap.add_argument("--weighting", choices=["vw", "ew"], default="vw")
    # THE NUMERAIRE, THREADED RATHER THAN PATCHED.
    #
    # `build_cell_returns.py --numeraire local` has existed since REV-006 and
    # writes data/derived/portfolio_month__numeraire=local.csv.gz. Nothing
    # downstream could read it: this module and the estimator both opened the
    # DEFAULT panel at a fixed path, so the switch DEF-062 called "a confound
    # aligned with the treatment ... built where it can be switched and
    # compared" could be switched and could not be compared. Four revisions
    # of the defect log described a sensitivity that was not runnable.
    #
    # It is a NUMERAIRE flag and not a --portfolio PATH flag on purpose. A raw
    # path would let a run read anything and record a result named as though
    # it had read the panel; this resolves the same variant path
    # `build_cell_returns.py` writes, through the same function, so the tag on
    # the input and the tag on the output cannot disagree. DEF-093's rule,
    # applied to the reading side. REV-013.
    ap.add_argument("--numeraire", choices=["usd", "local"], default="usd",
                    help="which return column the CELL PANEL was built from. "
                         "`local` reads the variant panel written by "
                         "build_cell_returns.py --numeraire local and refuses "
                         "if it is absent.")
    ap.add_argument("--min-firms", type=int, default=2,
                    help="minimum firms in a SOURCE cell-month. Matches the "
                         "estimator's bar for the left-hand side; they were "
                         "different, and only the target side was screened.")
    ap.add_argument("--from", dest="y0", type=int,
                    default=int(config.STUDY_START[:4]))
    ap.add_argument("--to", dest="y1", type=int,
                    default=int(config.STUDY_END[:4]))
    args = ap.parse_args()

    # The DERIVED panel is routed by the variant tag as well as the JSON, so a
    # sensitivity run cannot silently replace the file every downstream module
    # reads. See provenance.variant_data_path - DEF-093.
    tag, variant = provenance.variant_tag(ap, args, ignore={"no_hash", "user"})
    out_path = provenance.variant_data_path(OUT, tag)
    if tag:
        print(f"\n  NON-DEFAULT SPECIFICATION: {tag}")
        print(f"  -> {os.path.relpath(out_path, config.HERE)} and "
              f"results/variants/, so neither default artefact is replaced.")
        # ACCURATE SINCE REV-013, AND IT WAS NOT BEFORE. This line used to
        # say downstream modules read the default panel, full stop, which was
        # true because no downstream module COULD read anything else. Both
        # now take `--numeraire`, so the true statement is conditional.
        print("  -> downstream modules read the DEFAULT panel unless they "
              "are given the same tag;")
        print("     build_network_signal.py and estimate_l1_given_l0.py "
              "both take --numeraire.")
    directions = args.direction or ["upstream", "downstream"]

    # THE PANEL THIS RUN ACTUALLY READS, resolved by the same function that
    # decided where `build_cell_returns.py` wrote it. `variant_data_path`
    # returns the default path unchanged when the tag is empty, so the usd
    # path is byte-for-byte the behaviour it has always had.
    portf = provenance.variant_data_path(
        PORTF, "" if args.numeraire == "usd"
        else f"numeraire={args.numeraire}")
    if not os.path.exists(portf):
        sys.exit(
            f"missing {os.path.relpath(portf, config.HERE)}\n"
            f"run: .\\py.ps1 src\\study\\build_cell_returns.py"
            + ("" if args.numeraire == "usd"
               else f" --numeraire {args.numeraire}"))
    print(f"cell panel: {os.path.relpath(portf, config.HERE)}")

    ret = load_cell_returns(args.weighting, path=portf,
                            min_firms=args.min_firms)
    months_all = sorted({m for v in ret.values() for m in v})
    print(f"cell returns: {len(ret):,} cells, "
          f"{months_all[0]} to {months_all[-1]}")

    # Which reference year serves each calendar year, and does it exist? A
    # missing year must shorten the panel loudly, not silently.
    # THE ZIPS, AND ONLY THE ZIPS. `weight_matrices` calls
    # `load_intermediate`, which opens the edition archive on every call and
    # has no cache path at all - so a reference year present in
    # `data/derived/cache` and absent from `data/raw/icio` was admitted here
    # and then crashed the run in `find_member`. Nothing in this module reads
    # a `.npy`. REV-012.
    have = {y for y in range(1900, 2100) if _zip_has(args.edition, y)}
    if not have:
        sys.exit(f"no ICIO tables for edition {args.edition}")
    lo, hi = min(have), max(have)
    serves = defaultdict(list)
    unserved, too_early = [], []
    for T in range(args.y0, args.y1 + 1):
        want = T - args.icio_lag
        y = min(max(want, lo), hi)
        if want > hi:
            unserved.append(T)
        elif want < lo:
            # Reported, because the low side is the dangerous one: a calendar
            # year served a LATER table than the lag asks for is a
            # forward-looking network, and the first version warned only when
            # the clamp went the other way.
            too_early.append(T)
        serves[y].append(T)
    print(f"ICIO reference years {lo}-{hi}, lag {args.icio_lag}")
    if too_early:
        print(f"  {len(too_early)} calendar year(s) BEFORE the first table "
              f"({too_early[0]}-{too_early[-1]}) are served reference year "
              f"{lo}, which is LATER than {args.icio_lag} year(s) back. That "
              f"is a forward-looking network for those months.")
    if unserved:
        print(f"  {len(unserved)} calendar year(s) past the last table "
              f"({unserved[0]}-{unserved[-1]}) reuse reference year {hi}. "
              f"The network is HELD CONSTANT for them and `icio_year` says so "
              f"on every row.")

    os.makedirs(DERIVED, exist_ok=True)
    stats = Counter()
    shares = {}
    live_cells = set()
    loaded_years = set()        # the reference years the run actually opened
    with config.open_gz_write(out_path) as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        for y in sorted(serves):
            cal = set(serves[y])
            months = [m for m in months_all if int(m[:4]) in cal]
            if not months:
                continue
            loaded_years.add(y)
            labels, mats = weight_matrices(args.edition, y)
            idx = {c: i for i, c in enumerate(labels)}
            msk = masks(labels)
            n = len(labels)

            # returns and an observed-indicator, cells x months
            R = np.zeros((n, len(months)), dtype=np.float32)
            P = np.zeros((n, len(months)), dtype=np.float32)
            C = np.zeros((n, len(months)), dtype=np.float32)
            for cell, series in ret.items():
                i = idx.get(cell)
                if i is None:
                    continue
                for k, m in enumerate(months):
                    v = series.get(m)
                    if v is not None:
                        R[i, k] = v[0]
                        P[i, k] = 1.0
                        C[i, k] = v[1]
            # ACCUMULATE. This was an assignment inside the year loop, so the
            # figure printed panel-wide was the count for the final reference
            # year alone.
            for i in np.nonzero(P.any(axis=1))[0]:
                live_cells.add(labels[i])

            for direction in directions:
                M = mats[direction]
                rng = random.Random(1000 + y)
                perm = list(range(n))
                rng.shuffle(perm)
                num, den, tot, flat, permuted, capw = signal_block(
                    M, msk, R, P, np.array(perm), C)
                shares[(y, direction)] = {
                    c: float(tot[c].sum() / max(tot["all"].sum(), 1e-30))
                    for c in ("dom", "fsi", "foi")}
                nsrc = {c: flat[c][1] for c in COMPONENTS}
                for j in range(n):
                    if labels[j] not in ret:
                        stats["target_has_no_return"] += 1
                        continue
                    for k, m in enumerate(months):
                        if den["all"][j, k] <= 0:
                            stats["no_source_return"] += 1
                            continue
                        row = {"cell": labels[j], "month": m,
                               "direction": direction, "icio_year": y}
                        for c in COMPONENTS:
                            d_ = float(den[c][j, k])
                            t_ = float(tot[c][j])
                            row[f"ret_{c}"] = (f"{num[c][j, k] / d_:.8g}"
                                               if d_ > 0 else "")
                            row[f"w_{c}"] = f"{t_:.8g}"
                            row[f"w_cov_{c}"] = (f"{d_ / t_:.6g}"
                                                 if t_ > 0 else "")
                            row[f"n_{c}"] = int(nsrc[c][j, k])
                            fn, fd = flat[c][0][j, k], flat[c][1][j, k]
                            row[f"retf_{c}"] = (f"{fn / fd:.8g}"
                                                if fd > 0 else "")
                        pn, pd = permuted[0][j, k], permuted[1][j, k]
                        row["retp_foi"] = f"{pn / pd:.8g}" if pd > 0 else ""
                        cn, cd = capw[0][j, k], capw[1][j, k]
                        row["retc_foi"] = f"{cn / cd:.8g}" if cd > 0 else ""
                        w.writerow(row)
                        stats["rows"] += 1
                        stats[f"rows_{direction}"] += 1
            print(f"  icio {y} -> {min(cal)}-{max(cal)}  "
                  f"{stats['rows']:,} rows so far")

    full = _full_shares(args.edition)
    print("\nCOMPONENT SHARES  computed here vs recorded by build_edges.py")
    print("  (they are two views of one matrix; a gap is a defect, not a "
          "finding)")
    worst, compared = 0.0, 0
    for (y, direction), sh in sorted(shares.items()):
        f_ = full.get((y, direction))
        if not f_:
            continue
        compared += 1
        worst = max(worst, max(abs(sh[c] - f_[c]) for c in ("dom", "fsi", "foi")))
    if not compared:
        # A cross-check with nothing to compare against is not a passed
        # cross-check. It printed "largest disagreement: 0.00%" in an early
        # run where the summary file was not where it was looked for, which is
        # indistinguishable from perfect agreement and means the opposite.
        worst = None
        print(f"  DID NOT RUN: l1_edge_summary_{args.edition}.json has no "
              f"entry for any of the {len(shares)} year-directions built "
              f"here, so nothing was compared. Rebuild the edge summaries "
              f"before trusting this signal.")
    else:
        print(f"  compared {compared} of {len(shares)} year-directions; "
              f"largest disagreement {worst:.2%}")
        # A PARTIAL CROSS-CHECK IS NOT A PASSED CROSS-CHECK EITHER. The zero
        # case above is fatal because "largest disagreement 0.00%" over
        # nothing reads as perfect agreement; "compared 3 of 56; largest
        # disagreement 0.00%" reads the same way to anyone skimming, and the
        # 53 that were not compared are exactly the ones no evidence covers.
        # Not fatal - an edge summary can legitimately lag a newly built year
        # - and said out loud. REV-012.
        if compared < len(shares):
            miss = sorted(k for k in shares if not full.get(k))
            shown = ", ".join(f"{y} {d}" for y, d in miss[:4])
            print(f"  NOT COMPARED: {len(miss)} year-direction(s) have no "
                  f"entry in l1_edge_summary_{args.edition}.json - {shown}"
                  f"{' ...' if len(miss) > 4 else ''}. This cross-check "
                  f"covers {compared / len(shares):.0%} of what was built. "
                  f"Rebuild them with build_edges.py to close the gap.")
    if worst is not None and worst > 0.005:
        sys.exit(f"the component shares computed here differ from "
                 f"l1_edge_summary_{args.edition}.json by {worst:.2%}. Two "
                 f"readings of the same matrix must agree; resolve before "
                 f"using this signal.")

    stats["cells_with_returns"] = len(live_cells)
    print(f"\nNETWORK SIGNAL  {stats['rows']:,} cell-months")
    for k in sorted(stats):
        print(f"  {k:<24}{stats[k]:>12,}")

    summ = {"edition": args.edition, "icio_lag": args.icio_lag,
            "directions": directions, "weighting": args.weighting,
            "window": [args.y0, args.y1],
            "reference_years_available": [lo, hi],
            "calendar_years_reusing_last_table": unserved,
            "calendar_years_served_a_later_table": too_early,
            "min_firms_source": args.min_firms,
            "counts": dict(stats),
            "component_shares": {f"{y}_{d}": {c: round(sh[c], 6)
                                              for c in ("dom", "fsi", "foi")}
                                 for (y, d), sh in sorted(shares.items())},
            "max_disagreement_with_edge_summary": worst,
            "year_directions_cross_checked": compared,
            "note": ("`foi` - different country AND different industry - is "
                     "the only component orthogonal to both L0 controls by "
                     "construction, and it is the smallest. Computed from the "
                     "full requirement matrix, not the top-50 edge list, "
                     "which holds only 64% of foi weight (DEF-067). w_cov_* "
                     "records how much of each component's weight actually "
                     "had a return.")}
    # THE NETWORK ITSELF WAS NOT DECLARED. This named only the returns panel,
    # so the ICIO tables the signal is MADE of - the object this whole study
    # is about - sat outside check [9]: swapping the 2025 edition zips for the
    # 2023 ones changes every `ret_foi` and `w_foi` in the 79 MB output and
    # the committed provenance block would still have verified. The edition
    # ARCHIVES for the reference years this run opened, plus the edge summary
    # this module cross-checks itself against and reports as
    # `max_disagreement_with_edge_summary`. DEF-093, corrected REV-012.
    net = [q for q in _icio_inputs(args.edition, loaded_years)
           if os.path.exists(q)]
    es = EDGE_SUMMARY_FOR(args.edition)
    if os.path.exists(es):
        net.append(es)
    summ["_provenance"] = provenance.record(
        os.path.abspath(__file__), [portf] + net,
        do_hash=not args.no_hash)
    summ["variant"] = variant or None
    # Variants live in a SUBDIRECTORY. `results/` is counted by
    # check [8], so writing them beside the headline artefacts would
    # break that check on every sensitivity run and train a reader
    # to skim its output - which is the failure this repository
    # keeps logging. A directory counts as one entry however many
    # variants accumulate inside it.
    if tag:
        d = os.path.join(config.RESULTS_DIR, "variants")
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "network_signal__" + tag + ".json")
    else:
        p = os.path.join(config.RESULTS_DIR, "network_signal.json")
    config.write_json(summ, p, indent=2)
    print(f"\nwrote {os.path.basename(p)} and "
          f"data/derived/{os.path.basename(out_path)}")


def _zip_has(edition, year):
    """Cheap existence test that does not open the archive."""
    d = os.path.join(config.RAW_DIR, "icio", str(edition))
    if not os.path.isdir(d):
        return False
    for fn in os.listdir(d):
        if not fn.endswith(".zip"):
            continue
        base = fn[:-4].split("_")[0]
        if "-" in base:
            a, b = base.split("-")[:2]
            if a.isdigit() and b.isdigit() and int(a) <= year <= int(b):
                return True
    return False


def _icio_inputs(edition, years):
    """The ICIO archives this run actually opened, for the provenance block.

    THE ZIPS, NOT THE CACHE, and the years the run READ rather than the years
    something happens to be on disk for. The first version of this function
    declared `data/derived/cache/icio_<edition>_<y>_*.npy` whenever those
    files existed and fell back to the zips only when they did not - but
    `load_intermediate` opens the archive unconditionally and never touches
    that cache, so on any tree where the cache was warm the block named files
    this module does not read and omitted every file it does. Swapping the
    2025 zips for the 2023 ones would have changed every `ret_foi` and `w_foi`
    in the 79 MB panel with check [9] still green: precisely the hole DEF-093
    added the declaration to close, reopened by the declaration. It also
    listed only cached years, so a five-year cache under a 1996-2024 panel
    declared five reference years out of twenty-eight.

    `edition_revision.py` states the same rule for the same reason and refuses
    to substitute a `.npy`: a derived intermediate has no provenance of its
    own, and a result whose provenance names one records nothing. REV-012.
    """
    out = set()
    for y in sorted(years):
        try:
            out.add(find_member(edition, y)[0])
        except ParseError as exc:
            # Unreachable unless the tree changed under the run: every year in
            # `years` was loaded through this same call. Reported rather than
            # raised out of a half-written result, and never substituted.
            sys.exit(f"the {edition} archive for reference year {y} was read "
                     f"and can no longer be located ({exc}). The panel is "
                     f"written; its provenance is not, and a block naming a "
                     f"derived intermediate instead would record nothing.")
    return sorted(out)


def EDGE_SUMMARY_FOR(edition):
    return os.path.join(config.RESULTS_DIR, f"l1_edge_summary_{edition}.json")


def _full_shares(edition):
    """Component shares as recorded by build_edges.py on the full matrix."""
    p = os.path.join(config.RESULTS_DIR, f"l1_edge_summary_{edition}.json")
    if not os.path.exists(p):
        return {}
    out = {}
    for r in json.load(open(p, encoding="utf-8")):
        for direction in ("upstream", "downstream"):
            d = r.get(direction)
            if not d:
                continue
            out[(r["year"], direction)] = {
                "dom": d["domestic_share"],
                "fsi": d["foreign_same_industry_share"],
                "foi": d["foreign_other_industry_share"]}
    return out


if __name__ == "__main__":
    main()
