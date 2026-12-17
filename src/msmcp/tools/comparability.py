"""Bounded MCP interface for calibration, alignment and comparability evidence."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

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
    mass_residuals_after_calibration,
    rt_residuals_after_alignment,
    validate_mass_calibration,
    validate_rt_alignment,
)

MAX_ANCHORS = 1000
MAX_RESIDUALS = 1000
MAX_LABEL_LENGTH = 128


class MassAnchorInput(BaseModel):
    reference_mz: float = Field(..., gt=0.0, allow_inf_nan=False)
    observed_mz: float = Field(..., gt=0.0, allow_inf_nan=False)
    label: str | None = Field(default=None, max_length=MAX_LABEL_LENGTH)
    group: str | None = Field(default=None, max_length=MAX_LABEL_LENGTH)


class RTAnchorInput(BaseModel):
    reference_rt_min: float = Field(..., ge=0.0, allow_inf_nan=False)
    observed_rt_min: float = Field(..., ge=0.0, allow_inf_nan=False)
    label: str | None = Field(default=None, max_length=MAX_LABEL_LENGTH)
    group: str | None = Field(default=None, max_length=MAX_LABEL_LENGTH)


class AcquisitionProfileInput(BaseModel):
    polarity: str | None = None
    ms_level: int | None = Field(default=None, ge=1, le=10)
    activation_methods: list[str] | None = None
    collision_energy_ev: float | None = Field(default=None, ge=0.0, allow_inf_nan=False)
    normalized_collision_energy_percent: float | None = Field(
        default=None, ge=0.0, allow_inf_nan=False
    )
    precursor_mz: float | None = Field(default=None, gt=0.0, allow_inf_nan=False)
    isolation_bounds_mz: (
        list[Annotated[float, Field(gt=0.0, allow_inf_nan=False)]] | None
    ) = Field(default=None, min_length=2, max_length=2)
    analyser_terms: list[str] | None = None


class ComparabilityInput(BaseModel):
    mass_anchors: list[MassAnchorInput] = Field(
        default_factory=list, max_length=MAX_ANCHORS
    )
    mass_validation_anchors: list[MassAnchorInput] = Field(
        default_factory=list, max_length=MAX_ANCHORS
    )
    mass_model: Literal["offset_ppm", "affine_da"] = "offset_ppm"
    mass_method: Literal["ols", "huber"] = "ols"
    mass_residuals_ppm: list[Annotated[float, Field(allow_inf_nan=False)]] | None = (
        Field(default=None, max_length=MAX_RESIDUALS)
    )
    mass_tolerance_ppm: float = Field(..., gt=0.0, allow_inf_nan=False)
    rt_anchors: list[RTAnchorInput] = Field(
        default_factory=list, max_length=MAX_ANCHORS
    )
    rt_validation_anchors: list[RTAnchorInput] = Field(
        default_factory=list, max_length=MAX_ANCHORS
    )
    rt_model: Literal["constant_shift", "affine", "piecewise_linear"] = "affine"
    rt_method: Literal["ols", "huber"] = "ols"
    rt_residuals_min: list[Annotated[float, Field(allow_inf_nan=False)]] | None = Field(
        default=None, max_length=MAX_RESIDUALS
    )
    rt_tolerance_min: float = Field(..., gt=0.0, allow_inf_nan=False)
    acquisition_profile_a: AcquisitionProfileInput | None = None
    acquisition_profile_b: AcquisitionProfileInput | None = None


class ComparabilityToolResult(BaseModel):
    schema_version: Literal["1.0"]
    parameters: dict[str, Any]
    residual_evidence_sources: dict[str, str]
    calibration: dict[str, Any]
    comparability: dict[str, Any]
    warnings: list[str]
    interpretation_limits: list[str]


def _mass_pairs(items: list[MassAnchorInput]) -> list[MassAnchorPair]:
    return [
        MassAnchorPair(
            reference_mz=item.reference_mz,
            observed_mz=item.observed_mz,
            label=item.label,
            group=item.group,
        )
        for item in items
    ]


def _rt_pairs(items: list[RTAnchorInput]) -> list[RTAnchorPair]:
    return [
        RTAnchorPair(
            reference_rt_min=item.reference_rt_min,
            observed_rt_min=item.observed_rt_min,
            label=item.label,
            group=item.group,
        )
        for item in items
    ]


def _profile(item: AcquisitionProfileInput | None) -> AcquisitionComparabilityProfile:
    if item is None:
        return AcquisitionComparabilityProfile()
    bounds = (
        (float(item.isolation_bounds_mz[0]), float(item.isolation_bounds_mz[1]))
        if item.isolation_bounds_mz is not None
        else None
    )
    return AcquisitionComparabilityProfile(
        polarity=item.polarity,
        ms_level=item.ms_level,
        activation_methods=(
            tuple(item.activation_methods)
            if item.activation_methods is not None
            else None
        ),
        collision_energy_ev=item.collision_energy_ev,
        normalized_collision_energy_percent=(item.normalized_collision_energy_percent),
        precursor_mz=item.precursor_mz,
        isolation_bounds_mz=bounds,
        analyser_terms=(
            tuple(item.analyser_terms) if item.analyser_terms is not None else None
        ),
    )


def register_tools(mcp: Any) -> None:
    @mcp.tool(
        title="Assess calibration, alignment and comparability",
        annotations=ToolAnnotations(
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    def assess_acquisition_comparability(
        mass_tolerance_ppm: Annotated[
            float,
            Field(
                gt=0.0,
                allow_inf_nan=False,
                description="External declared two-sided mass residual tolerance in ppm.",
            ),
        ],
        rt_tolerance_min: Annotated[
            float,
            Field(
                gt=0.0,
                allow_inf_nan=False,
                description="External declared two-sided retention-time residual tolerance in minutes.",
            ),
        ],
        mass_anchors: Annotated[
            list[MassAnchorInput] | None,
            Field(
                max_length=MAX_ANCHORS,
                description="Explicit reference/observed m/z anchor pairs for optional mass calibration fitting.",
            ),
        ] = None,
        mass_validation_anchors: Annotated[
            list[MassAnchorInput] | None,
            Field(
                max_length=MAX_ANCHORS,
                description="Separate held-out m/z anchor pairs used to validate the fitted mass calibration and, if explicit mass residuals are absent, as post-calibration comparability evidence.",
            ),
        ] = None,
        mass_model: Annotated[
            Literal["offset_ppm", "affine_da"],
            Field(description="Declared mass calibration model."),
        ] = "offset_ppm",
        mass_method: Annotated[
            Literal["ols", "huber"],
            Field(
                description="Declared mass fit method: ordinary least squares or deterministic Huber IRLS."
            ),
        ] = "ols",
        mass_residuals_ppm: Annotated[
            list[Annotated[float, Field(allow_inf_nan=False)]] | None,
            Field(
                max_length=MAX_RESIDUALS,
                description="Optional explicit signed mass residuals in ppm for comparability evidence; takes precedence over derived held-out residuals.",
            ),
        ] = None,
        rt_anchors: Annotated[
            list[RTAnchorInput] | None,
            Field(
                max_length=MAX_ANCHORS,
                description="Explicit reference/observed retention-time anchor pairs in minutes for optional alignment fitting.",
            ),
        ] = None,
        rt_validation_anchors: Annotated[
            list[RTAnchorInput] | None,
            Field(
                max_length=MAX_ANCHORS,
                description="Separate held-out retention-time anchor pairs used to validate the fitted alignment and, if explicit RT residuals are absent, as post-alignment comparability evidence.",
            ),
        ] = None,
        rt_model: Annotated[
            Literal["constant_shift", "affine", "piecewise_linear"],
            Field(description="Declared retention-time alignment model."),
        ] = "affine",
        rt_method: Annotated[
            Literal["ols", "huber"],
            Field(description="Declared retention-time fit method."),
        ] = "ols",
        rt_residuals_min: Annotated[
            list[Annotated[float, Field(allow_inf_nan=False)]] | None,
            Field(
                max_length=MAX_RESIDUALS,
                description="Optional explicit signed retention-time residuals in minutes for comparability evidence; takes precedence over derived held-out residuals.",
            ),
        ] = None,
        acquisition_profile_a: Annotated[
            AcquisitionProfileInput | None,
            Field(
                description="Optional explicitly declared acquisition context for input A."
            ),
        ] = None,
        acquisition_profile_b: Annotated[
            AcquisitionProfileInput | None,
            Field(
                description="Optional explicitly declared acquisition context for input B."
            ),
        ] = None,
    ) -> ComparabilityToolResult:
        """Assess mass, retention-time and acquisition-context comparability.

        Pure numerical calculation: no files are read and no source spectra are
        modified or silently recalibrated. You must supply explicit paired
        anchors and/or explicit residual lists. Calibration/alignment fits report
        fitted-anchor performance separately from held-out validation; fits are
        refused for insufficient/duplicate correspondences, ill-conditioned
        designs, non-monotonic RT models or unsupported extrapolation.

        Mass, retention-time and acquisition-context evidence are returned
        separately with their own status, observed residual interval and stated
        assumptions. Tolerances are external declared criteria. Observed
        residual ranges are not confidence intervals; no composite confidence
        score, identification probability, FDR or significance claim is produced.
        """
        validated = ComparabilityInput(
            mass_anchors=mass_anchors or [],
            mass_validation_anchors=mass_validation_anchors or [],
            mass_model=mass_model,
            mass_method=mass_method,
            mass_residuals_ppm=mass_residuals_ppm,
            mass_tolerance_ppm=mass_tolerance_ppm,
            rt_anchors=rt_anchors or [],
            rt_validation_anchors=rt_validation_anchors or [],
            rt_model=rt_model,
            rt_method=rt_method,
            rt_residuals_min=rt_residuals_min,
            rt_tolerance_min=rt_tolerance_min,
            acquisition_profile_a=acquisition_profile_a,
            acquisition_profile_b=acquisition_profile_b,
        )
        warnings: list[str] = []
        calibration: dict[str, Any] = {}
        evidence_sources: dict[str, str] = {}

        mass_pairs = _mass_pairs(validated.mass_anchors)
        mass_validation_pairs = _mass_pairs(validated.mass_validation_anchors)
        mass_fit = (
            fit_mass_calibration(
                mass_pairs, model=validated.mass_model, method=validated.mass_method
            )
            if mass_pairs
            else None
        )
        mass_validation = None
        if mass_fit is not None and mass_validation_pairs:
            mass_validation = validate_mass_calibration(mass_fit, mass_validation_pairs)
            if mass_validation.overfit_suspected:
                warnings.append(
                    "Mass calibration improved fitted anchors but not held-out "
                    "anchors: overfitting/degradation diagnostic."
                )
        if mass_fit is not None:
            calibration["mass"] = {
                "fit": mass_fit.to_dict(),
                "validation": (
                    mass_validation.to_dict() if mass_validation is not None else None
                ),
            }
            if mass_fit.status != "evaluated":
                warnings.append(f"Mass calibration not evaluated: {mass_fit.status}.")

        if validated.mass_residuals_ppm is not None:
            mass_residual_evidence: list[float] | None = list(
                validated.mass_residuals_ppm
            )
            evidence_sources["mass"] = "explicit_residuals_ppm"
        elif (
            mass_fit is not None
            and mass_fit.status == "evaluated"
            and mass_fit.calibration is not None
            and mass_validation_pairs
        ):
            residual_status, residuals = mass_residuals_after_calibration(
                mass_fit.calibration, mass_validation_pairs
            )
            if residual_status == "evaluated" and residuals is not None:
                mass_residual_evidence = list(residuals)
                evidence_sources["mass"] = "held_out_after_calibration"
            else:
                mass_residual_evidence = None
                evidence_sources["mass"] = f"unavailable_{residual_status}"
                warnings.append(
                    f"Held-out mass residuals unavailable: {residual_status}."
                )
        else:
            mass_residual_evidence = None
            evidence_sources["mass"] = "not_provided"

        rt_pairs = _rt_pairs(validated.rt_anchors)
        rt_validation_pairs = _rt_pairs(validated.rt_validation_anchors)
        rt_fit = (
            fit_rt_alignment(
                rt_pairs, model=validated.rt_model, method=validated.rt_method
            )
            if rt_pairs
            else None
        )
        rt_validation = None
        if rt_fit is not None and rt_validation_pairs:
            rt_validation = validate_rt_alignment(rt_fit, rt_validation_pairs)
            if rt_validation.overfit_suspected:
                warnings.append(
                    "Retention-time alignment improved fitted anchors but not "
                    "held-out anchors: overfitting/degradation diagnostic."
                )
        if rt_fit is not None:
            calibration["retention_time"] = {
                "fit": rt_fit.to_dict(),
                "validation": (
                    rt_validation.to_dict() if rt_validation is not None else None
                ),
            }
            if rt_fit.status != "evaluated":
                warnings.append(
                    f"Retention-time alignment not evaluated: {rt_fit.status}."
                )
        if validated.rt_residuals_min is not None:
            rt_residual_evidence: list[float] | None = list(validated.rt_residuals_min)
            evidence_sources["retention_time"] = "explicit_residuals_min"
        elif (
            rt_fit is not None
            and rt_fit.status == "evaluated"
            and rt_fit.alignment is not None
            and rt_validation_pairs
        ):
            rt_status, rt_residuals, outside = rt_residuals_after_alignment(
                rt_fit.alignment, rt_validation_pairs
            )
            if rt_status == "evaluated" and rt_residuals is not None:
                rt_residual_evidence = list(rt_residuals)
                evidence_sources["retention_time"] = "held_out_after_alignment"
            else:
                rt_residual_evidence = None
                evidence_sources["retention_time"] = f"unavailable_{rt_status}"
                detail = f"; {outside} outside anchor coverage" if outside else ""
                warnings.append(
                    f"Held-out retention-time residuals unavailable: {rt_status}{detail}."
                )
        else:
            rt_residual_evidence = None
            evidence_sources["retention_time"] = "not_provided"

        mass_dimension = compare_mass_evidence(
            mass_residual_evidence,
            tolerance_ppm=validated.mass_tolerance_ppm,
        )
        rt_dimension = compare_rt_evidence(
            rt_residual_evidence, tolerance_min=validated.rt_tolerance_min
        )
        if (
            validated.acquisition_profile_a is not None
            and validated.acquisition_profile_b is not None
        ):
            context_evidence = compare_acquisition_profiles(
                _profile(validated.acquisition_profile_a),
                _profile(validated.acquisition_profile_b),
            )
            evidence_sources["acquisition_context"] = "explicit_profiles"
        elif (
            validated.acquisition_profile_a is not None
            or validated.acquisition_profile_b is not None
        ):
            context_evidence = compare_acquisition_profiles(
                _profile(validated.acquisition_profile_a),
                _profile(validated.acquisition_profile_b),
            )
            evidence_sources["acquisition_context"] = "one_profile_missing"
        else:
            context_evidence = None
            evidence_sources["acquisition_context"] = "not_provided"

        report = assess_comparability(
            mass=mass_dimension,
            retention_time=rt_dimension,
            acquisition_context=context_evidence,
        )
        parameters = {
            "mass_model": validated.mass_model,
            "mass_method": validated.mass_method,
            "mass_tolerance_ppm": validated.mass_tolerance_ppm,
            "rt_model": validated.rt_model,
            "rt_method": validated.rt_method,
            "rt_tolerance_min": validated.rt_tolerance_min,
            "max_anchors": MAX_ANCHORS,
            "max_residuals": MAX_RESIDUALS,
        }
        return ComparabilityToolResult(
            schema_version="1.0",
            parameters=parameters,
            residual_evidence_sources=evidence_sources,
            calibration=calibration,
            comparability=report.to_dict(),
            warnings=warnings,
            interpretation_limits=[
                "Fitted-anchor residuals and held-out validation residuals are "
                "reported separately.",
                "Observed residual intervals are not confidence intervals and "
                "have no assumed coverage probability.",
                "Tolerances are external declared criteria, not calibrated "
                "statistical thresholds.",
                "No source spectrum is modified or silently recalibrated; no "
                "composite confidence score or identification probability is computed.",
            ],
        )
