# Critical assessment of the negative null-model result — issues #12 and #51

Date: 2026-12-18. Baseline: `origin/main`
`ef7efd1952cda40be3345bb36221ffdc46c4992f`; committed evidence
`VALIDATION_NULL_MODEL_12_51.md`,
`validation/statistical_validation_12_51.py`,
`validation/massbank-2026.03-statistical-validation-12-51.json`.
Production p/q/FDR remains disabled.

**Disposition: RESEARCH ONLY — negative result reproduced from the committed
analysis record; no null model adopted. Owner approved independent
entrapment/known-absent data acquisition and a prespecified validation protocol
on 2026-12-18; see
[`independent-dataset-validation-protocol-17-12-51.md`](independent-dataset-validation-protocol-17-12-51.md).**

## Reproduction and verification scope

The full 152 s real-data harness requires the external pinned MassBank
`MassBank_NISTformat.msp` asset (SHA-256
`cf49e1b293f1c8c1b4a645123638826eea70db656bd76e09ea0c47a1a56fc269`), which is
not stored in the repository. This assessment re-read the committed result
JSON, verified the reported aggregate values against the script's definitions,
and runs the fast software invariants (`tests/test_null_model.py`,
`tests/test_significance_safety.py`). The real-data run itself was not
repeated in this session; the prior receipt remains the sole real-data
evidence and its limitations remain in force.

Key committed values rechecked:

- Primary positive slice: MassBank 2026.03, seed `20261218`, classical cosine
  ±0.02 Da; 200 queries, 10,000 library spectra; 2,000 train + 2,000 held-out
  decoys per query; precursor and near-duplicate leakage guards applied.
- Real positive target zero mass 67.92 %, permutation-decoy zero mass 65.63 %
  (negative: 84.06 % / 84.03 %) — the synthetic ~95 % zero mass is not a
  universal property of real data.
- Target/permutation-decoy upper-tail ratio rises to 1.98× at score 0.5
  overall and **3.79×** under the generic ±5 ppm precursor gate.
- Existing fitted GPD: held-out empirical p≤0.001 is **0.00175** on decoys
  and **0.00233** on known-negative targets (anti-conservative), and observed
  survival at 0.5 is 0.001225 / 0.0018435 versus predicted 0.000761 (2.4×
  optimistic on known negatives).
- Nominal q≤0.05 at m=200 gives fitted batch FDR **0.127** [0.077, 0.182]
  (pooled FDP 0.380, 27/71 false) and empirical batch FDR 0.050 [0.015, 0.090]
  but pooled FDP 0.225 (9/40 false).
- At m=100,000 fitted median q floor is **1.92** (capped to 1); empirical
  floor with 2,000 decoys is ~50 and 95 % zero-exceedance uncertainty floor
  ~150; making the 95 % upper floor ≤0.05 would require ~5.99 million decoy
  scores.
- Performance is not the blocker: target scan at 100,000 spectra measured
  ~1.23 s/query; fixed 20,000-decoy overhead ~0.44 s/query.

## Why the tested null model failed

This is not a single implementation defect; several scientific assumptions are
independently violated:

1. **Exchangeability is false in the tail, especially under precursor gating.**
   Known-negative targets (including structural analogs/shared fragments) have
   a heavier upper tail than permutation decoys; precursor matching selects
   wrong compounds with shared precursor mass and shared fragments, raising the
   target/decoy ratio. Any global permutation-decoy null is therefore
   optimistically biased.
2. **The statistic is zero-inflated and bounded with an unstable positive
   tail.** A GPD fitted at the 10 % tail often sits at the zero/body boundary
   (30/200 queries at threshold 0; 12/200 near the shape limit), and held-out
   survival at 0.3–0.5 is 2–4× below observed. Tail-fraction variants (5 %,
   20 %) and the zero-inflated Beta alternative reproduce the anti-conservative
   behaviour; changing family/threshold does not restore calibration.
3. **Score dependence and library composition violate simple multiplicities.**
   Pairs within a query are correlated; scores depend on precursor gate,
   polarity, peak density and library-size maxima. A single BH factor over the
   full library size with an independent-pair null is not justified by this
   evidence, and empirical/target–decoy estimators fail power or exchangeability.
4. **Dataset/ground-truth limitations.** Ground truth is same-library InChIKey
   annotation, with 41/100 true references ranking first and 11 % true-target
   zero scores; label errors and library construction are not independently
   audited. Leakage was guarded, but one MassBank release/slice, one scorer,
   one tolerance and one positive-mode primary slice limit transferability.
5. **Uncertainty floors dominate.** Even a conservative empirical tail cannot
   support q≤0.05 at large library scale from 2,000–20,000 decoys, and the
   target–decoy competition estimator tested produced no discoveries at
   q≤0.10 for the ground-truth set.

## Alternative null hypotheses worth evaluating (only with new data)

The negative result does not prove no calibrated significance method exists;
it rejects the tested global pair-level nulls on this evidence. Scientifically
motivated next candidates require independent data before implementation:

- context-conditioned nulls (precursor window/mass error, polarity, peak
  density, instrument/activation) with measured exchangeability rather than
  assumption;
- entrapment/known-absent compound libraries from independent acquisitions,
  predeclared before seeing target scores, to measure empirical false-positive
  rates directly;
- hierarchical/composition-aware calibration that models per-query maxima and
  multiplicity, with held-out batch transfer and explicit uncertainty;
- target–decoy competition only with context-matched decoys and a prespecified
  estimator validated on held-out entrapment data.

No new model should be adopted merely to remove the q floor; an optimistic tail
is worse than no significance claim.

## Decision

**RESEARCH ONLY / negative result.** Keep production p-values, q-values, FDR
filtering and confidence claims disabled. Issue #12 and #51 remain open for
independent entrapment/context-matched data and prespecified calibration
experiments, not feature work in the release line.
