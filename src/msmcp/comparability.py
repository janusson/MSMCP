"""Deterministic calibration, retention-time alignment and comparability primitives.

The functions here are independent of MCP transport and report rendering so that
the same numerical definitions can be reused by MassFlow/MassPilot.  They:

* compute signed mass residuals in Da and ppm for explicit anchor pairs;
* fit offset or affine mass calibration (OLS or deterministic Huber IRLS) only
  when enough independent anchors and a well-conditioned design exist;
* apply a fitted calibration to an observed value without mutating inputs;
* fit constant-shift, affine or monotone piecewise-linear retention-time
  alignment only with sufficient anchors, and refuse extrapolation outside the
  anchor coverage;
* validate fits on separate held-out anchors, including a deterministic
  training-versus-held-out degradation diagnostic (not a statistical overfit
  proof);
* report comparability separately for mass residuals, retention-time residuals
  and declared acquisition context, using observed residual intervals and
  explicit assumptions rather than a single opaque score or invented confidence
  interval.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any, Literal

import numpy as np

MAD_TO_SIGMA = 1.4826
HUBER_DELTA = 1.345
MAX_DESIGN_CONDITION = 1e8
DEFAULT_MIN_SAMPLES = 3
MIN_MASS_ANCHORS: dict[str, int] = {"offset_ppm": 3, "affine_da": 5}
MIN_RT_ANCHORS: dict[str, int] = {
    "constant_shift": 3,
    "affine": 5,
    "piecewise_linear": 6,
}


@dataclass(frozen=True, slots=True)
class ResidualSummary:
    """Deterministic descriptive summary of signed residuals (never a CI)."""

    n: int
    unit: str
    signed_min: float
    signed_q25: float
    signed_median: float
    signed_q75: float
    signed_max: float
    mean: float
    sample_standard_deviation: float | None
    mad: float
    rmse: float
    median_absolute: float
    max_absolute: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class MassAnchorPair:
    """One explicit reference/observed m/z correspondence."""

    reference_mz: float
    observed_mz: float
    label: str | None = None
    group: str | None = None


@dataclass(frozen=True, slots=True)
class ReferenceMassAnchorSpec:
    reference_mz: float
    label: str | None = None


@dataclass(frozen=True, slots=True)
class MatchedMassAnchor:
    label: str | None
    reference_mz: float
    observed_mz: float
    reference_index: int
    observed_index: int
    signed_error_da: float
    signed_error_ppm: float
    abs_error_ppm: float


@dataclass(frozen=True, slots=True)
class MassAnchorMatch:
    status: str
    tolerance: float
    tolerance_unit: str
    n_references: int
    n_observed_positive: int
    matches: tuple[MatchedMassAnchor, ...]
    unmatched_reference_indices: tuple[int, ...]
    ambiguous_reference_indices: tuple[int, ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class MassCalibrationModel:
    model: Literal["offset_ppm", "affine_da"]
    offset_ppm: float | None = None
    intercept_da: float | None = None
    slope: float | None = None
    center_mz: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class MassCalibrationFit:
    status: str
    model: str
    method: str
    n_anchors: int
    n_independent_groups: int
    min_anchors_required: int
    calibration: MassCalibrationModel | None
    condition_number: float | None
    converged: bool | None
    iterations: int | None
    before: ResidualSummary | None
    after: ResidualSummary | None
    parameter_sensitivity: tuple[tuple[str, float, float], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class CalibratedValue:
    status: str
    observed: float
    calibrated: float | None
    delta: float | None
    unit: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class MassValidation:
    status: str
    n_anchors: int
    before: ResidualSummary | None
    after: ResidualSummary | None
    generalization_status: str
    overfit_suspected: bool
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class RTAnchorPair:
    """One explicit reference/observed retention-time correspondence (minutes)."""

    reference_rt_min: float
    observed_rt_min: float
    label: str | None = None
    group: str | None = None


@dataclass(frozen=True, slots=True)
class RTAlignmentModel:
    model: Literal["constant_shift", "affine", "piecewise_linear"]
    alpha_min: float | None = None
    beta: float | None = None
    observed_knots_min: tuple[float, ...] = ()
    reference_knots_min: tuple[float, ...] = ()
    coverage_observed_min: tuple[float, float] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class RTAlignmentFit:
    status: str
    model: str
    method: str
    n_anchors: int
    n_independent_groups: int
    min_anchors_required: int
    alignment: RTAlignmentModel | None
    condition_number: float | None
    converged: bool | None
    iterations: int | None
    before: ResidualSummary | None
    after: ResidualSummary | None
    parameter_sensitivity: tuple[tuple[str, float, float], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class RTValidation:
    status: str
    n_anchors: int
    n_outside_coverage: int
    before: ResidualSummary | None
    after: ResidualSummary | None
    generalization_status: str
    overfit_suspected: bool
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class ResidualInterval:
    low: float
    high: float
    n: int
    unit: str
    kind: str
    assumptions: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class DimensionComparability:
    dimension: str
    status: str
    tolerance: float
    unit: str
    n: int
    interval: ResidualInterval | None
    residual_summary: ResidualSummary | None
    assumptions: tuple[str, ...]
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class AcquisitionComparabilityProfile:
    """Explicit declared acquisition fields for context comparison only."""

    polarity: str | None = None
    ms_level: int | None = None
    activation_methods: tuple[str, ...] | None = None
    collision_energy_ev: float | None = None
    normalized_collision_energy_percent: float | None = None
    precursor_mz: float | None = None
    isolation_bounds_mz: tuple[float, float] | None = None
    analyser_terms: tuple[str, ...] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class FieldComparison:
    field: str
    status: str
    value_a: Any
    value_b: Any

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class ContextComparability:
    dimension: str
    status: str
    fields: tuple[FieldComparison, ...]
    assumptions: tuple[str, ...]
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class ComparabilityReport:
    status: str
    mass: DimensionComparability
    retention_time: DimensionComparability
    acquisition_context: ContextComparability
    assumptions: tuple[str, ...]
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------------------
# Residual summaries and matching
# ---------------------------------------------------------------------------
def _finite(values: Sequence[float]) -> np.ndarray:
    arr = np.asarray(values, dtype=np.float64).reshape(-1)
    return arr[np.isfinite(arr)]


def summarize_residuals(
    values: Sequence[float] | np.ndarray, *, unit: str
) -> ResidualSummary:
    """Summarize signed residuals deterministically; raises if none are finite."""
    array = np.asarray(values, dtype=np.float64).reshape(-1)
    finite = array[np.isfinite(array)]
    if finite.size == 0:
        raise ValueError("at least one finite residual is required")
    q25, median, q75 = np.percentile(finite, [25.0, 50.0, 75.0])
    abs_values = np.abs(finite)
    std = float(np.std(finite, ddof=1)) if finite.size > 1 else None
    return ResidualSummary(
        n=int(finite.size),
        unit=unit,
        signed_min=float(np.min(finite)),
        signed_q25=float(q25),
        signed_median=float(median),
        signed_q75=float(q75),
        signed_max=float(np.max(finite)),
        mean=float(np.mean(finite)),
        sample_standard_deviation=std,
        mad=float(np.median(np.abs(finite - median))),
        rmse=float(math.sqrt(float(np.mean(finite**2)))),
        median_absolute=float(np.median(abs_values)),
        max_absolute=float(np.max(abs_values)),
    )


def mass_residual_components(
    reference_mz: float, observed_mz: float
) -> dict[str, float]:
    """Return signed mass residual in Da/ppm and absolute magnitudes."""
    reference = float(reference_mz)
    observed = float(observed_mz)
    if (
        not math.isfinite(reference)
        or reference <= 0.0
        or not math.isfinite(observed)
        or observed <= 0.0
    ):
        raise ValueError("reference and observed m/z must be finite positive values")
    signed_da = observed - reference
    signed_ppm = signed_da / reference * 1e6
    return {
        "signed_da": signed_da,
        "signed_ppm": signed_ppm,
        "absolute_da": abs(signed_da),
        "absolute_ppm": abs(signed_ppm),
    }


def match_mass_anchors(
    observed_mz: Sequence[float],
    references: Sequence[ReferenceMassAnchorSpec],
    *,
    tolerance: float,
    tolerance_unit: Literal["ppm", "Da"] = "ppm",
) -> MassAnchorMatch:
    """Match reference masses to observed peaks within a declared tolerance.

    Each reference chooses its nearest finite-positive observed peak within the
    inclusive window.  An equal-distance nearest tie is ambiguous.  A single
    observed peak chosen by more than one reference is also reported ambiguous
    and excluded from attributed matches.
    """
    if not math.isfinite(tolerance) or tolerance < 0.0:
        raise ValueError("tolerance must be finite and nonnegative")
    if tolerance_unit not in {"ppm", "Da"}:
        raise ValueError("tolerance_unit must be 'ppm' or 'Da'")
    observed = np.asarray(observed_mz, dtype=np.float64).reshape(-1)
    valid_mask = np.isfinite(observed) & (observed > 0.0)
    valid_indices = np.flatnonzero(valid_mask)
    valid_mz = observed[valid_mask]
    candidates: list[tuple[int, int, float] | None] = []
    unmatched: list[int] = []
    ambiguous: list[int] = []
    for ref_index, spec in enumerate(references):
        ref = float(spec.reference_mz)
        if not math.isfinite(ref) or ref <= 0.0:
            raise ValueError("reference m/z must be finite positive")
        window = tolerance if tolerance_unit == "Da" else ref * tolerance / 1e6
        lower = np.nextafter(ref - window, -np.inf)
        upper = np.nextafter(ref + window, np.inf)
        in_window = np.flatnonzero((valid_mz >= lower) & (valid_mz <= upper))
        if in_window.size == 0:
            unmatched.append(ref_index)
            candidates.append(None)
            continue
        distances = np.abs(valid_mz[in_window] - ref)
        minimum = float(np.min(distances))
        nearest = in_window[distances == minimum]
        if nearest.size != 1:
            ambiguous.append(ref_index)
            candidates.append(None)
            continue
        candidates.append(
            (
                ref_index,
                int(valid_indices[int(nearest[0])]),
                float(valid_mz[int(nearest[0])]),
            )
        )
    observed_owners: dict[int, list[int]] = {}
    for candidate in candidates:
        if candidate is not None:
            observed_owners.setdefault(candidate[1], []).append(candidate[0])
    conflict_refs = {
        ref_index
        for owners in observed_owners.values()
        if len(owners) > 1
        for ref_index in owners
    }
    matches: list[MatchedMassAnchor] = []
    for ref_index, spec in enumerate(references):
        if ref_index in ambiguous or ref_index in conflict_refs:
            if ref_index in conflict_refs and ref_index not in ambiguous:
                ambiguous.append(ref_index)
            continue
        candidate = candidates[ref_index]
        if candidate is None:
            continue
        _, observed_index, observed_value = candidate
        ref = float(spec.reference_mz)
        components = mass_residual_components(ref, observed_value)
        matches.append(
            MatchedMassAnchor(
                label=spec.label,
                reference_mz=ref,
                observed_mz=observed_value,
                reference_index=ref_index,
                observed_index=observed_index,
                signed_error_da=components["signed_da"],
                signed_error_ppm=components["signed_ppm"],
                abs_error_ppm=components["absolute_ppm"],
            )
        )
    unmatched_set = set(unmatched) | set(ambiguous)
    unmatched_final = tuple(i for i in range(len(references)) if i in unmatched_set)
    if not references:
        status = "no_references"
    elif len(matches) == len(references):
        status = "all_references_matched"
    elif matches:
        status = "partial_match"
    else:
        status = "no_matches"
    if ambiguous:
        status = "ambiguous_correspondence"
    return MassAnchorMatch(
        status=status,
        tolerance=float(tolerance),
        tolerance_unit=tolerance_unit,
        n_references=len(references),
        n_observed_positive=int(valid_mz.size),
        matches=tuple(matches),
        unmatched_reference_indices=unmatched_final,
        ambiguous_reference_indices=tuple(sorted(set(ambiguous))),
    )


# ---------------------------------------------------------------------------
# Robust fitting helpers
# ---------------------------------------------------------------------------
def _independent_group_count(groups: Sequence[str | None]) -> int:
    keys = [
        f"__index_{index}" if group is None else f"group:{group}"
        for index, group in enumerate(groups)
    ]
    return len(set(keys))


def _duplicate_correspondence(
    reference: np.ndarray, observed: np.ndarray, labels: Sequence[str | None]
) -> bool:
    ref_obs: dict[float, list[float]] = {}
    obs_ref: dict[float, list[float]] = {}
    for ref, obs in zip(reference.tolist(), observed.tolist(), strict=True):
        ref_obs.setdefault(ref, []).append(obs)
        obs_ref.setdefault(obs, []).append(ref)
    if any(len(set(values)) > 1 for values in ref_obs.values()):
        return True
    if any(len(set(values)) > 1 for values in obs_ref.values()):
        return True
    if any(len(values) > 1 for values in ref_obs.values()):
        return True
    if any(len(values) > 1 for values in obs_ref.values()):
        return True
    label_refs: dict[str, set[float]] = {}
    label_obs: dict[str, set[float]] = {}
    for ref, obs, label in zip(
        reference.tolist(), observed.tolist(), labels, strict=True
    ):
        if label is not None:
            label_refs.setdefault(label, set()).add(ref)
            label_obs.setdefault(label, set()).add(obs)
    return any(len(values) > 1 for values in label_refs.values()) or any(
        len(values) > 1 for values in label_obs.values()
    )


def _robust_location(values: np.ndarray, method: str) -> tuple[float, bool, int]:
    if method == "ols":
        return float(np.mean(values)), True, 0
    if method != "huber":
        raise ValueError("method must be 'ols' or 'huber'")
    median = float(np.median(values))
    mad = float(np.median(np.abs(values - median)))
    scale = MAD_TO_SIGMA * mad
    if not math.isfinite(scale) or scale <= 1e-12:
        return median, True, 0
    mu = median
    for iteration in range(1, 101):
        residuals = values - mu
        cutoff = HUBER_DELTA * scale
        absolute = np.abs(residuals)
        weights = np.ones_like(absolute)
        mask = absolute > cutoff
        weights[mask] = cutoff / absolute[mask]
        updated = float(np.sum(weights * values) / np.sum(weights))
        if abs(updated - mu) <= 1e-12 * max(1.0, abs(mu)):
            return updated, True, iteration
        mu = updated
    return mu, False, 100


def _linear_fit(
    x: np.ndarray, y: np.ndarray, method: str
) -> tuple[float, float, float | None, bool, int]:
    """Fit y = intercept_at_zero + slope * (x - mean_x) using OLS/Huber."""
    mean_x = float(np.mean(x))
    design = np.column_stack([np.ones(x.size, dtype=np.float64), x - mean_x])
    condition = float(np.linalg.cond(design))
    beta = np.linalg.lstsq(design, y, rcond=None)[0]
    if method == "ols":
        return (
            float(beta[0]),
            float(beta[1]),
            condition,
            True,
            0,
        )
    if method != "huber":
        raise ValueError("method must be 'ols' or 'huber'")
    residuals = y - design @ beta
    # Regression residuals are interpreted around zero; using the median
    # absolute residual (rather than deviations around the residual median)
    # keeps the scale nonzero when a majority of anchors fit exactly and one
    # anchor is an outlier.
    scale = MAD_TO_SIGMA * float(np.median(np.abs(residuals)))
    if not math.isfinite(scale) or scale <= 1e-12:
        return float(beta[0]), float(beta[1]), condition, True, 0
    iterations = 0
    converged = False
    for iteration in range(1, 101):
        residuals = y - design @ beta
        cutoff = HUBER_DELTA * scale
        absolute = np.abs(residuals)
        weights = np.ones_like(absolute)
        mask = absolute > cutoff
        weights[mask] = cutoff / absolute[mask]
        root_w = np.sqrt(weights)
        updated = np.linalg.lstsq(design * root_w[:, None], y * root_w, rcond=None)[0]
        iterations = iteration
        if float(np.max(np.abs(updated - beta))) <= 1e-10 * max(
            1.0, float(np.max(np.abs(beta)))
        ):
            beta = updated
            converged = True
            break
        beta = updated
    return (
        float(beta[0]),
        float(beta[1]),
        condition,
        converged,
        iterations,
    )


# ---------------------------------------------------------------------------
# Mass calibration
# ---------------------------------------------------------------------------
def fit_mass_calibration(
    anchors: Sequence[MassAnchorPair],
    *,
    model: Literal["offset_ppm", "affine_da"] = "offset_ppm",
    method: Literal["ols", "huber"] = "ols",
    min_anchors: int | None = None,
    min_independent_groups: int | None = None,
    max_condition_number: float = MAX_DESIGN_CONDITION,
) -> MassCalibrationFit:
    """Fit a declared mass calibration model to explicit anchor correspondences."""
    if model not in MIN_MASS_ANCHORS:
        raise ValueError("model must be 'offset_ppm' or 'affine_da'")
    if method not in {"ols", "huber"}:
        raise ValueError("method must be 'ols' or 'huber'")
    required = MIN_MASS_ANCHORS[model] if min_anchors is None else int(min_anchors)
    if required < 1:
        raise ValueError("min_anchors must be >= 1")
    if not math.isfinite(max_condition_number) or max_condition_number <= 0.0:
        raise ValueError("max_condition_number must be finite positive")
    pairs = list(anchors)
    n_anchors = len(pairs)
    if n_anchors == 0:
        return MassCalibrationFit(
            status="insufficient_anchors",
            model=model,
            method=method,
            n_anchors=0,
            n_independent_groups=0,
            min_anchors_required=required,
            calibration=None,
            condition_number=None,
            converged=None,
            iterations=None,
            before=None,
            after=None,
        )
    reference = np.asarray([p.reference_mz for p in pairs], dtype=np.float64)
    observed = np.asarray([p.observed_mz for p in pairs], dtype=np.float64)
    labels = [p.label for p in pairs]
    groups = [p.group for p in pairs]
    if (
        not np.all(np.isfinite(reference))
        or not np.all(np.isfinite(observed))
        or np.any(reference <= 0.0)
        or np.any(observed <= 0.0)
    ):
        return MassCalibrationFit(
            status="invalid_anchor_values",
            model=model,
            method=method,
            n_anchors=n_anchors,
            n_independent_groups=_independent_group_count(groups),
            min_anchors_required=required,
            calibration=None,
            condition_number=None,
            converged=None,
            iterations=None,
            before=None,
            after=None,
        )
    if _duplicate_correspondence(reference, observed, labels):
        return MassCalibrationFit(
            status="ambiguous_correspondence",
            model=model,
            method=method,
            n_anchors=n_anchors,
            n_independent_groups=_independent_group_count(groups),
            min_anchors_required=required,
            calibration=None,
            condition_number=None,
            converged=None,
            iterations=None,
            before=None,
            after=None,
        )
    before_values = (observed - reference) / reference * 1e6
    before = summarize_residuals(before_values, unit="ppm")
    n_groups = _independent_group_count(groups)
    required_groups = (
        required if min_independent_groups is None else min_independent_groups
    )
    if n_anchors < required:
        return MassCalibrationFit(
            status="insufficient_anchors",
            model=model,
            method=method,
            n_anchors=n_anchors,
            n_independent_groups=n_groups,
            min_anchors_required=required,
            calibration=None,
            condition_number=None,
            converged=None,
            iterations=None,
            before=before,
            after=None,
        )
    if n_groups < required_groups:
        return MassCalibrationFit(
            status="insufficient_independent_anchors",
            model=model,
            method=method,
            n_anchors=n_anchors,
            n_independent_groups=n_groups,
            min_anchors_required=required,
            calibration=None,
            condition_number=None,
            converged=None,
            iterations=None,
            before=before,
            after=None,
        )
    if model == "offset_ppm":
        offset, converged, iterations = _robust_location(before_values, method)
        if not converged:
            return MassCalibrationFit(
                status="not_converged",
                model=model,
                method=method,
                n_anchors=n_anchors,
                n_independent_groups=n_groups,
                min_anchors_required=required,
                calibration=None,
                condition_number=None,
                converged=False,
                iterations=iterations,
                before=before,
                after=None,
            )
        calibration = MassCalibrationModel(model=model, offset_ppm=offset)
        calibrated = observed / (1.0 + offset / 1e6)
        after_values = (calibrated - reference) / reference * 1e6
        after = summarize_residuals(after_values, unit="ppm")
        # Sensitivity for an offset uses leave-one-out robust locations.
        sensitivity = _mass_offset_sensitivity(before_values, method, required)
        return MassCalibrationFit(
            status="evaluated",
            model=model,
            method=method,
            n_anchors=n_anchors,
            n_independent_groups=n_groups,
            min_anchors_required=required,
            calibration=calibration,
            condition_number=None,
            converged=True,
            iterations=iterations,
            before=before,
            after=after,
            parameter_sensitivity=sensitivity,
        )

    center_mz = float(np.mean(reference))
    residual_da = observed - reference
    intercept_centered, slope, condition, converged, iterations = _linear_fit(
        reference, residual_da, method
    )
    if (
        condition is None
        or not math.isfinite(condition)
        or condition > max_condition_number
    ):
        return MassCalibrationFit(
            status="ill_conditioned_design",
            model=model,
            method=method,
            n_anchors=n_anchors,
            n_independent_groups=n_groups,
            min_anchors_required=required,
            calibration=None,
            condition_number=condition,
            converged=converged,
            iterations=iterations,
            before=before,
            after=None,
        )
    if not converged:
        return MassCalibrationFit(
            status="not_converged",
            model=model,
            method=method,
            n_anchors=n_anchors,
            n_independent_groups=n_groups,
            min_anchors_required=required,
            calibration=None,
            condition_number=condition,
            converged=False,
            iterations=iterations,
            before=before,
            after=None,
        )
    denominator = 1.0 + slope
    if not math.isfinite(denominator) or denominator <= 0.0:
        return MassCalibrationFit(
            status="non_invertible_model",
            model=model,
            method=method,
            n_anchors=n_anchors,
            n_independent_groups=n_groups,
            min_anchors_required=required,
            calibration=None,
            condition_number=condition,
            converged=converged,
            iterations=iterations,
            before=before,
            after=None,
        )
    calibration = MassCalibrationModel(
        model=model,
        intercept_da=intercept_centered,
        slope=slope,
        center_mz=center_mz,
    )
    calibrated = (observed - intercept_centered + slope * center_mz) / denominator
    after_values = (calibrated - reference) / reference * 1e6
    after = summarize_residuals(after_values, unit="ppm")
    sensitivity = _mass_affine_sensitivity(reference, residual_da, method, required)
    return MassCalibrationFit(
        status="evaluated",
        model=model,
        method=method,
        n_anchors=n_anchors,
        n_independent_groups=n_groups,
        min_anchors_required=required,
        calibration=calibration,
        condition_number=condition,
        converged=True,
        iterations=iterations,
        before=before,
        after=after,
        parameter_sensitivity=sensitivity,
    )


def _mass_offset_sensitivity(
    residual_ppm: np.ndarray, method: str, required: int
) -> tuple[tuple[str, float, float], ...]:
    if residual_ppm.size - 1 < required:
        return ()
    values = []
    for index in range(residual_ppm.size):
        mask = np.ones(residual_ppm.size, dtype=bool)
        mask[index] = False
        value, _, _ = _robust_location(residual_ppm[mask], method)
        values.append(value)
    return (("offset_ppm", min(values), max(values)),)


def _mass_affine_sensitivity(
    reference: np.ndarray, residual_da: np.ndarray, method: str, required: int
) -> tuple[tuple[str, float, float], ...]:
    if reference.size - 1 < required:
        return ()
    shapes: list[float] = []
    zeros: list[float] = []
    for index in range(reference.size):
        mask = np.ones(reference.size, dtype=bool)
        mask[index] = False
        x = reference[mask]
        y = residual_da[mask]
        mean_x = float(np.mean(x))
        intercept_centered, slope, _, _, _ = _linear_fit(x, y, method)
        zeros.append(float(intercept_centered - slope * mean_x))
        shapes.append(float(slope))
    return (
        ("intercept_at_zero_da", min(zeros), max(zeros)),
        ("slope", min(shapes), max(shapes)),
    )


def apply_mass_calibration(
    model: MassCalibrationModel, observed_mz: float
) -> CalibratedValue:
    """Apply a fitted mass calibration without mutating any source spectrum."""
    observed = float(observed_mz)
    if not math.isfinite(observed) or observed <= 0.0:
        return CalibratedValue("invalid_observed_mz", observed, None, None, "m/z")
    if model.model == "offset_ppm":
        if model.offset_ppm is None or not math.isfinite(model.offset_ppm):
            return CalibratedValue(
                "not_evaluated_invalid_model", observed, None, None, "m/z"
            )
        denominator = 1.0 + model.offset_ppm / 1e6
        if not math.isfinite(denominator) or denominator <= 0.0:
            return CalibratedValue(
                "not_evaluated_non_invertible_model", observed, None, None, "m/z"
            )
        calibrated = observed / denominator
    elif model.model == "affine_da":
        if (
            model.intercept_da is None
            or model.slope is None
            or model.center_mz is None
            or not all(
                math.isfinite(value)
                for value in (model.intercept_da, model.slope, model.center_mz)
            )
        ):
            return CalibratedValue(
                "not_evaluated_invalid_model", observed, None, None, "m/z"
            )
        denominator = 1.0 + model.slope
        if not math.isfinite(denominator) or denominator <= 0.0:
            return CalibratedValue(
                "not_evaluated_non_invertible_model", observed, None, None, "m/z"
            )
        calibrated = (
            observed - model.intercept_da + model.slope * model.center_mz
        ) / denominator
    else:
        return CalibratedValue(
            "not_evaluated_unknown_model", observed, None, None, "m/z"
        )
    if not math.isfinite(calibrated) or calibrated <= 0.0:
        return CalibratedValue(
            "not_evaluated_invalid_calibrated_value", observed, None, None, "m/z"
        )
    return CalibratedValue(
        "evaluated", observed, calibrated, calibrated - observed, "m/z"
    )


def mass_residuals_after_calibration(
    calibration: MassCalibrationModel,
    anchors: Sequence[MassAnchorPair],
) -> tuple[str, tuple[float, ...] | None]:
    """Return signed ppm residuals after applying a calibration to anchor pairs."""
    pairs = list(anchors)
    if not pairs:
        return "insufficient_anchors", None
    reference = np.asarray([p.reference_mz for p in pairs], dtype=np.float64)
    observed = np.asarray([p.observed_mz for p in pairs], dtype=np.float64)
    labels = [p.label for p in pairs]
    if (
        not np.all(np.isfinite(reference))
        or not np.all(np.isfinite(observed))
        or np.any(reference <= 0.0)
        or np.any(observed <= 0.0)
    ):
        return "invalid_anchor_values", None
    if _duplicate_correspondence(reference, observed, labels):
        return "ambiguous_correspondence", None
    residuals: list[float] = []
    for ref, obs in zip(reference.tolist(), observed.tolist(), strict=True):
        applied = apply_mass_calibration(calibration, obs)
        if applied.calibrated is None:
            return applied.status, None
        residuals.append((applied.calibrated - ref) / ref * 1e6)
    return "evaluated", tuple(residuals)


def validate_mass_calibration(
    fit: MassCalibrationFit,
    validation_anchors: Sequence[MassAnchorPair],
    *,
    min_anchors: int = DEFAULT_MIN_SAMPLES,
) -> MassValidation:
    """Evaluate a fitted mass calibration on separate held-out anchors."""
    if fit.status != "evaluated" or fit.calibration is None:
        return MassValidation(
            status="not_evaluated_fit_unavailable",
            n_anchors=len(validation_anchors),
            before=None,
            after=None,
            generalization_status="not_evaluated",
            overfit_suspected=False,
            detail="No evaluated calibration model is available for held-out validation.",
        )
    pairs = list(validation_anchors)
    n = len(pairs)
    if n < min_anchors:
        return MassValidation(
            status="insufficient_held_out_anchors",
            n_anchors=n,
            before=None,
            after=None,
            generalization_status="insufficient_held_out_anchors",
            overfit_suspected=False,
            detail=f"{n} held-out anchors are fewer than the required {min_anchors}.",
        )
    reference = np.asarray([p.reference_mz for p in pairs], dtype=np.float64)
    observed = np.asarray([p.observed_mz for p in pairs], dtype=np.float64)
    labels = [p.label for p in pairs]
    if (
        not np.all(np.isfinite(reference))
        or not np.all(np.isfinite(observed))
        or np.any(reference <= 0.0)
        or np.any(observed <= 0.0)
    ):
        return MassValidation(
            status="invalid_anchor_values",
            n_anchors=n,
            before=None,
            after=None,
            generalization_status="not_evaluated",
            overfit_suspected=False,
            detail="Held-out anchors must be finite positive values.",
        )
    if _duplicate_correspondence(reference, observed, labels):
        return MassValidation(
            status="ambiguous_correspondence",
            n_anchors=n,
            before=None,
            after=None,
            generalization_status="not_evaluated",
            overfit_suspected=False,
            detail="Held-out anchors contain duplicate/conflicting correspondences.",
        )
    before_values = (observed - reference) / reference * 1e6
    after_values = []
    for ref, obs in zip(reference.tolist(), observed.tolist(), strict=True):
        result = apply_mass_calibration(fit.calibration, obs)
        if result.calibrated is None:
            return MassValidation(
                status="not_evaluated_invalid_calibration",
                n_anchors=n,
                before=summarize_residuals(before_values, unit="ppm"),
                after=None,
                generalization_status="not_evaluated",
                overfit_suspected=False,
                detail=result.status,
            )
        after_values.append((result.calibrated - ref) / ref * 1e6)
    before = summarize_residuals(before_values, unit="ppm")
    after = summarize_residuals(after_values, unit="ppm")
    improved = after.median_absolute < before.median_absolute
    generalization = "improved_on_held_out" if improved else "not_improved_on_held_out"
    overfit = False
    if (
        fit.before is not None
        and fit.after is not None
        and fit.after.median_absolute < fit.before.median_absolute
        and not improved
    ):
        overfit = True
    detail = "Held-out median absolute residual " + (
        "improved." if improved else "did not improve."
    )
    if overfit:
        detail += (
            " Training residual improved but held-out did not: overfitting/"
            "degradation diagnostic (not a statistical proof)."
        )
    return MassValidation(
        status="evaluated",
        n_anchors=n,
        before=before,
        after=after,
        generalization_status=generalization,
        overfit_suspected=overfit,
        detail=detail,
    )


# ---------------------------------------------------------------------------
# Retention-time alignment
# ---------------------------------------------------------------------------
def fit_rt_alignment(
    anchors: Sequence[RTAnchorPair],
    *,
    model: Literal["constant_shift", "affine", "piecewise_linear"] = "affine",
    method: Literal["ols", "huber"] = "ols",
    min_anchors: int | None = None,
    min_independent_groups: int | None = None,
    max_condition_number: float = MAX_DESIGN_CONDITION,
) -> RTAlignmentFit:
    """Fit a declared retention-time alignment model to explicit correspondences."""
    if model not in MIN_RT_ANCHORS:
        raise ValueError(
            "model must be 'constant_shift', 'affine' or 'piecewise_linear'"
        )
    if method not in {"ols", "huber"}:
        raise ValueError("method must be 'ols' or 'huber'")
    required = MIN_RT_ANCHORS[model] if min_anchors is None else int(min_anchors)
    if required < 1:
        raise ValueError("min_anchors must be >= 1")
    if not math.isfinite(max_condition_number) or max_condition_number <= 0.0:
        raise ValueError("max_condition_number must be finite positive")
    pairs = list(anchors)
    n_anchors = len(pairs)
    if n_anchors == 0:
        return RTAlignmentFit(
            status="insufficient_anchors",
            model=model,
            method=method,
            n_anchors=0,
            n_independent_groups=0,
            min_anchors_required=required,
            alignment=None,
            condition_number=None,
            converged=None,
            iterations=None,
            before=None,
            after=None,
        )
    reference = np.asarray([p.reference_rt_min for p in pairs], dtype=np.float64)
    observed = np.asarray([p.observed_rt_min for p in pairs], dtype=np.float64)
    labels = [p.label for p in pairs]
    groups = [p.group for p in pairs]
    if (
        not np.all(np.isfinite(reference))
        or not np.all(np.isfinite(observed))
        or np.any(reference < 0.0)
        or np.any(observed < 0.0)
    ):
        return RTAlignmentFit(
            status="invalid_anchor_values",
            model=model,
            method=method,
            n_anchors=n_anchors,
            n_independent_groups=_independent_group_count(groups),
            min_anchors_required=required,
            alignment=None,
            condition_number=None,
            converged=None,
            iterations=None,
            before=None,
            after=None,
        )
    if _duplicate_correspondence(reference, observed, labels):
        return RTAlignmentFit(
            status="ambiguous_correspondence",
            model=model,
            method=method,
            n_anchors=n_anchors,
            n_independent_groups=_independent_group_count(groups),
            min_anchors_required=required,
            alignment=None,
            condition_number=None,
            converged=None,
            iterations=None,
            before=None,
            after=None,
        )
    before_values = observed - reference
    before = summarize_residuals(before_values, unit="min")
    n_groups = _independent_group_count(groups)
    required_groups = (
        required if min_independent_groups is None else min_independent_groups
    )
    if n_anchors < required:
        return RTAlignmentFit(
            status="insufficient_anchors",
            model=model,
            method=method,
            n_anchors=n_anchors,
            n_independent_groups=n_groups,
            min_anchors_required=required,
            alignment=None,
            condition_number=None,
            converged=None,
            iterations=None,
            before=before,
            after=None,
        )
    if n_groups < required_groups:
        return RTAlignmentFit(
            status="insufficient_independent_anchors",
            model=model,
            method=method,
            n_anchors=n_anchors,
            n_independent_groups=n_groups,
            min_anchors_required=required,
            alignment=None,
            condition_number=None,
            converged=None,
            iterations=None,
            before=before,
            after=None,
        )
    coverage = (float(np.min(observed)), float(np.max(observed)))
    if model == "constant_shift":
        target = reference - observed
        alpha, converged, iterations = _robust_location(target, method)
        if not converged:
            return RTAlignmentFit(
                status="not_converged",
                model=model,
                method=method,
                n_anchors=n_anchors,
                n_independent_groups=n_groups,
                min_anchors_required=required,
                alignment=None,
                condition_number=None,
                converged=False,
                iterations=iterations,
                before=before,
                after=None,
            )
        alignment = RTAlignmentModel(
            model=model, alpha_min=alpha, beta=1.0, coverage_observed_min=coverage
        )
        aligned = observed + alpha
        after = summarize_residuals(aligned - reference, unit="min")
        sensitivity = _rt_location_sensitivity(target, method, required)
        return RTAlignmentFit(
            status="evaluated",
            model=model,
            method=method,
            n_anchors=n_anchors,
            n_independent_groups=n_groups,
            min_anchors_required=required,
            alignment=alignment,
            condition_number=None,
            converged=True,
            iterations=iterations,
            before=before,
            after=after,
            parameter_sensitivity=sensitivity,
        )
    if model == "affine":
        mean_observed = float(np.mean(observed))
        intercept_at_mean, slope, condition, converged, iterations = _linear_fit(
            observed, reference, method
        )
        if (
            condition is None
            or not math.isfinite(condition)
            or condition > max_condition_number
        ):
            return RTAlignmentFit(
                status="ill_conditioned_design",
                model=model,
                method=method,
                n_anchors=n_anchors,
                n_independent_groups=n_groups,
                min_anchors_required=required,
                alignment=None,
                condition_number=condition,
                converged=converged,
                iterations=iterations,
                before=before,
                after=None,
            )
        if not converged:
            return RTAlignmentFit(
                status="not_converged",
                model=model,
                method=method,
                n_anchors=n_anchors,
                n_independent_groups=n_groups,
                min_anchors_required=required,
                alignment=None,
                condition_number=condition,
                converged=False,
                iterations=iterations,
                before=before,
                after=None,
            )
        if not math.isfinite(slope) or slope <= 0.0:
            return RTAlignmentFit(
                status="non_monotonic_fit",
                model=model,
                method=method,
                n_anchors=n_anchors,
                n_independent_groups=n_groups,
                min_anchors_required=required,
                alignment=None,
                condition_number=condition,
                converged=converged,
                iterations=iterations,
                before=before,
                after=None,
            )
        alpha = intercept_at_mean - slope * mean_observed
        alignment = RTAlignmentModel(
            model=model,
            alpha_min=alpha,
            beta=slope,
            coverage_observed_min=coverage,
        )
        aligned = alpha + slope * observed
        after = summarize_residuals(aligned - reference, unit="min")
        sensitivity = _rt_affine_sensitivity(observed, reference, method, required)
        return RTAlignmentFit(
            status="evaluated",
            model=model,
            method=method,
            n_anchors=n_anchors,
            n_independent_groups=n_groups,
            min_anchors_required=required,
            alignment=alignment,
            condition_number=condition,
            converged=True,
            iterations=iterations,
            before=before,
            after=after,
            parameter_sensitivity=sensitivity,
        )
    # piecewise_linear
    order = np.argsort(observed)
    sorted_observed = observed[order]
    sorted_reference = reference[order]
    if np.any(np.diff(sorted_observed) <= 0.0) or np.any(
        np.diff(sorted_reference) <= 0.0
    ):
        return RTAlignmentFit(
            status="not_strictly_monotonic",
            model=model,
            method=method,
            n_anchors=n_anchors,
            n_independent_groups=n_groups,
            min_anchors_required=required,
            alignment=None,
            condition_number=None,
            converged=None,
            iterations=None,
            before=before,
            after=None,
        )
    alignment = RTAlignmentModel(
        model=model,
        observed_knots_min=tuple(float(v) for v in sorted_observed),
        reference_knots_min=tuple(float(v) for v in sorted_reference),
        coverage_observed_min=coverage,
    )
    aligned = np.interp(sorted_observed, sorted_observed, sorted_reference)
    after = summarize_residuals(aligned - sorted_reference, unit="min")
    return RTAlignmentFit(
        status="evaluated",
        model=model,
        method=method,
        n_anchors=n_anchors,
        n_independent_groups=n_groups,
        min_anchors_required=required,
        alignment=alignment,
        condition_number=None,
        converged=True,
        iterations=0,
        before=before,
        after=after,
    )


def _rt_location_sensitivity(
    target: np.ndarray, method: str, required: int
) -> tuple[tuple[str, float, float], ...]:
    if target.size - 1 < required:
        return ()
    values = []
    for index in range(target.size):
        mask = np.ones(target.size, dtype=bool)
        mask[index] = False
        value, _, _ = _robust_location(target[mask], method)
        values.append(value)
    return (("alpha_min", min(values), max(values)),)


def _rt_affine_sensitivity(
    observed: np.ndarray, reference: np.ndarray, method: str, required: int
) -> tuple[tuple[str, float, float], ...]:
    if observed.size - 1 < required:
        return ()
    alphas: list[float] = []
    betas: list[float] = []
    for index in range(observed.size):
        mask = np.ones(observed.size, dtype=bool)
        mask[index] = False
        x = observed[mask]
        y = reference[mask]
        mean_x = float(np.mean(x))
        intercept_at_mean, slope, _, _, _ = _linear_fit(x, y, method)
        alphas.append(float(intercept_at_mean - slope * mean_x))
        betas.append(float(slope))
    return (
        ("alpha_min", min(alphas), max(alphas)),
        ("beta", min(betas), max(betas)),
    )


def apply_rt_alignment(
    model: RTAlignmentModel, observed_rt_min: float
) -> CalibratedValue:
    """Map one observed RT to the reference scale; refuse extrapolation."""
    observed = float(observed_rt_min)
    if not math.isfinite(observed) or observed < 0.0:
        return CalibratedValue("invalid_observed_rt", observed, None, None, "min")
    if model.coverage_observed_min is None:
        return CalibratedValue(
            "not_evaluated_missing_coverage", observed, None, None, "min"
        )
    low, high = model.coverage_observed_min
    if observed < low or observed > high:
        return CalibratedValue("extrapolation_unsupported", observed, None, None, "min")
    if model.model in {"constant_shift", "affine"}:
        if model.alpha_min is None or model.beta is None:
            return CalibratedValue(
                "not_evaluated_invalid_model", observed, None, None, "min"
            )
        if not all(math.isfinite(v) for v in (model.alpha_min, model.beta)):
            return CalibratedValue(
                "not_evaluated_invalid_model", observed, None, None, "min"
            )
        aligned = model.alpha_min + model.beta * observed
    elif model.model == "piecewise_linear":
        knots_x = np.asarray(model.observed_knots_min, dtype=np.float64)
        knots_y = np.asarray(model.reference_knots_min, dtype=np.float64)
        if knots_x.size < 2 or knots_x.size != knots_y.size:
            return CalibratedValue(
                "not_evaluated_invalid_model", observed, None, None, "min"
            )
        aligned = float(np.interp(observed, knots_x, knots_y))
    else:
        return CalibratedValue(
            "not_evaluated_unknown_model", observed, None, None, "min"
        )
    if not math.isfinite(aligned) or aligned < 0.0:
        return CalibratedValue(
            "not_evaluated_invalid_aligned_value", observed, None, None, "min"
        )
    return CalibratedValue("evaluated", observed, aligned, aligned - observed, "min")


def rt_residuals_after_alignment(
    alignment: RTAlignmentModel,
    anchors: Sequence[RTAnchorPair],
) -> tuple[str, tuple[float, ...] | None, int]:
    """Return signed min residuals after alignment, refusing extrapolation."""
    pairs = list(anchors)
    if not pairs:
        return "insufficient_anchors", None, 0
    reference = np.asarray([p.reference_rt_min for p in pairs], dtype=np.float64)
    observed = np.asarray([p.observed_rt_min for p in pairs], dtype=np.float64)
    labels = [p.label for p in pairs]
    if (
        not np.all(np.isfinite(reference))
        or not np.all(np.isfinite(observed))
        or np.any(reference < 0.0)
        or np.any(observed < 0.0)
    ):
        return "invalid_anchor_values", None, 0
    if _duplicate_correspondence(reference, observed, labels):
        return "ambiguous_correspondence", None, 0
    residuals: list[float] = []
    outside = 0
    for ref, obs in zip(reference.tolist(), observed.tolist(), strict=True):
        applied = apply_rt_alignment(alignment, obs)
        if applied.status == "extrapolation_unsupported":
            outside += 1
            continue
        if applied.calibrated is None:
            return applied.status, None, outside
        residuals.append(applied.calibrated - ref)
    if outside:
        return "extrapolation_unsupported", None, outside
    return "evaluated", tuple(residuals), 0


def validate_rt_alignment(
    fit: RTAlignmentFit,
    validation_anchors: Sequence[RTAnchorPair],
    *,
    min_anchors: int = DEFAULT_MIN_SAMPLES,
) -> RTValidation:
    """Evaluate a fitted RT alignment on separate held-out pairs."""
    if fit.status != "evaluated" or fit.alignment is None:
        return RTValidation(
            status="not_evaluated_fit_unavailable",
            n_anchors=len(validation_anchors),
            n_outside_coverage=0,
            before=None,
            after=None,
            generalization_status="not_evaluated",
            overfit_suspected=False,
            detail="No evaluated alignment model is available for held-out validation.",
        )
    pairs = list(validation_anchors)
    n = len(pairs)
    if n < min_anchors:
        return RTValidation(
            status="insufficient_held_out_anchors",
            n_anchors=n,
            n_outside_coverage=0,
            before=None,
            after=None,
            generalization_status="insufficient_held_out_anchors",
            overfit_suspected=False,
            detail=f"{n} held-out anchors are fewer than the required {min_anchors}.",
        )
    reference = np.asarray([p.reference_rt_min for p in pairs], dtype=np.float64)
    observed = np.asarray([p.observed_rt_min for p in pairs], dtype=np.float64)
    labels = [p.label for p in pairs]
    if (
        not np.all(np.isfinite(reference))
        or not np.all(np.isfinite(observed))
        or np.any(reference < 0.0)
        or np.any(observed < 0.0)
    ):
        return RTValidation(
            status="invalid_anchor_values",
            n_anchors=n,
            n_outside_coverage=0,
            before=None,
            after=None,
            generalization_status="not_evaluated",
            overfit_suspected=False,
            detail="Held-out anchors must be finite nonnegative values.",
        )
    if _duplicate_correspondence(reference, observed, labels):
        return RTValidation(
            status="ambiguous_correspondence",
            n_anchors=n,
            n_outside_coverage=0,
            before=None,
            after=None,
            generalization_status="not_evaluated",
            overfit_suspected=False,
            detail="Held-out anchors contain duplicate/conflicting correspondences.",
        )
    before_values = observed - reference
    before = summarize_residuals(before_values, unit="min")
    after_values: list[float] = []
    outside = 0
    for ref, obs in zip(reference.tolist(), observed.tolist(), strict=True):
        result = apply_rt_alignment(fit.alignment, obs)
        if result.status == "extrapolation_unsupported":
            outside += 1
            continue
        if result.calibrated is None:
            return RTValidation(
                status="not_evaluated_invalid_alignment",
                n_anchors=n,
                n_outside_coverage=outside,
                before=before,
                after=None,
                generalization_status="not_evaluated",
                overfit_suspected=False,
                detail=result.status,
            )
        after_values.append(result.calibrated - ref)
    if outside:
        return RTValidation(
            status="extrapolation_unsupported",
            n_anchors=n,
            n_outside_coverage=outside,
            before=before,
            after=None,
            generalization_status="not_evaluated",
            overfit_suspected=False,
            detail=f"{outside} held-out anchors lie outside fitted anchor coverage; "
            "no aligned residual is reported for them.",
        )
    after = summarize_residuals(after_values, unit="min")
    improved = after.median_absolute < before.median_absolute
    generalization = "improved_on_held_out" if improved else "not_improved_on_held_out"
    overfit = False
    if (
        fit.before is not None
        and fit.after is not None
        and fit.after.median_absolute < fit.before.median_absolute
        and not improved
    ):
        overfit = True
    detail = "Held-out median absolute residual " + (
        "improved." if improved else "did not improve."
    )
    if overfit:
        detail += (
            " Training residual improved but held-out did not: overfitting/"
            "degradation diagnostic (not a statistical proof)."
        )
    return RTValidation(
        status="evaluated",
        n_anchors=n,
        n_outside_coverage=0,
        before=before,
        after=after,
        generalization_status=generalization,
        overfit_suspected=overfit,
        detail=detail,
    )


# ---------------------------------------------------------------------------
# Comparability evidence
# ---------------------------------------------------------------------------
def _dimension_comparability(
    dimension: str,
    residuals: Sequence[float] | None,
    *,
    tolerance: float,
    unit: str,
    min_samples: int,
) -> DimensionComparability:
    assumptions = (
        "Residual values are supplied explicitly on the stated unit/scale.",
        "The tolerance is an external declared criterion, not inferred from the data.",
        "The interval is the observed residual range [min, max], not a confidence "
        "interval and with no assumed coverage probability.",
        "Comparability applies only to the evaluated anchors/features and does "
        "not establish identification accuracy.",
    )
    if not math.isfinite(tolerance) or tolerance < 0.0:
        raise ValueError("tolerance must be finite and nonnegative")
    if residuals is None:
        return DimensionComparability(
            dimension=dimension,
            status="insufficient_evidence_not_provided",
            tolerance=float(tolerance),
            unit=unit,
            n=0,
            interval=None,
            residual_summary=None,
            assumptions=assumptions,
            detail="No residual evidence was provided for this dimension.",
        )
    array = np.asarray(residuals, dtype=np.float64).reshape(-1)
    if not np.all(np.isfinite(array)):
        return DimensionComparability(
            dimension=dimension,
            status="insufficient_evidence_invalid_values",
            tolerance=float(tolerance),
            unit=unit,
            n=int(array.size),
            interval=None,
            residual_summary=None,
            assumptions=assumptions,
            detail="Residual evidence contains non-finite values.",
        )
    n = int(array.size)
    if n < min_samples:
        return DimensionComparability(
            dimension=dimension,
            status="insufficient_evidence",
            tolerance=float(tolerance),
            unit=unit,
            n=n,
            interval=None,
            residual_summary=None,
            assumptions=assumptions,
            detail=(
                f"{n} residuals are fewer than the required {min_samples}; "
                "no comparability interval is reported."
            ),
        )
    summary = summarize_residuals(array, unit=unit)
    low = float(np.min(array))
    high = float(np.max(array))
    interval = ResidualInterval(
        low=low,
        high=high,
        n=n,
        unit=unit,
        kind="observed_residual_range",
        assumptions=assumptions,
    )
    within = low >= -tolerance and high <= tolerance
    status = (
        "comparable_within_declared_tolerance"
        if within
        else "non_comparable_outside_declared_tolerance"
    )
    detail = (
        f"Observed residual range [{low:g}, {high:g}] {unit} "
        + ("lies within" if within else "exceeds")
        + f" declared +/-{tolerance:g} {unit} tolerance."
    )
    return DimensionComparability(
        dimension=dimension,
        status=status,
        tolerance=float(tolerance),
        unit=unit,
        n=n,
        interval=interval,
        residual_summary=summary,
        assumptions=assumptions,
        detail=detail,
    )


def compare_mass_evidence(
    residuals_ppm: Sequence[float] | None,
    *,
    tolerance_ppm: float,
    min_samples: int = DEFAULT_MIN_SAMPLES,
) -> DimensionComparability:
    return _dimension_comparability(
        "mass",
        residuals_ppm,
        tolerance=tolerance_ppm,
        unit="ppm",
        min_samples=min_samples,
    )


def compare_rt_evidence(
    residuals_min: Sequence[float] | None,
    *,
    tolerance_min: float,
    min_samples: int = DEFAULT_MIN_SAMPLES,
) -> DimensionComparability:
    return _dimension_comparability(
        "retention_time",
        residuals_min,
        tolerance=tolerance_min,
        unit="min",
        min_samples=min_samples,
    )


def _compare_field(
    field: str,
    value_a: Any,
    value_b: Any,
    *,
    sequence: bool = False,
) -> FieldComparison:
    if value_a is None and value_b is None:
        return FieldComparison(field, "not_provided", value_a, value_b)
    if value_a is None or value_b is None:
        return FieldComparison(field, "insufficient_metadata", value_a, value_b)
    if sequence:
        set_a = set(value_a)
        set_b = set(value_b)
        if not set_a and not set_b:
            return FieldComparison(field, "not_provided", value_a, value_b)
        status = "match" if set_a == set_b else "conflict"
        return FieldComparison(field, status, value_a, value_b)
    if isinstance(value_a, float) and isinstance(value_b, float):
        if not math.isfinite(value_a) or not math.isfinite(value_b):
            return FieldComparison(field, "insufficient_metadata", value_a, value_b)
        status = (
            "match"
            if math.isclose(value_a, value_b, rel_tol=0.0, abs_tol=1e-9)
            else "conflict"
        )
        return FieldComparison(field, status, value_a, value_b)
    if isinstance(value_a, tuple) and isinstance(value_b, tuple):
        if len(value_a) != len(value_b):
            return FieldComparison(field, "conflict", value_a, value_b)
        if not all(
            isinstance(x, float) and isinstance(y, float)
            for x, y in zip(value_a, value_b, strict=True)
        ):
            return FieldComparison(field, "conflict", value_a, value_b)
        status = (
            "match"
            if all(
                math.isclose(x, y, rel_tol=0.0, abs_tol=1e-9)
                for x, y in zip(value_a, value_b, strict=True)
            )
            else "conflict"
        )
        return FieldComparison(field, status, value_a, value_b)
    status = "match" if value_a == value_b else "conflict"
    return FieldComparison(field, status, value_a, value_b)


def compare_acquisition_profiles(
    profile_a: AcquisitionComparabilityProfile,
    profile_b: AcquisitionComparabilityProfile,
) -> ContextComparability:
    """Compare declared acquisition fields without inferring missing values."""
    comparisons = (
        _compare_field("polarity", profile_a.polarity, profile_b.polarity),
        _compare_field("ms_level", profile_a.ms_level, profile_b.ms_level),
        _compare_field(
            "activation_methods",
            profile_a.activation_methods,
            profile_b.activation_methods,
            sequence=True,
        ),
        _compare_field(
            "collision_energy_ev",
            profile_a.collision_energy_ev,
            profile_b.collision_energy_ev,
        ),
        _compare_field(
            "normalized_collision_energy_percent",
            profile_a.normalized_collision_energy_percent,
            profile_b.normalized_collision_energy_percent,
        ),
        _compare_field("precursor_mz", profile_a.precursor_mz, profile_b.precursor_mz),
        _compare_field(
            "isolation_bounds_mz",
            profile_a.isolation_bounds_mz,
            profile_b.isolation_bounds_mz,
        ),
        _compare_field(
            "analyser_terms",
            profile_a.analyser_terms,
            profile_b.analyser_terms,
            sequence=True,
        ),
    )
    statuses = {comparison.status for comparison in comparisons}
    assumptions = (
        "Only explicitly supplied declared fields are compared; absent fields are "
        "insufficient metadata and are never filled with defaults.",
        "Matching declared settings do not establish comparable delivered "
        "instrument performance or analytical equivalence.",
        "Continuous fields are compared for equality at absolute tolerance 1e-9; "
        "sequence fields are compared as sets.",
    )
    if "conflict" in statuses:
        status = "non_comparable_conflict"
        detail = "At least one declared acquisition field conflicts between inputs."
    elif "insufficient_metadata" in statuses:
        status = "insufficient_evidence"
        detail = (
            "At least one declared acquisition field is present on one input and "
            "absent on the other; absent fields are never defaulted."
        )
    elif "match" in statuses:
        status = "comparable_declared_fields_match"
        detail = (
            "All mutually supplied declared acquisition fields match; fields "
            "absent on both inputs are reported as not_provided."
        )
    else:
        status = "insufficient_evidence"
        detail = "No declared acquisition field was supplied on both inputs."
    return ContextComparability(
        dimension="acquisition_context",
        status=status,
        fields=comparisons,
        assumptions=assumptions,
        detail=detail,
    )


def assess_comparability(
    *,
    mass: DimensionComparability | None,
    retention_time: DimensionComparability | None,
    acquisition_context: ContextComparability | None,
) -> ComparabilityReport:
    """Combine separate evidence dimensions without a composite score."""
    mass_evidence = mass or _dimension_comparability(
        "mass", None, tolerance=0.0, unit="ppm", min_samples=DEFAULT_MIN_SAMPLES
    )
    rt_evidence = retention_time or _dimension_comparability(
        "retention_time",
        None,
        tolerance=0.0,
        unit="min",
        min_samples=DEFAULT_MIN_SAMPLES,
    )
    context_evidence = acquisition_context or ContextComparability(
        dimension="acquisition_context",
        status="insufficient_evidence_not_provided",
        fields=(),
        assumptions=("No acquisition-context profiles were supplied.",),
        detail="No declared acquisition-context evidence was provided.",
    )
    statuses = (
        mass_evidence.status,
        rt_evidence.status,
        context_evidence.status,
    )
    if any("non_comparable" in status for status in statuses):
        status = "non_comparable"
        detail = "At least one evidence dimension is explicitly non-comparable."
    elif all(
        status
        in {
            "comparable_within_declared_tolerance",
            "comparable_declared_fields_match",
        }
        for status in statuses
    ):
        status = "comparable_within_declared_criteria"
        detail = (
            "All supplied evidence dimensions satisfy their declared criteria; "
            "see each dimension's assumptions and interval."
        )
    else:
        status = "insufficient_evidence"
        detail = (
            "At least one evidence dimension is insufficient or not provided; "
            "no comparability conclusion is asserted."
        )
    assumptions = (
        "Mass, retention-time and acquisition-context evidence are reported "
        "separately; no single score is computed.",
        "Declared tolerances are external criteria, not statistical confidence levels.",
        "Comparability is limited to the supplied anchors/features and declared "
        "context; it does not establish compound identification.",
    )
    return ComparabilityReport(
        status=status,
        mass=mass_evidence,
        retention_time=rt_evidence,
        acquisition_context=context_evidence,
        assumptions=assumptions,
        detail=detail,
    )
