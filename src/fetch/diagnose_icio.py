"""
Why does the OECD host serve .xlsx to Python and 403 the .zip?

Two header profiles have already failed, so guessing a third is a waste of a
round trip. This script tests every plausible client profile against a 1 KiB
range request and reports which ones the server accepts. It downloads about
8 KiB in total.

SETTLED, kept for the record. The hypothesis tested here: `requests` speaks HTTP/1.1 only. A request
carrying a Chrome User-Agent over HTTP/1.1 is a well-known bot signature, and
many WAFs reject exactly that combination while accepting both an honest
non-browser client and a real browser. The answer was no: HTTP/2 with a full browser header set fails
identically (DEF-002c), so the block is at the TLS/HTTP2 fingerprint layer and
no client configuration reaches it. Had the httpx HTTP/2 profiles passed and the
HTTP/1.1 ones fail, that is the answer and the fix is a one-line client change.

Usage
-----
    python src/fetch/diagnose_icio.py
    python src/fetch/diagnose_icio.py --url <any url>
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402

DEFAULT_URL = ("https://webfs-sti.oecd.org/files/STI-PIE/ICIO/2025/"
               "1995-2000_SML.zip")

BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/139.0.0.0 Safari/537.36")
POLITE_UA = ("economic-linkages-global-equity/0.1 "
             "(academic replication; contact via the repository)")

RANGE = {"Range": "bytes=0-1023"}
BROWSER_SET = {
    "User-Agent": BROWSER_UA,
    "Accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,"
               "image/avif,image/webp,*/*;q=0.8"),
    "Accept-Language": "en-GB,en;q=0.9",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "cross-site",
    "Sec-Fetch-User": "?1",
    "Upgrade-Insecure-Requests": "1",
    "Referer": config.OECD_ICIO_LANDING,
}

results = []


def record(name, status, note="", body=b"", headers=None):
    """Record the response BODY on failure, not just the status code.

    DEF-002c closed with: "a diagnostic that reports only a status code is half
    a diagnostic - the 403 body said what the status code could not, and reading
    it two attempts earlier would have saved both of them." The lesson sat in
    the log and not in this function for two days. It is here now.
    """
    ok = status in (200, 206)
    headers = headers or {}
    server = headers.get("server") or headers.get("Server") or ""
    snippet = ""
    if not ok and body:
        text = body.decode("utf-8", "replace")
        # Collapse whitespace so an HTML block page is one readable line.
        snippet = " ".join(text.split())[:240]
    results.append((name, status, ok, note, server, snippet))
    mark = "PASS" if ok else "fail"
    print(f"  [{mark}] {name:<38} {status}  {note}"
          + (f"  server={server}" if server else ""))
    if snippet:
        print(f"         body: {snippet}")


# --- requests (HTTP/1.1 only) ----------------------------------------------

def try_requests(url):
    import requests
    for name, hdrs in (
        ("requests / default UA",            dict(RANGE)),
        ("requests / polite UA",             {**RANGE, "User-Agent": POLITE_UA}),
        ("requests / browser UA",            {**RANGE, "User-Agent": BROWSER_UA}),
        ("requests / full browser set",      {**RANGE, **BROWSER_SET}),
    ):
        try:
            r = requests.get(url, headers=hdrs, stream=True, timeout=30)
            chunk = r.raw.read(4096)
            record(name, r.status_code, f"{len(chunk)} bytes",
                   body=chunk, headers=dict(r.headers))
            r.close()
        except Exception as exc:                               # noqa: BLE001
            record(name, -1, f"{type(exc).__name__}")


# --- httpx (can speak HTTP/2) ----------------------------------------------

def try_httpx(url):
    try:
        import httpx
    except ImportError:
        print("  [skip] httpx not installed   ->  pip install \"httpx[http2]\"")
        return
    for name, h2, hdrs in (
        ("httpx HTTP/1.1 / browser set",  False, {**RANGE, **BROWSER_SET}),
        ("httpx HTTP/2 / browser set",    True,  {**RANGE, **BROWSER_SET}),
        ("httpx HTTP/2 / polite UA",      True,  {**RANGE, "User-Agent": POLITE_UA}),
    ):
        try:
            with httpx.Client(http2=h2, timeout=30, follow_redirects=True) as c:
                r = c.get(url, headers=hdrs)
                record(name, r.status_code, f"{r.http_version}, {len(r.content)} bytes")
        except Exception as exc:                               # noqa: BLE001
            note = f"{type(exc).__name__}"
            if h2 and "h2" in str(exc).lower():
                note += '  -> pip install "httpx[http2]"'
            record(name, -1, note)


# --- curl.exe (ships with Windows 10+, different TLS stack) ----------------

def try_curl(url):
    for name, extra in (
        ("curl / default",              []),
        ("curl / --http2 browser UA",   ["--http2", "-A", BROWSER_UA,
                                         "-e", config.OECD_ICIO_LANDING]),
    ):
        cmd = ["curl.exe" if os.name == "nt" else "curl",
               "-sS", "-r", "0-1023", "-o", os.devnull,
               "-w", "%{http_code} %{http_version}", *extra, url]
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            parts = (out.stdout or "").strip().split()
            code = int(parts[0]) if parts and parts[0].isdigit() else -1
            record(name, code, f"HTTP/{parts[1]}" if len(parts) > 1 else
                   (out.stderr or "").strip()[:60])
        except FileNotFoundError:
            print(f"  [skip] {name:<38} curl not found")
        except Exception as exc:                               # noqa: BLE001
            record(name, -1, type(exc).__name__)


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--url", default=DEFAULT_URL)
    args = ap.parse_args()

    print(f"target: {args.url}\n")
    try_requests(args.url)
    try_httpx(args.url)
    try_curl(args.url)

    winners = [r[0] for r in results if r[2]]
    print("\n" + "-" * 70)
    if winners:
        print("PASSES:")
        for w in winners:
            print(f"  {w}")
        print("\nWire the first of these into download.py and re-run fetch_icio.py.")
    else:
        print("Nothing passed. The host is not filtering on anything a Python\n"
              "client controls, so download the files from the landing page in a\n"
              "browser instead and drop them into data/raw/icio/<edition>/ :\n"
              f"  {config.OECD_ICIO_LANDING}\n"
              "Then run:  python src/fetch/ingest_icio_manual.py")


if __name__ == "__main__":
    main()
