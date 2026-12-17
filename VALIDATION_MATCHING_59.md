# Greedy matching discrepancy and ranking impact — issue #59

Status: **bounded investigation completed**. Production scoring semantics are
unchanged. Harness: `validation/matching_discrepancy_59.py` (opt-in; matchms and
MassFlow are not runtime dependencies). Result record:
`validation/massbank-2026.03-matching-discrepancy-59.json`. Synthetic regression
fixtures: `tests/data/matching_discrepancy_59.json` and
`tests/test_matching_discrepancy_59.py`.

## Dataset and identical preprocessing

| Field | Value |
|---|---|
| Library | MassBank `2026.03`, asset `MassBank_NISTformat.msp` (CC-BY-4.0, DOI `10.5281/zenodo.3378723`) |
| SHA-256 | `cf49e1b293f1c8c1b4a645123638826eea70db656bd76e09ea0c47a1a56fc269` |
| Filtered records | 59,061 (positive MS2, InChIKey, 5–300 peaks, precursor 100–1200 Da) |
| Split | seed `20261014`, 250 held-out queries × 3,499 references |
| Scoring input | Same raw peak arrays for every scorer; MassBank MSP peaks are m/z-sorted; no noise filter, centroiding or external normalization |
| Shared scorer defaults | `mz_power=0`, `intensity_power=1`, L2 normalization over all peaks |
| Tolerances | primary `±0.02 Da`; pair strata `0.01, 0.02, 0.05, 0.10 Da` |
| Thresholds | `0.5, 0.6` (MassFlow default candidate cut), `0.8, 0.9, 0.995` (MSMCP validation near-duplicate cut) |

Compared implementations:

* **MSMCP** `ClassicalScorer` — visits query peaks in supplied order, pairs each
  with the nearest unused reference peak inside the inclusive window
  (`msmcp.models.scoring`).
* **matchms 0.33.1** `CosineGreedy` — greedily takes candidate pairs in
  descending intensity-product order (one peak used at most once).
* **MassFlow** `0.1.0a1` at commit `15f45e9f4d1c7753afbb24e54affb7777c86c96a`
  (`SimilarityEngine`, `algorithm="cosine"`, `search_domain="hybrid"`): wraps
  matchms `CosineGreedy` with the same defaults; verified on a bounded 500-pair
  sample per tolerance and a 25-pair public `batch_score` probe per tolerance.

## Contested example — reproduced from closed-form arithmetic

Query `[(100.0, 10.0), (100.01, 20.0)]`, reference `[(100.0, 15.0)]`,
±0.02 Da:

* query norm = `sqrt(10² + 20²) = sqrt(500)`, reference norm = `15`;
* MSMCP query-order nearest matches query 0 → score `10 / sqrt(500) = 0.4472136`;
* product-greedy matches query 1 (product 300 > 150) → score
  `20 / sqrt(500) = 0.8944272` — a **2.0× difference**;
* reversing query order makes MSMCP score `0.8944272` too, while matchms is
  order-insensitive (it requires sorted m/z spectra).

## Results at primary tolerance ±0.02 Da

### Implementation agreement on the full 250 × 3,499 matrix (874,750 pairs)

| Metric | Value |
|---|---|
| exact agreement (\|Δ\| ≤ 1e-9) | **92.78 %** (63,131 differing pairs) |
| median / p95 / p99 / max \|Δ\| | `0.0 / 2.18e-4 / 0.0108 / 0.8225` |
| matchms-higher / MSMCP-higher | 62,989 / 142 |
| mean signed Δ (matchms − MSMCP) | +5.81e-4 |

On the fixed 20,000-pair sample: 2,273 pairs (11.4 %) were **contested**
(at least one peak can match ≥2 opposite peaks). Of those, 1,398 (61.5 %)
differed; **0 of 17,727 uncontested pairs differed** beyond 1e-9 (max floating
difference `3.3e-16`). Contested median / p95 / max |Δ| =
`9.13e-5 / 0.0206 / 0.4236`.

### Ranking impact (naive ranking, stable database-order tie-break)

| Scope | Top-1 reference | Top-1 compound | Top-5 reference exact / mean Jaccard | Top-5 compound exact / mean Jaccard | Top-10 reference exact / mean Jaccard | Top-10 compound exact / mean Jaccard |
|---|---|---|---|---|---|---|
| Full 250 queries | 239/250 agree (11 differ, 4.4 %) | 244/250 agree (6 differ, 2.4 %) | 223/250 (89.2 %) / 0.9538 | 231/250 (92.4 %) / 0.9661 | 208/250 (83.2 %) / 0.9430 | 213/250 (85.2 %) / 0.9496 |
| Strict near-duplicate ≥0.995 removed | 239/250 agree | 244/250 agree | 220/250 (88.0 %) / 0.9498 | 228/250 (91.2 %) / 0.9617 | 207/250 (82.8 %) / 0.9423 | 212/250 (84.8 %) / 0.9485 |

Known-compound hit status was concordant on 244/250 queries at top-1 naive
(6 discordant, 3 each-way), 250/250 at top-5 naive, and 248/250 at top-10 naive.
Under the strict ≥0.995 filter, top-5 hit status differed for 1 query
(matchms-only). These are retrieval-surface results, not accuracy evidence.

**Rank displacement** (naive): 61/250 queries had any top-10 reference-entry
displacement; 33/250 displaced by >5 ranks. Among 2,595 top-10-union entries,
displacement median = 0, mean = 5.82, p95 = 5, p99 = 135.5, max = 1,243;
per-query maximum top-10 displacement median = 0, p95 = 109.1, max = 1,243.

### Threshold crossings (full matrix)

No MSMCP-only crossing occurred at any pre-registered threshold; crossings were
matchms-only:

| Threshold | MSMCP above | matchms above | Discordant pairs | Queries with candidate-count change | Max per-query count change |
|---|---|---|---|---|---|
| 0.5 | 3,211 | 3,370 | 159 | 30 | 38 |
| 0.6 (MassFlow default cut) | 2,063 | 2,133 | 70 | 21 | 16 |
| 0.8 | 941 | 976 | 35 | 13 | 12 |
| 0.9 | 538 | 558 | 20 | 10 | 5 |
| 0.995 (validation near-duplicate cut) | 28 | 29 | 1 | 1 | 1 |

The ≥0.995 crossing pair alone was MSBNK-RIKEN-PR304047 vs MSBNK-RIKEN-PR304055
(MSMCP `0.962267` below the cutoff, matchms `0.996368` above it).

### Stratification

**By peak density (pair sample at ±0.02; differing pairs / total):**
`0–100` total peaks 381/14,608 (2.6 %); `101–200` 624/4,118 (15.2 %);
`201–400` 384/1,264 (30.4 %); `401+` 9/10 (90 %). Query-peak bins in the full
ranking show the same direction: top-10 reference exact agreement falls from
96.3 % for 5–10 query peaks (27 queries) to 63.9 % for 101–300 peaks (36
queries), with per-query max top-10 displacement median rising from 0 to 1
(max 1,243 in the densest bin).

**By contest frequency (pair sample at ±0.02; contest peaks / differing):**
0 → 0/17,727; 1 → 531/1,223 (43.4 %); 2 → 290/428 (67.8 %);
3–4 → 237/270 (87.8 %); 5+ → 340/352 (96.6 %). Contested-pair p95 |Δ| rises
from 0.0064 (one contest peak) to 0.0723 (5+).

**By tolerance (fixed 20,000-pair sample):**

| Tolerance | Exact agreement | Contested pairs | Differing pairs | p95 / max \|Δ\| | Contested differing |
|---|---|---|---|---|---|
| 0.01 Da | 97.59 % | 813 (4.1 %) | 481 | `6.9e-18` / 0.2441 | 481/813 (59.2 %) |
| 0.02 Da | 93.01 % | 2,273 (11.4 %) | 1,398 | `1.81e-4` / 0.4236 | 1,398/2,273 (61.5 %) |
| 0.05 Da | 83.24 % | 4,959 (24.8 %) | 3,353 | 0.00528 / 0.8120 | 3,353/4,959 (67.6 %) |
| 0.10 Da | 78.71 % | 6,190 (31.0 %) | 4,259 | 0.00953 / 0.8138 | 4,259/6,190 (68.8 %) |

A bounded 50-query × 1,000-reference ranking subset shows the same trend:
top-1 reference/compound disagreement 0/0 at 0.01 and 0.02 Da, then 4/4 at
0.05 Da and 4/4 at 0.10 Da; top-5 reference-set exact agreement 96 %, 96 %,
68 %, 70 %; top-5 known-compound hit discordance 0, 0, 3, 3 queries; max
per-query top-10 displacement p95 1, 12.3, 195.2, 400.7. The full-matrix 0.02
numbers above remain the primary estimate; the subset is stratified context.

## Representative disagreement cases (retained in result JSON)

Each case in the JSON includes both scorers' matched 2-tuple assignments
(query/reference peak indices, m/z, intensities, residuals, product), unmatched
peak indices and bounded contested-candidate pairs with selected-by flags. Only
these bounded assignment excerpts — not full library records — are retained in
the result JSON under the dataset's CC-BY-4.0 attribution.

* **Maximum absolute score difference:** MSBNK-Eawag-EQ418602 vs
  MSBNK-UFZ-UFZ485201, 7 vs 66 peaks, one contest: MSMCP `0.05634` vs matchms
  `0.87881` (Δ `0.82247`). Both select two matches but assign the query peak at
  `129.0407` differently (`129.0404` vs `129.0447`).
* **Top-1 reference disagreement:** MSBNK-RIKEN-PR301132; MSMCP ranks
  MSBNK-RIKEN-PR301100 first (`0.7481`) while matchms ranks
  MSBNK-RIKEN-PR301116 first (`0.9713`); both records share InChIKey
  `FZHZQHNKCPJTNQ-UHFFFAOYSA-N` (81 and 80 contest peaks respectively).
* **Top-1 compound disagreement:** MSBNK-BAFG-CSL23111013826; MSMCP ranks
  MSBNK-Athens_Univ-AU500204 first (`0.7440`; InChIKey
  `DOOTYTYQINUNNV-UHFFFAOYSA-N`) while matchms ranks MSBNK-BAFG-CSL23111013831
  first (`0.9392`; InChIKey `VSXIZXFGQGKZQG-UHFFFAOYSA-N`). The two top-1 pairs
  have 1 and 2 contest peaks respectively and 7 matched peaks each.
* **Top-5 membership change:** MSBNK-RIKEN-PR310749; the two top-5 records sets
  differ; example changed pair MSBNK-EAWAG-EC148108 scores `0.16118` under
  MSMCP vs `0.17486` under matchms.
* **Threshold crossing:** MSBNK-RIKEN-PR304047 vs MSBNK-RIKEN-PR304055
  (`0.962267` vs `0.996368`), 7 contest peaks, crossing the 0.995 cutoff.

## MassFlow comparison and backend assessment

On the bounded 500-pair-per-tolerance sample, MassFlow's `cosine` engine agreed
**exactly** with standalone matchms `CosineGreedy` at all four tolerances
(max |Δ| = 0, 500/500), and the public `batch_score` probe agreed exactly with
the underlying similarity function on 25 pairs per tolerance. MassFlow vs MSMCP
therefore shows the same contested-pair differences as matchms (e.g. at ±0.02
40/500 pairs differ, max |Δ| 0.0477; at ±0.10 112/500 differ, max |Δ| 0.4458).

MassFlow is **not** suitable as MSMCP's canonical runtime scoring backend
without compromising current contracts:

* Distribution `massflow-msms` `0.1.0a1` is not present on PyPI and pulls in
  matchms (with transitive RDKit), grpcio, lxml, polars, protobuf, pyteomics,
  scikit-learn, scipy, typer and zarr; MSMCP's runtime dependencies are only
  `mcp`, `pydantic` and `numpy`.
* Its interface takes matchms `Spectrum` objects (requiring m/z-sorted peaks and
  unique record IDs), applies its own config/candidate-domain/result/FDR-shaped
  structures, and leaves undefined spectra as `NaN`; MSMCP's `SpectrumScorer`
  contract is a pure `Sequence[(m/z, intensity)]` scorer with explicit domain
  validation, `0.0` empty/all-zero semantics and hoisted `score_many`.
* Its `batch_score` loops over `search()` per pair; using it would also replace
  MSMCP's query-order-nearest rule with matchms's product-greedy rule, changing
  scores and rankings as quantified above.

MassFlow's verified `peak_assignment.greedy_assignments` is useful as an
independent inspection/validation tool (used for the representative assignments
here), not as a runtime dependency.

## Recommendation

**Retain current MSMCP production semantics for this investigation; do not
replace the pure-Python backend with MassFlow.** The evidence does not support
calling the greedy-rule difference harmless: it changes 4.4 % of top-1
reference records / 2.4 % of top-1 compounds, 14.8 % of top-10 compound sets,
top-10 rank displacement in 61/250 queries (33/250 by >5 ranks),
and creates 70 candidate-threshold crossings at the 0.6 cut even on this slice;
the effect grows with peak density and tolerance.

**Consolidation recommendation (owner decision, separate scoring-policy
change):** if consistency with matchms/MassFlow is desired, implement the
matchms-compatible descending-intensity-product greedy rule *inside MSMCP's
pure-Python scorer* (not via a MassFlow dependency) and treat it as an explicit
scoring-policy change with re-qualification of scores, rankings, thresholds and
provenance. The pre-existing unmerged branch `fix/greedy-cosine-unification`
implements that direction; it was not adopted or modified here. No scoring,
FDR, confidence or search-contract change was made in this investigation.

## Reproduction

```sh
PYTHONPATH=<msmcp>/src:<msmcp>/validation \
  <qualified-MassFlow-checkout>/.venv/bin/python \
  validation/matching_discrepancy_59.py \
  --data /path/to/MassBank_NISTformat.msp \
  --out validation/massbank-2026.03-matching-discrepancy-59.json
```

The dataset SHA-256 is verified before scoring and the dataset is never
committed. Recorded runtime on the pinned environment is 75.8 s (record load
12.2 s, primary full-matrix scoring 25.6 s).

## Limitations

* One MassBank positive-mode ESI MS2 slice (59,061 filtered records; 250 held-out
  queries, 3,499 references); no other ion modes, instruments or libraries.
* Scoring only: no precursor/adduct gating, no MSMCP search-pipeline eligibility
  or report rendering; ground truth is InChIKey equality and all queries are
  in-library.
* Identical sorted peak arrays are fed to all scorers; MSMCP's query-order
  dependence outside sorted spectra and non-sorted input is not characterized
  as an analytical variable here.
* Agreement is not accuracy; recovery differences are near zero on this slice,
  and no FDR/confidence calibration is claimed.
* MassFlow comparison is a bounded sampled check, not a full-matrix replication;
  the full matrices compare MSMCP and matchms.
* Tolerance ranking stratification uses a fixed 50 × 1,000 subset to bound work;
  20,000 agreement pairs are sampled with replacement and are not independent
  trials. No batch-clustered uncertainty is estimated.
