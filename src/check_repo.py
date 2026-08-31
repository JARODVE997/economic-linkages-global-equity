"""
Check that this repository is what it says it is. Run before every commit.

PROPOSAL.md and .gitignore both make checkable claims: that no vendor bytes are
committed, that no credential reaches git, that every committed table carries a
provenance record, and that the code that produced each result is identified by
hash. A review in August 2026 found nine places where a claim in prose was not
implemented in code - the single most common defect in this repository. This
script is the answer to that class: it turns the claims into assertions and
fails the build when one stops being true.

REV-005 rewrote it after an independent audit found the gate itself was the
weakest control in the repo. Five ways it passed things it claimed to catch:

  * check [1] loaded the username from `wrds_user.txt` ONLY, and skipped the
    scan entirely when that file was absent - which is the documented state
    when `$WRDS_USER` is used instead. It then printed an all-clear.
  * check [1] matched file CONTENT only. A file *named* after the username
    passed. The password pattern required quotes, so `PGPASSWORD=...` passed.
  * check [2] listed seven vendor extensions and none of the formats a WRDS
    extract actually lands in - `.dta` above all. It also never looked inside
    a committed `.json`, where a 2,813-name vendor data dictionary was sitting.
  * check [4] REGENERATED `manifest_scripts.csv` and never compared it to the
    committed file. Its only failure mode was `src/` containing no Python. A
    gate that rewrites the artefact it audits cannot fail.
  * check [5] hard-coded one test filename, had no timeout, discarded stderr,
    and printed whatever the last stdout line happened to be as if it were the
    summary - so a suite that aborted after 4 of 25 tests reported green.

The rule those five share: a check that cannot fail is worse than no check,
because it is reported as coverage.

WHAT THIS FILE IS AND IS NOT
----------------------------
It defends against ACCIDENTS and DRIFT: a credential pasted into a note, a
vendor extract left in the working tree, a manifest that stopped matching, a
docstring citing an entry that was renumbered. It is a smoke detector, not a
lock.

It is not, and cannot be, proof against someone deliberately smuggling
something past it. A reviewer defeated the vendor-roster rule ten ways in
twenty minutes - chunk the names one dict deeper, pad each to 41 characters,
put them in the keys, write them to a `.jsonl`. Each of those is a fix, each
fix invites the next evasion, and none of them is the failure mode that has
actually occurred here three times. Effort goes to the accidental paths.
Where a check is narrower than its name suggests, the docstring says so
rather than implying a coverage it does not have. Every check below now has a stated failure
mode, and `--self-test` exercises them.

Checks
------
1. CREDENTIALS   no committed file NAME or CONTENT carries the WRDS username, a
                 password-like assignment, a pgpass line, a token, or a personal
                 filesystem path. Credential files are ignored by git and not
                 tracked. Fails loudly if it cannot determine the username
                 rather than passing silently.
2. VENDOR BYTES  no file outside data/ has a vendor extension, nothing large is
                 tracked, and no committed JSON or CSV carries a vendor data
                 dictionary (a long list of column names).
3. PROVENANCE    every raw manifest agrees with the sidecars it summarises and
                 records how each file was acquired. Reports how many rows were
                 actually verified, so an unverifiable manifest cannot read as a
                 verified one.
4. SCRIPT HASH   results/manifest_scripts.csv MATCHES the code on disk. It is
                 compared, not rewritten; `--update` regenerates it deliberately.
5. TESTS         every tests/test_*.py runs, under a timeout, and its own
                 summary line is parsed and required to account for all of
                 them - the per-test PASS/FAIL lines must add up, because the
                 summary is output from the thing under test.
6. CITATIONS     every DEF/OBS/REV number cited anywhere in the repository
                 resolves to an entry in APPENDIX_process.md.
7. STATIC        no undefined names in any .py under src/ or tests/. A
                 NameError is not a syntax error, so `ast.parse` and the test
                 suite both miss it - and it surfaces at call time, which for a
                 WRDS script means after a person has waited through a survey.
8. INVENTORY     every "(N modules)" / "(N tests)" / "(N artefacts)" count in
                 README.md or PROPOSAL.md matches the repository.
9. PROVENANCE OF every result JSON carrying a `_provenance` block still names
   RESULTS       the inputs that are on disk. A partial run and a real one look
                 identical by inspection; twice a study module was pointed at a
                 one-year test panel and wrote its summary into results/.
10. RUNNABLE     every command the repository tells a person to run names a
    INSTRUCTIONS script that exists and flags that script declares. Values and
                 positionals are not checked; the scope is stated in the check.
11. REPORTING    every committed specification carries every quantity the study
    COVERAGE     reports for a specification - each decade, each horizon, each
                 end of the coverage grid, each placebo, its row of the
                 bandwidth sweep. A cell that is missing is either a real gap
                 or an exemption declared in the source with a reason, and an
                 exemption that has stopped being needed fails too.

Exit status is 1 if any check fails.

Usage
-----
    python src/check_repo.py
    python src/check_repo.py --no-tests
    python src/check_repo.py --update      # rewrite manifest_scripts.csv
    python src/check_repo.py --self-test   # prove each check can fail
"""

from __future__ import annotations

import argparse
import codecs
import csv
import functools
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config  # noqa: E402

# Formats a WRDS or vendor extract actually lands in. The old list had .zip and
# .parquet and not .dta, which is the single most likely export from a Stata or
# pandas session. Absence from this list is how a vendor file gets committed.
VENDOR_EXT = {
    # Absence from this list is how a vendor file gets committed, so it is
    # deliberately wide. `.gz` alone (a gzipped CSV renamed), `.bin`, `.dat`
    # and `.jsonl` were all missing and all pass `git add .` - REV-008.
    ".gz", ".bz2", ".xz", ".zst", ".bin", ".dat", ".jsonl", ".ndjson",
    ".arrow", ".avro", ".sas7bcat", ".xpt", ".rda",
    ".zip", ".7z", ".tar", ".tgz", ".rar",
    ".xlsx", ".xls", ".xlsb", ".pdf",
    ".csv.gz", ".tsv.gz", ".txt.gz", ".parquet", ".feather", ".orc",
    ".npy", ".npz", ".pkl", ".pickle", ".joblib",
    ".dta", ".sas7bdat", ".sav", ".rds", ".rdata",
    ".h5", ".hdf5", ".db", ".sqlite", ".sqlite3", ".mdb", ".accdb",
}
CREDENTIAL_NAMES = {"wrds_user.txt", ".pgpass", "pgpass.conf", "pgpass.conf.bak",
                    ".env", ".env.local", "secrets.json", "credentials.json"}
MAX_TRACKED_BYTES = 2_000_000
# Below this a username matches inside ordinary prose; see DEF-093.
MIN_SCANNABLE_USER = 4
MAX_COLUMN_LIST = 25          # beyond this, a list of field names is a dictionary
# A CSV HEADER is not a JSON list: a legitimate regression-summary table runs
# to dozens of columns (spec, m1_coef, m1_se, m1_t, m1_p, ...), and 25 failed
# every one of them. A vendor roster is hundreds wide, not thirty. DEF-088.
MAX_CSV_COLUMNS = 120
TEST_TIMEOUT_S = 300

# Patterns, not a hard-coded value, so this file never contains the thing it is
# looking for. Quotes are now optional: `PGPASSWORD=hunter2` matched nothing.
# Two dialects. In PYTHON, `password = pw` is a variable and flagging it is
# noise, so a literal is required. In a shell script, .env, .conf, .md or a
# pasted terminal transcript, `PGPASSWORD=hunter2` IS the value - and requiring
# quotes there is exactly what let the old pattern miss it.
SECRET_PATTERNS = [
    # The keyword may itself be QUOTED. `{"password": "hunter2swordfish"}` is
    # the shape of every JSON config and every Python dict literal, and both
    # pattern lists missed it: the character after the keyword is a quote, not
    # whitespace or a separator. `pw` and `pgpassword` were also absent here.
    (re.compile(r"[\"']?(?:password|passwd|pgpassword|pwd|pw)[\"']?"
                r"\s*[:=]\s*['\"][^'\"]{4,}", re.I),
     "password assignment"),
    (re.compile(r"wrds-pgdata[^\s:]*:\d+:\w+:[^:\s]+:[^\s]+"), "pgpass line"),
    # HOST-AGNOSTIC pgpass. The rule above is anchored on the literal
    # `wrds-pgdata`, so the identical five-field line pointing at a local
    # mirror, an SSH tunnel, or a copied `pgpass.conf` passed. The shape is
    # `host:port:db:user:password` and the shape is the secret.
    (re.compile(r"(?m)^[\w.\-*]+:\d{2,5}:[\w*]+:[^:\s]{2,}:[^\s]{4,}$"),
     "pgpass-shaped line"),
    # A CONNECTION STRING is the commonest way a password reaches a .py file,
    # and neither pattern above could match one: a URL is `host:port/db`, so
    # the colon the pgpass rule needs after the port never appears. REV-008
    # planted `postgresql://user:pw@wrds-pgdata...:9737/wrds` and the gate
    # printed "no credential content in any committable file".
    (re.compile(r"\b[a-z][a-z0-9+.\-]*://[^\s:/@]+:[^\s:/@]{4,}@", re.I),
     "password in a connection string"),
    # Bare SECRET / TOKEN / PASSPHRASE assignments. The keyword list below
    # required a qualifier (`api_key`, `secret_key`), so `SECRET = "..."` and
    # `TOKEN_VALUE = "..."` and `PGPASS=...` all passed.
    # The VALUE must look like a literal secret, not like a path or an
    # expression: `$pgpass = Join-Path $env:APPDATA "postgresql\pgpass.conf"`
    # is a filename and matched the first draft of this rule. Excluding values
    # that contain a path separator or a shell/PowerShell variable keeps the
    # rule on secrets without an allowlist.
    # A VALUE, NOT PROSE. The first version matched `keyword` + `:` or `=` +
    # six non-space characters, which is the shape of an ordinary English
    # sentence: `Secrets: managed by the operating system keyring.` and
    # `Tokens: issued per session by the WRDS client library.` both failed the
    # build. A check that fires on its own repository's security prose is a
    # check that gets deleted, which is how DEF-054's class starts. Now the
    # value must look like a literal: an `=` assignment (prose does not use
    # one), or a `:` followed by a QUOTED string. Path- and variable-valued
    # assignments are still excluded. DEF-088.
    (re.compile(r"(?:^|[^\w])(?:secret|token|passphrase|pgpass|pgpasswd)"
                r"[\w]*\s*=\s*"
                r"(?!.*(?:Join-Path|\$env:|\$\w|%\w+%))"
                r"['\"]?(?![^'\"\s]*[\\/])[^'\"\s]{6,}", re.I),
     "bare secret or token assignment"),
    (re.compile(r"(?:^|[^\w])(?:secret|token|passphrase|pgpass|pgpasswd)"
                r"[\w]*\s*:\s*['\"](?![^'\"]*[\\/])[^'\"\s]{6,}['\"]",
                re.I),
     "quoted secret or token value"),
    # `os.environ["PGPASSWORD"] = "..."` is the idiomatic Python shape and
    # passed every pattern above, because the character after the keyword is
    # `"]` rather than a separator. Same for os.putenv and a dict subscript.
    (re.compile(r"(?:environ|putenv|setenv)"
                r"(?:\s*\.\s*\w+)?\s*[\[(]\s*['\"]"
                r"(?:PG)?(?:PASSWORD|PASSWD|SECRET|TOKEN|PASSPHRASE)['\"]"
                r"\s*[\])]?\s*[,=]\s*['\"][^'\"\s]{4,}", re.I),
     "credential written into the environment"),
    (re.compile(r"\b(?:wrds_user(?:name)?|db_user|pg_user)\s*[:=]\s*['\"][A-Za-z0-9_]{3,}",
                re.I), "hard-coded database user"),
    (re.compile(r"\b(?:api[_-]?key|secret[_-]?key|access[_-]?token|auth[_-]?token)"
                r"\s*[:=]\s*['\"]?\S{8,}", re.I), "API key or token"),
    (re.compile(r"\b(?:sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{20,}|"
                r"github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]{10,})"),
     "provider credential"),
    # DEF-022's sequel. Deleting the fingerprint from PROBE.md and the writer
    # was not enough: the defect-log entry explaining the removal quoted the
    # digest verbatim, and a second reviewer recovered the username from that
    # copy in under two seconds. A short unsalted hex digest presented as an
    # account identifier IS the identifier when the input space is six
    # characters over a known alphabet.
    # `\b` on the keyword so `fetch_user_prefs.py` does not match, and the
    # digest must contain a hex LETTER so a run of decimal digits - a byte
    # count in manifest_scripts.csv, a row count in prose - is not a digest.
    # Floor lowered to 8: an 8-hex truncation of a six-character username is
    # exactly as recoverable as a 12-hex one, and 12 was the length that had
    # already been used.
    # PRESENTED AS, not merely NEAR. The proximity window alone made any
    # commit hash within 24 characters of the words `user`, `login` or
    # `fingerprint` a build failure - and this repository's own prose
    # discusses SHA-256 fingerprints and usernames constantly. `user guide:
    # see commit 3f2a1b9c` and `fingerprint of the file is 9a8b7c6d` both
    # failed. The digest now has to be ASSIGNED to the identifier-ish key, or
    # labelled as its hash, which is the shape DEF-022 actually had
    # (`"account": "<digest>"` in a JSON block). DEF-088.
    (re.compile(r"\b(?:account|user(?:name)?|login)(?:[_-]?(?:id|hash|"
                r"digest|fingerprint))?\b\s*[\"']?\s*[:=]\s*[\"']?"
                r"(?:sha256:|sha1:|md5:|0x)?(?=[0-9a-f]*[a-f])"
                r"[0-9a-f]{8,64}\b", re.I),
     "a digest presented as an account identifier"),
    (re.compile(r"\b(?:sha256|sha1|md5|hash|digest|fingerprint)\s*(?:of|for)"
                r"\s+(?:the\s+)?(?:account|user(?:name)?|login)\b"
                r"[^\n]{0,24}(?=[0-9a-f]*[a-f])[0-9a-f]{8,64}\b", re.I),
     "a digest labelled as the account's hash"),
    (re.compile(r"[A-Za-z]:\\Users\\[A-Za-z0-9._-]+\\|/(?:home|Users)/(?![a-z]*runner)"
                r"[A-Za-z0-9._-]+/(?:Documents|Desktop|Downloads|OneDrive)"),
     "personal filesystem path"),
]

# Applied to non-Python files only, where an unquoted assignment is the value
# rather than a variable name.
SECRET_PATTERNS_UNQUOTED = [
    (re.compile(r"(?:password|passwd|pgpassword|pwd|pw)\s*[:=]\s*[^\s'\"#=]{4,}", re.I),
     "unquoted password assignment"),
]

# This file states the patterns it hunts for, so applying them to itself is a
# permanent false alarm. It was previously skipped ENTIRELY - filename, username
# and personal-path checks included - which made the one file most likely to be
# edited while thinking about credentials the one file that could carry them.
# The exemption is now scoped to the pattern list only. wrds_user.txt exists to
# hold the username and is git-ignored, so it stays fully exempt.
PATTERN_EXEMPT = {"src/check_repo.py"}
SELF_REFERENTIAL = {"wrds_user.txt"}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def candidate_files(root=None):
    """Everything that would plausibly be committed: not data/, not junk."""
    root = root or config.HERE
    skip_dirs = {"data", "logs", "_to_delete", ".git", ".venv", "venv",
                 "__pycache__", ".pytest_cache", ".ipynb_checkpoints",
                 "node_modules", ".mypy_cache"}
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in skip_dirs]
        for fn in files:
            yield os.path.join(dirpath, fn)


def rel(p, root=None):
    return os.path.relpath(p, root or config.HERE).replace("\\", "/")


class GitUnavailable(Exception):
    """There is a .git directory but git could not be run."""


def git(*args, root=None):
    """Run a git command.

    Returns stdout, or None if this is not a repository. Raises if there IS a
    repository and git could not be run - the first version returned None for
    both, so a missing git binary printed "not a git repository yet" and
    silently skipped the history check on a real repo.
    """
    root = root or config.HERE
    # exists, not isdir: in a worktree or a submodule `.git` is a FILE, and
    # isdir() made the gate print "not a git repository yet" and skip the
    # history check on a real repository with real history - the silent-skip
    # class this function was refactored to close, reintroduced by the refactor.
    if not os.path.exists(os.path.join(root, ".git")):
        return None
    try:
        r = subprocess.run(["git", *args], capture_output=True, text=True,
                           cwd=root, timeout=60)
    except (OSError, subprocess.SubprocessError) as exc:
        raise GitUnavailable(f"git {' '.join(args)}: {exc}") from exc
    if r.returncode != 0:
        raise GitUnavailable(f"git {' '.join(args)} exited {r.returncode}: "
                             f"{(r.stderr or '').strip()[:120]}")
    return r.stdout


BINARY_EXT = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".gz", ".npy", ".zip"}


def read_or_die(p):
    """Bytes -> str, honouring the encoding, raising rather than guessing."""
    return decode(open(p, "rb").read())


def decode(raw):
    """Decode a committable text file the way the tools that wrote it meant.

    THE UTF-16 HOLE. This used to be `open(..., errors="ignore")`, and UTF-16
    was the one encoding that turned every content rule in check [1] off at
    once. UTF-16LE ASCII is `P\x00G\x00P\x00...`; every NUL is a valid UTF-8
    code point, so `errors="ignore"` drops NOTHING, no keyword is ever
    contiguous, and no pattern matches - silently, with no line saying the
    file had not decoded. It is not a hypothetical encoding here: Windows
    PowerShell 5.1 writes UTF-16LE by default for `>`, `Out-File` and
    `Start-Transcript`, so a pasted session transcript carrying a
    `PGPASSWORD=` line and the WRDS username is exactly the shape this check
    names as its target, and it passed. Verified: the same text in UTF-8
    produced four findings and in UTF-16LE produced none. DEF-093.
    """
    # `errors="replace"`, ON THIS PATH TOO. A strict decode here raised
    # UnicodeDecodeError for a BOM followed by ONE invalid byte, `read_text`
    # caught it, and the file left every content scan in this gate with nothing
    # printed - a file made invisible to check [1] by a single stray byte,
    # which is the silent-skip class check [1] exists to close. A replacement
    # character in a scanned line costs nothing; an unscanned file costs the
    # check. REV-012.
    for bom, enc in ((codecs.BOM_UTF8, "utf-8-sig"),
                     (codecs.BOM_UTF32_LE, "utf-32"),
                     (codecs.BOM_UTF32_BE, "utf-32"),
                     (codecs.BOM_UTF16_LE, "utf-16"),
                     (codecs.BOM_UTF16_BE, "utf-16")):
        if raw.startswith(bom):
            return raw.decode(enc, errors="replace")
    # BOM-LESS UTF-16 still has to be caught: PowerShell writes the BOM, but a
    # file copied through a tool that strips it would otherwise fall back to
    # the very lenient path this function exists to remove. Interleaved NULs
    # are not valid UTF-8 text in any committable file here.
    head = raw[:4096]
    if b"\x00" not in head:
        return raw.decode("utf-8", errors="replace")
    # SCORED, NOT GUESSED. Two heuristics preceded this one and each was wrong
    # in the direction the other was written to fix. Density alone ("a quarter
    # of the head is NUL") mis-read a UTF-8 file with a leading NUL RUN - the
    # unclean-shutdown artefact, on the same Windows machines that produce the
    # UTF-16 transcripts this function exists for - as UTF-16, and every
    # content rule in check [1] went quiet. Parity alone ("90% of the NULs
    # share an index parity") is diluted by a contiguous run, which splits
    # ~50/50: a genuine UTF-16LE transcript carrying a 512-byte NUL block fell
    # through to UTF-8, and went quiet in the other direction. Both were found
    # by pointing a reader at the fix rather than at the file.
    #
    # There is no cheap predicate that separates these; there is a cheap
    # MEASUREMENT. Decode the head three ways and keep whichever yields the
    # most text - printable characters as a share of the result. A UTF-16
    # transcript scores far higher decoded as UTF-16 than as UTF-8 (where the
    # NULs survive as control characters), and a NUL-padded UTF-8 file scores
    # higher as UTF-8 than as UTF-16 (where the ASCII pairs up into CJK). No
    # threshold to tune and no direction to be wrong in. REV-011.
    def _score(txt):
        if not txt:
            return 0.0
        good = sum(1 for ch in txt
                   if ch in "\n\r\t" or 0x20 <= ord(ch) < 0x7f)
        return good / len(txt)

    # OVER THE WHOLE FILE, NOT THE FIRST 4 KiB. REV-011 scored `head`, and a
    # NUL RUN LONGER THAN THAT WINDOW makes every candidate score 0.0 -
    # nothing printable survives any decoding of 4,096 NULs - so the tie fell
    # to the first encoding tried and a UTF-16 transcript whose leading
    # unclean-shutdown block happens to be 4 KiB rather than 512 bytes decoded
    # as UTF-8 and went quiet again. That is the same failure the scoring
    # replaced two heuristics to prevent, moved from the predicate into the
    # sample. The bytes are already in memory; scoring all of them removes the
    # window rather than widening it, and leaves nothing to tune. REV-012.
    best, best_txt = None, None
    for enc in ("utf-8", "utf-16-le", "utf-16-be"):
        try:
            cand = raw.decode(enc, errors="replace")
        except (UnicodeError, LookupError):
            continue
        sc = _score(cand)
        if best is None or sc > best + 1e-9:
            best, best_txt = sc, cand
    if best_txt is None:
        return raw.decode("utf-8", errors="replace")
    return best_txt


def read_text(p, fail=None, root=None):
    """Text, or None for a file whose EXTENSION says it is not text.

    "NOT TEXT" AND "COULD NOT BE READ" ARE DIFFERENT ANSWERS, and this returned
    None for both, to callers that answer None with `continue`. A UTF-8 BOM
    followed by one invalid byte raised inside `decode`, was caught here, and
    removed the file from every content scan in the gate with nothing printed.
    `decode` no longer raises on bad bytes, so the failures left are the file
    system's; pass `fail` and they are reported instead of swallowed. REV-012.
    """
    if os.path.splitext(p)[1].lower() in BINARY_EXT:
        return None
    try:
        return read_or_die(p)
    except (OSError, UnicodeError) as exc:
        if fail is not None:
            fail(f"{rel(p, root)}: could not be read "
                 f"({type(exc).__name__}: {exc}). No content rule in this "
                 f"gate has seen this file.")
        return None


# ---------------------------------------------------------------------------
# 1. credentials
# ---------------------------------------------------------------------------

def resolve_username(root):
    """Same precedence the fetch scripts use, so the check sees what they see.

    Returning None used to mean "skip the scan and print an all-clear". It now
    means "this check could not run", which is a failure: the documented
    `$WRDS_USER` workflow leaves no `wrds_user.txt`, so the green light was
    reported in exactly the configuration the author uses on a second machine.

    AND THE ORDER IS THE CONNECTING SCRIPTS' ORDER, which it was not. This
    docstring has said "same precedence the fetch scripts use" since it was
    written, over a body that read `wrds_user.txt` FIRST while
    `run_phase0.ps1`'s `Resolve-WrdsUser` and all five WRDS modules read
    `$WRDS_USER` first. On a machine with both set to different names - the
    documented state after a second checkout - this check scanned the
    repository for a username the scripts never send, and reported clean.
    A control whose input is resolved differently from the thing it audits is
    auditing something else. `setup_pgpass.ps1` was made to match THIS
    function in REV-012 section 14, which propagated the wrong order into the
    file libpq actually reads; both match the connecting scripts now.
    REV-012.
    """
    v = os.environ.get("WRDS_USER", "").strip()
    if v:
        return v, "$WRDS_USER"
    up = os.path.join(root, "wrds_user.txt")
    if os.path.exists(up):
        v = open(up, encoding="utf-8").read().strip()
        if v:
            return v, "wrds_user.txt"
    return None, None


def check_credentials(fail, root=None):
    root = root or config.HERE
    print("[1] credentials")
    user, source = resolve_username(root)

    gitignore = ""
    gp = os.path.join(root, ".gitignore")
    if os.path.exists(gp):
        gitignore = open(gp, encoding="utf-8").read()

    try:
        tracked = git("ls-files", root=root)
        tracked = set(tracked.split("\n")) if tracked is not None else None
    except GitUnavailable as exc:
        fail(f"this IS a git repository but git could not be run ({exc}), so "
             f"the tracked-file and history checks did not run")
        tracked = None

    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in {".git", "__pycache__", ".venv"}]
        for fn in files:
            if fn.lower() not in CREDENTIAL_NAMES:
                continue
            r = rel(os.path.join(dirpath, fn), root)
            if not re.search(rf"^\s*{re.escape(fn)}\s*$", gitignore, re.M):
                fail(f"{r} exists but is not git-ignored")
            elif tracked is not None and r in tracked:
                fail(f"{r} is git-ignored but ALREADY TRACKED - ignoring a "
                     f"tracked file does nothing; `git rm --cached` it")
            else:
                print(f"    {r} present and ignored")

    hits = 0
    for p in candidate_files(root):
        r = rel(p, root)
        if r in SELF_REFERENTIAL:
            continue
        # A file NAMED after the username leaks it just as well as one that
        # contains it, and the old check looked only at content.
        if user and len(user) >= MIN_SCANNABLE_USER and \
                user.lower() in os.path.basename(p).lower():
            fail(f"{r}: the filename contains the WRDS username")
            hits += 1
        text = read_text(p, fail, root)
        if text is None:
            # A FILE THAT COULD NOT BE READ IS A FINDING, NOT A SKIP. `hits`
            # gates this check's all-clear, so a reported-but-uncounted read
            # failure printed "no credential content in any committable file"
            # about a file no rule had seen - a green light for a scan that did
            # not run, which is DEF-089's shape inside the check that names it.
            # `read_text` returns None for a BINARY_EXT file too, and that one
            # is a real skip. REV-012.
            if os.path.splitext(p)[1].lower() not in BINARY_EXT:
                hits += 1
            continue
        if user and len(user) >= MIN_SCANNABLE_USER and user in text:
            fail(f"{r} contains the WRDS username")
            hits += 1
        if r in PATTERN_EXEMPT:
            continue          # username and filename checks above still applied
        pats = list(SECRET_PATTERNS)
        if not r.endswith(".py"):
            pats += SECRET_PATTERNS_UNQUOTED
        for rx, what in pats:
            m = rx.search(text)
            if m:
                line = text[:m.start()].count("\n") + 1
                fail(f"{r}:{line} contains {what}")
                hits += 1

    # A USERNAME TOO SHORT TO SCAN FOR IS NOT A USERNAME THAT WAS SCANNED
    # FOR. The `len(user) >= 4` guard exists because a two- or three-character
    # string matches inside ordinary prose and would fire on everything - a
    # sound guard, applied silently, under a line that then printed "username
    # scan ran". Verified with a three-character name: the name sat in a
    # committed file and check [1] reported no credential content. Same shape
    # as the empty-username case DEF-089 closed, one branch over. DEF-093.
    if user is not None and len(user) < MIN_SCANNABLE_USER:
        hits += 1
        fail(f"the configured WRDS username is {len(user)} characters, below "
             f"the {MIN_SCANNABLE_USER}-character minimum this scan needs to "
             f"avoid matching ordinary prose - so the username scan DID NOT "
             f"RUN. Every other credential rule did. Scan for it by hand "
             f"before pushing.")

    if user is None:
        # INAPPLICABLE IS NOT FAILED. `wrds_user.txt` is git-ignored, so a
        # reader who clones this repository has no username - and there is no
        # value for the scan to look for. Failing there made the gate red for
        # EVERY reader, which is DEF-087's lesson ("a control validated only
        # in the situation it was authored in") repeated in the check that
        # DEF-024 wrote to stop a scan reporting green it had not performed.
        # Both concerns are met by saying so loudly and not failing: the scan
        # is announced as not run, and nothing claims it passed.
        #
        # It IS a failure when a username is configured but unusable - an
        # empty or unreadable `wrds_user.txt`, or a blank $WRDS_USER - because
        # that is the author's machine with the scan silently disabled.
        # DEF-089.
        up = os.path.join(root, "wrds_user.txt")
        env_set = "WRDS_USER" in os.environ
        if os.path.exists(up) or env_set:
            hits += 1
            fail("a WRDS username is configured but empty or unreadable "
                 f"({'wrds_user.txt' if os.path.exists(up) else '$WRDS_USER'}"
                 "), so the username scan DID NOT RUN. Fix it, or remove the "
                 "configuration - do not let this check report green on a "
                 "scan it never performed.")
        else:
            print("    username scan NOT RUN: no wrds_user.txt and no "
                  "$WRDS_USER. Expected on a fresh clone - set either to "
                  "enable it. Every other credential rule DID run.")
    elif len(user) >= MIN_SCANNABLE_USER:
        print(f"    username scan ran (source: {source})")

    if tracked is None and not os.path.exists(os.path.join(root, ".git")):
        print("    not a git repository yet: tracked-file and history checks "
              "skipped. Before the first push, run "
              "`git log --all -S'<username>' --oneline` - scrubbing the working "
              "tree does not remove a value from history.")
    else:
        # "git history checked" USED TO PRINT WITH NO PATTERN TO SEARCH FOR.
        # On a fresh clone `user` is None, the loop body never runs, and the
        # line printed anyway - two lines below the message that honestly
        # announces the working-tree scan as not run. The one control that
        # matters before the first push reported itself done having searched
        # for nothing. DEF-093.
        if not user:
            print("    git history NOT searched: no username resolved. "
                  "Before the first push, set $WRDS_USER (or wrds_user.txt) "
                  "and re-run, or run `git log --all -S'<username>' "
                  "--oneline` by hand.")
        # `out` IS INITIALISED BEFORE THE LOOP, and `ran` records whether the
        # search actually happened. The reporting line below used to read
        # `out` unconditionally when `user` was set, and the `except` branch
        # above `continue`s without binding it - so a repository where `git
        # log` exits non-zero raised `NameError` out of the gate instead of
        # printing a findings list. That is not a hypothetical state: it is
        # the state immediately after `git init`, before the first commit,
        # which is exactly where this repository's own publishing checklist
        # tells a reader to run this scan. The one control that has to work
        # before the first push crashed at the moment it was first used.
        # REV-012.
        out, ran = None, False
        for pat in ([user] if user else []):
            try:
                out = git("log", "--all", "-S", pat, "--oneline", root=root)
                ran = True
            except GitUnavailable as exc:
                # `hits` TOO, or the all-clear below still prints. Every other
                # not-run branch in this check increments it for exactly that
                # reason: "no credential content in any committable file" under
                # a scan that did not execute is the green-light-for-nothing
                # this function has been rewritten twice to stop printing.
                # REV-012.
                hits += 1
                fail(f"history check did not run: {exc}")
                continue
            if out and out.strip():
                fail(f"the WRDS username appears in git history "
                     f"({len(out.strip().splitlines())} commits). Working-tree "
                     f"scrubbing does not remove it; rewrite history or start "
                     f"a fresh repository before pushing.")
                hits += 1
        if user and ran:
            print(f"    git history searched for the configured username "
                  f"({len(out.strip().splitlines()) if out else 0} matching "
                  f"commit(s))")

    if not hits:
        print("    no credential content in any committable file")


# ---------------------------------------------------------------------------
# 2. vendor bytes
# ---------------------------------------------------------------------------

# A long list of short strings in a committed JSON is a data dictionary unless
# it is one of these. The list is an ALLOWLIST on purpose: a new long list has
# to be justified here rather than slipping in, which is the property the old
# extension-only check lacked. Each entry says why it is not vendor reference
# material.
# Long lists of short strings that are NOT vendor reference material. Matched on
# the FULL json path, anchored, because the first version matched the leaf name
# at any depth and tested the prefix with `in` rather than `startswith` - so
# `/describe/funda/found/columns` and a roster renamed `columns_of_interest`
# both walked straight through. An allowlist keyed on a name is a password;
# keyed on a location it is a policy.
# Long lists of short strings that are NOT vendor reference material. Matched on
# the FULL json path, anchored, AND capped: an allowlist entry is a path plus a
# maximum size, because an uncapped exemption is just a name to hide behind.
# Both mistakes were made in the first version - the leaf name was matched at
# any depth, the prefix was tested with `in` rather than `startswith`, and a
# 949-name roster renamed `columns_of_interest` walked straight through.
LONG_LIST_ALLOWED_EXACT = {
    # OECD's own published classification, already committed in full as
    # src/linkage/reference/icio_*.csv. Public, and citing it is required.
    "/countries": 81, "/industries": 50,
    # Which WRDS libraries and tables this subscription can see. Library and
    # table NAMES the researcher searched for, not the field roster inside
    # them, and a genuine finding of the probe - reading it is how
    # `contrib_global_factor` and `wrdsapps_link_supplychain` were found.
    # Trimmed from 400: publishing the account's FULL entitlement
    # roster next to a real byline is a subscription fingerprint, and
    # the probe only needs the libraries this study looked for.
    "/accessible_libraries": 60,
    "/candidate_libraries_present": 40, "/candidate_libraries_absent": 40,
    "/missing_required": 40,
}
# (path pattern, max). `{i}` matches exactly one path segment.
LONG_LIST_ALLOWED_GLOB = (
    ("/found/{i}", 40),                     # matching lib.table per target
    ("/{i}/countries", 81), ("/{i}/industries", 50),   # per-year parse records
    # The fields THIS project asks for by name. Bounded by the constant in
    # probe_wrds.py, so it cannot become a roster in disguise.
    ("/describe/{i}/columns_of_interest", 80),
)
# THE ALLOWLIST NEEDS A TOTAL, NOT JUST A PER-PATH CAP. Every entry above is
# bounded per path, and the number of PATHS is not: 19 tables x 80 justified
# field names is 1,520 field names, which is a vendor data dictionary assembled
# out of individually-legal pieces. An auditor did exactly that and the file
# passed. The budget is the sum of everything the allowlist forgives in one
# document. REV-008.
ALLOWED_TOTAL_BUDGET = 700
# Paths whose contents are PUBLIC classification rather than vendor material,
# and which therefore do not consume the budget. OECD's country and activity
# lists are published by OECD, are already committed in full as
# src/linkage/reference/icio_*.csv, and citing them is required - counting 28
# per-year copies of them as a vendor dictionary is the rule failing to know
# what it stands for. ISO country codes are in the same class.
PUBLIC_PATHS = (
    "/countries", "/industries",
    "/{i}/countries", "/{i}/industries",
    "/row_contributors",
)


def _is_public(jpath):
    segs = [x for x in jpath.split("/") if x]
    for pat in PUBLIC_PATHS:
        pseg = [x for x in pat.split("/") if x]
        if len(pseg) == len(segs) and all(
                p == "{i}" or p == s_ for p, s_ in zip(pseg, segs)):
            return True
    return False


IDENT_RX = re.compile(r"[A-Za-z][A-Za-z0-9_]{1,30}")
FIXTURE_MARKER = ".test-fixtures"
# Shorter than this and a digest is a prefix, not a fingerprint.
MIN_DIGEST_CHARS = 12
# Not raw data by any reading, and flagging them as unmanifested vendor
# files is the rule mistaking housekeeping for evidence.
BOOKKEEPING_FILES = {".gitkeep", ".gitignore", ".DS_Store", "Thumbs.db",
                     FIXTURE_MARKER}
MAX_COLUMN_ROWS = 60          # a one-column file longer than this, all
                              # identifier-shaped, is a transposed dictionary


def _first_column(path, limit=5000):
    """The first field of up to `limit` rows, minus the header."""
    out = []
    try:
        with open(path, encoding="utf-8", errors="ignore") as fh:
            rd = csv.reader(fh)
            next(rd, None)
            for i, row in enumerate(rd):
                if i >= limit:
                    break
                if row and row[0].strip():
                    out.append(row[0].strip())
    except OSError:
        return []
    return out


def _column_lists_sizes(doc):
    """(path, length) for every list of short strings, allowed or not."""
    return [(jp, len(lst)) for jp, lst in _column_lists(doc)]


def _is_tally(obj):
    """A mapping from names to NUMBERS is a tally, not a field roster.

    The roster rule targets the shape `json.dump` makes of a vendor
    `describe()`: field NAMES as keys, and a type, a description or a sample as
    the value. A diagnostics block is the other shape - the keys are the things
    counted and every value is a count - and `return_panel.json`'s `counts`
    crossed twenty-five keys the moment the delisting counters this repository
    exists to argue about were added to it. Suppressing a counter to stay under
    a threshold would be the wrong fix twice over, and raising the threshold
    would weaken the rule for the shape it was written against.

    The discriminator is the VALUES and it is deliberately narrow: every one
    must be a number, and `True`/`False` do not count as numbers. What it does
    not catch, stated rather than left to be found: a single ROW of numeric
    vendor fields. That is one row and not a dataset, and the oversized-file
    and vendor-extension rules beside this one are what stand against a
    dataset. REV-012.
    """
    return bool(obj) and all(
        isinstance(v, (int, float)) and not isinstance(v, bool)
        for v in obj.values())


def _key_rosters(obj, path=""):
    """Yield (path, count, sample) for dicts whose KEYS are a field roster.

    `_column_lists` and `_dictionary_nodes` both look at list VALUES, so
    `{"funda": {"gvkey": "...", "datadate": "...", ...949 keys}}` - the shape
    `json.dump` produces from a describe() - passed both. The keys are the
    dictionary. REV-008.
    """
    if isinstance(obj, dict):
        keys = [k for k in obj if isinstance(k, str) and IDENT_RX.fullmatch(k)]
        if (len(keys) > MAX_COLUMN_LIST and len(keys) > 0.9 * len(obj)
                and not _is_tally(obj)):
            yield path, len(keys), keys[:4]
        for k, v in obj.items():
            yield from _key_rosters(v, f"{path}/{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _key_rosters(v, f"{path}/{{i}}")


def _allowed_path(jpath, n=0):
    """True only for a path this file justified, and only up to its cap."""
    cap = LONG_LIST_ALLOWED_EXACT.get(jpath)
    if cap is None:
        segs = [x for x in jpath.split("/") if x]
        for pat, c in LONG_LIST_ALLOWED_GLOB:
            pseg = [x for x in pat.split("/") if x]
            if len(pseg) == len(segs) and all(
                    p == "{i}" or p == s_ for p, s_ in zip(pseg, segs)):
                cap = c
                break
    return cap is not None and n <= cap


def _list_strings(v):
    """Short strings reachable through LISTS only - a dict child stops it.

    The unit of concern is a roster: one collection of field names. Counting
    every string in a subtree flagged the whole document (4,396 strings at the
    root of a legitimate 28-year parse record); counting only what hangs off
    lists isolates the shape that matters.
    """
    if isinstance(v, str):
        return 1 if 0 < len(v) <= 40 else 0
    if isinstance(v, list):
        return sum(_list_strings(x) for x in v)
    return 0


def _dictionary_nodes(obj, path=""):
    """Yield (path, count) where one node's list children add up to a roster.

    Splitting 949 field names into 38 sibling lists of 25 defeated the
    per-list length test with one line of code and no allowlist. Summing a
    node's immediate list children does not care how the roster is chunked,
    and skipping children the allowlist already justifies keeps a legitimate
    long list from dragging its parent over the line.
    """
    if isinstance(obj, dict):
        items = list(obj.items())
    elif isinstance(obj, list):
        items = [(f"[{i}]", v) for i, v in enumerate(obj)]
    else:
        return
    total = 0
    for k, v in items:
        sep = "" if str(k).startswith("[") else "/"
        child = f"{path}{sep}{k}"
        if isinstance(v, list):
            k_n = _list_strings(v)
            if not _allowed_path(child, k_n):
                total += k_n
    if total > MAX_COLUMN_LIST and not _allowed_path(path, total):
        yield path or "/", total
        return
    for k, v in items:
        sep = "" if str(k).startswith("[") else "/"
        yield from _dictionary_nodes(v, f"{path}{sep}{k}")


def _column_lists(obj, path=""):
    """Yield (json path, list) for every list that looks like a field roster."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _column_lists(v, f"{path}/{k}")
    elif isinstance(obj, list):
        if (len(obj) > MAX_COLUMN_LIST
                and all(isinstance(x, str) and 0 < len(x) <= 40 for x in obj)):
            yield path, obj
        else:
            for i, v in enumerate(obj):
                yield from _column_lists(v, f"{path}[{i}]")


# THE DIRECTORIES THIS SCAN SKIPS BECAUSE THEIR CONTENTS MUST NEVER BE
# PUBLISHED - as distinct from the ones it skips because they are tool caches.
# `candidate_files` will not walk them, so nothing below can see what is in
# them, and that is only safe while git will not commit them either. The two
# halves of that protection live in different files and can drift apart in one
# edit. REV-014.
UNCOMMITTABLE_DIRS = ("data", "logs", "_to_delete")


def check_vendor_bytes(fail, root=None):
    root = root or config.HERE
    print("[2] vendor bytes")
    bad = 0
    # SKIPPED BY THIS SCAN *AND* IGNORED BY GIT, OR THE SKIP IS A HOLE.
    #
    # Found by looking at a working tree rather than at the repository: a
    # `_chunks/` directory, holding a 388 MB vendor archive split into
    # extensionless 20 MB pieces so it could be moved between two machines,
    # existed on ONE of them and was not in `.gitignore`. `git add .` there
    # would have committed OECD and Hoberg-Phillips bytes into a public
    # repository whose hardest constraint is that it contains none. It was
    # caught because the pieces are oversized and this check does not read
    # `.gitignore` - but `data/` is skipped outright, and if its line ever
    # left `.gitignore` nothing at all would notice. REV-014.
    gi = os.path.join(root, ".gitignore")
    gitignore = open(gi, encoding="utf-8").read() if os.path.exists(gi) else ""
    for d in UNCOMMITTABLE_DIRS:
        if not re.search(rf"^\s*/?{re.escape(d)}/?\s*$", gitignore, re.M):
            bad += 1
            fail(f"{d}/ is skipped by this scan because its contents must "
                 f"never be published, and it is NOT in .gitignore. The scan "
                 f"cannot see what is in it and git will commit it - the two "
                 f"halves of one protection, and only one of them is there.")
    for p in candidate_files(root):
        r = rel(p, root)
        low = r.lower()
        if any(low.endswith(e) for e in VENDOR_EXT):
            fail(f"{r} has a vendor extension and is outside data/")
            bad += 1
        if os.path.getsize(p) > MAX_TRACKED_BYTES:
            fail(f"{r} is {os.path.getsize(p):,} bytes - too large to commit")
            bad += 1
        # A vendor data DICTIONARY is not vendor bytes by extension, and the
        # previous check could not see it: results/probe_wrds.json carried the
        # complete column roster of 19 Compustat and CRSP tables - 2,813 field
        # names, including all 949 of comp.funda - in a 66 KB committed file
        # that passed every rule above. That is S&P Global's data dictionary.
        # See DEF-023.
        # A 949-column CSV header is a data dictionary laid on its side, and
        # check [2] promised "JSON or CSV" while only ever opening JSON.
        if low.endswith(".csv"):
            try:
                with open(p, encoding="utf-8", errors="ignore") as fh:
                    header = next(csv.reader(fh), [])
            except OSError:
                header = []
            if len(header) > MAX_CSV_COLUMNS:
                fail(f"{r}: {len(header)} columns - a header that wide is a "
                     f"vendor field roster, not a summary table "
                     f"(e.g. {header[:4]})")
                bad += 1
            # SIDEWAYS. A roster written as one column of 949 ROWS has a
            # two-field header and defeats the width test entirely -
            # transposing a dictionary is one pandas call. A narrow file whose
            # first column is overwhelmingly short identifier-shaped strings
            # is the same object stood on end. REV-008.
            elif 1 <= len(header) <= 3:
                col = _first_column(p)
                idlike = [v for v in col if IDENT_RX.fullmatch(v)]
                if len(col) > MAX_COLUMN_ROWS and len(idlike) > 0.9 * len(col):
                    fail(f"{r}: {len(col)} rows of identifier-like values in a "
                         f"{len(header)}-column file - that is a vendor field "
                         f"roster transposed (e.g. {col[:4]})")
                    bad += 1
        if low.endswith(".json"):
            # Same hole as DEF-093 in check [9]: a `.json` that will not parse
            # was skipped, so the vendor-roster rules below could be defeated
            # by appending one byte. Verified: an identical file with a
            # trailing "%" produced 0 findings against 2.
            try:
                doc = json.loads(read_or_die(p))
            except ValueError as exc:
                fail(f"{r}: is not parseable JSON ({str(exc)[:60]}), so the "
                     f"vendor-roster rules could not read it")
                bad += 1
                continue
            except OSError:
                continue
            forgiven = sum(n for jp, n in _column_lists_sizes(doc)
                           if _allowed_path(jp, n) and not _is_public(jp))
            if forgiven > ALLOWED_TOTAL_BUDGET:
                fail(f"{r}: the allowlist forgives {forgiven:,} field names in "
                     f"this one file, over budget {ALLOWED_TOTAL_BUDGET:,}. "
                     f"Individually-legal lists still add up to a data "
                     f"dictionary; cut what is published or raise the budget "
                     f"deliberately.")
                bad += 1
            for jpath, n_keys, sample in _key_rosters(doc):
                if _allowed_path(jpath, n_keys) or _is_public(jpath):
                    continue
                fail(f"{r}: {jpath or '/'} has {n_keys} identifier-like KEYS - "
                     f"a roster is a roster whether the field names are the "
                     f"values or the keys (e.g. {sample})")
                bad += 1
            for jpath, n_names in _dictionary_nodes(doc):
                if _is_public(jpath):
                    continue
                fail(f"{r}: {jpath or '/'} holds {n_names} short strings - that "
                     f"is a vendor field roster, however it is chunked")
                bad += 1
            for jpath, lst in _column_lists(doc):
                # `_is_public` exempted the budget and the key-roster rule but
                # was never consulted here, so `/countries` - the one path the
                # file declares public - still failed as "a vendor data
                # dictionary". A rule that contradicts its own exemption is
                # the rule losing track of what it stands for. DEF-088.
                if _allowed_path(jpath, len(lst)) or _is_public(jpath):
                    continue
                fail(f"{r}: {jpath} is a list of {len(lst)} field names - that "
                     f"is a vendor data dictionary, not a summary "
                     f"(e.g. {lst[:4]})")
                bad += 1
    if not bad:
        print("    nothing vendor-shaped, oversized, or dictionary-like "
              "outside data/")


# ---------------------------------------------------------------------------
# 3. provenance
# ---------------------------------------------------------------------------

def check_provenance(fail, root=None):
    root = root or config.HERE
    print("[3] provenance")
    results_dir = os.path.join(root, "results")
    raw_dir = os.path.join(root, "data", "raw")
    if not os.path.isdir(results_dir):
        print("    no results/ directory")
        return
    n_seen = 0
    seen_dirs = set()
    for fn in sorted(os.listdir(results_dir)):
        if not (fn.startswith("manifest_raw_") and fn.endswith(".csv")):
            continue
        n_seen += 1
        rows = list(csv.DictReader(open(os.path.join(results_dir, fn),
                                        encoding="utf-8")))
        if not rows:
            fail(f"{fn} is empty")
            continue
        need = {"file", "bytes", "sha256", "url", "fetched_at", "acquired"}
        missing = need - set(rows[0])
        if missing:
            fail(f"{fn} is missing columns {sorted(missing)}")
            continue
        # RESOLVE THE GROUP BY TRYING THE DIRECTORY. The old rule
        # special-cased `manifest_raw_icio_*` and turned every other
        # underscore into a flat name, so `manifest_raw_wrds_returns.csv`
        # looked in `data/raw/wrds_returns/` - which does not exist. The
        # largest pull in the study was permanently "NOTHING VERIFIED", and
        # the message blamed absent data that was sitting on disk. DEF-076.
        stem = fn[len("manifest_raw_"):-len(".csv")]
        d = None
        for i in range(stem.count("_") + 1):
            cand = os.path.join(raw_dir, *(stem.replace("_", "/", i)).split("/"))
            if os.path.isdir(cand):
                d = cand
                break
        if d is None:
            d = os.path.join(raw_dir, stem)
        verified = skipped = hashed = 0
        for r in rows:
            # HASH THE FILE. The manifest is GENERATED FROM the sidecars
            # (download.write_manifest), so comparing the two is a tautology
            # under normal operation - it can only catch post-hoc corruption
            # of one copy. The printed line read as data integrity and was
            # not. Now the raw file itself is hashed when it is present.
            data = os.path.join(d, r["file"])
            if os.path.exists(data):
                if sha256(data) != r["sha256"]:
                    fail(f"{fn}: {r['file']} ON DISK does not match the hash "
                         f"the manifest records for it. The file changed "
                         f"after it was filed.")
                    continue
                hashed += 1
            side = data + ".meta.json"
            if not os.path.exists(side):
                skipped += 1
                continue
            m = json.load(open(side, encoding="utf-8"))
            if m.get("sha256") != r["sha256"]:
                fail(f"{fn}: {r['file']} hash disagrees with its sidecar")
            elif int(m.get("bytes", -1)) != int(r["bytes"]):
                fail(f"{fn}: {r['file']} size disagrees with its sidecar")
            else:
                verified += 1
        # THE OTHER DIRECTION. Everything above walks the MANIFEST and asks
        # the disk. Nothing walked the disk and asked the manifest, so a raw
        # file present with no manifest row was invisible to every check in
        # this repository - it could not fail a hash comparison it was never
        # part of. That is not hypothetical: `ingest_icio_manual.py` skipped
        # writing a provenance sidecar for a file that was already on disk,
        # `write_manifest` builds the manifest FROM the sidecars, and two ICIO
        # zips were filed with no provenance while the ingest printed a
        # success line and this check printed green. DEF-079.
        #
        # Absent data is not a finding: data/ is git-ignored and a fresh clone
        # has none of it. Only a file that IS on disk and IS NOT in the
        # manifest is.
        if os.path.isdir(d):
            listed = {r["file"] for r in rows}
            seen_dirs.add(os.path.abspath(d))
            stray = sorted(_raw_files(d) - listed)
            for f in stray:
                fail(f"{fn}: {f} is on disk in {rel(d, root)} with NO row in "
                     f"this manifest. It was filed without provenance - "
                     f"re-run the fetch or ingest script for its group, which "
                     f"writes the sidecar the manifest is built from.")
        # Say what was checked. The old line read "columns complete" whether it
        # had compared 8 hashes or 0, and on any fresh clone it is always 0
        # because data/ is git-ignored - so the reassuring line was strongest
        # exactly where the evidence was weakest.
        # "0 agree with their sidecar" MEANT "0 HAVE a sidecar", and read as
        # 0 of 36 agreeing - a line indistinguishable from 36 hash
        # disagreements, printed on a green run, for the study's largest raw
        # group. `skipped` counts rows whose sidecar is not on disk and was
        # computed and thrown away in this branch; a disagreement is a
        # `fail()` and can never reach this line at all. Saying which of the
        # two a zero is costs one clause, and this module has a bullet about
        # exactly that shape in `build_network_signal.py`. REV-012.
        # EVERY ZERO SAYS WHICH ZERO IT IS. The first version of this line
        # printed "{verified} agree with their sidecar" and meant "{verified}
        # HAVE one", so `0 agree` read as thirty-six disagreements on a green
        # run. The rewrite fixed the branch it was looking at and left two
        # more: `elif verified` dropped `skipped` entirely, and the final
        # `else` said "raw data not present" in the state where every file IS
        # present and every hash MISMATCHED, because a mismatch `fail()`s and
        # increments no counter. Three branches, one defect, fixed one at a
        # time across two rounds. Every branch names what it counted and what
        # it did not. REV-012.
        n_rows = len(rows)
        if hashed:
            note = f"{hashed} of {n_rows} RE-HASHED from disk"
            if verified:
                note += f", {verified} agree with their sidecar"
            if skipped:
                note += (f", {skipped} carry no sidecar to compare against"
                         if verified else
                         f"; {skipped} carry no sidecar, so no sidecar "
                         f"comparison was made (a disagreement FAILS above "
                         f"and never reaches this line)")
        elif verified:
            note = (f"{verified} of {n_rows} agree with their sidecar, but "
                    f"NONE was re-hashed from disk (the manifest is generated "
                    f"from the sidecars, so that comparison is "
                    f"near-tautological)")
            if skipped:
                note += f"; {skipped} carry no sidecar at all"
        elif skipped == n_rows:
            note = (f"columns complete; NOTHING VERIFIED - raw data not "
                    f"present, so {skipped} row(s) are unchecked")
        else:
            note = (f"columns complete; nothing was re-hashed and nothing "
                    f"agreed with a sidecar. {skipped} of {n_rows} row(s) "
                    f"have no sidecar; the rest are accounted for by the "
                    f"FAIL line(s) above")
        print(f"    {fn}: {len(rows)} files, {note}")
    # A GROUP WITH NO MANIFEST AT ALL is the case the reverse rule above
    # cannot reach: it walks the manifests and asks the disk, so a directory
    # of raw files that no manifest mentions is invisible to both directions.
    # That is precisely how a hand-filed download escapes - DEF-079 filed two
    # zips into a directory that DID have a manifest and was caught; the same
    # mistake one directory over would not have been. REV-008.
    if os.path.isdir(raw_dir):
        for dirpath, dirs, names in os.walk(raw_dir):
            # NO DOT-PRUNE HERE. `.staging`, `.cache` and `.tmp` are names a
            # fetch script or a person would pick, and pruning them made the
            # whole reverse rule optional: `data/raw/.staging/funda_2024.dta`
            # produced zero findings while the same file one directory over
            # was caught. Pruning dot-directories is a source-tree habit; this
            # walk is over vendor data. DEF-088.
            dirs[:] = [x for x in dirs if x != "__pycache__"]
            files = _raw_files(dirpath)
            if not files or os.path.abspath(dirpath) in seen_dirs:
                continue
            # A MARKER, NOT A DIRECTORY NAME. The test suite synthesises ICIO
            # zips into the real raw tree because the parser's directory
            # convention is part of what it tests. Exempting a directory
            # CALLED "TEST" would exempt anything anyone named that; a marker
            # file can only be written on purpose, and no fetch or ingest
            # script writes one. The exemption is reported rather than silent.
            if os.path.exists(os.path.join(dirpath, FIXTURE_MARKER)):
                # NAMED, not counted. A bare count reads identically whether
                # the directory holds four synthesised ICIO zips or a real
                # Compustat extract someone dropped a marker into. DEF-088.
                print(f"    {rel(dirpath, root)}: {len(files)} file(s) marked "
                      f"as test fixtures by {FIXTURE_MARKER}, not manifested: "
                      f"{', '.join(sorted(files)[:6])}"
                      + (" ..." if len(files) > 6 else ""))
                continue
            fail(f"{rel(dirpath, root)} holds {len(files)} raw file(s) and no "
                 f"manifest lists them. A group with no manifest is invisible "
                 f"to every provenance rule in this checker - run its fetch "
                 f"or ingest script, which writes one "
                 f"(e.g. {sorted(files)[:2]}).")
    if not n_seen:
        print("    no raw manifests found")


# ---------------------------------------------------------------------------
# 4. script hashes
# ---------------------------------------------------------------------------

# Hashed alongside the code. `naics_to_icio.csv` decides every firm's industry
# and is GENERATED, so a silent edit or a stale copy is exactly as damaging as
# a code change and was covered by nothing: check [4] hashed only `.py`, and
# check [3] reads only `manifest_raw_*`. The other three are hand-maintained
# and equally load-bearing.
SKIP_DIRS = {".git", "__pycache__", "data", "logs", "_to_delete",
             ".venv", "venv", ".ipynb_checkpoints", "node_modules"}

HASHED_DATA = (
    "src/linkage/reference/naics_to_icio.csv",
    # sibling of naics_to_icio.csv: generated by build_sic_map.py, read by
    # build_pit_panel.py, and one line short of this tuple until DEF-076.
    "src/linkage/reference/sic_to_icio.csv",
    "src/linkage/reference/icio_countries.csv",
    "src/linkage/reference/icio_industries.csv",
    "src/segments/region_crosswalk.csv",
    # Decides WHICH vendor files get downloaded and what byte count each is
    # checked against, and carries the release dates the vintage store
    # resolves on. Edited by hand, read by fetch_icio.py and
    # ingest_icio_manual.py, and hashed by nothing until REV-008.
    "src/fetch/icio_urls.json",
    # The exhibit's HTML shell. `build_exhibit.py` fills it in and OVERWRITES
    # `exhibit_segment_geography.html`, which is committed - so this file
    # decides the content of a committed artefact exactly the way the four
    # reference tables above decide the content of a committed panel, and it
    # is the argument this tuple already makes for `region_crosswalk.csv` and
    # `icio_urls.json`. It was the one load-bearing input in the segments
    # layer outside check [4]. REV-012.
    "src/segments/exhibit_template.html",
)


def _hash_rows(root):
    rows = []
    for name in HASHED_DATA:
        p = os.path.join(root, *name.split("/"))
        if os.path.exists(p):
            rows.append({"script": name, "bytes": str(os.path.getsize(p)),
                         "sha256": sha256(p)})
    # The .ps1 drivers ARE the pipeline - they decide which script runs with
    # which arguments - and none of them was hashed.
    #
    # WALK, DO NOT LIST. `os.listdir(root)` sees root-level files only, so a
    # `.ps1` in a subdirectory was unhashed, and a `.py` at the REPOSITORY
    # ROOT was hashed by nothing and linted by nothing - the two scopes here
    # were `src` and `tests` and the .ps1 scope was `root`, and between them
    # they left the root's own Python and every nested driver uncovered.
    # REV-008.
    seen = set()
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for fn in sorted(files):
            if not fn.endswith((".py", ".ps1")):
                continue
            p = os.path.join(dirpath, fn)
            r = rel(p, root)
            if r in seen:
                continue
            seen.add(r)
            rows.append({"script": r, "bytes": str(os.path.getsize(p)),
                         "sha256": sha256(p)})
    return sorted(rows, key=lambda r: r["script"])


def check_script_hashes(fail, root=None, update=False):
    """Compare, do not regenerate.

    The old version walked src/, hashed everything, overwrote the manifest, and
    never read the committed file. Its only possible failure was an empty src/.
    Appending a byte to any module and running the gate silently rewrote the
    hash into agreement - so the docstring's promise, that a committed result
    can be tied to the exact code that made it, was not implemented by the code
    that claimed to implement it. See DEF-024.
    """
    root = root or config.HERE
    print("[4] script hashes")
    out = os.path.join(root, "results", "manifest_scripts.csv")
    rows = _hash_rows(root)
    if not rows:
        fail("no scripts found to hash")
        return
    if not update and not os.path.exists(out):
        fail("results/manifest_scripts.csv is missing. Deleting the artefact "
             "was the one way left to make this check regenerate instead of "
             "compare - run --update deliberately if that is what you want.")
        return
    if update:
        # `--update` IS SCOPED TO THIS CHECK IN ITS HELP TEXT AND WAS NOT IN
        # ITS EFFECT. Check [5] proves the test suite has not been retired by
        # comparing `tests/test_*.py` on disk against the rows in this same
        # manifest - so regenerating the manifest from disk deleted the
        # evidence, and the one flag documented as "rewrite the script hashes"
        # silently switched off the suite-retirement guard. Demonstrated: rename
        # the 82-test file out of the glob, drop in a three-test stub, run the
        # gate -> "The suite cannot be retired by renaming it"; run `--update`;
        # run the gate again -> "test_smoke.py: 3/3 passed", green. That is
        # DEF-076 verbatim, re-enabled by a flag pointed somewhere else.
        # `--update` is a deliberate act about CODE CHANGING, not about a test
        # file disappearing, so it now refuses the second. DEF-093.
        if os.path.exists(out):
            was = {r["script"]
                   for r in csv.DictReader(open(out, encoding="utf-8"))
                   if r["script"].startswith("tests/")
                   and os.path.basename(r["script"]).startswith("test_")}
            gone = sorted(was - {r["script"] for r in rows})
            if gone:
                fail(f"--update REFUSED: test file(s) {gone} are in the "
                     f"manifest and no longer on disk under that name. "
                     f"Rewriting the manifest is how a renamed test suite "
                     f"stops being missed; restore them, or delete their rows "
                     f"by hand and say why in APPENDIX_process.md.")
                return
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=["script", "bytes", "sha256"])
            w.writeheader()
            w.writerows(rows)
        print(f"    WROTE {len(rows)} script hashes (--update)")
        return
    have = {r["script"]: r for r in csv.DictReader(open(out, encoding="utf-8"))}
    want = {r["script"]: r for r in rows}
    drift = []
    for name in sorted(set(have) | set(want)):
        if name not in have:
            drift.append(f"{name} is not in the manifest")
        elif name not in want:
            drift.append(f"{name} is in the manifest but not on disk")
        elif have[name]["sha256"] != want[name]["sha256"]:
            drift.append(f"{name} hash changed "
                         f"({have[name]['sha256'][:12]} -> "
                         f"{want[name]['sha256'][:12]})")
    if drift:
        for d in drift:
            fail(f"manifest_scripts.csv: {d}")
        fail("code has changed since the manifest was written. Re-run any "
             "affected result, then `python src/check_repo.py --update`.")
    else:
        print(f"    {len(rows)} scripts match manifest_scripts.csv")


# ---------------------------------------------------------------------------
# 5. tests
# ---------------------------------------------------------------------------

SUMMARY_RX = re.compile(r"^(\d+)/(\d+) passed\s*$", re.M)


def check_tests(fail, root=None):
    """(See also the file-set guard at the end: renaming the suite out of the
    `test_*.py` glob and dropping in a stub made 66 tests vanish and printed
    `3/3 passed`.)"""
    root = root or config.HERE
    print("[5] tests")
    tdir = os.path.join(root, "tests")
    files = sorted(f for f in os.listdir(tdir)
                   if f.startswith("test_") and f.endswith(".py")) \
        if os.path.isdir(tdir) else []
    if not files:
        fail("no tests/test_*.py found")
        return
    # THE SUITE MUST STILL BE THE SUITE. Renaming tests/test_icio_structure.py
    # out of the glob and dropping in a three-line stub produced "[5]
    # test_smoke.py: 3/3 passed" and a green gate - 68 tests vanished and the
    # only complaint came from an unrelated count. manifest_scripts.csv already
    # records every test file; requiring each of them to still be present and
    # still be run costs four lines. See DEF-076.
    mp = os.path.join(root, "results", "manifest_scripts.csv")
    if os.path.exists(mp):
        known = {os.path.basename(r["script"])
                 for r in csv.DictReader(open(mp, encoding="utf-8"))
                 if r["script"].startswith("tests/")
                 and os.path.basename(r["script"]).startswith("test_")}
        gone = sorted(known - set(files))
        if gone:
            fail(f"test file(s) in manifest_scripts.csv no longer present or "
                 f"no longer named test_*.py: {gone}. The suite cannot be "
                 f"retired by renaming it.")
    for fn in files:
        try:
            r = subprocess.run([sys.executable, os.path.join(tdir, fn)],
                               capture_output=True, text=True, cwd=root,
                               timeout=TEST_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            fail(f"{fn} did not finish within {TEST_TIMEOUT_S}s")
            continue
        m = SUMMARY_RX.search(r.stdout or "")
        if r.returncode != 0:
            # stderr, not stdout, is where an import error goes; the old check
            # printed "(no output)" and threw the traceback away.
            tail = ((r.stderr or "").strip().splitlines()
                    or (r.stdout or "").strip().splitlines() or ["(no output)"])
            fail(f"{fn} does not pass: {tail[-1][:200]}")
        elif not m:
            fail(f"{fn} exited 0 but printed no 'N/N passed' summary - it may "
                 f"have aborted early (a bare sys.exit(0) inside a test does "
                 f"exactly this)")
        elif m.group(1) != m.group(2):
            fail(f"{fn}: {m.group(0)}")
        elif int(m.group(2)) < 1:
            fail(f"{fn}: reported '{m.group(0)}' - a suite that ran no tests "
                 f"is not a passing suite")
        else:
            # The summary is output from the thing under test, so it is a
            # claim, not evidence. Two hollow files - one that just prints
            # "99/99 passed", one that defines a failing test and never calls
            # it - both passed. Count the per-test result lines and require
            # them to account for the summary.
            seen = sum(1 for ln in (r.stdout or "").splitlines()
                       if ln.strip().startswith(("PASS ", "FAIL ")))
            if seen != int(m.group(2)):
                fail(f"{fn}: summary claims {m.group(0)} but only {seen} "
                     f"per-test result line(s) were printed")
            else:
                print(f"    {fn}: {m.group(0)}")


# ---------------------------------------------------------------------------
# 8. documented inventory
# ---------------------------------------------------------------------------

INVENTORY_RX = re.compile(
    r"`(src/[a-z_]+/|tests/[a-z_.]+|results/)`?\s*\((\d[\d,]*)\s+"
    r"(modules?|tests?|artefacts?|files?)\)")

# HOW MANY CLAIMS THE PARAGRAPH IS SUPPOSED TO CARRY.
# `checked == 0` below catches the paragraph vanishing. Nothing caught a
# SINGLE claim being edited into a shape `INVENTORY_RX` no longer matches,
# which is what actually happens - a clause gets appended inside the
# parentheses and the claim stops parsing while still reading as a claim.
# Demonstrated live in REV-012: "`results/` (33 artefacts)" was edited to
# "`results/` (33 artefacts, including `results/variants/`)", the checked
# count went 6 -> 5, and this check printed its green line. The count is the
# only thing that moved, and nothing was watching it - which is DEF-055's own
# finding ("a number that must be hand-maintained will drift") applied to the
# check written to close DEF-055. A floor makes dropping a claim a deliberate
# edit to this line rather than a side effect of rewriting a sentence.
# REV-012.
INVENTORY_MIN = 6

# NUMBERS QUOTED IN PROSE THAT ALREADY LIVE IN AN ARTEFACT.
#
# DEF-055 made the inventory paragraph checkable because a hand-maintained
# count drifts. It drifted again, somewhere `INVENTORY_RX` cannot see: README
# said tests/verify_estimators.py "reports **14 passing, 0 failing**" and "The
# six known-answer cases need no data at all" against an artefact that said 17
# and 8. Both sentences were true when written. Neither is an inventory of
# files, so check [8] could not see them; check [11] requires the artefact's
# field to EXIST and does not care what any document says about it; check [6]
# resolves defect citations, not quantities. Three checks over the same two
# numbers and none of them was looking.
#
# The rule this repository keeps rediscovering is: either stop writing the
# number down, or make it checkable. These are written down, so:
#
#   (document, regex with ONE capturing group, artefact, json path, what it is)
#
# The regex must be anchored on enough surrounding prose that it cannot match
# a different sentence, and a pattern that matches NOTHING fails - a claim
# edited into a shape this cannot parse is exactly the REV-012 failure this
# roster exists downstream of. REV-013 / DEF-099.
# `decimals` is None for an integer claim, or the number of decimal places
# the prose prints - the artefact value is rounded to that many places before
# comparison, because "0.024" and 0.0239880059970015 are the same claim and
# "0.055" is not.
DOCUMENTED_NUMBERS = (
    ("README.md", r"reports \*\*(\d[\d,]*) passing, \d[\d,]* failing\*\*",
     "estimator_verification.json", "n_pass",
     "legs of tests/verify_estimators.py that pass", None),
    ("README.md", r"reports \*\*\d[\d,]* passing, (\d[\d,]*) failing\*\*",
     "estimator_verification.json", "n_fail",
     "legs of tests/verify_estimators.py that fail", None),
    ("README.md", r"The (\d[\d,]*) known-answer cases need no data",
     "estimator_verification.json", "n_known_answer",
     "known-answer cases, which need no committed panel", None),

    # THE BREAK-TEST TABLE, EVERY CELL OF IT. This roster exists because that
    # table stood for a revision reporting the pre-correction p-values -
    # concluding "sup-Wald does not reject" two sections above a paragraph
    # saying the p had moved to 0.024 - and eleven checks, 116 tests and six
    # audit rounds went past it. Check [11] required `tests/.../p` to EXIST
    # and be a number; nothing asked what the prose said about it. DEF-099.
    ("README.md", r"\| all cells \| 9\.32 \| \*\*(0\.\d+)\*\* \|",
     "break_test.json", "tests/foi_do, all cells/p",
     "the sup-Wald p for all cells, imposed null", 3),
    ("README.md", r"\| all cells \| 9\.32 \| \*\*0\.\d+\*\* \| (0\.\d+) \|",
     "break_test.json", "tests/foi_do, all cells/p_unimposed",
     "the sup-Wald p for all cells, unimposed null", 3),
    ("README.md", r"\| core cells \| 8\.61 \| \*\*(0\.\d+)\*\* \|",
     "break_test.json", "tests/foi_do, core cells/p",
     "the sup-Wald p for core cells, imposed null", 3),
    ("README.md", r"\| shuffled control \| 1\.46 \| (0\.\d+) \|",
     "break_test.json", "tests/foi_do SHUFFLED/p",
     "the sup-Wald p for the shuffled control", 3),
    ("README.md", r"\| `foi_up` control \| 5\.35 \| (0\.\d+) \|",
     "break_test.json", "tests/foi_up, all cells/p",
     "the sup-Wald p for the foi_up control", 3),

    # THE TWO NUMBERS THE STUDY'S CONCLUSION IS. Both were wrong in this file
    # at some point in REV-013 - the two-way pair twice, from two different
    # estimator defects, and once more as a stale quotation four sections
    # from where it was corrected.
    ("README.md",
     r"did last month predicts it\nat \*\*(0\.\d+), t \d\.\d+\*\*",
     "variants/l1_given_l0__country_fe=True.json",
     "pooled/coefs[name=foi_do]/mean",
     "the headline customer coefficient under the country effect", 4),
    ("README.md",
     r"did last month predicts it\nat \*\*0\.\d+, t (\d\.\d+)\*\*",
     "variants/l1_given_l0__country_fe=True.json",
     "pooled/coefs[name=foi_do]/t",
     "its t-statistic", 2),
    ("README.md", r"the coefficient falls to \*\*(0\.\d+) at t \d\.\d+\*\*",
     "variants/l1_given_l0__country_fe=True__industry_fe=True.json",
     "pooled/coefs[name=foi_do]/mean",
     "the customer coefficient with sector absorbed, in dollars", 4),
    ("README.md",
     r"the coefficient falls to \*\*0\.\d+ at t (\d\.\d+)\*\*",
     "variants/l1_given_l0__country_fe=True__industry_fe=True.json",
     "pooled/coefs[name=foi_do]/t",
     "its t-statistic", 2),

    # THE LOCAL-CURRENCY HEADLINE. The whole lead now turns on a pair of
    # numbers either side of 1.96, so both halves of that pair are read back
    # out of the artefact - and so is the shared-row count they are computed
    # on, because "on the same rows" is the claim that makes the comparison
    # mean anything. REV-013.
    ("README.md",
     r"cell-months the two panels share it is \*\*(0\.\d+) at t \d\.\d+\*\*",
     "numeraire_comparison.json",
     "regimes/fe_industry_fe/local_same/foi_do/mean",
     "the local-currency coefficient on the shared rows", 4),
    ("README.md",
     r"cell-months the two panels share it is \*\*0\.\d+ at t (\d\.\d+)\*\*",
     "numeraire_comparison.json",
     "regimes/fe_industry_fe/local_same/foi_do/t",
     "its t-statistic", 2),
    ("README.md", r"and on the (\d[\d,]*)\ncell-months the two panels share",
     "numeraire_comparison.json", "regimes/fe_industry_fe/n_common",
     "the cell-months the two panels share", None),
    ("README.md",
     r"\| country . month \*\*\+ industry . month\*\* \| \+0\.\d+ "
     r"\(\*\*t (\d\.\d+)\*\*\) \| \+0\.\d+ \(\*\*t \d\.\d+\*\*\)",
     "numeraire_comparison.json",
     "regimes/fe_industry_fe/usd_same/foi_do/t",
     "the dollar coefficient on the shared rows", 2),

    # AND THE CRISIS SECTION'S LOAD-BEARING CELLS.
    ("README.md",
     r"\| excluding named windows \| 243 \| \+0\.\d+ \(t (\d\.\d+)\)",
     "crisis_conditioning.json", "specs/fe/excluding_crises/t",
     "the country-effect coefficient outside the named crisis windows", 2),
    ("README.md",
     r"\| excluding named windows \| 243 \| \+0\.\d+ \(t \d\.\d+\) \| "
     r"\*\*\+0\.\d+ \(t (\d\.\d+)\)\*\*",
     "crisis_conditioning.json",
     "specs/fe_industry_fe/excluding_crises/t",
     "the two-way coefficient outside the named crisis windows", 2),
    ("README.md",
     r"\*\*crisis . calm, differenced\*\* \| 347 \| \*\*\+0\.\d+ "
     r"\(t (\d\.\d+)\)\*\*",
     "crisis_conditioning.json",
     "specs/fe/crisis_contrast/crisis_minus_calm/t",
     "the differenced crisis contrast under the country effect", 2),
    ("README.md", r"Q1 to Q5 spans (\d\.\d+) standard deviations",
     "crisis_conditioning.json", "specs/fe/dispersion_span_in_sd",
     "the Q1-to-Q5 distance in standard deviations", 2),
    ("README.md",
     r"It moves the excluding-crises t from (\d\.\d+) to \d\.\d+",
     "crisis_conditioning.json",
     "specs/fe/gap_correction/excluding_crises_t_array_distance",
     "what an array-distance HAC would have reported", 2),
    ("README.md",
     r"the quintile t-statistics by up to (\d\.\d+)",
     "crisis_conditioning.json",
     "specs/fe/gap_correction/max_abs_quintile_t_shift",
     "the largest quintile t-statistic shift the gap correction makes", 2),

    # THE SWEEP AND FAMILY COUNTS, ADDED AFTER THEY DRIFTED.
    #
    # Putting the two local-currency specifications into `SPECS` widened the
    # bandwidth sweep from 372 t-statistics to 456, the flip count from 31 to
    # 35, the F5 family from 409 tests to 512 and the Romano-Wolf family from
    # 46 hypotheses to 62 - and README went on quoting the old numbers,
    # because a roster of 19 covered the coefficients and not the counts. Six
    # stale numbers in one file from one change to one list. They are read
    # back out of the artefacts now. REV-013.
    ("README.md", r"That is \*\*(\d[\d,]*) t-statistics\*\* over",
     "nw_lag_sweep.json", "n_t_statistics_swept",
     "t-statistics the bandwidth sweep covers", None),
    ("README.md", r"\*\*(\d[\d,]*) verdicts\*\* change somewhere",
     "nw_lag_sweep.json", "n_flips",
     "verdicts that change somewhere on the bandwidth grid", None),
    ("README.md",
     r"applied jointly\nto all \*\*(\d[\d,]*) hypotheses\*\*",
     "multiple_testing.json", "romano_wolf/n_hypotheses",
     "hypotheses in the Romano-Wolf family", None),
    ("README.md",
     r"\*\*(\d[\d,]*) of the \d[\d,]*\*\* are\n?\s*significant raw",
     "multiple_testing.json", "romano_wolf/n_significant_raw",
     "Romano-Wolf hypotheses significant before adjustment", None),
    ("README.md",
     r"\| F5 \+ placebo channels and L0 controls \| (\d[\d,]*) \|",
     "multiple_testing.json",
     "families/F5 + placebo channels and L0 controls/m",
     "tests in the widest multiplicity family", None),

    # AND THE ASYMMETRY THE STUDY LED WITH FOR FIVE REVISIONS.
    ("README.md", r"\| country . month \| \+0\.0350 \| (\d\.\d+) \|",
     "variants/l1_given_l0__country_fe=True.json",
     "channel_contrasts/foi/t",
     "the down-minus-up contrast under the country effect", 2),
    # THE CAPITALISATION-FREE TABLE, EVERY CELL OF IT, AND THE COVERAGE ROWS
    # BENEATH THE TNIC ONE. Both blocks were prose quoting an artefact, and
    # both blocks were WRONG in REV-013 - the first because the run behind it
    # was half value-weighted, the second because its denominator counted
    # gvkeys outside the study window. COVERAGE_REPO required the artefact
    # fields to EXIST and nothing asked what README said they were, which is
    # DEF-099's exact shape one table along. REV-014.
    ("README.md",
     r"\| \*\*equal-weighted, both sides\*\* \| \+(0\.\d+) \(\*\*t \d\.\d+\*\*\)",
     "variants/l1_given_l0__country_fe=True__weighting=ew.json",
     "pooled/coefs[name=foi_do]/mean",
     "foi_do, equal weights on both sides, country effect", 4),
    ("README.md",
     r"\| \*\*equal-weighted, both sides\*\* \| \+0\.\d+ \(\*\*t (\d\.\d+)\*\*\)",
     "variants/l1_given_l0__country_fe=True__weighting=ew.json",
     "pooled/coefs[name=foi_do]/t",
     "the t on foi_do, equal weights, country effect", 2),
    ("README.md",
     r"\| \*\*equal-weighted, both sides\*\* \|[^|]*\| \+(0\.\d+) "
     r"\(\*\*t \d\.\d+\*\*\) \|",
     "variants/l1_given_l0__country_fe=True__industry_fe=True"
     "__weighting=ew.json", "pooled/coefs[name=foi_do]/mean",
     "foi_do, equal weights on both sides, two-way effect", 4),
    ("README.md",
     r"\| \*\*equal-weighted, both sides\*\* \|[^|]*\| \+0\.\d+ "
     r"\(\*\*t (\d\.\d+)\*\*\) \|",
     "variants/l1_given_l0__country_fe=True__industry_fe=True"
     "__weighting=ew.json", "pooled/coefs[name=foi_do]/t",
     "the t on foi_do, equal weights, two-way effect", 2),
    ("README.md",
     r"it reaches \*\*\+0\.\d+, t (\d\.\d+)\*\*\s+equal-weighted",
     "variants/l1_given_l0__country_fe=True__weighting=ew.json",
     "pooled/coefs[name=foi_up]/t",
     "the t on foi_up, equal weights, country effect", 2),
    ("README.md",
     r"\| of those, visible to TNIC-3 \| \*\*([\d,]+)\*\*",
     "tnic_horse_race.json", "coverage/study_firms_in_tnic",
     "study firms TNIC-3 can see, on the repaired basis", None),
    ("README.md",
     r"\| of those covered firms, US \| ([\d,]+) ",
     "tnic_horse_race.json", "coverage/covered_firms_by_country/USA",
     "covered study firms registered in the United States", None),
    ("README.md",
     r"\*\*same ([\d,]+) cell-months\*\* with and without",
     "tnic_horse_race.json", "signal/rows_common",
     "the cell-months the TNIC race runs on", None),
    ("README.md",
     r"\| without the rival return \| \+(0\.\d+) \(t \d\.\d+\) \| — \|",
     "tnic_horse_race.json", "race/without_tnic/foi_do/mean",
     "foi_do on the TNIC-covered rows, no rival return", 4),
    ("README.md",
     r"\| with it \| \+0\.\d+ \(t \d\.\d+\) \| \+(0\.\d+) \(t \d\.\d+\) \|",
     "tnic_horse_race.json", "race/with_tnic/tnic_lag/mean",
     "the similarity-weighted rival return's coefficient", 4),
    # THE DISPERSION PAIR, which REV-014 typed in from a printed table while
    # writing the entry about claims whose code does not support them. It is
    # an artefact field now (`signal_dispersion`), and these two entries are
    # what stop it becoming a transcription again.
    ("README.md",
     r"`foi_do` moves from \*\*(0\.\d+)\*\*\s+value-weighted",
     "variants/l1_given_l0__country_fe=True.json",
     "signal_dispersion/foi_do",
     "the value-weighted foi_do signal's cross-sectional dispersion", 5),
    ("README.md",
     r"value-weighted to \*\*(0\.\d+)\*\*\s+equal-weighted",
     "variants/l1_given_l0__country_fe=True__weighting=ew.json",
     "signal_dispersion/foi_do",
     "the equal-weighted foi_do signal's cross-sectional dispersion", 5),
    ("README.md",
     r"in dollars to \*\*(0\.\d+)\*\* in local\s+currency",
     "variants/l1_given_l0__country_fe=True__numeraire=local.json",
     "signal_dispersion/foi_do",
     "the local-currency foi_do signal's cross-sectional dispersion", 5),
)


def check_documented_numbers(fail, root):
    """Every entry of DOCUMENTED_NUMBERS, against the artefact it names.

    IT IS ITS OWN `check_*` AND ITS CASES ARE REGISTERED AGAINST IT, not
    against `check_inventory` which calls it. That is not tidiness. The
    rule-deletion sweep attributes each `fail()` site to the nearest
    preceding `def check_*` and runs `--self-test-check <that name>`; cases
    filed under the CALLER are invisible to it, so every rule here would have
    been reported NOT MEASURED while the full suite caught it. The sweep's
    equivalence guard - six real sites run both ways before it reports
    anything - is what said so, on its first run after the crash that had
    been hiding every disagreement. REV-013.
    """
    checked = 0
    for doc, rx, art, path, what, decimals in DOCUMENTED_NUMBERS:
        dp = os.path.join(root, doc)
        ap = os.path.join(root, "results", *art.split("/"))
        if not os.path.exists(dp):
            fail(f"DOCUMENTED_NUMBERS names {doc}, which does not exist.")
            continue
        if not os.path.exists(ap):
            fail(f"{doc}: quotes a number from results/{art}, and that "
                 f"artefact is not on disk. A prose claim whose source is "
                 f"gone is not a claim that passed.")
            continue
        m = re.search(rx, open(dp, encoding="utf-8").read())
        if not m:
            fail(f"{doc}: the sentence quoting {what} no longer matches its "
                 f"pattern. Either the claim was deleted - in which case "
                 f"remove its DOCUMENTED_NUMBERS entry - or it was reworded "
                 f"into a shape this cannot read, which is how REV-012's "
                 f"inventory claim stopped being checked while still reading "
                 f"as a claim.")
            continue
        # THE ROSTER IS DATA, AND DATA IS NOT TRUSTED.
        #
        # Every line below turns a malformed entry into a FINDING. The first
        # version turned each of them into a TRACEBACK, and a traceback here
        # does not fail one check - it kills `main()` partway through check
        # [8], so checks [9], [10] and [11] never run and no findings list is
        # printed at all. A roster explicitly designed to be extended, one
        # line at a time, by someone adding a number to a document, whose
        # every mistake takes the gate down with it. This file complains
        # about exactly that failure mode in two other places. REV-013.
        if m.re.groups != 1:
            fail(f"DOCUMENTED_NUMBERS: the pattern for {what} in {doc} has "
                 f"{m.re.groups} capturing group(s); it must have exactly "
                 f"one, around the number.")
            continue
        raw = (m.group(1) or "").replace(",", "").strip()
        try:
            claimed = int(raw) if decimals is None else float(raw)
        except ValueError:
            fail(f"DOCUMENTED_NUMBERS: the pattern for {what} in {doc} "
                 f"captured {raw!r}, which is not a number. The capturing "
                 f"group must be around the digits.")
            continue
        blob = json.load(open(ap, encoding="utf-8"))
        # THE SAME RESOLVER CHECK [11] USES, not a second one. Two of these
        # paths need its `coefs[name=foi_do]` selector, and a path language
        # implemented twice is one edit away from disagreeing with itself -
        # which is DEF-078's finding and this repository's most repeated one.
        ok, cur, _stopped = resolve_json_path(blob, path)
        if not ok or cur is None:
            fail(f"{doc}: quotes {what} from results/{art} at `{path}`, and "
                 f"that path is not in the artefact.")
            continue
        # AND NEITHER IS THE ARTEFACT. `_reportable` is the predicate check
        # [11] already uses for exactly this question - is this a value a
        # reader can use - and it rejects bools, strings, lists, NaN and
        # inf. Not using it here meant `int(cur)` accepted `false` as 0 and
        # `"20"` as 20 (a field whose TYPE had changed passed silently),
        # truncated 20.7 to 20, and raised on NaN, inf and a string that is
        # not a number - crashing the gate instead of reporting it.
        if not _reportable(cur, "number"):
            fail(f"{doc}: quotes {what} from results/{art} at `{path}`, and "
                 f"that field holds {cur!r} - not a finite number. A prose "
                 f"claim cannot be checked against it.")
            continue
        if decimals is None and float(cur) != int(float(cur)):
            fail(f"{doc}: quotes {what} as a whole number, and results/{art} "
                 f"at `{path}` holds {cur!r}. Truncating it to compare would "
                 f"let a wrong value pass; give the entry a decimal place "
                 f"count instead.")
            continue
        # HALF A UNIT IN THE LAST PLACE, NOT `round()` THEN `!=`.
        # Python rounds half to even and a person writing prose rounds half
        # up, so an artefact value of exactly 3.125 quoted as "3.13" was
        # reported as drift by a check whose entire purpose is to catch real
        # drift. Comparing against the interval the printed digits denote
        # accepts either convention and rejects everything else.
        if decimals is None:
            ok_val = int(float(cur)) == claimed
            got = int(float(cur))
        else:
            tol = 0.5 * (10.0 ** -decimals) + 1e-12
            ok_val = abs(float(cur) - claimed) <= tol
            got = round(float(cur), decimals)
        if not ok_val:
            # THE FIELD IS NAMED. Without `{path}` the finding says only
            # that a document and an artefact disagree about "legs that
            # pass", which is not enough for a reader to go and look - and
            # not enough for the self-test to require either: the planted
            # case for this branch could not assert that the finding named
            # the field it was about, and so it MISSED while the branch
            # beside it passed. Found by running the self-test, which is the
            # point of running it.
            fail(f"{doc}: says {claimed} for {what}; results/{art} at "
                 f"`{path}` says {got}. The prose was true when written "
                 f"and the artefact moved under it - DEF-055, one document "
                 f"over.")
            continue
        checked += 1
    return checked



def _check_name(fn):
    """The name of a check, whether or not it arrives wrapped."""
    return getattr(fn, "__name__", None) or getattr(
        getattr(fn, "func", None), "__name__", "")


def check_inventory(fail, root=None):
    """"`src/fetch/` (9 modules)" has to still be nine.

    DEF-055. One paragraph of PROPOSAL.md counts what the repository contains.
    It has gone stale THREE times: REV-002 flagged it, REV-005 rewrote it and
    dated the rewrite, and it was wrong again within a day - `src/fetch/` 9 to
    10, `src/linkage/` 7 to 8, results 19 to 21, tests 28 to 29. Every one of
    those was correct when written.

    A number that must be hand-maintained will drift, and the answer is not to
    be more careful. Either stop writing it down or make it checkable; this is
    the second option, and it costs six lines.
    """
    root = root or config.HERE
    print("[8] documented inventory")
    checked = bad = 0
    quoted = check_documented_numbers(fail, root)
    for doc in ("README.md", "PROPOSAL.md"):
        dp = os.path.join(root, doc)
        if not os.path.exists(dp):
            continue
        text = open(dp, encoding="utf-8").read()
        for m in INVENTORY_RX.finditer(text):
            where, claimed, unit = m.group(1), int(m.group(2).replace(",", "")), m.group(3)
            target = os.path.join(root, *where.rstrip("/").split("/"))
            if not os.path.exists(target):
                # DROPPED, not failed, was the old behaviour: `checked`
                # silently decreased and the green line still printed. Renaming
                # a directory - or the test file - made its claim unverifiable
                # and the check said nothing.
                bad += 1
                fail(f"{doc}: claims `{where}` has {claimed} {unit}, and "
                     f"{where} does not exist. A claim whose target is gone "
                     f"is not a claim that passed.")
                continue
            if unit.startswith("test"):
                actual = len(re.findall(r"^\s*def (test_\w+)",
                                        open(target, encoding="utf-8").read(), re.M))
            elif os.path.isdir(target):
                actual = len([f for f in os.listdir(target)
                              if f.endswith(".py")]) if unit.startswith("module") \
                    else len(os.listdir(target))
            else:
                # SILENTLY DROPPED was the old behaviour for a target that
                # exists but is neither a test file nor a directory - a claim
                # about a FILE ("`results/x.json` has 40 entries") vanished
                # from the count and the green line still printed. The same
                # hole DEF-055 was opened to close, one branch further down.
                bad += 1
                fail(f"{doc}: claims `{where}` has {claimed} {unit}, but "
                     f"{where} is a file this check does not know how to "
                     f"count. Either count it here or stop writing the "
                     f"number down - an unverifiable claim is the thing this "
                     f"check exists to prevent.")
                continue
            checked += 1
            if actual != claimed:
                bad += 1
                fail(f"{doc}: says `{where}` has {claimed} {unit}, actual "
                     f"{actual}. See DEF-055 - this paragraph has gone stale "
                     f"three times; the number is now checked, so update it.")
    if checked == 0 and not bad:
        fail("no documented count was checked at all. Either the inventory "
             "paragraph is gone from README.md and PROPOSAL.md, or its "
             "format changed and the pattern no longer matches it - both "
             "are the check silently covering nothing.")
    elif checked < INVENTORY_MIN:
        bad += 1
        fail(f"only {checked} documented count(s) parsed, and INVENTORY_MIN "
             f"is {INVENTORY_MIN}. A claim that stops matching INVENTORY_RX "
             f"leaves this count silently and the green line still prints - "
             f"the claim is still in the prose and is no longer checked. "
             f"Restore the claim to the documented form, or lower "
             f"INVENTORY_MIN in the same commit and say why.")
    if not bad:
        print(f"    {checked} documented count(s) match the repository, "
              f"and {quoted} number(s) quoted in prose match the artefact "
              f"they come from")


# ---------------------------------------------------------------------------
# 9. result provenance
# ---------------------------------------------------------------------------

# Results that predate the provenance block (DEF-046) and are not regenerated
# by any current module. A file NOT on this list and missing `_provenance` is a
# failure, not a statistic - see the note at the end of check [9].
# Results whose producing script genuinely reads nothing from disk. Empty on
# purpose: every module in this repository reads at least one file, and the
# roster exists so that a future one has to say so out loud. DEF-093.
INPUTLESS_RESULTS = frozenset()

LEGACY_RESULTS = frozenset({
    "cell_map_validation.json", "cell_panel.json",
    "exhibit_segment_geography.json", "firm_cell_assignment.json",
    "icio_structure_2025.json", "industry_map_build.json",
    "l1_edge_summary_2025.json", "l1_total_requirements_2025.json",
    "pit_panel.json", "probe_wrds.json", "segment_label_landscape.json",
    "sic_map_build.json", "universe_audit_equity.json",
})


def check_result_provenance(fail, root=None):
    """Does each committed result still name the inputs that are on disk?

    Every result JSON written by the study layer carries a `_provenance` block:
    the producing script, its hash, and each input file's size, mtime and
    SHA-256. This check re-hashes what is present and compares.

    It exists because a partial run is indistinguishable from a real one by
    inspection. Twice, a study module was pointed at a one-year test panel and
    wrote its summary into `results/` because the harness patched the input
    path and not the output path. Both files were the right shape, the right
    size, and completely wrong, and the only thing that caught them was the
    person who made the mistake happening to look.

    A result whose inputs are absent is reported as unverified, not as passing
    - the same rule check [3] applies to the raw manifests.

    A result with no `_provenance` block is allowed ONLY if it is on the
    `LEGACY_RESULTS` roster, and a new one is a failure. This docstring used to
    end "that count going UP is the thing to watch", which DEF-085 quotes as
    the defect itself - nothing watched it, and deleting one key bought a clean
    pass. The code was fixed there and the docstring was not, so for two rounds
    the function documented the hole it had closed, in the sentence a reader
    following DEF-091's own methodology is told to trust. DEF-093.
    """
    root = root or config.HERE
    print("[9] result provenance")
    rdir = os.path.join(root, "results")
    if not os.path.isdir(rdir):
        print("    no results/ directory")
        return
    checked = unverified = legacy = bad = 0
    legacy_names, unhashed_names = [], []
    script_rows = None
    # WALK, do not list: sensitivity runs write into results/variants/ so that
    # they do not disturb the artefact count in check [8], and a subdirectory
    # the provenance check cannot see is a subdirectory whose numbers are
    # unverified while the summary line says everything passed.
    files = []
    for dirpath, dirs, names in os.walk(rdir):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        files += [os.path.join(dirpath, n) for n in sorted(names)
                  if n.endswith(".json")]
    for full in sorted(files):
        fn = rel(full, rdir)
        # A FILE THAT WILL NOT PARSE IS THE ACCIDENT THIS CHECK EXISTS FOR,
        # and it used to be the one input that switched the check off. The
        # `continue` meant a truncated result was not checked, not counted and
        # not reported: a study module killed mid-`json.dump` left a file that
        # is still committed, still cited by the README, and INVISIBLE here.
        # Worse than invisible - it took the pre-existing red with it. With
        # `results/return_panel.json` truncated by forty bytes the whole gate
        # printed `all checks passed - safe to commit`. Fifteen lines below,
        # a `_provenance` that is a STRING is a hard failure because "nothing
        # in it could be checked"; a file where nothing at all could be
        # checked was forgiven. DEF-093.
        try:
            doc = json.loads(read_or_die(full))
        except ValueError as exc:
            bad += 1
            fail(f"{fn}: is not parseable JSON ({str(exc)[:80]}), so nothing "
                 f"in it could be checked. A committed result that will not "
                 f"load is a partial write, not a result; re-run the script "
                 f"that produced it.")
            continue
        except OSError as exc:
            bad += 1
            fail(f"{fn}: could not be read ({exc}).")
            continue
        prov = doc.get("_provenance") if isinstance(doc, dict) else None
        if prov is not None and not isinstance(prov, dict):
            bad += 1
            fail(f"{fn}: `_provenance` is a {type(prov).__name__}, not a "
                 f"block. Nothing in it could be checked, and the old code "
                 f"raised AttributeError here - a traceback instead of a "
                 f"findings list, with checks [10] onward never running.")
            continue
        if not isinstance(prov.get("inputs", {}) if prov else {}, dict):
            bad += 1
            fail(f"{fn}: `_provenance.inputs` is not a mapping, so no input "
                 f"was verified.")
            continue
        if not prov:
            legacy += 1
            legacy_names.append(fn)
            continue
        # THE PRODUCING SCRIPT. `provenance.record` has always written
        # `script_sha256` and nothing ever read it, so a result written by an
        # older version of its own script was undetectable - and two of the
        # four committed results were in exactly that state while this check
        # printed green. An input hash cannot see a change in the code that
        # turned those inputs into a number. See DEF-076.
        want_s, sname = prov.get("script_sha256"), prov.get("script")
        short_digest = False
        # A PREFIX COMPARISON WHOSE LENGTH THE FILE CHOOSES IS NOT A
        # COMPARISON. `row["sha256"][:len(want)] != want` lets the artefact
        # decide how many characters get checked: recording `"script_sha256":
        # "7"` matches any on-disk script whose digest starts with 7, and an
        # audit used exactly that to laundered a result whose payload had been
        # replaced with the string "REPLACED WITH GARBAGE" - the gate then
        # printed `all checks passed` AND the pre-existing intentional failure
        # vanished. Same hole on the input digests. A digest too short to be
        # meaningful is now a failure in itself. DEF-088.
        if want_s and sname and len(str(want_s)) < MIN_DIGEST_CHARS:
            bad += 1
            fail(f"{fn}: records a {len(str(want_s))}-character script digest "
                 f"({want_s!r}). A digest shorter than {MIN_DIGEST_CHARS} "
                 f"characters is not evidence - it is a prefix the file chose "
                 f"for itself. Re-run the producing script.")
            # REPORTED ONCE. Setting `want_s = None` here dropped the file into
            # the `else` branch below, which then said the block "names X with
            # no `script_sha256`" - about a block that has one. Two `bad`
            # increments for one defect, the second sending the reader to look
            # for a missing key that is present. DEF-093.
            short_digest = True
            want_s = None
        if want_s and sname:
            if script_rows is None:
                script_rows = _hash_rows(root)      # once, not once per result
            row = next((r for r in script_rows
                        if os.path.basename(r["script"]) == sname), None)
            if row is None:
                bad += 1
                fail(f"{fn}: names producing script {sname}, which is not on "
                     f"disk.")
            elif row["sha256"][:len(want_s)] != want_s:
                bad += 1
                fail(f"{fn}: written by a DIFFERENT VERSION of {sname} "
                     f"(recorded {want_s}, on disk "
                     f"{row['sha256'][:len(want_s)]}). The inputs match, so "
                     f"only the code changed; re-run it.")
            else:
                checked += 1
        elif not short_digest:
            # THE FOURTH ESCAPE HATCH, and the one DEF-088 claimed to have
            # closed. A block that names no script, or names one with no
            # `script_sha256`, landed in `unverified` - printed, never
            # enforced. Deleting ONE KEY from a provenance block therefore
            # switched off the producing-script comparison entirely, and a
            # result whose payload had been replaced with a string passed.
            # That is DEF-076's finding and DEF-085's finding, both still
            # live, inside the entry that said it had closed them. DEF-089.
            bad += 1
            fail(f"{fn}: its provenance block names "
                 + ("no producing script" if not sname
                    else f"{sname} with no `script_sha256`")
                 + ". The producing-script comparison could not run, so the "
                   "numbers in this file are unchecked. Re-run it.")
        # NAMING NO INPUTS AT ALL. Three opt-outs from this check are
        # rostered and one was not: a block with `inputs: {}` verifies
        # nothing, and the only trace was a counter going DOWN. Emptying the
        # map on five results removed five live MISMATCHED findings and the
        # summary line went from "10 MISMATCHED" to "5 MISMATCHED" with no
        # complaint. Every module here reads at least one file, so an empty
        # map is either a module that forgot to declare what it read - the
        # DEF-079 shape - or a hand edit. Rostered, like the other three.
        # DEF-093.
        if prov.get("hashed", True) and not (prov.get("inputs") or {}) \
                and fn not in INPUTLESS_RESULTS:
            bad += 1
            fail(f"{fn}: its provenance block names NO inputs, so nothing "
                 f"about the data behind these numbers was verified. If the "
                 f"producing script really reads no file, add it to "
                 f"INPUTLESS_RESULTS with a reason; otherwise declare what "
                 f"it read.")
        # An input the run KNEW was absent is a partial run announcing itself.
        # `isinstance` GUARD: this loop ran before the malformed-record check
        # below, so an `inputs` entry that was a string rather than a mapping
        # raised AttributeError here - a traceback instead of a findings list,
        # with checks [10] onward never running. Exactly the failure the
        # not-a-block rule fifty lines up was written to stop, one level
        # further in, and found by the case added for the malformed-record
        # rule in DEF-091. A malformed record is reported once, below.
        for name, rec in (prov.get("inputs") or {}).items():
            if not isinstance(rec, dict):
                continue
            if rec.get("missing") and not rec.get("optional"):
                bad += 1
                fail(f"{fn}: was written with input {name} MISSING. The "
                     f"numbers in it were computed without that file.")
            elif rec.get("missing"):
                unverified += 1
        if not prov.get("hashed", True):
            unverified += 1
            unhashed_names.append(fn)
            continue
        for name, rec in (prov.get("inputs") or {}).items():
            if not isinstance(rec, dict):
                bad += 1
                fail(f"{fn}: input {name} has a malformed record "
                     f"({type(rec).__name__}), so nothing about it was "
                     f"checked.")
                continue
            want = rec.get("sha256")
            if want is not None and len(str(want)) < MIN_DIGEST_CHARS:
                bad += 1
                fail(f"{fn}: input {name} records a {len(str(want))}-character "
                     f"digest ({want!r}) - too short to be evidence. "
                     f"Re-run the producing script.")
                continue
            path = _find_input(root, name)
            if path is _AMBIGUOUS:
                bad += 1
                fail(f"{fn}: input {name} matches MORE THAN ONE file under "
                     f"data/, so the recorded digest could be verified "
                     f"against the wrong one - and this un-verifies the input "
                     f"silently. Remove the duplicate copy, or record the "
                     f"input by its repo-relative path.")
                continue
            if not want:
                bad += 1
                fail(f"{fn}: input {name} has no recorded digest while the "
                     f"block claims `hashed: true`. Nothing about it can be "
                     f"checked; re-run the producing script.")
                continue
            if path is None:
                # ABSENT, not wrong. data/ is git-ignored, so a fresh clone
                # has none of it and every input is legitimately unverified.
                unverified += 1
                continue
            checked += 1
            if sha256(path)[:len(want)] != want:
                bad += 1
                fail(f"{fn}: input {name} has changed since this result was "
                     f"written (recorded {want}, on disk "
                     f"{sha256(path)[:len(want)]}). The number in this file "
                     f"was computed from a different file; re-run it.")
    print(f"    {checked} input(s) verified, {unverified} unverified, "
          f"{legacy} result(s) predate the provenance block"
          + ("" if not bad else f", {bad} MISMATCHED"))
    # THE OPT-OUTS ARE ENFORCED, NOT COUNTED. This check used to say "that
    # count going UP is the thing to watch" and nothing watched it: deleting
    # `_provenance` from a result, or setting `"hashed": false`, moved a
    # counter and bought a clean pass. An audit replaced two headline numbers
    # with the string "REPLACED WITH GARBAGE" that way and the gate stayed
    # green. Both escape hatches are now pinned to an explicit roster, so
    # using one on a NEW file fails until the roster is edited deliberately.
    # DEF-085.
    stray_legacy = sorted(set(legacy_names) - LEGACY_RESULTS)
    for fn in stray_legacy:
        fail(f"{fn}: has no `_provenance` block. Every result written since "
             f"DEF-046 carries one, so this is either a result produced "
             f"outside the study layer or a block that was removed. Add it, "
             f"or list the file in LEGACY_RESULTS with a reason.")
    for fn in sorted(set(unhashed_names)):
        fail(f"{fn}: was written with `--no-hash`, so its inputs cannot be "
             f"verified. Re-run it without --no-hash before committing.")
    # THE THIRD ESCAPE HATCH. DEF-085 rostered the two that were known -
    # an absent block, and `hashed: false`. `unverified` is the third, and it
    # is reachable BY ACCIDENT: `_find_input` returns None for a basename that
    # appears twice anywhere under data/, so one `cp` of a derived file into a
    # cache directory silently un-verifies every result that names it. An
    # audit did that and watched nine input-mismatch findings disappear.
    # Counted, not enforced, was the same mistake as the other two. DEF-088.

    if len(LEGACY_RESULTS) and not stray_legacy:
        print(f"    {len(LEGACY_RESULTS & set(legacy_names))} of "
              f"{len(LEGACY_RESULTS)} rostered pre-provenance result(s) present")


_INPUT_INDEX = {}
# Distinct from None. ABSENT data is the normal state of a fresh
# clone - data/ is git-ignored - and must stay `unverified`.
# AMBIGUOUS is a real defect: two files share a basename, so the
# recorded digest could be checked against the wrong one.
_AMBIGUOUS = object()


def _raw_files(d):
    """Committable-looking raw files in one directory.

    `.meta.json` is the sidecar and `.part` is an interrupted download; both
    are bookkeeping. The suffix test used `.endswith(".meta.json")`, which
    also swallows a genuine file literally named `x.meta.json` - narrow, but
    the point of this set is that nothing slips through it.
    """
    try:
        names = os.listdir(d)
    except OSError:
        return set()
    return {f for f in names
            if os.path.isfile(os.path.join(d, f))
            and not f.endswith((".meta.json", ".part"))
            and f not in BOOKKEEPING_FILES}


def _find_input(root, name):
    """Locate a recorded input anywhere under data/, by basename.

    The old version tried three hard-coded directories. Every module that
    filed an input somewhere else - the ICIO caches under data/derived/cache,
    the edition zips under data/raw/icio/<edition>/ - produced a result whose
    provenance check reported "unverified" while the file sat on disk. That is
    the same shape as DEF-076, where a directory the resolver did not know
    about turned the study's largest input into "NOTHING VERIFIED" and blamed
    absent data.

    Indexed once per root rather than walked per lookup: `check_result_
    provenance` calls this for every input of every result.
    """
    # A key carrying a separator is a repo-relative PATH, written when two
    # inputs shared a basename. Resolve it directly; the basename index cannot
    # disambiguate what the basename could not.
    if "/" in name or os.sep in name:
        p = os.path.join(root, *re.split(r"[\\/]", name))
        return p if os.path.exists(p) else None
    idx, dupes = _INPUT_INDEX.get(root, (None, None))
    if idx is None:
        idx, dupes = {}, {}
        top = os.path.join(root, "data")
        for dirpath, dirs, files in os.walk(top):
            dirs[:] = [d for d in dirs if d not in ("_to_delete",)]
            # A TEST FIXTURE IS NOT AN INPUT. The suite writes small stand-ins
            # under `data/derived/cache/_test/`, and this index resolves a
            # recorded input by BASENAME - so a fixture named `crsp.csv.gz`
            # became the file check [9] hashed `return_panel.json` against,
            # and the gate reported the study's largest input as changed
            # because a test had run. Marked directories are skipped here for
            # the same reason check [3] skips them. DEF-093.
            if os.path.exists(os.path.join(dirpath, FIXTURE_MARKER)):
                dirs[:] = []
                continue
            for f in files:
                full = os.path.join(dirpath, f)
                if f in idx:
                    dupes.setdefault(f, [idx[f]]).append(full)
                else:
                    idx[f] = full
        _INPUT_INDEX[root] = (idx, dupes)
    # AMBIGUOUS IS NOT FOUND. DEF-081 promoted colliding basenames to paths at
    # WRITE time. A module that reads only ONE of two same-named files still
    # records the bare basename, and resolving that by "first hit in
    # filesystem order" can verify the wrong edition against the right hash
    # and print green. Returning None makes it UNVERIFIED, which is the honest
    # answer to a question that has two answers. REV-008.
    if name in dupes:
        return _AMBIGUOUS
    return idx.get(name)


# ---------------------------------------------------------------------------
# 10. runnable instructions
# ---------------------------------------------------------------------------

# THE SCOPE WAS NARROWER THAN THE DOCSTRING SAID. The old pattern required a
# `python`/`py.ps1` invocation AND a path beginning `src/`, so three of the
# four ways this repository documents a command were invisible to the check
# that exists to keep documented commands runnable: a `.ps1` driver (which is
# how the README tells a reader to run everything), `python -m package.module`,
# and any path outside `src/` - `tests/test_icio_structure.py` above all.
# Verified: a RUNBOOK naming four broken commands produced one finding.
# DEF-093.
CMD_RX = re.compile(
    r"(?:\.[\\/])?(?:py\.ps1|python3?)\s+"
    r"(?:-m\s+(?P<mod>[\w.]+)|(?P<path>[\w][\w\\/.\-]*\.py))"
    r"(?P<tail>(?:\s+--[A-Za-z][\w\-]*(?:\s+[^\s`\"\']+)?)*)"
    r"|(?:\.[\\/])(?P<ps1>[\w\-]+\.ps1)"
    r"(?P<ps1tail>(?:\s+-[A-Za-z][\w\-]*(?:\s+[^\s`\"\']+)?)*)")
FLAG_RX = re.compile(r"--[A-Za-z][\w\-]*")
# ANCHORED AT A TOKEN BOUNDARY. Unanchored, `findall` read the hyphen inside a
# VALUE as a switch, so `.\run_returns.ps1 -WrdsUser jane-doe` was reported as
# `run_returns.ps1 -doe, and that script does not accept -doe`. Both drivers
# that take a valued parameter are live in this repository; only the absence of
# a hyphenated example in the docs kept the gate green. REV-010.
PS1_FLAG_RX = re.compile(r"(?:^|\s)(-[A-Za-z][\w\-]*)")
# `[CmdletBinding()]` really does add these, and it is read PER FILE because
# the repository is not uniform: six of the seven `.ps1` files declare it
# (`check.ps1`, `py.ps1`, `run_pit.ps1`, `run_returns.ps1`, `run_study.ps1`
# and, since REV-012 gave it a `-WrdsUser` parameter, `setup_pgpass.ps1`)
# and one does not - `run_phase0.ps1` has a bare `param()` - so that one does
# not get the common parameters. REV-010 wrote "all five drivers declare it"
# three lines above a comment naming `run_phase0.ps1` as the counter-example,
# in the same commit. The count here is read per file at run time; this
# comment is a description of the tree and went stale the round after it was
# written, which is why the code never depended on it.
# The whitelist was `{-Verbose, -Debug}`, so documenting `-ErrorAction Stop` -
# which the five that declare it accept - would have failed the gate.
# REV-010, corrected in REV-012.
CMDLETBINDING_RX = re.compile(r"^[^#\n]*\[\s*CmdletBinding\s*\(", re.M | re.I)
SHOULDPROCESS_RX = re.compile(r"^[^#\n]*SupportsShouldProcess", re.M | re.I)
PS1_COMMON = {"-Verbose", "-Debug", "-ErrorAction", "-WarningAction",
              "-InformationAction", "-ErrorVariable", "-WarningVariable",
              "-InformationVariable", "-OutVariable", "-OutBuffer",
              "-PipelineVariable", "-ProgressAction"}
ARGDEF_RX = re.compile(r"add_argument\(\s*[\"\'](--[\w\-]+)")
# PowerShell declares its flags in a `param(...)` block, one `[type]$Name` per
# entry, and a reader types them as `-Name`. Switches on the drivers are what
# the README documents, so they need the same treatment as an argparse flag.
PS1_PARAM_RX = re.compile(r"(?:\[[^\]]*\]\s*|(?<=\()\s*|(?<=,)\s*)\$(\w+)")


def _ps1_params(txt):
    """The names inside a `param( ... )` block, brace-matched.

    Splitting on the first `)` was wrong for `[Parameter(Mandatory)]` and for
    a multi-line block, and anchoring the name pattern to the start of a line
    missed every switch after the first on a one-line `param([switch]$A,
    [switch]$B)` - which is `check.ps1`, so the widened check [10] reported
    the repository's own documented `-SelfTest` as undeclared. DEF-093.
    """
    i = txt.lower().find("param(")
    if i < 0:
        return set()
    depth, j = 0, i + len("param(") - 1
    while j < len(txt):
        if txt[j] == "(":
            depth += 1
        elif txt[j] == ")":
            depth -= 1
            if depth == 0:
                break
        j += 1
    return set(PS1_PARAM_RX.findall(txt[i + len("param(") - 1:j + 1]))


def _uncommented(text):
    """`text` with whole-line `#` comments and triple-quoted blocks removed.

    Crude on purpose: it only has to stop a commented-out `add_argument` from
    counting as a declaration, and over-removal makes the check STRICTER,
    which is the safe direction for it to be wrong in.
    """
    text = re.sub(r'"""..*?"""', "", text, flags=re.S)
    text = re.sub(r"\'\'\'.*?\'\'\'", "", text, flags=re.S)
    return "\n".join(ln for ln in text.splitlines()
                      if not ln.lstrip().startswith("#"))


def check_instructions(fail, root=None):
    r"""Every command this repository tells a person to run must actually run.

    (Raw docstring: it contains Windows paths, and a non-raw one made Python
    emit `SyntaxWarning: invalid escape sequence '\p'` on every run of the
    checker - noise printed by the thing whose job is to be read.)

    DEF-069. `build_pit_panel.py` printed, as its own remedy line,

        .\py.ps1 src\fetch\fetch_pit_classification.py --target history
        ...followed by a fourth word spelled "f" "o" "r" "c" "e", prefixed by two
    dashes - which is not an argument that script accepts. (Spelled out
    rather than quoted: this docstring is scanned by the very check it
    documents, and a literal would fail the repository. Same trap as
    DEF-022, where the entry explaining the removal of a recoverable
    digest quoted the digest.) The instruction was
    followed verbatim, argparse rejected it, and the re-extract silently did
    not happen - after which the panel reported the measurement as
    "not measurable", correctly, for the wrong reason.

    This is the third instance of the same class. The extractor once pointed
    `Next:` at a module that did not exist yet, and `run_pit.ps1` referenced a
    script path before it was written. A docstring is not executable and drifts
    the moment the interface moves; the only fix is to make it checkable.

    Scope, stated so the green line is not read as more than it is: this
    verifies that the SCRIPT EXISTS and that every `--flag` in the command is
    declared by an `add_argument` in that script. It does not check argument
    VALUES, positional arguments, or whether the command would succeed.
    """
    root = root or config.HERE
    print("[10] runnable instructions")
    defined = {}

    def flags_of(rel):
        if rel not in defined:
            p = os.path.join(root, *re.split(r"[\\/]", rel))
            if not os.path.exists(p):
                defined[rel] = None
            elif rel.lower().endswith(".ps1"):
                txt = read_text(p, fail, root) or ""
                names = _ps1_params(txt)
                # THE ATTRIBUTE, NOT THE WORD. `"cmdletbinding" in txt` was
                # true for a script that merely mentions it in a comment or a
                # string, which handed twelve extra flags to a script that
                # does not accept them - and `run_phase0.ps1`, which has a
                # bare `param()` and no attribute, really does not. The regex
                # excludes comment lines; a mention inside a STRING literal
                # still matches, which is text munging rather than parsing and
                # is stated rather than left to be discovered - the same limit
                # `_joined` declares for the python branch. It errs toward
                # accepting a flag, so the residual failure is a missed
                # finding, not an invented one. REV-011.
                extra = set(PS1_COMMON) if CMDLETBINDING_RX.search(txt) \
                    else {"-Verbose", "-Debug"}
                if SHOULDPROCESS_RX.search(txt):
                    extra |= {"-WhatIf", "-Confirm"}
                defined[rel] = {f"-{n}" for n in names} | extra
            else:
                txt = open(p, encoding="utf-8", errors="replace").read()
                # STRIP COMMENTS FIRST. `# ap.add_argument("--force")` in a
                # docstring or a commented-out line declared a flag that
                # argparse would reject - which is DEF-069's exact failure
                # (the repository telling a reader to run `--force`, a flag
                # that did not exist) surviving inside the check written to
                # prevent it. REV-008.
                defined[rel] = set(ARGDEF_RX.findall(_uncommented(txt))) | {
                    "--help"}
        return defined[rel]

    seen = bad = 0
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs
                   if d not in {".git", "__pycache__", "data", "logs",
                                "_to_delete", ".venv", "venv"}]
        for fn in sorted(files):
            if not fn.endswith((".py", ".md", ".ps1")):
                continue
            fp = os.path.join(dirpath, fn)
            try:
                text = open(fp, encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            text = _joined(text) if fn.endswith(".py") else text
            for m in CMD_RX.finditer(text):
                if m.group("ps1"):
                    rel_, tail = m.group("ps1"), m.group("ps1tail") or ""
                elif m.group("mod"):
                    # `python -m X` where X is NOT a module of this repository
                    # is pip, venv, or another tool - not a documented command
                    # this check can resolve, and pretending `pip` means
                    # `pip.py` invented two failures on the first run.
                    rel_ = m.group("mod").replace(".", "/") + ".py"
                    if not os.path.exists(os.path.join(root, *rel_.split("/"))):
                        continue
                    tail = m.group("tail") or ""
                else:
                    rel_, tail = m.group("path"), m.group("tail") or ""
                seen += 1
                have = flags_of(rel_)
                if have is None:
                    bad += 1
                    fail(f"{rel(fp, root)}: tells a reader to run {rel_}, "
                         f"which does not exist.")
                    continue
                for fl in (PS1_FLAG_RX.findall(tail) if m.group("ps1")
                           else FLAG_RX.findall(tail)):
                    if fl not in have:
                        bad += 1
                        fail(f"{rel(fp, root)}: tells a reader to run "
                             f"`{rel_} {fl}`, and that script does not accept "
                             f"{fl}. See DEF-069.")
    if not bad:
        print(f"    {seen} documented command(s): every script exists and "
              f"every flag is declared")


SEAM_RX = re.compile(r"[\"\']\s*\n\s*[\"\']")


def _joined(text):
    """Close the seams in an adjacent-literal string before matching.

    Without this the check would NOT have caught the defect it was written
    for. The offending line reads

        "...Re-run: .\\\\py.ps1 src\\\\fetch\\\\"
        "fetch_pit_classification.py --target history ..."

    - one command, two Python string literals, and the script path split
    across the seam, so no regex over the raw source sees a path at all. The
    first version of check [10] passed the repository and would have gone on
    passing it.

    Adjacent literals are joined and doubled backslashes collapsed. This is
    text munging, not parsing: an f-string that interpolates part of a command
    is still invisible, and that limit is stated rather than left to be
    discovered.
    """
    return SEAM_RX.sub("", text).replace("\\\\", "\\")


# ---------------------------------------------------------------------------
# 7. static analysis
# ---------------------------------------------------------------------------

def check_static(fail, root=None):
    """Undefined names, caught before a human runs the script.

    DEF-054. A slice-based edit to `fetch_pit_classification.py` replaced the
    region between two functions and swallowed a third that sat between them.
    `ast.parse` passed - it is a NameError at call time, not a syntax error -
    the repository check passed, the tests passed, and the failure surfaced
    only when a person ran a WRDS session and waited through a survey.

    Nothing here imports `src/` modules, because most of them import `wrds` or
    `pandas` and an ImportError would be indistinguishable from a defect. A
    static pass has no such problem, costs nothing, and catches the whole class.

    Undefined names FAIL. Everything else pyflakes reports is advisory and
    printed, because a lint gate that fails on an unused import gets disabled
    within a week and then catches nothing.
    """
    root = root or config.HERE
    print("[7] static analysis")
    try:
        from pyflakes.api import checkPath
        from pyflakes.reporter import Reporter
    except ImportError:
        # Loud, per DEF-024: a check that cannot run must say so, not pass.
        fail("pyflakes is not installed, so the undefined-name check DID NOT "
             "RUN. `pip install pyflakes` - it is in requirements.txt. Do not "
             "let this check report green on a scan it never performed.")
        return
    import io as _io
    out, err = _io.StringIO(), _io.StringIO()
    rep = Reporter(out, err)
    n = 0
    # THE WHOLE TREE. Scoping this to `src` and `tests` left a `.py` at the
    # repository root - the most likely home for a one-off script someone
    # actually runs - analysed by nothing, and matching check [4]'s old scope
    # made the gap invisible by symmetry. Same walk, same skip list, both
    # checks. REV-008.
    unparseable = []
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for fn in sorted(files):
            if not fn.endswith(".py"):
                continue
            fp = os.path.join(dirpath, fn)
            # ASKED DIRECTLY, NOT INFERRED FROM A MESSAGE. Whether a module
            # parses is a question Python answers; it used to be guessed from
            # keywords in pyflakes' prose, and the guess was wrong for most of
            # the real answers. The list was ("syntax", "indent", "tabs and
            # spaces", "cannot contain", "unexpected eof", "invalid
            # character", "null bytes") - and CPython says "expected ':'",
            # "'(' was never closed", "unmatched ')'", "unterminated string
            # literal", "unknown encoding: ...". None of those match, so an
            # unparseable module was demoted to an ADVISORY and then counted
            # in "N files, no undefined names": the check reported green over
            # a module it had not analysed, which is DEF-054's class exactly -
            # the class this check was written to close. Reproduced on the
            # real module DEF-054 was about: one unterminated string in
            # `fetch_pit_classification.py`, gate green. The only message the
            # old list did cover was `unexpected indent`, which is the one the
            # self-test happened to plant. DEF-093.
            try:
                compile(open(fp, "rb").read(), fp, "exec", dont_inherit=True)
            except (SyntaxError, ValueError) as exc:
                unparseable.append(f"{rel(fp, root)}: does not parse - "
                                   f"{type(exc).__name__}: {str(exc)[:120]}")
                continue
            checkPath(fp, rep)
            n += 1
    lines = [l for l in (out.getvalue() + err.getvalue()).splitlines() if l.strip()]

    def _msg(line):
        # strip the `path:line:col: ` prefix - matching keywords against the
        # whole line means a repository checked out under a directory called
        # e.g. `indent/` promotes every advisory to a hard failure.
        parts = line.split(": ", 1)
        return (parts[1] if len(parts) > 1 else line).lower()

    for u in unparseable:
        fail(f"static: {u}")
    hard = [l for l in lines if "undefined name" in _msg(l)]
    soft = [l for l in lines if l not in hard]
    for l in hard:
        fail(f"static: {l.replace(str(root), '').lstrip(os.sep)}")
    if soft:
        print(f"    {len(soft)} advisory finding(s) (not failures):")
        for l in soft[:6]:
            print(f"      {l.replace(str(root), '').lstrip(os.sep)}")
        if len(soft) > 6:
            print(f"      ... and {len(soft) - 6} more")
    if not hard and not unparseable:
        print(f"    {n} files parsed, no undefined names")
    elif unparseable:
        print(f"    {n} files parsed, {len(unparseable)} DID NOT PARSE and "
              f"were analysed by nothing")


# ---------------------------------------------------------------------------
# 6. defect citations
# ---------------------------------------------------------------------------

CITE_RX = re.compile(r"\b((?:DEF|OBS|REV)-\d+[a-z]?)\b")
# A heading can name several entries at once ("## DEF-043 / DEF-044 / REV-006")
# and a bold entry can end with a period rather than an em dash. The first
# version registered only the first id on a line and required the dash, so five
# real entries - including DEF-044 and REV-006, the two this round is named
# after - were unresolvable by the check that resolves citations.
HEAD_RX = [re.compile(r"^#{2,3} ([^\n]*)", re.M),
           # DOTALL-ish: a bold entry heading may wrap across lines.
           re.compile(r"^\*\*((?:DEF|OBS|REV)-[0-9a-z]+(?:[^*]|\n)*?)\*\*",
                      re.M)]
ID_RX = re.compile(r"\b((?:DEF|OBS|REV)-\d+[a-z]?)\b")


def check_citations(fail, root=None):
    """`See DEF-025` has to land on DEF-025.

    Nineteen citations in shipped source pointed at the wrong entry after the
    defect log was renumbered: a reader following `See DEF-025` from
    `cell_map.py` arrived at the ICIO parse gate. Nothing could notice, because
    a wrong-but-existing number reads exactly like a right one. This cannot
    check that a citation is APT - only that it resolves - which is the half
    that is mechanically checkable.
    """
    root = root or config.HERE
    print("[6] defect citations")
    logp = os.path.join(root, "APPENDIX_process.md")
    if not os.path.exists(logp):
        fail("APPENDIX_process.md is missing, so no citation can be resolved")
        return
    log = open(logp, encoding="utf-8").read()
    known = set()
    for rx in HEAD_RX:
        for line in rx.findall(log):
            known |= set(ID_RX.findall(line))
    orphan, n = {}, 0
    for p in candidate_files(root):
        r = rel(p, root)
        if not (r.endswith((".py", ".ps1", ".md", ".txt", ".json", ".csv"))
                or r.endswith(".gitignore")):
            continue
        text = read_text(p, fail, root)
        if text is None:
            continue
        # THE LOG ITSELF IS SCANNED. It was skipped wholesale so its own
        # headings would not be read as citations - but its PROSE cites other
        # entries constantly ("the same shape as DEF-046"), and those are
        # exactly the cross-references a renumbering breaks. Headings are
        # excluded line-by-line instead of excluding the file. REV-008.
        if r == "APPENDIX_process.md":
            lines = [ln for ln in text.splitlines() if not ln.startswith("#")]
            text = "\n".join(lines)
        for c in CITE_RX.findall(text):
            n += 1
            if c not in known:
                orphan.setdefault(c, set()).add(r)
    for c, files in sorted(orphan.items()):
        fail(f"{c} is cited in {', '.join(sorted(files))} and has no entry in "
             f"APPENDIX_process.md")
    if not orphan:
        print(f"    {n} citations across the repo all resolve "
              f"({len(known)} entries in the log)")


# ---------------------------------------------------------------------------
# self-test: prove each check can actually fail
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# 11. reporting coverage
# ---------------------------------------------------------------------------

# THE FIVE COMMITTED SPECIFICATIONS, BY ARTEFACT. Kept here and not imported
# from src/study/nw_lag_sweep.py on purpose: the gate must be able to say a
# specification is missing from the sweep, and a gate that reads its
# expectations out of the thing it audits cannot fail - check [4]'s original
# defect, exactly. The two lists disagreeing is the finding, not the bug.
COVERAGE_SPECS = {
    "base": "l1_given_l0.json",
    "fe": "variants/l1_given_l0__country_fe=True.json",
    "fe_dom_fsi_noplacebo":
        "variants/l1_given_l0__country_fe=True__include=dom,fsi"
        "__no_placebo=True.json",
    "stale025": "variants/l1_given_l0__max_stale=0.25.json",
    "fe_stale025": "variants/l1_given_l0__country_fe=True__max_stale=0.25.json",
    "fe_industry_fe":
        "variants/l1_given_l0__country_fe=True__industry_fe=True.json",
    # THE LOCAL-CURRENCY ARM. Reported specifications, not diagnostics: the
    # README quotes a t-statistic from each, and under the two-way effect it
    # is 2.16 - twenty hundredths above the line this study draws. A number
    # that close to the threshold is the one a reader most needs the full
    # matrix for. REV-013.
    "fe_local":
        "variants/l1_given_l0__country_fe=True__numeraire=local.json",
    "fe_industry_fe_local":
        "variants/l1_given_l0__country_fe=True__industry_fe=True"
        "__numeraire=local.json",
}

# l1_given_l0 artefacts that are DIAGNOSTICS rather than reported
# specifications: the README quotes no coefficient from them, so no quantity
# is required of them - but they are listed, with a reason, rather than
# silently skipped, and an entry whose file has gone fails.
COVERAGE_DIAGNOSTIC = {
    # THE CAPITALISATION ARM. Reasons are in nw_lag_sweep.py's matching
    # roster, which is the module that refuses if one of these files goes
    # missing; the pair is kept in step deliberately, and check [11] fails on
    # an entry here whose file is gone for the same reason.
    "variants/l1_given_l0__country_fe=True__weighting=ew.json":
        "the equal-weighted arm under the country effect - immune to every "
        "capitalisation defect in the panel because it uses no "
        "capitalisation. Quoted to show what the headline does not depend "
        "on, not as a specification of its own. REV-013.",
    "variants/l1_given_l0__country_fe=True__industry_fe=True"
    "__weighting=ew.json":
        "the same, under the two-way effect. REV-013.",
    "variants/l1_given_l0__country_fe=True__exclude_country=BRA"
    "__industry_fe=True.json":
        "Brazil excluded under the two-way effect, where the exclusion is "
        "complete because that design carries no industry_lag. REV-013.",
    "variants/l1_given_l0__country_fe=True__exclude_country=BRA.json":
        "the Brazil-excluded sensitivity - src/study/panel_forensics.py found "
        "Brazilian capitalisations wrong by a factor of order 100 before "
        "2016-06, and this shows the headline does not depend on it. Its own "
        "t-statistics are not reported as a specification. REV-013.",
}

# (label, path inside that specification's own artefact). `/` separates
# segments because two of the keys are decimal strings; `coefs[name=foi_do]`
# picks the one element of a list whose `name` field matches.
COVERAGE_CELLS = (
    ("full sample, foi_do", "pooled/coefs[name=foi_do]/t"),
    ("full sample, foi_up", "pooled/coefs[name=foi_up]/t"),
    ("1996-2004, foi_do", "by_period/1996-2004/coefs[name=foi_do]/t"),
    ("2005-2014, foi_do", "by_period/2005-2014/coefs[name=foi_do]/t"),
    ("2015-2024, foi_do", "by_period/2015-2024/coefs[name=foi_do]/t"),
    ("horizon 2, foi_up", "decay/2/foi_up/t"),
    ("horizon 2, foi_do", "decay/2/foi_do/t"),
    ("horizon 3, foi_do", "decay/3/foi_do/t"),
    ("coverage 0.00, foi_do", "coverage_sensitivity/0.0/foi_do/t"),
    ("coverage 0.75, foi_do", "coverage_sensitivity/0.75/foi_do/t"),
    ("placebo, randomly rewired", "placebos/perm/perm_foi_do/t"),
    ("placebo, size weighted", "placebos/capw/capw_foi_do/t"),
    ("placebo, equal weighted", "placebos/flat/flat_foi_do/t"),
    # THE ASYMMETRY, PER SPECIFICATION. README asserted that the downstream
    # and upstream channels differ, and what was reported was two coefficients
    # side by side - which is not a test that they differ. The per-month
    # difference with its own Newey-West standard error is that test, and it
    # is required of every specification for the same reason every other cell
    # is: a claim made once has to be answerable everywhere it applies.
    # REV-013 / DEF-099.
    ("channel asymmetry, do minus up", "channel_contrasts/foi/t"),
)

# Cells that live in a DIFFERENT artefact but are still per-specification.
COVERAGE_CROSS = (
    ("bandwidth sweep, foi_do at lag 8", "nw_lag_sweep.json",
     "specs/{spec}/signal_lags/1/subsamples/1996-2024/coefs/foi_do/"
     "by_lag/8/t"),
    ("bandwidth sweep, verdict stability", "nw_lag_sweep.json",
     "specs/{spec}/signal_lags/1/subsamples/1996-2024/coefs/foi_do/"
     "verdict_stable", "any"),
)

# Repository-level quantities: one artefact, one path, no specification axis.
COVERAGE_REPO = (
    ("break test, p under the imposed null",
     "break_test.json", "tests/foi_do, all cells/p"),
    ("break test, p under the unimposed null",
     "break_test.json", "tests/foi_do, all cells/p_unimposed"),
    ("break test, measured size at the 5% level",
     "break_test.json", "size_power/cases/ar1_no_break/imposed/reject_05"),
    ("break test, size-corrected p",
     "break_test.json", "size_power/size_adjusted/size_adjusted_p_imposed"),
    ("break test, break beats trend",
     "break_test.json", "tests/foi_do, all cells/shape/p"),
    ("cost model, break-even cost",
     "cost_model.json", "by_neutralisation/country_industry/"
                        "breakeven_cost_bps"),
    ("cost model, net return at 10bp",
     "cost_model.json", "by_neutralisation/country_industry/net/10/t_stat"),
    ("estimators, cross-checks passed",
     "estimator_verification.json", "n_pass"),
    ("estimators, cross-checks failed",
     "estimator_verification.json", "n_fail"),
    ("multiplicity, primary raw p",
     "multiple_testing.json", "romano_wolf/primary/p_raw"),
    ("multiplicity, primary Romano-Wolf p",
     "multiple_testing.json", "romano_wolf/primary/p_romano_wolf"),
    ("multiplicity, primary Holm p in the widest family",
     "multiple_testing.json",
     "families/F5 + placebo channels and L0 controls/primary_p_holm"),
    ("multiplicity, size of the widest family",
     "multiple_testing.json",
     "families/F5 + placebo channels and L0 controls/m"),
    ("decomposition, industry component t",
     "signal_decomposition.json", "pooled[name=industry_component]/t"),
    ("decomposition, cell-residual t",
     "signal_decomposition.json", "pooled[name=cell_residual]/t"),
    ("decomposition, reconstruction error",
     "signal_decomposition.json", "max_reconstruction_error"),
    ("forensics, worst country share of world capitalisation",
     "panel_forensics.json", "portfolio_month/max_country_share/share"),
    ("forensics, undeclared findings",
     "panel_forensics.json", "n_new"),
    ("forensics, disclosed findings that have grown",
     "panel_forensics.json", "n_grown"),
    ("forensics, impossible values",
     "panel_forensics.json", "n_hard"),
    ("Brazil-excluded sensitivity, foi_do",
     "variants/l1_given_l0__country_fe=True__exclude_country=BRA.json",
     "pooled/coefs[name=foi_do]/t"),
    # IS IT A CURRENCY EFFECT? The SAME-SAMPLE pair under each regime, and
    # the change between them. The full-sample rows are in the artefact too
    # and are deliberately NOT rostered: subtracting those two mixes the
    # numeraire with the composition, which is the mistake the module exists
    # to prevent, and a matrix cell is an invitation to quote. REV-013.
    ("numeraire, country FE, USD on the shared rows",
     "numeraire_comparison.json", "regimes/fe/usd_same/foi_do/t"),
    ("numeraire, country FE, local on the shared rows",
     "numeraire_comparison.json", "regimes/fe/local_same/foi_do/t"),
    ("numeraire, country FE, change from stripping the currency",
     "numeraire_comparison.json", "regimes/fe/foi_do_change_same_sample"),
    ("numeraire, two-way FE, USD on the shared rows",
     "numeraire_comparison.json",
     "regimes/fe_industry_fe/usd_same/foi_do/t"),
    ("numeraire, two-way FE, local on the shared rows",
     "numeraire_comparison.json",
     "regimes/fe_industry_fe/local_same/foi_do/t"),
    ("numeraire, two-way FE, change from stripping the currency",
     "numeraire_comparison.json",
     "regimes/fe_industry_fe/foi_do_change_same_sample"),
    ("numeraire, cell-months the two panels share",
     "numeraire_comparison.json", "regimes/fe_industry_fe/n_common"),
    # IS IT PRODUCT-MARKET SIMILARITY? The coverage numbers are rostered
    # BESIDE the race, deliberately. The race's coefficients are the kind of
    # thing a reader quotes; the coverage share is the thing that says what
    # they mean, and a matrix that required one without the other would let
    # the qualification fall off the end of a sentence. REV-013.
    ("similarity, TNIC weight that is cross-country AND cross-industry",
     "tnic_horse_race.json",
     "coverage/cross_country_cross_industry_share"),
    ("similarity, study firms TNIC can see",
     "tnic_horse_race.json", "coverage/study_firms_in_tnic"),
    ("similarity, TNIC density of a US cell",
     "tnic_horse_race.json", "coverage/density_usa_mean"),
    ("similarity, TNIC density of a non-US cell",
     "tnic_horse_race.json", "coverage/density_non_usa_mean"),
    ("similarity, foi_do before the rival return is added",
     "tnic_horse_race.json", "race/without_tnic/foi_do/t"),
    ("similarity, foi_do after it is added",
     "tnic_horse_race.json", "race/with_tnic/foi_do/t"),
    ("similarity, the rival return's own t",
     "tnic_horse_race.json", "race/with_tnic/tnic_lag/t"),
    ("similarity, what adding it does to foi_do",
     "tnic_horse_race.json", "race/foi_do_change"),
    ("similarity, the same race at a 10% coverage bar",
     "variants/tnic_horse_race__min_density=0.1.json",
     "race/with_tnic/foi_do/t"),
    # WHAT THE HEADLINE DOES NOT DEPEND ON. Three perturbations of the
    # capitalisation the panel is weighted by, each quoted in README.
    ("capitalisation, equal-weighted under the country effect",
     "variants/l1_given_l0__country_fe=True__weighting=ew.json",
     "pooled/coefs[name=foi_do]/t"),
    ("capitalisation, equal-weighted under the two-way effect",
     "variants/l1_given_l0__country_fe=True__industry_fe=True"
     "__weighting=ew.json", "pooled/coefs[name=foi_do]/t"),
    ("capitalisation, Brazil excluded under the two-way effect",
     "variants/l1_given_l0__country_fe=True__exclude_country=BRA"
     "__industry_fe=True.json", "pooled/coefs[name=foi_do]/t"),
    ("capitalisation, what the country-FE exclusion leaves behind",
     "variants/l1_given_l0__country_fe=True__exclude_country=BRA.json",
     "exclusion/leaves", "any"),
    # IS IT A CRISIS EFFECT? Both splits, under both fixed-effect regimes,
    # because reporting the hindsight one alone would be the flattering half.
    # AND EVERY CONTRAST, not just the two levels it is a contrast between -
    # the first version of that module rostered the levels and concluded from
    # them by eye, which is DEF-099 one module along. REV-013.
    ("crisis, country FE, excluding named windows",
     "crisis_conditioning.json", "specs/fe/excluding_crises/t"),
    ("crisis, country FE, named windows only",
     "crisis_conditioning.json", "specs/fe/crisis_months_only/t"),
    ("crisis, country FE, slope on lagged dispersion",
     "crisis_conditioning.json",
     "specs/fe/dispersion_slope/slope_per_sd/t"),
    ("crisis, country FE, Q5 minus Q1 differenced",
     "crisis_conditioning.json",
     "specs/fe/quintile_contrast/q5_minus_q1/t"),
    ("crisis, country FE, crisis minus calm differenced",
     "crisis_conditioning.json",
     "specs/fe/crisis_contrast/crisis_minus_calm/t"),
    ("crisis, country FE, crisis minus calm given the era",
     "crisis_conditioning.json",
     "specs/fe/crisis_contrast_given_regime/crisis_minus_calm/t"),
    ("crisis, two-way FE, excluding named windows",
     "crisis_conditioning.json", "specs/fe_industry_fe/excluding_crises/t"),
    ("crisis, two-way FE, named windows only",
     "crisis_conditioning.json", "specs/fe_industry_fe/crisis_months_only/t"),
    ("crisis, two-way FE, slope on lagged dispersion",
     "crisis_conditioning.json",
     "specs/fe_industry_fe/dispersion_slope/slope_per_sd/t"),
    ("crisis, two-way FE, Q5 minus Q1 differenced",
     "crisis_conditioning.json",
     "specs/fe_industry_fe/quintile_contrast/q5_minus_q1/t"),
    ("crisis, two-way FE, crisis minus calm differenced",
     "crisis_conditioning.json",
     "specs/fe_industry_fe/crisis_contrast/crisis_minus_calm/t"),
    ("crisis, two-way FE, crisis minus calm given the era",
     "crisis_conditioning.json",
     "specs/fe_industry_fe/crisis_contrast_given_regime/crisis_minus_calm/t"),
    # THE CONFOUND'S SIZE, because the whole reading of the hindsight split
    # turns on it and a reader should not have to count months.
    ("crisis, named-window months before the structural break",
     "crisis_conditioning.json", "specs/fe/crisis_months_before_break"),
    # AND THE CONTROL CHANNEL. A conditioning procedure that manufactures
    # structure manufactures it on foi_up too; this is the cell that would
    # say so.
    ("crisis control, foi_up, slope on lagged dispersion",
     "variants/crisis_conditioning__component=foi_up.json",
     "specs/fe/dispersion_slope/slope_per_sd/t"),
    ("crisis control, foi_up, crisis minus calm differenced",
     "variants/crisis_conditioning__component=foi_up.json",
     "specs/fe/crisis_contrast/crisis_minus_calm/t"),
)

# EXEMPTIONS, WITH REASONS, AND THEY EXPIRE. A cell listed here is allowed to
# be absent - and is REQUIRED to be absent. A specification that starts
# producing an exempted cell has made the exemption false, and a roster that
# has stopped being true is the failure mode this repository has logged under
# DEF-089, DEF-093 and REV-012's roster audit. So an exemption whose cell is
# present fails just as loudly as a missing cell.
COVERAGE_EXEMPT = {
    ("fe_dom_fsi_noplacebo", "placebo, randomly rewired"):
        "run_study.ps1 step 9 passes --no-placebo. This specification exists "
        "to show foi survives beside dom and fsi; the placebo horse race is a "
        "different question and is run under all four other specifications.",
    ("fe_dom_fsi_noplacebo", "placebo, size weighted"):
        "as above - --no-placebo, run_study.ps1 step 9.",
    ("fe_dom_fsi_noplacebo", "placebo, equal weighted"):
        "as above - --no-placebo, run_study.ps1 step 9.",
}

_SEL_RX = re.compile(r"([A-Za-z_]\w*)\[(\w+)=([^\]]+)\]$")


def resolve_json_path(obj, path):
    """Follow a `/`-separated path into decoded JSON. -> (ok, value, stopped).

    `/` and not `.` because two of the keys this has to reach are decimal
    strings - `coverage_sensitivity/0.75` - and a dotted path cannot say that.
    `coefs[name=foi_do]` selects the single element of a list whose `name`
    field equals the value, and refuses on zero matches or more than one:
    silently taking the first would make the check pass on an artefact that
    had started emitting duplicates.
    """
    cur, trail = obj, []
    for seg in path.split("/"):
        trail.append(seg)
        here = "/".join(trail)
        m = _SEL_RX.match(seg)
        if m:
            key, field, want = m.groups()
            if not isinstance(cur, dict) or key not in cur:
                return False, None, here
            lst = cur[key]
            if not isinstance(lst, list):
                return False, None, here
            hit = [e for e in lst
                   if isinstance(e, dict) and str(e.get(field)) == want]
            if len(hit) != 1:
                return False, None, here
            cur = hit[0]
        elif isinstance(cur, dict):
            if seg not in cur:
                return False, None, here
            cur = cur[seg]
        elif isinstance(cur, list):
            try:
                cur = cur[int(seg)]
            except (ValueError, IndexError):
                return False, None, here
        else:
            return False, None, here
    return True, cur, path


def _reportable(v, kind):
    """A cell counts as reported only if it carries a value a reader can use.

    PRESENCE IS NOT ENOUGH. `null` and `NaN` both survive a key lookup, and a
    t-statistic that came back NaN because a specification had no identifiable
    months is exactly the gap this check exists to find - it would otherwise
    read as coverage.
    """
    if kind == "any":
        return v is not None
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    return v == v and abs(float(v)) != float("inf")


def check_coverage(fail, root=None):
    """Is every specification reported on every quantity the study reports?

    REV-012 found the stale-price screen existed only for the country-lag
    specification, so the one robustness check that answers the non-trading
    alternative had never been run under the specification README.md
    headlines - and the README offered its result as the answer anyway. That
    was found by a person reading two files side by side. Nothing could have
    found it mechanically, because "this specification is missing a row" is
    not a property of any single file.

    It is a property of the MATRIX, so the matrix is declared here: five
    specifications down the side, every reported quantity across the top, and
    a cell that is neither present nor explicitly excused is a failure. The
    exemptions carry reasons and expire - a cell that starts being produced
    makes its own exemption false and fails on that.

    What it cannot do: it checks that a number was produced, not that it was
    produced correctly, and not that README.md quotes it. Those are check [9]
    and the reader.
    """
    root = root or config.HERE
    print("[11] reporting coverage")
    rd = os.path.join(root, "results")
    cache, bad, cells, exempt_used = {}, 0, 0, set()

    def load(rel_path):
        if rel_path not in cache:
            fp = os.path.join(rd, *rel_path.split("/"))
            try:
                cache[rel_path] = json.load(open(fp, encoding="utf-8"))
            except (OSError, ValueError):
                cache[rel_path] = None
        return cache[rel_path]

    # EVERY l1_given_l0 ARTEFACT ON DISK IS IN THE MATRIX. A sixth
    # specification committed without a row here would be reported by the
    # README and checked by nothing.
    on_disk = set()
    for dirpath, _dirs, files in os.walk(rd):
        for f in files:
            if f.startswith("l1_given_l0") and f.endswith(".json"):
                on_disk.add(os.path.relpath(os.path.join(dirpath, f),
                                            rd).replace(os.sep, "/"))
    unknown = sorted(on_disk - set(COVERAGE_SPECS.values())
                     - set(COVERAGE_DIAGNOSTIC))
    for k in sorted(set(COVERAGE_DIAGNOSTIC) - on_disk):
        bad += 1
        fail(f"COVERAGE_DIAGNOSTIC lists results/{k}, which is not on disk. "
             f"A roster entry that excuses nothing is a roster that has "
             f"stopped being true.")
    for u in unknown:
        bad += 1
        fail(f"results/{u} is a committed specification with no row in "
             f"COVERAGE_SPECS, so no quantity is required of it. Add it to "
             f"the matrix in src/check_repo.py (and to SPECS in "
             f"src/study/nw_lag_sweep.py, which sweeps the same five).")

    for spec, rel_path in COVERAGE_SPECS.items():
        doc = load(rel_path)
        if doc is None:
            bad += 1
            fail(f"specification '{spec}' names results/{rel_path}, which is "
                 f"missing or unreadable. Every quantity below is unchecked "
                 f"for it. Produce it: .\\run_study.ps1")
            continue
        checks = [(lab, rel_path, doc, path, "number")
                  for lab, path in COVERAGE_CELLS]
        for entry in COVERAGE_CROSS:
            lab, other, path = entry[0], entry[1], entry[2]
            kind = entry[3] if len(entry) > 3 else "number"
            od = load(other)
            if od is None:
                bad += 1
                fail(f"results/{other} is missing, so '{lab}' is unchecked "
                     f"for every specification.")
                break
            checks.append((lab, other, od, path.replace("{spec}", spec),
                           kind))
        for lab, where, doc_, path, kind in checks:
            cells += 1
            ok, val, stopped = resolve_json_path(doc_, path)
            key = (spec, lab)
            excused = key in COVERAGE_EXEMPT
            good = ok and _reportable(val, kind)
            if excused:
                exempt_used.add(key)
                if good:
                    bad += 1
                    fail(f"{spec} / {lab}: EXEMPTED in COVERAGE_EXEMPT, and "
                         f"the cell is present anyway (results/{where} "
                         f"{path}). The exemption says: "
                         f"{COVERAGE_EXEMPT[key]!r} - that reason has stopped "
                         f"being true. Delete the exemption.")
                continue
            if not good:
                bad += 1
                fail(f"{spec} / {lab}: no reported value. results/{where} "
                     + (f"has no {path} (stopped at {stopped})" if not ok
                        else f"{path} is {val!r}, which is not a number a "
                             f"reader can use")
                     + ". Either produce it, or add an exemption with a "
                       "reason to COVERAGE_EXEMPT in src/check_repo.py.")

    # AN OPTIONAL FOURTH ELEMENT, `kind`, exactly as COVERAGE_CROSS has
    # carried since REV-012. Most repository quantities are numbers, and the
    # default stays "number". Some are not: `exclusion.leaves` is the
    # field that records WHAT A FLAG DOES NOT DO, and requiring it is
    # requiring the disclosure to be present - which is the point of
    # rostering it. A matrix that could only require numbers could not
    # require that.
    for entry in COVERAGE_REPO:
        lab, rel_path, path = entry[0], entry[1], entry[2]
        kind = entry[3] if len(entry) > 3 else "number"
        cells += 1
        doc = load(rel_path)
        ok, val, stopped = (resolve_json_path(doc, path) if doc is not None
                            else (False, None, "the file itself"))
        if not (ok and _reportable(val, kind)):
            bad += 1
            fail(f"repository quantity '{lab}': results/{rel_path} "
                 + ("is missing or unreadable" if doc is None
                    else f"has no {path} (stopped at {stopped})" if not ok
                    else f"{path} is {val!r}, which is not a "
                         f"{'value a reader can use' if kind == 'any' else kind}")
                 + ". This is a headline number with no artefact behind it.")

    stale = sorted(set(COVERAGE_EXEMPT) - exempt_used)
    for key in stale:
        bad += 1
        fail(f"COVERAGE_EXEMPT excuses {key[0]} / {key[1]!r}, and no such "
             f"cell was checked - the specification or the quantity has been "
             f"renamed and the exemption now excuses nothing. Delete it or "
             f"fix the name.")

    if not bad:
        print(f"    {cells} matrix cell(s) reported, "
              f"{len(COVERAGE_EXEMPT)} exempted with a stated reason")


def self_test(only_check=None):
    """Plant a known violation for each check and assert the check catches it.

    Every finding that produced this rewrite was a check reported as coverage
    that could not fail. The only durable defence is a test of the tests.

    WHAT THIS CANNOT DO. The differential proves REACTION, not DISCRIMINATION.
    Every plant creates a new file, so a check rewritten to flag every file and
    detect nothing still reads as CAUGHT - demonstrated by sabotaging
    `check_vendor_bytes` to do exactly that and watching both of its cases pass.
    A green self-test means each check noticed something changed, not that it
    noticed the right thing.

    Two further design rules, both learned the hard way in the first version of
    this function. (1) The assertion is DIFFERENTIAL - the planted violation must
    produce a finding the clean tree does not, or a pre-existing false positive
    reads as a catch. (2) A case whose violation is an ABSENCE cannot be
    differential, because the baseline shares it; those declare `expect`
    instead and are matched on the message.
    """
    import contextlib
    import io as _io

    # PREFLIGHT. Every case is a differential against this same tree, so a
    # reader needs to know up front what the tree already reports - otherwise
    # a DIRTY line further down looks like a defect in the suite rather than
    # an outstanding finding elsewhere. Announced once, here.
    pre = []
    with contextlib.redirect_stdout(_io.StringIO()):
        for fn in (check_credentials, check_vendor_bytes, check_provenance,
                   check_script_hashes, check_citations, check_static,
                   check_inventory, check_result_provenance,
                   check_instructions, check_coverage):
            fn(pre.append)
    if pre:
        # WARN AND CONTINUE. Refusing outright made `--self-test` unrunnable
        # for as long as the repository carried its deliberate
        # `return_panel.json` staleness (DEF-086) - so the gate's own
        # meta-control was switched off precisely while a known defect was
        # outstanding, and DEF-088's demonstration could not be reproduced in
        # the shipped tree. A blanket refusal was the blunt version of controls
        # that already exist: the benign negative control and the `token`
        # requirement below prove discrimination case by case, and neither is
        # weakened by a finding elsewhere in the tree. DEF-089, DEF-090.
        print("NOTE: the working tree does not currently pass every check. "
              "Each case below is a\ndifferential against this same tree and "
              "is judged on its own evidence; a case that\nMISSES while its "
              "check is already failing is reported DIRTY, because the "
              "standing\nfailure may be masking it.\n")
        for m in pre[:6]:
            print(f"  - {m[:130]}")
        if len(pre) > 6:
            print(f"  ... and {len(pre) - 6} more")
        print()

    # THE FIXTURE USERNAME IS ASSEMBLED, NOT WRITTEN. Check [1] scans every
    # committable file for the configured username, and this file is
    # committable: a literal fixture name here makes the checker's own source
    # a hit on the CLEAN tree, which the self-test now treats as a check that
    # cannot discriminate (and rightly - it is a false positive). Concatenating
    # keeps the contiguous string out of the source. DEF-085.
    _FIXTURE_USER = "probe" + "user"

    cases = []

    def case(name, plant, fn, env=None, drop_user_file=False, expect=None,
             token=None, seed=None, allow_dirty=False):
        """`token` must appear in the finding.

        Without it the differential proves only that the check REACTED. With
        all eight exercised checks replaced by one that flags every file in the
        tree and detects nothing, 11 of 14 cases still printed CAUGHT - every
        plant that creates a new file is defeated by a per-file message naming
        the new path. Requiring the finding to name the planted artefact is one
        line and it closes that hole for every case. See DEF-076.
        """
        cases.append({"name": name, "plant": plant, "fn": fn, "env": env or {},
                      "drop_user_file": drop_user_file, "expect": expect,
                      "token": token, "seed": seed, "allow_dirty": allow_dirty})

    def plant_secret(d):
        open(os.path.join(d, "notes.md"), "w").write("PGPASSWORD=hunter2swordfish\n")

    def plant_named(d):
        open(os.path.join(d, f"{_FIXTURE_USER}_backup.md"), "w").write(
            "nothing here\n")

    def plant_uncommittable_not_ignored(d):
        """`data/` skipped by the scan and no longer ignored by git.

        The scan will not walk it either way; the whole rule is that both
        halves of the protection have to be present, and only one of them
        lives in this file.
        """
        fp = os.path.join(d, ".gitignore")
        txt = open(fp, encoding="utf-8").read()
        out = [ln for ln in txt.splitlines()
               if ln.strip().strip("/") != "data"]
        assert len(out) < len(txt.splitlines()), "fixture: data/ line moved"
        open(fp, "w", encoding="utf-8").write("\n".join(out) + "\n")

    def plant_dta(d):
        open(os.path.join(d, "extract.dta"), "wb").write(b"\x00" * 32)

    def plant_dict(d):
        os.makedirs(os.path.join(d, "results"), exist_ok=True)
        json.dump({"describe": {"funda": {"columns": [f"item{i}" for i in range(60)]}}},
                  open(os.path.join(d, "results", "x.json"), "w"))

    def plant_drift(d):
        with open(os.path.join(d, "src", "config.py"), "a") as fh:
            fh.write("\n# tampered\n")

    def plant_path(d):
        open(os.path.join(d, "run.md"), "w").write(
            "cd " + "C:" + chr(92) + "Users" + chr(92) + "someone" + chr(92)
            + "Documents" + chr(92) + "\n")

    def plant_user_in_text(d):
        open(os.path.join(d, "leak.md"), "w").write(
            f"logged in as {_FIXTURE_USER} today\n")

    def plant_unparseable(d):
        """A file pyflakes cannot PARSE, which is not the same as a clean file.

        Four of the five ways a module fails to parse do not contain the word
        "syntax", so they were printed as advisories and then counted in
        "N files, no undefined names" - the check reporting green over a module
        it never analysed. Check [7] had no planted case at all.
        """
        with open(os.path.join(d, "src", "planted_indent.py"), "w") as fh:
            fh.write("def go():\n    return 1\n      return 2\n")

    def plant_wrong_count(d):
        """A documented inventory count that is simply wrong."""
        with open(os.path.join(d, "README.md"), "a") as fh:
            fh.write("\n\nInventory: `src/study/` (99 modules).\n")

    def plant_benign(d):
        """A NEGATIVE CONTROL: a new file that is not a violation of anything.

        Token matching alone did not close the flag-everything defeat, because
        a check that names every file also names the planted one. With this
        control the same stub drops from 9 false CAUGHTs to 0: a check that
        fires on ordinary prose in a new markdown file is not discriminating,
        it is reacting, and the run says so.
        """
        with open(os.path.join(d, "harmless_note.md"), "w") as fh:
            fh.write("# Notes\n\nThe parser reads the table row by row.\n")

    def plant_no_username(d):
        """Remove the ONLY source of a username, from the dirty tree alone.

        This case used to plant nothing at all and assert on a message the
        CLEAN tree also produced, so it proved that `check_credentials` emits a
        sentence when `$WRDS_USER` is empty - which it does either way. Now the
        clean tree resolves a username and the dirty tree cannot, which is the
        condition the check is supposed to refuse to pass. See DEF-076.

        EMPTIED, NOT REMOVED. Absence is now the expected state of a fresh
        clone and is announced rather than failed (DEF-089); what remains a
        failure is a username CONFIGURED and unusable, which is the author's
        machine with the scan silently off. That is what this plants.
        """
        with open(os.path.join(d, "wrds_user.txt"), "w") as fh:
            fh.write("\n")

    def seed_username(d):
        """The clean tree must HAVE a username for the case above to differ.

        `wrds_user.txt` is git-ignored and the documented `$WRDS_USER`
        workflow leaves none, so on a fresh clone both trees resolved nothing,
        the differential was empty, and the gate went red for a reason
        unrelated to any check.
        """
        with open(os.path.join(d, "wrds_user.txt"), "w") as fh:
            fh.write(_FIXTURE_USER + "\n")

    def plant_nomanifest(d):
        os.remove(os.path.join(d, "results", "manifest_scripts.csv"))

    def plant_badmanifest(d):
        """A manifest row whose sidecar says something else.

        Check [3] can only compare where a sidecar exists, and data/ is
        git-ignored, so on any clone it verifies nothing. The self-test has to
        supply the sidecar it would otherwise never see - which is also the
        clearest statement of what that check does and does not cover.
        """
        rd = os.path.join(d, "results")
        name = next(f for f in sorted(os.listdir(rd))
                    if f.startswith("manifest_raw_") and f.endswith(".csv"))
        rows = list(csv.DictReader(open(os.path.join(rd, name), encoding="utf-8")))
        group = (name[len("manifest_raw_"):-4].replace("_", "/", 1)
                 if name.startswith("manifest_raw_icio_")
                 else name[len("manifest_raw_"):-4])
        dd = os.path.join(d, "data", "raw", *group.split("/"))
        os.makedirs(dd, exist_ok=True)
        json.dump({"sha256": "0" * 64, "bytes": 1},
                  open(os.path.join(dd, rows[0]["file"] + ".meta.json"), "w"))

    def plant_unmanifested_raw(d):
        """A raw file on disk that no manifest row mentions.

        The direction check [3] did not look in. Everything else it does walks
        the manifest and asks the disk, so a file filed WITHOUT provenance
        could not fail any comparison - it was never in one. Two ICIO zips sat
        in the tree in exactly that state while the ingest printed a success
        line and this checker printed green. DEF-079.
        """
        rd = os.path.join(d, "results")
        name = next(f for f in sorted(os.listdir(rd))
                    if f.startswith("manifest_raw_") and f.endswith(".csv"))
        stem = name[len("manifest_raw_"):-4]
        dd = None
        for i in range(stem.count("_") + 1):
            cand = os.path.join(d, "data", "raw",
                                *(stem.replace("_", "/", i)).split("/"))
            if os.path.isdir(cand):
                dd = cand
                break
        dd = dd or os.path.join(d, "data", "raw", stem)
        os.makedirs(dd, exist_ok=True)
        open(os.path.join(dd, "unfiled_extract.zip"), "wb").write(b"\x00" * 16)


    # ---- one plant per RULE, not per check -------------------------------
    # 17 cases covered roughly 34 distinct rules, so every case was satisfied
    # by ONE rule per check and the rest were unexercised. An audit deleted
    # eight of the newest rules - the CSV-width test, the sideways-CSV test,
    # the key-roster test, the allowlist budget, the chunked-roster test, the
    # input-hash comparison, the LEGACY_RESULTS roster and the --no-hash
    # roster - replaced nine of ten credential patterns with no-ops, and the
    # self-test still printed "all 17 planted violations were caught".
    # Coverage claimed per check is not coverage. DEF-088.
    FIELDS = [f"vf{i:04d}" for i in range(400)]

    def plant_csv_wide(d):
        with open(os.path.join(d, "wide_roster.csv"), "w") as fh:
            fh.write(",".join(FIELDS) + "\n1" + ",1" * (len(FIELDS) - 1) + "\n")

    def plant_csv_sideways(d):
        with open(os.path.join(d, "tall_roster.csv"), "w") as fh:
            fh.write("field,note\n")
            for f in FIELDS:
                fh.write(f"{f},x\n")

    def plant_key_roster(d):
        json.dump({"describe": {"funda": {f: "num" for f in FIELDS}}},
                  open(os.path.join(d, "keyroster.json"), "w"))

    def plant_budget(d):
        # ON AN ALLOWLISTED PATH, or this case never reaches the budget rule.
        # `/describe/{i}/columns` is forgiven by nothing, so the per-node
        # roster rule caught it first and the budget could be deleted with the
        # case still passing. `columns_of_interest` IS allowlisted (cap 80),
        # so 19 tables x 70 names is 1,330 individually-legal names - which is
        # exactly what the budget exists to stop. DEF-089.
        json.dump({"describe": {f"t{i}": {"columns_of_interest": FIELDS[:70]}
                                for i in range(19)}},
                  open(os.path.join(d, "budgeted.json"), "w"))

    def plant_chunked(d):
        json.dump({"describe": {"funda": {f"g{i}": FIELDS[i * 20:(i + 1) * 20]
                                          for i in range(20)}}},
                  open(os.path.join(d, "chunked.json"), "w"))

    def plant_conn_string(d):
        open(os.path.join(d, "dsn.md"), "w").write(
            "DSN = \"postgresql://u:hunter2swordfish@h.example:9737/wrds\"\n")

    def plant_pgpass_line(d):
        open(os.path.join(d, "hosts.md"), "w").write(
            "localhost:9737:wrds:someuser:hunter2swordfish\n")

    def plant_env_credential(d):
        open(os.path.join(d, "envset.md"), "w").write(
            'os.environ["PGPASSWORD"] = "hunter2swordfish"\n')

    def plant_api_key(d):
        open(os.path.join(d, "keyfile.md"), "w").write(
            'api_key = "abcd1234efgh5678ijkl"\n')

    def plant_account_digest(d):
        open(os.path.join(d, "acct.md"), "w").write(
            '"account": "3f2a1b9c8e7d6a5b"\n')

    def _first_result(d):
        rd = os.path.join(d, "results")
        return next(f for f in sorted(os.listdir(rd))
                    if f.endswith(".json") and not f.startswith("manifest"))

    def plant_short_digest(d):
        rd = os.path.join(d, "results")
        fn = _first_result(d)
        doc = json.load(open(os.path.join(rd, fn), encoding="utf-8"))
        if not isinstance(doc, dict):
            return
        doc.setdefault("_provenance", {})
        doc["_provenance"]["script"] = "check_repo.py"
        doc["_provenance"]["script_sha256"] = "7"
        json.dump(doc, open(os.path.join(rd, "planted_shortdigest.json"), "w"))

    def plant_no_provenance(d):
        json.dump({"headline": 999},
                  open(os.path.join(d, "results", "planted_noprov.json"), "w"))

    def plant_nohash(d):
        # A REAL script digest, so the only thing wrong with this file is
        # `hashed: false`. With a bogus digest the script-mismatch rule fired
        # first and the --no-hash roster could be deleted with the case still
        # passing - a case satisfied by a different rule tests that rule, not
        # this one. DEF-089.
        real = sha256(os.path.join(d, "src", "check_repo.py"))[:16]
        json.dump({"x": 1, "_provenance": {"script": "check_repo.py",
                                           "script_sha256": real,
                                           "hashed": False, "inputs": {}}},
                  open(os.path.join(d, "results", "planted_nohash.json"), "w"))

    def plant_bad_provenance(d):
        json.dump({"x": 1, "_provenance": "see PROBE.md"},
                  open(os.path.join(d, "results", "planted_badprov.json"), "w"))

    def plant_stale_input(d):
        """Only the INPUT digest is wrong; the script digest is right.

        The existing stale-result case plants a script that is not on disk, so
        it is caught by the producing-script rule and the input-hash
        comparison could be deleted without the self-test noticing. DEF-089.
        """
        real = sha256(os.path.join(d, "src", "check_repo.py"))[:16]
        dd = os.path.join(d, "data", "derived")
        os.makedirs(dd, exist_ok=True)
        open(os.path.join(dd, "planted_input.csv.gz"), "wb").write(b"\x00" * 8)
        json.dump({"x": 1, "_provenance": {
            "script": "check_repo.py", "script_sha256": real, "hashed": True,
            "inputs": {"planted_input.csv.gz": {"bytes": 8, "sha256": "f" * 16}}}},
            open(os.path.join(d, "results", "planted_staleinput.json"), "w"))

    def plant_group_no_manifest(d):
        g = os.path.join(d, "data", "raw", "planted_group")
        os.makedirs(g, exist_ok=True)
        open(os.path.join(g, "planted_extract.dta"), "wb").write(b"\x00" * 8)

    def plant_hollow_test(d):
        """The summary line is a claim by the thing under test, not evidence."""
        with open(os.path.join(d, "tests", "test_hollow_selftest.py"), "w") as fh:
            fh.write('print("99/99 passed")\n')

    def plant_bad_instruction(d):
        """A documented command naming a flag its target does not accept.

        Assembled from pieces for the same reason as plant_badcite: written
        literally it would fail the real repository, which is the check
        working and unhelpful here.
        """
        with open(os.path.join(d, "RUNBOOK.md"), "w") as fh:
            fh.write("Run: python src/check_repo.py "
                     + "--" + "not-a-real-flag\n")

    def plant_stale_result(d):
        """A number computed from a file that has since changed.

        The plant supplies both halves - the result and the input it names -
        because `data/` is not copied into the test tree, so without them the
        check would report `unverified` and the case would prove nothing.
        """
        dd = os.path.join(d, "data", "derived")
        os.makedirs(dd, exist_ok=True)
        open(os.path.join(dd, "planted_input.csv.gz"), "wb").write(b"now")
        json.dump({"answer": 42,
                   "_provenance": {"script": "planted.py",
                                   "script_sha256": "0" * 16,
                                   "hashed": True,
                                   "inputs": {"planted_input.csv.gz": {
                                       "bytes": 3, "sha256": "0" * 16}}}},
                  open(os.path.join(d, "results", "planted.json"), "w"))

    # ---- plants added after the RULE-DELETION SWEEP of DEF-091 -------------
    # Each of these exercises a rule that could be deleted outright with the
    # suite still reporting a pass. They are grouped here rather than beside
    # their siblings so the sweep's output maps one-to-one onto the fix.

    def _git(d, *a):
        subprocess.run(["git", *a], cwd=d, capture_output=True, text=True,
                       env={**os.environ, "GIT_AUTHOR_NAME": "t",
                            "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                            "GIT_COMMITTER_EMAIL": "t@t"}, check=False)

    def _git_repo(d):
        _git(d, "init", "-q", "-b", "main")
        _git(d, "config", "user.email", "t@t")
        _git(d, "config", "user.name", "t")

    def plant_user_in_history(d):
        """THE ONE CONTROL THAT MATTERS BEFORE THE FIRST PUSH, and it had no
        case at all. Scrubbing the working tree does not remove a value from
        git history; this rule is what stands between a rotated-but-published
        username and a repository nobody can un-publish. The sweep found it
        deletable with the suite green. It is planted the way it would really
        happen: committed, then deleted, then committed again - so the working
        tree is clean and only `git log -S` can see it.
        """
        _git_repo(d)
        leak = os.path.join(d, "old_notes.md")
        open(leak, "w").write(f"connect as {_FIXTURE_USER}\n")
        _git(d, "add", "old_notes.md")
        _git(d, "commit", "-q", "-m", "notes")
        os.remove(leak)
        _git(d, "add", "-A")
        _git(d, "commit", "-q", "-m", "scrub")

    def plant_credential_not_ignored(d):
        """A credential file present and NOT git-ignored."""
        gp = os.path.join(d, ".gitignore")
        txt = open(gp, encoding="utf-8").read() if os.path.exists(gp) else ""
        open(gp, "w").write(txt.replace("secrets.json\n", ""))
        open(os.path.join(d, "secrets.json"), "w").write("{}\n")

    def plant_credential_tracked(d):
        """Ignored AND already tracked - which is the case where ignoring it
        does nothing, and the one a reader is most likely to think is safe.
        """
        gp = os.path.join(d, ".gitignore")
        txt = open(gp, encoding="utf-8").read() if os.path.exists(gp) else ""
        if "\nsecrets.json\n" not in "\n" + txt:
            open(gp, "a").write("\nsecrets.json\n")
        open(os.path.join(d, "secrets.json"), "w").write("{}\n")
        _git_repo(d)
        _git(d, "add", "-f", "secrets.json")
        _git(d, "commit", "-q", "-m", "oops")

    def plant_oversized(d):
        open(os.path.join(d, "bulky.md"), "wb").write(
            b"# padding\n" + b"x" * (MAX_TRACKED_BYTES + 1))

    def plant_empty_manifest(d):
        open(os.path.join(d, "results", "manifest_raw_planted.csv"), "w").write(
            "file,bytes,sha256,url,fetched_at,acquired\n")

    def plant_manifest_missing_columns(d):
        with open(os.path.join(d, "results", "manifest_raw_planted.csv"),
                  "w") as fh:
            fh.write("file,bytes\nplanted.zip,8\n")

    def _raw_group(d, payload=b"\x00" * 8, sha=None, size=None, sidecar=True):
        g = os.path.join(d, "data", "raw", "planted")
        os.makedirs(g, exist_ok=True)
        fp = os.path.join(g, "planted.zip")
        open(fp, "wb").write(payload)
        real = sha256(fp)
        with open(os.path.join(d, "results", "manifest_raw_planted.csv"),
                  "w") as fh:
            fh.write("file,bytes,sha256,url,fetched_at,acquired\n")
            fh.write(f"planted.zip,{size if size is not None else len(payload)},"
                     f"{sha or real},x,x,x\n")
        if sidecar:
            json.dump({"sha256": sha or real, "bytes": len(payload)},
                      open(fp + ".meta.json", "w"))
        return fp, real

    def plant_disk_hash_drift(d):
        """The FILE changed after it was filed. The manifest and the sidecar
        still agree with each other, which is why comparing those two alone
        was a tautology.
        """
        fp, real = _raw_group(d)
        with open(fp, "ab") as fh:
            fh.write(b"tampered")

    def plant_sidecar_size_drift(d):
        fp, real = _raw_group(d)
        json.dump({"sha256": real, "bytes": 999999},
                  open(fp + ".meta.json", "w"))

    def _bump_estimator(d, field, delta):
        fp = os.path.join(d, "results", "estimator_verification.json")
        blob = json.load(open(fp, encoding="utf-8"))
        blob[field] = int(blob[field]) + delta
        json.dump(blob, open(fp, "w", encoding="utf-8"), indent=2)

    def plant_quoted_number_drift(d):
        """The artefact moves and the prose does not - DEF-055 one document
        over, which is exactly how README came to say 14 against 17."""
        _bump_estimator(d, "n_pass", 3)

    def plant_quoted_known_answer_drift(d):
        _bump_estimator(d, "n_known_answer", 5)

    def plant_quoted_float_drift(d):
        """A DECIMAL claim, not a count. The break-test table quotes p to
        three places, and the roster rounds the artefact to three before
        comparing - so a case that moves the artefact by less than half a
        unit in the last place must still be caught, and the integer plant
        beside this one does not exercise that path at all."""
        fp = os.path.join(d, "results", "break_test.json")
        blob = json.load(open(fp, encoding="utf-8"))
        blob["tests"]["foi_do, all cells"]["p"] += 0.01
        json.dump(blob, open(fp, "w", encoding="utf-8"), indent=2)

    def plant_quoted_not_a_number(d):
        """A field whose TYPE changed. `int(cur)` accepted `false` as 0 and
        `"20"` as 20 before this branch existed, so an artefact that had
        stopped emitting a number satisfied a prose claim about one."""
        fp = os.path.join(d, "results", "estimator_verification.json")
        blob = json.load(open(fp, encoding="utf-8"))
        blob["n_pass"] = "twenty"
        json.dump(blob, open(fp, "w", encoding="utf-8"), indent=2)

    def plant_quoted_fractional(d):
        """A whole-number claim against a field that has become fractional.
        Truncating to compare would let 20.7 satisfy \"20\"."""
        fp = os.path.join(d, "results", "estimator_verification.json")
        blob = json.load(open(fp, encoding="utf-8"))
        blob["n_pass"] = 20.7
        json.dump(blob, open(fp, "w", encoding="utf-8"), indent=2)

    def plant_quoted_field_gone(d):
        fp = os.path.join(d, "results", "estimator_verification.json")
        blob = json.load(open(fp, encoding="utf-8"))
        blob.pop("n_known_answer", None)
        json.dump(blob, open(fp, "w", encoding="utf-8"), indent=2)

    def plant_quoted_sentence_reworded(d):
        """A claim edited into a shape the pattern cannot read, which is how
        REV-012's inventory claim stopped being checked while still reading
        as a claim. It must fail, not silently stop counting."""
        fp = os.path.join(d, "README.md")
        t = open(fp, encoding="utf-8").read()
        t = t.replace("The 11 known-answer cases need no data",
                      "The eleven known-answer cases need no data")
        open(fp, "w", encoding="utf-8").write(t)

    def plant_quoted_artefact_gone(d):
        os.remove(os.path.join(d, "results",
                               "estimator_verification.json"))

    def plant_quoted_document_gone(d):
        """The DOCUMENT the roster points at, not the artefact. check_inventory
        SKIPS a missing document by design - it has to, because PROPOSAL.md is
        allowed to be absent from a partial tree - so without this branch a
        roster entry pointing at a deleted file would quietly stop being
        checked, which is the failure mode the roster exists downstream of."""
        os.remove(os.path.join(d, "README.md"))

    def plant_inventory_target_gone(d):
        with open(os.path.join(d, "README.md"), "a") as fh:
            fh.write("\nThe tree holds `src/nosuchdir/` (4 modules).\n")

    def plant_inventory_uncountable(d):
        """A claim about a FILE, which this check has no way to count.

        It used to be dropped silently and the green line still printed -
        the same hole DEF-055 was opened to close, one branch further down.
        """
        open(os.path.join(d, "tests", "planted_note.py"), "w").write("x = 1\n")
        with open(os.path.join(d, "README.md"), "a") as fh:
            fh.write("\nThe tree holds `tests/planted_note.py` (40 files).\n")

    def _result(d, name, prov):
        json.dump({"x": 1, "_provenance": prov},
                  open(os.path.join(d, "results", name), "w"))

    def plant_wrong_script_version(d):
        """The script is ON DISK and the digest is long enough - it is simply
        a different version. This is the rule the shipped repository's own
        deliberate red exercises, and it had no case.
        """
        _result(d, "planted_oldcode.json",
                {"script": "check_repo.py", "script_sha256": "a" * 20,
                 "hashed": True, "inputs": {}})

    def plant_script_off_manifest(d):
        _result(d, "planted_noscript.json",
                {"script": "check_repo.py", "hashed": True, "inputs": {}})

    def plant_inputs_not_mapping(d):
        _result(d, "planted_inputslist.json",
                {"script": "check_repo.py", "hashed": True, "inputs": []})

    def plant_input_missing(d):
        real = sha256(os.path.join(d, "src", "check_repo.py"))[:16]
        _result(d, "planted_absentinput.json",
                {"script": "check_repo.py", "script_sha256": real,
                 "hashed": True,
                 "inputs": {"planted_gone.csv.gz": {"missing": True}}})

    def plant_input_malformed(d):
        real = sha256(os.path.join(d, "src", "check_repo.py"))[:16]
        _result(d, "planted_badinput.json",
                {"script": "check_repo.py", "script_sha256": real,
                 "hashed": True, "inputs": {"planted_x.csv.gz": "deadbeef"}})

    def plant_input_short_digest(d):
        real = sha256(os.path.join(d, "src", "check_repo.py"))[:16]
        _result(d, "planted_shortinput.json",
                {"script": "check_repo.py", "script_sha256": real,
                 "hashed": True,
                 "inputs": {"planted_x.csv.gz": {"bytes": 8, "sha256": "ab"}}})

    def plant_input_no_digest(d):
        real = sha256(os.path.join(d, "src", "check_repo.py"))[:16]
        dd = os.path.join(d, "data", "derived")
        os.makedirs(dd, exist_ok=True)
        open(os.path.join(dd, "planted_nodigest.csv.gz"), "wb").write(b"\x00" * 8)
        _result(d, "planted_nodigest.json",
                {"script": "check_repo.py", "script_sha256": real,
                 "hashed": True,
                 "inputs": {"planted_nodigest.csv.gz": {"bytes": 8}}})

    def plant_input_ambiguous(d):
        """TWO files with the same basename in different directories.

        `_find_input` resolves by basename, so the recorded digest could be
        verified against the wrong copy - and the old code un-verified the
        input silently rather than saying so. Same shape as DEF-081.
        """
        real = sha256(os.path.join(d, "src", "check_repo.py"))[:16]
        for sub in ("derived", "interim"):
            dd = os.path.join(d, "data", sub)
            os.makedirs(dd, exist_ok=True)
            open(os.path.join(dd, "planted_dup.csv.gz"), "wb").write(b"\x00" * 8)
        _result(d, "planted_ambiguous.json",
                {"script": "check_repo.py", "script_sha256": real,
                 "hashed": True,
                 "inputs": {"planted_dup.csv.gz": {"bytes": 8,
                                                   "sha256": "0" * 16}}})

    def plant_missing_script_doc(d):
        """Assembled, not written literally: check [10] scans THIS file, so a
        literal path here is a documented command naming a script that does
        not exist - the check working, on its own test fixture. Same reason as
        plant_badcite and plant_bad_instruction; the gate caught it the first
        time this case was run. DEF-091.
        """
        with open(os.path.join(d, "RUNBOOK.md"), "w") as fh:
            fh.write("Run: python src/" + "no_such_" + "script.py\n")

    def plant_failing_test(d):
        with open(os.path.join(d, "tests", "test_planted_fail.py"), "w") as fh:
            fh.write("import sys\nprint('1/1 passed')\nsys.exit(1)\n")

    def plant_zero_test(d):
        with open(os.path.join(d, "tests", "test_planted_zero.py"), "w") as fh:
            fh.write("print('0/0 passed')\n")

    def plant_partial_test(d):
        with open(os.path.join(d, "tests", "test_planted_partial.py"), "w") as fh:
            fh.write("print('3/7 passed')\n")

    def plant_test_retired(d):
        """The real DEF-076 scenario: the suite retired by renaming it.

        A stub is dropped in first, so `tests/` is not left empty - otherwise
        the earlier "no tests/test_*.py found" rule fires and the retirement
        rule is never reached, which is what made the first version of this
        case a MISS. That ordering is also the reason the rule exists: the
        renamed file left a green "[5] test_smoke.py: 3/3 passed" behind it.
        """
        td = os.path.join(d, "tests")
        open(os.path.join(td, "test_planted_stub.py"), "w").write(
            "print('3/3 passed')\n")
        mp = os.path.join(d, "results", "manifest_scripts.csv")
        # `tests/` HOLDS MORE THAN THE SUITE. `tests/mutation_sweep.py` is a
        # harness, not a test file, and it is the first `tests/` row in the
        # manifest - so taking `listed[0]` renamed a file the check does not
        # look at and this case went MISSED the moment the harness was
        # committed (REV-011). The rule under test is about `test_*.py`; so is
        # the plant now.
        listed = [os.path.basename(r["script"])
                  for r in csv.DictReader(open(mp, encoding="utf-8"))
                  if r["script"].startswith("tests/")
                  and os.path.basename(r["script"]).startswith("test_")]
        victim = listed[0]
        os.rename(os.path.join(td, victim),
                  os.path.join(td, "retired_" + victim))

    # ---- plants added after the PATTERN-ATTRIBUTION AUDIT of DEF-093 -------
    # Seven of the fourteen credential rules had no case of their own, and the
    # two commonest password shapes could be replaced with never-matching
    # regexes while the suite still printed a pass - because the case named
    # "unquoted password assignment" plants `PGPASSWORD=...`, which the
    # pgpass-shaped rule also matches, and pinned its `expect` to that
    # neighbour. DEF-091's lesson one level in: a rule needs a plant of its
    # own SHAPE, not just an `expect` string.

    def plant_password_quoted(d):
        with open(os.path.join(d, "conn_note.md"), "w") as fh:
            fh.write('conn = psycopg2.connect(host="h", '
                     + "pass" + 'word="hunter2swordfish")\n')

    def plant_password_unquoted(d):
        with open(os.path.join(d, "handoff.md"), "w") as fh:
            fh.write("pass" + "word=hunter2swordfish\n")

    def plant_pgpass_wrds(d):
        with open(os.path.join(d, "wrdsline.md"), "w") as fh:
            fh.write("wrds-pgdata.wharton.upenn.edu:9737:wrds:someone:"
                     + "s3cr3tvalue\n")

    def plant_quoted_secret(d):
        with open(os.path.join(d, "cfg.md"), "w") as fh:
            fh.write("the " + "secret" + ': "abcdef123456"\n')

    def plant_db_user(d):
        with open(os.path.join(d, "dbcfg.md"), "w") as fh:
            fh.write("db" + '_user = "someaccount"\n')

    def plant_provider_key(d):
        with open(os.path.join(d, "provider.md"), "w") as fh:
            fh.write("AKIA" + "0123456789ABCDEF" + "\n")

    def plant_account_hash(d):
        with open(os.path.join(d, "acctdigest.md"), "w") as fh:
            fh.write("sha256 of the account: " + "deadbeefcafe1234" + "\n")

    def plant_utf16_secret(d):
        """The encoding that turned every content rule off at once.

        BOM-LESS, DELIBERATELY. `.encode("utf-16")` writes BOM_UTF16_LE, so
        this plant used to be caught by the BOM table at the top of `decode`
        and never reached the scoring that REV-011 wrote two heuristics'
        worth of argument for - the case named after the hole tested the four
        lines above it. `utf-16-le` is the byte sequence a file copied through
        a BOM-stripping tool actually has. REV-012.
        """
        with open(os.path.join(d, "transcript.md"), "wb") as fh:
            fh.write(("PG" + "PASSWORD=hunter2swordfish\n")
                     .encode("utf-16-le"))

    def plant_utf16_after_nul_run(d):
        """The same transcript behind a NUL run longer than the old window.

        REV-011 scored the first 4,096 bytes. Nothing printable survives any
        decoding of 4,096 NULs, so all three candidates scored 0.0, the tie
        fell to the encoding tried first, and a UTF-16 transcript whose
        leading unclean-shutdown block is 4 KiB rather than 512 bytes went
        quiet exactly as it had under both heuristics the scoring replaced.
        REV-012.
        """
        with open(os.path.join(d, "transcript2.md"), "wb") as fh:
            fh.write(b"\x00" * 5000)
            fh.write(("PG" + "PASSWORD=hunter2swordfish\n")
                     .encode("utf-16-le"))

    def plant_bom_then_invalid_byte(d):
        """One stray byte used to remove a file from every content scan.

        A UTF-8 BOM makes `decode` take the BOM table, which decoded STRICTLY;
        a single invalid byte anywhere in the file then raised, `read_text`
        caught it, and the caller's `if text is None: continue` skipped the
        file silently. The credential is in plain UTF-8 two lines above the
        bad byte. REV-012.
        """
        with open(os.path.join(d, "transcript3.md"), "wb") as fh:
            fh.write(codecs.BOM_UTF8)
            fh.write(("PG" + "PASSWORD=hunter2swordfish\n").encode("utf-8"))
            fh.write(b"a stray byte from a truncated write: \xff\n")

    def plant_unparseable_json_result(d):
        rd = os.path.join(d, "results")
        with open(os.path.join(rd, "planted_truncated.json"), "w") as fh:
            fh.write('{"x": 1, "_provenance": {"script": "check_repo.py"')

    def plant_unparseable_json_vendor(d):
        with open(os.path.join(d, "planted_broken.json"), "w") as fh:
            fh.write('{"describe": {"funda": ["a", "b"')

    def plant_unparseable_module(d):
        with open(os.path.join(d, "src", "planted_unclosed.py"), "w") as fh:
            fh.write("x = (1,\ny = 2\n")

    def plant_short_username(d):
        with open(os.path.join(d, "wrds_user.txt"), "w") as fh:
            fh.write("ab\n")

    def plant_no_inputs(d):
        real = sha256(os.path.join(d, "src", "check_repo.py"))[:16]
        json.dump({"x": 1, "_provenance": {
            "script": "check_repo.py", "script_sha256": real,
            "hashed": True, "inputs": {}}},
            open(os.path.join(d, "results", "planted_noinputs.json"), "w"))

    def plant_ps1_flag(d):
        with open(os.path.join(d, "RUNBOOK.md"), "w") as fh:
            fh.write(".\\check.ps1 -" + "NoSuchSwitch\n")

    def plant_silent_test(d):
        """Exits 0, prints nothing. A bare `sys.exit(0)` inside a test does
        exactly this, and the file still counts as a test file.
        """
        with open(os.path.join(d, "tests", "test_planted_silent.py"), "w") as fh:
            fh.write("import sys\nsys.exit(0)\n")

    def plant_no_tests(d):
        """THE ANTI-VACUITY RULES had no cases of their own. A check that
        covers nothing reports the same green as a check that covers
        everything, which is the failure mode this whole file exists to stop -
        so the rules that fire when a check finds NOTHING TO CHECK are the
        ones it is least affordable to leave untested. DEF-091.
        """
        td = os.path.join(d, "tests")
        for f in os.listdir(td):
            if f.startswith("test_") and f.endswith(".py"):
                os.rename(os.path.join(td, f), os.path.join(td, "x_" + f))

    def plant_no_inventory(d):
        for doc in ("README.md", "PROPOSAL.md"):
            fp = os.path.join(d, doc)
            if not os.path.exists(fp):
                continue
            txt = open(fp, encoding="utf-8").read()
            open(fp, "w").write(INVENTORY_RX.sub("(redacted)", txt))

    def plant_inventory_claim_unparsed(d):
        """A claim edited into a shape the pattern no longer matches.

        Not a missing paragraph and not a missing target: the sentence is
        still there, still names a directory and still states a number. It
        simply stopped being machine-readable, because someone appended a
        clause inside the parentheses - and that took the checked count from
        six to five under a green line. REV-012.
        """
        fp = os.path.join(d, "PROPOSAL.md")
        if not os.path.exists(fp):
            return
        txt = open(fp, encoding="utf-8").read()
        m = INVENTORY_RX.search(txt)
        if m:
            open(fp, "w", encoding="utf-8").write(
                txt.replace(m.group(0), m.group(0)[:-1] + ", and others)", 1))

    def plant_no_defect_log(d):
        os.rename(os.path.join(d, "APPENDIX_process.md"),
                  os.path.join(d, "APPENDIX_process.md.bak"))

    def plant_undefined_name(d):
        """check [7]'s ACTUAL FINDING had no case, only its compile() guard.

        `plant_unparseable_module` plants a file that does not parse, which is
        the `compile()` rule REV-011 added. The pyflakes rule beside it - the
        one check [7] exists for, and the one that catches a name that does not
        exist - was deletable with the suite green, measured by the REV-012
        gate sweep. This file parses and is wrong, which is the distinction.
        """
        with open(os.path.join(d, "src", "planted_undefined.py"), "w") as fh:
            fh.write("def f():\n    return not_a_name_anywhere\n")

    def plant_badcite(d):
        with open(os.path.join(d, "src", "config.py"), "a") as fh:
            # assembled, not written literally: this file is scanned by the
            # very check the case is testing, so a literal would fail the real
            # repository - which is the check working, and unhelpful here.
            fh.write("\n# see " + "DEF" + "-999 for the reasoning\n")

    case("unquoted password assignment", plant_secret, check_credentials,
         {"WRDS_USER": _FIXTURE_USER}, drop_user_file=True,
         token="notes.md",
         expect="bare secret or token assignment")
    case("username in file CONTENT", plant_user_in_text, check_credentials,
         {"WRDS_USER": _FIXTURE_USER}, drop_user_file=True,
         token="leak.md",
         expect="contains the WRDS username")
    case("username in a FILENAME", plant_named, check_credentials,
         {"WRDS_USER": _FIXTURE_USER}, drop_user_file=True,
         token=f"{_FIXTURE_USER}_backup.md",
         expect="the filename contains the WRDS username")
    case("personal filesystem path", plant_path, check_credentials,
         {"WRDS_USER": _FIXTURE_USER}, drop_user_file=True,
         token="run.md",
         expect="personal filesystem path")
    case("a username configured but empty", plant_no_username,
         check_credentials, {"WRDS_USER": ""}, expect="configured but empty",
         seed=seed_username)
    case("Stata extract committed", plant_dta, check_vendor_bytes,
         token="extract.dta",
         expect="vendor extension and is outside data/")
    case("vendor data dictionary in JSON", plant_dict, check_vendor_bytes,
         token="x.json",
         expect="is a list of")
    case("script hash drift", plant_drift, check_script_hashes,
         token="config.py",
         expect="hash changed")
    case("manifest deleted, not updated", plant_nomanifest, check_script_hashes,
         expect="manifest_scripts.csv")
    case("manifest row contradicts its sidecar", plant_badmanifest,
         check_provenance, expect="sidecar")
    case("a raw file on disk that no manifest lists", plant_unmanifested_raw,
         check_provenance, token="unfiled_extract.zip",
         expect="with NO row in this manifest")
    case("citation with no log entry", plant_badcite, check_citations,
         token="DEF" + "-999",
         expect="has no entry in APPENDIX_process.md")
    case("a test file that prints a summary and runs nothing",
         plant_hollow_test, check_tests, token="test_hollow_selftest.py",
         expect="summary claims")
    case("a result naming a producing script that is not on disk",
         plant_stale_result, check_result_provenance, token="planted.json",
         expect="which is not on disk")
    case("an input digest that no longer matches the file",
         plant_stale_input, check_result_provenance,
         token="planted_staleinput.json",
         expect="has changed since this result was written")
    case("a module pyflakes cannot parse", plant_unparseable, check_static,
         token="planted_indent.py",
         expect="unexpected indent")
    case("a documented inventory count that is wrong", plant_wrong_count,
         check_inventory, token="99",
         expect="the number is now checked")
    case("a CSV header wide enough to be a roster", plant_csv_wide,
         check_vendor_bytes, token="wide_roster.csv",
         expect="a header that wide is a vendor field roster")
    case("a roster written SIDEWAYS as one tall column", plant_csv_sideways,
         check_vendor_bytes, token="tall_roster.csv",
         expect="identifier-like values in a 2-column file")
    case("a roster carried as JSON dict KEYS", plant_key_roster,
         check_vendor_bytes, token="keyroster.json",
         expect="identifier-like KEYS")
    case("individually-legal lists that add up to a dictionary", plant_budget,
         check_vendor_bytes, token="budgeted.json",
         expect="over budget")
    case("a roster chunked across sibling lists", plant_chunked,
         check_vendor_bytes, token="chunked.json",
         expect="however it is chunked")
    case("a password inside a connection string", plant_conn_string,
         check_credentials, {"WRDS_USER": _FIXTURE_USER}, drop_user_file=True,
         token="dsn.md",
         expect="password in a connection string")
    case("a host-agnostic pgpass line", plant_pgpass_line, check_credentials,
         {"WRDS_USER": _FIXTURE_USER}, drop_user_file=True, token="hosts.md",
         expect="pgpass-shaped line")
    case("a credential written into the environment", plant_env_credential,
         check_credentials, {"WRDS_USER": _FIXTURE_USER}, drop_user_file=True,
         token="envset.md",
         expect="credential written into the environment")
    case("an API key assignment", plant_api_key, check_credentials,
         {"WRDS_USER": _FIXTURE_USER}, drop_user_file=True, token="keyfile.md",
         expect="API key or token")
    case("a digest presented as the account", plant_account_digest,
         check_credentials, {"WRDS_USER": _FIXTURE_USER}, drop_user_file=True,
         token="acct.md",
         expect="a digest presented as an account identifier")
    case("a script digest too short to be evidence", plant_short_digest,
         check_result_provenance, token="planted_shortdigest.json",
         expect="character script digest")
    case("a NEW result with no provenance block", plant_no_provenance,
         check_result_provenance, token="planted_noprov.json",
         expect="has no `_provenance` block")
    case("a result written with --no-hash", plant_nohash,
         check_result_provenance, token="planted_nohash.json",
         expect="was written with `--no-hash`")
    case("a malformed provenance block", plant_bad_provenance,
         check_result_provenance, token="planted_badprov.json",
         expect="not a block")
    case("a raw GROUP with no manifest at all", plant_group_no_manifest,
         check_provenance, token="planted_group",
         expect="no manifest lists them")
    case("a documented command with a flag that does not exist",
         plant_bad_instruction, check_instructions,
         expect="does not accept")

    # WHAT IS STILL NOT TESTED, MEASURED RATHER THAN REMEMBERED.
    # DEF-091 measured six of sixty `fail()` sites deletable with this suite
    # green, and the sweep was not re-run for four rounds while the file grew.
    # `python tests/mutation_sweep.py --target gate` re-runs it - one full
    # `--self-test` per site, which is why it takes an hour and why it takes
    # `--jobs`. REV-012 ran it three times. The first found 10 of 68 deletable;
    # two of those were untested for a reason that was not the toolchain, and
    # they have cases now. The final run over the finished round is
    # **61 of 69 caught, 8 DELETABLE**, and those eight were exactly the list
    # below. REV-013 then reported 76 of 77 with 1 deletable, and that number
    # was a traceback seventy-six times - see REV-013 section 13. The first
    # sweep that actually ran said **72 of 86 caught, 14 DELETABLE**, of which
    # four were rules of check [11] that nothing exercised; cases were written
    # for those four and the re-sweep is **76 of 86 caught, 10 DELETABLE, 0
    # NOT MEASURED, 0 CRASHED**. Those ten are exactly the list below -
    # nothing in the gate is untested for any other reason. By kind and by
    # why:
    #
    #   TOOLCHAIN OR ENVIRONMENT - this suite cannot stage them without
    #   breaking the process running it:
    #     * git installed but not runnable, in check [1] (two sites: the
    #       tracked-file scan and the history scan)
    #     * a committable file the file system refuses to read, in check [1].
    #       `decode` no longer raises, so only an OSError reaches it, and no
    #       plant produces one portably: chmod does not stop root, and a
    #       dangling symlink needs privilege on Windows
    #     * the same, for a result JSON in check [9]
    #     * no scripts at all under the hashing glob, check [4]
    #     * a test file that does not finish within TEST_TIMEOUT_S, check [5]
    #     * pyflakes not importable, check [7]
    #
    #   NOT AN INDEPENDENT RULE:
    #     * "code has changed since the manifest was written", check [4] - the
    #       summary that follows the per-file drift message, and the per-file
    #       message IS tested.
    #
    #   A ROSTER AUTHORING MISTAKE, NOT A REPOSITORY STATE - added REV-013,
    #   and named here rather than left for the sweep to report as a mystery:
    #     * a DOCUMENTED_NUMBERS pattern with the wrong number of capturing
    #       groups, check [8]
    #     * a DOCUMENTED_NUMBERS pattern whose group captures something that
    #       is not a number, check [8]
    #   Both fire on an edit to the ROSTER, which lives in this file, so no
    #   plant into a copied tree can reach them - `DOCUMENTED_NUMBERS` is an
    #   in-process constant and the self-test's plants edit files on disk.
    #   They exist because the alternative is a traceback, and a traceback in
    #   check [8] takes checks [9] through [11] down with it.
    #
    # The two that were neither, and are now planted: check [7]'s pyflakes
    # finding itself (the case beside it planted a file that does not PARSE,
    # which is the `compile()` rule, and nothing planted a file that parses and
    # uses a name that does not exist), and check [4]'s `--update` refusal,
    # which fires only on an entry point no case used. Both were invisible to
    # four rounds of reasoning about this list and took nine minutes of
    # measurement to find, which is the whole argument for measuring it.
    # REV-012.
    # ---- cases added after the RULE-DELETION SWEEP of DEF-091 -------------
    case("the WRDS username in git HISTORY, scrubbed from the tree",
         plant_user_in_history, check_credentials,
         {"WRDS_USER": _FIXTURE_USER}, drop_user_file=True,
         expect="appears in git history")
    case("a credential file present and not git-ignored",
         plant_credential_not_ignored, check_credentials,
         token="secrets.json", expect="is not git-ignored")
    case("a credential file git-ignored but ALREADY TRACKED",
         plant_credential_tracked, check_credentials,
         token="secrets.json", expect="ALREADY TRACKED")
    case("a file too large to commit", plant_oversized, check_vendor_bytes,
         token="bulky.md", expect="too large to commit")
    case("a raw manifest with a header and no rows", plant_empty_manifest,
         check_provenance, token="manifest_raw_planted.csv", expect="is empty")
    case("a raw manifest missing the columns it is read by",
         plant_manifest_missing_columns, check_provenance,
         token="manifest_raw_planted.csv", expect="is missing columns")
    case("a raw file whose bytes changed after it was filed",
         plant_disk_hash_drift, check_provenance, token="planted.zip",
         expect="ON DISK does not match the hash")
    case("a raw file whose sidecar disagrees on SIZE",
         plant_sidecar_size_drift, check_provenance, token="planted.zip",
         expect="size disagrees with its sidecar")
    case("a number quoted in prose that the artefact has moved under",
         plant_quoted_number_drift, check_documented_numbers,
         token="n_pass", expect="the artefact moved under it")
    case("the same, for the known-answer sub-count",
         plant_quoted_known_answer_drift, check_documented_numbers,
         token="known-answer cases", expect="the artefact moved under it")
    case("a DECIMAL quoted to three places that the artefact has moved",
         plant_quoted_float_drift, check_documented_numbers,
         token="tests/foi_do, all cells/p",
         expect="the artefact moved under it")
    case("a quoted number whose field has stopped being a number",
         plant_quoted_not_a_number, check_documented_numbers,
         token="n_pass", expect="not a finite number")
    case("a whole-number claim against a field that has become fractional",
         plant_quoted_fractional, check_documented_numbers,
         token="n_pass", expect="Truncating it to compare")
    case("a quoted number whose field has left the artefact",
         plant_quoted_field_gone, check_documented_numbers,
         token="n_known_answer", expect="not in the artefact")
    case("a quoted claim reworded into a shape the pattern cannot read",
         plant_quoted_sentence_reworded, check_documented_numbers,
         token="known-answer cases",
         expect="no longer matches its pattern")
    case("a quoted number whose source artefact is gone",
         plant_quoted_artefact_gone, check_documented_numbers,
         token="estimator_verification.json",
         expect="artefact is not on disk")
    case("a quoted number whose DOCUMENT is gone, which check [8] "
         "otherwise skips in silence",
         plant_quoted_document_gone, check_documented_numbers,
         token="README.md", expect="which does not exist")
    case("a documented inventory whose target no longer exists",
         plant_inventory_target_gone, check_inventory, token="nosuchdir",
         expect="does not exist. A claim whose target is gone")
    case("a documented inventory this check cannot count",
         plant_inventory_uncountable, check_inventory,
         token="planted_note.py", expect="does not know how to count")
    case("a result written by a DIFFERENT VERSION of its script",
         plant_wrong_script_version, check_result_provenance,
         token="planted_oldcode.json", expect="written by a DIFFERENT VERSION")
    case("a result naming a script with no script_sha256",
         plant_script_off_manifest, check_result_provenance,
         token="planted_noscript.json", expect="with no `script_sha256`")
    case("a provenance block whose `inputs` is not a mapping",
         plant_inputs_not_mapping, check_result_provenance,
         token="planted_inputslist.json", expect="is not a mapping")
    case("a result written with one of its inputs MISSING",
         plant_input_missing, check_result_provenance,
         token="planted_absentinput.json", expect="MISSING. The")
    case("an input record that is not a record at all",
         plant_input_malformed, check_result_provenance,
         token="planted_badinput.json", expect="has a malformed record")
    case("an input digest too short to be evidence",
         plant_input_short_digest, check_result_provenance,
         token="planted_shortinput.json", expect="too short to be evidence")
    case("an input with no digest under `hashed: true`",
         plant_input_no_digest, check_result_provenance,
         token="planted_nodigest.json", expect="no recorded digest while")
    case("an input basename that matches TWO files under data/",
         plant_input_ambiguous, check_result_provenance,
         token="planted_ambiguous.json", expect="matches MORE THAN ONE file")
    case("a documented command naming a script that does not exist",
         plant_missing_script_doc, check_instructions,
         token="script.py", expect="which does not exist")
    case("a test file that exits non-zero", plant_failing_test, check_tests,
         token="test_planted_fail.py", expect="does not pass")
    case("a test file reporting a partial pass", plant_partial_test,
         check_tests, token="test_planted_partial.py", expect="3/7 passed")
    case("a suite that ran no tests at all", plant_zero_test, check_tests,
         token="test_planted_zero.py", expect="a suite that ran no tests")
    case("a test file renamed out of the glob", plant_test_retired,
         check_tests, expect="cannot be retired by renaming it")
    case("a test file that exits 0 and prints nothing", plant_silent_test,
         check_tests, token="test_planted_silent.py",
         expect="printed no 'N/N passed' summary")
    case("no test files left to run at all", plant_no_tests, check_tests,
         expect="no tests/test_*.py found")
    case("an inventory paragraph that no longer matches its pattern",
         plant_no_inventory, check_inventory,
         expect="no documented count was checked at all")
    case("the defect log itself missing", plant_no_defect_log, check_citations,
         expect="APPENDIX_process.md is missing")

    # ---- cases added after the PATTERN-ATTRIBUTION AUDIT of DEF-093 -------
    case("a quoted password in a connect() call", plant_password_quoted,
         check_credentials, token="conn_note.md",
         expect="contains password assignment")
    case("an unquoted password in a note", plant_password_unquoted,
         check_credentials, token="handoff.md",
         expect="unquoted password assignment")
    case("a pgpass line for the WRDS host itself", plant_pgpass_wrds,
         check_credentials, token="wrdsline.md", expect="contains pgpass line")
    case("a quoted secret value", plant_quoted_secret, check_credentials,
         token="cfg.md", expect="quoted secret or token value")
    case("a hard-coded database user", plant_db_user, check_credentials,
         token="dbcfg.md", expect="hard-coded database user")
    case("a cloud provider access key", plant_provider_key, check_credentials,
         token="provider.md", expect="provider credential")
    case("a digest labelled as the account's hash", plant_account_hash,
         check_credentials, token="acctdigest.md",
         expect="digest labelled as the account")
    case("a credential in a UTF-16 transcript", plant_utf16_secret,
         check_credentials, token="transcript.md",
         expect="unquoted password assignment")
    case("a UTF-16 transcript behind a 5 KiB NUL run",
         plant_utf16_after_nul_run, check_credentials,
         token="transcript2.md", expect="unquoted password assignment")
    case("a credential in a file a BOM and one bad byte hid",
         plant_bom_then_invalid_byte, check_credentials,
         token="transcript3.md", expect="unquoted password assignment")
    case("a username too short to scan for", plant_short_username,
         check_credentials, {"WRDS_USER": ""}, seed=seed_username,
         expect="below the")
    case("a directory the scan skips that git would commit",
         plant_uncommittable_not_ignored, check_vendor_bytes,
         token="data/", expect="only one of them is there")
    case("a committed result that is not parseable JSON",
         plant_unparseable_json_result, check_result_provenance,
         token="planted_truncated.json", expect="is not parseable JSON")
    case("a committable JSON the vendor rules cannot read",
         plant_unparseable_json_vendor, check_vendor_bytes,
         token="planted_broken.json", expect="is not parseable JSON")
    case("a module that does not compile", plant_unparseable_module,
         check_static, token="planted_unclosed.py", expect="does not parse")
    case("a module that parses and uses a name that does not exist",
         plant_undefined_name, check_static, token="planted_undefined.py",
         expect="undefined name")
    # `--update` IS A CODE PATH AND HAD NO CASE. The refusal that stops a
    # renamed test suite from being written OUT of the manifest fires only
    # under `--update`, and every case here calls its check the way the gate
    # does. Measured deletable by the REV-012 gate sweep - one of two rules in
    # this file that were untested for a reason other than the toolchain. The
    # plant is the same retirement `plant_test_retired` stages; what differs
    # is which entry point sees it. REV-012.
    case("a retired test suite written out of the manifest by --update",
         plant_test_retired,
         functools.partial(check_script_hashes, update=True),
         expect="--update REFUSED")
    case("a provenance block naming no inputs at all", plant_no_inputs,
         check_result_provenance, token="planted_noinputs.json",
         expect="names NO inputs")
    case("a documented PowerShell switch that does not exist", plant_ps1_flag,
         check_instructions, token="-NoSuchSwitch",
         expect="does not accept")

    # ---- case added in REV-012, for the INVENTORY_MIN floor --------------
    case("one inventory claim edited out of its own pattern",
         plant_inventory_claim_unparsed, check_inventory,
         expect="INVENTORY_MIN")

    # ---- cases added in REV-013, one per rule of check [11] ---------------
    # Check [11] has four rules and they fail differently: a cell that is
    # absent, an exemption that has stopped being needed, a specification with
    # no row in the matrix at all, and a repository-level quantity whose
    # artefact key is gone. One plant each, because a check whose four rules
    # share one case has three rules that could be deleted in silence -
    # DEF-088's finding, and the reason this file has so many planted
    # violations rather than seventeen.

    def _cov_spec(d, spec):
        return os.path.join(d, "results", *COVERAGE_SPECS[spec].split("/"))

    def plant_coverage_cell_missing(d):
        """One reported quantity deleted from one specification."""
        fp = _cov_spec(d, "fe")
        doc = json.load(open(fp, encoding="utf-8"))
        doc.get("decay", {}).pop("3", None)
        json.dump(doc, open(fp, "w"))

    def plant_coverage_exemption_stale(d):
        """An exempted cell that has started being produced.

        The roster says this specification runs no placebos. Giving it one
        makes the stated reason false, and a roster whose reason has stopped
        being true is the failure this repository has logged three times.
        """
        fp = _cov_spec(d, "fe_dom_fsi_noplacebo")
        doc = json.load(open(fp, encoding="utf-8"))
        doc["placebos"] = {"perm": {"perm_foi_do": {"mean": 0.0, "t": 0.5}}}
        json.dump(doc, open(fp, "w"))

    def plant_coverage_unknown_spec(d):
        """A sixth committed specification with no row in the matrix."""
        fp = os.path.join(d, "results", "variants",
                          "l1_given_l0__weighting=ew.json")
        os.makedirs(os.path.dirname(fp), exist_ok=True)
        json.dump({"pooled": {"coefs": [{"name": "foi_do", "t": 9.9}]}},
                  open(fp, "w"))

    # THE FOUR RULES THE FIRST HONEST SWEEP FOUND UNTESTED.
    #
    # Check [11] was added in REV-013 with eight rules and four planted cases.
    # The rule-deletion sweep reported "0 not measured" and "76 of 77 caught"
    # for the whole gate, so nobody looked - and that number was a traceback
    # seventy-six times (section 13). The first sweep that actually ran said
    # 14 DELETABLE, and four of them were here: every rule that fires when an
    # artefact the roster NAMES has gone missing. A roster whose entries point
    # at files that are not there is the exact failure check [11] exists to
    # prevent, and it was the half of the check nothing exercised. REV-013.
    def plant_coverage_diagnostic_gone(d):
        os.remove(os.path.join(
            d, "results", "variants",
            "l1_given_l0__country_fe=True__exclude_country=BRA.json"))

    def plant_coverage_spec_artefact_gone(d):
        os.remove(_cov_spec(d, "stale025"))

    def plant_coverage_cross_artefact_gone(d):
        os.remove(os.path.join(d, "results", "nw_lag_sweep.json"))

    def plant_coverage_exemption_unused(d):
        """The specification an exemption is written FOR, gone.

        Its three exemptions then excuse nothing - and an exemption that
        excuses nothing is a roster entry that has silently stopped being
        true, which is the state COVERAGE_EXEMPT was built to make loud.
        """
        os.remove(_cov_spec(d, "fe_dom_fsi_noplacebo"))

    def plant_coverage_repo_quantity(d):
        """A headline repository number with its artefact key removed."""
        fp = os.path.join(d, "results", "break_test.json")
        doc = json.load(open(fp, encoding="utf-8"))
        doc.get("size_power", {}).pop("size_adjusted", None)
        json.dump(doc, open(fp, "w"))

    # CHECK [12], WHICH EXISTS BECAUSE DEF-089 RECURRED THREE TIMES IN ONE
    # ROUND. Its rules: an artefact whose command is missing from every
    # runner; a command whose ARGUMENTS no longer match the artefact it used
    # to produce (the subtler half - the step is present and produces a
    # different specification); and a stale entry in REPRODUCIBLE_EXEMPT.
    def plant_repro_step_gone(d):
        """The equal-weighted step deleted, artefact left in place."""
        fp = os.path.join(d, "run_study.ps1")
        txt = open(fp, encoding="utf-8").read()
        line = ('     "src\\study\\estimate_l1_given_l0.py" '
                '@("--country-fe", "--weighting", "ew")')
        assert line in txt, "fixture: the equal-weighted step moved"
        open(fp, "w", encoding="utf-8").write(txt.replace(line, "", 1))

    def plant_repro_args_drift(d):
        """The step survives and stops producing what it is quoted for."""
        fp = os.path.join(d, "run_study.ps1")
        txt = open(fp, encoding="utf-8").read()
        line = ('     "src\\study\\estimate_l1_given_l0.py" '
                '@("--country-fe", "--industry-fe", "--weighting", "ew")')
        assert line in txt, "fixture: the two-way equal-weighted step moved"
        open(fp, "w", encoding="utf-8").write(txt.replace(
            line, ('     "src\\study\\estimate_l1_given_l0.py" '
                   '@("--country-fe", "--weighting", "ew")'), 1))

    def plant_repro_exempt_stale(d):
        """The artefact an exemption names, removed.

        NOT by adding an entry to the roster in the tree copy: the self-test
        imports this module once and runs the IMPORTED function against the
        planted tree, so a constant edited in the copy's source is never read.
        The first version of this case planted that way, MISSED, and the miss
        was a property of the harness rather than of the rule - which is the
        same shape of false measurement section 13 found in the mutation
        sweep. The plant that works is the one the rule is actually about:
        an excuse whose subject is gone. REV-014.
        """
        os.remove(os.path.join(d, "results", "estimator_verification.json"))

    def plant_repro_duplicate_basename(d):
        """A second module with a name another module already has.

        The check resolves a runner's script name to a file by basename to
        read its argument defaults. Two candidates make that resolution
        depend on directory-walk order, so the rule refuses rather than
        picking - and a rule that refuses needs a case, or the sweep reports
        it deletable and is right.
        """
        src = os.path.join(d, "src", "study", "cost_model.py")
        dst = os.path.join(d, "src", "linkage", "cost_model.py")
        shutil.copyfile(src, dst)

    case("two modules sharing one basename, which resolution cannot decide",
         plant_repro_duplicate_basename, check_reproducible,
         token="cost_model.py", expect="directory-walk order")
    case("an artefact whose producing step was deleted from the runner",
         plant_repro_step_gone, check_reproducible,
         token="l1_given_l0__country_fe=True__weighting=ew.json",
         expect="no runner produces it")
    case("a runner step whose arguments drifted off the artefact it makes",
         plant_repro_args_drift, check_reproducible,
         token="__industry_fe=True__weighting=ew.json",
         expect="no runner produces it")
    case("an entry in REPRODUCIBLE_EXEMPT that excuses nothing",
         plant_repro_exempt_stale, check_reproducible,
         token="estimator_verification.json",
         expect="An excuse for nothing")

    case("a reported quantity missing from one specification",
         plant_coverage_cell_missing, check_coverage, token="horizon 3")
    case("an exemption whose cell has started being produced",
         plant_coverage_exemption_stale, check_coverage, token="EXEMPTED")
    case("a committed specification with no row in the matrix",
         plant_coverage_unknown_spec, check_coverage, token="COVERAGE_SPECS")
    case("a headline repository number with no artefact behind it",
         plant_coverage_repo_quantity, check_coverage,
         token="size-corrected p")
    case("a diagnostic artefact the roster names, gone from disk",
         plant_coverage_diagnostic_gone, check_coverage,
         token="COVERAGE_DIAGNOSTIC", expect="which is not on disk")
    case("a rostered specification's artefact, gone from disk",
         plant_coverage_spec_artefact_gone, check_coverage,
         token="stale025", expect="missing or unreadable")
    case("a cross-artefact every specification is checked against, gone",
         plant_coverage_cross_artefact_gone, check_coverage,
         token="nw_lag_sweep.json",
         expect="unchecked for every specification")
    case("an exemption whose specification has gone, so it excuses nothing",
         plant_coverage_exemption_unused, check_coverage,
         token="COVERAGE_EXEMPT", expect="the exemption now excuses nothing")

    def _tree(dst, drop_user_file):
        shutil.copytree(config.HERE, dst,
                        ignore=shutil.ignore_patterns("data", "logs",
                                                      "_to_delete", ".git",
                                                      "__pycache__"))
        if drop_user_file:
            up = os.path.join(dst, "wrds_user.txt")
            if os.path.exists(up):
                os.remove(up)

    # ONE CHECK AT A TIME, FOR THE RULE-DELETION SWEEP ONLY. Every case runs
    # exactly one check function, so a case for check A can never notice a
    # rule deleted from check B - which means running all of them per deleted
    # rule does the same work 11 times over and then discards it. The sweep in
    # tests/mutation_sweep.py passes the enclosing check's name and gets an
    # identical verdict for about a tenth of the time. It is a filter, never a
    # default: a bare `--self-test` still runs every case, and the equivalence
    # is asserted by running a sample of sites both ways. An unrun measurement
    # is the thing DEF-088 through DEF-094 are about, and this one had become
    # a measurement nobody would wait for. REV-013.
    if only_check:
        # `__name__`, NOT ASSUMED. One case wraps its check in
        # functools.partial to pass update=True, and a partial has no
        # `__name__` - so the bare attribute access raised AttributeError for
        # EVERY value of --self-test-check, including the ones the sweep uses.
        # The sweep reads a non-zero exit as "the suite noticed", so a crash
        # here would have been indistinguishable from a rule being caught:
        # the shortcut that made the sweep affordable would have certified
        # every rule it touched by falling over. It was found by using the
        # flag by hand, which nothing else in this repository does.
        # REV-013 / DEF-099.
        cases = [c for c in cases if _check_name(c["fn"]) == only_check]
        if not cases:
            # EXIT 2, NOT 1, AND THE DISTINCTION IS LOAD-BEARING. The
            # rule-deletion sweep reads a non-zero exit as "the suite noticed
            # the deletion". If a check with NO planted case exited 1 here,
            # every one of its rules would be reported as caught by a suite
            # that had run nothing - a check reported as coverage that cannot
            # fail, which is the exact defect this file was rewritten to end,
            # reintroduced by the shortcut that made the sweep affordable. It
            # printed "77 of 77 caught" once before this line said 2.
            # REV-013.
            print(f"NO SELF-TEST CASE exercises {only_check}. Nothing was "
                  f"measured; this is not a pass and not a failure.")
            sys.exit(2)

    broken = 0
    uncertified = 0
    for c in cases:
        tmp = tempfile.mkdtemp(prefix="checkrepo-")
        old = {k: os.environ.get(k) for k in c["env"]}
        before, got, control = [], [], []
        try:
            for k, v in c["env"].items():
                if v == "":
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            base = os.path.join(tmp, "clean")
            dirty = os.path.join(tmp, "repo")
            ctrl = os.path.join(tmp, "control")
            _tree(base, c["drop_user_file"])
            _tree(dirty, c["drop_user_file"])
            _tree(ctrl, c["drop_user_file"])
            if c["seed"]:
                for t in (base, dirty, ctrl):
                    c["seed"](t)
            c["plant"](dirty)
            plant_benign(ctrl)
            with contextlib.redirect_stdout(_io.StringIO()):
                c["fn"](before.append, root=base)
                c["fn"](got.append, root=dirty)
                c["fn"](control.append, root=ctrl)
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            shutil.rmtree(tmp, ignore_errors=True)

        if c["expect"]:
            # Differential too. Both `expect` cases used to search only `got`,
            # so they passed on a PRE-EXISTING condition and a check that
            # printed the sentence unconditionally satisfied them.
            newly = [g for g in got if c["expect"] in g and g not in before]
            how = f"NEW message containing {c['expect']!r}"
        else:
            newly = [g for g in got if g not in before]
            how = "new finding vs the clean tree"
        if c["token"]:
            newly = [g for g in newly if c["token"] in g]
            how += f", naming {c['token']!r}"
        # NEGATIVE CONTROL. Reaction is not discrimination: a check that
        # flagged everything passed 11 of these 14 cases, and still passed 9
        # after the token requirement. A check that also fires on a benign new
        # file has proved nothing by firing on the planted one.
        noise = [g for g in control if g not in before]
        if noise:
            broken += 1
            print(f"  NOISY   {c['name']}")
            print(f"           fires on a BENIGN new file too, so reacting to "
                  f"the plant proves nothing: {noise[0][:90]}")
            continue
        if not newly:
            broken += 1
        print(f"  {'CAUGHT ' if newly else 'MISSED '} {c['name']}")
        print(f"           {how}: "
              + (newly[0][:110] if newly
                 else "NOTHING - this check does not react to its own violation"))
        # A PRE-EXISTING FINDING IS CONTEXT FOR A MISS, NOT A VETO ON A CATCH.
        # This block began as an unconditional veto: any case whose check
        # already had findings on the clean tree was refused certification.
        # That was aimed at a real defect - an audit once replaced a check body
        # with a stub that flagged every non-.md file, and it passed its case
        # by reacting indiscriminately - but it is the wrong instrument for it.
        # Indiscriminate reaction is caught precisely, twice over, by the
        # benign negative control above and by the `token` requirement, and the
        # stub died to both. What the veto measured instead was whether the
        # REPOSITORY currently has a finding, which is not a property of the
        # check under test. This repository ships with one deliberate red (the
        # `return_panel.json` staleness of DEF-086), so the veto permanently
        # withheld certification from 7 of 33 cases that had each produced a
        # new, token-naming finding and stayed silent on the control - a
        # complete demonstration. A suite that reports "26 of 33" forever
        # teaches its reader to ignore the number, which is how a control gets
        # deleted. So: a CAUGHT case is certified on its own evidence, and the
        # pre-existing count is printed as context. A MISS is where a
        # pre-existing finding genuinely matters - a check that bails out at
        # its first failure never reaches the planted rule, and the miss is an
        # artefact of the dirty tree rather than a hole - so a MISSED case with
        # findings on the clean tree is reported as DIRTY and named as
        # unmeasured rather than as a hole. DEF-085, DEF-090.
        if before:
            print(f"           ({len(before)} pre-existing finding(s) on the "
                  f"clean tree" + (", which may be masking this"
                                   if not newly else "") + ")")
        if not newly and before:
            uncertified += 1
            broken -= 1
            print(f"           DIRTY - not counted as a hole: clear "
                  f"{before[0][:70]!r} and re-run before trusting this MISS")
            continue
    print()
    # A MISSED/NOISY case and a DIRTY case are different failures and used to
    # share one exit message. MISSED means the check cannot detect its own
    # violation - a hole in the gate. DIRTY means the check is currently
    # firing on the clean tree, so this suite cannot measure it either way;
    # that is usually a real finding elsewhere in the repo, not a broken
    # check, and telling the reader "cannot detect its own violation" sent
    # them hunting in the wrong file. Both still exit non-zero. DEF-090.
    if broken:
        print(f"self-test FAILED: {broken} of {len(cases)} checks cannot "
              f"detect their own violation.")
        if uncertified:
            print(f"           ({uncertified} further case(s) could not be "
                  f"certified - see DIRTY above.)")
        sys.exit(1)
    if uncertified:
        print(f"self-test: {len(cases) - uncertified} of {len(cases)} cases "
              f"passed; {uncertified} could NOT BE CERTIFIED because the check "
              f"they\nexercise is currently failing on the clean tree. That is "
              f"not a broken check - it\nis this suite declining to certify "
              f"what it cannot measure. Clear the failure\nand re-run.")
        sys.exit(1)
    print(f"self-test passed: all {len(cases)} planted violations were caught")



# THE ARTEFACTS A RUNNER PRODUCES, AGAINST THE ARTEFACTS ON DISK.
#
# DEF-089 is "a number this repository reports that following this repository
# cannot regenerate". It was logged in REV-013 against the headline
# specification, closed by adding a step, and recurred THREE TIMES in REV-014 -
# the equal-weighted arm, its signal, and the Brazil-excluded two-way variant,
# all quoted in README, all rostered in COVERAGE_REPO, none produced by any
# step in any runner. Three instances in one round is not an oversight, it is a
# missing instrument, and the fix for a missing instrument is not a fourth
# careful reading.
#
# The artefact knows what produced it. `_provenance.script` records the module
# and `variant` records exactly the arguments that were not at their defaults -
# which is the same pair a runner line carries. So the check is a set
# comparison, and it needs no second implementation of `variant_tag`: the
# artefact supplies the tag, the runner supplies the command, and a tag with no
# command is a number a reader cannot reproduce. REV-014.
RUNNER_STEP_RX = re.compile(
    r'Step\s+\d+\s+\d+\s+"[^"]*"\s+`?\s*"([^"]+\.py)"\s*@\(([^)]*)\)',
    re.S)
# ORDER MATTERS IN THE ALTERNATION. With the `$var` branch first, `src` is a
# valid match for it and every literal `python src<sep>study<sep>MODULE`
# (a real path, spelled with placeholders here because this comment is
# itself scanned by check [10] and a literal would be read as an
# instruction to run a file that does not exist) was captured as
# the three letters "src" - a regex that silently stopped seeing the commands
# it exists to find. The path branch goes first. REV-014.
RUNNER_PLAIN_RX = re.compile(r'^[ \t]*python\s+((?:src|tests)[^\s`]*\.py'
                             r'|\$[A-Za-z_]\w*)([^\r\n`]*)', re.M)
# `$build = "src\linkage\build_return_panel.py"` and `param([int]$IcioLag = 1)`.
# Two runners name their script through a variable and one passes a parameter
# whose value is the script's own default, so a parser that reads only literals
# reported `return_panel.json` and `network_signal.json` as produced by nothing
# - two false findings in a check whose whole value is that its findings are
# real. These resolve the assignment and the param default; anything else
# unresolved stays a `$name` and will not match, which fails loudly rather than
# passing quietly. REV-014.
PS1_ASSIGN_RX = re.compile(r'^\s*\$(\w+)\s*=\s*"([^"]+)"\s*$', re.M)
PS1_PARAM_DEFAULT_RX = re.compile(
    r'(?:\[[^\]]+\]\s*)?\$(\w+)\s*=\s*([^,\r\n)]+)')

# Artefacts produced by something that is deliberately not in a runner, with
# the reason. An entry that stops being true fails, exactly as COVERAGE_EXEMPT
# does - a roster of excuses nobody rechecks is the failure this file logs
# most often.
REPRODUCIBLE_EXEMPT = {
    "estimator_verification.json":
        "written by tests/verify_estimators.py, which run_study.ps1 DOES run "
        "as a step - the artefact is named for the test, not for a study "
        "module, and the script-name match is on the module basename",
}


def _win_basename(p):
    """The last component of a path written with EITHER separator.

    `os.path.basename` splits on the platform's separator only, so every
    a `src<sep>study<sep>MODULE` path in a .ps1 came back whole on Linux and matched no
    artefact - a check that passed nothing, which is worse than a check that
    fails, because the gate would have gone green on a Windows machine and red
    here for reasons unrelated to the repository. The runners are Windows
    scripts read on both. REV-014.
    """
    return re.split(r"[\\/]", p)[-1]


def _ps1_vars(txt):
    """`$name` -> literal, from plain assignments and `param()` defaults."""
    v = {f"${k}": val.strip().strip('"').strip("'")
         for k, val in PS1_ASSIGN_RX.findall(txt)}
    m = re.search(r"param\s*\((.*?)\n\)", txt, re.S)
    if m:
        for k, val in PS1_PARAM_DEFAULT_RX.findall(m.group(1)):
            v.setdefault(f"${k}", val.strip().strip('"').strip("'"))
    return v


ARG_DEFAULT_RX = re.compile(
    r'add_argument\(\s*"(--[\w-]+)"([^)]*)\)', re.S)


def _arg_defaults(path):
    """{dest: default-as-text} for one script's declared arguments.

    `build_network_signal.py --icio-lag 1` passes the value the script already
    defaults to, so `variant_tag` records NOTHING and the artefact's variant is
    empty while the command's is not. Without this the check reported the
    default network signal as produced by no runner - a false finding, and a
    false finding in an instrument built because false confidence is this
    repository's recurring failure is worse than no instrument.

    Text munging, not parsing, and it errs toward NOT knowing a default: an
    unrecognised form leaves the argument in the comparison, which fails
    loudly. The same limit `check_instructions` declares for the same reason.
    """
    try:
        txt = _uncommented(open(path, encoding="utf-8",
                                errors="replace").read())
    except OSError:
        return {}
    out = {}
    for flag, rest in ARG_DEFAULT_RX.findall(txt):
        dest = flag[2:].replace("-", "_")
        if "store_true" in rest:
            out[dest] = "False"
            continue
        m = re.search(r'default\s*=\s*("[^"]*"|\'[^\']*\'|[\w.+-]+)', rest)
        if m:
            out[dest] = m.group(1).strip('"\'')
    return out


def _runner_commands(root, fail):
    """(script basename, {arg: value}) for every command in every .ps1."""
    out = []
    for fn in sorted(os.listdir(root)):
        if not fn.endswith(".ps1"):
            continue
        txt = read_text(os.path.join(root, fn), fail, root) or ""
        vs = _ps1_vars(txt)
        sub = (lambda t: vs.get(t, t))
        for m in RUNNER_STEP_RX.finditer(txt):
            toks = [sub(t.strip().strip('"').strip("'"))
                    for t in m.group(2).split(",")]
            out.append((_win_basename(sub(m.group(1))),
                        _argv_to_variant([t for t in toks if t])))
        for m in RUNNER_PLAIN_RX.finditer(txt):
            out.append((_win_basename(sub(m.group(1))),
                        _argv_to_variant([sub(t)
                                          for t in m.group(2).split()])))
    return out


def _argv_to_variant(toks):
    """`["--country-fe", "--weighting", "ew"]` -> {country_fe: True, ...}.

    A value always follows its flag here; there are no positional arguments
    and no `--flag=value` spellings in any runner. Repeated flags accumulate,
    which is what `--include dom --include fsi` means and what `variant_tag`
    flattens with a comma.
    """
    var, i = {}, 0
    while i < len(toks):
        t = toks[i]
        if not t.startswith("--"):
            i += 1
            continue
        if t.startswith("--") and "=" in t:
            k, v = t[2:].split("=", 1)
            var.setdefault(k.replace("-", "_"), []).append(v)
            i += 1
            continue
        k = t[2:].replace("-", "_")
        if i + 1 < len(toks) and not toks[i + 1].startswith("-"):
            var.setdefault(k, []).append(toks[i + 1])
            i += 2
        else:
            var[k] = True
            i += 1
    return {k: (True if v is True else v) for k, v in var.items()}


def _variant_key(var):
    """A comparable form for an artefact variant or a parsed command.

    Values are compared as text, with a numeric fallback so `--min-density
    0.10` and a recorded `0.1` are the same specification. `True` is the
    store_true marker on both sides.
    """
    out = {}
    for k, v in (var or {}).items():
        if v is True:
            out[k] = "True"
            continue
        seq = v if isinstance(v, list) else [v]
        parts = []
        for x in seq:
            try:
                parts.append(f"{float(x):.10g}")
            except (TypeError, ValueError):
                parts.append(str(x))
        out[k] = ",".join(parts)
    return out


def check_reproducible(fail, root=None):
    """Every committed artefact is produced by a command in a runner.

    Scope, stated so the green line is not read as more than it is: it matches
    the artefact's own `_provenance.script` and `variant` against the commands
    the .ps1 runners contain. It does not check that the command SUCCEEDS, that
    the runner's ordering is right, or that the artefact on disk came from that
    command rather than from a hand-typed one - only that a reader following
    this repository has a command to type for every number it reports.

    An artefact whose `_provenance` records no script cannot be checked at all;
    those are counted and named rather than passed over, because "not checked"
    printed as nothing is how the rule-deletion sweep spent four revisions
    reporting a traceback as a catch.
    """
    root = root or config.HERE
    print("[12] every artefact has a command")
    rd = os.path.join(root, "results")
    cmds = _runner_commands(root, fail)
    # BASENAME -> PATH, and a collision is a finding rather than a coin toss.
    # `os.walk` order is not guaranteed across filesystems, so two modules
    # sharing a basename would give this check a different answer on two
    # machines - the failure mode `_win_basename` was just written to end,
    # arriving through the other door. There are none today; if one appears,
    # the check says so instead of picking one.
    where_py, dupes = {}, {}
    for dp, dirs, fs in os.walk(root):
        dirs[:] = [d for d in dirs
                   if d not in {".git", "__pycache__", "data", "logs",
                                "_to_delete", ".venv", "venv"}]
        for f in sorted(fs):
            if not f.endswith(".py"):
                continue
            if f in where_py:
                dupes.setdefault(f, [where_py[f]]).append(os.path.join(dp, f))
            else:
                where_py[f] = os.path.join(dp, f)
    for f, paths in sorted(dupes.items()):
        fail(f"two modules are both named {f} ({', '.join(rel(x, root) for x in paths)}). "
             f"This check resolves a runner's script name to a file by "
             f"basename to read its argument defaults, and with two "
             f"candidates the answer depends on directory-walk order - "
             f"which is not the same on two machines.")
    have = {}
    for script, var in cmds:
        dflt = _arg_defaults(where_py.get(script, ""))
        key = _variant_key(var)
        # AT ITS DEFAULT IS NOT A VARIANT, which is `variant_tag`'s own rule.
        key = {k: v for k, v in key.items()
               if k not in dflt or _variant_key({k: dflt[k]})[k] != v}
        have.setdefault(script, []).append(key)

    seen = bad = 0
    unchecked = []
    used_exempt = set()
    for dirpath, _dirs, files in os.walk(rd):
        for fn in sorted(files):
            if not fn.endswith(".json"):
                continue
            # NOT `rel`: this function calls the module-level rel() helper
            # above, and a local of that name makes it a free variable that
            # is unassigned until this line - a NameError raised only on the
            # path where the duplicate-basename rule fires, i.e. only when
            # the check finds something. Found by its own self-test case,
            # which is what those exist for. REV-014.
            relp = os.path.relpath(os.path.join(dirpath, fn),
                                   rd).replace(os.sep, "/")
            try:
                doc = json.load(open(os.path.join(dirpath, fn),
                                     encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(doc, dict):
                continue
            pv = doc.get("_provenance")
            scripts = []
            for e in (pv if isinstance(pv, list) else [pv]):
                if isinstance(e, dict) and e.get("script"):
                    scripts.append(_win_basename(e["script"]))
            if not scripts:
                unchecked.append(relp)
                continue
            seen += 1
            if fn in REPRODUCIBLE_EXEMPT:
                used_exempt.add(fn)
                continue
            want = _variant_key(doc.get("variant"))
            if any(want in have.get(s, []) for s in scripts):
                continue
            bad += 1
            bits = []
            for k, v in sorted(want.items()):
                flag = "--" + k.replace("_", "-")
                if v == "True":
                    bits.append(flag)
                else:
                    for one in v.split(","):
                        bits.append(f"{flag} {one}")
            flags = " ".join(bits) or "(no flags)"
            fail(f"results/{relp} is committed and no runner produces it. "
                 f"Its provenance names {scripts[0]} and its `variant` says "
                 f"the arguments were: {flags}. Add a Step to run_study.ps1 "
                 f"(or the runner that owns it) that runs exactly that, or "
                 f"add it to REPRODUCIBLE_EXEMPT with a reason. This is "
                 f"DEF-089: a number a reader cannot regenerate.")
    stale = sorted(set(REPRODUCIBLE_EXEMPT) - used_exempt)
    for k in stale:
        bad += 1
        fail(f"REPRODUCIBLE_EXEMPT excuses {k}, which is not a committed "
             f"artefact with a recorded script. An excuse for nothing is a "
             f"roster that has stopped being true.")
    print(f"     {seen} artefact(s) checked against {len(cmds)} runner "
          f"command(s); {bad} unreproducible")
    # NAMED, NOT COUNTED. A number of things this check cannot see, printed
    # as a number, is a hole a reader has to go and find. These are artefacts
    # written by modules that record no `_provenance.script`; the reach of the
    # check ends at them and the list says where.
    if unchecked:
        print(f"     {len(unchecked)} record no producing script and are "
              f"outside this check's reach:")
        for u in unchecked:
            print(f"       results/{u}")
    return bad == 0

def main():
    # allow_abbrev=False: `--u` matched `--update`, so the one flag that
    # rewrites the audited artefact was two keystrokes from a typo.
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--no-tests", action="store_true")
    ap.add_argument("--update", action="store_true",
                    help="rewrite results/manifest_scripts.csv from the code on "
                         "disk. Deliberate act: the check otherwise COMPARES.")
    ap.add_argument("--self-test", action="store_true",
                    help="plant a known violation for each check and assert it "
                         "is caught")
    ap.add_argument("--self-test-check", default=None,
                    help="restrict --self-test to the cases exercising one "
                         "check function, by name (e.g. check_coverage). For "
                         "tests/mutation_sweep.py --target gate, which deletes "
                         "one rule at a time and only ever needs that rule's "
                         "own check. A bare --self-test runs every case.")
    args = ap.parse_args()

    if args.self_test:
        print("self-test: planting a known violation for each check"
              + (f" [{args.self_test_check} only]" if args.self_test_check
                 else "") + "\n")
        self_test(args.self_test_check)
        return
    if args.self_test_check:
        sys.exit("--self-test-check only means anything with --self-test.")

    failures = []

    def fail(msg):
        failures.append(msg)
        print(f"    FAIL  {msg}")

    print(f"checking {config.HERE}\n")
    check_credentials(fail)
    check_vendor_bytes(fail)
    check_provenance(fail)
    check_script_hashes(fail, update=args.update)
    if not args.no_tests:
        check_tests(fail)
    check_citations(fail)
    check_static(fail)
    check_inventory(fail)
    check_result_provenance(fail)
    check_instructions(fail)
    check_coverage(fail)
    check_reproducible(fail)

    print()
    if failures:
        print(f"{len(failures)} check(s) FAILED:")
        for f in failures:
            print(f"  - {f}")
        sys.exit(1)
    print("all checks passed - safe to commit")


if __name__ == "__main__":
    main()
