# Requirements for the open-source adapters

Who this is for: whoever implements the open-source side (OpenCode). This note
states what to build and how it will be accepted. It does not prescribe code.
The contract itself is in [README.md](README.md) and
`analytical-evidence.schema.json`.

## Shared acceptance criteria (every adapter)

1. Output passes `python conformance.py <bundle>` with exit status 0, checked by
   a test in the producing repository against at least one real fixture.
2. **No new runtime dependency** on a sibling package. Vendor this directory
   (schema, checker, examples) as test data, pinned to a contract version; do
   not import MSMCP from ChromaMCP or MassFlow, or the reverse, to emit a
   bundle. `jsonschema` is a test dependency only.
3. Units come from the producer's own unit field or file accession. Never infer
   a unit from a field name. When the unit is not known, write `unknown`.
4. A value the producer did not compute is `null` with a `missing_reason`,
   never `0`, `NaN` or an empty string.
5. Byte-identical output for identical inputs once `volatile` is excluded; add
   a test that runs the adapter twice and compares `content_digest`.
6. Do not rename existing tool outputs or change their schemas. The adapter is
   an additional, optional export.
7. No claim vocabulary in producer-scoped semantic identifiers, statuses,
   reasons or field names (the checker enforces the defined list); external or
   native identifiers are opaque and exempt. No combined verdict across domains.
   Structural lineage must satisfy the contract's evidence-binding checks, which
   are not scientific validation.

## MSMCP: producer adapter (this repository)

Scope: export `Provenance` and `SourceRef` from `extract_chromatograms` (first)
as one bundle: one `acquisition` per `SourceRef`, one `calculation` with
`operation` `msmcp.extract_chromatograms`, `parameters` as run (targets,
tolerance and tolerance unit, MS levels, retention-time range).

- `extract_chromatograms` already overrides the general 64 MiB digest budget
  with `DEFAULT_POLICY.max_file_size_bytes`, requires a complete source digest,
  refuses extraction when complete identity cannot be established, and rechecks
  source stat identity after extraction. Map its existing `source.digest`
  `"sha256:<hex>"` to
  `{"algorithm": "sha256", "scope": "content", "hex": "<hex>"}`; do not
  implement a new general-purpose hashing subsystem. Other MSMCP provenance
  paths using the default `file_digest` limit may still lack a digest above
  64 MiB; they must not be emitted as an acquisition unless a complete digest
  is obtained or the export is refused with a clear error. Never emit a path in
  place of a digest.
- Use the structured extraction output: source format/reader backend/size,
  `native_scan_ids`, `scan_indices`, `scan_ordinals`, `source_spectrum_indices`,
  retention times in minutes, acquisition coverage/representation/polarity
  counts, `extraction_parameters`, `completeness`, `missing_observations`,
  `warnings` and reader/producer provenance. This is the verified field map for
  `extract_chromatograms`.
- Spectrum references use portable acquisition-scoped `native_id` (or the
  bound `observation_id`/scan arrays), never the process-local
  `ptr:spectrum:` handle.
- Retention times are minutes (`retention_times_min`); write `min`, not `s`.
- Probe/calculation lineage must list the source acquisition in calculation
  inputs; any finding subject acquisition must be reachable transitively from
  its cited calculations, and an `observation_id` must bind to subject
  acquisition identity/native id.
- Out of scope: `search_library` scores until MassFlow's side is decided (see
  below).

Done when: a test exports a bundle from an mzML fixture such as
`tests/data/acquisition/yeast.mzML`, it conforms, and a second run gives the same `content_digest`.

## ChromaMCP: producer adapter

Build on `examples/consume_trend_qc.py` (branch `qualify/m1-baseline`), which
already keeps the two domains apart.

Preserve ChromaMCP's existing analytical responsibilities, trend/sequence
metrics, formula ids (`SOURCES.md`) and outputs. Do not modify ChromaMCP in
this contract revision.

- Trend observations become `historical_statistical_control` findings; the
  status values (`in-control`, `outside-control`, `not-evaluated`) and rule ids
  (`individuals_moving_range_3sigma`, `run_8_same_side`,
  `least_squares_drift_slope`) pass through unchanged into `status` and
  `reasons`.
- Per-metric `verdict` (`pass`, `flag`, `not-evaluated`) becomes a
  `method_acceptance` finding with `criteria` from the record's `Criteria`
  (id, plus a labelled digest from its `sha256`; a version where one exists).
  Control limits and acceptance windows go in `criteria.limits` or
  `parameters`, never in `uncertainty`.
- `InputFile.sha256` (bare hex) becomes a labelled content digest; the record
  has no size, so add `size_bytes` from the file at export time. **Remaining
  source-size binding requirement:** a content digest without verified source
  size/identity must not be presented as complete acquisition identity.
- **Portable observation references:** `ptr:chrom:` handles never appear in a
  bundle; use a portable observation reference bound to a subject acquisition
  id or native identifier.
- **Deterministic bundle export:** identical inputs must produce identical
  bytes outside `volatile` and identical `content_digest`; include a repeated
  export test.
- `timestamp_utc` goes in `volatile`; retention times stay in minutes with unit
  `min`; peak area keeps its `<intensity unit>·min` unit (`unknown·min` when the
  intensity unit is not known).

Done when: the trend and sequence fixture outputs each export to a conforming
bundle, one observation that is both `outside-control` and `pass` yields two
findings (not one), source size is bound, no `ptr:` handle appears, and a
repeated export yields the same `content_digest`.

## MassFlow: no change by default

MassFlow 1.0's scope is frozen, and its `AGENTS.md` rules out new interfaces
without owner authorisation. A bundle export would be a new interface, so it is
**not requested** here.

Until the owner decides otherwise, consumers map MassFlow's existing outputs
themselves:

Verified against authorized MassFlow source at `main` `052ec45`
(`src/MassFlow/workflow.py::_path_digest`, `_build_run_provenance`): file inputs
hash file contents (`"file:<hex>"`), while directory inputs hash sorted relative
paths and file sizes only (`"directory:<hex>"`), not contents.

- `run_provenance.json` (`schema_version` 2) gives the calculation:
  `massflow_version`, `git_sha`, `lockfile_digest_sha256`,
  `effective_config`, `config_digest_sha256`, `engine`, `search_semantics`,
  `decoy_seed`. `run_started_at` goes in `volatile`.
- `input_file_hashes` entries `"file:<hex>"` become content digests.
  `"directory:<hex>"` entries are **directory-manifest digests** over relative
  names and sizes only; record them as external inputs with
  `scope: "path_size_manifest"` and never as acquisitions. They do not detect
  same-size content changes and do not provide strong acquisition identity.
- `reference_library_sha256` becomes an external input with role
  `reference_library`, interpreted together with `reference_library_kind`:
  `kind: "file"` is a file-content SHA-256 (strong content identity);
  `kind: "directory"` is only a path-size manifest digest and is **not** strong
  reference-library identity despite the field name `sha256`; per-file content
  digests are required for strong library identity.
- Remaining MassFlow gaps: `run_provenance.json` is run-level only; it lacks
  per-row/per-observation calculation input/output lineage and does not record
  the actual reader identity (`backend` is the storage backend). Result rows may
  be mapped to `spectral_similarity` findings with similarity scores
  `calibration_status: not_applicable` and q-values `estimated_uncalibrated`,
  but those lineage and reader-provenance gaps remain explicit limitations.
- Do not modify MassFlow in this contract revision.

If the owner later authorises a MassFlow export, the same acceptance criteria
apply, and per-file content digests for directory inputs should come first.

## MassPilot: independent consumer only

Preserve MassPilot as a potential independent consumer. Do not access, inspect,
transmit or modify proprietary MassPilot source code or private datasets in
this contract work. Its review states, if it later consumes the contract,
belong in declared `x-<vendor>.<name>` extension domains.

## Coordination

- Contract changes land here first, as a minor version with new examples, before
  any adapter relies on them.
- Do not fork the schema into a producer repository; vendor a pinned copy.
- Downstream private consumers record their own review states through
  `x-<vendor>.<name>` extension domains; nothing private belongs in this
  directory.
