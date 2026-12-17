"""Independent numerical tests for calibration, alignment and comparability."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import pytest

from msmcp.comparability import (
    AcquisitionComparabilityProfile,
    MassAnchorPair,
    ReferenceMassAnchorSpec,
    RTAnchorPair,
    apply_mass_calibration,
    apply_rt_alignment,
    assess_comparability,
    compare_acquisition_profiles,
    compare_mass_evidence,
    compare_rt_evidence,
    fit_mass_calibration,
    fit_rt_alignment,
    mass_residual_components,
    match_mass_anchors,
    summarize_residuals,
    validate_mass_calibration,
    validate_rt_alignment,
)


def test_mass_residual_components_match_independent_arithmetic() -> None:
    result = mass_residual_components(100.0, 100.01)
    assert result["signed_da"] == pytest.approx(0.01)
    assert result["signed_ppm"] == pytest.approx(100.0)
    assert result["absolute_da"] == pytest.approx(0.01)
    assert result["absolute_ppm"] == pytest.approx(100.0)
    with pytest.raises(ValueError):
        mass_residual_components(0.0, 1.0)


def test_summarize_residuals_matches_independent_values() -> None:
    summary = summarize_residuals([1.0, 2.0, 3.0, 4.0], unit="ppm")
    assert summary.n == 4
    assert summary.signed_min == pytest.approx(1.0)
    assert summary.signed_q25 == pytest.approx(1.75)
    assert summary.signed_median == pytest.approx(2.5)
    assert summary.signed_q75 == pytest.approx(3.25)
    assert summary.signed_max == pytest.approx(4.0)
    assert summary.mean == pytest.approx(2.5)
    assert summary.sample_standard_deviation == pytest.approx(math.sqrt(5.0 / 3.0))
    assert summary.mad == pytest.approx(1.0)
    assert summary.rmse == pytest.approx(math.sqrt(7.5))
    assert summary.median_absolute == pytest.approx(2.5)
    assert summary.max_absolute == pytest.approx(4.0)


def test_match_mass_anchors_reports_unique_unmatched_and_ambiguous() -> None:
    references = [
        ReferenceMassAnchorSpec(100.0, "a"),
        ReferenceMassAnchorSpec(200.0, "b"),
        ReferenceMassAnchorSpec(300.0, "c"),
    ]
    exact_edges = match_mass_anchors(
        [100.01, 200.02, 300.03],
        references,
        tolerance=100.0,
        tolerance_unit="ppm",
    )
    assert exact_edges.status == "all_references_matched"
    assert [m.label for m in exact_edges.matches] == ["a", "b", "c"]
    assert [m.observed_index for m in exact_edges.matches] == [0, 1, 2]

    partial = match_mass_anchors(
        [100.0, 999.0], references, tolerance=0.05, tolerance_unit="Da"
    )
    assert partial.status == "partial_match"
    assert len(partial.matches) == 1
    assert partial.unmatched_reference_indices == (1, 2)

    tie = match_mass_anchors(
        [99.95, 100.05],
        [ReferenceMassAnchorSpec(100.0)],
        tolerance=0.06,
        tolerance_unit="Da",
    )
    assert tie.status == "ambiguous_correspondence"
    assert tie.ambiguous_reference_indices == (0,)
    assert tie.matches == ()

    conflict = match_mass_anchors(
        [100.0],
        [
            ReferenceMassAnchorSpec(100.0, "first"),
            ReferenceMassAnchorSpec(100.001, "second"),
        ],
        tolerance=0.01,
        tolerance_unit="Da",
    )
    assert conflict.status == "ambiguous_correspondence"
    assert conflict.ambiguous_reference_indices == (0, 1)
    assert conflict.matches == ()


def test_mass_offset_calibration_recovers_known_drift_and_is_validated_held_out() -> (
    None
):
    reference_values = [100.0, 200.0, 300.0, 400.0, 500.0, 600.0]
    drift_ppm = 25.0
    training = [
        MassAnchorPair(ref, ref * (1.0 + drift_ppm / 1e6), label=f"a{i}")
        for i, ref in enumerate(reference_values)
    ]
    fit = fit_mass_calibration(
        training, model="offset_ppm", method="ols", min_anchors=5
    )
    assert fit.status == "evaluated"
    assert fit.calibration is not None
    assert fit.calibration.offset_ppm == pytest.approx(drift_ppm)
    assert fit.before is not None and fit.after is not None
    assert fit.before.median_absolute == pytest.approx(drift_ppm)
    assert fit.after.median_absolute == pytest.approx(0.0, abs=1e-9)
    assert dict((k, (lo, hi)) for k, lo, hi in fit.parameter_sensitivity)[
        "offset_ppm"
    ] == pytest.approx((drift_ppm, drift_ppm))

    applied = apply_mass_calibration(fit.calibration, 250.0 * (1.0 + drift_ppm / 1e6))
    assert applied.status == "evaluated"
    assert applied.calibrated == pytest.approx(250.0)

    validation = [
        MassAnchorPair(ref, ref * (1.0 + drift_ppm / 1e6), label=f"v{i}")
        for i, ref in enumerate([700.0, 800.0, 900.0])
    ]
    held_out = validate_mass_calibration(fit, validation)
    assert held_out.status == "evaluated"
    assert held_out.generalization_status == "improved_on_held_out"
    assert held_out.overfit_suspected is False
    assert held_out.after is not None
    assert held_out.after.median_absolute < 1e-6


def test_mass_affine_calibration_matches_independent_equation() -> None:
    reference_values = [100.0, 200.0, 300.0, 400.0, 500.0, 600.0, 700.0]
    center = sum(reference_values) / len(reference_values)
    intercept = 0.002
    slope = 1e-6
    training = [
        MassAnchorPair(ref, ref + intercept + slope * (ref - center))
        for ref in reference_values
    ]
    fit = fit_mass_calibration(training, model="affine_da", method="ols")
    assert fit.status == "evaluated"
    assert fit.calibration is not None
    assert fit.calibration.intercept_da == pytest.approx(intercept)
    assert fit.calibration.slope == pytest.approx(slope)
    assert fit.calibration.center_mz == pytest.approx(center)
    assert fit.after is not None
    assert fit.after.max_absolute < 1e-7

    observed = 1000.0 + intercept + slope * (1000.0 - center)
    applied = apply_mass_calibration(fit.calibration, observed)
    assert applied.calibrated == pytest.approx(1000.0)
    assert applied.delta == pytest.approx(1000.0 - observed)


def test_mass_robust_huber_resists_one_outlier() -> None:
    reference_values = [100.0, 200.0, 300.0, 400.0, 500.0, 600.0]
    truth = 20.0
    training = [
        MassAnchorPair(ref, ref * (1.0 + truth / 1e6)) for ref in reference_values
    ]
    outlier = MassAnchorPair(700.0, 700.0 * (1.0 + 520.0 / 1e6))
    training.append(outlier)
    ols = fit_mass_calibration(training, model="offset_ppm", method="ols")
    huber = fit_mass_calibration(training, model="offset_ppm", method="huber")
    assert ols.calibration is not None and huber.calibration is not None
    assert ols.calibration.offset_ppm is not None
    assert huber.calibration.offset_ppm is not None
    assert abs(huber.calibration.offset_ppm - truth) < abs(
        ols.calibration.offset_ppm - truth
    )
    validation = [
        MassAnchorPair(ref, ref * (1.0 + truth / 1e6)) for ref in [800.0, 900.0, 1000.0]
    ]
    ols_val = validate_mass_calibration(ols, validation)
    huber_val = validate_mass_calibration(huber, validation)
    assert ols_val.after is not None and huber_val.after is not None
    assert huber_val.after.median_absolute < ols_val.after.median_absolute


def test_huber_affine_handles_exact_line_majority_with_one_outlier() -> None:
    reference_values = [150.0, 250.0, 350.0, 450.0, 550.0, 650.0, 750.0]
    center = sum(reference_values) / len(reference_values)
    intercept = 0.003
    slope = 2e-6
    training = [
        MassAnchorPair(
            ref,
            ref + intercept + slope * (ref - center),
            label=f"a{i}",
        )
        for i, ref in enumerate(reference_values)
    ]
    training[3] = MassAnchorPair(
        450.0,
        450.0 + intercept + slope * (450.0 - center) + 0.08,
        label="outlier",
    )
    ols = fit_mass_calibration(training, model="affine_da", method="ols")
    huber = fit_mass_calibration(training, model="affine_da", method="huber")
    validation = [
        MassAnchorPair(
            ref,
            ref + intercept + slope * (ref - center),
            label=f"v{i}",
        )
        for i, ref in enumerate([850.0, 950.0, 1050.0])
    ]
    ols_val = validate_mass_calibration(ols, validation)
    huber_val = validate_mass_calibration(huber, validation)
    assert ols_val.after is not None and huber_val.after is not None
    assert huber_val.after.median_absolute < ols_val.after.median_absolute
    assert huber.iterations is not None and huber.iterations > 0


def test_mass_fit_refuses_insufficient_ambiguous_and_ill_conditioned_inputs() -> None:
    insufficient = fit_mass_calibration(
        [
            MassAnchorPair(100.0, 100.001),
            MassAnchorPair(200.0, 200.002),
        ]
    )
    assert insufficient.status == "insufficient_anchors"
    assert insufficient.calibration is None

    grouped = fit_mass_calibration(
        [
            MassAnchorPair(100.0, 100.001, group="same"),
            MassAnchorPair(200.0, 200.002, group="same"),
            MassAnchorPair(300.0, 300.003, group="same"),
            MassAnchorPair(400.0, 400.004, group="same"),
        ],
        min_anchors=3,
    )
    assert grouped.status == "insufficient_independent_anchors"
    assert grouped.calibration is None

    duplicate = fit_mass_calibration(
        [
            MassAnchorPair(100.0, 100.001, label="x"),
            MassAnchorPair(100.0, 100.002, label="y"),
            MassAnchorPair(200.0, 200.001),
            MassAnchorPair(300.0, 300.001),
        ]
    )
    assert duplicate.status == "ambiguous_correspondence"

    tiny_span = [MassAnchorPair(500.0 + 1e-9 * i, 500.0 + 1e-9 * i) for i in range(5)]
    ill = fit_mass_calibration(tiny_span, model="affine_da")
    assert ill.status == "ill_conditioned_design"
    assert ill.calibration is None


def test_mass_overfit_diagnostic_flags_training_only_improvement() -> None:
    training = [
        MassAnchorPair(ref, ref * (1.0 + 50.0 / 1e6))
        for ref in [100.0, 200.0, 300.0, 400.0, 500.0]
    ]
    fit = fit_mass_calibration(training, model="offset_ppm", method="ols")
    assert fit.status == "evaluated"
    # Held-out data has the opposite systematic offset; applying the training
    # offset worsens it instead of improving it.
    validation = [
        MassAnchorPair(ref, ref * (1.0 - 20.0 / 1e6)) for ref in [600.0, 700.0, 800.0]
    ]
    result = validate_mass_calibration(fit, validation)
    assert result.status == "evaluated"
    assert result.generalization_status == "not_improved_on_held_out"
    assert result.overfit_suspected is True
    assert result.after is not None and result.before is not None
    assert result.after.median_absolute > result.before.median_absolute


def test_rt_constant_shift_and_affine_match_independent_equations() -> None:
    reference = [5.0, 10.0, 15.0, 20.0, 25.0, 30.0]
    shift = 0.3
    training = [
        RTAnchorPair(ref, ref - shift, label=f"r{i}") for i, ref in enumerate(reference)
    ]
    constant = fit_rt_alignment(
        training, model="constant_shift", method="ols", min_anchors=5
    )
    assert constant.status == "evaluated"
    assert constant.alignment is not None
    assert constant.alignment.alpha_min == pytest.approx(shift)
    assert constant.alignment.beta == pytest.approx(1.0)
    assert constant.before is not None and constant.after is not None
    assert constant.before.signed_median == pytest.approx(-shift)
    assert constant.after.max_absolute == pytest.approx(0.0, abs=1e-12)
    held = validate_rt_alignment(
        constant,
        [
            RTAnchorPair(7.0, 7.0 - shift),
            RTAnchorPair(17.0, 17.0 - shift),
            RTAnchorPair(27.0, 27.0 - shift),
        ],
    )
    assert held.status == "evaluated"
    assert held.generalization_status == "improved_on_held_out"
    assert held.after is not None and held.after.max_absolute < 1e-12

    slope = 1.02
    intercept = 0.5
    affine_training = [
        RTAnchorPair(ref, (ref - intercept) / slope) for ref in reference
    ]
    affine = fit_rt_alignment(
        affine_training, model="affine", method="ols", min_anchors=5
    )
    assert affine.status == "evaluated"
    assert affine.alignment is not None
    assert affine.alignment.alpha_min == pytest.approx(intercept)
    assert affine.alignment.beta == pytest.approx(slope)
    assert affine.after is not None
    assert affine.after.max_absolute < 1e-10
    mapped = apply_rt_alignment(affine.alignment, (12.0 - intercept) / slope)
    assert mapped.status == "evaluated"
    assert mapped.calibrated == pytest.approx(12.0)


def test_rt_piecewise_linear_interpolation_and_monotonicity() -> None:
    observed_knots = [0.0, 10.0, 20.0, 30.0, 40.0, 50.0, 60.0]
    reference_knots = [0.0, 10.0, 22.0, 31.0, 39.0, 49.0, 60.0]
    training = [
        RTAnchorPair(ref, obs, label=f"k{i}")
        for i, (ref, obs) in enumerate(
            zip(reference_knots, observed_knots, strict=True)
        )
    ]
    fit = fit_rt_alignment(training, model="piecewise_linear", method="ols")
    assert fit.status == "evaluated"
    assert fit.alignment is not None
    assert fit.alignment.observed_knots_min == tuple(observed_knots)
    assert fit.alignment.reference_knots_min == tuple(reference_knots)
    assert apply_rt_alignment(fit.alignment, 5.0).calibrated == pytest.approx(5.0)
    assert apply_rt_alignment(fit.alignment, 15.0).calibrated == pytest.approx(16.0)
    assert apply_rt_alignment(fit.alignment, 25.0).calibrated == pytest.approx(26.5)
    assert apply_rt_alignment(fit.alignment, 35.0).calibrated == pytest.approx(35.0)

    # Outside the observed anchor coverage, alignment is refused.
    outside = apply_rt_alignment(fit.alignment, 70.0)
    assert outside.status == "extrapolation_unsupported"
    assert outside.calibrated is None
    held = validate_rt_alignment(
        fit,
        [
            RTAnchorPair(5.0, 5.0, label="v1"),
            RTAnchorPair(16.0, 15.0, label="v2"),
            RTAnchorPair(26.5, 25.0, label="v3"),
        ],
    )
    assert held.status == "evaluated"
    assert held.after is not None and held.after.max_absolute < 1e-12
    extrapolated = validate_rt_alignment(
        fit,
        [
            RTAnchorPair(5.0, 5.0),
            RTAnchorPair(16.0, 15.0),
            RTAnchorPair(70.0, 70.0),
        ],
    )
    assert extrapolated.status == "extrapolation_unsupported"
    assert extrapolated.n_outside_coverage == 1
    assert extrapolated.after is None

    non_monotonic = fit_rt_alignment(
        [
            RTAnchorPair(0.0, 0.0),
            RTAnchorPair(12.0, 10.0),
            RTAnchorPair(11.0, 20.0),
            RTAnchorPair(31.0, 30.0),
            RTAnchorPair(39.0, 40.0),
            RTAnchorPair(49.0, 50.0),
        ],
        model="piecewise_linear",
    )
    assert non_monotonic.status == "not_strictly_monotonic"
    assert non_monotonic.alignment is None


def test_rt_fit_refuses_insufficient_ambiguous_and_bad_fit() -> None:
    sparse = fit_rt_alignment(
        [RTAnchorPair(1.0, 1.1), RTAnchorPair(2.0, 2.1)],
        model="constant_shift",
    )
    assert sparse.status == "insufficient_anchors"
    duplicate = fit_rt_alignment(
        [
            RTAnchorPair(1.0, 1.1, label="a"),
            RTAnchorPair(1.0, 1.2, label="b"),
            RTAnchorPair(2.0, 2.1),
            RTAnchorPair(3.0, 3.1),
            RTAnchorPair(4.0, 4.1),
        ],
        model="affine",
    )
    assert duplicate.status == "ambiguous_correspondence"

    # Reference decreasing with observed time gives a non-positive slope.
    non_monotonic = fit_rt_alignment(
        [
            RTAnchorPair(10.0, 1.0),
            RTAnchorPair(9.0, 2.0),
            RTAnchorPair(8.0, 3.0),
            RTAnchorPair(7.0, 4.0),
            RTAnchorPair(6.0, 5.0),
        ],
        model="affine",
    )
    assert non_monotonic.status == "non_monotonic_fit"
    assert non_monotonic.alignment is None


def test_comparability_separates_dimensions_and_uses_explicit_intervals() -> None:
    mass_ok = compare_mass_evidence([-1.0, 0.0, 1.0], tolerance_ppm=2.0)
    assert mass_ok.status == "comparable_within_declared_tolerance"
    assert mass_ok.interval is not None
    assert (mass_ok.interval.low, mass_ok.interval.high) == pytest.approx((-1.0, 1.0))
    assert mass_ok.interval.kind == "observed_residual_range"

    mass_bad = compare_mass_evidence([-1.0, 0.0, 3.0], tolerance_ppm=2.0)
    assert mass_bad.status == "non_comparable_outside_declared_tolerance"
    assert mass_bad.interval is not None
    assert mass_bad.interval.high == pytest.approx(3.0)

    insufficient = compare_mass_evidence([1.0, 2.0], tolerance_ppm=5.0)
    assert insufficient.status == "insufficient_evidence"
    assert insufficient.interval is None
    invalid = compare_mass_evidence([1.0, float("nan"), 2.0], tolerance_ppm=5.0)
    assert invalid.status == "insufficient_evidence_invalid_values"

    rt_ok = compare_rt_evidence([-0.1, 0.0, 0.1], tolerance_min=0.2)
    assert rt_ok.status == "comparable_within_declared_tolerance"
    assert rt_ok.interval is not None
    assert (rt_ok.interval.low, rt_ok.interval.high) == pytest.approx((-0.1, 0.1))
    rt_missing = compare_rt_evidence(None, tolerance_min=0.2)
    assert rt_missing.status == "insufficient_evidence_not_provided"

    context_a = AcquisitionComparabilityProfile(
        polarity="positive",
        ms_level=2,
        activation_methods=("beam-type CID",),
        collision_energy_ev=25.0,
        precursor_mz=500.0,
        isolation_bounds_mz=(499.0, 501.0),
        analyser_terms=("orbitrap",),
    )
    context_b = AcquisitionComparabilityProfile(
        polarity="positive",
        ms_level=2,
        activation_methods=("beam-type CID",),
        collision_energy_ev=25.0,
        precursor_mz=500.0,
        isolation_bounds_mz=(499.0, 501.0),
        analyser_terms=("orbitrap",),
    )
    context_match = compare_acquisition_profiles(context_a, context_b)
    assert context_match.status == "comparable_declared_fields_match"
    context_conflict = compare_acquisition_profiles(
        context_a,
        AcquisitionComparabilityProfile(
            polarity="negative",
            ms_level=2,
            activation_methods=("beam-type CID",),
            collision_energy_ev=25.0,
            precursor_mz=500.0,
            isolation_bounds_mz=(499.0, 501.0),
            analyser_terms=("orbitrap",),
        ),
    )
    assert context_conflict.status == "non_comparable_conflict"
    context_missing = compare_acquisition_profiles(
        context_a, AcquisitionComparabilityProfile(polarity="positive")
    )
    assert context_missing.status == "insufficient_evidence"

    overall_ok = assess_comparability(
        mass=mass_ok, retention_time=rt_ok, acquisition_context=context_match
    )
    assert overall_ok.status == "comparable_within_declared_criteria"
    overall_insufficient = assess_comparability(
        mass=mass_ok, retention_time=rt_ok, acquisition_context=context_missing
    )
    assert overall_insufficient.status == "insufficient_evidence"
    overall_non = assess_comparability(
        mass=mass_bad, retention_time=rt_ok, acquisition_context=context_match
    )
    assert overall_non.status == "non_comparable"
    # Dimensions remain separately available in the report.
    assert overall_non.mass.status == "non_comparable_outside_declared_tolerance"
    assert overall_non.retention_time.status == "comparable_within_declared_tolerance"
    assert overall_non.acquisition_context.status == "comparable_declared_fields_match"
    missing = assess_comparability(
        mass=None, retention_time=None, acquisition_context=None
    )
    assert missing.status == "insufficient_evidence"


def test_validation_receipt_records_passing_checks_and_fixture_digests() -> None:
    root = Path(__file__).parent.parent
    receipt = json.loads(
        (root / "validation" / "issue18-comparability-validation.json").read_text(
            encoding="utf-8"
        )
    )
    assert receipt["schema"] == "msmcp.issue18_comparability_validation.v1"
    assert receipt["checks_passed"] is True
    assert receipt["checks"]
    assert all(item["passed"] for item in receipt["checks"])
    fixtures = receipt["real_experimental_fixtures"]
    assert {"let7.mzML", "yeast.mzML", "sparse-conversion.mzML"} <= set(fixtures)
    for entry in fixtures.values():
        path = root / entry["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == entry["sha256"]
        assert entry["license"].startswith("BSD-3-Clause")
