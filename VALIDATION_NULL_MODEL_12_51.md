# Search-null calibration research — issues #12 and #51

Status: **research complete; negative result; no null model adopted; production
search remains uncalibrated.** No p-values, q-values or FDR filtering are
enabled. Neither issue is closed by this work.

This report separates four things that are easy to conflate:

- **Verified numerical behavior** — the analysis code reproduces the arithmetic
  and fitted-model behavior it claims (software/tests).
- **Empirical calibration evidence** — held-out measurements on one pinned
  MassBank slice.
- **Unresolved statistical assumptions** — assumptions not established by this
  slice.
- **Unsupported significance claims** — any p/q-value or FDR statement beyond
  the evidence below.

Harness: `validation/statistical_validation_12_51.py` (opt-in, NumPy + SciPy +
Matplotlib for plots; no production change).
Result record: `validation/massbank-2026.03-statistical-validation-12-51.json`.
Calibration plots: `validation/statistical-validation-12-51-plots/`.

## 1. Experimental design (A)

### Dataset and license

| Field | Value |
|---|---|
| Library | MassBank `2026.03`, NIST-format MSP (`MassBank_NISTformat.msp`) |
| License / DOI | CC-BY-4.0, DOI `10.5281/zenodo.3378723`; data not committed |
| SHA-256 | `cf49e1b293f1c8c1b4a645123638826eea70db656bd76e09ea0c47a1a56fc269` (verified) |
| Total records | 139,006 |
| Eligibility | MS2, stated polarity, InChIKey present, precursor 100–1200 Da, 5–300 peaks, ≥1 peak below precursor |
| Eligible records | 59,060 positive; 24,260 negative |
| Scoring | MSMCP `ClassicalScorer`, ±0.02 Da, query-order greedy matching |
| Seed | `20261218` |

### Held-out partitions and leakage controls

Identity was grouped at the **InChIKey connectivity block (first 14
characters)** so stereoisomers/isotopologues cannot cross the query/library
split. Query and library compound skeletons are disjoint; exact peak-profile
duplicates were removed; cross-partition pairs with cosine ≥0.95 (checked in
both directions, with reverse checks for forward ≥0.90) were removed; query
sets were also screened for exact/near duplicates.

| Slice | Queries | Library | Controls |
|---|---:|---:|---|
| Positive null calibration | 200 | 10,000 spectra / 4,048 compound skeletons | 1 near-duplicate query rejected from 225 candidates; library: 28 exact-profile duplicates, 207 cross-partition near-duplicates removed; max symmetric cross-partition score `0.9494` |
| Negative transfer slice | 100 | 2,000 spectra / 1,370 compound skeletons | 1 near-duplicate query rejected from 120; library: 11 exact duplicates, 20 cross-partition near-duplicates removed; max symmetric cross-partition score `0.9458` |
| Ground-truth evaluation | 100 compounds (2+ spectra per full InChIKey) | 2,000 spectra = 100 true references + 1,900 wrong references (2000 compound skeletons) | True reference is the only library spectrum of that compound; true queries/references distinct profiles; 3 exact duplicates + 29 cross-partition near-duplicates removed from wrong candidates; max symmetric cross score `0.9482` |

The evaluation true reference shares the query's full InChIKey — that is the
intended ground-truth positive — but no other spectrum of that compound is in
the evaluation library. All wrong targets are different compounds. Even with
this identity ground truth, only **41/100** true references rank first and true
target scores have 11 % zeros (median `0.412`, p90 `0.975`), showing that
same-library identity labels are a hard, imperfect benchmark rather than a
trivial recovery test.

### Decoy strategies and comparison sets

1. **Permutation decoys (legacy strategy)** — keep library m/z values,
   deterministically shuffle intensities (up to 4 attempts), skip non-permutable
   spectra. Fit and held-out decoy draws are independent; 2,000 train + 2,000
   held-out decoys per query, plus 5,000 evaluation decoys per query.
2. **Known-negative target pairs** — score queries against the identity-disjoint
   library; all 2,000,000 positive and 200,000 negative query–library pairs are
   known non-matches by construction (subject to library annotation errors).
3. **Precursor-matched decoys/targets** — repeat the comparison within generic
   5 ppm, TOF 15 ppm and ion-trap 0.5 Da precursor windows.
4. **Target–decoy competition (TDC)** — threshold-based q-estimator using the
   same permutation decoy sample, scaled to library size with a +1 correction.

No decoy strategy is assumed exchangeable with true known negatives; the
comparison is measured.

## 2. Null-distribution characterization (B)

### Real zero mass and positive tail

| Slice | Set | Zero mass | Mean | p95 | p99 | p99.9 | Max |
|---|---|---:|---:|---:|---:|---:|---:|
| Positive targets (2,000,000 pairs) | known negatives | **67.92 %** | 0.00875 | 0.0370 | 0.2081 | 0.6119 | 0.9494 |
| Positive (100,000 scores) | permutation decoys | **65.63 %** | 0.00812 | 0.0378 | 0.1820 | 0.4885 | 0.9826 |
| Negative targets (200,000 pairs) | known negatives | **84.06 %** | 0.00399 | 0.00666 | 0.0890 | 0.6020 | 0.9458 |
| Negative (60,000 scores) | permutation decoys | **84.03 %** | 0.00326 | 0.00599 | 0.0719 | 0.4708 | 0.9694 |

The synthetic ~95 % zero mass is **not** a universal property of real data: real
MassBank zero mass is 67.9 % positive / 84.1 % negative. It remains strongly
zero-inflated, and the positive distribution is heavy-tailed and bounded at 1;
a single unbounded-tail shape is not implied.

### Target–decoy exchangeability is limited and worsens in the upper tail

| Positive slice survival threshold | Target fraction | Permutation-decoy fraction | Target/decoy ratio |
|---|---:|---:|---:|
| ≥0.05 | 0.04044 | 0.04093 | 0.99 |
| ≥0.10 | 0.02292 | 0.02182 | 1.05 |
| ≥0.20 | 0.01051 | 0.00859 | **1.22** |
| ≥0.30 | 0.00582 | 0.00421 | **1.38** |
| ≥0.50 | 0.00184 | 0.00093 | **1.98** |

Negative slice: ratios rise from 1.15 at 0.05 to **1.63 at 0.50**. Known-negative
target spectra include structural analogs/shared fragments, while permutation
decoys preserve m/z sets but break intensity patterns; the tails diverge even
when the bulk agrees (max CDF difference on quantile grid 0.023 positive,
0.0027 negative).

### Precursor constraints concentrate wrong targets and worsen exchangeability

| Positive precursor gate | Eligible target pairs | Queries with candidates | Zero mass | Mean | p95 | p99 | Target/decoy tail ratio at 0.5 (matched decoys) |
|---|---:|---:|---:|---:|---:|---:|---:|
| None | 2,000,000 | 200 | 67.9 % | 0.0087 | 0.0370 | 0.208 | 1.98 |
| Generic 5 ppm | 274 | 65 | 16.1 % | 0.187 | 0.860 | 0.942 | **3.79** |
| TOF 15 ppm | 337 | 79 | 22.3 % | 0.166 | 0.837 | 0.939 | **4.17** |
| Ion-trap 0.5 Da | 4,256 | 185 | 56.2 % | 0.031 | 0.189 | 0.744 | **2.48** |

Precursor matching selects wrong compounds sharing precursor mass, which are
enriched for shared fragments and structural analogs. A global decoy null is
therefore invalid under precursor-gated search; precursor-matched decoys reduce
but do not eliminate the gap (at 0.5, target fractions remain 2.5–4.2× matched
decoys).

### Peak density and library composition

- Positive query peak bins: zero mass falls from 75.7 % (5–20 peaks) to 63.3 %
  (21–50), 49.2 % (51–100) and 44.3 % (101–300); p99 is 0.227, 0.154, 0.226,
  0.231 respectively. Shape and body mass change materially with peak density.
- Positive vs negative mode composition differs strongly (67.9 % vs 84.1 % zero;
  p99 0.208 vs 0.089), so a single null fitted across modes/composition is
  unsupported.
- Library-size dependence (positive nested prefixes of 100 → 10,000): pair-level
  zero mass stays ~67–69 %, but per-query maximum wrong score rises (median
  0.117 → 0.763; p95 0.674 → 0.946) and pairs ≥0.5 rise from 34 to 3,687. Library
  size changes the selected maximum/rank statistic and multiplicity, not the
  pair-level zero rate; it cannot be ignored in significance calibration.

## 3. Held-out calibration and alternatives (C)

Per-query models were fit on 2,000 decoys and evaluated on 2,000 independent
held-out decoys and on known-negative target pairs. Alternatives were: empirical
decoy counts, existing fitted GPD (`fit_upper_tail`, 10 % tail), GPD tail
fractions 5 % and 20 %, and a zero-inflated bounded Beta on positive scores.

### Existing fitted GPD behavior on 200 positive queries

| Parameter / floor | Observed |
|---|---:|
| threshold | median 0.00521; 30/200 fits at threshold 0 |
| shape xi | median +0.370; p95 +0.491; 12/200 at ≥0.49 (near `_XI_LIMIT` 0.5) |
| model fallback | 0/200 exponential fallbacks; all MoM GPD |
| p(1.0) point estimate | median `1.92e-5`; p95 `3.13e-4`; max `1.57e-3` |
| q floor at m=100,000 | >0.05 for **165/200** queries; ≥1 for **119/200**; median uncapped `1.92` |

### Held-out p-value calibration (positive slice)

If null p-values are valid, `P(p ≤ α) ≤ α`. Values below are mean fractions
across queries (95 % query-bootstrap intervals are in the result JSON).

| Method | Eval set | α=0.001 | α=0.005 | α=0.01 | α=0.05 | α=0.10 | α=0.25 |
|---|---|---:|---:|---:|---:|---:|---:|
| Empirical | held-out decoy | 0.00093 | 0.00468 | 0.00972 | 0.04720 | 0.09076 | 0.20120 |
| Empirical | known-negative target | **0.00130** | **0.00588** | **0.01157** | 0.05097 | 0.09383 | 0.19991 |
| Fitted GPD | held-out decoy | **0.00175** | **0.00604** | 0.00995 | 0.03674 | 0.09076 | 0.20120 |
| Fitted GPD | known-negative target | **0.00233** | **0.00748** | **0.01205** | 0.04035 | 0.09383 | 0.19991 |
| GPD tail 5 % | known-negative target | **0.00204** | **0.00661** | 0.01091 | 0.05097 | 0.09383 | 0.19991 |
| GPD tail 20 % | known-negative target | **0.00273** | **0.00888** | **0.01392** | 0.04038 | 0.06887 | 0.19991 |
| Zero-inflated Beta | known-negative target | 0.00187 | **0.00609** | 0.01136 | **0.06772** | **0.14114** | **0.26300** |

Negative transfer slice confirms the failure: fitted GPD target fractions are
`0.00326` at α=0.001, `0.00785` at 0.005, `0.03047` at 0.05; Beta is `0.00193`,
`0.00656`, `0.06745`. Empirical target fractions are `0.00136`, `0.00617`,
`0.04719`.

**Existing fitted GPD is anti-conservative in the extreme tail** (2.3× nominal at
α=0.001 on positive known negatives; 3.3× on negative). Changing tail fraction
does not fix it. Beta over-produces moderate p-values (6.8 % vs 5 % at α=0.05)
and has an artificial endpoint floor.

### Upper-tail survival disagreement (positive known-negative targets)

| Score threshold | Observed target survival | Fitted GPD predicted | Observed / predicted | Held-out decoy observed |
|---|---:|---:|---:|---:|
| ≥0.20 | 0.01051 | 0.00742 | **1.42×** | 0.00798 |
| ≥0.30 | 0.00582 | 0.00319 | **1.82×** | 0.00409 |
| ≥0.50 | 0.00184 | 0.000761 | **2.42×** | 0.00122 |
| ≥0.70 | 0.000640 | 0.000253 | **2.53×** | 0.000420 |

Even on its own held-out decoy distribution, fitted GPD under-predicts observed
tail survival at ≥0.5 (0.00122 observed vs 0.000761 predicted, 1.60×) and ≥0.7
(1.66×). On negative targets at ≥0.5 it predicts `0.000386` vs observed
`0.00149` (**3.86× optimistic**). The tail is optimistic in exactly the region
used to claim significance.

### Ground-truth empirical FDR at nominal q ≤ 0.05

Evaluation: 100 query compounds × library sizes 200–2,000 (one true same-full-
InChIKey reference per query plus wrong references); BH q-values from p-values
or TDC q-values; batch FDR is the mean per-query false-discovery proportion
(zero for no discoveries) with query-level bootstrap 95 % CI; pooled FDP is
shown separately because it is not batch FDR.

| Library size | Method | Batch FDR [95 % CI] | Pooled FDP | Discoveries / false | Power |
|---:|---|---:|---:|---:|---:|
| 200 | Empirical | 0.050 [0.015, 0.090] | 0.225 | 40 / 9 | 0.31 |
| 200 | Fitted GPD | **0.127 [0.077, 0.182]** | 0.380 | 71 / 27 | 0.44 |
| 200 | GPD tail 5 % | **0.123 [0.072, 0.178]** | 0.382 | 68 / 26 | 0.42 |
| 200 | GPD tail 20 % | **0.147 [0.095, 0.205]** | 0.405 | 84 / 34 | 0.50 |
| 200 | Zero-inflated Beta | **0.105 [0.060, 0.155]** | 0.292 | 65 / 19 | 0.46 |
| 500 | Empirical | 0.015 [0.000, 0.040] | 0.750 | 4 / 3 | 0.01 |
| 500 | Fitted GPD | **0.158 [0.097, 0.221]** | 0.538 | 65 / 35 | 0.30 |
| 1,000 | Empirical | 0.010 [0.000, 0.030] | 1.000 | 4 / 4 | 0.00 |
| 1,000 | Fitted GPD | **0.177 [0.114, 0.246]** | 0.697 | 76 / 53 | 0.23 |
| 2,000 | Empirical | 0.000 (0 discoveries) | — | 0 / 0 | 0.00 |
| 2,000 | Fitted GPD | **0.151 [0.091, 0.224]** | 0.758 | 62 / 47 | 0.15 |
| 2,000 | Zero-inflated Beta | **0.222 [0.155, 0.301]** | 0.640 | 86 / 55 | 0.31 |

TDC produced zero discoveries at q ≤ 0.10 for all tested sizes (and zero at
q ≤ 0.20 except 11 at m=2,000); its conservative +1 estimator cannot rescue
this single-true-target setting, and exchangeability is independently refuted.
Empirical q-values happen to show batch FDR 0.050 at m=200 but with 34/100
queries having discoveries, 40 discoveries / 9 false, pooled FDP 0.225 and a CI
including 0.05; at m≥500 its finite-sample floor produces near-zero power.
No method demonstrates controlled FDR across library sizes.

## 4. Minimum reportable significance and uncertainty

All q floors use the top-rank BH factor `m` (p × m; BH q is capped at 1, so
uncapped values show how far above 1 the floor actually is).

| Library size m | Fitted GPD median point floor | Empirical floor n=2,000 | Empirical floor n=20,000 | 95 % upper floor n=2,000* | 95 % upper floor n=20,000* |
|---:|---:|---:|---:|---:|---:|
| 1,000 | 0.019 | 0.500 | 0.050 | 0.150 | 0.015 |
| 10,000 | 0.192 | 4.998 | 0.500 | 14.967 | 1.498 |
| 100,000 | **1.920** | **49.975** | **4.998** | **149.674** | **14.978** |

\* One-sided 95 % zero-exceedance binomial bound `1 - 0.05^(1/n)` per decoy
sample, multiplied by m. This is an uncertainty floor on the empirical tail,
not a model point estimate.

- At m=100,000, the sample-size/uncertainty floor remains far above 0.05; even at
  n=20,000, the 95 % upper floor is ~15. To make the 95 % upper floor ≤0.05 at
  m=100,000 with zero exceeded decoys requires **n ≥ 5,991,465** decoy scores.
- Sample-size experiment (one query, 20,000 held-out decoys): fitted p(1) point
  changes non-monotonically from `9.7e-7` (n=500) to `2.7e-6` (n=1,000) to
  `8.2e-6` (n=2,000), then `~1e-5` at n=10,000–20,000; fitted q floor at
  m=100,000 is 0.097, 0.269, 0.817, 0.847, 1.0, 0.978 across n=500…20,000.
  Predictions at score ≥0.3 remain ~2–4× below held-out observed counts at all n.
- Bootstrap uncertainty on that query: p(1) 95 % CI spans `[1.60e-7, 2.34e-5]`
  (~146×) at n=2,000 and `[5.67e-6, 1.37e-5]` (~2.4×) at n=20,000; p(0.5) CI
  is similarly wide. Point-floor differences from tail fitting are small
  compared with sampling/model uncertainty.

## 5. Computational performance at scale

Measured on the same host for one query; target scanning excludes file parsing.

| Target spectra | Target scan (s) | Legacy 40× decoy scoring (est., s) | Fixed 20,000 decoy scoring (s) |
|---:|---:|---:|---:|
| 100 | 0.0011 | 0.04 | 0.259 |
| 1,000 | 0.0112 | 0.45 | 0.259 |
| 5,000 | 0.0522 | 2.09 | 0.259 |
| 10,000 | 0.1038 | 4.15 | 0.259 |
| 25,000 | 0.2354 | 9.42 | 0.259 |
| 50,000 | 0.4653 | 18.61 | 0.259 |
| 100,000 | **1.233** | **49.32** | **0.259** |

Fixed-sample overhead: decoy generation 0.179 s + scoring 0.259 s + fit 0.001 s
= **0.439 s** for 20,000 decoys. At 100,000 targets, scan + fixed overhead is
~1.67 s vs ~50.6 s for the legacy multiplier-40 decoy scan (including target
parse/iteration 8.17 s for a fresh file read); the fitted-tail approach does
solve the computational cost that motivated #12, but it does not solve
calibration or the floor. No 100,000-spectrum full end-to-end search with
multiple queries was run; this is a measured single-query scaling benchmark.

## 6. Counterexamples

1. **Optimistic upper tail** — query `Drometrizole` (index 14552), score 0.5:
   fitted GPD survival `0.00648` vs independent held-out decoy observed
   `0.0135` (2.08× higher).
2. **Known-negative high-scoring wrong target** — `N-Alpha-acetyllysine` vs
   `Icaridin acid` (different InChIKeys, precursors 189.123 / 244.154) scores
   `0.9494`, just below the 0.95 leakage guard. Wrong targets are not all
   zero/low-score; tail exchangeability cannot be assumed.
3. **Nominal 5 % FDR counterexample** — at m=200 (evaluation library), fitted GPD
   yields batch FDR `0.127` [0.077, 0.182], 27 false of 71 discoveries, pooled
   FDP `0.380`; Beta yields `0.105`; empirical yields `0.050` batch but pooled
   FDP `0.225` (9/40) and wide CI. Nominal q=0.05 does not establish 5 % error
   control.
4. **Floor counterexample** — at m=100,000 the median fitted point q floor is
   `1.92` (capped to 1), the n=2,000 empirical floor is `49.98`, and the 95 %
   zero-exceedance upper floor is `149.67`. No hit can pass 0.05; a “lighter”
   tail that erased this floor is refuted by held-out survival and FDR.
5. **Precursor-gate exchangeability counterexample** — within generic ±5 ppm,
   the target-to-matched-decoy tail ratio at score 0.5 is **3.79×**; global
   permutation decoys underestimate the wrong-target tail.
6. **Zero-threshold / boundary fits** — 30/200 positive queries fit the GPD at
   threshold 0 (the sample's 10 % tail is still within the zero spike), and
   12/200 have xi ≥0.49 near the model's shape limit; the “upper tail” is often
   dominated by the zero/body boundary rather than a clean exceedance sample.

## 7. Decision and recommendation (D)

**Do not activate p-values, q-values or FDR filtering. Do not adopt the existing
fitted GPD or any of the tested alternatives.** Issues #12 and #51 remain open
as research problems; this is a scientifically justified negative result, not a
closure.

- **Reject existing fitted GPD (MoM, 10 % tail):** anti-conservative held-out
  p-values in the extreme tail (2.3× nominal at α=0.001), optimistic upper-tail
  survival (2.4–3.9× on known negatives at score 0.5), empirical batch FDR
  0.12–0.18 vs nominal 0.05, and q floor exceeding 0.05 for 165/200 queries at
  m=100,000.
- **Reject tail-fraction variants (5 %, 20 %):** same optimism; changing the
  threshold trades floor for calibration but fixes neither.
- **Reject zero-inflated Beta on positives:** bounded support is attractive but
  the MoM fit is anti-conservative at α=0.05 (6.8 % vs 5 %), has an artificial
  endpoint floor, and shows empirical batch FDR 0.11–0.22.
- **Do not adopt target–decoy competition based on this evidence:** permutation
  decoys are not exchangeable with known negatives (upper-tail ratios 1.6–4.2×),
  and the evaluated conservative TDC estimator produced no discoveries at
  q≤0.10 on the ground-truth set.
- **Empirical decoy counting is honest but insufficient:** it is conservative in
  the body but still fails super-uniformity on known-negative targets at the
  extreme tail and cannot express q below its sample-size floor; at 100,000
  library spectra that floor is ~50 with 2,000 decoys and ~5 with 20,000 decoys,
  and the 95 % uncertainty floor requires ~6 million decoys.
- **Performance is not the remaining blocker:** target scanning scales to
  100,000 spectra in ~1.2 s per query on this host; fixed decoy fitting is cheap.
  The blocker is statistical validity.

Required before any future model can be considered:

1. Independent, identity-confirmed query/reference acquisitions separated by
   compound, acquisition batch and laboratory, not only same-library InChIKey
   labels; audit label errors.
2. Prespecified null/decoy generation matched to acquisition context and
   precursor gate, with measured target–decoy exchangeability (including
   structural analogs) rather than an assumed transformation.
3. Held-out calibration of the full score range with uncertainty-qualified
   p-values, empirical FDR with power/discrimination, and multiplicity
   justification (BH assumptions/dependence or a validated alternative).
4. A sample-size/uncertainty budget that can support the claimed q floor at the
   intended library scale; if that requires millions of decoys or a hierarchical
   model, state it and budget for it.
5. Explicit owner approval of any production contract change. No optimistic or
   unbounded tail may be selected merely to remove the floor.

## 8. Reproduction

```sh
# From an MSMCP worktree with NumPy/SciPy/Matplotlib available:
PYTHONPATH="$PWD/src" python3 \
  validation/statistical_validation_12_51.py \
  --data /path/to/MassBank_NISTformat.msp \
  --out validation/massbank-2026.03-statistical-validation-12-51.json \
  --plots-dir validation/statistical-validation-12-51-plots
```

Recorded runtime: **152 s** on one host for the full run (2M target pairs,
100k permutation decoys for exchangeability, 200/100 query per-query model fits,
ground-truth evaluation, sample-size experiment and 100k performance benchmark).
The fast gate does not execute this opt-in harness; the result JSON records the
script SHA-256, dataset SHA-256 and all parameters.

## 9. Limitations and unresolved assumptions

- One MassBank release and one host; positive primary + negative transfer slice,
  not multiple laboratories/instruments/batches. InChIKey labels are not
  independently audited; same-library spectra can be acquisition-distinct or
  annotated differently.
- Permutation decoys are synthetic null draws, not independent experimental
  acquisitions; known-negative target pairs include structural analogs and are
  correlated within a query. Pair-level counts are not independent replicates;
  query-level means and bootstrap CIs are reported where used.
- The GPD/Beta comparisons use method-of-moments closed forms, matching the
  existing utility; no MLE/proper scoring-rule model selection or hierarchical
  shrinkage was run. Tail-fraction changes are sensitivity checks, not new
  adopted models.
- The ground-truth evaluation has 100 query compounds and modest power; batch
  FDR estimates have wide bootstrap intervals. InChIKey equality is not a
  validated chemical identification.
- Performance is single-host classical-scoring scaling; no claim is made for
  matchms, embeddings or network/distributed costs. Only ±0.02 Da classical
  scoring was tested.
- No p/q/FDR claim is supported by this work; all significance claims remain
  withdrawn in production.
