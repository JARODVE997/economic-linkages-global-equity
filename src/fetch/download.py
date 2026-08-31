"""
The generic downloader. One place that touches the network for public files.

Every file lands in data/raw/<group>/ with a sidecar recording the URL, the
response headers, the byte count and the SHA-256. Raw extracts are immutable: no
later stage may modify a file here, only read it and write derivatives
elsewhere. That is what makes a bad transformation replayable rather than
permanent.

On request headers - AND WHY THEY ARE NOT THE FIX
-------------------------------------------------
The OECD file host serves .xlsx and .pdf to any client but returns 403 on the
.zip files unless the request looks like a browser. Confirmed by hand: the same
URL that 403s a requests-default client returns 200 with Content-Length
110,135,258 from a browser on the same machine.

That reads like a header problem and it is not. DEF-002b sent browser-equivalent
headers including a Referer and the full Sec-Fetch-* set: 403 on all 26 zips.
DEF-002c tried HTTP/2 through httpx: identical failure. Cloudflare bot
management fingerprints the TLS and HTTP/2 handshake, which no header can
change, and the only Python clients that pass are TLS-impersonation libraries -
using one would defeat a control the publisher deliberately applied. The
supported route for the ICIO zips is a browser download plus
`ingest_icio_manual.py`.

DEFAULT_HEADERS below is kept because it is correct politeness against hosts
that merely filter on User-Agent, not because it defeats Cloudflare. --polite-ua
on the fetch scripts switches to a descriptive identifier, which is the better
citizen and is what to try first against a host that does not filter.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
import zipfile
from datetime import datetime

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402

CHUNK = 1 << 20  # 1 MiB
MAX_ATTEMPTS = 3


class CloudflareBlocked(RuntimeError):
    """The origin sits behind Cloudflare bot management and refuses this client.

    Not recoverable by retrying, changing headers, or switching HTTP version -
    the fingerprint being checked is the TLS and HTTP/2 handshake itself. The
    supported route is the publisher's own download page in a browser.
    """

    def __init__(self, url):
        super().__init__(f"blocked by Cloudflare bot management: {url}")
        self.url = url

POLITE_UA = ("economic-linkages-global-equity/0.1 "
             "(academic replication; contact via the repository)")
BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/139.0.0.0 Safari/537.36")

DEFAULT_HEADERS = {
    "User-Agent": BROWSER_UA,
    "Accept": "*/*",
    "Accept-Language": "en-GB,en;q=0.9",
    # identity, NOT gzip. requests decodes transparently, so the bytes written
    # to disk are DECOMPRESSED while Content-Length describes the COMPRESSED
    # response - and the two are compared directly below. A 60,000-byte text
    # file served with Content-Encoding: gzip and Content-Length: 166 was
    # rejected as "truncated", blaming the server for a healthy response. The
    # Dartmouth TNIC readmes are exactly the kind of file mod_deflate
    # compresses. See DEF-041.
    "Accept-Encoding": "identity",
    "Connection": "keep-alive",
}


# First bytes of the formats this project downloads. Enough to tell an archive
# from an HTML error page, which is the failure that actually happens.
MAGIC = {
    ".zip": (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"),
    ".xlsx": (b"PK\x03\x04",),
    ".xls": (b"\xd0\xcf\x11\xe0",),
    ".pdf": (b"%PDF",),
    ".gz": (b"\x1f\x8b",),
}


def _verify_shape(tmp_path, name):
    """Reject a file whose first bytes are not what its extension promises.

    The parameter is the .part file, never the filed one - it is deleted on
    failure. Named `tmp_path` because the caller has a `path` that means the
    opposite and the shadowing was a trap.
    """
    with open(tmp_path, "rb") as fh:
        head = fh.read(64)
    # Extension-blind first. MAGIC covers five extensions and everything else
    # was filed unchecked, so a `.csv` or `.txt` that is really an HTML error
    # page - served with an honest Content-Length - was hashed, sidecarred and
    # skipped forever after, which is DEF-039's own wording for the defect it
    # was meant to close. Three of the six default TNIC fetches are .txt.
    # 64 bytes, not 8. The first version read eight and tested a NINE-byte
    # token, so `<!DOCTYPE html>` - the form Cloudflare, Apache and nginx all
    # emit - was accepted, which is the dominant case of the exact failure this
    # check exists to catch. Leading whitespace defeated it too.
    #
    # `<?xml` is deliberately NOT here: an XML body is a legitimate payload for
    # an XML endpoint, and rejecting it on sight was a new defect, not a fix.
    # An HTML document, by contrast, is never the thing this project downloads.
    ext = os.path.splitext(name)[1].lower()
    lead = head.lstrip().lower()
    if ext not in (".html", ".htm", ".xml") and (
            lead.startswith((b"<html", b"<!doctype html", b"<!doctype\n"))
            or lead.startswith(b"<!--") and b"<html" in head.lower()):
        with open(tmp_path, "rb") as fh:
            preview = fh.read(200).decode("utf-8", "replace").strip()
        os.remove(tmp_path)
        raise RuntimeError(
            f"{name}: the body is an HTML document, not data - almost always "
            f"an error page served with a 200. Preview: {preview[:160]!r}")
    magic = MAGIC.get(ext)
    if not magic:
        return "no structural check for this extension"
    if not any(head.startswith(m) for m in magic):
        preview = head.decode("utf-8", "replace").strip()
        os.remove(tmp_path)
        raise RuntimeError(
            f"{name}: the bytes are not {ext} - first bytes {head!r}. This is "
            f"almost always an error page served with a 200. Preview: "
            f"{preview[:160]!r}")
    if ext in (".zip", ".xlsx"):
        try:
            with zipfile.ZipFile(tmp_path) as z:
                bad = z.testzip()
        except Exception as exc:            # noqa: BLE001
            # Not just BadZipFile: an unsupported compression method raises
            # NotImplementedError, which escaped the handler and left the
            # .part behind.
            os.remove(tmp_path)
            raise RuntimeError(f"{name}: archive unreadable - "
                               f"{type(exc).__name__}: {exc}") from exc
        if bad:
            os.remove(tmp_path)
            raise RuntimeError(f"{name}: archive member {bad} fails its CRC")
        # A CRC pass over every member is a STRONG check: it detects truncation
        # anywhere in the file, which is what DEF-038 was really protecting
        # against.
        return "archive CRC verified"
    if ext == ".xls":
        # Legacy OLE. Magic bytes alone would not catch a truncated body, so
        # actually parse it. Without xlrd the check is weak and says so - it
        # does not pretend.
        try:
            import xlrd
            wb = xlrd.open_workbook(tmp_path)
            return f"xls parsed, {wb.nsheets} sheet(s)"
        except ImportError:
            return "magic bytes only (install xlrd for a real .xls check)"
        except Exception as exc:                               # noqa: BLE001
            os.remove(tmp_path)
            raise RuntimeError(f"{name}: not a readable .xls - "
                               f"{type(exc).__name__}: {exc}") from exc
    return "magic bytes only"


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def _safe(name):
    """Flatten a group name into something that is a single path component.

    Groups are written as 'icio/2025' for directory layout, but a manifest is
    one file per group, so the slash has to go or open() fails with ENOENT on a
    directory that does not exist. This was defect DEF-001.
    """
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_")


def fetch(url, group, filename=None, force=False, timeout=60,
          referer=None, polite=False, resume=True):
    """Download `url` into data/raw/<group>/. Returns the local path, or raises.

    Skips the download when the file is already present and its recorded
    SHA-256 still matches, so the script is safe to re-run. A filed file is
    never overwritten without `force`.

    `resume` is accepted and ignored; see DEF-037 for why partial resumption was
    removed rather than fixed. An interrupted download is retried from zero.
    """
    outdir = os.path.join(config.RAW_DIR, *group.split("/"))
    os.makedirs(outdir, exist_ok=True)
    name = filename or url.split("/")[-1].split("?")[0] or "download.bin"
    path = os.path.join(outdir, name)
    meta_path = path + ".meta.json"
    tmp = path + ".part"

    # A FILED FILE IS IMMUTABLE. DEF-006 adopted that rule after a fix
    # overwrote two correct files, and `ingest_icio_manual.py` implements it -
    # but this module, which handles four of the five acquisition routes, never
    # got it. Three ways a filed file was being destroyed: no sidecar meant the
    # guard was skipped entirely; a hash mismatch printed a warning and
    # refetched; and `force` was unconditional.
    #
    # The first is the one that mattered. `fetch_concordance.py` and
    # `diagnose_icio.py` both instruct the operator to download a blocked file
    # in a browser and drop it into `data/raw/...`, which produces exactly a
    # file with no sidecar - and the next run silently replaced the operator's
    # hand-placed copy. See DEF-040.
    if os.path.exists(path) and not force:
        if not os.path.exists(meta_path):
            print(f"  [KEEP] {name} is on disk with no sidecar - hand-placed, "
                  f"and this module did not file it. Refusing to overwrite it. "
                  f"Delete it, or pass force=True, if you want it refetched.")
            print("         NOTE: with no sidecar it will NOT appear in "
                  "manifest_raw_*.csv, because write_manifest builds the "
                  "manifest from sidecars. The file is on disk and absent "
                  "from the provenance record.")
            return path
        try:
            meta = json.load(open(meta_path, encoding="utf-8"))
        except (ValueError, OSError):
            meta = None
        if meta is None:
            raise RuntimeError(f"{name}: sidecar is unreadable. Refusing to "
                               f"overwrite a filed file on a guess.")
        if meta.get("sha256") == _sha256(path):
            print(f"  [skip] {name}  ({meta['bytes']:,} bytes, hash matches)")
            return path
        raise RuntimeError(
            f"{name} is on disk but does not match its recorded hash. That is "
            f"either corruption or a hand edit, and refetching over it destroys "
            f"the evidence either way. Investigate, then delete the file or "
            f"pass force=True.")

    headers = dict(DEFAULT_HEADERS)
    if polite:
        headers["User-Agent"] = POLITE_UA
    if referer:
        headers["Referer"] = referer
        headers["Origin"] = "/".join(referer.split("/")[:3])

    last_error = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        h = dict(headers)
        # RESUME REMOVED. Nothing tied the bytes already in `.part` to the
        # response now being appended: no If-Range, no ETag, no record of which
        # URL or which run wrote the partial. And because `total` was
        # reconstructed as Content-Length + start, the arithmetic was
        # self-consistent BY CONSTRUCTION, so the DEF-005 size check could not
        # fail. One interrupted download plus one 403 first attempt - the normal
        # path for the OECD host - welded a stale prefix onto a fresh body,
        # filed it, and hashed the result into the sidecar as ground truth. That
        # is DEF-005 reintroduced through the mechanism added to prevent it.
        #
        # It also never worked across runs: resume was gated on `attempt > 1`,
        # so a partial from a previous process was always truncated anyway. What
        # is lost is re-downloading within one invocation; what is gained is
        # that a filed file is the file the server sent. See DEF-037.
        if os.path.exists(tmp):
            os.remove(tmp)

        print(f"  [get ] {name}"
              + (f"  (attempt {attempt})" if attempt > 1 else ""))
        t0 = time.time()
        try:
            with requests.get(url, stream=True, timeout=timeout, headers=h) as r:
                if r.status_code == 403 and r.headers.get("server", "").lower() == "cloudflare":
                    # Cloudflare bot management. It fingerprints the TLS and
                    # HTTP/2 handshake, not the headers, so no amount of header
                    # tuning from a Python client will pass and retrying only
                    # wastes time. Fail fast and point at the browser route,
                    # which is what the publisher intends. See DEF-002c.
                    raise CloudflareBlocked(url)
                if r.status_code == 403 and attempt < MAX_ATTEMPTS:
                    # Header filtering. Escalate to a fuller browser fingerprint
                    # before giving up - see the module docstring.
                    # TWO THINGS THIS USED TO DO THAT IT HAD NO RIGHT TO.
                    #
                    # It overwrote `POLITE_UA` unconditionally, so
                    # `--polite-ua` - the flag whose whole purpose is to
                    # identify this client honestly - was silently reverted by
                    # the first 403, which is precisely the moment the
                    # operator asked to be identified. The escalation is a
                    # header-filtering workaround, not a licence to stop
                    # saying who is calling: a polite run now escalates the
                    # Accept/Sec-Fetch headers and KEEPS its own User-Agent.
                    # If that still 403s, the answer is the browser route, not
                    # a better disguise.
                    #
                    # And it set `Referer: <the OECD landing page>` for hosts
                    # that have nothing to do with the OECD - Dartmouth for
                    # TNIC, census.gov for the concordances - asserting a
                    # cross-origin click that never happened. A Referer is only
                    # sent now when the caller supplied one, which is the only
                    # case where it is true. DEF-093.
                    print("         403 - retrying with fuller headers"
                          + ("" if polite else " and a browser User-Agent"))
                    esc = {
                        "Accept": ("text/html,application/xhtml+xml,application/xml;"
                                   "q=0.9,image/avif,image/webp,*/*;q=0.8"),
                        "Sec-Fetch-Dest": "document",
                        "Sec-Fetch-Mode": "navigate",
                        "Sec-Fetch-Site": "cross-site",
                        "Sec-Fetch-User": "?1",
                        "Upgrade-Insecure-Requests": "1",
                    }
                    if not polite:
                        esc["User-Agent"] = BROWSER_UA
                    if referer:
                        esc["Referer"] = referer
                    headers.update(esc)
                    last_error = "403 Forbidden"
                    time.sleep(1.5 * attempt)
                    continue
                r.raise_for_status()

                total = int(r.headers.get("Content-Length") or 0)
                done = 0
                with open(tmp, "wb") as fh:
                    for chunk in r.iter_content(CHUNK):
                        fh.write(chunk)
                        done += len(chunk)
                        if total:
                            print(f"\r         {done/1e6:8.1f} / {total/1e6:.1f} MB "
                                  f"({100*done/total:5.1f}%)", end="", flush=True)
                        else:
                            print(f"\r         {done/1e6:8.1f} MB", end="", flush=True)
                resp_headers = dict(r.headers)
            print()
            break
        except requests.RequestException as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            print(f"\n         {last_error}")
            if attempt == MAX_ATTEMPTS:
                if os.path.exists(tmp):
                    os.remove(tmp)      # leave no debris in data/raw/
                raise
            time.sleep(2 * attempt)
    else:                                                   # pragma: no cover
        # Unreachable: the only `continue` is guarded by attempt < MAX_ATTEMPTS,
        # so the final iteration either breaks or raises. Kept as a backstop
        # against a future edit that adds a continue and forgets this.
        raise RuntimeError(f"{name}: gave up after {MAX_ATTEMPTS} attempts "
                           f"({last_error})")

    # DEF-005 was a truncated download accepted as complete. The ingest path
    # was taught to check size; this, the automated path, was not. A short read
    # that does not raise would otherwise be hashed, manifested, and skipped
    # forever after, because its hash matches its own record of itself.
    got = os.path.getsize(tmp)
    # `Accept-Encoding: identity` is a REQUEST header and a server may compress
    # anyway. When it does, requests decodes transparently, so `got` is the
    # decompressed size while Content-Length describes the compressed body -
    # and comparing them produces a confident, wrong "truncated download" that
    # blames the server. The evidence is in the response and was never read.
    enc = (resp_headers.get("Content-Encoding") or "identity").lower().strip()
    encoded = enc not in ("", "identity")
    if encoded:
        # The size comparison is meaningless here - requests decoded the body,
        # so `got` is the decompressed length while Content-Length describes
        # the compressed one - but the FILE IS FINE and refusing it was a
        # second defect on top of the first. DEF-041's original bug reported a
        # truncation that had not happened; the first fix made the file
        # unobtainable, which is worse for the three Dartmouth TNIC readmes
        # that prompted it. Skip the count, keep the structure check, and
        # record in the sidecar that the count was not comparable.
        print(f"         Content-Encoding: {enc} - size not comparable, "
              f"verifying by structure only")
    # `if total and ...` exempted exactly the case with nothing to check
    # against: no Content-Length meant no verification, and a truncated body was
    # filed, hashed, and skipped forever after because its hash matched its own
    # record of itself. An unverifiable download is a failed download. DEF-038.
    # DEF-038 said "an unverifiable download is a failed download" and that is
    # still right - but it treated the byte count as the ONLY way to verify,
    # and refused four legitimate US Census files served with chunked transfer
    # encoding and no Content-Length. A rule written for one failure applied to
    # a different one, which is DEF-048 and DEF-052's shape a third time.
    #
    # What DEF-038 was actually protecting against is a TRUNCATED body being
    # filed and hashed. A full archive CRC, or a successful .xls parse, detects
    # truncation directly and is a stronger check than a byte count - the byte
    # count only proves the server and the client agree about length. So: no
    # Content-Length is fine when a STRONG structural check passes, and a
    # failure otherwise. Either way `size_verified` records which happened, so
    # the weaker provenance travels with the file. See DEF-057.
    STRONG = ("archive CRC verified", "xls parsed")
    verified = _verify_shape(tmp, name)
    strong = any(verified.startswith(k) for k in STRONG)
    # `encoded` EXEMPTED THE BODY FROM THE COMPARISON, NOT FROM THE RULE. This
    # read `not total and not encoded and not strong`, so a response with NO
    # Content-Length AND a re-encoded body - chunked transfer plus gzip, which
    # is an ordinary Apache configuration - skipped the refusal entirely. For
    # an extension with no structural check (`.txt`, `.csv`: `_verify_shape`
    # returns "no structural check for this extension") that is a body filed
    # with nothing vouching for it at any level, then hashed and skipped
    # forever after because its hash matches its own record of itself. That is
    # DEF-038's finding, reintroduced by DEF-041's exemption. The `encoded`
    # clause belongs to the byte COMPARISON below and to nothing else.
    #
    # What the byte count does and does not prove, stated because the exemption
    # was written as though it proved more: urllib3 enforces Content-Length on
    # the RAW stream and raises on a short read, so the count is what catches a
    # transfer cut short - in both the plain and the encoded case. It cannot
    # catch a server that serves a complete, well-formed, WRONG file, and
    # neither can a structural check. Only the recorded hash and a second
    # source can. REV-012.
    if not vouched(total, strong):
        os.remove(tmp)
        raise RuntimeError(
            f"{name}: no Content-Length AND no strong structural check "
            f"({verified}). Nothing can vouch for these {got:,} bytes, so they "
            f"are not filed. See DEF-057, REV-012.")
    if not total:
        print(f"         no Content-Length; accepted on structure: {verified}")
    if total and not encoded and got != total:
        os.remove(tmp)
        raise RuntimeError(
            f"{name}: truncated download - {got:,} bytes received, "
            f"Content-Length said {total:,}. Not accepted.")
    os.replace(tmp, path)
    meta = {
        "url": url,
        "content_length": total or None,
        "content_encoding": enc,
        "size_verified": not encoded and bool(total),
        "structural_check": verified,
        "fetched_at": datetime.now().isoformat(timespec="seconds"),
        "bytes": os.path.getsize(path),
        "sha256": _sha256(path),
        "seconds": round(time.time() - t0, 1),
        "http_headers": resp_headers,
    }
    with open(meta_path, "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=2)
    print(f"         {meta['bytes']:,} bytes in {meta['seconds']}s  "
          f"sha256 {meta['sha256'][:16]}...")
    return path


def vouched(total, strong):
    """Is there ANY evidence for these bytes? One line, so it can be tested.

    Two things can vouch for a download: a Content-Length, which urllib3
    enforces on the raw stream and which therefore catches a transfer cut
    short; or a strong structural check - a full archive CRC, a successful
    `.xls` parse - which catches truncation directly and is the stronger of the
    two. Neither can catch a server that serves a complete, well-formed, WRONG
    file; only the recorded hash and a second source can, and that is stated
    here rather than assumed.

    This was inline, and carried `and not encoded` - a clause that belongs to
    the byte COMPARISON, where a re-encoded body makes the two numbers
    incomparable, and not to the rule. With it, a response with no
    Content-Length AND a re-encoded body skipped the refusal entirely: chunked
    transfer plus gzip, which is an ordinary Apache configuration, on an
    extension `_verify_shape` has no check for. DEF-038's finding, reintroduced
    by DEF-041's exemption. REV-012.
    """
    return bool(total) or bool(strong)


def wrds_module():
    """Import `wrds` at the point of USE, not at import time.

    All four WRDS modules opened with `try: import wrds / except ImportError:
    sys.exit(...)` in the module body. `sys.exit` there kills any interpreter
    that so much as IMPORTS the file - a test, a REPL, `pydoc`, any tool that
    imports rather than compiles - which is why not one of those four modules
    has a test: the suite cannot import them on a machine without a WRDS
    subscription, and a fresh clone is exactly such a machine. A module that
    cannot be imported cannot be tested, and this repository's whole argument
    is that the untested controls are the ones that fail.

    The operator loses nothing. Every caller asks for the connection before it
    does anything, so the message arrives at the same moment it used to, with
    the same text. REV-012.
    """
    try:
        import wrds
    except ImportError:
        sys.exit(
            "The 'wrds' package is not installed in this interpreter.\n"
            "    pip install wrds\n"
            "If you have several Pythons, check you are installing into the "
            "same one:\n"
            "    python -c \"import sys; print(sys.executable)\"")
    return wrds


def refuse_overwrite(path, force=False):
    """A FILED EXTRACT IS IMMUTABLE - the WRDS routes too, not only `fetch`.

    DEF-006 adopted the rule and DEF-040 put it into `fetch`;
    `fetch_returns._skip_if_filed` implements it for the returns arms. The
    other five WRDS extracts - `segments.csv.gz`, `universe.csv.gz`,
    `pit_history.csv.gz`, `pit_gics.csv.gz` and `pit_crsp_names.csv.gz` - wrote
    over whatever was on disk and then rewrote `manifest_raw_wrds.csv` to match
    in the same breath, so a replacement left no trace anywhere: same filename,
    new bytes, new hash, new manifest row. The recorded hash is the only thing
    a reader of this repository can check, because `data/` is git-ignored.
    None of those scripts had a `--force`, so there was no way to say "yes,
    replace it" and therefore no way for the code to tell a deliberate
    replacement from an accidental one.

    THE FIRST VERSION OF THIS DOCSTRING SAID "the two remaining", and the fix
    reached two of the three modules that need it: the three `pit_*.csv.gz`
    extracts kept writing unguarded under a comment saying they did not exist,
    and `run_crsp` reads one of them for the share-code filter. A guard wired
    into all but one of the sites it names is this round's own recurring
    shape, found by an audit of the round. REV-012.
    """
    if force or not os.path.exists(path):
        return
    name = os.path.basename(path)
    meta = path + ".meta.json"
    recorded = ""
    if os.path.exists(meta):
        try:
            recorded = json.load(open(meta, encoding="utf-8")).get("sha256", "")
        except (ValueError, OSError):
            recorded = ""
    raise SystemExit(
        f"{name} is already filed"
        + (f" (sha256 {recorded[:16]}...)" if recorded else
           " with no readable sidecar")
        + ". A filed extract is immutable: overwriting it replaces the bytes "
          "AND the manifest row that vouches for them, and `data/` is "
          "git-ignored, so nothing else records what was there. Delete it "
          "deliberately, or pass --force, and say why. See DEF-006, DEF-040, "
          "REV-012.")


def write_wrds_sidecar(path, source, rows, columns, query=None, extra=None):
    """Sidecar for a file this module did not download, in the SAME shape.

    The two WRDS extracts wrote `{fetched_at, rows, columns, source}` and no
    `bytes`, `sha256` or `url` - so `write_manifest` would raise `KeyError:
    'bytes'` if pointed at them, and neither script called it. The result: the
    two LARGEST raw inputs in the study had no hash and no provenance record,
    while README called Phase 0 "acquired, hashed, manifested". Every other
    acquisition route produced a manifest row; the route carrying the most data
    produced none. See DEF-046.

    `url` is a `wrds://` pseudo-URL rather than blank, because the manifest's
    `url` column is what a reader uses to tell one source from another, and a
    blank there reads as a missing field rather than as "not an HTTP fetch".
    """
    meta = {
        "url": f"wrds://{source}",
        "content_length": None,
        "content_encoding": None,
        "size_verified": False,
        "fetched_at": datetime.now().isoformat(timespec="seconds"),
        "bytes": os.path.getsize(path),
        "sha256": _sha256(path),
        "seconds": None,
        "rows": int(rows),
        "n_columns": len(columns),
        # The column list is the vendor's schema for this table. Recording the
        # count and a digest keeps two runs comparable without republishing it
        # - the same rule DEF-023 applied to the probe.
        "columns_sha256": hashlib.sha256(
            "\n".join(map(str, columns)).encode()).hexdigest()[:16],
        "source": source,
        "query": query,
        "acquired": "WRDS extract",
    }
    # `extra` may override `fetched_at`. A sidecar rebuilt from a file already
    # on disk must carry the ORIGINAL acquisition time, not the time of the
    # rebuild - stamping "now" onto a two-day-old extract is a provenance
    # record that quietly lies about when the data was pulled, which is the
    # defect this whole layer exists to prevent.
    meta.update(extra or {})
    with open(path + ".meta.json", "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=2)
    print(f"         {meta['bytes']:,} bytes  sha256 {meta['sha256'][:16]}...")
    return meta


def write_manifest(group):
    """Collect every sidecar in a group into one manifest, for the repo record."""
    import csv

    outdir = os.path.join(config.RAW_DIR, *group.split("/"))
    if not os.path.isdir(outdir):
        print(f"  [warn] nothing fetched for {group} - no manifest written")
        return None

    rows = []
    for fn in sorted(os.listdir(outdir)):
        if not fn.endswith(".meta.json"):
            continue
        m = json.load(open(os.path.join(outdir, fn), encoding="utf-8"))
        rows.append({
            "file": fn[: -len(".meta.json")],
            "bytes": m["bytes"],
            "sha256": m["sha256"],
            "url": m["url"],
            "fetched_at": m["fetched_at"],
            # Without this the committed record shows a URL and a timestamp for
            # files Python never requested. For a repository whose subject is
            # provenance, that is the defect, not the detail.
            "acquired": m.get("acquired", "automated fetch"),
        })
    if not rows:
        print(f"  [warn] {group}: no completed downloads - no manifest written")
        return None

    path = os.path.join(config.RESULTS_DIR, f"manifest_raw_{_safe(group)}.csv")
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["file", "bytes", "sha256", "url",
                                           "fetched_at", "acquired"])
        w.writeheader()
        w.writerows(rows)
    print(f"  wrote {os.path.basename(path)}  ({len(rows)} files)")
    return path
