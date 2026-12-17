# Acquisition-aware QC evidence — bounded follow-up on PR #136 (#17)

This is the bounded follow-up on `main` for issue #17, based on merged PR #136
(`a56ae15`). It extends `generate_qc_summary` with a bounded, additive compact
evidence section that consumes the mzML declarations preserved by PR #136.
Production scoring, ranking,
identification-confidence and FDR behaviour are unchanged; the tool input
schema and existing sections are unchanged.

The earlier signal-distribution slice in
[`acquisition-aware-qc-evidence.md`](acquisition-aware-qc-evidence.md) remains
historical evidence. This follow-up implements the unambiguous subset and keeps
the unsupported quantities explicitly unsupported.

## Definitions and interpretation rules

### 1. Empirical intensity background / noise floor — not estimated

No numeric noise-floor estimate, SNR or `k·MAD` cutoff is reported. The report
states representation/status counts (and per-spectrum rows where evaluated
evidence exists). The noise-floor applicability status vocabulary is:

| Status | Meaning |
|---|---|
| `unsupported_centroided_peak_list` | The source states a centroided peak list: retained peaks are post-peak-picking features, not samples of a noise-only population. |
| `unsupported_profile_without_validated_noise_model` | The source states profile representation: baseline samples may be present, but sampling density, smoothing, processing, intensity scale and any noise-only region are not standardised or declared. Median/MAD or `k·MAD` is not treated as a physical noise floor. |
| `unsupported_representation_unknown` | The source does not state centroid/profile; whether values are retained peaks or sampled profile points is ambiguous. |

A defensible noise-floor or SNR claim requires additional evidence and a
scientific decision: a validated noise-only sampling model (for example a
matched blank or a justified local baseline region), acquisition/processing
metadata sufficient to interpret profile sampling and smoothing, a specified
noise distribution/estimator (including any MAD consistency factor or `k`), and
prespecified calibration/acceptance criteria validated on held-out instrument
and processing batches. Until then, the existing descriptive median/MAD of
finite positive values remains descriptive only.

`msmcp.background_evidence` now supplies deterministic primitives for the
applicable subset without changing the QC tool input schema: a caller must
explicitly declare background samples with `origin="declared_background"`.
`origin="centroid_peaks"` and `origin="profile_samples"` return explicit
`not_applicable_*` statuses and no threshold (descriptive statistics remain
available), so recorded centroid features are never silently treated as
background. `generate_qc_summary` has no declared background sample input, so
it reports that no median+k*scale threshold is evaluated.

### 1.1 Robust background estimator contract and validation

The primitive supports `median + k*scale` with three explicitly named scales:

| Estimator | Scale | Distributional assumption |
|---|---|---|
| `mad_unscaled` | median absolute deviation | none beyond location/scale; threshold is on the unscaled MAD |
| `mad_scaled` | `1.4826 * MAD` | approximately Gaussian deviations |
| `iqr_scaled` | `IQR / 1.3489795003921634` | approximately Gaussian distribution (linear-interpolated quartiles) |

The characterization reports counts (total, finite, positive, zero, negative,
non-finite), median, MAD, IQR, scale, `k`, estimator and threshold. It refuses a
threshold — returning status and no numeric cutoff — when samples are
insufficient, have no finite values, contain negative values, are
zero-inflated/censored above the stated limit, contain values at or below a
declared censoring floor, reach a declared saturation value above the stated
limit, or have zero/non-finite robust scale. `k` must be a finite positive
number and is never silently defaulted after an invalid value.

`validation/background_estimators_17.py` produces the deterministic receipt
`validation/background-estimators-17.json` (seed `20261217`, independent
validation draw seed `20261218`, 200,000 validation points, NumPy version
recorded). On synthetic ground truth:

- Gaussian(loc=10, scale=2), `k=3`: `mad_unscaled` threshold 14.16 had
  validation tail fraction 0.0193, while `mad_scaled` (16.13) and `iqr_scaled`
  (16.14) gave 0.00119 and 0.00118, close to the Gaussian 3-sigma tail 0.00135.
- Lognormal and heavy-tailed folded-t scenarios showed materially different
  tail fractions (e.g. lognormal 0.0295-0.0334 for scaled estimators), so the
  Gaussian consistency factors are reported with their assumption and are not
  treated as distribution-free calibration.
- Sparse, constant/zero-MAD, zero-censored, saturated and negative scenarios
  returned explicit `insufficient_samples`, `zero_scale`,
  `zero_inflated_or_censored`, `saturated` and `negative_values_present`
  statuses with no threshold.

The script also reads three pinned experimental OpenMS mzML fixtures
(BSD-3-Clause; source and SHA-256 recorded in the receipt and
`tests/data/acquisition/README.md`). Those fixtures are **centroided peak
lists, not background ground truth**: their required result is
`not_applicable_centroid_peak_list`. As a labelled diagnostic counter-example,
treating those centroid arrays as declared background would have produced
`evaluated` for the four Let-7/yeast spectra and `insufficient_samples` for the
eight sparse one-peak spectra — demonstrating why the origin guard is required,
not validating a noise model. No real profile spectrum with independent
background ground truth was available in the repository, so profile background
characterization remains applicable only when a future caller supplies a
declared background region/sampling model and independent validation data.

### 2. Fragment-region observations (centroided MS/MS only)

For a spectrum declared **centroid** with declared MS level ≥2 and one
unambiguous precursor m/z:

- observed peaks are finite positive m/z values with finite positive intensity;
- the **fragment region** is `m/z < precursor m/z` strictly (so the precursor
  and post-precursor/charge-reduced ions are not counted as fragment-region
  peaks); peaks with `m/z >= precursor m/z` are counted separately;
- the reported intensity fraction is
  `sum(I in fragment region) / sum(I over finite-positive observed peaks)`,
  calculated with `math.fsum`, on the source intensity scale (no rescaling);
- excluded non-positive/non-finite entries are counted, not converted to peaks.

A precursor m/z is unambiguous only when one precursor record exists and its
selected-ion m/z declarations yield one finite positive m/z in m/z units (or a
unitless declaration explicitly marked `unit_not_stated`), consistent with the
reader scalar. Multiple precursors, multiple selected-ion values, unsupported/
conflicting units, or absent m/z yield `not_evaluated_precursor_ambiguous` /
`not_evaluated_precursor_missing`. Profile spectra yield
`not_evaluated_profile_representation`; unknown representation yields
`not_evaluated_representation_unknown`; non-tandem spectra are
`not_applicable_not_tandem`.

This is a count of recorded fragment-region observations, **not** noise-supported
fragment authenticity, chemical assignment, or identification. No intensity
threshold classifies a peak as authentic, and no collision-energy equivalence is
inferred.

### 2.1 Diagnostic m/z coincidence detail

`msmcp.background_evidence.diagnostic_spectrum_evidence` separates observed
coincidence from background-supported detection. For each catalogue reference
within the inclusive tolerance it reports presence, whether the nearest observed
peak is unique (`matched_nearest_peak`) or tied
(`ambiguous_nearest_peak_tie`), matched/missing m/z, signed mass error in Da,
absolute error in ppm, recorded intensity, fraction of total finite-positive
intensity, MS-level/representation applicability and the caller-supplied
acquisition context. Background support is evaluated only when an explicit
evaluated background model is supplied; otherwise it is
`not_evaluated_no_declared_background_model`. Even above a declared threshold,
the label is background-support evidence only, never fragment authenticity,
chemical assignment or identification. `generate_qc_summary` adds a bounded
`Diagnostic Match Detail` subsection (nearest match, up to six rows) while
retaining the existing prevalence table and its denominator/context rules; the
QC tool has no background model, so every reported match states
`not_evaluated_no_declared_background_model`.

### 3. Precursor isolation — observed MS1 window composition, not purity

For a tandem spectrum with mzML acquisition context, exactly one precursor, and
`derived_isolation_bounds_mz` (target plus lower/upper offsets, all finite m/z,
physically admissible):

1. **Association.** If `precursor/@spectrumRef` is present, it must resolve in
   the retained MS1 history; resolution failure is reported and never silently
   replaced by another scan. Otherwise the nearest preceding MS1 scan is used.
   Both association paths require a stated positive/negative polarity matching
   between MS1 and MS2 and available nonnegative finite retention times with
   `MS1_rt <= MS2_rt`; the retention-time gap is reported. Missing/conflicting
   polarity or timing yields an explicit insufficient status.
2. **MS1 evidence.** The associated MS1 scan must be **centroid** representation
   with a readable finite-positive peak list. Profile or unknown MS1 scans are
   not peak-picked implicitly; they yield
   `ms1_representation_profile_unsupported` / `ms1_representation_unknown`.
3. **Window composition.** Observed MS1 peaks inside the inclusive derived
   bounds are retained. The precursor peak candidate is the nearest observed
   MS1 peak to the selected-ion m/z; its signed residual is reported. No
   mass-tolerance acceptance or peak deconvolution is applied, and an exact
   nearest-peak tie is reported as `ambiguous_ms1_precursor_peak_tie`.
4. **Reported fraction.** `precursor_intensity_fraction` is
   `precursor_peak_intensity / sum(window peak intensities)` using `math.fsum`.
   It is an observed MS1 intensity fraction **under an unverified
   equal-response/equal-transmission assumption**, not isolation purity. The
   supported mzML context does not encode an m/z-resolved transmission profile;
   any `MS:1000236` transmission declaration is reported as raw evidence
   (`declared_without_mz_resolved_window_profile`) rather than used as if it
   were a window transmission curve.
5. **Source-declared purity.** `MS:1003167` (`MSn-1 isolation window precursor
   purity`) is reported verbatim when present with one finite value in `[0, 1]`,
   labelled source-declared and not independently verified. Absent, invalid or
   conflicting duplicate values remain explicit (`absent`, `invalid_value`,
   `multiple_values`).
6. **Observed isolation interference (not purity).**
   `msmcp.acquisition_evidence.isolation_interference_evidence` takes the
   associated MS1 window peaks and precursor peak index and reports the number
   and summed intensity of *other* observed peaks inside the declared bounds,
   their fraction of observed window intensity under the same equal-transmission
   assumption, and the nearest other peak distance with an explicit
   `no_other_peaks` / `nearest_other_peak_unique` / `nearest_other_peak_tie`
   status. These are window-occupancy observations only: they do not measure
   which ions were transmitted, co-isolated analyte abundance, or precursor
   purity, and no composite interference score is created.

Missing/ambiguous isolation bounds, precursor outside declared bounds, no MS1
peaks in the window, multiple precursors, lack of mzML acquisition context
(MGF/imzML), and missing history/evicted history are explicit statuses. The
single-pass MS1 history is a resource bound: the last 16 MS1 spectra and at most
250,000 retained peak values; references beyond that are reported insufficient,
not silently substituted.

True isolation purity would additionally require a validated transmission/
response model across the isolation window (including instrument, charge-state
and m/z dependence), a scientifically justified MS1 time-association tolerance
and co-elution assessment, MS1 peak-picking/deconvolution validation for
profile data, and independent reference measurements. No composite confidence
score, candidate-ranking change, or FDR change is produced.

## Implementation and validation evidence

- `src/msmcp/background_evidence.py`: transport/render-independent deterministic
  primitives for declared-background estimator characterization, applicability
  guards, peak-vs-background classification and per-reference diagnostic
  coincidence observations. Reusable by MassPilot without importing MCP tools or
  Markdown rendering.
- `src/msmcp/acquisition_evidence.py`: representation-aware noise-floor status,
  unambiguous precursor resolution, fragment-region arithmetic, bounded MS1
  tracker/association, isolation composition, observed isolation-interference
  counts/fractions/nearest-other status, declared `MS:1003167` and `MS:1000236`
  evidence.
- `validation/background_estimators_17.py` and
  `validation/background-estimators-17.json`: deterministic synthetic
  estimator comparison and real-fixture applicability/misuse diagnostic receipt
  with dataset SHA-256 provenance and recorded environment versions.
- `tests/test_background_evidence.py`: independent arithmetic tests for the
  three estimators, origin/insufficiency/censoring/zero-MAD/saturation/negative
  statuses, intensity classification, diagnostic error/intensity/context/tie
  records, isolation-interference arithmetic and receipt provenance.
- `src/msmcp/tools/qc.py`: additive compact
  `### Acquisition-Aware Evidence (bounded; not confidence or purity)` section
  with aggregate status counts and up to six per-spectrum rows for spectra with
  evaluated fragment-region or isolation composition evidence; existing sections,
  inputs and versioned contracts remain compatible, and report growth remains
  within the existing eval context budget.
- `tests/data/acquisition_evidence_fixtures.json`: **SYNTHETIC** independently
  calculated arithmetic fixtures (fragment region fraction `40/100 = 0.4`;
  isolation window total `100`, precursor peak fraction `60/100 = 0.6`,
  retention-time gap `0.05 min`).
- `tests/test_acquisition_evidence.py`: synthetic mzML fixtures covering
  present/absent/conflicting units and selected ions, explicit and temporal MS1
  association, representation profile/unknown, timing/polarity failures,
  missing/conflicting bounds, outside-bounds precursor, empty window, tie,
  declared purity/transmission terms and bounded-history resource limits; plus
  pinned experimental OpenMS fixtures `let7.mzML`, `yeast.mzML` and
  `sparse-conversion.mzML` for source-context/fragment arithmetic and explicit
  absence statuses. `let7.mzML` fragment arithmetic is checked against an
  independent XML/base64 decoder in the test, not only the new module.

These checks validate the bounded software definitions and arithmetic. They do
not establish instrument noise performance, isolation purity, or identification
accuracy.
