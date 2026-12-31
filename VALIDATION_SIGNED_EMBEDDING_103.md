# Signed embedding similarity scores — issue #103 decision report

Status: **measurement complete; owner adopted the raw signed embedding contract
in `[-1, 1]` (`msmcp.search.similarity.embedding.signed.v1`) on 2026-12-18.**
Classical similarity retains `[0, 1]` under `msmcp.search.similarity.v1`.
Clamping and non-negative rectification remain rejected; no probability,
confidence or calibrated error rate is implied. The adopted contract is
implemented in the `1.2.1` corrective release (`1.2.0` was withheld and is superseded); `1.1.0` fails closed outside `[0, 1]`.

Harness: `validation/signed_embedding_scores_103.py` (opt-in; requires real
DreaMS inference, no mock fallback).
Result record: `validation/massbank-2026.03-signed-embedding-103.json`.

## Evidence design and provenance

| Field | Value |
|---|---|
| Library | MassBank `2026.03`, asset `MassBank_NISTformat.msp` (CC-BY-4.0, DOI `10.5281/zenodo.3378723`) |
| SHA-256 | `cf49e1b293f1c8c1b4a645123638826eea70db656bd76e09ea0c47a1a56fc269` (verified) |
| Records | 139,006 total; 59,100 eligible under the declared filter |
| Filter | positive MS2 library spectra with InChIKey, stated precursor 100–1200 Da, 5–300 peaks, and ≥1 peak strictly below precursor m/z |
| Sample | seed `20261217`; 200 query spectra and 800 reference spectra, 160,000 query–reference pairs |
| Sample design | 200 query compounds each contribute one query spectrum and one same-InChIKey reference; 600 remaining references come from distinct other compounds |
| Model | MSMCP `DreaMSInferenceEmbedder`, method `dreams`, real inference (`backend="hf"`) |
| DreaMS code | pinned commit `dbec3a0b514a99e5056cfccde4559fda8cfe8129` |
| Embedding checkpoint | `embedding_model.ckpt`, SHA-256 `630ba2e5fd0d2ac288fe32772ed73f9bc7d0f4c45759490cc856a96087dd12f4` (verified), 1,241,290,418 bytes |
| Backbone checkpoint | `ssl_model.ckpt`, SHA-256 `4b73da583a4b4e4abef4bb3ab496dc12f716ed484ea0e4066ad45d6952856fef` |
| Runtime environment | Python 3.11.18, NumPy 1.25.0, PyTorch 2.2.1 |

This is a **real** foundation-model inference measurement, not mock output.
It is one positive-mode MassBank slice and one available encoder (LSM-MS2
weights remain unavailable upstream, issue #9). Scores are similarity
rankings; they are not identification probabilities, calibrated FDR values or
analytical validation of compound identity.

## Measured raw signed cosine distribution

All 160,000 pairs use the same L2-normalised real DreaMS embeddings and the same
stable cosine identity as the MSMCP scorer.

| Statistic | Raw signed cosine |
|---|---:|
| Minimum | `-0.30254` |
| p1 / p5 / p10 | `-0.13215 / -0.06694 / -0.03045` |
| Median | `0.10801` |
| p90 / p95 / p99 | `0.26584 / 0.31403 / 0.42136` |
| Maximum | `0.98671` |
| Mean / standard deviation | `0.11429 / 0.11819` |
| Negative pairs | **25,903 / 160,000 (16.19 %)** |
| Exact-zero pairs | 0 |

Negative raw cosines are common in this representative slice, not a rare edge
case. Every one of the 200 queries has at least one negative reference score
(27–426 negative candidates per query; median 110.5). Under the current
fail-closed `[0, 1]` rule, **200/200 fragment-only searches fail** (100 % query
failure) even though 161 of those 200 queries have their known same-InChIKey
compound at native rank 1; in 80.5 % of failed queries the fail-closed rule
discards a top-1 known-compound ranking.

Context gating changes the candidate count and therefore the failure frequency:

| Query context | Evaluated queries | Eligible candidates/query | Eligible negative pairs | Queries failing current contract |
|---|---:|---|---:|---:|
| Fragment-only (all 800 references eligible) | 200 | 800 always | 25,903 / 160,000 (16.19 %) | **200 (100 %)** |
| Generic `±5 ppm` precursor gate (MSMCP default) | 186 with ≥1 candidate | median 1, max 3 | 0 / 210 (0 %) | 0 (0 %) |
| Ion-trap `±0.5 Da` precursor gate | 200 | median 2, max 8 | 25 / 556 (4.50 %) | **23 (11.5 %)** |

A query with no stated precursor or a fragment-only peak-list reference is not
protected by the precursor gate, so the fragment-only failure rate is directly
relevant to exploratory library search. The 5 ppm default gate leaves so few
candidates on this same-compound-dominated split that it hides the signed-score
hazard; a wider unit-resolution gate already fails 11.5 % of queries.

## Alternatives compared on the same scores

The four alternatives are computed from the same real embeddings. The
non-negative-coordinate column is a **diagnostic ablation** (clip negative
embedding coordinates to zero, L2-renormalise, then cosine), not a trained
non-negative backend; it only illustrates the cost of imposing a non-negative
representation on the fixed pre-trained model.

| Property | Native signed | Clamp `max(0, c)` | Affine `(c+1)/2` | Non-negative coordinate ablation |
|---|---:|---:|---:|---:|
| Range on this slice | `[-0.3025, 0.9867]` | `[0, 0.9867]` | `[0.3487, 0.9934]` | `[0.1562, 0.9860]` |
| Mean / std | `0.1143 / 0.1182` | `0.1229 / 0.1057` | `0.5571 / 0.0591` | `0.3786 / 0.0662` |
| Negative pairs | 25,903 (16.19 %) | 0 | 0 | 0 |
| Score-0 pairs | 0 | **25,903 (16.19 %)** | 0 | 0 |
| Top-1 reference unchanged vs native | baseline | 200/200 | 200/200 | **187/200 (93.5 %)** |
| Top-5 set unchanged vs native | baseline | 200/200 | 200/200 | **59/200 (29.5 %)** |
| Top-10 set unchanged vs native | baseline | 200/200 | 200/200 | **12/200 (6.0 %)** |
| Top-20 set unchanged vs native | baseline | 200/200 | 200/200 | **1/200 (0.5 %)** |
| Queries with any full-order change | baseline | **200/200** | 0/200 | 200/200 |
| Absolute rank displacement (median / p95 / max) | — | `42 / 172 / 392` | `0 / 0 / 0` | `38 / 143 / 397` |
| Known-compound top-1 / 5 / 10 (native: 161 / 180 / 184) | 161 / 180 / 184 | 161 / 180 / 184 | 161 / 180 / 184 | **156** / 180 / 185 |
| Known-compound rank abs change (median / max) | — | 0 / 0 | 0 / 0 | 0 / 121 |
| Queries with a zero-tie group larger than one | 0 | **200/200** | 0 | 0 |

Threshold pair counts make the interpretation change explicit:

| Score cutoff | Native signed `≥ cutoff` | Clamp `≥ cutoff` | Affine `≥ cutoff` | Non-negative ablation `≥ cutoff` |
|---|---:|---:|---:|---:|
| `≥ 0.0` | 134,097 | 160,000 | 160,000 | 160,000 |
| `≥ 0.25` | 19,564 | 19,564 | 160,000 | 158,381 |
| `≥ 0.50` | 557 | 557 | 134,097 | 6,655 |
| `≥ 0.75` | 84 | 84 | 557 | 117 |

### Interpretation of each alternative

1. **Native signed cosine `[-1, 1]`.** Preserves the raw model geometry,
   ordering, zero point (orthogonality) and distinctions among negatively
   correlated candidates. No new ties. It is incompatible with any current
   client or validator that requires `[0, 1]`, and requires an explicit contract
   decision rather than an implicit relaxation of `msmcp.search.similarity.v1`.
2. **Clamp negatives to zero.** Retains positive scores and, on this slice,
   top-1/5/10/20 sets and known-compound top-k outcomes. However all 25,903
   negative pairs collapse into one exact tie at `0.0`; every query gains a
   zero-tie group of 27–426 candidates, and because stable tie-breaking falls
   back to library order, every query's full ordering changes (median rank
   displacement 42, max 392). A cutoff at `0.0` now admits 25,903 candidates
   that were negatively correlated. It hides rather than resolves negative
   similarity and destroys relative ordering among them.
3. **Affine rescaling `(c+1)/2`.** Strictly preserves ordering and ties on this
   slice (0 rank changes, all top-k sets identical), and maps the range into
   `[0, 1]`. It still changes numerical meaning: orthogonal `0.0` becomes
   `0.5`, the observed mean shifts from `0.114` to `0.557`, distances halve,
   and existing numeric cutoffs acquire a different raw meaning (`0.5` now
   means raw `≥ 0`, not `≥ 0.5`). Any use would need explicit disclosure and
   cutoff re-qualification.
4. **Non-negative backend restriction.** The fixed pre-trained DreaMS model is
   signed; forcing non-negative coordinates changes scores and rankings
   substantially (median rank displacement 38; only 0.5 % of top-20 sets
   survive; 5 known-compound top-1 hits lost). Simply rejecting negatives
   without changing the representation is the current fail-closed behavior,
   which fails 100 % of fragment-only queries in this slice. A genuinely
   non-negative model would require retraining or a different encoder, not a
   wrapper around this checkpoint.

## Representative cases

From the result JSON (names are source-supplied labels, not identifications):

- **Most negative pair:** `3(2'-Chlorophenyl)-7-hydroxy-4-phenylcoumarin`
  (index 125592) vs `TRA_p_280.1905_14.4` (index 59864): native `-0.30254`,
  clamp `0.0`, affine `0.34873`, non-negative ablation `0.17139`.
- **Query with most negative candidates:** `7-methoxy-4-methylcoumarin`
  (index 126402): 426 of 800 references negative; native range
  `[-0.25361, 0.59748]`.
- **Highest positive pair:** `PRZ_M282` replicate pair (indices 59872/60432):
  native `0.98671`, affine `0.99335`, non-negative ablation `0.98598`.
- **Largest non-negative-ablation change:** query 126402 vs
  `2-(tert-Butylamino)ethanol` (index 37506): native `-0.23256`, ablation
  `0.25749` (sign/meaning completely changed).

## Recommendation (owner decision required)

**Do not silently transform scores, discard negative candidates, or change the
public contract.** The scientific evidence supports the following decision
order:

1. **Preferred: define an explicit signed similarity contract for embedding
   methods only.** Keep classical cosine at finite `[0, 1]`; allow embedding
   methods (`dreams`, and `lsm-ms2` if weights become available) to return the
   exact finite raw cosine in `[-1, 1]`, ordered descending, with fail-closed
   rejection outside that range. This preserves ranking, zero-point
   interpretation and distinguishability of negative candidates. Because this
   changes the existing search score-domain contract, it requires an explicit
   owner decision on contract versioning (`msmcp.search.similarity.v1` cannot
   be widened implicitly), user-facing disclosure that negative scores mean
   anti-correlation/divergence rather than a mismatch verdict, and regression
   tests for `-1.0`, `+1.0`, `0.0`, non-finite and out-of-range values.
2. **If an unchanged `[0, 1]` client contract is mandatory:** choose an
   explicitly disclosed, versioned transformation rather than clamping.
   Affine rescaling is order- and tie-preserving on this slice, whereas clamping
   creates tens of thousands of artificial ties and destroys negative ordering;
   either choice requires re-qualifying numeric cutoffs and disclosure that
   scores are transformed, not raw cosine. Do not adopt either silently.
3. **Reject the non-negative backend restriction for the fixed DreaMS model.**
   Coordinate rectification severely distorts rankings; a non-negative
   encoder would need independent development and validation.

No decision is recorded as adopted here. The current production fail-closed
behavior remains unchanged until the owner selects a policy and approves the
corresponding contract, documentation and test changes.

## Reproduction

```sh
# Qualified environment with real DreaMS + pinned checkpoints; core MSMCP
# environment does not need DreaMS for tests.
PYTHONPATH=<msmcp>/src <dreams-env>/bin/python \
  validation/signed_embedding_scores_103.py \
  --data /path/to/MassBank_NISTformat.msp \
  --out validation/massbank-2026.03-signed-embedding-103.json \
  [--embedding-cache /path/to/cache.npz]
```

Without the embedding cache the 1,000-spectrum embedding pass took about
2.5 minutes on the measurement host; cached metric recomputation took about
30 s including dataset hashing and checkpoint hashing.

## Limitations

- One available real encoder (DreaMS); LSM-MS2 remains blocked on upstream
  weights (#9), so cross-encoder generality is untested.
- One positive-mode MassBank slice, 200 queries × 800 references, one seed;
  sample is enriched with known-compound references and is not a prevalence
  estimate for all libraries.
- The non-negative-coordinate result is a diagnostic ablation of the same
  embeddings, not a real non-negative model.
- Software tests/measurements do not establish compound identification,
  analytical accuracy or calibrated error rates.
