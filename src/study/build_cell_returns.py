"""
Firm-months to portfolio-months: the cells, the countries, the industries.

Everything the L1-given-L0 test needs on the left-hand side is a portfolio
return, and there are three kinds:

    cell       country x industry, 4,000 of them - the unit the network links
    country    the L0 control the study has to beat
    industry   the other L0 control

All three are built here, from one pass and one weighting rule, so that a
difference between them is a difference in the portfolios and not in how they
were formed.

The three memberships are read separately rather than split back out of the
cell string. A firm can have a country and no dated industry - and 108,425
firm-months in a one-year test did - so deriving the country portfolio from the
cell would drop every one of them from the control it exists to be. The
exclusion would not be random either: it would be exactly the firms the
point-in-time layer flagged as having no dated industry code. Firms whose
country is ROW are excluded outright, because ROW is one undifferentiated cell
in ICIO and a firm placed there cannot receive a linkage signal at all.

The weighting rule, and why it is the lagged cap
------------------------------------------------
Value weights come from `mktcap_usd_lag` - the capitalisation the month STARTED
with. Weighting by the end-of-month cap would put each stock's own outcome into
its own weight, which mechanically overweights whatever went up and produces a
portfolio return no investor could have earned. `build_return_panel.py` carries
the lagged cap precisely so this module does not have to reconstruct it.

Equal weights are emitted alongside, not instead. The two answer different
questions - value weights say what a capital-weighted investor experienced,
equal weights say what the average firm did - and a cross-sectional study that
reports only one of them is choosing without saying so.

What a cell-month with one firm is
----------------------------------
Not a portfolio. `n_firms` is on every row and no row is dropped for being
thin, because the right threshold depends on the test: a signal built FROM a
cell needs several firms in it, while a firm being explained BY its cell does
not care how many others share it. The threshold belongs where the test is, and
the count has to be there for the test to apply one.

Usage
-----
    python src/study/build_cell_returns.py
    python src/study/build_cell_returns.py --numeraire local
"""

from __future__ import annotations

import argparse
import csv
import gzip
import os
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config                                    # noqa: E402
import provenance                             # noqa: E402

PANEL = os.path.join(config.DATA_DIR, "derived", "returns_monthly.csv.gz")
CELLS = os.path.join(config.DATA_DIR, "derived", "firm_cell_year.csv.gz")
OUT = os.path.join(config.DATA_DIR, "derived", "portfolio_month.csv.gz")

FIELDS = ["level", "key", "month", "n_firms", "ret_vw", "ret_ew",
          "cap_usd_lag", "n_no_weight", "n_stale"]


def opengz(p):
    return gzip.open(p, "rt", encoding="utf-8", newline="")


def load_cells(y0):
    """gvkey -> {year: (cell, country, industry)}. Any of the three may be "".

    The three are kept SEPARATELY rather than split back out of the cell
    string, because a firm can have a country and no dated industry - 24.6% of
    the universe - and such a firm has no cell. Deriving the country portfolio
    from the cell would silently exclude every one of them from the control it
    is supposed to be controlling for, and the exclusion would be correlated
    with exactly what the point-in-time layer measured: whether the firm has a
    dated industry code at all.
    """
    by = {}
    years = set()
    with opengz(CELLS) as fh:
        for d in csv.DictReader(fh):
            country = d.get("country") or ""
            industry = d.get("industry") or ""
            cell = d.get("cell") or ""
            if not (cell or country or industry):
                continue
            y = int(d["year"])
            years.add(y)
            row = by.get(d["gvkey"])
            if row is None:
                row = by[d["gvkey"]] = {}
            row[y] = (sys.intern(cell), sys.intern(country),
                      sys.intern(industry))
    return by, (min(years) if years else y0), (max(years) if years else y0)


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--numeraire", choices=["usd", "local"], default="usd")
    ap.add_argument("--no-hash", action="store_true",
                    help="skip input hashing in the provenance block. Recorded as skipped - see src/provenance.py.")
    ap.add_argument("--min-firms", type=int, default=1,
                    help="rows with fewer firms are still written; this only "
                         "sets what the summary reports as usable.")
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

    for p in (PANEL, CELLS):
        if not os.path.exists(p):
            sys.exit(f"missing {os.path.relpath(p, config.HERE)}\n"
                     f"run: .\\run_returns.ps1 -BuildOnly")

    cells, cy0, cy1 = load_cells(int(config.STUDY_START[:4]))
    print(f"cell map: {len(cells):,} firms, {cy0}-{cy1}")

    retcol = "ret_usd" if args.numeraire == "usd" else "ret_local"
    # level -> key -> month -> [sum(w*r), sum(w), n, sum(r), n_no_weight]
    acc = {lv: defaultdict(lambda: defaultdict(
        lambda: [0.0, 0.0, 0, 0.0, 0, 0]))
        for lv in ("cell", "country", "industry")}
    seen = Counter()

    with opengz(PANEL) as fh:
        for d in csv.DictReader(fh):
            seen["rows"] += 1
            r = d[retcol]
            if not r:
                seen["no_return"] += 1
                continue
            year = int(d["month"][:4])
            got = (cells.get(d["gvkey"]) or {}).get(year)
            if not got:
                seen["no_classification"] += 1
                continue
            cell, country, industry = got
            if not cell:
                seen["no_cell"] += 1
            if country == "ROW":
                # ROW is one undifferentiated cell in ICIO. A firm placed there
                # cannot receive a linkage signal, so it is excluded rather
                # than pooled - the same rule the firm-cell grid already uses.
                seen["row_country"] += 1
                continue
            r = float(r)
            w = d["mktcap_usd_lag"]
            w = float(w) if w else 0.0
            # A STALE price is a price that did not move because the security
            # did not trade (DEF-065), 7.4% of the panel. It is carried up to
            # the portfolio because a lead-lag result built on non-trading
            # securities is a microstructure result, and the study cannot tell
            # the two apart without knowing how much of each portfolio is one.
            stale = 1 if "stale" in (d.get("flags") or "") else 0
            m = d["month"]
            for lv, key in (("cell", cell), ("country", country),
                            ("industry", industry)):
                if not key:
                    continue
                a = acc[lv][key][m]
                a[0] += w * r
                a[1] += w
                a[2] += 1
                a[3] += r
                a[5] += stale
                if w <= 0:
                    a[4] += 1
            seen["used"] += 1

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    counts = Counter()
    with config.open_gz_write(out_path) as fh:
        w_ = csv.DictWriter(fh, fieldnames=FIELDS)
        w_.writeheader()
        for lv in ("cell", "country", "industry"):
            for key in sorted(acc[lv]):
                for m in sorted(acc[lv][key]):
                    sw, tw, n, sr, nw, nst = acc[lv][key][m]
                    counts[lv] += 1
                    if n >= args.min_firms:
                        counts[lv + "_usable"] += 1
                    w_.writerow({
                        "level": lv, "key": key, "month": m, "n_firms": n,
                        "ret_vw": f"{sw / tw:.8g}" if tw > 0 else "",
                        "ret_ew": f"{sr / n:.8g}" if n else "",
                        "cap_usd_lag": f"{tw:.8g}" if tw > 0 else "",
                        "n_no_weight": nw, "n_stale": nst,
                    })

    print(f"\nfirm-months read      {seen['rows']:,}")
    print(f"  no return           {seen['no_return']:,}")
    print(f"  no classification at all {seen['no_classification']:,}")
    print(f"  country is ROW, excluded {seen['row_country']:,}")
    print(f"  classified but no CELL  {seen['no_cell']:,}"
          f"   <- still in the country and industry portfolios")
    print(f"  used                {seen['used']:,}")
    print("\nportfolio-months written")
    for lv in ("cell", "country", "industry"):
        print(f"  {lv:<10}{counts[lv]:>10,}  over {len(acc[lv]):,} distinct "
              f"{'cells' if lv == 'cell' else lv[:-1] + 'ies'}")

    summ = {"numeraire": args.numeraire,
            "firm_months_read": seen["rows"],
            "firm_months_used": seen["used"],
            "firm_months_no_return": seen["no_return"],
            "firm_months_no_cell": seen["no_cell"],
            "firm_months_no_classification": seen["no_classification"],
            "firm_months_row_country": seen["row_country"],
            "portfolio_months": {lv: counts[lv] for lv in
                                 ("cell", "country", "industry")},
            "distinct_keys": {lv: len(acc[lv]) for lv in
                              ("cell", "country", "industry")},
            "weighting": ("value weights use mktcap_usd_lag, the "
                          "start-of-month capitalisation; equal weights are "
                          "emitted alongside rather than instead")}
    summ["_provenance"] = provenance.record(
        os.path.abspath(__file__), [PANEL, CELLS],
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
        p = os.path.join(d, "portfolio_month__" + tag + ".json")
    else:
        p = os.path.join(config.RESULTS_DIR, "portfolio_month.json")
    config.write_json(summ, p, indent=2)
    print(f"\nwrote {os.path.basename(p)} and "
          f"data/derived/{os.path.basename(out_path)}")


if __name__ == "__main__":
    main()
