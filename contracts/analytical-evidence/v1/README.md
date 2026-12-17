# Analytical evidence exchange contract, version 1 (draft)

A versioned JSON exchange format for the analytical evidence that MSMCP,
ChromaMCP, MassFlow and downstream consumers already produce, so that each tool
can hand evidence to another **without importing the other's package**.

This directory is self-contained: a JSON Schema, a conformance checker, and
valid and invalid examples. A producer or consumer can vendor the directory and
run the same checks. It answers the second prerequisite in
[`docs/interop-contract.md`](../../../docs/interop-contract.md): "a versioned
exchange schema with explicit units, missingness, source identity, conversion
history and reader/scorer identity".

Status: **draft for review**. No tool emits or consumes it yet; adapters are
specified in [OPENCODE-REQUIREMENTS.md](OPENCODE-REQUIREMENTS.md).

## What it does and does not claim

- Passing `conformance.py` means a bundle is **well formed and internally
  consistent**: identifiers are unique and resolve, calculation inputs are
  acyclic, units and conversions agree, missing values are explicit, findings
  stay inside their domain's vocabulary.
- It does **not** mean any measurement, score or finding is scientifically
  correct, calibrated, or fit for a decision. The contract carries evidence; it
  does not judge it.
- There is no combined or overall verdict. Findings from different domains are
  kept separate on purpose (see [Findings](#findings)).

## Files

| File | Purpose |
| --- | --- |
| `analytical-evidence.schema.json` | JSON Schema draft 2020-12, `$id` `urn:janusson:analytical-evidence:1` |
| `conformance.py` | Structural (schema) and semantic checks. Standard library plus `jsonschema` only. |
| `examples/valid/*.json` | Five bundles that must conform: one per producer, an extension domain, and missing values with uncertainty |
| `examples/invalid/*.json` | 25 bundles that must fail, one rule each |
| `examples/invalid/expected-problems.json` | The problem text each invalid bundle must produce |

Digests in the examples are SHA-256 values of placeholder strings such as
`example-only:<label>`. They do not identify real files.

## Running the checks

```bash
python contracts/analytical-evidence/v1/conformance.py bundle.json [more.json ...]
```

Exit status 0: every file conforms. 1: at least one does not (each problem is
printed as `path: location: message`). 2: usage or read error. In this
repository, `tests/test_analytical_evidence_contract.py` runs every example
through the checker as part of `make test`.

## Versioning

- `contract` is the constant `"analytical-evidence"`; `contract_version` is
  semantic, `1.MINOR.PATCH`.
- A reader refuses any major version it does not know. Minor versions only add
  optional fields or vocabulary; patch versions only fix documentation and
  examples.
- Unknown fields are rejected at the top level and inside closed objects, so a
  typo is an error, not silently ignored data. `parameters`, `limits`,
  `declared_conditions` and `volatile` are open maps.

## Determinism

`content_digest` is optional. When present it is
`{"algorithm": "sha256", "scope": "content", "hex": ...}` over the
[RFC 8785](https://www.rfc-editor.org/rfc/rfc8785) canonical JSON of the bundle
**without** `content_digest` and `volatile`. Wall-clock timestamps, host names
and run durations belong in `volatile`, so two runs of the same calculation on
the same inputs produce the same digest. The checker recomputes the digest and
rejects a stale one. NaN and infinities are not JSON and are refused; integers
beyond 2^53 are refused because they do not survive a round trip through
IEEE 754 doubles.

## Core rules

### Acquisition identity

An acquisition is identified by a **content digest of its source file**
(`scope: "content"`) plus its size and format, never by its path. The path is
informational. Within a file, a spectrum is identified by `native_id`
(and optionally `index`), not by a process-local handle: identifiers beginning
`ptr:` are rejected because MSMCP and ChromaMCP handles are valid only inside
one server process.

A digest is always a labelled object, `{"algorithm", "scope", "hex"}`. The
three tools currently spell digests three ways (see the field map), and a bare
string cannot say which one it is. `scope: "path_size_manifest"` exists so a
MassFlow directory digest can be recorded honestly as an **input**, but it can
never serve as acquisition identity because it hashes file names and sizes,
not content.

### Measurement provenance and reproducible calculations

Every finding names the `calculation_ids` that produced it. A calculation
records the producing software (name, version, source revision), a namespaced
`operation` (`msmcp.extract_chromatograms`, `chromamcp.trend_qc`,
`massflow.library_search`), the method id and version, the complete
`parameters` as run, and `inputs` that resolve to acquisitions, earlier
calculations, or external artefacts identified by digest (for example a
reference library). Inputs must form an acyclic graph.

### Units

Every quantity carries a unit. Units come from a small vocabulary
(`m/z`, `Da`, `mDa`, `ppm`, `s`, `min`, `eV`, `NCE`, `%`, `dimensionless`,
`count`, `unknown`), a PSI-MS or UO accession, or a product joined by a middle
dot (ChromaMCP's peak area unit is `<intensity unit>·min`, so
`unknown·min` is legal when the intensity unit is unknown). Units are never
inferred from a field name.

A converted value keeps its source once:
`source: {value, unit, unit_label, conversion_factor}`. The checker verifies
`value == source.value × conversion_factor` and, for time and mass units it
knows, that the factor itself is right (for example `min` to `s` is 60).
Retention times must be in a time unit.

### Missing values

A missing quantity is `value: null` with `missing_reason` in `not_reported`,
`not_applicable`, `unsupported`, `failed`, `conflicting` or `withheld`. Zero is
a measurement, never a placeholder. A missing value carries no uncertainty.

### Uncertainty

`uncertainty` is only for measurement-derived dispersion:
`standard_uncertainty`, `expanded_uncertainty` (with coverage factor) or
`confidence_interval` (with level), with `basis` `replicate_measurement`,
`propagated_calculation` or `declared_by_source`, in the same unit as the
value. A tolerance or acceptance window is policy, not uncertainty: it goes in
a calculation's `parameters` or a finding's `criteria`. None of the four tools
reports measurement uncertainty today, so the field is optional and mostly
absent.

### Scores

A score carries `calibration_status`: `not_applicable` (a similarity such as
modified cosine), `uncalibrated`, or `estimated_uncalibrated`. A score whose
name ends in `q_value`, `p_value`, `fdr` or `e_value` cannot be
`not_applicable`, because an error-rate estimate without calibration semantics
invites over-reading. MassFlow's target-decoy q-values are
`estimated_uncalibrated`, matching MassFlow's own confidence state.

### Findings

A finding belongs to exactly one domain, and the status must come from that
domain's vocabulary:

| Domain | Statuses | Extra requirement |
| --- | --- | --- |
| `historical_statistical_control` | `in-control`, `outside-control`, `not-evaluated` | rule ids in `reasons` |
| `method_acceptance` | `pass`, `flag`, `not-evaluated` | `criteria` with an id and a version or digest |
| `spectral_similarity` | `scored`, `not_scored`, `input_rejected` | `scored` requires `scores` |
| `x-<vendor>.<name>` | declared in `status_vocabulary` | status must be in it |

The two ChromaMCP domains come straight from its trend and sequence outputs,
where one observation can be `outside-control` and `pass` at the same time. The
contract keeps both rather than collapsing them. Extension domains let a
consumer such as MassPilot record its own review states without publishing
them here.

Identifiers, statuses, reasons and field names may not contain claim words such
as `confirmed`, `validated`, `certified`, `compliant`, `guaranteed`,
`identified` or `overall`, and the top level has no verdict field.

## Field map

Where each concern is produced today. "Gap" means the producer does not emit
it, or emits it in a form the contract cannot take as is.

| Concern | MSMCP (`main` a56ae15) | ChromaMCP (`qualify/m1-baseline` 9d97fdb) | MassFlow (`main` 052ec45) |
| --- | --- | --- | --- |
| Source file digest | `provenance.SourceRef.digest`, `"sha256:<hex>"`; `None` above 64 MiB (`DEFAULT_DIGEST_LIMIT_BYTES`) | `provenance/record.py` `InputFile.sha256`, bare hex | `workflow._path_digest` → `input_file_hashes`, `"file:<hex>"` |
| Directory inputs | n/a | n/a | `"directory:<hex>"` over relative names and sizes only. **Gap:** not content identity |
| Size, format, reader | `SourceRef.size_bytes`, `format`, `backend` | `Reader` name and version; no size | format implied by loader; no reader identity |
| Spectrum identity | native id via readers; server hands out `ptr:spectrum:` handles. **Gap:** handles are process-local | `ptr:chrom:` handles (`server/store.py`). **Gap:** process-local | `record_uid` in the proposed validation row (`docs/validation/program/record.schema.json`) |
| Retention time | minutes (`chromatograms.retention_times_min`) | minutes in metric outputs (`"min"`) | `retention_time_seconds`; `retention_time_unit_warnings` when a library field is unit-less |
| Producer identity | `Provenance.software`, `software_versions()` | `LibraryVersions` (chromamcp, numpy, reader, python) | `massflow_version`, `git_sha`, `git_dirty`, `dependencies`, `lockfile_digest_sha256` |
| Parameters as run | `Provenance.parameters` | trend/sequence request echo | `effective_config`, `config_digest_sha256`, `engine`, `search_semantics` |
| Calculation lineage | `Provenance.parents`, `sources` | per-metric formula ids (`SOURCES.md`) | `run_provenance.json` per run; no per-row parent links |
| Measurement uncertainty | **Gap** | **Gap** (control limits are policy, not uncertainty) | **Gap** |
| Findings | none (data access only) | `historical_statistical_control`, `method_acceptance` with rule ids such as `individuals_moving_range_3sigma`; per-metric `verdict` against a `Criteria` id and digest | scores per match; q-values `estimated_uncalibrated` (`confidence.py`) |
| Schema version | none on tool outputs | `schema_version: "1.0"` on sequence and trend only | `run_provenance.json` `schema_version: 2` |
| Volatile fields | `Provenance.created_at` | `timestamp_utc`, labelled as run time and injected | `run_started_at` |

The ChromaMCP column is the branch under review in ChromaMCP PRs #1 and #4;
its `docs/interoperability.md` independently lists the same gaps (digest
spellings, process-local handles, minutes against seconds, partial schema
versions, no sibling runtime dependencies).

## Gaps this contract does not close

- **Large files in MSMCP:** files above 64 MiB have no digest today, so they
  cannot be an acquisition until MSMCP digests them (streaming SHA-256 is
  cheap; the limit is a latency choice).
- **MassFlow directory inputs:** a directory digest over names and sizes is
  recorded as an input with `scope: "path_size_manifest"`; content identity
  needs per-file digests.
- **Uncertainty:** no tool computes measurement uncertainty. The contract
  makes room for it and refuses tolerances in its place, but cannot create it.
- **Sample metadata:** injection order, role and replicate group are optional
  because none of the tools ingests a sample list yet.
