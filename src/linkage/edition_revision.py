"""How much does an OECD ICIO revision move a linkage weight?

The network layer of this study is not point-in-time. Every table comes from
the 2025 edition, which is OECD's current reconstruction of history, and a
researcher forming a portfolio in 2016 would have held the 2018 or 2021
edition instead. OBS-017 established that this cannot be fixed - the oldest
obtainable edition starts its reference years in 2005 and no edition is hosted
for the dates where the study finds its result - so the look-ahead can only be
BOUNDED, and this module bounds it.

The comparison, and why it is 2023 against 2025
-----------------------------------------------
2023 and 2025 share the SML file dialect the parser already reads, and they
overlap on reference years 1995-2020. More to the point, 2025 is the edition
this study actually uses, so "how much did the last revision move things"
measures the exposure that exists rather than an exposure to a vintage nobody
here reads.

What has to be reconciled first
--------------------------------
1. **Industries.** 2025 has 50 activities, 2023 has 45. The five extra come
   from splits - agriculture and mining to 2-digit ISIC divisions, basic iron
   and steel from non-ferrous metals, ship and boat building from other
   transport equipment. 2025 is aggregated DOWN to the 2023 partition. The map
   is derived from the ISIC division ranges in the codes themselves and then
   asserted to be a partition, rather than hardcoded: a hardcoded map is right
   until the next edition and gives no signal when it stops being right.

2. **Economies.** 2025 adds AGO, ARE, COD and STP as explicit economies; in
   2023 those sit inside ROW. So ROW is NOT comparable between the editions
   and neither are the four new rows. Both are dropped, leaving the economies
   both editions model explicitly.

3. **Denominators.** Shares do not add, so aggregation happens on Z and x, and
   the weight matrices are formed afterwards - on the FULL aggregated grid,
   including ROW, because a cell's input bill includes what it buys from the
   rest of the world whether or not this comparison can see it. Only then are
   the weight vectors restricted to common cells and renormalised within the
   `foi` mask over SOURCES per target - the axis `signal_block` actually
   consumes, which the first version of this module got wrong (DEF-082).

The control, without which the number means nothing
----------------------------------------------------
A total-variation distance of 0.08 between editions is meaningless in
isolation. The same statistic is therefore computed between ADJACENT YEARS
INSIDE ONE EDITION - how far a cell's weight vector moves in a year of actual
economic change. If the revision distance is small against that, then choosing
the wrong vintage costs less than being a year stale, and the look-ahead is
second-order. If it is large, it is not, and the study says so.

Usage
-----
    python src/linkage/edition_revision.py
    python src/linkage/edition_revision.py --years 2011 2015
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import config                                    # noqa: E402
import provenance                                # noqa: E402
from linkage.icio_structure import find_member, ParseError  # noqa: E402

CACHE = os.path.join(config.DATA_DIR, "derived", "cache")

# Economies 2025 models explicitly and 2023 folds into ROW. Dropped from both
# sides, together with ROW itself, because ROW's COMPOSITION differs between
# the editions and a residual whose contents changed is not a comparable cell.
NEW_IN_2025 = ("AGO", "ARE", "COD", "STP")


def divisions(code):
    """('C10T12') -> ('C', {10, 11, 12}). ISIC divisions covered by a code.

    Codes carry an activity letter and then either nothing ('D'), a division
    ('A01'), a pair ('A01_02', 'C17_18'), a range ('C10T12'), a lettered
    sub-split ('C24A'), or a 3-digit group ('C301', 'C302T309'). Everything
    numeric is truncated to its first two digits, which is the division, so a
    3-digit group lands on the division that contains it.
    """
    m = re.match(r"^([A-Z]+)(.*)$", code)
    if not m:
        raise ValueError(f"cannot parse industry code {code!r}")
    pre, rest = m.group(1), m.group(2)
    if not rest:
        return pre, frozenset()
    parts = re.split(r"[T_]", rest)
    nums = [int(d.group(1)[:2]) for p in parts
            for d in [re.match(r"^(\d+)", p)] if d]
    if not nums:
        return pre, frozenset()
    if len(nums) == 2 and re.search(r"[T_]", rest):
        return pre, frozenset(range(min(nums), max(nums) + 1))
    return pre, frozenset(nums)


def industry_map(fine, coarse):
    """{fine code -> coarse code}, derived and then checked.

    A fine code belongs to the coarse code with the same activity letter whose
    division set CONTAINS it. Asserted to be a total function onto the coarse
    partition: every fine code lands somewhere, every coarse code receives at
    least one, and nothing is ambiguous. Those three assertions are the whole
    reason this is derived rather than written out - a hardcoded map cannot
    tell you when it has gone stale.
    """
    cd = {c: divisions(c) for c in coarse}
    out, ambiguous = {}, {}
    for f in fine:
        fp, fs = divisions(f)
        hits = [c for c, (cp, cs) in cd.items()
                if cp == fp and (fs <= cs if fs or cs else True)]
        if len(hits) != 1:
            ambiguous[f] = hits
            continue
        out[f] = hits[0]
    if ambiguous:
        raise SystemExit(
            "industry codes that do not map to exactly one coarse activity: "
            + json.dumps(ambiguous, sort_keys=True)
            + "\nThe editions' vocabularies have diverged in a way this "
              "derivation does not model. Extend `divisions`; do not paper "
              "over it with a hand-written entry.")
    missed = sorted(set(coarse) - set(out.values()))
    if missed:
        raise SystemExit(f"coarse activities no fine code maps onto: {missed}")
    return out


def load(edition, year):
    stem = os.path.join(CACHE, f"icio_{edition}_{year}")
    need = [stem + s for s in ("_Z.npy", "_x.npy", "_labels.json")]
    for p in need:
        if not os.path.exists(p):
            raise SystemExit(
                f"missing {os.path.relpath(p, config.HERE)}\n"
                f"run: python src/linkage/total_requirements.py "
                f"--edition {edition} --year {year} --prepare")
    Z = np.load(need[0]).astype(np.float64)
    x = np.load(need[1]).astype(np.float64)
    labels = json.load(open(need[2], encoding="utf-8"))
    return labels, Z, x


def aggregate(labels, Z, x, imap):
    """Sum Z and x onto the coarse (country, activity) grid.

    On the LEVELS, never on the shares - a weighted mean of shares needs the
    weights, and summing shares directly is the arithmetic error this function
    exists to make impossible.
    """
    key = [(l.split("_", 1)[0], imap.get(l.split("_", 1)[1],
                                         l.split("_", 1)[1])) for l in labels]
    order = sorted(set(key))
    pos = {k: i for i, k in enumerate(order)}
    idx = np.array([pos[k] for k in key])
    n = len(order)
    Za = np.zeros((n, n))
    # add.at twice: rows first, then columns. Two passes over an n x n matrix
    # rather than one pass over n^2 index pairs.
    tmp = np.zeros((n, Z.shape[1]))
    np.add.at(tmp, idx, Z)
    np.add.at(Za.T, idx, tmp.T)
    xa = np.zeros(n)
    np.add.at(xa, idx, x)
    return [f"{c}_{i}" for c, i in order], Za, xa


def weights(labels, Z, x):
    """The study's own construction - build_network_signal.weight_matrices."""
    Zf = Z.copy()
    np.fill_diagonal(Zf, 0.0)
    safe = np.where(x > 0, x, np.nan)
    up = np.nan_to_num(Zf / safe[None, :])
    dn = np.nan_to_num(Zf / safe[:, None]).T
    return {"upstream": up, "downstream": dn}


def foi_rows(M, labels, keep):
    """Each TARGET's foreign-cross-industry weight vector, normalised.

    THE AXIS IS THE WHOLE POINT, and the first version had it wrong.
    `weight_matrices` documents `M[i, j]` as source i's weight for target j,
    and `signal_block` consumes it as `num[c] = Mc.T @ R` with
    `tot[c] = Mc.sum(axis=0)` - so a target's weight vector is the COLUMN of
    M, normalised over sources. This normalised over ROWS, which is a
    source's outgoing weight spread over targets: for `upstream` that is a
    sum of shares taken over DIFFERENT denominators, not a distribution of
    anything, and not a quantity this study ever forms.

    Not a cosmetic difference. In the correct orientation the gross output
    vector cancels exactly - `up[:, j] = Z[:, j] / x_j` and
    `dn[:, j] = Z[j, :] / x_j`, so normalising over i removes `1 / x_j`,
    and the real signal is INVARIANT to any revision of x. Row-normalising is
    not, so the wrong axis reported revisions to GROSS OUTPUT as if they were
    revisions to the network. See DEF-082.

    Returns rows indexed by target, so `compare` reads one target per row.
    """
    cty = np.array([l.split("_", 1)[0] for l in labels])
    ind = np.array([l.split("_", 1)[1] for l in labels])
    mask = (cty[:, None] != cty[None, :]) & (ind[:, None] != ind[None, :])
    W = (M * mask)[np.ix_(keep, keep)]
    s = W.sum(axis=0, keepdims=True)             # over SOURCES, per target
    return np.divide(W, s, out=np.zeros_like(W), where=s > 0).T, s.ravel()


def compare(Wa, sa, Wb, sb):
    """Per-TARGET total variation and cosine, over targets live in both."""
    live = (sa > 0) & (sb > 0)
    A, B = Wa[live], Wb[live]
    tv = 0.5 * np.abs(A - B).sum(axis=1)
    na, nb = np.linalg.norm(A, axis=1), np.linalg.norm(B, axis=1)
    ok = (na > 0) & (nb > 0)
    cos = np.ones(len(A))
    cos[ok] = (A[ok] * B[ok]).sum(axis=1) / (na[ok] * nb[ok])
    return {"n_targets": int(live.sum()),
            "tv_median": float(np.median(tv)),
            "tv_p90": float(np.percentile(tv, 90)),
            "tv_mean": float(tv.mean()),
            "cos_median": float(np.median(cos)),
            "cos_p10": float(np.percentile(cos, 10))}


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--years", type=int, nargs=2, default=[2011, 2015],
                    metavar=("LO", "HI"))
    ap.add_argument("--fine", default="2025")
    ap.add_argument("--coarse", default="2023")
    ap.add_argument("--no-hash", action="store_true")
    args = ap.parse_args()
    lo, hi = args.years
    years = list(range(lo, hi + 1))

    out = {"fine_edition": args.fine, "coarse_edition": args.coarse,
           "years": years, "by_year": {}, "year_on_year": {}}
    inputs, prev = [], {}
    for y in years:
        lf, Zf, xf = load(args.fine, y)
        lc, Zc, xc = load(args.coarse, y)
        # THE ZIPS, NOT THE CACHES. The .npy caches are derived intermediates
        # that any run can rebuild; the edition zips are the provenance root,
        # they carry recorded hashes in manifest_raw_icio_*, and they are what
        # a reader can check. Recording the intermediate made the result
        # depend on a file whose own provenance is nothing.
        for e in (args.fine, args.coarse):
            # NO FALLBACK. The first version caught every exception here and
            # substituted the `.npy` cache path - the exact substitution the
            # comment above forbids, silently, on any failure. If the zip that
            # produced a cached matrix cannot be located, the provenance block
            # cannot be written honestly and the run has no business
            # continuing. REV-008.
            try:
                inputs.append(find_member(e, y)[0])
            except ParseError as exc:
                sys.exit(
                    f"cannot locate the {e} edition zip for {y}: {exc}\n"
                    f"The cached matrices may exist, but a result whose "
                    f"provenance names a derived intermediate records "
                    f"nothing. Restore data/raw/icio/{e}/ and re-run.")
        fine_i = sorted({l.split("_", 1)[1] for l in lf})
        coarse_i = sorted({l.split("_", 1)[1] for l in lc})
        imap = industry_map(fine_i, coarse_i)
        if y == years[0]:
            merged = {}
            for f, c in imap.items():
                merged.setdefault(c, []).append(f)
            out["industry_map"] = {c: sorted(v) for c, v in sorted(merged.items())
                                   if len(v) > 1}
            out["n_fine_industries"] = len(fine_i)
            out["n_coarse_industries"] = len(coarse_i)

        laf, Zaf, xaf = aggregate(lf, Zf, xf, imap)
        lac, Zac, xac = aggregate(lc, Zc, xc, {})
        # common cells: drop ROW and the economies only 2025 models
        drop = set(NEW_IN_2025) | {"ROW"}
        common = sorted((set(laf) & set(lac)))
        common = [c for c in common if c.split("_", 1)[0] not in drop]
        kf = np.array([laf.index(c) for c in common])
        kc = np.array([lac.index(c) for c in common])

        Wf, Wc = weights(laf, Zaf, xaf), weights(lac, Zac, xac)
        yr = {}
        for d in ("upstream", "downstream"):
            A, sa = foi_rows(Wf[d], laf, kf)
            B, sb = foi_rows(Wc[d], lac, kc)
            yr[d] = compare(A, sa, B, sb)
        yr["n_common_cells"] = len(common)
        yr["n_common_countries"] = len({c.split("_", 1)[0] for c in common})
        out["by_year"][str(y)] = yr
        print(f"{y}  {len(common):,} common cells  "
              + "  ".join(f"{d[:2]} TV med {yr[d]['tv_median']:.4f} "
                          f"p90 {yr[d]['tv_p90']:.4f} "
                          f"cos {yr[d]['cos_median']:.4f}"
                          for d in ("upstream", "downstream")))

        # THE CONTROL: the same statistic one year apart inside `fine`.
        if prev:
            yy = {}
            com2 = sorted(set(prev["common"]) & set(common))
            k1 = np.array([prev["labels"].index(c) for c in com2])
            k2 = np.array([laf.index(c) for c in com2])
            for d in ("upstream", "downstream"):
                A, sa = foi_rows(prev["W"][d], prev["labels"], k1)
                B, sb = foi_rows(Wf[d], laf, k2)
                yy[d] = compare(A, sa, B, sb)
            out["year_on_year"][f"{prev['year']}->{y}"] = yy
            print(f"      control {prev['year']}->{y} same edition:  "
                  + "  ".join(f"{d[:2]} TV med {yy[d]['tv_median']:.4f}"
                              for d in ("upstream", "downstream")))
        prev = {"year": y, "labels": laf, "W": Wf, "common": common}

    # headline: revision distance against one year of real change
    rev = [out["by_year"][str(y)][d]["tv_median"]
           for y in years for d in ("upstream", "downstream")]
    yoy = [v[d]["tv_median"] for v in out["year_on_year"].values()
           for d in ("upstream", "downstream")]
    out["headline"] = {
        "revision_tv_median": float(np.median(rev)),
        "one_year_tv_median": float(np.median(yoy)) if yoy else None,
        "ratio": float(np.median(rev) / np.median(yoy)) if yoy else None}
    print("\nREVISION vs ONE YEAR OF CHANGE")
    print(f"  median TV, 2023 edition vs 2025 edition, same year : "
          f"{out['headline']['revision_tv_median']:.4f}")
    print(f"  median TV, one year apart inside the 2025 edition  : "
          f"{out['headline']['one_year_tv_median']:.4f}")
    print(f"  ratio                                              : "
          f"{out['headline']['ratio']:.2f}")
    r = out["headline"]["ratio"]
    if r is None:
        pass
    elif r < 1:
        print("  Below 1: picking the wrong VINTAGE moves a cell's "
              "foreign-cross-industry")
        print("  weight vector LESS than being one year stale does. The "
              "look-ahead does")
        print("  not disappear - it is second-order against the economic "
              "change the")
        print("  study already tolerates by using annual tables monthly.")
    else:
        print("  At or above 1: picking the wrong VINTAGE moves a cell's "
              "weight vector")
        print("  MORE than a year of actual economic change does. The "
              "look-ahead in the")
        print("  network layer is FIRST-order and cannot be waved through as "
              "a rounding")
        print("  difference against the study's existing annual-table "
              "approximation.")

    out["note"] = ("bounds the ICIO revision exposure only. It says nothing "
                   "about editions older than 2023, which OBS-017 shows "
                   "cannot be obtained for the years where this study finds "
                   "its result.")
    out["_provenance"] = provenance.record(
        os.path.abspath(__file__), sorted(set(inputs)),
        do_hash=not args.no_hash)
    path, variant, tag = provenance.result_path("icio_revision_bound", ap, args)
    out["variant"] = variant
    if tag:
        print(f"\n  NON-DEFAULT SPECIFICATION: {tag}")
        print("  -> results/variants/, so the default result is not "
              "replaced.")
    config.write_json(out, path, indent=2, allow_nan=True)
    print(f"\nwrote {os.path.relpath(path, config.RESULTS_DIR)}")


if __name__ == "__main__":
    main()
