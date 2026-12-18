"""Child-side probes for the MassFlow interoperability harness.

Run by ``validation/massflow_compat_probe.py`` in each project's own
environment.  This module imports only the standard library at import time and
loads the project under test lazily, so the same file can execute under either
``.venv`` without exchanging dependencies.

The probes characterise software behaviour on pinned or synthetic inputs.
They do not establish compound identity, isolation purity, statistical
significance or instrument performance.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import importlib.metadata
import inspect
import json
import math
import platform
import resource
import sqlite3
import statistics
import sys
import time
from pathlib import Path
from typing import Any

MARKER = "COMPAT_JSON="


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if hasattr(value, "tolist"):
        try:
            return _json_safe(value.tolist())
        except Exception:
            pass
    return str(value)


def _error(exc: BaseException) -> dict[str, Any]:
    return {
        "type": type(exc).__name__,
        "message": f"{type(exc).__name__}: {exc}"[:500],
    }


def _module_path(module: Any, root: Path) -> str | None:
    file_name = getattr(module, "__file__", None)
    if not file_name:
        return None
    path = Path(file_name).resolve()
    try:
        return str(path.relative_to(root.resolve()))
    except ValueError:
        return path.name


def _runtime(project: str) -> dict[str, Any]:
    package_names = (
        ("msmcp", "numpy")
        if project == "msmcp"
        else (
            "massflow-msms",
            "massflow",
            "matchms",
            "pyteomics",
            "polars",
            "zarr",
            "numpy",
        )
    )
    packages: dict[str, str] = {}
    for name in package_names:
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            continue
    return {"python": platform.python_version(), "packages": packages}


def _rss_bytes(raw: int) -> int:
    # getrusage reports bytes on macOS and KiB on Linux.
    return int(raw) if sys.platform == "darwin" else int(raw) * 1024


def _array_summary(mz: Any, intensity: Any) -> dict[str, Any]:
    import numpy as np

    mz_array = np.asarray(mz, dtype=np.float64)
    intensity_array = np.asarray(intensity, dtype=np.float64)
    n_peaks = int(mz_array.size)
    mz_bytes = np.ascontiguousarray(mz_array, dtype="<f8").tobytes()
    intensity_bytes = np.ascontiguousarray(intensity_array, dtype="<f8").tobytes()
    return {
        "n_peaks": n_peaks,
        "mz_dtype": str(mz_array.dtype),
        "intensity_dtype": str(intensity_array.dtype),
        "mz_sha256": hashlib.sha256(mz_bytes).hexdigest(),
        "intensity_sha256": hashlib.sha256(intensity_bytes).hexdigest(),
        "tic": float(np.sum(intensity_array, dtype=np.float64)),
        "mz_min": float(mz_array.min()) if n_peaks else None,
        "mz_max": float(mz_array.max()) if n_peaks else None,
        "mz_sorted": (
            bool(np.all(mz_array[:-1] <= mz_array[1:])) if n_peaks > 1 else True
        ),
        "arrays_writeable": bool(
            mz_array.flags.writeable or intensity_array.flags.writeable
        ),
        "first_peaks": [
            [float(mz_array[i]), float(intensity_array[i])]
            for i in range(min(2, n_peaks))
        ],
        "last_peaks": [
            [float(mz_array[i]), float(intensity_array[i])]
            for i in range(max(0, n_peaks - 2), n_peaks)
        ],
    }


def _sqlite_schema(path: Path) -> dict[str, Any]:
    uri = f"{path.resolve().as_uri()}?mode=ro&immutable=1"
    connection = sqlite3.connect(uri, uri=True)
    try:
        tables = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            )
        ]
        columns = {
            table: [row[1] for row in connection.execute(f"PRAGMA table_info({table})")]
            for table in tables
        }
        definitions = [
            row[0]
            for row in connection.execute(
                "SELECT sql FROM sqlite_master "
                "WHERE sql IS NOT NULL ORDER BY type DESC, name"
            )
        ]
    except sqlite3.Error:
        connection.close()
        uri = str(path.resolve())
        connection = sqlite3.connect(f"file:{uri}?mode=ro", uri=True)
        try:
            tables = [
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
                )
            ]
            columns = {
                table: [
                    row[1] for row in connection.execute(f"PRAGMA table_info({table})")
                ]
                for table in tables
            }
            definitions = []
        finally:
            connection.close()
    else:
        connection.close()
    return {"tables": tables, "columns": columns, "definitions": definitions}


def _msmcp_read_spectra(request: dict[str, Any]) -> dict[str, Any]:
    import msmcp.ingest as ingest
    import msmcp.provenance as provenance
    from msmcp.security import SecurityPolicy

    root = Path(request["root"])
    files: dict[str, Any] = {}
    for item in request["files"]:
        name = item["name"]
        path = Path(item["path"]).resolve()
        entry: dict[str, Any] = {
            "source_sha256": _sha256_file(path),
            "path_name": name,
        }
        try:
            source = ingest.resolve_source(
                path, SecurityPolicy(allowed_root=path.parent)
            )
            rows: list[dict[str, Any]] = []
            for spectrum in source.iter_spectra():
                acquisition = (
                    spectrum.acquisition.to_dict()
                    if spectrum.acquisition is not None
                    else None
                )
                rows.append(
                    {
                        "index": spectrum.index,
                        "ms_level": spectrum.ms_level,
                        "native_id": spectrum.native_id,
                        "retention_time_min": spectrum.retention_time,
                        "retention_time_source_value": (
                            spectrum.retention_time_source_value
                        ),
                        "retention_time_source_unit_name": (
                            spectrum.retention_time_source_unit_name
                        ),
                        "precursor_mz": spectrum.precursor_mz,
                        "polarity": spectrum.polarity,
                        "charge": spectrum.charge,
                        "isolation_window": spectrum.isolation_window,
                        "representation": spectrum.representation,
                        "acquisition": _json_safe(acquisition),
                        **_array_summary(spectrum.mz, spectrum.intensity),
                    }
                )
            entry.update(
                {
                    "backend": source.backend,
                    "format": source.format,
                    "declared_spectrum_count": source.declared_spectrum_count(),
                    "provenance_digest": provenance.file_digest(path),
                    "rows": rows,
                }
            )
        except Exception as exc:
            entry["error"] = _error(exc)
        files[name] = entry
    return {
        "files": files,
        "backend_module_path": _module_path(ingest, root),
    }


def _massflow_read_spectra(request: dict[str, Any]) -> dict[str, Any]:
    io_module = importlib.import_module("MassFlow.io")
    root = Path(request["root"])
    files: dict[str, Any] = {}
    for item in request["files"]:
        name = item["name"]
        path = Path(item["path"]).resolve()
        rejections: list[str] = []
        entry: dict[str, Any] = {
            "source_sha256": _sha256_file(path),
            "path_name": name,
            "backend": "MassFlow.io.load_spectra",
        }
        try:
            rows: list[dict[str, Any]] = []
            for spectrum in io_module.load_spectra(
                path, rejection_reporter=rejections.append
            ):
                metadata = dict(spectrum.metadata)
                rows.append(
                    {
                        "source_index": metadata.get("massflow_source_index"),
                        "native_id": (
                            metadata.get("massflow_native_id") or metadata.get("id")
                        ),
                        "ms_level": metadata.get("ms_level"),
                        "title": metadata.get("title"),
                        "precursor_mz": metadata.get("precursor_mz"),
                        "charge": metadata.get("charge"),
                        "ionmode": metadata.get("ionmode"),
                        "retention_time_raw": _json_safe(
                            metadata.get("retention_time")
                        ),
                        "scan_start_time_raw": _json_safe(
                            metadata.get("scan_start_time")
                        ),
                        "metadata_keys": sorted(metadata),
                        "metadata": _json_safe(metadata),
                        **_array_summary(spectrum.peaks.mz, spectrum.peaks.intensities),
                    }
                )
            entry.update({"rows": rows, "rejections": list(rejections)})
        except Exception as exc:
            entry["error"] = _error(exc)
            entry["rejections"] = list(rejections)
        files[name] = entry
    return {
        "files": files,
        "backend_module_path": _module_path(io_module, root),
        "load_spectra_parameters": list(
            inspect.signature(io_module.load_spectra).parameters
        ),
    }


def _msmcp_boundary(request: dict[str, Any]) -> dict[str, Any]:
    from msmcp.ingest import resolve_source
    from msmcp.library import get_library_provider
    from msmcp.security import SecurityPolicy

    paths = request["paths"]
    root = Path(paths["allowed_root"])
    policy = SecurityPolicy(allowed_root=root)
    limit_policy = SecurityPolicy(
        allowed_root=root, max_file_size_bytes=int(request["size_limit_bytes"])
    )

    def ingestion_case(path_text: str, active_policy: SecurityPolicy) -> dict[str, Any]:
        try:
            source = resolve_source(path_text, active_policy)
            rows = list(source.iter_spectra())
            return {
                "ok": True,
                "n_spectra": len(rows),
                "backend": source.backend,
            }
        except Exception as exc:
            result = {"ok": False}
            result.update(_error(exc))
            return result

    def library_case(path_text: str, active_policy: SecurityPolicy) -> dict[str, Any]:
        try:
            provider = get_library_provider(path_text, active_policy)
            info = provider.describe()
            rows = [item for chunk in provider.iter_spectra() for item in chunk]
            return {
                "ok": True,
                "n_spectra": len(rows),
                "format": info.format,
                "provider": type(provider).__name__,
            }
        except Exception as exc:
            result = {"ok": False}
            result.update(_error(exc))
            return result

    return {
        "outside_root": ingestion_case(paths["outside_mgf"], policy),
        "symlink_escape": ingestion_case(paths["symlink_mgf"], policy),
        "oversize": ingestion_case(paths["oversize_mgf"], limit_policy),
        "malformed_mgf": ingestion_case(paths["malformed_mgf"], policy),
        "truncated_mzml": ingestion_case(paths["truncated_mzml"], policy),
        "commented_msp": library_case(paths["commented_msp"], policy),
        "malformed_msp": library_case(paths["malformed_msp"], policy),
        "library_outside_root": library_case(paths["outside_msp"], policy),
        "resolve_source_parameters": list(inspect.signature(resolve_source).parameters),
    }


def _massflow_boundary(request: dict[str, Any]) -> dict[str, Any]:
    io_module = importlib.import_module("MassFlow.io")
    paths = request["paths"]

    def ingestion_case(path_text: str) -> dict[str, Any]:
        rejections: list[str] = []
        try:
            rows = list(
                io_module.load_spectra(
                    Path(path_text), rejection_reporter=rejections.append
                )
            )
            return {
                "ok": True,
                "n_spectra": len(rows),
                "rejections": list(rejections),
            }
        except Exception as exc:
            result: dict[str, Any] = {"ok": False, "rejections": list(rejections)}
            result.update(_error(exc))
            return result

    return {
        "outside_root": ingestion_case(paths["outside_mgf"]),
        "symlink_escape": ingestion_case(paths["symlink_mgf"]),
        "oversize": ingestion_case(paths["oversize_mgf"]),
        "malformed_mgf": ingestion_case(paths["malformed_mgf"]),
        "truncated_mzml": ingestion_case(paths["truncated_mzml"]),
        "commented_msp": ingestion_case(paths["commented_msp"]),
        "malformed_msp": ingestion_case(paths["malformed_msp"]),
        "library_outside_root": ingestion_case(paths["outside_msp"]),
        "load_spectra_parameters": list(
            inspect.signature(io_module.load_spectra).parameters
        ),
    }


def _msmcp_build_sqlite(request: dict[str, Any]) -> dict[str, Any]:
    from msmcp.library import get_library_provider
    from msmcp.security import SecurityPolicy

    source_path = Path(request["simple_msp"])
    store_path = Path(request["store_path"])
    if store_path.exists():
        store_path.unlink()
    connection = sqlite3.connect(store_path)
    try:
        connection.execute(
            "CREATE TABLE spectra (id INTEGER PRIMARY KEY, compound_name TEXT, "
            "precursor_mz REAL, formula TEXT, polarity INTEGER, metadata JSON)"
        )
        connection.execute(
            "CREATE TABLE peaks (spectrum_id INTEGER, mz REAL, intensity REAL, "
            "FOREIGN KEY(spectrum_id) REFERENCES spectra(id))"
        )
        connection.execute("CREATE INDEX idx_peaks_spectrum_id ON peaks(spectrum_id)")
        provider = get_library_provider(
            source_path, SecurityPolicy(allowed_root=source_path.parent)
        )
        for chunk in provider.iter_spectra(chunk_size=100):
            for spectrum in chunk:
                polarity = {"positive": 1, "negative": -1}.get(spectrum.polarity or "")
                connection.execute(
                    "INSERT INTO spectra VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        spectrum.index,
                        spectrum.compound_name,
                        spectrum.precursor_mz,
                        spectrum.formula,
                        polarity,
                        json.dumps(dict(spectrum.metadata)),
                    ),
                )
                connection.executemany(
                    "INSERT INTO peaks VALUES (?, ?, ?)",
                    [
                        (spectrum.index, float(mz), float(intensity))
                        for mz, intensity in spectrum.peaks
                    ],
                )
        connection.commit()
    finally:
        connection.close()

    provider = get_library_provider(
        store_path, SecurityPolicy(allowed_root=store_path.parent)
    )
    info = provider.describe()
    rows = [
        {
            "index": spectrum.index,
            "compound_name": spectrum.compound_name,
            "precursor_mz": spectrum.precursor_mz,
            "formula": spectrum.formula,
            "polarity": spectrum.polarity,
            "peaks": [
                [float(mz), float(intensity)] for mz, intensity in spectrum.peaks
            ],
        }
        for chunk in provider.iter_spectra(chunk_size=100)
        for spectrum in chunk
    ]
    return {
        "store_sha256": _sha256_file(store_path),
        "describe": {
            "format": info.format,
            "version": info.version,
            "n_spectra": info.n_spectra,
            "n_records_without_peaks": info.n_records_without_peaks,
        },
        "rows": rows,
        "schema": _sqlite_schema(store_path),
    }


def _massflow_build_sqlite(request: dict[str, Any]) -> dict[str, Any]:
    io_module = importlib.import_module("MassFlow.io")
    database_module = importlib.import_module("MassFlow.database")
    source_path = Path(request["simple_msp"])
    store_path = Path(request["store_path"])
    if store_path.exists():
        store_path.unlink()
    raw_spectra = list(io_module.load_spectra(source_path))
    database = database_module.SpectralDatabase(store_path)
    try:
        added = database.add_spectra(iter(raw_spectra))
    finally:
        database.close()
    rejections: list[str] = []
    roundtrip = []
    for spectrum in io_module.load_spectra(
        store_path, rejection_reporter=rejections.append
    ):
        metadata = dict(spectrum.metadata)
        roundtrip.append(
            {
                "compound_name": metadata.get("compound_name"),
                "precursor_mz": metadata.get("precursor_mz"),
                "ionmode": metadata.get("ionmode"),
                "peaks": [
                    [float(mz), float(intensity)]
                    for mz, intensity in zip(
                        spectrum.peaks.mz.tolist(),
                        spectrum.peaks.intensities.tolist(),
                        strict=True,
                    )
                ],
            }
        )
    return {
        "added": added,
        "store_sha256": _sha256_file(store_path),
        "schema": _sqlite_schema(store_path),
        "roundtrip": roundtrip,
        "rejections": rejections,
    }


def _msmcp_probe_sqlite(request: dict[str, Any]) -> dict[str, Any]:
    from msmcp.library import get_library_provider
    from msmcp.security import SecurityPolicy

    probe_root = Path(request["probe_root"])
    probe_root.mkdir(parents=True, exist_ok=True)
    policy = SecurityPolicy(allowed_root=probe_root)
    own_store = Path(request["own_store"])
    other_store = Path(request["other_store"])

    def describe_case(path: Path, active_policy: SecurityPolicy) -> dict[str, Any]:
        before = _sha256_file(path) if path.exists() else None
        try:
            provider = get_library_provider(path, active_policy)
            info = provider.describe()
            rows = [item for chunk in provider.iter_spectra() for item in chunk]
            return {
                "ok": True,
                "n_spectra": len(rows),
                "format": info.format,
                "provider": type(provider).__name__,
                "hash_unchanged": before == _sha256_file(path),
            }
        except Exception as exc:
            result: dict[str, Any] = {
                "ok": False,
                "hash_unchanged": before == _sha256_file(path),
            }
            result.update(_error(exc))
            return result

    own_copy = probe_root / "own_store.sqlite"
    own_copy.write_bytes(own_store.read_bytes())
    own_result = describe_case(own_copy, policy)

    outside_store = probe_root / "other_store_copy.sqlite"
    outside_store.write_bytes(other_store.read_bytes())
    cross_read = describe_case(outside_store, policy)

    readonly_dir = probe_root / "readonly"
    if readonly_dir.exists():
        readonly_dir.chmod(0o755)
    readonly_dir.mkdir(exist_ok=True)
    readonly_store = readonly_dir / "own_store.sqlite"
    readonly_store.write_bytes(own_store.read_bytes())
    readonly_store.chmod(0o444)
    readonly_before = _sha256_file(readonly_store)
    try:
        readonly_dir.chmod(0o555)
        readonly_result = describe_case(readonly_store, policy)
    finally:
        readonly_dir.chmod(0o755)
    readonly_result["hash_unchanged"] = readonly_before == _sha256_file(readonly_store)

    sidecar_store = probe_root / "sidecar_store.sqlite"
    sidecar_store.write_bytes(own_store.read_bytes())
    Path(f"{sidecar_store}-wal").write_bytes(b"")
    sidecar_result = describe_case(sidecar_store, policy)

    return {
        "own_store": own_result,
        "massflow_schema_store": cross_read,
        "readonly_open": readonly_result,
        "sidecar_rejection": sidecar_result,
    }


def _massflow_probe_sqlite(request: dict[str, Any]) -> dict[str, Any]:
    io_module = importlib.import_module("MassFlow.io")
    database_module = importlib.import_module("MassFlow.database")
    storage_module = importlib.import_module("MassFlow.storage")

    probe_root = Path(request["probe_root"])
    probe_root.mkdir(parents=True, exist_ok=True)
    own_store = Path(request["own_store"])
    other_store = Path(request["other_store"])

    # Reading a foreign (MSMCP) SQLite store through the public loader.
    other_copy = probe_root / "other_store_copy.sqlite"
    other_copy.write_bytes(other_store.read_bytes())
    other_before_hash = _sha256_file(other_copy)
    other_schema_before = _sqlite_schema(other_copy)
    other_result: dict[str, Any] = {}
    try:
        rows = list(io_module.load_spectra(other_copy))
        other_result = {"ok": True, "n_spectra": len(rows)}
    except Exception as exc:
        other_result = {"ok": False}
        other_result.update(_error(exc))
    other_result.update(
        {
            "hash_unchanged": other_before_hash == _sha256_file(other_copy),
            "schema_before": other_schema_before,
            "schema_after": _sqlite_schema(other_copy),
        }
    )

    # Warm read-only copy of a current MassFlow store.
    readonly_dir = probe_root / "warm_readonly"
    if readonly_dir.exists():
        readonly_dir.chmod(0o755)
    readonly_dir.mkdir(exist_ok=True)
    warm_readonly = readonly_dir / "massflow_store.sqlite"
    warm_readonly.write_bytes(own_store.read_bytes())
    warm_readonly.chmod(0o444)
    warm_before = _sha256_file(warm_readonly)
    warm_result: dict[str, Any] = {}
    try:
        readonly_dir.chmod(0o555)
        database = database_module.SpectralDatabase(warm_readonly)
        try:
            count = database.get_total_spectra_count()
        finally:
            database.close()
        warm_result = {"ok": True, "n_spectra": count}
    except Exception as exc:
        warm_result = {"ok": False}
        warm_result.update(_error(exc))
    finally:
        readonly_dir.chmod(0o755)
    warm_result["hash_unchanged"] = warm_before == _sha256_file(warm_readonly)

    # A store with the current spectra table but no provenance tables: MassFlow
    # creates the provenance schema on open.
    upgrade_store = probe_root / "upgrade_store.sqlite"
    if upgrade_store.exists():
        upgrade_store.unlink()
    connection = sqlite3.connect(upgrade_store)
    try:
        connection.execute(
            "CREATE TABLE spectra (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "original_id TEXT, name TEXT, precursor_mz REAL, charge INTEGER, "
            "ionmode TEXT, adduct TEXT, category TEXT, metadata TEXT, "
            "mz_array BLOB, intensity_array BLOB, triage_flags TEXT)"
        )
        connection.commit()
    finally:
        connection.close()
    upgrade_before = _sha256_file(upgrade_store)
    upgrade_tables_before = _sqlite_schema(upgrade_store)["tables"]
    upgrade_result: dict[str, Any] = {}
    try:
        database = database_module.SpectralDatabase(upgrade_store)
        try:
            count = database.get_total_spectra_count()
        finally:
            database.close()
        upgrade_result = {"ok": True, "n_spectra": count}
    except Exception as exc:
        upgrade_result = {"ok": False}
        upgrade_result.update(_error(exc))
    upgrade_result.update(
        {
            "tables_before": upgrade_tables_before,
            "tables_after": _sqlite_schema(upgrade_store)["tables"],
            "hash_changed": upgrade_before != _sha256_file(upgrade_store),
        }
    )

    # The same minimal-schema store on a read-only file and directory.
    readonly_upgrade_dir = probe_root / "readonly_upgrade"
    if readonly_upgrade_dir.exists():
        readonly_upgrade_dir.chmod(0o755)
    readonly_upgrade_dir.mkdir(exist_ok=True)
    readonly_upgrade = readonly_upgrade_dir / "old_store.sqlite"
    readonly_upgrade.write_bytes(upgrade_store.read_bytes())
    # Remove the provenance tables from the copy while it is writable.
    connection = sqlite3.connect(readonly_upgrade)
    try:
        connection.executescript(
            "DROP TABLE IF EXISTS library_builds; DROP TABLE IF EXISTS store_meta;"
        )
        connection.commit()
    finally:
        connection.close()
    readonly_upgrade.chmod(0o444)
    readonly_upgrade_before = _sha256_file(readonly_upgrade)
    readonly_upgrade_result: dict[str, Any] = {}
    try:
        readonly_upgrade_dir.chmod(0o555)
        database = database_module.SpectralDatabase(readonly_upgrade)
        try:
            count = database.get_total_spectra_count()
        finally:
            database.close()
        readonly_upgrade_result = {"ok": True, "n_spectra": count}
    except Exception as exc:
        readonly_upgrade_result = {"ok": False}
        readonly_upgrade_result.update(_error(exc))
    finally:
        readonly_upgrade_dir.chmod(0o755)
    readonly_upgrade_result["hash_unchanged"] = readonly_upgrade_before == (
        _sha256_file(readonly_upgrade)
    )

    # Opening a nonexistent store path through create_spectral_store.
    new_store = probe_root / "new_store.sqlite"
    if new_store.exists():
        new_store.unlink()
    new_result: dict[str, Any] = {}
    try:
        store = storage_module.create_spectral_store(new_store, backend="sqlite")
        try:
            count = store.get_total_spectra_count()
        finally:
            store.close()
        new_result = {
            "ok": True,
            "created": new_store.exists(),
            "size_bytes": new_store.stat().st_size if new_store.exists() else 0,
            "n_spectra": count,
        }
    except Exception as exc:
        new_result = {"ok": False, "created": new_store.exists()}
        new_result.update(_error(exc))

    return {
        "own_store_open": {
            "ok": True,
            "schema": _sqlite_schema(own_store),
        },
        "msmcp_schema_store": other_result,
        "warm_readonly_open": warm_result,
        "provenance_upgrade_on_open": upgrade_result,
        "readonly_provenance_upgrade_open": readonly_upgrade_result,
        "missing_store_creates_file": new_result,
    }


def _runtime_probe(request: dict[str, Any]) -> dict[str, Any]:
    project = request["project"]
    root = Path(request["root"])
    files = request["files"]
    repeats = int(request.get("repeats", 20))
    import_start = time.perf_counter()
    if project == "msmcp":
        ingest = importlib.import_module("msmcp.ingest")
        security = importlib.import_module("msmcp.security")

        def load(path: Path) -> list[Any]:
            source = ingest.resolve_source(
                path, security.SecurityPolicy(allowed_root=path.parent)
            )
            return list(source.iter_spectra())

        module_path = _module_path(ingest, root)
    else:
        io_module = importlib.import_module("MassFlow.io")

        def load(path: Path) -> list[Any]:
            return list(io_module.load_spectra(path))

        module_path = _module_path(io_module, root)
    import_ms = (time.perf_counter() - import_start) * 1000.0
    rss_after_import = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss

    measured: dict[str, Any] = {}
    for item in files:
        path = Path(item["path"])
        timings: list[float] = []
        output_counts: set[int] = set()
        for _ in range(repeats):
            started = time.perf_counter()
            rows = load(path)
            timings.append((time.perf_counter() - started) * 1000.0)
            output_counts.add(len(rows))
        measured[item["name"]] = {
            "outputs_per_pass": sorted(output_counts),
            "median_ms": statistics.median(timings),
            "min_ms": min(timings),
            "max_ms": max(timings),
        }
    rss_final = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return {
        "module_path": module_path,
        "import_ms": import_ms,
        "repeats": repeats,
        "rss_after_import_bytes": _rss_bytes(rss_after_import),
        "peak_rss_bytes": _rss_bytes(rss_final),
        "files": measured,
    }


def _dispatch(request: dict[str, Any]) -> dict[str, Any]:
    project = request["project"]
    operation = request["operation"]
    if operation == "read_spectra":
        return (
            _msmcp_read_spectra(request)
            if project == "msmcp"
            else _massflow_read_spectra(request)
        )
    if operation == "boundary":
        return (
            _msmcp_boundary(request)
            if project == "msmcp"
            else _massflow_boundary(request)
        )
    if operation == "build_sqlite":
        return (
            _msmcp_build_sqlite(request)
            if project == "msmcp"
            else _massflow_build_sqlite(request)
        )
    if operation == "probe_sqlite":
        return (
            _msmcp_probe_sqlite(request)
            if project == "msmcp"
            else _massflow_probe_sqlite(request)
        )
    if operation == "runtime":
        return _runtime_probe(request)
    raise ValueError(f"Unknown operation: {operation}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", required=True, type=Path)
    args = parser.parse_args()
    request = json.loads(args.request.read_text(encoding="utf-8"))
    result = _dispatch(request)
    result["runtime_identity"] = _runtime(request["project"])
    print(MARKER + json.dumps(_json_safe(result), sort_keys=True))


if __name__ == "__main__":
    main()
