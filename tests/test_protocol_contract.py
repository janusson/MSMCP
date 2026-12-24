"""Public error-contract and schema/runtime consistency tests.

These lock the protocol-hardening contract: every failed tool call returns
``isError=True`` with a stable structured error payload, raw caller values and
filesystem paths never leak into the response, unknown arguments are rejected,
and scientifically valid negative findings are not protocol errors.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest
from mcp.types import CallToolResult
from pydantic import ValidationError

os.environ.setdefault("MSMCP_EMBEDDING_BACKEND", "mock")

from msmcp import ingest
from msmcp.errors import InaccessiblePathError
from msmcp.protocol import (
    ErrorCode,
    info_for_exception,
    info_for_validation_error,
    sanitize_field_path,
)
from msmcp.security import PathEscapeError, SecurityPolicy
from msmcp.server import mcp

TOOL_NAMES = {
    "ping",
    "load_mzml_summary",
    "list_spectra",
    "describe_spectra",
    "load_spectrum",
    "extract_chromatograms",
    "assess_acquisition_comparability",
    "summarise_reference",
    "release_reference",
    "predict_adduct_offset",
    "annotate_isotopes",
    "validate_precursor",
    "compute_cosine",
    "generate_qc_summary",
    "search_library",
    "check_search_status",
    "cancel_search",
}


def _as_result(result: Any) -> CallToolResult:
    assert isinstance(result, CallToolResult)
    return result


def _result_text(result: CallToolResult) -> str:
    return "\n".join(
        getattr(item, "text", "")
        for item in result.content
        if getattr(item, "type", "") == "text"
    )


def _error(result: Any) -> dict[str, Any]:
    checked = _as_result(result)
    assert checked.is_error is True
    payload = checked.structured_content
    assert isinstance(payload, dict) and "error" in payload
    error = payload["error"]
    assert set(error) >= {"code", "category", "message", "recovery"}
    assert error["category"] in {
        "invalid_request",
        "execution_failure",
        "unsupported_operation",
    }
    text = _result_text(checked)
    assert f"Error [{error['code']}]" in text
    assert error["recovery"] in text
    return error


async def test_every_tool_rejects_unknown_arguments_with_stable_code() -> None:
    for name in sorted(TOOL_NAMES):
        result = await mcp.call_tool(name, {"__unexpected_argument__": 1})
        error = _error(result)
        assert error["code"] == ErrorCode.UNKNOWN_ARGUMENT.value, name
        assert error["field_paths"] == ["__unexpected_argument__"], name


async def test_invalid_adduct_is_an_error_without_echoing_input() -> None:
    hostile = "[M+Z]+"
    result = await mcp.call_tool("predict_adduct_offset", {"adduct_string": hostile})
    error = _error(result)
    assert error["code"] == ErrorCode.INVALID_ADDUCT.value
    assert error["field_paths"] == ["adduct_string"]
    assert hostile not in error["message"]
    assert "Supported adducts" in error["message"]

    malformed = await mcp.call_tool(
        "predict_adduct_offset", {"adduct_string": "[M+H]+\n## INJECTED"}
    )
    malformed_error = _error(malformed)
    assert malformed_error["code"] == ErrorCode.INVALID_ADDUCT.value
    assert "INJECTED" not in malformed_error["message"]
    assert "\n" not in malformed_error["message"]


async def test_invalid_formula_and_smiles_are_structured_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = await mcp.call_tool(
        "annotate_isotopes", {"identifier": "C6H12O6\n## INJECTED"}
    )
    error = _error(result)
    assert error["code"] == ErrorCode.INVALID_FORMULA.value
    assert "INJECTED" not in error["message"]
    assert "\n" not in error["message"]
    assert error["field_paths"] == ["identifier"]

    monkeypatch.setattr("msmcp.tools.chem._rdkit_available", lambda: False)
    missing = await mcp.call_tool(
        "annotate_isotopes", {"identifier": "CO", "is_smiles": True}
    )
    missing_error = _error(missing)
    assert missing_error["code"] == ErrorCode.MISSING_DEPENDENCY.value


@pytest.mark.parametrize(
    ("peaks", "code"),
    [
        ([[100.0]], ErrorCode.INVALID_PEAK),
        ([[100.0, 1.0, 2.0]], ErrorCode.INVALID_PEAK),
        ([[-100.0, 1.0]], ErrorCode.INVALID_PEAK),
        ([[100.0, -1.0]], ErrorCode.INVALID_PEAK),
    ],
)
async def test_invalid_peak_shapes_are_structured_errors_without_raw_values(
    peaks: list[list[float]], code: ErrorCode
) -> None:
    result = await mcp.call_tool(
        "compute_cosine",
        {"query_peaks": peaks, "reference_peaks": [[100.0, 1.0]]},
    )
    error = _error(result)
    assert error["code"] == code.value
    assert (
        error["field_paths"] == ["query_peaks[0]"]
        or error["field_paths"] == ["query_peaks[0][0]"]
        or error["field_paths"] == ["query_peaks[0][1]"]
    )
    assert "-100.0" not in error["message"]
    assert "2.0" not in error["message"]


async def test_mutually_exclusive_sources_are_conflicting_arguments() -> None:
    result = await mcp.call_tool(
        "compute_cosine",
        {
            "query_peaks": [[100.0, 1.0]],
            "query_reference": "ptr:spectrum:" + "a" * 24,
            "reference_peaks": [[100.0, 1.0]],
        },
    )
    error = _error(result)
    assert error["code"] == ErrorCode.CONFLICTING_ARGUMENTS.value
    assert "query_peaks" in error["field_paths"]
    assert "query_reference" in error["field_paths"]


async def test_job_and_reference_identifiers_are_constrained() -> None:
    bad_job = await mcp.call_tool("check_search_status", {"job_id": "not-a-job\n##"})
    error = _error(bad_job)
    assert error["code"] == ErrorCode.INVALID_ARGUMENT.value
    assert error["field_paths"] == ["job_id"]
    assert "##" not in error["message"]

    bad_ref = await mcp.call_tool("summarise_reference", {"reference": "nonsense"})
    ref_error = _error(bad_ref)
    assert ref_error["code"] == ErrorCode.INVALID_ARGUMENT.value
    assert ref_error["field_paths"] == ["reference"]


async def test_scientific_negative_results_are_not_protocol_errors() -> None:
    negative = await mcp.call_tool(
        "validate_precursor",
        {"theoretical_mass": 195.0877, "experimental_mass": 195.0900},
    )
    checked_negative = _as_result(negative)
    assert checked_negative.is_error is False
    assert "VALIDATION REJECTED" in _result_text(checked_negative)

    comparability = await mcp.call_tool(
        "assess_acquisition_comparability",
        {"mass_tolerance_ppm": 5.0, "rt_tolerance_min": 0.1},
    )
    checked_comparability = _as_result(comparability)
    assert checked_comparability.is_error is False
    assert isinstance(checked_comparability.structured_content, dict)
    assert (
        checked_comparability.structured_content["comparability"]["status"]
        == "insufficient_evidence"
    )


async def test_unknown_tool_is_structured_error() -> None:
    result = await mcp.call_tool("no_such_tool", {})
    error = _error(result)
    assert error["code"] == ErrorCode.UNKNOWN_TOOL.value


def test_error_messages_never_include_paths_values_or_tracebacks() -> None:
    secret_path = "/private/secret/run.mzML"
    escape = info_for_exception(
        PathEscapeError(f"Refusing {secret_path}"), tool_name="load_mzml_summary"
    )
    assert escape.code is ErrorCode.PATH_OUT_OF_ROOT
    assert secret_path not in escape.message
    assert secret_path not in escape.recovery
    assert escape.field_paths == ("file_path",)

    inaccessible = info_for_exception(
        InaccessiblePathError(f"File not found: '{secret_path}'"),
        tool_name="load_mzml_summary",
    )
    assert inaccessible.code is ErrorCode.FILE_INACCESSIBLE
    assert secret_path not in inaccessible.message
    assert secret_path not in inaccessible.recovery

    crash = info_for_exception(
        RuntimeError(f"Traceback at {secret_path} value=raw_secret")
    )
    text = f"{crash.message} {crash.recovery}"
    assert crash.code is ErrorCode.INTERNAL_ERROR
    assert secret_path not in text
    assert "raw_secret" not in text
    assert "Traceback" not in text


def test_field_path_sanitization_strips_injection_characters() -> None:
    rendered = sanitize_field_path(("iterations[0]", 2))
    assert "\n" not in rendered
    assert "[" in rendered
    hostile = sanitize_field_path(("bad\n> **heading**",))
    assert "\n" not in hostile
    assert ">" not in hostile
    assert "*" not in hostile


def test_out_of_root_unsupported_format_is_classified_as_boundary_violation(
    tmp_path: Path,
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.unsupported"
    outside.write_text("x", encoding="utf-8")
    policy = SecurityPolicy(allowed_root=root)
    with pytest.raises(PathEscapeError):
        ingest.resolve_source(outside, policy)


def test_validation_error_conversion_keeps_field_path_without_input() -> None:
    from msmcp.tools.similarity import ComputeCosineInput

    with pytest.raises(ValidationError) as caught:
        ComputeCosineInput.model_validate(
            {"query_peaks": [[100.0, -42.5]], "reference_peaks": [[100.0, 1.0]]}
        )
    info = info_for_validation_error(caught.value)
    assert info.code is ErrorCode.INVALID_PEAK
    assert info.field_paths == ("query_peaks[0][1]",)
    assert "-42.5" not in info.message


async def test_schema_and_runtime_constraints_match_for_peaks_and_patterns() -> None:
    tools = {tool.name: tool for tool in await mcp.list_tools()}
    cosine = tools["compute_cosine"].input_schema
    query_peaks = cosine["properties"]["query_peaks"]
    list_schema = next(
        branch
        for branch in query_peaks.get("anyOf", [query_peaks])
        if branch.get("type") == "array"
    )
    assert list_schema["maxItems"] == 100_000
    peak_schema = list_schema["items"]
    assert peak_schema["minItems"] == 2
    assert peak_schema["maxItems"] == 2
    assert peak_schema["prefixItems"][0]["exclusiveMinimum"] == 0.0
    assert peak_schema["prefixItems"][1]["minimum"] == 0.0

    adduct = tools["predict_adduct_offset"].input_schema["properties"]["adduct_string"]
    assert "pattern" in adduct
    job = tools["check_search_status"].input_schema["properties"]["job_id"]
    assert job["pattern"] == "^[0-9a-f]{32}$"
    reference = tools["summarise_reference"].input_schema["properties"]["reference"]
    assert reference["pattern"].startswith("^ptr:")
