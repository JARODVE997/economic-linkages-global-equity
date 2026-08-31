"""
Extract the firm universe from WRDS: identity, country, industry. Nothing else.

This is deliberately small - one row per security, no prices, no fundamentals -
because its only job is to let `cell_map.py` be audited against reality instead
of against worked examples. The questions it answers:

  * how many firms have a country ICIO does not model, and which markets are they
  * how many are registered in an incorporation haven, and can the override find
    them a real country
  * how many carry an industry code that resolves to an ICIO industry, by route
  * how many of the 4,050-cell ICIO matrix (4,000 once ROW is excluded) are actually occupied by listed firms

Column availability differs between Compustat North America and Global and
between releases, so the script asks `describe_table` what exists and selects the
intersection rather than assuming a schema. A missing optional column is
reported, not fatal.

Usage
-----
    python src/fetch/fetch_universe.py                 # both, using wrds_user.txt
    python src/fetch/fetch_universe.py --user YOUR_WRDS_USERNAME
    python src/fetch/fetch_universe.py --arm global
"""

from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402
from fetch import download as dl              # noqa: E402


RAW = os.path.join(config.RAW_DIR, "wrds")

# Wanted columns. Anything absent is dropped with a note rather than failing.
SECURITY_COLS = ["gvkey", "iid", "exchg", "excntry", "isin", "sedol", "tpci",
                 "dsci", "secstat", "ibtic", "epf"]
COMPANY_COLS = ["gvkey", "conm", "loc", "fic", "sic", "naics", "gsector",
                "ggroup", "gind", "gsubind", "incorp", "state", "city",
                "ipodate", "dldte", "costat", "busdesc"]

ARMS = {
    "global": {"security": "g_security", "company": "g_company"},
    "na":     {"security": "security",   "company": "company"},
}


def resolve_user(supplied):
    if supplied:
        return supplied.strip()
    env = os.environ.get("WRDS_USER", "").strip()
    if env:
        return env
    path = os.path.join(config.HERE, "wrds_user.txt")
    if os.path.exists(path):
        u = open(path, encoding="utf-8").read().strip()
        if u:
            return u
    return input("WRDS username (not your password): ").strip()


def available(db, lib, table, wanted):
    d = db.describe_table(library=lib, table=table)
    have = set(d["name"]) if hasattr(d, "columns") and "name" in d else set()
    keep = [c for c in wanted if c in have]
    missing = [c for c in wanted if c not in have]
    if missing:
        print(f"    {lib}.{table}: not present, skipped -> {missing}")
    return keep


def pull(db, lib, arm, spec):
    sec_t, com_t = spec["security"], spec["company"]
    print(f"  {arm}: {lib}.{sec_t} + {lib}.{com_t}")
    sec_cols = available(db, lib, sec_t, SECURITY_COLS)
    com_cols = available(db, lib, com_t, COMPANY_COLS)

    sec = db.raw_sql(f"SELECT {', '.join(sec_cols)} FROM {lib}.{sec_t}")
    com = db.raw_sql(f"SELECT {', '.join(com_cols)} FROM {lib}.{com_t}")
    print(f"    securities {len(sec):,}   companies {len(com):,}")

    df = sec.merge(com, on="gvkey", how="left", suffixes=("", "_co"))
    df["arm"] = arm
    return df


IDENT_RX = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _ident(name, what):
    """A schema or table name reaches SQL as an identifier, not as a value.

    `--library` and `--table` are free strings interpolated straight into an
    f-string query, with no `choices` and no quoting. The realistic impact is
    small - the values come from the operator's own shell against a read-only
    WRDS account - but "the caller is trusted" is the argument every
    interpolation defect is made of, and this is the only unparameterised
    interpolation of user-controlled text left in `src/fetch/`. Identifiers
    cannot be bound as parameters, so they are validated instead. DEF-093.
    """
    if not IDENT_RX.match(name or ""):
        sys.exit(f"{what} must be a plain SQL identifier (letters, digits and "
                 f"underscores, not starting with a digit); got {name!r}")
    return name


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--user", default="")
    ap.add_argument("--arm", choices=["global", "na", "both"], default="both")
    ap.add_argument("--force", action="store_true",
                    help="replace an extract that is already filed. Without "
                         "this the script refuses, because the recorded hash "
                         "is the only record of what was there.")
    ap.add_argument("--library", default="comp",
                    help="library holding both tables; the probe found every "
                         "target in 'comp' as well as in the split libraries")
    args = ap.parse_args()
    _ident(args.library, "--library")

    user = resolve_user(args.user)
    if not user:
        sys.exit("no WRDS username")

    os.makedirs(RAW, exist_ok=True)
    print(f"connecting to WRDS as {user} ...")
    db = dl.wrds_module().Connection(wrds_username=user)

    frames = []
    try:
        arms = ARMS if args.arm == "both" else {args.arm: ARMS[args.arm]}
        for arm, spec in arms.items():
            frames.append(pull(db, args.library, arm, spec))
    finally:
        try:
            db.close()
        except Exception:                                      # noqa: BLE001
            pass

    import pandas as pd
    df = pd.concat(frames, ignore_index=True, sort=False)
    out = os.path.join(RAW, "universe.csv.gz")
    dl.refuse_overwrite(out, args.force)
    df.to_csv(out, index=False, compression="gzip")

    dl.write_wrds_sidecar(out, f"{args.library}.security+company",
                          rows=len(df), columns=list(df.columns),
                          extra={"arms": list(arms)})
    dl.write_manifest("wrds")

    print(f"\nwrote {os.path.relpath(out, config.HERE)}  ({len(df):,} rows)")
    print("No credential, no username and no vendor bytes reach the repository: "
          "this file is under data/, which is git-ignored.")
    print("\nNext:  python src/linkage/audit_universe.py")


if __name__ == "__main__":
    main()
