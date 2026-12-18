# Analytical evidence exchange contract, version 1 (draft revision)

A versioned JSON exchange format for the analytical evidence that MSMCP,
ChromaMCP, MassFlow and downstream consumers already produce, so that each tool
can hand evidence to another **without importing the other's package**.

This directory is self-contained: a JSON Schema, a conformance checker, fixed
canonicalization vectors, and valid and invalid examples. A producer or consumer
can vendor the directory and run the same checks. It answers the second
prerequisite in
[`docs/interop-contract.md`](../../../docs/interop-contract.md): "a versioned
exchange schema with explicit units, missingness, source identity, conversion
history and reader/scorer identity".

Status: **draft for independent contract review**. No tool emits or consumes it
yet; adapters are specified in
[OPENCODE-REQUIREMENTS.md](OPENCODE-REQUIREMENTS.md). This revision resolves six
conformance defects and clarifies version compatibility, evidence binding and
producer documentation; it does not authorize adoption or adapter work.

## What it does and does not claim

- Passing `conformance.py` means a bundle is **well formed and structurally
  internally consistent**: identifiers are unique and resolve, numeric values
  are in the supported portable domain, conversions agree, uncertainty bounds
  are coherent, calculation inputs are acyclic, findings stay inside their
  domain vocabulary, and structural lineage links findings to cited calculations
  and acquisitions.
- It does **not** mean any measurement, score or finding is scientifically
  correct, calibrated, or fit for a decision. In particular, structural lineage
  does not verify that a scientific calculation was actually performed correctly.
  The contract carries evidence; it does not judge it.
- There is no combined or overall verdict. Findings from different domains are
  kept separate on purpose (see [Findings](#findings)).

## Files

| File | Purpose |
| --- | --- |
| `analytical-evidence.schema.json` | JSON Schema draft 2020-12, `$id` `urn:janusson:analytical-evidence:1` |
| `conformance.py` | Structural (schema) and semantic checks. Standard library plus `jsonschema` only. |
| `canonicalization-vectors.json` | Fixed canonical UTF-8 byte, SHA-256 and content-digest vectors for independent implementations |
| `examples/valid/*.json` | Seven bundles that must conform: one per producer, an extension domain, missing values with uncertainty, confidence interval + transitive lineage, and claim-like external identifiers |
| `examples/invalid/*.json` | 38 bundles that must fail, one rule each |
| `examples/invalid/expected-problems.json` | The problem text each invalid bundle must produce |

Digests in the examples are SHA-256 values of placeholder strings such as
`example-only:<label>`. They do not identify real files.

## Running the checks

```bash
python contracts/analytical-evidence/v1/conformance.py bundle.json [more.json ...]
```

Exit status 0: every file conforms. 1: at least one does not (each problem is
printed as `path: location: message`). 2: usage or read error. In this
repository, `tests/test_analytical_evidence_contract.py` runs every example and
the fixed canonicalization vectors through the checker as part of `make test`.

## Version compatibility

`contract` is the constant `"analytical-evidence"`; `contract_version` is
semantic `MAJOR.MINOR.PATCH`.

- **Major:** breaking schema or semantic change. A reader accepts only its
  implemented major version and refuses all others. A major change may alter
  fields or canonicalization.
- **Minor:** additive, backward-compatible change. Writers may add optional
  fields or core vocabulary but must not add required fields or change the
  meaning of existing fields/statuses. A reader implementing major `M` and minor
  `N` accepts `M.m.p` for `m <= N`; it explicitly refuses a newer minor with an
  "unsupported minor version" problem. This keeps compatibility predictable
  instead of requiring a negotiation mechanism. New minor fields should not be
  required for existing semantics.
- **Patch:** documentation/example corrections only; no schema or semantic
  change. Readers accept any non-negative patch for a supported major/minor.
- **Unknown fields:** strict schema validation rejects unknown fields in every
  closed object; a typo is an error, not silently ignored data. Only the
  declared open maps (`parameters`, `limits`, `declared_conditions`, `volatile`,
  and free-text explanation/limitations) may carry producer-specific extra
  content. Unknown fields in a newer minor require a reader that implements
  that minor.
- **Extensions:** use a declared `x-<vendor>.<name>` finding domain with its own
  `status_vocabulary`; do not add arbitrary fields to closed core objects.
- **Digest implications:** `contract_version` is part of the canonical bundle
  and therefore of `content_digest`. Changing any version component changes the
  digest for the same content. Any change to the canonicalization profile
  requires a major version change; minor/patch releases keep the profile below.

## Numeric domain and canonicalization

The supported numeric interoperability profile is:

- JSON numbers are finite IEEE-754 binary64 values. `NaN`, `+Infinity` and
  `-Infinity` are rejected everywhere, including inside nested `parameters`,
  `volatile`, arrays and open maps.
- JSON integers must be in `[-9007199254740991, 9007199254740991]`
  (`-(2^53 - 1) .. 2^53 - 1`). Larger integers are rejected rather than rounded.
  Finite binary64 floats (including subnormals such as `5e-324` and maximum
  finite `1.7976931348623157e308`) are supported without silent rounding.
- Numeric values inside `source.value` may alternatively be strings in strict
  JSON-number syntax `^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?$`;
  the same finite-domain rules apply, and every permitted representation is
  validated equivalently.

Canonical serialization for `content_digest` uses the **contract canonical JSON
profile** (`analytical-evidence-canonical-json-v1`): UTF-8, no insignificant
whitespace, object keys sorted by UTF-16BE code units, booleans/null unchanged,
and finite numbers laid out using RFC 8785-style shortest round-tripping decimal
formatting (negative zero serializes as `0`; exponent thresholds follow the
documented vectors). It is deterministic and independent of ambient decimal
precision or rounding context. It does **not** claim full compliance with RFC
8785 beyond the pinned profile and vectors; independent implementations should
use `canonicalization-vectors.json` as the contract's authoritative byte/digest
vectors.

`content_digest` is optional. When present it is
`{"algorithm": "sha256", "scope": "content", "hex": ...}` over the canonical
JSON of the bundle **without** `content_digest` and `volatile`. Wall-clock
timestamps, host names and run durations belong in `volatile`, so two runs of
the same calculation on the same inputs produce the same digest. The checker
recomputes the digest and rejects a stale one. Non-portable numbers are
rejected before digest computation, whether or not `content_digest` is present;
canonicalization errors are returned as conformance problems rather than
escaping as exceptions.

## Core rules

### Acquisition identity and portable spectrum references

An acquisition is identified by a **content digest of its source file**
(`scope: "content"`) plus its size and format, never by its path. The path is
informational. Within a file, a spectrum is identified by acquisition-scoped
`native_spectrum.native_id` (vendor syntax and spaces allowed) and its index,
not by a process-local handle.

Process-local handles beginning `ptr:` (case-insensitive) are refused in
producer-scoped identifiers, `native_spectrum.native_id`, `subject.observation_id`
and nested subject references. They do not satisfy portable identity. Portable
observation references are producer/observation-scoped strings; when
`subject.observation_id` is present it must bind to one of the finding's subject
`acquisition_id`s or that acquisition's `native_spectrum.native_id`. Vendor
identifier syntax is otherwise not restricted.

A digest is always a labelled object, `{"algorithm", "scope", "hex"}`.
`scope: "content"` hashes file bytes. `scope: "path_size_manifest"` hashes
relative names and sizes only (MassFlow directory digests) and does not detect
same-size content changes; it can be recorded honestly as an **external input**
but can never serve as acquisition identity.

### Evidence binding and calculation lineage

A valid identifier reference alone is not evidence that a finding was derived
from an acquisition. The contract enforces the structural relationships it can
check:

- Every `calculation` names a `producer`, `operation`, `method`, effective
  `parameters`, at least one `inputs` reference and `deterministic`.
- Calculation inputs resolve to acquisitions, earlier calculations, or external
  artefacts with digests, and the calculation graph is acyclic.
- Every finding's `calculation_ids` resolve to calculations. Each subject
  `acquisition_id` (or item in `acquisition_ids`) must be reachable in the
  **transitive acquisition input lineage** of at least one cited calculation.
  A dangling calculation reference or a subject acquisition outside that
  lineage is rejected; cross-acquisition references are not accepted merely
  because the identifiers exist.
- Each acquisition's source requires a `reader` software declaration; each
  score requires a `scorer` software declaration; each calculation requires its
  producing software. `producer`, `reader` and `scorer` identity are therefore
  structurally present and versioned.

This is **structural lineage validation only**. It does not prove that the
calculation actually used the stated input, that a score or uncertainty is
scientifically valid, or that a finding follows from the data. Those require
scientific validation and independent evidence beyond schema conformance.

### Measurement provenance and reproducible calculations

Every finding names the `calculation_ids` that produced it. A calculation
records producing software (name, version, source revision), a namespaced
`operation` (`msmcp.extract_chromatograms`, `chromamcp.trend_qc`,
`massflow.library_search`), method id/version, complete `parameters` as run, and
`inputs`. Inputs must resolve and form an acyclic graph as described above.

### Units and conversion arithmetic

Every quantity carries a unit from the documented vocabulary
(`m/z`, `Da`, `mDa`, `ppm`, `s`, `min`, `eV`, `NCE`, `%`, `dimensionless`,
`count`, `unknown`), a PSI-MS/UO accession, or a middle-dot product (for example
`unknown·min`). Units are never inferred from field names.

A converted value keeps its source once:
`source: {value, unit, unit_label, conversion_factor}`. `source.value` may be a
JSON number or a numeric string in the documented strict JSON-number syntax;
both receive the same validation. The checker verifies:

- `value` is `source.value × conversion_factor` using a documented relative
  tolerance of `1e-12` for binary64 expression-order rounding (not a new
  undocumented tolerance; exact decimal equality is expected where represented);
- for known time and mass units the factor equals the exact documented factor
  (for example `min` to `s` is 60), and same-unit conversion requires factor 1;
- conversions between known incompatible dimensions (for example time to mass,
  relative/ppm to time, energy to count) are rejected;
- malformed numeric strings, non-finite values and out-of-profile representations
  are rejected. Values are never silently rounded or coerced in a way that
  alters analytical evidence.

Retention times must be in a time unit; a null value with `unknown` unit is
allowed only with an explicit `missing_reason`.

### Missing values

A missing quantity is `value: null` with `missing_reason` in `not_reported`,
`not_applicable`, `unsupported`, `failed`, `conflicting` or `withheld`. Zero is a
measurement, never a placeholder. A missing value carries no uncertainty.

### Measurement uncertainty

`uncertainty` is only for measurement-derived dispersion:
`standard_uncertainty`, `expanded_uncertainty` (with coverage factor) or
`confidence_interval` (with level), with `basis` `replicate_measurement`,
`propagated_calculation` or `declared_by_source`, in the same unit as the value.
Missing uncertainty remains permissible and is optional.

For `confidence_interval`, `lower` and `upper` must be finite and `lower <= upper`;
`level` must be finite and strictly between 0 and 1; the certainty unit must
equal the quantity unit. No symmetry or containment of the central estimate is
required because those are not universal properties of every interval type.
A tolerance, statistical control limit or method acceptance window is policy,
not measurement uncertainty: it belongs in a calculation's `parameters` or a
finding's `criteria`, never in `uncertainty`.

### Scores

A score carries `calibration_status`: `not_applicable` (a similarity such as
modified cosine), `uncalibrated`, or `estimated_uncalibrated`. A score whose
name ends in `q_value`, `p_value`, `fdr` or `e_value` cannot be
`not_applicable`, because an error-rate estimate without calibration semantics
invites over-reading. MassFlow's target-decoy q-values are
`estimated_uncalibrated`, matching MassFlow's own confidence state.

### Findings and claim vocabulary

A finding belongs to exactly one domain, and the status must come from that
domain's vocabulary:

| Domain | Statuses | Extra requirement |
| --- | --- | --- |
| `historical_statistical_control` | `in-control`, `outside-control`, `not-evaluated` | rule ids in `reasons` |
| `method_acceptance` | `pass`, `flag`, `not-evaluated` | `criteria` with an id and a version or digest |
| `spectral_similarity` | `scored`, `not_scored`, `input_rejected` | `scored` requires `scores` |
| `x-<vendor>.<name>` | declared in `status_vocabulary` | status must be in it |

The ChromaMCP domains come straight from its trend and sequence outputs, where
one observation can be `outside-control` and `pass` at the same time. The
contract keeps both rather than collapsing them. Extension domains let an
independent consumer record its own review states without publishing them here.

Claim vocabulary (`confirmed`, `validated`, `certified`, `compliant`,
`guaranteed`, `identified`, `overall`) is rejected in semantically meaningful
producer identifiers and claim-bearing fields: finding status/domain/reasons,
finding/acquisition/calculation ids, operation/method/criteria/status-vocabulary
ids and statuses, score names, and schema field names outside declared open
maps. It is **not** applied to opaque/external identifiers such as
`native_spectrum.native_id`, `reference_id`, `feature_id`, `candidate_id`, free
text or open-map contents, because legitimate external references can contain
these substrings and a blanket lexical restriction would create false positives.
The top level has no combined verdict field. This narrower semantic rule still
cannot understand arbitrary producer naming; IDs intentionally containing a
prohibited token should be renamed rather than relying on an escape hatch.

## Field map

Where each concern is produced today. "Gap" means the producer does not emit it,
or emits it in a form the contract cannot take as is. MSMCP source was inspected
at `main` `ef7efd1`; MassFlow at authorized `main` `052ec45`; ChromaMCP column
retains the previously reported `qualify/m1-baseline` `9d97fdb` evidence and was
not modified.

| Concern | MSMCP (`main` ef7efd1) | ChromaMCP (`qualify/m1-baseline` 9d97fdb) | MassFlow (`main` 052ec45) |
| --- | --- | --- | --- |
| Source file digest | General `provenance.SourceRef.digest`, `"sha256:<hex>"`, default 64 MiB limit (`DEFAULT_DIGEST_LIMIT_BYTES`). **`extract_chromatograms` overrides `digest_limit_bytes=DEFAULT_POLICY.max_file_size_bytes`, requires a complete digest, refuses extraction when complete identity cannot be established, and rechecks source stat identity after extraction.** | `provenance/record.py` `InputFile.sha256`, bare hex; no size binding | `workflow._path_digest` → `input_file_hashes`: `file:<sha256>` over file contents for files; `directory:<sha256>` over sorted relative paths **and sizes only** for directories. `reference_library_kind` is `file` or `directory` and tells which scope applies |
| Directory inputs | n/a | n/a | `"directory:<hex>"` is a path-size manifest, **not content identity**; cannot be an acquisition or strong reference-library identity without per-file content digests |
| Size, format, reader | `SourceRef.size_bytes`, `format`, `backend`; `extract_chromatograms` returns structured `source.format`, `source.reader_backend`, `source.size_bytes`, `source.digest` | `Reader` name and version; no size | format implied by loader; no per-input reader identity in run provenance; `backend` is storage backend only |
| Spectrum identity | native ids via readers; server hands out `ptr:spectrum:` handles (process-local, never bundle ids). `extract_chromatograms` returns `native_scan_ids`, `scan_indices`, `scan_ordinals`, `source_spectrum_indices`, polarities and selected-scan arrays | `ptr:chrom:` handles (`server/store.py`), process-local | `record_uid` in the proposed validation row (`docs/validation/program/record.schema.json`); result provenance has no per-row calculation parent links |
| Extraction metadata | `extract_chromatograms` returns `acquisition` counts/coverage/representation/polarity, `chromatograms` arrays, `extraction_parameters`, `completeness`, `missing_observations`, `warnings`, `provenance`; retention times in minutes | trend/sequence structured outputs | per-file result summary/status/warnings/fatal errors; run provenance has no per-row lineage |
| Retention time | minutes (`retention_times_min`); source value/unit preserved in reader metadata | minutes in metric outputs (`"min"`) | `retention_time_seconds`; `retention_time_unit_warnings` when a library field is unit-less |
| Producer identity | `Provenance.software`, `software_versions()` | `LibraryVersions` (chromamcp, numpy, reader, python) | `massflow_version`, `git_sha`, `git_dirty`, `dependencies`, `lockfile_digest_sha256` |
| Parameters as run | `Provenance.parameters`; `extraction_parameters` | trend/sequence request echo | `effective_config`, `config_digest_sha256`, `engine`, `search_semantics` |
| Calculation lineage | `Provenance.parents`, `sources`; extraction source identity | per-metric formula ids (`SOURCES.md`) | `run_provenance.json` per run; **Gap:** no per-row parent links/observation-to-row lineage |
| Measurement uncertainty | **Gap** | **Gap** (control limits are policy, not uncertainty) | **Gap** |
| Findings | none (data access/extraction only) | `historical_statistical_control`, `method_acceptance` with rule ids such as `individuals_moving_range_3sigma`; per-metric `verdict` against a `Criteria` id and digest | scores per match; q-values `estimated_uncalibrated` (`confidence.py`) |
| Schema version | none on tool outputs; extraction has `schema_version: "1.0"` | `schema_version: "1.0"` on sequence and trend only | `run_provenance.json` `schema_version: 2` |
| Volatile fields | `Provenance.created_at` | `timestamp_utc`, labelled as run time and injected | `run_started_at` |

## Gaps this contract does not close

- **MSMCP general digest limit versus extraction:** `extract_chromatograms`
  already uses the configured policy file-size ceiling for its source digest,
  refuses null/incomplete identity and rechecks source stat identity; that is
  not a gap for extraction. Other MSMCP provenance paths using the default
  `file_digest` limit still yield `None` above 64 MiB; adapters for those paths
  must not treat a missing digest as acquisition identity unless a complete
  digest is obtained at export. No new general-purpose hashing subsystem is
  proposed here.
- **ChromaMCP remaining requirements:** bind source size to the content digest,
  replace process-local `ptr:chrom:` observation handles with portable
  observations, and provide deterministic bundle export (repeat export with
  identical `content_digest`). Preserve its existing analytical metrics,
  trend/sequence outputs and formula responsibilities; do not modify ChromaMCP
  in this contract revision.
- **MassFlow directory inputs and reference libraries:** `_path_digest` hashes
  directory relative paths and sizes only, so `directory:<hex>` cannot detect
  same-size content changes. `reference_library_kind: "directory"` therefore
  certifies only a path-size manifest, not strong library content identity;
  `"file"` means a file-content SHA-256. For strong acquisition/reference
  identity, per-file content digests are required. Remaining calculation-lineage
  and reader-provenance gaps are run-level provenance only (no per-row parent
  links and no recorded reader identity).
- **Uncertainty:** no tool computes measurement uncertainty. The contract makes
  room for it and refuses tolerances in its place, but cannot create it.
- **Sample metadata:** injection order, role and replicate group are optional
  because none of the tools ingests a sample list yet.
- **MassPilot:** preserved as a potential independent consumer; no MassPilot
  source or private dataset is accessed, inspected, transmitted or modified.
  Its review states belong in declared `x-<vendor>.<name>` extension domains.
