# Calibration, alignment and comparability — issue #18 vertical slice

This is the first bounded, deterministic vertical slice for issue #18. It
implements reusable numerical primitives in `msmcp.comparability` and a bounded
MCP interface, `assess_acquisition_comparability`. It does not edit source
spectra, silently recalibrate data, produce a single opaque score, or make
identification significance/confidence claims.

## Mass calibration and residual evidence

For an explicit anchor pair `(reference_mz, observed_mz)`:

- signed residual in Da is `observed_mz - reference_mz`;
- signed residual in ppm is `(observed_mz - reference_mz) / reference_mz * 1e6`;
- absolute Da/ppm magnitudes are reported separately.

`match_mass_anchors` matches explicit reference masses to observed finite-positive
peaks within a declared ppm or Da tolerance (inclusive window). It reports
nearest matches, unmatched references, equal-distance ties and instances where
one observed peak is selected by more than one reference as ambiguous; ambiguous
references are excluded from attributed matches.

Fitting (`fit_mass_calibration`) requires explicit `MassAnchorPair` values and
supports:

| Model | Parameters | Default minimum anchors | Calibration map |
|---|---|---|---|
| `offset_ppm` | constant ppm residual `c` | 3 | `observed / (1 + c / 1e6)` |
| `affine_da` | `residual_da = intercept + slope * (reference - center)` | 5 | `(observed - intercept + slope * center) / (1 + slope)` |

Anchor independence is explicit: each anchor without a `group` is its own group;
anchors sharing a group count once toward the default independence requirement.
Duplicate/conflicting reference, observed or label correspondences are refused
as `ambiguous_correspondence`. Affine fits report the centered design condition
number and refuse `ill_conditioned_design` above the declared threshold
(`1e8` by default), non-invertible affine maps, insufficient anchors and
insufficient independent groups.

Methods are `ols` and deterministic `huber` IRLS (`delta=1.345`, at most 100
iterations, median absolute residual scale with `1.4826` Gaussian consistency
factor). No random state is used.

Residual summaries include `n`, signed min/q25/median/q75/max, mean, sample
standard deviation, MAD, RMSE, median absolute residual, maximum absolute
residual and unit. For constant-offset and affine fits, leave-one-out parameter
sensitivity ranges are reported only when at least the minimum anchor count
remains after removing one anchor. These are deterministic finite-anchor
sensitivity ranges, **not confidence intervals**.

`validate_mass_calibration` evaluates a fitted model on separate held-out anchor
pairs and reports before/after residual summaries independently of the fitted
anchors. It refuses insufficient held-out anchors, invalid values and duplicate
correspondences. Generalization is labelled `improved_on_held_out` or
`not_improved_on_held_out` using median absolute residual. If training residual
improved while held-out did not, `overfit_suspected` is raised with an explicit
"diagnostic, not statistical proof" detail.

## Retention-time alignment

`fit_rt_alignment` takes explicit `RTAnchorPair` correspondences in minutes:

| Model | Parameters | Default minimum anchors | Alignment map |
|---|---|---|---|
| `constant_shift` | shift `alpha` | 3 | `reference = observed + alpha` |
| `affine` | positive slope `beta`, intercept `alpha` | 5 | `reference = alpha + beta * observed` |
| `piecewise_linear` | ordered monotone knots | 6 | linear interpolation between knots |

Constant/affine fits use OLS or the same deterministic Huber IRLS. Affine fits
require a positive finite slope (`non_monotonic_fit` otherwise), sufficient
independent anchors and a well-conditioned centered design. Piecewise linear
fits require strictly increasing observed and reference knots; duplicates are
refused as ambiguous and non-monotone mappings as `not_strictly_monotonic`.

Every alignment model carries the observed anchor coverage. `apply_rt_alignment`
returns `extrapolation_unsupported` and no aligned value outside that coverage;
held-out validation likewise returns `extrapolation_unsupported` rather than
inventing residuals outside the fitted range. Before/after residual
distributions, held-out validation and leave-one-out parameter sensitivity use
the same conventions as mass calibration.

## Comparability report

Comparability is split into three independent dimensions:

1. **Mass** — explicit signed ppm residuals, declared `tolerance_ppm`, minimum
   sample count (default 3).
2. **Retention time** — explicit signed min residuals, declared `tolerance_min`,
   minimum sample count.
3. **Acquisition context** — two explicit `AcquisitionComparabilityProfile`
   objects. Fields are `polarity`, `ms_level`, `activation_methods`,
   `collision_energy_ev`, `normalized_collision_energy_percent`, `precursor_mz`,
   `isolation_bounds_mz` and `analyser_terms`.

Each provided mass/RT evidence list produces an **observed residual range**
`[min, max]` with `kind="observed_residual_range"` and stated assumptions. It is
not a confidence interval and has no assumed coverage probability. Statuses are:

- `comparable_within_declared_tolerance` when the observed range lies inside
  `±tolerance`;
- `non_comparable_outside_declared_tolerance` when it does not;
- `insufficient_evidence` when fewer than the minimum residuals are provided;
- `insufficient_evidence_invalid_values` for non-finite residuals;
- `insufficient_evidence_not_provided` when a dimension was omitted.

Context comparison never defaults absent fields: a field absent on both sides is
`not_provided`, present on one side only is `insufficient_metadata`, conflicting
declared values are `conflict`, and matching values are `match`. Continuous
fields use equality at absolute tolerance `1e-9`; sequence fields are compared
as sets. Context statuses are `comparable_declared_fields_match`,
`non_comparable_conflict` or `insufficient_evidence`.

Overall status is precedence-based, not a score: any explicit `non_comparable`
dimension yields `non_comparable`; otherwise all required dimensions satisfying
their declared criteria yields `comparable_within_declared_criteria`; otherwise
`insufficient_evidence`. The separate dimension statuses, intervals and
assumptions remain in the report. Matching declared settings does not establish
delivered instrument performance or analytical equivalence.

## MCP interface

`assess_acquisition_comparability` is a read-only, offline, pure numerical tool
registered in `msmcp.tools.comparability`. Inputs are bounded: at most 1000
anchors per list, at most 1000 explicit residuals, finite positive tolerances,
validated m/z/RT domains, and explicit labels/groups up to 128 characters. It
accepts explicit anchors, optional separate held-out validation anchors, optional
explicit residual lists, declared model/method choices and optional paired
acquisition profiles. The tool does not read files and does not modify source
data.

Residual precedence is explicit: an explicit residual list is used for
comparability; otherwise held-out post-calibration/post-alignment residuals are
used when an evaluated fit and held-out anchors exist; otherwise the dimension
is reported as not provided/insufficient. The output schema version is `1.0`
and contains `parameters`, `residual_evidence_sources`, `calibration`
(fitted-anchor results and held-out validation results separately),
`comparability` (separate dimensions and intervals), `warnings` and
`interpretation_limits`. No composite confidence score exists.

## Validation

`validation/issue18_comparability_validation.py` writes the deterministic receipt
`validation/issue18-comparability-validation.json` (seedless deterministic
arrays; Python/NumPy/platform recorded). Checks include:

- known 18 ppm constant mass drift with deterministic noise: fitted offset
  recovers drift and held-out median absolute residual improves;
- affine drift with one gross outlier: Huber held-out median absolute residual is
  smaller than OLS;
- opposite held-out drift: overfitting/degradation diagnostic fires;
- insufficient mass anchors and ambiguous RT correspondence refuse fits;
- known 0.4 min RT shift and known affine RT warp recover injected equations and
  improve held-out residuals;
- monotone piecewise-linear interpolation matches independent values and refuses
  extrapolation outside coverage;
- real OpenMS fixtures (let7/yeast retention-time layout and declared acquisition
  context; BSD-3-Clause, SHA-256 in receipt and
  `tests/data/acquisition/README.md`) show self-context comparable and
  let7-versus-yeast declared context conflict. A real yeast RT layout with a
  synthetic injected shift is labelled synthetic; no independent calibrant anchor
  pairs exist in the repository, so mass/RT validation is synthetic ground truth
  plus real-layout/context checks, not analytical calibration validation.

`tests/test_comparability.py` and `tests/test_comparability_tool.py` provide
independent numerical expectations for residuals, matching, models, refusal
cases, held-out validation, comparability intervals, context comparison and the
bounded MCP interface.

## MassFlow and MassPilot interoperability assessment

- **Reusable numerical core:** `msmcp.comparability` imports only the standard
  library and NumPy. It has no MCP, file I/O, report-rendering or MassFlow
  dependency. Dataclasses expose `to_dict()` with stable field names, and the
  functions accept plain Python sequences/arrays and explicit anchor objects.
- **MassFlow:** MassFlow can import `msmcp.comparability` directly in a shared
  environment or call the same declared equations over its own arrays; no
  MassFlow API change or new runtime dependency is required by this slice.
  There is no shared persisted calibration-file schema in this slice, and no
  claim is made that MassFlow's internal calibration objects have been compared
  against these primitives. A future integration should map MassFlow features
  and reference anchors explicitly rather than reading/writing MSMCP state.
- **MassPilot:** MassPilot can call the MCP tool with explicit anchors/residuals
  and profiles and consume JSON `schema_version="1.0"`. Dimensions are separate;
  there is no opaque score to propagate, and the assumptions/interpretation
  limits travel with the result. MassPilot remains responsible for obtaining
  independent anchor correspondence and for interpreting intervals as observed
  residual ranges, not confidence intervals.
- **Boundary:** `msmcp` remains an offline/local computational server; the tool
  introduces no network, credential, persistence or source-mutation surface.

## Issue #18 status after this slice

Covered for this vertical slice: per-input before/after mass residual
distributions and held-out validation; RT alignment residual distributions,
coverage/extrapolation refusal and uncertainty via residual spread plus
leave-one-out sensitivity; separated comparability evidence with explicit
intervals and assumptions; explicit insufficient-evidence and non-comparable
outcomes; deterministic synthetic known-drift tests and real fixture context/RT
checks.

Not yet covered (remaining issue #18 work, not silently implied): automatic
feature correspondence/matching across real acquisitions with labels and
isolation-window associations; file-level MCP extraction and propagation of
calibration/alignment evidence; additional supported alignment families beyond
constant/affine/monotone piecewise linear; independent held-out calibrant
validation on real reference acquisitions; and any UI/report rendering beyond
the structured JSON result.
