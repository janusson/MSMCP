"""Executable compatibility evidence for MSMCP and analytical MassFlow.

The probe runs each project in its own synced ``.venv`` and compares outputs on
the pinned OpenMS mzML fixtures, plus explicitly synthetic boundary, schema and
runtime probes.  It is read-only with respect to the pinned fixtures and never
installs dependencies or contacts the network.

``all_characterization_checks_passed`` means the recorded behavioural
differences below were reproduced.  It is not a compatibility verdict, a
scientific validation, or a performance guarantee.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

CHILD = Path(__file__).with_name("massflow_compat_child.py")
MARKER = "COMPAT_JSON="
PINNED_FIXTURES = ("let7.mzML", "yeast.mzML", "sparse-conversion.mzML")
EXPECTED_MSMCP_COUNTS = {
    "let7.mzML": 1,
    "yeast.mzML": 3,
    "sparse-conversion.mzML": 8,
}
EXPECTED_MASSFLOW_COUNTS = {
    "let7.mzML": 1,
    "yeast.mzML": 3,
    "sparse-conversion.mzML": 0,
}
EXPECTED_MSMCP_NATIVE_IDS = {
    "let7.mzML": ["controllerType=0 controllerNumber=1 scan=88"],
    "yeast.mzML": ["spectrum=0", "spectrum=1", "spectrum=2"],
    "sparse-conversion.mzML": [f"index={index}" for index in range(8)],
}

SYNTHETIC_MGF = """BEGIN IONS
TITLE=synthetic-compat-boundary
PEPMASS=200.1
MSLEVEL=2
100 10
150 20
END IONS
"""
SYNTHETIC_SIMPLE_MSP = """Name: Alpha
Formula: C10H16
PrecursorMZ: 200.1
Ion_mode: P
Num Peaks: 2
100 10
150 20

Name: Beta
Formula: C8H10N4O2
PrecursorMZ: 300.2
Ion_mode: P
Num Peaks: 2
120 5
180 15
"""
SYNTHETIC_COMMENTED_MSP = """# synthetic comment header
Name: Alpha
PrecursorMZ: 200.1
Num Peaks: 2
100 10
150 20

"""
SYNTHETIC_MALFORMED_MSP = """Name: Alpha
PrecursorMZ: 200.1
Num Peaks: 2
not-a-peak
150 20

"""
SYNTHETIC_MALFORMED_MGF = """BEGIN IONS
PEPMASS=200.1
not a peak
END IONS
"""


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _parse_child_output(stdout: str) -> tuple[dict[str, Any], int]:
    records = [line for line in stdout.splitlines() if line.startswith(MARKER)]
    if len(records) != 1:
        raise RuntimeError(
            f"Expected exactly one structured child result, got {len(records)}"
        )
    payload = json.loads(records[0][len(MARKER) :])
    if not isinstance(payload, dict):
        raise RuntimeError("Child result is not a JSON object")
    other_lines = sum(not line.startswith(MARKER) for line in stdout.splitlines())
    return payload, other_lines


def _scrub(value: Any, replacements: list[tuple[str, str]]) -> Any:
    if isinstance(value, str):
        for old, new in replacements:
            value = value.replace(old, new)
        return value
    if isinstance(value, list):
        return [_scrub(item, replacements) for item in value]
    if isinstance(value, dict):
        return {str(key): _scrub(item, replacements) for key, item in value.items()}
    return value


def _run_child(
    root: Path,
    request: dict[str, Any],
    scratch: Path,
    counter: list[int],
    *,
    timeout: int = 180,
) -> dict[str, Any]:
    counter[0] += 1
    request_path = scratch / f"request-{counter[0]}.json"
    request_path.write_text(json.dumps(request), encoding="utf-8")
    python = root / ".venv" / "bin" / "python"
    if not python.exists():
        raise RuntimeError(f"Missing synced environment interpreter: {python}")
    completed = subprocess.run(
        [str(python), str(CHILD), "--request", str(request_path)],
        cwd=scratch,
        env={**os.environ, "PYTHONPATH": str(root / "src")},
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(
            f"Child probe failed in {root} (exit {completed.returncode}): "
            f"{completed.stderr[-1000:]}"
        )
    payload, other_lines = _parse_child_output(completed.stdout)
    payload["child_stdout_other_lines"] = other_lines
    return payload


def _source_fingerprints(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(root)): _sha256_file(path)
        for path in sorted((root / "src").rglob("*.py"))
        if "__pycache__" not in path.parts
    }


def _git_head(root: Path) -> str | None:
    completed = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    head = completed.stdout.strip()
    return head or None


def _write_synthetic_fixtures(scratch: Path) -> dict[str, str]:
    allowed = scratch / "allowed"
    allowed.mkdir(parents=True, exist_ok=True)
    outside_mgf = scratch / "outside.mgf"
    inside_mgf = allowed / "inside.mgf"
    outside_mgf.write_text(SYNTHETIC_MGF, encoding="utf-8")
    inside_mgf.write_text(SYNTHETIC_MGF, encoding="utf-8")
    symlink_mgf = allowed / "link.mgf"
    if symlink_mgf.exists() or symlink_mgf.is_symlink():
        symlink_mgf.unlink()
    symlink_mgf.symlink_to(outside_mgf)
    oversize_mgf = allowed / "oversize.mgf"
    oversize_mgf.write_text(SYNTHETIC_MGF, encoding="utf-8")
    malformed_mgf = allowed / "malformed.mgf"
    malformed_mgf.write_text(SYNTHETIC_MALFORMED_MGF, encoding="utf-8")
    truncated_mzml = allowed / "truncated.mzML"
    truncated_mzml.write_text("<mzML><not-closed>", encoding="utf-8")
    commented_msp = allowed / "commented.msp"
    commented_msp.write_text(SYNTHETIC_COMMENTED_MSP, encoding="utf-8")
    malformed_msp = allowed / "malformed.msp"
    malformed_msp.write_text(SYNTHETIC_MALFORMED_MSP, encoding="utf-8")
    outside_msp = scratch / "outside_library.msp"
    outside_msp.write_text(SYNTHETIC_SIMPLE_MSP, encoding="utf-8")
    simple_msp = allowed / "simple.msp"
    simple_msp.write_text(SYNTHETIC_SIMPLE_MSP, encoding="utf-8")
    return {
        "allowed_root": str(allowed),
        "outside_mgf": str(outside_mgf),
        "inside_mgf": str(inside_mgf),
        "symlink_mgf": str(symlink_mgf),
        "oversize_mgf": str(oversize_mgf),
        "malformed_mgf": str(malformed_mgf),
        "truncated_mzml": str(truncated_mzml),
        "commented_msp": str(commented_msp),
        "malformed_msp": str(malformed_msp),
        "outside_msp": str(outside_msp),
        "simple_msp": str(simple_msp),
    }


def _fixture_files(msmcp_root: Path) -> list[dict[str, str]]:
    fixtures_dir = msmcp_root / "tests" / "data" / "acquisition"
    return [
        {"name": name, "path": str((fixtures_dir / name).resolve())}
        for name in PINNED_FIXTURES
    ]


def _file_rows(result: dict[str, Any], name: str) -> list[dict[str, Any]]:
    entry = result.get("files", {}).get(name, {})
    rows = entry.get("rows", [])
    return rows if isinstance(rows, list) else []


def _error_type(value: Any) -> str | None:
    if isinstance(value, dict):
        error_type = value.get("type")
        return str(error_type) if error_type is not None else None
    return None


def _build_observations(
    *,
    msmcp_read: dict[str, Any],
    massflow_read: dict[str, Any],
    fixture_hashes: dict[str, dict[str, str]],
    msmcp_boundary: dict[str, Any],
    massflow_boundary: dict[str, Any],
    msmcp_build: dict[str, Any],
    massflow_build: dict[str, Any],
    msmcp_probe: dict[str, Any],
    massflow_probe: dict[str, Any],
    msmcp_runtime: dict[str, Any],
    massflow_runtime: dict[str, Any],
) -> dict[str, Any]:
    msmcp_counts = {name: len(_file_rows(msmcp_read, name)) for name in PINNED_FIXTURES}
    massflow_counts = {
        name: len(_file_rows(massflow_read, name)) for name in PINNED_FIXTURES
    }
    msmcp_native_ids = {
        name: [row.get("native_id") for row in _file_rows(msmcp_read, name)]
        for name in PINNED_FIXTURES
    }
    massflow_native_ids = {
        name: [row.get("native_id") for row in _file_rows(massflow_read, name)]
        for name in PINNED_FIXTURES
    }
    shared_arrays_equal = True
    shared_tic_equal = True
    shared_precursors_equal = True
    for name in PINNED_FIXTURES:
        msmcp_ms2 = [
            row for row in _file_rows(msmcp_read, name) if row.get("ms_level") == 2
        ]
        massflow_rows = _file_rows(massflow_read, name)
        if len(msmcp_ms2) != len(massflow_rows):
            shared_arrays_equal = False
            shared_tic_equal = False
            shared_precursors_equal = False
            continue
        for left, right in zip(msmcp_ms2, massflow_rows, strict=True):
            if (
                left.get("mz_sha256"),
                left.get("intensity_sha256"),
                left.get("n_peaks"),
            ) != (
                right.get("mz_sha256"),
                right.get("intensity_sha256"),
                right.get("n_peaks"),
            ):
                shared_arrays_equal = False
            if left.get("tic") != right.get("tic"):
                shared_tic_equal = False
            right_polarity = (
                str(right.get("ionmode")).lower() if right.get("ionmode") else None
            )
            if (
                left.get("precursor_mz"),
                left.get("charge"),
                left.get("polarity"),
            ) != (
                right.get("precursor_mz"),
                right.get("charge"),
                right_polarity,
            ):
                shared_precursors_equal = False

    msmcp_rows = [
        row for name in PINNED_FIXTURES for row in _file_rows(msmcp_read, name)
    ]
    massflow_rows = [
        row for name in PINNED_FIXTURES for row in _file_rows(massflow_read, name)
    ]
    msmcp_retention_minutes_complete = all(
        isinstance(row.get("retention_time_min"), (int, float))
        and not isinstance(row.get("retention_time_min"), bool)
        and row.get("retention_time_source_unit_name") == "second"
        for row in msmcp_rows
    )
    massflow_retention_normalized = bool(massflow_rows) and all(
        isinstance(row.get("retention_time_raw"), (int, float))
        and not isinstance(row.get("retention_time_raw"), bool)
        for row in massflow_rows
    )
    massflow_scan_start_time_present = bool(massflow_rows) and all(
        isinstance(row.get("scan_start_time_raw"), list) for row in massflow_rows
    )
    msmcp_acquisition_context_present = bool(msmcp_rows) and all(
        isinstance(row.get("acquisition"), dict) and bool(row.get("acquisition"))
        for row in msmcp_rows
    )
    activation_keys = {
        "isolation_window",
        "collision_energy",
        "normalized_collision_energy",
        "instrument",
        "activation",
    }
    massflow_acquisition_context_present = any(
        activation_keys.intersection(row.get("metadata_keys", []))
        for row in massflow_rows
    )
    msmcp_backends = {
        name: msmcp_read.get("files", {}).get(name, {}).get("backend")
        for name in PINNED_FIXTURES
    }
    massflow_backends = {
        name: massflow_read.get("files", {}).get(name, {}).get("backend")
        for name in PINNED_FIXTURES
    }
    source_digests_match = all(
        msmcp_read.get("files", {}).get(name, {}).get("provenance_digest")
        == f"sha256:{fixture_hashes[name]['before']}"
        and msmcp_read.get("files", {}).get(name, {}).get("source_sha256")
        == fixture_hashes[name]["before"]
        and massflow_read.get("files", {}).get(name, {}).get("source_sha256")
        == fixture_hashes[name]["before"]
        for name in PINNED_FIXTURES
    )
    inputs_unchanged = all(
        fixture_hashes[name]["before"] == fixture_hashes[name]["after"]
        for name in PINNED_FIXTURES
    )
    dtypes_float64 = all(
        row.get("mz_dtype") == "float64" and row.get("intensity_dtype") == "float64"
        for row in msmcp_rows + massflow_rows
    )
    msmcp_arrays_immutable = bool(msmcp_rows) and all(
        row.get("arrays_writeable") is False for row in msmcp_rows
    )
    massflow_arrays_writeable = [
        bool(row.get("arrays_writeable")) for row in massflow_rows
    ]

    def case_summary(raw: dict[str, Any]) -> dict[str, Any]:
        return {
            "ok": raw.get("ok"),
            "n_spectra": raw.get("n_spectra"),
            "error_type": _error_type(raw.get("error")) or raw.get("type"),
            "rejections": raw.get("rejections", []),
        }

    boundary = {
        "msmcp": {
            key: case_summary(msmcp_boundary.get(key, {}))
            for key in (
                "outside_root",
                "symlink_escape",
                "oversize",
                "malformed_mgf",
                "truncated_mzml",
                "commented_msp",
                "malformed_msp",
                "library_outside_root",
            )
        },
        "massflow": {
            key: case_summary(massflow_boundary.get(key, {}))
            for key in (
                "outside_root",
                "symlink_escape",
                "oversize",
                "malformed_mgf",
                "truncated_mzml",
                "commented_msp",
                "malformed_msp",
                "library_outside_root",
            )
        },
        "msmcp_resolve_source_parameters": msmcp_boundary.get(
            "resolve_source_parameters", []
        ),
        "massflow_load_spectra_parameters": massflow_boundary.get(
            "load_spectra_parameters", []
        ),
    }

    sqlite = {
        "msmcp_build": {
            "describe": msmcp_build.get("describe"),
            "rows": msmcp_build.get("rows"),
            "schema": msmcp_build.get("schema"),
        },
        "massflow_build": {
            "added": massflow_build.get("added"),
            "roundtrip": massflow_build.get("roundtrip"),
            "rejections": massflow_build.get("rejections"),
            "schema": massflow_build.get("schema"),
        },
        "msmcp_probe": msmcp_probe,
        "massflow_probe": massflow_probe,
    }

    return {
        "msmcp_counts": msmcp_counts,
        "massflow_counts": massflow_counts,
        "msmcp_native_ids": msmcp_native_ids,
        "massflow_native_ids": massflow_native_ids,
        "shared_ms2_arrays_equal": shared_arrays_equal,
        "shared_ms2_tic_equal": shared_tic_equal,
        "shared_ms2_precursors_equal": shared_precursors_equal,
        "msmcp_retention_minutes_complete": msmcp_retention_minutes_complete,
        "massflow_retention_normalized": massflow_retention_normalized,
        "massflow_scan_start_time_present": massflow_scan_start_time_present,
        "msmcp_acquisition_context_present": msmcp_acquisition_context_present,
        "massflow_acquisition_context_present": (massflow_acquisition_context_present),
        "msmcp_backends": msmcp_backends,
        "massflow_backends": massflow_backends,
        "source_digests_match": source_digests_match,
        "inputs_unchanged": inputs_unchanged,
        "dtypes_float64": dtypes_float64,
        "msmcp_arrays_immutable": msmcp_arrays_immutable,
        "massflow_arrays_writeable": massflow_arrays_writeable,
        "boundary": boundary,
        "sqlite": sqlite,
        "runtime": {
            "msmcp": msmcp_runtime,
            "massflow": massflow_runtime,
        },
    }


def _case_error_type(value: dict[str, Any]) -> Any:
    return value.get("error_type") or value.get("type")


def evaluate_observations(observations: dict[str, Any]) -> dict[str, bool]:
    """Evaluate reproduced characterisations from normalised observations."""
    boundary = observations.get("boundary", {})
    msmcp_boundary = boundary.get("msmcp", {})
    massflow_boundary = boundary.get("massflow", {})
    sqlite = observations.get("sqlite", {})
    msmcp_probe = sqlite.get("msmcp_probe", {})
    massflow_probe = sqlite.get("massflow_probe", {})
    msmcp_build = sqlite.get("msmcp_build", {})
    massflow_build = sqlite.get("massflow_build", {})
    runtime = observations.get("runtime", {})
    msmcp_runtime = runtime.get("msmcp", {})
    massflow_runtime = runtime.get("massflow", {})

    msmcp_boundary_ok = all(
        msmcp_boundary.get(key, {}).get("ok") is False
        and msmcp_boundary.get(key, {}).get("error_type") == expected
        for key, expected in {
            "outside_root": "PathEscapeError",
            "symlink_escape": "PathEscapeError",
            "oversize": "FileSizeExceededError",
            "malformed_mgf": "MalformedFileError",
            "truncated_mzml": "MalformedFileError",
            "library_outside_root": "PathEscapeError",
        }.items()
    )
    massflow_policy_params = [
        str(name).lower()
        for name in boundary.get("massflow_load_spectra_parameters", [])
    ]
    massflow_no_policy = not any(
        token in name
        for name in massflow_policy_params
        for token in ("policy", "security", "root", "max_file_size", "limit")
    )
    massflow_readonly_params = [
        str(name).lower()
        for name in boundary.get("msmcp_resolve_source_parameters", [])
    ]
    msmcp_has_policy_param = "policy" in massflow_readonly_params

    upgrade = massflow_probe.get("provenance_upgrade_on_open", {})
    readonly_upgrade = massflow_probe.get("readonly_provenance_upgrade_open", {})
    missing_store = massflow_probe.get("missing_store_creates_file", {})
    msmcp_other = msmcp_probe.get("massflow_schema_store", {})
    massflow_other = massflow_probe.get("msmcp_schema_store", {})
    msmcp_readonly = msmcp_probe.get("readonly_open", {})
    msmcp_sidecar = msmcp_probe.get("sidecar_rejection", {})
    massflow_warm = massflow_probe.get("warm_readonly_open", {})

    msmcp_own_store_ok = msmcp_probe.get("own_store", {}).get(
        "ok"
    ) is True and msmcp_probe.get("own_store", {}).get("n_spectra") == msmcp_build.get(
        "describe", {}
    ).get("n_spectra")
    massflow_own_store_ok = (
        massflow_build.get("added") == 2
        and len(massflow_build.get("roundtrip", [])) == 2
        and massflow_build.get("rejections") == []
    )
    runtime_complete = all(
        isinstance(side.get("files"), dict)
        and isinstance(side.get("peak_rss_bytes"), (int, float))
        and side.get("peak_rss_bytes", 0) > 0
        and all(
            isinstance(entry.get("median_ms"), (int, float))
            and entry.get("median_ms", 0) > 0
            for entry in side.get("files", {}).values()
        )
        for side in (msmcp_runtime, massflow_runtime)
    )
    return {
        "msmcp_preserves_pinned_scan_counts": observations.get("msmcp_counts")
        == EXPECTED_MSMCP_COUNTS,
        "msmcp_preserves_native_ids_and_order": observations.get("msmcp_native_ids")
        == EXPECTED_MSMCP_NATIVE_IDS,
        "massflow_returns_only_ms2_scans": observations.get("massflow_counts")
        == EXPECTED_MASSFLOW_COUNTS,
        "shared_ms2_peak_arrays_match": observations.get("shared_ms2_arrays_equal")
        is True,
        "shared_ms2_tic_match": observations.get("shared_ms2_tic_equal") is True,
        "shared_ms2_precursors_charge_polarity_match": observations.get(
            "shared_ms2_precursors_equal"
        )
        is True,
        "msmcp_retention_times_normalized_minutes": observations.get(
            "msmcp_retention_minutes_complete"
        )
        is True,
        "massflow_retention_time_not_normalized": (
            observations.get("massflow_retention_normalized") is False
            and observations.get("massflow_scan_start_time_present") is True
        ),
        "msmcp_has_acquisition_context": observations.get(
            "msmcp_acquisition_context_present"
        )
        is True,
        "massflow_omits_acquisition_context": observations.get(
            "massflow_acquisition_context_present"
        )
        is False,
        "backend_identity_and_source_digests_recorded": (
            observations.get("msmcp_backends")
            == {name: "msmcp.mzml" for name in PINNED_FIXTURES}
            and observations.get("massflow_backends")
            == {name: "MassFlow.io.load_spectra" for name in PINNED_FIXTURES}
            and observations.get("source_digests_match") is True
        ),
        "inputs_unchanged": observations.get("inputs_unchanged") is True,
        "dtypes_float64_both": observations.get("dtypes_float64") is True,
        "msmcp_arrays_immutable": observations.get("msmcp_arrays_immutable") is True,
        "msmcp_enforces_root_symlink_and_size_policy": (
            msmcp_boundary_ok and msmcp_has_policy_param
        ),
        "msmcp_reads_commented_msp_and_rejects_malformed_msp": (
            msmcp_boundary.get("commented_msp", {}).get("ok") is True
            and msmcp_boundary.get("commented_msp", {}).get("n_spectra") == 1
            and msmcp_boundary.get("malformed_msp", {}).get("ok") is False
            and msmcp_boundary.get("malformed_msp", {}).get("error_type")
            == "MalformedFileError"
        ),
        "massflow_load_api_has_no_security_policy": massflow_no_policy,
        "massflow_accepts_outside_symlink_and_oversize": (
            massflow_boundary.get("outside_root", {}).get("ok") is True
            and massflow_boundary.get("outside_root", {}).get("n_spectra") == 1
            and massflow_boundary.get("symlink_escape", {}).get("ok") is True
            and massflow_boundary.get("symlink_escape", {}).get("n_spectra") == 1
            and massflow_boundary.get("oversize", {}).get("ok") is True
            and massflow_boundary.get("oversize", {}).get("n_spectra") == 1
            and massflow_boundary.get("library_outside_root", {}).get("ok") is True
        ),
        "massflow_malformed_behavior_characterized": (
            massflow_boundary.get("malformed_mgf", {}).get("ok") is False
            and massflow_boundary.get("malformed_mgf", {}).get("error_type")
            != "MalformedFileError"
            and massflow_boundary.get("truncated_mzml", {}).get("ok") is False
            and massflow_boundary.get("truncated_mzml", {}).get("error_type")
            != "MalformedFileError"
            and massflow_boundary.get("malformed_msp", {}).get("ok") is True
            and massflow_boundary.get("malformed_msp", {}).get("n_spectra") == 0
            and massflow_boundary.get("malformed_msp", {}).get("rejections") == []
        ),
        "massflow_crashes_on_commented_msp": (
            massflow_boundary.get("commented_msp", {}).get("ok") is False
            and massflow_boundary.get("commented_msp", {}).get("error_type")
            not in (None, "MalformedFileError")
        ),
        "msmcp_sqlite_store_round_trip": (
            msmcp_own_store_ok
            and msmcp_build.get("describe", {}).get("n_spectra") == 2
            and len(msmcp_build.get("rows", [])) == 2
        ),
        "massflow_sqlite_store_round_trip": massflow_own_store_ok,
        "msmcp_rejects_massflow_sqlite_without_mutation": (
            msmcp_other.get("ok") is False
            and _case_error_type(msmcp_other) == "MalformedFileError"
            and msmcp_other.get("hash_unchanged") is True
        ),
        "massflow_failed_open_mutates_msmcp_sqlite": (
            massflow_other.get("ok") is False
            and _case_error_type(massflow_other) == "OperationalError"
            and massflow_other.get("hash_unchanged") is False
            and "triage_flags"
            in massflow_other.get("schema_after", {})
            .get("columns", {})
            .get("spectra", [])
        ),
        "msmcp_sqlite_readonly_and_sidecar_free": (
            msmcp_readonly.get("ok") is True
            and msmcp_readonly.get("hash_unchanged") is True
            and msmcp_sidecar.get("ok") is False
            and _case_error_type(msmcp_sidecar) == "MalformedFileError"
        ),
        "massflow_sqlite_readonly_upgrade_not_supported": (
            upgrade.get("ok") is True
            and upgrade.get("hash_changed") is True
            and "library_builds" in upgrade.get("tables_after", [])
            and readonly_upgrade.get("ok") is False
            and _case_error_type(readonly_upgrade) == "OperationalError"
            and readonly_upgrade.get("hash_unchanged") is True
        ),
        "massflow_missing_store_is_created": (
            missing_store.get("ok") is True
            and missing_store.get("created") is True
            and missing_store.get("n_spectra") == 0
            and isinstance(missing_store.get("size_bytes"), int)
            and missing_store.get("size_bytes", 0) > 0
        ),
        "massflow_warm_readonly_store_open_characterized": (
            massflow_warm.get("ok") is True
            and massflow_warm.get("hash_unchanged") is True
        ),
        "runtime_measurements_complete": runtime_complete,
    }


def run_probe(
    msmcp_root: Path,
    massflow_root: Path,
    *,
    repeats: int = 20,
    massflow_head_override: str | None = None,
) -> dict[str, Any]:
    msmcp_root = msmcp_root.resolve()
    massflow_root = massflow_root.resolve()
    fixtures = _fixture_files(msmcp_root)
    fixture_hashes = {
        item["name"]: {"before": _sha256_file(Path(item["path"]))} for item in fixtures
    }
    with tempfile.TemporaryDirectory(prefix="msmcp-massflow-compat-") as directory:
        scratch = Path(directory).resolve()
        paths = _write_synthetic_fixtures(scratch)
        counter = [0]

        msmcp_read = _run_child(
            msmcp_root,
            {
                "project": "msmcp",
                "operation": "read_spectra",
                "root": str(msmcp_root),
                "files": fixtures,
            },
            scratch,
            counter,
        )
        massflow_read = _run_child(
            massflow_root,
            {
                "project": "massflow",
                "operation": "read_spectra",
                "root": str(massflow_root),
                "files": fixtures,
            },
            scratch,
            counter,
        )
        for item in fixtures:
            fixture_hashes[item["name"]]["after"] = _sha256_file(Path(item["path"]))

        msmcp_boundary = _run_child(
            msmcp_root,
            {
                "project": "msmcp",
                "operation": "boundary",
                "root": str(msmcp_root),
                "paths": paths,
                "size_limit_bytes": 10,
            },
            scratch,
            counter,
        )
        massflow_boundary = _run_child(
            massflow_root,
            {
                "project": "massflow",
                "operation": "boundary",
                "root": str(massflow_root),
                "paths": paths,
                "size_limit_bytes": 10,
            },
            scratch,
            counter,
        )

        msmcp_store = scratch / "msmcp_store.sqlite"
        massflow_store = scratch / "massflow_store.sqlite"
        msmcp_build = _run_child(
            msmcp_root,
            {
                "project": "msmcp",
                "operation": "build_sqlite",
                "root": str(msmcp_root),
                "simple_msp": paths["simple_msp"],
                "store_path": str(msmcp_store),
            },
            scratch,
            counter,
        )
        massflow_build = _run_child(
            massflow_root,
            {
                "project": "massflow",
                "operation": "build_sqlite",
                "root": str(massflow_root),
                "simple_msp": paths["simple_msp"],
                "store_path": str(massflow_store),
            },
            scratch,
            counter,
        )
        msmcp_store_probe = scratch / "msmcp_store_probe.sqlite"
        shutil.copyfile(msmcp_store, msmcp_store_probe)
        massflow_store_probe = scratch / "massflow_store_probe.sqlite"
        shutil.copyfile(massflow_store, massflow_store_probe)
        msmcp_probe = _run_child(
            msmcp_root,
            {
                "project": "msmcp",
                "operation": "probe_sqlite",
                "root": str(msmcp_root),
                "own_store": str(msmcp_store_probe),
                "other_store": str(massflow_store_probe),
                "probe_root": str(scratch / "probe_msmcp"),
            },
            scratch,
            counter,
        )
        massflow_probe = _run_child(
            massflow_root,
            {
                "project": "massflow",
                "operation": "probe_sqlite",
                "root": str(massflow_root),
                "own_store": str(massflow_store_probe),
                "other_store": str(msmcp_store_probe),
                "probe_root": str(scratch / "probe_massflow"),
            },
            scratch,
            counter,
        )
        msmcp_runtime = _run_child(
            msmcp_root,
            {
                "project": "msmcp",
                "operation": "runtime",
                "root": str(msmcp_root),
                "files": fixtures,
                "repeats": repeats,
            },
            scratch,
            counter,
        )
        massflow_runtime = _run_child(
            massflow_root,
            {
                "project": "massflow",
                "operation": "runtime",
                "root": str(massflow_root),
                "files": fixtures,
                "repeats": repeats,
            },
            scratch,
            counter,
        )

    observations = _build_observations(
        msmcp_read=msmcp_read,
        massflow_read=massflow_read,
        fixture_hashes=fixture_hashes,
        msmcp_boundary=msmcp_boundary,
        massflow_boundary=massflow_boundary,
        msmcp_build=msmcp_build,
        massflow_build=massflow_build,
        msmcp_probe=msmcp_probe,
        massflow_probe=massflow_probe,
        msmcp_runtime=msmcp_runtime,
        massflow_runtime=massflow_runtime,
    )
    checks = evaluate_observations(observations)
    evidence: dict[str, Any] = {
        "input": (
            "Pinned OpenMS mzML fixtures plus synthetic boundary, malformed-input, "
            "SQLite schema and runtime probes; not an identification, purity, "
            "significance or performance qualification."
        ),
        "references": {
            "msmcp": {
                "head": _git_head(msmcp_root),
                "source_fingerprints": _source_fingerprints(msmcp_root),
                "runtime_identity": msmcp_read.get("runtime_identity"),
            },
            "massflow": {
                "head": massflow_head_override or _git_head(massflow_root),
                "head_source": (
                    "explicit --massflow-head for an exported commit archive"
                    if massflow_head_override
                    else "git rev-parse HEAD"
                ),
                "source_fingerprints": _source_fingerprints(massflow_root),
                "runtime_identity": massflow_read.get("runtime_identity"),
            },
        },
        "pinned_experimental": {
            "files": {
                item["name"]: {
                    "sha256_before": fixture_hashes[item["name"]]["before"],
                    "sha256_after": fixture_hashes[item["name"]]["after"],
                    "msmcp": msmcp_read.get("files", {}).get(item["name"]),
                    "massflow": massflow_read.get("files", {}).get(item["name"]),
                }
                for item in fixtures
            },
            "msmcp_backend_module_path": msmcp_read.get("backend_module_path"),
            "massflow_backend_module_path": massflow_read.get("backend_module_path"),
            "massflow_load_spectra_parameters": massflow_read.get(
                "load_spectra_parameters"
            ),
        },
        "boundary": {
            "msmcp": msmcp_boundary,
            "massflow": massflow_boundary,
        },
        "sqlite": {
            "msmcp_build": msmcp_build,
            "massflow_build": massflow_build,
            "msmcp_probe": msmcp_probe,
            "massflow_probe": massflow_probe,
        },
        "runtime": {
            "msmcp": msmcp_runtime,
            "massflow": massflow_runtime,
        },
        "observations": observations,
        "checks": checks,
        "all_characterization_checks_passed": all(checks.values()),
    }
    replacements = [
        (str(scratch), "<scratch>"),
        (str(msmcp_root), "<msmcp-root>"),
        (str(massflow_root), "<massflow-root>"),
    ]
    return _scrub(evidence, replacements)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--msmcp-root", required=True, type=Path)
    parser.add_argument("--massflow-root", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--repeats", type=int, default=20)
    parser.add_argument(
        "--massflow-head",
        default=None,
        help="Explicit analytical MassFlow commit when --massflow-root is an exported archive.",
    )
    args = parser.parse_args()
    evidence = run_probe(
        args.msmcp_root,
        args.massflow_root,
        repeats=args.repeats,
        massflow_head_override=args.massflow_head,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "checks": evidence["checks"],
                "all_characterization_checks_passed": evidence[
                    "all_characterization_checks_passed"
                ],
                "output": str(args.output),
            }
        )
    )
    if not evidence["all_characterization_checks_passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
