"""
Ingest ICIO zips downloaded by hand, when the host refuses a Python client.

Downloading from the landing page in a browser is not a workaround - it is the
route the OECD publishes. This script makes the manual path leave exactly the
same trace as the automated one, so nothing downstream can tell the difference
and the provenance record stays complete: every file is hashed, filed under the
correct edition, and written into the manifest.

WHAT IS AND IS NOT CHECKED, because the sentence above used to say "every file
is validated as a real zip" and that is true of the zips only. Byte counts are
compared against a recorded Content-Length where one exists - the five SML zips
of the 2021, 2023 and 2025 editions - and every `.zip` is opened and its members
CRC-tested. The readmes, the annex, the `_EXT` blocks and the whole 2018 edition
have no recorded size and are filed on name and structure alone. The script says
so per file; do not read a clean run as a verified one for those.

Usage
-----
    python src/fetch/ingest_icio_manual.py                       # from Downloads
    python src/fetch/ingest_icio_manual.py --from "D:\\somewhere"
    python src/fetch/ingest_icio_manual.py --move                # move, not copy

Edition is inferred from the file name against icio_urls.json, so
`ICIO2021_2005-2009.zip` files itself under 2021 and `2016-2022_SML.zip` under
2025. A name that appears in more than one edition - the SML and EXT blocks
repeat across 2023 and 2025 - cannot be inferred and must be placed with
--edition, or dropped straight into the right folder by hand.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import zipfile
from datetime import datetime

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))
# ITS OWN DIRECTORY TOO. Run as a script, Python puts src/fetch on the path
# for free and `from download import ...` resolves; imported as
# `fetch.ingest_icio_manual` it does not, and the module raised
# ModuleNotFoundError on import. A module that can only be imported as
# __main__ cannot be tested, which is how the DEF-079 branch went untested.
sys.path.insert(0, _HERE)
import config          # noqa: E402
from download import _sha256, write_manifest   # noqa: E402


def build_index(cfg):
    """filename -> [editions that publish it]"""
    idx = {}
    for ed, spec in cfg["editions"].items():
        for key in ("small", "extended", "robjects"):
            for name in spec.get(key, []):
                idx.setdefault(name, []).append(ed)
        for key in ("readme_small", "readme_extended", "annex"):
            if spec.get(key):
                idx.setdefault(spec[key], []).append(ed)
    return idx


def _write_meta(dst, cfg, ed, canon, digest):
    """The provenance sidecar for one filed file.

    One implementation, called from both the copy path and the
    already-present path, because those two disagreeing is DEF-079 and a
    sidecar written by only one of them is invisible everywhere downstream.
    """
    meta = {
        # The URL the file came from, recorded even though a human fetched
        # it - provenance does not care which process made the request.
        "url": f"{cfg['base']}{ed}/{canon}",
        "fetched_at": datetime.now().isoformat(timespec="seconds"),
        "bytes": os.path.getsize(dst),
        "sha256": digest,
        "seconds": None,
        "http_headers": {},
        "acquired": "manual browser download",
    }
    with open(dst + ".meta.json", "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=2)
    return meta


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--from", dest="src",
                    default=os.path.join(os.path.expanduser("~"), "Downloads"))
    ap.add_argument("--edition", default=None,
                    help="force an edition for ambiguous file names")
    ap.add_argument("--move", action="store_true",
                    help="move instead of copy. Only ever applied to files "
                         "under the folder given by --from.")
    ap.add_argument("--recursive", action="store_true",
                    help="search subfolders too. Off by default: the operation "
                         "is 'ingest the file I downloaded', and a recursive "
                         "walk of two trees is a wider blast radius than that.")
    args = ap.parse_args()

    if not os.path.isdir(args.src):
        print(f"[note] --from {args.src} does not exist - searching the "
              "repository roots only")
    cfg = json.load(open(config.ICIO_URL_FILE, encoding="utf-8"))
    idx = build_index(cfg)

    # A hand-downloaded file lands wherever the browser put it, or wherever it
    # was dragged afterwards. Scanning only ~/Downloads once reported "nothing
    # found" while the file sat in the repository root - DEF-005. Search the
    # given folder, the repository root, and the raw ICIO tree.
    roots = [os.path.abspath(args.src)] if os.path.isdir(args.src) else []
    for extra in (config.HERE, os.path.join(config.RAW_DIR, "icio")):
        if os.path.isdir(extra) and os.path.abspath(extra) not in roots:
            roots.append(os.path.abspath(extra))

    filed_root = os.path.abspath(os.path.join(config.RAW_DIR, "icio"))

    candidates, seen = [], set()
    for root in roots:
        print(f"scanning {root}")
        for dirpath, dirs, files in os.walk(root):
            dirs[:] = ([] if not args.recursive else
                       [d for d in dirs if d not in
                        ("_to_delete", ".git", ".venv", "__pycache__", "data")])
            # Anything under data/raw/icio/<edition>/ is ALREADY FILED. Its
            # edition is its parent directory and nothing here may move it.
            # Without this rule, --edition 2025 walked the raw tree and copied
            # the 2023 readmes over the 2025 ones - DEF-006. Widening a search
            # without narrowing what it may write to is how a read turns into a
            # corruption.
            if os.path.abspath(dirpath).startswith(filed_root):
                continue
            for fn in files:
                full = os.path.join(dirpath, fn)
                if full not in seen:
                    seen.add(full)
                    candidates.append((fn, full))
    print()

    touched, skipped = set(), []

    for fn, src in sorted(candidates):
        # Chrome renames a repeat download to "name (1).zip". Four of the five
        # SML block names are identical between the 2023 and 2025 editions, so
        # this happens the moment a second edition is downloaded.
        canon = re.sub(r" \((\d+)\)(\.[A-Za-z0-9]+)$", r"\2", fn)
        if canon not in idx:
            continue
        if canon != fn:
            print(f"  [name] {fn} -> {canon}")
        editions = idx[canon]
        if len(editions) == 1:
            # Unambiguous. --edition does not get to contradict the index.
            ed = editions[0]
            if args.edition and args.edition != ed:
                print(f"  [note] {canon} is published only by {ed}; "
                      f"ignoring --edition {args.edition}")
        elif args.edition and args.edition in editions:
            ed = args.edition
        elif args.edition:
            skipped.append((fn, f"--edition {args.edition} does not publish this "
                                f"file; it is published by {', '.join(editions)}"))
            print(f"  [amb ] {fn}: not published by {args.edition}")
            continue
        else:
            skipped.append((fn, f"ambiguous - published by {', '.join(editions)}; "
                                "re-run with --edition"))
            print(f"  [amb ] {fn}  ({', '.join(editions)})")
            continue

        # Size before structure. A truncated download is the failure that
        # actually happens, and "512 bytes, expected 110,135,258" names it
        # exactly, where "not a valid zip" would blame the wrong thing.
        expected = (cfg["editions"].get(ed, {}).get("expected_bytes") or {}).get(canon)
        actual = os.path.getsize(src)
        if expected and actual != expected:
            pct = 100.0 * actual / expected if expected else 0.0
            why = (f"{actual:,} bytes, expected {expected:,} "
                   f"({pct:.3f}% - download did not complete)")
            skipped.append((fn, why))
            print(f"  [SIZE] {fn}: {why}")
            continue
        if expected is None and canon.endswith(".zip"):
            print(f"  [note] {canon}: no expected size recorded, size not checked")

        if canon.endswith(".zip"):
            try:
                with zipfile.ZipFile(src) as z:
                    bad = z.testzip()
                if bad:
                    skipped.append((fn, f"corrupt member {bad}"))
                    print(f"  [BAD ] {fn}: corrupt member {bad}")
                    continue
            except zipfile.BadZipFile:
                skipped.append((fn, "not a valid zip - probably an HTML error page"))
                print(f"  [BAD ] {fn}: not a valid zip")
                continue

        outdir = os.path.join(config.RAW_DIR, "icio", ed)
        os.makedirs(outdir, exist_ok=True)
        dst = os.path.join(outdir, canon)

        if os.path.exists(dst):
            if _sha256(dst) == _sha256(src):
                # THE SIDECAR, NOT JUST THE BYTES. `write_manifest` builds the
                # manifest FROM the .meta.json sidecars, so a file that is on
                # disk without one is filed with no provenance at all - and
                # this branch used to `continue` before writing it. The
                # documented escape hatch for an ambiguous name is "dropped
                # straight into the right folder by hand", which lands in
                # exactly this branch: the file was filed, the manifest was
                # rewritten without it, and the run printed a success line and
                # a file count that looked right. Nothing downstream could see
                # it either - check [3] walked the manifest and asked the disk,
                # never the disk and asked the manifest. DEF-079.
                if os.path.exists(dst + ".meta.json"):
                    print(f"  [skip] {fn} -> {ed}  (already present, hash "
                          f"matches)")
                else:
                    _write_meta(dst, cfg, ed, canon, _sha256(dst))
                    print(f"  [prov] {fn} -> {ed}  (already present; sidecar "
                          f"was MISSING and has been written)")
                touched.add(ed)
                continue
            # DEF-006 said "a filed file is immutable". That was enforced only
            # on the source side; this is the destination side, and it is the
            # path that actually did the damage. A DIFFERENT file with the same
            # name is never an update - it is a collision between editions.
            skipped.append((fn, f"a different file is already filed as "
                                f"icio/{ed}/{canon}; refusing to overwrite"))
            print(f"  [KEEP] {fn}: icio/{ed}/{canon} exists with different "
                  "content - not overwritten")
            continue

        # --move only where the user pointed us, never in the roots we added.
        may_move = args.move and os.path.abspath(src).startswith(
            os.path.abspath(args.src) + os.sep)
        if args.move and not may_move:
            print(f"  [copy] {canon}: outside --from, copied rather than moved")
        (shutil.move if may_move else shutil.copy2)(src, dst)
        digest = _sha256(dst)
        meta = _write_meta(dst, cfg, ed, canon, digest)
        print(f"  [ok  ] {canon} -> icio/{ed}  ({meta['bytes']:,} bytes, "
              f"sha256 {digest[:16]}...)")
        touched.add(ed)

    print()
    for ed in sorted(touched, reverse=True):
        write_manifest(f"icio/{ed}")

    if not touched and not skipped:
        # NOTHING FOUND IS NOT NOTHING TO DO. This is the manual route, run
        # only because the automated one was blocked; reaching it with no
        # candidate file means the download the operator was sent to do did
        # not happen, or landed somewhere this script does not look.
        sys.exit("no file matching an ICIO name was found in any of the "
                 "folders above.\nDownload from the landing page, then "
                 f"re-run:\n  {config.OECD_ICIO_LANDING}")
    if skipped:
        print("\nNot ingested:")
        for fn, why in skipped:
            print(f"  {fn}: {why}")
        # EXIT NON-ZERO. `fetch_icio.py` routes an operator here after a
        # Cloudflare block and calls this "an identical provenance record to
        # the automated path" - and `fetch_icio.py` exits 1 on failure while
        # this printed truncated downloads, corrupt archives, ambiguous names
        # and refused collisions and returned 0. Every entry in this list is a
        # file that is NOT in `data/raw/icio` and NOT in the manifest, so a
        # green exit here is the same defect DEF-093 fixed in run_phase0.ps1:
        # visible to a human reading the console is not the same as reported.
        # The 2018 edition has no `expected_bytes` in `icio_urls.json`, so its
        # zips are filed on name and structure alone - which makes the exit
        # code the only signal for that edition. REV-012.
        sys.exit(f"{len(skipped)} file(s) were NOT ingested - see the list "
                 f"above. Nothing partial has been filed.")


if __name__ == "__main__":
    main()
