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
7. No claim vocabulary in ids, statuses or reasons (the checker enforces the
   list), and no combined verdict across domains.

## MSMCP: producer adapter (this repository)

Scope: export `Provenance` and `SourceRef` from `extract_chromatograms` (first)
as one bundle: one `acquisition` per `SourceRef`, one `calculation` with
`operation` `msmcp.extract_chromatograms`, `parameters` as run (targets,
tolerance and tolerance unit, MS levels, retention-time range).

- `SourceRef.digest` `"sha256:<hex>"` becomes
  `{"algorithm": "sha256", "scope": "content", "hex": "<hex>"}`.
- A file with no digest (above the 64 MiB limit) is **not** an acquisition.
  Either compute a streaming digest when exporting, or refuse the export with a
  clear error. Do not emit a path in place of a digest.
- Spectrum references use `native_id`, never the `ptr:spectrum:` handle.
- Retention times are minutes (`retention_times_min`); write `min`, not `s`.
- Out of scope: `search_library` scores until MassFlow's side is decided (see
  below).

Done when: a test exports a bundle from an mzML fixture such as
`tests/data/acquisition/yeast.mzML`, it conforms, and a second run gives the same `content_digest`.

## ChromaMCP: producer adapter

Build on `examples/consume_trend_qc.py` (branch `qualify/m1-baseline`), which
already keeps the two domains apart.

- Trend observations become `historical_statistical_control` findings; the
  status values (`in-control`, `outside-control`, `not-evaluated`) and rule ids
  (`individuals_moving_range_3sigma`, `run_8_same_side`,
  `least_squares_drift_slope`) pass through unchanged into `status` and
  `reasons`.
- Per-metric `verdict` (`pass`, `flag`, `not-evaluated`) becomes a
  `method_acceptance` finding with `criteria` from the record's `Criteria`
  (id, plus a labelled digest from its `sha256`; a version where one exists). Control limits and
  acceptance windows go in `criteria.limits` or `parameters`, never in
  `uncertainty`.
- `InputFile.sha256` (bare hex) becomes a labelled content digest; the record
  has no size, so add `size_bytes` from the file at export time.
- `timestamp_utc` goes in `volatile`.
- Retention times stay in minutes with unit `min`; peak area keeps its
  `<intensity unit>·min` unit (`unknown·min` when the intensity unit is not
  known).
- `ptr:chrom:` handles never appear in a bundle.

Done when: the trend and sequence fixture outputs each export to a conforming
bundle, and one observation that is both `outside-control` and `pass` yields
two findings, not one.

## MassFlow: no change by default

MassFlow 1.0's scope is frozen, and its `AGENTS.md` rules out new interfaces
without owner authorisation. A bundle export would be a new interface, so it is
**not requested** here.

Until the owner decides otherwise, consumers map MassFlow's existing outputs
themselves:

- `run_provenance.json` (`schema_version` 2) gives the calculation:
  `massflow_version`, `git_sha`, `lockfile_digest_sha256`,
  `effective_config`, `config_digest_sha256`, `engine`, `search_semantics`,
  `decoy_seed`. `run_started_at` goes in `volatile`.
- `input_file_hashes` entries `"file:<hex>"` become content digests;
  `"directory:<hex>"` entries become external inputs with
  `scope: "path_size_manifest"` and **cannot** be acquisitions.
- `reference_library_sha256` becomes an external input with role
  `reference_library`.
- Result rows become `spectral_similarity` findings; similarity scores are
  `calibration_status: not_applicable`, q-values `estimated_uncalibrated`.

If the owner later authorises a MassFlow export, the same acceptance criteria
apply, and per-file content digests for directory inputs should come first.

## Coordination

- Contract changes land here first, as a minor version with new examples, before
  any adapter relies on them.
- Do not fork the schema into a producer repository; vendor a pinned copy.
- Downstream private consumers record their own review states through
  `x-<vendor>.<name>` extension domains; nothing private belongs in this
  directory.
