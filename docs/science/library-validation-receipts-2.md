# Content-bound library validation receipts — issue #2

Date: 2026-12-18. Baseline: `origin/main`
`ef7efd1952cda40be3345bb36221ffdc46c4992f` (published `1.1.0` plus the
post-release evidence commit). Status: **owner selected cached receipt + optional
strict preflight on 2026-12-18; implementation integrated into the local,
unreleased `1.2.0` candidate (`release/final-consolidation-1.2.0`); not merged
to `main` or published.**

## Objective and acceptance discrepancy

The published `1.1.0` implementation validates library path/size/root and parses
only the first record in `search_library` before dispatch. Corruption later in
a text library or a malformed later SQLite row can therefore surface as a failed
background job rather than a pre-dispatch tool error. The literal issue #2
criterion says a malformed library raises before dispatch "matching the query
path" without distinguishing first-record from whole-library validation.

The trade-off is material: in `1.1.0::validate()` this full parse does not
happen pre-dispatch; `describe()` and `iter_spectra()` later parse the whole
library inside the background job. A strict implementation that parses every
spectrum synchronously would make dispatch latency O(library) and add another
full parse pass unless validation is cached or coupled to the scan. This
prototype does **not** silently redefine that criterion; it makes the cost,
coverage and invalidation conditions explicit so an owner can choose strict,
cached, deferred, or job-state semantics deliberately.

## Alternatives considered

| Alternative | Immediate dispatch? | Stale-validation protection | Cost / limitation |
|---|---|---|---|
| Synchronous full preflight (`mode="strict"`) | No: waits for a complete parse | Content digest before/after validation; cached receipt binds exact bytes | Exact literal pre-dispatch criterion; cold latency O(library). Good optional strict mode |
| Validation receipt stored at registration/indexing | Yes after first registration | Content SHA-256 + size + format + parser id/version; recomputed content hash on lookup | First use still has cold parse; needs cache lifecycle and invalidation |
| Cached validation keyed to content + parser version | Yes after cold validation | Cache hit only when current bytes, parser version and format match; malformed/symlink entries treated as miss | Requires content-hash pass (cheap I/O, no parse) on every lookup |
| Invalidate on content change | Yes after revalidation or miss | Any byte change changes digest; receipt miss; `receipt_is_current` post-scan recheck catches mutation after lookups | TOCTOU between lookup and scan must be handled by post-scan/current-fd check |
| Optional strict preflight | Caller chooses `strict` | Same content-bound receipt | Preserves immediate mode for interactive search; strict mode for batch/registration |
| Asynchronous validation with job-state semantics | Yes | Job must report `pending_validation` / typed failure state and must not claim pre-dispatch validation | Needs production executor job protocol changes; not implemented here |

## Prototype design

`src/msmcp/library_validation.py` implements the isolation seam:

- `content_identity()` streams the complete file, compares device/inode/size/
  mtime before and after reading, and refuses a mutation during hashing.
- `ValidationReceipt` records schema version, content SHA-256, size, format,
  provider parser id, parser version, spectrum count and validation timestamp.
- `validate_and_store()` performs a full provider iteration (every record, not
  only the first), checks that the file content is unchanged before and after
  parse, and writes the receipt atomically (`tempfile` + `os.replace`) with
  directory mode `0700` and file mode `0600`.
- `prepare_dispatch()` supports `strict`, `cached` and `deferred` modes.
  `cached` rehashes current bytes and returns `validated` only for a matching
  receipt; `deferred` does not claim validation.
- Cache entries are untrusted input: symlinks, hard-linked entries, malformed
  JSON/schema and mismatched digest/format/parser fields are cache misses.
- `receipt_is_current()` rechecks the receipt after the scan to close the
  lookup-to-scan TOCTOU window; a caller must not report a current validation
  claim if it returns false.

### Threat/edge-case accounting

- **File mutation during hashing or full validation:** refused by pre/post
  inode, size and mtime checks; validated by
  `test_mutation_during_validation_is_refused`.
- **Mutation after cached lookup and before/during scan:** hashing alone cannot
  prevent a path-based reader from seeing changed bytes; `receipt_is_current()`
  must be checked after the scan (or the scanner must use the same open file
  descriptor/bytes) before presenting the validation as current.
- **Cache corruption or planted symlink:** treated as miss; no untrusted cache
  payload is accepted without schema/digest/parser equality and no symlink is
  followed or replaced.
- **Symlink libraries:** resolved through the existing `resolve_library_path`
  policy before hashing/parsing; a symlink alias to the same bytes gets the
  same content-bound receipt.
- **Concurrent access/writes:** receipts are published by atomic rename; a
  reader sees a complete old or new receipt, never a partial write. Concurrent
  validations of the same content converge to the same receipt key and
  idempotent replace.
- **Parser changes:** parser id includes format, provider class and explicit
  parser contract version (`msmcp.library.providers.v1`); bumping the version
  invalidates cached receipts.
- **Policy changes:** the caller still invokes `resolve_library_path` with the
  current `SecurityPolicy` before every lookup, so allowed-root, symlink and
  size boundaries are not cached across policy changes.

## Benchmark

`validation/library_validation_benchmark.py` generated **synthetic** minimal MSP
libraries (3 peaks/spectrum; explicitly synthetic, not experimental data) and
reported single-host measurements in
`validation/library-validation-benchmark.json`. Environment: macOS arm64,
Python 3.13.18, NumPy environment same as `msmcp 1.1.0`; peak RSS 41.2 MiB.

| Spectra | File bytes | Cold strict validate (s) | Content hash (s) | Warm cached dispatch (s) | Cold ms/spectrum |
|---:|---:|---:|---:|---:|---:|
| 1,000 | 106,890 | 0.0177 | 0.00008 | 0.00030 | 0.0177 |
| 10,000 | 1,078,890 | 0.1547 | 0.00045 | 0.00066 | 0.0155 |
| 100,000 | 10,888,890 | 1.5868 | 0.00421 | 0.00442 | 0.0159 |

Interpretation: warm validation is ~360× faster than a cold full parse at 10⁵
spectra on this synthetic minimal fixture, because it hashes bytes without
constructing spectrum objects. These timings are not a throughput guarantee:
real MassBank records are larger and the existing `1.1.0` acceptance record
measured ~0.35 ms/spectrum (~35 s at 10⁵) for the larger real MSP library.
Cold strict validation remains O(library) on real data; the receipt cache
removes repeated cold parses only when content and parser identity match.

## Tests run

- `uv run pytest tests/test_library_validation.py -q` — targeted prototype
  tests covering strict/warm/deferred modes, content mutation invalidation,
  parser-version invalidation, corrupt/symlink cache entries, late-record
  corruption, mutation during validation, post-lookup TOCTOU check, symlink
  resolution and permissions.
- `uv run ruff format --check` / `ruff check` / `mypy` on the prototype files.
- Benchmark script above.

## Implemented candidate policy (owner decision 2026-12-18)

The owner selected **cached receipt + optional strict preflight**. This branch
wires that candidate into `search_library` without merging to `main`:

- `MSMCP_LIBRARY_VALIDATION_MODE=cached` (default): compute the current content
  identity and reuse a matching receipt when present. On a cache miss, preserve
  immediate dispatch with the existing first-record probe and report validation
  status `first_record_probe` honestly in provenance/dispatch text (not a
  whole-library validation claim).
- `MSMCP_LIBRARY_VALIDATION_MODE=strict`: fully parse the library before
  dispatch, store a content-bound receipt on success, and raise a typed
  `MalformedFileError` before dispatch on any malformed record. This is the
  explicit preflight path for callers needing the literal issue #2 criterion;
  a later cached dispatch can reuse its receipt.
- `MSMCP_LIBRARY_VALIDATION_CACHE` overrides the local cache directory; the
  default is a per-user cache path and never writes to the library or repo.
  Cache receipts are local/optional, content-bound to SHA-256 + size + parser
  contract version, and never contain library contents.
- Provenance records `library_validation_mode` and `library_validation_status`
  (`full_preflight`, `cached_receipt`, `first_record_probe`, `synthetic`).
- When dispatch used a receipt, `_run_scan` rechecks `receipt_is_current()`
  after scanning and fails the job rather than representing stale validation as
  current if the library bytes changed during the scan.
- Pre-dispatch validation runs off the event loop (`asyncio.to_thread`);
  receipt cache read/write failures (for example a cache path that is a regular
  file or a read-only directory) are logged and non-fatal, so validation
  status remains truthful rather than turning a valid library into a dispatch
  failure.

Integration is present only in the local `1.2.0` candidate branch; no merge to
`main`, release or publication has occurred. The literal unconditional
whole-library pre-dispatch criterion is not claimed for the default `cached`
mode; it is provided by explicit `strict` mode and the discrepancy is explicit.
