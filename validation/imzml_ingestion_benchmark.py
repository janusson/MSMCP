"""Reproducible synthetic imzML ingestion benchmark for MSMCP issue #3.

Run in an environment with the optional imaging extra installed, e.g.::

    PYTHONPATH=src python validation/imzml_ingestion_benchmark.py \
        --workdir /tmp/msmcp-imzml-bench --output validation/imzml-ingestion-benchmark.json

The script generates deterministic synthetic processed-mode imzML/ibd files
with pyimzml (from the imaging environment), then measures declarations,
lazy iteration, peak RSS, wall-clock cost and configured boundary failures in
fresh child processes.  It is a software/performance characterisation on
synthetic data, not a biological or instrument validation.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

MARKER = "BENCH_JSON="
ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SIZES: dict[str, dict[str, int]] = {
    "small": {"width": 32, "height": 32, "peaks": 50},
    "medium": {"width": 128, "height": 128, "peaks": 100},
    "large": {"width": 256, "height": 256, "peaks": 100},
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _peak_rss_bytes() -> int:
    import resource

    value = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    return value if sys.platform == "darwin" else value * 1024


def _machine_info() -> dict[str, Any]:
    info: dict[str, Any] = {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "python": platform.python_version(),
        "cpu_count": os.cpu_count(),
    }
    if sys.platform == "darwin":
        for key, command in (
            ("cpu_brand", ["sysctl", "-n", "machdep.cpu.brand_string"]),
            ("memory_bytes", ["sysctl", "-n", "hw.memsize"]),
        ):
            completed = subprocess.run(
                command, capture_output=True, text=True, check=False
            )
            if completed.returncode == 0:
                value = completed.stdout.strip()
                info[key] = (
                    int(value) if key == "memory_bytes" and value.isdigit() else value
                )
    return info


def _versions() -> dict[str, str]:
    import importlib.metadata as metadata

    names = (
        "msmcp",
        "massflow",
        "pyimzml",
        "numpy",
        "zarr",
        "pyteomics",
        "matchms",
    )
    versions: dict[str, str] = {}
    for name in names:
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            continue
    return versions


def generate_fixture(
    workdir: Path,
    name: str,
    *,
    width: int,
    height: int,
    peaks: int,
) -> dict[str, Any]:
    """Generate one deterministic processed-mode synthetic imzML acquisition."""
    import numpy as np
    from pyimzml.ImzMLWriter import ImzMLWriter  # type: ignore[import-not-found]

    workdir.mkdir(parents=True, exist_ok=True)
    base = workdir / name
    for suffix in (".imzML", ".ibd"):
        candidate = Path(str(base) + suffix)
        if candidate.exists():
            candidate.unlink()
    mz = np.linspace(100.0, 1000.0, peaks, dtype=np.float64)
    intensity = np.linspace(1.0, 100.0, peaks, dtype=np.float32) + (
        np.arange(peaks, dtype=np.float32) % 7
    )
    started = time.perf_counter()
    writer = ImzMLWriter(str(base), mode="processed")
    for y in range(1, height + 1):
        for x in range(1, width + 1):
            writer.addSpectrum(mz, intensity, (x, y, 1))
    writer.close()
    generation_seconds = time.perf_counter() - started
    header = Path(str(base) + ".imzML")
    ibd = Path(str(base) + ".ibd")
    return {
        "name": name,
        "width": width,
        "height": height,
        "peaks_per_pixel": peaks,
        "expected_pixels": width * height,
        "header_path": str(header),
        "ibd_path": str(ibd),
        "header_bytes": header.stat().st_size,
        "ibd_bytes": ibd.stat().st_size,
        "header_sha256": _sha256(header),
        "ibd_sha256": _sha256(ibd),
        "generation_seconds": generation_seconds,
        "synthetic": True,
    }


def _modify_external_lengths(
    header: Path, target: Path, *, zero_indices: set[int]
) -> None:
    """Copy an imzML header and set selected spectra's external array lengths to 0."""
    namespace = "http://psi.hupo.org/ms/mzml"
    ET.register_namespace("", namespace)
    ET.register_namespace("xsi", "http://www.w3.org/2001/XMLSchema-instance")
    tree = ET.parse(header)
    root = tree.getroot()
    spectra = root.findall(f".//{{{namespace}}}spectrum")
    for index in zero_indices:
        spectrum = spectra[index]
        for cv in spectrum.findall(f".//{{{namespace}}}cvParam"):
            if cv.get("accession") == "IMS:1000103":
                cv.set("value", "0")
    target.write_bytes(b"")
    tree.write(target, encoding="ISO-8859-1", xml_declaration=True)


def _boundary_cases(fixture: dict[str, Any], workdir: Path) -> dict[str, Any]:
    header = Path(fixture["header_path"])
    ibd = Path(fixture["ibd_path"])
    boundary_dir = workdir / f"{fixture['name']}-boundaries"
    if boundary_dir.exists():
        shutil.rmtree(boundary_dir)
    boundary_dir.mkdir(parents=True)

    missing_header = boundary_dir / "missing_ibd.imzML"
    shutil.copyfile(header, missing_header)

    truncated_header = boundary_dir / "truncated_ibd.imzML"
    truncated_ibd = boundary_dir / "truncated_ibd.ibd"
    shutil.copyfile(header, truncated_header)
    original_bytes = ibd.read_bytes()
    truncated_ibd.write_bytes(original_bytes[: max(1, len(original_bytes) // 100)])

    all_empty_header = boundary_dir / "all_empty.imzML"
    shutil.copyfile(ibd, boundary_dir / "all_empty.ibd")
    _modify_external_lengths(
        header,
        all_empty_header,
        zero_indices=set(range(fixture["expected_pixels"])),
    )

    mixed_empty_header = boundary_dir / "mixed_empty.imzML"
    shutil.copyfile(ibd, boundary_dir / "mixed_empty.ibd")
    _modify_external_lengths(header, mixed_empty_header, zero_indices={1})

    malformed_header = boundary_dir / "malformed.imzML"
    malformed_header.write_text("<mzML><not-closed>", encoding="utf-8")
    shutil.copyfile(ibd, boundary_dir / "malformed.ibd")

    oversize_ibd_header = boundary_dir / "oversize_ibd.imzML"
    oversize_ibd_payload = boundary_dir / "oversize_ibd.ibd"
    shutil.copyfile(header, oversize_ibd_header)
    shutil.copyfile(ibd, oversize_ibd_payload)
    padded_size = max(fixture["header_bytes"], fixture["ibd_bytes"]) + 1
    with oversize_ibd_payload.open("r+b") as handle:
        handle.truncate(padded_size)

    return {
        "missing_ibd": str(missing_header),
        "truncated_ibd": str(truncated_header),
        "all_empty": str(all_empty_header),
        "mixed_empty": str(mixed_empty_header),
        "malformed_header": str(malformed_header),
        "oversize_ibd": str(oversize_ibd_header),
        "working_header": str(header),
        "working_ibd": str(ibd),
        "header_bytes": fixture["header_bytes"],
        "ibd_bytes": fixture["ibd_bytes"],
        "oversize_ibd_bytes": padded_size,
        "expected_pixels": fixture["expected_pixels"],
        "width": fixture["width"],
        "height": fixture["height"],
    }


# ---------------------------------------------------------------------------
# Child process operations
# ---------------------------------------------------------------------------
def _child_measure(request: dict[str, Any]) -> dict[str, Any]:
    sys.path.insert(0, str(ROOT / "src"))
    logging.disable(logging.CRITICAL)
    from msmcp import ingest
    from msmcp.security import SecurityPolicy

    header = Path(request["header_path"])
    policy = SecurityPolicy(
        allowed_root=header.parent,
        max_file_size_bytes=request["max_file_size_bytes"],
        max_imzml_pixels=request["max_imzml_pixels"],
    )
    rss_before = _peak_rss_bytes()
    started = time.perf_counter()
    source = ingest.resolve_source(header, policy)
    resolve_ms = (time.perf_counter() - started) * 1000.0
    result: dict[str, Any] = {
        "operation": request["operation"],
        "resolve_ms": resolve_ms,
        "backend": source.backend,
        "format": source.format,
        "rss_before_bytes": rss_before,
    }
    operation = request["operation"]
    if operation == "count":
        started = time.perf_counter()
        count = source.declared_spectrum_count()
        elapsed = (time.perf_counter() - started) * 1000.0
        result.update(
            {
                "count": count,
                "elapsed_ms": elapsed,
                "peak_rss_bytes": _peak_rss_bytes(),
                "versions": _versions(),
            }
        )
        return result
    if operation in {"iterate_limit", "iterate_all"}:
        limit = request.get("limit") if operation == "iterate_limit" else None
        started = time.perf_counter()
        first_ms = None
        count = 0
        peaks_sum = 0
        tic_sum = 0.0
        empty = 0
        peaks_min: int | None = None
        peaks_max: int | None = None
        first_coordinate = None
        last_coordinate = None
        all_read_only = True
        for spectrum in source.iter_spectra():
            if count == 0:
                first_ms = (time.perf_counter() - started) * 1000.0
            count += 1
            n_peaks = int(spectrum.n_peaks)
            peaks_sum += n_peaks
            tic_sum += float(spectrum.tic)
            if n_peaks == 0:
                empty += 1
            peaks_min = n_peaks if peaks_min is None else min(peaks_min, n_peaks)
            peaks_max = n_peaks if peaks_max is None else max(peaks_max, n_peaks)
            if first_coordinate is None:
                first_coordinate = spectrum.coordinate
            last_coordinate = spectrum.coordinate
            all_read_only = (
                all_read_only
                and not spectrum.mz.flags.writeable
                and not spectrum.intensity.flags.writeable
            )
            if limit is not None and count >= limit:
                break
        elapsed = (time.perf_counter() - started) * 1000.0
        post_first_ms = (
            (elapsed - first_ms) / (count - 1)
            if first_ms is not None and count > 1
            else None
        )
        result.update(
            {
                "count": count,
                "limit": limit,
                "elapsed_ms": elapsed,
                "first_spectrum_ms": first_ms,
                "ms_per_spectrum": elapsed / count if count else None,
                "ms_per_spectrum_after_first": post_first_ms,
                "peaks_sum": peaks_sum,
                "tic_sum": tic_sum,
                "empty_spectra": empty,
                "peaks_min": peaks_min,
                "peaks_max": peaks_max,
                "first_coordinate": first_coordinate,
                "last_coordinate": last_coordinate,
                "arrays_read_only": all_read_only,
                "peak_rss_bytes": _peak_rss_bytes(),
                "versions": _versions(),
            }
        )
        return result
    raise ValueError(f"unsupported operation: {operation}")


def _error_result(fn: Any) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        value = fn()
    except BaseException as exc:
        return {
            "ok": False,
            "error_type": type(exc).__name__,
            "message": f"{type(exc).__name__}: {exc}"[:500],
            "elapsed_ms": (time.perf_counter() - started) * 1000.0,
        }
    return {
        "ok": True,
        "value": value
        if isinstance(value, (int, float, str, bool, type(None)))
        else None,
        "elapsed_ms": (time.perf_counter() - started) * 1000.0,
    }


def _child_boundaries(request: dict[str, Any]) -> dict[str, Any]:
    sys.path.insert(0, str(ROOT / "src"))
    logging.disable(logging.CRITICAL)
    from msmcp import ingest, massflow_io
    from msmcp.security import SecurityPolicy

    paths = request["paths"]
    working = Path(paths["working_header"])
    cases: dict[str, Any] = {}
    base_policy = SecurityPolicy(allowed_root=working.parent)
    cases["resolve_backend"] = {
        "backend": ingest.resolve_source(working, base_policy).backend,
        "format": ingest.resolve_source(working, base_policy).format,
    }
    cases["default_declared_count"] = _error_result(
        lambda: ingest.resolve_source(working, base_policy).declared_spectrum_count()
    )
    cases["oversize_header"] = _error_result(
        lambda: ingest.resolve_source(
            working,
            SecurityPolicy(
                allowed_root=working.parent,
                max_file_size_bytes=paths["header_bytes"] - 1,
            ),
        )
    )
    oversize_ibd_path = Path(paths["oversize_ibd"])
    cases["oversize_ibd"] = _error_result(
        lambda: ingest.resolve_source(
            oversize_ibd_path,
            SecurityPolicy(
                allowed_root=oversize_ibd_path.parent,
                max_file_size_bytes=max(paths["header_bytes"], paths["ibd_bytes"]),
            ),
        )
    )
    cases["pixel_ceiling"] = _error_result(
        lambda: ingest.resolve_source(
            working,
            SecurityPolicy(
                allowed_root=working.parent,
                max_imzml_pixels=paths["expected_pixels"] - 1,
            ),
        ).declared_spectrum_count()
    )
    cases["pixel_ceiling_within_limit"] = _error_result(
        lambda: ingest.resolve_source(
            working,
            SecurityPolicy(
                allowed_root=working.parent,
                max_imzml_pixels=paths["expected_pixels"],
            ),
        ).declared_spectrum_count()
    )
    cases["request_spectrum_count_cap"] = _error_result(
        lambda: ingest.resolve_source(
            working, SecurityPolicy(allowed_root=working.parent, max_spectra=1)
        ).declared_spectrum_count()
    )
    # The request-level cap is enforced by tools, not by declared count; confirm
    # the shared validator refuses a request above the configured cap.
    from msmcp.security import validate_spectrum_count

    cases["validate_request_cap_refusal"] = _error_result(
        lambda: validate_spectrum_count(
            paths["expected_pixels"],
            SecurityPolicy(allowed_root=working.parent, max_spectra=1),
        )
    )

    missing = Path(paths["missing_ibd"])
    cases["missing_ibd"] = _error_result(
        lambda: ingest.resolve_source(
            missing, SecurityPolicy(allowed_root=missing.parent)
        ).declared_spectrum_count()
    )
    truncated = Path(paths["truncated_ibd"])
    cases["truncated_ibd"] = _error_result(
        lambda: len(
            list(
                ingest.resolve_source(
                    truncated, SecurityPolicy(allowed_root=truncated.parent)
                ).iter_spectra()
            )
        )
    )
    all_empty = Path(paths["all_empty"])
    cases["all_empty"] = _error_result(
        lambda: len(
            list(
                ingest.resolve_source(
                    all_empty, SecurityPolicy(allowed_root=all_empty.parent)
                ).iter_spectra()
            )
        )
    )
    mixed = Path(paths["mixed_empty"])
    cases["mixed_empty"] = _error_result(
        lambda: len(
            list(
                ingest.resolve_source(
                    mixed, SecurityPolicy(allowed_root=mixed.parent)
                ).iter_spectra()
            )
        )
    )
    mixed_detail = list(
        ingest.resolve_source(
            mixed, SecurityPolicy(allowed_root=mixed.parent)
        ).iter_spectra()
    )
    cases["mixed_empty_detail"] = {
        "count": len(mixed_detail),
        "empty_spectra": sum(1 for spectrum in mixed_detail if spectrum.n_peaks == 0),
        "first_tic": float(mixed_detail[0].tic),
        "last_tic": float(mixed_detail[-1].tic),
        "first_coordinate": mixed_detail[0].coordinate,
        "last_coordinate": mixed_detail[-1].coordinate,
    }
    malformed = Path(paths["malformed_header"])
    cases["malformed_header"] = _error_result(
        lambda: ingest.resolve_source(
            malformed, SecurityPolicy(allowed_root=malformed.parent)
        ).declared_spectrum_count()
    )
    cases["massflow_version"] = massflow_io.massflow_version()
    cases["peak_rss_bytes"] = _peak_rss_bytes()
    return cases


def _run_child(request: dict[str, Any], python: str, workdir: Path) -> dict[str, Any]:
    request_path = workdir / f"request-{time.time_ns()}.json"
    request_path.write_text(json.dumps(request), encoding="utf-8")
    started = time.perf_counter()
    completed = subprocess.run(
        [python, str(Path(__file__).resolve()), "--child-request", str(request_path)],
        capture_output=True,
        text=True,
        timeout=900,
        check=False,
        cwd=workdir,
    )
    if completed.returncode != 0:
        raise RuntimeError(
            f"child failed in {python} (exit {completed.returncode}): "
            f"{completed.stderr[-1500:]}"
        )
    records = [
        line for line in completed.stdout.splitlines() if line.startswith(MARKER)
    ]
    if len(records) != 1:
        raise RuntimeError(
            f"expected one BENCH_JSON record, got {len(records)}; "
            f"stderr={completed.stderr[-500:]}"
        )
    payload = json.loads(records[0][len(MARKER) :])
    payload["wall_clock_ms"] = (time.perf_counter() - started) * 1000.0
    payload["stderr_other_lines"] = sum(
        1 for line in completed.stderr.splitlines() if line.strip()
    )
    request_path.unlink(missing_ok=True)
    return payload


def _evaluate(
    *,
    fixture: dict[str, Any],
    measurements: dict[str, Any],
    boundaries: dict[str, Any],
) -> dict[str, bool]:
    expected = fixture["expected_pixels"]
    count = measurements.get("count", {}).get("count")
    iterate_limit = measurements.get("iterate_limit", {})
    iterate_all = measurements.get("iterate_all", {})
    expected_total_peaks = expected * fixture["peaks_per_pixel"]
    return {
        "declared_count_matches_pixels": count == expected,
        "iterate_limit_reported_count": iterate_limit.get("count")
        == min(1000, expected),
        "iterate_limit_peak_arithmetic": iterate_limit.get("peaks_sum")
        == min(1000, expected) * fixture["peaks_per_pixel"],
        "iterate_limit_arrays_read_only": iterate_limit.get("arrays_read_only") is True,
        "iterate_limit_first_coordinate": iterate_limit.get("first_coordinate")
        == [1, 1, 1],
        "iterate_limit_last_coordinate": iterate_limit.get("last_coordinate")
        == [
            1 + (min(1000, expected) - 1) % fixture["width"],
            1 + (min(1000, expected) - 1) // fixture["width"],
            1,
        ]
        if min(1000, expected) >= 1
        else False,
        "iterate_all_count_matches": iterate_all.get("count") == expected,
        "iterate_all_peak_arithmetic": iterate_all.get("peaks_sum")
        == expected_total_peaks,
        "iterate_all_no_empty_pixels": iterate_all.get("empty_spectra") == 0,
        "iterate_all_arrays_read_only": iterate_all.get("arrays_read_only") is True,
        "iterate_all_last_coordinate": iterate_all.get("last_coordinate")
        == [fixture["width"], fixture["height"], 1],
        "iterate_all_tic_positive": isinstance(iterate_all.get("tic_sum"), (int, float))
        and iterate_all.get("tic_sum", 0) > 0,
        "oversize_header_refused": boundaries.get("oversize_header", {}).get("ok")
        is False
        and boundaries.get("oversize_header", {}).get("error_type")
        == "FileSizeExceededError",
        "oversize_ibd_refused": boundaries.get("oversize_ibd", {}).get("ok") is False
        and boundaries.get("oversize_ibd", {}).get("error_type")
        == "FileSizeExceededError",
        "pixel_ceiling_refused": boundaries.get("pixel_ceiling", {}).get("ok") is False
        and boundaries.get("pixel_ceiling", {}).get("error_type")
        == "SpectrumCountExceededError",
        "pixel_ceiling_within_limit_allows": boundaries.get(
            "pixel_ceiling_within_limit", {}
        ).get("value")
        == expected,
        "validate_request_cap_refused": boundaries.get(
            "validate_request_cap_refusal", {}
        ).get("error_type")
        == "SpectrumCountExceededError",
        "missing_ibd_refused": boundaries.get("missing_ibd", {}).get("error_type")
        == "InaccessiblePathError",
        "truncated_ibd_refused": boundaries.get("truncated_ibd", {}).get("error_type")
        == "MalformedFileError",
        "all_empty_refused": boundaries.get("all_empty", {}).get("error_type")
        == "MalformedFileError",
        "mixed_empty_pixel_preserved": boundaries.get("mixed_empty", {}).get("ok")
        is True
        and boundaries.get("mixed_empty", {}).get("value") == expected
        and boundaries.get("mixed_empty_detail", {}).get("empty_spectra") == 1,
        "malformed_header_refused": boundaries.get("malformed_header", {}).get(
            "error_type"
        )
        == "MalformedFileError",
        "backend_is_massflow_imzml": boundaries.get("resolve_backend", {}).get(
            "backend"
        )
        == "massflow.imzML",
    }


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


def run_benchmark(
    *,
    workdir: Path,
    sizes: dict[str, dict[str, int]],
    python: str,
) -> dict[str, Any]:
    workdir.mkdir(parents=True, exist_ok=True)
    fixtures: list[dict[str, Any]] = []
    case_results: dict[str, Any] = {}
    for name, spec in sizes.items():
        fixture = generate_fixture(
            workdir,
            name,
            width=spec["width"],
            height=spec["height"],
            peaks=spec["peaks"],
        )
        fixtures.append(fixture)
        measurements: dict[str, Any] = {}
        for operation, limit in (
            ("count", None),
            ("iterate_limit", 1000),
            ("iterate_all", None),
        ):
            request = {
                "operation": operation,
                "header_path": fixture["header_path"],
                "max_file_size_bytes": 500 * 1024 * 1024,
                "max_imzml_pixels": 262_144,
                "limit": limit,
            }
            measurements[operation] = _run_child(request, python, workdir)
        boundary_paths = _boundary_cases(fixture, workdir)
        boundaries = _run_child(
            {"operation": "boundaries", "paths": boundary_paths},
            python,
            workdir,
        )
        checks = _evaluate(
            fixture=fixture, measurements=measurements, boundaries=boundaries
        )
        case_results[name] = {
            "fixture": fixture,
            "measurements": measurements,
            "boundaries": boundaries,
            "checks": checks,
            "checks_passed": all(checks.values()),
        }
    report = {
        "schema": "msmcp.imzml_ingestion_benchmark.v1",
        "issue": 3,
        "purpose": "Reproducible synthetic imzML ingestion characterisation "
        "(software/performance only; not biological or instrument validation).",
        "environment": {
            "machine": _machine_info(),
            "versions": _versions(),
            "child_python": "<IMAGING_PYTHON>",
            "script_sha256": _sha256(Path(__file__)),
        },
        "synthetic_fixture_definition": sizes,
        "cases": case_results,
        "checks_passed": all(case["checks_passed"] for case in case_results.values()),
    }
    replacements = [
        (str(workdir.resolve()), "<BENCH_WORKDIR>"),
        (str(workdir), "<BENCH_WORKDIR>"),
        (str(Path(python).resolve()), "<IMAGING_PYTHON>"),
        (str(python), "<IMAGING_PYTHON>"),
    ]
    return _scrub(report, replacements)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--child-request", type=Path, default=None)
    parser.add_argument("--workdir", type=Path, default=None)
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "validation" / "imzml-ingestion-benchmark.json",
    )
    parser.add_argument(
        "--sizes",
        default="small,medium,large",
        help="Comma-separated subset of small,medium,large.",
    )
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--keep-workdir", action="store_true")
    args = parser.parse_args()
    if args.child_request is not None:
        request = json.loads(args.child_request.read_text(encoding="utf-8"))
        if request["operation"] == "boundaries":
            payload = _child_boundaries(request)
        else:
            payload = _child_measure(request)
        print(MARKER + json.dumps(payload, sort_keys=True))
        return
    selected = {
        name: DEFAULT_SIZES[name] for name in args.sizes.split(",") if name.strip()
    }
    temporary = None
    workdir = args.workdir
    if workdir is None:
        temporary = tempfile.TemporaryDirectory(prefix="msmcp-imzml-bench-")
        workdir = Path(temporary.name)
    try:
        report = run_benchmark(workdir=workdir, sizes=selected, python=args.python)
    finally:
        if temporary is not None:
            temporary.cleanup()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {"checks_passed": report["checks_passed"], "output": str(args.output)}
        )
    )
    if not report["checks_passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
