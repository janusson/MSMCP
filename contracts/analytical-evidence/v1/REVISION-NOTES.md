# Analytical evidence contract revision notes — v1 draft candidate

Date: 2026-12-18. Baseline PR #152 commit: `af4cd5ace5190416ecce51fb4da9078e36bfca5f`
(MSMCP base `ef7efd1`). Status: **standalone revised contract candidate for
independent review; adoption remains on HOLD; no producers/consumers, adapters,
release changes or merges.**

## Work package A — six conformance findings resolved

All six defects were reproduced against `af4cd5a` before correction; the
reproduction and revised outcomes are recorded in
`validation/analytical-evidence-contract-qualification.json` by
`validation/analytical_evidence_contract_qualification.py`.

### A1. Numeric portability — resolved

- **Original defect:** Python `json.loads` accepts `NaN`/`Infinity`, schema open
  maps accepted them, and large integers escaped validation when `content_digest`
  was omitted because numeric checks only occurred inside canonicalization.
- **Fix:** `check_bundle()` now recursively validates every nested JSON value
  against the explicit profile before semantic/digest processing: finite
  IEEE-754 binary64 floats only (no NaN/±Infinity), integers within
  `[-9007199254740991, 9007199254740991]`, independent of optional digest.
  Canonicalization errors are surfaced as conformance problems. The profile is
  documented in schema/README and tested for NaN, ±Infinity, extreme finite
  values, nested structures, and with/without digest.

### A2. Conversion arithmetic — resolved

- **Original defect:** string-valued `source.value` skipped arithmetic checks.
- **Fix:** documented strict JSON-number syntax for string source values in
  schema and README; every permitted numeric representation is parsed and
  validated equivalently. The checker verifies conversion factor, product
  arithmetic, finite values, same-unit factor 1, and dimensional compatibility
  for known unit dimensions. The existing binary64 comparison tolerance
  `1e-12` is now explicitly documented (`CONVERSION_RELATIVE_TOLERANCE`); no
  new undocumented tolerance was introduced. Fixtures cover valid string
  conversion, mismatch, malformed/non-finite strings and incompatible units.

### A3. Portable spectrum identifiers — resolved

- **Original defect:** `native_spectrum.native_id` and nested subject fields
  accepted `ptr:` process-local handles.
- **Fix:** schema rejects `ptr:`-prefixed native/subject references and semantic
  checks reject case-insensitive `ptr:` handles in native IDs, subject
  observation/feature/candidate/reference/series IDs and acquisition group IDs.
  Acquisition-scoped vendor native IDs (including spaces/vendor syntax) and
  portable observation references remain allowed; nested observation references
  are structurally bound to a subject acquisition/native ID (see B2).

### A4. Deterministic canonical serialization — resolved

- **Original defect:** `Decimal.normalize()` depended on ambient decimal
  precision (`195.088` under precision 6 instead of `195.08771234567`).
- **Fix:** canonical number layout is computed directly from the shortest
  round-tripping representation without decimal context; tests cover multiple
  precisions/rounding modes, key permutations, equivalent numeric spellings,
  nested structures, negative zero and exponent layout. Fixed canonical bytes,
  SHA-256 and content-digest vectors are in `canonicalization-vectors.json`.
  The contract now states this is the contract's canonical JSON profile
  (`analytical-evidence-canonical-json-v1`), using RFC 8785-style layout without
  claiming full RFC 8785 compliance.

### A5. Measurement uncertainty — resolved

- **Original defect:** reversed confidence interval bounds were accepted.
- **Fix:** semantic checks require finite `confidence_interval` bounds with
  `lower <= upper`, finite level strictly in `(0,1)`, matching quantity unit,
  and finite values for standard/expanded kinds. Missing uncertainty remains
  optional; no symmetry or containment of the estimate is imposed and
  tolerances/control limits/acceptance windows remain outside `uncertainty`.

### A6. Unsupported claim vocabulary — resolved

- **Original defect:** `finding_id: "identity_confirmed"` bypassed claim checks.
- **Fix:** claim vocabulary now applies to producer-scoped semantically
  meaningful identifiers and claim-bearing fields (`finding_id`,
  `acquisition_id`, `calculation_id`, `operation`, `method.id`, `criteria.id`,
  status vocabulary id/statuses, score names, subject `series_id`/`observation_id`,
  status/domain/reasons and field names outside open maps). Opaque/external
  identifiers (`native_spectrum.native_id`, `reference_id`, `feature_id`,
  `candidate_id`), free text/limitations and open-map contents are exempt to
  avoid corrupting legitimate external references; rationale and residual
  lexical limitation are documented. Positive/negative fixtures added.

## Work package B — contract semantics clarified

### B1. Version compatibility

Explicit policy added to README/schema and enforced by checker:

- major mismatch refused; same major with minor <= implemented minor accepted;
  newer minor refused explicitly (`unsupported minor version`); patch accepted
  for documentation-only changes; minor is additive with no new required fields
  or changed meaning; unknown closed-object fields rejected (strict schema),
  declared open maps remain; extension domains use `x-<vendor>.<name>` with
  declared vocabulary; version is part of canonical digest and any
  canonicalization change requires a major bump.
- Regression fixture/test added for unsupported minor (`1.1.0`) and patch/minor
  behavior.

### B2. Evidence binding

Structural checks added and documented as structural only:

- calculation input graph resolves acquisitions/calculations/external artefacts
  and remains acyclic;
- each finding subject acquisition must be reachable in the transitive
  acquisition input lineage of at least one cited calculation; dangling or
  cross-acquisition lineage is rejected;
- `subject.observation_id` must bind to a subject `acquisition_id` or that
  acquisition's `native_spectrum.native_id`, and cannot stand alone;
- reader/scorer/producer software declarations remain schema-required.
- README explicitly disclaims scientific validity: schema conformance cannot
  prove a calculation used its inputs correctly or that a finding is
  scientifically valid.

## Work package C — producer documentation reconciled

- **MSMCP:** verified `src/msmcp/tools/chromatograms.py::extract_chromatograms`
  at `ef7efd1`: it calls `SourceRef.from_path(...,
  digest_limit_bytes=DEFAULT_POLICY.max_file_size_bytes)`, refuses extraction
  when `source_ref.digest is None`, rechecks source stat identity after
  extraction, and returns structured source/acquisition/chromatogram/
  parameters/completeness/missing-observation/warnings/provenance fields. README
  and requirements updated; no general hashing subsystem added.
- **ChromaMCP:** existing analytical responsibilities preserved; requirements
  now explicitly list remaining source-size binding, portable observation
  references and deterministic bundle export. ChromaMCP not modified.
- **MassFlow:** verified authorized source at `main` `052ec45`
  (`src/MassFlow/workflow.py::_path_digest`, `_build_run_provenance`): files use
  content SHA-256 (`file:<hex>`), directories use a sorted relative-path+size
  manifest (`directory:<hex>`), and `reference_library_kind` is `file` or
  `directory`. README/requirements now distinguish file-content vs
  directory-manifest digests, significance of `reference_library_kind`, weak
  directory identity, and remaining run-level/per-row lineage and reader
  provenance gaps. MassFlow not modified.
- **MassPilot:** preserved as potential independent consumer; no source/private
  data accessed, inspected or modified; extension-domain requirement recorded.

## Work package D — qualification

- Expanded suite: `tests/test_analytical_evidence_contract.py` now covers all
  six defects, fixed canonicalization/digest vectors, version compatibility,
  evidence binding and positive/negative fixtures.
- Fixtures: **7 valid**, **38 invalid** with expectations (new fixtures include
  `nonfinite-number-without-digest`, `integer-outside-portable-range`,
  `string-source-conversion-mismatch`, `malformed-source-numeric-string`,
  `incompatible-conversion-units`, `process-local-native-id`,
  `process-local-nested-reference`, `reversed-confidence-interval`,
  `confidence-level-out-of-domain`, `prohibited-claim-identifier`,
  `unsupported-minor-version`, `finding-subject-not-in-calculation-lineage`,
  `unbound-observation-reference`; valid additions
  `confidence-interval-and-lineage`, `external-claim-like-identifiers`).
- Qualification receipt `validation/analytical-evidence-contract-qualification.json`
  records original vs revised behavior: all six defect probes resolved, 11 new
  invalid fixtures accepted by original checker now rejected, all 7 valid and
  38 invalid fixtures pass/fail as expected after revision.

## Remaining limitations / owner decisions

- Adoption remains on HOLD; no producer/consumer adapters, MassPilot access,
  MassFlow/ChromaMCP modifications, release dependency, merge or publication.
- Canonical profile is a pinned contract profile, not certified full RFC 8785;
  independent implementations must use `canonicalization-vectors.json`.
- Evidence binding is structural only and cannot establish scientific validity,
  calculation correctness or analytical acceptance.
- Source identity still depends on producer behavior: MassFlow directory
  manifest digests are not content identity; ChromaMCP must bind source size;
  MSMCP non-extraction paths using the default digest limit remain limited.
