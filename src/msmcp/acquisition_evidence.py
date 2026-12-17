"""Bounded, source-faithful acquisition evidence calculations for QC.

This module extends the source declarations in :mod:`msmcp.acquisition` into
descriptive evidence that can be reported without inventing a confidence score
or a noise model:

* noise-floor applicability by centroid/profile representation (never a numeric
  noise floor when the required inputs are absent);
* precursor-relative fragment-region observations for centroided tandem spectra
  with an unambiguous precursor m/z;
* observed precursor-isolation-window composition from a bounded history of
  associated centroid MS1 scans, plus any source-declared MS:1003167 value.

The isolation calculation reports an *observed MS1 intensity fraction under an
equal-transmission assumption*; it is deliberately not named isolation purity.
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, fields, is_dataclass
from typing import Any

import numpy as np

from msmcp.acquisition import Declaration, InstrumentContext, Terms
from msmcp.mzml import Spectrum

MS1_HISTORY_LIMIT = 16
MS1_PEAK_VALUE_BUDGET = 250_000
MZ_UNIT_ACCESSION = "MS:1000040"
TRANSMISSION_ACCESSION = "MS:1000236"
DECLARED_PRECURSOR_PURITY = "MS:1003167"
_MZ_UNIT_NAMES = {"m/z"}


@dataclass(frozen=True, slots=True)
class NoiseFloorAssessment:
    """Why a noise floor is or is not estimated for a spectrum representation."""

    representation: str | None
    status: str
    detail: str


@dataclass(frozen=True, slots=True)
class PrecursorResolution:
    """Unambiguous precursor m/z for fragment-region calculations, if any."""

    mz: float | None
    status: str
    source: str | None = None
    unit_status: str | None = None


@dataclass(frozen=True, slots=True)
class FragmentRegionEvidence:
    """Observed centroided peaks below an unambiguous precursor m/z."""

    status: str
    precursor: PrecursorResolution | None = None
    fragment_peak_count: int | None = None
    at_or_above_precursor_peak_count: int | None = None
    excluded_peak_count: int | None = None
    fragment_region_intensity: float | None = None
    total_positive_intensity: float | None = None
    fragment_region_intensity_fraction: float | None = None


@dataclass(frozen=True, slots=True)
class DeclaredPurity:
    """Any source-declared MSn-1 isolation-window precursor purity term."""

    status: str
    value: float | None
    terms: Terms = ()


@dataclass(frozen=True, slots=True)
class TransmissionEvidence:
    """Any source-declared MS:1000236 transmission terms (not a window profile)."""

    status: str
    terms: Terms = ()


@dataclass(frozen=True, slots=True)
class IsolationEvidence:
    """Observed MS1 isolation-window composition; never an asserted purity score."""

    status: str
    association: str | None = None
    associated_ms1_native_id: str | None = None
    associated_ms1_index: int | None = None
    associated_ms1_scan_ordinal: int | None = None
    timing_gap_min: float | None = None
    isolation_bounds_mz: tuple[float, float] | None = None
    precursor_mz: float | None = None
    ms1_representation: str | None = None
    precursor_peak_mz: float | None = None
    precursor_peak_residual_da: float | None = None
    precursor_peak_intensity: float | None = None
    window_peak_count: int | None = None
    window_total_intensity: float | None = None
    precursor_intensity_fraction: float | None = None
    other_window_peak_count: int | None = None
    other_window_intensity: float | None = None
    other_window_intensity_fraction: float | None = None
    nearest_other_peak_status: str | None = None
    nearest_other_peak_mz: float | None = None
    nearest_other_peak_distance_da: float | None = None
    nearest_other_peak_intensity: float | None = None
    transmission: TransmissionEvidence = TransmissionEvidence("not_stated")
    declared_purity: DeclaredPurity = DeclaredPurity("absent", None)


@dataclass(frozen=True, slots=True)
class IsolationInterferenceEvidence:
    """Observed other peaks in a declared isolation window; never purity."""

    status: str
    window_peak_count: int
    precursor_peak_mz: float | None
    precursor_peak_intensity: float | None
    window_total_intensity: float | None
    other_window_peak_count: int | None
    other_window_intensity: float | None
    other_window_intensity_fraction: float | None
    nearest_other_peak_status: str
    nearest_other_peak_mz: float | None
    nearest_other_peak_distance_da: float | None
    nearest_other_peak_intensity: float | None


@dataclass(frozen=True, slots=True)
class SpectrumEvidence:
    """All bounded evidence records computed for one processed spectrum."""

    spectrum_index: int | None
    scan_ordinal: int
    ms_level: int | None
    representation: str | None
    noise_floor: NoiseFloorAssessment
    fragment_region: FragmentRegionEvidence
    isolation: IsolationEvidence


@dataclass(frozen=True, slots=True)
class _MS1Snapshot:
    ordinal: int
    index: int | None
    native_id: str | None
    retention_time: float | None
    polarity: str | None
    representation: str | None
    mz: np.ndarray | None
    intensity: np.ndarray | None
    peaks_available: bool
    unavailable_reason: str | None = None


def noise_floor_status(representation: str | None) -> NoiseFloorAssessment:
    """Classify whether a noise-floor estimate is supported by the source data."""
    if representation == "centroid":
        return NoiseFloorAssessment(
            representation,
            "unsupported_centroided_peak_list",
            "Centroided peak lists are retained features after vendor peak picking "
            "and thresholding, not samples of a noise-only population.",
        )
    if representation == "profile":
        return NoiseFloorAssessment(
            representation,
            "unsupported_profile_without_validated_noise_model",
            "Profile samples may include baseline, but sampling density, smoothing, "
            "processing and intensity scale are not standardised or accompanied by a "
            "validated noise-only region/model; median/MAD or k*MAD is not reported "
            "as a noise floor.",
        )
    return NoiseFloorAssessment(
        representation,
        "unsupported_representation_unknown",
        "Centroid/profile representation is absent or unconfirmed; whether values "
        "are retained peaks or sampled profile points is ambiguous.",
    )


def _valid_mz_declaration(term: Declaration) -> tuple[float | None, str]:
    if term.value is None:
        return None, "invalid_or_missing_value"
    try:
        mz = float(term.value)
    except ValueError:
        return None, "invalid_or_missing_value"
    if not math.isfinite(mz) or mz <= 0.0:
        return None, "invalid_or_missing_value"
    if term.unit_accession is not None and term.unit_accession != MZ_UNIT_ACCESSION:
        return None, "unsupported_or_conflicting_unit"
    if (
        term.unit_name is not None
        and term.unit_name.strip().lower() not in _MZ_UNIT_NAMES
    ):
        return None, "unsupported_or_conflicting_unit"
    if term.unit_accession is None and term.unit_name is None:
        return mz, "unit_not_stated"
    return mz, "mz_unit"


def resolve_precursor_mz(spectrum: Spectrum) -> PrecursorResolution:
    """Resolve one unambiguous precursor m/z, preserving ambiguity and absence."""
    acquisition = spectrum.acquisition
    if isinstance(acquisition, InstrumentContext):
        precursors = acquisition.precursors
        if not precursors:
            return PrecursorResolution(None, "missing_precursor")
        if len(precursors) != 1:
            return PrecursorResolution(None, "multiple_precursors")
        mz_terms = [
            term
            for selected_ion in precursors[0].selected_ions
            for term in selected_ion
            if term.accession == "MS:1000744"
        ]
        if not mz_terms:
            return PrecursorResolution(None, "missing_precursor")
        parsed_values: set[float] = set()
        unit_status = "mz_unit"
        for term in mz_terms:
            value, status = _valid_mz_declaration(term)
            if value is None:
                return PrecursorResolution(
                    None,
                    "invalid_or_conflicting_precursor_mz",
                    source="mzml_selected_ion",
                    unit_status=status,
                )
            parsed_values.add(value)
            if status == "unit_not_stated":
                unit_status = "unit_not_stated"
        if len(parsed_values) != 1:
            return PrecursorResolution(
                None,
                "invalid_or_conflicting_precursor_mz",
                source="mzml_selected_ion",
                unit_status=unit_status,
            )
        mz = next(iter(parsed_values))
        scalar = spectrum.precursor_mz
        if scalar is not None and (
            not math.isfinite(scalar)
            or scalar <= 0.0
            or not math.isclose(mz, scalar, rel_tol=0.0, abs_tol=1e-12)
        ):
            return PrecursorResolution(
                None,
                "invalid_or_conflicting_precursor_mz",
                source="mzml_selected_ion",
                unit_status=unit_status,
            )
        return PrecursorResolution(
            mz,
            "unambiguous_mzml_selected_ion",
            source="mzml_selected_ion",
            unit_status=unit_status,
        )
    scalar = spectrum.precursor_mz
    if scalar is None:
        return PrecursorResolution(None, "missing_precursor")
    if not math.isfinite(scalar) or scalar <= 0.0:
        return PrecursorResolution(
            None,
            "invalid_or_conflicting_precursor_mz",
            source="spectrum_scalar",
        )
    return PrecursorResolution(
        scalar,
        "unambiguous_scalar_precursor",
        source="spectrum_scalar",
        unit_status="not_applicable",
    )


def _valid_peak_mask(mz: np.ndarray, intensity: np.ndarray) -> np.ndarray:
    return np.isfinite(mz) & np.isfinite(intensity) & (mz > 0.0) & (intensity > 0.0)


def fragment_region_evidence(spectrum: Spectrum) -> FragmentRegionEvidence:
    """Count observed centroided peaks below an unambiguous precursor m/z."""
    level = spectrum.ms_level
    if level is None:
        return FragmentRegionEvidence("not_evaluated_ms_level_unavailable")
    if level < 2:
        return FragmentRegionEvidence("not_applicable_not_tandem")
    if spectrum.representation == "profile":
        return FragmentRegionEvidence("not_evaluated_profile_representation")
    if spectrum.representation != "centroid":
        return FragmentRegionEvidence("not_evaluated_representation_unknown")

    precursor = resolve_precursor_mz(spectrum)
    if precursor.mz is None:
        status = (
            "not_evaluated_precursor_missing"
            if precursor.status == "missing_precursor"
            else "not_evaluated_precursor_ambiguous"
        )
        return FragmentRegionEvidence(status, precursor=precursor)

    mz = np.asarray(spectrum.mz, dtype=np.float64)
    intensity = np.asarray(spectrum.intensity, dtype=np.float64)
    if mz.ndim != 1 or intensity.ndim != 1 or mz.size != intensity.size:
        return FragmentRegionEvidence(
            "not_evaluated_invalid_peak_arrays", precursor=precursor
        )
    valid = _valid_peak_mask(mz, intensity)
    excluded = int(mz.size - np.count_nonzero(valid))
    valid_mz = mz[valid]
    valid_intensity = intensity[valid]
    if valid_intensity.size == 0:
        return FragmentRegionEvidence(
            "evaluated_no_positive_intensity",
            precursor=precursor,
            fragment_peak_count=0,
            at_or_above_precursor_peak_count=0,
            excluded_peak_count=excluded,
            fragment_region_intensity=0.0,
            total_positive_intensity=0.0,
            fragment_region_intensity_fraction=None,
        )
    below = valid_mz < precursor.mz
    fragment_region_intensity = math.fsum(
        float(value) for value in valid_intensity[below]
    )
    total_intensity = math.fsum(float(value) for value in valid_intensity)
    fraction = (
        fragment_region_intensity / total_intensity
        if total_intensity > 0.0 and math.isfinite(total_intensity)
        else None
    )
    return FragmentRegionEvidence(
        "evaluated",
        precursor=precursor,
        fragment_peak_count=int(np.count_nonzero(below)),
        at_or_above_precursor_peak_count=int(np.count_nonzero(~below)),
        excluded_peak_count=excluded,
        fragment_region_intensity=fragment_region_intensity,
        total_positive_intensity=total_intensity,
        fragment_region_intensity_fraction=fraction,
    )


def _walk_declarations(value: Any) -> Iterator[Declaration]:
    if isinstance(value, Declaration):
        yield value
        return
    if is_dataclass(value):
        for field in fields(value):
            yield from _walk_declarations(getattr(value, field.name))
        return
    if isinstance(value, (tuple, list)):
        for item in value:
            yield from _walk_declarations(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _walk_declarations(item)


def _declared_purity(context: InstrumentContext | None) -> DeclaredPurity:
    if context is None:
        return DeclaredPurity("absent", None)
    terms = tuple(
        term
        for term in _walk_declarations(context)
        if term.accession == DECLARED_PRECURSOR_PURITY
    )
    if not terms:
        return DeclaredPurity("absent", None)
    values: set[float] = set()
    for term in terms:
        if term.value is None:
            return DeclaredPurity("invalid_value", None, terms)
        try:
            value = float(term.value)
        except ValueError:
            return DeclaredPurity("invalid_value", None, terms)
        if not math.isfinite(value) or not 0.0 <= value <= 1.0:
            return DeclaredPurity("invalid_value", None, terms)
        values.add(value)
    if len(values) != 1:
        return DeclaredPurity("multiple_values", None, terms)
    return DeclaredPurity("reported", values.pop(), terms)


def _transmission(context: InstrumentContext | None) -> TransmissionEvidence:
    if context is None:
        return TransmissionEvidence("not_stated")
    terms = tuple(
        term
        for term in _walk_declarations(context)
        if term.accession == TRANSMISSION_ACCESSION
    )
    if not terms:
        return TransmissionEvidence("not_stated")
    return TransmissionEvidence("declared_without_mz_resolved_window_profile", terms)


def isolation_interference_evidence(
    window_mz: Sequence[float] | np.ndarray,
    window_intensity: Sequence[float] | np.ndarray,
    *,
    precursor_index: int,
    precursor_mz: float,
) -> IsolationInterferenceEvidence:
    """Describe observed co-window peaks without asserting transmitted purity.

    *window_mz* and *window_intensity* are already-limited peaks inside the
    declared isolation bounds.  The precursor peak is identified by
    *precursor_index*.  Fractions are observed MS1 intensity fractions under
    an unverified equal-response/equal-transmission assumption.
    """
    mz = np.asarray(window_mz, dtype=np.float64).reshape(-1)
    intensity = np.asarray(window_intensity, dtype=np.float64).reshape(-1)
    if mz.size != intensity.size:
        return IsolationInterferenceEvidence(
            "not_evaluated_invalid_window_arrays",
            int(max(mz.size, intensity.size)),
            None,
            None,
            None,
            None,
            None,
            None,
            "not_evaluated",
            None,
            None,
            None,
        )
    if mz.size == 0:
        return IsolationInterferenceEvidence(
            "no_peaks_in_window",
            0,
            None,
            None,
            None,
            None,
            None,
            None,
            "no_peaks",
            None,
            None,
            None,
        )
    valid = np.isfinite(mz) & np.isfinite(intensity) & (mz > 0.0) & (intensity > 0.0)
    if not np.all(valid) or not (0 <= precursor_index < mz.size):
        return IsolationInterferenceEvidence(
            "not_evaluated_invalid_window_peaks_or_index",
            int(mz.size),
            None,
            None,
            None,
            None,
            None,
            None,
            "not_evaluated",
            None,
            None,
            None,
        )
    total = math.fsum(float(value) for value in intensity)
    precursor_peak_mz = float(mz[precursor_index])
    precursor_peak_intensity = float(intensity[precursor_index])
    other_mask = np.ones(mz.size, dtype=bool)
    other_mask[precursor_index] = False
    other_count = int(np.count_nonzero(other_mask))
    other_intensity = math.fsum(float(value) for value in intensity[other_mask])
    other_fraction = (
        other_intensity / total if total > 0.0 and math.isfinite(total) else None
    )
    if other_count == 0:
        return IsolationInterferenceEvidence(
            "observed_window_occupancy_no_other_peaks",
            int(mz.size),
            precursor_peak_mz,
            precursor_peak_intensity,
            total,
            0,
            0.0,
            0.0 if other_fraction is not None else None,
            "no_other_peaks",
            None,
            None,
            None,
        )
    other_mz = mz[other_mask]
    other_int = intensity[other_mask]
    distances = np.abs(other_mz - precursor_mz)
    minimum = float(np.min(distances))
    nearest = np.flatnonzero(distances == minimum)
    if nearest.size != 1:
        nearest_status = "nearest_other_peak_tie"
        nearest_mz: float | None = None
        nearest_intensity: float | None = None
    else:
        nearest_status = "nearest_other_peak_unique"
        nearest_mz = float(other_mz[int(nearest[0])])
        nearest_intensity = float(other_int[int(nearest[0])])
    return IsolationInterferenceEvidence(
        "observed_window_interference",
        int(mz.size),
        precursor_peak_mz,
        precursor_peak_intensity,
        total,
        other_count,
        other_intensity,
        other_fraction,
        nearest_status,
        nearest_mz,
        minimum,
        nearest_intensity,
    )


class AcquisitionEvidenceTracker:
    """Streaming evidence tracker with a bounded MS1 history for QC.

    The MS1 history bound is a resource limit, not a scientific validity rule;
    if a referenced MS1 was evicted or exceeded the peak-value budget, the
    evidence status says so explicitly rather than silently using a different
    scan.
    """

    def __init__(
        self,
        *,
        max_ms1_history: int = MS1_HISTORY_LIMIT,
        max_ms1_peak_values: int = MS1_PEAK_VALUE_BUDGET,
    ) -> None:
        if max_ms1_history < 1:
            raise ValueError("max_ms1_history must be >= 1")
        if max_ms1_peak_values < 2:
            raise ValueError("max_ms1_peak_values must be >= 2")
        self._max_ms1_history = max_ms1_history
        self._max_ms1_peak_values = max_ms1_peak_values
        self._history: deque[_MS1Snapshot] = deque()
        self._by_native_id: dict[str, _MS1Snapshot] = {}
        self._retained_peak_values = 0

    def _evict_oldest(self) -> None:
        snapshot = self._history.popleft()
        if snapshot.native_id is not None:
            current = self._by_native_id.get(snapshot.native_id)
            if current is snapshot:
                del self._by_native_id[snapshot.native_id]
        if snapshot.peaks_available and snapshot.mz is not None:
            self._retained_peak_values -= snapshot.mz.size + (
                snapshot.intensity.size if snapshot.intensity is not None else 0
            )

    def _remember_ms1(self, spectrum: Spectrum, ordinal: int) -> None:
        mz: np.ndarray | None = None
        intensity: np.ndarray | None = None
        peaks_available = False
        unavailable_reason: str | None = None
        representation = spectrum.representation
        if representation == "centroid":
            raw_mz = np.asarray(spectrum.mz, dtype=np.float64)
            raw_intensity = np.asarray(spectrum.intensity, dtype=np.float64)
            if (
                raw_mz.ndim != 1
                or raw_intensity.ndim != 1
                or raw_mz.size != raw_intensity.size
            ):
                unavailable_reason = "invalid_ms1_peak_arrays"
            else:
                valid = _valid_peak_mask(raw_mz, raw_intensity)
                filtered_mz = np.asarray(raw_mz[valid], dtype=np.float64).copy()
                filtered_intensity = np.asarray(
                    raw_intensity[valid], dtype=np.float64
                ).copy()
                filtered_mz.setflags(write=False)
                filtered_intensity.setflags(write=False)
                needed = filtered_mz.size + filtered_intensity.size
                if needed > self._max_ms1_peak_values:
                    unavailable_reason = "ms1_peak_budget_exceeded"
                else:
                    while self._history and (
                        len(self._history) >= self._max_ms1_history
                        or self._retained_peak_values + needed
                        > self._max_ms1_peak_values
                    ):
                        self._evict_oldest()
                    mz = filtered_mz
                    intensity = filtered_intensity
                    peaks_available = True
                    self._retained_peak_values += needed
        snapshot = _MS1Snapshot(
            ordinal=ordinal,
            index=spectrum.index,
            native_id=spectrum.native_id,
            retention_time=(
                float(spectrum.retention_time)
                if spectrum.retention_time is not None
                and math.isfinite(spectrum.retention_time)
                and spectrum.retention_time >= 0.0
                else None
            ),
            polarity=spectrum.polarity,
            representation=representation,
            mz=mz,
            intensity=intensity,
            peaks_available=peaks_available,
            unavailable_reason=unavailable_reason,
        )
        # The histories are append-only under a single QC pass; metadata-only
        # snapshots still participate in temporal/explicit association checks.
        if len(self._history) >= self._max_ms1_history:
            self._evict_oldest()
        self._history.append(snapshot)
        if snapshot.native_id is not None:
            self._by_native_id[snapshot.native_id] = snapshot

    def _snapshot_for(
        self,
        spectrum: Spectrum,
        context: InstrumentContext,
    ) -> tuple[_MS1Snapshot | None, str | None, str | None, float | None]:
        """Return (snapshot, status, association, timing_gap_min)."""
        precursor = context.precursors[0]
        if precursor.spectrum_ref is not None:
            snapshot = self._by_native_id.get(precursor.spectrum_ref)
            if snapshot is None:
                return (
                    None,
                    "explicit_spectrum_ref_unresolved_in_processed_ms1_history",
                    None,
                    None,
                )
            association = "explicit_spectrum_ref"
        else:
            if not self._history:
                return None, "no_preceding_ms1", None, None
            snapshot = self._history[-1]
            association = "nearest_preceding_ms1"

        if spectrum.polarity not in {"positive", "negative"}:
            return snapshot, "ms2_polarity_unavailable_or_unknown", association, None
        if snapshot.polarity not in {"positive", "negative"}:
            return snapshot, "ms1_polarity_unavailable_or_unknown", association, None
        if spectrum.polarity != snapshot.polarity:
            return snapshot, "ms1_ms2_polarity_conflict", association, None
        ms2_rt = spectrum.retention_time
        ms1_rt = snapshot.retention_time
        if (
            ms2_rt is None
            or not math.isfinite(ms2_rt)
            or ms2_rt < 0.0
            or ms1_rt is None
        ):
            return snapshot, "retention_time_unavailable", association, None
        if ms1_rt > ms2_rt:
            return snapshot, "ms1_retention_time_after_ms2", association, None
        return snapshot, None, association, ms2_rt - ms1_rt

    def observe(self, spectrum: Spectrum, ordinal: int) -> SpectrumEvidence:
        """Compute evidence for *spectrum*, then retain it if it is an MS1 scan."""
        noise = noise_floor_status(spectrum.representation)
        fragment = fragment_region_evidence(spectrum)
        context = (
            spectrum.acquisition
            if isinstance(spectrum.acquisition, InstrumentContext)
            else None
        )
        declared = _declared_purity(context)
        transmission = _transmission(context)
        isolation = IsolationEvidence(
            "not_applicable_not_tandem",
            transmission=transmission,
            declared_purity=declared,
        )
        level = spectrum.ms_level
        if level is None:
            isolation = IsolationEvidence(
                "not_evaluated_ms_level_unavailable",
                transmission=transmission,
                declared_purity=declared,
            )
        elif level >= 2:
            isolation = self._isolation_evidence(
                spectrum,
                context,
                transmission=transmission,
                declared_purity=declared,
            )
        if level == 1 and context is not None:
            self._remember_ms1(spectrum, ordinal)
        return SpectrumEvidence(
            spectrum_index=spectrum.index,
            scan_ordinal=ordinal,
            ms_level=level,
            representation=spectrum.representation,
            noise_floor=noise,
            fragment_region=fragment,
            isolation=isolation,
        )

    def _isolation_evidence(
        self,
        spectrum: Spectrum,
        context: InstrumentContext | None,
        *,
        transmission: TransmissionEvidence,
        declared_purity: DeclaredPurity,
    ) -> IsolationEvidence:
        def result(
            status: str,
            *,
            association: str | None = None,
            snapshot: _MS1Snapshot | None = None,
            timing_gap_min: float | None = None,
            bounds: tuple[float, float] | None = None,
            precursor_mz: float | None = None,
            **kwargs: Any,
        ) -> IsolationEvidence:
            return IsolationEvidence(
                status,
                association=association,
                associated_ms1_native_id=(
                    snapshot.native_id if snapshot is not None else None
                ),
                associated_ms1_index=(snapshot.index if snapshot is not None else None),
                associated_ms1_scan_ordinal=(
                    snapshot.ordinal if snapshot is not None else None
                ),
                timing_gap_min=timing_gap_min,
                isolation_bounds_mz=bounds,
                precursor_mz=precursor_mz,
                ms1_representation=(
                    snapshot.representation if snapshot is not None else None
                ),
                transmission=transmission,
                declared_purity=declared_purity,
                **kwargs,
            )

        if context is None:
            return result("not_evaluated_no_mzml_acquisition_context")
        if not context.precursors:
            return result("not_evaluated_missing_precursor_context")
        if len(context.precursors) != 1:
            return result("not_evaluated_multiple_precursors")
        precursor = context.precursors[0]
        bounds = precursor.derived_isolation_bounds_mz
        resolution = resolve_precursor_mz(spectrum)
        if resolution.mz is None:
            status = (
                "not_evaluated_missing_precursor_mz"
                if resolution.status == "missing_precursor"
                else "not_evaluated_ambiguous_or_invalid_precursor_mz"
            )
            return result(
                status,
                bounds=bounds,
                precursor_mz=resolution.mz,
            )
        if bounds is None:
            return result(
                "isolation_bounds_unavailable",
                precursor_mz=resolution.mz,
            )
        lower, upper = bounds
        if not (lower <= resolution.mz <= upper):
            return result(
                "precursor_outside_declared_isolation_bounds",
                bounds=bounds,
                precursor_mz=resolution.mz,
            )
        snapshot, association_status, association, timing_gap = self._snapshot_for(
            spectrum, context
        )
        if association_status is not None:
            return result(
                association_status,
                association=association,
                snapshot=snapshot,
                timing_gap_min=timing_gap,
                bounds=bounds,
                precursor_mz=resolution.mz,
            )
        assert snapshot is not None
        if snapshot.representation == "profile":
            return result(
                "ms1_representation_profile_unsupported",
                association=association,
                snapshot=snapshot,
                timing_gap_min=timing_gap,
                bounds=bounds,
                precursor_mz=resolution.mz,
            )
        if snapshot.representation != "centroid":
            return result(
                "ms1_representation_unknown",
                association=association,
                snapshot=snapshot,
                timing_gap_min=timing_gap,
                bounds=bounds,
                precursor_mz=resolution.mz,
            )
        if not snapshot.peaks_available or snapshot.mz is None:
            return result(
                snapshot.unavailable_reason or "ms1_peaks_unavailable",
                association=association,
                snapshot=snapshot,
                timing_gap_min=timing_gap,
                bounds=bounds,
                precursor_mz=resolution.mz,
            )
        assert snapshot.intensity is not None
        in_window = (snapshot.mz >= lower) & (snapshot.mz <= upper)
        window_mz = snapshot.mz[in_window]
        window_intensity = snapshot.intensity[in_window]
        if window_mz.size == 0:
            return result(
                "no_ms1_peaks_in_isolation_window",
                association=association,
                snapshot=snapshot,
                timing_gap_min=timing_gap,
                bounds=bounds,
                precursor_mz=resolution.mz,
                window_peak_count=0,
            )
        distances = np.abs(window_mz - resolution.mz)
        minimum = float(np.min(distances))
        nearest = np.flatnonzero(distances == minimum)
        if nearest.size != 1:
            return result(
                "ambiguous_ms1_precursor_peak_tie",
                association=association,
                snapshot=snapshot,
                timing_gap_min=timing_gap,
                bounds=bounds,
                precursor_mz=resolution.mz,
                window_peak_count=int(window_mz.size),
            )
        nearest_index = int(nearest[0])
        peak_mz = float(window_mz[nearest_index])
        peak_intensity = float(window_intensity[nearest_index])
        total = math.fsum(float(value) for value in window_intensity)
        fraction = (
            peak_intensity / total if total > 0.0 and math.isfinite(total) else None
        )
        interference = isolation_interference_evidence(
            window_mz,
            window_intensity,
            precursor_index=nearest_index,
            precursor_mz=resolution.mz,
        )
        return result(
            "observed_ms1_window_composition",
            association=association,
            snapshot=snapshot,
            timing_gap_min=timing_gap,
            bounds=bounds,
            precursor_mz=resolution.mz,
            precursor_peak_mz=peak_mz,
            precursor_peak_residual_da=peak_mz - resolution.mz,
            precursor_peak_intensity=peak_intensity,
            window_peak_count=int(window_mz.size),
            window_total_intensity=total,
            precursor_intensity_fraction=fraction,
            other_window_peak_count=interference.other_window_peak_count,
            other_window_intensity=interference.other_window_intensity,
            other_window_intensity_fraction=(
                interference.other_window_intensity_fraction
            ),
            nearest_other_peak_status=interference.nearest_other_peak_status,
            nearest_other_peak_mz=interference.nearest_other_peak_mz,
            nearest_other_peak_distance_da=(
                interference.nearest_other_peak_distance_da
            ),
            nearest_other_peak_intensity=(interference.nearest_other_peak_intensity),
        )
