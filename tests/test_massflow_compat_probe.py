"""Hermetic checks for the MassFlow interoperability probe's evaluator."""

from __future__ import annotations

import copy
import runpy
from pathlib import Path
from typing import Any

import pytest

PROBE = Path(__file__).resolve().parents[1] / "validation/massflow_compat_probe.py"


def _namespace() -> dict[str, Any]:
    return runpy.run_path(str(PROBE))


def _observations() -> dict[str, Any]:
    return {
        "msmcp_counts": {
            "let7.mzML": 1,
            "yeast.mzML": 3,
            "sparse-conversion.mzML": 8,
        },
        "massflow_counts": {
            "let7.mzML": 1,
            "yeast.mzML": 3,
            "sparse-conversion.mzML": 0,
        },
        "msmcp_native_ids": {
            "let7.mzML": ["controllerType=0 controllerNumber=1 scan=88"],
            "yeast.mzML": ["spectrum=0", "spectrum=1", "spectrum=2"],
            "sparse-conversion.mzML": [f"index={index}" for index in range(8)],
        },
        "shared_ms2_arrays_equal": True,
        "shared_ms2_tic_equal": True,
        "shared_ms2_precursors_equal": True,
        "msmcp_retention_minutes_complete": True,
        "massflow_retention_normalized": False,
        "massflow_scan_start_time_present": True,
        "msmcp_acquisition_context_present": True,
        "massflow_acquisition_context_present": False,
        "msmcp_backends": {
            "let7.mzML": "msmcp.mzml",
            "yeast.mzML": "msmcp.mzml",
            "sparse-conversion.mzML": "msmcp.mzml",
        },
        "massflow_backends": {
            "let7.mzML": "MassFlow.io.load_spectra",
            "yeast.mzML": "MassFlow.io.load_spectra",
            "sparse-conversion.mzML": "MassFlow.io.load_spectra",
        },
        "source_digests_match": True,
        "inputs_unchanged": True,
        "dtypes_float64": True,
        "msmcp_arrays_immutable": True,
        "massflow_arrays_writeable": [True],
        "boundary": {
            "msmcp": {
                "outside_root": {"ok": False, "error_type": "PathEscapeError"},
                "symlink_escape": {"ok": False, "error_type": "PathEscapeError"},
                "oversize": {"ok": False, "error_type": "FileSizeExceededError"},
                "malformed_mgf": {
                    "ok": False,
                    "error_type": "MalformedFileError",
                },
                "truncated_mzml": {
                    "ok": False,
                    "error_type": "MalformedFileError",
                },
                "commented_msp": {"ok": True, "n_spectra": 1},
                "malformed_msp": {
                    "ok": False,
                    "error_type": "MalformedFileError",
                },
                "library_outside_root": {
                    "ok": False,
                    "error_type": "PathEscapeError",
                },
            },
            "massflow": {
                "outside_root": {"ok": True, "n_spectra": 1},
                "symlink_escape": {"ok": True, "n_spectra": 1},
                "oversize": {"ok": True, "n_spectra": 1},
                "malformed_mgf": {"ok": False, "error_type": "PyteomicsError"},
                "truncated_mzml": {
                    "ok": False,
                    "error_type": "XMLSyntaxError",
                },
                "commented_msp": {"ok": False, "error_type": "KeyError"},
                "malformed_msp": {
                    "ok": True,
                    "n_spectra": 0,
                    "rejections": [],
                },
                "library_outside_root": {"ok": True},
            },
            "msmcp_resolve_source_parameters": ["path", "policy"],
            "massflow_load_spectra_parameters": [
                "file_path",
                "file_format",
                "rejection_reporter",
            ],
        },
        "sqlite": {
            "msmcp_build": {
                "describe": {"n_spectra": 2},
                "rows": [{}, {}],
            },
            "massflow_build": {
                "added": 2,
                "roundtrip": [{}, {}],
                "rejections": [],
            },
            "msmcp_probe": {
                "own_store": {"ok": True, "n_spectra": 2},
                "massflow_schema_store": {
                    "ok": False,
                    "error_type": "MalformedFileError",
                    "hash_unchanged": True,
                },
                "readonly_open": {"ok": True, "hash_unchanged": True},
                "sidecar_rejection": {
                    "ok": False,
                    "error_type": "MalformedFileError",
                },
            },
            "massflow_probe": {
                "provenance_upgrade_on_open": {
                    "ok": True,
                    "hash_changed": True,
                    "tables_after": [
                        "library_builds",
                        "spectra",
                        "sqlite_sequence",
                        "store_meta",
                    ],
                },
                "readonly_provenance_upgrade_open": {
                    "ok": False,
                    "error_type": "OperationalError",
                    "hash_unchanged": True,
                },
                "missing_store_creates_file": {
                    "ok": True,
                    "created": True,
                    "n_spectra": 0,
                    "size_bytes": 28672,
                },
                "warm_readonly_open": {"ok": True, "hash_unchanged": True},
                "msmcp_schema_store": {
                    "ok": False,
                    "type": "OperationalError",
                    "hash_unchanged": False,
                    "schema_after": {
                        "columns": {
                            "spectra": [
                                "id",
                                "compound_name",
                                "precursor_mz",
                                "formula",
                                "polarity",
                                "metadata",
                                "triage_flags",
                            ]
                        }
                    },
                },
            },
        },
        "runtime": {
            "msmcp": {
                "files": {"let7.mzML": {"median_ms": 0.5}},
                "peak_rss_bytes": 100,
            },
            "massflow": {
                "files": {"let7.mzML": {"median_ms": 1.0}},
                "peak_rss_bytes": 200,
            },
        },
    }


def test_expected_observations_pass_all_characterization_checks() -> None:
    namespace = _namespace()
    checks = namespace["evaluate_observations"](_observations())
    assert all(checks.values())
    assert checks["massflow_returns_only_ms2_scans"]
    assert checks["msmcp_preserves_pinned_scan_counts"]


@pytest.mark.parametrize(
    ("mutate", "failed_check"),
    [
        (
            lambda value: value["msmcp_counts"].__setitem__(
                "sparse-conversion.mzML", 7
            ),
            "msmcp_preserves_pinned_scan_counts",
        ),
        (
            lambda value: value.__setitem__("shared_ms2_arrays_equal", False),
            "shared_ms2_peak_arrays_match",
        ),
        (
            lambda value: value.__setitem__("massflow_retention_normalized", True),
            "massflow_retention_time_not_normalized",
        ),
        (
            lambda value: value.__setitem__(
                "massflow_acquisition_context_present", True
            ),
            "massflow_omits_acquisition_context",
        ),
        (
            lambda value: value["boundary"]["msmcp"]["outside_root"].__setitem__(
                "ok", True
            ),
            "msmcp_enforces_root_symlink_and_size_policy",
        ),
        (
            lambda value: value["boundary"].__setitem__(
                "massflow_load_spectra_parameters", ["path", "policy"]
            ),
            "massflow_load_api_has_no_security_policy",
        ),
        (
            lambda value: value["sqlite"]["massflow_probe"][
                "msmcp_schema_store"
            ].__setitem__("hash_unchanged", True),
            "massflow_failed_open_mutates_msmcp_sqlite",
        ),
        (
            lambda value: value["sqlite"]["msmcp_probe"]["readonly_open"].__setitem__(
                "hash_unchanged", False
            ),
            "msmcp_sqlite_readonly_and_sidecar_free",
        ),
        (
            lambda value: value["runtime"]["massflow"].__setitem__("peak_rss_bytes", 0),
            "runtime_measurements_complete",
        ),
    ],
)
def test_drift_is_detected_without_mutating_observations(
    mutate: Any, failed_check: str
) -> None:
    namespace = _namespace()
    observations = _observations()
    mutate(observations)
    before = copy.deepcopy(observations)
    checks = namespace["evaluate_observations"](observations)
    assert not checks[failed_check]
    assert not all(checks.values())
    assert observations == before


def test_child_output_requires_exactly_one_structured_result() -> None:
    namespace = _namespace()
    payload, other_lines = namespace["_parse_child_output"](
        'diagnostic\nCOMPAT_JSON={"ok": true}\n'
    )
    assert payload == {"ok": True}
    assert other_lines == 1
    with pytest.raises(RuntimeError, match="exactly one"):
        namespace["_parse_child_output"]("no structured result\n")
    with pytest.raises(RuntimeError, match="exactly one"):
        namespace["_parse_child_output"]("COMPAT_JSON={}\nCOMPAT_JSON={}\n")


def test_scrub_removes_nested_absolute_paths() -> None:
    namespace = _namespace()
    value = {"items": ["/tmp/scratch/a", {"note": "/repo/b"}]}
    scrubbed = namespace["_scrub"](
        value, [("/tmp/scratch", "<scratch>"), ("/repo", "<root>")]
    )
    assert scrubbed == {"items": ["<scratch>/a", {"note": "<root>/b"}]}
