# Matching-policy decision record — issue #59

Date: 2026-12-18. Baseline: `origin/main`
`ef7efd1952cda40be3345bb36221ffdc46c4992f`; evidence in
`VALIDATION_MATCHING_59.md` and
`validation/massbank-2026.03-matching-discrepancy-59.json`. Production scoring
remains unchanged.

**Disposition: GO FOR INDEPENDENT REVIEW — policy decision record; no
production change authorized by this branch.**

## Objective and baseline

The published scorer (`ClassicalScorer`) visits query peaks in supplied order
and matches each to the nearest unused reference peak within tolerance. The
investigation compares that rule with:

- **product-priority deterministic greedy** (matchms `CosineGreedy`/MassFlow
  cosine rule): candidate pairs sorted by descending intensity product, taken
  greedily one-to-one;
- **maximum-weight one-to-one assignment** (exact optimum; SciPy linear
  assignment oracle plus independent exhaustive oracle for adversarial cases);
- query/reference reversal and query-order sensitivity as diagnostics of the
  current rule. These are not alternative production objectives.

No alternative changes the denominator (full-spectrum L2 norm) or scoring
semantics in this branch.

## Evidence summary (pinned MassBank 2026.03 slice, ±0.02 Da)

Dataset: 59,061 filtered positive MS2 records, SHA-256 verified; held-out 250
queries × 3,499 references = 874,750 pairs. Synthetic adversarial fixtures are
closed-form or completely enumerated; real data is pinned and not committed.

| Comparison | Exact agreement | Differing pairs | Top-1 reference agreement | Top-5 reference exact | Top-10 reference exact | Threshold crossings |
|---|---:|---:|---:|---:|---:|---|
| MSMCP query-order nearest vs product greedy | 92.78 % | 63,131 | 239/250 (11 differ) | 223/250 | 208/250 | 70 at 0.6; 1 at 0.995 |
| MSMCP nearest vs optimal assignment | 92.79 % | 63,065 | 239/250 (11 differ) | 223/250 | 208/250 | 70 at 0.6; 1 at 0.995 |
| Product greedy vs optimal | 99.90 % | 884 | 250/250 | 250/250 | 250/250 | 0 at all tested cuts |

Additional measured consequences:

- Current rule is query/reference asymmetric on 8.15 % of sampled pairs (max
  `|score(q,r) − score(r,q)|` 0.4585) and query-order-sensitive on 5.5 % of
  reorderings; greedy and optimal are symmetric/order-invariant for sorted
  mathematical inputs.
- All disagreement occurs where peaks contest the same counterpart within
  tolerance; uncontested pairs agree to ≤3.33e-16.
- Adversarial closed-form cases include a 2× contested score difference, a
  greedy-vs-optimal suboptimal case (`0.7353` vs `0.8824`), reversal asymmetry,
  and a `0.995` near-duplicate cutoff crossing (`0.9623` vs `0.9964`).
- Tolerance sensitivity increases divergence with wider windows: at ±0.01 /
  0.02 / 0.05 / 0.10 Da, greedy-vs-optimal exact agreement is 99.925 / 99.92 /
  99.81 / 99.95 %, while MSMCP-vs-greedy is 97.60 / 93.01 / 83.24 / 78.71 %.
- Cost: at 200 peaks/spectrum, MSMCP nearest ~0.124 ms/pair; pure-Python
  product-greedy oracle ~1.047 ms/pair (matchms Numba ~0.017 ms); SciPy optimal
  ~0.274 ms/pair. Full-matrix timing: MSMCP+matchms 22.7 s; optimal 27.1 s;
  single-host synthetic, not a throughput guarantee.
- Order-constrained matching was not added as a production candidate: any
  order constraint explicitly preserves query-order dependence and has no
  identified scientific advantage over the current rule or order-invariant
  alternatives. Deterministic greedy variants collapse to the product-priority
  rule when ties are broken deterministically; remaining tie-breaking choices
  must be specified if product greedy is adopted.

## Analytical interpretation and false-match limits

The evidence supports an algorithmic/contract distinction, not an accuracy
claim. Agreement with `matchms`/MassFlow or with the mathematical optimum is
not proof of compound identification accuracy; no independent ground-truth
false-match evaluation exists for the two rules on this slice. The existing
ground-truth evaluation in `VALIDATION_NULL_MODEL_12_51.md` is about null
calibration, not a comparative identification-accuracy benchmark. Any future
policy adoption should therefore re-qualify empirical recovery/false-match
behaviour on independent spectra before claiming improved accuracy.

## Recommendation and conditions

1. **Do not change production scoring in this release line.** Preserve
   `msmcp.search.similarity.v1`, current scores/rankings and provenance.
2. **Primary candidate for a future owner-approved scoring revision:** adopt
   descending-intensity-product greedy in MSMCP's pure-Python scorer (not via a
   MassFlow dependency). Conditions: versioned scoring contract/provenance
   change, deterministic tie-break documented, validation of score/ranking
   shifts against existing cutoffs (notably 0.5/0.6/0.995), regression fixtures
   from this investigation, and independent accuracy/false-match evaluation.
3. **Principled alternative if strict objective optimality is preferred:**
   maximum-weight assignment. It is mathematically explicit and agrees with
   product greedy on 99.90 % of pairs here, but is slower and diverges in
   crafted suboptimal-greedy cases.
4. **Reject** query-order-dependent nearest behaviour as a canonical future
   policy, and reject any silent adoption; the current contract remains until
   explicit owner approval.

## Verification

`uv run pytest tests/test_matching_discrepancy_59.py tests/test_scorer_parity.py -q`
verifies the existing adversarial fixtures and scorer parity without changing
production scoring. Full real-data reproduction requires the pinned MassBank
dataset, matchms 0.33.1, SciPy and MassFlow in separate qualified environments
as documented in `VALIDATION_MATCHING_59.md`.
