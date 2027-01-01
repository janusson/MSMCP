# Signed embedding similarity contracts — issue #103

Date: 2026-12-18. Baseline: `origin/main`
`ef7efd1952cda40be3345bb36221ffdc46c4992f`; existing real DreaMS measurement in
`VALIDATION_SIGNED_EMBEDDING_103.md` and
`validation/massbank-2026.03-signed-embedding-103.json`. On 2026-12-18 the owner
adopted the raw signed embedding contract in `[-1, 1]`
(`msmcp.search.similarity.embedding.signed.v1`), while classical similarity
retains `msmcp.search.similarity.v1` with `[0, 1]`.

**Disposition: GO — owner policy adopted on 2026-12-18; implementation
integrated on `main` for `1.2.0` (PR #159 at `f4a9c3b`) and carried by the
`1.2.1` corrective release, including the embedding cosine endpoint round-off
correction merged via PR #166 (`c85962c`). The existing `1.2.0` tag points at
baseline `dc91e64`, omits that correction, and was withheld from publication;
`1.1.0` behavior is unchanged.**

## Hypothesis / engineering objective

A signed embedding cosine cannot be interpreted by the current `[0, 1]`
fail-closed contract without either failing whole searches or silently changing
score meaning. This work tests whether explicit versioned contracts can encode
the mathematical domain, transformation disclosure and downstream compatibility
without pretending a similarity score is a probability or confidence.

## Baseline facts from the existing real-data measurement

The prior measurement (MassBank 2026.03, real DreaMS inference, 200 queries ×
800 references = 160,000 pairs, pinned checkpoint hashes) establishes:

- 25,903/160,000 pairs (16.19 %) have negative raw cosine; every query has
  27–426 negative candidates; 200/200 fragment-only searches fail the current
  `[0, 1]` contract; 23/200 ion-trap-gated searches also fail.
- Clamping negatives to zero creates 25,903 exact ties, changes every query's
  full order (median rank displacement 42, max 392), and makes a `≥0` cutoff
  admit all negative candidates.
- Affine `(c+1)/2` preserves ordering and ties on this slice but maps orthogonal
  `0` to `0.5`, shifts the mean from 0.114 to 0.557, and changes the meaning of
  numeric cutoffs.
- Non-negative coordinate rectification changes rankings severely (only 0.5 %
  of top-20 sets unchanged) and loses known-compound top-1 hits; a genuinely
  non-negative encoder would need separate training/validation.
- These scores are similarities, not identification probabilities,
  confidences, p-values or calibrated FDR.

## Contract prototype

`validation/similarity_contracts_103.py` (isolated, not imported by production)
defines four explicit contracts:

| Contract id | Input / output | Transformation | Ordering | Disclosure / compatibility |
|---|---|---|---|---|
| `msmcp.search.similarity.v1` | `[0,1]` → `[0,1]` | identity | strict + ties preserved | current fail-closed production contract; not a probability |
| `...embedding.signed.v1` | `[-1,1]` → `[-1,1]` | identity | strict + ties preserved | raw signed cosine; negative means anti-correlation/divergence, not a mismatch identifier verdict; not probability/confidence/FDR |
| `...embedding.affine.v1alpha` | `[-1,1]` → `[0,1]` | `(c+1)/2` | strict + ties preserved | transformed score; orthogonal becomes 0.5; cutoffs must be re-qualified; not probability |
| `...embedding.clamped.v1alpha` | `[-1,1]` → `[0,1]` | `max(0,c)` | strict order/tie preservation false | prototype only diagnostic; artificial zero-tie collapse; rejected for production |

`present_signed_similarity()` preserves the raw signed score and offers only
non-probabilistic labels (`negative_anti_correlated`, `orthogonal`,
`positive_correlated`), with `is_probability=False`.

### Evaluation against requirements

- **Ranking preservation:** signed and affine preserve ordering/ties on the
  measured scores; clamping does not. The prototype tests use synthetic
  boundary values plus known representative values from the real measurement
  (`-0.30254` → affine `0.34873`, `0` → `0.5`).
- **Threshold interpretability:** affine requires re-qualifying every numeric
  cutoff because raw 0 becomes 0.5; signed preserves raw thresholds and the
  zero point; clamping changes what `≥0` means.
- **Downstream compatibility:** current `[0,1]` clients cannot consume signed
  raw scores without a contract/version decision; affine is compatible with a
  `[0,1]` range but semantically transformed; signed presentation preserves raw
  scores and separates labels from probabilities.
- **Fail-closed validation:** all contracts reject NaN, infinities and values
  outside their declared input domain.
- **Versioning:** the prototype intentionally does not widen
  `msmcp.search.similarity.v1`; any adoption requires a new contract id,
  response/provenance disclosure and regression tests for `-1`, `+1`, `0`,
  non-finite and out-of-range values.

## Tests run

`uv run pytest tests/test_similarity_contracts_103.py -q` (synthetic contract
tests; no DreaMS dependency) plus `ruff`/`mypy` on the prototype files.

## Recommendation

1. **Preferred for owner decision:** explicit signed embedding contract
   `...embedding.signed.v1` (versioned separately from classical v1) with
   raw signed scores and non-probabilistic presentation labels.
2. **If `[0,1]` clients are mandatory:** use the explicitly disclosed affine
   contract and re-qualify thresholds; do not clamp.
3. **Reject** clamping and non-negative coordinate rectification as production
   policies.
4. The owner adopted option 1 on 2026-12-18. Implementation, disclosure and
   regression tests are integrated on `main` for `1.2.0` (PR #159) and carried
   by the `1.2.1` corrective release, which includes the endpoint round-off
   correction merged via PR #166 (`c85962c`); `1.1.0` behavior is unchanged and
   `1.2.0` remains unpublished (the existing `1.2.0` tag at `dc91e64` predates
   and omits the correction).

The true measurement limitation remains: one real encoder (DreaMS), one
positive-mode MassBank slice, and LSM-MS2 weights unavailable upstream.
