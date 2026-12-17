"""Deterministic validation for issue #18 calibration/alignment/comparability.

Synthetic scenarios inject known mass/time drift so before/after residuals and
held-out validation can be checked against independent expectations.  Real
OpenMS fixtures are used for their declared acquisition context and retention-
time layout; no independent reference calibrant anchor pairs exist in the
repository, so mass/RT drift on those layouts is explicitly synthetic.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
from pathlib import Path
from typing import Any

import numpy as np

from msmcp import mzml
from msmcp.acquisition import METHODS, InstrumentContext
from msmcp.comparability import (
    AcquisitionComparabilityProfile,
    MassAnchorPair,
    RTAnchorPair,
    assess_comparability,
    compare_acquisition_profiles,
    compare_mass_evidence,
    compare_rt_evidence,
    fit_mass_calibration,
    fit_rt_alignment,
    validate_mass_calibration,
    validate_rt_alignment,
)

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "tests" / "data" / "acquisition"
DEFAULT_OUTPUT = ROOT / "validation" / "issue18-comparability-validation.json"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _real_fixtures() -> dict[str, Any]:
    files = {
        "let7.mzML": {
            "upstream": "doc/pyopenms/src/data/NucleicAcidSearchEngine_1.mzML",
            "license": "BSD-3-Clause (tests/data/acquisition/OpenMS-LICENSE.txt)",
            "lineage": "OpenMS nucleic acid search example spectrum from minimal_01a.raw",
        },
        "yeast.mzML": {
            "upstream": "doc/pyopenms/src/data/SimpleSearchEngine_1.mzML",
            "license": "BSD-3-Clause (tests/data/acquisition/OpenMS-LICENSE.txt)",
            "lineage": "OpenMS yeast tryptic digest example spectra",
        },
        "sparse-conversion.mzML": {
            "upstream": "src/tests/topp/FileConverter_2_output.mzML",
            "license": "BSD-3-Clause (tests/data/acquisition/OpenMS-LICENSE.txt)",
            "lineage": "OpenMS conversion fixture; original experimental lineage unverified",
        },
    }
    result: dict[str, Any] = {}
    for name, meta in files.items():
        path = DATA / name
        spectra = list(mzml.iter_spectra(path))
        result[name] = {
            **meta,
            "path": str(path.relative_to(ROOT)),
            "sha256": _sha256(path),
            "spectra_count": len(spectra),
            "retention_times_min": [
                spectrum.retention_time
                for spectrum in spectra
                if spectrum.retention_time is not None
            ],
        }
    return result


def _profile_from_spectrum(spectrum: Any) -> AcquisitionComparabilityProfile:
    context = spectrum.acquisition
    if not isinstance(context, InstrumentContext):
        return AcquisitionComparabilityProfile()
    precursor = context.precursors[0] if context.precursors else None
    methods = None
    if precursor is not None:
        methods_list = [
            METHODS[t.accession] for t in precursor.activation if t.accession in METHODS
        ]
        methods = tuple(methods_list) if methods_list else None
    selected_mz = None
    if precursor is not None and precursor.selected_ions:
        selected_mz = next(
            (
                t.value
                for t in precursor.selected_ions[0]
                if t.accession == "MS:1000744"
            ),
            None,
        )
        if selected_mz is not None:
            try:
                float(selected_mz)
            except ValueError:
                selected_mz = None
    analyser_terms = None
    if context.scans and context.scans[0].configuration is not None:
        config = context.scans[0].configuration
        components = tuple(
            t.accession
            for component in config.components
            if component.kind == "analyzer"
            for t in component.terms
        )
        analyser_terms = components or None
    return AcquisitionComparabilityProfile(
        polarity=spectrum.polarity,
        ms_level=spectrum.ms_level,
        activation_methods=methods,
        collision_energy_ev=(
            precursor.collision_energy_ev.value
            if precursor is not None and precursor.collision_energy_ev.value is not None
            else None
        ),
        normalized_collision_energy_percent=(
            precursor.normalized_collision_energy_percent.value
            if precursor is not None
            and precursor.normalized_collision_energy_percent.value is not None
            else None
        ),
        precursor_mz=float(selected_mz) if selected_mz is not None else None,
        isolation_bounds_mz=(
            precursor.derived_isolation_bounds_mz if precursor is not None else None
        ),
        analyser_terms=analyser_terms,
    )


def build_report() -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def check(name: str, passed: bool, detail: str) -> None:
        checks.append({"name": name, "passed": bool(passed), "detail": detail})

    # Known-injected constant mass drift, deterministic zero-mean noise.
    reference_train = [100.0, 200.0, 300.0, 400.0, 500.0, 600.0, 700.0, 800.0]
    noise = [(-1.0) ** i * 0.8 for i in range(len(reference_train))]
    drift_ppm = 18.0
    mass_train = [
        MassAnchorPair(
            ref,
            ref * (1.0 + (drift_ppm + n) / 1e6),
            label=f"train_{i}",
        )
        for i, (ref, n) in enumerate(zip(reference_train, noise, strict=True))
    ]
    mass_fit = fit_mass_calibration(mass_train, model="offset_ppm", method="ols")
    mass_val_pairs = [
        MassAnchorPair(ref, ref * (1.0 + (drift_ppm + n) / 1e6), label=f"val_{i}")
        for i, (ref, n) in enumerate(
            zip(
                [900.0, 1000.0, 1100.0, 1200.0],
                [-0.6, 0.4, -0.4, 0.6],
                strict=True,
            )
        )
    ]
    mass_validation = validate_mass_calibration(mass_fit, mass_val_pairs)
    assert (
        mass_fit.calibration is not None and mass_fit.calibration.offset_ppm is not None
    )
    check(
        "mass_offset_recovers_known_drift",
        abs(mass_fit.calibration.offset_ppm - drift_ppm) < 0.2,
        f"fitted offset {mass_fit.calibration.offset_ppm:.6f} ppm vs injected "
        f"{drift_ppm} ppm",
    )
    check(
        "mass_offset_held_out_improves",
        mass_validation.generalization_status == "improved_on_held_out"
        and mass_validation.after is not None
        and mass_validation.before is not None
        and mass_validation.after.median_absolute
        < mass_validation.before.median_absolute,
        f"held-out median |ppm| before="
        f"{mass_validation.before.median_absolute if mass_validation.before else None} "
        f"after="
        f"{mass_validation.after.median_absolute if mass_validation.after else None}",
    )

    # Affine drift with one gross outlier: compare OLS and Huber on held-out.
    affine_reference = [150.0, 250.0, 350.0, 450.0, 550.0, 650.0, 750.0]
    center = sum(affine_reference) / len(affine_reference)
    intercept_da = 0.003
    slope = 2.0e-6
    affine_train = [
        MassAnchorPair(
            ref,
            ref + intercept_da + slope * (ref - center),
            label=f"affine_{i}",
        )
        for i, ref in enumerate(affine_reference)
    ]
    affine_train[3] = MassAnchorPair(
        450.0,
        450.0 + intercept_da + slope * (450.0 - center) + 0.08,
        label="affine_outlier",
    )
    affine_ols = fit_mass_calibration(affine_train, model="affine_da", method="ols")
    affine_huber = fit_mass_calibration(affine_train, model="affine_da", method="huber")
    affine_validation = [
        MassAnchorPair(
            ref,
            ref + intercept_da + slope * (ref - center),
            label=f"affine_val_{i}",
        )
        for i, ref in enumerate([850.0, 950.0, 1050.0])
    ]
    ols_val = validate_mass_calibration(affine_ols, affine_validation)
    huber_val = validate_mass_calibration(affine_huber, affine_validation)
    check(
        "mass_huber_beats_ols_under_outlier_on_held_out",
        huber_val.after is not None
        and ols_val.after is not None
        and huber_val.after.median_absolute < ols_val.after.median_absolute,
        f"OLS held-out median |ppm|={ols_val.after.median_absolute if ols_val.after else None} "
        f"Huber={huber_val.after.median_absolute if huber_val.after else None}",
    )

    overfit_train = [
        MassAnchorPair(ref, ref * (1.0 + 50.0 / 1e6))
        for ref in [100.0, 200.0, 300.0, 400.0, 500.0]
    ]
    overfit_fit = fit_mass_calibration(overfit_train, model="offset_ppm")
    overfit_val = validate_mass_calibration(
        overfit_fit,
        [
            MassAnchorPair(ref, ref * (1.0 - 20.0 / 1e6))
            for ref in [600.0, 700.0, 800.0]
        ],
    )
    check(
        "mass_overfit_diagnostic_detects_opposite_held_out_drift",
        overfit_val.overfit_suspected is True
        and overfit_val.generalization_status == "not_improved_on_held_out",
        f"generalization={overfit_val.generalization_status} "
        f"overfit_suspected={overfit_val.overfit_suspected}",
    )

    insufficient_mass = fit_mass_calibration(
        [MassAnchorPair(100.0, 100.001), MassAnchorPair(200.0, 200.002)]
    )
    ambiguous_rt = fit_rt_alignment(
        [
            RTAnchorPair(1.0, 1.1, label="a"),
            RTAnchorPair(1.0, 1.2, label="b"),
            RTAnchorPair(2.0, 2.1),
            RTAnchorPair(3.0, 3.1),
            RTAnchorPair(4.0, 4.1),
        ],
        model="affine",
    )
    check(
        "insufficient_and_ambiguous_cases_refuse_fit",
        insufficient_mass.status == "insufficient_anchors"
        and insufficient_mass.calibration is None
        and ambiguous_rt.status == "ambiguous_correspondence"
        and ambiguous_rt.alignment is None,
        f"mass={insufficient_mass.status}, rt={ambiguous_rt.status}",
    )

    # RT synthetic: known shift and known affine warp.
    rt_reference = [5.0, 10.0, 15.0, 20.0, 25.0, 30.0, 35.0]
    rt_shift = 0.40
    rt_train = [
        RTAnchorPair(ref, ref - rt_shift, label=f"rt_{i}")
        for i, ref in enumerate(rt_reference)
    ]
    rt_constant = fit_rt_alignment(rt_train, model="constant_shift", method="ols")
    rt_constant_val = validate_rt_alignment(
        rt_constant,
        [
            RTAnchorPair(7.0, 7.0 - rt_shift),
            RTAnchorPair(17.0, 17.0 - rt_shift),
            RTAnchorPair(27.0, 27.0 - rt_shift),
        ],
    )
    assert rt_constant.alignment is not None
    check(
        "rt_constant_shift_recovers_known_drift",
        rt_constant.alignment.alpha_min is not None
        and abs(rt_constant.alignment.alpha_min - rt_shift) < 1e-9
        and rt_constant_val.generalization_status == "improved_on_held_out",
        f"alpha={rt_constant.alignment.alpha_min}, "
        f"held-out={rt_constant_val.generalization_status}",
    )

    rt_slope = 1.03
    rt_intercept = 0.7
    rt_affine_train = [
        RTAnchorPair(ref, (ref - rt_intercept) / rt_slope) for ref in rt_reference
    ]
    rt_affine = fit_rt_alignment(rt_affine_train, model="affine", method="ols")
    rt_affine_val = validate_rt_alignment(
        rt_affine,
        [
            RTAnchorPair(8.0, (8.0 - rt_intercept) / rt_slope),
            RTAnchorPair(18.0, (18.0 - rt_intercept) / rt_slope),
            RTAnchorPair(28.0, (28.0 - rt_intercept) / rt_slope),
        ],
    )
    assert rt_affine.alignment is not None
    check(
        "rt_affine_parameters_match_injected_equation",
        rt_affine.alignment.alpha_min is not None
        and rt_affine.alignment.beta is not None
        and abs(rt_affine.alignment.alpha_min - rt_intercept) < 1e-9
        and abs(rt_affine.alignment.beta - rt_slope) < 1e-9
        and rt_affine_val.generalization_status == "improved_on_held_out",
        f"alpha={rt_affine.alignment.alpha_min}, beta={rt_affine.alignment.beta}",
    )

    observed_knots = [0.0, 10.0, 20.0, 30.0, 40.0, 50.0, 60.0]
    reference_knots = [0.0, 10.0, 22.0, 31.0, 39.0, 49.0, 60.0]
    rt_piecewise = fit_rt_alignment(
        [
            RTAnchorPair(ref, obs, label=f"pw_{i}")
            for i, (ref, obs) in enumerate(
                zip(reference_knots, observed_knots, strict=True)
            )
        ],
        model="piecewise_linear",
    )
    rt_piecewise_val = validate_rt_alignment(
        rt_piecewise,
        [
            RTAnchorPair(5.0, 5.0),
            RTAnchorPair(16.0, 15.0),
            RTAnchorPair(26.5, 25.0),
        ],
    )
    rt_extrapolated = validate_rt_alignment(
        rt_piecewise,
        [
            RTAnchorPair(5.0, 5.0),
            RTAnchorPair(16.0, 15.0),
            RTAnchorPair(70.0, 70.0),
        ],
    )
    check(
        "rt_piecewise_exact_interpolation_and_extrapolation_refusal",
        rt_piecewise.status == "evaluated"
        and rt_piecewise_val.after is not None
        and rt_piecewise_val.after.max_absolute < 1e-12
        and rt_extrapolated.status == "extrapolation_unsupported"
        and rt_extrapolated.after is None,
        f"fit={rt_piecewise.status}, held-out={rt_piecewise_val.status}, "
        f"extrapolated={rt_extrapolated.status}",
    )

    # Real OpenMS fixtures: declared contexts and retention-time layout.
    real = _real_fixtures()
    let7_spectrum = next(mzml.iter_spectra(DATA / "let7.mzML"))
    yeast_spectra = list(mzml.iter_spectra(DATA / "yeast.mzML"))
    let7_profile = _profile_from_spectrum(let7_spectrum)
    yeast_profile = _profile_from_spectrum(yeast_spectra[0])
    self_context = compare_acquisition_profiles(let7_profile, let7_profile)
    cross_context = compare_acquisition_profiles(let7_profile, yeast_profile)
    check(
        "real_acquisition_context_self_comparable_cross_conflict",
        self_context.status == "comparable_declared_fields_match"
        and cross_context.status == "non_comparable_conflict",
        f"self={self_context.status}, cross={cross_context.status}",
    )

    # Use the real yeast retention-time layout with synthetic injected drift.
    yeast_rts = [
        float(spectrum.retention_time)
        for spectrum in yeast_spectra
        if spectrum.retention_time is not None
    ]
    real_layout_train = [
        RTAnchorPair(
            reference_rt_min=rt,
            observed_rt_min=rt - 0.15,
            label=f"yeast_{i}",
        )
        for i, rt in enumerate(yeast_rts)
    ]
    real_layout_fit = fit_rt_alignment(
        real_layout_train, model="constant_shift", method="ols"
    )
    check(
        "real_rt_layout_with_synthetic_drift_recovers_shift",
        len(yeast_rts) == 3
        and real_layout_fit.status == "evaluated"
        and real_layout_fit.alignment is not None
        and real_layout_fit.alignment.alpha_min is not None
        and abs(real_layout_fit.alignment.alpha_min - 0.15) < 1e-9,
        f"n_rt={len(yeast_rts)}, alpha="
        f"{real_layout_fit.alignment.alpha_min if real_layout_fit.alignment else None}",
    )

    mass_ok = compare_mass_evidence([-0.8, 0.2, 0.7], tolerance_ppm=2.0)
    rt_ok = compare_rt_evidence([-0.05, 0.0, 0.05], tolerance_min=0.1)
    overall = assess_comparability(
        mass=mass_ok, retention_time=rt_ok, acquisition_context=self_context
    )
    mass_fail = compare_mass_evidence([-0.8, 0.2, 3.0], tolerance_ppm=2.0)
    overall_non = assess_comparability(
        mass=mass_fail, retention_time=rt_ok, acquisition_context=self_context
    )
    insufficient = compare_mass_evidence([0.2, 0.3], tolerance_ppm=2.0)
    check(
        "comparability_separates_outcomes_and_refuses_insufficient",
        overall.status == "comparable_within_declared_criteria"
        and overall_non.status == "non_comparable"
        and insufficient.status == "insufficient_evidence"
        and insufficient.interval is None,
        f"ok={overall.status}, non={overall_non.status}, "
        f"insufficient={insufficient.status}",
    )

    return {
        "schema": "msmcp.issue18_comparability_validation.v1",
        "issue": 18,
        "purpose": "Deterministic synthetic known-drift validation plus real "
        "OpenMS acquisition-context/RT-layout checks. Software/primitive "
        "verification only; not independent calibrant or clinical validation.",
        "environment": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "platform": platform.platform(),
        },
        "checks_passed": all(item["passed"] for item in checks),
        "checks": checks,
        "results": {
            "mass_offset_training_before": mass_fit.before.to_dict()
            if mass_fit.before
            else None,
            "mass_offset_training_after": mass_fit.after.to_dict()
            if mass_fit.after
            else None,
            "mass_offset_held_out_before": mass_validation.before.to_dict()
            if mass_validation.before
            else None,
            "mass_offset_held_out_after": mass_validation.after.to_dict()
            if mass_validation.after
            else None,
            "mass_ols_outlier_held_out_after": ols_val.after.to_dict()
            if ols_val.after
            else None,
            "mass_huber_outlier_held_out_after": huber_val.after.to_dict()
            if huber_val.after
            else None,
            "rt_constant_training_before": rt_constant.before.to_dict()
            if rt_constant.before
            else None,
            "rt_constant_training_after": rt_constant.after.to_dict()
            if rt_constant.after
            else None,
        },
        "real_experimental_fixtures": real,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    report = build_report()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    if not report["checks_passed"]:
        raise SystemExit("comparability validation failed")
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
