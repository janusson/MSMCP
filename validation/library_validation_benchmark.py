"""Deterministic cold/warm validation benchmark for issue #2.

Generates synthetic MSP libraries (never represented as experimental data) and
measures full parse, content hashing, receipt lookup and peak RSS.  Run with:

    uv run python validation/library_validation_benchmark.py
"""

from __future__ import annotations

import json
import platform
import resource
import sys
import tempfile
import time
from importlib.metadata import version as _pkg_version
from pathlib import Path

from msmcp.library_validation import (
    LIBRARY_PARSER_VERSION,
    content_identity,
    prepare_dispatch,
    validate_and_store,
)
from msmcp.security import SecurityPolicy


def _write_synthetic_msp(path: Path, n_spectra: int) -> None:
    with path.open("w", encoding="utf-8") as handle:
        for i in range(n_spectra):
            mass = 100.0 + (i % 700)
            handle.write(
                f"Name: Synthetic spectrum {i}\n"
                f"PrecursorMZ: {mass + 50.0:.4f}\n"
                "Num Peaks: 3\n"
                f"{mass:.4f} 10.0\n"
                f"{mass + 1.5:.4f} 20.0\n"
                f"{mass + 3.0:.4f} 30.0\n\n"
            )


def _peak_rss_mib() -> float:
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # macOS reports bytes; Linux reports KiB.
    return value / (1024 * 1024) if sys.platform == "darwin" else value / 1024


def main() -> None:
    sizes = [1_000, 10_000, 100_000]
    results: list[dict[str, object]] = []
    with tempfile.TemporaryDirectory(prefix="msmcp-validation-bench-") as raw_tmp:
        tmp = Path(raw_tmp)
        root = tmp / "root"
        root.mkdir()
        cache = tmp / "cache"
        policy = SecurityPolicy(allowed_root=root)
        for n_spectra in sizes:
            path = root / f"synthetic-{n_spectra}.msp"
            _write_synthetic_msp(path, n_spectra)
            cold_cache = cache / f"cold-{n_spectra}"
            t0 = time.perf_counter()
            receipt = validate_and_store(path, policy, cold_cache)
            cold_seconds = time.perf_counter() - t0
            assert receipt.n_spectra == n_spectra

            t0 = time.perf_counter()
            identity = content_identity(path)
            hash_seconds = time.perf_counter() - t0

            t0 = time.perf_counter()
            warm = prepare_dispatch(path, policy, cold_cache, mode="cached")
            warm_seconds = time.perf_counter() - t0
            assert warm.cache_hit and warm.receipt is not None

            results.append(
                {
                    "n_spectra": n_spectra,
                    "file_bytes": path.stat().st_size,
                    "cold_strict_validate_seconds": round(cold_seconds, 6),
                    "content_hash_seconds": round(hash_seconds, 6),
                    "warm_cached_dispatch_seconds": round(warm_seconds, 6),
                    "ms_per_spectrum_cold": round(cold_seconds * 1000 / n_spectra, 6),
                    "cache_hit": warm.cache_hit,
                    "receipt_digest_prefix": identity.sha256[:12],
                }
            )

    out = {
        "synthetic_data": True,
        "note": "Synthetic MSP text only; timings are descriptive single-host measurements, not a throughput guarantee.",
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "msmcp": _pkg_version("msmcp"),
            "parser_version": LIBRARY_PARSER_VERSION,
        },
        "peak_rss_mib": round(_peak_rss_mib(), 2),
        "results": results,
    }
    print(json.dumps(out, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
