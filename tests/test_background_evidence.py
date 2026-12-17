"""Independent numerical tests for deterministic background/QC primitives."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from msmcp.acquisition_evidence import isolation_interference_evidence
from msmcp.background_evidence import (
    IQR_TO_SIGMA_FACTOR,
    MAD_TO_SIGMA_FACTOR,
    characterize_background,
    classify_intensity_against_background,
    diagnostic_spectrum_evidence,
)


def test_declared_background_estimators_match_independent_arithmetic() -> None:
    values = [9.0, 10.0, 10.0, 11.0]
    median = 10.0
    mad = 0.5
    iqr = 0.5

    unscaled = characterize_background(
        values,
        origin="declared_background",
        estimator="mad_unscaled",
        k=3.0,
        min_samples=4,
    )
    assert unscaled.status == "evaluated"
    assert unscaled.median == pytest.approx(median)
    assert unscaled.mad == pytest.approx(mad)
    assert unscaled.iqr == pytest.approx(iqr)
    assert unscaled.scale == pytest.approx(mad)
    assert unscaled.threshold == pytest.approx(median + 3.0 * mad)

    scaled = characterize_background(
        values,
        origin="declared_background",
        estimator="mad_scaled",
        k=3.0,
        min_samples=4,
    )
    assert scaled.status == "evaluated"
    assert scaled.scale == pytest.approx(MAD_TO_SIGMA_FACTOR * mad)
    assert scaled.threshold == pytest.approx(median + 3.0 * MAD_TO_SIGMA_FACTOR * mad)

    iqr_model = characterize_background(
        values,
        origin="declared_background",
        estimator="iqr_scaled",
        k=3.0,
        min_samples=4,
    )
    expected_scale = iqr / IQR_TO_SIGMA_FACTOR
    assert iqr_model.status == "evaluated"
    assert iqr_model.scale == pytest.approx(expected_scale)
    assert iqr_model.threshold == pytest.approx(median + 3.0 * expected_scale)


@pytest.mark.parametrize(
    ("origin", "expected_status"),
    [
        ("centroid_peaks", "not_applicable_centroid_peak_list"),
        ("profile_samples", "not_applicable_profile_samples"),
    ],
)
def test_unconfirmed_origin_never_emits_a_background_threshold(
    origin: str, expected_status: str
) -> None:
    model = characterize_background(
        [9.0, 10.0, 10.0, 11.0],
        origin=origin,  # type: ignore[arg-type]
        estimator="mad_scaled",
        k=3.0,
        min_samples=4,
    )
    assert model.status == expected_status
    assert model.threshold is None
    assert model.scale is None
    # Descriptive statistics remain available without becoming a threshold.
    assert model.median == pytest.approx(10.0)
    assert model.mad == pytest.approx(0.5)


def test_zero_scale_and_insufficient_evidence_emit_no_threshold() -> None:
    zero_mad = characterize_background(
        [1.0, 2.0, 2.0, 2.0, 2.0, 2.0, 2.0, 2.0],
        origin="declared_background",
        min_samples=8,
    )
    assert zero_mad.status == "zero_scale"
    assert zero_mad.mad == 0.0
    assert zero_mad.threshold is None

    sparse = characterize_background(
        [1.0, 2.0, 3.0],
        origin="declared_background",
        min_samples=8,
    )
    assert sparse.status == "insufficient_samples"
    assert sparse.n_finite == 3
    assert sparse.threshold is None

    none_finite = characterize_background(
        [float("nan"), float("inf")],
        origin="declared_background",
        min_samples=2,
    )
    assert none_finite.status == "insufficient_no_finite_samples"
    assert none_finite.threshold is None


def test_censoring_saturation_and_negative_domains_are_explicit() -> None:
    zero_inflated = characterize_background(
        [0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 2.0, 3.0],
        origin="declared_background",
        min_samples=8,
    )
    assert zero_inflated.status == "zero_inflated_or_censored"
    assert zero_inflated.n_zero == 5
    assert zero_inflated.threshold is None

    censored = characterize_background(
        [0.1, 0.2, 0.3, 0.4, 0.5, 1.0, 2.0, 3.0],
        origin="declared_background",
        min_samples=8,
        censoring_floor=0.5,
        censoring_fraction_limit=0.5,
    )
    assert censored.status == "censored_at_floor"
    assert censored.threshold is None

    saturated = characterize_background(
        [1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 100.0],
        origin="declared_background",
        min_samples=8,
        saturation_value=100.0,
        saturation_fraction_limit=0.05,
    )
    assert saturated.status == "saturated"
    assert saturated.threshold is None

    negative = characterize_background(
        [-1.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0],
        origin="declared_background",
        min_samples=8,
    )
    assert negative.status == "negative_values_present"
    assert negative.n_negative == 1
    assert negative.threshold is None


def test_intensity_classification_requires_an_evaluated_model() -> None:
    model = characterize_background(
        [9.0, 10.0, 10.0, 11.0],
        origin="declared_background",
        estimator="mad_unscaled",
        k=3.0,
        min_samples=4,
    )
    assert model.threshold == pytest.approx(11.5)
    assert (
        classify_intensity_against_background(11.5, model).status
        == "at_or_below_declared_background_threshold"
    )
    assert (
        classify_intensity_against_background(11.5001, model).status
        == "above_declared_background_threshold"
    )
    assert (
        classify_intensity_against_background(0.0, model).status
        == "not_evaluated_nonpositive_or_nonfinite_intensity"
    )
    unavailable = characterize_background(
        [9.0, 10.0, 10.0, 11.0],
        origin="centroid_peaks",
        min_samples=4,
    )
    classified = classify_intensity_against_background(100.0, unavailable)
    assert classified.status == "not_evaluated_background_model_unavailable"
    assert classified.threshold is None


def test_diagnostic_observation_reports_error_intensity_and_context() -> None:
    evidence = diagnostic_spectrum_evidence(
        [100.01, 200.0],
        [50.0, 50.0],
        catalogue=[("Diagnostic", 100.0, 3)],
        tolerance_da=0.02,
        ms_level=2,
        representation="centroid",
        acquisition_context="beam-type CID, collision energy 22 eV",
    )
    assert evidence.status == "evaluated"
    assert evidence.representation_status == "centroid"
    assert evidence.acquisition_context == "beam-type CID, collision energy 22 eV"
    assert evidence.total_positive_peak_count == 2
    assert evidence.total_positive_intensity == pytest.approx(100.0)
    assert len(evidence.observations) == 1
    obs = evidence.observations[0]
    assert obs.match_status == "matched_nearest_peak"
    assert obs.matched_mz == pytest.approx(100.01)
    assert obs.signed_mass_error_da == pytest.approx(0.01)
    assert obs.abs_mass_error_ppm == pytest.approx(0.01 / 100.0 * 1e6)
    assert obs.intensity == pytest.approx(50.0)
    assert obs.intensity_fraction == pytest.approx(0.5)
    assert obs.background_support_status == (
        "not_evaluated_no_declared_background_model"
    )


def test_diagnostic_background_support_is_explicit_and_not_identity() -> None:
    model = characterize_background(
        [9.0, 10.0, 10.0, 11.0],
        origin="declared_background",
        estimator="mad_unscaled",
        k=3.0,
        min_samples=4,
    )
    high = diagnostic_spectrum_evidence(
        [100.005],
        [50.0],
        catalogue=[("Diagnostic", 100.0, 0)],
        tolerance_da=0.02,
        ms_level=2,
        representation="centroid",
        background_model=model,
    ).observations[0]
    assert high.background_support_status == "above_declared_background_threshold"
    assert high.background_threshold == pytest.approx(11.5)
    low = diagnostic_spectrum_evidence(
        [100.005],
        [5.0],
        catalogue=[("Diagnostic", 100.0, 0)],
        tolerance_da=0.02,
        ms_level=2,
        representation="centroid",
        background_model=model,
    ).observations[0]
    assert low.background_support_status == "at_or_below_declared_background_threshold"


def test_diagnostic_tie_and_applicability_statuses() -> None:
    tie = diagnostic_spectrum_evidence(
        [99.99, 100.01],
        [10.0, 20.0],
        catalogue=[("Diagnostic", 100.0, 0)],
        tolerance_da=0.02,
        ms_level=2,
        representation="centroid",
    )
    obs = tie.observations[0]
    assert obs.match_status == "ambiguous_nearest_peak_tie"
    assert obs.matched_mz is None
    assert obs.intensity is None
    assert obs.background_support_status == "not_evaluated_ambiguous_nearest_peak_tie"

    ms1 = diagnostic_spectrum_evidence(
        [100.0],
        [10.0],
        catalogue=[("Diagnostic", 100.0, 0)],
        tolerance_da=0.02,
        ms_level=1,
        representation="centroid",
    )
    assert ms1.status == "not_applicable_not_tandem"
    assert ms1.observations == ()

    profile = diagnostic_spectrum_evidence(
        [100.0],
        [10.0],
        catalogue=[("Diagnostic", 100.0, 0)],
        tolerance_da=0.02,
        ms_level=2,
        representation="profile",
    )
    assert profile.representation_status == "profile_unvalidated"
    assert len(profile.observations) == 1

    invalid_level = diagnostic_spectrum_evidence(
        [100.0],
        [10.0],
        catalogue=[("Diagnostic", 100.0, 0)],
        tolerance_da=0.02,
        ms_level=0,
        representation="centroid",
    )
    assert invalid_level.status == "not_applicable_invalid_ms_level"


def test_isolation_interference_arithmetic_is_observed_not_purity() -> None:
    evidence = isolation_interference_evidence(
        [499.0, 500.0, 501.0],
        [20.0, 60.0, 20.0],
        precursor_index=1,
        precursor_mz=500.0,
    )
    assert evidence.status == "observed_window_interference"
    assert evidence.window_peak_count == 3
    assert evidence.window_total_intensity == pytest.approx(100.0)
    assert evidence.other_window_peak_count == 2
    assert evidence.other_window_intensity == pytest.approx(40.0)
    assert evidence.other_window_intensity_fraction == pytest.approx(0.4)
    assert evidence.precursor_peak_mz == pytest.approx(500.0)
    assert evidence.precursor_peak_intensity == pytest.approx(60.0)
    # Nearest other peaks are equidistant at 1.0 Da.
    assert evidence.nearest_other_peak_status == "nearest_other_peak_tie"
    assert evidence.nearest_other_peak_distance_da == pytest.approx(1.0)
    assert evidence.nearest_other_peak_mz is None

    unique = isolation_interference_evidence(
        [500.0, 501.0, 503.0],
        [60.0, 30.0, 10.0],
        precursor_index=0,
        precursor_mz=500.0,
    )
    assert unique.other_window_peak_count == 2
    assert unique.other_window_intensity_fraction == pytest.approx(40.0 / 100.0)
    assert unique.nearest_other_peak_status == "nearest_other_peak_unique"
    assert unique.nearest_other_peak_mz == pytest.approx(501.0)
    assert unique.nearest_other_peak_intensity == pytest.approx(30.0)

    alone = isolation_interference_evidence(
        [500.0],
        [60.0],
        precursor_index=0,
        precursor_mz=500.0,
    )
    assert alone.status == "observed_window_occupancy_no_other_peaks"
    assert alone.other_window_peak_count == 0
    assert alone.other_window_intensity_fraction == 0.0
    assert alone.nearest_other_peak_status == "no_other_peaks"

    empty = isolation_interference_evidence(
        [], [], precursor_index=0, precursor_mz=500.0
    )
    assert empty.status == "no_peaks_in_window"


def test_validation_receipt_records_fixture_digests_and_statuses() -> None:
    receipt_path = (
        Path(__file__).parent.parent / "validation" / "background-estimators-17.json"
    )
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["schema"] == "msmcp.background_estimators_17.v1"
    assert (
        receipt["synthetic"]["estimator_comparison"]["gaussian"]["estimators"][
            "mad_scaled"
        ]["independent_validation_tail_fraction"]
        < 0.002
    )
    assert (
        receipt["synthetic"]["status_scenarios"]["sparse_four_samples"]["status"]
        == "insufficient_samples"
    )
    assert (
        receipt["synthetic"]["status_scenarios"]["zero_mad_constant_mode"]["status"]
        == "zero_scale"
    )
    real = receipt["real_experimental_fixtures"]
    assert real["diagnostic_misuse_status_counts"]["evaluated"] == 4
    for name, entry in real["files"].items():
        path = Path(__file__).parent.parent / entry["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == entry["sha256"]
        assert entry["license"].startswith("BSD-3-Clause")
        for spectrum in entry["spectra"]:
            assert (
                spectrum["required_applicability"]["status"]
                == "not_applicable_centroid_peak_list"
            )
            assert spectrum[
                "diagnostic_misuse_only_if_centroid_peaks_declared_background"
            ]["status"] != "evaluated" or name in {"let7.mzML", "yeast.mzML"}
