"""
OECD Inter-Country Input-Output tables - the L1 production-network layer.

Why this script downloads FOUR editions and not one
---------------------------------------------------
A backtest that uses the 2025 edition throughout is using trade weights nobody
had. ICIO publishes with roughly a three-year lag and revises history at every
release, so the honest question is: what coefficient matrix could a researcher
have held on the formation date?

OECD still hosts the 2018, 2021, 2023 and 2025 editions. That makes the vintage
layer REAL rather than reconstructed, which is the single biggest piece of luck
in this project. Each edition is fetched into its own directory and the store
resolves the latest edition whose release date precedes the formation date.

The constraint that follows, and it is a real one
-------------------------------------------------
The earliest hosted edition is 2018. So for formation dates before roughly
December 2018 there is no vintage a researcher could have held, and the L1
signal has to be built from an edition published after the fact. That is
edition-lookahead, and it must be labelled as such rather than quietly ignored:

    * formation date >= 2018-12  ->  a genuine vintage exists. This is the
      point-in-time-clean sample, and it is the one the headline rests on.
    * formation date <  2018-12  ->  the 2018 edition is used and the result is
      reported separately, flagged, and never pooled with the clean sample
      without saying so.

If the paper's L1 result exists only in the pre-2018 arm, the paper says the
result is not point-in-time verifiable. House rule 1.

Small versus extended
---------------------
The "small" (SML) files carry the aggregated table and are what the linkage
matrix needs. The "extended" (EXT) files add the decomposition detail and run to
roughly 136 MB per five-year block. Default is small; --extended if a later
phase needs the decomposition.

Usage
-----
    python src/fetch/fetch_icio.py                    # 2025 edition, small
    python src/fetch/fetch_icio.py --all-editions     # the full vintage set
    python src/fetch/fetch_icio.py --edition 2023 --extended
"""

from __future__ import annotations

import argparse
import json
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
from download import fetch, write_manifest, CloudflareBlocked   # noqa: E402


def load_urls():
    if not os.path.exists(config.ICIO_URL_FILE):
        sys.exit(
            f"missing {config.ICIO_URL_FILE}\n\n"
            "The OECD download links are injected client-side, so they cannot be\n"
            "scraped with a plain HTTP request and this script refuses to guess a\n"
            "URL. Open the landing page in a browser, copy the hrefs out of the\n"
            "Download accordion, and write them into that file:\n"
            f"    {config.OECD_ICIO_LANDING}"
        )
    with open(config.ICIO_URL_FILE, encoding="utf-8") as fh:
        return json.load(fh)


def peek(path):
    """Report the member list and the first CSV header, without extracting."""
    if not path.endswith(".zip"):
        return
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            print(f"  [look] {os.path.basename(path)}: {len(names)} members")
            for n in names[:4]:
                info = z.getinfo(n)
                print(f"         {n}  ({info.file_size:,} bytes uncompressed)")
            csvs = [n for n in names if n.lower().endswith(".csv")]
            if csvs:
                with z.open(csvs[0]) as fh:
                    header = fh.readline().decode("utf-8", "replace").rstrip()
                cols = header.split(",")
                print(f"         header of {csvs[0]}: {len(cols)} columns")
                print(f"         first 8: {cols[:8]}")
    except zipfile.BadZipFile:
        print(f"  [warn] {os.path.basename(path)} is not a valid zip - "
              "the download may have returned an HTML error page")


def fetch_edition(spec, base, edition, extended=False, force=False, polite=False):
    print(f"\nICIO {edition} edition "
          f"(ref years {spec['reference_years'][0]}-{spec['reference_years'][1]}, "
          f"{spec.get('industries', '?')} industries, "
          f"released {spec['release_date']}"
          f"{'' if spec.get('release_date_confirmed') else ' - UNCONFIRMED'})")

    group = f"icio/{edition}"
    files = []
    for key in ("readme_small", "readme_extended", "annex"):
        if spec.get(key):
            files.append(spec[key])
    files += spec.get("extended" if extended else "small", [])
    if extended and not spec.get("extended"):
        print("  [warn] this edition has no extended files; falling back to small")
        files += spec.get("small", [])

    paths, failures, blocked = [], [], False
    for name in files:
        url = f"{base}{edition}/{name}"
        try:
            paths.append(fetch(url, group=group, force=force,
                               referer=config.OECD_ICIO_LANDING, polite=polite))
        except CloudflareBlocked:
            print(f"  [BLOCKED] {name}: Cloudflare bot management")
            failures.append(name)
            blocked = True
            break
        except Exception as exc:                               # noqa: BLE001
            print(f"  [FAIL] {name}: {type(exc).__name__}: {exc}")
            failures.append(name)
    if blocked:
        remaining = [f for f in files if f not in failures and
                     not os.path.exists(os.path.join(config.RAW_DIR, "icio", edition, f))]
        if remaining:
            print(f"  [BLOCKED] skipping {len(remaining)} more file(s) in this edition")
            failures.extend(remaining)
    print()
    for p in paths:
        peek(p)
    return paths, failures


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--edition", default="2025",
                    help="edition year, or 'all' / use --all-editions")
    ap.add_argument("--all-editions", action="store_true",
                    help="fetch every hosted edition - needed for the vintage store")
    ap.add_argument("--extended", action="store_true",
                    help="extended tables instead of small (much larger)")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--polite-ua", dest="polite", action="store_true",
                    help="identify as roro-research rather than as a browser. "
                         "Better manners, but the OECD host 403s the zips for it.")
    args = ap.parse_args()

    cfg = load_urls()
    base, eds = cfg["base"], cfg["editions"]

    if args.all_editions or args.edition == "all":
        wanted = sorted(eds, reverse=True)
    else:
        if args.edition not in eds:
            sys.exit(f"unknown edition {args.edition}; have {sorted(eds)}")
        wanted = [args.edition]

    summary = {}
    for ed in wanted:
        ok, bad = fetch_edition(eds[ed], base, ed, extended=args.extended,
                                force=args.force, polite=args.polite)
        summary[ed] = (len(ok), bad)

    print()
    for ed in wanted:
        write_manifest(f"icio/{ed}")

    print("\nSummary")
    print("  edition   fetched   failed")
    total_failed = 0
    for ed in wanted:
        n_ok, bad = summary[ed]
        total_failed += len(bad)
        print(f"  {ed:<9} {n_ok:>7}   {len(bad):>6}"
              + (f"   {', '.join(bad[:3])}{' ...' if len(bad) > 3 else ''}" if bad else ""))

    print(f"\nCite: {cfg['citation']}")
    print(
        "\nLicence: the OECD ICIO pages carry only a copyright notice and the\n"
        "mandated citation above; no explicit redistribution terms were found.\n"
        "Read ReadMe_ICIO_small.xlsx before committing ANY derived table, and\n"
        "keep the raw zips out of git regardless - .gitignore already does."
    )
    if len(wanted) > 1:
        print(
            "\nVintage note: the earliest hosted edition is 2018, so formation\n"
            "dates before ~2018-12 have no vintage a researcher could have held.\n"
            "That arm is edition-lookahead and must be reported separately."
        )

    if total_failed:
        print(f"""
{total_failed} file(s) could not be fetched.

The OECD file host sits behind Cloudflare bot management, which fingerprints the
TLS and HTTP/2 handshake rather than the request headers. No Python client
passes it, and that is the publisher's decision to make - so the supported route
is the download page in a browser:

    {config.OECD_ICIO_LANDING}

Download ONE EDITION AT A TIME (four of the five block names repeat across the
2023 and 2025 editions), then file them with:

    python src\\fetch\\ingest_icio_manual.py --edition 2025

which validates each zip, hashes it, files it under data/raw/icio/<edition>/ and
writes the manifest - an identical provenance record to the automated path.""")
        sys.exit(1)


if __name__ == "__main__":
    main()
