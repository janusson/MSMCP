# Acquisition-aware QC evidence — bounded follow-up on PR #136 (#17)

This is a dependent development branch for issue #17, based on PR #136 at
`d4d6c8f` (PR #136 is not merged to `main`). It extends `generate_qc_summary`
with a bounded, additive compact evidence section that consumes the mzML
declarations preserved by PR #136. Production scoring, ranking,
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

- `src/msmcp/acquisition_evidence.py`: representation-aware noise-floor status,
  unambiguous precursor resolution, fragment-region arithmetic, bounded MS1
  tracker/association, isolation composition, declared `MS:1003167` and
  `MS:1000236` evidence.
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
