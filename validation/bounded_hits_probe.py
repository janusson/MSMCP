"""Measure bounded-hit retention in library search on synthetic data.

The probe uses deterministic synthetic inputs only (not identification
evidence) and reports elapsed time, peak Python allocations, retained hits and
displayed hits for three distinct components:

* ``hit_retention``: ``_TopHits(20)`` versus the previous unbounded list plus
  stable full sort, over synthetic hit dictionaries only;
* ``parser``: the real ``MSPLibraryProvider`` streaming a generated synthetic
  MSP file (provider + parser, no scoring or hit retention);
* ``scan``: ``_run_scan`` with a streaming in-memory synthetic provider and the
  real ``ClassicalScorer``, comparing the bounded implementation with a
  probe-local unbounded retention shim for an apples-to-apples hit-retention
  comparison.

``tracemalloc`` measures Python allocations only. Process peak RSS also includes
the interpreter and imported libraries; it is reported as context, not as a
claim of constant total process memory. Each case runs in a fresh subprocess so
its peak accounting is independent.
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import resource
import subprocess
import sys
import tempfile
import time
import tracemalloc
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from msmcp import library, security
from msmcp.models.scoring import ClassicalScorer
from msmcp.tools import search

DEFAULT_SIZES: tuple[int, ...] = (1_000, 10_000, 100_000)
DEFAULT_CHUNK_SIZE: int = 2_000
DEFAULT_LIMIT: int = 20


class _Measurement:
    """Capture elapsed wall time and Python allocation peak for one block."""

    def __init__(self) -> None:
        self.elapsed_seconds = 0.0
        self.current_python_bytes = 0
        self.peak_python_bytes = 0

    def __enter__(self) -> _Measurement:
        gc.collect()
        tracemalloc.start()
        self._started = time.perf_counter()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: object,
    ) -> None:
        del exc_type, exc, traceback
        self.elapsed_seconds = time.perf_counter() - self._started
        current, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        self.current_python_bytes = current
        self.peak_python_bytes = peak


def _score_for(index: int) -> float:
    """Deterministic scores in [0, 1], with repeats so ties are exercised."""
    return ((index * 37) % 101) / 100.0


def _hit(index: int) -> dict[str, Any]:
    """One synthetic scored candidate, shaped like a retained hit."""
    return {
        "id": index,
        "compound_name": f"candidate-{index:06d}",
        "formula": "C10H12N2O",
        "precursor_mz": 100.0 + (index % 100),
        "score": _score_for(index),
        "polarity": "positive",
        "context_status": "matched",
        "context_reason": None,
        "precursor_delta": 0.0,
    }


def _top_digest(hits: list[dict[str, Any]]) -> str:
    """Digest the displayed ordering so bounded/unbounded runs can be compared."""
    payload = "\n".join(f"{hit['compound_name']}|{hit['score']:.6f}" for hit in hits)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class _UnboundedTopHits:
    """Previous retention behaviour: keep all hits, stable full sort, top k."""

    def __init__(self, limit: int = DEFAULT_LIMIT) -> None:
        self._limit = limit
        self._hits: list[dict[str, Any]] = []
        self.n_hits = 0

    def add(self, hit: dict[str, Any]) -> None:
        self._hits.append(hit)
        self.n_hits += 1

    def ordered(self) -> list[dict[str, Any]]:
        return sorted(self._hits, key=lambda hit: hit["score"], reverse=True)[
            : self._limit
        ]


class _SyntheticProvider(library.LibraryProvider):
    """Stream deterministic synthetic library spectra without a parser."""

    format = "synthetic-probe"

    def __init__(self, size: int) -> None:
        super().__init__(Path("synthetic_probe.msp"))
        self._size = size

    def describe(self) -> library.LibraryInfo:
        return library.LibraryInfo(
            path=str(self.path),
            name=self.path.name,
            format=self.format,
            version="synthetic-probe",
            n_spectra=self._size,
            digest=None,
            size_bytes=None,
        )

    def iter_spectra(
        self, chunk_size: int = DEFAULT_CHUNK_SIZE
    ) -> Iterator[list[library.LibrarySpectrum]]:
        chunk: list[library.LibrarySpectrum] = []
        for index in range(self._size):
            peaks = (
                (100.0 + (index % 50) * 0.25, 10.0 + (index % 97)),
                (150.0, 20.0),
                (200.0, 1.0),
            )
            chunk.append(
                library.LibrarySpectrum(
                    index=index,
                    compound_name=f"candidate-{index:06d}",
                    precursor_mz=None,
                    formula=None,
                    peaks=peaks,
                    polarity=None,
                )
            )
            if len(chunk) >= chunk_size:
                yield chunk
                chunk = []
        if chunk:
            yield chunk


def _write_synthetic_msp(path: Path, size: int) -> None:
    """Write a deterministic synthetic MSP library for the parser component."""
    with path.open("w", encoding="utf-8") as handle:
        for index in range(size):
            mz = 100.0 + (index % 50) * 0.25
            intensity = 10.0 + (index % 97)
            handle.write(
                f"Name: candidate-{index:06d}\n"
                f"PrecursorMZ: {100.0 + (index % 100):.4f}\n"
                "Num Peaks: 3\n"
                f"{mz:.4f} {intensity:.2f}\n"
                "150.0000 20.00\n"
                "200.0000 1.00\n\n"
            )


def _run_retention(size: int, limit: int, *, bounded: bool) -> dict[str, Any]:
    with _Measurement() as measurement:
        if bounded:
            top = search._TopHits(limit=limit)
            for index in range(size):
                top.add(_hit(index))
            ordered = top.ordered()
            n_hits = top.n_hits
            retained_hits = len(top._heap)
        else:
            unbounded = _UnboundedTopHits(limit=limit)
            for index in range(size):
                unbounded.add(_hit(index))
            ordered = unbounded.ordered()
            n_hits = unbounded.n_hits
            retained_hits = len(unbounded._hits)
    return {
        "case": "hit_retention_bounded" if bounded else "hit_retention_unbounded",
        "library_size": size,
        "elapsed_seconds": measurement.elapsed_seconds,
        "peak_python_bytes": measurement.peak_python_bytes,
        "current_python_bytes": measurement.current_python_bytes,
        "n_hits": n_hits,
        "retained_hits": retained_hits,
        "displayed_hits": len(ordered),
        "top_digest": _top_digest(ordered),
    }


def _run_parser(size: int, chunk_size: int) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="msmcp-bounded-hits-probe-") as raw:
        root = Path(raw)
        path = root / "synthetic.msp"
        _write_synthetic_msp(path, size)
        provider = library.get_library_provider(
            str(path), security.SecurityPolicy(allowed_root=root)
        )
        with _Measurement() as measurement:
            records = sum(len(chunk) for chunk in provider.iter_spectra(chunk_size))
    return {
        "case": "parser",
        "library_size": size,
        "chunk_size": chunk_size,
        "elapsed_seconds": measurement.elapsed_seconds,
        "peak_python_bytes": measurement.peak_python_bytes,
        "current_python_bytes": measurement.current_python_bytes,
        "records_read": records,
        "n_hits": 0,
        "retained_hits": 0,
        "displayed_hits": 0,
    }


def _run_scan(
    size: int,
    chunk_size: int,
    limit: int,
    *,
    bounded: bool,
) -> dict[str, Any]:
    provider = _SyntheticProvider(size)
    original_provider = search._library_provider_for
    original_scorer = search._build_scorer
    original_top_hits = search._TopHits
    created: list[Any] = []

    if bounded:
        real_top_hits = original_top_hits

        def factory(limit: int = DEFAULT_LIMIT) -> Any:
            instance = real_top_hits(limit=limit)
            created.append(instance)
            return instance

        factory_target: Any = factory
    else:

        def unbounded_factory(limit: int = DEFAULT_LIMIT) -> Any:
            instance = _UnboundedTopHits(limit=limit)
            created.append(instance)
            return instance

        factory_target = unbounded_factory

    def provide_provider(_database: str) -> library.LibraryProvider:
        del _database
        return provider

    def build_scorer(_method: str, _tolerance: float | None = None) -> ClassicalScorer:
        del _method, _tolerance
        return ClassicalScorer()

    request = search.SearchRequest(
        database_file="synthetic_probe.msp",
        experimental_peaks=((100.0, 10.0), (150.0, 20.0), (200.0, 1.0)),
        chunk_size=chunk_size,
    )
    search_module: Any = search
    try:
        search_module._library_provider_for = provide_provider
        search_module._build_scorer = build_scorer
        search_module._TopHits = factory_target
        with _Measurement() as measurement:
            outcome = search._run_scan(request)
    finally:
        search_module._library_provider_for = original_provider
        search_module._build_scorer = original_scorer
        search_module._TopHits = original_top_hits

    instance = created[-1]
    retained_hits = len(instance._heap) if bounded else len(instance._hits)
    rows = [
        line
        for line in outcome.report.splitlines()
        if line.startswith("| ")
        and not line.startswith("| Rank")
        and not line.startswith("|---")
    ]
    displayed: list[dict[str, Any]] = []
    for row in rows:
        cells = row.split("|")
        displayed.append(
            {
                "compound_name": cells[2].strip(),
                "score": float(cells[3].strip()),
            }
        )
    return {
        "case": "scan_bounded" if bounded else "scan_unbounded",
        "library_size": size,
        "chunk_size": chunk_size,
        "limit": limit,
        "elapsed_seconds": measurement.elapsed_seconds,
        "peak_python_bytes": measurement.peak_python_bytes,
        "current_python_bytes": measurement.current_python_bytes,
        "n_hits": outcome.summary.n_hits,
        "retained_hits": retained_hits,
        "displayed_hits": len(displayed),
        "top_digest": _top_digest(displayed),
    }


def _child_result(args: argparse.Namespace) -> dict[str, Any]:
    if args.case == "hit_retention_bounded":
        result = _run_retention(args.size, args.limit, bounded=True)
    elif args.case == "hit_retention_unbounded":
        result = _run_retention(args.size, args.limit, bounded=False)
    elif args.case == "parser":
        result = _run_parser(args.size, args.chunk_size)
    elif args.case == "scan_bounded":
        result = _run_scan(args.size, args.chunk_size, args.limit, bounded=True)
    elif args.case == "scan_unbounded":
        result = _run_scan(args.size, args.chunk_size, args.limit, bounded=False)
    else:
        raise ValueError(f"unknown probe case {args.case!r}")

    max_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    result["process_max_rss_bytes"] = (
        max_rss if sys.platform == "darwin" else max_rss * 1024
    )
    result["elapsed_seconds"] = round(float(result["elapsed_seconds"]), 6)
    return result


def _run_child(case: str, size: int, chunk_size: int, limit: int) -> dict[str, Any]:
    completed = subprocess.run(
        [
            sys.executable,
            str(Path(__file__).resolve()),
            "--case",
            case,
            "--size",
            str(size),
            "--chunk-size",
            str(chunk_size),
            "--limit",
            str(limit),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(completed.stdout)


def _validate_equivalence(
    bounded: dict[str, Any], unbounded: dict[str, Any], *, label: str
) -> None:
    if bounded["top_digest"] != unbounded["top_digest"]:
        raise AssertionError(f"{label}: bounded/unbounded ordering differs")
    if bounded["n_hits"] != unbounded["n_hits"]:
        raise AssertionError(f"{label}: bounded/unbounded hit counts differ")
    if bounded["displayed_hits"] != unbounded["displayed_hits"]:
        raise AssertionError(f"{label}: bounded/unbounded displayed counts differ")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--sizes",
        nargs="+",
        type=int,
        default=list(DEFAULT_SIZES),
        help="synthetic library sizes (default: 1000 10000 100000)",
    )
    parser.add_argument(
        "--chunk-size",
        type=int,
        default=DEFAULT_CHUNK_SIZE,
        help="scan/parser chunk size (default: 2000)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_LIMIT,
        help="retained hit limit (default: 20)",
    )
    parser.add_argument("--output", type=Path, help="optional JSON output path")
    parser.add_argument("--case", help=argparse.SUPPRESS)
    parser.add_argument("--size", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.size is not None and args.case:
        if args.size < 1 or args.chunk_size < 1 or args.limit < 1:
            parser.error("sizes, chunk-size and limit must be positive")
        print(json.dumps(_child_result(args), sort_keys=True))
        return

    all_results: dict[str, Any] = {}
    for size in args.sizes:
        if size < 1:
            parser.error("sizes must be positive")
        size_key = str(size)
        rows = {
            case: _run_child(case, size, args.chunk_size, args.limit)
            for case in (
                "hit_retention_bounded",
                "hit_retention_unbounded",
                "parser",
                "scan_bounded",
                "scan_unbounded",
            )
        }
        _validate_equivalence(
            rows["hit_retention_bounded"],
            rows["hit_retention_unbounded"],
            label=f"size={size} hit_retention",
        )
        _validate_equivalence(
            rows["scan_bounded"],
            rows["scan_unbounded"],
            label=f"size={size} scan",
        )
        if rows["hit_retention_bounded"]["retained_hits"] > args.limit:
            raise AssertionError("bounded hit retention exceeded limit")
        if rows["scan_bounded"]["retained_hits"] > args.limit:
            raise AssertionError("bounded scan retention exceeded limit")
        if rows["scan_bounded"]["n_hits"] != size:
            raise AssertionError("scan did not count every eligible candidate")
        all_results[size_key] = rows

    payload = {
        "synthetic_inputs_only": True,
        "measurement_note": (
            "peak_python_bytes is tracemalloc Python allocation peak; "
            "process_max_rss_bytes includes interpreter/import baseline"
        ),
        "chunk_size": args.chunk_size,
        "limit": args.limit,
        "results": all_results,
    }
    rendered = json.dumps(payload, indent=2, sort_keys=True)
    if args.output is not None:
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)


if __name__ == "__main__":
    main()
