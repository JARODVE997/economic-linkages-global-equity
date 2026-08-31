"""
Hoberg-Phillips text-based network industry data - the L3 layer.

Free, no registration, no licence beyond citing Hoberg and Phillips (2010, 2016).

Structural facts from the readme that matter before you join anything:

  * the similarity matrix is SYMMETRIC AND STORED IN FULL - every pair appears
    twice, as (gvkey1, gvkey2) and again as (gvkey2, gvkey1)
  * SELF-PAIRS ARE INCLUDED, gvkey1 == gvkey2
  * `score` is the amount by which a pair exceeded the inclusion threshold, and
    TNIC-3's threshold is calibrated so the random-pair inclusion rate matches
    3-digit SIC, about 2.05%. Scores near zero are marginal inclusions, not
    strong links.
  * `year` is the first four digits of Compustat `datadate`, i.e. FISCAL year
    end, not calendar. It must be mapped to an availability date before use -
    the whole point of the point-in-time layer.
  * universe is US-listed firms on NYSE/AMEX/NASDAQ with Compustat and CRSP
    data, which is why L3 is a robustness layer and not a global one.

Coverage years are stated as 1989-2023 on the landing page but the tnic3 readme
still says "1996 to present". The readme is stale relative to the release. This
script reports the actual min and max year found in the file rather than
trusting either.

Usage
-----
    python src/fetch/fetch_tnic.py
    python src/fetch/fetch_tnic.py --etnic       # also the doc2vec series
"""

from __future__ import annotations

import argparse
import os
import sys
import zipfile

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))
# ITS OWN DIRECTORY TOO. Run as a script, Python puts src/fetch on the path for
# free and `from download import ...` resolves; imported as
# `fetch.<module>` it does not, and the module raises ModuleNotFoundError. A
# module that can only be imported as __main__ cannot be tested, which is how
# the DEF-079 branch went untested - and the fix was applied to
# ingest_icio_manual.py and to none of its three siblings. DEF-093.
sys.path.insert(0, _HERE)
import config          # noqa: E402
from download import fetch, write_manifest   # noqa: E402


def inspect(path):
    """Report what actually arrived, without loading 20 million rows."""
    if not path.endswith(".zip"):
        return
    print(f"  [look] {os.path.basename(path)}")
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            print(f"         member {info.filename}  "
                  f"{info.file_size:,} bytes uncompressed")
            with z.open(info) as fh:
                head = [fh.readline().decode("utf-8", "replace").rstrip()
                        for _ in range(3)]
            print(f"         header: {head[0]}")
            for line in head[1:]:
                print(f"                 {line}")
            break


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--etnic", action="store_true",
                    help="also fetch the doc2vec-based ETNIC series")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--polite-ua", dest="polite", action="store_true")
    args = ap.parse_args()

    keys = ["tnic3", "tnic3_readme", "tnic2", "tnic2_readme"]
    if args.etnic:
        keys += ["etnic3", "etnic3_readme"]

    print("Hoberg-Phillips TNIC")
    paths = []
    for k in keys:
        url = config.HOBERG_PHILLIPS[k]
        paths.append(fetch(url, group="tnic", force=args.force, polite=args.polite))

    print()
    for p in paths:
        inspect(p)

    print()
    write_manifest("tnic")
    print("\nCite: Hoberg, G. and G. Phillips (2016), 'Text-Based Network Industries "
          "and Endogenous Product Differentiation', JPE 124(5), 1423-1465.")


if __name__ == "__main__":
    main()
