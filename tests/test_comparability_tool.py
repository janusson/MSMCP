"""Tests for the bounded MCP comparability interface."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any


def _mass_anchors(drift_ppm: float, values: list[float]) -> list[dict[str, Any]]:
    return [
        {
            "reference_mz": ref,
            "observed_mz": ref * (1.0 + drift_ppm / 1e6),
            "label": f"m{i}",
        }
        for i, ref in enumerate(values)
    ]


def _rt_anchors(shift: float, values: list[float]) -> list[dict[str, Any]]:
    return [
        {
            "reference_rt_min": rt,
            "observed_rt_min": rt - shift,
            "label": f"rt{i}",
        }
        for i, rt in enumerate(values)
    ]


def test_tool_reports_separate_evidence_and_held_out_validation(
    comparability_tools: dict[str, Callable[..., Any]],
) -> None:
    tool = comparability_tools["assess_acquisition_comparability"]
    profile = {
        "polarity": "positive",
        "ms_level": 2,
        "activation_methods": ["beam-type CID"],
        "collision_energy_ev": 25.0,
    }
    result = tool(
        mass_anchors=_mass_anchors(25.0, [100.0, 200.0, 300.0, 400.0, 500.0]),
        mass_validation_anchors=_mass_anchors(25.0, [600.0, 700.0, 800.0]),
        mass_tolerance_ppm=5.0,
        rt_anchors=_rt_anchors(0.3, [5.0, 10.0, 15.0, 20.0, 25.0]),
        rt_validation_anchors=_rt_anchors(0.3, [7.0, 17.0, 24.0]),
        rt_model="constant_shift",
        rt_tolerance_min=0.1,
        acquisition_profile_a=profile,
        acquisition_profile_b=profile,
    )
    payload = json.loads(result.model_dump_json())
    assert payload["schema_version"] == "1.0"
    assert payload["residual_evidence_sources"] == {
        "mass": "held_out_after_calibration",
        "retention_time": "held_out_after_alignment",
        "acquisition_context": "explicit_profiles",
    }
    assert payload["calibration"]["mass"]["fit"]["status"] == "evaluated"
    assert (
        payload["calibration"]["mass"]["validation"]["generalization_status"]
        == "improved_on_held_out"
    )
    assert payload["calibration"]["retention_time"]["fit"]["status"] == "evaluated"
    assert payload["comparability"]["status"] == "comparable_within_declared_criteria"
    assert payload["comparability"]["mass"]["status"] == (
        "comparable_within_declared_tolerance"
    )
    assert payload["comparability"]["mass"]["interval"]["kind"] == (
        "observed_residual_range"
    )
    assert payload["comparability"]["retention_time"]["status"] == (
        "comparable_within_declared_tolerance"
    )
    assert payload["comparability"]["acquisition_context"]["status"] == (
        "comparable_declared_fields_match"
    )
    assert payload["warnings"] == []
    assert any(
        "confidence interval" in text for text in payload["interpretation_limits"]
    )


def test_tool_refuses_insufficient_evidence_and_reports_non_comparable(
    comparability_tools: dict[str, Callable[..., Any]],
) -> None:
    tool = comparability_tools["assess_acquisition_comparability"]
    insufficient = tool(
        mass_anchors=_mass_anchors(25.0, [100.0, 200.0]),
        mass_validation_anchors=[],
        mass_tolerance_ppm=5.0,
        rt_tolerance_min=0.1,
    )
    payload = json.loads(insufficient.model_dump_json())
    assert payload["calibration"]["mass"]["fit"]["status"] == "insufficient_anchors"
    assert payload["comparability"]["status"] == "insufficient_evidence"
    assert payload["comparability"]["mass"]["interval"] is None

    non_comparable = tool(
        mass_residuals_ppm=[-1.0, 0.0, 4.0],
        mass_tolerance_ppm=2.0,
        rt_residuals_min=[-0.01, 0.0, 0.01],
        rt_tolerance_min=0.1,
        acquisition_profile_a={"polarity": "positive", "ms_level": 2},
        acquisition_profile_b={"polarity": "negative", "ms_level": 2},
    )
    payload2 = json.loads(non_comparable.model_dump_json())
    assert payload2["residual_evidence_sources"]["mass"] == "explicit_residuals_ppm"
    assert payload2["comparability"]["status"] == "non_comparable"
    assert payload2["comparability"]["mass"]["status"] == (
        "non_comparable_outside_declared_tolerance"
    )
    assert payload2["comparability"]["acquisition_context"]["status"] == (
        "non_comparable_conflict"
    )
    # Separate dimensions remain available; no composite score exists.
    assert "score" not in payload2["comparability"]


def test_tool_rejects_nonfinite_residuals_and_invalid_anchor_bounds(
    comparability_tools: dict[str, Callable[..., Any]],
) -> None:
    from pydantic import ValidationError

    tool = comparability_tools["assess_acquisition_comparability"]
    try:
        tool(
            mass_residuals_ppm=[1.0, float("nan")],
            mass_tolerance_ppm=5.0,
            rt_tolerance_min=0.1,
        )
    except ValidationError:
        pass
    else:
        raise AssertionError("non-finite residual should fail Pydantic validation")
    try:
        tool(
            mass_anchors=[{"reference_mz": -1.0, "observed_mz": 1.0}],
            mass_tolerance_ppm=5.0,
            rt_tolerance_min=0.1,
        )
    except ValidationError:
        pass
    else:
        raise AssertionError("non-positive m/z should fail Pydantic validation")
