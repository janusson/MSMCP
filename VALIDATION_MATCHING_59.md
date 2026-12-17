# Spectral matching policy investigation — issue #59

Status: **investigation completed; production scoring semantics unchanged.**
This report compares three one-to-one matching rules for cosine scoring:

1. **MSMCP `ClassicalScorer`** — query peaks visited in supplied order, each
   assigned to the nearest unused reference peak inside the inclusive tolerance
   window.
2. **Intensity-product-prioritized greedy** — matchms `CosineGreedy` (and
   MassFlow's `cosine` engine): candidate pairs sorted by descending intensity
   product, taken greedily with each peak used at most once.
3. **Maximum-weight one-to-one assignment** — exact optimal assignment
   maximizing the sum of matched intensity products under the same window.

The evidence does **not** treat matchms or any one objective as ground truth.
Agreement is not accuracy; no identification, FDR or significance claim is made.

Harness: `validation/matching_discrepancy_59.py` (opt-in; matchms and MassFlow
are not runtime dependencies; `scipy.optimize.linear_sum_assignment` is used as
the validation-only exact assignment oracle for larger spectra, with an
independent exhaustive backtracking oracle for small adversarial cases).
Result record: `validation/massbank-2026.03-matching-discrepancy-59.json`.
Synthetic regression fixtures: `tests/data/matching_discrepancy_59.json` and
`tests/test_matching_discrepancy_59.py`.

## Dataset and identical preprocessing

| Field | Value |
|---|---|
| Library | MassBank `2026.03`, asset `MassBank_NISTformat.msp` (CC-BY-4.0, DOI `10.5281/zenodo.3378723`) |
| SHA-256 | `cf49e1b293f1c8c1b4a645123638826eea70db656bd76e09ea0c47a1a56fc269` |
| Filtered records | 59,061 (positive MS2, InChIKey, 5–300 peaks, precursor 100–1200 Da) |
| Split | seed `20261014`, 250 held-out queries × 3,499 references (874,750 pairs) |
| Scoring input | Same raw peak arrays for every scorer; MassBank MSP peaks are m/z-sorted; no noise filter, centroiding or external normalization |
| Shared scorer defaults | `mz_power=0`, `intensity_power=1`, L2 normalization over all peaks |
| Tolerances | primary `±0.02 Da`; strata `0.01, 0.02, 0.05, 0.10 Da` |
| Thresholds | `0.5, 0.6` (MassFlow default candidate cut), `0.8, 0.9, 0.995` (MSMCP validation near-duplicate cut) |
| Matchms | `0.33.1`, `CosineGreedy` |
| MassFlow | analytical `massflow-msms 0.1.0a1` at `cd1bbc81cfedfcd39a4da714faf499f6c8004303` (merged PR #168; unpublished) |

The dataset SHA-256 is verified before scoring and the dataset is never
committed.

Oracle consistency on the adversarial fixtures:

- exhaustive maximum-weight assignment vs SciPy linear assignment max absolute
  difference: `0.0`;
- matchms `CosineGreedy` vs independent product-greedy oracle max difference:
  `1.11e-16`;
- optimal score below the best greedy/nearest score on any full-matrix pair:
  `0.0` (max floating violation `3.33e-16`).

## Adversarial examples (independent closed-form arithmetic)

All examples use the documented inclusive window. `query`/`reference` order is
preserved for MSMCP; matchms requires sorted m/z spectra.

| Example | MSMCP nearest/query-order | Product greedy | Optimal assignment | Key consequence |
|---|---:|---:|---:|---|
| Single reference contested by two query peaks (`100.0/10`, `100.01/20` vs `100.0/15`, ±0.02) | `0.4472136` | `0.8944272` | `0.8944272` | 2× score difference; reversing query order changes MSMCP to `0.8944272`, while greedy/optimal are order-invariant |
| Greedy suboptimal vs optimal (`100.0/10`, `99.96/6` vs `100.0/10`, `100.05/6`, ±0.05) | `0.7352941` (`0.8823529` in reversed query order) | `0.7352941` | `0.8823529` | product greedy takes edge 100 and blocks edges 60+60=120; optimal assignment is strictly better |
| Query/reference reversal asymmetry (`100.0/10`, `100.03/10` vs `100.04/5`, `100.08/5`, ±0.05) | `1.0` forward / `0.5` reversed | `1.0` | `1.0` | MSMCP depends on which spectrum is query; greedy/optimal are symmetric |
| Threshold crossing (`100.0/1`, `100.01/50` vs `100.0/100`, ±0.02) | `0.019996` | `0.999801` | `0.999801` | crosses `0.995` near-duplicate cutoff for greedy/optimal only |

The fixtures and tests verify these values against independent recursive
maximum-weight assignment and product-greedy oracles.

## Full-matrix results at ±0.02 Da (874,750 pairs)

### Score differences

| Comparison | Exact agreement (\|Δ\| ≤ 1e-9) | Differing pairs | Median / p95 / p99 / max \|Δ\| | Direction |
|---|---:|---:|---|---|
| MSMCP vs product greedy | **92.78 %** | 63,131 | `0 / 2.18e-4 / 0.0108 / 0.8225` | greedy higher 62,989; MSMCP higher 142 |
| MSMCP vs optimal | **92.79 %** | 63,065 | `0 / 2.18e-4 / 0.0108 / 0.8225` | optimal higher 63,065; MSMCP higher 0 |
| Product greedy vs optimal | **99.90 %** | 884 | `0 / 1.7e-18 / 2.8e-17 / 0.0139` | optimal higher 884; greedy higher 0 |

All disagreement is explained by matching contests: where no peak has more
than one opposite peak inside the window, all three rules agree to ≤1e-9. On
the fixed 20,000-pair sample at ±0.02 Da, contested pairs = 2,273 (11.4 %);
MSMCP vs greedy differs on 1,398/2,273 (61.5 %), MSMCP vs optimal differs on
1,397/2,273 (61.5 %), while greedy vs optimal differs on only 16/2,273
(0.70 %). Uncontested pairs differing: **0** for all pairs of rules (max
floating difference ≤ `3.33e-16`).

### Ranking impact (naive ranking, stable database-order tie-break)

| Comparison | Top-1 reference | Top-1 compound | Top-5 reference exact / compound exact | Top-10 reference exact / compound exact | Known-compound hit discordance top-1 / 5 / 10 |
|---|---|---|---|---|---|
| MSMCP vs greedy | 239/250 agree (11 differ) | 244/250 (6 differ) | 223/250 (89.2 %) / 231/250 (92.4 %) | 208/250 (83.2 %) / 213/250 (85.2 %) | 6 / 0 / 2 |
| MSMCP vs optimal | 239/250 agree (11 differ) | 244/250 (6 differ) | 223/250 (89.2 %) / 231/250 (92.4 %) | 208/250 (83.2 %) / 213/250 (85.2 %) | 6 / 0 / 2 |
| Greedy vs optimal | 250/250 agree | 250/250 agree | 250/250 (100 %) / 250/250 (100 %) | 250/250 (100 %) / 250/250 (100 %) | 0 / 0 / 0 |

MSMCP's nearest/query-order rule therefore causes the ranking impact relative
to both greedy and optimal rules; greedy and optimal k=1/5/10 membership and
known-compound hit outcomes are identical on this slice. Under strict
near-duplicate removal (`≥0.995`) the MSMCP-vs-greedy/optimal figures change
only slightly (documented in the result JSON); greedy vs optimal remains
identical.

**Rank displacement** (MSMCP vs greedy, naive): 61/250 queries had any top-10
reference-entry displacement and 33/250 displaced by >5 ranks; among 2,595
top-10-union entries, displacement median 0, mean 5.82, p95 5, p99 135.5, max
1,243.

### Threshold crossings (full matrix)

| Threshold | MSMCP vs greedy/optimal optimal-only crossings | Greedy vs optimal harmful crossings | Queries with MSMCP-vs-optimal candidate-count change |
|---|---:|---:|---:|
| 0.5 | 159 | 0 | 30 (max 38 candidates) |
| 0.6 (MassFlow default cut) | 70 | 0 | 21 (max 16) |
| 0.8 | 35 | 0 | 13 (max 12) |
| 0.9 | 20 | 0 | 10 (max 5) |
| 0.995 (near-duplicate cut) | 1 | 0 | 1 (max 1) |

No MSMCP-only crossing above greedy/optimal occurred at any threshold; all
discordant pairs were nearest-rule-below / greedy-or-optimal-above. Greedy vs
optimal produced **zero** threshold crossings at all tested cuts. The
`0.995` crossing pair is MSBNK-RIKEN-PR304047 vs MSBNK-RIKEN-PR304055
(MSMCP `0.962267`; greedy/optimal `0.996368`).

### Dependence on tolerance, density and complexity

Pair sample (20,000 pairs at each tolerance) — greedy vs optimal remains much
closer than MSMCP vs either:

| Tolerance | MSMCP vs greedy exact | MSMCP vs optimal exact | Greedy vs optimal exact | Greedy vs optimal max \|Δ\| | Contested pairs |
|---|---:|---:|---:|---:|---:|
| 0.01 Da | 97.60 % | 97.62 % | 99.925 % | 0.00124 | 813 (4.1 %) |
| 0.02 Da | 93.01 % | 93.02 % | 99.92 % | 0.00046 | 2,273 (11.4 %) |
| 0.05 Da | 83.24 % | 83.25 % | 99.81 % | 0.00333 | 4,959 (24.8 %) |
| 0.10 Da | 78.71 % | 78.71 % | 99.95 % | 0.00070 | 6,190 (31.0 %) |

Peak-density/contest strata (existing pair sample at ±0.02): differing pairs
rise from 2.6 % for 0–100 total peaks to 30.4 % for 201–400 and 90 % for 401+;
by contest frequency, 0 → 0/17,727 differing, 1 contest peak → 43.4 %,
3–4 → 87.8 %, 5+ → 96.6 %. MSMCP-vs-optimal shows the same direction. Query
peak-count bins show top-10 reference agreement falling from 96.3 % (5–10
query peaks) to 63.9 % (101–300 peaks) for MSMCP vs greedy/optimal.

Bounded 50 × 1,000 tolerance subset: top-1 reference disagreement for
MSMCP-vs-greedy/optimal is 0/0 at 0.01/0.02 Da and 4/4 at 0.05/0.10 Da;
greedy-vs-optimal top-1 disagreement is 0 at all four tolerances. Top-5
reference exact agreement for MSMCP-vs-greedy/optimal at 0.01/0.02/0.05/0.10
was 96 %, 96 %, 68 %, 70 %; greedy-vs-optimal remains 100 %.

## Query/reference reversal and peak-order sensitivity

- **MSMCP query/reference reversal** (20,000 pair sample at ±0.02): 1,630/20,000
  pairs (8.15 %) are asymmetric; `|score(q,r) − score(r,q)|` median 0, p95
  `3.1e-4`, p99 `0.0107`, max `0.4585`.
- **Matchms and optimal assignment** (300 sampled pairs): maximum forward
  vs reversed difference `0.0` for both (symmetric matching objectives).
- **MSMCP query-peak-order sensitivity** (1,000 pairs; original vs reversed or
  shuffled query order): 5.5 % of evaluations change score; median 0, p95
  `2.0e-5`, p99 `0.0073`, max `0.0671`. Reference peak order is normalized by
  sorting inside `_prepare_reference`; query order is not normalized.
- Matchms `Spectrum` rejects unsorted m/z arrays; on mathematically equivalent
  sorted inputs product-greedy and optimal assignment are peak-order invariant.
  MSMCP's current public behavior is explicitly query-order-dependent despite
  the `PeakList` type comment saying order is not significant; the comment is
  corrected to state the established behavior (no scoring semantics changed).

## Computational cost and scaling

Synthetic deterministic spectra with `n` peaks each, median milliseconds per
pair (5 repeats; includes Python interpreter overhead for the pure-Python
oracles; not a hardware-independent benchmark):

| Peaks per spectrum | Tolerance | MSMCP nearest/query | Product greedy (Python oracle) | matchms greedy (Numba) | Optimal assignment (SciPy) |
|---:|---:|---:|---:|---:|---:|
| 10 | 0.02 Da | 0.008 | 0.007 | 0.009 | 0.012 |
| 50 | 0.02 Da | 0.032 | 0.079 | 0.009 | 0.034 |
| 200 | 0.02 Da | 0.124 | 1.047 | 0.017 | 0.274 |
| 200 | 0.10 Da | 0.125 | 1.052 | 0.018 | 0.276 |

Full 874,750-pair matrices: MSMCP + matchms scoring took 22.7 s; the
SciPy optimal matrix took 27.1 s (total run 107.8 s including record loading
11.5 s, strata, MassFlow samples, adversarial cases and scaling). Optimal assignment
cost is dominated by dense candidate-matrix construction/Hungarian matching;
a sparse candidate-graph implementation would reduce practical cost. Product
greedy in MSMCP's pure Python is O(candidate log candidate) and could be
optimized with vectorized candidate construction.

## MassFlow similarity implementation inspection

Inspected analytical MassFlow main `cd1bbc8` (`MassFlow/similarity.py`,
`MassFlow/peak_assignment.py`, `MassFlow/spectral_entropy.py`):

- `cosine` constructs matchms `CosineGreedy(ms2_tolerance=...)`;
  `modified_cosine` uses matchms `ModifiedCosineGreedy` with precursor-shift
  candidate pairs. MassFlow's public `cosine` engine therefore agreed exactly
  with standalone matchms on the bounded per-tolerance probe (see result JSON
  `massflow_comparison`); MassFlow vs MSMCP differences are the same
  contested-pair differences quantified above (e.g. at ±0.02, 40/500 pairs
  differ, max |Δ| 0.0477; at ±0.10, 112/500 differ, max |Δ| 0.4458).
- `peak_assignment.greedy_assignments` reconstructs matchms's own candidate
  list and stable descending-product greedy ordering, fingerprints the reviewed
  matchms source, and refuses assignments unless score and matched count match
  the scorer. There is no divergence between MassFlow's cosine score and its
  assignment reconstruction.
- `spectral_entropy.match_peaks_one_to_one` uses a **different objective** from
  cosine: sorted earliest-deadline maximum-cardinality one-to-one matching.
  That is an estimator-specific matching policy, not an implementation of
  intensity-product cosine matching; it should remain explicitly documented as
  entropy-specific rather than conflated with cosine matching.
- **Unnecessary divergence:** for the same cosine numerator, MSMCP uses
  query-order nearest matching while MassFlow (via matchms) uses descending
  product greedy, and MSMCP duplicates the matcher in
  `models/scoring.py::_matched_dot` and `tools/similarity.py::_match_peaks`
  (currently pinned equivalent by `tests/test_scorer_parity.py`, but a
  maintenance duplication). MassFlow is not a drop-in MSMCP backend because of
  its unpublished distribution, heavy dependency set, matchms Spectrum/record
  contract and different default algorithm/domain (`modified_cosine`/`hybrid`
  vs MSMCP classical cosine); no MassFlow dependency is added here.

## Recommendation for canonical matching policy

**Do not change production scoring silently.** The current public contract
remains query-order nearest matching for this investigation; any change is an
owner-approved scoring-policy revision requiring re-qualification of scores,
rankings, thresholds and provenance.

1. **Reject query-order nearest matching as the canonical policy** for any
   future scoring revision: it is order-dependent (8.15 % asymmetric pairs,
   5.5 % of order perturbations change score), not symmetric, and causes 11/250
   top-1 reference changes, 6/250 top-1 compound changes, top-10 membership
   changes for 14.8 % of compounds, and 70 candidate-threshold crossings at 0.6
   on the pinned slice.
2. **Primary recommendation: adopt descending-intensity-product greedy as the
   canonical matching policy** in a future approved revision, implemented in
   MSMCP's pure-Python scorer rather than via a MassFlow dependency. It is
   symmetric, peak-order-invariant for sorted-input spectra, is the established
   matchms/MassFlow cosine rule, and on this representative slice agrees exactly
   with optimal assignment on 99.90 % of pairs, 100 % of top-1/5/10 rankings,
   and all tested thresholds; its adversarial suboptimality is retained in the
   regression fixtures and documented rather than hidden.
3. **Maximum-weight one-to-one assignment remains the reference optimal
   objective, not a universal truth.** It is mathematically explicit and
   defensible, agrees with greedy on 99.90 % of pairs and all top-k/threshold
   decisions here, and is independently oracle-checked; however it is slower
   (about 2× MSMCP at 200 peaks / ~31 s vs ~24 s full matrix) and diverges from
   the widely deployed matchms/MassFlow greedy rule on 0.10 % of pairs and
   crafted suboptimal-greedy cases. If the owner prioritizes strict objective
   optimality over ecosystem compatibility, optimal assignment is the
   principled alternative; the harness and exhaustive fixture oracle are ready
   to qualify either choice.
4. **No empirical evidence supports claiming one scorer is more accurate**
   (recovery differences are near zero on this slice) or transferring
   confidence/FDR semantics. The pre-existing unmerged branch
   `fix/greedy-cosine-unification` implements a product-greedy direction; it
   was not adopted or modified here.

## Reproduction

```sh
PYTHONPATH=<msmcp>/src:<msmcp>/validation \
  <qualified-MassFlow-checkout>/.venv/bin/python \
  validation/matching_discrepancy_59.py \
  --data /path/to/MassBank_NISTformat.msp \
  --massflow-root /path/to/MassFlow \
  --massflow-head <MassFlow-commit> \
  --out validation/massbank-2026.03-matching-discrepancy-59.json
```

Requires matchms `0.33.1`, SciPy (validation-only optimal oracle), and
analytical MassFlow in separate/qualified environment for the MassFlow
comparison. Recorded runtime was 107.8 s (record load 11.5 s; MSMCP+matchms
full matrix 22.7 s; optimal full matrix 27.1 s).

## Limitations

- One MassBank positive-mode ESI MS2 slice (59,061 filtered records; 250
  queries, 3,499 references); no other ion modes, instruments or libraries.
- Scoring only: no precursor/adduct gating, MSMCP search-pipeline eligibility or
  report rendering; ground truth is InChIKey equality and all queries are
  in-library.
- Identical m/z-sorted peaks are fed to matchms; MSMCP query-order behavior on
  unsorted spectra is quantified separately (input order is significant).
- Agreement is not accuracy; no FDR/confidence calibration is claimed.
- MassFlow comparison is a bounded sampled check, not a full-matrix replication;
  full matrices compare MSMCP, matchms and optimal assignment.
- Tolerance ranking stratification uses a fixed 50 × 1,000 subset; 20,000
  agreement pairs are sampled with replacement and are not independent trials.
- Computational timing is single-host synthetic; not a throughput guarantee.
