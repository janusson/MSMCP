"""Deterministic analytical primitives for background-aware QC evidence.

These functions are deliberately independent of MCP transport and report
rendering.  They encode:

* an explicit *declared background* contract for robust location/spread
  estimates and a ``median + k * scale`` threshold, with statuses for
  insufficient, censored, saturated and zero-scale samples;
* predictive applicability guards so that recorded centroid peak lists or
  undeclared profile samples are never silently treated as background;
* per-diagnostic-ion observed match records carrying signed mass error,
  intensity, applicability, acquisition context and optional background-support
  status;
* observed isolation-window interference counts/fractions from a precursor
  survey scan.

None of these primitives produces an identification probability, composite
confidence score, calibrated SNR or transmitted-ion purity.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np

BackgroundOrigin = Literal[
    "declared_background",
    "centroid_peaks",
    "profile_samples",
]
BackgroundEstimator = Literal[
    "mad_unscaled",
    "mad_scaled",
    "iqr_scaled",
]

BACKGROUND_ESTIMATORS: tuple[str, ...] = (
    "mad_unscaled",
    "mad_scaled",
    "iqr_scaled",
)
MAD_TO_SIGMA_FACTOR = 1.4826
"""Gaussian consistency factor reported explicitly with ``mad_scaled``.

It presumes approximately Gaussian background deviations.  The unscaled MAD
(``mad_unscaled``) makes no distributional factor assumption; ``iqr_scaled``
uses the Gaussian-consistent IQR factor below.
"""
IQR_TO_SIGMA_FACTOR = 1.3489795003921634


@dataclass(frozen=True, slots=True)
class BackgroundCharacterization:
    """A robust background characterization or an explicit insufficiency status."""

    status: str
    detail: str
    origin: str
    representation: str | None
    estimator: str
    k: float
    n_total: int
    n_finite: int
    n_positive: int
    n_zero: int
    n_negative: int
    n_nonfinite: int
    median: float | None
    mad: float | None
    iqr: float | None
    scale: float | None
    threshold: float | None


@dataclass(frozen=True, slots=True)
class BackgroundPeakClassification:
    """Whether an observed intensity exceeds a declared background threshold."""

    status: str
    intensity: float
    threshold: float | None
    comparison: Literal["above", "at_or_below"] | None


@dataclass(frozen=True, slots=True)
class DiagnosticObservation:
    """Observed coincidence of one catalogue m/z with one detected peak."""

    bit: int
    label: str
    reference_mz: float
    match_status: str
    matched_mz: float | None
    signed_mass_error_da: float | None
    abs_mass_error_ppm: float | None
    intensity: float | None
    total_positive_intensity: float
    intensity_fraction: float | None
    background_support_status: str
    background_threshold: float | None
    background_estimator: str | None
    background_k: float | None


@dataclass(frozen=True, slots=True)
class DiagnosticSpectrumEvidence:
    """Diagnostic m/z observations for one spectrum with explicit applicability."""

    status: str
    spectrum_index: int | None
    ms_level: int | None
    representation_status: str
    acquisition_context: str | None
    tolerance_da: float
    total_positive_peak_count: int
    excluded_peak_count: int
    total_positive_intensity: float
    observations: tuple[DiagnosticObservation, ...]


def _finite_median(values: np.ndarray) -> float | None:
    if values.size == 0:
        return None
    return float(np.median(values))


def characterize_background(
    values: Sequence[float] | np.ndarray,
    *,
    origin: BackgroundOrigin,
    representation: str | None = None,
    estimator: BackgroundEstimator = "mad_scaled",
    k: float = 3.0,
    min_samples: int = 8,
    zero_fraction_limit: float = 0.5,
    censoring_floor: float | None = None,
    censoring_fraction_limit: float = 0.5,
    saturation_value: float | None = None,
    saturation_fraction_limit: float = 0.05,
) -> BackgroundCharacterization:
    """Characterize explicitly declared background samples.

    ``origin`` is a caller contract, not an inference.  Only
    ``"declared_background"`` can yield a numeric threshold; centroid peak
    lists and profile samples without a declared background region return an
    explicit ``not_applicable_*`` status while still exposing descriptive
    statistics.  The threshold is ``median + k * scale`` where ``scale``
    depends on the selected robust estimator.  ``k`` and estimator assumptions
    are returned alongside the value.
    """
    array = np.asarray(values, dtype=np.float64).reshape(-1)
    n_total = int(array.size)
    finite_mask = np.isfinite(array)
    finite = array[finite_mask]
    positive_mask = finite > 0.0
    n_finite = int(finite.size)
    n_positive = int(np.count_nonzero(positive_mask))
    n_zero = int(np.count_nonzero(finite == 0.0))
    n_negative = int(np.count_nonzero(finite < 0.0))
    n_nonfinite = n_total - n_finite

    median: float | None = None
    mad: float | None = None
    iqr: float | None = None
    if n_finite:
        median = _finite_median(finite)
        assert median is not None
        mad = _finite_median(np.abs(finite - median))
        q25, q75 = np.percentile(finite, [25.0, 75.0])
        iqr = float(q75 - q25)

    def result(
        status: str,
        detail: str,
        *,
        scale: float | None = None,
        threshold: float | None = None,
    ) -> BackgroundCharacterization:
        return BackgroundCharacterization(
            status=status,
            detail=detail,
            origin=origin,
            representation=representation,
            estimator=estimator,
            k=float(k),
            n_total=n_total,
            n_finite=n_finite,
            n_positive=n_positive,
            n_zero=n_zero,
            n_negative=n_negative,
            n_nonfinite=n_nonfinite,
            median=median,
            mad=mad,
            iqr=iqr,
            scale=scale,
            threshold=threshold,
        )

    if origin == "centroid_peaks":
        return result(
            "not_applicable_centroid_peak_list",
            "Recorded centroid peaks are post-peak-picking retained features, "
            "not samples of a background-only population; median/MAD or k*MAD "
            "is descriptive only and no background threshold is emitted.",
        )
    if origin == "profile_samples":
        return result(
            "not_applicable_profile_samples",
            "Profile samples are not background unless an explicit background "
            "region or blank-derived sampling model is declared and validated; "
            "no background threshold is emitted.",
        )
    if origin != "declared_background":
        return result(
            "not_applicable_unknown_origin",
            "The sample origin is not a recognized declared-background contract.",
        )

    if estimator not in BACKGROUND_ESTIMATORS:
        return result(
            "invalid_estimator",
            f"Estimator must be one of {', '.join(BACKGROUND_ESTIMATORS)}.",
        )
    if not math.isfinite(k) or k <= 0.0:
        return result("invalid_k", "k must be a finite positive multiplier.")
    if min_samples < 1:
        return result("invalid_min_samples", "min_samples must be >= 1.")
    if not (0.0 < zero_fraction_limit <= 1.0):
        return result(
            "invalid_zero_fraction_limit",
            "zero_fraction_limit must be in (0, 1].",
        )
    if censoring_floor is not None and (
        not math.isfinite(censoring_floor) or censoring_floor < 0.0
    ):
        return result(
            "invalid_censoring_floor",
            "censoring_floor must be a finite nonnegative value.",
        )
    if not (0.0 <= censoring_fraction_limit <= 1.0):
        return result(
            "invalid_censoring_fraction_limit",
            "censoring_fraction_limit must be in [0, 1].",
        )
    if saturation_value is not None and (
        not math.isfinite(saturation_value) or saturation_value < 0.0
    ):
        return result(
            "invalid_saturation_value",
            "saturation_value must be a finite nonnegative value.",
        )
    if not (0.0 <= saturation_fraction_limit <= 1.0):
        return result(
            "invalid_saturation_fraction_limit",
            "saturation_fraction_limit must be in [0, 1].",
        )

    if n_finite == 0:
        return result(
            "insufficient_no_finite_samples",
            "No finite background sample values are available.",
        )
    if n_negative:
        return result(
            "negative_values_present",
            "Negative background sample values are outside the nonnegative "
            "recorded-intensity domain; no threshold is emitted.",
        )
    if n_finite < min_samples:
        return result(
            "insufficient_samples",
            f"{n_finite} finite samples are fewer than the required {min_samples}.",
        )
    zero_fraction = n_zero / n_finite
    if zero_fraction > zero_fraction_limit:
        return result(
            "zero_inflated_or_censored",
            f"Zero values are {zero_fraction:.3f} of finite samples, above "
            f"{zero_fraction_limit:.3f}; the low end is censored/zero-inflated.",
        )
    if censoring_floor is not None:
        censored_fraction = int(np.count_nonzero(finite <= censoring_floor)) / n_finite
        if censored_fraction > censoring_fraction_limit:
            return result(
                "censored_at_floor",
                f"Values at or below the declared censoring floor are "
                f"{censored_fraction:.3f} of finite samples, above "
                f"{censoring_fraction_limit:.3f}.",
            )
    if saturation_value is not None:
        saturated_fraction = (
            int(np.count_nonzero(finite >= saturation_value)) / n_finite
        )
        if saturated_fraction > saturation_fraction_limit:
            return result(
                "saturated",
                f"Values at or above the declared saturation value are "
                f"{saturated_fraction:.3f} of finite samples, above "
                f"{saturation_fraction_limit:.3f}.",
            )
    if n_finite < 2 or int(np.unique(finite).size) < 2:
        return result(
            "zero_scale",
            "Fewer than two distinct finite background values give zero spread.",
        )
    assert median is not None and mad is not None and iqr is not None
    if estimator == "mad_unscaled":
        scale = mad
    elif estimator == "mad_scaled":
        scale = MAD_TO_SIGMA_FACTOR * mad
    else:
        scale = iqr / IQR_TO_SIGMA_FACTOR
    if not math.isfinite(scale) or scale <= 0.0:
        return result(
            "zero_scale",
            "The selected robust scale is zero; a k*scale threshold is undefined.",
            scale=scale,
        )
    threshold = median + k * scale
    if not math.isfinite(threshold):
        return result(
            "nonfinite_threshold",
            "median + k*scale is not finite.",
            scale=scale,
        )
    return result(
        "evaluated",
        f"Declared background samples characterized with {estimator}, "
        f"k={k:g}; threshold=median+k*scale on the source intensity scale.",
        scale=scale,
        threshold=threshold,
    )


def classify_intensity_against_background(
    intensity: float,
    model: BackgroundCharacterization,
) -> BackgroundPeakClassification:
    """Classify one observed intensity against an evaluated background model."""
    value = float(intensity)
    if model.status != "evaluated" or model.threshold is None:
        return BackgroundPeakClassification(
            "not_evaluated_background_model_unavailable",
            value,
            model.threshold,
            None,
        )
    if not math.isfinite(value) or value <= 0.0:
        return BackgroundPeakClassification(
            "not_evaluated_nonpositive_or_nonfinite_intensity",
            value,
            model.threshold,
            None,
        )
    comparison: Literal["above", "at_or_below"] = (
        "above" if value > model.threshold else "at_or_below"
    )
    status = (
        "above_declared_background_threshold"
        if comparison == "above"
        else "at_or_below_declared_background_threshold"
    )
    return BackgroundPeakClassification(status, value, model.threshold, comparison)


def diagnostic_spectrum_evidence(
    mz: Sequence[float] | np.ndarray,
    intensity: Sequence[float] | np.ndarray,
    *,
    catalogue: Iterable[tuple[str, float, int]],
    tolerance_da: float,
    ms_level: int | None,
    representation: str | None,
    acquisition_context: str | None = None,
    background_model: BackgroundCharacterization | None = None,
    spectrum_index: int | None = None,
) -> DiagnosticSpectrumEvidence:
    """Record observed diagnostic m/z coincidences with context and optional support.

    Presence uses finite positive m/z and intensity within the inclusive
    ``tolerance_da`` window.  A nearest-peak tie leaves the peak m/z, mass error
    and intensity unattributed.  Even when an explicit background model marks a
    peak above threshold, the result is background-support evidence only, not
    fragment authenticity or compound identification.
    """
    mz_array = np.asarray(mz, dtype=np.float64).reshape(-1)
    intensity_array = np.asarray(intensity, dtype=np.float64).reshape(-1)
    if ms_level is None:
        status = "evaluated_ms_level_unstated"
    elif ms_level == 1:
        status = "not_applicable_not_tandem"
    elif ms_level < 1:
        status = "not_applicable_invalid_ms_level"
    else:
        status = "evaluated"
    if representation == "centroid":
        representation_status = "centroid"
    elif representation == "profile":
        representation_status = "profile_unvalidated"
    else:
        representation_status = "unknown"

    if mz_array.size != intensity_array.size:
        return DiagnosticSpectrumEvidence(
            "not_evaluated_invalid_peak_arrays",
            spectrum_index,
            ms_level,
            representation_status,
            acquisition_context,
            float(tolerance_da),
            0,
            int(max(mz_array.size, intensity_array.size)),
            0.0,
            (),
        )
    valid_mask = (
        np.isfinite(mz_array)
        & np.isfinite(intensity_array)
        & (mz_array > 0.0)
        & (intensity_array > 0.0)
    )
    excluded = int(mz_array.size - np.count_nonzero(valid_mask))
    valid_mz = mz_array[valid_mask]
    valid_intensity = intensity_array[valid_mask]
    total_positive = (
        math.fsum(float(value) for value in valid_intensity)
        if valid_intensity.size
        else 0.0
    )
    if status != "evaluated" and not status.startswith("evaluated_"):
        return DiagnosticSpectrumEvidence(
            status,
            spectrum_index,
            ms_level,
            representation_status,
            acquisition_context,
            float(tolerance_da),
            int(valid_mz.size),
            excluded,
            total_positive,
            (),
        )

    observations: list[DiagnosticObservation] = []
    tolerance = float(tolerance_da)
    for label, mass, bit in catalogue:
        reference = float(mass)
        lower = np.nextafter(reference - tolerance, -np.inf)
        upper = np.nextafter(reference + tolerance, np.inf)
        in_window = np.flatnonzero((valid_mz >= lower) & (valid_mz <= upper))
        if in_window.size == 0:
            continue
        distances = np.abs(valid_mz[in_window] - reference)
        minimum = float(np.min(distances))
        nearest = in_window[distances == minimum]
        if nearest.size != 1:
            observation = DiagnosticObservation(
                bit=int(bit),
                label=str(label),
                reference_mz=reference,
                match_status="ambiguous_nearest_peak_tie",
                matched_mz=None,
                signed_mass_error_da=None,
                abs_mass_error_ppm=None,
                intensity=None,
                total_positive_intensity=total_positive,
                intensity_fraction=None,
                background_support_status=("not_evaluated_ambiguous_nearest_peak_tie"),
                background_threshold=(
                    background_model.threshold if background_model is not None else None
                ),
                background_estimator=(
                    background_model.estimator if background_model is not None else None
                ),
                background_k=(
                    background_model.k if background_model is not None else None
                ),
            )
            observations.append(observation)
            continue
        peak_index = int(nearest[0])
        peak_mz = float(valid_mz[peak_index])
        peak_intensity = float(valid_intensity[peak_index])
        signed_error = peak_mz - reference
        abs_ppm = abs(signed_error) / reference * 1e6 if reference > 0 else None
        intensity_fraction = (
            peak_intensity / total_positive
            if total_positive > 0.0 and math.isfinite(total_positive)
            else None
        )
        if background_model is None:
            support_status = "not_evaluated_no_declared_background_model"
        else:
            support_status = classify_intensity_against_background(
                peak_intensity, background_model
            ).status
        observations.append(
            DiagnosticObservation(
                bit=int(bit),
                label=str(label),
                reference_mz=reference,
                match_status="matched_nearest_peak",
                matched_mz=peak_mz,
                signed_mass_error_da=signed_error,
                abs_mass_error_ppm=abs_ppm,
                intensity=peak_intensity,
                total_positive_intensity=total_positive,
                intensity_fraction=intensity_fraction,
                background_support_status=support_status,
                background_threshold=(
                    background_model.threshold if background_model is not None else None
                ),
                background_estimator=(
                    background_model.estimator if background_model is not None else None
                ),
                background_k=(
                    background_model.k if background_model is not None else None
                ),
            )
        )
    return DiagnosticSpectrumEvidence(
        status,
        spectrum_index,
        ms_level,
        representation_status,
        acquisition_context,
        tolerance,
        int(valid_mz.size),
        excluded,
        total_positive,
        tuple(observations),
    )
