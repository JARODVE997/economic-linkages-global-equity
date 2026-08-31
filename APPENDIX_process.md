# Process record and defect log

Every defect found in this repository's own code or assumptions, including the
ones that were mine, in the order they were found. The point of publishing it is
that a pipeline nobody ever broke is a pipeline nobody ever checked.

## DEF-001 — manifest path contained a directory separator

**Phase 0, found 2026-08-20 by running it.**

`write_manifest()` built its output filename by interpolating the group name
directly:

```python
path = os.path.join(RESULTS_DIR, f"manifest_raw_{group}.csv")
```

ICIO groups are named `icio/2025` so that each edition gets its own raw
directory. That slash survived into the filename, so the call resolved to
`results/manifest_raw_icio/2025.csv` — a file inside a directory that does not
exist — and raised `FileNotFoundError` after every download had already
completed.

**Fix.** A `_safe()` helper flattens the group for the filename
(`manifest_raw_icio_2025.csv`) while `os.path.join(RAW_DIR, *group.split("/"))`
keeps the nested directory layout. `write_manifest` now also returns early with
a warning when a group produced no completed downloads, rather than writing an
empty file or raising.

**Why it survived review.** It was only reachable with a group name containing a
slash, and the first group written — `tnic` — has none. The TNIC path worked
perfectly and gave false confidence.

---

## DEF-002 — OECD file host 403s the zips for a non-browser client

**Phase 0, found 2026-08-20.** Not our bug, but ours to handle.

Every `.zip` under `webfs-sti.oecd.org/files/STI-PIE/ICIO/` returned
`403 Forbidden` to a `requests` client, while `.xlsx` and `.pdf` from the same
directory returned 200 to the same client on the same run. That asymmetry ruled
out entitlement, geoblocking and a bad URL.

**Diagnosis.** A same-origin `fetch` from a browser on the same machine:

```
GET  1995-2000_SML.zip          -> 200, Content-Length 110,135,258
GET  ... Range: bytes=0-2047    -> 206, Content-Range bytes 0-2047/110135258
```

So the file is public, present, correctly sized, and range-capable. The
discriminator is the request headers — the host filters on User-Agent and
related fields for the large binaries only.

A cross-origin `fetch` from the OECD landing page fails with a CORS error rather
than a 403, which is worth recording because it looks like the same failure and
is not; it says nothing about access.

**Fix.** `download.py` sends browser-equivalent headers by default and, on a
403, retries once with a fuller fingerprint including a `Referer` to the OECD
dataset page. `--polite-ua` restores the descriptive identifier for hosts that do
not filter, and is what to try first elsewhere. Manual browser download into
`data/raw/icio/<edition>/` remains the documented fallback; re-running hashes and
records whatever is found there.

---

## DEF-002b — the header fix did not work; the filter is not the User-Agent

**Phase 0, 2026-08-20.** Follow-up to DEF-002.

Browser-equivalent headers, including a Referer to the OECD dataset page and the
full `Sec-Fetch-*` set, still returned 403 on all 26 zips across all four
editions, while the `.xlsx` and `.pdf` files in the same directories continued to
succeed. So the discriminator is not any header a `requests` client can set.

**Leading hypothesis, now under test.** `requests` speaks HTTP/1.1 only. A
request carrying a Chrome User-Agent over HTTP/1.1 is a well-known bot signature,
and a filter that rejects that combination would reject both the polite
identifier and the browser impersonation while passing a real browser — which is
exactly the pattern observed. TLS fingerprinting would produce the same pattern.

Rather than guess a fourth profile, `src/fetch/diagnose_icio.py` tests nine
client profiles — requests, httpx over HTTP/1.1 and HTTP/2, and `curl.exe` — with
1 KiB range requests, and reports which are accepted. Roughly 8 KiB of traffic
settles it.

**Fallback if none pass.** `src/fetch/ingest_icio_manual.py` ingests files
downloaded from the landing page in a browser, which is the route the OECD
publishes. It validates each zip, hashes it, files it under the right edition and
writes the manifest, so the provenance record is identical to the automated path
and nothing downstream can tell which was used.

---

## DEF-002c — resolved: the origin is behind Cloudflare bot management

**Phase 0, 2026-08-20.** Conclusion of DEF-002 and DEF-002b.

`diagnose_icio.py` ran nine client profiles against a 1 KiB range request. The
table below lists eight; the ninth, `curl --http2` with a browser User-Agent,
is in the module and was dropped when the table was transcribed (noted
REV-011). All
nine returned 403, including HTTP/2:

    requests / default UA                403
    requests / polite UA                 403
    requests / browser UA                403
    requests / full browser set          403
    httpx HTTP/1.1 / browser set         403   HTTP/1.1
    httpx HTTP/2  / browser set          403   HTTP/2
    httpx HTTP/2  / polite UA            403   HTTP/2
    curl / default                       403   HTTP/1.1

That killed the HTTP/1.1 hypothesis from DEF-002b: HTTP/2 with a full browser
header set fails identically. Two further facts settled it. Each 403 carried a
~6 KB HTML body rather than an empty response — a block page, not a permissions
error. And the successful browser responses carry `server: cloudflare`; the same
request from the browser succeeds with `credentials: "omit"` as well as
`"include"`, so it is not a cookie either.

**Cause.** Cloudflare bot management, which fingerprints the TLS and HTTP/2
handshake itself. Nothing a Python client controls at the header or protocol
level changes the fingerprint.

**Resolution — and why it is not "work around it".** Libraries exist that
replicate a browser's TLS fingerprint, and using one would defeat a control the
publisher chose to put in place. The OECD publishes these files for download from
its own page; that page, in a browser, is the supported route and the one taken
here. `download.py` now raises `CloudflareBlocked` on the first such 403 and
stops, rather than retrying 26 files three times each to no purpose, and
`ingest_icio_manual.py` gives the manual download an identical provenance record
— zip validated, SHA-256 recorded, filed by edition, written into the manifest.

**Two details found while fixing it.** Four of the five SML block names are
identical between the 2023 and 2025 editions, so downloading a second edition
makes Chrome write `1995-2000_SML (1).zip`; the ingest script now strips that
suffix and matches on the canonical name, and the instruction is to take one
edition at a time. And a diagnostic that reports only a status code is half a
diagnostic — the 403 body said what the status code could not, and reading it two
attempts earlier would have saved both of them.

---

## DEF-003 — a failed public download aborted the WRDS probe

**Phase 0, found 2026-08-20.**

`run_phase0.ps1` threw on a non-zero exit from either public fetch, so DEF-002
prevented step 3 from running at all. The three steps have no dependency on each
other, and the probe is the one that gates every later phase, so the ordering
made the least important failure the most expensive one.

**Fix.** Public fetch failures now warn, set a flag, and let the run continue;
the final banner reports whether anything failed.

---

## DEF-004 — every row count reported "size unknown"

**Phase 0, found 2026-08-20 on the first successful WRDS run.**

`approx_rows()` read `pg_class.reltuples`, filtered to `relkind = 'r'` — ordinary
tables. On WRDS most of these relations are **views** over the underlying
storage, and a view has no `reltuples`, so the query returned nothing for all
nineteen targets. The probe printed "size unknown" beside every one while the
`wrds` package, one line earlier, was printing accurate counts to stdout from its
own `get_row_count`.

**RESOLVED 2026-08-22.** The probe was re-run against WRDS and every one of the
nineteen targets now reports a row count - `comp.g_secd` 314,267,598,
`comp.secd` 160,988,164, `crsp.dsf` 107,682,104. So the fallback works and the
artefacts were simply stale: a fix applied to code and never re-run, which is
the same shape as the manifests in REV-002. The original entry follows.

**Fix applied in code, previously unverified.** `reltuples` first, falling back to `db.get_row_count()`. Flagged here because the committed evidence contradicts the word 'fixed': all nineteen targets in `results/probe_wrds.json` still read `"approx_rows": null` and `PROBE.md` still prints em-dashes, because the probe has not been re-run against WRDS since the change. Either the fallback also fails on this subscription or the artefact is stale, and until the probe is re-run I do not know which. A log that reports an outcome its own artefacts contradict is worse than one that reports nothing.

**Worth noting.** The failure was silent and plausible — "size unknown" reads
like a legitimate answer rather than a bug, and it took seeing the two numbers
printed next to each other to notice. The same class of mistake as DEF-001: a
wrong answer that looks like a valid one.

---

## DEF-005 — a 512-byte "download", and a scan that could not see it

**Phase 0, 2026-08-22.** Two failures that combined into a misleading message.

A manually downloaded `1995-2000_SML.zip` was reported as saved, but the ingest
script printed "nothing matching an ICIO file name was found in that folder".
Both halves of that were wrong in different ways.

**The file.** It was 512 bytes against an expected 110,135,258 — 0.0005% of the
file. The bytes present were genuine: the local file header parses, and names the
member `1995_SML.csv`. But a zip's central directory lives at the *end*, so a
truncated download is not a zip at all, and `zipfile` reports `BadZipFile` —
"not a valid zip", which reads like a corrupt or wrong file rather than an
incomplete one. The diagnosis that matters is the size.

**The scan.** `ingest_icio_manual.py` looked only in `~/Downloads`. The file was
in the repository root. "Nothing was found in that folder" was literally true and
practically useless: it named neither the folders searched nor the possibility
that the file was elsewhere.

**Fix.** Expected `Content-Length` for every zip in the 2021, 2023 and 2025
editions is now recorded in `icio_urls.json`, read by HEAD from the origin, and
the ingest checks **size before structure** — so an incomplete download reports
`512 bytes, expected 110,135,258 (0.000% - download did not complete)` instead of
blaming the file format. The scan covers the given folder, the repository root
and the raw tree, prints each root it searches, and when it finds nothing says so
with the download URL rather than pointing at one folder.

---

## DEF-006 — the fix for DEF-005 corrupted two files

**Phase 0, 2026-08-22. Mine, and the worst kind: a repair that did damage.**

Widening the ingest scan to walk the whole repository meant it also walked
`data/raw/icio/`, where correctly filed files already live. Combined with a
forced `--edition 2025`, every readme it met was re-filed as a 2025 file. The
2025 `ReadMe_ICIO_small.xlsx` and `ReadMe_ICIO_extended.xlsx` were overwritten
with the 2023 editions' files of the same name, and the 2018 and 2021 readmes
were copied into the 2025 folder. The run printed `[ok  ]` five times.

Caught immediately, by reading the output rather than the exit status: five
`[ok  ]` lines for a folder that should have produced none, and byte counts
(317,132 and 281,536) that belong to the 2023 files.

**Cause.** Two mistakes with one shape. The search was widened without narrowing
what it was allowed to *write*, and `--edition` was implemented as a blanket
override rather than as a tie-breaker for genuinely ambiguous names. Either alone
is harmless; together they turn a scan into a mover.

**Fix.** Anything under `data/raw/icio/<edition>/` is already filed: its edition
is its parent directory, it is skipped during the walk, and no flag can move it.
`--edition` now only chooses between the editions that actually publish a given
file name, and says so when it is ignored or does not apply.

**Repair.** The four misfiled copies are in `_to_delete/defect_006/`. The two
overwritten 2025 readmes must be re-fetched — they are `.xlsx`, which the origin
serves to a Python client, so `fetch_icio.py --edition 2025 --force` restores
them before it stops on the first zip.

**The lesson worth keeping.** A destructive operation should be structurally
impossible in the place where it makes no sense, not merely unlikely. The right
invariant was not "be careful with --edition"; it was "a filed file is
immutable", and that rule is one line and prevents the entire class.

---

## DEF-007 — the identity gate failed a table that was correct

**Phase 1, 2026-08-22.** The first real validation gate, and it fired on nothing.

`icio_structure.py` checks the accounting identity every input-output table
satisfies: a sector's total output equals intermediate use plus final demand. On
the 2025 edition, 1995, it reported **887 of 4,050 rows failing** a 1e-4 relative
tolerance, worst case 1.6e-2, and refused to proceed.

**The gate was wrong, not the parse.** Every cell is published rounded to two,
three or four decimals, and each row sums 4,536 of them, so every row inherits an
absolute error of order 0.01. Against a row of 52,000 that is invisible; against
a row of 9 it is 0.1%. A flat relative tolerance therefore fails precisely the
smallest sectors, and fails them for a reason that has nothing to do with the
parse.

**What settled it.** Bucketing rows into deciles of total output:

    OUT decile   median OUT     median |err|   median rel err
     1              8.96          0.0108        1.12e-03
     5            996.41          0.0113        1.14e-05
    10         52,366.33          0.0268        3.32e-07

The absolute error is **flat across four orders of magnitude of row size** while
the relative error falls exactly like 1/OUT. That is the signature of a
fixed-precision rounding error. A genuine misparse - a dropped column block, a
misaligned label - removes a roughly constant *fraction* of each row, so its
absolute error would rise proportionally with row size. The mean absolute error,
0.1966, also matches the predicted rounding bound for 4,536 cells stored at two
decimals, 0.194, to three digits.

**Fix.** The gate now tests the thing that actually discriminates: the trend in
absolute error across deciles of row size, plus relative error restricted to rows
above median size, plus a ceiling on median absolute error. 2025/1995 passes at
2.48x trend and 1.6e-06 relative on large rows; 2025/2022 at 2.12x and 3.2e-07.

**The lesson.** A tolerance is a hypothesis about the error process. "Within 1e-4
relative" assumed the error scales with the value; the actual error was additive
and size-independent. Picking a threshold without a model of the noise produces a
gate that fires on healthy data - and a gate that cries wolf gets widened until
it catches nothing, which is worse than having none.

**Also fixed here.** The results file was rewritten on every run, so assessing a
single year erased the years already recorded. It now merges. That is DEF-006's
shape a third time: a write with a wider blast radius than the operation
implied.

---

## DEF-008 — the replacement gate cried wolf too, one year later

**Phase 1, 2026-08-22.** DEF-007's fix, failing in the way DEF-007's own closing
paragraph warned about. Logged in full because the repetition is the point.

The gate rebuilt in DEF-007 tested the *trend* in absolute error across deciles
of row size, on the reasoning that publication rounding is size-independent while
a misparse scales with row size. 1995 passed at 2.48x and 2022 at 2.12x. **2010
failed at 6.55x** - while its relative error on large rows was 8.566e-07,
indistinguishable from the two years that passed (1.612e-06 and 3.197e-07), and
its median absolute error was identical to theirs.

**The premise was wrong.** Absolute rounding error is *not* size-independent
here, because the published precision tracks magnitude: large cells are stored at
two decimals, small ones at four. So the top decile carries genuinely more
absolute rounding error than the bottom, on a perfect parse, and the ratio of two
decile medians is a noisy statistic sitting on top of that. 2010 has a fatter
upper tail than 1995 or 2022 and tripped a threshold that was never measuring
what it claimed to.

**The correct discriminator is the sign, not the size.** A misparse - a dropped
column block, a misaligned label - removes a systematic *fraction* of every row,
so `(rowsum - OUT) / OUT` acquires a consistent sign and a magnitude equal to the
fraction lost. Rounding is symmetric noise about zero and cancels in the median.
So the gate now enforces:

    |median((rowsum - OUT) / OUT)| < 1e-5   on rows above median size

and the observed values are -1.333e-06 (1995), -6.166e-07 (2010), -2.550e-07
(2022) - three orders inside the limit, consistently signed, and shrinking as
nominal magnitudes grow, which is what rounding relative to larger numbers should
do. The decile trend is still computed and printed, as a diagnostic. It is no
longer allowed to fail a run.

**The lesson, sharpened from DEF-007.** It is not enough for a threshold to have
a model of the noise behind it - the model has to be *right*, and the way to find
out is to run the gate across the range before trusting it. Two years agreed with
my model and the third did not; had I checked only 1995 and 2022, a gate built on
a false premise would have shipped, and the first year it rejected would have
been read as a data problem rather than a gate problem. Validate the validator on
more than one point.
- `check_repo.py` and the per-table script-hash control promised in
  `PROPOSAL.md` do not exist. The manifests hash the data, not the script.
- `diagnose_icio.py` still records only status codes, discarding the
  response body that DEF-002c's own closing lesson says to read.
- ~~`results/icio_structure_2025.json` covers 3 of 28 reference years.~~ **CLOSED by OBS-004**: all 28 years (1995-2022) are parsed and pass. This bullet stayed in the live open-items list for weeks after the sweep that closed it, and the README repeated it - REV-005.
- The 2018, 2021 and 2023 editions are unparsed; `FINAL_DEMAND` is a
  hard-coded 2025 vocabulary and `split_label` will now raise on any
  edition that differs, which is the intended behaviour but means those
  editions need work before the vintage layer can use them.

---

## DEF-009 — the identity gate could not see the split it existed to validate

**Phase 1, 2026-08-22. Found by an independent review, not by me.**

The row identity sums the intermediate block and the final-demand block. Those
two blocks together are *every column*. So the statistic is **invariant to where
the boundary between them falls**: misclassify all 486 final-demand columns as
intermediate and the row identity still passes at 1e-6 — while the coefficient
matrix, which is defined by precisely that boundary, is nonsense.

Every one of the gate's three previous versions had this hole. DEF-007 and
DEF-008 were both arguments about the *tolerance*, conducted at length, on a
statistic that could not detect the failure that matters. Being rigorous about
the wrong quantity is not rigour.

**Two further holes in the same function.** `square` and
`row_labels_match_col_labels` were computed, recorded to JSON, and never
enforced — the run printed "the parse is correct" without consulting them. And
`split_label` returned `(None, None)` for anything unparseable, which fell
through into the intermediate block, put `None` into the country and industry
lists, and inflated the matrix silently. `FINAL_DEMAND` is a hard-coded 2025
vocabulary and the 2018, 2021 and 2023 editions are next to be parsed.

**Fix.** A **column identity** — an intermediate column's total equals inputs
plus taxes plus value added — which holds only for columns that are genuinely
sector output and therefore fails immediately on a misfiled final-demand column.
It is computed in the same streaming pass. On 2025/1995 it gives a signed bias of
−1.180e-06 against the row identity's −1.333e-06, and a decile trend of 0.82x
against 2.48x: a different statistic, not the same test twice. Alongside it:
structural checks promoted to hard failures, block sizes asserted against
countries × industries, `split_label` raising instead of guessing, a ragged-row
check, non-positive references counted rather than silently dropped, and a
non-zero exit status so the gate can actually gate.

**And the test that keeps it closed.** `tests/test_icio_structure.py` builds a
synthetic table whose final-demand columns are relabelled to parse as
intermediate, then asserts both that the gate rejects it *and* that the row
identity still passes — so if someone later "simplifies" the column identity
away, the test fails with a message saying which defect is reopening.

**The lesson.** `tests/` had been empty since the repository was created while
`PROPOSAL.md` named three test files. Had any test existed, the natural first one
to write — feed the parser a table with a known-wrong split — would have found
this on day one. An empty `tests/` directory is not a neutral absence; it is the
reason a review caught this instead of me.

---

## OBS-001 — both security daily files contain impossible dates

**Phase 0, 2026-08-20.** An observation about the vendor data, not a defect.

    comp.g_secd   datadate  1913-07-24  ..  2028-12-01
    comp.secd     datadate  1983-12-30  ..  2027-11-12

The maxima are years in the future. Whatever the cause — placeholder rows, index
or synthetic securities, a vendor coding error — the consequence is the same: a
study window bounded by `max(datadate)` silently acquires observations that do
not exist. The 1913 minimum on the global file deserves the same scepticism.

The probe now flags any maximum later than today. The study window is fixed
explicitly in `config.py` and no extract may be bounded by the data's own
extremes.

---

## OBS-002 — the SML tables carry 81 entries, not the 85 in the annex

**Phase 1, 2026-08-22.** Not a defect; a fact worth pinning before it becomes one.

The 2025 methodology annex states 85 entries. The **small** files parse to **81**:
80 economies plus ROW, with the China and Mexico sub-splits collapsed - CN1, CN2,
MX1 and MX2 do not appear. The 85 belongs to the extended version. All four
economies new to the 2025 edition (AGO, ARE, COD, STP) are present.

Verified identically at both ends of the sample, 1995 and 2022: intermediate
block 4050 x 4050 (81 x 50), 486 final demand columns (81 x 6: HFCE, NPISH, GGFC,
GFCF, INVNT, DPABR), one OUT column, and rows closing with TLS, VA, OUT.

If the study ever needs China or Mexico split, that requires the EXT files and a
different set of downloads. `icio_urls.json` now records `entries_small` and
`entries_extended` separately so the ambiguity cannot be inherited.

---

## REV-001 — what the independent review found

**2026-08-22.** A full read of the repository by a reviewer with no part in
writing it, held to the house rules above. Recording it because the findings are
more useful than a summary, and because two of them were things I had asserted
were already fixed.

**Acted on immediately (irreversible if committed):**

- The WRDS **username was written into `results/PROBE.md` and
  `results/probe_wrds.json`**, both of which `.gitignore` explicitly commits. The
  runner's credential guard checks *filenames*, not contents, so it reported
  "no credential file is exposed" while the username sat in a committed
  artefact. Both files now carry a truncated SHA-256 instead.
- **`_to_delete/` was not git-ignored** and held OECD `.xlsx` files — vendor
  bytes, in a repository whose `.gitignore` opens "No vendor bytes. Ever.", and
  whose open items record that the OECD redistribution licence has not yet been
  read. `_to_delete/`, `*.xlsx`, `*.xls`, `*.pdf` and `*.part` are now ignored.
- **603 MB of ICIO zips were duplicated in the repository root**, byte-identical
  to the copies under `data/raw/`. Parked for deletion.

**Also fixed:** the destination side of DEF-006's "a filed file is immutable"
invariant was never enforced, so `--edition 2025` could still overwrite a filed
readme with a different edition's file of the same name — DEF-006 verbatim, and
reachable. `download.py` never compared the received byte count to
`Content-Length`, so DEF-005's truncation could recur on the automated path.
`assess_identity` raised `KeyError` on its own too-few-rows branch, making the
worst input produce the least informative output. The committed manifests
recorded a URL and timestamp for files Python never requested, omitting the
`acquired` field that distinguishes them. `setup_pgpass.ps1` turned one backslash
into four (PowerShell `-replace` parses the pattern as regex but takes the
replacement literally), rewrote the user's shared `pgpass.conf` as ASCII with no
backup, and applied the restrictive ACL *after* writing the plaintext. `config.py`
still carried the superseded "85 entries / 45 activities" that OBS-002 refuted.

**Deliberately not fixed yet**, and listed under Open: `check_repo.py` and the
script-hash control that `PROPOSAL.md` promises; `diagnose_icio.py` still
discarding the 403 body that DEF-002c's own lesson says to read; the README
carrying no exhibit, which is a phase-2 deliverable.

**The pattern across all of it.** Nine of the findings were the same shape: a
claim in prose that the code did not implement. Hashes of scripts that were
hashes of data; a guard that checked names not contents; an invariant enforced on
one side of a copy; three test files that did not exist. For a repository whose
whole argument is that its claims can be checked, that is the failure mode to
watch, and it is not caught by testing the code against itself — only by someone
reading the documents against the code.

---

## Open

**Superseded.** The list below is the August 2026 snapshot and is left in place
as the record of what was open then. Two of its items had already been closed
when REV-005 found them still listed.

This pointer used to send a reader to "Open, as of REV-006", described as being
"at the end of this file". That list is neither at the end nor current — it is
about a third of the way in and at least four of its items have since been
closed. **The current statement of what is open is the phase table and the
open-questions section of README.md**, which are the only such lists anything
in this repository checks. See DEF-093.

>
> - ICIO edition release dates are recorded in `src/fetch/icio_urls.json` but only
>   the 2025 one is confirmed. The 2018, 2021 and 2023 dates are assumed from the
>   edition year and drive `as_of()` resolution, so they must be verified against
>   OECD announcements before any point-in-time claim is quoted.
> - The OECD ICIO pages carry no explicit redistribution licence, only a copyright
>   notice and a mandated citation. `ReadMe_ICIO_small.xlsx` has not yet been read
>   on this point. No derived ICIO table may be committed until it has been.
> - TNIC-3 coverage is stated as 1989-2023 on the landing page and as "1996 to
>   present" in the file's own readme. Resolve from `min(year)` in the data.
>
> ---
>

## DEF-010 — a confidently labelled zero

**Phase 1, 2026-08-22.** Caught within a minute of writing it, which is the only
reason it is a small entry.

`build_edges.py`'s first diagnostic printed "same country AND industry: 0.0%"
for both directions. That number is 0 by construction and can never be anything
else: each (country, industry) pair is a single cell, so "same country and same
industry" is exactly the self-edge, which the script zeroes two lines earlier. A
reader would have taken it as a finding - that within-industry domestic linkage
is negligible - when it is an identity restated.

Replaced with the split that carries information: of the cross-border weight,
how much stays within the industry. Upstream that is 8.6 of 36.5 points; the
remaining 27.9 crosses both a border and an industry, which is the weight
neither country nor sector affiliation can reach.

**Same family as OBS-001 and the `n_currencies` label in `PROBE.md`:** a wrong or
vacuous number under a confident label is more dangerous than a missing one,
because nothing downstream questions it.

---

## OBS-003 — the OECD R objects are not the Leontief inverse

**Phase 1, 2026-08-22.** An assumption checked before it cost 600 MB.

The plan was to download `ICIO2025econVB.zip` on the belief that OECD ships the
Leontief inverse and that inverting 4050 x 4050 locally was worth avoiding. The
2025 extended readme says otherwise. Its list of what the R objects contain is:

    Intermediate use, Final demand, HFCE, NPISH, GGFC, GFCF, INVNT, DPABR,
    Value added, Output

Every item is a raw component of the published table. No coefficients, no total
requirements, no inverse. `econA`, `econB`, `econVB`, `econZ` and `econOTHER`
are the same data reorganised for R, split across files for size — not derived
matrices. Downloading them would have produced what is already on disk, through
the Cloudflare manual route, twice.

The inversion it was meant to avoid takes **2.3 seconds**.

**Confirmed while reading it:** the readme's Structure sheet lists the extended
version's columns as "country 1 … country 81, MX1, MX2, CN1, CN2" — 85 entries
against the small version's 81. That is OBS-002 confirmed from the vendor's own
documentation rather than only by parsing.

---

## DEF-011 — a threshold below the data's own noise floor, for the third time

**Phase 1, 2026-08-22.**

`total_requirements.py` validates the inverse against an identity it was not
fitted to: total requirements applied to final demand must reproduce total
output, `L @ f == x`. The first version gated on `median relative error < 1e-6`.
It failed at **2.649e-06** with a signed median of −8.656e-07.

Those numbers are excellent. The table's cells are published rounded, and the
structural gate had already established that the resulting relative error on
large rows sits around 1e-6. A 1e-6 threshold is therefore *below the noise
floor of the input data* — it cannot be satisfied by a correct answer.

This is DEF-007's mistake a third time, in a new file, three weeks of lessons
later. DEF-008 closed with "validate the validator at more than one point";
DEF-007 closed with "a tolerance is a hypothesis about the error process". Both
were written by me, and I then wrote a fresh threshold from scratch anyway.

**Fix, and the structural one rather than the local one.** The check now calls
`assess()` from `icio_structure.py` — the same tested assessor, with the same
signed-bias discriminator and the same limits. There is now one validator in the
repository instead of one per call site. It passes at signed bias +4.133e-07 and
median relative error on large cells 8.765e-07.

**The lesson.** Writing a threshold inline is the smell. Every time a number
like `1e-6` is typed next to a comparison, it is a new, untested hypothesis about
an error process someone already characterised elsewhere. The defence is not to
be more careful; it is to have one assessor and no local thresholds to get wrong.

**Also corrected here:** the script printed the maximum column sum of A with the
comment "must be < 1 for the series to converge". That is false — a column sum
below 1 is sufficient for convergence, never necessary, and convergence is
governed by the spectral radius. Two of 4050 columns exceed 1, which means
negative value added in those sectors, which is unusual but real and no obstacle
to inversion. The claim would have sent someone chasing a non-problem. Same
family as DEF-010: a confident label on a number that does not mean what it says.

---

## DEF-012 — the haven override preferred the wrong country, and only counting found it

**Phase 2, 2026-08-22.**

`cell_map.py` discards country of incorporation for firms registered in havens -
Cayman, Bermuda, BVI, Jersey - because those are not ICIO economies and mapping
on registration would dump a large slice of the emerging-market universe into
Rest of World. That much was right, and on the current extract it is worth
**4,535 firms rescued from ROW**: without the override all 5,309
haven-registered firms plus the genuine non-ICIO economies would sit in ROW,
**6.3%** of the 114,450-firm common-equity universe; with it, ROW holds 2,633,
**2.3%**. The rescue rate is 4,535/5,309 = **85.4%**.
(REV-005 first wrote 5,167 / 6.1% / 87.5%. 5,167 was the haven pool BEFORE
DEF-032 added Liberia, Mauritius and five other registries **in the same
review** - a corrected number computed against a population the correction
itself had just changed. DEF-044.)
(This paragraph read "worth 5,800 firms: ROW falls from 6.8% to 1.8%". Neither
end was right and neither was traceable to an artefact - REV-005.)

**What was wrong was the fallback order.** The rule tried the EXCHANGE country
first and headquarters second. Measured against the real Compustat universe:

    haven-incorporated firms                        5,167
    headquarters and exchange country DISAGREE      1,953   (37.8%)

    most common disagreements (headquarters -> exchange)
      CHN -> HKG    826        HKG -> USA    130
      CHN -> USA    201        SGP -> USA     87

Preferring the exchange placed **1,027 mainland-Chinese operating companies** in
Hong Kong's or the United States' ICIO cell (826 CHN->HKG plus 201 CHN->USA).
*Corrected 2026-08-22: this originally read 1,142, which is the total CHN swing
across ALL exchange countries, not the HKG-plus-USA figure the sentence claims.
The 1,142 is right in the effect table below; welding it into this sentence was
not.* For a study whose entire subject is
economic linkage between countries, attributing Chinese production-network
exposure to the American cell is not a tie-break gone slightly wrong; it is the
answer gone wrong, in the direction that most flatters the result, since the US
and Hong Kong cells are the best-connected in the network.

**Effect of the correction** on the mapped universe:

    CHN   5,966 -> 7,108   (+1,142, now the second largest cell country)
    HKG   2,827 -> 2,103   (-724)
    USA  34,717 -> 34,142  (-575)
    countries with at least one listed firm   71 -> 74

Coverage is identical either way at **97.7%** (`share_modelled` in `universe_audit_equity.json`; this entry said 98.2%). **A coverage statistic would never
have caught this** - the same firms are mapped, to different countries. Only
looking at the composition did.

**The lesson.** The rule was written as "use the exchange or headquarters
country", a phrasing that reads like a tie-break between near-equivalents and
hides that they disagree for more than a third of the affected firms. Whenever a
fallback chain has more than one plausible order, the order is a research
decision and belongs in the log with its measured consequence - not buried in a
`for` loop. The tests now assert the order explicitly rather than merely that an
override happened.

---

## REV-002 — closing the open items, and what the new checker found on its first run

**2026-08-22.** The items REV-001 listed as deliberately deferred, now done.

**`src/check_repo.py` exists.** It was named in `PROPOSAL.md` as the Phase 6 gate
and did not exist, which was the loudest of the nine "a claim in prose the code
does not implement" findings. It now turns each of those claims into an
assertion: no credential content in any committable file, no vendor-shaped or
oversized file outside `data/`, every raw manifest agreeing with its sidecars and
carrying an `acquired` column, every script hashed, and the test suite passing.
Non-zero exit on any failure.

**It found two real problems on its first run**, which is the argument for having
written it:

- `src/fetch/fetch_universe.py` carried the WRDS username in a usage example in
  its docstring. I had written that file myself, hours after fixing the same
  class of leak in `results/`, and did not notice.
- All five raw manifests predated the `acquired` column added for REV-001, so the
  committed provenance record still showed a URL and timestamp for five files
  Python never requested. The column existed in the writer and not in the
  artefacts - a fix applied to code but never re-run.

It also produced two false positives, both fixed: it flagged `wrds_user.txt`,
which exists to hold the username and is git-ignored, and itself, which contains
the patterns it searches for. An alarm that always fires is an alarm nobody
reads.

**The script-hash control is now real.** The raw manifests hash the DATA; the
claim in `PROPOSAL.md` and `.gitignore` was that a committed table carries the
hash of the SCRIPT that produced it, and it did not. `check_repo.py` writes
`results/manifest_scripts.csv` with the SHA-256 of every Python file under
`src/` and `tests/` - 15 at the time, 22 today, and the count is now derived
rather than written down. Note what this entry claimed and the code did not do:
the check REGENERATED the manifest and never compared it, so its only possible
failure was an empty `src/`. It compares now - DEF-024. And the
documents now describe the two controls separately instead of conflating them.

**`diagnose_icio.py` reads the response body.** DEF-002c closed with "a
diagnostic that reports only a status code is half a diagnostic", and then the
diagnostic went unchanged for two days. It now records the first 4 KB of any
failing response and the `Server` header - the two things that identified
Cloudflare - so the next investigation of this kind starts where the last one
finished.

**Also corrected:** `probe_wrds.py` claimed every query was bounded when three
are genuine aggregates; its `n_currencies` probe was a table row count under a
currency label (DEF-010's family, published in `PROBE.md`); and its extract
projection scaled a 2015 row count across 32 years without saying that the
early-1990s global universe is a fraction of 2015's, so the figure is an upper
bound and now says so. `PROPOSAL.md` still carried "45 activities" where the
verified figure is 50, and described a repository layout in the present tense of
which half did not exist.

---

## OBS-004 — all 28 ICIO years pass, and 2009 vindicates DEF-008

**Phase 1, 2026-08-22.** The full 1995-2022 sweep of the 2025 edition.

**Every year passes both identities.** Dimensions are identical throughout:
81 countries, 50 industries, 4050 x 4050, structural checks clean. The signed
bias on large entries never exceeds 1.4e-06 against a 1e-05 limit, and it
**shrinks monotonically in trend across the sample** - row identity -1.333e-06 in
1995 to -2.550e-07 in 2022, with a minimum of -8.847e-08 in 2019. That is what
rounding relative to growing nominal magnitudes should do, and it is a stronger
statement than any single year could make.

**The decile trend, had it stayed a gate, would have failed 10 of 28 years.**

    year  row trend        year  row trend
    1998    4.02           2010    6.55
    2003    5.41           2012    5.70
    2004    5.50           2013    4.64
    2005    5.39           2014    4.33
    2006    4.97           2009    9.23   <- worst
    (limit was 4.0)

A 36% false-failure rate on a correct parse. DEF-008 demoted that statistic to
advisory after it failed exactly one year, 2010, on the argument that published
precision tracks magnitude and the ratio is therefore noisy. Twenty-five more
years say the argument was right and understated: 2009, the crisis year with the
largest magnitude swings in the sample, trends at 9.23x while its signed bias is
-1.863e-07 - one of the *cleanest* years in the whole run.

**The column identity behaves completely differently, which is the point.** Its
decile trend sits between 0.40x and 0.82x in every one of the 28 years and never
once exceeds 1. If it were merely restating the row identity it would track it;
it does not track it at all. The two statistics are independent, and DEF-009's
argument for adding the column test is confirmed by 28 observations rather than
asserted from one.

**What this cost:** one command and a few minutes. What it bought: the difference
between "the gate passes on the three years I checked" and "the gate passes on
the entire published sample, and here is the statistic that would have lied".
DEF-008 closed with "validate the validator at more than one point". Three points
were not enough either.

---

## REV-003 — the credential leak came back, and the checker caught it in a minute

**2026-08-22.** The best thing that has happened to this repository today.

REV-001 found the WRDS username written into `results/PROBE.md` and
`results/probe_wrds.json`, both committed. I scrubbed both files. I did not
change `probe_wrds.py`, which is what writes them. So when the probe was re-run
an hour later to settle DEF-004, the username went straight back into both
artefacts.

`check_repo.py`, written that same afternoon, failed on its next invocation and
named both files.

**Two lessons, and the second is the one worth keeping.**

The first is the obvious one, and it is now the third instance: *fixing an
artefact is not fixing the bug*. REV-002 caught the same shape in the manifests -
the `acquired` column added to the writer and never re-run against the files.
DEF-004 was the same again - the fallback added to the code, the stale artefact
left in place, and the log claiming success. Three times in one day, in three
different files.

The second: **this is exactly what the checker is for, and it worked in under a
minute on a regression I introduced myself while cleaning up.** A control is not
proved by the problems it finds at the moment you write it - those you already
knew about. It is proved the first time it stops you re-committing something you
believed was fixed. `probe_wrds.py` now writes a truncated SHA-256 of the
username and never the username itself, so the artefact cannot be recontaminated
by re-running the tool that produces it.

---

## DEF-013 — the right table name in the wrong library, and it looked fine

**Phase 2, 2026-08-22.**

`fetch_segments.py` defaulted to `--library comp` because the phase-0 probe had
found `wrds_segmerged` there. The extract succeeded, reported 458,969 rows and
222,188 GEOSEG rows. The GEOSEG figure matched the probe exactly; the total did
not - `PROBE.md` records 458,734 for the same table, and this entry originally
said both "matched exactly" while quoting two different totals 25 lines apart.
The 235-row gap is the table growing between the probe and the extract, which is
unremarkable and should have been said rather than smoothed over. REV-005.
Nothing errored.

**It covers 2018-06-30 to 2026-06-30, for 8,104 firms.** Compustat segment
history begins in 1976 under SFAS 14 and covers over 23,000 North American
companies. So the file is roughly eight years of a fifty-year record, and about a
third of the firms - and it was about to become exhibit 1, an argument about
disclosure practice over time, built on a window that starts twenty years after
the regime change (SFAS 131, FY1998) the exhibit was supposed to straddle.

**Three signals were present and I read none of them as a warning:**

  * `datadate` starting in 2018, which I printed and skimmed past
  * 8,104 firms against a universe of 58,000 North American companies
  * twelve requested columns absent, including every company identifier -
    `conm`, `sic`, `naics`, `loc`, `fic`, `costat`

**Correction, after the survey: the third signal was not a signal.** All three
copies of `wrds_segmerged` carry the same 92 columns, so those twelve are simply
not in this table under those names - my WANTED list borrowed them from the
company file. Attributing the absence to a "leaner, differently-purposed table"
was a plausible story fitted to a conclusion I had already reached. The two real
signals were the date range and the firm count, and they were enough.

The probe had reported the same 458,734-row figure in phase 0, so the extract
agreeing with the probe felt like confirmation. It was not: both were looking at
the same wrong table.

**The survey settled it:**

    library                        rows    firms   datadate range
    comp                        458,969    8,104   2018-06-30 to 2026-06-30
    compseg                   2,855,759   30,068   1976-06-30 to 2026-06-30
    comp_segments_hist_daily  2,855,759   30,068   1976-06-30 to 2026-06-30

6.2x the rows, 3.7x the firms, fifty years instead of eight. `compseg` and
`comp_segments_hist_daily` are identical.

**Fix.** The default library is now `compseg`, changed in the script rather than
in the command I type - the [[fix-the-source-not-the-artefact]] rule, which I had
written down four hours earlier. And the lesson is now a **coverage check that
exits 1**: if the history starts after 1990 or the firm count is under 20,000,
the extract refuses and points at `--survey`. A prose lesson would not have
stopped the next occurrence.

`--survey` reports, for every library holding `wrds_segmerged`, the row
count, firm count, datadate range and column count side by side, so the library
is chosen from measurements rather than defaulted into by whichever copy a
regex matched first. The default library is no longer a silent choice.

**The lesson.** A row count that matches expectation is not validation when the
expectation came from the same source. The checks that would have caught this in
one line - does the date range cover the period the study needs, does the firm
count resemble the universe - are cheap, obvious, and were skipped because the
extract "worked". Coverage of the RIGHT SPAN is a different question from
coverage of the rows returned, exactly as DEF-012 was a different question from
the 97.7% that looked identical either way.

---

## DEF-014 — RETRACTION: the Cayman claim was false on the correct data

**Phase 2, 2026-08-22.** A headline I stated four times, wrong, and downstream of
DEF-013.

The claim, repeated across several working sessions and written into the project
notes: *"Cayman Islands appears in more Compustat geographic-segment rows than
Japan or Germany."* It was used as corroboration for the incorporation-haven rule
in `cell_map.py` and was to be the opening exhibit.

**On the full 1976-2026 record it is false.**

    Japan            7,465
    Germany          6,603
    Cayman Islands   3,782      rank 22, not above either

The figure came from the phase-0 probe, which read `comp.wrds_segmerged` -
2018-2026 only, 8,104 firms (DEF-013). In that window recent Chinese
Cayman-registered listings dominate and Cayman does outrank both. On the fifty
year record it does not.

**The true finding is a trend, and it is stronger than the claim it replaces.**

    era             Cayman rows   rank    Japan   Germany
    pre-SFAS 131              0      -       47        47
    1998-2009               346     58    3,535     2,892
    2010-2026             3,436     12    3,883     3,664

**This sentence said "level with Japan"; it is not.** Cayman 3,436 against Japan
3,883 is 11.5% below, and the correction belongs here, where the claim is, and
not only 800 lines later where REV-005 lists it. DEF-044.

*(The table is as measured when this entry was written. `label_landscape.py`
later matched labels case-insensitively and the committed artefact was never
re-run against it, so the numbers on disk stayed at this vintage for two
rounds; REV-012 found that and re-ran it. The current values are 3,440 / 3,884
/ 3,664, and the gap is 11.4% rather than 11.5%. Every claim in this entry —
the retraction, the trend, and the rank — holds identically on both.)*

Absent, then 58th, then **12th - between Germany and Asia, though still below
Japan**. An incorporation domicile climbing into the top dozen geographies that
listed firms report revenue from is a better exhibit than a static comparison,
because it shows the practice growing rather than merely existing.

**Why it survived four repetitions.** It was quoted from a probe, and a probe
output feels like a measurement. It was never re-derived from the study's own
extract because there was no extract yet - the number was doing load-bearing work
in an argument months before the data it described had been pulled. The rule that
follows: **a figure quoted from exploratory output is a hypothesis until the
pipeline reproduces it, and it should be written down as one.**

The incorporation-haven rule in `cell_map.py` is unaffected in substance - it was
justified by 5,167 haven-registered firms measured directly in the universe
extract (DEF-012), not by this label count. But the label count was cited
alongside it as support, and it should not have been.

---

## OBS-005 — geographic segments carry no region names before FY1998

**Phase 2, 2026-08-22.** Found by looking, and it reshapes exhibit 1.

**96.8% of 1976-1997 geographic segment rows have a blank `snms`.** From 1998 the
blank share is 0.1%, and after 2010 it is 0.0%. The pre-1998 rows are not empty -
they carry the domestic/non-domestic flag in `geotp` - but they do not say WHICH
foreign geography.

So SFAS 131, effective FY1998, is not merely a change in granularity in this
dataset. It is the difference between no country names and country names. Any
exhibit about which countries a firm earns in **can only begin in 1998**, and the
file's advertised 1976-2026 span is misleading about that. The restatement filter
(`datadate == srcdate`) independently removes 47.7% of rows.

**The other half of the exhibit: a quarter of "geographic" disclosure is not
geographic.**

    RETRACTED - every figure in this block was overturned by DEF-016 s4 and s5.
    The correct 2010-2026 composition is country-like 59.2%, multi-country region
    18.2%, not a place 12.8%, unmapped 7.6%, incorporation domicile 2.2%; the top
    25 labels cover 70.5% and the top 100 cover 88.7%. The original numbers are
    left below, struck, because a retraction that is only visible 150 lines later
    in a different entry is not a retraction - REV-005.

    2010-2026     country-like            74.8%   RETRACTED -> 59.2%
                  multi-country region    14.6%   Europe, EMEA, Asia Pacific
                  unresolvable            10.6%   Other, International, Foreign
    1998-2009     country-like            65.7%

And the crosswalk is a long tail: **4,194 distinct labels** (this entry said 4,195; the extra one is the blank pseudo-label, corrected for elsewhere in the same paragraph but not here), 1,147 of which appear
exactly once; the top 25 cover 82.6% and the top 100 cover 93.4% **RETRACTED -> 70.5% and 88.7%; both figures counted the blank pseudo-label, which is 42.3% of rows and entirely pre-1998**. A hand-built
crosswalk of about a hundred labels reaches most of the data, and the residual has
to be reported rather than absorbed.

---

## DEF-015 — the cell map validated against segment data, and one branch failed

**Phase 2, 2026-08-22.** The first test in this project where an earlier decision
was checked against data that had no part in making it.

DEF-012 chose headquarters over exchange for haven-incorporated firms on an
argument from plausibility plus a disagreement count. Segment disclosures say
where the revenue actually is, so they can settle it. Two precautions: the test
uses only rows naming a specific economy, and **all "Domestic" rows are excluded**
because Compustat resolves that label using `loc`, the same headquarters field
the cell map uses - counting them would test the mapping against itself.

**Test A - does the assigned country receive revenue?**

    basis                            firms   median share   assigned = largest
    incorporation                   13,427         100.0%                87.0%
    haven_override_headquarters        542          97.6%                67.2%

    CORRECTED TWICE, which is the point. As published this row read
    535 / 97.7% / 67.7% - the n from `nondom_ncty1` welded to percentages from
    neither cut. REV-005 "fixed" it to 535 / 98.2% / 67.7%, which matched no
    artefact either and welded the same two cuts a second time. The figures
    above are `all_ncty1` throughout, read from `cell_map_validation.json` on
    2026-08-22; the corresponding `nondom_ncty1` row is 535 / 97.3% / 63.9%.
    Both cuts are legitimate; mixing them is not, and it took three attempts to
    stop. DEF-044.
    haven_override_exchange             87           0.0%                26.4%

**Test B - head-to-head, 466 haven firms whose headquarters and exchange
countries disagree:**

    headquarters (chosen)     median revenue share 100.0%    largest for 69.5%
    exchange (rejected)       median revenue share   0.0%    largest for  8.2%

DEF-012 is confirmed and then some. The exchange country receives **zero** named
revenue for the median firm. This was not a close call dressed up as one.

**But Test A found something DEF-012 did not.** The exchange *fallback* - used
when a haven firm has no usable headquarters country - is not merely worse, it is
actively wrong: median 0.0% revenue share, largest market for one firm in four.
It was carried over unexamined because DEF-012 was about the ORDER of the two
candidates and never asked whether the second should be there at all.

**Fix.** The exchange fallback is removed for havens. Such firms now return
`ROW / haven_unresolved`. Assigning a country the firm's own disclosures
contradict is worse than admitting it is unknown, because ROW is honest and can
be excluded from the study; a confidently wrong country cannot.

**The lesson.** Fixing the order of a two-branch rule invites you to accept both
branches. The question "is this fallback right?" is not asked by the question
"which of these two comes first?", and DEF-012 asked only the second. Validate
each branch of a decision, not just the ranking between them.

---

## DEF-016 / REV-004 — the segment validation reviewed: two headlines were artefacts


> **The percentages in this entry are AS PUBLISHED in August 2026 and have
> NOT been re-fitted.** `cell_map_validation.json` was regenerated during
> REV-005 - DEF-031 moved 456 firms out of the `incorporation` group into a
> new `incorporation_hq_elsewhere` basis - so the current artefact differs
> by 0.3 to 3.3 points throughout (haven firms 466 -> 471, incorporation
> largest-share 86.7% -> 87.0%, haven override 67.7% -> 67.2%, neither
> largest 36.9% -> 37.2%). Read this entry as the record of what was found
> when it was found, and the JSON for current values. DEF-044.

**Phase 2, 2026-08-22.** An independent review of the segment work. It
reproduced every published figure exactly, then showed that two of them do not
mean what I said they meant. Both are corrected here; the underlying decisions
survive, the numbers do not.

### 1. "Median share 100%" was an artefact of one-country firms

**67.9% of tested firms name exactly ONE country.** For those, the share of
revenue in that country is 100% by construction and "assigned = largest"
collapses to "does the assignment equal the only name given". The headline is now
reported on firms naming at least two countries, where the firm actually had a
choice.

    Test B, headquarters vs exchange for haven firms
                              hq median / largest      exchange
    all 466 firms (published)     100.0% / 69.5%     0.0% /  8.2%
    naming >= 2 countries          33.6% / 47.0%     0.0% / 16.1%    <-- headline
    naming >= 3 countries          19.1% / 42.5%     0.0% / 16.0%
    single-listed firms only      100.0% / 71.5%     0.0% / 10.0%

**The direction is robust and I could not break it** - headquarters beats
exchange under every cut, including the single-listing check that removes the
27% of firms whose "exchange" was an arbitrarily chosen secondary listing. But at
the honest cut headquarters is the largest market for **fewer than half** the
firms, and for **36.9% neither candidate is largest**. That last number is the
real measure of how much this exercise resolves, and it was not reported at all.

### 2. The `incorporation` baseline was the domestic flag, not a benchmark

97.2% of the rows in which a non-haven firm names its own country carry
Compustat's `geotp == 2` domestic flag - which Compustat derives from `loc`, the
same field the cell map uses. 81.5% of all named revenue sits in rows where the
segment country equals the firm's own `loc`. My "circularity avoided" precaution
excluded only rows literally labelled "Domestic": **2.9% of rows**. It was real
and nowhere near sufficient, and the docstring claiming it made the test
"strictly harder" overclaimed.

Restricting to `geotp == 3`, rows the firm itself flags as non-domestic:

    basis                          as shipped        geotp == 3 only
    incorporation                 86.7% largest      **4.2% largest**
    haven_override_headquarters   67.7% largest      **64.5% largest**

The baseline evaporates; the branch under scrutiny holds. The comparison was
never apples to apples - the incorporation group is 88.1% US firms.
`geotp == 3` is now the primary column.

### 3. DEF-015's justification was right in outcome, wrong in argument

Deleting the exchange fallback rested on n=87 - **13.5%** of the 645 firms it
affects, and unrepresentative of them: 55% Bermuda-headquartered and 55%
US-listed, against a pool that is 34% London-listed and 21% Channel
Islands/Isle of Man, with the entire 46-firm Taipei-listed block absent.

The correct argument, which the review found and the log did not state:
**every one of the 645 has a headquarters that is itself a haven or a non-ICIO
territory** - BMU 210, CYM 154, GGY 62, VGB 57, JEY 53, IMN 23, MAC 19, BHS 10.
They are genuinely offshore-domiciled; the listing venue is a guess about
production location; Test B shows that guess is poor under every cut. ROW is the
honest answer. The cost, also unreported: ROW rises by 609 firms, all of them into `haven_unresolved`. On the current extract ROW holds **2,633 of 114,450 (2.3%)** - 1,825 `no_icio_entry`, 774 `haven_unresolved`, 34 `unresolved`. (This entry said 2,706 -> 3,315 and 2.4% ->
2.9%) and the haven rescue rate falls 99.3% -> **85.4%** (4,535 of 5,309; written as 87.5% until DEF-044, from the pre-DEF-032 haven pool).

### 4. Two independently maintained taxonomies disagreed

`label_landscape.py` carried its own REGION/NONGEO sets and **defaulted every
unrecognised label to "country-like"** - so "Oceania", "Emerging Markets" and
"North Sea" counted as countries. 12,480 rows that it called country-like are
labels `region_crosswalk.csv` explicitly calls region or nongeo.

    2010-2026, classified from the crosswalk alone
      country-like                59.2%   (was reported as 74.8%)
      multi-country region        18.2%
      not a place                 12.8%
      unmapped                      7.6%
      incorporation domicile       2.2%

    (The figures first published here were 58.7 / 18.0 / 12.7 / 8.4 / 2.2,
     taken from the row-weighted EXHIBIT series - which stops at 2025 and was
     built against a 144-label crosswalk - rather than from the crosswalk
     alone, as this heading says. REV-005 diagnosed that and stated the
     corrected values; the block itself was not updated until DEF-093. The
     conclusion, "two fifths", is unchanged. Source:
     results/segment_label_landscape.json.)

So **"a quarter of geographic disclosure is not geographic" understated it: it is
two fifths.** The module now classifies from the crosswalk and reports `unmapped`
as its own bucket rather than absorbing it into countries.

### 5. Smaller corrections

- **The retracted Cayman claim was still live in `cell_map.py`.** DEF-014 was
  applied to `label_landscape.py` and not to the module the claim was used to
  justify. Third instance of fixing one copy of a thing. Now carries the
  retraction explicitly rather than being quietly deleted.
- **`haven_unresolved: 0.0% / 0.0%` was published as a measurement.** ROW is
  never a segment label, so that score is a tautology. Bases assigned to ROW are
  now omitted from Test A with the reason printed.
- **Eight crosswalk labels map outside ICIO's 81** (Venezuela, Ecuador, Uruguay,
  Dominican Republic and the four haven codes). They inflated denominators and
  guaranteed "not largest" verdicts - 17% of the n=87 group was scored a miss for
  this reason alone. Now excluded from scoring, with the exclusion printed.
- **DEF-012's "1,142 mainland-Chinese companies"** welds two numbers: CHN->HKG 826
  plus CHN->USA 201 is **1,027**. 1,142 is the total CHN swing across all
  exchanges. The sentence should say 1,027.
- **Coverage stats counted the blank pseudo-label**, which is 42.3% of rows and
  entirely pre-1998 - in the same entry that says pre-1998 rows have no names.
  Excluding it: top 25 cover **70.5%** (not 82.6%), top 100 **88.7%** (not 93.4%).
- **`epf` primary-listing flag is absent for 37.2% of firms**, so `excntry` is
  arbitrary for them. Stated in the docstring now instead of implied.
- Three docstrings still described the deleted exchange fallback as current.
- ~~25 of ICIO's 80 modelled countries have no crosswalk label at all~~ **CLOSED**: 0 missing, enforced by `test_every_modelled_icio_country_has_a_label`; three tested
  firms score 0.0 by construction. Logged as open.

**The lesson.** Every number in section 1 and 2 was reproducible, correctly
computed, and misleading. Reproducibility is not validity. What caught this was
someone asking "could this statistic be true for a boring reason?" - the question
I did not ask about a 100.0% median, which is exactly the value that should have
prompted it.

## DEF-017 — the "independent" check was one file compared with itself

**Written retrospectively.** DEF-017 was cited by number in `build_industry_map.py`,
`apply_cell_map.py` and twice in this log before the entry existed. Four
references to a defect nobody had written down, two of them in shipped code
telling a reader to look here. REV-005.

The plan for the industry crosswalk was to build the NAICS -> ISIC map from each
of the two US Census files independently and treat their disagreement rate as the
sensitivity measure the proposal promises. `fetch_concordance.py` said so in its
docstring: "they are not inverses of each other ... disagreement between them is
informative rather than an error."

They are the same table with the columns swapped. Compared as sets of
(ISIC, NAICS) pairs:

```
distinct pairs: A 1,652   B 1,652   identical 1,652   A-only 0   B-only 0
```

Even the partial-correspondence asterisks match on every row. So the 100.0%
agreement the build script reports is a tautology, and it was on course to be
reported as validation.

**What was done.** The number is kept, because if a future Census release makes
the two files genuinely differ it stops being 100% and says so - that is worth
something as a guard. It is labelled `agreement_is_tautological: true` in the
JSON, the note beside it is now DERIVED rather than typed (the hand-written
version said 1,652 while the computed field said 1,653), and both docstrings say
plainly that it is not evidence.

**What it cost.** The repository then had no sensitivity measure for the industry
route at all, and did not notice for some time. What eventually filled the gap
was a GICS cross-check - added almost in passing - and it found DEF-018 on its
first run, a defect that corrupted every ISIC division from 01 to 09. The
tautological check could not have found it, because both files store the codes
the same way and both sides of the "independent" comparison made the identical
error and agreed with each other perfectly.

**The lesson.** Two sources are not two pieces of evidence until someone checks
they are two sources. The check costs one set comparison and it was never run.

---

## DEF-018 — a leading zero, and the whole head of the production network

**Found by:** the GICS cross-check, on its first run. Not by the two-Census-file
comparison, which reported 100.0% agreement and could not have found it (DEF-017).

The first full cell assignment printed a GICS contradiction rate of **27.2%** and
two enormous classes at the top:

```
Materials  -> M    2,427   e.g. naics 212220  AGNICO EAGLE MINES LTD
Energy     -> J61  2,334   e.g. naics 211111  ADOBE OIL & GAS CORP
```

A gold miner in professional services and an oil company in telecommunications
are not boundary disagreements. Inspecting the raw concordance cells:

```
ISIC cell value=610 type=int fmt='0000' | NAICS 211120 Crude Petroleum Extraction
ISIC cell value=510 type=int fmt='0000' | NAICS 212114 ... Mining of hard coal
ISIC cell python types across the file: {'int': 1654, 'str': 1}
numeric 3-digit ISIC rows: 133
```

Census stores ISIC codes as **integers with a zero-padding number format**. ISIC
`0610` is the integer `610`. `str()` drops the zero, `map_industry_from_isic`
takes `"610"[:2] = "61"`, and 61 is a real ISIC division — Telecommunications. The
answer is wrong and nothing in the pipeline can tell, because it is well-formed.

This hits **every ISIC division 01–09**: agriculture, forestry, fishing and all
five mining divisions. In a study about production networks that is not a corner
of the data, it is the head of it — the industries every other industry buys from.

**Fix.** `build_industry_map.isic_code()` reads the cell, not the value, and pads
to the width the cell's own `number_format` states: `'0000'` → 4-digit class,
`'000'` → 3-digit group. Where the format states no width it **raises** rather
than guessing, because guessing is what produced the defect. A width histogram is
printed per file and anything outside ISIC's real levels (2, 3, 4) is a failure.

**Effect.** Contradiction rate 27.2% → 20.0%. `CAN_B07` (Canadian metal ore
mining, 1,246 firms) appears as a populated cell for the first time.

**Why the tautological check could not have caught it.** Both Census files store
the codes the same way, so both sides of the "independent" comparison made the
identical error and agreed with each other perfectly. Agreement between two
copies of the same mistake is 100%. DEF-017 said this check was a guard and not
evidence; this is what that distinction costs when it is forgotten.

## DEF-019 — the unanimity rule became more confident the more uncertain it was

**Found by:** chasing a single odd line in the *remaining* contradictions after
DEF-018 was fixed — `ConsDisc -> C25, 330 firms, naics 3363 ARVIN INDUSTRIES`.
Motor vehicle parts in fabricated metal.

The prefix fallback lets a NAICS code shorter than six digits inherit an ICIO
industry **only if every six-digit child agrees**. The vote was built like this:

```python
for r in rows:
    if r["icio_industry"]:          # <- ambiguous rows have none, so they vanish
        for L in (2, 3, 4, 5):
            by_prefix[r["naics"][:L]].add(r["icio_industry"])
```

Ambiguous children carry no industry, so they were **excluded from the vote**.
NAICS 3363 has eight children:

```
336310 ambiguous C28|C29     336350 ambiguous C23|C29
336320 ambiguous C27|C28|C29 336360 ambiguous C13T15|C22|C29|C301|C302T309
336330 ambiguous C28|C29     336370 C25   <- the only one that resolved
336340 ambiguous C23|C28|C29 336390 ambiguous C28|C29
```

Seven ambiguous children spanning textiles to aerospace, one resolved child at
C25 metal stamping. The vote saw a single value, called it unanimous, and sent
**444 short-coded motor-vehicle-parts firms to fabricated metal**.

The rule was inverted: the more industries a parent genuinely spanned, the more
of its children were ambiguous, the fewer votes survived, and the more confident
the fallback became. Perfect uncertainty produced perfect confidence.

**Fix.** Ambiguous children vote, with a sentinel, and any prefix containing one
is refused. Refusal propagates automatically to shorter prefixes, since a shorter
prefix contains the same child — that invariant is now a test.

**Effect.** Prefix entries 997 → 849; 282 prefixes refused for an ambiguous child,
12 for a genuine split. Industry coverage falls **72.1% → 61.5%** and full cell
placement **70.4% → 60.0%**. That drop is the defect's true size: those ten
percentage points of "coverage" were assignments the data does not support.

## DEF-020 — a basis label that named a truncation that never happened

`map_industry` reported `naics5_unanimous` for the four-digit code `3363`,
because `"3363"[:5] == "3363"`. Every short Compustat code was labelled as though
it had been truncated by one digit. Cosmetic on its own, but the basis labels are
how the composition of the map is reported, and a label that misdescribes what
happened is the same failure mode as a confidently labelled zero (DEF-010). Now
a code shorter than six digits is looked up as given and labelled
`naics{n}_as_given`; genuine truncations are labelled `naics{n}_truncated`.

## DEF-021 / OBS-006 — the contradiction detector was itself the largest defect, and fixing it is in-sample

After DEF-018 and DEF-019 the rate stood at 20.6%, and the remaining large
classes were **not** mapping errors:

| GICS | ICIO | n | why it is not an error |
|---|---|---|---|
| InfoTech | J58T60 | 1,428 | NAICS 511210 Software Publishers is ISIC 5820; ICIO files that under publishing, GICS under IT |
| Industrials | M | 1,032 | NAICS 541330 Engineering Services is ISIC 7110 → ICIO M; GICS Construction & Engineering |
| Industrials | G | 589 | NAICS 423860 distribution; GICS Trading Companies & Distributors |
| Health | C31T33 | 561 | NAICS 339112 surgical instruments is ISIC 3250, inside ICIO's other-manufacturing aggregate |
| ConsDisc | P | 384 | NAICS 611310 colleges; GICS Diversified Consumer Services |
| ConsDisc | F | 192 | NAICS 236117 homebuilding; GICS Household Durables |

`GICS_PLAUSIBLE` had been written from sector *names* and was far too tight for a
detector described in its own comment as "deliberately generous". It was rebuilt
so that every listed industry is reachable from a **named GICS sub-industry**, and
the comment says which one — that constraint is what stops the table being widened
until the number is small.

**This is recorded as a defect and not a fix, because the honesty cost is real.**
The table was revised *after* seeing the contradictions it produced, so the
resulting **5.3%** is an in-sample number and is not evidence the map is right.
The JSON says so in a field. What the check retains is regression value: the rate
is now gated at 8% and a change to the industry route that pushes it above that
fails the run. A single fat contradiction class is a bug; a thin tail across many
classes is two classifications drawing lines in different places, which is the
shape it has now.

**Sequence, for the record:** 27.2% (before DEF-018) → 20.0% (after DEF-018) →
20.6% (after DEF-019, which *reduced* coverage) → 5.3% (after the table rebuild).
Only the first two arrows are evidence of anything.

---

## REV-005 — seven independent auditors on the whole repository, and the gate turned out to be the weakest control in it

**What was run.** After DEF-018 and DEF-019 were fixed, seven independent
reviewers were pointed at the repository with disjoint briefs — publishability
and credentials; the ICIO parse and the Leontief machinery; the firm-to-cell
map; every quantitative claim against the artefact behind it; the test suite;
the fetch layer; and the research design. Each was told to verify by
construction rather than by reading, and to tag every finding CONFIRMED or
PLAUSIBLE. Between them they executed 41 source mutations, stood up an
adversarial HTTP server, brute-forced a published hash, and recomputed every
percentage in this file.

They found more than the previous four reviews put together, and the pattern is
worth stating before the list: **almost nothing they found was a wrong
calculation. Nearly everything was a control that could not fail, or a sentence
that had stopped being true.** Those are the two failure modes this repository
was built to catch, and it was carrying twenty of them.

### The three that block a public push

**DEF-022 — the username fingerprint was the username.**
`results/PROBE.md` published an `account` line carrying a truncated SHA-256 of the WRDS username, and REV-003
records the reasoning: "a truncated hash lets two runs be compared without
publishing the value." A reviewer recovered the plaintext in **7.7 seconds** of
single-core Python by enumerating the account's character class. The full
six-character alphanumeric space is 2.2e9 — minutes on a laptop. (The class
itself was spelled out here in an earlier version of this entry. It has been
removed: this file is public, the byline is public, and naming the format
turns a brute-force cost into a lookup. Same mistake as the digest, one level
up — REV-006.) A truncated, unsalted digest
of a six-character secret over a known alphabet, in a repository that documents
exactly what was hashed, is the secret with extra steps.

Nothing read the field. It is deleted from the writer, from the Markdown
renderer, and from both committed artefacts. Not salted — deleted, because there
was no consumer and the only reason it existed was to look careful.

Two further disclosure paths were noted and one is not fixable by editing:
`POLITE_UA` carries the author's GitHub handle and `PROPOSAL.md` carries the
byline, and initials plus handle reconstruct the username without touching any
hash. The handle is legitimately public and the polite User-Agent is correct
practice, so both stay — but **the WRDS password should be rotated before this
repository is published**, and that is the actual mitigation. REV-003's stated
lesson was that scrubbing an artefact while the generator keeps writing the
value fixes nothing; this is the same lesson at one level of indirection, where
the generator was writing a value that *encodes* the secret.

**DEF-023 — the vendor data dictionary nobody could see.**
`results/probe_wrds.json` is committed, is not git-ignored, and contained
`entry["columns"] = cols` for all nineteen probed tables: **2,813 vendor column
names**, including all 949 of `comp.funda`, 648 of `comp.fundq` and 444 of
`comp.g_funda`. That is S&P Global's data dictionary reproduced in a public
repository, under a `.gitignore` whose first line reads "No vendor bytes in the
repository. Ever."

Four guards were blind to it: `VENDOR_EXT` lists extensions and not `.json`;
`MAX_TRACKED_BYTES` is 2 MB and the file is 66 KB; `.gitignore` excludes
`results/*.csv.gz` and `*.parquet`; and `run_phase0.ps1` checks credential
filenames. The file's own docstring justified committing it as "consumed by
later fetch scripts" — nothing reads it.

Fixed at the generator: the column list is kept in memory under a `_columns`
key, because later probes branch on whether `stype`, `snms` and `exchg` exist,
and every underscore-prefixed key is stripped before the JSON is written. What
survives is `n_columns`, a digest so two runs can be compared, and
`columns_of_interest` — the intersection with the ~70 fields this project asks
for by name, which is the only question the probe needed to answer. The
committed artefact went from 65,873 to 21,779 bytes. And `check_repo.py` now
fails on any committed JSON containing a list of more than 25 short strings,
against a stated allowlist, so the next one has to be justified rather than
noticed.

**A near miss worth recording.** While writing DEF-022's explanatory comment I
typed the plaintext username into `probe_wrds.py` as an illustration. The
rewritten `check_repo.py` caught it on the next run, two minutes later. That is
three times this specific value has come back — REV-001, REV-003, and now — and
the only reason it did not survive is that the gate had just been given teeth.

### The gate: two of five checks could not fail

**DEF-024 — `check_repo.py`, rewritten.** Audited as an attacker rather than
read, it failed in five ways:

| check | how it passed what it claimed to catch |
|---|---|
| [1] credentials | loaded the username from `wrds_user.txt` **only**, and skipped the scan entirely when absent — which is the documented state when `$WRDS_USER` is used. It then printed an all-clear. Matched content but never filenames. The password pattern required quotes, so an unquoted `PGPASSWORD` assignment in a shell script or a pasted transcript passed. (Written that way deliberately: spelling the literal out here trips the fixed check, which is the check working.) Never consulted git, so a tracked-then-ignored file and the entire commit history were invisible. |
| [2] vendor bytes | seven extensions, none of them `.dta` — the likeliest WRDS export. `.sas7bdat`, `.pkl`, `.feather`, `.sqlite`, `.tar` all passed. Never looked inside a `.json`. |
| [3] provenance | printed "columns complete" whether it had verified 8 hashes or 0, and on any fresh clone it is always 0, because `data/` is git-ignored. The reassuring line was strongest exactly where the evidence was weakest. |
| [4] script hashes | **REGENERATED** `manifest_scripts.csv` and never compared it. Appending a byte to any module and running the gate silently rewrote the hash into agreement. Its only possible failure was `src/` containing no Python. |
| [5] tests | hard-coded one filename, so a second test file was hashed by [4] and never run by [5]. No timeout. Discarded stderr, so an import error printed "(no output)". Printed `tail[0]` — whatever the last stdout line happened to be — in the slot where the summary goes. |

Every one is fixed, and the fix that matters most is `--self-test`: it plants a
known violation for each check in a scratch copy and asserts the check produces
a finding the clean tree does not. Two design points, both learned by getting
them wrong first. The assertion must be **differential**, because the first
version asserted only that *some* finding appeared and a pre-existing false
positive made four cases read CAUGHT while the planted violation went unnoticed.
And a case whose violation is an *absence* cannot be differential, because the
baseline shares it; those match on the message instead.

**The rule this produces, added to the house rules: a check that cannot fail is
worse than no check, because it is reported as coverage.**

### The parse gate was a majority vote

**DEF-025 — every enforced threshold in `icio_structure.assess()` is a median.**
Demonstrated against the shipped code on 4,050 synthetic rows:

```
 10% of rows misparsed (-10% each): passed=True  signed=-1.70e-08  abs=0.006
 30% of rows misparsed (-10% each): passed=True  signed=-5.95e-08  abs=0.007
 49% of rows misparsed (-10% each): passed=True  signed=-1.69e-07  abs=0.010
 55% of rows misparsed (-10% each): passed=False signed=-1.00e-01  abs=847.9
 50 of 4050 rows HALVED            -> passed=True, failures=[]
```

At 49% corruption `median_abs` reads **0.010** — numerically identical to what
the real 2022 table reports, and inside every published year's range. A median
is a majority vote and a localised defect never gets a majority. Block
misalignment, a truncated read, one country's fifty sectors going missing: all
invisible, and OBS-004's "every year passes both identities" would have printed
the same numbers.

DEF-007, DEF-008 and DEF-011 argued at length about *which median statistic* to
use. None of them added a statistic that could see a localised defect, because
DEF-007's premise — "a misparse removes a roughly constant fraction of every
row" — assumed the defect was global and the gate was then built to detect only
that class.

**The fix, and the calibration that makes it defensible.** An entry is an
outlier if BOTH its absolute residual exceeds 50x the table's own median
residual AND its relative residual exceeds 0.5%. Condition (1) alone fires on
real data — 24 to 128 entries per year clear it — and OBS-007 below says why.
Condition (2)'s threshold is **measured, not chosen**: across all 28 reference
years the largest relative residual among condition-(1) outliers is 8.65e-04
(1998), so 5e-3 carries 5.8x headroom, and zero entries in 28 years clear both.
That is why the tolerance is zero rather than a fraction. All 28 years still
pass; total outliers across both identities, all years: **0**.

The division of labour is now stated in the code: the signed median catches a
defect touching every entry a little, the tail catches a defect touching few
entries a lot, and the gap between them — few entries, less than the data's own
noise — is unreachable and is written down as a limit rather than papered over.

**OBS-007 — the real-estate rows do not balance, and it is not our parse.** In
2022, **56 of 81 `_L` (real estate) rows** miss the row identity by a systematic
**+6.5e-05** relative, against a table-wide bias of **−2.55e-07** in the same
year — some **250 times** larger, one-signed, and concentrated in one industry across almost every
economy. `T` (households as employers) shows the same shape in 12 rows. The
magnitude is far too small for a dropped block and the pattern is far too
structured for rounding; the most likely explanation is OECD's own balancing of
imputed rents. It is recorded rather than fixed, and it is the reason the tail
test needs its relative condition — a gate that fails on the publisher's own
arithmetic is a gate nobody keeps.

**DEF-026 — the test that "keeps DEF-009 closed" passed with DEF-009 reverted.**
Mutation M08 removed the column identity from the verdict entirely and the suite
stayed 25/25. Two reasons: four structural checks already reject that fixture, so
the column identity was redundant there; and the fixture wrote `OUT = 0` under
the disguised columns, so `assess()` excluded them as non-positive — **the
twelve columns the test existed to catch were dropped from the identity built to
catch them.**

Both halves are fixed. The fixture now writes a plausible non-zero OUT under the
disguised columns, and the assertion is on `identity_column["passed"]` directly
rather than on the aggregate verdict. And a second test does the wiring
separately: a structurally perfect table with value added scaled by half, so the
block is square, the labels match, the vocabulary is intact, the row identity is
untouched — and the *only* thing that can reject it is the column identity
reaching `r["failures"]`.

### The test suite: eleven tests could not fail

**DEF-027.** 41 mutations, run. Eleven of 25 tests stayed green under a mutation
that broke the behaviour their own name describes. The worst:

- `test_isic_specificity_beats_the_division` survived reversing the loop to
  `(2, 3, 4)`. Enumerating the index shows **zero** codes have a shorter prefix
  mapping to a different industry, so the ordering the test is named for is
  behaviourally inert on the current reference table.
- `test_no_isic_code_is_claimed_by_two_industries` is `load_industries()` with no
  assertion. Deleting the collision guard leaves it permanently green.
- `test_audit_counts_every_firm` survived **transposing the exchange and
  headquarters arguments** — it checks only that the counters sum to *n*, never
  which basis any firm received.
- Three tests execute no `src/` code at all: they are schema linting of a
  hand-edited CSV, legitimate as such, but they inflate the count and constrain
  no behaviour.
- Both DEF-019 prefix tests survived reverting the DEF-019 fix, because they read
  the committed CSV and nothing regenerates it during the suite.

**DEF-028 — and the artefact-level hole that mattered.** Rewriting **112 rows**
of `naics_to_icio.csv` with the exact DEF-018 signature — every crude-petroleum,
metal-ore, coal and agriculture NAICS re-pointed at Telecommunications or
Professional Services — left the suite at **25/25, exit 0**. `isic_code` and
`map_industry_from_isic` are both properly guarded; production reads the CSV.
`test_the_published_naics_map_places_the_head_of_the_network` now asserts nine
specific NAICS codes whose ISIC parents sit in divisions 01–09, which is exactly
the range a lost leading zero destroys.

Writing that test found a second thing: three of the nine codes I first reached
for — `212114` and `212220` — are **NAICS 2022** codes and are absent from a
2017-derived map. (I first listed `113310` here too. It is a genuine NAICS
2017 code and it IS in the map, as `ambiguous` between A02 and C16 — a
different thing entirely. The assertion uses `113110`. DEF-044.) Which is DEF-036 below, found by accident, from the
inside.

**DEF-029 — the runner.** Two defects, both silent. A test defined *after* the
`__main__` block is never collected, because `globals()` is read positionally —
the same defect that once ran 8 of 14 while printing "8/8 passed", relocated to
the end of the file. And `except Exception` does not catch `SystemExit`, so a
bare `sys.exit(0)` inside a test aborted the suite after four tests, printed no
summary, and **exited 0** — while `sys.exit(...)` is the standard error idiom in
seven modules of this repository. Now: a hard `EXPECTED_TESTS` count, and
`except BaseException`.

### The firm map

**DEF-030 — `numpy.nan` is truthy.** `map_country`'s guard is `if not c`, and
pandas supplies `nan` for a missing field. `str(nan).upper()` is `"NAN"`, so
every firm with no country of incorporation was returned as
`("ROW", "no_icio_entry")` — labelled as belonging to *a real economy ICIO does
not model*, which is a confident, specific, false claim. It also made three
basis labels unreachable in production, so `unresolved` would have read zero
forever. `fetch_universe.py` LEFT-joins securities to companies, so every gvkey
without a company row lands here. Fixed with an explicit missing-value set and
an `x != x` NaN test.

**DEF-031 — the inversion cohort was invisible.** The haven rule fires only for
jurisdictions *outside* ICIO's 81, so `IRL`, `NLD`, `CHE`, `LUX`, `SGP`, `HKG`
were assigned by incorporation under the plain `incorporation` basis — the most
confident label in the taxonomy. Medtronic, Eaton, Accenture, Johnson Controls,
Aon, Seagate, Allergan and Perrigo were indistinguishable from genuinely Irish
firms. The module docstring's rule is "incorporation is not economic location
for these"; the code's actual criterion was "haven AND not in ICIO", which is a
coverage test, not an economic one, and was never stated.

The assignment is unchanged — Ireland has real production and overriding it
would be worse than the disease — and the **label** is not: an ICIO-modelled
inversion destination with a headquarters elsewhere now returns
`incorporation_hq_elsewhere`. 456 firms. Counting something is not the same as
guessing about it.

The segment validation immediately paid this back. Of the 37 such firms that
report named revenue across two or more countries, the median share of revenue
in the assigned country is **0.0%**, and it is the largest market for **0.0%**
of them. Against 24.1% and 41.1% for the haven-override branch on the same cut.
The cohort the plain `incorporation` label was hiding is the cohort whose
assigned country receives none of its revenue.

**DEF-032 — havens by flag state.** Two Greek-run tanker owners with identical
operations landed in different ICIO cells because Panama and the Marshall
Islands were on the list and **Liberia** — the third flag-of-convenience
register — was not. Mauritius, the standard India-inbound holding jurisdiction,
was also missing. Both, plus the remaining registries that appear in the
universe extract, are now on the list. They were previously labelled
`no_icio_entry`, asserting they are real economies ICIO does not model, which is
the opposite of what they are.

**DEF-033 — `share_row` counted one of three ROW branches.** `map_country`
returns `"ROW"` from `no_icio_entry`, `haven_unresolved` and `unresolved`;
`cell_map.audit()` published `cb.get("no_icio_entry") / n` as the study's
exclusion rate. After DEF-015 moved 609 firms into `haven_unresolved` the
reported figure understated the real ROW population by **31%** - 1,825 against a true 2,633. (REV-005 said 18%, which is 3,315/2,706 - 1, i.e. computed from the very pair it retracts nine lines earlier. DEF-044.) Now derived from a
`ROW_BASES` tuple that sits beside the function, so adding a branch and
forgetting the aggregate is a visible omission. `audit_universe.py` prints the
breakdown alongside the total.

**DEF-034 — a basis label naming a truncation that never happened, again.**
DEF-020 fixed `"3363"[:5] == "3363"`. A NAICS code *longer* than six digits —
Compustat carries some, and a float round-trip manufactures them
(`"336370.0"` → `"3363700"`) — skipped the six-digit exact map entirely, because
the truncation loop starts at five. Right by luck wherever the five-digit parent
agreed, with a label describing something that did not happen.

**DEF-035 — the GICS gate could pass on no data, and coverage was gated by
nothing.** `gsector` is an optional column, dropped with a printed note if the
schema does not report it. Then `gics_checked == 0`, `rate == 0/1 == 0.0`, and
the run passes having checked nothing. The asymmetry was stark: a missing
`naics` *crashes* the script; the one input the only quantitative gate depends on
could vanish silently. And industry coverage had no floor at all — DEF-019 moved
it 72.1% → 61.5% and nothing noticed, while a regression to 20% would also
*lower* the contradiction rate, because unmapped firms leave the denominator.
Two floors added: `MIN_GICS_CHECKED_FRAC = 0.40` and
`MIN_INDUSTRY_COVERAGE = 0.50`.

**And an honest limit on that gate.** A reviewer constructed candidate mapping
bugs and measured what share of the mappings each corrupts that the detector
flags. Permuting the transport industries (H49 ↔ H50, H51 ↔ H52) produces
**exactly zero contradictions at any firm weighting** — H49 and H50 are both in
sectors 10 and 20, H51 and H52 both in 20. Collapsing all of manufacturing into
wholesale is detected at 15.6%. C24A ↔ C24B — the split
`map_industry_from_isic` goes out of its way to preserve — at 27.8%. Only a
near-random permutation trips the gate. It retains the specific tripwire it was
tuned on (a DEF-018 recurrence flags 51%) and very little else. That is the
signature of a detector tuned until it stopped firing, it is the predictable
cost of DEF-021's post-hoc revision, and the README now describes it as a
regression tripwire rather than as validation.

**DEF-036 — a whole NAICS sector can go unmapped and read as missing data.** The
map is NAICS 2017; Compustat's `naics` is the current vintage and is mixed across
the file. The 2022 restructurings of retail (44-45) and information (51) leave no
surviving prefix, so those firms are refused — correct, and silent.
`apply_cell_map.py` now prints the unmapped count by 2-digit NAICS sector and
records it in the JSON, which turns a vintage mismatch into one visible line.
The current extract:

```
unmapped NAICS by 2-digit sector:
  21=4,030, 33=3,708, 51=2,624, 99=2,588, 32=2,185, 31=1,914, 52=815, 45=765
```

`21` is mining — 4,030 firms in the head of the production network, refused for
a vintage reason rather than a data reason. That is now visible; it is not yet
fixed.

### The fetch layer

**DEF-037 — DEF-005 reintroduced through the mechanism added to prevent it.**
`download.py` resumed a partial file with a `Range` request and nothing tied the
bytes already in `.part` to the response being appended: no `If-Range`, no ETag,
no record of which URL or which run wrote it. And because the expected total was
reconstructed as `Content-Length + start`, the arithmetic was self-consistent
**by construction**, so the DEF-005 size check could not fail. Demonstrated
against a local server: 400 stale bytes welded to a fresh 600-byte body, filed,
and hashed into the sidecar as ground truth. The trigger is one interrupted
download plus one 403 first attempt, which is the normal path for the OECD host.

Resume is removed rather than repaired. It never worked across runs anyway —
it was gated on `attempt > 1`, so a partial from a previous process was always
truncated. What is lost is re-downloading within one invocation; what is gained
is that a filed file is the file the server sent.

**DEF-038 — no Content-Length meant no verification.** `if total and got !=
total` exempted exactly the case with nothing to check against. A truncated body
from a server that omits the header was filed, hashed, and skipped forever after
because its hash matched its own record of itself. An unverifiable download is
now a failed download.

**DEF-039 — the automated path was weaker than the hand path it claims to
mirror.** A 26-byte `<html>Access Denied</html>` served with an honest
`Content-Length: 26` under the name `x.zip` passed every check and was filed,
hashed and manifested. `ingest_icio_manual.py` tests the archive; `download.py`
did not. Magic-byte and archive-integrity checks added before `os.replace`.

**DEF-040 — "a filed file is immutable" was implemented in one of the two files
that need it.** DEF-006 adopted the rule and `ingest_icio_manual.py` enforces it;
`download.py`, which handles four of the five acquisition routes, never got it.
Three overwrite paths: no sidecar skipped the guard entirely, a hash mismatch
printed a warning and refetched, and `force` was unconditional. The first is the
one that mattered — `fetch_concordance.py` and `diagnose_icio.py` both instruct
the operator to download a blocked file in a browser and drop it into
`data/raw/`, which produces exactly a file with no sidecar, and the next run
silently replaced it. Now: a file with no sidecar is treated as hand-placed and
kept, and a hash mismatch raises instead of refetching over the evidence.

**DEF-041 — gzip.** `DEFAULT_HEADERS` sent `Accept-Encoding: gzip, deflate, br`.
`requests` decodes transparently, so the bytes written are decompressed while
`Content-Length` describes the compressed response — and the two were compared
directly. A healthy 60,000-byte text file served with `Content-Length: 166` was
rejected as "truncated", blaming the server. The Dartmouth TNIC readmes are
exactly the kind of file `mod_deflate` compresses. Now `identity`.

**DEF-042 — `diagnose_icio.py` crashed at the end of every run.** A 6-tuple
appended and a 4-tuple unpacked, so every invocation ran all nine client
profiles, printed them, then died before the summary — including the "nothing
passed, download in a browser" guidance that is the script's entire actionable
output. The DEF-002c diagnostic has almost certainly never completed in its
current form.

**Open, not fixed:** neither WRDS extract writes a manifest row at all, so the
two largest raw inputs have no hash and no provenance record, while `README.md`
called Phase 0 "acquired, hashed, manifested". `write_manifest` would raise
`KeyError: 'bytes'` if pointed at a WRDS sidecar. `run_phase0.ps1` sets
`$hadFailure`, prints it in red, and exits 0.

### Documentation: nine sentences that had stopped being true

Every one is a claim in prose the code no longer implements — this repository's
single most common defect. Nine in this pass; the running total across five
reviews is past thirty.

- `cell_map.py`'s Status section said the NAICS crosswalk was **not yet built**.
  It is built, consumed, and 61.5% of firms go through it.
- `cell_map.py`'s module docstring described the exchange fallback deleted in
  DEF-015 as current — the **fourth** copy, after DEF-016 announced the third
  was the last.
- `cell_map.py` claimed "two independent routes into industry, NAICS and SIC.
  Their disagreement rate is the sensitivity measure." There is no SIC route.
- `fetch_concordance.py` told the reader the two Census files disagree
  informatively and that their disagreement rate is "the sensitivity measure
  promised in the proposal", while `build_industry_map.py` proves in its own
  docstring that they are one table twice. Two committed modules asserting
  opposite things about the same artefact.
- `fetch_segments.py` carried the retracted Cayman claim verbatim and unmarked —
  the fourth copy — and DEF-012's superseded "1,142".
- `download.py` said "the fix is to send the headers a browser sends" after
  DEF-002b and DEF-002c both disproved it.
- `diagnose_icio.py` presented, in the present tense, a hypothesis the script
  itself had settled two days earlier.
- `.gitignore` described the script-hash control as "not yet built".
- `label_landscape.py` quoted the composition figures from the **exhibit** —
  2010–2025, 144-label crosswalk — while labelling them 2010–2026, and ignored
  the JSON its own `main()` writes. Correct: 59.2 / 18.2 / 12.8 / 7.6 / 2.2.

And nine numbers that did not match their artefacts: ROW `2,706 → 3,315`
(actually 2,633 of 114,450); the haven override "worth 5,800 firms, 6.8% → 1.8%"
(4,535 rescued, 6.1% → 2.3%); coverage "98.2%" (97.7%); DEF-015's
`97.7% / 67.7%` row welding two different cuts — the same defect DEF-012 was
corrected for, inside the entry that corrects it; "all 15 Python files" (21);
"covers 3 of 28 reference years" (28, closed by OBS-004 and never struck);
"n=87, 14.3% of 645" (13.5%); "4,195 distinct labels" (4,194 — the extra is the
blank pseudo-label, corrected for two lines away but not here); and Cayman
"level with Japan" (3,436 against 3,883, 11.5% below — 3,440 against 3,884 and
11.4% after the REV-012 re-run; see DEF-014).

`OBS-005` also still carried its retracted 74.8% / 82.6% / 93.4% with no marker,
150 lines above the entry that overturns them. A retraction that is only visible
if you keep reading is not a retraction; it is now struck in place.

### The research design, which is where the real exposure is

Three findings that no amount of repository hygiene addresses, recorded here
because the alternative is discovering them after the study is written.

**The firm side is not point-in-time and the leakage test cannot see it.**
Compustat's `fic`, `loc`, `naics` and `gsector` are header fields — current
values, no `indfrom`/`indthru` — applied to a 1995–2022 panel. House rule 2 says
signals rebuilt on truncated data must match exactly; truncating returns does
not truncate a header field, so `test_no_leakage.py` **will pass on the leak**.
Worse, the error is correlated with survival: a dead firm's header is frozen near
its last active year and is roughly right, a survivor's is 2026 and is wrong for
1995. That is the structure that manufactures spurious cross-sectional signal.
It is now disclosed at the top of the README rather than left to be found.

**The four "real vintages" carry different classifications.** 36, 45, 45 and 50
industries; 76 to 80 economies. A vintage-resolved signal changes its own
dimensionality mid-sample, and harmonising to the coarsest common classification
discards exactly the granularity that makes L1 informative relative to L0's
sector. Separately, the earliest hosted edition was released 2018-12, so a strict
`as_of()` rule returns nothing before then — against `STUDY_START = 1996-01-01`,
about six years and three switch points, which is no power at all. The vintage
layer is real and it is smaller than the proposal implies.

**`L @ f == x` is not independent evidence.** With `A[i,j] = Z[i,j]/x[j]`,
`(I−A)x = x − Z·1 = f` holds whenever the row identity holds — which
`icio_structure.py` has already verified — so the residual is ~1e-15 for *any*
`Z` and `f` satisfying it. Demonstrated: moving 90% of every row's final demand
into the intermediate block, the DEF-009 failure in its purest form, changes mean
`L` by a factor of ten and leaves the validation residual at 2.6e-15. The same
argument makes `ρ(A) < 1` and `L ≥ 0` automatic rather than evidential. What the
check *does* contain is non-trivial and buried: `x` comes from the `OUT` row
while the row identity uses the `OUT` column, so a non-zero residual would show
they disagree. That deserves a one-line elementwise comparison, not a 4050³
inversion. Recorded; not yet fixed.

### The lesson

Four earlier reviews caught wrong numbers. This one caught almost none — and
found twenty controls that could not fail and nine more sentences that had
stopped being true. The repository had become good at arithmetic and bad at knowing
whether its own guards were connected, and the two are not the same skill. Every
gate in it now carries a stated failure mode, and the ones that can be tested
have a test that plants a violation and asserts it is caught.

The single most uncomfortable finding is not on the list above. It is that
`check_repo.py` — written *specifically* as the answer to "a claim in prose that
the code did not implement" — was itself the largest instance of that defect in
the repository.

---

## DEF-043 / DEF-044 / REV-006 — the corrections were re-audited, and a second layer of errors was sitting on top of them

Three independent verifiers were pointed at the post-REV-005 repository with one
brief: **do not re-audit, check whether the claimed fixes hold and find what they
broke.** They found that most did hold — and that the correction pass had laid
down its own thinner layer of defects, concentrated in exactly the places it had
touched. That is worth recording as its own entry, because the pattern is not
"the fixes were wrong" but "a correction is a change like any other and needs the
same scrutiny as the thing it corrects."

### The one that would still have leaked

**The digest survived, in the entry written to explain its removal.** DEF-022
deleted the truncated SHA-256 of the WRDS username from `probe_wrds.py`, from
`PROBE.md` and from `probe_wrds.json` — and then quoted it verbatim in the
appendix, in the sentence describing what had been removed. A second reviewer
brute-forced the plaintext out of that copy in **under two seconds**.
`check_repo.py` did not see it: check [1] matches the plaintext username and had
no concept of a digest.

`README.md` meanwhile stated "**Nothing derived from the username is committed
either**", which was false as the repository stood.

Fixed: the literal is gone, and `SECRET_PATTERNS` gained a rule for a hex digest
appearing near the words *account*, *user*, *fingerprint* or *login*. Reproducing
a secret in order to say you removed it is the same act as leaving it.

### DEF-043 — a fix that deleted 121 firms from the report that exists to list them

DEF-032 added Liberia, Mauritius and five other registries to
`INCORPORATION_HAVENS`. `audit_universe.py` built its "real economies ICIO does
not model" table from `if basis == "no_icio_entry"`, and those firms now return
`haven_unresolved` — so they vanished from the only artefact that enumerates the
exclusion population. **Mauritius at 121 firms would have ranked seventh**, above
Qatar, which the module's own docstring names as the canonical example.

DEF-032 rescued 7 firms and made 121 invisible.

The table is now keyed on the assigned CELL rather than on one basis label, which
is exactly the correction DEF-033 made to `share_row` — in the same file, in the
same review, not applied here. When a rule says "derive it from the branches, not
from one name", it has to be applied everywhere the shape occurs, and grepping
for the shape is the only way that happens.

### DEF-044 — corrections that did not match their artefacts

Recomputed against `results/`:

| corrected to | should be |
|---|---|
| DEF-015 row `535 / 98.2% / 67.7%` | `542 / 97.6% / 67.2%` (`all_ncty1`). The published row welded two cuts; the correction welded them again, differently. Third attempt in the entry above. |
| `incorporation 13,472 / 86.7%` | `13,427 / 87.0%` — digits transposed |
| haven pool `5,167`, ROW-without-override `6.1%`, rescue `87.5%` | `5,309`, `6.3%`, `85.4%` — the corrected figures were computed against the haven pool **DEF-032 had just changed in the same review** |
| "understated ROW by 18%" | **31%** — 18% is derived from the very `2,706 → 3,315` pair the same section retracts nine lines earlier |
| "15 at the time, 21 today" scripts | **22**, and the gate prints it |
| OBS-007 "against a table-wide bias of −1.1e-06, sixty times" | −2.55e-07 in that year; **~250 times** |
| DEF-028 "`113310` is a NAICS 2022 code" | it is a 2017 code and it IS in the map, as `ambiguous` between A02 and C16 |
| `build_exhibit.py` "2025 carried 12,497 rows against 13,256" | 12,501 and 13,258 — a brand-new generator misstating the two numbers it writes |
| `label_landscape.py` "Cayman is 12% below Japan" / appendix "11%" | 11.5% as measured then, 11.4% after the REV-012 re-run — and the same quantity was corrected twice to two different values before either |
| "before both recover" | neither recovers; Cayman ends 86% above Japan |
| self-test "plants a violation for each check" | it covered three of five |
| check [2] "no committed JSON **or CSV**" | only JSON was ever opened |
| `PROPOSAL.md` "`src/segments/` (2 modules), `results/` (11 artefacts)" | 3 and 19 — and the third module is the one REV-005 itself added |

Every one is now either corrected or, where the original figure is the historical
record, marked in place rather than silently overwritten. `DEF-016` in particular
now carries an **as-published** banner: `cell_map_validation.json` was regenerated
during REV-005 (DEF-031 moved 456 firms into a new basis), so roughly a dozen
percentages in that entry no longer match the artefact they cite, and re-fitting
them would destroy the record of what was actually found.

**Nineteen defect citations in shipped code pointed at the wrong entry.** The log
was renumbered while REV-005 was being written and the code was not swept:
`cell_map.py` and `apply_cell_map.py` were uniformly +5, `download.py` was off by
five and permuted within its range, `check_repo.py` +1, the tests +2. A reader
following `See DEF-025` from `cell_map.py` arrived at the ICIO parse gate. A
wrong-but-existing number reads exactly like a right one, so nothing could
notice — which is now **check [6]**: every DEF/OBS/REV number cited anywhere in
the repository must resolve to an entry in this file. It cannot check that a
citation is APT, only that it resolves, which is the half that is mechanically
checkable.

### What the verifiers found the gate still missed

`check_repo.py` was rewritten in REV-005 and then defeated six ways in ten
minutes. All six are closed:

| evasion | why it worked |
|---|---|
| a roster under `/describe/funda/**found**/columns` | the path prefix was tested with `in`, not anchored — any path *containing* `/found/` was exempt |
| a roster renamed `columns_of_interest` | the allowlist matched the leaf name at **any depth**. An allowlist keyed on a name is a password; keyed on a location it is a policy — and it now carries a size cap too, because an uncapped exemption is just a name to hide behind |
| 949 names split into 38 lists of 25 | the length test was per-list. Now the immediate list children of a node are summed |
| a 949-column CSV header | only `.json` was ever opened, while the docstring promised "JSON or CSV" |
| `rm results/manifest_scripts.csv` then run the gate | the missing-file branch **wrote and passed** — DEF-024's own headline defect, re-entering through the door marked "first run" |
| `--u` | argparse prefix matching made the one flag that rewrites the audited artefact two keystrokes from a typo |

Two more, both about coverage rather than evasion. `src/check_repo.py` was
skipped **entirely** by check [1] — filename, username and personal-path rules
included — making the file most likely to be edited while thinking about
credentials the one file that could carry them; the exemption is now scoped to
the pattern list alone. And the self-test's differential logic proves *reaction*,
not *discrimination*: a check rewritten to flag every committed JSON and detect
nothing still reads as CAUGHT, because every plant creates a new file. That
limit is now stated in the function rather than discovered later.

Check [5] was accepting hollow test files. A file whose entire content is
`print("99/99 passed")` passed, and so did one that defined a failing test and
never called it. The summary line is output from the thing under test — a claim,
not evidence — so the per-test `PASS`/`FAIL` lines must now account for it.

### And the runner fix that did not fix the thing it named

DEF-029 added `EXPECTED_TESTS` to catch a test defined *after* the `__main__`
block. It does not: such a test is absent from `globals()`, so the collected
count is unchanged and the equality still holds. Verified — appending a
guaranteed-failing test below the block still printed `28/28 passed`, exit 0. The
runner now counts `def test_` in its own source as well, and the two counts must
agree with each other and with the constant. The comment describing the hazard
was correct and sat directly above a guard that did not close it, which is this
repository's signature defect in miniature.

### Fixes in `download.py` that were not yet fixes

- **The gzip fix was a request header.** `Accept-Encoding: identity` asks; a
  server may compress anyway, and then the decoded bytes on disk are compared
  against a compressed Content-Length and the code reports a truncation that did
  not happen. The response carried `Content-Encoding` the whole time and nothing
  read it. Now it does.
- **The magic-byte guard covered five extensions** and filed everything else
  unchecked, so an HTML error page named `.csv` or `.txt` — three of the six
  default TNIC fetches are `.txt` — was hashed, sidecarred and skipped forever
  after, which is verbatim the defect DEF-039 was written to close. There is now
  an extension-blind markup check first.
- **`.part` files survived two of five failure paths**, leaving debris under
  `data/raw/` after a hard failure.

### Two things measured, not fixed

**DEF-031's new label produced a number that argues against the assignment it
labels.** `incorporation_hq_elsewhere` — the inversion cohort, **456 firms**, of which
**53** report enough named revenue to be testable — scores on that subset a
median **0.0%** of revenue in its assigned country and is the largest market
for **3.8%** of them. DEF-015 deleted the haven exchange fallback on 0.0% / 26.4%.
By the project's own stated criterion this cohort is *worse* than the branch that
was deleted for failing it, and the fix deliberately left the assignment alone.
Either the DEF-015 criterion applies here too, or DEF-015's justification needs
restating. Recorded, unresolved, and the study must not quote a placement rate
without it.

**The tail statistic's floor is inverted and load-bearing in the wrong place.**
`bound = max(50 × median_abs, 1e-9 × ref_max)` — the floor can only *loosen* the
bound, and on all 28 real years `50 × median_abs` is two orders of magnitude
larger, so the floor never binds in production. It binds on exact-arithmetic
fixtures, where `median_abs ≈ 1e-12` — and the DEF-009 flagship test turns out to
be rejected **only** by the tail statistic, firing only because of that floor. So
DEF-009's guarantee is anchored to a threshold calibrated for a different purpose
in a regime that never occurs on real data, and the comment telling the next
person to re-measure `OUTLIER_REL` does not mention it. The wiring test added in
DEF-026 is signed-bias-driven and magnitude-independent, so DEF-009 is not
undefended — but the flagship test is weaker than it reads.

Also measured and not closed: the tail's detection frontier is a **step function
at `OUTLIER_REL`, flat in the fraction of entries affected**. Shaving the largest
999 rows of the 2022 table by 0.49% each hides $2.78tn of gross output with
`passed=True, n_outliers=0`. Any units, deflator or scale error under half a
percent is invisible to both statistics, and half a percent is above the data's
own publisher noise, so no threshold on this file can close it. Stated as a
limit, which is the honest thing available.

### The lesson, which is not the one I expected

REV-005's own lesson was "a check that cannot fail is worse than no check". This
round's is narrower and more uncomfortable: **the correction pass reproduced the
defect classes it was correcting, at roughly a fifth the rate.** A secret quoted
while being removed. An aggregate keyed on one branch, in the file where that
exact bug had just been fixed. Percentages recomputed against a population the
same review had changed. A guard whose comment described the hazard it did not
close.

The countermeasure that actually worked was not care. It was pointing a fresh
reader at the *diff* rather than at the repository, with instructions to verify
by execution — and giving them the fix list as claims to falsify rather than as
context. Everything in this entry came from that.

---

## Open, as of REV-006 — SUPERSEDED, and left in place as a record

> **THIS LIST IS NOT CURRENT, AND ITS OWN OPENING SENTENCE IS THE JOKE.** It
> says it is "kept at the end of the file deliberately" because a previous
> "Open" section "sat in the middle, went stale, and was still listing two
> items that OBS-004 and a passing test had closed weeks earlier". It is now
> about a third of the way into a file twice its length, and it is stale in
> exactly the same way — at least four of the items below were closed by
> entries that come later in this file:
>
> * "Nothing invokes `check_repo.py` … from any runner" — `run_pit.ps1`,
>   `run_returns.ps1` and `run_study.ps1` all end with it (DEF-058).
> * "The SIC route does not exist" — `src/linkage/build_sic_map.py` exists, is
>   a step of `run_pit.ps1`, and DEF-059 reports the two-route measure
>   (547,922 firm-years, 99.0% agreement).
> * "`apply_cell_map.map_industry` … has no test" — `tests/test_icio_structure.py`
>   asserts on it directly. What is still untested is measured precisely in
>   DEF-094.
> * "The 2018, 2021 and 2023 ICIO editions are downloaded and unparsed" —
>   `icio_structure.py` implements the 2021 and 2023 dialects and
>   `edition_revision.py` parses 2023 into `results/icio_revision_bound.json`.
>   Only 2018 is still unparsed.
>
> The lesson the original sentence reaches for is right and the fix it chose
> was wrong: a standing "Open" list goes stale wherever it is put, because
> what makes it stale is that nothing checks it. Position is not a control.
> The current statement of what is open lives in README.md, which check [8]
> and check [10] do verify. DEF-093.

Kept at the end of the file deliberately: the previous "Open" section sat in the
middle, went stale, and was still listing two items that OBS-004 and a passing
test had closed weeks earlier.

**Data and provenance**

- ~~The two WRDS extracts write no manifest row.~~ **CLOSED by DEF-046.**
  `download.write_wrds_sidecar()` produces a manifest-compatible sidecar, both
  extracts call it, and the two existing files were re-manifested from disk.
- `results/*.json` carry no per-file provenance. Check [3] reads only
  `manifest_raw_*`, and on any fresh clone it verifies nothing at all, because
  `data/` is git-ignored. It says so now; it is still zero coverage there.
- `run_phase0.ps1` sets `$hadFailure`, prints it in red, and exits 0. Nothing
  invokes `check_repo.py`, `icio_structure.py`, `build_edges.py`,
  `apply_cell_map.py` or `ingest_icio_manual.py` from any runner.
- The 2018, 2021 and 2023 ICIO editions are downloaded and unparsed.
  `FINAL_DEMAND` is a hard-coded 2025 vocabulary; an edition with a renamed
  category fails on the structural checks, which is loud but is not the
  mechanism the module claims.
- TNIC coverage range is quoted in the proposal and has never been read from the
  file.

**Method**

- **The firm side is not point-in-time**, and house rule 2's leakage test cannot
  detect it. `comp.co_hgic` (dated GICS) and `funda.naicsh`/`sich` are the cheap
  fixes and are not built. This is the largest single exposure in the project
  and it is now disclosed at the top of the README.
- **The four ICIO vintages carry different classifications** - 36, 45, 45 and 50
  industries - so a vintage-resolved signal changes its own dimensionality
  mid-sample. And the earliest hosted edition is 2018-12, so a strict `as_of()`
  leaves about six years inside a window that starts in 1996.
- `L @ f == x` is an identity, not evidence. The one genuine comparison inside
  it - OUT row against OUT column - should be made directly.
- 4,030 firms carry a mining NAICS the 2017-derived map cannot resolve, almost
  certainly a NAICS-vintage mismatch. Visible now; not fixed.
- The SIC route does not exist, so the two-route sensitivity measure the module
  docstrings describe does not exist either.
- The GICS cross-check cannot detect a permutation of the transport industries
  at any firm weighting, and detects a collapse of all manufacturing into
  wholesale at 15.6%. It is a regression tripwire, not validation.
- **`incorporation_hq_elsewhere` scores 0.0% / 3.8% on the segment test** -
  worse than the branch DEF-015 deleted for scoring 0.0% / 26.4%. Unresolved;
  see DEF-044.
- The tail statistic cannot see a defect smaller than 0.5% relative at any
  density, and 0.5% is above the data's own publisher noise. Stated as a limit.

**Tests**

- `apply_cell_map.map_industry` - the function that assigns every firm its
  industry in production - has no test. Neither do `total_requirements`,
  `build_edges`, `validate_cell_map`, `label_landscape`, `build_exhibit` or any
  of `src/fetch/`. Coverage of the suite is about 39%.
- No test pins any of `MIN_GICS_CHECKED_FRAC`, `MIN_INDUSTRY_COVERAGE`,
  `MAX_GICS_CONTRADICTION`, `OUTLIER_REL` or `ABS_OUTLIER_MULT`.
- ~~The published `naics_to_icio.csv` is pinned by 11 assertions out of 1,906
  rows.~~ **CLOSED in REV-007.**
  `test_the_naics_map_matches_the_build_that_produced_it` asserts the row
  counts per basis against `industry_map_build.json`, that the map spreads
  across at least 40 of ICIO's 50 industries, that no single industry takes
  more than 25% of assignments, and that all eight of divisions 01-09 are
  represented. Verified against the attack that motivated it: rewriting 1,750
  rows to one industry now fails the suite. It still cannot detect a change
  that preserves every count.

**Housekeeping**

- `_to_delete/` holds ~603 MB of superseded and duplicated ICIO zips. It is
  git-ignored; it still needs emptying by hand.
- The WRDS password should be rotated before this repository is published. The
  username is reconstructible from the GitHub handle in `POLITE_UA` plus the
  byline in `PROPOSAL.md`, and no amount of editing closes that.

---

## DEF-045 / REV-007 — a third verification round, and two of round three's own fixes were the new defects

Same method as REV-006: an independent verifier given the *diff* and the fix
list as claims to falsify, not the repository as a thing to audit. It found that
round three had again introduced roughly a fifth as many defects as it closed,
and that two of them were in the fixes themselves rather than around them.

### The two that mattered

**DEF-045 — the markup check read eight bytes and tested a nine-byte token.**
Round three added an extension-blind guard so an HTML error page named `.csv` or
`.txt` could not be filed. It read `head8 = fh.read(8)` and then tested
`startswith(b"<!doctype")`. `b"<!DOCTYP"` never starts with a nine-byte string,
so **`<!DOCTYPE html>` — the form Cloudflare, Apache and nginx all emit — was
accepted**, hashed and sidecarred. So was any error page with four or more
leading whitespace bytes, because `lstrip()` ran after the read had already been
truncated. The one form it did catch, a bare `<html>`, is the least common.

Fixed by reading 64 bytes. The lesson is small and general: a guard whose window
is narrower than the token it looks for fails on exactly the inputs it was
written for, and the test that would have caught it is one line.

**A stale artefact is not an absent one.** Round three moved
`apply_cell_map.py`'s gates above its writes and printed
"`firm_cells.csv.gz` was NOT written". True, and beside the point: the previous
good run's copy was still sitting there with a plausible mtime and no verdict
inside it, and every downstream consumer reads the file rather than this
script's exit code — nothing invokes it from a runner. The failing run now
DELETES it and says so. Two related crashes on the same path: with zero occupied
cells the summary block raised `IndexError` before the gates ran at all, leaving
both artefacts stale and `passed` reading whatever the last run left.

### Fixes that were half-fixes

- **The `Content-Encoding` fix made the affected files unobtainable.** DEF-041's
  original bug reported a truncation that had not happened; round three's fix
  refused the download outright. The three Dartmouth TNIC readmes that prompted
  the entry would now abort rather than mis-report. The body is decoded, intact
  and hashable; only the byte count is meaningless. It is now filed with the
  count skipped, the structure checked, and `size_verified: false` recorded in
  the sidecar.
- **`<?xml` was in the markup-rejection list**, so any legitimate XML payload was
  refused on sight. Removed.
- **`.git` was tested with `isdir`.** In a worktree or a submodule `.git` is a
  FILE, so the gate printed "not a git repository yet" and skipped the history
  check on a repository with real history — the silent-skip class the refactor
  had just been written to close.
- **The new digest pattern matched decimal digits** and treated `user` inside
  `fetch_user_prefs.py` as the keyword, so one plausibly-named module made the
  gate permanently red against its own `manifest_scripts.csv`. It also missed an
  8-hex truncation, which is exactly as recoverable as the 12-hex one that
  caused DEF-022. Now: word-boundary keyword, at least one hex letter required,
  floor at 8.
- **Check [6] could not resolve five of the log's own entry IDs**, including
  `DEF-044` and `REV-006` — the two this round is named after. A heading naming
  several entries registered only the first, and a bold heading that wrapped
  across lines or ended in a period registered not at all. The check that
  resolves citations was never run against the file it resolves them in.
- **The test runner's source scan was anchored at column 0**, so a `def test_`
  nested in a class or a helper was defined, never collected, and never counted.
  Both directions now report, with the right diagnosis for each.
- **Check [4] hashed only `.py`.** `naics_to_icio.csv` decides every firm's
  industry, is generated, and was covered by nothing — not check [3], which
  reads only `manifest_raw_*`, and not check [4]. The four reference tables are
  now hashed alongside the code.

### Corrections written in the log and never applied to the code

DEF-044 recorded three corrections against source files and changed only the
log. `build_exhibit.py` still said 12,497 / 13,256 where the artefact says
12,501 / 13,258; `cell_map.py` still said 5,167 where the haven pool is 5,309;
`validate_cell_map.py` still said 86.7% / 64.5% where the artefact says
87.0% / 63.9%. A defect log entry is not a fix, and writing one is the easiest
possible way to feel like the fix happened.

`audit_universe.py`'s new comment managed to contradict itself inside three
lines — "deleted 121 firms … Mauritius at 124 firms would have ranked ninth" —
where 121 is the ROW contribution, 124 is a different population, and the rank
is seventh. It also credited its own docstring with naming Qatar, which
`cell_map.py` does.

### Numbers in REV-006 that were wrong

- "**1,750 of 1,906** rows can be rewritten and the suite stays green" — measured
  again: **1,894**. Only 12 rows are pinned by any assertion.
- "10 of its **28** years" in `build_exhibit.py` — the series has **29**, and two
  of the ten flagged are the provisional years the sentence is about.
- The **456**-firm inversion cohort was welded to a **53**-firm statistic. 456 is
  the count in `universe_audit_equity.json`; the 0.0% / 3.8% comes from
  `cell_map_validation.json`, where the cohort's testable subset is n=53. The
  finding stands — the assigned country receives no revenue — but "456 firms
  score 3.8%" is two populations in one sentence, which is DEF-012's defect for
  the fourth time in this log.
- REV-006 said a limit "is now stated in the function"; it was stated in the
  appendix and not in the function. It is now in the function.

### Evasions left open, deliberately

A verifier defeated the vendor-roster rule ten ways in twenty minutes: chunk the
names one dict deeper, pad each to 41 characters, put them in the keys, join
them into one string, write a `.jsonl`, hide the file in `__pycache__`. Check
[4] does not hash `.ps1`; check [5] accepts a file that prints its own PASS
lines; check [6] does not scan `.json` or `.html`.

**These are not being chased, and the reason is now written into
`check_repo.py`.** The gate defends against accidents and drift — a credential
pasted into a note, a vendor extract left in the tree, a manifest that stopped
matching, a citation that was renumbered. Every failure this repository has
actually had is in that class. It is a smoke detector, not a lock, and pretending
otherwise would be the same overclaim the whole log is about. What changed is
that the docstring says so, so nobody reads the green line as more than it is.

### Three rounds, and the rate

| round | defects found | introduced by the previous round's fixes |
|---|---|---|
| REV-005 | 20 controls that could not fail, 9 stale claims, 3 publication blockers | — |
| REV-006 | 19 wrong citations, 6 gate evasions, 13 wrong numbers | ~1/5 of REV-005's fixes |
| REV-007 | 2 broken fixes, 7 half-fixes, 4 wrong numbers | ~1/5 of REV-006's fixes |

The rate is not falling to zero and there is no reason to expect it to. What
falls is the severity: round one had a recoverable credential and a vendor data
dictionary, round three has an eight-byte read and a stale CSV. The process that
produced that decline was not care and not more review of the same kind — it was
handing a fresh reader the diff, with the fix list as claims to falsify, and
requiring verification by execution. Self-review found none of this.

---

## DEF-046 — the two largest raw inputs had no provenance record at all

Carried as an open item since REV-006 and closed here, because the point-in-time
work adds a third WRDS extract and repeating the defect three times would be a
choice rather than an oversight.

Every acquisition route in this repository writes a sidecar and a manifest row:
`download.py` for the automated fetches, `ingest_icio_manual.py` for the browser
route. The two WRDS extracts wrote a sidecar of a **different shape** —
`{fetched_at, rows, columns, source}`, with no `bytes`, no `sha256`, no `url` —
and neither called `write_manifest`. Pointed at one of them it would have raised
`KeyError: 'bytes'`.

So `universe.csv.gz` and `segments.csv.gz` — 210,432 securities and 1.39m
segment rows, the two largest inputs in the study — carried no hash and no
provenance record, while `README.md` described Phase 0 as "acquired, hashed,
manifested" and `check_repo.py` check [3] reported every manifest complete. It
was complete; it just did not cover these. The route carrying the most data
produced the least evidence, and the gate could not see the absence because it
only ever checked the manifests that existed.

**Fixed at the shared layer, not per call site.** `download.write_wrds_sidecar()`
produces a manifest-compatible sidecar for a file the module did not download,
and both extracts now call it and then `write_manifest("wrds")`. Verified
end-to-end: a synthetic extract produces a `manifest_raw_wrds.csv` row with
`bytes`, `sha256` and a `wrds://comp.security+company` pseudo-URL — a URL rather
than a blank, because the `url` column is how a reader tells one source from
another and a blank there reads as a missing field rather than as "not an HTTP
fetch".

The column list is recorded as a count plus a digest rather than reproduced,
which is DEF-023's rule applied to a second place it belongs.

**The two existing extracts were re-manifested from the files on disk**, so the
fix is real and not merely available: `universe.csv.gz` (28,215,300 bytes) and
`segments.csv.gz` (26,391,245 bytes) now carry SHA-256s and appear in
`manifest_raw_wrds.csv`, and check [3] verifies 2 of 2 against their sidecars.

One detail worth the sentence, because getting it wrong would have been the
same defect one level down: the rebuild first stamped `fetched_at` with the
time of the REBUILD, which is a provenance record quietly lying about when the
data was pulled. The timestamps now come from the files' own mtimes and carry a
`fetched_at_source` field saying so. A reconstructed field that does not admit
it is reconstructed is worse than a missing one.

---

## Phase 2b — the point-in-time firm classification, started

The README's largest disclosed exposure, now being worked rather than only
disclosed. `comp.company` and `comp.g_company` are header tables and this study
applies them to a thirty-year panel; the error correlates with survival, and
house rule 2's leakage test cannot see it because truncating returns does not
truncate a header field.

**The first probe never looked for the dated tables.** `WRDS_TABLE_PATTERNS` had
no entry for `co_hgic`, `co_industry`, `stocknames` or their global variants, so
the question "can this subscription support a point-in-time firm side at all?"
had never been asked. That is why the exposure sat unmeasured rather than
managed — not a judgement that it was acceptable, an absence of the search that
would have raised it.

Added: five new target patterns, a `WRDS_WANTED_FOR_PIT` list, and a probe
verdict that reports the answer either way. The verdict distinguishes three
states, and the middle one is the trap — a table that exists, sounds historical,
and carries no dating column is a header table wearing a history-sounding name:

```
AVAILABLE      dated table reachable, and the probe names the dating columns
FOUND, UNDATED tables exist but none carries indfrom/indthru/namedt
NOT AVAILABLE  nothing reachable - the disclosure becomes permanent
```

`src/fetch/fetch_pit_classification.py` pulls historical GICS (`co_hgic`),
historical SIC and NAICS (`co_industry`) and CRSP's dated names
(`stocknames`), and it is built around DEF-013 rather than around the happy
path:

- **`--survey` first**, always. For every candidate it reports library, rows,
  distinct keys and the true span of the dating columns, and extracts nothing.
  DEF-013 was the right table name in a current-only library — eight years of
  history instead of fifty, extract succeeded, nothing errored.
- **It refuses** any candidate whose history starts after `STUDY_START`, or that
  has fewer than 10,000 distinct keys, and prints which rule it failed.
- **It exits non-zero** when no usable table is found for a requested target,
  rather than writing a short file and letting the shortfall surface three
  phases later.

Not yet run — it needs a WRDS session. Two things follow from whatever it
returns, and they are worth stating before the answer arrives so the result is
not read selectively:

- If dated GICS is available, `apply_cell_map.py`'s cross-check becomes
  time-varying at no extra cost, which also repairs the weakest part of
  DEF-021: a static plausible-set tuned once against a 2026 classification.
- If it is not, the README's disclosure stops being provisional and the honest
  move is to say the firm side is as-of-today and that no test in this
  repository can detect the resulting look-ahead. That is a worse result and it
  is the one that has to be reported if it is what comes back.

---

## DEF-047 — the survey concluded "not a dated table" from looking for the wrong two column names

**Found by:** reading the survey's own output against its own row counts.
Nothing errored, and the script's conclusion was stated confidently.

The first `--survey` run reported:

```
[industry]
    comp.co_industry     EXISTS but carries none of ['indfrom', 'indthru'] - it is not a dated table
    comp.g_co_industry   EXISTS but carries none of ['indfrom', 'indthru'] - it is not a dated table
```

The same lines report **370,203 rows** for `co_industry` and **1,061,860** for
`g_co_industry`. Against roughly 30,000 and 90,000 firms that is about twelve
rows per firm. A header table has one. **The table plainly has history**; it is
simply keyed by something other than the two column names the spec listed — and
`survey_one` found neither, printed a verdict, and threw the column list away.

This is DEF-013's shape aimed at the script written to prevent DEF-013. There,
the right table name in a current-only library produced eight years of history
and no error. Here, the right table with the wrong two column names produced a
confident "not dated" and no error. Both are conclusions drawn from a search
that was too narrow to reach the answer, and in both cases the evidence that
would have settled it was in the same query result and discarded.

**Fixed by making the negative branch report instead of conclude.** When none of
the expected dating columns is present the survey now prints the rows-per-key
ratio, states whether that ratio is consistent with a header table, lists every
column whose name contains `date`, `dt`, `from`, `thru`, `year`, `eff`, `begin`,
`end` or `start`, and dumps the full column list. It no longer says "it is not a
dated table" — it says what it looked for, what it found, and hands the question
to a human. A script may only close a question it actually asked.

Two smaller instances of the same defect, both in the same specs:

- `crsp.msenames` was reported as missing the column `nameenddt`. That table's
  column is `nameendt` — `stocknames` uses the double-d spelling and `msenames`
  does not. One spelling in the spec, no fallback, and a real dating column
  reported absent. Both spellings are now listed.
- The `industry` spec listed two dating columns where Compustat's actual
  candidates include `datadate`, `changedate` and `year1`/`year2`. Widened.

## DEF-048 — the history floor would have refused the only dated GICS in existence

`pick()` refuses any candidate whose history starts after `STUDY_START`, on
DEF-013's reasoning: a "historical" table that begins in 2018 is the wrong
table. `comp.co_hgic` begins **1999-06-30** and `STUDY_START` is 1996-01-01, so
the gate would have refused it, found nothing usable for the `gics` target, and
exited non-zero.

**GICS did not exist before 1999.** S&P and MSCI launched it that year, and
1999-06-30 is the classification's birth, not a truncated extract. The rule was
written for a table that *should* have deeper history and applied to one that
cannot. A gate that refuses real data on a rule aimed at a different failure is
not being strict, it is being wrong — and it would have failed loudly and
convincingly, which is the worst way to be wrong.

The floor is now per target and carries its reason in the spec. Where a floor
sits later than `STUDY_START` the shortfall is not waved through: `pick()`
computes `history_gap_years`, prints which years of the study window have no
dated classification from that source, and records both in the sidecar so the
gap travels with the data instead of living in a comment.

**What this costs the study, stated now rather than discovered later.** Dated
GICS covers 1999H2 onward. The study window opens in 1996. So roughly
**three and a half years — 1996 to mid-1999 — cannot have a point-in-time GICS
from any source**, because the classification did not exist. For those years the
options are header GICS (the leak this whole phase is about), a different
classification, or starting the GICS-dependent analysis in 1999H2 and saying so.
That is a genuine limit of the data and not a defect to be fixed.

## What the survey established

| target | verdict | detail |
|---|---|---|
| **GICS** | **AVAILABLE, dated** | `comp.g_co_hgic` — 89,554 rows, **64,036 gvkeys**, 1999-06-30 to 2026-08-20, `indfrom`/`indthru`. The global table carries **twice** the firm coverage of `comp.co_hgic` (32,012) over the same window, which matters for a global study and is why `pick()` now ranks on distinct keys rather than row count. |
| **SIC / NAICS** | **UNRESOLVED** | `co_industry` has history — twelve rows per firm — but is keyed by something the first spec did not name. Re-survey required. |
| **CRSP names** | **AVAILABLE, dated** | `crsp.stocknames` — 83,280 rows, 38,872 permnos, **1925-12-31 to 2024-12-31**, `namedt`/`nameenddt`. Deep history, US only, and the natural cross-check on everything above. |
| `comp.co_hgicind` | absent | harmless; it was a candidate, not a requirement |

So the honest position after one survey: **the point-in-time firm side is
achievable from 1999H2 for GICS and from 1925 for CRSP-side SIC and exchange,
and the Compustat SIC/NAICS route is not yet answered because the script asked
the wrong question.** The README's disclosure stands for 1996–1999 regardless.

---

## DEF-049 — the same defect as DEF-047, in the branch DEF-047 did not touch

DEF-047 fixed the case where no dating column is found: the survey now reports
the rows-per-key ratio and dumps every column rather than concluding "not
dated". It left the mirror image untouched. When a dating column *was* found,
the survey printed rows, keys, span and a list of **absent** columns — and never
said what the table actually carries.

So `co_industry` came back looking like a find:

```
comp.co_industry   372,777 rows   34,473 gvkeys   1950-12-31 to 2026-06-30
    wanted columns absent: ['indfrom','indthru','changedate','sic','naics', ...]
```

Dated, deep, 1950 — and the fact that it holds neither `sic` nor `naics` was
recoverable only by diffing an eleven-item absent-list against the spec by eye.
It is **industry-specific financial items** — the bank, utility and insurance
supplementary schedules — not industry classification. The name misled me, and
the output did nothing to correct it.

Two lines added: `carries:` alongside `absent:`, and an explicit refusal when a
table has a dating column but no payload column at all. Fixing one branch of a
symmetric defect and shipping is its own recurring shape in this log.

---

## DEF-050 / DEF-051 — the variation check paid for itself on its first run, twice

The check added in this round asks, per column, how many keys ever change value.
Its purpose was to catch a dated table whose columns are back-filled. It caught
that, and an unrelated extraction trap, in the same output.

```
comp.g_funda   1,090,193 rows   62,615 gvkeys   1987-06-30 .. 2026-06-30
  sich     8,846 of 61,591 change (14.4%)   VARIES
  naicsh  16,398 of 61,421 change (26.7%)   VARIES
  fic          0 of 62,615 change ( 0.0%)   CONSTANT
  loc          0 of 62,615 change ( 0.0%)   CONSTANT

comp.funda       941,833 rows   47,200 gvkeys   1950-06-30 .. 2026-07-31
  sich     6,655 of 28,268 change (23.5%)   VARIES
  naicsh   8,492 of 33,908 change (25.0%)   VARIES
  fic          0 of 47,200 change ( 0.0%)   CONSTANT
```

### DEF-051 — the country half cannot be fixed, and the zero is the proof

`sich` and `naicsh` are genuinely per-fiscal-year: between 14% and 27% of firms
change industry code over their life, which is the right order for real
reclassification. **The point-in-time industry route works.**

`fic` and `loc` are **exactly zero**. Not "few" — 0 of 62,615 gvkeys over 39
years, and 0 of 47,200 over 76. That perfect zero is more informative than any
non-zero would have been: real country-of-incorporation data must show
redomiciliations, and the 1997–2016 inversion wave alone moved dozens of large
firms. A column that never changes across four decades is not a column that
records history. It is today's value stamped onto every historical row.

**So the country half of the point-in-time problem is not solvable from
Compustat fundamentals.** The 456 firms DEF-031 tagged `incorporation_hq_elsewhere`
— Medtronic, Eaton, Accenture, Johnson Controls — cannot be dated. `fic` says
`IRL` for 1995 as confidently as for 2025.

`fic` and `loc` are therefore **deliberately not requested** by the extractor.
Pulling them would produce a file that looks point-in-time, is named
point-in-time, and is not — worse than not having it, because the study would
carry a look-ahead while believing it had removed one. `pick()` now refuses
outright any candidate whose payload columns are all constant, and the
per-column variation travels into the sidecar so a later reader cannot mistake a
back-filled column for a dated one.

**What this settles about the study.** Point-in-time industry: yes, 1987 onward
globally. Point-in-time GICS: yes, 1999H2 onward. Point-in-time country:
**no, not from this source, at any date.** The README's disclosure survives in
reduced form and is now specific rather than general — and being specific, it
points at the mitigation that is actually available: country changes have to be
detected, not looked up. Segment revenue geography and the DEF-031 inversion tag
are what remain.

### DEF-050 — and a silent 2-3x duplication, found as a side effect

In the same output:

```
  datafmt  31,520 of 47,200 NA gvkeys change (66.8%)
  indfmt    3,366 of 47,200 change (7.1%)
```

Two thirds of firms "changing" data format is not firms changing anything. It is
`funda` holding several rows per gvkey-datadate — `INDL`/`FS` by industry
format, `STD`/`SUMM_STD`/`HIST_STD` by data format. Extracting without the
standard filter returns two to three duplicate rows per firm-year, silently,
and every downstream count would have been inflated by a factor nobody chose.

The extractor now carries `indfmt = 'INDL' AND datafmt = 'STD' AND consol = 'C'
AND popsrc IN ('D','I')`, recorded in the sidecar as `where`.

Worth noting how this was found: not by knowing Compustat's schema, and not by
reading documentation. A diagnostic written to answer one question — is this
column back-filled? — answered a second question nobody had asked, because
"share of keys whose value changes" is a statistic that means something
different, and equally useful, when the answer is *too high* rather than too
low. Cheap general diagnostics beat targeted ones, and this is the argument for
them.

---

## DEF-052 — the extract silently covered a third of the universe, and the rule that did it was the one DEF-048 had just corrected

`pick()` ranks candidates by `(earliest history, most keys, most rows)`. For the
`history` target:

```
comp.g_funda   62,615 gvkeys   1987-06-30 ..    <- GLOBAL
comp.funda     47,200 gvkeys   1950-06-30 ..    <- NORTH AMERICA ONLY   <- chosen
```

1950 beats 1987 on the first sort key and the second never runs. The extract
succeeded, wrote 600,079 rows, printed `extracted`, and exited 0.

Measured against `universe.csv.gz`:

```
universe (common equity):        114,450 gvkeys
covered by the NA-only extract:   36,739  (32.1%)
MISSING:                          77,711 firms
```

**Every non-North-American firm was dropped from the industry classification of
a study whose entire subject is global production linkage.** Nothing errored,
nothing warned, and the file is the right shape.

**The rule is right and was applied to the wrong situation.** Earliest history
wins is correct when two candidates cover the SAME universe and one is
truncated — that is precisely DEF-013, the right table name in a current-only
library. It is wrong when the candidates cover DIFFERENT universes, where the
answer is not "the better one" but "both".

That is, exactly, DEF-048: *a floor written for one failure, applied to a
different one*. I wrote the DEF-048 comment into this file in this session, four
lines above the sort that repeated it. Recognising a defect class and writing it
down does not immunise the next function against it, and this is the cleanest
demonstration of that in the log.

`fetch_universe.py` had the answer and I did not look. It fetches **both arms**
and concatenates — the whole reason the universe is 114,450 rather than 47,200.
A new module reached for the same data and re-derived a worse rule.

**Fixed three ways, because one was not enough:**

1. `union_arms` on the targets whose candidates span universes (`history`,
   `gics`). `pick_arms()` deduplicates by TABLE — `comp.funda` and
   `comp_na_daily_all.funda` are one table reached two ways — and keeps every
   distinct table, extracting and unioning them with a `_source` column so the
   arm each row came from travels with it.
2. Overlapping arms are deduplicated on key + date with the first arm kept, and
   the count of dropped rows is printed rather than absorbed.
3. **A coverage gate**, which is the part that generalises. After extraction the
   module reads `universe.csv.gz`, reports how many common-equity firms the
   result actually reaches, and FAILS below 50%. That check is one line of
   intent — *did this reach the population the study is about* — and it would
   have caught this defect, DEF-013, and any future variant, without anyone
   needing to anticipate the mechanism.

**The lesson, and it is not "be careful with sort keys".** Two of the three
fixes above are specific to this defect and will not catch the next one. The
third asks a question about the OUTCOME rather than the mechanism, and that is
the only kind of check that survives contact with a failure nobody predicted.
The same shape as the ICIO tail statistic: the medians ask "is the parse right
in the way I expected it to be wrong", the tail asks "is anything badly wrong
anywhere", and only the second one found DEF-025.

**Also confirmed in the same run.** The standard Compustat filter added in
DEF-050 removed 941,833 → 600,079 rows, 36%. That is the duplicate firm-year
inflation, measured: without it, every downstream count would have been
1.57× too large.

---

## DEF-053 — an arm returned zero rows, and the gate built to catch exactly that reported 90.6%

Two defects in one run, and the second is the serious one.

### The filter did not annihilate duplicates, it annihilated an arm

DEF-050 added the standard Compustat format filter to stop `funda` returning two
to three rows per firm-year. DEF-052 then made the extract pull both arms. The
filter was a literal WHERE string, and it was applied to both:

```
comp.funda    WHERE indfmt='INDL' AND datafmt='STD' AND consol='C' AND popsrc IN ('D','I')
              -> 600,079 rows
comp.g_funda  same WHERE
              -> 0 rows
```

Compustat Global does not use North America's format codes. **The survey had
already said so and I did not read my own output:** in `g_funda`, `datafmt` and
`popsrc` each showed *0 of 62,615 gvkeys changing* — one constant value across
the entire table. If that value is not `STD`, the filter matches nothing. The
information needed to predict this was printed on screen two runs earlier.

An arm going to zero is not a filter working. It is a filter that does not apply.
Nothing said so: `pd.concat` swallowed the empty frame and the only complaint
was a pandas `FutureWarning` about dtypes.

**Fixed by making the filter a question rather than an assertion.** It is now a
column → acceptable-values map. Each arm is asked `SELECT DISTINCT` on each
filter column, the WHERE is built from the intersection with what that arm
actually contains, and an empty intersection fails loudly while printing the
arm's real values. A column whose values are already unique needs no clause and
gets none. Separately, **an arm returning 0 rows from a table with 1,090,193 is
now a failure**, not an empty contribution.

### And the gate that should have caught it passed at 90.6%

`coverage_report` unioned gvkeys across **all three targets** before measuring:

```
COVERAGE
    coverage: 103,672 of 114,450 common-equity firms (90.6%); 10,778 not classified
```

`gics` carries roughly 90,000 gvkeys and dragged the total over the 50% floor,
while `history` — the only broken target — reached 46,811 of 114,450, or
**40.9%**. The gate passed, the run exited 0, and the repository check printed
`all checks passed - safe to commit`.

**This is DEF-025's lesson for the third time in this project.** There, every
enforced threshold in the ICIO gate was a median, and a defect confined to a
minority of rows was invisible to all of them; the fix was a tail statistic that
asks whether *anything* is badly wrong rather than whether the *typical* case is
fine. Here, a coverage statistic computed on the union could not see one
component at 41% because the others were healthy.

The uncomfortable part is the timing. I wrote this gate one step earlier, in
DEF-052, specifically to catch a coverage failure — and wrote it in the
aggregating form that cannot catch a per-component one. Coverage is now reported
and gated **per target**, with a line each.

**The rule, stated because three instances is a pattern and not bad luck:** a
gate that aggregates before it compares can only see failures that move the
aggregate. If the thing being protected has parts, the gate has to have parts.

### One thing that went right

The GICS union worked and reported its own seam: `co_hgic` (45,836 rows) plus
`g_co_hgic` (89,554) gave 131,054 after dropping 4,336 overlapping
`gvkey+indfrom+indthru` rows. Dropping a duplicate silently prefers one vendor
arm over the other, so the extractor now also counts how many overlapping keys
**disagree** on the payload columns, and prints it. A seam nobody measures is a
choice nobody made.

---

## DEF-054 — an edit deleted a function, and every gate in the repository passed

Fixing DEF-053 needed two changes in `fetch_pit_classification.py`: a new
`build_filter()` and a rewritten `coverage_report()`. Both were applied by
slicing the source between two anchors and substituting. The second slice ran
from `def coverage_report(` to `def extract(` — and `build_filter` had just been
inserted between them.

It was deleted. The file remained valid Python.

```
File "...fetch_pit_classification.py", line 423, in extract
    where = build_filter(db, c["library"], c["table"],
NameError: name 'build_filter' is not defined
```

**Everything passed.** `ast.parse` passed, because a missing name is a runtime
error and not a syntax error. `check_repo.py` passed all six checks. The test
suite passed 29/29, because nothing in it imports this module. The failure
surfaced when a person opened a WRDS session, waited through a four-table
survey, and hit it at the first extract.

That is the most expensive possible place to find it: the feedback loop for this
module is a human running PowerShell against a remote database, and this is the
second run in a row spent on a defect rather than on data.

**Check [7], static analysis.** Undefined names now fail the gate. Nothing
imports `src/` modules to check them — most import `wrds` or `pandas`, and an
ImportError in a bare container would be indistinguishable from a real defect —
so it is a static pass over the AST via pyflakes, which costs nothing and
catches the whole class. Result on the current tree: 23 files, no undefined
names, 15 advisory findings printed but not failed.

Two deliberate choices in how it fails:

- **Only undefined names and syntax errors fail.** Unused imports and
  placeholder-free f-strings are printed as advisory. A lint gate that fails the
  build on an unused import gets disabled within a week, and then catches
  nothing — which is DEF-024's lesson about checks that are reported as coverage
  arriving from the opposite direction.
- **A missing pyflakes is a FAILURE, not a skip.** Same rule as check [1]'s
  missing username: a check that cannot run must say so rather than pass. It is
  in `requirements.txt`.

**The wider point about how these edits are made.** Anchor-based slicing of
source files is fast and it has now cost two defects in this session — DEF-047's
narrow column spec was written the same way, and this. The failure mode is
specific: replacing a *region* rather than a *statement* silently absorbs
anything that moved into that region since the anchors were chosen. The check
above does not stop that happening; it stops it reaching a human.

---

## Phase 2b result — the point-in-time classification is extracted, and the filter discovery worked

Third run, clean. What the per-arm filter discovery found is worth recording,
because it is the direct evidence for DEF-053:

```
comp.funda     datafmt: keeping ['STD'] of ['PRE_AMENDS','PRE_AMENDSS','STD','SUMM_STD']
               consol:  keeping ['C']   of ['C','D','P','R']
               popsrc:  only ['D'] present, no filter needed
               -> 600,079 rows

comp.g_funda   datafmt: only ['HIST_STD'] present, no filter needed
               consol:  keeping ['C']   of ['C','N']
               popsrc:  only ['I'] present, no filter needed
               -> 833,297 rows
```

**`g_funda.datafmt` is `HIST_STD` and nothing else.** The literal
`datafmt = 'STD'` copied from the North American convention could only ever have
matched zero rows, which is exactly what it did. The discovered filter also
avoids two useless clauses — `popsrc` is single-valued in both arms — so it is
shorter as well as correct.

### What is on disk

| file | rows | keys | span | payload |
|---|---|---|---|---|
| `pit_history.csv.gz` | 1,418,453 | 96,409 gvkeys | 1950–2026 | `naicsh` 1,074,322 non-null; `sich` 1,020,932 |
| `pit_gics.csv.gz` | 131,054 | 93,214 gvkeys | 1999–2026 | `gsector` on every row |
| `pit_crsp_names.csv.gz` | 83,280 | 38,872 permnos | 1925–2024 | `siccd` on every row |

Per-target coverage against the 114,450-firm common-equity universe:
**history 75.4%, gics 80.1%.** Both above the 50% floor, and both reported
separately — the aggregate that hid DEF-053 is gone.

### OPEN — the arms disagree on 16% of their overlap and NA wins by position

```
history: arms overlap 14,923 gvkey+datadate rows; 2,371 disagree on sich/naicsh
gics:    arms overlap  4,336 gvkey+indfrom+indthru rows; 0 disagree
```

GICS is consistent across arms, which is reassuring and expected — one vendor,
one classification. **`sich`/`naicsh` are not: 2,371 of 14,923 overlapping
firm-years, 15.9%, carry different codes in `funda` than in `g_funda`.**

The deduplication keeps the first arm, which is `comp.funda`, North America.
That is a real choice about which vendor arm to believe, and it is currently
being made by list order rather than by argument. It is logged rather than
resolved, because the honest options need evidence this run does not have:
prefer NA (Compustat's primary coverage for those firms), prefer the arm whose
code is non-null, prefer the more recent vintage, or carry both and treat the
disagreement as the industry-route sensitivity measure the repository has wanted
since DEF-017.

The last option is the interesting one. This repository has been missing a
genuine second route into industry ever since the two Census files turned out to
be one table twice, and the GICS cross-check that stood in for it is a tripwire
tuned in-sample (DEF-021). **A 15.9% inter-arm disagreement on the same firm-year
is not a defect to be resolved away — it is a measurement of how much the
industry code depends on which vendor file you read.** That is exactly the
quantity a sensitivity measure is supposed to report.

Nothing downstream should use `pit_history.csv.gz` until this is decided, and
the decision belongs with a look at what the disagreements actually are.

### Also open

- `crsp_names` is keyed on `permno` and its coverage cannot be measured against
  a gvkey universe until the CCM link is built. The coverage report says so
  rather than scoring it or skipping it silently.
- `src/linkage/build_pit_panel.py` does not exist, and the extractor's last line
  points at it. A dangling next-step instruction is a small thing that becomes a
  wrong turn for whoever reads it in three months.

---

## Phase 2b RESULT — the look-ahead is measured, and the survivorship mechanism is confirmed directly

`build_pit_panel.py` builds a firm-year industry panel from the dated sources
and compares it, year by year, against the static header assignment
`apply_cell_map.py` produces. 1,851,427 firm-years, 1996–2024. (This entry
said 1,845,000; the artefact, `results/pit_panel.json`, and this log's own
later entries all say 1,851,427. Corrected DEF-093.)

**The as-of rule is deliberately conservative.** `naicsh` for fiscal year Y sits
on the fiscal-year-Y record, which is not public until the filing lands. So the
classification in force for calendar year Y is the most recent observation with
`datadate <= (Y-1)-12-31`, carried forward but never backward. Before a firm's
first observation there is no point-in-time answer and none is invented;
those firm-years are reported as `no_pit_code` rather than back-filled, because
back-filling would reintroduce precisely the defect the module exists to remove.

`map_naics()` is a deliberate duplicate of `apply_cell_map.map_industry()`. If
the two diverged, this comparison would be measuring the difference between two
mapping functions rather than between two vintages of the same data, and would
overstate the look-ahead while looking like a finding.

### The headline

```
comparable firm-years: 1,011,909
agree:                   972,897  (96.1%)
DISAGREE:                 39,012  ( 3.9%)
```

**3.9% of firm-years are assigned a different ICIO industry by the header than
by the dated code.** That is the look-ahead the README has been disclosing,
now a number.

### And it is not flat in time

```
1996   8.7%      2008   4.8%      2020   1.9%
2000   7.8%      2012   3.7%      2024   0.9%
2004   6.9%      2016   2.4%
```

Monotone, rising as you go back. Today's header is right for today (0.9%) and
progressively wrong the further back it is applied (8.7%). A study that used the
static map and reported results by sub-period would have a data-quality gradient
running through its whole sample, aligned with time.

### The survivorship test, which is the part worth having

The trend above is *consistent* with survivorship but does not isolate it: codes
also drift simply because more time has elapsed. The sharp test splits
firm-years, **at the same calendar year**, by whether the firm was still being
updated at the end of the sample.

The prediction is specific. Compustat freezes a dead firm's header at its last
update, so for a firm that vanished in 2003 the header IS roughly its 2003
answer and the static map is nearly right for it. A survivor's header is 2026
and is wrong for 2003. So survivors must disagree far more than exits *at the
same date*, and the exits' rate must stay low all the way back.

```
year          survivors            exits
1996     425/2,590  = 16.4%    812/11,627 =  7.0%
2000     753/4,658  = 16.2%    876/16,101 =  5.4%
2004   1,054/7,174  = 14.7%    731/18,590 =  3.9%
2008   1,181/12,755 =  9.3%    494/21,871 =  2.3%
2012   1,103/16,282 =  6.8%    375/23,698 =  1.6%
2016     855/19,754 =  4.3%    233/24,785 =  0.9%
2020     704/21,493 =  3.3%    162/24,844 =  0.7%
2024     330/25,863 =  1.3%    149/24,834 =  0.6%
ALL   24,881/399,347 = 6.2%  14,131/612,562 = 2.3%
```

**Confirmed, and the shape is close to the predicted one.** Survivors are
misclassified 2.7× as often overall, and the gap is wider in every earlier
column than in 2024 — 2.3× in 1996, 3.7× in 2004, 4.3× in 2012 against 2.1× in
2024, peaking at 5.0× in 2020. The exits' rate stays under 7% throughout and falls to 0.6% — their
header never moved on, so it is close to right for the years they were alive.

*(This read "the gap widens going back" above the three ratios that refute it:
4.3 → 3.8 → 2.3 going back is the gap NARROWING over that span. Across the
full eight-column table the ratio peaks in **2020** at 5.0× and falls to 2.1×
in 2024; measured in percentage points rather than as a ratio it peaks in
2004. What the table supports is that every earlier column is worse than the
last one, which is enough for the argument below and is what README.md now
says of its own four-column subset. A summary sentence contradicted by the
numbers printed underneath it, which is the shape REV-012 §11 is about, found
in a sentence four rounds older than that section — and then rewritten wrongly
twice in the same round, first as "peaks in 2012" (true of the four columns
README quotes, false of the eight this table prints) and then as "1996 is the
smallest of the four" (2024's 2.1× is smaller, which the sentence it annotates
requires). The third version states which table it is talking about, because
the first two did not and that is the whole error. REV-012.)*

This is the structure that manufactures spurious cross-sectional signal. The
measurement error is not noise: it is systematically larger for the firms that
survived, and survival is correlated with returns. A momentum or linkage signal
built on the static map would be contaminated by a variable that predicts
performance by construction, worst in the early sample where the cross-section
is thinnest.

### What it does not settle

- 625,112 firm-years have neither a static nor a dated industry, and 141,723
  have only the static one. Coverage of the panel is a separate problem from
  the accuracy of the part that is covered, and nothing here improves it.
- The comparison is NAICS-derived on both sides. It measures vintage drift in
  one classification, not whether that classification is right.
- **The country half is untouched and unfixable** (DEF-051). Everything above is
  about industry. A firm that inverted to Ireland in 2015 is still Irish in 1996
  in every file this repository holds.
- The 15.9% inter-arm disagreement on `sich`/`naicsh` is still resolved by list
  order. It is a different question from this one and remains open.

---

## DEF-055 — a hand-maintained count went stale three times, so it is now asserted

One paragraph of `PROPOSAL.md` states what the repository contains. Its history:

- **REV-002** flagged it: it described a layout "of which half did not exist".
- **REV-006** found it still wrong — `src/segments/` listed as 2 modules when it
  held 3, `results/` as 11 when it held 19.
- **REV-005** rewrote it, dated the rewrite, and said so in the text.
- **Within a day** it was wrong again: `src/fetch/` 9 → 10, `src/linkage/` 7 → 8,
  `results/` 19 → 20, tests 28 → 29.

Every one of those numbers was correct when written. Nobody was careless; the
repository simply kept moving, which is what a repository under construction
does. Three failures of the same paragraph is not a discipline problem, it is a
design problem: **a number that must be hand-maintained will drift, and the
remedy is not to be more careful.**

Two honest options: stop writing the counts down, or make them checkable. Check
[8] takes the second. It parses `` `src/fetch/` (10 modules) ``,
`` `results/` (20 artefacts) `` and `(29 tests)` out of README and PROPOSAL and
compares each against the filesystem. Six lines, and the paragraph can now go
stale exactly once before the gate says so.

This is the same move as every other check here — turn a claim in prose into an
assertion — applied to the most boring possible claim, which is where it had
been failing repeatedly precisely because it looked too trivial to guard.

### Also fixed in this pass

- **pyflakes is at zero findings.** Fifteen advisories cleared: unused `json`
  and `datetime` imports left behind by the DEF-046 sidecar retrofit, nine
  f-strings with no placeholders, an unused local, and a duplicated import in
  the test file. Worth one note on how it went: deleting the unused local
  `sh_all` removed the only statement inside an `if`, and `validate_cell_map.py`
  stopped parsing. The static check caught it in the same run that created it,
  which is the whole argument for having added it.
- **`results/universe_audit.json` moved to `_to_delete/`.** It was produced by a
  stray run of `audit_universe.py` without `--equity-only`, is cited by nothing,
  and sat next to `universe_audit_equity.json`, which is the artefact every
  document actually references. Two files one flag apart, one of them real.
- **`build_pit_panel.py` is now step [4/8] of `run_pit.ps1`.** It existed, produced
  the phase's headline result, and no runner invoked it — the same gap REV-007
  logged for `check_repo.py` and `apply_cell_map.py`.
- **`industry_items` no longer runs by default.** `co_industry` was checked and
  carries no classification codes (DEF-049); keeping it in the survey printed
  two expected refusals every run. Noise in a diagnostic teaches the reader to
  skim it, and the survey is the one output here that must be read.

---

## DEF-056 — the survey tool would have lied about why it failed

`fetch_concordance.inspect()` exists so the builder is written against the real
sheet layout instead of an assumed one — the direct lesson of DEF-047 and
DEF-049. It calls `openpyxl`, which reads `.xlsx` and **not** legacy `.xls`, and
on failure printed:

```
cannot open as xlsx: InvalidFileException - the download may be an HTML error page
```

Three of the four Census files in the new SIC chain are `.xls`. Every one would
have produced that message on a perfectly good download, and the message names
the wrong cause: it points at a corrupted or blocked fetch, which is the thing
`download.py` was hardened against in DEF-039 and would have sent me hunting
there.

**A diagnostic that misreports WHY it failed is worse than one that fails**,
because the reader acts on the stated reason. This one had a plausible,
specific, and wrong explanation ready to go.

Fixed before it ran: format detected from the magic bytes, `.xlsx` through
openpyxl, `.xls` through xlrd, an actual HTML body reported as an HTML body, and
a missing reader reported as **"the FILE IS FINE; this is a reader limitation,
not a bad download"** rather than as a suspect download. `xlrd` added to
requirements.

Caught by asking what the tool would print for the files about to be fetched,
before fetching them — which is the same "read your own output" discipline that
DEF-053 was lost for want of.

---

## DEF-057 — "unverifiable means refuse" was right, and the definition of verifiable was too narrow

DEF-038 closed a real hole: a body with no `Content-Length` was filed, hashed,
and skipped forever after, because its hash matched its own record of itself. It
made a missing `Content-Length` a hard failure.

That rule then refused four legitimate US Census files:

```
[FAIL] 1987_SIC_to_2002_NAICS.xls: the server sent no Content-Length, so the
       download cannot be verified. Refusing to file 406,016 unverifiable bytes.
```

Census serves them with chunked transfer encoding. The files are fine. This is
**a rule written for one failure applied to a different one for the third time**
in this project — DEF-048 (a history floor aimed at truncated tables, applied to
a classification that did not exist yet), DEF-052 (earliest-history-wins aimed at
truncation, applied to two different universes), and now this.

**The error was in what "verifiable" was taken to mean.** A byte count only
proves the server and the client agree about length. What DEF-038 actually
protects against is a TRUNCATED body reaching disk — and a full archive CRC, or
a successful `.xls` parse, detects truncation *directly*. Those are stronger
checks than the one being insisted on.

So `_verify_shape()` now returns what it managed to establish, and the rule is:

| Content-Length | structural check | outcome |
|---|---|---|
| present | any | size compared as before |
| absent | archive CRC verified, or xls parsed | **accepted**, `size_verified: false` recorded |
| absent | magic bytes only, or none | refused — nothing can vouch for it |

Verified against a local server, including the case that matters:

```
chunked, valid zip        ACCEPTED  1,108 bytes
chunked, plain text       refused - no strong structural check
chunked, TRUNCATED zip    refused - archive unreadable: BadZipFile
```

The third line is the point. Relaxing the byte-count rule did not reopen
DEF-038, because the replacement catches truncation by reading the file rather
than by trusting a header. `.xls` gets a real parse through xlrd for the same
reason — magic bytes alone would pass a half-downloaded OLE file.

`structural_check` joins `size_verified` in every sidecar, so which of the two
routes vouched for a given file travels with it instead of being reconstructable
only from the code of the day.

**The recurring shape, now three for three.** Each of these rules was correct,
well-argued, and written in response to a real defect. Each then failed on the
first input that shared the surface feature and not the underlying problem. The
common tell is a rule phrased as a *proxy* — "no Content-Length", "history
starts too late", "fewer keys" — rather than as the thing actually being
prevented. A proxy cannot know when it has stopped standing for its referent.

---

## DEF-058 — the leading zero again, in a fourth file, in the same industries

DEF-018 was ISIC codes stored as integers, losing the zero on divisions 01–09 —
agriculture, forestry, fishing and all five mining divisions. The Census SIC
concordance does the same thing:

```
1987_SIC_to_2002_NAICS.xls   from-code widths: {3: 89, 4: 2,075}
```

SIC has **no three-digit codes**. Those 89 are 0111 through 0999: agriculture,
forestry and fishing. Read as three digits they would have been truncated or
mismatched, and the head of the production network would have been wrong in the
second route exactly as it was in the first.

Two differences from DEF-018 worth recording, because they change the fix:

- **The rule here is unambiguous.** ISIC has both 3-digit groups and 4-digit
  classes, so the intended width had to be read out of the cell's number format.
  SIC is always four digits, so `sic4()` asserts it rather than inferring it.
- **The float trap is new.** `xlrd` returns every numeric cell as a float, so
  SIC 0111 arrives as `111.0` and NAICS 111110 as `111110.0`. Stripping
  non-digits from the string gives `"1110"` and `"1111400"` — the decimal
  point's trailing zero silently becomes part of the code. It has to go through
  `int` first. A naive digit-strip would have produced plausible, wrong,
  four- and seven-digit codes rather than an error.

I went looking for this one because DEF-018 had happened. That is the only
reason it was caught before the data was built on.

---

## DEF-059 — the second route exists, and it does not test what it looks like it tests

`build_sic_map.py` walks the published Census chain
`1987 SIC → NAICS 2002 → 2007 → 2012 → 2017` and joins it to the ISIC map
already here. **Zero attrition through all four hops** — 1,004 SIC codes in,
1,004 out — with 80.2% resolving to a single ICIO industry, 9.2% refused as
ambiguous and 10.7% unmapped.

Applied to the firm-year panel, on the 547,922 firm-years where both routes
resolve:

```
agree      542,592   99.0%
DISAGREE     5,330    1.0%
```

**This is the industry sensitivity measure DEF-017 promised and never
delivered.** `sich` and `naicsh` are two classifications of the same firm on the
same fiscal-year record, reached by different concordances — not one table
compared with itself.

### Two things checked before believing it

**Is 99% just coarseness?** ICIO has 50 industries and the firm distribution is
concentrated — C26 alone is 15.4%. If the map were coarse enough, everything
would agree by default, which is DEF-017's tautology in different clothes. The
null is each route drawing independently from its own observed marginal:

```
observed agreement   99.0%
chance agreement      7.9%
-> 12.5x better than chance, across 46 of 50 ICIO industries
```

Real, and by a wide margin.

**What it cannot test, stated in the code and the artefact.** Both routes
converge through the SAME `NAICS 2017 → ISIC → ICIO` map. An error in that map
moves both answers identically and cancels. So this validates Compustat's two
classifications of a firm-year, and the four-hop SIC → NAICS chain — and says
**nothing** about whether NAICS 2017 → ICIO is right.

That is a smaller claim than "the industry mapping is 99% validated", which is
what a reader would take from the headline number if the shared tail were not
called out. DEF-017 happened because two sources were assumed independent
without checking; the check here is the same one, run before the claim rather
than after.

### The disagreements are interpretable

```
Q | K            370    health services vs financial - managed care
K | N            175    financial vs administrative services
G | C26          162    wholesale vs computer/electronic manufacture
J58T60 | J62_63  141    publishing vs software - the DEF-021 boundary again
```

Every large class is a known classification boundary rather than a mapping
error, and `J58T60 | J62_63` is the same publishing-versus-software line that
dominated the GICS contradictions. Two independent measurement systems flagging
the same boundary is what a working sensitivity measure looks like.

---

## Phase 2b complete — the cell map is per year, and the cross-section is thinner than one number showed

`build_cell_panel.py` joins the point-in-time industry panel to the static
country assignment and emits `firm_cell_year.csv.gz` — 1,851,427 firm-years.
`apply_cell_map.py` is kept as the static baseline, because the comparison
between them is the measurement.

### The design decision that mattered

75.4% of the universe has a dated industry. For the rest the tempting move is to
fall back to the header: it costs nothing and coverage looks better.

**It is not done, and this is the whole point of the module.** The header is the
value this phase exists to remove, and its error is 2.7× larger for survivors.
Substituting it silently would reintroduce the leak *into the artefact named for
having removed it*, and no downstream consumer could tell which rows were which.

So `industry` carries the point-in-time value only, `industry_static` sits
beside it untouched, and `industry_basis` says why the first is empty when it
is. A study wanting the fallback opts in explicitly, in code a reader can see,
and reports the two coverage numbers separately. Refusing to choose on the
user's behalf is the design, not an omission.

`country_is_point_in_time` is a literal `0` on every row. It is not a bug and
the column exists so that nobody has to remember DEF-051 to know it.

### What per-year occupancy shows that one number hid

```
year    placed   cells  occupancy  singletons
1996    15,144     809     20.2%      36.7%
2004    27,337   1,419     35.5%      26.7%
2012    41,359   1,954     48.9%      24.3%
2024    50,382   2,066     51.6%      23.0%

cells with >=2 firms in >=6 years: 1,568 of 4,000 (39.2%)
```

The static map reported **2,208 of 4,000 cells occupied, 55.2%**, as a single
figure for the whole sample. Per year it runs from **809 cells in 1996 to 2,066
in 2024** — a 2.5× change in exactly the quantity that determines the study's
cross-sectional power, invisible in the pooled number.

And the pooled figure is optimistic in a second way: a cell occupied *at some
point* is not a cell that can carry a signal. Requiring two or more firms for
six or more years leaves **1,568 cells, 39.2%**. That is the real denominator
for anything cross-sectional, and it is the number the study has to design
around rather than the 55.2% it has been quoting.

Neither of these is a defect — the static number was correctly computed and
correctly described. They are things a per-year map can see and a
one-cell-forever map structurally cannot, which is the argument for having built
it.

### Tests

Five added, 34 total. Four of them guard the new modules — `sic4` padding, the
xlrd float trap, the artefact-level SIC map, and the SIC major-group fallback —
and the fifth is the one worth naming:
`test_the_two_industry_routes_use_the_same_naics_router` asserts that
`build_pit_panel.map_naics` and `apply_cell_map.map_industry` return identical
answers across nine probe codes and load identical maps. They are deliberate
duplicates; if they drift, the headline 3.9% look-ahead silently becomes a
measurement of the gap between two functions instead of between two vintages,
and would still look like a finding.

---

## DEF-060 — 39.5% of North American security-months have no total return factor

The return survey ran the real month-end query against 2015 before any of the
sixty extract queries. Three of its four checks came back clean, and the fourth
did not:

```
[glb] 531,609 security-months, 46,424 securities
      prccd 0.0%  ajexdi 0.0%  trfd 0.0%  curcdd 0.0%
      >1 trading currency: 18 (0.04%)
      months per security: median 12, max 12

[na]  234,875 security-months, 21,732 securities
      prccd 0.0%  ajexdi 0.0%  trfd 39.5%  curcdd 0.0%
      >1 trading currency: 0
      months per security: median 12, max 12
```

**The month-end aggregation works** — median and max both 12 across 68,000
securities, which is the one thing that had to be true before pulling 475m rows
through a `DISTINCT ON`. And the global arm is clean on every field.

**`trfd` is null on 39.5% of North American security-months.** `trfd` is the
total return factor; without it the calculation yields a PRICE return. Those are
different series with the same column name, and for a study whose dependent
variable is returns, silently mixing them across 40% of the US sample is not a
data-quality footnote — it is the dependent variable being wrong for two fifths
of the largest market in the universe.

Nothing would have raised. `prccd / ajexdi` still computes; the number is just
missing its dividends.

### The headline rate decides nothing

39.5% is either "two fifths of the study universe has no total return" or "the
missing ones are preferred stock, units and warrants that `tpci == '0'` already
excludes". Those call for completely different responses, and the difference is
one `groupby`. The survey now breaks the nulls down by issue type (`tpci`),
security status (`secstat`) and exchange, and reports the rate **restricted to
common equity** — which is the population this study actually uses.

That is the DEF-053 lesson applied before the fact rather than after: a rate
computed over the wrong denominator was what made a broken arm look like a
healthy 90.6%.

### The design question this raises, unresolved until the breakdown lands

CRSP is the alternative for the US arm and is strictly better on both counts
that matter here: `crsp.msf.ret` is a genuine total return including dividends,
and `crsp.msedelist` supplies the delisting return that Compustat has for
nobody. The cost is the CCM link, which is a join with its own well-documented
failure modes.

So the choice is:

- **trfd nulls concentrated outside common equity** → Compustat North America is
  fine, the universe filter already handles it, and no link is needed.
- **trfd nulls hit common equity broadly** → the US arm has to come from CRSP,
  and the extract grows a linking step.

This is not being decided by preference. One cheap query decides it, and it runs
before the sixty expensive ones.

---

## DEF-060 resolved — the US arm moves to CRSP, and the nulls were worse than the headline

The breakdown ran. The answer is the unfavourable one, and it is unambiguous:

```
trfd nulls, Compustat NA, 2015, by exchange:
  11 (NYSE)      7% null    36,981
  17            13%         15,928
  7             16%         24,774
  14 (NASDAQ)   32%         35,969
  19 (OTC)      60%         95,299   <- the biggest bucket
  9             72%         20,201

  COMMON EQUITY ONLY (tpci=0):  52.3% null over 164,931 security-months
```

**Restricting to common equity makes it WORSE, not better** — 52.3% against a
39.5% headline. The missing total-return factors are not in the preferred stock,
units and warrants the universe filter already drops. They are in exactly the
population this study uses.

And the gradient is the damaging part. NYSE is 7% null; OTC is 60% and the
`exchg 9` bucket 72%. So a Compustat-NA return panel would be a **price** return
for half the US common-equity sample, **biased toward small caps** — which is
precisely where `PROPOSAL.md` says the effect will be: "concentrated in the
small end of the universe". The measurement error would have been strongest in
the region carrying the result.

That is not a caveat to record. It is a broken dependent variable.

### What changed

The US arm now comes from CRSP, and the default `--arm` is global only:

| source | role | rows |
|---|---|---|
| `comp.g_secd` | rest-of-world monthly, month-end via `DISTINCT ON` | ~20m, chunked by year |
| `crsp.msf` | **US total return incl. dividends** (`ret`) | ~5.2m, one query |
| `crsp.msedelist` | **the delisting return** | ~39k |
| `crsp.ccmxpf_lnkhist` | permno ↔ gvkey, since everything here is gvkey-keyed | small |

CRSP also closes a second hole that was logged as an accepted limitation:
`msedelist.dlret`. Without a delisting return, a firm that is acquired or fails
leaves the panel with a final return of zero instead of its actual terminal
value, and **that bias runs one way**. Compustat has it for nobody; CRSP has it
for the US.

The three CRSP tables are small enough to pull whole — 5.2m rows total — so the
US arm is three single queries rather than thirty chunked ones. Simpler *and*
correct, which is rare enough to note.

`--arm na` still works. It is still wrong for returns, and the flag's help text
says so; it is kept for the price series and so the comparison above stays
reproducible.

### What is still not fixed

Compustat Global has no delisting return and there is no CRSP equivalent for the
rest of the world. So the US arm will be survivorship-corrected and the global
arm will not, and the two are not comparable on that axis. That asymmetry is now
a stated property of the panel rather than an unexamined assumption — and it
argues for reporting any global result both with and without the US, since the
US is the only part where the correction exists.

### The general point

Three of this session's most consequential findings — DEF-051's back-filled
`fic`, DEF-053's zero-row arm, and this — came from a cheap diagnostic run
*before* the expensive operation, not from reading documentation or reasoning
about what the data should contain. Each one would have been invisible in the
output and expensive to unwind afterwards. The survey step costs one query and
has now changed the design three times.

---

## OBS-008 — CRSP is correct and half the size, and that is a trade rather than an upgrade

The CRSP survey confirms the DEF-060 fix and surfaces its cost in the same
output:

```
                security-months    firms      return field null
CRSP msf              87,669       7,737 permnos    ret  2.5%
Compustat NA         164,931      17,440 gvkeys    trfd 52.3%
```

CRSP is right where Compustat is unusable — 2.5% against 52.3% — **and covers
roughly half the firms**. That has to be recorded as a trade: correct total
returns for ~7,700 US firms, or price-only returns for ~17,400.

The defensible reading is that CRSP's universe — NYSE, AMEX and NASDAQ ordinary
shares — *is* the standard US research universe, and most of what sits outside
it is OTC pink-sheet stock an institutional manager cannot trade at size. That
is an **investability** argument, and it is a good one, but it is not a data
argument and it should not be allowed to pass as one.

It also runs directly into this study's own thesis. `PROPOSAL.md` expects the
effect "concentrated in the small end of the universe". Dropping the small end
is therefore the one exclusion this project cannot wave through. It needs
measuring after the extract: how much of the ICIO cell occupancy, and how many
of the 1,568 usable cells, survive the CRSP restriction. If the answer is "most
of them", the restriction is cheap. If it is not, the US result carries an
asterisk that the global result does not.

Recorded now, before the numbers exist, so the test is specified rather than
chosen after seeing which framing is kinder.

### Two more things the survey settled

**Delisting returns are 74% complete.** 38,843 delisting events, 28,913 carrying
a `dlret`. The missing 26% are the well-known gap, and the standard treatment is
Shumway (1997): assign −30% where the delisting code indicates a
performance-related exit (500, 520–584). That is a research choice with a
citation attached, so it belongs in `build_return_panel.py` where it can be
switched off and the result compared — not in the extract.

**The CCM link is the expected shape.** `LC/P` 14,270 and `LU/P` 11,064 dominate,
which is the standard `linktype in ('LU','LC') and linkprim in ('P','C')`
filter. `LS/P` at 6,958 is the secondary-issue case and is deliberately excluded
by that filter.

**And a piece of luck worth naming:** `crsp.stocknames`, already pulled for the
point-in-time work, carries `shrcd`. So the common-share restriction
(`shrcd in (10, 11)`) is available without another extract. The point-in-time
phase paid for part of the return phase, which is not something to plan for but
is worth noticing when it happens.

---

## DEF-061 — the completion line added a link table into a security-month count

The return extract finished and printed:

```
18,721,754 security-months across 1 arm(s)
```

Counting the files instead: **13,405,760** global security-months. The gap is
5,315,994, which is exactly `crsp.msf` (5,153,763) + `crsp.msedelist` (38,843) +
`ccmxpf_lnkhist` (123,388).

So the total summed three different units — security-months, **delisting
events**, and **permno-to-gvkey link rows** — and labelled the result
"security-months". "across 1 arm(s)" was wrong too: the run pulled four sources.

Nothing downstream reads that line. It is the **headline** of a
forty-minute run, it is the number a person would quote for the size of the
panel, and it was wrong by 40%. Every underlying file is correct — verified
below — which is the point: a correct pipeline can still report itself wrongly,
and the report is what people carry away.

This is DEF-010's shape ("a confidently labelled zero") and DEF-044's
("percentages welded from two different cuts"), now in a units mismatch. The fix
is the same one: count per source, name the unit, never sum across kinds.

```
EXTRACTED
     5,153,763  US security-months
        38,843  delisting events
       123,388  permno-gvkey link rows
    13,405,760  global security-months
```

### The files themselves verify clean

Every one of the 32 global years re-read from disk:

```
1993-2009   4,313,651 rows   0 duplicates   0 rows dated outside their year
2010-2024   9,092,109 rows   0 duplicates   0 rows dated outside their year
```

**Zero duplicate `gvkey+iid+month`** across 13.4m rows confirms the server-side
`DISTINCT ON` collapsed correctly at full scale, not just in the surveyed year.
**Zero rows dated outside their file's year** confirms the window bound held —
which matters because OBS-001 recorded that `g_secd` contains dates running to
2028 and back to 1913, and an unbounded pull would have silently included them.

Row counts grow smoothly from 107,292 in 1993 to 848,482 in 2024, which is the
shape global equity coverage should have and is a weak but real check that no
year silently truncated.

220 MB on disk for 35 files, all hashed and manifested.

---

## DEF-062 — the global panel is in forty currencies and nothing said so

The global extract is complete and correct, and every price in it is in the
security's **local trading currency** (`curcdd`). A return computed from those
prices is a local-currency return.

Pooling local-currency returns across a global cross-section is not a global
cross-section. It is forty numeraires stacked in one column, and the currency
component is a large, systematic, time-varying part of every non-US return —
which for a study whose whole subject is cross-country linkage is not a rounding
error but a confound aligned with the treatment.

Nothing in the extract, the sidecars or the manifest said this. The files are
named `monthly_glb_<year>`, they carry a `curcdd` column, and it would be
entirely possible to compute returns from them and never notice.

`comp.exrt_dly` (2.2m rows) is now pulled as a fourth whole table. Deliberately
**not** applied in the extract: whether the study wants USD returns, local
returns, or local returns plus an explicit currency factor is a research choice
with different answers for different questions, so the panel carries the series
and `build_return_panel.py` makes the choice where it can be switched and
compared.

The survey also gained a coverage check, because having an FX table is not the
same as being able to convert: a currency that appears in `curcdd` and not in
`exrt_dly` is a security whose return has no common numeraire, and it would
either be dropped silently or — much worse — pooled as though it were already
USD. The check reports how many currencies are convertible and how many
security-months sit behind any that are not.

Found by asking what the next module would need, not by anything failing.

---

## DEF-063 — a currency table can be published in either direction, and both look right

`build_return_panel.py` has to turn a local price into a USD price, which means
reading `comp.exrt_dly`. That table can be published in either of two shapes:

```
(fromcurd = BASE, tocurd = X)      exratd = units of X per one BASE
(fromcurd = X,    tocurd = 'USD')  exratd = USD per one X
```

They are reciprocals of each other. Reading a `base_to_x` table as though it
were `x_to_base` does not raise, does not produce a null, does not break a
join, and does not make the panel look strange: every non-USD return comes out
smooth, plausibly sized, correctly dated, and **wrong**. A yen worth 120 dollars
instead of 0.008 is not a number any structural check in this repository would
have caught, and the resulting series would have been used.

The first draft of the loader assumed `x_to_base` because the survey query in
`fetch_returns.py` had been written as `WHERE tocurd = 'USD'` and had returned
rows. That is evidence the shape is *possible*, not that it is *the* shape —
a `base_to_x` table also contains rows with `tocurd = 'USD'`, exactly one series
of them, and they mean the opposite thing.

So the loader now does three things instead of one:

1. **Reads the structure.** One distinct `fromcurd` and many `tocurd` is
   `base_to_x`; the mirror is `x_to_base`; anything else is a hard exit rather
   than a guess.
2. **Converts through the base.** In `base_to_x`, USD per X is
   `(USD per BASE) / (X per BASE)` — the base cancels. This is why the base
   need not be USD, and why the loader does not require it to be.
3. **Checks the answer against known magnitudes.** JPY between 0.002 and 0.020
   USD, GBP between 0.90 and 2.40, and four more. Wide enough to hold over any
   month from 1993 to 2024; narrow enough that a reciprocal fails all of them.
   A failed anchor is `sys.exit`, not a warning.

This is the same shape as DEF-025 and DEF-045: **a check that can only see
structure cannot see an inversion.** Every field was present, every type was
right, every join succeeded. Only a number whose true value is known from
outside the data can distinguish a rate from its reciprocal.

`test_a_reciprocal_fx_table_is_refused_not_used` builds the wrong-direction
table and asserts the exit. It was verified by mutation: deleting the anchor
comparison makes the test fail, which is the only evidence that the check is
load-bearing rather than decorative.

### Three more places the same module could have produced a plausible wrong number

Written down because each was a live choice, not a hypothetical:

**A return chained across a gap.** Two prices three months apart divided into
each other is a three-month return in a column labelled monthly. The panel
chains only when the month index differs by exactly one, and the month index is
`year * 12 + month` precisely so that December-to-January is adjacent — a
naive month-of-year comparison would have dropped every January return in the
sample and the count would have looked like ordinary missingness.

**A return chained across a currency redenomination.** DEF-062 measured this at
0.1–1% of securities per year. The local ratio across the change is an exchange
rate, not a return, so `ret_local` is null with a `curchg` flag. `ret_usd`
survives, because it is built from **converted levels** rather than from
`ret_local` compounded with an FX return — which is the whole reason the USD leg
is constructed the way it is rather than the cheaper way.

**A firm counted eight times.** 5,228 global firms (7.3%) have more than one
primary issue. One row per issue would give those firms two to eight times the
weight of every other firm in any cross-section, and the affected firms are
disproportionately in the countries with dual-class norms — so the error would
have been correlated with the country dimension the study is about. Classes are
value-weighted on the **lagged** market cap; weighting on the contemporaneous
cap puts the month's own outcome into its own weight. The test for this passed
against a deliberate mutation on the first attempt, because the fixture gave
both classes the same cap before and after the return. Fixed, and the fixture
now says why it is built the way it is.

### What is still not handled, and is a limitation rather than a defect

Compustat Global has **no delisting return**. The US arm is corrected through
CRSP — `dlret` where recorded, Shumway (1997) −30% on performance-related codes
where it is not, switchable and reversible via the `dlstcd` column carried on
the affected rows. The rest of the world has nothing equivalent. Non-US returns
are therefore survivorship-biased upward in the exit month, the bias runs one
way, and it is stated in `results/return_panel.json` rather than patched over.

---

## DEF-064 — a join key written as a float matched nothing, and reported it as coverage

The first pre-flight of `build_return_panel.py` produced 810,943 global
firm-months and **zero** US ones. It did not raise. What it printed was:

```
crsp_no_gvkey    87,669
rows_crsp             0
```

87,669 was every in-window row in `crsp.msf`. None of them found a gvkey,
because `ccmxpf_lnkhist.lpermno` has nulls, so pandas typed the column `float64`
before `to_csv` wrote it, and the file on disk says `25881.0` where `crsp.msf`
says `25881`. Compared as strings the two never match.

Two things are wrong here and only one of them is the type.

The **type** was fixed with `ikey()`, which normalises through `int(float(x))`
and is applied to `permno`, `lpermno` and `shrcd` — and deliberately never to
`gvkey`, which is a zero-padded string where `001000` and `1000` are the same
firm to a human and different keys to a dictionary. The test asserts
`ikey("001000") == "1000"` precisely to keep that hazard visible.

The **reporting** was the worse defect. A join that matches nothing is a bug; a
join that matches 92% of rows is a coverage statistic. The code could not tell
the two apart, so it wrote the second and carried on to produce a panel that
looked like a successful run — 810,943 rows, sensible counters, a summary JSON,
an exit code of zero — and had no United States in it. `run_crsp` now ends with
a post-condition: if fewer than 30% of in-window security-months survive the
link and share-code joins, it exits with the three sub-counts rather than
returning a number.

This is house rule 6 again — *a check that cannot fail is worse than no check,
because it is reported as coverage* — arriving through a new door. The counter
was not a check at all. It was a variable that happened to be printed, and
printing it was enough to make it look inspected.

Found by running the module against real data before handing over the command
to run it. It would not have been found by any test in the repository, because
every fixture writes its own keys and therefore writes them consistently.

---

## DEF-065 — three ways a price series produces a return that never happened

With the join fixed, the two-year pre-flight gave a mean monthly return of
**1,176.77** and a standard deviation of **1,084,780**. The median was 0.0000
and the 1st and 99th percentiles were −35.6% and +60.8%, which are the right
numbers. The distribution was correct everywhere except in a tail that nothing
would have flagged.

Three distinct mechanisms, each of which survives every structural check:

**1. A spike that reverses.** gvkey 324168 (PLN): 0.11, then 2012.50, then 0.12.
`ajexdi` and `trfd` are constant throughout. This is the classic Datastream
error and the classic answer is Ince & Porter (2006): if two adjacent monthly
returns multiply back to less than 1.5 and either exceeds +300%, both are data
errors and both are removed. Removing only the spike would leave the correction
in the panel as a −99.99% month.

**2. A level shift in the adjustment factor.** gvkey 244677 (ILS): `ajexdi`
falls from 69.0488 to 0.0138 in one month — a factor of 5,000 — while the price
moves 1.299 to 0.303. The implied return is **+116,528%** and it never reverses,
so Ince-Porter cannot see it. The discriminator is that the price went the other
way: a return above +300% whose *price ratio* is below 2 is coming from the
adjustment factor, not from the market.

**3. A change in the price's units.** gvkey 364136 (CLP): 2.0 for fourteen
months, then 2,000,000,000.0 for ten more, with `ajexdi` fixed at 1,000,000 and
`trfd` at 1.0 the whole time. The security does not trade in either of the two
years sampled — twenty-three of its twenty-four returns are exactly zero. There
is no reversal and no adjustment factor to blame; the price itself changed
scale. Only magnitude catches this one.

### The ceiling was calibrated, not chosen

Guessing a threshold would have repeated DEF-025, where every ICIO tolerance was
a median and 49% of rows could be short by 10% without failing. So the tail was
measured first, on seven years spread across the sample (1995, 2000, 2005, 2010,
2015, 2020, 2024):

| monthly return | observations | of which reverse | price ratio < 2 |
|---|---|---|---|
| +100% to +200% | 6,827 | 780 | 248 |
| +200% to +300% | 1,146 | 70 | 42 |
| +300% to +500% | 640 | 33 | 16 |
| +500% to +1000% | 333 | 21 | 16 |
| +1000% to +10⁴% | 273 | 33 | 22 |
| +10⁴% to +10⁶% | 50 | 5 | 10 |
| above +10⁶% | 4 | 0 | 0 |

Above +1000% the population is 327 observations in seven years, and in almost
every one the price ratio equals one plus the return to six decimal places —
which is to say the price changed scale and nothing else did. Below it, real
microcap returns dominate: a security at 0.001 EUR that goes to 0.295 and then
to 0.31 really did rise 294x, and the panel has no business deciding otherwise.
The ceiling is set at **+900%**, and the 327 observations it removes are counted
in `results/return_panel.json` rather than disappearing.

### Both arms, or the screen becomes the treatment

The screens were nearly applied to the global arm only, on the reasonable
ground that CRSP is a curated file and does not have `ajexdi`. That would have
been a measurement rule differing between US and non-US securities in a study
whose subject is cross-country linkage — the same shape as DEF-060, where an
apparently technical choice about `trfd` turned out to be worst exactly on the
venues where the effect was expected to live.

So the reversal and ceiling screens run on both. CRSP needs a second pass to do
it, because `crsp.msf` does not arrive grouped by permno (5,410 permno blocks
are interrupted), and the pair test needs the series assembled. The result is
worth the pass: **the reversal screen fires 0 times in three years of CRSP
against 42 in two years of the global arm.** That is a finding about the two
vendors. It is not a finding anyone could have reported without running it on
both.

### And one thing that is labelled rather than screened

**8.3% of global firm-months carry a price identical to the previous month's.**
Compustat Global carries the last price for a security that did not trade, so
those zero returns are not the same observation as a zero return from a security
that traded and closed flat. They are flagged `stale` and left in. Whether a
study drops them, keeps them, or requires a minimum number of non-stale months
is a research choice with different right answers for a monthly cross-section
and an annual one — and it cannot be made at all if the panel does not record
which rows they are.

### What the merge had to change to make any of this possible

The reversal screen looks FORWARD one month. The first implementation walked the
32 year files one at a time, which put each firm's history in 32 disconnected
pieces — fine for a backward-looking chain, useless for a forward-looking test.
`merged_global()` now runs a k-way merge on `gvkey` across all year files at
once, which is valid because every file is sorted by `(gvkey, iid, month)` —
the server's `DISTINCT ON` had to order by exactly that. One firm is resident at
a time, and the output becomes gvkey-sorted as a side effect, which every
downstream join wants anyway.

The contiguity check that guards the merge was itself wrong on its first run: it
kept the set of seen gvkeys across files, so every firm that survived from one
year to the next tripped it. 36,214 "violations" on a two-year pre-flight, all
of them the check and none of them the data. Contiguity is a property of a
single query result; the set is now per file.

### And one that the pre-flight settled quietly

108 duplicate gvkey-months in two years: US-incorporated firms appear in
`g_secd` through their foreign listings and in `crsp.msf` through their domestic
one. Suppression is by MONTH from the CCM link's own date range, not by firm,
because a company that stops being US-listed in 2008 still has a global series
afterwards and it is the only series it has. 8,709 global firm-months were
suppressed over 2014-2015; the duplicate count is now zero and is asserted on
every run.

---

## OBS-009 — the FX direction check fired on the real table, and it was needed

`comp.exrt_dly` arrived: 2,226,580 rows, 535 months. Its structure:

```
fromcurd:   1 distinct   ('GBP', all 2,226,580 rows)
tocurd:   205 distinct
shape: base_to_x, base GBP
```

**Sterling is the base.** Every rate in the table is units of X per one pound.
The straightforward reading — `exratd` is what you multiply a local price by —
would have produced a USD panel in which a yen was worth 178 dollars.

The evidence that pointed the wrong way was already in the repository: the
survey in `fetch_returns.py` asked `SELECT DISTINCT fromcurd ... WHERE tocurd =
'USD'` and got rows back. A `base_to_x` table contains exactly one such series
— GBP→USD — and it means the opposite of what the query was written to assume.
That survey check has been corrected too; as written it would have reported the
convertible set as `{GBP}` and declared 204 currencies unconvertible.

All six anchors pass on the real data:

```
AUD 0.7439   CAD 0.7679   CHF 0.8040
EUR 1.1750   GBP 1.5573   JPY 0.0085     (medians over 535 months, USD per unit)
```

and spot-checking 2015-12-31 against known closes: EUR 1.0861, GBP 1.4740,
JPY 0.008315, KRW 0.000850 (1,176 per USD), CLP 0.001411 (708 per USD),
ILS 0.2569 (3.89 per USD). All six correct.

DEF-063 was written before the file existed, from the observation that the two
shapes are reciprocals and both parse. It was not a hypothetical.

---

## DEF-066 — the losing vendor arm was discarded, so the disagreement could not be measured

Logged as OPEN on 2026-08-23 and left open deliberately: `comp.funda` and
`comp.g_funda` overlap on 14,923 gvkey+datadate rows and **2,371 of them (15.9%)
carry different `sich`/`naicsh` codes**. The extractor resolved this with
`drop_duplicates(keep="first")`, and "first" meant whichever library.table
string sorted earliest — `comp.funda`, North America. A choice about which
vendor file to believe, made by alphabetical order, on 2,371 firm-years.

The entry at the time said the interesting option was to *carry both* and treat
the disagreement as a sensitivity measure. That is now what happens.

**The extractor keeps the loser.** Where two arms disagree on a key, the second
arm's payload is folded into `<col>_alt` columns alongside `_source_alt`, blank
wherever the arms agree or there was only one arm. The primary row is unchanged
and the file still has exactly one row per key, so nothing downstream breaks;
the discarded answer is simply no longer discarded.

**The panel measures it at the level that matters.** 15.9% is the *code*-level
rate, and it is the wrong number to worry about on its own: NAICS has 1,057
six-digit codes and ICIO has 50 industries, so most vendor disagreements should
collapse into the same cell and cost the study nothing. What a study is exposed
to is the share that survives the map. `build_pit_panel.py` now reports it, and
prints an explicit "not measurable from this extract" with the re-run command
when reading a file written before this change — rather than reporting zero,
which is what a naive `.get(...) or ""` would have produced and which would have
been indistinguishable from perfect agreement.

That last point is the one worth keeping. A missing column read with `.get`
returns the empty string, the comparison never fires, the counter stays at zero,
and the summary says the two vendor files agree completely. **The absence of a
measurement and a measurement of zero are the same value in Python and opposite
findings in a paper.** Same shape as DEF-024 and house rule 6; the fix is that
the "not measured" branch exists at all and says so in words.

This is now the third distinct sensitivity the repository can report on the
industry assignment, and they answer different questions:

| | what varies | what is held fixed |
|---|---|---|
| DEF-059 two-route | the classification (`sich` vs `naicsh`) | the record, the map |
| DEF-066 vendor-file | the file (`funda` vs `g_funda`) | the firm, the date, the map |
| still missing | the NAICS→ISIC→ICIO map itself | — |

The third row is the one that cannot be filled from anything currently in the
repository, because both existing routes converge through that map and an error
in it moves both answers identically. Stated here so the two that do exist are
not read as covering it.

---

## OBS-010 — the network is not a constant, and 2009 says the series is real

`build_edges.py` took `--year` and every number in the repository came from
2022. Applying one year's input-output table to a 1996-2024 panel asserts that
supply chains did not move, which is the opposite of the premise the study is
built on. It now takes `--years 1995-2022` and all twenty-eight reference years
are built — ~392,000 edges per year.

*(This sentence said "a separate Leontief inverse each". It is wrong and was
repeated in README.md. `build_edges.py` contains no matrix inversion — `grep -c
"np.linalg" src/linkage/build_edges.py` returns 0 — and forms DIRECT
coefficients `A[i,j] = Z[i,j] / x[j]`. The only inverse in this repository is
in `total_requirements.py`, which is run once, for 2022, and whose artefact
`results/l1_total_requirements_2025.json` is a one-element list. The 2022
column below reads 63.5%, which the same README paragraph identifies as the
DIRECT domestic share; the Leontief total share for 2022 is 47.3%, so a
Leontief-based series could not have produced this table — the contradiction
was visible in the numbers all along. Corrected DEF-093.)*

Upstream linkage weight, by where it sits relative to the target cell:

| | 1995 | 2001 | 2008 | 2009 | 2015 | 2022 |
|---|---|---|---|---|---|---|
| same country | 73.0% | 70.2% | 66.7% | **69.3%** | 68.2% | 63.5% |
| foreign, same industry | 6.1% | 6.7% | 7.5% | 6.8% | 7.3% | 8.6% |
| outside both | 20.9% | 23.1% | 25.8% | 23.9% | 24.5% | **27.9%** |

**The residual grows by a third over the sample** — 20.9% to 27.9% of upstream
weight lying outside both the country and the industry the target cell belongs
to. That is the only space an L1 signal can occupy once L0 has been spanned, so
the study's own premise is stronger in 2022 than it was in 1995 and any pooled
estimate averages over that.

The reason to believe the series rather than merely report it is where it
breaks. **2009 gives back four years of opening in a single year** *(this said "seven
straight years"; 2009's 23.86% sits between 2004's 23.72% and 2005's 24.23%,
so it undoes 2005 through 2008. Corrected REV-010.)*, and
2020 reverses again. Those are the two collapses in world trade that a person
would name from memory, and neither was looked for: the years were built in
numerical order by a loop that knew nothing about them. A monotone series would
have been weaker evidence, not stronger — a measurement that only ever moves one
way is as consistent with a drifting methodology as with a changing world.

Two things this does NOT fix:

**Vintage.** All twenty-eight tables come from the **2025 edition**. That is the
OECD's current reconstruction of 2009, not the 2009 table anyone could have read
in 2009 — input-output tables are revised for years after their reference date.
The firm layer had exactly this problem and it took DEF-047 through DEF-053 to
remove it; the network layer still has it, and it is now the largest look-ahead
left in the repository. Fixing it needs the 2018, 2021 and 2023 editions.

*(This paragraph said their "data files were never captured — only their
READMEs are on disk". That was true when it was written and is no longer: the
2021 and 2023 data files were acquired by the manual-ingest route DEF-079
describes, are listed in `results/manifest_raw_icio_2021.csv` and
`results/manifest_raw_icio_2023.csv` with verified digests, and the 2023
edition is what OBS-019's revision bound is computed against. Only 2018 is
still missing, because the OECD injects the download GUIDs client-side and
`fetch_icio.py` refuses to guess one (see the note in `config.py`). Corrected
DEF-093.)*

**Cell coverage.** 51 of 4,050 cells have non-positive total output in almost
every year, and 63 in 1995. They produce no upstream weight and take no
downstream weight; they are holes in the network, not zero-weight participants.
The count is reported per year rather than being cleaned up, because a cell that
exists in the classification and not in the economy is a fact about ICIO's
coverage of small economies, and the study needs to know which cells those are
before it starts attributing a missing signal to the absence of an effect.

---

## DEF-067 — the edge list threw away a third of the only component that matters

`build_network_signal.py` was written to sum
`l1_edges_<edition>_<year>.csv.gz`, which is what `build_edges.py` writes: the
**top 50 sources per target**. Fifty of 4,049 is a reasonable thing to write for
a human to read, and it was never intended as the study's input; it became the
study's input because it was the file that existed.

The module printed the component shares of its own edge list next to the shares
`build_edges.py` had recorded on the full matrix before truncating. The first
run:

| upstream, 2014 | top-50 list | full matrix | gap |
|---|---|---|---|
| same country | 77.1% | 68.1% | **+9.0%** |
| foreign, same industry | 7.0% | 7.2% | −0.1% |
| foreign, other industry | **15.9%** | **24.8%** | **−8.9%** |

Foreign cross-industry edges are individually the smallest, so a top-k rule
removes them first. **Truncation was discarding 36% of `foi` weight** — the one
component orthogonal to both L0 controls, the one the entire study exists to
measure — and biasing what survived toward the largest foreign partners. The
median target had 18 `foi` sources in the edge list against 1,687 in the matrix.

Nothing about the output would have looked wrong. The signal would have been
smooth, correctly signed, plausibly sized, and computed over a sixth of the
relevant network.

**The signal now comes from the matrix.** `signal_block()` does one GEMM per
component per direction per year with the months of the year riding as columns,
so the full 4,050 x 4,050 requirement matrix is used and nothing is dropped. The
edge lists stay what they were built to be: something a person can read.

Three things worth keeping from this:

**The check that caught it was a comparison against an independently computed
number.** Not a threshold, not a plausibility range — the same quantity produced
by a different code path on a different representation. That comparison is now
permanent and inverted: `build_network_signal.py` recomputes the component
shares from the matrix and **exits** if they differ from
`l1_edge_summary_<edition>.json` by more than 0.5%. Two readings of one matrix
must agree, and a disagreement is a defect rather than a finding. They currently
agree to 0.00%.

**The truncation was invisible from inside the module that used it.** The edge
file has no field saying it is truncated; `top_k` is recorded in the summary
JSON that a consumer has no reason to open. A derived artefact that is a subset
should say so in a way its consumer cannot miss, and this one did not.

**"It was the file that existed" is the actual mechanism.** The edge list was
built for diagnostics in a phase that had no returns yet. Three phases later it
was the obvious input, and its purpose had not been re-examined because it was
already there and it worked. Same shape as DEF-052, where `pick()` chose the
North American arm because it was first in a list nobody had reconsidered.

### And the float32 that had to be measured rather than assumed

The component weights are summed over 4,049 terms. In float32 the three
components missed their own total by up to **4.2e-05 relative** — visible only
because a consistency test compared them. `tot` is now accumulated in float64;
the products that form the signal stay float32, because a relative error of
1e-5 on a weighted mean of monthly returns is three orders of magnitude below
anything the study can resolve, and doubling the GEMM would buy nothing. The
number is in the source so the next person does not have to re-derive it.

---

## DEF-068 — a partial run and a real one wrote the same-looking file into results/

Twice in one session, while testing the study layer, a module was pointed at a
one-year panel and wrote its summary into `results/` anyway — because the test
harness patched the *input* path and not the *output* path. Both files were the
right shape, the right size, well-formed JSON with sensible numbers in it, and
completely wrong. Nothing in the repository could tell them apart from the real
thing. The only reason either was caught is that the person who made the mistake
happened to be watching the file list.

Two lessons, one of them uncomfortable.

The uncomfortable one: **the second occurrence came after the first had already
been noticed and cleaned up.** Being more careful was the fix applied the first
time, and it lasted about forty minutes. That is the same finding as DEF-055,
where a hand-maintained count went stale three times and the answer turned out
not to be more care but a check.

So: `src/provenance.py`, and check [9].

Every result the study layer writes now carries a `_provenance` block — the
producing script and its hash, and for each input file its size, modification
time and SHA-256. `check_repo.py` check [9] re-hashes whatever is on disk and
**fails** when a committed result names an input that has changed. A summary
built from a one-year panel and one built from the full panel now differ in a
field a reader can see, and a result left behind by a partial run stops being a
number of unknown parentage.

Three details that matter more than the mechanism:

**A result whose inputs are absent is reported as UNVERIFIED, not as passing.**
`data/` is git-ignored, so on a fresh clone check [9] can verify nothing at all.
It says so and counts it, exactly as check [3] does for the raw manifests. A
check that silently passes when it cannot run is the failure mode this whole
file exists to log.

**`--no-hash` records that it was used.** Hashing a few hundred megabytes costs
about a second at the end of a job that took minutes, so the escape hatch is
for iteration, not for production. A provenance block that quietly omitted the
hash would be worse than none, so `hashed: false` is written into the block and
check [9] counts those rows as unverified rather than as verified.

**Results that predate the block are reported, not failed.** Thirteen of them
today. The number to watch is that count going *up*, which would mean a new
result was added without provenance; it going down is the backfill.

The self-test gained a fourteenth case. It has to plant both halves — the result
and the input it names — because `data/` is not copied into the test tree, and
without the input the check would report `unverified` and the case would prove
nothing while still printing CAUGHT. That trap is the same one the self-test's
own docstring warns about: a differential proves reaction, not discrimination.

---

## OBS-011 — the control was being built out of the thing it controls for

`build_cell_returns.py` formed the country and industry portfolios by splitting
the cell string: `USA_C26` gives country `USA` and industry `C26`. Compact, and
wrong in a way that points one direction.

A firm has a cell only if it has **both** a country and a dated industry. 24.6%
of the universe has a country and no dated industry — in a one-year test,
108,425 firm-months. Deriving the country portfolio from the cell dropped every
one of them from the control the portfolio exists to be, and the dropped set is
not random: it is exactly the firms the point-in-time layer identified as having
no dated industry code, which skews old, small and non-US.

The three memberships are now read separately from `firm_cell_year.csv.gz`,
which has always carried them as their own columns. Usable firm-months in the
one-year test go from 227,224 to 326,544, a 44% increase, and the cell
portfolios are byte-identical because the cell definition did not change — which
is the check that the change did what it claimed and nothing else.

Firms whose country is `ROW` are excluded outright rather than pooled: ROW is
one undifferentiated cell in ICIO, a firm placed there cannot receive a linkage
signal, and the firm-cell grid already applies that rule (80 x 50 rather than
81 x 50). 9,105 firm-months in the test year.

The general shape: **a control derived from the treatment's own eligibility
criterion is not a control.** Country membership does not depend on knowing a
firm's industry, so nothing about the country portfolio should have.

Also fixed while looking: `delist_no_monthly_row` was reported under
`--delist none`, where nothing is consumed and therefore every delisting event
counts as an orphan — a number saying the opposite of what it means. It is now
omitted rather than printed, because a statistic that is only meaningful under
some settings must be absent under the others, not merely wrong.

---

## DEF-069 — the repository told a person to run a command that does not exist

`build_pit_panel.py`, on finding no `naicsh_alt` column, printed its own remedy:
re-run the extractor with `--target history` and a fourth argument the extractor
does not accept. The instruction was followed verbatim. argparse rejected it,
the re-extract never happened, and the run continued into the panel build, which
then reported the vendor-file sensitivity as **"not measurable from this
extract"** — correct, and for entirely the wrong reason. The remedy line and the
thing it was supposed to remedy were the same defect.

Third instance of the class. The return extractor once pointed `Next:` at a
module that did not exist, and `run_pit.ps1` named a script before it was
written. A docstring is not executable, so it drifts the moment an interface
moves, and the answer is not to proofread harder.

**Check [10]** now walks every `.py`, `.md` and `.ps1` in the repository, finds
every command that invokes a script under `src/` through `py.ps1` or `python`,
and fails unless that script exists and every long flag on the line appears as
an `add_argument` inside it. (The pattern is not written out here: this file is
one of the ones the check reads, and a placeholder path is indistinguishable
from a broken instruction — which is the check working.) It found 95 documented
commands when it was written. *(That figure was stated as "95 documented
commands today" for four rounds, in an entry about controls that drift; the
gate prints the live number on every run — 197 at REV-012 — and this sentence
now says when its own was taken.)*

### The first version of the check would not have caught the defect it was written for

The offending line is one command spread over two adjacent Python string
literals, with the script path split across the seam:

```
"...Re-run: .\\py.ps1 src\\fetch\\"
"fetch_pit_classification.py --target history ..."
```

No regex over the raw source sees a script path there at all. The check ran,
reported 95 valid commands, and passed a repository containing the exact
instruction that motivated it. It found the one in its OWN docstring instead —
which is the DEF-022 trap again, an entry describing a problem by reproducing
it, and had to be spelled out letter by letter to stop failing the build.

`_joined()` now closes adjacent-literal seams and collapses doubled backslashes
before matching. That is text munging and not parsing, so the limit is written
into the function: a command assembled through an f-string interpolation is
still invisible to this check. Stated, because "95 documented commands verified"
otherwise reads as coverage it does not have.

### Also fixed, from the same run

`--force` was never the right instruction anyway: `fetch_pit_classification.py`
re-extracts unconditionally and has no skip-if-present branch, so the correct
command is the same one without it. The message now says that.

And `results/` went from 23 artefacts to 27 in one session — `return_panel.json`,
`portfolio_month.json`, `network_signal.json`, `l1_given_l0.json`. Check [8]
caught it on every run, which is the fourth time that paragraph has needed
updating and the first time it was found by something other than a person
noticing.

### Check [9] fired for real, on its first contact with a real pipeline

Running the study before re-running the panel left `portfolio_month.json`
naming two inputs that had since been rebuilt:

```
FAIL portfolio_month.json: input returns_monthly.csv.gz has changed since this
     result was written (recorded 486a192fd299, on disk 27ed6a038197)
FAIL portfolio_month.json: input firm_cell_year.csv.gz has changed since this
     result was written (recorded 502614122e9e, on disk fc0b21c64bd8)
```

Written the same day, for a failure mode observed twice in testing, and it
caught a third instance within hours — in ordinary use, not in a test. The
numbers in that file were computed from a panel that no longer existed and
nothing else in the repository could have said so.

---

## DEF-070 — a network result that had not been tested against a random network

The first full run produced a coefficient on the orthogonal L1 component of
**+0.092 with t = 2.93** pooled, and **+0.258 with t = 3.60** over 1996–2004.
The specification already held country, sector and own-lag fixed. That is not
sufficient, and the gap is the kind that gets papers retracted rather than
rejected.

A `foi` signal is a weighted average of returns in other countries and other
industries. Two alternative explanations produce exactly the same coefficient:

1. **Lagged foreign returns predict returns**, and the input-output weights are
   incidental.
2. **Concentrated weightings predict returns** — the signal loads heavily on a
   handful of partners, any handful, and what is being measured is a
   concentration or size effect rather than a linkage.

Neither is addressed by controlling for country and sector, because both
survive that control by construction. The only thing that distinguishes them
from a network claim is a placebo built from the network itself.

### Two placebos, one of which is weak, and saying which

**Flat.** The same average over the same source cells with every weight set to
1. Answers (1).

It is close to useless on its own, and the number that says so was measured
before it was relied on: averaged over ~860 sources, the equal-weighted signal
has a **within-month cross-sectional standard deviation of 0.0046 downstream
against the real signal's 0.0206, and 0.0020 upstream against 0.0174.** It is
nearly a global constant, the month intercept absorbs it, and a small
coefficient on it is guaranteed rather than informative. *(This said "0.002
against the real signal's 0.020", which pairs the UPSTREAM flat placebo with
the DOWNSTREAM real signal and reads as one channel's like-for-like ratio —
1:10 where the upstream pair is 1:8.7 and the downstream pair is 1:4.5. Both
channels' pairs are in `l1_given_l0.json` under `placebos/dispersion`; the
argument is unaffected and the ratio it quoted was the most flattering of the
four available. Corrected REV-012.)*
Worse, run jointly with the other placebo on a ten-month test it took
coefficients of −1.19 and +0.50 and moved the terms of interest — a
near-constant regressor is collinear with the intercept and inflates everything
around it. The two placebos therefore run as **separate regressions**, and the
dispersion table is printed above them so the reader can see which one can
carry weight.

**Permuted.** Each target keeps its own linkage weight *vector* — same
concentration, same effective number of partners — and the source cells those
weights land on are shuffled, seeded from the reference year so the placebo
reproduces exactly. Answers (2), and answers it with power: the rewired signal's
cross-sectional dispersion is **0.023** downstream and 0.022 upstream, larger
than the real signal's 0.021 and 0.017, so it is not handicapped by
construction. *(This said "0.038 … against 0.020". No committed artefact
carries 0.038; the three `l1_given_l0*.json` that run the placebos at all —
the fourth is the `--no-placebo` variant and has no `placebos` block — record
`perm_foi_do` 0.0225 and `perm_foi_up` 0.0221 against `foi_do` 0.0206 and
`foi_up` 0.0174, and the
argument — the placebo is not handicapped — holds on the real numbers.
Corrected REV-011.)* If the real signal does not beat a random
rewiring of the same network, the coefficient was never about linkage.

### What the result is until that has run

A number. The README says so in those words. It also carries the two exposures
that are measured and not yet controlled: **881,270 firm-months (7.4%) with a
stale price**, where cross-autocorrelation between portfolios of non-trading
securities is a microstructure artefact and not an economic channel; and the
network layer's remaining edition look-ahead from OBS-010.

### The decay, and what it does and does not settle

Pooled, by months between signal and return, `foi_do`: 0.062 (t 3.7), 0.032
(1.7), 0.034 (1.8). Slow information diffusion through a supply chain predicts
a decaying shape. So does bid-ask bounce and non-synchronous trading, which die
faster but not instantly. **The table refutes a claim of diffusion over a
quarter; it does not establish diffusion over two months.** It is reported
because a result that died between t−1 and t−2 would have been strong evidence
of microstructure, and this one does not.

*(This entry gave the triple as "0.092 (t 2.9), 0.052 (t 2.1), 0.024 (t 1.1)",
which is a pre-DEF-086 run and matches no committed artefact for either
channel. Corrected against `l1_given_l0.json` in REV-012. And the paragraph
looked at only one channel: `foi_up` runs the OTHER way — 0.049 (1.6), 0.049
(**2.11**), 0.026 (1.2), so the weak channel is significant at two months and
not at one, in all four committed specifications. That is REV-012 §3, and it is
the finding this paragraph walked past twice.)*

### And the thing worth looking at hardest

OBS-010 measured the space available to an L1 signal growing by a third across
the sample — 20.9% of upstream weight outside both country and industry in 1995,
27.9% in 2022. Over the same period the coefficient went from 0.258 to −0.018.

The room expanded and the signal left. Small-sample artefact in a thin early
cross-section, a channel arbitraged away as global data got cheap, or dilution
as occupied cells went from 809 to 2,066 — all testable, none tested. Listing
three is not choosing one, and a paper that quoted only the pooled 0.092 would
be reporting the average of a decaying series as though it were a level.

### A reporting defect found by the smoke test

`fama_macbeth` skipped any month whose design matrix was rank deficient, then —
having collected no coefficients — reported **"no month had enough
observations."** A smoke test that duplicated the upstream signal as downstream
produced 11,759 usable rows and that message, which sends a reader after
sample size when the problem is two identical columns. Thin months and
rank-deficient months are now counted separately and named separately. Listwise
deletion got the same treatment: `missing:foi_do` now says which regressor
emptied the sample, because "no_lagged_signal: 11,832" cannot.

---

## OBS-012 — the placebo held, and what it does and does not settle

> **EVERY NUMBER IN THIS ENTRY IS AS MEASURED IN THE OBS-012 RUN**, which
> predates the DEF-075 permutation fix, the DEF-086 panel rebuild and the
> REV-012 rebuild. OBS-014 is where the same tests are re-reported after
> DEF-075, and it is the entry to read for what the permutation placebo
> shows; the current values are in `results/l1_given_l0.json`. This entry is
> kept because the *argument* — that a placebo with more dispersion than the
> real signal and no predictive power rules out concentration — is what
> DEF-075 then found to be built on an unfair comparison, and the reasoning
> is only legible next to the numbers that produced it. Marked REV-012.

Full sample, 347 monthly cross-sections, 329,166 cell-months:

| | coefficient | NW t |
|---|---|---|
| foi_up (linkage-weighted) | **0.0952** | **2.98** |
| foi_do (linkage-weighted) | **0.0506** | **3.21** |
| perm_foi_up (randomly rewired) | 0.0053 | 0.75 |
| perm_foi_do (randomly rewired) | −0.0068 | −1.23 |

The rewired network is flat, and — the part that matters more than the null
itself — **including it barely moves the real coefficients**: foi_up goes from
0.0920 alone to 0.0952 beside its placebo. The placebo had the power to take
the coefficient and did not. Its within-month cross-sectional dispersion is
**0.048 against the real signal's 0.019**, so it was not starved of variation;
it simply carries no information about next month's return.

The equal-weighted placebo lands at −0.51 (t −2.06) with a dispersion of
0.0023. That coefficient is an artefact of a near-constant regressor and should
not be read as a finding in either direction — which is why it runs in its own
regression, and why the dispersion table prints above it. The real terms are
again unmoved.

### What this rules out, precisely

**Concentration.** A signal that loaded heavily on a few partners, any few,
would have produced the same result under rewiring. It did not.

### What it does NOT rule out, and the control that was missing

A permutation sends each target's weights to **random** cells. Random cells are
small, thin, and badly covered; a firm's actual input-output partners are
disproportionately large and liquid. **The permutation is not matched on partner
quality**, and the noisier permuted signal (0.048 vs 0.019) is itself evidence
of that — its dispersion is high because it points at cells whose returns are
mostly idiosyncratic.

So the surviving alternative is: *the signal is the lagged return of big foreign
cells, and the input-output weights are a proxy for partner size.*

`retc_foi` now weights the same source set by each partner's start-of-month
capitalisation instead of by its input-output share (DEF-073, where the
size-weighted placebo is introduced and analysed as `capw_foi_up`). *This
sentence cited DEF-071, which is about a vendor-sensitivity number reported
without its denominator and contains none of the words `retc`, `capital`,
`placebo`, `weight` or `size` — a citation that RESOLVES and is inapt, which is
the half check [6] cannot test. Corrected DEF-093.* The horse race
asks the sharp version of the question: **given that you are averaging large
foreign cells, do the specific production weights add anything?** If they do
not, the honest conclusion is that this is a size-weighted foreign average and
the OECD table is not doing the work. That regression has not run.

### Two exposures still unswept

**Stale prices.** 881,270 firm-months (7.4%) carry a price identical to the
previous month's. Cross-autocorrelation between portfolios of non-trading
securities is microstructure. The screen exists and has not been swept.

**The period split.** foi_up is 0.258 in 1996–2004 and −0.018 in 2015–2024. The
pooled 0.095 is the average of a decaying series. The placebo result above is
pooled and says nothing about which decade it belongs to.

---

## DEF-071 — the vendor-sensitivity number was reported without its denominator

DEF-066 finally measured, and the answer was not the one predicted. The entry
argued that ICIO's coarseness should absorb most vendor disagreement: NAICS has
1,057 six-digit codes and ICIO has 50 industries, so two files disagreeing on a
code should usually land in the same cell.

**They do not.** Of the firm-years where `comp.funda` and `comp.g_funda`
disagree and both codes resolve, **298 of 1,099 (27.1%) land in a different
ICIO industry.** The map absorbs less than three quarters of vendor
disagreement, not almost all of it.

The printed line then said this was *"the number a study is exposed to,"* which
is wrong, and wrong in the direction that overstates. 27.1% is conditional on
the two files already disagreeing — itself rare, since the arms overlap on only
14,923 of 1.4m rows. As a share of the panel it is **298 of 1,851,427 firm-years,
0.016%.**

Both denominators are now printed, with a line saying that quoting either alone
is misleading. The first rate is the finding about the map; the second is the
finding about the study. They answer different questions and the entry that
produced only one of them was the same defect as DEF-061 — a number whose unit
was not stated.

### And a SyntaxWarning printed by the checker itself

`check_instructions`'s docstring quotes Windows paths, and a non-raw docstring
made Python emit `invalid escape sequence` on every run — three times per
`run_study.ps1`, twice from inside the static-analysis check whose job is to
report on other people's code. Fixed by making the docstring raw. Small, and
the checker being noisy is not a small problem: output that a reader learns to
skim is output that stops working.

---

## DEF-072 — a sensitivity run would have silently replaced the headline result

The instruction handed over was

```
py.ps1 src\study\estimate_l1_given_l0.py --max-stale 0.25
```

which is a **different specification** — it drops cell-months whose constituents
mostly did not trade — and it wrote to `results/l1_given_l0.json`, the same path
as the default run. The headline number would have been replaced by a
sensitivity number, in a file whose name says nothing about it, and nothing in
the repository would have objected.

Check [9] could not catch it: it compares an artefact against its recorded
INPUTS, and the inputs are identical. What changed is an argument, and arguments
were recorded inside the JSON but not in its identity.

Every study module now derives a tag from the arguments that differ from their
defaults and writes `results/variants/<name>__<tag>.json` instead, announcing
it. `l1_given_l0__max_stale=0.25.json` sits beside the default rather than on
top of it, and a grid of sensitivity runs accumulates into something comparable
instead of a sequence of overwrites.

Two details that are the actual content of this entry:

**Variants go in a SUBDIRECTORY, and that is not cosmetic.** Check [8] counts
the artefacts in `results/`. Writing variants beside the headline files would
break that check on every sensitivity run — and a check that fails routinely,
for a reason the reader knows is benign, is a check the reader stops reading. A
directory counts as one entry however many variants land inside it. The same
argument as the SyntaxWarning in DEF-071: output that trains a reader to skim
has stopped working, whatever it says.

**Check [9] had to learn to walk.** It listed `results/` and would not have
descended into `results/variants/`. Left alone, the fix for one blind spot would
have created another: variant results unverified, with the summary line still
reporting that everything passed. It now walks the tree.

`--no-hash` and `--user` are excluded from the tag: they change how a result is
computed, not what it says.

---

## DEF-073 — "if the placebo takes the coefficient" is not a test when the placebo is orthogonal

Every placebo was framed the same way: *if the flat / rewired / size-weighted
term takes the coefficient, the result was never about linkage.* The estimator
printed that sentence three times. It is wrong, and wrong in a way that would
have made three non-events read as three vindications.

**An orthogonal regressor cannot take another regressor's coefficient.** That is
arithmetic. Adding a column uncorrelated with `foi_up` leaves `foi_up`'s
estimate essentially where it was, whatever either column means.

Measured, within-month, across 348 months:

| signal | sd | correlation with `foi_up` |
|---|---|---|
| foi_up (linkage) | 0.0192 | 1.000 |
| perm_foi_up (rewired) | 0.0483 | **−0.003** |
| capw_foi_up (size-weighted) | 0.0108 | **+0.026** |
| flat_foi_up (equal) | 0.0023 | +0.121 |

All three are orthogonal. So the observed stability of `foi_up` across the three
horse races — 0.0920 alone, then 0.0952, 0.0939, 0.0982 — is **exactly what
orthogonality predicts and is not evidence of anything.** It was reported as
though it were.

### What the regressions do establish, stated correctly

Not a contest but a comparison of independent signals: **the true wiring
predicts (0.095, t 2.98) and a randomly rewired network of identical
concentration does not (0.005, t 0.75).** Predictability is specific to the
actual edges rather than a property of network-shaped weightings in general.
That is the finding, and it survives the correction — it just was never about
one term stealing from another.

### And for the size placebo, the correlation IS the test

The worry was that input-output weights are a proxy for partner size: real
partners are large and liquid, so a linkage-weighted average might be a
size-weighted average wearing a supply chain. **If that were true the two series
would be nearly identical. They correlate at 0.026.** The weights are not a size
proxy, and that single number settles it more cleanly than the regression it was
buried under — where `capw` carries a standard error of 0.110 against the real
signal's 0.031 and could not have discriminated much of anything.

Why `capw` is so imprecise is worth writing down: for every target, the
foreign-other-industry source set is ~97% of all cells, so a cap-weighted
average over it is nearly the same number for every target. Its cross-sectional
variation comes almost entirely from *which country is excluded* — variation
`country_lag` already spans. It is structurally the flat placebo with a heavier
tilt, not an independent economic hypothesis.

The estimator now prints the correlation column beside the dispersion column,
with the reading order stated: **second column first.**

---

## OBS-013 — the microstructure explanation did not survive either

`--max-stale 0.25` drops every cell-month where more than a quarter of the
constituent firm-months carried a stale price — 35,842 of 344,318, leaving
279,954 observations and a median cross-section of 932 cells instead of 1,104.

| | default | stale-screened |
|---|---|---|
| foi_up, pooled | 0.0920 (2.93) | **0.0951 (3.02)** |
| foi_up, 1996–2004 | 0.2576 (3.60) | **0.2553 (3.61)** |
| foi_do, pooled | 0.0508 (3.25) | 0.0391 (2.18) |
| foi_up, 2015–2024 | −0.0184 (−0.54) | −0.0175 (−0.51) |

The upstream coefficient does not move — 0.2576 to 0.2553 in the decade that
carries the result. Non-trading was the most plausible remaining mechanical
explanation for a lead-lag effect concentrated in a thin early cross-section,
and dropping the non-trading cells changes nothing.

The downstream channel does weaken, 0.051 to 0.039 (t 3.25 to 2.18). Worth
recording rather than smoothing over: some of the downstream result was stale
prices, and the two directions should not be quoted as though they were equally
robust.

### Where that leaves the four alternatives

| | status |
|---|---|
| concentration | ruled out — rewired network flat |
| partner size | ruled out — correlation 0.026 |
| stale prices / non-trading | ruled out — screen does not move it |
| **the effect is the first decade** | **unexplained and dominant** |

foi_up is 0.258 in 1996–2004, 0.055 in 2005–2014 and −0.018 in 2015–2024. Every
mechanical explanation offered so far has failed, which makes the decay the
finding rather than a caveat on one. The three candidates named in OBS-010 —
early-sample fragility, arbitrage, dilution as occupied cells grew from 809 to
2,066 — remain untested, and the pooled 0.092 remains the average of a decaying
series.

---

## DEF-074 — the return panel, audited line by line

An adversarial review of `build_return_panel.py` that executed the module's own
functions rather than reading them. Seven defects, in descending order of what
they would have cost.

### Two that were ACTIVE

**The screens ran in the wrong order, and the correction leg of every unit
change survived unflagged.** `apply_screens` nulled implausible records in its
first pass; the pair test then read `ret_local`, found `None`, and skipped the
pair. For a Polish stock going 0.11 → 2012.50 → 0.12, the +1,829,400% leg was
killed and its **−99.99% partner reached the panel with no flag at all**. The
full run reports 891 implausible records, so up to 891 partners were exposed.

Compounding it, the ceiling is one-sided by construction: a return is bounded
below by −1, so `abs(v) > 9` can only ever fire upward. Nothing in the module
reaches a large negative artefact except the pair test — which was the thing
being starved. The pair test now runs on a snapshot taken before any kill, and
every kill is applied last.

**The `stale` flag was never set on CRSP rows.** It was written only inside the
Compustat Global reader, so `n_stale` was identically zero for every US
cell-month and `--max-stale` dropped non-US cells and never a US one. The
stale-price sensitivity reported in OBS-013 was therefore **a screen aligned
with the country dimension the study compares across** — the DEF-060 error in a
new place, in the very run offered as evidence against a microstructure
explanation. The US arm now flags `retx == 0`, the exact analogue of the global
arm's `pxr == 1`, and OBS-013 has to be re-run before it means anything.

### One that was structural and lost data from BOTH arms

Suppression of the CRSP/global overlap was keyed on the **CCM link's date
spans**, not on the months the US arm actually emitted. Two holes, both silent:

- A gvkey whose US listing carries a share code the filter excludes — 12,
  ordinary common incorporated outside the US, or an ADR — was counted
  `crsp_not_common` and written nowhere, while its foreign listing was counted
  `skip_crsp_covers` and also written nowhere. **The firm had no returns at
  all**, split across two innocuous counters. These are exactly the
  cross-listed non-US firms the study is about.
- A link ending mid-month put that whole month inside the span while the
  day-level lookup rejected the msf row. Every link that ends mid-month lost
  its final month.

The US arm now runs first and records what it wrote; the global arm suppresses
against that set. And the comment describing the share-code filter was wrong —
it called 11 the incorporated-outside-the-US code. It is 12. The error is why
the hole stayed invisible.

### Four more, and the two that turned out to be latent

`emit_firm_month` described only the classes that **survived**. `n_issues`,
both capitalisations and the flag union were computed over the screened subset,
so a firm whose 90%-of-cap class was nulled emitted a row reading `n_issues=1`
with a market cap an order of magnitude too small and no flags — a clean
single-class firm-month, with no trace. Now computed over every primary issue,
with a `partial_classes` flag.

`load_fx`'s single-quote branch **assumed the base was USD and never checked**.
If the vendor shipped a sterling-quoted table the anchors could not detect it:
with GBP-per-unit values all six pass (JPY 0.0052, GBP 1.00, EUR 0.85, CHF
0.88, CAD 0.58, AUD 0.52). The guard whose entire purpose is to make a
mislabelled numeraire impossible would have stayed silent. Now a hard exit.

`adj_artefact` keyed on the price ratio alone, so a genuine +350% month
containing a 5-for-1 split (price 10 → 9, `ajexdi` 5 → 1) was nulled. Splits
cluster after run-ups, so the screen trimmed the right tail exactly where real
extreme returns live. It now also requires the adjustment factor itself to move
by more than 50×.

`delist_no_monthly_row` counted events whose permno **did** have a monthly row
that was dropped by the link or share-code join — and non-common equity delists
constantly, so the counter was dominated by rows that exist.

Two findings were real in the code and **absent from the data**, which is worth
recording as precisely as the active ones. `trfd` appearing or disappearing
mid-series would divide a total-return level by a price-only one and return the
dividend factor as a return: measured across three sampled years, **0 of
1,318,910 rows**. CRSP's −66/−77/−88/−99 missing-value codes would be written
into the panel as returns under `--screen none`: **0 of 5,153,763 cells**. Both
are now guarded, and the guards cost nothing precisely because they never fire.

Also: the duplicate detector could only ever see a CROSS-arm collision, so two
permnos linked to one gvkey in the same month would have been written twice and
reported as "(none)". It is now order-agnostic and counts same-arm duplicates
separately. And the two FX legs of a cross rate were each that pair's own last
quote in the month; requiring a single shared month-end costs 1.9% of
currency-months (measured), so a 7-day tolerance is used instead — it skips 37.

---

## DEF-075 — the placebo was not the placebo it was described as

Two defects in the study layer, both of which weaken claims already made.

**The permutation placebo was not concentration-matched.** `signal_block`
permuted rows of the **full** weight matrix and masked to `foi` afterwards. A
target's weight vector is 63–76% domestic, and `foi` covers ~97% of rows, so
almost all of that domestic mass landed inside the placebo — giving it a
handful of enormous weights. On a synthetic check, median effective partners
fell from ~130 to ~24 and cross-sectional dispersion rose 2.5×. **The signature
is visible in the committed output**: `perm_foi_up` dispersion 0.0483 against
`foi_up`'s 0.0192, a ratio of 2.52.

So the sentence written in DEF-073 — that the placebo "was not starved of
variation" and had "ample power" — described the wrong object. It had *more*
variance because it was *more concentrated*, which is not the same placebo at
all, and a noisier signal makes its own null easier to obtain. The fix is one
line, mask before permuting, and **the placebo must be re-run before the
conclusion in OBS-012 stands.**

**Single-firm cells entered the signal at full weight.** The estimator drops
cell-months with fewer than two firms from the left-hand side, on the stated
ground that a one-stock cell is not a portfolio. `load_cell_returns` applied no
such filter, so the regressor was built from every cell-month including
singletons — **36.7% of occupied cells in 1996 against 23.0% in 2024**. The leak
is concentrated in precisely the decade that carries the result, and
cross-autocorrelation with individual illiquid small caps is the
non-synchronous-trading story the screen exists to prevent. Source and target
now use the same bar.

Two smaller ones from the same review. `cells_with_returns` was **assigned**
inside the year loop, so the panel-wide figure of 1,768 was the count for
reference year 2022 alone; the true figure is 2,097. And the reference-year
clamp reported only its high side: a calendar year served a table from AFTER
the lag asks for is a forward-looking network, and that direction printed
nothing.

---

## DEF-076 — the checker, audited against itself

The harness was stubbed with a check that flags every file in the tree and
detects nothing, and the self-test was re-run. **Eleven of fourteen cases still
printed CAUGHT.** The rule was mechanical: any plant that creates a new file is
defeated, because the differential is "a finding the clean tree does not have"
and a per-file message names the new path.

Requiring the finding to NAME the planted artefact took it from 11 to 9 — not
enough, because a check that names every file also names that one. What closes
it is a **negative control**: a third tree containing one benign new file, with
the check required to stay silent on it. Under the blind stub the run is now
**0 CAUGHT, 14 NOISY**. Reaction is not discrimination, and the self-test can
now tell them apart.

Two cases were vacuous on their own terms. "No username available at all"
planted nothing and asserted on a message the clean tree also produced. Both
`expect` cases searched only the dirty tree, so they passed on pre-existing
conditions. Both are differential now, and checks [7] and [8] — which had no
planted case at all, while the module docstring claimed every check was
exercised — have one each.

### Six checks were weaker than their output implied

**[9] never read `script_sha256`.** `provenance.record` has always written it
and nothing ever compared it, so a result produced by an older version of its
own script was undetectable — and **two of the four committed results were in
exactly that state while the check printed green.** An input hash cannot see a
change in the code that turned those inputs into a number.

**[3] was near-tautological.** It compared each manifest row to the sidecar the
manifest was *generated from* (`download.write_manifest` builds it from the
sidecars), and never opened the raw file. The line "6 of 6 verified against
sidecars" read as data integrity and was not. It now re-hashes the file itself:
**63 raw files, all matching.** The group-path rule also special-cased
`manifest_raw_icio_*` and flattened every other underscore, so
`manifest_raw_wrds_returns.csv` looked in `data/raw/wrds_returns/` — the largest
pull in the study was permanently "NOTHING VERIFIED", and the message blamed
absent data that was sitting on disk.

**[7] treated four of the five parse failures as advisory.** Only messages
containing "syntax" were hard, so `unexpected indent`, `unindent does not
match`, `inconsistent use of tabs and spaces` and `cannot contain null bytes`
were printed as advice and the file was then counted in "N files, no undefined
names" — green over a module never analysed, which is DEF-054 exactly.

**[5] could be silenced by renaming.** Moving the suite out of the `test_*.py`
glob and dropping in a three-line stub produced `3/3 passed` and a green gate.
The test files are already in `manifest_scripts.csv`; they are now required to
still exist and still run.

**[4] missed the files that drive the pipeline.** `sic_to_icio.csv` — sibling of
`naics_to_icio.csv`, generated, read by `build_pit_panel.py` — was one line
short of `HASHED_DATA`, and none of the seven `.ps1` runners was hashed at all.
Both are now covered.

**[8] dropped a claim whose target vanished** instead of failing it, and printed
green when it had checked nothing.

**[1] missed the quoted-key form.** `{"password": "..."}` — the shape of every
JSON config and every Python dict literal — matched neither pattern list,
because the character after the keyword is a quote rather than a separator.

### And four tests were not testing

`test_no_isic_code_is_claimed_by_two_industries` **had no assertion at all**;
its body called the loader and stopped, so deleting the collision guard it is
named for left it green. It now builds a colliding table and requires a raise —
verified by mutation. `test_gics_plausible_uses_only_real_icio_industries` was
vacuous against an empty table. `test_the_published_sic_map_...` returned early
when the artefact was missing, so **deleting the published SIC map passed the
whole suite** — and since it was also absent from `HASHED_DATA`, nothing in the
repository would have noticed.

### Still open, and named rather than fixed

- **Checks [1] and [2] define their scope by directory name and never ask git
  what is tracked.** A vendor extract committed inside `data/` is invisible to
  both. There is no `.git` yet, so nothing is committed today, but the premise
  the whole scope rests on is unasserted.
- 19 of 28 modules are imported by no test, including `build_cell_returns.py`,
  which produced `portfolio_month.json`.
- Check [10] does not cover `.ps1` driver invocations — about fourteen of them,
  including the one whose breakage motivated DEF-069.
- Check [2]'s allowlist has no document-level budget: 35 tables × 80 names is
  the DEF-023 magnitude and would pass.
- Eleven tests assert on committed artefacts rather than behaviour.

---

## DEF-077 — the second pass, on the fixes themselves

The corrections in DEF-074 to DEF-076 were re-reviewed against the pre-fix
snapshot. All ten held. **They also introduced twelve new defects**, which is
the number worth remembering: a fix round is a change round, and changes made
quickly under the confidence of having just found something are not safer than
the code they replace.

Four mattered.

**The `continue` I added to stop double-flagging hid a screen from the mode
that exists to measure screens.** A record that is both implausible and an
adjustment artefact stopped being counted as the second under `--screen none` —
and `--screen none` is the only way to see what the screens cost. A record can
be both; the `continue` is gone.

**`Tally` grew to about a gigabyte.** Making the duplicate detector
order-agnostic gave it two sets over every linked row — roughly 3.5m
gvkey-months — inside a class whose own docstring exists to explain avoiding
exactly that. It now tests membership in the `emitted` dict the run already
holds, which is also the sharper statement: after DEF-074 a cross-arm duplicate
is definitionally a suppression failure, so there is nothing else to look for.

**The portfolio weight stopped matching the return it weights.** Making
`emit_firm_month` describe the whole firm rather than the surviving classes was
right for `n_issues`, the flags and `mktcap_usd` — and wrong for
`mktcap_usd_lag`, which is a portfolio weight. A firm whose 90%-of-cap class
was screened away would have entered its cell portfolio at ten times the weight
of the return it contributes, and preferentially in its noisiest months. The
cap is now firm-wide and the weight covers the classes the row actually
reports, with the asymmetry stated where both are computed.

**A self-test case was made to depend on a git-ignored file.** Rewriting the
vacuous username case as a real differential left it needing `wrds_user.txt` in
the clean tree — and the documented `$WRDS_USER` workflow leaves none, so on a
fresh clone both trees would report the same thing, the differential would be
empty, and the gate would go red for a reason unrelated to any check. The case
now seeds the file into every tree it builds.

The other eight were counters printed nowhere, a dead `used_delist` the linter
cannot see because a mutated set counts as used, a dead tuple unpacking, a
docstring describing a job its function no longer does, a line printed above
the line it qualifies, and — the one worth keeping — check [7] matching
`"indent"` against the whole reporter line **including the file path**, so a
repository checked out under a directory with that substring would promote
every advisory to a hard failure. The keyword now matches the message only.

Also corrected: check [9]'s new missing-input rule was a hard fail, which would
have failed the gate for a panel legitimately built before the cell map exists —
`coverage_trade` skips itself and says so in that case. `provenance.record`
now takes an `optional` set, and only a missing REQUIRED input fails.

### What the second pass could not settle

`delist_no_monthly_row` is better and still not right: `seen_permnos` means
"had any in-window monthly row", not "had a row in the delisting month". A
permno that trades in January, delists in December and has no December row is
still uncounted.

And the reviewer's own measurement of the placebo fix is the most useful number
to come out of the pass. Simulated on a realistic 4,028-cell grid:

| | foi mass retained | median effective partners |
|---|---|---|
| real signal | — | 1,404 |
| permute-then-mask (before) | 1.373 | 213 |
| mask-then-permute (after) | 0.968 | 1,359 |

The old placebo carried **37% more mass than the foi block actually has** and
collapsed effective partners by a factor of 6.6. It was not the same network
rewired; it was a much more concentrated one. The new version loses 3.2% of
mass to the re-mask and tracks the real concentration closely.

---

## OBS-014 — the corrected pipeline answers a different question than the broken one

The three defects in DEF-074/075 were fixed and everything re-run. The result
changed, and it changed in the direction the audit predicted.

| foi_up (suppliers) | before | after |
|---|---|---|
| pooled | 0.0920 (t 2.93) | **0.0497 (t 1.62)** |
| 1996–2004 | 0.2576 (t 3.60) | 0.1895 (t 2.70) |
| 2015–2024 | −0.0184 (−0.54) | −0.0592 (−1.62) |

| foi_do (customers) | before | after |
|---|---|---|
| pooled | 0.0508 (t 3.25) | **0.0608 (t 3.63)** |
| 1996–2004 | 0.0781 (t 2.26) | **0.1041 (t 2.81)** |
| 2005–2014 | 0.0760 (t 3.09) | **0.0804 (t 3.10)** |

**The upstream channel loses 46% of its pooled coefficient and its
significance.** Removing single-firm cells from the source set — 156,108
cell-months, 30% of the panel — took it from t 2.93 to t 1.62. That is exactly
the leak the audit named: the estimator refused one-stock cells on the left and
the signal was built from them anyway, concentrated in the early sample.

**The downstream channel went the other way.** It is now larger, more
significant, and significant in two periods rather than one.

A conjecture about why, offered as a conjecture: upstream weight concentrates
on domestic and small supplier cells, which is where the singletons are;
downstream weight concentrates on large customer cells, which is where they are
not. If that is right, the singleton contamination was mostly an upstream
phenomenon and removing it was always going to be asymmetric. It is testable —
compare the singleton share of each component's weight — and has not been
tested.

### What the asymmetry means, if it holds

News about a cell's **customers** predicts its return; news about its
**suppliers** does not. The order book is the channel, not the cost base. That
is the direction the customer-momentum literature would predict, which is mild
evidence for it and also a reason to be careful: a result that agrees with what
one expected is the easiest kind to stop interrogating.

### The placebo is now a fair comparison

Before the DEF-075 fix, `perm_foi_up` had a cross-sectional dispersion of 0.048
against the real signal's 0.019 — a ratio of 2.5 — because the permutation was
dragging domestic weight into the placebo. After: **0.022 against 0.017, a
ratio of 1.3.** The rewired network is still flat (0.014, t 1.04; downstream
0.008, t 0.70), and that null now means what it was claimed to mean the first
time. *(Upstream reads 0.013 at t 0.99 after the REV-012 rebuild; the other
three figures in this paragraph are unchanged. Flat either way. REV-012.)*

### Two things the corrected run makes visible that the old one hid

`skip_crsp_covers` fell from **152,170 to 1,556** (1,567 after the REV-012
rebuild). The old suppression was
keyed on CCM link spans and was discarding roughly 150,000 global firm-months
for firms the US arm never actually wrote — the DEF-074 hole, and it was two
orders of magnitude larger than the guess in that entry.

`adj_artefact` fell from **115 to 15**. The stricter rule — the adjustment
factor must itself move by more than 50x — dropped 100 false positives, which
were genuine large returns in months containing ordinary splits.

*(As measured in the OBS-014 run. `return_panel.json` now reports 112, which
does not contradict this entry and is not a regression of it: DEF-086,
seventeen entries later, made the screen two-sided — it fires on a factor that moves by
more than 50x in EITHER direction, where this version only caught one. The
100 cases dropped here were dropped for the reason given; the ~97 that came
back came back through a different and wider rule. Read the two entries
together or the counter looks like it undid itself. Noted REV-012 §11.)*

Also newly visible: `partial_classes` fires 5,489 times, `reversal` rose from
716 to 1,109 (the ordering fix reaching partners it used to skip), and `stale`
rose from 881,270 to 920,324 as the US arm started flagging its own
non-trading months. *(As measured in this run. After the REV-012 rebuild:
5,490, 1,115 and 920,324 — the last unchanged. The DEF-095 delisting-month
recovery added rows the `reversal` screen then saw.)*

### Still not settled

The upstream decay profile is now incoherent — t 1.62 at one month, 2.06 at
two, 1.21 at three. A signal whose two-month lag is more significant than its
one-month lag is not decaying, it is fluctuating, and it should not be read as
a diffusion profile in either direction. *(As measured in this run. After the
REV-012 rebuild: 1.61, 2.11, 1.21. The shape is the same and REV-012 §3 is
what finally read it — this paragraph noticed the two-month lag was the
significant one and filed it as incoherence rather than as a finding, four
entries before anyone checked whether it held in the other three
specifications. It does.)*

The `--max-stale 0.25` sensitivity has not been re-run on the corrected
pipeline; the committed variant predates the fixes and check [9] says so on
every run. Until it is, the non-trading alternative is addressed only by the
flag now existing on both arms, not by a measurement.

*(**Superseded, and it was superseded within this same entry.** "The stale
screen leaves the answer intact", further down this entry, reports the re-run this
paragraph says has not happened, and `results/variants/`
`l1_given_l0__max_stale=0.25.json` has since been rebuilt twice more — its
recorded inputs are the current panels and check [9] verifies them, so the
second sentence is false as well as the first. A paragraph saying "this has
not been measured" is a claim with an expiry date in the same family as the
ones REV-012 §11 collects, and it is the only one of them that survived that
sweep — the sweep was looking for stale *numbers* and this paragraph has
none. Found in REV-012's second document audit.)*

And the decade question from OBS-010 is untouched: both channels are zero in
2015–2024 while the space available to them grew by a third.

---

## OBS-015 — the conjecture in OBS-014 is wrong, and the stale screen changes nothing

Two results, one of which refutes something written yesterday.

### The singleton conjecture is refuted

OBS-014 offered a reason the min-firms fix hit the two directions differently:
upstream weight concentrates on domestic and small supplier cells, where the
singletons are, and downstream weight on large customer cells, where they are
not. It was labelled a conjecture and marked untested. It is now tested.

Share of foreign-cross-industry linkage weight pointing at cells holding
exactly one firm:

| ICIO year | upstream | downstream |
|---|---|---|
| 1997 | 14.9% | **19.1%** |
| 2003 | 13.8% | 12.3% |
| 2010 | 12.4% | 12.0% |
| 2021 | 11.2% | 11.1% |

**They are the same, and in the early period the downstream channel has MORE
singleton exposure, not less.** The proposed mechanism predicts the opposite of
what the data show. It is wrong and it is struck.

So the asymmetry is unexplained. What can be said without a mechanism:
decomposing the pooled fall, upstream moved in all three periods when 30% of
source cell-months were removed — 0.258 to 0.189 in the first decade, 0.055 to
0.034 in the second, and −0.018 to −0.059 in the third, the last contributing
about a third of the total decline. **A coefficient that moves that much under a
coverage change of this size was never well identified.** Downstream moved too
(0.078 to 0.104 in the first decade) but stayed significant throughout.

That is a statement about robustness, not about economics, and it is as far as
the evidence goes. Writing a plausible mechanism and testing it took twenty
minutes; had it not been tested it would have sat in this log reading as an
explanation.

### The stale screen leaves the answer intact

`--max-stale 0.25` now drops US cell-months too — 36,074 of 353,006, leaving
283,855 observations and a median cross-section of 939 cells instead of 1,102.

| | default | stale ≤25% |
|---|---|---|
| foi_do pooled | 0.0619 (3.68) | **0.0570 (3.09)** |
| foi_do 1996–2004 | 0.1046 (2.83) | 0.1035 (2.61) |
| foi_do 2005–2014 | 0.0834 (3.17) | **0.0872 (3.15)** |
| foi_up pooled | 0.0493 (1.61) | 0.0438 (1.40) |
| foi_up 1996–2004 | 0.1902 (2.72) | 0.1791 (2.56) |

The customer channel survives on a screen that now actually bites both arms:
still significant pooled and in two of three periods. The supplier channel is
still not significant pooled under any specification tried.

The permutation placebo under the same screen: upstream 0.005 (t 0.33),
downstream 0.006 (t 0.48). Flat.

One thing to watch rather than report: 2015–2024 upstream is −0.0685 with
t = −1.81 under the stale screen, a marginally significant NEGATIVE. With
foi_up failing every other test, the most likely reading is noise in a
three-way period split, and it should not be written up as a sign flip.

### Where the study stands

| alternative | verdict |
|---|---|
| country / sector | controlled, both channels |
| concentration | rewired network flat, on a now fairly-matched placebo |
| partner size | correlation 0.074 downstream, 0.038 upstream |
| non-trading | screen bites both arms; downstream survives |
| **upstream is a real channel** | **no — t 1.0–1.6 pooled at a one-month lag, fails every specification** *(at a two-month lag it does not: REV-012 §3)* |
| **downstream is a real channel** | survives everything tried so far |
| **why both die after 2014** | untested |


---

## OBS-016 — the country control the study was using was the weak one

Two specifications the estimator's own docstring names as its protections had
never been run against the corrected pipeline. The docstring said `--include
dom` and `--include fsi` exist so that "if b4 only survives when `dom` is
excluded, the channel is a country bet", and then the study reported b4 and b5
without ever excluding-and-including. A reviewer reading the repository before
either was executed asked for the second by name: *if `foi` is genuinely
cross-industry it must survive within-country-month demeaning.* Recording that
the request preceded the run, because a specification chosen after seeing which
one helps is not a robustness check.

Both have now run. Between them they change which channel the repository claims
and which it retracts.

### The strictest country control makes the customer channel STRONGER

`--country-fe` demeans the outcome and every regressor inside each
(country, month) cell. What is left is variation between INDUSTRIES INSIDE ONE
COUNTRY IN ONE MONTH — which is what a cross-industry claim is supposed to
mean. `country_lag` is dropped because the fixed effect absorbs it exactly, and
the intercept with it; the first implementation kept both, produced a singular
design matrix in every month, and reported `NOTHING ESTIMATED`.

347 cross-sections, 1996-02 to 2024-12, 330,667 cell-months.

| foi_do (customers) | pooled | 1996–2004 | 2005–2014 | 2015–2024 |
|---|---|---|---|---|
| country-lag control | 0.0619 (3.68) | 0.1046 (2.83) | 0.0834 (3.17) | 0.0023 (0.11) |
| **country×month FE** | **0.0636 (5.26)** | **0.1091 (4.98)** | **0.0663 (3.09)** | 0.0202 (1.26) |

The coefficient barely moves and the t-statistic rises by half. That is the
direction that matters. A country bet mislabelled as a network effect would
shrink when country is absorbed exactly rather than proxied by one lagged
number per country; this does the opposite.

### And it halves the supplier channel — but the first draft of this entry said "kills", and that did not survive

| foi_up (suppliers) | pooled | 1996–2004 | 2005–2014 | 2015–2024 |
|---|---|---|---|---|
| country-lag control | 0.0493 (1.61) | **0.1902 (2.72)** | 0.0323 (0.79) | −0.0592 (−1.62) |
| **country×month FE** | 0.0285 (1.37) | 0.0696 (1.70) | 0.0073 (0.25) | 0.0131 (0.35) |

The largest significant upstream result in the study — 0.1902 at t = 2.72
*(this said "the one significant upstream result in the whole study", and six
estimates across the committed artefacts refute it — two of them under the
fixed effect. The six are listed in full in REV-009/DEF-093's summary and in
README.md; the table thirteen lines below shows three of them and is not the
whole count, which an earlier version of this note implied it was.
Corrected REV-010, re-scoped REV-012.)* in
1996–2004 — falls to 0.0696 at t = 1.70 when country-month is absorbed. It
loses two thirds of its size, not just its significance, and every other
upstream number is unchanged or closer to zero. This entry was first written
with the sentence *"the supplier result was a country effect"*, and then the
same-sample decomposition below was run and that sentence did not survive it.

**On the restricted sample the fixed effect does not remove the significance.**
The decomposition re-estimates everything on the 255,968 cell-months that
survive the `dom`/`fsi` coverage screen, and on those rows, in 1996–2004:

| 1996–2004, foi only | full sample | dom/fsi sample |
|---|---|---|
| country-lag control | 0.1902 (2.72) | 0.1837 (2.61) |
| country×month FE | 0.0696 (**1.70**) | 0.1186 (**2.69**) |

Same specification, same estimator, same period, two samples that differ by a
coverage screen — and the fixed effect halves the coefficient in both but only
crosses back over the significance line in one. So what the fixed effect does
to the early upstream coefficient is real and large; what it does to the
*t-statistic* is not stable across samples, and a claim resting on which side
of 2.0 a number lands cannot be made from one of them.

**What survives, stated at the width the evidence supports:**

- the upstream channel is insignificant POOLED AT A ONE-MONTH SIGNAL LAG under
  every specification tried — t = 1.61, 1.40, 1.37, 1.03 across the four — and
  pooled is the estimate with the sample to support it. *At a two-month lag it
  is not: 2.11, 2.16, 2.05, 2.23 across the same four, in the decay block of
  the same four artefacts. Found in REV-012, which is the first time anyone
  read that table against this sentence;*
- absorbing country-month costs it between a third and two thirds of its
  1996–2004 coefficient, which is a large effect and is not in dispute;
- whether anything is left after that is sample-dependent, and this study
  cannot presently say which sample is the right one.

Calling it "a country effect" was a conclusion drawn from the specification
that happened to be run first. The correction cost nothing here because the
check that produced it was already scheduled; it would have cost a great deal
had this file been published in between. **This is the third time in this log
that a clean sentence has been written before the test that could refute it —
DEF-073 and OBS-015 were the others — and the pattern is not that the
conclusions were careless. It is that a sentence gets written the moment the
first supporting number arrives, and everything after that is read as
confirmation.**

The marginally-negative 2015–2024 upstream coefficient noted in OBS-015 as
"one thing to watch rather than report" does disappear under the fixed effect:
−0.0592 (−1.62) becomes +0.0131 (0.35). Not reporting it was the right call.

### The placebos run inside the demeaning, and stay flat

The permutation placebo was re-run under the fixed effect rather than assumed
to carry over:

| | foi_up | foi_do |
|---|---|---|
| true wiring | 0.0253 (1.23) | **0.0596 (4.80)** |
| randomly rewired | −0.0002 (−0.02) | 0.0065 (0.65) |

Same concentration, shuffled partners, both demeaned within country-month:
nothing. Cross-sectional dispersion 0.0225 for the downstream placebo against
0.0206 for the real downstream signal, so this is a fair comparison and not a
comparison with a constant. (This sentence used to pair 0.0221 — the UPSTREAM
placebo — with the downstream real signal: two populations in one sentence,
which is a defect this log has named more than once. The matched pairs are
0.0225 vs 0.0206 downstream and 0.0221 vs 0.0174 upstream, and the argument
holds on either. Corrected DEF-093.) The size placebo correlates with the real
signal at 0.074 downstream and 0.038 upstream. *(This quoted a single number — then 0.036, the upstream one — beside a
downstream argument: the same one-number-for-two-populations defect DEF-085
fixed in README.md and this sentence kept. Corrected REV-010.)*

**One number in that output must not be read as a finding.** The equal-weight
placebo comes back at −0.931 with t = −3.55 on the upstream leg. Its
cross-sectional dispersion is 0.0020 — a regressor that is nearly a global
constant, collinear with what the fixed effect has already removed. The
estimator prints the dispersion column above the regressions for this reason.
A significant coefficient on a signal with no cross-sectional variation is an
artefact of the specification, and the only honest thing to say about it is
that the flat placebo cannot be identified here at all.

### The decomposition, on the same cell-months

Adding `dom` and `fsi` also shrinks the sample — 332,192 observations to
255,968 — so a fall in `foi_do` could be composition rather than the new
regressors. Restricting the baseline to the enlarged specification's exact
sample separates the two:

| | foi_up | foi_do | n |
|---|---|---|---|
| **country-lag control** | | | |
| foi only, full sample | 0.0493 (1.61) | 0.0619 (3.68) | 332,192 |
| foi only, same sample | 0.0383 (1.21) | 0.0649 (3.48) | 255,968 |
| + dom + fsi, same sample | 0.0239 (0.80) | **0.0373 (2.00)** | 255,968 |

*(The `same sample` row was labelled `full sample` here for two rounds, so the
table appeared to show a fall from 0.0649 to 0.0373 across a sample change that
had already happened. The artefact's own `note` warns that the full-sample row
is printed for reference and must NOT be differenced against the third; the
label made exactly that mistake available. Corrected DEF-093.)*
| **country×month FE** | | | |
| foi only, same sample | 0.0305 (1.26) | 0.0693 (4.77) | 255,968 |
| + dom + fsi, same sample | 0.0243 (1.03) | **0.0479 (3.24)** | 255,968 |

*(These two rows read 255,185 for two rounds, against the 255,972 the prose
nine lines above and README.md both gave, and against
`same_sample_decomposition.json`, which records `n_common` and
`n_with_dom_fsi` as the same number for BOTH regimes. 255,185 is
`pooled.total_obs` from a different artefact — the FE-usable row count after
singleton country-months are dropped, which is not the sample. (Both numbers
moved in the REV-012 rebuild: the sample is now 255,968 and that artefact's
`pooled.total_obs` is 255,181. The defect was the confusion of two
definitions, and it does not depend on which vintage of the numbers is read.)
One column, two definitions, in the table DEF-093 rewrote to fix a mislabelled
row. Corrected REV-011.)*

Under the weak country control the customer channel lands exactly on the line:
t = 2.00 (2.0 to the second decimal, 1.99988 unrounded). Under the strict one
it is 3.24. Both falls are real — the components are correlated and `foi_do`
should lose something to them — but the fall is 43% of the coefficient under
the country-lag control and 31% under the fixed effect, and only the second
leaves a result that is not a coin-toss.

*(This sentence read "does not survive its own siblings: t falls to 1.93"
before the REV-012 rebuild, when the number was 1.93. It is now 1.99988, and
the honest report of a t-statistic sitting on 2.0 is that it is uninformative
in both directions — it neither survives nor fails, and any sentence claiming
either would be an artefact of the fourth decimal. The conclusion drawn from
it here does not change, because that conclusion never rested on this cell:
it rests on the 43%-versus-31% contrast and on the fixed effect's 3.24. The
reason to record this at all is that the pre-rebuild sentence would have
survived a numbers-only update — swap 1.93 for 2.00 and "does not survive"
reads as still-true prose around a number that no longer says it. Recorded
REV-012 §3.)*

**And by period, on the same intersection.** The pooled row can hide a
reversal inside one decade, and here it hides two:

| foi_do, same sample | 1996–2004 | 2005–2014 | 2015–2024 |
|---|---|---|---|
| country-lag, foi only | 0.0934 (2.20) | 0.0849 (2.82) | 0.0195 (0.89) |
| country-lag, + dom + fsi | 0.0726 (1.70) | 0.0379 (1.24) | 0.0052 (0.24) |
| **FE, foi only** | 0.1078 (3.52) | 0.0670 (2.78) | 0.0372 (1.97) |
| **FE, + dom + fsi** | **0.0862 (2.84)** | 0.0333 (1.30) | 0.0285 (1.47) |

The customer channel survives the decomposition **pooled** and in
**1996–2004**, and it does not survive it in 2005–2014: t falls from 2.78 to
1.30 on identical rows. The pooled t of 3.24 is carried by the early period.
That is a narrower result than "it survives", and the narrower version is the
one this repository is entitled to.

Two smaller things visible only here. On the restricted sample the late-period
customer coefficient under the fixed effect is 0.0372 at t = 1.97 rather than
the 0.0202 at t = 1.26 the full sample gives, so **the death of the channel
after 2014 is itself somewhat sample-dependent** — a hair short of the t = 2
line this file uses throughout, and not as flat as the headline table
suggests. (It clears 1.96. This file does not report at 1.96, and switching
conventions for one cell that happens to fall between the two thresholds is
precisely the move that would make the number mean whatever the sentence
around it needed. It is reported short of the line and left there.) And the early-period upstream
coefficient is significant on this sample under every specification including
the fixed effect, which is the finding that forced the correction above.

**What this does and does not license.** It is a fact that the customer channel
survives the decomposition under the stricter country control and not under the
weaker one. The obvious reading — that `dom` (same country, other industry) was
partly doing the country-control job the single lagged country return does
badly, and taking `foi_do`'s coefficient with it — is a mechanism, and this
repository has already had one plausible mechanism struck for being wrong
(OBS-015). It is not tested here and is not claimed. What is claimed is
narrower and enough: the specification that controls country *more* strictly is
the one where the result stands, which is the opposite of what a spurious
country effect looks like.

### Still not settled

The decay profile under the fixed effect is not clean. Downstream runs
5.26 → 2.20 → 3.04 across one, two and three months; upstream *rises*,
1.37 → 2.05 → 2.10. A supplier channel whose t-statistic grows with horizon is
not a supplier channel, and a customer channel that dips and recovers is not a
diffusion profile either. Neither shape is evidence for anything and neither is
explained.

And 2015–2024 remains dead under every specification tried: 0.0202 at t = 1.26
with the strictest control and the largest cross-section in the sample. That is
still the most important open question in the study and it has not moved.

---

## DEF-078 — a diagnostic counter that named the wrong regressor

Found while re-reading `build_rows` for OBS-016, in the code that had just
produced the tables above.

Listwise deletion drops a cell-month if any regressor is missing, and reports
one aggregate count. Because that count cannot say *which* column was
responsible — and a signal file built for one direction drops every row for a
reason the aggregate cannot express — the function also keeps a per-name
counter. It was built by zipping the missing values against `names[3:]`:

```python
extra = [s.get(n) for n in names[(2 if country_fe else 3):]]
...
for nm, v in zip(names[3:], extra):        # <- literal 3
```

Under `--country-fe` there are only two L0 controls, not three, so `extra`
starts at `names[2]` while the labels start at `names[3]`. **Every label was
shifted by one, and `zip` truncated the last one off the end silently.** The
run reported `dropped missing:foi_do 10,984` when the missing regressor was
`foi_up`, and could never report `foi_do` at all. The same run after the fix:

```
  dropped missing:foi_up              10,984
  dropped missing:foi_do               9,158
```

The 10,984 was attached to the wrong name, and the 9,158 did not exist.

*(Both figures as printed by that run. After the REV-012 rebuild the pair is
10,982 and 9,158. The defect was the label, not the count, so the two-row
difference changes nothing here — it is recorded so a reader who re-runs the
command does not think the transcript was invented.)*

The count was right. The cause was wrong. That is the shape that costs the most
time, because it sends a reader to rebuild the file that was not the problem —
and it appeared in the output of the run that produced this repository's
headline table.

Fixed by binding the slice once and using it in both places. A test now builds
a cell-month with `foi_do` present and `foi_up` missing, runs it under
`country_fe=True`, and asserts the counter says `missing:foi_up` and does not
say `missing:foi_do`. Run against the pre-fix source it fails, printing
`{'no_lagged_signal': 1, 'missing:foi_do': 1, ...}` — the negative control this
log now requires of every new test, after DEF-076 found four that passed
against a blind stub.

**The generalisable shape:** a slice computed conditionally in one place and
hard-coded in another is one edit away from disagreeing, and nothing about the
output looks wrong when it does. The same reasoning is why the same-sample
decomposition in OBS-016 was built as a `keyed=True` flag on `build_rows`
rather than as a second row-builder in its own module: a rule implemented twice
agrees until the day it does not, and the table it produces looks identical
either way.

The estimator had already been audited twice. Both audits read the regression;
neither read the counter, because the counter is not the result — which is
exactly why it was still broken.


---

## OBS-017 — the point-in-time network is not a download, and for two thirds of the sample it is not possible

The README said the 2018, 2021 and 2023 ICIO editions' download links "are
injected client-side and have not been captured", and the next-steps list built
on that sentence. **The links were captured on 2026-08-20**, into
`src/fetch/icio_urls.json`, complete with expected byte counts, and
`fetch_icio.py --all-editions` has existed since. The claim had gone stale
inside the repository that checks its own claims — check [8] asserts documented
*counts*, and nothing asserts documented *state*.

Re-harvested from the live landing page on 2026-08-24 to confirm the stored
URLs had not drifted. All four editions' file lists match the stored capture
exactly. That is the cheap half of this entry.

### The release dates the vintage store resolves on were unverified, and one was wrong in the wrong direction

Three of the four carried `release_date_confirmed: false`, and the vintage store
resolves *the latest edition whose release date precedes the formation date* —
so those dates decide which network a backtest is allowed to see.

| edition | stored | verified | source |
|---|---|---|---|
| 2018 | 2018-12-01 | kept | STI WP 2018/15 is dated 2018-06-17; the later date is kept deliberately |
| 2021 | 2021-11-01 | kept | methodology report sits under OECD's 2021/10 path |
| 2023 | 2023-11-01 | **2023-11-14** | OECD publication page for STI WP 2023/08 |
| 2025 | 2025-11-01 | confirmed | OECD announcement |

The 2023 date was thirteen days EARLY, and early is the direction that cannot
be waved through: a date too early hands a backtest an edition it could not
have had, for every formation date in the first half of November 2023. A date
too late only makes the store fall back to an older edition, which is the
conservative error. That asymmetry is now written into the file, and every
edition carries a `release_date_source` string rather than a boolean.

### The part that is not a chore

Two facts about the hosted editions decide what the vintage layer can ever be:

| edition | released | reference years | industries |
|---|---|---|---|
| 2018 | 2018-12 | **2005–2015** | **36** |
| 2021 | 2021-11 | 1995–2018 | 45 |
| 2023 | 2023-11-14 | 1995–2020 | 45 |
| 2025 | 2025-11 | 1995–2022 | **50** |

**The oldest OBTAINABLE edition was released in December 2018.** OECD has
published ICIO editions since well before that — this entry does not claim
otherwise and did not check — but it hosts four, and an edition nobody hosts is
not a vintage anyone can use. So there is nothing for a 1997 formation date to
resolve to, and nothing for a 2010 one either. Both periods in which this study
finds anything must use a network published after the fact, and the best
available substitute — the 2018 edition — starts its reference years in 2005,
so 1996–2004 cannot be given even that. **The look-ahead in the early result is
structural.** It is not an unfinished chore, no amount of downloading fixes it,
and the only honest treatment is to label it.

(The distinction matters and is easy to blur: "no edition existed" would be a
claim about OECD's publication history, which was not checked. "No edition is
obtainable" is a claim about what is on the server today, which was.)

**And the vintages are not the same grid.** 36, 45, 45, 50 industries. The
firm-to-cell concordance, the 4,000-cell grid, the occupancy series, the
signal and every number in the README are 50-industry objects. Using the 2021
vintage means rebuilding the concordance onto 45 industries and re-estimating
the study; what came out would not be a robustness column beside the current
table, it would be a different study. Writing "make the network
point-in-time" on a to-do list concealed that, which is what a to-do line
written from a landing page rather than from the file listing does.

### What is actually worth doing, and it is small

The look-ahead threatens one specific thing: that OECD's revisions between
editions are large enough to move a linkage weight materially. **2021 and 2023
share a 45-industry grid and overlap on reference years 1995–2018.**
Differencing those two editions answers the question that matters without
touching this study's grid at all — one download, one comparison, and it
either bounds the revision effect or shows it is not boundable. That is the
next ICIO step. Nothing above justifies a rebuild until it has run.

---

## OBS-018 — the dilution explanation for the post-2014 death, tested and mostly refuted

OBS-010 named three candidate explanations for the customer channel decaying
from 0.109 (t 4.98) in 1996–2004 to 0.020 (t 1.26) in 2015–2024 — an
early-sample artefact, arbitrage, or dilution — and said "naming three is not
choosing one". This tests the third.

**Dilution is a claim about which cells are in the late cross-section:** it
grew from 933 occupied cells to 1,380, and the claim is that the cells it grew
into are thin and noisy, so the same signal is being read through more static.
If that is right, restricting the late period to the cells that carried the
early result should bring the coefficient back.

`src/study/dilution_test.py` defines `core` as the 691 cells with at least 36
cell-months in 1996–2004, and re-estimates every period on `core` only, under
the country×month fixed effect.

| foi_do | all cells | core cells only |
|---|---|---|
| 1996–2004 | 0.1091 (4.98), n=64,577 | 0.1172 (4.65), n=59,489 |
| 2005–2014 | 0.0663 (3.09), n=125,016 | **0.1041 (3.93)**, n=73,423 |
| 2015–2024 | 0.0202 (1.26), n=142,599 | 0.0331 (1.33), n=71,343 |

Read alone this looks like support: every coefficient rises, and in 2005–2014
it rises by more than half while the t-statistic rises too, on 41% fewer
observations.

### Which is why it is not read alone

Any restriction shrinks the cross-section, and a smaller cross-section moves a
Fama-MacBeth estimate for reasons that have nothing to do with which cells were
kept. So each period is also estimated on 200 RANDOM subsets of its own
cross-section, each carrying the same number of CELL-MONTHS as that period's
core subset, seed fixed and recorded:

> **CORRECTED IN PLACE.** The random-control column below has been rewritten
> twice since it was first published — once by DEF-086 (matching on
> cell-months rather than cell count) and once by DEF-093, which found the
> control was seeded through Python's per-process `hash()` and so was not
> reproducible at all. Neither the numbers in the original table nor DEF-086's
> replacements for them can be regenerated. The table below is the current
> artefact, `results/dilution_test.json`, and it IS reproducible. The core
> estimates and the conclusion are unchanged throughout; only the control
> moved.

| period | core | core t | random mean | 5th | 95th | core percentile |
|---|---|---|---|---|---|---|
| 1996–2004 | 0.1172 | 4.65 | 0.1084 | 0.0968 | 0.1194 | 88% |
| 2005–2014 | **0.1041** | 3.93 | 0.0663 | 0.0435 | 0.0938 | **99%** |
| 2015–2024 | 0.0331 | 1.33 | 0.0216 | −0.0032 | 0.0469 | 77% |

**2015–2024 sits at the 77th percentile of its own random band** — inside it,
which is what matters. Keeping the 691 cells that carried the early result did
nothing that keeping 624 randomly chosen late cells would not also have done.
**Dilution does not explain the death of the channel.**

2005–2014 sits at the 99th, outside the 95th-percentile decision rule — so
there is a dilution effect in the middle period. With 200 draws the
percentile itself carries about three points of sampling error, so this is a
hint and must not be leaned on. It is also the period where the coefficient was
not in doubt.

### What the test leaves standing, which is more interesting than what it removes

The core cells are, by construction, the friendliest sample available: cells
that were occupied through 1996–2004 **and** are still there in 2015–2024 —
long-lived, well-populated, and the exact cells in which the channel used to
work. On that sample the late coefficient is 0.0331 at t = 1.33.

**So the decay is not a composition effect. The same cells stop predicting.**
A cross-section that was 0.1172 in the first decade and 0.1041 in the second is
0.0331 in the third, holding the cells fixed. That removes dilution and it also
removes the weaker version of the early-sample-artefact story, because the
early cells are still there and still measurable — whatever changed, changed to
them and not around them.

Two candidates survive and neither is tested: the channel was arbitraged away
as global data got cheaper, and something about the post-2014 regime — the
2015–2016 commodity collapse, the 2018–2019 tariff round, 2020 — broke the
mapping between a cell's customers and its return. The first predicts a smooth
decline and the second a break. The core-cell series above is closer to a
break than a decline, which is a reason to test the second first and not a
reason to believe it.


---

## DEF-079 — two files filed with no provenance, under a printed success line

Found while acquiring the ICIO 2021 and 2023 blocks for OBS-017's revision
bound — that is, in the first five minutes of using the acquisition path this
repository has been describing as complete since phase 0.

`ingest_icio_manual.py` exists so that a file downloaded by hand leaves exactly
the same trace as one fetched by the script: hashed, filed under its edition,
and written into the manifest. Its docstring names an escape hatch for a
filename published by more than one edition — "dropped straight into the right
folder by hand" — and that is what was done here, because `2011-2015_SML.zip`
is a 2023 name and a 2025 name.

Which lands in this branch:

```python
if os.path.exists(dst):
    if _sha256(dst) == _sha256(src):
        print(f"  [skip] {fn} -> {ed}  (already present, hash matches)")
        touched.add(ed)
        continue                      # <- before the sidecar is written
```

**`write_manifest` builds the manifest FROM the `.meta.json` sidecars.** So the
skip path files the bytes and writes no provenance, and the manifest is then
rebuilt without the file in it. The run printed

```
  [skip] 2011-2015_SML.zip -> 2023  (already present, hash matches)
  wrote manifest_raw_icio_2023.csv  (3 files)
```

except that it wrote two, and the two it wrote were the readmes.

### The reason nothing caught it is worth more than the bug

Check [3] re-hashes every manifest row against the disk. It is a good check.
**It walks the manifest and asks the disk, and nothing walked the disk and
asked the manifest.** A file with no manifest row cannot fail a comparison it
was never part of, so the two zips sat in the tree, unprovenanced, while every
one of the ten checks printed green.

This is the same shape as DEF-046, where the two largest inputs in the study
had no provenance record at all while the README's phase table claimed
otherwise. The lesson did not generalise the first time because the fix was to
add the missing rows rather than to add the direction.

**Both directions now exist.** Check [3] lists each manifest's data directory
and fails on any file present with no row — with the one exemption that matters:
`data/` is git-ignored, so ABSENT data is not a finding on a fresh clone and
never was. Only present-and-unlisted is.

A self-test case plants exactly that — an `unfiled_extract.zip` in the first
manifest's directory — and requires the finding to name it, so the case cannot
be passed by a check that merely reacts.

### And a third thing, which is why the branch was untestable

`ingest_icio_manual.py` did `from download import _sha256, write_manifest`
after putting only `src/` on `sys.path`. Run as a script that resolves, because
Python adds the script's own directory for free. **Imported as
`fetch.ingest_icio_manual` it raises `ModuleNotFoundError`** — so the module
could not be imported by the test suite at all, and the branch had no test
because it could not have had one. Fixed by inserting its own directory too,
and the sidecar writer is now one function called by both paths rather than an
inline block in one of them.

**The generalisable shape, and it is the same one as DEF-078:** a step that is
skipped for a good reason still has to do the parts that were not the reason.
The skip existed to avoid re-copying 122 MB. It also skipped the twelve bytes
of provenance, and nothing about "already present, hash matches" tells a reader
that the second thing happened.


---

## OBS-019 — the network look-ahead is bigger than a year of economic change

OBS-017 established that the point-in-time network cannot be built: no
obtainable edition covers the years where this study finds its result, and the
editions that exist are not the same grid. What it left open is the size of the
exposure. This bounds it.

### What was compared, and why it is 2023 against 2025

The 2023 and 2025 editions share the SML file dialect and overlap on reference
years 1995–2020. 2025 is the edition this study actually reads, so the question
"how much did the last revision move things" measures the exposure that exists
rather than an exposure to a vintage nobody here uses. Reference years 2011–2015
were fetched — two zips, 218 MB — rather than the full ten-block set, because
five overlapping years is enough to bound a distance and 1 GB is not free.

Three things had to be reconciled before anything could be differenced.

**Industries.** 2025 has 50 activities to 2023's 45, and the five extra are
splits, so 2025 is aggregated down. The map is DERIVED from the ISIC division
ranges inside the codes and then asserted to be a total function onto the
coarse partition — every fine code lands somewhere, every coarse code receives
at least one, nothing ambiguous — rather than hand-written. It reproduces
exactly the five splits OECD documents:

```
A01_02 <- A01, A02        B05_06 <- B05, B06        B07_08 <- B07, B08
C24    <- C24A, C24B      C30    <- C301, C302T309
```

A hardcoded map would have been correct today and silent on the day it stopped
being.

**Economies.** 2025 models AGO, ARE, COD and STP explicitly; 2023 has them
inside ROW. ROW's *composition* therefore differs between the editions, so ROW
is not a comparable cell and neither are the four. All five are dropped,
leaving **76 economies and 3,420 common cells**.

**Denominators.** Shares do not add, so the aggregation is done on `Z` and `x`
and the weight matrices are formed afterwards — using
`build_network_signal.weight_matrices`' own construction, not a second copy of
it — then restricted to common cells and renormalised inside the `foi` mask,
which is the normalisation the signal itself applies.

### The number, and the control that makes it mean something

Per source cell, the total-variation distance between its foreign-cross-industry
weight vector under the two editions: **the share of its linkage weight that
would sit on different partners.**

| reference year | upstream TV | downstream TV | upstream cos | downstream cos |
|---|---|---|---|---|
| 2011 | 0.290 | 0.276 | 0.810 | 0.842 |
| 2012 | 0.269 | 0.261 | 0.829 | 0.860 |
| 2013 | 0.271 | 0.265 | 0.837 | 0.856 |
| 2014 | 0.271 | 0.275 | 0.839 | 0.842 |
| 2015 | 0.275 | 0.273 | 0.829 | 0.848 |

A median of **0.20** on the corrected axis — about a fifth of a cell's
cross-border, cross-industry linkage weight lands on different partners
depending on which edition you hold. The 90th percentile runs 0.40 to 0.50
across the five reference years and the two directions — 0.398–0.427 upstream,
0.474–0.504 downstream — and this entry said "0.43 to 0.50", which is the
downstream half only; no upstream year reaches 0.43. Corrected DEF-093. (The
per-year table above is the pre-correction run; the corrected per-year figures
are in `results/icio_revision_bound.json`.)

That number is meaningless alone, so the same statistic is computed **one year
apart inside the 2025 edition** — how far a cell's weight vector moves through
a year of actual economic change, on one fixed grid:

| | median TV |
|---|---|
| 2023 edition vs 2025 edition, **same reference year** | ~~0.2720~~ **0.1954** |
| one year apart, **same edition** | ~~0.1815~~ **0.1343** |
| **ratio** | ~~1.50~~ **1.45** |

**The struck numbers are the ones this entry was first written with, and they
were computed on the wrong matrix axis — see DEF-082.** They are left visible
rather than quietly replaced: the correction moved both magnitudes by about 28%
and left the ratio, and therefore the conclusion, intact, which is worth being
able to see.

**Choosing the wrong vintage moves a cell's weight vector nearly half again as
much as being a whole year stale.** The comfortable answer was available and did not
happen: had the ratio come in below 1, the look-ahead would have been
second-order against an approximation this study already tolerates — it applies
annual tables to monthly returns. It is not below 1.

### What this does and does not license

It is a statement about **weights**, not about coefficients. It does not say the
customer-channel result would change under an older edition; a signal is a
weighted average of returns, and weight vectors can differ substantially while
their averages barely move — the flat placebo in this study is a standing
demonstration that a very different weighting can produce a near-identical
series. Testing the coefficient would mean rebuilding the firm-to-cell
concordance on the 45-industry grid and re-estimating, which OBS-017 already
concluded is a different study.

What it does license is the removal of a comforting sentence. The network
look-ahead is not a technicality to be labelled and moved past. On the only
metric that could be computed without a rebuild, it is larger than the annual
approximation the study already accepts, and the README now says so at the same
volume as the result.

**The one asymmetry worth naming against my own number:** part of the 0.195 is
definitional rather than a revision — pulling four economies out of ROW changes
what "ROW" means on the 2023 side even after those cells are excluded. The
direction of that bias is not established, so **0.195** should be read as an
upper bound on the pure revision effect and **1.45** as an upper bound on the
ratio. It would have to be wrong by a third to change the conclusion.

*(This paragraph quoted 0.27 and 1.50 unstruck for two rounds after the table
twenty-five lines above struck them — the withdrawn numbers surviving in the
prose that interprets them, which is the shape DEF-093 kept finding. Corrected
there.)*


---

## OBS-020 — the shape of the death: a step, probably, and the honest p-value is 0.06

OBS-018 removed dilution and left two candidates for the post-2014 collapse of
the customer channel — the channel was arbitraged away, or a regime change
broke the mapping between a cell's customers and its return. They predict
**different shapes**: arbitrage grinds a premium down as capital learns it, so
a slope; a regime change is a level shift at a date.

Three decade averages cannot distinguish those. Any monotone series is
consistent with both. So this works on the **month-by-month Fama-MacBeth
coefficient series** — 347 observations rather than 3.

The series is obtained by calling the estimator's own `fama_macbeth` on **one
month at a time**, where its reported `mean` is that month's coefficient. That
costs 347 function calls and buys the guarantee that the series tested here and
the number in the README came out of one implementation. A second copy of the
cross-sectional regression that agreed today is DEF-078 waiting to happen.

### The test, and why the critical value is bootstrapped

A single unknown break in the mean, sup-Wald over every candidate date with 15%
trimming, Welch rather than pooled — the two segments have different lengths
and assuming equal variance across a regime change assumes away the thing being
tested.

The sup-Wald statistic is not chi-square: the break date is estimated, so the
maximum runs over many correlated tests. Andrews (1993) gives asymptotic
critical values and this module does not use them — **a critical value quoted
from memory is a number nobody here can check.** The null is bootstrapped
instead, with a stationary block bootstrap (mean block 6 months) that preserves
the autocorrelation the Newey-West standard errors already admit is there.
Resampling months independently would give a null that is too tight and make a
break look significant when it is not.

### The result

> **WITHDRAWN AND REPLACED — see DEF-083.** The table below is the original
> run. Its "BIC prefers break" column was produced by a comparison that did
> not charge the break model for the break date it searched over, under which
> a pure linear trend is called a break **75%** of the time. The corrected
> table follows it.
>
> **THREE OF THE FOUR sup-WALD ROWS DID CHANGE, and this box said they did
> not.** DEF-083's own corrected table, twelve lines below, disagrees with
> this sentence: the core-cells p-value moves 0.093 → 0.074, the shuffled
> control moves 1.52 / 0.796 → 4.86 / 0.233, and `foi_up` moves 0.285 →
> 0.283. The mechanism is in `break_test.py`: one `rng` is threaded through
> all four series, and DEF-083's new `shape_pvalue` consumes 2,000 extra
> draws per series, so the shuffled permutation is a different permutation.
> Only the all-cells row (9.08, p 0.057) is genuinely unaffected. Every
> bullet below that quotes a number from the withdrawn table has been
> corrected in place. DEF-093.

| series | sup-W | p | break | before → after | ~~BIC prefers~~ |
|---|---|---|---|---|---|
| `foi_do`, all cells | 9.08 | **0.057** | **2016-02** | 0.0851 → 0.0103 | ~~break~~ |
| `foi_do`, core cells | 7.89 | 0.093 | **2016-02** | 0.1096 → 0.0167 | ~~break~~ |
| `foi_do` **SHUFFLED** | 1.52 | 0.796 | 2002-11 | — | ~~constant~~ |
| `foi_up`, all cells | 5.40 | 0.285 | 2020-08 | — | ~~break~~ |

**Corrected**, with the date charged and the shape comparison bootstrapped
under a trend null:

| series | sup-W | p | best shape | break beats trend, p |
|---|---|---|---|---|
| `foi_do`, all cells | 9.08 | 0.057 | **trend** | **0.62** |
| `foi_do`, core cells | 7.89 | 0.074 | **constant** | 0.14 |
| `foi_do` SHUFFLED | 4.86 | 0.233 | constant | 0.39 |
| `foi_up`, all cells | 5.40 | 0.283 | constant | 0.27 |

*(The core-cells and `foi_up` p-values read 0.073 and 0.282 here for two
rounds, against `results/break_test.json`'s then-current 0.0740 and 0.2829 —
and this entry's own "It is not significant" paragraph below already said
0.074. A
table that disagrees with the prose beside it, in the entry that exists to
correct a table. Corrected REV-010.)*

*(These are the values as measured in the DEF-083 round. The REV-012 rebuild
re-ran the test on the rebuilt panel and moved every row: all cells 9.32,
p 0.055, trend, 0.62; core cells **8.61, p 0.056**, constant, 0.11; shuffled
4.53, p 0.283, constant, 0.41; `foi_up` 5.35, p 0.285, constant, 0.27. The
core-cells p-value crossing 0.074 → 0.056 is the largest single move, and it
**does not change this entry's conclusion** — the shape comparison is what
this entry is about, and every best-shape verdict and every shape p-value
above survives the rebuild in the same direction. It does change the
sentence in OBS-020 that reads "p = 0.057 and 0.074": the pair is now 0.055
and 0.056, both still above 0.05 and so still not rejecting, and the two
samples are now closer
together than they were. `results/break_test.json` is the authority; the
README table carries the current values.)*

**A break is not established over a trend.** Everything below this point in the
entry was written against the withdrawn table; the claims that survive are the
sup-Wald p-values, the agreement of the two samples on 2016-02, and the
behaviour of the controls. The claim that does not survive is "a step fits
better than a slope", and with it the only evidence that distinguished a regime
change from arbitrage.

**It is not significant.** p = 0.057 and 0.074 against a bootstrapped null; the
95th percentile of the null is 9.52 and the statistic is 9.08. On the
conventional threshold this test does not reject "no break", and no amount of
the surrounding evidence changes that number. *(All four figures as measured
in this round. After the REV-012 rebuild: p 0.055 and 0.056, null 95th
percentile 9.60, statistic 9.32. Every one of them moved and not one of them
crossed anything — the statistic is still below the null's 95th percentile
and both p-values are still above 0.05, so "does not reject" holds on either
vintage.)*

What it does say, stated at the width it supports:

* **Both samples independently locate the same month.** The all-cells series
  and the core-cells series — the latter estimated on 691 cells fixed by their
  1996–2004 occupancy, a different cross-section — put the break at 2016-02.
  Nothing forces that agreement.
* ~~**A step fits better than a slope.** BIC prefers `break` over `trend` on
  both `foi_do` series, and over `constant`.~~ **Withdrawn by DEF-083** — this
  is the claim the uncharged comparison manufactured, and the corrected table
  above puts `trend` first on the all-cells series and `constant` on the core
  series. It was left standing as a surviving bullet under "What it does say"
  for two rounds after the retraction box was written. DEF-093.
* **The controls behave.** The shuffled series — same 347 values, no time order
  — gives sup-W 4.86, p = 0.23, and the shape comparison prefers the constant.
  The procedure is not manufacturing breaks. `foi_up`, which this study has
  already concluded is noise, gives p = 0.28 and picks an implausible date.

### Two things I have to argue against my own result

**BIC is biased toward the break here.** The break model is evaluated at the
date that MAXIMISED the Wald statistic, so it gets a free parameter's worth of
search that the trend model does not, and BIC charges it for one dummy rather
than for the search. The bootstrap p-value handles that for sup-W; the shape
comparison did not. This paragraph was written as a caveat and turned out to
be the finding: charging the search reverses the ranking outright (DEF-083),
and the honest summary is not that a step is *not worse* than a slope but that
a slope is the better-fitting shape, at p = 0.62 against the step.

**And a date is not a cause.** 2016-02 sits near the end of the 2015–16
commodity slump and the China devaluation scare, and writing that sentence as
an explanation is precisely the error OBS-015 recorded — a plausible mechanism
attached to a number, believed because it was written down first. The break
date is where the series changes level. What changed there is untested, and
the two candidates from OBS-018 are both still standing: this narrows the shape
of the answer, not the answer.

### Where the 2015–2024 question now stands

| explanation | status |
|---|---|
| dilution — the cross-section grew and diluted it | **refuted** (OBS-018, 80th percentile of its own random band — **77th** after the REV-012 rebuild; still inside the band, so the verdict is unchanged) |
| early-sample artefact — the early cells were special | **weakened** (OBS-018: the same cells stop predicting) |
| arbitrage — ground down as capital learned it | still standing, and **now the better-fitting shape**: charged for the date it searched over, a break beats a trend only 62% of the time (DEF-083). This row said "a step is not worse", the claim DEF-083 withdrew seventeen lines above it. Corrected REV-011 |
| regime change after 2014 | still standing, break located at 2016-02 at p = 0.06 (**0.055** after the REV-012 rebuild — the entry's title rounds it to 0.06 and the rebuilt all-cells value rounds to 0.05; neither rejects) |

A defect in the shape comparison, found by its own test: `fits` compared three
mean functions by BIC, and on a series with no variance all three residual sums
are floating-point noise near 1e-28, so it returned whichever model's rounding
error was smallest — a confident answer read off the last bits of a mantissa.
It cannot arise for a real coefficient series, which is why it would never have
surfaced had the test not pointed the comparison at a constant. It now returns
`degenerate` and says why.

And a second, smaller episode worth recording because of how it was resolved.
Writing the 347-month coefficient series into the result JSON tripped check [2],
which flags a long list of short strings as a vendor field roster. It is a
proxy rule, it met something that was not its referent, and this log has
already named that shape: *a rule phrased as a proxy cannot know when it has
stopped standing for its referent.* **The fix was the artefact, not the check.**
An exemption for this file would have been one more place the rule does not
apply, and a rule with enough exemptions stops being a rule. The months are
contiguous, so they are stored as a first month plus a count — smaller, no
redundancy, and the contiguity is asserted at write time rather than assumed,
because a compact encoding that quietly swallows a gap is a lie about the data.


---

## DEF-080 — a logged defect, reintroduced four times, because the fix lived in one file

DEF-072 recorded a sensitivity run silently overwriting the headline result.
The fix was `provenance.variant_tag`, which builds a filename tag from every
non-default argument, plus two lines in `estimate_l1_given_l0.py` that route a
tagged run into `results/variants/`.

The tag lived in the shared module. **The routing did not.** Four modules
written since — `same_sample_decomposition.py`, `dilution_test.py`,
`break_test.py`, `edition_revision.py` — and then `cost_model.py`, all wrote to
a fixed `OUT` path and all accepted flags that change what they compute.

Caught the way these things actually get caught: by running one.
`cost_model.py --component foi_up` is the control — the study concludes `foi_up`
is noise, and a cost model that makes noise look tradeable is broken — and it
**replaced `results/cost_model.json` with the control's numbers.** No warning,
no tag, and the file it destroyed was the headline artefact for phase 6, ten
minutes old. It was noticed only because the numbers printed back looked
different from the ones read minutes earlier.

Every one of those five modules was written after DEF-072 was in this log, by
someone who had read it.

**The fix is `provenance.result_path`**, which returns the path, the variant
dict and the tag together, so a module cannot take the tag and forget the
routing — the two are no longer separable. All five now call it, and the
control run lands where it should:

```
wrote variants/cost_model__component=foi_up.json
```

**The generalisable shape, and it is the one this log keeps finding:** a
control implemented as *a rule plus a convention for applying it* is a control
that holds only where someone remembered the convention. DEF-078 was a slice
computed in one place and hard-coded in another; DEF-079 was a sidecar written
on one path and not the other; this is a tag computed centrally and applied
locally. In all three the shared part was correct and the copied part was the
defect. The remedy is the same every time: move the policy into the helper
until there is nothing left to remember.

---

## OBS-021 — phase 6: the channel is real, and it is 13 basis points wide

The study establishes that `foi_do` predicts. It has never said what that is
worth, and a coefficient is not a return. `cost_model.py` builds the portfolio
and reports the **break-even cost** — the charge per unit of notional at which
the mean return reaches zero — rather than asserting a cost and reporting a
Sharpe, because a model that picks 20 bp is reporting the 20.

Weights are formed from the `t-1` signal, dollar-neutral, gross notional
normalised to 1 so return and cost share a denominator; positions drift with
their own returns before each rebalance; a cell that leaves the universe is
traded out in full rather than dropped.

### The result

347 months, cap-weighted cell returns, `foi_do`:

> **CORRECTED IN PLACE, TWICE.** Every table in this entry was first computed
> before the DEF-086 panel rebuild. DEF-086 corrected three of these
> t-statistics some six hundred lines further down and left the rest — including the whole
> `foi_up` control table and the by-period row — standing. A correction only a
> reader who keeps going will find is not a correction; this entry says so
> about somebody else's in the REV-005 findings list below. DEF-093 pulled all of them into the
> tables below and showed the withdrawn values struck, so the size of the
> drift was visible.
>
> **The strikethroughs are gone as of REV-012**, and the reason is worth a
> line. The REV-012 rebuild — the DEF-095 delisting-month recovery and
> everything downstream — moved these numbers again, and several of them
> moved back to within a rounding step of the values DEF-093 had struck: the
> raw annual return was 4.28%, was struck at 4.23%, and is now 4.27%. A
> strikethrough that shows a superseded number sitting on top of the current
> one is no longer showing drift; it is inviting the reader to conclude the
> correction was undone, which is not what happened. The three vintages are
> recorded once, in prose, below the table instead. **The numbers in the
> tables are the current artefacts** (`results/cost_model.json` and
> `results/variants/cost_model__component=foi_up.json`) and nothing else.
> REV-012 §11.

| neutralisation | ann return | ann vol | Sharpe | t | turnover/yr | **break-even** |
|---|---|---|---|---|---|---|
| raw (cross-sectional) | 4.27% | 4.68% | 0.91 | **4.01** | 16.1× | **27 bp** |
| country | 2.19% | 2.01% | 1.09 | **5.62** | 16.3× | **13 bp** |
| country + industry | 0.46% | 1.45% | 0.32 | **1.68** | 16.4× | **3 bp** |

*(Three vintages, for anyone tracing the corrections: as first published,
then as struck by DEF-093, then as they stand after the REV-012 rebuild.
Raw annual return 4.28% → 4.23% → 4.27%; raw t 4.87 → 3.97 → 4.01; raw
break-even 27 → 26 → 27 bp. Country 2.10% → 2.15% → 2.19%, t 5.64 → 5.56 →
5.62, break-even 13 bp throughout. Country+industry 0.45% → 0.42% → 0.46%,
t 1.65 → 1.52 → 1.68, break-even 3 bp throughout. By period, country-neutral,
the break-evens ran 21 / 14 / 5 → 22 / 13 / 5 → **23 / 14 / 5 bp**.

**Every break-even in this entry ends within 2 bp of where it started, and
five of the six end within 1 bp, while the t-statistics move by up to 0.9.**
The one that moves 2 bp is the 1996–2004 country-neutral cell, 21 → 22 → 23,
and it moves in one direction across the two re-measurements that produced the
three vintages. That is the useful thing to notice here, and it is why this
entry's conclusion — a tradeable width somewhere between 3 and 13 bp, and 5 bp
in the last decade — has not needed rewriting once.

**This sentence has now been wrong twice and both versions are worth keeping.**
The first draft said the break-evens were "stable to the basis point", which
the list above refutes twice over: raw ran 27 → 26 → 27 and the by-period
middle cell ran 14 → 13 → 14. The second draft — written in the audit that
caught the first, and claiming they "move by at most a basis point" — was
refuted by the 1996–2004 cell in the very line above it, which moves two. A
summary sentence written directly beneath a list of numbers was falsified by
that list, twice, by two different readers, because in both cases the sentence
was written from the shape the author remembered rather than from the list.
The third version above states the maximum and the count, which are the two
things a reader can check against the six triples listed above without doing
arithmetic.
Caught in the REV-012 document audit and then in its second round.)*

**Turnover is the whole story: 16× a year.** One-way notional per unit of gross
exposure, which means the book is rewritten roughly 1.34 times every month. A
monthly cell-level signal has no persistence to amortise a trade against, and
that is what compresses the break-even into single and low double digits no
matter how significant the coefficient is.

### The two numbers that bracket the answer, and why neither is "the" answer

The country-neutral portfolio (t 5.62) reproduces the headline regression
(t 5.26) closely, which is a useful consistency check between two very
different estimators. But it is **not** the regression's analogue: the
regression controls for the lagged industry return as a REGRESSOR, and this
portfolio does not neutralise industry at all.

The country-and-industry portfolio (t 1.68) removes industry, but by demeaning
the SIGNAL within industry, which is a stronger operation than controlling for
a lagged industry return.

So the two bracket rather than compete: **the tradeable form of this result has
a break-even somewhere between 3 and 13 basis points**, and the missing middle —
a portfolio that hedges lagged own and industry returns rather than demeaning
the signal — has not been built. Naming it is not building it.

### The control did its job, and then flagged a limitation

`--component foi_up`, the signal this study concludes is noise:

| neutralisation | foi_do t | foi_up t | foi_do break-even | foi_up break-even |
|---|---|---|---|---|
| raw | 4.01 | 2.81 | 27 bp | 24 bp |
| country | 5.62 | **2.54** | 13 bp | 8 bp |
| country + industry | 1.68 | **−0.70** | 3 bp | −1 bp |

Under the strictest neutralisation the control is dead — t −0.70, a negative
break-even — and `foi_do` is not, at t 1.68 and 3 bp. *(1.68 is itself below
the t = 2 line this file reports against: the contrast between the two is
what this row is for, and neither the 3 bp nor the 1.68 is claimed as a
result on its own. The entry's conclusion is the 3-to-13 bp bracket, whose
upper end is the country-neutral t of 5.62.)* That contrast is what a control
is for. But under country-only neutralisation `foi_up`
reaches t = 2.54 — **higher than its own regression t-statistic of 1.37.** That
is not a finding about supplier linkages. It says the country-only portfolio
carries an uncontrolled industry-momentum exposure that the regression removes,
and it is the reason the country-only column above cannot be read as the
tradeable version of the headline. The control caught a defect in the
comparison rather than in the signal, which is the more useful thing for it to
have done.

### By period, which is where it stops being an academic question

| break-even, country-neutral | 1996–2004 | 2005–2014 | 2015–2024 |
|---|---|---|---|
| `foi_do` | 23 bp | 14 bp | **5 bp** |

The channel was widest exactly when trading it was most expensive, and by the
period in which execution costs are lowest it is 5 bp wide. That is the
uncomfortable joint reading of phase 5 and phase 6, and neither half says it
alone.

### What this is not

No market impact, no borrow cost, no capacity constraint, and no per-name
spread — a cell is a basket of one country's firms in one industry, and its
true cost is a cap-weighted blend of its constituents', which this repository
has no data for. 26% of gross weight sits in the smallest quartile of cells by
capitalisation, where that blend is worst. **Every break-even above is a
ceiling.**

For calibration and deliberately not for use: Frazzini, Israel and Moskowitz
(2018) measure USD 1.7 trillion of live institutional execution across 21
developed equity markets over 19 years and find realised costs an order of
magnitude below the academic estimates then in use. The direction matters —
13 bp may be comfortable against executed costs where it would be hopeless
against quoted spreads — and no single figure is quoted from it, because the
right comparison is a range and the reader's range is better than mine.


---

## DEF-081 — a provenance block that claimed a two-file comparison had read one file

`edition_revision.py` differences the 2023 and 2025 ICIO editions. Its
provenance block came out as:

```
"inputs": { "2011-2015_SML.zip": { "sha256": "d9025195bdb9a032", ... } }
```

One entry. The module read two files, and **four of the five SML block names
repeat across the 2023 and 2025 editions** — OECD reuses `1995-2000_SML.zip`,
`2001-2005_SML.zip` and so on in every edition, with the edition living in the
directory rather than the filename. `provenance.record` keyed its inputs by
`os.path.basename`, so the two collided and one hash survived.

Nothing failed. Check [9] re-hashed the single recorded input, found it
matched, and printed green — over a result whose headline number is a
difference between two files, one of which the block did not mention. **A
comparison that records one of its two inputs is not a comparison anyone can
check.**

**Fix.** Where a basename repeats among a run's inputs, every colliding entry
is promoted to its repo-relative path; non-colliding inputs keep the bare name
so existing results stay readable. The block now reads
`data/raw/icio/2023/2011-2015_SML.zip` and `data/raw/icio/2025/...`, with the
two distinct hashes, both of which match the rows in `manifest_raw_icio_2023`
and `manifest_raw_icio_2025`.

### And the reason it took two attempts to see

The first fix recorded the `.npy` caches instead of the zips, which sidestepped
the collision by accident — cache filenames carry the edition. That produced
`icio_2023_2013_Z.npy` and friends, and check [9] then reported **10 inputs
unverified**, because `_find_input` searched three hard-coded directories and
the cache was not one of them.

Two defects, one shape. `_find_input` guessing at directories is DEF-076
exactly — the resolver that did not know about `data/raw/wrds/returns/` and so
reported the study's largest input as "NOTHING VERIFIED" while it sat on disk.
It now indexes everything under `data/` once and looks up by basename, or
resolves directly when the key carries a separator.

And recording the caches was the wrong instinct regardless: **the `.npy` files
are derived intermediates whose own provenance is nothing.** The zips are the
provenance root, they carry hashes in the raw manifests, and they are what a
reader can independently verify. The module records those.

**The generalisable shape:** a key that is a proxy for an identity — a basename
standing in for a path — works until two things share it, and the failure is
silent because the surviving entry looks perfectly well-formed. This log has
now recorded that shape four times in one session: a hard-coded slice
(DEF-078), a skipped sidecar (DEF-079), a copied routing convention (DEF-080),
and a basename (DEF-081). All four printed success.


---

## REV-008 — six independent audits of the whole repository, and three published numbers were wrong

> **RENUMBERED FROM REV-006.** This round was published under an id that was
> already taken: `## DEF-043 / DEF-044 / REV-006`, about four thousand lines
> above, is a different round with different findings, and both headings
> defined `REV-006`. Check [6] could not see it — it resolves a citation
> against a SET of known ids, so a duplicate is invisible by construction, and
> the gate reported "every citation resolves" while every `REV-006` in the
> repository was ambiguous. They split both ways in practice: this file's own
> round-summary table means the first, and every citation in `src/` means this
> one. Renumbered to REV-008 because this round follows REV-007 in time, and
> because `PROPOSAL.md` was already citing a REV-008 that DEF-092 recorded as
> nonexistent — it was this round, under the number it should have had. All
> citations in `src/`, `tests/`, `.gitignore` and this file have been moved
> with it. DEF-093.

Six reviewers were run over the repository at once, each given a different
aspect and told to find defects that change a reported number: the five newest
statistical modules; every quantitative claim in the prose against the
artefacts; the validation gate itself; publication readiness; the core data
pipeline; and the test suite.

They found four defects that made published numbers or conclusions wrong, and
a long tail of staleness. They are DEF-082, DEF-083, DEF-084 and DEF-085
below. **Three of the four were in code written in the same session
that logged DEF-078 through DEF-081** — that is, written while explicitly
thinking about this class of mistake.

### Also fixed in the same pass

- The README's headline exhibit link pointed at `exhibit_segment_geography.html`,
  which **did not exist** — it is generated at the repository root and had never
  been committed. PROPOSAL.md separately asserted it was present. Rebuilt from
  `build_exhibit.py`; the link now resolves.
- The documented run sequence was individually valid and collectively unable to
  reproduce the artefacts: `build_edges.py --year 2022` builds one reference
  year where `run_study.ps1` requires all 28 and refuses to start, and
  `fetch_concordance.py`, `fetch_universe.py`, `fetch_segments.py` and
  `build_exhibit.py` appeared nowhere in it. Check [10] verifies that a flag
  EXISTS, not that a run is SUFFICIENT, so nothing caught it.
- Three rows of the phase table were stale, including one saying the return
  panel "is not built" two rows above another reporting 12.1m firm-months from
  it.
- `.gitignore` was missing 25 of the vendor extensions `check_repo.py`'s own
  `VENDOR_EXT` names — including `.dta`, which that list's comment calls "the
  single most likely export from a Stata or pandas session". The gate would
  have caught a stray one; `git add .` stages it first. Both lists now agree.
- Check [1] missed four credential shapes an auditor planted: a password in a
  connection string (a URL is `host:port/db`, so the colon the pgpass rule
  needed never appeared), a host-agnostic pgpass line, and bare `SECRET =` /
  `PGPASS=` assignments. All four now fail; a path assignment such as
  `$pgpass = Join-Path $env:APPDATA ...` still does not.
- The WRDS username was reconstructable without brute force: a byline giving
  the initials, a GitHub handle in the outgoing user-agent giving the digits,
  and **this log spelling out the character class**. The handle is out of the
  user-agent and the character class is out of DEF-022. Rotating the password
  was never sufficient for this, because rotation does not un-publish a
  username.
- LICENSE said nothing about `results/`, which is vendor-DERIVED output rather
  than "data the code reads", and MIT as written offered it for sublicence.
  Compustat, CRSP and WRDS were used throughout and cited nowhere. Both fixed.

### Still open, named rather than fixed

Recorded here because an audit finding that is neither fixed nor written down
is an audit finding that will be found again.

**Controls with known blind spots.** Check [2] does not see `.gz` alone,
`.bin`, `.dat` or `.jsonl`; a field roster laid out as one column of many rows,
or as JSON dict KEYS, passes it; and the `columns_of_interest` allowlist is
capped per path over unboundedly many paths, so 1,520 planted field names went
through. Check [3]'s new reverse rule does not recurse and only visits groups
that already have a manifest — a group filed with no provenance at all is
exactly what it cannot reach. Checks [4] and [7] cover `src/**.py`,
`tests/**.py` and root-level `.ps1` only: a `.py` at the repository root is
hashed by nothing and linted by nothing, and `src/fetch/icio_urls.json` — which
decides which vendor files get downloaded — is not hashed. Check [6] does not
scan the log's own prose or `requirements.txt`. Check [8] silently drops a
documented count whose target is not a directory. Check [10] counts an
`add_argument` that appears inside a comment, and never validates a `.ps1`
parameter.

**`_find_input` still collides on the reader side.** DEF-081 promoted colliding
basenames to paths at WRITE time. A module that reads only one of two
same-named files records the bare basename, and check [9] then resolves it by
walking `data/` and taking the first hit in filesystem order — which can be the
wrong edition, silently.

**`provenance.record(optional=...)` is dead code.** No call site passes it, and
`build_return_panel.py` — the module its docstring is written about — passes
the cell map as a required input, so the documented failure it was built to
prevent is the guaranteed one whenever that panel is built without a cell map.

**Return panel.** The adjustment-factor screen tests `v > EXTREME` rather than
`abs(v)`, so the mirror of the logged gvkey 244677 case — a *downward*
−99.98% artefact — carries no flag at all. The duplicate-gvkey-month check runs
on the global arm only, and the US arm stores emitted months in a set, so two
permnos mapping to one gvkey in one month are absorbed silently and enter the
cell portfolio twice. `run_crsp` uses `elif` where `apply_screens` has an
explicit "NO `continue`" comment, so a record that is both implausible and a
reversal is counted once in one arm and twice in the other, corrupting the
screen-cost diagnostic that exists to compare them. Several `continue`s in the
FX path have no counter at all. **All four need a panel rebuild to correct, so
they are logged and not patched** — editing the builder without re-running it
would leave a result whose provenance no longer matches its code, which is the
one thing check [9] exists to prevent.

**Cost model.** The month-*t* universe is conditioned on month-*t* return
availability, so a cell that stops reporting during the month is excluded
rather than held and unwound — a one-signed upward bias on gross return, small
at cell level and not measured. The size screen uses a capitalisation one month
staler than necessary. The reported t-statistics are i.i.d., not Newey-West,
which matters most for the `country_industry` row at 1.65.

**Dilution test.** The random control is matched on cell COUNT, not on
observations: core cells are long-lived by construction, so a uniform draw of
the same count has 10–24% fewer cell-months and a wider band. Each draw also
contains 45–74% of the core set. Both effects push `core_percentile` toward
50%, so the reported 78 / 96 / 75 understate — which weakens the refutation in
the direction of the null, not away from it.

**Publication.** `results/probe_wrds.json` and `PROBE.md` publish the account's
full entitlement roster — 287 library names — which is a subscription
fingerprint next to a real byline. PROPOSAL.md still says "status: scoping"
with six phases run.

---

## DEF-082 — the ICIO revision bound was computed on the transpose of the object the signal uses

`edition_revision.foi_rows` normalised each **row** of the weight matrix.
`build_network_signal.weight_matrices` documents `M[i, j]` as *source i's
weight for target j*, and `signal_block` consumes it as

```python
num[c] = Mc.T @ R          # target j's value = sum over sources i
tot[c] = Mc.sum(axis=0)    # over SOURCES
```

so a target's weight vector is the **column**. The module's docstring claimed
its renormalisation was "exactly the normalisation the signal itself applies".
It was the other axis.

**Why it is not a wash.** In the correct orientation the gross-output vector
cancels exactly: `up[:, j] = Z[:, j] / x_j` and `dn[:, j] = Z[j, :] / x_j`, so
normalising over `i` removes `1 / x_j` and **the real signal is invariant to
any revision of x**. Row-normalising is not. Demonstrated on a synthetic table,
holding `Z` fixed and perturbing only `x` by 10%:

| | max TV |
|---|---|
| column-normalised (what the signal uses) | 9.0e-17 |
| row-normalised (what was computed) | 0.0431 |

So the bound was charging OECD's revisions to gross output against a signal
that cannot see them.

**Corrected numbers.** The direction of the conclusion survives; the magnitudes
do not:

| | before (wrong axis) | corrected |
|---|---|---|
| median TV, 2023 vs 2025 edition | 0.2720 | **0.1954** |
| median TV, one year apart, same edition | 0.1815 | **0.1343** |
| ratio | 1.4987 | **1.4547** |

Both fell by about 28% and the ratio barely moved, because the spurious
x-revision component inflated numerator and denominator together. The published
claim — that choosing the wrong vintage costs more than being a year stale — is
unchanged in substance and wrong in every digit as it stood. README and OBS-019
are corrected.

**What let it through:** `signal_block`'s column convention IS pinned by a test.
Nothing pinned the axis in the module that consumed it, and the docstring
asserting the two matched was written from intent rather than from reading
`signal_block`.

---

## DEF-083 — "a step fits no worse than a slope" was an artefact of not charging the break model for its own break date

OBS-020 reported that BIC preferred a `break` over a `trend` for the customer
channel's coefficient series, and the README carried it as the one piece of
evidence favouring a regime change over arbitrage.

`fits()` charged `constant` one parameter, `trend` two and `break` two. But the
break date was chosen by `sup_wald` to **minimise the break model's residual
sum over 243 candidate dates**. It is a fitted parameter and it was
free.

Simulating from this series' own fitted trend — slope −0.1016, residual
sd 0.2236, T = 347 — and running the whole procedure including the date search:

| truth = **pure linear trend** | `fits()` chooses |
|---|---|
| date not charged (as published) | **break 75%**, constant 20%, trend 5% |
| date charged | break 9%, constant 49%, trend 42% |

**A pure trend was being called a break three times in four.**

**The fix is not a better penalty.** BIC's penalty is a constant and the cost of
searching 243 dates is not, so the module now bootstraps the shape comparison
directly: fit the trend, resample its residuals with the same stationary block
bootstrap, regenerate a series that is a trend by construction, and run the
entire procedure — date search included — to ask how often a break wins by at
least the observed margin. Nothing in that depends on the penalty being
calibrated, because the same penalty applies on both sides.

**The conclusion reverses:**

| series | sup-W | p | best shape | break beats trend, p |
|---|---|---|---|---|
| `foi_do`, all cells | 9.08 | 0.057 | **trend** | **0.62** |
| `foi_do`, core cells | 7.89 | 0.074 | **constant** | 0.14 |
| shuffled control | 4.86 | 0.233 | constant | 0.39 |
| `foi_up` control | 5.40 | 0.283 | constant | 0.27 |

*(As measured in this round. After the REV-012 rebuild: 9.32 / 0.055 / trend
/ 0.62; 8.61 / 0.056 / constant / 0.11; 4.53 / 0.283 / constant / 0.41;
5.35 / 0.285 / constant / 0.27. **The reversal this entry reports survives
the rebuild unchanged** — the all-cells series still prefers a trend and the
shape comparison still fails to establish a break — which is the outcome that
matters, because the simulation above says nothing about which vintage of the
series it is run on. `results/break_test.json` is the authority.)*

The break is not established over a trend; if anything the trend is now the
better-fitting shape. **The arbitrage explanation, which predicts a slope, is
back in play, and the regime-change explanation has lost the only evidence that
distinguished it.** OBS-020's headline is withdrawn and the README section is
rewritten.

This is the third time in this log a shape has been read off a comparison that
had not been given a fair null — DEF-073 (a placebo orthogonal by construction)
and OBS-015 (a mechanism written before it was tested) were the others. The
pattern is not carelessness about statistics. It is that the sentence gets
written when the first supporting number arrives.

---

## DEF-084 — two regressions introduced while extending the parser for the 2021 edition

Both were introduced by edits made to let `icio_structure.py` read the 2021
ICIO edition, and both were found by audit rather than by the test suite.

**1. The country guard was relaxed far too wide.** The 2021 edition keeps
OECD's China and Mexico splits as separate entries — `CN1`, `CN2`, `MX1`,
`MX2` — which are not alphabetic, so `split_label`'s `isalpha()` test rejected
every 2021 file at the first Mexican column. The fix relaxed it to "three
upper-case alphanumerics starting with a letter". That admits the real ICIO
**industry** codes:

| label | intended | after the relaxation |
|---|---|---|
| `CN1_A01` | `('CN1','A01')` | `('CN1','A01')` ✓ |
| `A01_02` | ParseError | `('A01','02')` ✗ |
| `C17_18` | ParseError | `('C17','18')` ✗ |
| `J62_63` | ParseError | `('J62','63')` ✗ |

`split_label` is the boundary detector for the intermediate/final-demand split,
so a label that parses the wrong way **raises nothing** — it moves a column
into the wrong block silently, which is worse than the crash being fixed. The
guard is now a regex admitting exactly two shapes: `[A-Z]{3}` or `[A-Z]{2}[0-9]`.

**2. The naming rule was written twice and the copies disagreed.**
`find_member` was taught that the 2021 edition names members
`ICIO2021_<year>.csv` rather than `<year>_SML.csv`. `--all-years` discovery has
its own copy of that rule and was not taught, so it returned an **empty** year
list for the 2021 edition and then died on `years[0]` with a bare
`IndexError` — meaning the structural gate, the control that proves a table is
readable before anything uses it, could not be run over the one edition the
parser had just been extended for. Both now call a single `year_of_member`.

That is the same family as DEF-078 (a slice computed conditionally in one place
and hard-coded in another), DEF-080 (a routing convention copied per module) and
DEF-081 (a basename standing in for an identity) — **the fourth and fifth
instances in two sessions of one rule written twice.** The remedy is the same
every time and it is now being applied on sight: move the rule into a helper
and delete the copy.


---

## DEF-085 — the gate could be switched off from inside the file it was auditing, and one placebo test did not exist for the result it defended

Four defects, all found by the REV-008 audits, all in controls rather than in
estimates.

### 1. The size-placebo correlation was never computed for `foi_do`

`_correlations` took `base="foi_up"`, skipped every cell-month lacking
`foi_up`, and then dropped any name whose per-month list length differed from
`foi_up`'s. Upstream and downstream pass the coverage screen on **different**
cell-months, so every `*_foi_do` name was dropped in essentially every month.
The printed dispersion table showed `-` for all four of them, and
`signal_correlations` in the committed results held four entries, all upstream.

That matters because of what the module says about it. The estimator's own
output prints *"For the size placebo the correlation is itself the test: if the
linkage weights were standing in for partner size, the two signals would be
nearly identical"* — and the README quoted **0.036** for it. 0.036 is
`corr(capw_foi_up, foi_up)`: the direction this study concludes is noise. **The
stated test for "the weights are just a size proxy" did not exist for the
coefficient the study reports, defends, and trades.**

It does now, per direction and aligned on cells:

| | correlation with the real signal |
|---|---|
| `capw_foi_up` | 0.036 |
| **`capw_foi_do`** | **0.075** |
| `perm_foi_do` | 0.002 |
| `flat_foi_do` | 0.197 |

The conclusion survives — 0.075 is still nowhere near a size proxy — and no
coefficient moves, because this routine feeds a diagnostic and not the
regression. The README number was wrong for the channel it was defending.

**And a second defect underneath it:** pairs were aligned **by position in a
list**, not by cell. Two names whose lists happened to be the same length were
correlated element-by-element in dict-iteration order, with nothing
guaranteeing that element *k* referred to the same cell in both. The length
guard concealed it by dropping the mismatched cases instead of aligning them.
Alignment is now on the intersection of cell keys.

### 2. Check [9] was opt-in from inside the artefact

Deleting the `_provenance` block from a result moved it into the `legacy`
counter and bought a clean pass. Setting `"hashed": false` moved it into
`unverified` and did the same. An auditor replaced the headline coefficient in
two committed results with the string `REPLACED WITH GARBAGE`, applied both
edits, and the gate printed **all checks passed - safe to commit**.

The check's own docstring said "that count going UP is the thing to watch."
**Nothing watched it.** A counter is not a control.

Both escape hatches are now pinned to an explicit roster: the thirteen results
that genuinely predate DEF-046 are named in `LEGACY_RESULTS`, and any *other*
file missing a provenance block fails, as does any file written with
`--no-hash`. Using an escape hatch now requires editing a list, in a diff, on
purpose.

### 3. The self-test treated its own false positives as a footnote

Each case is a differential: does the check produce a finding on the planted
tree that it does not produce on the clean one? A check that fires on the clean
tree cannot discriminate — but `before` being non-empty merely printed
`(N pre-existing finding(s) in the clean tree, excluded)` and the case still
passed.

An auditor replaced a check body with a stub flagging every non-`.md` file. The
single benign control file was defeated by one extension filter, the stub
passed its case, and the evidence of the defeat was **printed in the output and
acted on by nothing**.

Now a finding on the clean tree fails the case as `DIRTY`. And because every
case is a differential against the same tree, `--self-test` refuses to run at
all unless that tree already passes: *"the working tree does not pass its own
checks, so --self-test cannot certify anything."* Running it on a dirty tree
was always meaningless; it now says so instead of producing a green line.

### 4. The self-test's fixture username was a literal in the checker's source

Turning on rule 3 immediately failed four credential cases: check [1] scans
every committable file for the configured username, `check_repo.py` is
committable, and the fixture name was written into it as a string literal — so
on the clean tree the checker flagged **itself**. A genuine false positive that
had been invisible for as long as the footnote existed. The fixture name is now
assembled at runtime, so the contiguous string never appears in the file.

**What the four have in common:** every one is a control that reported coverage
it did not have. That is the same finding as DEF-076, and REV-005 before it.
The difference this time is that the failure was in the *escape hatches* rather
than in the rules — the counter, the footnote, the default argument. A rule is
audited because it is the thing that fails; the exemption beside it is not, and
that is where all four were.


---

## DEF-086 — closing the REV-008 tail: every open finding, and the two that changed numbers

REV-008 listed roughly twenty findings as "still open, named rather than
fixed". They are now fixed. Two changed published numbers; the rest were
controls that could not see things they claimed to cover.

### The two that moved numbers

**1. The dilution control was matched on the wrong quantity.** It drew random
subsets with the same number of CELLS as the core set. Core cells are selected
for having at least 36 cell-months, so they are long-lived by construction and
a uniform draw of the same count carries **10–24% fewer observations** — a
noisier null, a wider band, and a core estimate that sits inside it too easily.
Matching on cell-months instead:

| period | core percentile, before | after (as published) | current |
|---|---|---|---|
| 1996–2004 | 78% | 86% | 83% |
| 2005–2014 | **96%** | **100%** | **98%** |
| 2015–2024 | 75% | **75%** | **80%** |

**The headline refutation is unchanged** — the late period is still inside its
own band, so dilution still does not explain the death of the channel — and the
middle period moves from marginal to clear.

> The "after" column is what this entry published and is NOT reproducible: the
> control was seeded through Python's per-process `hash()`, so the numbers this
> entry recorded as the fix belonged to one particular run of it. The "current"
> column is the artefact as it stood when DEF-093 made the seed stable. The
> direction of every movement this entry claims is intact; the values are not.
>
> **A third vintage, REV-012.** The rebuild moved that column again, to
> **88 / 99 / 77**, and those are the values `results/dilution_test.json` and
> README.md now carry. The refutation is unchanged for the third time — 77%
> is still inside the band — and the middle period is still clear. This box
> said "it is what README.md now carries" of the 83 / 98 / 80 column, which
> stopped being true the moment the panel was rebuilt: a sentence that points
> at another file's *current* state is a claim with an expiry date, and this
> is the second one in the entry.

The second half of that finding could not be fixed, and the reason is worth
more than the fix. A *disjoint* control — drawing only from NON-core cells — is
the sharper test, and it is **infeasible**: the core cells hold the majority of
every period's cell-months (59,489 of 64,577 in 1996–2004), so the complement
cannot reach a matched size at all. The module now says so and reports the
overlap — 92/59/50% of cell-months, not the 74/50/45% this entry published,
which was the superseded cells-based measure — noting that the overlap can only
pull the null toward the core estimate and therefore makes the comparison
conservative. At 92% the early period's "random" control is very nearly the
core set itself, which is worth knowing before reading that row's percentile. A control that
cannot be built is a fact about the panel, not a gap to paper over.

**2. The cost model's t-statistics were i.i.d. where the rest of the study is
Newey-West**, and its universe was conditioned on data from the month it was
trading.

| | before | after |
|---|---|---|
| raw, t | 4.87 | **3.97** |
| country, t | 5.64 | **5.56** |
| country + industry, t | 1.65 | **1.52** |
| raw break-even | 27 bp | 26 bp |

The break-evens barely move; the t-statistics do, and in the direction that
matters — `country_industry` was sitting at 1.65, close enough to the line that
the choice of estimator decided which side of it the number landed on. It is
now 1.52.

**And a wrong fix, recorded because it was instructive.** The universe filter
`c in ret` conditions the month-*t* book on month-*t* data. The first
correction took every cell with a signal and held the ones with no return at
zero — which halved the reported return and looked like conservatism. It was an
error: `load_portfolios` drops cells holding fewer than two firms, so about a
third of signal cell-months were **never investable**, and holding them at
weight models a position nobody could have taken. The correct universe is what
was investable AT THE REBALANCE: a signal and a portfolio return at *t-1*, both
observable then, with cells that stop reporting during *t* held and unwound
rather than dropped. Two wrong versions before the right one, and the first
wrong one was wrong in the flattering-looking direction.

### The controls that could not see what they claimed

Check [2] gained `.gz`, `.bin`, `.dat`, `.jsonl` and nine more extensions; a
rule for a dictionary written SIDEWAYS (one narrow column of many rows, which
defeats the width test entirely — transposing is one pandas call); a rule for
JSON dict KEYS, since `{"funda": {"gvkey": ..., ...949 keys}}` is the shape
`describe()` produces and both existing rules looked only at values; and a
**document-wide budget**, because 19 tables × 80 individually-justified field
names is 1,520 field names assembled out of legal pieces. Public classification
paths — OECD's countries and activities, ISO codes — are exempted from the
budget by name, since counting 28 per-year copies of a published list as a
vendor dictionary is the rule failing to know what it stands for.

Check [3] now recurses, and fails on a raw directory that **no manifest
mentions at all** — the case neither direction could reach. That immediately
found `data/raw/icio/TEST`, four synthetic fixtures the test suite writes into
the real raw tree. Exempting a directory *called* TEST would exempt anything
anyone named that, so the suite drops a `.test-fixtures` marker instead: a
marker can only be written on purpose, no fetch script writes one, and the
exemption is printed rather than silent.

Checks [4] and [7] walked `src` and `tests`; a `.py` at the repository root —
the most likely home for a one-off script someone actually runs — was hashed by
nothing and linted by nothing, and the two checks matching each other's scope
made the gap invisible by symmetry. Both now walk the whole tree with one
shared skip list. `src/fetch/icio_urls.json`, which decides which vendor files
get downloaded and carries the release dates the vintage store resolves on, is
now hashed.

Check [6] skipped `APPENDIX_process.md` wholesale so its headings would not
read as citations — and its PROSE cites other entries constantly, which is
exactly what a renumbering breaks. Headings are now excluded line by line
instead of excluding the file: **123 citations checked became 692**, all
resolving.

Check [8] silently dropped a documented count whose target exists but is
neither a test file nor a directory. Check [10] counted an `add_argument`
appearing inside a comment — DEF-069's failure surviving inside the check
written to prevent it.

`_find_input` now returns None for an ambiguous basename rather than the first
hit in filesystem order, which could verify the wrong ICIO edition against the
right hash and print green. `provenance.record(optional=...)` was dead code —
no caller could trigger it because the match required a form no caller passed —
and `build_return_panel.py`, the module its docstring is written about, now
passes the cell map through it.

### The return panel, and why it is the one thing still red

Four defects, all in code that cannot be re-run here:

- the adjustment-factor screen tested `v > EXTREME`, so it could only ever see
  an **upward** artefact. The downward mirror — an adjustment factor that turns
  a flat month into roughly −99.98% — is bounded below by −1 and so can never
  reach the `MAX_PLAUSIBLE` ceiling, and the pair test that was supposed to
  catch it needs a partner month, which a listing's first or last month does
  not have. Now symmetric;
- two permnos linking to one gvkey in one month were absorbed by a `set()` and
  entered the cell portfolio **twice**. Now detected, with examples, and fatal;
- `run_crsp` used `elif` where the global arm carries an explicit "NO
  `continue`" comment, so a record that was both implausible and a reversal was
  counted once in one arm and twice in the other — corrupting the diagnostic
  whose entire purpose is to compare the two;
- two `continue`s in the FX path had no counter, including one that drops
  **every currency in a month** when no USD quote is present.

Fixing them changes `build_return_panel.py`, so `results/return_panel.json` no
longer matches the code that wrote it and check [9] says so:

```
FAIL  return_panel.json: written by a DIFFERENT VERSION of
      build_return_panel.py ... re-run it.
```

**That failure is the gate working, not the repository breaking.** It is left
standing deliberately: the alternative is editing the builder and quietly
keeping a result computed by the old one, which is the single thing check [9]
exists to prevent. Clearing it needs `.\run_returns.ps1` and then
`.\run_study.ps1` on an account with WRDS access, after which every study
artefact downstream is regenerated and the gate goes green. Until then the
published panel numbers are the OLD screens' numbers, and this entry is the
record of that.


---

## DEF-087 — the repository would have failed its own gate on every fresh clone

Found while preparing the first commit, by cloning the result and running the
gate on the clone rather than assuming it would behave like the working tree.

This repository content-addresses its own source: `results/manifest_scripts.csv`
records a SHA-256 for all 50 `.py`, `.ps1` and reference `.csv` files, and
check [4] **compares** rather than regenerates — that comparison is the control
that catches an edited script whose result was not re-run.

Git's default line-ending handling rewrites bytes on checkout. A `.gitattributes`
with the conventional `* text=auto` plus per-extension `eol` rules therefore
hands a cloner different bytes from the ones the manifest was written against.
Measured on an actual clone:

```
manifest rows: 50   HASH MISMATCH AFTER CLONE: 11
    check.ps1, py.ps1, run_phase0.ps1, run_pit.ps1, run_returns.ps1,
    run_study.ps1, setup_pgpass.ps1,
    src/linkage/reference/icio_countries.csv, naics_to_icio.csv,
    sic_to_icio.csv, src/segments/region_crosswalk.csv
```

**All seven PowerShell drivers and all four reference tables.** So
`python src/check_repo.py` — the command the README tells every reader to run
before every commit — would have failed on a clean clone of a repository that
passes in place. The first thing anyone did with this repository would have
been to watch its central control report a wall of corruption that was not
there.

**Fix: `* -text`.** Store the bytes, hand back the bytes, no normalisation
anywhere. Re-verified the same way:

```
manifest rows: 50   hash mismatch after clone: 0
```

and the full gate on a fresh clone with no `data/` directory now passes every
check except the deliberate `return_panel.json` staleness of DEF-086.

Setting `-text` was not enough on its own, which is worth recording: blobs
already stored under the old attributes stay normalised in the object database,
so the index has to be rebuilt (`git rm -r --cached . && git add -A`) before
the new rule takes effect. Changing the rule and re-committing left four of the
eleven still broken, and only the re-add cleared them.

**The generalisable shape:** every check in this repository had been run
**in place**, in the directory where the files were written. Cloning is a
transformation — of bytes, by a tool with opinions — and nothing had ever
tested the repository on the far side of it. The class is the same one REV-005
and DEF-085 keep finding: a control validated only in the situation it was
authored in. The difference here is that the untested situation was *every
reader's*, and the author's was the only one that worked.

## DEF-088 — the control that certified every other control was the least tested thing in the repository

Every check in this file has been justified, at some point, by "the self-test
proves it fires." That claim was never itself audited. When it was, the
self-test turned out to be the weakest artefact here, and three separate holes
in the gate had been sitting behind it.

**The laundering hole.** `results/*.json` provenance blocks carry a
`script_sha256` recording the version of the code that produced them, and
check [9] compares it against the file on disk. The comparison was a prefix
match with no minimum length, so a block containing

```json
"script_sha256": "7"
```

matched any script whose digest happened to start with `7` — one hex character,
a one-in-sixteen chance of matching an arbitrary rewrite, and a certainty of
matching if written deliberately. A corrupted result could carry a one-character
digest and the gate went green. Fixed with `MIN_DIGEST_CHARS = 12`: anything
shorter is now refused as a digest rather than accepted as a lenient one.

**The coverage hole.** The suite had 17 cases against 10 checks containing 60
distinct `fail()` sites. Coverage was being claimed per *check* — "check [2] is
tested" — when what a reader needs is that each *rule inside* a check is
tested. Spot-checking by hand found rules with no case at all, including the
pgpass-file pattern and the vendor-column-count rule, both of which exist
specifically to stop a credential or an extract reaching a public repository.
*(Spot-checking is not measurement, and this entry stopped there. The
systematic version — delete every rule in turn and see whether the suite
notices — was not run until DEF-091, and it found far more than this paragraph
implies: **36 of the 60 rules were still deletable after the fix described
here**. The number below is a case count, which is exactly the kind of claimed
coverage this entry is about.)*

Rebuilt to 33 cases, 30 of which additionally require the finding to *name* the
planted object (`token=`). The token requirement is what separates detection
from noise: an earlier audit replaced a check body with a stub that flagged
every non-`.md` file, and that stub passed 11 of the then-14 cases by reacting
indiscriminately. Nine still passed after the negative control was added. Only
requiring the message to name the plant killed it.

**The pattern holes.** Three secret shapes were not matched at all: a
PostgreSQL connection string (`postgresql://user:pw@host`), a pgpass line for
any host other than the WRDS one the pattern hard-coded, and
`os.environ["WRDS_PASS"] = "..."`. Two rules were over-broad in compensation
and were tightened rather than left to fire on prose: the bare-secret rule now
requires an `=` or a quoted value, and the account-digest rule requires an
assignment.

**Same shape as DEF-081, a second time.** `provenance._find_input` resolved
recorded inputs by basename. Two files with the same basename in different
directories collapsed to one entry, so a result could record having read a
file it had not read. Basename is not an identity; this is now the third place
in this repository where assuming it was cost a defect.

**The generalisable shape:** a test suite is an artefact and inherits every
failure mode of the artefacts it tests, including the one where nobody checks
it because it is the thing that does the checking. The measurement that
mattered — *how many rules can I delete before this suite complains* — took
under an hour and should have been the first thing ever run against it.

## DEF-089 — DEF-088's entry said the holes were closed; four were still open, and two of the fixes broke every reader's clone

Written immediately after DEF-088, by re-running its own experiments against
the file it claimed to have fixed rather than against the description of the
fix.

**Still open.** `MIN_DIGEST_CHARS` refused a *short* `script_sha256` but a
result with **no `script_sha256` key at all** was still classified `unverified`
and passed. That is a strictly easier exploit than the one DEF-088 closed: omit
the field rather than truncate it. Now a failure. Alongside it, the fourth
escape hatch DEF-088 listed as closed was live inside the entry that said it
had closed it, and the vendor-column budget was counted and printed but never
enforced — the same "counted, not enforced" error DEF-088 had itself named.

**Broken by the fix.** Two of DEF-088's own changes turned the gate red on
every fresh clone, in the DEF-087 class, and neither was caught in place:

- Check [1] failed when no WRDS username was configured. A fresh clone has
  none — `wrds_user.txt` is git-ignored and the documented `$WRDS_USER`
  workflow leaves nothing behind — so the *documented state of a new reader's
  repository* was a failure. Absence is now announced; a username **configured
  and unusable** (present but empty) is still a failure, which is the author's
  machine with the credential scan silently off, and is the condition the check
  was actually for.
- The new `unresolved`-inputs rule failed on absent files. A clone has no
  `data/`, so it failed there too. Split: absent is silent, *ambiguous* (two
  candidates, no way to know which was read) still fails.

**And the self-test could not be run at all in shipped state.** A preflight
refused to run the suite while any check was failing on the clean tree — a
sound instinct, since a check already firing cannot demonstrate discrimination.
But this repository ships with one deliberate red (the `return_panel.json`
staleness of DEF-086), so the refusal made `--self-test` unrunnable for every
reader, in exactly the state the README tells them to run it. Replaced with a
per-case instrument: the preflight warns and continues, and any individual case
whose check fires on the clean tree is reported `DIRTY` and excluded from the
pass count rather than silently counted as a pass. *(That per-case rule was
itself too broad and was narrowed the same day — see DEF-090.)*

Closing DEF-089 also required deleting a self-test case DEF-088 had added.
"No username available at all" tested a condition that is no longer a failure,
so it became a case that could never be caught — a test asserting the old
behaviour, left behind by the fix. It was replaced by "a username configured
but empty," which is the surviving failure mode.

**The generalisable shape:** the defect log is not evidence. DEF-088 was
written in good faith and four of its claims were false at the moment of
writing, because the entry was composed from the *intent* of each fix rather
than from re-running the measurement afterwards. An entry that says "fixed"
without a post-fix number is a plan, not a record.

## DEF-090 — the meta-control reported two opposite findings the same way, and refused to certify itself in the state it ships in

Two problems, one block of code, found by running the suite on the tree as a
reader receives it rather than on a tree cleaned up first.

**MISSED and DIRTY are opposite findings.** DEF-089 added the `DIRTY`
classification but routed it through the same failure flag as `MISSED`, so a
run with one dirty case and no real holes exited with:

```
self-test FAILED: at least one check cannot detect its own violation
```

`MISSED` is a hole in the gate: the check cannot see its own violation, and
the file to open is `check_repo.py`. `DIRTY` is the check working correctly on
a repository that has an outstanding finding somewhere else, and the file to
open is whichever one is failing. Sending a reader to the gate to hunt a bug
that is in their data is the kind of misdirection that gets a working control
deleted. Separate counters, separate messages; both still exit non-zero.

**The veto was aimed at the wrong thing.** DEF-089's per-case rule refused
certification to any case whose check already had findings on the clean tree.
It was aimed at a real defect — an audit once replaced a check body with a stub
that flagged every non-`.md` file, and it passed its case by reacting
indiscriminately — but it is the wrong instrument for it. Indiscriminate
reaction is caught precisely, twice, by the benign negative control and by the
`token` requirement, and the stub died to both. What the veto actually measured
was whether the *repository* currently has a finding, which is not a property
of the check under test.

This repository ships with one deliberate red — the `return_panel.json`
staleness of DEF-086, which exists so that a reader can watch the gate catch
something. Under the veto that single red permanently withheld certification
from **7 of 33 cases**, each of which had produced a new finding naming its own
plant and stayed silent on the negative control: a complete demonstration,
refused.

```
before:  self-test: 26 of 33 cases passed; 7 could NOT BE CERTIFIED ...
after:   self-test passed: all 33 planted violations were caught
```

A suite that reports "26 of 33" forever teaches its reader to ignore the
number. Now a `CAUGHT` case is certified on its own evidence and the
pre-existing count is printed as context; a **`MISSED`** case with findings on
the clean tree is reported `DIRTY`, which is where a standing failure genuinely
matters — a check that bails at its first failure never reaches the planted
rule, and the miss is an artefact of the dirty tree rather than a hole.

**What replaced the veto as evidence.** With the veto gone the suite needed an
independent demonstration that all 33 cases are load-bearing, so every one of
the 60 `fail()` sites in the ten checks was deleted in turn, each with a full
re-run:

```
all checks neutered at once   -> 33 of 33 MISSED   (no case passes by accident)
one fail() site deleted, x60  -> see the sweep below
```

**The crash that exposed the first problem is worth recording.** The new
counter was named `dirty`, and the loop already bound `dirty` to the filesystem
path of the dirty tree:

```python
dirty = os.path.join(tmp, "repo")
...
dirty += 1        # TypeError: can only concatenate str (not "int") to str
```

Python refused, loudly, on the first case. Had the collision been between two
compatible types the suite would have run to completion and reported a wrong
count — and the failure mode of a self-certifying control reporting a wrong
count is that nobody has any way to tell. The type error was the good outcome.
The habit it argues for is naming a counter for what it counts
(`uncertified`) rather than for the condition it observes, so a collision with
a variable holding a *thing* rather than a *tally* cannot be spelled the same
way.

## DEF-091 — 36 of the gate's 60 rules could be deleted with its self-test still reporting a pass

DEF-088 replaced a 17-case self-test with a 33-case one and justified the
number by counting cases. DEF-090 removed the last reason not to measure the
suite directly. This entry is that measurement, and it is the one that should
have been made first.

**The experiment.** Delete one `fail()` site, run the whole self-test, record
whether it still exits zero. Repeat for all 60 sites in the ten checks. A rule
that can be deleted with the suite green is a rule the suite does not test,
whatever the case list says.

```
all ten checks neutered at once   ->  33 of 33 MISSED    (no case passes by accident)
one fail() site deleted, x60      ->  36 of 60 DELETABLE
```

**Thirty-six.** Not edge cases: the list included the rule that searches
**git history for the WRDS username** — the single control standing between a
rotated-but-already-published credential and a repository that cannot be
un-published — along with both `.gitignore` rules, the oversized-file rule, the
raw-file-changed-on-disk rule, the sidecar size comparison, and eleven of the
thirteen rules in the result-provenance check.

**Two shapes, and the second one is the interesting one.**

*(a) No case exercises it — 34 rules.* Straightforward absence. Nothing in the
suite changed when the rule was removed.

*(b) A case exercises it, but a neighbouring rule absorbed the plant — 2
rules.* These passed while testing something other than what they were named
for. The case "a script digest too short to be evidence" plants a
one-character `script_sha256`; the short-digest rule sets `want_s = None` after
reporting, which routes the same file into the *missing-`script_sha256`* rule,
which fires and names the same file. Delete the rule under test and the case
still prints `CAUGHT`, on a message from a different rule about a different
defect. The same held for the case named "a result computed from a file that
has since changed", which was in fact being caught by the producing-script
rule, and for the JSON-dictionary case, which was being caught by the
chunked-roster rule.

**Naming the file is not attribution.** The `token` requirement DEF-088 added —
the finding must name the planted object — was the right idea one level too
shallow. Every rule in a given check tends to name the file it is complaining
about, so `token` distinguishes *this check* from *any check*, and does not
distinguish *this rule* from *its neighbour*. The fix is one argument:
every case now also asserts a fragment of the specific message its rule emits,
and a case whose rule is deleted goes `MISSED` instead of being rescued by a
sibling. Two case names were also corrected, because they had been describing
the rule the author intended rather than the one the case reached.

**The fix, and the number after it.** Twenty-seven cases were added — one for
each deletable rule that can be planted without breaking the toolchain,
including a real git repository with the username committed, then deleted, then
committed again, so that only `git log -S` can still see it.

```
before DEF-091   36 of 60 rules deletable      33 cases
after  DEF-091    6 of 60 rules deletable      60 cases
```

All six survivors fire only when the environment itself is broken — git
installed but unrunnable, pyflakes not importable, no scripts under the glob, a
test that exceeds the timeout — plus one summary line whose per-file
counterpart is tested. They are listed by name in `check_repo.py` above the
case list, because an untested rule that nobody has written down is
indistinguishable from one nobody has found.

**A real defect fell out of writing the cases.** The plant for "an input record
that is not a record at all" crashed check [9]:

```
AttributeError: 'str' object has no attribute 'get'
```

The loop that reports an input the run knew was absent ran *before* the
malformed-record guard, so a provenance block whose `inputs` entry was a string
raised rather than reporting — a traceback instead of a findings list, with
check [10] never running. That is precisely the failure the not-a-block rule
fifty lines earlier exists to prevent, reproduced one level deeper. It had been
live since the guard was written, and no case had ever handed the check a
malformed record because no case tested that rule.

**The generalisable shape:** *coverage claimed is not coverage measured, at any
level of granularity.* DEF-088 caught the version of this error where coverage
was claimed per check and measured per check. This is the same error one level
down — claimed per rule, measured per file-name — and the only reason it was
found is that the measurement is cheap and mechanical: delete a line, run the
suite, see if it notices. Every control in this repository should be asked that
question, and the ones that have not been asked should say so.

## DEF-092 — a correction signed REV-008, a round whose heading said REV-006

Found by check [6] on the working tree, in the same pass as DEF-091, and
substantially rewritten by DEF-093 once the other half of it turned up.

`PROPOSAL.md` carried a `**[STALE - ...]**` bracket announcing that two gaps it
described as open had in fact been closed, and signed the correction as having
been made in review round eight. Check [6] said that round did not exist,
naming `PROPOSAL.md` and the missing id.

**Half of that was right.** The bracket was unverifiable, and the paragraph it
sat in was the original wrong sentence with a retraction stapled into the
middle of it — a diff, not a document, telling a reader two contradictory
things and asking them to work out which was current. That paragraph now states
what is true and cites the entries that made it true (DEF-046, DEF-076, and the
three that hardened check [9]).

**The other half was that the round existed under the wrong number.** The
six-audit round now headed REV-008 was published as a *second* `REV-006`, four
thousand lines below the first. Check [6] resolves citations against a set of
known ids, so a duplicate heading is invisible to it by construction: the gate
reported "every citation resolves" while every `REV-006` in the repository was
ambiguous, and they split both ways — this file's round-summary table means the
first, every citation in `src/` meant the second. So the id that check [6]
called missing and the id it called present were two halves of one defect, and
it could see neither. DEF-093 renumbered the round and moved its thirty
citations with it.

**Two things worth recording.** First, *a correction is a claim like any
other*: the bracket was added to fix a stale paragraph and was itself
unverifiable, and marking prose as corrected is not the same as correcting it.
Second, *a set is the wrong data structure for an identifier*. Check [6] asks
"does this id resolve", which is a membership test, and membership cannot
express "resolves to two different things".

*(The id in this entry's heading appears nowhere in its body except as a real
citation. Headings are excluded from citation scanning line by line; before the
renumbering, a literal in the prose here would have been a citation with no
entry, and check [6] would have failed on the log describing the defect. This
is the same reason the self-test assembles its own fake id from pieces — and
the gate caught this entry on its first run.)*

**The generalisable shape:** the checkable half of a citation is whether it
resolves, and this repository has now been caught three times trusting
citations that did not — once by renumbering (DEF-025's class), once by citing
a round that had been misnumbered, and once by citing an entry that resolves
and is about something else (DEF-071 at OBS-016, which no mechanical rule
here can catch and which a reader found by following it).

## REV-009 / DEF-093 — ten independent audits, and the two controls that had never been pointed at themselves

Ten readers were run over the whole repository at once, one per dimension —
the gate, the statistics, the linkage layer, the fetch layer and its security
posture, README claims against artefacts, PROPOSAL and the recent log, the
older log, the runners and the publishable surface, the test suite, and the
committed artefacts. Each was given the repository rather than a diff, told to
report only what it could demonstrate, and told to try to refute its own
finding first. Every finding below was then reproduced by hand before anything
was changed; the ones that did not reproduce are listed at the end, because a
false positive that gets silently dropped teaches nothing.

Two of them are the reason this round exists.

---

### 1. The headline statistic of one module was not reproducible, and had never been

`src/study/dilution_test.py` draws 200 size-matched random subsets per period.
DEF-088 gave each period its own stream, correctly, by folding the period label
into the seed — with the built-in `hash()`, which Python randomises **per
process** for `str` unless `$PYTHONHASHSEED` is set. Nothing in this repository
sets it.

So `--seed 20260824` did not fix the stream. Three runs of the shipped code, on
the same data, with the same arguments:

```
                 1996-2004   2005-2014   2015-2024      <- core percentile
committed             85.0        98.5        83.5
rerun 1               84.0        99.0        77.5
rerun 2               89.0        99.5        78.5
```

Everything else in the file — every coefficient, every period, every count —
was bit-identical, which is what identifies the RNG as the sole source. Pinning
`$PYTHONHASHSEED` makes it deterministic, and moving it changes the answer: at
seed 0 the 1996–2004 core sits at the 100th percentile and at seed 7 at the
70th. The module prints its own decision rule four lines below —
*"Only a core estimate ABOVE the 95th percentile is [evidence of dilution]"* —
so the published verdict for a period could flip on nothing but the hash seed
the operating system happened to supply.

This is the one class of defect check [9] cannot see. It compares input digests
and script digests, and both matched: the artefact was, by every mechanical
test in the repository, a faithful product of the code and data recorded in it.
The seed was even written into the file. It just could not reproduce what it
labelled.

Seeded from `zlib.crc32` instead, which is stable across processes, versions
and platforms. Verified by running twice under randomised `$PYTHONHASHSEED`
and diffing.

**The conclusion is unchanged.** The late period is inside its own band, so
dilution still does not explain the death of the channel. Three published
numbers were wrong; the argument they support was not.

### 2. A corrupt byte in any result deleted check [9] and turned the gate green

```python
try:
    doc = json.load(open(full, encoding="utf-8"))
except Exception:
    continue
```

A `results/*.json` that would not parse was skipped: not checked, not counted,
not reported, no line anywhere saying a file had failed to load. The accident
this check exists for — a module killed mid-`json.dump` — produces exactly that
file. Truncating `results/return_panel.json` by forty bytes:

```
$ python src/check_repo.py
    33 input(s) verified, 2 unverified, 13 result(s) predate the provenance block
all checks passed - safe to commit
```

The deliberate DEF-086 red went with it. Fifteen lines below that `continue`, a
`_provenance` that is a *string* is a hard failure, on the stated grounds that
"nothing in it could be checked" — while a file where nothing at all could be
checked was forgiven. The same hole existed in check [2], where appending one
byte to a JSON hid a 400-name vendor roster from the rules written to catch it.
Both now fail.

---

### The rest of the gate

**Check [7] reported green over modules it had never parsed.** Whether a module
compiles was inferred from keywords in pyflakes' prose — `("syntax", "indent",
"tabs and spaces", "cannot contain", "unexpected eof", "invalid character",
"null bytes")` — and CPython says `expected ':'`, `'(' was never closed`,
`unmatched ')'`, `unterminated string literal`, `unknown encoding`. None of
those match, so an unparseable module was demoted to an *advisory* and then
counted in "N files, no undefined names". Reproduced on the real module DEF-054
was about: one unterminated string in `fetch_pit_classification.py`, gate green,
"37 files, no undefined names". The only message the list did cover was
`unexpected indent`, which is the one the self-test happened to plant. It now
asks Python — `compile()` — instead of guessing from a message.

**UTF-16 turned every content rule in check [1] off at once.** `read_text` used
`errors="ignore"`; UTF-16LE ASCII decodes as `P\x00G\x00P\x00…`, every NUL is a
valid UTF-8 code point, so nothing is dropped, no keyword is ever contiguous,
and no pattern matches. Windows PowerShell 5.1 writes UTF-16LE by default for
`>`, `Out-File` and `Start-Transcript`, so a pasted session transcript carrying
a `PGPASSWORD=` line and the username — the exact "credential pasted into a
note" accident this check names as its target — passed. Same text, two
encodings: four findings and none.

**`--update` retired the test suite.** Its help text scopes it to check [4]
("rewrite `results/manifest_scripts.csv` from the code on disk"). Check [5]
proves the 82-test file has not been renamed out of the glob by comparing disk
against that same manifest, so regenerating the manifest deleted the evidence.
Rename the suite, drop in a three-test stub, run the gate → "The suite cannot be
retired by renaming it"; run `--update`; run the gate → "test_smoke.py: 3/3
passed", green. DEF-076 verbatim, re-enabled by a flag pointed somewhere else.
`--update` now refuses to drop a manifested test file that is no longer on disk.

**Seven of the fourteen credential rules had no case** — eight cases were added
for them, because the UTF-16 transcript needs a case of its own and shares a
rule with the unquoted-password plant — and the two commonest
password shapes could be replaced with never-matching regexes while the
self-test still reported a pass — because the case named "unquoted password
assignment" plants `PGPASSWORD=…`, which the *pgpass* rule also matches, and
pinned its `expect` to that neighbour. DEF-091's finding one level in: an
`expect` string binds a case to a rule only if the plant has that rule's shape.
Eight new cases, one per uncased rule, each with a plant of its own shape.

**Check [1] printed "git history checked" having searched for nothing.** On a
fresh clone `user` is None, the loop body never runs, and the line printed
anyway — two lines below the message that honestly announces the working-tree
scan as not run. The one control that stands between a rotated-but-published
username and a repository nobody can un-publish, reporting itself done. It now
says which state it is in. Relatedly, a username shorter than four characters
silently disabled the scan under a line reading "username scan ran"; that is
now announced as a failure, like the empty-username case DEF-089 closed one
branch over.

**Check [10] was silently narrower than its docstring.** The pattern required a
`python`/`py.ps1` invocation *and* a path beginning `src/`, so three of the four
ways this repository documents a command were invisible to the check that keeps
documented commands runnable: a `.ps1` driver, which is how the README tells a
reader to run everything; `python -m package.module`; and any path outside
`src/`, `tests/test_icio_structure.py` above all. A RUNBOOK naming four broken
commands produced one finding. Widened to all four, with PowerShell `param()`
blocks parsed for switch names — which immediately found that nothing had ever
checked `-SkipSignal`, `-BuildOnly`, `-SelfTest` or `-Update`. Documented
commands went from 125 to 162.

**`inputs: {}` was a fourth, unrostered escape hatch in check [9].** Three
opt-outs are pinned to explicit rosters; a block that names no inputs verified
nothing and the only trace was a counter going down. Emptying the map on five
results removed five live MISMATCHED findings and the summary line moved from
"10 MISMATCHED" to "5" with no complaint. Now rostered like the other three,
with an empty roster, because every module here reads at least one file.

---

### Provenance: thirty-three inputs that no control had ever seen

`results/return_panel.json` declared five inputs. The module also reads the 32
`monthly_glb_{year}.csv.gz` extracts — 149 MB, the entire Compustat Global arm,
10.2m of the panel's 12.1m rows — and `crsp_delist.csv.gz`, without which the
default delisting convention cannot run. Check [9] verifies only what a block
NAMES, so replacing one of those extracts with a truncated or wrong-vintage copy
changed every non-US return and every downstream cell portfolio, and the gate
stayed green.

`results/network_signal.json` declared one input, the returns panel — so the
ICIO tables the signal is *made of*, the object the entire study is about, sat
outside the check too.

Both now declare what they read. This is DEF-079's shape one level up:
undeclared is unverified, and a provenance block is only as good as its
completeness, which nothing checks and nothing can.

---

### The runners: the documented remediation could not work

`README.md` prints one instruction for the deliberate red: run
`.\run_returns.ps1`, then `.\run_study.ps1`. It could not have turned the gate
green, for two independent reasons.

**Four artefacts no runner produced.** The files under `results/variants/` name
the same two panels as inputs and are written only by non-default flags, which
no driver passed. Rebuilding the panels and re-running everything the runner
covers took the gate from **one red to eight**. `--no-placebo` appeared in no
documented command anywhere, so one of the four could not be reproduced from the
repository at all. DEF-089's own finding — "an artefact no runner regenerates is
an artefact that goes stale in silence" — one directory down, inside the comment
written to close it. `run_study.ps1` was twelve steps then, and fourteen at
the close of REV-012; it regenerates all
four.

**And every derived panel changed its digest on every run, whatever the data
did.** `gzip` writes the current time into its header, so two runs 1.2 seconds
apart on identical content produced `9aef87c2…` and `c78e7cb2…`. Every result
recording a digest for one of those panels therefore went stale the moment the
panel was rebuilt, and `run_pit.ps1` and `run_returns.ps1` each ended by running
a gate that they had just guaranteed would fail. `mtime=0` makes the output a
function of its content.

Also here: `run_phase0.ps1` printed "finished WITH FAILURES" in red and exited
**0**, so a failed fetch was indistinguishable from a clean run to anything
reading an exit status; `run_study.ps1`'s precondition gate counted
`l1_edges_*.csv.gz`, which nothing downstream reads, and passed on 28 zero-byte
files that the repair command it printed could not fix; `-SkipSignal` rebuilt
the panel while leaving the signal built from the old one; and three committed
results (`cell_map_validation`, `segment_label_landscape`,
`universe_audit_equity`) were produced by no runner and no documented command.

---

### Security, in the file whose only job is security

`setup_pgpass.ps1`:

```powershell
$lines = Get-Content $pgfile | Where-Object { $_ -notmatch ... }   # <- ONE line -> a String
$lines += "${WrdsHost}:${WrdsPort}:${WrdsDb}:${user}:${escaped}"   # <- string CONCATENATION
```

A pipeline yielding exactly one object returns a `String`, not an array, so on
the commonest starting state — a `pgpass.conf` holding one entry for some other
database — the two lines fused into one:

```
otherdb.example.com : 5432 : mydb : alice : <their password><the WRDS host> : 9737 : wrds : <user> : <password>
```

*(spaced out, and every value replaced with a placeholder: written as a real
pgpass line this example matched check [1]'s own pgpass rule and failed the gate
on the entry describing the defect — the check working on its own documentation,
and the reason `plant_badcite` and `plant_missing_script_doc` assemble their
fixtures from pieces.)*

libpq reads everything after the fourth colon as the password. **The WRDS
username and password became part of the credential sent to a third-party
server**, and the WRDS entry no longer matched, so every WRDS script prompted
anyway while the script printed success. Zero other entries and two other
entries both behaved correctly, which is why it survived: the failure needed
exactly one. Fixed with `@( )`, and verified against all four starting states
under a real PowerShell.

Two more in the same file: the `pgpass.conf.bak` written before every rewrite
kept `%APPDATA%`'s inherited ACL — SYSTEM and local Administrators — while the
file beside it was locked down, and it matters most at the one moment the README
tells the author to run this script, after **rotating** the password, when the
`.bak` is the only copy of the old one and nothing deletes it. And
`Set-Content -Encoding utf8` writes a BOM under Windows PowerShell 5.1, which on
a first run would prefix the host field and make libpq never match. Both closed;
the file is now written BOM-free on both PowerShells and both files get the ACL.

`.gitignore` claimed to be "kept in step with `check_repo.py`'s `VENDOR_EXT`"
and was missing **13 of the 45** extensions, `.gz` among them — the one
`VENDOR_EXT`'s own comment singles out as the REV-008 lesson. Verified with
`git check-ignore` against every member of both lists under
`core.ignorecase=true`, the Windows default: 0 of 45 missing now.

And the 403 escalation in `download.py` overwrote `POLITE_UA` unconditionally,
so `--polite-ua` — the flag whose purpose is to identify this client honestly —
was silently reverted by the first 403, which is precisely the moment the
operator asked to be identified; it also asserted a `Referer` from the OECD
landing page to hosts with no connection to the OECD. A polite run now escalates
its headers and keeps its own User-Agent, and a Referer is sent only when the
caller supplied one.

---

### Research code

**The delisting month.** See DEF-095, where it is fixed and tested.

**`--lag-months` is quantised to whole years and its help text is not.** The
default is right and matches the docstring, but the flag maps 12–23 to the same
cutoff and **0–11 to a twelve-month look-ahead**, silently. `--lag-months 6`
sounds like a natural sensitivity and puts a fiscal-2003 classification in force
from January 2003. Values that produce a look-ahead are now refused.

**`duplicate_gvkey_months: 0` was a tautology,** published as a measurement. It
asked whether a global row landed on a month in the same dict, tested with the
same predicate, that the global arm uses to *skip* those rows. Zero by
construction — and in particular it could no longer detect the key-space
mismatch `ikey()` exists for, because that makes the lookup miss in both places.
Replaced with an invariant that can fail: more than twelve rows-with-a-return in
a gvkey-year is a duplicate, whatever produced it.

**Per-cell domestic-share percentiles counted cells that buy and sell nothing.**
`np.divide(..., where=colsum > 0)` writes 0.0 for an empty column, and 121
upstream / 123 downstream cells in 2011 entered the percentiles as a *measured*
0% domestic share. The HHI two lines below already filtered them, so one dict
summarised the same object two ways. 2011 p10 upstream 0.4071 → 0.4467,
downstream 0.2292 → 0.2978. The matrix totals the signal consumes are
unaffected.

**`--min-cap-pct` put month-*t* conditioning back,** three lines under two
comments explaining why it had been removed: `cap_by_month[m][c]` exists only if
the cell has a month-*m* row, so the size screen's existence test dropped
exactly the cells that stop reporting during the month. 44 of 342,541 universe
cell-months and no committed artefact uses the flag — but it is a look-ahead
offered to a reader as a sensitivity.

**A sensitivity run overwrote the panel the next stage reads.**
`build_network_signal.py --edition 2023` routed its JSON to
`results/variants/` and wrote `data/derived/network_signal.csv.gz` regardless,
so the headline `results/network_signal.json` described a file that was no
longer on disk. DEF-072/DEF-080's shape one level down, in the routing helper
written to end it. Tagged runs now write tagged data files.

**Three fetch modules could only be imported as `__main__`,** so their failure
branches were structurally untestable — the condition DEF-079 identified as the
reason its own bug survived, fixed in one file and left in three siblings.

**`fetch_returns.py`'s resume path verified nothing.** The test was "the file
and its sidecar exist"; the module's docstring said "a year already on disk with
a matching hash is skipped". `download.fetch` does compute it and refuses on
mismatch, so the two acquisition routes disagreed on the DEF-040 rule and the
WRDS route was the lenient one. A truncated extract printed `[skip]` and
`write_manifest` copied the stale hash and byte count into the committed
manifest — the artefact that ships, since `data/` is git-ignored.

**`fetch_pit_classification.py`'s sidecar named arms that contributed nothing**
and recorded the *last* arm's `WHERE` clause, when DEF-053's whole point is that
the two arms need different ones — so a reader replaying the recorded predicate
against the other arm gets zero rows. On the impossible-filter branch it wrote
the internal sentinel `<<IMPOSSIBLE>>` into the record as if it were SQL. It
now records what actually ran, per arm.

---

### Published numbers, and two claims that were not numbers

Corrected in `README.md`, and in the log entries that carried them. The `is`
column is **as measured in this round**; five of its rows moved again in the
REV-012 rebuild and are reconciled in a note below the table:

| where | said | is |
|---|---|---|
| dilution percentiles | 86 / 100 / 75 | **83 / 98 / 80** |
| random-control overlap | 74 / 50 / 45% | **92 / 59 / 50%** |
| country-neutral break-even by period | 21 / 14 / 5 bp | **22 / 13 / 5 bp** |
| OBS-021's whole cost table | pre-DEF-086 run | current artefact |
| OBS-021's `foi_up` control table | corrected nowhere | corrected |
| break-test candidate dates | 240 | **243** |
| core-cells sup-Wald p | 0.073 | **0.074** |
| `foi_up` sup-Wald p | 0.282 | **0.283** |
| same-sample FE t | 4.8 | **4.7** |
| revision-bound 90th percentile | 0.43–0.50 | **0.40–0.50** |
| flat-placebo source cells | ~1,700 | **~860** |
| firm-years in phase 2b | 1,845,000 | **1,851,427** |
| 2010–2026 label composition | 58.7 / 18.0 / 12.7 / 8.4 | **59.2 / 18.2 / 12.8 / 7.6** |
| 2009 reversal | "seven years of opening" | **four** |

*(**REV-012 reconciliation.** The rebuild moved five of those `is` values:
dilution percentiles 83 / 98 / 80 → **88 / 99 / 77**; country-neutral
break-even by period 22 / 13 / 5 → **23 / 14 / 5 bp**; core-cells sup-Wald p
0.074 → **0.056**; `foi_up` sup-Wald p 0.283 → **0.285**; same-sample FE t
4.7 → **4.8**. The rest are unchanged, including every row this table was
written to fix in kind rather than in magnitude. Two of these deserve a
sentence rather than a number. The core-cells sup-Wald p-value moved further
than anything else in this table (0.074 → 0.056; several panel counters moved
far more in relative terms, and are in REV-012 §11) and it moved the two
break-test samples *closer together*, which is the direction that makes the
2016-02 agreement stronger, not weaker — and the shape comparison, which is
what OBS-020's conclusion actually rests on, did not move. The same-sample
FE t went back to 4.8, the value this round struck. That is not the
correction being undone: 4.8 → 4.7 was a real re-measurement on the panel as
it stood, and 4.7 → 4.8 is another one on the rebuilt panel. A number that
returns to a struck value after an unrelated rebuild is the expected
behaviour of a statistic sitting between two roundings, and reading it as a
reverted fix is the mistake this note exists to prevent.)*

And two statements that were wrong in kind rather than in magnitude:

**"Edge list and Leontief inverse built for every one of them."** There is no
matrix inversion in `build_edges.py` — `grep -c "np.linalg"` returns 0. The only
inverse in the repository is in `total_requirements.py`, run once, for 2022,
whose artefact is a one-element list. The 28-year table is direct coefficients.
The contradiction was visible in the numbers all along: its 2022 column reads
63.5%, which the same README paragraph identifies as the *direct* share, against
47.3% for the Leontief total.

**"0.1895, the only significant upstream number in the study."** Contradicted
fourteen lines further down by the README itself and by **six** 1996–2004
estimates across the artefacts — 0.1902 (t 2.72), 0.1837 (2.61), 0.1791 (2.56)
and 0.1669 (2.68) under a country-lag control, **and 0.1186 (2.69) and 0.1092
(2.57) under the country×month fixed effect itself**. *(Values as they stand
after the REV-012 rebuild; the count of six, which is what this bullet is
about, is unchanged, and every one of the six still clears t = 2.)*

*This paragraph said "five estimates … every one of them under a control weaker
than the fixed effect" until REV-012. Both halves were wrong, REV-011 §6 found
them and corrected the README, and the correction was not applied back to the
entry that carries the claim — which is the log↔code, log↔log failure REV-011
§6 is itself about, committed inside the fix for it. The count is now
re-derivable: every `foi_up` mean/t pair in `results/` and `results/variants/`
with |t| ≥ 1.96 and a 1996–2004 window, de-duplicated across the two files that
report the same regression. REV-012.*

`PROPOSAL.md` claimed "every committed table carries the SHA-256 of its own
bytes" — none of them does; the raw inputs do, and the results carry a
`_provenance` block instead, which is the stronger claim. REV-002 had already
caught one variant of that sentence. Its status line claimed "phases 0–6 run"
against a phase numbering that is not the README's and under which phase 3, the
synchronisation ladder, is unbuilt.

---

### The duplicate identifier, and why check [6] could not see it

Two headings defined `REV-006`, four thousand lines apart, for two different
review rounds — recorded at DEF-092, renumbered here.

---

### What did not reproduce

Reported by an audit, checked, and not changed:

* **`--lag-months` in the committed panel.** The reviewer's reading implied the
  shipped `pit_panel.json` carried a twelve-month look-ahead. It records
  `lag_months: 12`, which maps to the documented cutoff exactly. The flag is a
  trap for other values; the artefact is correct.
* **`PROPOSAL.md` §4 overstating the exhibits.** It says "Three, and the README
  shows one", which was honest about the count. It has been sharpened anyway,
  because the one exhibit that exists is the *input* to exhibit 1 rather than
  exhibit 1.
* **A plant leaking into the working tree.** A 151-file digest snapshot before
  and after `--self-test` was identical.
* **`.gitattributes` and clone fidelity.** All 50 manifest rows re-hash
  correctly through a clone, plain and with `core.autocrlf=true`. DEF-087 holds.
* **The `82/82` counter.** Four separate attacks on it — an injected failing
  test, a test defined after `__main__`, a `sys.exit(0)` inside a test, and
  deleting the fixture tree — were all caught. See DEF-094 for what the tests
  do and do not assert, which is a different question.

---

**The generalisable shape, and it is not the same one as last time.** DEF-088
through DEF-091 were about controls that could not detect their own violation,
and the instrument for that is deletion: remove the rule, see if anything
notices. Two of the three worst findings here are invisible to that instrument.
A result whose seed does not reproduce passes every digest comparison in the
repository, because the digests are all of *inputs*, and the defect is in the
mapping from inputs to output. A provenance block that omits an input passes for
the same reason: the check verifies what it is told to verify, and nothing
verifies the telling. The class is **controls whose scope is supplied by the
thing they audit** — and the only instrument for it is to compare the artefact
against the world, not against its own declaration.

## DEF-094 — half of the test suite's coverage was not load-bearing, measured by mutation

DEF-091 asked the gate whether each of its rules could detect its own
violation, by deleting them one at a time. This is the same question asked of
the test suite, by the same method one level down: change one semantic element
in a module the suite imports — flip a comparison, swap an axis, remove a `.T`,
loosen a threshold constant, return an empty dict — and see whether `82/82`
becomes `81/82`.

```
138 distinct mutations across the 16 modules the suite imports
     71 caught          67 SURVIVED (49%)
```

The suite's own machinery is sound, and that was worth establishing first. Four
separate attacks on the `N/N passed` counter — injecting a failing test and
bumping the constant, appending a test *after* the `__main__` block, a bare
`sys.exit(0)` inside a test, deleting the whole fixture tree — were all caught.
The number is honestly computed. The problem is what the 82 assertions assert.

### What survived, and what it would have cost

**A look-ahead into every portfolio weight, from a one-character edit.**
`one_security_month` returns `"w": (prev or {}).get("mcap")` — the
capitalisation the month STARTED with. Writing `mcap` there instead puts the
month's own return inside its own weight, for every value-weighted cell
portfolio in the study:

```
unmutated:  ret_local = 1.0   mcap = 2000.0   w = 1000.0
mutated:    ret_local = 1.0   mcap = 2000.0   w = 2000.0     82/82 passed
```

`test_share_classes_are_value_weighted_on_the_lagged_cap` is named for exactly
this defect and hand-builds records with `w` already populated: it tests the
*consumer* of the field. Nothing tested the producer.

**`weight_matrices` was never called.** The function that builds the upstream
and downstream matrices — the network object the entire study rests on — had
zero line coverage, so removing `np.fill_diagonal` (a cell becomes its own
linkage partner, and its own lagged return enters its own signal), normalising
on the wrong axis, and dropping the `.T` on the downstream matrix all survived.
DEF-082 is the entry about getting that axis wrong.

**Eight structural checks in `icio_structure.py` could be deleted together** —
including the one that catches a transposed or permuted matrix, the one that
catches a missing `VA` row, and the one that catches a renamed final-demand
vocabulary — and the suite still reported 82/82. Every one is live and
reachable; no test had ever built a violating table. This is the module the
test file is named after, and it was the weakest in the study (20 of 30
mutations survived).

**Threshold constants were decorative.** `MAX_REL_LARGE` 1e-4 → 1e9,
`MAX_MEDIAN_ABS` 0.10 → 1e9, `MAX_NONPOSITIVE_OUT_FRAC` 0.05 → 1.0,
`SHUMWAY_RETURN` −0.30 → −0.60, `FX_LEG_DAYS` 7 → 90, `ADJ_ARTEFACT_DOWN`
0.90 → 0.10, and adding `"12"` — foreign-incorporated — to `COMMON_SHRCD`,
which is the DEF-074 error. All survived. `apply_cell_map`'s three refuse-to-
proceed constants are used only inside `main()`, which no test enters, so the
module's entire coverage gate is untested.

**Two closed defects were revertible.** DEF-030's `MISSING` set can be shrunk
to `{""}`, restoring "a confident, specific, false claim that the firm belongs
to a real economy ICIO does not model". REV-008's symmetric adjustment-factor
screen can be made one-sided again, and the −99.98% artefact it exists for —
which is bounded below by −1 and can never reach the `|v| > 9` ceiling — passes
into the panel unflagged.

**The stationary bootstrap could stop resampling.** Replacing the geometric
restart with `j = (j + 1) % T` makes every draw a circular rotation of the same
series, so `break_pvalue` and `shape_pvalue` build their nulls from 999
rotations. The existing test is honestly named — it asserts length, set
membership, and the degenerate `mean_block=1e9` limit — and a rotation
satisfies all three by construction.

**And the sup-Wald statistic's variance normalisation.** Returning
`abs(a.mean() - c.mean())` instead of `(a.mean() - c.mean())**2 / d` survived,
because the existing test asserts only the argmax *location* and that the
statistic is positive, both invariant to the scaling.

### Vacuous by construction

Three crosswalk tests loop `for r in _crosswalk()` with no non-empty guard and
pass on an empty collection — verified. `test_the_two_industry_routes_use_the_same_naics_router`
is purely differential: it asserts the two routers *agree* and never what the
right answer is, so applying the same truncation-order inversion to both leaves
it green. The suite is aware of this failure mode — `test_gics_plausible_uses_only_real_icio_industries`
carries `assert len(acm.GICS_PLAUSIBLE) >= 8` with a comment saying why — the
guard is simply missing from the three that need it.

### Untested surface, stated precisely

**18 of 36 modules under `src/` execute not one line during the suite** — a
little under half the tree by line count. Two are worth naming:
`total_requirements.py`, which computes the Leontief inverse the linkage
construction depends on, and `check_repo.py` itself, whose only cover is its
own self-test — 74 cases when this was written, 79 since REV-012.

*(The module count is the stable figure and is re-derivable from the transitive
import closure of the sixteen modules the suite imports. The line figure is
not: this entry has now carried three versions of it — "7,174 lines, 51%", then
"7,687 of 15,678, 49.0%" — each taken at a different moment and each stated in
the present tense, in an entry whose subject is coverage claims that are not
measurements. Every round that edits `src/` moves it. Corrected REV-011. The
correction also left the sentence it was inserted into standing, so the
paragraph named the same two modules twice and gave the self-test's case count
twice; de-duplicated, and the count dated, in REV-012.)*

### What was done, and what was not

**Nine** test functions were added, covering twelve of the survivors — the
three `weight_matrices` conventions share one function, and the permuted matrix
and the missing tail row share another. In order: the lagged-cap weight, the
three `weight_matrices` conventions, the demeaned design matrix, `MISSING`, the
symmetric adjustment screen, the bootstrap's restart, the sup-Wald scaling, the
permuted matrix and missing tail row, and the renamed final-demand vocabulary.
*(This said "Eleven tests … one per survivor" and then listed twelve survivors.
REV-011 replaced that with an addition — 82 + 9 + 2 + 3 + 1 = 97 — and asserted
it "is what `grep -c \"^def test_\"` returns", which it was not: the file held
96, so one of the five terms is off by one and the history cannot now be
reconstructed from the entries. A correction that swaps a wrong count for a
wrong sum is the defect class this entry is about. **The count is not asserted
here at all any more.** `tests/test_icio_structure.py` pins it in
`EXPECTED_TESTS`, refuses to run if the collected count, the source count and
the constant disagree, and check [8] fails if PROPOSAL.md's figure drifts from
it — it is 115 at the close of REV-012 and the three of those are what say so.)* `write_zip` gained `row_labels` and `drop_tail`,
because one `sectors` list was used for both the header and the row labels —
so a permutation moved both, and the check that catches a transposed matrix
could not be reached from a test at all. Every one of the nine was verified by
re-applying its mutation and watching it fail. *("the eleven" until REV-012 —
residue of the withdrawn count above, left behind by the correction that
withdrew it.)*

**One reported survivor was not a defect, and it is the more interesting
result.** Dropping `Ys.append(gy - gy.mean())` — not demeaning y under the
fixed effect — survived, and no test can catch it, because with X demeaned
within group `Xg' 1 = 0` and therefore `Xg' yg == Xg' (yg - ȳg)` exactly. The
estimate is identical. Writing a test that "caught" it would have been a test
that lies about what the estimator does. It is kept in the code because it
makes the residuals the within-group residuals the printed diagnostics
describe, and the new test says so in its own docstring rather than claiming
coverage it cannot have.

**Most of the 67 survivors are not closed and this entry is the record of
them.** The number to quote for this suite is not its test count; it is *49% of
semantic mutations survived before this entry, and the ones listed above are
the ones that no longer do*. Since REV-011 the harness is committed —
`python tests/mutation_sweep.py --target tests` re-runs the sweep over a
hand-written list of the elements a reader would call load-bearing, and
`--target gate` runs the rule-deletion sweep on `check_repo.py` — so the claim
is re-derivable rather than reported. The committed list is **37** mutations,
all 37 caught as of REV-012 — 14 at REV-011, and 23 added in REV-012 against
REV-011's and REV-012's own changes, the acquisition layer (which had no test
of any kind until REV-012 made its modules importable) and the guard CALL
SITES, which every test written for a guard had left unmeasured; the 138-mutation sweep this entry reports was ad hoc and its list is
not recoverable, which is stated rather than implied. A coverage claim that is not a measurement is the
thing DEF-088 through DEF-091 were about, and a test count is not a
measurement.

---

## DEF-095 — the delisting month was dropped before the delisting return could be applied

`results/return_panel.json` carries this sentence:

> Compustat Global has no delisting return. The US arm is corrected via CRSP;
> the rest of the world is not, so non-US returns are survivorship-biased
> upward in the exit month and the bias is one-directional.

The US arm was biased the same way, for a different reason.

CRSP dates a monthly observation at the **month end**. `ccmxpf_lnkhist.linkenddt`
and `stocknames.nameenddt` close on the **delisting date**. `run_crsp` resolved
both intervals with a day-level test:

```python
gv = lookup(link, p, day)          # day == "2010-03-31"
if gv is None:
    stats["crsp_no_gvkey"] += 1
    continue                        # <- the whole row, before crsp_return()
```

For a security delisting on 2010-03-15, `"2010-03-31" <= "2010-03-15"` is
false. The row is discarded as `crsp_no_gvkey` or `crsp_no_shrcd`, and the
firm's last and worst month — the one carrying `dlret` — never reaches the
panel. For a US-only firm with no Compustat Global listing it is lost from both
arms.

**The module already knew.** `run_global`'s docstring records the mechanism
from the real extract — *"a link ending mid-month put that whole month inside
the span while the day-level lookup rejected the msf row, losing every link's
final month"* — and DEF-074 changed which set is used for cross-arm
**suppression** without changing the row loss.

**And the diagnostic built to catch it could not.** `delist_no_monthly_row`
counted delisting events whose permno is not in `seen_permnos`, and
`seen_permnos.add(p)` runs *before* both filters — so a permno whose delisting
month was dropped is still "seen". It read 0 in the published run and would
read 0 under any size of this defect. It now counts events whose month produced
no **emitted** row, which is the question its name asks.

**The fix.** A monthly observation stands for a month, so an interval that
overlaps the month is in force for it. `lookup_month` tries the day test first —
nothing that worked changes — and falls back to the interval that ends latest
inside the month, which is the one in force when trading stopped.

```
                                    lookup      lookup_month
link closes 2010-03-15, row 03-31   None        gv1        <- the delisting month
row inside the interval, 02-28      gv1         gv1
row in the month AFTER, 04-30       None        None
two intervals inside the month      -           the later one
an exact day match available        B           B          <- still preferred
```

Two tests, because the first one is not enough: one on `lookup_month` itself,
and one that drives `run_crsp` end to end over a two-month fixture whose link
and share-code interval both close on the delisting date. Swapping the call
site back to `lookup` leaves the first test green and fails the second — which
is DEF-094's finding, applied while it was still fresh.

**Not measured here.** The size of the correction on the real extract needs a
rebuild of the panel. `results/return_panel.json` recorded `delist_dlret: 1650`
and `delist_shumway: 12` across 1.86m US firm-months spanning 1993–2024, and
1,662 delisting corrections over three decades of a linked common-share
universe is low enough to be worth re-reading after the rebuild.

*(**Measured, REV-012.** The rebuild ran. `delist_dlret` is 12,874 and
`delist_shumway` is still 12, on 1,868,127 US firm-months —
`crsp_delist_month_recovered` counts 11,538 months that the day-exact
`lookup` had been dropping, and 137 more that a strict same-month match
superseded. The suspicion recorded above was the right suspicion and it was
the right size: 1,662 corrections was too few by a factor of about eight, and
the missing ones were exactly the months this defect describes — the ones
where the link and the share-code interval both close on the delisting date.
What the entry could not know was whether the coefficient moved. It barely
did: pooled `foi_do` under the fixed effect went 0.0620 (t 5.15) to 0.0636
(t 5.26) — 16 basis points of coefficient on a rebuild that added 11,538 rows.
A defect worth eleven and a half thousand rows of the panel and sixteen basis
points of the headline is the ordinary case, not the dramatic one, and this
log has more often found the reverse.)*

## REV-010 / DEF-096 — the round that audited the previous round, and found that one of its fixes would have aborted the pipeline

REV-009 was a large round: two headline defects, thirty-odd smaller ones, and
new code in fifteen modules. This round audited **the fixes**, not the
repository — two readers, one given the changed code with instructions to break
it, one given the three documents with instructions to check every number
against the artefacts. Both found real things, and one of them found the worst
defect either round produced.

---

### 1. DEF-095's fix would have aborted every panel build on an ordinary CCM link handover

The fix replaced a day-level interval lookup with `lookup_month`, so that a
CRSP monthly row dated at the month end still resolves a link that closed
mid-month. That is right for a delisting. It is wrong for the other thing that
closes a link mid-month, which is far commoner: **a gvkey's primary link
handing over from one permno to another.**

Permno A's link closes 2010-03-15, permno B's opens 2010-03-16. No overlap,
both `LU`/`P`, both common equity — the ordinary succession pattern. Under a
blanket fallback A resolves by overlap and B resolves by day, the arm writes
**two rows for one gvkey-month**, and `run_crsp`'s own duplicate guard does
what it is supposed to do:

```
1 CRSP firm-months were emitted TWICE for the same gvkey - two permnos linked to one
gvkey in one month. Every one of them enters its cell portfolio with double weight.
  The CCM link filter (linktype LU/LC, linkprim P/C) is supposed to make this
  impossible; if it is firing, the filter or the link window is wrong.
exit=1
```

The `sys.exit` happens **inside** the open output file, so
`data/derived/returns_monthly.csv.gz` is left overwritten with a US-only,
duplicate-bearing panel that is a *valid gzip*, with no JSON beside it and
nothing downstream able to tell. A fix for a survivorship bias that aborts the
pipeline on a common link pattern, and leaves a plausible corrupt file behind,
is worse than the bias.

**Why the test did not catch it.** DEF-095 added two tests, one on
`lookup_month` and one driving `run_crsp` end to end. The second calls
`run_crsp` **without** `emitted=`, which disables the duplicate guard, and its
fixture has one permno. The end-to-end test was written to prove the row is not
dropped, and proved exactly that.

**The fix.** The month-overlap fallback is now reached only for a permno with a
**delisting dated in that month** — the case DEF-095 exists for — and the row
is *deferred*: written at the end only if no other permno claimed that
gvkey-month by the strict day test. When a gvkey continues under a successor,
the successor's row IS the firm's month and the delisting row would be a double
count.

```
handover, no delisting      -> 1 row (the successor's), no duplicate, exit 0
delisting, no successor     -> 2 rows, the delisting month recovered at -0.415
delisting AND a successor   -> 1 row (the successor's), 1 superseded, exit 0
```

Three regression tests, one per case. A differential fuzz of 200,000 cases
found no row that previously resolved and now resolves differently.

### 2. `delist_no_monthly_row` was wrong before DEF-095 and wrong after it, in the same way

The counter's own comment says the original was wrong because it tested a
POST-FILTER set, so "an event whose permno has an msf row that was dropped as
non-common equity was being counted here — and non-common equity delists
constantly". DEF-095 moved it to `emitted_months`, which is also post-filter,
and reinstated precisely that. On the real extract, `crsp_not_common` is
658,069 rows and `crsp_no_gvkey` is 489,927; every delisting in those
populations would have counted as "no monthly row", a phrase that would be
false for most of the total. *(661,369 and 482,698 after the REV-012 rebuild;
the argument does not turn on the exact size of either.)*

Split into the two facts it was conflating, with the first now built from a set
recorded **before any filter**:

* `delist_no_monthly_row` — CRSP records the delisting and there is no monthly
  observation at all.
* `delist_month_filtered` — the observation exists and did not reach the panel.
  This is the one DEF-095 is about, and the one that must fall.

### 3. The other fixes, and what was wrong with them

**The provenance block hid the signal it was added to create.** DEF-093 made
`build_return_panel.py` declare its 32 `monthly_glb_*` inputs — and filtered
the list by `os.path.exists`. `provenance.record` writes an absent input as
`{"missing": true, "optional": false}` and check [9] fails on exactly that, so
pre-filtering deleted the alarm: a truncated extract directory would have
produced a panel missing a whole year of the arm that supplies 10.2m of its
12.1m rows, with a clean provenance block and a green gate. That is
"undeclared is unverified" one line further in than the comment describing it.

**The new duplicate invariant had the blind spot its own docstring claimed to
have removed.** It justifies replacing the old counter by saying that under a
gvkey key-space mismatch (DEF-064) the old one "would still say zero" — and
under the same mismatch the replacement also reads zero, because it keys on the
gvkey each arm *wrote*: two disjoint key spaces, twelve rows each, no
collision. It also counted only rows carrying a return, so a gvkey-year written
twice with one leg blank read clean. Both closed, and a control that actually
catches DEF-064 added beside it: two arms that share **no gvkey at all** is a
key-space fact, not a universe fact, and it is now fatal.

**`decode()` silenced check [1] on a NUL-padded UTF-8 file.** The BOM-less
UTF-16 heuristic asked only whether a quarter of the first 4 KB was NUL, so a
UTF-8 file with a NUL run at the front — the classic unclean-shutdown artefact
on Windows, which is where PowerShell transcripts come from — was decoded as
UTF-16 and every content rule went quiet. A regression, in that one direction,
from the `errors="ignore"` it replaced. UTF-16 ASCII puts its NULs on
alternating bytes and a padding run does not; requiring 90% of them to share a
parity separates the two.

**Check [10] false-positived on two legitimate documented commands.** The
PowerShell flag pattern was unanchored, so the hyphen inside a *value* was read
as a switch — `-WrdsUser jane-doe` reported as "`run_returns.ps1 -doe`, and
that script does not accept `-doe`". And a driver that declares
`[CmdletBinding()]` genuinely accepts the common parameters, while the
whitelist held only `-Verbose` and `-Debug`: documenting `-ErrorAction Stop`
would have failed the gate. *(This said "all five drivers declare
`[CmdletBinding()]`". `run_phase0.ps1` has a bare `param()` and no attribute,
and `setup_pgpass.ps1` has no `param()` at all, so two of the scripts the
README tells a reader to run do NOT get the common parameters — which is why
the widening is conditional on the attribute rather than applied to every
`.ps1`. Corrected REV-011; the count itself — five of the seven `.ps1` files —
corrected in REV-012, where `check_repo.py` was still asserting "all five"
three lines above a comment naming the counter-example.)*

**`--min-cap-pct` did not drop the fraction its name promises.** Cells with no
capitalisation in either month were excluded from the percentile denominator
*and* auto-retained, so `--min-cap-pct 50` over a universe half of which had no
cap held 30 of 40 cells instead of 20 — and the cells waved through were
exactly the ones the screen targets, since `build_cell_returns` writes an empty
`cap_usd_lag` precisely when the cell's lagged weight is zero. They are dropped
now, and counted, because a cell with no capitalisation at the rebalance was
not investable then.

**Check [1] still printed "username scan ran" when it had not.** The
too-short-username failure DEF-093 added did not suppress the success line, so
the same check emitted both. The gate went red, so this was contradictory
output rather than a hole — but "a sound guard, applied silently, under a line
that then printed *username scan ran*" is the fix's own complaint about the
code it replaced.

**`_skip_if_filed` said "hash matches" without checking.** `if want and got
and got != want` falls through a falsy `want` straight to the success line, and
`write_wrds_sidecar`'s docstring records that this repository once wrote
sidecars with no `sha256` — the case the guard exists for, and the one case it
was silent on. A sidecar with no digest, or an unreadable one, is now a refusal,
matching what `download.fetch` already did.

**And what `--lag-months 12` actually buys was overstated.** The arithmetic is
right and the guard blocks the look-ahead values correctly, but the minimum
elapsed time between a fiscal year end and its use is **zero**, not twelve
months: a December fiscal-year end is in force from 1 January, before the
filing lands. The guarantee is "the fiscal year had ended", not "the filing was
public". The refusal message now says so, and names 24 as the first value that
guarantees a non-negative knowability margin for every fiscal-year end.

---

### 4. What the document audit found: corrections announced and not made

DEF-093's own summary table lists fourteen numbers as "corrected in
`README.md`, and in the log entries that carried them". A reader given the
three documents and the artefacts found that several were corrected in one
place and not the other, and this is the third round in which that has been the
finding:

* Three `PROPOSAL.md` claims DEF-093 records as fixed were still there verbatim
  — including "every committed table carries the SHA-256 of its own bytes",
  which REV-002 had already caught once.
* The README carried **two contradictory remediations** for the deliberate red,
  eighty lines apart, and kept the superseded one — the one DEF-093 says
  "could not have turned the gate green".
* The sup-Wald core-cells p-value read 0.074 in the README's table and 0.073 in
  the prose four lines below it; OBS-020's *corrected* table still carried the
  withdrawn 0.073 and 0.282, and contradicted itself nine lines later.
* OBS-010 still said "2009 reverses seven straight years", and OBS-016 still
  called 0.1895 "the one significant upstream result in the whole study" and
  refuted it fourteen lines later.
* "Four requirements", followed by five bullets — the fifth added by DEF-093.

And the replacement text written to fix the "only significant upstream number"
overclaim **was wrong in the same way**: it said five estimates clear t = 2 and
that every one is under a control weaker than the fixed effect. There are six,
and two of them are under the fixed effect — one of which the very next
paragraph of the README reports. Corrected to the narrow statement that
survives: the fixed effect costs the 1996–2004 coefficient between a third and
two thirds of its size, and upstream is insignificant pooled at the one-month
horizon under all four specifications. *The version of this sentence written
here also claimed "every significant upstream estimate is a 1996–2004 estimate"
and "insignificant pooled everywhere"; both are refuted by the decay block of
the artefacts this entry was checking, and are corrected in REV-012 §3.*

DEF-094's own measurement had three errors of the kind it was written about:
"18 of 35 modules" (there are 36), "51% of the tree" (49.0%), and a line count
taken before the DEF-093 edits that grew thirty files. The self-test sweep
figures in README and in `check_repo.py` are stated in the present tense and
describe a sweep run before DEF-093 added seven rules — 60 sites then, 69 at
the close of REV-012 — so both now say when they were measured.

---

**The generalisable shape.** REV-009 closed a class it named precisely:
controls whose scope is supplied by the thing they audit. This round is about
something narrower and more embarrassing — **a fix is a change, and a change
needs the same audit as the code it replaced.** Five of the eight code findings
above are defects *introduced by* REV-009's fixes, and four of them are the
fixed version of a defect reintroducing the thing the fix was for, one level in.
The instrument that found them was not cleverness: it was pointing a reader at
the diff with instructions to break it, which is the same instrument REV-008
recorded as "the countermeasure that actually worked", written down and then
not applied to the round that recorded it.

## REV-011 / DEF-097 — the fix to the fix to the fix, and the two claims that were finally made re-derivable

Third round in a row auditing the previous round's changes. REV-010 found that
five of REV-009's eight code findings were defects REV-009 itself introduced,
and wrote that down as its generalisable shape. This round found the same
pattern one level further in — including in the fix REV-010 was named for.

### 1. REV-010's own narrowing reinstated the defect it was fixing

DEF-095 recovered the delisting month by falling back to a month-overlap
interval lookup. REV-010 found that a blanket fallback aborts the build on an
ordinary CCM link handover, and fixed it two ways at once: it **deferred** the
fallback-resolved rows, and it **gated** the fallback on the permno having a
delisting dated in that month. The deferral is what prevents the abort. The
gate was unnecessary, and it silently reinstated DEF-095's row loss for every
mid-month link close that carries no `msedelist` record — which is what happens
when a gvkey simply stops being linked.

```
500 randomised CCM-realistic fixtures, gated vs ungated (deferral kept in both)
  duplicate aborts with the gate REMOVED ................ 0
  gvkey-months the gated build loses that the ungated one recovers ... 232
```

And the regression test written to justify the gate **passed with the gate
removed**: mutating `delisting_here` to a constant `True` — literally restoring
the blanket fallback REV-010 is about — left 96/96 green. A test written to
prove a fix works can pass on the version of the code the fix replaced, and
that is how the gate survived a round.

The gate is gone; the deferral stays. What the gate did buy, which REV-010
never claimed, is that a delisting row wins a deferred collision ahead of a
bare link close — so the flush is now **sorted** (delisting first, then the
interval that closed latest, then permno) instead of resolving collisions by
row order in `crsp.csv.gz`. That was its own defect: a dual-class firm with two
permnos delisting in one month produced `-0.415` or `-0.68` for the firm-month
depending on file order, with no diagnostic, because the loser was filed under
a counter whose comment says it means "a successor claimed it by the day test".
A genuine two-way tie is now counted and named.

### 2. The parity heuristic was wrong in the other direction

REV-010 replaced `decode()`'s NUL-density test with a parity test, because
density mis-read a NUL-padded UTF-8 file as UTF-16. Parity is diluted by a
contiguous NUL run — which splits ~50/50 across parities — so a genuine
UTF-16LE PowerShell transcript carrying a 512-byte NUL block fell through to
UTF-8 and every content rule went quiet. The same two artefacts, the same
machine, the opposite direction.

There is no cheap predicate that separates these, and there is a cheap
**measurement**: decode the head three ways and keep whichever yields the most
printable text. A UTF-16 transcript scores far higher as UTF-16 than as UTF-8
(where the NULs survive as control characters); a NUL-padded UTF-8 file scores
higher as UTF-8 than as UTF-16 (where its ASCII pairs into CJK). No threshold,
no direction to be wrong in. All seven cases now decode correctly.

### 3. The size screen dropped twice what it promised, then nothing

`--min-cap-pct` went through two wrong versions in two rounds. REV-009 excluded
unmeasurable cells from the percentile denominator *and* retained them, so it
dropped too few. REV-010 excluded them from the denominator and *dropped* them,
so it dropped too many — `--min-cap-pct 50` over a universe half of which was
unmeasurable removed 75% of it. The value percentile was also degenerate on the
sentinel: at 25% the cut IS the sentinel, `>= cut` keeps every unmeasurable
cell, and the screen removes nothing.

Both are the same mistake — ranking a cell against a subset it is not in. A
**rank** cut over the whole universe, with unmeasurable cells ranked below every
positive capitalisation, drops exactly the fraction the flag names whatever the
ties, and sorting on `(cap, cell)` makes it independent of dict order.

### 4. And the rest

* **No driver ran `edition_revision.py`.** DEF-093's headline runner finding —
  "an artefact no runner regenerates is an artefact that goes stale in silence"
  — reproduced one round later on a file that same round changed. Since
  `run_study.ps1` ends with the gate, the three documented commands left it red
  and the last driver exited 1. It was step 12 of 13 when this was written; REV-012 added two more and it is step 13 of 14.
* **The `[CmdletBinding()]` widening was gated on a substring** of the whole
  file, so a script that merely mentions the attribute in a comment got twelve
  extra flags whitelisted. And the comment justifying it said "all five drivers
  declare it": `run_phase0.ps1` has a bare `param()` and no attribute, and
  `setup_pgpass.ps1` has no `param()` at all.
* **The key-space `sys.exit`** could fire on a short `--from/--to` window,
  where the two arms legitimately need not share a gvkey. It now reports below
  a threshold and is fatal only above it.
* **The counters the DEF-095 split was made to expose were never printed** —
  they reached the JSON and not the run log — and the surviving printout still
  said "months with a return" for a counter REV-010 had changed to count all
  rows.

### 5. The two unverifiable measurements, made verifiable

DEF-091 and DEF-094 both rest on sweeps — "36 of 60 rules deletable", "138
mutations, 67 survived" — that were run ad hoc and reported. A reader could not
re-derive either, which is precisely what those entries are about: *a coverage
claim that is not a measurement*. Two rounds asserted the principle and shipped
the exception.

`tests/mutation_sweep.py` is committed. `--target tests` applies one semantic
mutation at a time to the modules the suite imports and reports what the suite
fails to notice; `--target gate` deletes one `fail()` site at a time from
`check_repo.py` and reports what `--self-test` fails to notice. The committed
mutation list is hand-written — one entry per element a reader would call
load-bearing, which is a judgement, and the file says so. Its first full run
found one survivor:

```
13 of 14 caught; 1 SURVIVED
  survivor: the delisting orphan counter loses its evidence
```

`emitted_months.add(...)` could be deleted from the emit path with the suite
green, because both surviving assertions in the test that reads it happened to
hold with the set empty. A third case was added — a permno that delists in a
month it *does* reach the panel in, which must count in neither bucket — and
the mutation now fails the suite. **14 of 14.**

*And the list contained nothing that touched what REV-011 had just written.
Every element this entry names is older than the round that shipped the
harness, so the round's own five repairs — the deferred flush's ordering, the
ungated month-overlap fallback, the rank-based size cut, the three-way decode
scoring, the `[CmdletBinding()]` gate — went out measured by nothing, and an
audit found four defects in them. Twenty-three mutations covering those,
REV-012's repairs of them, the acquisition layer and the call sites are in the
list now: 37 of 37. A harness that never mutates the newest code measures the
code least likely to be right. REV-012.*

That is the answer to the question this entry is really about. The 138-mutation
number stays as a report, labelled as one; the number a reader can now run is
14, and it started at 13.

### 6. What the document audit found, again

The same shape as REV-010 §4, and it is now the most persistent defect class in
this repository: a correction announced in the log's summary table and applied
in one place only.

* "240 → 243 candidate dates" was applied in README and not in DEF-083 or the
  `break_test.py` docstring, both of which the summary table claims to cover.
* "~1,700 → ~860 source cells" was applied in the code and not in DEF-070.
* OBS-020's own summary row still recommended arbitrage on the grounds that "a
  step is not worse" — the claim DEF-083 withdrew seventeen lines above it, and
  the third survival of that withdrawn table in one entry.
* OBS-015's verdict table still gave the *upstream* size-placebo correlation as
  the verdict for the study's downstream result — the third occurrence of a
  defect DEF-085 fixed in the README and REV-010 fixed in OBS-016.
* The decomposition table gave 255,185 for a sample the prose above it
  and the artefact both put at 255,972 (255,181 and 255,968 after the REV-012
  rebuild).
* DEF-070 reported the permutation placebo's dispersion as 0.038 against 0.020;
  no artefact carries 0.038, and the real pair is 0.023 against 0.021.
* The README banner and the phase-5 row both still said the supplier channel
  "survives nothing", which REV-010's own correction 250 lines earlier
  contradicts — two estimates do survive the fixed effect, and the paragraph
  under the correction reports one of them.
* The README said the polite User-Agent carries a GitHub handle. It has not
  since REV-008, and the paragraph forty-seven lines above says so.
* "Eleven of them" gate failures where the gate reports four, and a
  cross-reference to a list of them that was never written.
* DEF-094's untested-surface line count, on its third value in three rounds,
  each stated in the present tense.

---

**The generalisable shape.** REV-010 said "a fix is a change, and a change needs
the same audit as the code it replaced". That is right and it is not enough,
because this round found the same thing again *in the round that said it*. What
distinguishes the findings that keep recurring is that they are all
**bookkeeping between two places that no rule compares**: a number in the code
and the same number in the log; a claim in the README and its retraction in the
appendix; a measurement and the round it was taken in. Check [6] resolves
citations, check [8] counts inventories, check [10] runs commands — and nothing
checks that a number written twice is written the same way twice, because
nothing can: the two copies are prose.

The instrument that works on prose is a reader with the artefacts open, which
is what the last three rounds used. The instrument that would work without one
is to stop writing the number twice. Where that was possible this round —
`tests/mutation_sweep.py`, the gate's own failure list, the inventory counts
check [8] verifies — it was done. Where it was not, the entries now say which
round the number belongs to, which is the smallest honest version of the same
thing.

---

## REV-012 / DEF-098 — the fourth round, and the harness that measured everything except the round that shipped it

Fourth consecutive round auditing the previous round's changes. REV-011 recorded
the pattern — "the fix to the fix to the fix" — and shipped
`tests/mutation_sweep.py` so that a coverage claim would stop being an
assertion. The audit that opened this round found four defects in REV-011's own
repairs, three of them inside the deferred flush REV-011 is named for, and then
found why: **the committed mutation list contained no mutation of anything
REV-011 had written.** The instrument built to stop the round from shipping
unmeasured code did not measure the round that built it.

Two audits were run against the tree, one over the code and one over the prose,
each told in as many words that *converged* was an acceptable answer. Neither
returned it.

### 1. The deferred flush: three defects in a fifteen-line repair

REV-011 rewrote the flush that decides which of two deferred CRSP rows owns a
gvkey-month. Its comment states the rule in four levels — a delisting row beats
a bare link close; then the interval that closed latest; then permno; and a
genuine tie is *reported* rather than absorbed. The code implemented two of
those levels and made the fourth unreachable.

**(a) The ambiguity branch could never run.** The loop tested `strict_claimed`
first and then added each winning key to it, so by the time a second deferred
row for the same gvkey-month arrived, the key was in the set the first test
reads. `crsp_deferred_month_ambiguous` was zero by construction rather than by
evidence, and a genuine two-permno collision was filed under
`crsp_delist_month_superseded` — a counter whose printed message tells the
reader a successor claimed the month *by the day test*, which is precisely what
had not happened. The `strict_claimed.add` is gone; `seen_deferred` guards
deferred against deferred, and always did.

**(b) The winner was decided by permno number.** The sort key went
`(month, gvkey, not delisting, permno)` — straight from the first level to the
third, under a comment saying permno was the last resort. The close date is now
carried out of the loop (`_match` returns `(end, value)`, and `lookup` /
`lookup_month` are value-only wrappers over it, so the day test cannot drift
between the two) and `_desc` orders it descending inside the ascending key.

**(c) "Ambiguous" was doing two jobs.** A row that loses on a stated criterion
was *decided*, not guessed. Only a row tied on both the delisting flag and the
close date falls through to permno, and that is the case worth printing.
`crsp_deferred_month_outranked` counts the former; the latter keeps the
ambiguity counter and its examples.

Four tests pin all three, and each was verified by re-applying the mutation and
watching the suite go red: dropping the close-date level takes the suite to
111/113, inverting it to 110/113, dropping the delisting level to 112/113, and
re-adding the `strict_claimed.add` to 108/113.

### 2. The counters the flush reports, and the rows it drops

Two more in the same function, neither in the audit's brief:

* **`delist_no_monthly_row` and `delist_month_filtered` were printed before
  they were computed.** The print loop skips a key that is not in `stats` yet,
  and REV-010 left the two lines that create them at the end of the function.
  So the two counters the whole DEF-095/REV-010 argument rests on were the only
  two that never reached the run log — and the block looked like it worked,
  because the other three did. The computation moved above the print; the print
  is now inside `if verbose:` like every other print in the module, which it
  had never been.
* **A deferred row that is dropped was leaving its screen tallies behind.**
  `stale`, `extreme`, `implausible`, `reversal`, `crsp_no_ret` and the delisting
  counters are incremented as the row is built, before anyone knows whether it
  will be written. `with_ret_usd` was already deferred correctly — it is
  incremented at the flush — and these were not, so the US arm over-counted
  every screen by the number of superseded rows. Those counters exist to be
  compared against the global arm's, where nothing is deferred, so the
  difference was between arms rather than between screens. `_uncount` gives them
  back, keyed by the FLAG rather than by the counter name, because
  `crsp_return` returns `"delist"` and the writing loop files it under
  `delist_dlret` — a map keyed the obvious way misses it silently, and the first
  version of `_uncount` written this round was keyed the obvious way.

And a comment had been separated from its code: REV-011 inserted the ambiguity
print between the `# A JOIN THAT MATCHES ALMOST NOTHING IS A BUG` comment and
the DEF-064 guard it describes, so the comment read as an explanation of the
print.

### 3. `foi_up` is significant at two months, in all four specifications, and nothing here had said so

This is the substantive finding of the round and it was not in either audit's
brief. It came out of checking a sentence.

The README said, four times over three rounds, that "upstream is insignificant
**pooled** under every specification tried", and gave the four t-statistics:
1.6, 1.4, 1.4, 1.0. Those are correct — and they are all at a **one-month**
signal lag. `estimate_l1_given_l0.py` runs the decay profile automatically at
lags of one, two and three months and writes it to every `l1_given_l0`
artefact. Pooled, full sample:

| signal lag | country-lag control | country×month FE | FE + dom, fsi | max-stale 0.25 |
|---|---|---|---|---|
| 1 | 0.049 (1.61) | 0.029 (1.37) | 0.024 (1.03) | 0.044 (1.40) |
| **2** | **0.049 (2.11)** | **0.037 (2.05)** | **0.045 (2.23)** | **0.052 (2.16)** |
| 3 | 0.026 (1.21) | 0.037 (2.10) | 0.036 (1.92) | 0.029 (1.33) |

`foi_do`, which carries the study, runs the other way — 3.68, 5.26, 3.24, 3.09
at lag 1 and 1.66, 2.20, 1.03, 1.29 at lag 2. **The two channels have different
timing.** Downstream is a one-month effect; upstream, if it is anything, is a
two-month one.

It is reported and it is not claimed. Four specifications over one panel are not
four independent tests, t ≈ 2.1 is weak, and a coefficient that appears only at
a longer horizon is the shape non-trading and stale prices also produce — though
`--max-stale 0.25`, the variant that exists for that worry, carries the
*largest lag-2 coefficient* of the four, which is the wrong direction for that
explanation. (Its t is not the largest — that is the dom/fsi variant at 2.23 —
and the table above prints both, so the claim is made on the coefficient and
said to be made on the coefficient.) What is not
defensible is the sentence as it stood: the table is in the artefact the
sentence cites, it has been there since the first committed run, and DEF-070
already quotes that table — for the *downstream* channel only. Nobody read the
row underneath.

Corrected in README (the headline asymmetry section, the sample-dependence
paragraph and the phase table), in DEF-070's decay paragraph — whose triple,
"0.092 (t 2.9), 0.052 (t 2.1), 0.024 (t 1.1)", is a pre-DEF-086 run matching no
committed artefact for either channel — and in OBS-016's "what survives" list.

### 4. Guards that check one half of what they guard

`run_study.ps1`'s edition-revision step refuses to run `edition_revision.py` unless its inputs
are on disk. `edition_revision.py` loads a parsed cache for the **fine** edition
and the **coarse** one at every year in its window, and `load()` has no zip
fallback — it prints a `--prepare` command and exits 1. The guard checked the
2025 half only, under a comment saying step 2 populates that cache "on its way
past". Step 2 is `build_network_signal.py`, which *reads* the cache and falls
back to the zips when it is cold; the only `np.save` of an ICIO matrix in this
repository is in `total_requirements.py`, and nothing here runs it for the 2023
edition at all. So the guard was green in exactly the state it exists to catch,
and the driver aborted on its second-to-last step just as it had before the
guard was written. Both editions' caches are checked now, and the skip prints
the two `--prepare` loops that clear it.

The same guard was short in a second way, found while writing this up. The
result's provenance root is the edition **zip**, not the cache — `find_member`
exits rather than record a derived intermediate whose own provenance is
nothing — and this file's preflight accepts 28 cached years with no 2025 zips
at all, which is legal for steps 1–11 and an abort here. Both editions' zips
are checked now too.

### 5. Two ways a file could still hide from check [1]

`decode` is the function that closed the UTF-16 hole. REV-011 replaced two
wrong heuristics in it with a measurement — decode three ways, keep whichever
yields the most printable text. The measurement was taken over `raw[:4096]`.

* **A NUL run longer than the window defeats it.** Nothing printable survives
  any decoding of 4,096 NULs, so all three candidates score 0.0, the tie falls
  to the encoding tried first, and a UTF-16 transcript behind a 4 KiB
  unclean-shutdown block decodes as UTF-8 and goes quiet — the same failure the
  scoring replaced two heuristics to prevent, moved out of the predicate and
  into the sample. Scored over the whole buffer now; the bytes are already in
  memory.
* **The BOM table decoded strictly.** A UTF-8 BOM followed by one invalid byte
  raised `UnicodeDecodeError`, `read_text` caught it, and the caller's
  `if text is None: continue` removed the file from every content scan in the
  gate with nothing printed. One stray byte, and a file is invisible to the
  check whose subject is files that dodge every rule. Every path in `decode`
  now uses `errors="replace"`; `read_text` distinguishes "not text" from "could
  not be read" and reports the second.

**And the case named after the hole was testing the four lines above it.**
`plant_utf16_secret` wrote `.encode("utf-16")`, which emits a byte-order mark,
so it was caught by the BOM table and never reached the scoring at all. It is
BOM-less now, which is what a file copied through a BOM-stripping tool actually
looks like, and two cases were added for the two defects above. 74 → 76, all
caught — and 78 after the two the gate sweep in §8 turned up, 79 after §12's. Both new plants were verified against the pre-fix code: the NUL-run
transcript decoded with the credential still split by NULs, so no pattern could
match it, and the BOM file raised before any pattern ran.

### 6. The harness that measured everything except the round that shipped it

`tests/mutation_sweep.py` was committed in REV-011 to make two coverage claims
re-derivable. Its list is hand-written, one entry per element a reader would
call load-bearing — and every entry was older than REV-011. The deferred
flush's ordering, the ungated fallback, the rank-based size cut, the three-way
decode scoring, the `[CmdletBinding()]` gate: five repairs, mutated by nothing.
An independent audit wrote mutations for them and **every one survived both the
suite and the self-test.**

Nine mutations were added covering REV-011's changes and REV-012's repairs of
them, and seven more in a second group — four against the acquisition layer
once it could be imported at all, one against the segment exhibit's
acquisition gate, two against §5's decode. Each needed a test written before
it would be caught:

```
mutation sweep: 37 mutation(s), suite = tests/test_icio_structure.py
37 of 37 caught; 0 SURVIVED; 0 not measured
```

`--target gate` also printed nothing until its last site finished — sixty-odd
`--self-test` runs, during which a sweep that had hung and a sweep that was
working looked identical. It reports each site as it goes. Its exit code stays
0 whatever it finds, which is now stated rather than left to be discovered: a
deletable rule is a measurement, several are unreachable by construction, and a
documented command that is permanently red teaches a reader to ignore it.

### 7. What the document audit found

The direction has changed. README↔APPENDIX numeric duplication, which recurred
for four rounds, is clean — the prose audit found no conflicting duplicate. What
replaced it is **log↔code and log↔log**: a correction announced in the newest
entries and applied to the log only.

* REV-011 §6 reported that "240 → 243 candidate dates" had not been applied to
  the `break_test.py` docstring. It then corrected DEF-083 and not the
  docstring, which still said 240 in two places.
* REV-011 corrected the "only significant upstream number" replacement text in
  the README — six estimates, two under the fixed effect — and left DEF-093,
  the entry that carries the claim, saying five and "every one under a control
  weaker than the fixed effect".
* DEF-094's correction of its own test arithmetic replaced a wrong count with a
  wrong sum: 82 + 9 + 2 + 3 + 1 = 97, asserted to be "what `grep -c` returns"
  when the file held 96. The history cannot be reconstructed from the entries,
  so the entry no longer asserts a count: `EXPECTED_TESTS`, the file's own
  three-way count check and check [8] are what say it is 113.
* "Every one of the eleven was verified" survived the correction that withdrew
  the eleven, nine lines below it.
* `check_repo.py` said "all five drivers declare `[CmdletBinding()]`" three
  lines above a comment naming `run_phase0.ps1` as the counter-example, in the
  same round. Five of the seven `.ps1` files declare it; the attribute is read
  per file, which is why the gate was right and the comment was not.
* DEF-070 gave the flat placebo's dispersion as "0.002 against the real
  signal's 0.020" — the *upstream* placebo against the *downstream* signal,
  read as one channel's ratio. Both channels' pairs are in the artefact, and
  the quoted ratio was the most flattering of the four.
* "95 documented commands today" had been in the present tense for four rounds,
  in an entry about controls that drift. The number is not written down here at
  all any more: check [10] prints it on every run, and it went 197 → 199 inside
  REV-012 when §12 added a command to `run_pit.ps1`, which is the argument.
* The README's release runbook said `text=auto` "breaks 11 of the 50 hashes …
  on every clone". The manifest has 53 rows and the 11 was a measurement taken
  on one clone at one moment, so the sentence is dated now rather than stated
  in the present tense. *The first draft of this bullet also said "the tree is
  now uniformly LF", which is false and would have been an argument for
  relaxing the rule: thirteen committed text files carry CRLF, and four —
  `icio_countries.csv`, `naics_to_icio.csv`, `sic_to_icio.csv`,
  `region_crosswalk.csv` — are manifest rows, four of the eleven DEF-087
  measured. The seven `.ps1` drivers are LF now, which is where the belief came
  from; the reference tables are not, and `* -text` is the whole of what stands
  between them and a red gate on every clone.*
* The README said "every other result in `results/` was re-run against the
  current code and is current". Thirteen results carry no `_provenance` block
  at all — they are rostered in `LEGACY_RESULTS` and check [9] reports them as
  `13 result(s) predate the provenance block`. Nothing in this repository can
  say what code produced them, and the sentence claimed the opposite about
  exactly the files the gate says it cannot check.
* The README said the mutation harness makes "both numbers in this section
  re-derivable". It does not: `--target tests` runs 37 hand-written mutations
  and `--target gate` runs 68 rule deletions; the 138-mutation sweep and its 67
  survivors were ad hoc and no committed command reproduces them. The claim was
  made in the section whose subject is claims like it.

### 8. The audit of this round, run against this round, found four more

Everything above was written and then handed to two fresh audits with the same
instruction the last three rounds used — *converged is a legitimate answer, do
not manufacture findings.* Neither returned it, and the first finding is the
one that matters.

**The close date REV-012 added was the wrong interval's, in the case REV-012
did not think about.** A CRSP row is deferred by EITHER of the two intervals it
needs — the CCM link or the `stocknames` share-code span. §1(b) captured the
LINK's close unconditionally, so a row deferred by its share code alone carried
a link that was still open: `9999-12-31`, the default `load_intervals` writes
for an empty `linkenddt`. Every share-code-deferred row therefore outranked
every link-deferred row automatically, and two of them tied at `9999-12-31` and
printed as an ambiguity *"whose links closed mid-month on the SAME date"* where
neither link had closed at all. Reproduced end to end: permno A covered to
03-25 and permno B to 03-05, and B won the month.

The rank is now the EARLIER of the two closes — both intervals must hold, so
the permno stops being an observation at whichever ends first — and this is why
the round's own tests could not see it: **every CRSP fixture in the suite sets
`linkenddt` equal to `nameenddt`**, so link close and share-code close were
never distinguishable by any test in the file. Two fixtures that separate them,
and a mutation, are in now.

Three smaller ones, all created by REV-012's own edits:

* **The mutation list had a stale anchor and the summary rounded itself down.**
  §1(b)'s refactor renamed the call the entry `"sc = lookup_month(names, …)"`
  mutates, so the harness printed `SKIP` and left that mutation out of BOTH
  totals — `22 of 22 caught` over a list that had quietly become 21. A skip is
  a loss of coverage: it is counted, named and non-zero now, and the very first
  run of the counted version found the stale anchor. A coverage harness that
  silently shrinks is worse than none, and it is the failure this file's whole
  DEF-088–DEF-094 arc is about, committed inside the fix for it.
* **Check [1] printed its all-clear over a file it had just failed to read.**
  §5 made `read_text` report an unreadable file, and the credential scan's
  `hits` counter — which gates *"no credential content in any committable
  file"* — was not incremented, so the check went red and printed green in the
  same run.
* **Two counts went stale in the round that changed them:** the sweep's own
  progress comment said "sixty-seven self-test runs" when its own enumeration
  found 68, and the block comment introducing the new mutations claimed to head
  every entry below it when it heads eight. *(§10 found the same block comment
  wrong a second time and gives the eight; this bullet said nine until
  REV-012's third document audit read the two against each other. The sweep's
  enumeration is 69 now — §12 added a `fail()` site — which is the third time
  this particular count has gone stale inside a round.)*

**And REV-011's own fuzz was never re-runnable either.** REV-011 justified
removing the `delisting_here` gate with "a 500-case fuzz over CCM-realistic
link successions produced ZERO duplicate aborts" and "232 gvkey-months the
gated build drops". Neither number can be re-derived from this repository -
the same defect as the 138-mutation sweep, in the same round that fixed the
138-mutation sweep. `tests/fuzz_crsp_flush.py` is committed: seeded, two
seconds for 500 cases, and it asserts the flush's rule as five invariants
rather than counting aborts.

```
python tests/fuzz_crsp_flush.py
  fuzz_crsp_flush: 500 case(s), seed 20261012
    361 with a strict day-test match, 139 decided by the flush
    218 row(s) outranked, 21 genuine tie(s) reported
    all invariants hold
```

It writes its thousand fixture trees to a real temp directory rather than to
`data/derived/cache/_test`, where the named suite leaves its handful. That was
not the first version: on the machine this repository lives on, `data/` is a
OneDrive mount, and a thousand trees there took the fuzz from two seconds to
over a minute and could not be cleaned up afterwards, because that mount
refuses `unlink` in some sessions and `shutil.rmtree(..., ignore_errors=True)`
says nothing when it fails. Two seconds in the container and a minute plus 30 MB
of residue on the machine it is for is the same defect as the test above it,
found the same way — by running it in the other environment.

The invariant that matters is the third: the four deferred-row counters are
checked **individually** against a classification recomputed from the fixture,
not as a sum. The first version checked the sum, and the sum cannot tell
`superseded` from `ambiguous` — so REV-011's defect, which files a genuine
two-permno collision under a counter meaning "a successor claimed it by the day
test", survived it. Six mutations of the flush were then applied to a copy of
the tree: **all six caught**, including that one.

**And one of REV-012's own new tests passed exactly once — then the fix for
that passed exactly once too.**
`test_a_filed_extract_is_not_replaced_without_being_asked` asserts an ABSENCE -
that `refuse_overwrite` lets a write through when nothing is filed - and then
creates the file it just asserted absent, in a fixture directory the suite does
not clear. It passed on the run that wrote it and failed on every run after,
which is one fewer run than "it passed" usually means. The first repair swept
the directory with `shutil.rmtree`, the suite went green three times, and it
was then run on the machine this repository actually lives on: `rmtree` is a
silent no-op on a mount that refuses `unlink`, so the repair reproduced the
defect one environment along - a control validated only in the situation it was
authored in, which is REV-005's and DEF-085's shape and DEF-087's exactly. The
absence is now asserted on a path the test never writes and the file it does
write is overwritten every run, so nothing depends on being able to delete.
Green three times in both environments. Every other fixture in the suite is
overwritten rather than asserted absent, so this is the only one of its kind.

`--target gate` also got `--jobs`. One full self-test per site, sixty-eight
sites at the time, minutes each: a measurement this file calls *"the number to ask this
repository for"* was one nobody would wait for, and an unrun measurement is a
reported one. The results are collected and sorted before they are summarised,
so the answer does not depend on the scheduling.

**And then it was run, for the first time since DEF-091.**

```
58 of 68 caught; 10 DELETABLE with the self-test still passing
```

*(That was the first of three runs in this round. The second, after §12 and
§13 added rules, read `61 of 71 caught; 10 DELETABLE` — and two of those
seventy-one sites were the characters `fail(` inside COMMENTS this round had
written, which the enumeration matched with a regex over the raw source.
Deleting half a comment fails nothing, so both were reported deletable, and
the instrument that measures how much of the gate is untested was counting
the gate's own documentation and reporting the gate as weaker than it is.
`sweep_gate` walks `tokenize` output now. The third and final run, over the
finished round, is **61 of 69 caught, 8 DELETABLE**, and the eight are
exactly the seven environment paths and one summary line listed below —
nothing in the gate is untested for any other reason. REV-012 §14.)*

Eight of the ten are the class DEF-091 named and this file has been asserting
ever since, in six kinds: git installed but unrunnable (two sites — the
tracked-file scan and the history scan), a file the file system refuses to
read (two sites — check [1] and check [9]), an empty hashing glob, a test that
exceeds the timeout, pyflakes not importable, plus one summary line whose
per-file counterpart is tested. *(The six kinds cover eight sites; an earlier
version of this sentence read as an enumeration of eight and listed six, which
the roster in `check_repo.py` splits correctly. REV-012.)* **Two
were not**, and neither had been noticed in four rounds of reasoning about the
list:

* **check [7]'s pyflakes finding itself.** The case beside it plants a file
  that does not PARSE — which is the `compile()` rule REV-011 added, not the
  undefined-name rule the check exists for. A file that parses cleanly and
  uses a name that does not exist had no case at all, so the rule that finds
  undefined names could be deleted with the suite green.
* **check [4]'s `--update` refusal**, which stops a renamed test suite from
  being written OUT of the manifest. It fires only under `--update`, and every
  case called its check the way the gate does. The plant existed already; the
  entry point did not.

Both have cases now — 76 → 78, and 79 once §12 added the `INVENTORY_MIN`
floor — and each of the two was then re-muted on its
own against the new cases and is caught, so the number to quote is **eight of
68** and it is measured rather than inferred. A sweep found in one run what
four rounds of writing the list down by hand did not.


### 9. Two more audits, pointed away from the round, and what they found

§8's audits looked at what REV-012 had just written. Two more were pointed at
what nobody had looked at recently: the analysis modules the study's numbers
come out of, and the acquisition layer that puts data on disk. The first
**cleared the study layer** — `estimate_l1_given_l0.py` reproduced
`l1_given_l0.json` bit for bit, `dilution_test.py` reproduced its 1996–2004
core fit including the `zlib.crc32` seeding REV-011 changed, the signal-to-
return alignment was measured at the panel (corr 0.9998 at the stated lag, 0.21
one month either side), the Newey-West, sup-Wald and stationary-bootstrap
formulas check out term by term, and `break_test.json`'s 347-month series mean
equals the decomposition's fixed-effect `foi_do` equals the variant's, to the
last digit. That is the part of this repository the whole thing is for, and it
is sound.

Everything below is in the layers around it.

**The provenance block DEF-093 added named files the module does not open.**
This is the worst finding of the round. `build_network_signal.py` declares the
ICIO inputs of the 79 MB signal panel, and DEF-093's own comment states the
threat exactly: *"swapping the 2025 edition zips for the 2023 ones changes
every `ret_foi` and `w_foi` in the output and the committed provenance block
would still have verified."* The declaration it added listed
`data/derived/cache/icio_<edition>_<y>_*.npy` whenever those files existed, and
fell back to the zips only when they did not — but `weight_matrices` calls
`load_intermediate`, which opens the edition archive on every call and has no
cache path in it at all. So on any tree where the cache was warm, the block
named files the module never reads and omitted every file it does: the threat
DEF-093 described, live, under the fix for it. It also listed only *cached*
years, so a five-year cache under a 1996–2024 panel declared five reference
years out of twenty-eight. The declaration is now the archives, for the years
the run actually opened, tracked in the loop that opens them.

Two things believed the same false thing. `build_network_signal` admitted a
reference year that was in the cache and not in `data/raw/icio` — and then
crashed in `find_member`; it requires the archive now, which is what it reads.
And `run_study.ps1`'s preflight, whose DEF-093 comment reads "the cache years
are what step 2 reads", accepted 28 cached years with no zips at all: a state
that passed the gate and aborted inside step 2. `edition_revision.py` has taken
the correct position on this same question since REV-008 — *"a result whose
provenance names a derived intermediate records nothing"* — three files away.

**The acquisition layer, eight findings, all of the same family: a failure that
does not reach the exit code or the manifest.**

* `download.fetch` refused an unverifiable download — no Content-Length and no
  strong structural check — *unless* the body was content-encoded, in which
  case it skipped the refusal entirely. DEF-041 added `encoded` to exempt the
  body from the byte COMPARISON and it landed on the rule as well, so a
  chunked, gzipped `.txt` or `.csv` — an ordinary Apache configuration, and
  `_verify_shape` has no structural check for either extension — was filed with
  nothing vouching for it at any level, then hashed and `[skip]`ped forever
  because its hash matches its own record of itself. That is DEF-038's finding,
  reintroduced by DEF-041's exemption.
* `probe_wrds.py` printed "BLOCKED — required tables unreachable", wrote it into
  both artefacts, and **returned 0**. `config.WRDS_REQUIRED` is documented as
  the list "the probe fails loudly if any of these is unreachable", and the only
  thing that reads this probe is `run_phase0.ps1` step [3], whose only test is
  the exit code. A subscription missing the tables the study is built on printed
  "=== done ===".
* `ingest_icio_manual.py` — the manual route an operator is sent to when
  Cloudflare blocks the automated one, and which `fetch_icio.py` calls "an
  identical provenance record to the automated path" — printed truncated
  downloads, corrupt archives, ambiguous names and refused collisions under
  "Not ingested:" and returned 0. `fetch_icio.py` exits 1 on failure. The 2018
  edition has no `expected_bytes`, so its zips are filed on name and structure
  alone, which made the exit code the only signal for that edition.
* `fetch_pit_classification.build_filter` `fail()`s when a filter column's
  values do not intersect the acceptable ones, and silently *dropped the
  clause* when the column could not be read at all. Two ways of not knowing,
  one refused and one not. The module's own comment says what dropping
  `consol = 'C'` costs: "two to three duplicate rows per firm-year, silently,
  and every downstream count would have been inflated by a factor nobody
  chose."
* The same module wrote `manifest_raw_wrds.csv` **before** it inspected
  `problems`, so a run that lost one arm filed, sidecarred and manifested a
  partial extract and then exited 1. The exit code said so; the manifest — the
  only thing a reader of this repository can check, because `data/` is
  git-ignored — said the extract was complete. DEF-093 fixed what the sidecar
  contains and left the ordering, and said so in a comment forty lines above
  it.
* `fetch_returns.py` filed a zero-row year. `_skip_if_filed` then returns `0`,
  which is not `None`, so the year was skipped on every later run: a valid hash
  row in `manifest_raw_wrds_returns.csv` for a file with no data in it, and a
  year silently missing from a panel that reports its own coverage. Every
  sibling in the repository already refuses an empty result.
* `fetch_segments.py` and `fetch_universe.py` overwrote a filed extract with no
  `--force` and rewrote the manifest to match in the same breath, so a
  replacement left no trace: same name, new bytes, new hash, new row. DEF-006's
  immutability rule was in `download.fetch` and in `fetch_returns`, and not in
  the two scripts that pull the segment and universe extracts. Both take
  `--force` now and refuse without it.
* `fetch_returns.py --survey --arm crsp` surveyed **nothing** and printed
  "survey only - nothing extracted", which reads as success: `crsp` is a valid
  `--arm` and is not in `ARMS`, so it was filtered out of the survey list and
  then failed the `if not args.arm` that would have run `survey_crsp`.

**Two gates that ran at acquisition and nowhere else.** `fetch_segments.py`
refuses to FILE a segment extract whose history starts after 1990 or which
carries fewer than 20,000 firms — DEF-013, whose defect was an extract that
"worked", matched the probe's row count, and covered 8 of 50 years. Nothing
applied that test to the file on disk, so `build_exhibit.py`, which OVERWRITES
a committed exhibit and a committed JSON, would run on any `segments.csv.gz` at
all: against a 920-row synthetic extract it wrote both artefacts and reported
"country-like 8.3%, Cayman passes Japan 2004" with no warning. The same gate now
runs where the file is read. In the same module, `label_landscape.py` raised
`IndexError` before writing anything on any extract with fewer than 500
distinct labels, and `KeyError` on an era with no rows — its sibling loop has
the guard, this one did not.

**Two counters that were not counting the population they were divided by.**

* `build_pit_panel.py`'s `basis` table mixes two populations: `no_pit_code`
  counts a gvkey-year that produced NO ROW, every other key counts a row that
  was written, and all of them were divided by `len(rows)`. The table summed to
  **151.0%**, and this module's headline coverage statistic — how much of the
  panel has no knowable point-in-time classification — was reported as
  **51.0% when the share of the gvkey-year grid is 33.8%**, a 1.51× over-
  statement. `build_cell_panel.py` computes the same kind of statistic
  correctly one module downstream.
* `build_cell_panel.py` resolved a firm-year's country with
  `static.get(g, ("", "", ""))` and counted nothing when the gvkey was absent.
  `map_country` returns a non-empty string on every branch, so an empty country
  means one thing: this gvkey is not in `firm_cells.csv.gz`. The two
  populations are not guaranteed to nest — `apply_cell_map` restricts to common
  equity, `fetch_pit_classification` does not — and such a firm-year loses its
  cell AND its country, enters the industry portfolio and neither the country
  nor any cell portfolio, and is indistinguishable in `cell_panel.json` from a
  legitimate ROW exclusion. Counted now, by year.

**`.gitignore` agreed with `VENDOR_EXT` only on Windows.** The file states it
was "Verified with `git check-ignore` against every member of VENDOR_EXT under
`core.ignorecase=true`, the Windows default" — and that is the only collation
it was verified under. On a case-sensitive checkout, which is what a Linux
clone gets, `*.Rdata` matched neither `.rdata` (how `VENDOR_EXT` spells it) nor
`.RData` (R's own default filename), and `EXTRACT.XLSX`, `extract.CSV.GZ` and
`x.Parquet` all staged cleanly. Two lists that agree only under one
filesystem's collation do not agree. Every extension rule is a character class
now, and all 45 members were re-verified in four case variants across five
directories under **both** settings: 665 of 665 ignored either way, and exactly
one file in the working tree — `wrds_user.txt` — ignored, which is the correct
answer.

**Three drivers whose exit codes disagreed with their own output.**
`run_phase0.ps1` `throw`s on a failed pip install and on a failed WRDS probe,
and step [4] — the credential guard, whose comment calls its finding "the one
finding in this script that must never be missed" — is *below* them, so the two
fatal paths were exactly the two that prevented the guard from running. That
guard was also weaker than the check it stands in for: four credential names
where `check_repo.CREDENTIAL_NAMES` has eight, and an unanchored substring
search over `.gitignore` that a comment mentioning the filename satisfies.
`run_returns.ps1` and `run_pit.ps1` end with `python src\check_repo.py`, whose
red is deliberately informational there — and, being the last native command,
carried straight out as the script's own exit status, so both printed "at this
point that is expected" and reported failure.

One more, from the same sweep: `apply_cell_map.py` wrote `firm_cells.csv.gz`
through `pandas.to_csv(..., compression="gzip")`, which stamps the current time
into the gzip header — the only derived `.csv.gz` in the repository still
written that way, three rounds after DEF-093 removed exactly that
non-reproducibility everywhere else.
Four more from the same sweep, none of them severe and all of them the same
shape as the rest:

* `src/segments/exhibit_template.html` decides the content of a COMMITTED
  artefact — `build_exhibit.py` fills it in and overwrites
  `exhibit_segment_geography.html` — and was the one load-bearing input in the
  segments layer outside check [4]. It is in `HASHED_DATA` now; with
  `tests/fuzz_crsp_flush.py` the manifest is 53 rows.
* `apply_cell_map.py` printed "firms (common equity, one row each)" over a
  `groupby(...).first()`, which is a per-column coalesce: the row is the
  primary security with any empty field filled from a sibling. That is the
  behaviour this map wants — `excntry` is better taken from a sibling than
  left blank — and it is not what the line said.
* `build_network_signal.py`'s share cross-check is fatal when NOTHING is
  comparable, because "largest disagreement 0.00%" over an empty set reads as
  perfect agreement. "compared 3 of 56; largest disagreement 0.00%" reads the
  same way, and the fifty-three uncompared are exactly the ones no evidence
  covers. Named and counted now, not fatal.
* The README's release runbook greps the tree for the WRDS username and says
  the tree is clean. The documented `-WrdsUser <name>` form puts that username
  into PSReadLine's plaintext history file, which is outside the repository and
  outside the gate. Nothing here can reach it, so the runbook now says so
  instead of implying otherwise.


### 10. A third audit, on the second wave, found six

§9's fixes were themselves handed to a fresh audit with the same instruction.
Its verdict is the round's own thesis stated once more, and this time about the
round's own repairs: **a guard extracted and correctly written, then wired into
all but one of the sites it names, with the new docstring asserting the narrower
scope as complete.** Three of the six are that, exactly.

* **`refuse_overwrite` reached two of the five WRDS extracts.** `data/raw/wrds/`
  holds five files. §9 wired the guard into `fetch_segments.py` and
  `fetch_universe.py` and wrote a docstring calling those "the two remaining
  WRDS extracts". The other three — `pit_history.csv.gz`, `pit_gics.csv.gz`,
  `pit_crsp_names.csv.gz` — are written by `fetch_pit_classification.py`, which
  had no `--force`, no hash check and a `write_manifest("wrds")` twelve lines
  later that rewrites their rows in the same breath. `run_pit.ps1` runs that
  module on every invocation, and `run_crsp` reads `pit_crsp_names.csv.gz` for
  the share-code filter, so a silent replacement changes the US arm of the
  return panel with nothing recording it. All three are guarded now and the
  module takes `--force`.
* **The DEF-013 read-time gate reached two of the three modules that read the
  segment extract, and missed the one that runs first.**
  `validate_cell_map.py` reads `segments.csv.gz` and overwrites the committed
  `results/cell_map_validation.json`, and `run_pit.ps1` runs it first inside
  step [6/8], before `label_landscape.py` on the next line. Measured on a 540-row, 60-firm,
  2018-only extract: it published `assigned_is_largest: 1.0` over n = 60,
  replaced a 3,885-byte artefact with 1,251 bytes, and exited 0. The two
  modules that run after it refused, so the runner did stop — pointing at the
  wrong module, after the artefact was already gone.
* **`fetch_pit_classification.py` told the operator to re-run and expect a
  skip.** §9's message said "the files already filed will be skipped on their
  recorded hashes". That module has no skip path and never hashes an output
  before writing it, so the advice was to re-pull two Compustat fundamentals
  tables in full. It is true now, because the first bullet made it true.

And three about the round's own instruments:

* **Every guard §9 added was tested at the helper and nowhere at the call
  site.** The audit deleted all five call sites at once — `refuse_partial`,
  both `refuse_overwrite`s, `_refuse_empty`, the `<<IMPOSSIBLE>>` branch — and
  the suite reported **112/112**. Seven tests and seven mutations had been
  written, every one of them against a function body. `WIRED_GUARDS` in the
  suite and seven call-site entries in the sweep now measure the wiring; the
  test says in its own docstring that matching a call as a string catches a
  deletion and a rename and not a call made under a condition that is never
  true, because the call paths need a live WRDS session this repository cannot
  have in a test.
* **The test that proves five modules are importable checked two.** It
  iterated over the modules this suite already imports and source-scanned
  exactly one — and re-inserting the removed `import wrds` guard into
  `fetch_segments.py` left the suite at 112/112. The scan was spent on the one
  module where the regression is loud: a module-body `sys.exit` there kills the
  runner, so the assertion was never what detected it. All five are scanned now.
* **The mutation list's own block comment was wrong about the mutation list.**
  "THE NEXT NINE ENTRIES, AND ONLY THOSE, ARE REV-012's" sat over eight, and
  "the entries AFTER this block predate REV-011" over fifteen that do not — in
  the file whose subject is measuring what is new, in a comment repaired once
  already this round for the same reason.

One more, found by the round's own new counter rather than by an audit: the
call-site mutation for `_refuse_empty` used the anchor
`"_refuse_empty(df, out, q)"`, which is a substring of the function's own `def`
line, so the mutation matched twice and the sweep printed **SKIP**. The
skip-is-a-failure accounting §8 added is what surfaced it — and the same
ambiguous string was the needle in the new wiring test, where it would have
passed with the call deleted. Both are anchored on the indented call now.

### 11. The rebuild, and what re-reading a document against new numbers costs

Everything downstream of the return panel was regenerated from raw WRDS and
OECD data after §1–§10 landed — the first such re-run since DEF-095 found
that the delisting month was being dropped before the delisting return could
be applied. That is `return_panel`, `portfolio_month`, `network_signal`,
`l1_given_l0`, `same_sample_decomposition`, `dilution_test`, `break_test`,
`cost_model`, `icio_revision_bound` and all four files under
`results/variants/`. It is **not** every artefact in `results/`: the ICIO
structural files, the industry and SIC maps, the WRDS probe, the seven
roster-exempt phase-2 artefacts and the raw manifests are not functions of
the return panel and this pass did not touch them. §12 is what happened when
six of those were read anyway. This section records what moved, because
three documents quote these numbers and a log that does not say which vintage
it is quoting is the defect this repository has spent four rounds on.

**The panel.** `crsp_delist_month_recovered` counts **11,538** months the
day-exact `lookup` had been discarding, and `crsp_delist_month_superseded`
another **137** that a strict same-month match outranked.

| counter | before | after |
|---|---|---|
| `rows_crsp` | 1,856,589 | **1,868,127** |
| `delist_dlret` | 1,650 | **12,874** |
| `crsp_no_shrcd` | 7,758 | **12** |
| `crsp_no_gvkey` | 489,927 | 482,698 |
| `crsp_not_common` | 658,069 | 661,369 |
| `adj_artefact` | 15 | **112** |
| `rows_glb` | 10,216,421 | 10,216,410 |
| `skip_crsp_covers` | 1,556 | 1,567 |

**Two identities hold exactly, and they are the check that the rebuild did what
it claims.** `rows_crsp` rose by 11,538 — precisely
`crsp_delist_month_recovered`, so every added row is a recovered delisting month
and none is anything else. And `rows_glb` fell by exactly 11 while
`skip_crsp_covers` rose by exactly 11: `crsp_months` is the set of months the US
arm *emitted*, so a US month that stops being dropped is a global month that
starts being suppressed. Neither identity was designed in. They are what the
counters have to satisfy if the fix is the fix it says it is, and they were
checked before anything downstream was read.

`adj_artefact` going 15 → 112 looks like a regression of OBS-014 and is not one:
DEF-086 made that screen two-sided, seventeen entries after OBS-014 measured
it. The dated note now sits in OBS-014 itself.

**The result.** Nothing reversed. Pooled `foi_do` under the country×month fixed
effect went 0.0620 (t 5.15) to **0.0636 (t 5.26)**; by period 0.1091 (4.98) /
0.0663 (3.09) / 0.0202 (1.26), so it is still significant in two periods of
three and still dead after 2014. The largest upstream estimate went 0.1895
(2.70) to **0.1902 (2.72)**, six 1996–2004 estimates still clear t = 2, and two
of them still do so under the fixed effect. The §3 finding survives intact:
`foi_up` at a two-month lag is **2.11 / 2.05 / 2.23 / 2.16** across the four
specifications, significant in all four. Break-even costs are 27 / 13 / 3 bp
and 23 / 14 / 5 bp by period. The break test moved most — core-cells p 0.074 →
**0.056**, which pulls the two samples *closer together* — and its shape verdicts
did not move at all.

**What this section is actually about.** Updating three documents against a set
of regenerated artefacts is a mechanical job with two non-mechanical failure
modes. **A sentence written around a number keeps its claim when the number is
swapped underneath it** — and **a sentence that points at another file's
*current* state is a claim with an expiry date.**

The clearest case of the first is in OBS-016. It read *"the customer channel
does not survive its own siblings: t falls to 1.93"*. The rebuilt value is
1.99988. Swap the figure and the sentence reads as still-true prose — "does
not survive: t falls to 2.00" — around a number that no longer says it, and
nothing in a diff, a gate, or a re-read of the changed line would catch it.
Four more of the same kind: OBS-016's late-period cell moved from 1.84 to 1.97
under a sentence saying "still not significant" (this file reports against
t = 2, so it is still short of the line, but 1.97 clears 1.96 and the sentence
had to say which convention it meant); OBS-014's `adj_artefact` claim;
DEF-095's *"worth re-reading after the rebuild"*, which the rebuild resolved;
and OBS-021's strikethroughs, where two struck values came back to within a
rounding step of the current ones and the strikethrough started arguing that
the correction had been undone.

The second mode is the one this round had not named before, and it is the more
insidious of the two because the sentence is *about* being current. DEF-093's
summary table has an `is` column, and five of its rows stopped being what *is*.
DEF-086's correction box says of its `current` column that "it is what
README.md now carries" — true when written, false the moment the panel moved,
and there is nothing wrong with the number it points at. OBS-020's REV-010
note cites "`results/break_test.json`'s 0.0740 and 0.2829", and OBS-020's own
status table still reported dilution refuted "at the 80th percentile" when the
artefact said 77th. Four sentences, none of which contains an error, all of
which became false without being touched. The repair is not to update them but to **date** them: a claim about
another file's state is only ever true as of a round, and saying which round
costs four words.

**And the part that is worth more than the list: the sweep that fixed this
class introduced three more instances of it.** A document audit run over the
finished sweep found (a) OBS-021's new vintage note claiming the break-evens
were "stable to the basis point", refuted by the list of vintages printed in
the same note; (b) DEF-095's new note describing the defect as worth "eight
thousand rows and two basis points", where the artefact says 11,538 rows and
16 basis points — "eight" carried over from the *factor* of eight in the
sentence above it, which is correct, and became a row count; and (c) OBS-020's
significance sentence, which a note added in this same sweep explicitly
flagged by reference and then left unedited, so the note and the sentence it
annotates disagreed by ten lines. Two of the three are the exact failure this
section exists to describe, committed while describing it.

**And a second document audit, run over the repairs to those three, found
eleven more — including the repair to (a).** The replacement for "stable to
the basis point" claimed the break-evens "move by at most a basis point", and
the list above it holds a cell that moves two. The same sentence had then been
written wrong twice by two different readers, both times as a summary sitting
below the list that refutes it.

The other ten: a p-value pair described as "short of 0.05" when both are above
it; "three entries after" for a gap of seventeen; "530 lines further down"
for nearly six hundred; a `results/` re-run described as covering every
artefact when it covered rather less than half of `results/`; "a previous
round" for two drifts this round caused itself; a `mtime=0` transition
described as complete when one file of six still carried a timestamp; a
sup-Wald p-value called the largest move "in the repository" when several
panel counters moved further; "eight of the ten" over a list of six kinds
covering eight sites; a mutation group called "the acquisition layer" holding
three modules that are not in it; and three cross-references pointing above
what is below them or below what is above.

**And a third audit, over those repairs, found sixteen more** — including two
in the repair to the repair to (a): the survivorship note rewritten as "peaks
in 2012", true of the four columns README quotes and false of the eight the
log's table prints, and "1996 is the smallest of the four" when 2024's 2.1× is
smaller. It also found that the five source files edited by the second round
had left the gate **red** — `dilution_test.json` reported as written by a
different version of `dilution_test.py`, correctly, because a comment in it
had been corrected and nothing had re-run it.

None of the thirty changes a conclusion and every one of them is the same act:
**writing the summarising clause from memory of the thing rather than from the
thing.** Three audits over three repair passes cost three prompts and found
3 + 11 + 16; the sequence did not converge, and the count went *up* on the
third. That is not evidence the third audit was better. It is evidence that
each pass of repairs is itself a fresh piece of unaudited writing, at the same
defect rate as the writing before it — which is the same conclusion §10
reached about code, and the reason the round stops here by decision rather
than by convergence.

**The rule this produces, and it is cheap:** a number that changes materially
across a rebuild is not a find-and-replace. Re-read the sentence *around* it,
and where the sentence was making a claim about which side of a threshold the
number sat on, rewrite the sentence rather than the number. That classification
— does the prose depend on this value's *magnitude* or on its *side of a line*
— took minutes and is the only part of this job a checker cannot do. But the
three above say plainly that doing it once is not enough: the sweep needs the
same independent read afterwards that the code does, for the same reason, and
it is the third time in this round that the instrument and the thing it
measures were built by the same hands in the same hour.

**Everything else in the tree was re-run against the rebuilt artefacts**: the
manifest, the ten gate checks, the test suite, the seeded flush fuzz and the
mutation sweep. Earlier entries in this log keep their as-measured values, and
every place where an entry claims to be quoting the *current* artefact now
carries a dated reconciliation instead.

### 12. Four of the six exempted artefacts that could be re-run were behind their own code, and the gate was green

The document audit in §11 asked a question nobody had asked: `README.md` says
`.\run_pit.ps1` regenerates `pit_panel.json`, `cell_panel.json`,
`segment_label_landscape.json` and `exhibit_segment_geography.json`. **Does it,
and do the committed copies match the code that writes them?**

Neither half held.

**The runner did not regenerate the exhibit.** `build_exhibit.py` is the only
writer of `exhibit_segment_geography.json` and the committed
`exhibit_segment_geography.html`, and no driver called it — not `run_pit.ps1`,
not the other three. `grep -n exhibit *.ps1` returned nothing at the start of
this section, and returns five lines in `run_pit.ps1` now. It reads the same
`segments.csv.gz` as the two scripts it should sit beside, so it belongs under
the same guard and always did. DEF-093 named this exact class — "an artefact no
runner regenerates is an artefact that goes stale in silence" — fixed the three
orphans in front of it, and left the fourth, in the step whose own comment
begins **THE THREE ORPHAN ARTEFACTS**. That is §10's shape, found a fourth
time, inside the fix for it. It is wired into step 6 now.

**And four of the six committed copies that could be re-run were behind their
own code.** All 13 `LEGACY_RESULTS` artefacts predate the `_provenance` block,
so check [9] verifies nothing about them by construction. Six of the thirteen
can be rebuilt from what is on disk here; the other seven need ICIO or WRDS
inputs this container does not hold. Of the six, two came back byte-equivalent
and four did not:

| artefact | drift |
|---|---|
| `pit_panel.json` | missing `gvkey_years_considered` and `basis_denominator` — the denominators REV-012 added so `no_pit_code`'s 51.0% and 33.8% could be told apart, and the file the README's sentence about them cites |
| `cell_panel.json` | missing `firm_years_not_in_static_map` (90,370) and its by-year series |
| `segment_label_landscape.json` | written before case-insensitive label matching: Cayman 3,436 → 3,440, Japan 3,883 → 3,884 |
| `universe_audit_equity.json` | a ROW-contributor key renamed `NONE` → `NAN` |

The two that were current are `cell_map_validation.json` and
`exhibit_segment_geography.json` — the exhibit because `build_exhibit.py` had
already folded case where `label_landscape.py` had not, which is the same
divergence from the other direction. **No conclusion moved and no headline number moved**
— two of the four drifts are a missing key, one is a renamed key, and the
fourth is four rows in the fourth significant figure. That fourth one *is*
published, though: Cayman
3,436 and Japan 3,883 appear in DEF-014's table and in three later summaries,
and the derived gap between them goes 11.5% to 11.4%. DEF-014's own table is
dated now; the three summaries quote it as a past finding and are left. That
is the uncomfortable part, not the reassuring one: the drift was small enough
to be invisible *because* it was harmless this time, and nothing in the
repository would have reported it had it not been.

**Three derived panels were also not content-addressable.** `firm_cells.csv.gz`,
`pit_firm_year.csv.gz` and `firm_cell_year.csv.gz` on disk carried real gzip
timestamps — `mtime=1787502460`, `1787524118` and `1787524138` — while
`returns_monthly`, `portfolio_month` and `network_signal`, all rebuilt after
DEF-093, carried `mtime=0`. Every one of the six writers calls
`config.open_gz_write`; the three stale files simply had not been re-written
since that call was added. So DEF-093's fix was correct, complete in the code,
and absent from half the files it exists to make reproducible, for the same
reason as everything else in this section: **a fix reaches a file when the file
is next written, and nothing tracks which files that leaves behind.**

Rebuilding `pit_firm_year` and `firm_cell_year` normalised both — identical
content, different bytes — which invalidated `portfolio_month.json`'s recorded
input digest and forced the whole study layer to be re-run. Every result is
numerically unchanged by that pass; only the recorded digests moved, which is
exactly what a content-addressed pipeline should do and could not do before.

`firm_cells.csv.gz` was left on the old header for one round, on the argument
that nothing recording a digest names it — `cell_panel.json` is roster-exempt
— and that rebuilding it re-runs the phase-2 chain below it. That argument is
correct and it was still the wrong call: "nothing depends on it *today*" is
the same sentence as the roster's, and this section is about what the roster
costs. `apply_cell_map.py` was re-run and its output is byte-identical to a
second run, so **all six derived panels are content-addressed now** and the
whole phase-2 chain reproduces to the byte from the raw universe extract.

**What this argues for.** The roster is not the problem — some artefacts really
do predate the block. The problem is that "exempt from the check" reads as
"fine", and for four of these it meant *nobody has compared this file to its
own writer since it was last written, and no mechanism will*. The cheap fix is
the one applied: run them, diff the result, and record what moved. The
structural fix is to give them provenance blocks and empty the roster, which
this round did not do and which the next round should.

### 13. An audit pointed at the code instead of the prose, and it found the crashes

Sections 7, 8, 10, 11 and 12 all audited *writing*: the log, the README, the
comments, the counts. A last audit was pointed somewhere none of them had
looked in this round — the Python and the PowerShell, read for defects rather
than for documentation — and at the statistics, read the way a referee would.
It returned more than any of them.

**Three crash paths, all on documented commands.**

`check_credentials` binds `out` inside the loop that runs `git log --all -S`,
`continue`s out of the `except GitUnavailable` branch without binding it, and
then reads `out` unconditionally in the reporting line below. A repository
where `git log` exits non-zero therefore raised `NameError` out of the gate
instead of printing findings. That is not a hypothetical state: it is the state
immediately after `git init`, before the first commit — which is exactly where
this repository's own publishing checklist tells a reader to run this scan.
**The one control that has to work before the first push crashed at the moment
it was first used**, and four rounds of auditing this file never ran it in that
state because this tree has no `.git` at all.

`dilution_test.py` guards `pct` on `obs` being truthy and then subscripts `obs`
two lines below, so the one state the guard exists for — a core-cell fit that
came back `{"empty": True}` — raised `TypeError` and wrote no artefact.
Reachable with `--core-months 100`. A guard and a dereference of the same
object, three lines apart, disagreeing about whether it can be empty.

And `icio_structure.py --all-years` still had the `IndexError` **DEF-084 is
named for**. DEF-084 fixed the *cause* it had in front of it — a member-naming
rule that matched one edition's convention — and never added the guard, so two
routes remained: a fresh clone, where `data/` is git-ignored and `os.listdir`
raises `FileNotFoundError`, and a directory of archives this parser does not
recognise, where discovery returns an empty set and `years[0]` fires. Both are
raw tracebacks out of the first command README.md tells a reader to run. **A
fix that removes one route to a crash is not a fix for the crash** — which is
§9's shape, one more time, in the entry that named it.

**Four things in three drivers that did not do what their own text said**, and
two more in two further drivers in the paragraph after them.

* `run_pit.ps1` had **no offline mode**. Three files print the same three-driver
  sequence as the way to clear a stale-panel gate failure; the other two have
  one (`-BuildOnly`, `-SkipSignal`) and this one opened with a WRDS survey and
  exited 1. So **the remediation this repository prints to itself could not be
  completed** from the extracts already on disk, which is the state every reader
  of that message is in. `-BuildOnly` now skips steps 1–2 after checking the
  three extracts are filed.
* `run_study.ps1 -IcioLag N` rebuilt the signal under a variant name — correctly,
  by DEF-093's own routing rule — and then re-estimated the entire study on the
  **default** signal, printing thirteen green steps. No study module accepts
  `--icio-lag` at all. It stops after step 2 now and says what it wrote.
* `run_study.ps1` **hard-exited** on fewer than 28 `l1_edges_*.csv.gz`, five
  lines below a comment stating that nothing downstream reads them. `grep -rn
  l1_edges src/` finds the writer and no reader. A reader holding both derived
  panels and the ICIO archives — everything the fourteen steps actually consume
  — could not start the study layer. Reported now, not fatal.
* `setup_pgpass.ps1` printed `WARNING: could not restrict permissions … the file
  contains your password` and then, three lines later and unconditionally,
  `readable only by <user>`. It also resolved the username from `wrds_user.txt`
  or a prompt and ignored `$WRDS_USER`, which `run_phase0.ps1` and
  `check_repo.py` both treat as a first-class source — so an operator on that
  workflow could write a **different** username into `pgpass.conf` than the
  fetch scripts send, and libpq matches on the username: a silent
  authentication failure with a correct password on disk.

`run_phase0.ps1` printed `ok` under its own `pip install FAILED` line, and
aborted on PowerShell Core before step [4] — the credential guard whose own
comment says the two fatal steps above it were made non-fatal so that it would
always run. `check.ps1`'s header said "the seven checks" for a gate that runs
ten.

**And a message that read as a verdict.** Check [3] printed
`36 of 36 RE-HASHED from disk, 0 agree with their sidecar` for the study's
largest raw group, on a green run. The zero meant *none has a sidecar to
compare against* — a disagreement is a `fail()` and can never reach that line —
but it reads as thirty-six mismatches. `skipped` was computed in that branch
and thrown away. This module carries a bullet about exactly that shape in
`build_network_signal.py`.

### The three that change what the study says

**1. The stale-price screen had never been run under the headline control.**
`--max-stale 0.25` existed only for the lagged-country-return specification,
and README.md offered its result — 0.057 at t 3.1 — as the answer to the
non-trading alternative *for a headline that is the fixed effect*. A
sensitivity for a specification nobody reports is not a sensitivity for the one
they do. Run:

| `foi_do`, country×month FE | pooled | 1996–2004 | 2005–2014 | 2015–2024 |
|---|---|---|---|---|
| no stale screen | 0.0636 (5.26) | 0.1091 (4.98) | 0.0663 (3.09) | 0.0202 (1.26) |
| >¼ stale dropped | **0.0610 (4.41)** | **0.1175 (4.87)** | **0.0655 (2.90)** | 0.0061 (0.29) |

The customer channel survives, which is the answer the section wanted and had
not earned. Two things get worse. The late decade falls from an already-dead
1.26 to **0.29**, so part of what little remains after 2014 is stale prices.
And — the finding this round was proudest of — **`foi_up` at a two-month lag
does not survive it**: 0.0313 at t = **1.63**, against 2.11, 2.05, 2.23 and 2.16
in the other four specifications. §3 wrote "in all four specifications" and it
is still true of those four; the fifth is the one that combines the strict
country control with the screen built for the exact alternative that finding is
vulnerable to, and it is the one where it fails. The claim in the README is
narrowed accordingly. **A robustness grid that omits one cell tends to omit the
cell that would have mattered**, and this one was omitted for four rounds
because nobody wrote the driver line.

**2. The coverage-sensitivity curve was drawn for the wrong coefficient.** The
`--min-coverage` screen is called "a research choice; show the curve" in
README.md, and the grid extracted `foi_up` alone — the channel this study
concludes is noise — while omitting `foi_do`, which the same module's own
docstring calls "the coefficient this study reports, defends, and trades in
`cost_model.py`". Both are recorded now, and the headline holds up better than
the screen's defenders had evidence for: under the fixed effect `foi_do` is
0.056 (4.88) with **no** screen, 0.064 (5.26) at the committed 0.25, 0.070
(4.87) at 0.50, and only collapses to 0.041 (1.26) at 0.75 where the sample
falls to 56k rows. The result is not an artefact of where the screen was set.
That was true before this round and unstated, which is the same defect as
stating something untrue.

**3. The cost model reported no net number.** House rule 3 of this repository is
*costs charged, gross reported alongside, turnover stated*, and the cost section
reported gross, a Sharpe, a gross t, turnover and a break-even — and no net
return anywhere, for four rounds, in the one section the rule is about.
`net_at` returned a mean and an i.i.d. Sharpe and no t, so nothing in the
artefact said whether the net return at any cost was distinguishable from zero.
It carries a Newey-West t now, same lag as everything else:

| net of | raw | country | country + industry |
|---|---|---|---|
| 5 bp | 3.47% (t 3.25) | 1.38% (t 3.52) | −0.36% (t −1.32) |
| 10 bp | 2.66% (t 2.48) | 0.57% (t 1.43) | −1.18% (t −4.31) |
| 20 bp | 1.06% (t 0.98) | −1.06% (t −2.66) | −2.82% (t −10.21) |

**The country-and-industry book — the one `cost_model.py`'s own docstring calls
"the tradeable form of L1 given L0" — is negative at every cost tested.** The
3 bp break-even said so and no sentence did. The README heading advertised
"Break-even: 13 basis points", which is the *middle* portfolio, in a file whose
status line honestly says 3–13.

### What was raised and not fixed, because it is method rather than defect

The same audit raised four things this round is not equipped to settle, and
they are recorded rather than quietly dropped:

* **The Newey-West lag is 3 everywhere and was never varied.** For T = 347 the
  standard automatic bandwidth 4(T/100)^(2/9) is about 5.2, so lag 3
  under-corrects — in a study where three numbers sit on the line (the
  decomposition at t = 1.9999, the lag-2 upstream set at 2.05–2.23, the
  tradeable portfolio's gross t at 1.68). Nothing here is safe from that
  objection and no artefact varies it.
* **The break test's two bootstraps answer their nulls by different rules.**
  `shape_pvalue` resamples residuals from the fitted trend, imposing its null
  correctly. `break_pvalue` block-bootstraps the **raw** series, which contains
  the break, so the draws inherit the between-regime variance. It errs
  conservative and it is not the same discipline twice.
* **The dilution control has almost no power in the period that carries the
  result.** Core cells hold 59,489 of 64,577 cell-months in 1996–2004, so each
  "random" draw is 92% of the period. `mean_overlap_with_core: 0.921` is in the
  artefact and README.md discloses it; the test still is not one there.
* **`l1_given_l0.json` is the non-FE specification.** The headline is the
  variant, so a reader opening the obvious file first opens the wrong one. The
  control is recorded inside it now (DEF-093) rather than inferred, which is a
  fix for the ambiguity and not for the naming.

*(The counts are as they stood when §13 opened. The round closes at 115
tests and 39 mutations: the two guards §13 added ship with a test and a
mutation each, in that order, which is this round's own rule.)*

**The shape.** Twelve of the fourteen defects above are in code or drivers that
five rounds of auditing had read only as documentation. The prose audits were
finding prose defects because prose was what they were pointed at, and the
apparent convergence of the last two rounds was a property of the question, not
of the repository. The three that changed the study — a robustness cell never
filled, a curve drawn for the wrong coefficient, a net return never reported —
are all the same omission, and none of them would ever have failed a check:
**nothing in this repository can fail because a number that should exist does
not.** Every control here answers "is what is written true?"; not one answers
"is what is missing important?" That is the gap the next round should be
pointed at, and this section is the evidence that it is the expensive one.

### 14. The audit of section 13's repairs, and the guard that was wrong about why

Section 13's fourteen findings were repaired, and the repairs were handed to
another audit pointed at the same place. It returned sixteen findings; twelve
are set out below and the other four were single-line comment or wording
corrections not worth a line each. **Eight of the sixteen are in code written
in the two hours before it ran**, and three are the same defect as the thing
being repaired. Six matter.

**1. The guard written to enforce a documented constraint proved the constraint
was false.** §13 added a refusal for `--block <= --nw-lag` in `break_test.py`,
quoting the flag's own help: the mean bootstrap block "must exceed the
Newey-West lag the coefficients are summarised with". That sentence is not true
of this module. `monthly_series` calls `fama_macbeth` one month at a time, and
its own docstring says a one-month standard error "is meaningless and unused" —
`--nw-lag` has **no effect whatever** on the series being resampled. So the new
guard refused legitimate configurations (`--nw-lag 6` against the default block
of 6) for a reason that does not apply to it, and the help text it enforced had
been asserting a relationship between two flags that do not interact, for four
rounds.

The guard is now `--block > 1`, which is true and is the thing the module's own
docstring actually argues: a mean block of one is an i.i.d. bootstrap, and the
whole reason this file uses a stationary block bootstrap is that an i.i.d. one
would be the wrong null. **Writing the check is what exposed the claim.** That
is the argument for the rule this round has been applying — a documented
constraint that is not checked is a comment — restated more sharply: it is not
only that an unchecked constraint drifts. It is that **an unchecked constraint
was never tested against the code in the first place**, and the act of
enforcing it is the first time anyone has to ask whether it is true.

**2. A diagnostic that said a cost had been charged, and no cost was charged.**
§13's repair to the skipped-month book added the unwound notional to a counter
and printed that it had been "charged for it". Nothing outside the per-month
`out` list reaches `summarise` or `net_at`, so the break-even and every net
figure were unchanged by it. The fix is the one the economics wanted anyway: a
month that cannot be rebalanced with a book open is a **liquidation month** —
the held positions earn their realised returns, the whole book is traded out,
and the row goes into `out` like any other, so the return is booked and the
notional is charged through `traded`.

**3. And "all 347 months survive on the committed panel" was read off the
artefact's survivor count.** The panel holds **348 months**; the backtest
reports 347. (Months, not cell-months — 353,006 of those. Using this file's
own term for the wrong object, inside the finding about a count read off the
wrong object.) 1996-01 has no `t-1` signal, so it can never form a book — the
start of the sample, not a gap in it. §13's new branch fired on it every run,
and would have printed a skip diagnostic for a month where no book existed.
Counted separately now, and `months_available` is in the artefact so a reader
of the JSON can see that one month is missing without re-deriving it. The
sentence was written from the number the author had in front of them rather
than from the panel, which is §11's defect class, in §13's repair, in the round
that named it.

**4. `net_at` took the Newey-West lag and was called without it.** So under
`--nw-lag 6` the artefact recorded a gross t at lag 6 and every net t at lag 3,
in a file whose docstring says the net t uses "the same lag as everywhere else
in the study". One rule, two places, nothing comparing them — REV-011's class,
introduced by the fix that added the second place.

**5. The atomic writer silently re-permissioned every artefact it touched.**
`tempfile.mkstemp` creates 0600; `open(path, "w")` creates 0644 under the usual
umask. Every committed result the helper wrote changed mode and nothing said
so, in a helper written to make writes safer. It preserves an existing
target's mode now, and falls back to the umask for a new one. The files
already re-permissioned keep 0600 — nothing reverted them, so `results/`
carries two modes, which is cosmetic and is stated rather than tidied.

**6. Five `json.dump(x, open(p, "w"))` sites survived the conversion pass** —
including `break_test.py` and `build_return_panel.py`, the two headline
writers, and three read-modify-write **merges** where a truncating write
destroys every accumulated year rather than one file. The conversion was done
with a regex over one call shape and the survivors were the ones spelled
differently. A sweep that matches a pattern finds what matches the pattern,
which is the same sentence as §11's about audits and where they are pointed.

The rest: `hits` was not incremented when the git-history scan failed to run,
so the all-clear still printed under a scan that did not happen — the exact
defect the `out, ran` repair beside it had just fixed one line up; two more
branches of the sidecar note carried the same "a zero that does not say which
zero" defect the third branch was rewritten to remove; `-IcioLag` with
`-SkipSignal` named two files that were never written and exited 0; the
credential-leak flag was folded into `$hadFailure` *after* the summary banner,
so a run whose only finding was an exposed credential file printed `=== done ===`
in cyan and exited 1; `setup_pgpass.ps1`'s new resolution order was the
**opposite** of `check_repo.resolve_username`'s for two of its four slots,
under a comment claiming it matched; and the same file kept the `$env:APPDATA`
hazard that was fixed one file over, in the same round, in the script that
tells the operator to run it.

**The shape, and it is the fourth time this round has produced it.** Repairing
a defect is writing new code, at the defect rate of new code, and the audit
that finds the defect is not the audit that checks the repair. What is new in
§14 is the *kind*: finding 1 is a check that disproved its own premise. That is
the best outcome an enforcement can have and it is only available if the
enforcement is written — which means the value of "make the constraint
checkable" is not mainly that it stops drift. It is that it forces someone to
read the constraint against the code once.

---

**The generalisable shape, in four parts, because the round found four — and
the last of them says why the other three were found and this one was not.**

REV-011 said the recurring class is *bookkeeping between two places that no
rule compares*. That is still true, and §1, §2, §5, §6 and §8 sharpen it: **the
newest code is the least measured code, and it is measured by instruments the
same hands just built.** The harness shipped to end this had no entry for
anything younger than itself; the counter added to make coverage honest
excluded the case where coverage silently disappears; the check added to report
unreadable files printed an all-clear over one. That is an argument for
pointing the next round's audit at the last round's *repairs* first — the
fourth round running that this has been the highest-yield place to look — and
for the rule this round enforced: every fix ships with a mutation that breaks
it and a test that catches the mutation, added in that order.

§9 is the other half, and it cuts the other way. Those findings are in code
nobody had touched for rounds, and they share one shape that the shape above
does not cover: **a rule enforced at one end of a path and not the other.**
DEF-006's "a filed file is immutable" was in `download.fetch` and in
`fetch_returns` and not in the two scripts that pull the segment and universe
extracts. DEF-013's coverage gate ran where a segment extract is acquired and
not where it is read, and the module that reads it overwrites a committed
exhibit. DEF-038's "an unverifiable download is a failed download" survived in
the refusal and was exempted by a clause meant for the comparison beside it.
DEF-093's own provenance declaration named the cache while the loader it
describes reads the archive. Every one of those is a control that exists,
is correct where it was written, and is absent one step along a path the author
was not thinking about at the time.

§10 is the second shape found in the round's own repairs, three times over:
`refuse_overwrite` wired into two of the five extracts that need it, the
DEF-013 gate into two of the three modules that read the file, the import test
into two of the five modules it is about — each with a docstring stating the
narrower scope as though it were the whole. Writing the rule down is what makes
that possible: the sentence describing the fix is written while the fix is
fresh, it names the sites the author happened to be looking at, and it then
reads as a complete inventory to everyone afterwards including the author.

§11 is the third, and it is the same disease in prose rather than code:
**a sentence keeps its claim when the number under it is replaced, and a
sentence about another file's current state expires without being touched.**
Nine of those were in text this repository had carried for rounds. Three more
were introduced by the sweep that fixed the nine, in the hours between writing
the fix and the audit that read it — and one of those three was then rewritten
wrongly a second time, by the audit that caught it. That is §11's own finding
turned on §11 twice, and the fourth instance in this round of an instrument
and the thing it measures being built by the same hands in the same hour.

The instrument for the first shape is a mutation the round writes against
itself. The instrument for the second is a different question, asked of every
rule already in the file: *where else does this path go, and does the rule go
there too?* The instrument for the third is a third question, asked of every
number a rebuild moves: *does the sentence around this depend on its size, or
on which side of a line it falls?* — and, for a sentence that names another
file, *as of when?* None of the three is a rule a checker can run — but a
**call-site** mutation is the closest thing to one for the second, which is
why the seven added in §10 exist and why every guard in this round now has
one. All three questions are cheap to ask, and this round is the evidence
that not asking them is where the defects are.

**§13 is the fourth, and it is about the other three.** Every audit in this
round after §8 was pointed at *writing* — the log, the README, the comments,
the counts — and every one of them found writing defects, at a rate that
looked like it was slowly falling. One audit pointed at the Python and the
PowerShell instead found three crash paths on documented commands, six drivers
that did not do what their own text said, and three omissions that changed
what the study reports. **The apparent convergence was a property of the
question, not of the repository.** So the fourth shape is not a defect class
at all; it is a warning about how these rounds are run: *the yield of an audit
is a function of where it is pointed, and a sequence of audits pointed at the
same place will always look like it is converging.* The instrument is to
point the next one somewhere none of the last five looked, and to distrust a
falling defect count that came from repeating a question.

And §13's own three findings share a shape no check in this repository can
have: **nothing here can fail because a number that should exist does not.**
A stale-price sensitivity that was never run for the headline control, a
coverage curve drawn for the channel the study rejects and not the one it
reports, a cost model with no net return in the section whose stated rule is
*costs charged* — all three passed ten checks, 113 tests, 37 mutations and a
rule-deletion sweep, because every control here answers "is what is written
true?" and not one answers "is what is missing important?"

**And the arithmetic of the round, stated plainly.** Fourteen independent
audits were run: two that opened the round, one over the code and one over the prose,
which produced §1, §2, §6 and §7; one over the first wave of repairs in §8;
two over code nobody had looked at in several rounds (the study and linkage
layer, and the acquisition layer with the drivers, both in §9); one over the
second wave in §10; three over the rebuilt artefacts and the document sweep in
§11 — one on README.md, one on the log's re-measured entries, one on
PROPOSAL.md and cross-document agreement; two more over the repairs those
three produced; two pointed away from the prose entirely — §13's read of the
code and the drivers, and a read of the estimators against what a referee
would object to; and one more over §13's own repairs, which is §14. Every one
was told, in as many words, that *converged* was an
acceptable answer and that manufacturing a finding was worse than returning
none. **Not one of them returned converged.**

Most of the findings were in text or code this round had written in the hours
before the audit that found them. Four were in the fix for the finding
immediately above them: the mutation whose anchor was a substring of its own
function's `def` line, found by the skip counter added two sections earlier;
the test that passed exactly once, whose repair also passed exactly once
because it depended on deleting a file on a mount that refuses to delete; the
block comment repaired for being wrong about which entries were new, and still
wrong about which entries were new; and OBS-021's break-even summary,
rewritten wrongly by the audit that caught it being wrong.

The number that matters is not the total. It is the shape of the last four
audits over repairs, each run over the previous one's: §10's found six; §11's
document sweep found three in its own new text; the audit over those repairs
found eleven; and the audit over *those* found sixteen, two of them in the
repair to the repair. **The sequence does not converge and on the last step it
went up.**

And then §13's audit, pointed at the code instead of the prose, found fourteen
in a place five rounds had read only as documentation — including two crash
paths on documented commands and three omissions that changed what the study
reports. **That is the finding of the round.** Not the fourteen: the fact that
a sequence of audits which looked like it was converging was converging on the
question rather than on the repository. Every one of them was pointed at
writing, and writing was what they found.

§14 then audited §13's repairs and found sixteen, eight of them in code
written in the previous two hours — including a guard whose enforcement
disproved the constraint it was written to enforce, and a diagnostic
asserting that a cost had been charged when none had. So the last two audits
returned fourteen and sixteen. The count falls when an audit repeats the previous
one's question and rises every time the question changes — §10's six after
§9's, §11's three after its own sweep, then eleven, sixteen, fourteen and
sixteen as the target moved from the log to the README to the code to the
repairs. **What is converging is the question, not the repository.**

So the honest reading of this entry is not "the defects are gone" but **"the
rate at which auditing this repository finds defects has not yet fallen"** — a
sentence four consecutive rounds have now written and four have been right
about. Two things are new in this one. It holds *inside* a round: a pass of
repairs is a fresh piece of unaudited writing and carries the defect rate of
one. And a falling count is not evidence of anything unless the question
changed. This round stops by decision, not by convergence, and it says so
rather than letting the last green run imply otherwise. The next round should
assume the same, start in the same place — the last one's fixes — and be
pointed somewhere none of these fourteen looked: the estimators' assumptions,
the drivers on a machine that is not this one, and the question no control
here can ask, which is what is *missing* rather than what is wrong.


## REV-013 / DEF-099 — the round that changed the instrument, and the two things the old one could not see

REV-012 closed by naming where the next round should look: *"the estimators'
assumptions, the drivers on a machine that is not this one, and the question no
control here can ask, which is what is missing rather than what is wrong."*
This is that round. It began as the first one that did not re-read the
repository: four instruments were built instead, each pointed at a class of
defect no amount of re-reading can reach, and sections 1-8 are organised by
what each one found. Sections 9-12 are what the instruments then made
findable, and they are why this round is longer than the four before it.

**THIS PARAGRAPH USED TO SAY THE HEADLINE WAS UNCHANGED AND WAS NOW HARDER TO
DISLODGE.** It was written when the round opened, it was true of sections 1-8,
and section 10 then overturned it: asked symmetrically - sector absorbed the
same way country has always been absorbed - the customer coefficient falls
from 0.0636 (t 5.26) to 0.0243 (t 1.73) and stops clearing any conventional
threshold. Section 11 removed the asymmetry claim that had been the study's
stated finding for five revisions; section 12 showed that what survives of the
two-way estimate sits inside named crisis windows. **A summary sentence
written at the start of a round and never re-read against the round's own
findings is the same defect this repository logs against everyone else**, and
it survived here for the length of the round. It is corrected in place, with
what it said, rather than quietly replaced. DEF-099.

What changed, accurately: the study's headline, its stated finding, one
published p-value, one stated premise that turned out to be false, and the
number of things a reader can check for themselves.

### 1. The estimators, computed a second time — and the arithmetic was right

`tests/verify_estimators.py` recomputes every estimator by a different route
and reports **14 passing, 0 failing** at three declared levels of
independence: a third party (`statsmodels`), a different route by the same
author, and known answers planted in synthetic data. The fixed-effect
Fama-MacBeth done by country *dummies* agrees with the within-group demeaning
to **5.6e-17** on the coefficients and **6.2e-15** on the t-statistics, over
the same 347 months and the same 330,667 observations. sup-Wald by prefix sums
agrees to 3.8e-15. Newey-West agrees with `statsmodels`' HAC at six
bandwidths to 4.3e-16. The break-even recomputed from the emitted monthly rows
is identical to the last digit.

**Six audit rounds could not have established that, and it is worth being
precise about why.** A wrong formula reads exactly like a right one; re-reading
finds transcription errors and omissions, which is what six rounds found. It
cannot find a definition. The known-answer half is the only part that tests
definitions — a planted slope recovered through the fixed effect, the *same
data* without the fixed effect shown to be contaminated so the control is
demonstrated load-bearing rather than assumed — and it tests only the
properties it plants. That limit is stated in the module and in README.md
rather than left for a reader to infer.

The six synthetic cases need no data, so they run inside the gate-enforced
suite on any clean clone. The strongest control in the repository was
otherwise going to be one that nobody reproducing this from GitHub could run.

### 2. The break test's null contained the break

`shape_pvalue` has always imposed its null correctly: fit the trend, resample
*its* residuals, regenerate a series that is a pure trend by construction.
`break_pvalue`, forty lines above it, block-bootstrapped the **raw**
coefficient series. `foi_do`'s pre-2016 mean is about three times its
post-2016 mean, so every draw glued together blocks from two regimes, the
glued series had steps in it, and sup-Wald fired on those steps. The reference
distribution was generated by a process that contained the thing being tested
for.

**The correct pattern was already in the file.** That is the finding, not the
defect: two bootstraps in one module, one right and one wrong, for four
revisions, while every audit read the module for what it said rather than for
what its two halves said about each other.

Demeaning first does not fix it, and the reason is worth recording because it
is the obvious wrong answer: sup-Wald is location-invariant, so
block-bootstrapping `b - mean(b)` gives exactly the same distribution of the
statistic as block-bootstrapping `b`. The step survives the constant model's
residuals. Only the break model's residuals remove it.

The p-value moves from **0.057 to 0.024**.

**And the procedure is now measured rather than asserted.** `size_power_check`
runs the whole test 400 times on data whose answer is known:

| DGP | imposed null, reject at 5% | old unimposed null |
|---|---:|---:|
| AR(1), no break | 5.8% | 2.5% |
| i.i.d., no break | 7.5% | 4.8% |
| AR(1) + the observed step | 75.0% | 60.8% |

The old null was **conservative** — 2.5% where it claimed 5% — which is the
direction that gets left in, because a conservative error never produces a
result anyone questions. It cost 14 points of power against the step
actually observed.

The imposed null is itself mildly over-sized, so the observed p is reported
size-corrected against the same simulation: **0.035**. The old null
size-corrects to 0.032. **The two agree once calibrated**, which is the
check on both, and neither of them is 0.06.

**What did not change.** The shape test's p is 0.62. A break still does
not beat a trend. The decline is real, its shape is unresolved, and OBS-020's
conclusion stands with a different number under it.

### 3. A premise that was false, and had never been checked

Every earlier revision of `break_test.py` justified its block bootstrap by
asserting that the monthly coefficient series "is autocorrelated enough that
the i.i.d. version would be wrong anyway". The sentence appeared in the module
docstring, in the `--block` help, and — added in REV-012 — inside the guard
that refuses `--block 1`, where it was doing enforcement work.

`size_power_check` fits an AR(1) to the no-break residuals. **rho =
-0.043.** At 347 observations that is indistinguishable from zero. The
claim was never measured and is false.

The bootstrap stays, because a block bootstrap is valid whether or not there
is dependence and a mean block of six costs nothing here. All three statements
of the reason are rewritten to say what is actually true: it is insurance
against dependence, not a correction for measured dependence, and `ar1_rho` in
the artefact is the measurement. This is the second flag in that module whose
stated justification did not survive being checked — REV-012 found the first,
`--block` having to exceed `--nw-lag`, which does not touch the series at all.
Both are recorded in the flag's help rather than deleted.

### 4. The bandwidth under every published t-statistic

The Bartlett lag was 3 everywhere, was chosen by no stated rule, and was never
varied. `results/nw_lag_sweep.json` varies it: **336 t-statistics** over
lags 0, 1, 3, 5, 6, 8 and the Newey-West (1994) rule 4(T/100)^(2/9)
recomputed per subsample — seven bandwidths each.

**The headline does not move.** `foi_do` at the one-month horizon over the
full sample is significant at every bandwidth in all five committed
specifications (|t| between 2.99 and 5.31); `foi_up` is
insignificant at every bandwidth in all five (|t| at most 1.89).
31 verdicts do change somewhere on the grid, every one of them in a
decade, a longer horizon or a control, and every one within 0.4 of 1.96. They
are listed in the artefact whether they help or hurt.

The module costs one estimation per specification rather than seven, because a
Fama-MacBeth point estimate is the mean of the monthly betas and the bandwidth
enters only the standard error of that mean. `fama_macbeth` gained
`return_betas`, off by default so no existing caller's output changes by a
byte. The decade subsets are asserted equal to a genuine decade re-fit once
per run rather than assumed — a shortcut that is obviously right is how
DEF-083 got written.

### 5. How many tests were run before the reported one

`results/multiple_testing.json` names the primary test out loud — `foi_do`,
horizon 1, full sample, coverage 0.25, under the fixed effect — records that
it was **not** preregistered and that OBS-016 chose that specification partly
in response to the data, and then enumerates the family it was chosen from at
five nested definitions:

| family | tests | Holm p | BH q |
|---|---:|---:|---:|
| F1 the primary alone | 1 | 1.4e-07 | 1.4e-07 |
| F2 the headline row of every specification | 10 | 1.4e-06 | 1.4e-06 |
| F3 + every decade and horizon estimated | 60 | 8.6e-06 | 8.6e-06 |
| F4 + the coverage grid | 100 | 1.4e-05 | 1.4e-05 |
| F5 + placebos and L0 controls | 364 | 4.9e-05 | 2.6e-06 |

Raw p is 1.4e-07 throughout. A Romano-Wolf stepdown with a block bootstrap
over months, applied jointly to the 38 hypotheses that share one month set,
puts the primary at **≤ 0.0005** — the resolution floor of 2000 draws,
reported as a bound rather than as a measurement.

Three decisions in that module are worth recording because each could have
gone the self-serving way:

* **The family is what was COMPUTED, not a rectangle.** The estimator runs
  decades at horizon 1 only, horizons 2 and 3 on the full sample only, and the
  coverage grid at horizon 1 only. A full cross product would have charged the
  study for hundreds of tests nobody ran — which overstates the correction as
  surely as omitting them understates it.
* **The placebo channels are separated rather than folded in.** A placebo's
  job is to fail; a significant one would have refuted the study, not been
  reported as its finding. But excluding them makes the correction *more
  lenient*, so both views are printed.
* **The two corrections bracket rather than agree.** Romano-Wolf is tighter
  but needs one shared month set, which excludes the decades and the longer
  horizons — exactly the marginal cells. Holm over F5 runs on everything and
  over-charges. Clearing both is clearing the bracket.

**And the limit is stated where a reader will see it.** Every family is a
family of tests that were computed. The cell as the unit of observation, value
weighting, the two-firm minimum, total rather than direct requirements, the
2025 edition, 1996 as the start — none of those was ever a test, and no
correction here charges for any of them. This bounds the visible, countable
kind of selection only.

### 6. The matrix the gate can now fail on

REV-012 §13 found that the stale-price screen existed only for the
country-lag specification, so the one robustness check answering the
non-trading alternative had never been run under the specification the README
headlines — and the README offered its result as the answer anyway. A person
found that by reading two files side by side. **Nothing could have found it
mechanically, because "this specification is missing a row" is not a property
of any single file.**

It is a property of the matrix, so check **[11] reporting coverage** declares
the matrix: five specifications down the side, every reported quantity across
the top, and a cell that is neither present nor explicitly excused fails.
Exemptions carry reasons and **expire** — a specification that starts
producing an exempted cell makes its own exemption false and fails on that,
because a roster that has stopped being true is this repository's most
frequently logged defect. Four self-test cases, one per rule, because a check
whose rules share one case has rules that can be deleted in silence (DEF-088).

### 7. The audit that had never been run: a stranger with no data

The seventh independent audit was pointed at a reader who has cloned the
repository, never spoken to its author, and has no vendor data. It found
twelve things, and the two that matter are not defects in the code:

* **README.md still listed as open the two objections this round closed.** The
  bandwidth sweep and the break-test null were fixed in code and in committed
  artefacts while the limitations section told a reader they were unresolved.
  A reader deciding whether to trust the t-statistics was reading a stale
  section — which is the same shape as every defect in REV-008 through
  REV-012, one level up.
* **The three modules this round added appeared in no documented command.**
  So following the README exactly could never make the README's own gate
  green, on any machine, with or without data — because check [11] requires
  artefacts that no documented command produced.

Also: no documented `pip install` step existed anywhere outside the Windows
runner, so a reader told "the Python is portable" got check [7] silently
declining to run for want of `pyflakes`; one sentence promised that
`fetch_icio.py --all-editions` "will pull them" 600 lines above the section
explaining that it cannot; `apply_cell_map.py` was described as exiting
cleanly on a missing prerequisite and instead raises a pandas traceback. All
are fixed, and the last is recorded rather than smoothed over.

### 8. An end-to-end reproducibility test nobody planned

Midway through this round the working environment was destroyed and every
file written in it was lost. The repository on disk was intact at the previous
round's close, so the round's code was rewritten, the two derived panels were
re-staged, and the whole pipeline was run again from a clean tree.

**Every number reproduced exactly** — the sup-Wald statistic, both p-values,
all three size and power rows to the tenth of a point, the Romano-Wolf
adjusted p, all 336 swept t-statistics, and the machine-precision
agreements in §1. That was not designed as a control and it is a better one
than several that were: it is the only occasion on which this repository's
seeds, its content-addressed panels and its `mtime=0` gzip headers have been
tested by an actual loss rather than by an assertion that they would hold.

### 9. The panels themselves, and the defect eleven controls could not see

The audit named at the top of this entry as *not yet built* — a forensic pass
hunting impossible values in the data — was built, and it found the largest
data defect in the repository's history within its first query.

**Brazil holds {SHARE:.1%} of world equity market capitalisation in {MONTH}.**
Brazilian country capitalisation peaks at **${PEAK:.1f} trillion**, larger
than world GDP at the time; the median Brazilian firm carries a $333bn
valuation for eighteen years and then falls by two orders of magnitude in
2016-06. USA is correct in magnitude throughout, so the pipeline and the units
are right and Brazil alone is wrong — the signature of per-1,000-share (lot)
quoting in the vendor extract.

**It had passed everything.** Eleven gate checks, 116 tests, 39 mutations, a
rule-deletion sweep and six audit rounds. Not one of those instruments looks
at a value and asks whether it could occur; every one of them asks whether
what is *written* is true. That is the same shape as REV-012 §13's finding —
*"is what is missing important?"* — one level further down, and it is the
strongest evidence yet that this repository's controls are correlated with
each other rather than with the space of possible defects.

**What it damages.** Value weights. Brazil holds more than half the weight in
6.5% of industry-months, so `industry_lag` is substantially the Brazilian
market in the first half of the sample and its coefficient is understated. The
measured size of the 2016 step is inflated relative to an equal-weighted
computation.

**What it does not damage.** The headline, and this is now a committed
artefact rather than an argument. `--exclude-country BRA` was added to the
estimator and `run_study.ps1` runs it as step 14:

| | `foi_do` | t | observations |
|---|---:|---:|---:|
| as published | {FD:.5f} | {FDT:.2f} | {FN:,} |
| Brazil excluded | {BD:.5f} | {BDT:.2f} | {BN:,} |

Slightly **stronger** without the corrupted data. The finding does not rest on
it.

**The instrument is standing, and it has three verdicts.** An *impossible*
value fails with no acceptable count. A value in the `DISCLOSED` roster is
reported with its consequence written beside it. Anything *undeclared* — or
disclosed but **grown past its recorded bound** — fails. That last clause is
the one that matters: it is what makes a known defect different from a silent
one, and it means the next units error in the next vendor refresh cannot pass
the way this one did.

**And two of the audit's own numbers did not survive re-measurement.** The
forensic pass reported 630 capitalisation/return identity violations with a
3.2x December concentration. Under the definition `panel_forensics.py` states
— adjacent months, constant firm count, a discrepancy above a factor of two —
the count is **{IDV:,}** and December's share is **8.6%** against the 8.3% a
flat calendar gives. Neither number held. Two further counts differed the same
way and were traced to definitions: the component-share check was comparing
three eight-digit decimals against their own recorded sum at a tolerance of
1e-9 and reporting the CSV's rounding as 404,532 violations, and the
fully-stale count was including one-firm cells, where "every constituent
stale" is arithmetic rather than a finding.

**The rule that came out of it:** a bound in that roster is measured by the
module that enforces it, never transcribed from the report that raised it. An
audit's number and a check's number are different objects, and this round
found three places where treating them as the same would have committed a
figure nobody could reproduce.

### 10. The referee, and the control that was never symmetric

The last of the three audits named at the top of this entry was pointed at a
hostile referee: not "check this for errors" but "try to reject it". It
returned the most consequential finding in the repository's history, and it is
not a defect in any line of code.

**Country was absorbed. Sector was proxied.** `--country-fe` demeans within
country x month, so what remains is variation between industries inside one
country in one month, and README.md argued for it in as many words: *a country
bet mislabelled as a network effect would shrink when country is absorbed
exactly instead of proxied by one lagged number per country.* That argument was
never applied to the other half of L0. Sector was controlled by `industry_lag`
- one lagged global industry return, a proxy. For four revisions this study
absorbed one L0 dimension exactly, proxied the other, and reported the result
as "the network given country and sector".

`--industry-fe` applies it symmetrically, by alternating projections:

| | `foi_do` | t | obs |
|---|---:|---:|---:|
| country x month (the published headline) | +0.0636 | **5.26** | 330,667 |
| country x month + industry x month | +0.0243 | **1.73** | 332,192 |

Insignificant pooled (1.73) and in all three decades (1.00,
1.43, 0.48), and at every bandwidth the sweep covers
(1.63 to 1.79). The predictive content of the customer
signal is the part common to an industry across countries - a global
cross-industry lead-lag, which is not this repository's finding and is not
new. The part specific to a cell, which is what a production-network claim has
to rest on, does not stand up.

**Two things make this worse rather than better.** First, `cost_model.py`
already contained the answer: its `country_industry` book is the portfolio
analogue of the two-way regression, and it reports a gross t of 1.68, a Sharpe
of 0.32 and a break-even of 2.8bp, negative at every cost tested. Two
estimators sharing nothing but the data agreed, and README.md presented the
pair as a **bracket** - "3 to 13 basis points" - when one end neutralises
country only and the other neutralises both. That was not a bracket; it was the
answer standing next to a looser number and being read as a range.

Second, the headline sentence was an **asymmetry** - customers predict,
suppliers do not - established by printing t = 5.3 beside t = 1.4. The test was
never run. On the monthly coefficient differences it is **0.035 at t = 1.53**.
Every economic story this repository told about the asymmetry was an
explanation for a contrast the data cannot resolve.

**Why six rounds missed it.** Every one of them asked whether what was written
was true. This is a question about whether two controls were built the same
way, and the answer was legible only by holding one against the other and
noticing that the argument for the first had never been made for the second.
The repository's own recurring finding - *is what is MISSING important?* - one
level up again: not a missing sensitivity this time, but a missing symmetry.

**What is being done about it.** The two-way specification is committed, run
by `run_study.ps1`, swept for bandwidth, counted in the multiplicity family,
required by check [11], and README.md now leads with it. The earlier number is
kept beside it, with what each conditions on, because a limitations section
that deletes the claim it falsified teaches a reader nothing.

**AND THE COEFFICIENT ITSELF WAS WRONG TWICE BEFORE IT WAS RIGHT.** This is the
most important paragraph in the entry, because it is about how the number was
produced rather than about what it says.

* The first estimate was **0.018 (t 0.92)**. `build_rows` assembles the design
  POSITIONALLY - under a country effect it puts `[own_lag, industry_lag]` in
  the first two columns and reads the rest from the signal by name - and it
  was handed `["own_lag", "foi_up", "foi_do"]`. The column reported as
  `foi_up` was `industry_lag`, a regressor an industry effect annihilates
  exactly. That is DEF-078's defect one function along, and the answer both
  times is that a positional assumption has to be an assertion. It is one now:
  `build_rows` refuses a `names` list whose prefix does not match the design.
* The second estimate was **0.046 (t 2.26)**. The two-way absorption was
  alternating projections stopped at a fixed twenty sweeps, which on this
  panel is nowhere near converged; iterating properly needs thousands of
  sweeps, because the angle between the two dummy subspaces here is small. It
  is a direct projection onto the dummy span now - exact, and 4.8 seconds for
  the whole panel against seventeen seconds per month for the version that was
  correct but unrunnable.
* The third is **0.0243 (t 1.73)** and three implementations agree on it to
  1.5e-16: this repository's, the SVD-projection reference in
  tests/verify_estimators.py, and the outside replication that raised the
  objection.

**Every wrong version produced a plausible coefficient, reconciled every
count, and passed a green gate with 116 tests behind it.** None of the
repository's eleven checks can see a mislabelled column or an unconverged
projection; what saw both was a second implementation, written the same day
for a different purpose. That is the argument for workstream 1 stated as
evidence rather than as a principle, and it is the reason the two-way path now
carries a planted-truth case that recovers a known slope under both effects to
1e-9.

**The rebuttal is recorded too.** An industry x month effect over 46 industries
is a strong control, and if the network operates BY moving whole global sectors
then absorbing sector removes the mechanism rather than the confound. That
argument is real. It is also a different paper - a claim about the network
moving sectors, not about the network adding something GIVEN sector, which is
the question in this repository's own title.

### 11. Two coefficients printed side by side, and the test that was never run

The headline sentence of five revisions was *the customer channel is real and
the supplier channel is not, and that asymmetry is the finding.* The evidence
offered for it was `foi_do` at t 5.26 printed next to `foi_up` at t 1.37.

**A difference between a significant coefficient and an insignificant one is
not a significant difference.** The test the sentence needs is on
b_do - b_up, and it had never been run - not in any revision, not in any
artefact, not in any scratch file. What made this hard to see is that the
number was *nearly* there: two coefficients, two standard errors, printed in
adjacent rows of the same table. A reader who wanted to difference them could,
and would get the wrong answer, because the two are estimated on the same rows
and their monthly betas are correlated - so the standard error of the
difference is not recoverable from the two marginal ones.

The construction that is right is cheap: take the difference INSIDE each
monthly cross-section, then treat the resulting series exactly as
Fama-MacBeth treats any other - mean it, and give it a Newey-West standard
error at the same bandwidth. Whatever the two channels share month to month
cancels before the time-series average, so the correlation is handled rather
than assumed away.

`channel_contrasts` is now a field in every artefact
`estimate_l1_given_l0.py` writes, and check [11] requires it of every
specification, which is six new matrix cells. Across the six specifications
the repository reports, plus the Brazil-excluded diagnostic:

    no fixed effect                              +0.0125   t 0.43
    country x month                              +0.0350   t 1.53
    country x month, with dom and fsi            +0.0236   t 0.90
    stale-price screen 0.25                      +0.0132   t 0.44
    country x month, stale-price screen 0.25     +0.0302   t 1.24
    country x month + industry x month           +0.0403   t 1.58
    country x month, Brazil excluded             +0.0381   t 1.68

**Not one of them reaches 1.96.** The asymmetry the study led with is not
distinguishable from zero anywhere.

What that costs is a sentence, not a result: `foi_do` still predicts under the
country effect and `foi_up` still does not, and those two statements stand on
their own t-statistics. What falls is the claim that the CONTRAST is the
finding, and every mechanism story told to explain the contrast - an order
book visible to a firm before it is visible in its price, a cost base less so.
Those were explanations for something the data cannot resolve.

**And the null is not a result either.** With a standard error near 0.023 this
design would fail to detect a true difference of 0.03 more often than not, so
"the channels are the same" is no better supported than "they differ". The
honest form of the finding is that the study never had the evidence for the
sentence it led with. DEF-099.

### 12. Is any of it just a crisis? - and the module that made section 11's own mistake

A referee's next question after the two-way effect is whether the surviving
coefficient is a stress effect: linkage weights that identify nothing except
which cells fell together in a few bad months. `by_period` cannot answer it -
its blocks are 107, 120 and 120 months and each contains a crisis.

`src/study/crisis_conditioning.py` runs two splits.

**Pre-observable.** Months are ranked by the cross-sectional dispersion of
cell returns in the PREVIOUS month. Nothing about the ranking's VALUE uses the
future, though its quintile BOUNDARIES are full-sample order statistics, which
is stated in the artefact rather than glossed.

**Hindsight.** Five named windows - Asia 1997-98, the dot-com bust, the GFC,
the euro sovereign episode, COVID; 104 of 347 months - are deleted and the
estimate recomputed.

#### And then this module made section 11's mistake, four days later

The first version printed a quintile table and a crisis table and drew its
conclusions BY READING THEM. It wrote, in a document whose previous section is
about exactly this, that "the effect does not scale with stress" - a failure
to reject stated as a null - and it compared Q5 against Q1, and crisis months
against calm ones, without ever differencing them.

**Both of those turned out to matter.** Differenced properly, under the
country effect:

    Q5 minus Q1                        +0.0760   t 2.05   [+0.0033, +0.1487]
    crisis minus calm                  +0.0581   t 2.22   [+0.0068, +0.1094]
    slope per s.d. of dispersion       +0.0079   t 0.78   [-0.0121, +0.0280]

The first two are significant. The prose had said the opposite, on the
strength of the third - which is a LINEAR slope through a relation that is not
monotone (Q2 is as high as Q5), and which therefore finds nothing where a
contrast of the extremes finds something. Every comparison in the module is
now a regression on a dummy with the standard error OF THE DIFFERENCE, and
every one reports its 95% interval.

**And the interval is the point.** The slope's is [-0.012, +0.028] per
standard deviation; Q1 to Q5 spans 2.44 standard deviations, so it admits
stress-scaling up to +0.068 - larger than the entire pooled coefficient of
+0.0636. **This design cannot distinguish "no stress effect" from "all of it
is stress."** Section 11 supplied a power calculation for its own null and
this section had supplied none, which is how the sentence got written.

#### The confound the repository had already found and did not connect

`break_test.json` locates a structural break in THE SAME monthly beta series
at 2016-02, mean 0.0867 before and 0.0116 after. **Ninety-nine of the 104
named crisis months fall before it.** A full-sample crisis contrast is
therefore substantially a contrast between the two eras the break test
already found. With a post-break indicator in the regression the crisis
premium falls from +0.0581 (t 2.22) to **+0.0349 (t 1.21)** and stops being
significant; the dispersion slope falls from +0.0079 to +0.0035.

An early draft of this section also claimed that "nothing else in the
repository had been pointed at WHEN the effect works". `break_test.py` is
precisely that instrument, on precisely this series, and its result is a
headline artefact. The sentence was wrong, and it is the reason the confound
went unnoticed for the length of a draft: a false claim that no prior work
existed is a claim not to go looking. The module now READS the break month out
of `break_test.json` rather than hard-coding it, and refuses to run if that
artefact is absent.

#### What the section concludes

Under the country effect the coefficient is genuinely larger inside the named
crises, and most of that is WHEN the crises fell rather than THAT they were
crises. Under the two-way effect nothing is significant: not the slope, not
Q5-Q1, not the crisis contrast, and not the coefficient itself outside the
windows (+0.0090, t 0.54). The `foi_up` control - a variant this module
advertised and the first version never ran - is null in every cell of both
tables.

The crisis objection is **not sustained on this evidence and not refuted by
it.** That is a worse answer than either side would like and it is the one the
data supports.

#### Two estimator details

**Calendar distance, not array distance.** The subsets have holes: the
excluding-crisis series has five splice points and the Q5-vs-Q1 subset is two
scattered quintiles. An ordinary HAC pairs observations at array distance L,
so across a splice it treats months years apart as adjacent and puts their
product in the lag-1 autocovariance. Every estimator here pairs by calendar
distance, reduces to the ordinary one on a series with no holes, and asserts
exactly that against `est.newey_west` on the pooled series before reporting
anything. It moves the excluding-crises t from 3.29 to 3.33 and the quintile
t-statistics by up to 0.36.

The first draft justified this by saying a quintile's months are scattered so
widely that almost no pair is within three months of another. **That was
false, and measured it is obviously false**: stressed months cluster in time,
Q5 holds 115 pairs within three months against Q3's 56, including an unbroken
run through 1998. The count is now computed per bin and written into the
artefact instead of being asserted in a docstring.

**A guard that was doing nothing.** The first version asserted that the mean
of the monthly betas equalled the fit's reported coefficient, under a comment
claiming this caught DEF-099's wrong-column defect. It cannot: `coefs[i].mean`
IS `betas[:, i].mean()` by construction, so the assertion holds for every
column and would pass just as happily on the wrong one. The guard that
actually catches it is on the column's NAME, and that is what is there now.
The old one is kept as a second check on the STANDARD ERROR, where it compares
two genuinely different implementations - and it is described as that.

### 13. "76 of 77 caught" was a traceback, seventy-six times

This is the worst finding of the round, and it is about the instrument rather
than the study.

`tests/mutation_sweep.py --target gate` deletes each `fail()` site in
`check_repo.py` in turn and asks whether `--self-test` notices. One full
self-test per site is about six minutes; at 77 sites that is eight hours,
which is a measurement nobody waits for. Section 6 of this entry records the
fix: run only the deleted rule's OWN check, via `--self-test-check`, and
verify the shortcut against the full suite on six real sites before reporting
anything.

**`--self-test-check` crashed on every value it was ever given.** The filter
was

    cases = [c for c in cases if c["fn"].__name__ == only_check]

and one case wraps its check in `functools.partial(check_script_hashes,
update=True)`. A partial has no `__name__`. So the list comprehension raised
`AttributeError` on the first case it reached, for every check name, and the
process exited 1.

The sweep reads any non-zero exit as *the suite noticed the deletion.*

So every one of the 76 owned sites was scored "caught" by a run that had
executed no planted case at all. The single site reported deletable was the
one `fail()` outside any `check_*` function, which takes the full-suite path
and therefore actually ran. **"76 of 77 caught, 1 deletable, 0 not measured"
was a traceback seventy-six times and one real measurement.**

#### Why three separate guards did not see it

**The equivalence guard compares return codes.** It runs six real sites both
ways and refuses to sweep if the fast and slow verdicts disagree. Both paths
were crashing - the fast one on the filter, the slow one not at all, but the
slow one genuinely catches those deletions, so both were non-zero. A crash and
a catch are the same integer. It printed "agreed on all 6" every time.

**The exit-2 rule was aimed one inch to the left.** Section 6 already
established that a check with no planted case must not be scored as caught,
and gave that state exit 2 for exactly this reason - the comment on that line
says "It printed 77 of 77 once before this line said 2." The rule is right.
It sits BELOW the crash, so it never executed.

**The crash detector, once written, was inert.** The first version of the fix
tested `"Traceback" in out`, where `out` came from a `_run` helper returning
`r.stdout`. A Python traceback goes to **stderr**. The guard against the crash
could not see the crash. That is the third instrument in this section that
looked like it was working.

#### What it took to find

Running the flag by hand, once, on a check whose self-test cases had just been
extended. Nothing in the repository does that: `--self-test-check` exists to
be called BY the sweep, the sweep swallows its output, and the only signal
that reaches a human is an integer that a crash and a success both satisfy.
Six audit rounds, four rule-deletion sweeps and a documented equivalence check
had passed over it.

#### What the first honest sweep then said

**72 of 86 caught, 14 DELETABLE, 0 NOT MEASURED, 0 crashed** - against a
claimed 76 of 77 with 1 deletable. Ten of the fourteen are the environment,
toolchain and roster-authoring paths the case list names one by one. The other
four were all in **check [11]**, added earlier in this same round: every rule
that fires when an artefact the roster NAMES has gone missing - a
COVERAGE_DIAGNOSTIC entry, a specification's own artefact, a cross-artefact
checked against every specification, and an exemption whose specification has
gone. Half of the newest check's rules, unexercised, under a headline that
said nothing was unmeasured.

Four cases were written against them and the gate re-swept: **76 of 86 caught,
10 DELETABLE, 0 NOT MEASURED, 0 CRASHED.** The ten are exactly the roster
`check_repo.py` carries - seven environment paths, one summary line whose
per-file counterpart is tested, and two guards against a mistake in the
`DOCUMENTED_NUMBERS` roster itself, which lives in that file and so cannot be
planted into a copied tree. Nothing in the gate is untested for any other
reason, and that sentence is now a measurement rather than the third
consecutive round's assertion of it.

#### And a fifth misreport, on the first run after the fix

The sweep attributes each `fail()` site to the nearest enclosing `check_*`
function and runs `--self-test-check <that name>`. The nine cases written for
`check_documented_numbers` were registered against `check_inventory` - the
function that CALLS it - so the shortcut found no case for them and returned
exit 2, NOT MEASURED, while the full suite caught the deletion. **The
equivalence guard refused to report, and it was right.**

That guard had existed since the shortcut did and had never fired, because
until the crash was fixed every disagreement it might have found was two
identical non-zero exits. Its first act after the repair was to catch a real
one. All twelve checks were then audited for the same shape: every check that
owns a `fail()` site now has at least one case registered against the function
that owns it, and the audit is a dozen lines of `tokenize` that anyone can
re-run.

#### The fix, in three parts

1. `_check_name()` reads `__name__` through a `partial`, so the filter works.
2. `_run` returns stdout AND stderr, so a traceback is visible to anything
   looking for one.
3. A crashed run returns a distinct state. It is reported as CRASHED, counted
   as NOT MEASURED, and the sweep now exits non-zero rather than printing a
   number. The equivalence guard additionally refuses to proceed if any of its
   twelve verification runs crashed, because two crashes agreeing is not an
   equivalence.

#### What it means for every gate number this repository has published

The rule-deletion figure since the shortcut was introduced measured nothing.
Everything else stands: the gate itself ran, `--self-test` in its full form
ran, the 116 tests ran, the 39-mutation sweep of the test suite ran, and the
estimator verification ran. What was not measured is **how much of the gate's
own rule set the self-test actually covers.** The re-measured figure is in
README under The validation gate, and it comes from the command rather than
from prose.

**The pattern is now four for four.** Every time this repository has built an
instrument to measure a control, the instrument has misreported the control:
comments counted as rules (DEF-090), a positional cut hiding seven rules
(DEF-098), exit 1 read as a catch (section 6), and now a crash read as a
catch. Three of those four were introduced by the round that fixed the
previous one. The honest reading is not that the sweep is unreliable - it is
that **code which measures a control is code, and nothing was measuring it.**

### 14. Every number in README, against the artefact it came from

The audits in sections 7 and 10 read the document for argument. This one read
it for arithmetic: every coefficient, t-statistic, p-value, count and
percentage in README.md, located against the artefact field that should carry
it. It is the cheapest audit this repository has ever run and it found the
worst documentation defect in it.

#### The break-test table had been reporting the pre-correction p-values

Section 2 of this entry records that `break_pvalue` was block-bootstrapping
the raw coefficient series - a null that contained the break it was testing
for - and that fixing it moved the sup-Wald p **from 0.057 to 0.024**. That
paragraph is in README. So is this table, two sections above it:

    | all cells        | 9.32 | 0.055 | ...
    | core cells       | 8.61 | 0.056 | ...
    | shuffled control | 4.53 | 0.283 | ...
    | foi_up control   | 5.35 | 0.285 | ...

followed by the sentence **"sup-Wald does not reject at 0.055 and 0.056."**

The artefact says 0.024 and 0.034. It rejects at 5% on both series. And the
quoted 0.055 and 0.056 are not even the unimposed p-values the fix superseded
(0.057 and 0.063) - they are from a run older than that. The shuffled control
is worse: its sup-W statistic is quoted as 4.53 against an artefact value of
1.46, and its p as 0.283 against 0.835. Not one cell of that row is right.

**So README stated a conclusion in one section and refuted it in another, and
the version that stood was the wrong one** - a table with a bolded verdict
under it, in the middle of the results, contradicted by an artefact in the
same repository and by the same document three pages later.

Eleven checks, 116 tests, a 39-mutation sweep, a rule-deletion sweep, six
document audits and three code audits went past it. Check [11] required
`tests/foi_do, all cells/p` to be present and numeric - it was - and **nothing
asked what the document said about it.**

#### And five more of the same kind

| claim | README said | artefact says |
|---|---|---|
| two-way `foi_do`, quoted in the L0/L1 blockquote | 0.018, t 0.92 | 0.0243, t 1.73 |
| raw significant in the Romano-Wolf family | 21 of 46 | 20 of 46 |
| `--self-test` planted violations | eighty-three | 89 |
| `fail()` sites in the gate | 77 | 83 |
| rules check [11] added | seven | eight |
| specifications where pooled `foi_up` is insignificant | "all four - 1.6, 1.4, 1.4, 1.0" | five: 1.6, 1.4, 1.4, 1.4, 1.0 |

The first is the same withdrawn number section 10 was written to withdraw,
still standing four sections from its own correction. The last is a list that
silently dropped a member when a sixth specification was added - it reads as a
complete enumeration and is not one.

#### The fix, and why it is not "be more careful"

DEF-055 established the principle for exactly this failure: *a number that must
be hand-maintained will drift, and the answer is not to be more careful -
either stop writing it down or make it checkable.* Check [8] implemented that
for the inventory paragraph and for nothing else, and everything above is
outside its regex.

`DOCUMENTED_NUMBERS` is the roster: (document, pattern with one capture group,
artefact, path, description, decimal places). Check [8] now reads **19**
numbers out of README's prose and compares each to its artefact field -
integers exactly, decimals rounded to the places the prose prints, so "0.024"
and 0.0239880059970015 are the same claim and "0.055" is not. The path
language is check [11]'s resolver, not a second one.

Three properties matter and each is a planted self-test case:

* a value that drifts **fails** - the ordinary case;
* a claim **reworded** into a shape the pattern cannot read fails, rather than
  dropping out of the count. That is how REV-012's inventory claim stopped
  being checked while still reading as a claim, and it is the failure mode a
  roster of regexes is most exposed to;
* a **decimal** case, because rounding to the printed precision is its own
  code path and the integer plant does not exercise it.

Twelve cases now exercise check [8], against six before this round.

#### What it does not cover

Nineteen numbers is not every number in README, and five are outside it
because no artefact carries them at all: the stale-price screen's drop count,
the singleton share of linkage WEIGHT (the artefact carries a singleton
count), two of the forensic pass's Brazil figures, the point-in-time survey's
percentages, and the outside replication in the "three implementations agree"
sentence, which is not in this repository. All five are now named in README
itself, under *The gate is green, and it says what it still cannot check* -
listed rather than quietly rostered, because **an audit that reports only what
it fixed teaches a reader that the rest was checked.** Extending the roster to
them means having the modules write the numbers out first, which is a larger
change than this round should make on its way to a publish.

### 15. The three repairs, reviewed, and what the review found in them

Sections 11 to 14 were written in an afternoon. Each one was then read by an
audit pointed at the repair rather than at the thing repaired, which is the
step this repository skipped for four rounds and which found something every
time it was taken.

**A guard that could not fire.** `check_documented_numbers` - the whole answer
to section 14 - called `int(cur)` on whatever the artefact held. An artefact
field holding `NaN`, `Infinity`, a string, or a list did not produce a
finding: it raised, and a raise inside check [8] takes checks [9], [10] and
[11] down with it and prints no findings list at all. The check written to
stop a document drifting away from an artefact would have been *removed from
service* by an artefact going strange. It uses `_reportable` now - check
[11]'s own predicate for "is this a value a reader can use" - which was in
this file the whole time.

**And a guard that was too permissive in the other direction.** `int(cur)`
also accepted `false` as 0, the string `"20"` as 20, and truncated 20.7 to 20.
So a field whose TYPE had changed satisfied a prose claim about a number, and
a fractional value satisfied a whole-number one. Both are now findings, and
both have planted cases.

**Rounding.** Python rounds half to even; a person writing prose rounds half
up. `round(3.125, 2)` is 3.12, so a README reading 3.13 - correct by every
convention a human uses - was reported as drift by the check whose entire
purpose is to report real drift. The comparison is now against the interval
the printed digits denote, half a unit in the last place, which accepts either
convention and rejects everything else.

**A skip that printed FAIL.** Section 1 of this entry records that
`verify_estimators.py` was given three states - PASS, FAIL and SKIP - because
"a leg that could not run must not be a PASS". That fix was applied to the
CROSS-CHECK loop, which was the only loop where a leg could skip. Section 11's
work then added a known-answer leg that CAN skip: the statsmodels HAC
comparison. On a machine without statsmodels it printed FAIL, was counted as a
failure, exited 1, and wrote an artefact saying 18 passing and 1 failing
against a README that says 20 and 0 - which check [8] would then have failed
on, correctly, for the wrong reason. **The same defect, in the same file, one
loop up, four days after it was fixed.**

**A test whose power was seed luck.** The new case asserting that the
calendar-distance HAC DIFFERS from the ordinary one on a gapped series cut one
five-year hole in an MA(1) and compared. The two differ by six cross-splice
products of observations sixty months apart - independent, so the difference
is a mean-zero random quantity with no floor under it. It passed at 1.7e-3 on
the shipped seed and fails at 1.15e-7 on seed 1003722, and adding any case
above it re-rolls the draw. It is deterministic now: keep every sixth month
and alternate the values, so no two kept months are within the bandwidth. The
calendar-distance estimator must then equal the lag-0 i.i.d. error EXACTLY,
and the ordinary one reads the alternation as a lag-1 correlation of -1 and
does not. Both halves are exact arithmetic on a fixed input.

**Two degenerate paths in the new module.** `--quintiles 1` made the top bin
the bottom bin and wrote a "Q5 minus Q1" contrast of exactly zero into the
artefact as a measurement; `--quintiles 0` died inside numpy with a message
about sections. And three lines read `["t"]` off a `summarise` result that is
`None` when one side of the crisis split is empty. Neither is reachable on the
committed panel. Both fail with a sentence now.

**What the pattern is.** Six defects, in three pieces of code written to fix
six other defects, found by pointing an audit at the fix. Four of the six are
the SAME defect as the one being fixed, one file or one loop away: a skip that
prints FAIL, a guard that crashes instead of reporting, a number quoted
without a check, a test that measures nothing. **The rate at which repairs
introduce defects of the class they repair is the thing this repository has
never measured, and on this round's evidence it is not low.**

### 16. Two sentences judged against a threshold the file does not use

The fourth audit of this round re-read README for arithmetic a second time,
after thirty-odd edits, and found two conclusions that were false against the
threshold the document uses everywhere else.

    "Both channels are insignificant in 2015-2024 under every
     specification tried ... 0.037 at t = 1.97, a hair short of the line"

    "the customer channel lands on the two-sigma line and does not
     clear it - t = 1.9999"

The artefacts say 1.9736 and 1.99988. Both **clear 1.96**, which is the
threshold the headline uses ("below 1.96 pooled"), the multiplicity module
uses, the estimator's own significance stars use, and the bandwidth sweep
records as its critical value. Both sentences are true only against 2.0, which
appears nowhere else as a threshold and was never stated as one.

Neither changes a headline: the first is a subsample of a channel the study
reports as dead after 2014 and the second is the weak-control row of a
robustness table whose strong-control row clears at 3.2. What they change is
whether the document can be read as consistent, and the answer was no - it
drew the line in two places, in the same file, without saying so in either.

The threshold is now stated once, at the top, and the two passages say what
they used to say and why it was wrong. Every other "clears t = 2" claim in the
file was re-counted against 1.96 and the counts are unchanged - the six
1996-2004 upstream estimates are 2.56 to 2.72, and the lag-2 set is 2.05 to
2.23 against one at 1.63 - so this was two sentences, not a convention.

**Why no instrument caught it.** Check [8] compares a number in prose to a
number in an artefact. Both of these numbers were correct. What was wrong was
the *word* attached to them, and there is no check in this repository - and no
obvious one to write - that reads "a hair short of the line" and asks which
line. It was found by a reader with the artefact open, which is the method the
first six rounds used and which this round had been treating as exhausted.

### 17. The confound aligned with the treatment, tested at last - and it ran backwards

DEF-062 named currency as "a confound aligned with the treatment" and recorded
that the switch had been built "where it can be switched and compared". That
sentence has been in this log through four revisions. It was half true.

`build_cell_returns.py --numeraire local` was written in REV-006 and works: it
reads `ret_local` instead of `ret_usd` and writes
`portfolio_month__numeraire=local.csv.gz`. **Nothing downstream could read
it.** `build_network_signal.py` and `estimate_l1_given_l0.py` both opened the
default panel at a module-level constant with no CLI route to anything else.
So the repository carried, for four rounds, a documented sensitivity that
could be *run* and could not be *compared* - and the log said it could.

#### Why it is the alternative that matters most

Everything is in USD. A cell's OWN country's FX move is absorbed exactly by
the country x month effect: every cell in a country shares a currency, so the
group mean removes it. What is not absorbed is the LAGGED FX moves of a cell's
PARTNER countries - and `foi_do(t-1)` is a linkage-weighted average of foreign
cells' returns, each carrying its own currency against the dollar. Customer
mixes differ across industries inside a country, so that basket differs across
cells within a country-month and survives the fixed effect.

A pure FX-exposure story therefore predicts a positive `foi_do` with no
production-network content whatever, and predicts the down-versus-up direction
too, since a firm invoices in its customers' currency. It is the one
alternative that reproduces the study's finding exactly.

#### The trap, and the module that exists for it

The local panel is not the USD panel with the currency removed. A firm with no
`ret_local` is dropped, so it holds 508,118 cell-months against 509,938, and
the estimable rows differ again after listwise deletion on the signal. Running
the two side by side and subtracting confounds the numeraire with the sample -
the same trap `same_sample_decomposition.py` was written for, one variable
along.

`src/study/numeraire_comparison.py` intersects the two keyed builds and
re-estimates both on the shared rows. On 330,514 cell-months:

    country x month                USD  +0.0605 (t 5.02)
                                 local  +0.0679 (t 5.37)    +12.2%

    country x month + industry x month
                                   USD  +0.0223 (t 1.62)
                                 local  +0.0306 (t 2.16)    +37.2%

#### The confound runs backwards

Stripping the currency makes the coefficient **larger** under both controls -
by more than a third under the two-way effect. Whatever `foi_do` measures, the
partner-currency basket inside it was adding variance that does not predict.
It was noise, not signal, and the alternative aligned with the treatment is
not merely absent: it was working against the result.

**And it moves the headline.** In dollars the two-way estimate is 1.62 on the
shared rows and 1.73 on the full one - below 1.96, which is what four
revisions of this file have said. In local currency it is 2.16, above. The
bandwidth sweep says that is not a lag artefact: local runs 2.09 to 2.18
across all seven bandwidths, dollar 1.63 to 1.79, and the two ranges do not
overlap anywhere on the grid.

So the study's answer to its own question is no longer "no". It is **not
resolved at the 5% level, and what it turns on is a measurement choice nobody
had varied.** That is a worse headline to write and a better one to publish: a
paper reporting only the dollar number would have been reporting a choice as a
finding, and it would have been this paper until today.

#### What was added, and what it cost the rest of the repository

Both local specifications went into `SPECS` in `nw_lag_sweep.py` rather than
into its diagnostic roster, because a t of 2.16 twenty hundredths above the
threshold is the *most* bandwidth-sensitive claim in the file, not the least.
That widened the multiplicity family from 384 to 512 tests at F5; the primary
still clears Holm there at 6.9e-05. Check [11] gained 39 cells - the two
specifications' full matrices plus seven repository quantities from the
comparison - taking the gate from 132 to 171.

**Deliberately NOT rostered: the full-sample rows.** They are in the artefact,
next to the shared-sample ones, and subtracting them is the exact mistake the
module exists to prevent. A coverage cell is an invitation to quote, so the
pair that means something is the pair that is required.

#### The flag is a numeraire, not a path

`--numeraire {usd,local}` on both downstream modules, resolving the same
variant path through the same `provenance.variant_data_path` the builder
writes with. A `--portfolio <path>` argument would have been fewer lines and
worse: it would let a run read anything while recording a result named as
though it had read the panel, and it would make a local-currency panel beside
a USD signal a plausible typo. One flag cannot produce that mixture. The
default path is byte-for-byte unchanged, which is asserted rather than assumed
- both rebuilt panels hash to the committed values (`040f2e14...`,
`e02dbc01...`).

### 18. 388 MB that cannot answer the question it was fetched for

REV-002 downloaded 388 MB of Hoberg-Phillips TNIC to test the standard
alternative to a production-network result: that the linkage weights proxy for
PRODUCT-MARKET SIMILARITY. It sat in `results/manifest_raw_tnic.csv` for
eleven revisions and **no module read a byte of it**. The defect log recorded
it as fetched. It never recorded that nothing had used it.

#### The measurement that comes before the estimate

TNIC scores similarity between firms from the text of their 10-K product
descriptions, so it sees firms that file 10-Ks: US registrants. `foi_do` is by
construction the FOREIGN, cross-industry channel - cells in a different
country AND a different industry. `src/study/tnic_horse_race.py` measures the
overlap first, and refuses to call a race decisive if it is negligible:

    study firms with a cell                      56,941
    of those, visible to TNIC-3                  13,230   (23.2%)
    of those, United States                      12,875   (97.3%)
    TNIC density, mean over the 48 US cells       60.3%
    TNIC density, mean over 2,126 other cells      1.20%

**Those five rows were computed on the wrong denominator until REV-014**, and
read 15,398 (27.0%), 14,987, 70.3% and 1.15% over 2,090 cells. TNIC-3 spans
1989-2023 and carries a self-pair for every firm in every year; the first
version built its covered set from EVERY gvkey ANYWHERE in the file,
self-pairs included, and compared it to a panel that starts in 1996. That
counts firms TNIC saw only outside the study window and firms it never paired
with anyone - and it moves coverage UP, which is the direction that makes the
instrument look more capable of answering the question than it is. The set is
now built from gvkeys appearing in a NON-SELF pair in a year the study uses:
19,162 distinct gvkeys in the file, 16,214 on that basis.

A second defect travelled with it. The per-cell TNIC density that gates
`tnic_lag` was computed once, from the LAST year of the file, and applied to
every month - a whole-sample statistic deciding whether a 1998 cell-month was
admissible, which is look-ahead of exactly the kind this repository measured
and reported for the static industry classification. Density is now computed
PER YEAR and each month is gated on its own year's value.

And every TNIC cell-pair, classified the way `foi_do` classifies its own:

    same country, cross industry                  66.7%
    cross country, SAME industry                  29.8%
    cross country, cross industry                  3.5%   <- the only kind
                                                             foi_do uses

**Three and a half per cent.** A horse race against `foi_do` would be a race
against a control that is empty on 96.5% of the weight the signal is built
from. `can_test_foi_do: false` is a field in the artefact, computed against a
threshold in the module, not a sentence someone wrote.

#### The race it can run, and what that race says

On the cells where TNIC coverage is real - 46 in the median month, 335 months,
essentially the 48 US cells - the module builds `tnic_lag`, the
similarity-weighted lagged return of a cell's rivals, and runs it in the same
cross-section on the SAME 15,644 cell-months with and without:

    without tnic_lag       foi_do  +0.1130 (t 2.65)
    with tnic_lag          foi_do  +0.1121 (t 2.57)
                         tnic_lag  +0.0548 (t 2.02)
    foi_do change, same rows                 -0.8%

The similarity signal is REAL - significant on its own - and takes eight
tenths of one per cent from the customer channel. Halving the coverage bar to
10% admits 1,956 more cell-months and gives the same answer for `foi_do`,
-0.4%; `tnic_lag` itself drops to +0.0436 (t 1.62) there. A similarity signal
measured on cells where fewer of the firms are visible being weaker is what
should happen, and it is reported rather than presented as a second finding.

#### Why this is a finding and not a caveat

The tempting write-up is "TNIC does not subsume the customer effect", full
stop. That sentence would be true of the test that was run and false as an
answer to the objection, because the objection is about the FOREIGN links and
the test is on US cells. The honest statement has two halves and needs both:
**on the only cells where product similarity can be measured, controlling for
it does not move the coefficient; and on the foreign links that carry the
result, no database in this repository can measure similarity at all.**

A referee who asks for TNIC gets that answer, with the coverage table, rather
than a number that looks like a rebuttal.

#### Two smaller things it forced

**Check [2] caught the artefact's shape.** The first version wrote thirty
identifier-like keys at the top level, which is what a committed vendor field
dictionary looks like, and the vendor-bytes rule flagged it - correctly, since
it cannot tell a roster of column names from a roster of parameters by
looking. The fix was to nest the artefact, not to write an exemption. An
exemption would have been one more place the rule does not apply, and a rule
with enough exemptions stops being a rule.

**The one-year lag is not decoration.** A TNIC snapshot for year Y is built
from 10-Ks filed during Y. Applying it to months in Y would let a December
filing inform a January return - a look-ahead of exactly the kind this
repository measured and reported for the static industry classification. The
default is Y-1 and `--tnic-lag` carries it.

### 19. A robustness check that did not remove what it said it removed

Section 9 of this entry found Brazilian capitalisations wrong by a factor of
order 100 before 2016-06, and the round closed by adding the sensitivity a
reader would ask for: `--exclude-country BRA`. The headline moved from 0.0636
(t 5.26) to 0.0646 (t 5.33), and that pair has been quoted ever since as the
answer to the defect.

**The flag does not reach the channel the defect flows through.** Section 9's
own disclosure says the error "inflates the VALUE-WEIGHTED industry control".
`--exclude-country` filters `cell` and `country` in the estimator. It cannot
filter `industry`: those portfolios are pooled ACROSS countries inside
`build_cell_returns.py` and arrive as one number per industry-month, with no
country left in them to remove. So under `--country-fe`, where `industry_lag`
is a regressor, the Brazil-excluded run carried Brazilian weights in its
sector control the whole time.

Four revisions quoted that run as the defect's sensitivity. Nothing caught it,
because nothing in this repository checks that a flag reaches everything its
name implies - and the flag's name implies rather a lot.

The estimator now prints the gap when the flag is used and records
`exclusion.reaches` and `exclusion.leaves` in the artefact - nested, because
three sibling keys would have taken it one past check [2]'s roster-shape
limit.

**And the first version of those fields repeated the mistake they were added
to disclose.** Under `--industry-fe` they said the exclusion was complete,
on the ground that `L0_PREFIX[(True, True)]` is `["own_lag"]` and the design
therefore carries no `industry_lag` for the defect to enter. That ground is
sound and the conclusion does not follow from it, because the industry control
is not the only place an excluded country survives.

`--exclude-country` filters the **left-hand side**. `foi_up` and `foi_do` come
from `network_signal.csv.gz`, which `build_network_signal.py` writes once over
the whole panel and which has **no exclusion flag at all**. Every surviving
cell's linked return sources from the excluded country's cells, in every
specification, under every flag this module accepts. Excluding Brazil takes
Brazilian cells out of the dependent variable and leaves Brazilian returns
inside the regressor the study is about.

That is not a small residue here, and the measurement below is what says so:
the defect is **not uniform within Brazil**, so it does not cancel inside a
value-weighted cell average - which is exactly the average that produces the
`ret_vw` of every Brazilian source cell feeding `foi_do`. The sensitivity
answers *does the result survive when the damaged cells stop being explained?*
It does. It does not answer *do the damaged cells matter as sources?*, and no
flag in the estimator can ask it; that test is an exclusion inside the signal
build, which is not implemented and is not claimed.

`exclusion.leaves` now carries the signal entry **unconditionally**, and the
comment above it says why. The version that emitted `[]` under `--industry-fe`
was read by the gate and certified as a disclosure - which is what a
disclosure check does when the field it reads is written by the same belief it
exists to test. Two rounds after the flag's reach was found short, the
disclosure of that shortfall was itself short, in the same direction, for the
same reason: the author asked whether the sentence was true of the controls
and did not ask whether it was true of the regressor. See REV-014.

#### The measurement that changed the design of the fix

The obvious repair is to rescale Brazilian capitalisations by the offending
factor and rebuild. Measuring first showed that would be wrong. Brazil's share
of world capitalisation does not sit flat and then step: it runs 73.9% in
1996-06, 84.6% at the 1997-07 peak, 58.5% in 2000, 54.7% in 2005, 23.8% in
2010, 5.3% in 2015-06, and 0.83% in 2016-05 before settling near 0.7%.

A constant units error gives a flat inflated share. A DECLINING one is a
defect in a shrinking subset of securities, cleaned up finally in 2016-06 -
which means the error is not uniform within the country, which means it does
NOT cancel inside a value-weighted cell average, and which means a single
scale factor would repair some firms and corrupt others.

So the repair was abandoned in favour of a test that needs no model of the
defect at all.

#### Equal weights, which had never once been estimated

`build_cell_returns.py` has written `ret_ew` beside `ret_vw` since REV-001 and
`--weighting ew` has been an estimator flag for as long. **No run had ever
used it.** Equal weights are immune to every capitalisation defect in the
panel simultaneously - the Brazilian units error, the 3,708 cap-return
identity violations, the tiny per-firm caps.

REV-013 ran that test and published it, and **the run was not the test.**

#### The arm that was half value-weighted

`--weighting ew` selected `ret_ew` for the LEFT-HAND SIDE. The regressor came
from `network_signal.csv.gz`, whose source returns are VALUE-WEIGHTED, because
the estimator resolved its input paths from the numeraire alone. So the
equal-weighted arm regressed an equal-weighted dependent variable on a
value-weighted signal, and README published it as evidence the result "uses no
capitalisation" - a sentence with capitalisation on the right-hand side of
every regression it describes.

`build_network_signal.py` takes `--weighting` and routes its output through
`provenance.variant_data_path`, the same function the estimator uses. The file
the test needed had been buildable for as long as the flag had existed, by a
one-word command, and nothing asked for it. The comment above the path
resolution asserted that one flag could not produce a panel/signal mixture. It
was true of the flag the comment was about and false of the one beside it.

The signal was built (`network_signal__weighting=ew.csv.gz`, 1,086,312
cell-months) and both arms re-estimated with equal weights on BOTH sides:

    foi_do                     country x month    + industry x month
      value-weighted            +0.0636 (5.26)      +0.0243 (1.73)
      equal-weighted, BOTH      +0.0375 (3.04)      +0.0109 (0.78)
      equal-weighted, WITHDRAWN +0.0512 (4.41)      +0.0214 (1.58)
      Brazil excluded           +0.0646 (5.33)      +0.0265 (1.87)
      local currency            +0.0679 (5.37)      +0.0306 (2.16)

**The defective run was flattering the result, and by a wide margin.** With
capitalisation gone from both sides the country-effect coefficient loses 41%
of its size and the two-way estimate goes to 0.0109 (t 0.78) - not a boundary
case. The perturbation is like-for-like and not a change of sample: 330,668
against 330,667 observations under the country effect, 332,193 against
332,192 under the two-way one.

#### What the drop does and does not establish

Two readings survive it, and this study separates neither.

The first is that value weights load the result onto large firms and the
capitalisation-free estimate is the honest one, in which case the two-way
column was never significant and REV-013's version of this table said it was
by accident.

The second is errors-in-variables. The equal-weighted signal is a noisier
measurement of the same network - small firms trade less synchronously and
carry more idiosyncratic return - and classical measurement error in a
regressor attenuates its coefficient toward zero while RAISING that
regressor's observed variance. Cross-sectional dispersion of `foi_do` moves
from 0.02061 value-weighted to 0.02127 equal-weighted, which is the direction
attenuation predicts, so the dispersion figure is evidence for neither
reading. Treating the whole gap as classical noise gives a reliability ratio
near 0.94 and would move 0.0636 to about 0.0597 - roughly a seventh of the
observed fall - but that arithmetic assumes the two signals are one object
measured twice. They are not. Equal weights are a different estimand.

One contrast is worth putting beside it, because it is what stops "the
dispersion moved, so it is attenuation" from being a general excuse. The
LOCAL-CURRENCY signal's dispersion falls - 0.02061 in dollars to 0.01924 in
local currency - while its coefficient RISES. Less spread and a bigger
coefficient is the opposite of what adding noise to a regressor does, so the
currency perturbation reads as a confound removed and the weighting one does
not read as anything yet. Both figures are `signal_dispersion` fields in their
artefacts, added in this round precisely so this comparison is not two numbers
copied off a console.

The honest statement is that removing capitalisation from both sides costs the
result most of its two-way significance, that some of that cost MAY be
mechanical, and that nothing here decomposes it.

#### What it does to the straddle

REV-013 wrote that four perturbations of the two-way estimate landed within
0.6 of each other, two on each side of 1.96. On the corrected arm they run
0.78, 1.73, 1.87, 2.16 - a spread of 1.4. The conclusion is unchanged and
better supported: the question is not resolved at the 5% level, and the two
measurement choices nobody had varied - the numeraire and the weighting - move
it in OPPOSITE directions, which is the shape of an unresolved question rather
than of a robust one.

**One coefficient still moves qualitatively and is reported rather than
buried.** `foi_up` is insignificant throughout under value weights (t 1.37
under the country effect) and reaches +0.0347 (t 2.20) equal-weighted. A
supplier channel visible only when large firms stop dominating the average is
a different claim from this study's, it rests on one specification, and the
two-way column puts `foi_up` at -0.0161 (t -0.89). It is in README with those
three qualifications attached.

#### And the arm was reproducible by no runner

`run_study.ps1` had no equal-weighted step. The numbers were quoted in README
and APPENDIX and produced by a command a reader would have had to guess -
which is DEF-089, the defect this file logged one round earlier against the
headline specification itself and closed by adding the step. It recurred
within the same round, against the section written to answer the defect the
previous one found. Three steps now run it: the signal build and both arms.

### What this round says about the rate

Four consecutive rounds have written that the rate at which auditing this
repository finds defects has not fallen. This round cannot say that, and it
cannot say the opposite either, because **it did not ask the previous
question.** Six rounds of reading found what reading finds. The instruments
built here found what reading cannot: a null that was not the null, a premise
nobody had measured, a free parameter under every t-statistic, and a family
nobody had counted.

And then §9 found something none of them could: a market capitalisation that
is wrong by two orders of magnitude and had passed every control in the
repository, because every control asks whether what is *written* is true and
none of them asks whether a *number* is possible.

And §11 and §12 found two more of a third kind: not a wrong number, but a
CLAIM WITH NO TEST UNDER IT. The asymmetry between the two channels was the
study's stated finding for five revisions and had never been tested; whether
the effect is a crisis effect is the second question any referee asks and had
never been asked. Both were answered in an afternoon once someone thought to
run them, and both moved what the study says.

And section 13 found one of a fourth kind, which is the one that should
worry a reader most: a MEASUREMENT THAT WAS NOT HAPPENING. The rule-deletion
sweep reported "76 of 77 caught" out of a traceback, for as long as its own
speed optimisation had existed, past an equivalence guard designed to catch
exactly that.

And section 17 found the last of the untested claims, the one this log had
been describing as testable for four revisions: the currency confound. It was
not merely untested - it was UNRUNNABLE, because the switch that existed had
nothing downstream that could read what it wrote. Testing it moved the study's
headline.

And section 18 found the last absence, which had been sitting in the manifest
since REV-002: 388 MB of TNIC, fetched to answer the product-similarity
objection, read by nothing for eleven revisions - and, when finally read,
unable to answer it, because 96.5% of its weight falls on pairs `foi_do` is
not built from.

And section 19 found the last kind: a ROBUSTNESS CHECK THAT WAS NOT ONE. The
Brazil exclusion had been quoted for four revisions as the answer to a defect
it did not remove from the channel the defect travels down, and the flag that
would have removed it cannot, by the shape of the data it is given.

Four of those findings were defects in the science, one was a defect in the
data, three were absences - one of them 388 MB nobody had opened, one an
estimator flag never once used - three were untested claims, one of them
unrunnable for four rounds, one was an instrument reporting a measurement it had never
taken, and six more were in the repairs themselves, found only because section
15 pointed an audit at the repairs rather than at the code they repaired. The honest summary is
that the old instrument had stopped returning much and every new one returned
immediately — which says nothing about how many defects remain, only that the
ones still there are of a kind nothing here has been pointed at yet.

The candidates the next round should take, in order: the identification
questions the referee raised and this round did not answer — a local-currency
run (`build_cell_returns.py --numeraire local` exists and no committed
artefact uses it, while the defect log's own DEF-062 calls currency "a
confound aligned with the treatment"), the TNIC horse race that PROPOSAL.md
designates as L3 and that nothing reads, and conditioning on crisis state;
the drivers on a machine that is not this one,
which remains untested because every runner here is PowerShell and every run
this round was Linux; and the vendor extract behind §9, because this round
disclosed the Brazilian capitalisation defect and bounded its consequence
without fixing it, and a disclosed defect is a defect.

**The gate, re-measured.** With the blind spot gone the enumeration is 77
sites, and the rule-deletion sweep over the finished round reported **76
caught, 1 deletable, 0 NOT MEASURED** - against REV-012's 61 of 69 with 8
deletable.

**Every number in that sentence is wrong, and section 13 is why.** The
shortcut that made the sweep affordable crashed on every invocation and the
sweep read the crash as a catch, so 76 of those 77 verdicts were tracebacks.
The first measurement that actually ran is **72 of 86 caught, 14 deletable, 0
NOT MEASURED, 0 crashed**, and four of the fourteen were rules of check [11]
that nothing exercised. Cases were written for them and the gate re-swept. The
paragraph is left standing with its correction attached rather than rewritten,
because a round that deletes the claim it got wrong teaches a reader nothing
about how to read the ones it did not.

**And an instrument this round broke and had to fix, inside the round.** The
rule-deletion sweep runs one full `--self-test` per deleted rule, six minutes
each; at 77 sites that is eight hours, which is a measurement nobody would
wait for, which is the state DEF-088 through DEF-094 are about. It was made
affordable by restricting each run to the deleted rule's own check - every
self-test case runs exactly one check function, so this is semantics-preserving
- and the shortcut is verified against the full suite on six real sites before
the sweep reports anything.

The first version of that shortcut exited 1 when no case exercised the named
check. The sweep reads a non-zero exit as *the suite noticed*, so every rule of
a check with no planted case was reported as caught by a suite that had run
nothing, and the summary printed **77 of 77 caught**. A check reported as
coverage that cannot fail — the exact defect this file was rewritten to end —
reintroduced by the optimisation that made measuring it possible. It exits 2
now and the sweep reports those sites as NOT MEASURED.

That is the third time in this repository's history that an instrument built to
measure coverage has misreported it, and the second time inside the round that
built the instrument. The pattern is worth naming: **the code that measures a
control is not itself measured by anything**, and it is written under the same
time pressure as the thing it measures.

And one methodological note for whoever runs that round. Four of this round's
six instruments found something on their first query — the second
implementation, the imposed null, the bandwidth sweep and the forensic pass.
That is not a statement about how careful the previous rounds were. It is a
statement about how strongly correlated their instruments are with each other:
six readers reading the same object find the same class of thing, and the
marginal value of the seventh reader is near zero while the marginal value of
the first *different* instrument is enormous. The next round should be judged
on how unlike its predecessors it is, not on how thorough it is.

---

## REV-014 / DEF-100 — the round that audited its own repairs, and found that three of them published claims their code did not support

REV-013 ran six new instruments, found what they found, and wrote the findings
up. This round pointed an audit at **that round's repairs** rather than at the
code they repaired — the discipline REV-013 §15 introduced and applied to six
of its own fixes. Applied to all of them, it found **eleven** defects, four of
which invalidated a claim already published and three of which were the *same*
defect the repair had just closed, one variable along.

Fixing those eleven then produced six more; looking at a working TREE rather
than at the repository produced one that no round had been in a position to see
(§6); and running the gate on the OTHER MACHINE produced one more that the
container could not have produced at all (§7). They are in this entry too,
because a round about defects in repairs that hid the defects in its own
repairs would be worth nothing: a panel path corrected into one that cannot
exist (§2), three inside check [12] (§5), a variable shadowing a helper so that
the new rule crashed on exactly the path where it fires (§5), and two stale
hand-maintained counts (§8). **Nineteen in all, and the split between them is
the finding**:

> A repair is written by the person who has just understood the defect, which
> is the worst moment to notice that the same defect is one column over. Of
> the nineteen, twelve were introduced by the fix for something else. The last
> two were invisible to a gate that has run clean for six rounds — one because
> it lived on the machine the gate was not run on, and one because the gate had
> never been run on that machine at all.

None of the six was found by reading. Every one was found by running the thing
or by its own planted test case — which is the argument for the whole apparatus
and, this round, the only argument that survived contact.

### 1. The equal-weighted arm was not equal-weighted

REV-013 §19 closed with "the assumption-free test is to stop using
capitalisation at all", ran `--weighting ew`, and published +0.0512 (t 4.41)
and +0.0214 (t 1.58) as the answer.

`--weighting ew` selected `ret_ew` for the **left-hand side**. The regressor
came from `network_signal.csv.gz`, whose source returns are value-weighted,
because the estimator resolved its input paths from the numeraire alone. The
arm regressed an equal-weighted dependent variable on a value-weighted signal,
and README called it proof the result "uses no capitalisation" while
capitalisation sat on the right-hand side of every regression in it.

The comment above that path resolution said, in as many words, that one flag
could not produce a panel/signal mixture. It was true of `--numeraire`, which
the comment was about, and false of `--weighting`, which was declared four
lines below it. `build_network_signal.py` has taken `--weighting` since
REV-001 and routes its output through the same `variant_data_path`; the file
the test needed had always been one command away.

Rebuilt (`network_signal__weighting=ew.csv.gz`, 1,086,312 cell-months) and
re-estimated on both sides:

    foi_do                     country x month    + industry x month
      value-weighted            +0.0636 (5.26)      +0.0243 (1.73)
      equal-weighted, BOTH      +0.0375 (3.04)      +0.0109 (0.78)
      equal-weighted, WITHDRAWN +0.0512 (4.41)      +0.0214 (1.58)

**The defective run was flattering the result.** Removing capitalisation from
both sides costs 41% of the country-effect coefficient and takes the two-way
estimate to t 0.78. The perturbation is like-for-like — 330,668 against
330,667 observations, and 332,193 against 332,192 — so this is the weighting
and not the sample.

Two readings survive and this study separates neither: value weights loading
the result onto large firms, or classical errors-in-variables attenuating a
noisier equal-weighted regressor. Cross-sectional dispersion of `foi_do` moves
from 0.02061 to 0.02127, which is the direction attenuation predicts, so it
adjudicates nothing. Section 19 of REV-013 is corrected in place, with what it
said.

### 2. And the repair for it over-corrected into a file that cannot exist

Keying **both** inputs on the union of `--numeraire` and `--weighting` — the
obvious fix — made the estimator ask for
`portfolio_month__weighting=ew.csv.gz` and print
`build_cell_returns.py --weighting ew` as the way to produce it. That module
has no `--weighting` flag and never has: it writes `ret_vw` and `ret_ew` as
two **columns of one panel**, and `--weighting` selects a column. The fix for
an over-narrow key was an impossible one, and the instruction it printed named
a flag argparse would have rejected — DEF-069 exactly, committed by the repair
for DEF-100.

It was caught by running it. Nothing in this repository would have caught it
by reading, and the first version of this entry was drafted before the run.

### 3. `--exclude-country` never reached the regressor, and the disclosure of that said it did

REV-013 §19 found the Brazil exclusion did not reach `industry_lag` and added
`exclusion.reaches` / `exclusion.leaves` to say so. Under `--industry-fe` the
fields said the exclusion was **complete**, reasoning correctly that the
two-way design carries no `industry_lag`.

It reasoned about the controls and not about the regressor. `foi_up` and
`foi_do` are read from a network file built once over the whole panel by a
module with no exclusion flag, so every excluded cell remains a **source** in
every surviving cell's signal, in every specification, under every flag the
estimator accepts. Excluding Brazil takes Brazilian cells out of the dependent
variable and leaves Brazilian returns inside the thing being tested — and
REV-013's own measurement says that residue is not negligible, because the
capitalisation defect is **not uniform within Brazil** and therefore does not
cancel inside the value-weighted cell average that produces each Brazilian
source return.

`exclusion.leaves` now carries the signal entry unconditionally. The version
that emitted `[]` under `--industry-fe` was read by check [11] and certified as
a disclosure — which is what a disclosure check does when the field it reads is
written by the same belief it exists to test.

### 4. TNIC coverage was measured against the wrong population, and its density gate looked ahead

Two defects in the module written to measure whether TNIC could answer the
product-similarity objection:

The covered-firm set counted **every gvkey anywhere in the file**, self-pairs
included, across TNIC-3's 1989–2023 span, against a study that runs 1996–2024.
That admits firms seen only outside the window and firms never paired with
anyone, and it moves coverage **up** — the direction that makes the instrument
look more capable than it is. Rebuilt from gvkeys in a non-self pair in a year
the study uses: 19,162 distinct gvkeys in the file, **16,214** on that basis,
and the study-firm overlap falls from 15,398 (27.0%) to **13,230 (23.2%)**,
with mean US cell density from 70.3% to **60.3%**.

The per-cell density that gates `tnic_lag` was computed once from the file's
**last** year and applied to every month — a whole-sample statistic deciding
whether a 1998 cell-month was admissible. That is look-ahead of exactly the
kind this repository measured and reported for the static industry
classification, reintroduced by the module written to close an objection.
Density is now computed per year and each month gated on its own year's value.

The decisive number is unchanged: **3.50%** of TNIC pair weight is
cross-country *and* cross-industry, so `can_test_foi_do` is still false and the
conclusion of REV-013 §18 stands. What changed is that the coverage table under
it is now true.

### 5. Three artefacts a reader could not regenerate — and the check that ends the class

DEF-089 is "a number this repository reports that following this repository
cannot produce". REV-013 logged it against the headline specification, closed
it by adding a step to `run_study.ps1`, and wrote a paragraph about how the
defect had survived four hours of being the study's own headline.

This round found **three more instances**, all in the sections written to
answer the previous round: the equal-weighted signal, both equal-weighted
arms, and the Brazil-excluded two-way variant — every one quoted in README,
every one rostered in COVERAGE_REPO, none produced by any step in any runner.

Three instances in one round is not an oversight. It is a missing instrument,
and the response to a missing instrument is not a fourth careful reading.

**Check [12] compares the artefacts on disk to the commands the runners
contain.** It needs no second implementation of `variant_tag`, because the
artefact already knows what produced it: `_provenance.script` names the module
and `variant` records exactly the arguments that were not at their defaults,
which is the same pair a runner line carries. An artefact whose pair matches no
command is a number a reader cannot reproduce. Three planted violations — a
deleted step, a step whose arguments drifted off the artefact it is quoted for,
and a stale exemption — are registered against it and caught.

The sweep on the tree that ships is **80 of 90 caught, 10 deletable, 0 NOT
MEASURED, 0 crashed** — the five rules this round added all caught, the
deletable list unchanged from REV-013's (seven environment paths, one summary line, two
guards against a mistake in the `DOCUMENTED_NUMBERS` roster, which lives in
`check_repo.py` and so cannot be planted into a copied tree).

Its stated limits, because a green line that is read as more than it is becomes
the next defect: it does not check that a command SUCCEEDS, that the ordering
is right, or that the artefact on disk actually came from that command rather
than from a hand-typed one. And ten artefacts record no producing script at
all, so it cannot see them; the check **names them** on every run rather than
counting them, because "10 not checked" printed as a number is how a hole stays
findable only by someone who goes looking.

Three defects inside that check, none of them found by reading it.

`os.path.basename` splits on the platform separator only, so every
Windows-spelled path in a .ps1 came back whole on Linux and matched nothing —
a check that passed everything, and one whose verdict would have differed
between the Windows machine this repository is developed on and the container
it was written in.

An alternation with the `$var` branch first matched the three letters `src` in
every literal `python src/.../MODULE` line, silently unseeing the commands the
check exists to find.

And a local variable named `rel`, inside a function that calls the
module-level `rel()` helper, which made that name a free variable unassigned
until the line binding it. The resulting `NameError` fires on exactly one
path: the one where the duplicate-basename rule has something to report. **A
check that crashes only when it finds something** is the shape of the sweep
defect this repository spent a round on, reproduced in eight lines of new code
by the round that documented it. Its own self-test case found it — which is
what those exist for, and the argument for one case per rule rather than one
per check.

### 6. A directory full of vendor bytes, in the tree, not ignored, on one machine only

This repository has one constraint harder than every other: **no vendor bytes
are ever committed.** OECD's terms and WRDS's forbid redistribution, `data/` is
git-ignored, check [2] refuses anything vendor-shaped or oversized outside it,
and the raw archives reach the repository only as hashes in a manifest.

Moving a 388 MB TNIC archive and 600 MB of OECD zips between the two machines
this work happens on means splitting them, and the pieces landed in a
`_chunks/` directory at the repository root. Forty-seven files, twenty
megabytes each, **no extension**, and `_chunks/` was not in `.gitignore`.
`git init && git add .` in that working tree — the next command this repository
is going to see — would have staged the OECD ICIO tables and the
Hoberg-Phillips TNIC file into a public repository.

Three things about how it survived are worth more than the fix.

**It was invisible to the gate that would have caught it.** The pieces are
oversized, so check [2] flags them on sight; it had simply never been run on
the tree that had them. The directory existed on one machine and the checks
ran on the other, and a control that is not run on the tree that has the
problem is not a control. Every green line this round printed was true of a
tree without a `_chunks/` in it.

**The extension was the part that would have failed.** `VENDOR_EXT` is a list
of suffixes. `ewsig_03` has none. What caught it in the end was the size rule,
which is the least specific rule check [2] owns — the vendor-recognition rules
this repository is proudest of would all have passed it.

**And the fix exposed a bigger hole than the defect.** Adding `_chunks/` to
`.gitignore` is one line. But `data/`, `logs/` and `_to_delete/` are skipped by
`candidate_files` OUTRIGHT — the scan does not walk them — and that skip is
only safe while git is also ignoring them. Those two halves live in different
files. If `data/` ever left `.gitignore`, the scan would still skip it and git
would happily commit 3 GB of WRDS extracts, with the gate green. Nothing
checked that. Check [2] now requires every directory it skips for that reason
to be named in `.gitignore`, with a planted case that deletes the `data/` line
and asserts the failure.

The chunks are in `_to_delete/chunks_rev014/` where the repository's convention
puts vendor bytes awaiting removal by hand.

### 7. The rule that asked the wrong disk, found by running the gate on the other one

Everything above was found in a container. §6 ended by saying that a control
not run on the tree with the problem is not a control. The gate was then run on
the Windows machine this repository is actually developed on, and it failed
three checks in a way the container **could not have produced**.

    FAIL  network_signal.json: input 2011-2015_SML.zip matches MORE THAN ONE
          file under data/, so the recorded digest could be verified against
          the wrong one - and this un-verifies the input silently.

`2011-2015_SML.zip` is a filename the OECD uses in **both** the 2023 and the
2025 ICIO edition. The Windows machine holds both, because
`edition_revision.py` compares them. The container holds only 2025.

**The rule that should have prevented this already existed, and REV-012 wrote
it for this exact filename.** `provenance.record` promotes a colliding
basename to a repo-relative path, and its collision test is

    is this basename unique under `data/`?

That is a question about the machine the artefact is **written** on. Check [9]
asks it of the machine the artefact is **read** on. The container answered
"unique", wrote the bare name, and its gate went green; the Windows gate found
two candidates for that name and could verify neither, in three committed
artefacts.

**A rule can be correct, tested, load-bearing, and asking about the wrong
environment.** REV-012's entry for this defect ends "the test is now *is this
basename unique under `data/`*, which is the question the reader of the block
actually has." It is not. It is the question the WRITER has. The two coincide
on one machine and this repository has never had one machine.

The rule is now a property of the input and of nothing else: **every file
under `data/raw/` is keyed by its repo-relative path, always.** Raw files are
vendor files - the OECD and WRDS choose their names, and they are versioned by
DIRECTORY (`icio/2023/`, `icio/2025/`) rather than by filename, so a basename
is not an identity for them on any machine. Derived files keep the bare name;
this repository generates those and puts the variant tag in them.

Five artefacts were rebuilt to carry paths: the three network signals and both
TNIC races. One was not. `return_panel.json` records 39 raw WRDS extracts by
basename and regenerating it needs an entitlement, so it keeps them - correct
while those names do not collide, and named here rather than left in a mixed
state nobody wrote down.

#### And the test that would have caught it, which is not a gate check

Check [9] caught this, and check [9] runs on the artefact. What was missing is
a test on the WRITER - the keying rule itself - and `tests/test_provenance.py`
is now that: five cases, no data needed. Case 4 is the regression test for
this defect and states it without reference to ICIO at all:

> record the same input twice, once with a colliding sibling on disk and once
> without, and assert **the key is the same both times**.

Against the REV-012 rule that case fails with `alone ['2011-2015_SML.zip']`
against `with a colliding sibling ['data/raw/icio/2025/2011-2015_SML.zip']` -
one input, two identities, decided by a neighbouring directory. Three of the
five fail against the old rule and all five pass against the new one, which is
the only evidence that any of them is a test rather than a description.

The fix was verified against a reproduction rather than argued for: a fixture
`data/raw/icio/2023/2011-2015_SML.zip` in the container reproduced all three
failures exactly, and reproduced a fourth that is the fix working -
`icio_revision_bound.json`, which already keyed that input by path, resolved it
unambiguously and correctly reported the fixture's contents as a mismatch.

### 8. The smaller ones, two of which this entry created

**A contradiction inside one comment block.** The estimator's exclusion
disclosure ended one paragraph with "there the exclusion IS complete" and began
the next with the reason that is false. Both were written in the same edit.

**Nine prose numbers bound to their artefacts.** The equal-weighted table, the
`foi_up` equal-weighted t, and five TNIC coverage and race figures are now
DOCUMENTED_NUMBERS entries. Both blocks were prose quoting an artefact, both
were wrong, and COVERAGE_REPO had required the underlying fields to *exist*
while nothing asked what README said they were — DEF-099's shape, one table
along.

**Eleven more prose numbers rostered on top of those nine**, because writing
this entry produced two of the exact defect it is about. The dispersion pair
that decides whether the equal-weighted fall could be attenuation was read off
a printed table and typed in - by the round whose subject is claims a
repository's code does not support - and the currency section quoted one
`n_common` for two regimes that used different row counts. `signal_dispersion`
is an artefact field now and each regime's own `usd_same_obs` is quoted.
README's list of "numbers that come from a run, not from an artefact" went to
seven for about an hour and is back to five.

**Two hand-maintained counts stale the moment a variant appeared.** PROPOSAL
said `results/variants/` held 16 files and the by-file total was 56; adding
one artefact made both wrong. The count that check [8] reads was right the
whole time. The two it cannot see are gone from the file rather than
corrected, on this repository's own rule.

**A stray word from another language** in the first draft of the corrected
README paragraph, caught by a non-ASCII sweep of all three documents rather
than by reading. Recorded because it is the class of error that survives
proofreading indefinitely and dies instantly to a mechanical pass.

### What this round says about the rate

REV-013 wrote that its new instruments each found something on their first
query, and that the next round should be judged on how *unlike* its
predecessors it is. This round was unlike them in three ways, and each
one paid. It audited the **repairs** rather than the code: eleven findings,
four of them invalidating published claims. It looked at a working **tree**
rather than at the repository: one more, and the one that would have published
vendor bytes. And it ran the gate on the **other machine**: one more still, of
a kind no amount of care in the container could have reached. Repairing the
eleven produced six more.

The uncomfortable reading, and the honest one: **the defect rate in repairs is
higher than the defect rate in the code they repair, and this round is its own
evidence twice over.** Eleven findings were REV-013's repairs, made in the days
after REV-013 had understood what it was fixing. Six were REV-014's, made in
the hours after REV-014 had written that down. The recurring shape is the fixed
defect reappearing one variable along — the industry control repaired and the
regressor forgotten, the numeraire key widened and the panel made impossible,
the coverage denominator counted and the year filter forgotten, the dispersion
argument written and its numbers typed in.

Nothing here measures how many remain. What can be said is narrower and more
useful: **this repository has never once run an audit that found nothing**, the
instrument that found the most this round was the cheapest to build, and the
class of defect it is pointed at — *the repair* — had gone unexamined for
thirteen revisions.

And one thing that is cheaper than any instrument here and was never done:
**run the gate on both machines.** Thirteen revisions of controls, ninety
`fail()` sites, a hundred and one planted violations, a rule-deletion sweep —
and the last two findings of this round came from typing `.\check.ps1` on the
laptop instead of in the container. A control has an environment as well as a
subject, and this repository had been measuring only the subject.

The candidates for the next round, stated so they can be checked against what
that round actually does: the ten artefacts check [12] cannot see, because they
record no producing script; an exclusion inside `build_network_signal.py`,
which is the only thing that would let the Brazil sensitivity reach the
coefficient the study reports; and every remaining rule that reads the disk it
is running on rather than a property of the thing it is checking — §7 found one
and there is no reason to think it is the only one.
