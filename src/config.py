"""
Paths, constants and the data inventory.

Nothing in this module touches the network or reads a data file. It is imported
by everything else, so it must stay cheap and side-effect free apart from
creating the output directories.

Path contract
-------------
`HERE` resolves to the repository root whether a script is run from the root,
from ``src/`` or from ``src/fetch/``. Every path below is derived from it, so no
script may ever write beside itself.
"""

from __future__ import annotations

import json
import os
import stat
import tempfile

# --- path anchor ------------------------------------------------------------

_this = os.path.dirname(os.path.abspath(__file__))          # .../src
HERE = os.path.dirname(_this) if os.path.basename(_this).lower() == "src" else _this

SRC_DIR = os.path.join(HERE, "src")
DATA_DIR = os.path.join(HERE, "data")
RAW_DIR = os.path.join(DATA_DIR, "raw")
RESULTS_DIR = os.path.join(HERE, "results")
LOG_DIR = os.path.join(HERE, "logs")

for _d in (DATA_DIR, RAW_DIR, RESULTS_DIR, LOG_DIR):
    os.makedirs(_d, exist_ok=True)

# --- study window -----------------------------------------------------------

# ICIO reference years run 1995-2022 in the 2025 edition, so the linkage layer
# cannot start earlier than 1995. Returns are collected from 1993, which gives
# THIRTY-SIX months of history before STUDY_START rather than the twelve this
# comment used to claim - the extra two years are headroom for momentum and
# volatility windows longer than a year, and for the delisting and currency
# joins to be checked against a period the study does not use. Stating "twelve"
# made the constant look derived from a requirement it does not follow from.
RETURN_START = "1993-01-01"
STUDY_START = "1996-01-01"
STUDY_END = "2024-12-31"

# --- WRDS inventory ---------------------------------------------------------
#
# The probe does NOT assume these library/table names exist. WRDS renames and
# reorganises libraries, and entitlements differ per subscription. These are
# candidates: the probe searches every library the account can actually see and
# reports what it finds. Treat this dict as a shopping list, not a schema.

WRDS_CANDIDATE_LIBRARIES = [
    # Compustat North America
    "comp", "comp_na_daily_all", "compa", "compd",
    # Compustat Global
    "comp_global", "comp_global_daily", "compg", "compgd",
    # Compustat Segments  <-- the layer most likely to be missing from a
    #                         subscription; see PROPOSAL.md section 5
    "compseg", "comp_segments", "compsegd", "comp_segments_hist_daily",
    # CRSP
    "crsp", "crsp_a_stock", "crspa", "crspq",
    # CRSP/Compustat Merged
    "crsp_a_ccm", "crspm",
    # Fama-French
    "ff", "ff_all",
]

# Regexes for the tables that matter, searched across every accessible library.
WRDS_TABLE_PATTERNS = {
    "security_daily_na":   r"^secd$",
    "security_daily_glb":  r"^g_secd$",
    "security_master_na":  r"^security$",
    "security_master_glb": r"^g_security$",
    "company_na":          r"^company$",
    "company_glb":         r"^g_company$",
    "fundamentals_a_na":   r"^funda$",
    "fundamentals_a_glb":  r"^g_funda$",
    "fundamentals_q_na":   r"^fundq$",
    "fundamentals_q_glb":  r"^g_fundq$",
    "fx_daily":            r"^g_exrt_dly$|^exrt_dly$",
    "index_constituents":  r"^g_idxcst_his$|^idxcst_his$",
    # --- POINT-IN-TIME CLASSIFICATION ---------------------------------------
    # The gap behind the largest known exposure in this study. `company` and
    # `g_company` are HEADER tables: one row per firm, carrying today's `fic`,
    # `loc`, `naics` and `gsector` with no `indfrom`/`indthru`. Applied to a
    # 1995-2022 panel they backfill a 2026 answer across thirty years, and the
    # error is correlated with survival - a dead firm's header is frozen near
    # its last active year and is roughly right, a survivor's is not.
    #
    # These are the dated alternatives, and the first probe never looked for
    # them, which is why the exposure went unmeasured rather than unmanaged:
    #   co_hgic / g_co_hgic      historical GICS with indfrom/indthru
    #   co_hgicind               the industry-level variant
    #   co_industry              historical SIC and NAICS, dated
    #   names / g_names          historical company names and identifiers
    # CRSP's `stocknames` and `msenames` carry dated SIC and exchange codes for
    # the North American arm and are the cross-check on all of the above.
    "gics_history_na":     r"^co_hgic$|^co_hgicind$|^co_ahgic$",
    "gics_history_glb":    r"^g_co_hgic$|^g_co_hgicind$",
    "industry_history":    r"^co_industry$|^g_co_industry$",
    "names_history_na":    r"^names$|^stocknames$|^msenames$|^dsenames$",
    "names_history_glb":   r"^g_names$",
    "segments_merged":     r"segmerged",
    "segments_other":      r"^seg_|^wrds_seg",
    "crsp_daily":          r"^dsf$",
    "crsp_monthly":        r"^msf$",
    "crsp_delist":         r"^dsedelist$|^msedelist$",
    "ccm_link":            r"^ccmxpf_lnkhist$|^ccmxpf_linktable$",
    "ff_factors":          r"^factors_monthly$|^factors_daily$",
}

# Tables the study cannot proceed without. The probe fails loudly if any of
# these is unreachable, rather than discovering it three phases later.
WRDS_REQUIRED = [
    "security_daily_glb",
    "security_master_glb",
    "company_glb",
    "fundamentals_a_glb",
]

# Not required - the study can run without them - but their ABSENCE is a
# finding, not a shrug. If no dated classification table is reachable then the
# point-in-time claim cannot be made for the firm side at all, and the README's
# disclosure becomes permanent rather than provisional. The probe reports this
# separately so the answer is on the record either way.
WRDS_WANTED_FOR_PIT = [
    "gics_history_na", "gics_history_glb", "industry_history",
    "names_history_na", "names_history_glb",
]

# --- public data ------------------------------------------------------------

HOBERG_PHILLIPS = {
    # Verified 2026-08-20. Server is case-sensitive: copy names exactly.
    "tnic3":        "https://hobergphillips.tuck.dartmouth.edu/idata/tnic3_data.zip",
    "tnic3_readme": "https://hobergphillips.tuck.dartmouth.edu/idata/Readme_tnic3.txt",
    "tnic2":        "https://hobergphillips.tuck.dartmouth.edu/idata/tnic2_data.zip",
    "tnic2_readme": "https://hobergphillips.tuck.dartmouth.edu/idata/Readme_tnic2.txt",
    "etnic3":       "https://hobergphillips.tuck.dartmouth.edu/idata/Etnic3_data.zip",
    "etnic3_readme": "https://hobergphillips.tuck.dartmouth.edu/idata/Readme_Etnic3.txt",
}

# TNIC-All is 4-5 GB and is not needed unless the L3 layer is extended beyond
# the TNIC-3 threshold. Deliberately excluded from the default fetch.
HOBERG_PHILLIPS_OPTIONAL = {
    "tnic_all": "https://hobergphillips.tuck.dartmouth.edu/idata/tnic_all_data.zip",
}

# OECD ICIO 2025 edition. The SMALL files, which are what this study reads,
# carry 81 entries - 80 economies plus RoW, with the China and Mexico splits
# COLLAPSED - and 50 ISIC Rev.4 activities, reference years 1995-2022.
# The 85 quoted in the methodology annex is the EXTENDED version. Verified by
# parsing 1995 and 2022; see OBS-002.
#
# The download links are injected client-side on the OECD landing page, so the
# file GUIDs cannot be resolved programmatically. They are captured once, by
# hand, into icio_urls.json - see src/fetch/fetch_icio.py, which refuses to run
# until that file exists rather than guessing a GUID.
OECD_ICIO_LANDING = "https://www.oecd.org/en/data/datasets/inter-country-input-output-tables.html"
OECD_FILE_HOST = "https://stats.oecd.org/wbos/fileview2.aspx?IDFile="
ICIO_URL_FILE = os.path.join(SRC_DIR, "fetch", "icio_urls.json")

ICIO_CITATION = "OECD (2025), OECD Inter-Country Input-Output Database, http://oe.cd/icio"


def write_json(obj, path, **kw):
    """Serialise to a temporary file, then rename over the target.

    `json.dump(x, open(p, "w"))` TRUNCATES THE COMMITTED ARTEFACT BEFORE IT
    SERIALISES ANYTHING, so any exception part-way through - a NaN under
    `allow_nan=False`, a non-serialisable value, a full disk, a Ctrl-C - leaves
    a truncated or empty file where a result used to be. `check_repo.py`
    carries a comment about "a study module killed mid-`json.dump`" and a
    check-[2] rule that catches an unparseable committed JSON: the repository
    DETECTED this failure and no writer PREVENTED it. It also leaked the file
    handle, which CPython closes by refcount and other implementations do not.

    `os.replace` is atomic on POSIX and on Windows, so the target either holds
    the old content or the new one and never half of either. The temporary
    file is written beside the target so the rename stays on one filesystem.
    REV-012.
    """
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, **kw)
        # THE MODE THE OLD WRITER PRODUCED. `mkstemp` creates 0600, so the
        # first version of this helper silently re-permissioned every artefact
        # it touched - seventeen committed results going 0644 to 0600 with
        # nothing saying so. An existing target keeps its own mode; a new one
        # gets what `open(path, "w")` would have given it under the umask.
        # REV-012.
        try:
            os.chmod(tmp, stat.S_IMODE(os.stat(path).st_mode))
        except OSError:
            um = os.umask(0)
            os.umask(um)
            os.chmod(tmp, 0o666 & ~um)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_text(text, path, encoding="utf-8"):
    """`write_json` for text. Same temp-file-then-rename, same reasons.

    Two committed artefacts are written as plain text rather than JSON -
    `results/PROBE.md` and `exhibit_segment_geography.html` - and both were
    `open(path, "w").write(...)`, which truncates first. The REV-012
    conversion pass matched `json.dump(x, open(p, "w"))` and neither of these
    is that shape, so the two artefacts a reader is most likely to open by
    hand were the two left unprotected. REV-012.
    """
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".txt", dir=d)
    try:
        with os.fdopen(fd, "w", encoding=encoding) as fh:
            fh.write(text)
        try:
            os.chmod(tmp, stat.S_IMODE(os.stat(path).st_mode))
        except OSError:
            um = os.umask(0)
            os.umask(um)
            os.chmod(tmp, 0o666 & ~um)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def open_gz_write(path, newline="", encoding="utf-8"):
    """`gzip.open(path, "wt")` with the timestamp left out of the header.

    THE SAME BYTES TWICE. gzip stores the write time in its header, so a
    derived `.csv.gz` rebuilt from identical inputs by identical code got a
    different SHA-256 every run - two runs 1.2 seconds apart produced
    9aef87c2ccd78ed1 and c78e7cb205486c5b. Every committed result that records
    a digest for one of those panels therefore went stale the moment the panel
    was rebuilt, whether or not anything about it had changed, and the drivers
    ended by running a gate that they had just guaranteed would fail. The
    README told a reader that `.\run_returns.ps1` then `.\run_study.ps1`
    would turn the gate green; it could not, and this is half of why.

    `mtime=0` makes the output a function of its content. It does not make the
    pipeline deterministic on its own - that is a separate property, and the
    modules that use randomness seed it explicitly - but it removes the one
    source of drift that has nothing to do with the data. DEF-093.
    """
    import gzip as _gzip
    import io as _io
    raw = _gzip.GzipFile(filename=path, mode="wb", mtime=0)
    return _io.TextIOWrapper(raw, encoding=encoding, newline=newline,
                             write_through=True)
