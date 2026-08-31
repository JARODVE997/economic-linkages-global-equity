"""
Probe what this WRDS subscription can actually read.

Run this BEFORE any bulk extract. Three things go wrong otherwise, and all three
cost days rather than minutes:

  1. A library is not entitled. Compustat Segments in particular is a separate
     subscription from Compustat North America, and the L2 layer of this study
     depends on it. Better to learn that now than in phase 2.
  2. A table has been renamed. WRDS reorganises libraries between releases, so
     this script searches every library the account can see rather than assuming
     a schema.
  3. The extract is larger than expected. The global daily security file is the
     dominant cost of phase 0, so the probe measures one year and projects.

Nothing is downloaded. Most queries are bounded by LIMIT, answered from
catalogue statistics, or served by an index scan. Three are not: the issue
count, the single-year row count used for sizing, and the FX probe are
genuine aggregates and can take tens of seconds on the large tables.

Usage
-----
    python src/fetch/probe_wrds.py --user YOUR_WRDS_USERNAME

Outputs
-------
    results/probe_wrds.json   machine-readable. NOTHING READS IT - it is a record, not
                        an input, and this line claimed otherwise for weeks
    results/PROBE.md          the readable version
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
import time
import traceback
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
from fetch import download as dl  # noqa: E402


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def _timed(label, fn, *a, **kw):
    """Run fn, returning (value, seconds, error_string_or_None)."""
    t0 = time.time()
    try:
        return fn(*a, **kw), round(time.time() - t0, 2), None
    except Exception as exc:                                   # noqa: BLE001
        return None, round(time.time() - t0, 2), f"{type(exc).__name__}: {exc}"


def _future_flag(max_date):
    """A datadate after today is impossible and means junk rows in the file.

    Both security daily files carry them. Whatever the cause - placeholder rows,
    a vendor coding error, index or synthetic securities - a study window must be
    bounded explicitly rather than by max(datadate), or the panel silently gains
    observations that do not exist.
    """
    if not max_date:
        return None
    today = datetime.now().date().isoformat()
    return "IMPOSSIBLE - rows dated after today" if str(max_date)[:10] > today else "ok"


def _scalar(db, sql):
    df = db.raw_sql(sql)
    if df is None or df.empty:
        return None
    return df.iloc[0, 0]


def approx_rows(db, lib, table):
    """Row count, cheaply.

    First choice is pg_class.reltuples, which is instant and accurate to a few
    percent. On WRDS most of these relations are VIEWS over the underlying
    tables, and a view has no reltuples, so that returns nothing - defect
    DEF-004, which made every table report "size unknown" on the first real run.
    The wrds package's own get_row_count resolves the view and is the fallback.
    """
    sql = f"""
        SELECT c.reltuples::bigint AS n
        FROM pg_class c
        JOIN pg_namespace ns ON ns.oid = c.relnamespace
        WHERE ns.nspname = '{lib}' AND c.relname = '{table}' AND c.relkind = 'r'
    """
    try:
        n = _scalar(db, sql)
        if n is not None and int(n) > 0:
            return int(n)
    except Exception:                                          # noqa: BLE001
        pass
    try:
        n = db.get_row_count(lib, table)
        return int(n) if n is not None and int(n) >= 0 else None
    except Exception:                                          # noqa: BLE001
        return None


def date_extremes(db, lib, table, col="datadate"):
    """min/max via ORDER BY ... LIMIT 1 so the planner uses the index.

    A bare min()/max() over a hundred-million-row table can force a sequential
    scan; this form cannot.
    """
    out = {}
    for label, direction in (("min", "ASC"), ("max", "DESC")):
        try:
            v = _scalar(
                db,
                f"SELECT {col} FROM {lib}.{table} "
                f"WHERE {col} IS NOT NULL ORDER BY {col} {direction} LIMIT 1",
            )
            out[label] = str(v) if v is not None else None
        except Exception as exc:                               # noqa: BLE001
            out[label] = None
            out.setdefault("errors", []).append(f"{label}: {type(exc).__name__}")
    return out


# ---------------------------------------------------------------------------
# probe stages
# ---------------------------------------------------------------------------

def stage_libraries(db, report):
    print("[1/5] listing accessible libraries ...")
    libs, secs, err = _timed("list_libraries", db.list_libraries)
    report["stages"]["libraries"] = {"seconds": secs, "error": err}
    if err:
        print(f"      FAILED: {err}")
        return []
    libs = sorted(libs)
    wanted = [l for l in config.WRDS_CANDIDATE_LIBRARIES if l in libs]
    missing = [l for l in config.WRDS_CANDIDATE_LIBRARIES if l not in libs]
    # THE COUNT, NOT THE ROSTER. The full list of every library this account
    # can see is a SUBSCRIPTION FINGERPRINT: 287 names, published in a
    # repository with a real byline, identify the institution and much of what
    # it pays for. The probe's own purpose - "is what this study needs
    # present?" - is served by the candidate lists below plus a count. The
    # roster was how `contrib_global_factor` and `wrdsapps_link_supplychain`
    # were found, so it earned its keep once; keeping it published afterwards
    # was habit. REV-008.
    report["accessible_library_count"] = len(libs)
    report["candidate_libraries_present"] = wanted
    report["candidate_libraries_absent"] = missing
    print(f"      {len(libs)} libraries visible; {len(wanted)} of "
          f"{len(config.WRDS_CANDIDATE_LIBRARIES)} candidates present")
    return wanted


def stage_tables(db, libs, report):
    """Search the candidate libraries for every table pattern we care about."""
    print("[2/5] searching for tables ...")
    found = {k: [] for k in config.WRDS_TABLE_PATTERNS}
    listing = {}
    for lib in libs:
        tables, secs, err = _timed("list_tables", db.list_tables, library=lib)
        if err:
            listing[lib] = {"error": err}
            print(f"      {lib:<22} unreadable ({err.split(':')[0]})")
            continue
        listing[lib] = {"n_tables": len(tables), "seconds": secs}
        for key, pattern in config.WRDS_TABLE_PATTERNS.items():
            rx = re.compile(pattern)
            for t in tables:
                if rx.search(t):
                    found[key].append(f"{lib}.{t}")
        print(f"      {lib:<22} {len(tables):>5} tables")
    report["library_listing"] = listing
    report["found"] = found

    print("\n      target                 matches")
    print("      ---------------------- -------")
    for key in config.WRDS_TABLE_PATTERNS:
        hits = found[key]
        flag = "" if hits else "   <-- NOT FOUND"
        shown = ", ".join(hits[:3]) + (" ..." if len(hits) > 3 else "")
        print(f"      {key:<22} {shown or '-'}{flag}")
    return found


# The columns this project actually asks for by name. Recording the
# intersection answers the only question the probe needs to answer - does the
# table carry the fields the design depends on - without reproducing the
# vendor's dictionary. Keep this list in sync with the fetch scripts.
COLUMNS_OF_INTEREST = {
    # identity and linkage
    "gvkey", "iid", "cusip", "isin", "sedol", "tic", "conm", "permno", "permco",
    "lpermno", "lpermco", "linktype", "linkprim", "linkdt", "linkenddt",
    # classification and location
    "loc", "fic", "sic", "naics", "gsector", "ggroup", "gind", "gsubind",
    "naicsh", "sich", "incorp", "state", "county",
    # listing status and dates
    "datadate", "dldte", "ipodate", "costat", "secstat", "tpci", "epf",
    "exchg", "exchgcd", "excntry", "dlstcd", "dlstdt", "indfrom", "indthru",
    # prices, returns, currency
    "prccd", "prcod", "ajexdi", "trfd", "cshoc", "cshtrd", "curcdd", "curcd",
    "ret", "retx", "prc", "shrout", "exratd", "tocurd", "fromcurd",
    # segments
    "stype", "snms", "sid", "sales", "geotp", "srcdate", "soptp1",
    # index membership
    "gvkeyx", "from", "thru",
}


def _publishable(report):
    """Drop every private key before the report is written.

    A key beginning with `_` exists only for the duration of the run. Today
    that is `_columns`, the vendor data dictionary (see stage_describe). The
    rule is structural rather than a named exclusion so that the next
    convenient in-memory field does not have to be remembered separately.
    """
    if isinstance(report, dict):
        return {k: _publishable(v) for k, v in report.items()
                if not (isinstance(k, str) and k.startswith("_"))}
    if isinstance(report, list):
        return [_publishable(v) for v in report]
    return report


def stage_describe(db, found, report):
    """Columns and approximate size for the first match of each target."""
    print("\n[3/5] describing tables ...")
    desc = {}
    for key, hits in found.items():
        if not hits:
            continue
        lib, table = hits[0].split(".", 1)
        entry = {"library": lib, "table": table}
        d, secs, err = _timed("describe", db.describe_table, library=lib, table=table)
        entry["seconds"] = secs
        if err:
            entry["error"] = err
            print(f"      {hits[0]:<28} FAILED  {err.split(':')[0]}")
        else:
            cols = list(d["name"]) if hasattr(d, "columns") and "name" in d else []
            entry["n_columns"] = len(cols)
            # The column list is needed DURING the run - later probes branch on
            # whether `stype`, `snms`, `exchg` exist - but it must not be
            # written out. `comp.funda` alone is 949 column names: that is S&P
            # Global's data dictionary, and republishing it in a public repo is
            # redistributing licensed vendor reference material, which is the
            # one thing .gitignore's first line says this repo never does. The
            # underscore prefix is stripped before the JSON is written; what
            # survives is the count, a digest so two runs can be compared, and
            # the handful of columns THIS project asked for by name.
            entry["_columns"] = cols
            entry["columns_sha256"] = hashlib.sha256(
                "\n".join(cols).encode()).hexdigest()[:16]
            entry["columns_of_interest"] = sorted(set(cols) & COLUMNS_OF_INTEREST)
            entry["approx_rows"] = approx_rows(db, lib, table)
            n = entry["approx_rows"]
            print(f"      {hits[0]:<28} {len(cols):>4} cols  "
                  f"{('~' + format(n, ',')) if n else 'size unknown':>16} rows")
        desc[key] = entry
    report["describe"] = desc
    return desc


def stage_content(db, desc, report):
    """Cheap, bounded content probes on the tables that drive the design."""
    print("\n[4/5] content probes ...")
    content = {}

    def probe(key, label, sql, note=None):
        if key not in desc or "error" in desc[key]:
            return
        t0 = time.time()
        try:
            df = db.raw_sql(sql)
            val = None if df is None or df.empty else df.to_dict("records")
            content.setdefault(key, {})[label] = {
                "value": val, "seconds": round(time.time() - t0, 2), "note": note,
            }
            print(f"      {key}.{label}: {val}")
        except Exception as exc:                               # noqa: BLE001
            content.setdefault(key, {})[label] = {
                "error": f"{type(exc).__name__}: {exc}",
                "seconds": round(time.time() - t0, 2),
            }
            print(f"      {key}.{label}: FAILED {type(exc).__name__}")

    # --- global security master: how many markets, how many issues -----------
    if "security_master_glb" in desc and "error" not in desc["security_master_glb"]:
        lib = desc["security_master_glb"]["library"]
        cols = set(desc["security_master_glb"].get("_columns", []))
        # column names differ across releases; use whichever exists
        excol = "exchg" if "exchg" in cols else ("exchgcd" if "exchgcd" in cols else None)
        if excol:
            probe("security_master_glb", "n_exchanges",
                  f"SELECT COUNT(DISTINCT {excol}) AS n_exchanges FROM {lib}.g_security")
        probe("security_master_glb", "n_issues",
              f"SELECT COUNT(*) AS n_issues FROM {lib}.g_security")

    # --- global daily: date range and one year of rows, to size the extract --
    if "security_daily_glb" in desc and "error" not in desc["security_daily_glb"]:
        lib = desc["security_daily_glb"]["library"]
        rng = date_extremes(db, lib, "g_secd")
        rng["future_rows_flag"] = _future_flag(rng.get("max"))
        content.setdefault("security_daily_glb", {})["date_range"] = rng
        print(f"      security_daily_glb.date_range: {rng}")
        probe("security_daily_glb", "rows_2015",
              f"SELECT COUNT(*) AS n FROM {lib}.g_secd "
              f"WHERE datadate >= '2015-01-01' AND datadate <= '2015-12-31'",
              note="one calendar year, used to project the full extract size")

    # --- North America daily, for the US arm --------------------------------
    if "security_daily_na" in desc and "error" not in desc["security_daily_na"]:
        lib = desc["security_daily_na"]["library"]
        rng = date_extremes(db, lib, "secd")
        rng["future_rows_flag"] = _future_flag(rng.get("max"))
        content.setdefault("security_daily_na", {})["date_range"] = rng
        print(f"      security_daily_na.date_range: {rng}")

    # --- segments: the layer most likely to be missing ----------------------
    seg = desc.get("segments_merged")
    if seg and "error" not in seg:
        lib, table = seg["library"], seg["table"]
        cols = set(seg.get("_columns", []))
        if "stype" in cols:
            probe("segments_merged", "rows_by_stype",
                  f"SELECT stype, COUNT(*) AS n FROM {lib}.{table} "
                  f"GROUP BY stype ORDER BY n DESC LIMIT 10",
                  note="GEOSEG is the geographic segment rows the L2 layer needs")
        if "snms" in cols:
            probe("segments_merged", "top_region_labels",
                  f"SELECT snms, COUNT(*) AS n FROM {lib}.{table} "
                  + ("WHERE stype = 'GEOSEG' " if "stype" in cols else "")
                  + "GROUP BY snms ORDER BY n DESC LIMIT 25",
                  note="free-text region labels; this is the crosswalk problem")
        for c in ("datadate", "srcdate", "geotp", "sales", "gvkey"):
            if c not in cols:
                content.setdefault("segments_merged", {}).setdefault(
                    "missing_expected_columns", []).append(c)

    # --- FX, needed to put every market in one currency ---------------------
    if "fx_daily" in desc and "error" not in desc["fx_daily"]:
        lib, table = desc["fx_daily"]["library"], desc["fx_daily"]["table"]
        # This counts ROWS, not currencies. It was labelled n_currencies and
        # published a table row count under that name in PROBE.md - a confident
        # label on a number that means something else. Same family as DEF-010.
        probe("fx_daily", "n_rows",
              f"SELECT COUNT(*) AS n_rows FROM {lib}.{table}")

    report["content"] = content
    return content


def stage_verdict(desc, report):
    print("\n[5/5] verdict ...")
    missing_required = [
        k for k in config.WRDS_REQUIRED
        if k not in desc or "error" in desc.get(k, {})
    ]
    report["missing_required"] = missing_required

    # Project the global daily extract from the measured 2015 row count.
    est = None
    try:
        rows_2015 = report["content"]["security_daily_glb"]["rows_2015"]["value"][0]["n"]
        years = (int(config.STUDY_END[:4]) - int(config.RETURN_START[:4]) + 1)
        total = int(rows_2015) * years
        est = {
            "rows_2015": int(rows_2015),
            "years": years,
            "projected_rows": total,
            "projection_is_an_upper_bound": True,
            # ~12 columns of mostly numerics; gzip on this data runs about 8:1
            "projected_gzip_gb": round(total * 90 / 8 / 1e9, 2),
        }
        print(f"      global daily extract: <= ~{total:,} rows across {years} "
              f"years, roughly {est['projected_gzip_gb']} GB gzipped")
        print("      (an UPPER BOUND: this scales a 2015 row count across all "
              "years, and the early-1990s global universe is far thinner)")
    except Exception:                                          # noqa: BLE001
        print("      global daily extract: could not be projected")
    report["extract_estimate"] = est

    if missing_required:
        print(f"      BLOCKED - required tables unreachable: {missing_required}")
    else:
        print("      all required tables reachable")

    seg_ok = "segments_merged" in desc and "error" not in desc.get("segments_merged", {})
    if seg_ok:
        print("      segments (L2 layer): available")
    else:
        print("      segments (L2 layer): NOT AVAILABLE - the US revenue-exposure")
        print("                           arm cannot be built from this subscription")
    report["segments_available"] = seg_ok

    # --- point-in-time classification ---------------------------------------
    # Reported as its own verdict rather than buried in the target table,
    # because its absence is the single fact that decides whether the firm side
    # of this study can be point-in-time at all. The first probe did not search
    # for these, so the exposure was invisible for weeks - see the README's
    # "What is NOT point-in-time" section.
    pit = {}
    for k in config.WRDS_WANTED_FOR_PIT:
        e = desc.get(k)
        pit[k] = {
            "found": bool(e) and "error" not in e,
            "table": f"{e['library']}.{e['table']}" if e and "library" in e else None,
            "approx_rows": (e or {}).get("approx_rows"),
            # the columns that decide whether a table is genuinely DATED
            "dating_columns": sorted(
                set(e.get("_columns", []))
                & {"indfrom", "indthru", "changedate", "datadate", "namedt",
                   "nameendt", "year1", "year2", "linkdt", "linkenddt"}
            ) if e else [],
        }
    have = [k for k, v in pit.items() if v["found"]]
    dated = [k for k, v in pit.items() if v["found"] and v["dating_columns"]]
    report["pit_classification"] = pit
    report["pit_available"] = bool(dated)
    if dated:
        print(f"      point-in-time classification: AVAILABLE via "
              f"{', '.join(pit[k]['table'] for k in dated)}")
        for k in dated:
            print(f"        {pit[k]['table']:<28} dated by "
                  f"{', '.join(pit[k]['dating_columns'])}")
    elif have:
        print(f"      point-in-time classification: tables found "
              f"({', '.join(have)}) but NONE carries a dating column - they are "
              f"header tables too, and the firm side stays as-of-today")
    else:
        print("      point-in-time classification: NOT AVAILABLE. No dated")
        print("                           classification table is reachable, so")
        print("                           `fic`, `loc`, `naics` and `gsector` are")
        print("                           today's values applied to a 30-year")
        print("                           panel, and the no-lookahead test cannot")
        print("                           see it. This is a finding, not a gap -")
        print("                           record it and keep the disclosure.")


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------

def write_markdown(report, path):
    L = []
    L.append("# WRDS probe\n")
    L.append(f"Run {report['run_at']} · "
             f"wrds {report.get('wrds_version', '?')}\n")

    L.append("\n## Verdict\n")
    if report.get("missing_required"):
        L.append(f"**BLOCKED.** Required targets unreachable: "
                 f"`{'`, `'.join(report['missing_required'])}`.\n")
    else:
        L.append("Every required target is reachable.\n")
    L.append(f"\nSegments / L2 revenue-exposure layer: "
             f"**{'available' if report.get('segments_available') else 'NOT available'}**.\n")

    pit = report.get("pit_classification") or {}
    dated = [k for k, v in pit.items() if v.get("found") and v.get("dating_columns")]
    L.append(f"\nPoint-in-time firm classification: "
             f"**{'available' if dated else 'NOT available'}**"
             + (f" via `{'`, `'.join(pit[k]['table'] for k in dated)}`" if dated
                else " - `fic`, `loc`, `naics` and `gsector` are header fields "
                     "with no `indfrom`/`indthru`, so they carry today's answer "
                     "back across the whole panel")
             + ".\n")
    if pit:
        L.append("\n| target | found | table | dated by |\n|---|---|---|---|")
        for k, v in pit.items():
            L.append(f"| {k} | {'yes' if v['found'] else 'no'} | "
                     f"`{v['table'] or '-'}` | "
                     f"{', '.join(v['dating_columns']) or '-'} |")
        L.append("")
    est = report.get("extract_estimate")
    if est:
        L.append(f"\nProjected global daily extract: **~{est['projected_rows']:,} rows**, "
                 f"about **{est['projected_gzip_gb']} GB** gzipped, "
                 f"from {est['rows_2015']:,} rows measured in 2015 across "
                 f"{est['years']} years.\n")

    L.append("\n## Targets\n")
    L.append("| Target | Resolved to | Columns | Approx rows | Status |")
    L.append("|---|---|---|---|---|")
    for key in config.WRDS_TABLE_PATTERNS:
        d = report.get("describe", {}).get(key)
        if not d:
            L.append(f"| `{key}` | — | — | — | **not found** |")
            continue
        n = d.get("approx_rows")
        status = "error" if "error" in d else "ok"
        L.append(f"| `{key}` | `{d['library']}.{d['table']}` | "
                 f"{d.get('n_columns', '—')} | {format(n, ',') if n else '—'} | {status} |")

    content = report.get("content", {})
    if content:
        L.append("\n## Content probes\n")
        for key, probes in content.items():
            L.append(f"\n### `{key}`\n")
            for label, body in probes.items():
                if isinstance(body, dict) and "error" in body:
                    L.append(f"- **{label}** — failed: `{body['error']}`")
                elif isinstance(body, dict) and "value" in body:
                    L.append(f"- **{label}** — `{body['value']}`"
                             + (f"  \n  _{body['note']}_" if body.get("note") else ""))
                else:
                    L.append(f"- **{label}** — `{body}`")

    L.append("\n## Libraries visible to this account\n")
    L.append(f"{report.get('accessible_library_count', 0)} libraries are "
             f"visible. The roster itself is deliberately not published - it "
             f"is a subscription fingerprint. The candidate libraries this "
             f"study looked for are listed above.\n")

    config.write_text("\n".join(L), path)


# ---------------------------------------------------------------------------

def resolve_user(supplied):
    """Username only. The password is never handled here.

    On first connection the wrds package prompts for it once and offers to write
    a .pgpass file, which PostgreSQL reads directly; nothing secret touches this
    repository. Resolution order mirrors run_phase0.ps1.
    """
    if supplied:
        return supplied.strip()
    env = os.environ.get("WRDS_USER", "").strip()
    if env:
        print("username from $WRDS_USER")
        return env
    path = os.path.join(config.HERE, "wrds_user.txt")
    if os.path.exists(path):
        u = open(path, encoding="utf-8").read().strip()
        if u:
            print("username from wrds_user.txt")
            return u
    return input("WRDS username (not your password): ").strip()


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False,
                                 description="Probe WRDS entitlements and table shapes.")
    ap.add_argument("--user", default="",
                    help="WRDS username. Falls back to $WRDS_USER, then "
                         "wrds_user.txt, then a prompt. Never pass a password.")
    args = ap.parse_args()
    args.user = resolve_user(args.user)
    if not args.user:
        sys.exit("no WRDS username given")

    # NOTHING DERIVED FROM THE USERNAME IS RECORDED. The previous version wrote
    # a truncated SHA-256 and called it a fingerprint. An independent reviewer
    # recovered the username from it in 7.7 seconds of single-core Python. A
    # WRDS username is six characters over a known alphabet, unsalted, and the
    # repo
    # itself documents exactly what was hashed. A truncated digest of a
    # low-entropy secret is not a fingerprint, it is the secret with extra
    # steps - and REV-003's lesson was supposed to be that scrubbing the
    # artefact while the generator keeps writing the value fixes nothing.
    # There is no legitimate consumer: no script reads it. So it is gone, not
    # salted. See DEF-022.
    wrds = dl.wrds_module()
    report = {
        "run_at": datetime.now().isoformat(timespec="seconds"),
        "python": sys.version.split()[0],
        "wrds_version": getattr(wrds, "__version__", "?"),
        "stages": {},
    }

    print(f"connecting to WRDS as {args.user} ...")
    print("(first run will prompt for your password and offer to create a .pgpass "
          "file so later runs are non-interactive - say yes)")
    try:
        db = wrds.Connection(wrds_username=args.user)
    except Exception as exc:                                   # noqa: BLE001
        traceback.print_exc()
        sys.exit(f"\nconnection failed: {exc}")

    try:
        libs = stage_libraries(db, report)
        if not libs:
            sys.exit("no candidate libraries visible - stopping")
        found = stage_tables(db, libs, report)
        desc = stage_describe(db, found, report)
        stage_content(db, desc, report)
        stage_verdict(desc, report)
    finally:
        try:
            db.close()
        except Exception:                                      # noqa: BLE001
            pass

    js = os.path.join(config.RESULTS_DIR, "probe_wrds.json")
    md = os.path.join(config.RESULTS_DIR, "PROBE.md")
    # Atomic. Both of these are committed artefacts and both were truncating
    # writes; the conversion pass matched one call shape and neither of these
    # is it. See config.write_json. REV-012.
    config.write_json(_publishable(report), js, indent=2, default=str)
    write_markdown(report, md)
    print(f"\nwrote {js}")
    print(f"wrote {md}")

    # THE VERDICT HAS TO REACH THE EXIT CODE. `config.WRDS_REQUIRED` is
    # documented as the list "the probe fails loudly if any of these is
    # unreachable" - and the probe printed "BLOCKED - required tables
    # unreachable", wrote it into both artefacts, and returned 0. The only
    # thing that inspects this probe is `run_phase0.ps1` step [3], whose only
    # test IS the exit code, so a subscription missing the tables the whole
    # study is built on produced "=== done ===". Loud to a human reading the
    # console is not the same as reported: DEF-093's own finding about this
    # very driver, one file upstream of it. Both artefacts are written first,
    # because the record of what was unreachable is the useful output of a
    # blocked probe. REV-012.
    if report.get("missing_required"):
        sys.exit(f"BLOCKED: {len(report['missing_required'])} required "
                 f"table(s) unreachable on this subscription: "
                 f"{', '.join(report['missing_required'])}. "
                 f"results/PROBE.md and results/probe_wrds.json record the "
                 f"full picture; the exit code now records the verdict.")


if __name__ == "__main__":
    main()
