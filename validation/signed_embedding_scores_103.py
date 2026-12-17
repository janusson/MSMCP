"""Measure signed embedding cosine scores on a pinned MassBank slice (#103).

This is an opt-in scientific diagnostic, not production code.  It uses the
real DreaMS inference adapter in a qualified environment, with the pinned
MassBank 2026.03 release and a deterministic held-out query/reference split.
It compares raw signed cosine, clamping negatives to zero, affine rescaling to
[0, 1], and a diagnostic non-negative-coordinate ablation of the same
embeddings.  It does not change or adopt any scoring policy.

Run in an environment with the pinned DreaMS package/checkpoint and MSMCP on
PYTHONPATH; core MSMCP remains without a model dependency.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import platform
import random
import sys
import time
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from msmcp.library import LibrarySpectrum, iter_msp_spectra
from msmcp.models.backends import DREAMS_COMMIT, DreaMSInferenceEmbedder
from msmcp.tools.search import QueryContext, _assess_eligibility

EXPECTED_DATASET_SHA256 = (
    "cf49e1b293f1c8c1b4a645123638826eea70db656bd76e09ea0c47a1a56fc269"
)
EXPECTED_CHECKPOINT_SHA256 = (
    "630ba2e5fd0d2ac288fe32772ed73f9bc7d0f4c45759490cc856a96087dd12f4"
)
FILTER_DESCRIPTION = (
    "positive MS2 library spectra with InChIKey, stated precursor 100-1200 Da, "
    "5-300 peaks, and at least one peak strictly below precursor m/z"
)


@dataclass(frozen=True, slots=True)
class EligibleInfo:
    index: int
    chunk_index: int
    inchikey: str
    precursor_mz: float
    name: str


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _eligible_metadata(spectrum: LibrarySpectrum) -> EligibleInfo | None:
    if spectrum.polarity != "positive":
        return None
    inchikey = spectrum.metadata.get("INCHIKEY", "").strip()
    if not inchikey:
        return None
    precursor = spectrum.precursor_mz
    if (
        precursor is None
        or not math.isfinite(precursor)
        or not 100.0 <= precursor <= 1200.0
    ):
        return None
    if not 5 <= len(spectrum.peaks) <= 300:
        return None
    if not any(mz < precursor for mz, _intensity in spectrum.peaks):
        return None
    return EligibleInfo(
        index=spectrum.index,
        chunk_index=0,
        inchikey=inchikey,
        precursor_mz=float(precursor),
        name=spectrum.compound_name,
    )


def _scan_dataset(
    path: Path,
) -> tuple[list[EligibleInfo], int, int]:
    total = 0
    eligible: list[EligibleInfo] = []
    for spectrum in iter_msp_spectra(path):
        total += 1
        info = _eligible_metadata(spectrum)
        if info is not None:
            eligible.append(info)
    return eligible, total, len(eligible)


def _select_sample(
    eligible: Sequence[EligibleInfo],
    *,
    query_count: int,
    reference_count: int,
    seed: int,
) -> tuple[list[EligibleInfo], list[EligibleInfo]]:
    rng = random.Random(seed)
    by_key: dict[str, list[EligibleInfo]] = defaultdict(list)
    for info in eligible:
        by_key[info.inchikey].append(info)
    multi_keys = sorted(key for key, items in by_key.items() if len(items) >= 2)
    if len(multi_keys) < query_count:
        raise ValueError(
            f"only {len(multi_keys)} compounds have at least 2 eligible spectra; "
            f"cannot draw {query_count} held-out queries with a known-compound reference"
        )
    query_keys = rng.sample(multi_keys, query_count)
    queries: list[EligibleInfo] = []
    references: list[EligibleInfo] = []
    for key in query_keys:
        chosen = rng.sample(sorted(by_key[key], key=lambda item: item.index), 2)
        queries.append(chosen[0])
        references.append(chosen[1])

    query_key_set = set(query_keys)
    other_keys = sorted(set(by_key) - query_key_set)
    extra_needed = reference_count - query_count
    if extra_needed > len(other_keys):
        raise ValueError("reference_count too large for the eligible compound pool")
    for key in rng.sample(other_keys, extra_needed):
        references.append(rng.choice(by_key[key]))

    if len({item.index for item in queries} & {item.index for item in references}):
        raise RuntimeError("query and reference spectra must be disjoint")
    return queries, references


def _load_selected_spectra(
    path: Path, wanted_indices: set[int]
) -> dict[int, LibrarySpectrum]:
    selected: dict[int, LibrarySpectrum] = {}
    for spectrum in iter_msp_spectra(path):
        if spectrum.index in wanted_indices:
            selected[spectrum.index] = spectrum
            if len(selected) == len(wanted_indices):
                break
    if len(selected) != len(wanted_indices):
        raise RuntimeError("some selected spectra were not found on the second pass")
    return selected


def _embedding_cache_key(
    dataset_sha: str,
    query_indices: Sequence[int],
    reference_indices: Sequence[int],
) -> str:
    digest = hashlib.sha256()
    digest.update(dataset_sha.encode())
    digest.update(DREAMS_COMMIT.encode())
    digest.update(EXPECTED_CHECKPOINT_SHA256.encode())
    digest.update(str(list(query_indices)).encode())
    digest.update(str(list(reference_indices)).encode())
    return digest.hexdigest()


def _embed_selected_split(
    spectra: Mapping[int, LibrarySpectrum],
    *,
    query_indices: Sequence[int],
    reference_indices: Sequence[int],
    cache_path: Path | None,
    cache_key: str,
) -> tuple[np.ndarray, np.ndarray, bool]:
    if importlib.util.find_spec("dreams") is None:
        raise RuntimeError(
            "The real DreaMS package is not installed in this environment; "
            "issue #103 measurement refuses to use mock embeddings."
        )
    if cache_path is not None and cache_path.exists():
        with np.load(cache_path, allow_pickle=False) as cached:
            if str(cached["cache_key"]) == cache_key:
                return (
                    np.asarray(cached["query_embeddings"], dtype=np.float64),
                    np.asarray(cached["reference_embeddings"], dtype=np.float64),
                    True,
                )

    embedder = DreaMSInferenceEmbedder()
    if embedder.backend != "hf" or embedder.backend_label != "real inference":
        raise RuntimeError("signed-score diagnostic requires real model inference")
    all_indices = list(query_indices) + list(reference_indices)
    vectors: dict[int, np.ndarray] = {}
    for position, index in enumerate(all_indices, start=1):
        spectrum = spectra[index]
        peaks = np.asarray(spectrum.peaks, dtype=np.float64)
        vectors[index] = embedder.embed_spectrum(peaks, spectrum.precursor_mz)
        if position % 100 == 0:
            print(
                f"embedded {position}/{len(all_indices)} spectra",
                file=sys.stderr,
                flush=True,
            )

    def units(indices: Sequence[int]) -> np.ndarray:
        matrix = np.stack([vectors[index] for index in indices]).astype(np.float64)
        return matrix / np.linalg.norm(matrix, axis=1, keepdims=True)

    query_units = units(query_indices)
    reference_units = units(reference_indices)
    if cache_path is not None:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        np.savez(
            cache_path,
            cache_key=np.asarray(cache_key),
            query_indices=np.asarray(query_indices, dtype=np.int64),
            reference_indices=np.asarray(reference_indices, dtype=np.int64),
            query_embeddings=query_units,
            reference_embeddings=reference_units,
        )
    return query_units, reference_units, False


def _cosine_matrix(query_units: np.ndarray, reference_units: np.ndarray) -> np.ndarray:
    """Cosine matrix using the same stable near-one identity as MSMCP."""

    dot = query_units @ reference_units.T
    near_one = dot > 0.5
    if np.any(near_one):
        q_norm = np.sum(query_units * query_units, axis=1)[:, None]
        r_norm = np.sum(reference_units * reference_units, axis=1)[None, :]
        stable = 1.0 - 0.5 * (q_norm + r_norm - 2.0 * dot)
        dot = np.where(near_one, stable, dot)
    return dot


def _nonnegative_ablation(units: np.ndarray) -> np.ndarray:
    positive = np.maximum(units, 0.0)
    norms = np.linalg.norm(positive, axis=1, keepdims=True)
    result = np.zeros_like(positive)
    np.divide(positive, norms, out=result, where=norms > 0.0)
    return result


def _distribution(scores: np.ndarray) -> dict[str, Any]:
    flat = np.asarray(scores, dtype=np.float64).ravel()
    if flat.size == 0:
        return {"n_pairs": 0}
    percentiles = {
        f"p{p:g}": float(np.percentile(flat, p))
        for p in (1, 5, 10, 25, 50, 75, 90, 95, 99)
    }
    bins = [-1.0, -0.5, -0.25, -0.1, 0.0, 0.1, 0.25, 0.5, 0.75, 1.0 + 1e-12]
    counts, _edges = np.histogram(flat, bins=bins)
    return {
        "n_pairs": int(flat.size),
        "min": float(flat.min()),
        "max": float(flat.max()),
        "mean": float(flat.mean()),
        "std": float(flat.std()),
        **percentiles,
        "frac_negative": float(np.mean(flat < 0.0)),
        "frac_zero": float(np.mean(flat == 0.0)),
        "frac_nonnegative": float(np.mean(flat >= 0.0)),
        "count_negative": int(np.sum(flat < 0.0)),
        "count_zero": int(np.sum(flat == 0.0)),
        "histogram_edges": bins,
        "histogram_counts": [int(value) for value in counts],
    }


def _rank_order(scores: np.ndarray) -> np.ndarray:
    positions = np.arange(scores.size)
    return np.lexsort((positions, -scores))


def _known_compound_ranks(
    order: np.ndarray,
    reference_indices: Sequence[int],
    query_key: str,
    spectra: Mapping[int, LibrarySpectrum],
) -> list[int]:
    ranks: list[int] = []
    for rank, position in enumerate(order, start=1):
        reference_index = reference_indices[int(position)]
        if spectra[reference_index].metadata.get("INCHIKEY", "").strip() == query_key:
            ranks.append(rank)
    return ranks


def _ranking_metrics(
    alternative: np.ndarray,
    native: np.ndarray,
    query_indices: Sequence[int],
    reference_indices: Sequence[int],
    spectra: Mapping[int, LibrarySpectrum],
) -> dict[str, Any]:
    top_same = {1: 0, 5: 0, 10: 0, 20: 0}
    changed_queries = 0
    displacements: list[int] = []
    known_native_top = {1: 0, 5: 0, 10: 0}
    known_alt_top = {1: 0, 5: 0, 10: 0}
    known_rank_changes: list[int] = []
    zero_tie_members: list[int] = []
    queries_with_zero_tie = 0

    for row, (query_index, query_scores) in enumerate(
        zip(query_indices, alternative, strict=True)
    ):
        native_scores = native[row]
        native_order = _rank_order(native_scores)
        alt_order = _rank_order(query_scores)
        if not np.array_equal(native_order, alt_order):
            changed_queries += 1
        native_positions = {int(ref): pos for pos, ref in enumerate(native_order)}
        for pos, ref in enumerate(alt_order):
            displacement = abs(pos - native_positions[int(ref)])
            if displacement:
                displacements.append(displacement)
        for k in top_same:
            if set(native_order[:k].tolist()) == set(alt_order[:k].tolist()):
                top_same[k] += 1

        query_key = spectra[query_index].metadata.get("INCHIKEY", "").strip()
        native_ranks = _known_compound_ranks(
            native_order, reference_indices, query_key, spectra
        )
        alt_ranks = _known_compound_ranks(
            alt_order, reference_indices, query_key, spectra
        )
        if native_ranks and alt_ranks:
            native_best = min(native_ranks)
            alt_best = min(alt_ranks)
            known_rank_changes.append(abs(alt_best - native_best))
            for k in known_native_top:
                if native_best <= k:
                    known_native_top[k] += 1
                if alt_best <= k:
                    known_alt_top[k] += 1

        zero_positions = np.flatnonzero(query_scores == 0.0)
        if zero_positions.size > 1:
            queries_with_zero_tie += 1
        zero_tie_members.append(int(zero_positions.size))

    n_queries = len(query_indices)
    displacement_array = np.asarray(displacements, dtype=np.int64)
    if displacement_array.size:
        displacement_stats = {
            "median": float(np.median(displacement_array)),
            "p95": float(np.percentile(displacement_array, 95)),
            "max": int(displacement_array.max()),
        }
    else:
        displacement_stats = {"median": 0.0, "p95": 0.0, "max": 0}
    return {
        "top1_reference_same": top_same[1],
        "top1_reference_same_frac": top_same[1] / n_queries,
        "top5_set_same": top_same[5],
        "top5_set_same_frac": top_same[5] / n_queries,
        "top10_set_same": top_same[10],
        "top10_set_same_frac": top_same[10] / n_queries,
        "top20_set_same": top_same[20],
        "top20_set_same_frac": top_same[20] / n_queries,
        "queries_with_any_rank_change": changed_queries,
        "queries_with_any_rank_change_frac": changed_queries / n_queries,
        "absolute_rank_displacement": displacement_stats,
        "known_compound_native_topk": known_native_top,
        "known_compound_alternative_topk": known_alt_top,
        "known_compound_rank_abs_change": {
            "median": float(np.median(known_rank_changes))
            if known_rank_changes
            else 0.0,
            "max": int(max(known_rank_changes)) if known_rank_changes else 0,
        },
        "queries_with_zero_tie_group_gt1": queries_with_zero_tie,
        "zero_tie_member_count": {
            "total": int(sum(zero_tie_members)),
            "max_per_query": int(max(zero_tie_members)) if zero_tie_members else 0,
        },
    }


def _contract_failures(
    scores: np.ndarray,
    queries: Sequence[EligibleInfo],
    references: Sequence[EligibleInfo],
    spectra: Mapping[int, LibrarySpectrum],
) -> dict[str, Any]:
    failures = 0
    queries_with_negative = 0
    negative_counts: list[int] = []
    lost_top1 = 0
    lost_known_positive = 0
    for row, query in enumerate(queries):
        row_scores = scores[row]
        negative_count = int(np.sum(row_scores < 0.0))
        negative_counts.append(negative_count)
        if negative_count:
            queries_with_negative += 1
            failures += 1
            best = int(np.argmax(row_scores))
            query_key = spectra[query.index].metadata.get("INCHIKEY", "").strip()
            best_ref = references[best]
            if (
                spectra[best_ref.index].metadata.get("INCHIKEY", "").strip()
                == query_key
            ):
                lost_top1 += 1
                lost_known_positive += 1
    n_queries = len(queries)
    count_array = np.asarray(negative_counts, dtype=np.int64)
    return {
        "n_queries": n_queries,
        "queries_failing_current_contract": failures,
        "query_failure_rate": failures / n_queries if n_queries else 0.0,
        "negative_candidates_per_query": {
            "min": int(count_array.min()) if n_queries else 0,
            "median": float(np.median(count_array)) if n_queries else 0.0,
            "p95": float(np.percentile(count_array, 95)) if n_queries else 0.0,
            "max": int(count_array.max()) if n_queries else 0,
        },
        "failed_queries_whose_native_top1_is_known_compound": lost_top1,
        "failed_queries_whose_native_top1_is_known_compound_frac_of_failed": (
            lost_known_positive / failures if failures else 0.0
        ),
    }


def _contextual_failures(
    scores: np.ndarray,
    queries: Sequence[EligibleInfo],
    references: Sequence[EligibleInfo],
    spectra: Mapping[int, LibrarySpectrum],
    *,
    instrument_class: str,
) -> dict[str, Any]:
    from msmcp.instruments import get_profile

    profile = get_profile(instrument_class)
    failures = 0
    evaluated = 0
    eligible_pair_counts: list[int] = []
    eligible_negative_pairs = 0
    eligible_pairs = 0
    for row, query in enumerate(queries):
        context = QueryContext(
            ms_level=2,
            precursor_mz=query.precursor_mz,
            polarity="positive",
            source="reference",
        )
        eligible_rows: list[int] = []
        for col, ref in enumerate(references):
            reference = spectra[ref.index]
            assessment = _assess_eligibility(
                context,
                {
                    "id": reference.index,
                    "compound_name": reference.compound_name,
                    "formula": reference.formula,
                    "precursor_mz": reference.precursor_mz,
                    "peaks": reference.peaks,
                    "polarity": reference.polarity,
                    "metadata": reference.metadata,
                },
                profile,
            )
            if assessment["status"] != "excluded":
                eligible_rows.append(col)
        eligible_pair_counts.append(len(eligible_rows))
        if not eligible_rows:
            continue
        evaluated += 1
        row_eligible = scores[row, eligible_rows]
        eligible_pairs += int(row_eligible.size)
        eligible_negative_pairs += int(np.sum(row_eligible < 0.0))
        if np.any(row_eligible < 0.0):
            failures += 1
    counts = np.asarray(eligible_pair_counts, dtype=np.int64)
    return {
        "instrument_class": instrument_class,
        "precursor_tolerance": profile.precursor_tolerance.to_dict(),
        "queries_with_eligible_candidates": evaluated,
        "queries_failing_current_contract": failures,
        "query_failure_rate_among_evaluated": failures / evaluated
        if evaluated
        else 0.0,
        "eligible_candidates_per_query": {
            "min": int(counts.min()) if counts.size else 0,
            "median": float(np.median(counts)) if counts.size else 0.0,
            "max": int(counts.max()) if counts.size else 0,
        },
        "eligible_pairs": eligible_pairs,
        "eligible_negative_pairs": eligible_negative_pairs,
        "eligible_negative_pair_frac": (
            eligible_negative_pairs / eligible_pairs if eligible_pairs else 0.0
        ),
    }


def _threshold_counts(scores: np.ndarray) -> dict[str, int]:
    flat = scores.ravel()
    return {
        f"ge_{threshold:g}": int(np.sum(flat >= threshold))
        for threshold in (-0.5, 0.0, 0.25, 0.5, 0.75, 1.0)
    }


def _representative_cases(
    native: np.ndarray,
    alternatives: Mapping[str, np.ndarray],
    queries: Sequence[EligibleInfo],
    references: Sequence[EligibleInfo],
    spectra: Mapping[int, LibrarySpectrum],
) -> dict[str, Any]:
    flat = native.ravel()
    min_flat = int(np.argmin(flat))
    min_row, min_col = divmod(min_flat, native.shape[1])
    max_flat = int(np.argmax(flat))
    max_row, max_col = divmod(max_flat, native.shape[1])
    query_keys = [
        spectra[query.index].metadata.get("INCHIKEY", "").strip() for query in queries
    ]
    known_best_native: list[tuple[float, int, int]] = []
    for row, query_key in enumerate(query_keys):
        for col, ref in enumerate(references):
            if spectra[ref.index].metadata.get("INCHIKEY", "").strip() == query_key:
                known_best_native.append((float(native[row, col]), row, col))
    known_best_native.sort(reverse=True)
    best_known = known_best_native[0] if known_best_native else None

    clamp = alternatives["clamped_zero"]
    clamp_row = int(np.argmax(np.sum(native < 0.0, axis=1)))
    clamp_rank_changed_row = None
    clamp_same_order = True
    for row in range(native.shape[0]):
        if not np.array_equal(_rank_order(native[row]), _rank_order(clamp[row])):
            clamp_same_order = False
            clamp_rank_changed_row = row
            break

    nonneg = alternatives["nonnegative_coordinate_ablation"]
    nonneg_row = int(np.argmax(np.max(np.abs(nonneg - native), axis=1)))
    nonneg_col = int(np.argmax(np.abs(nonneg[nonneg_row] - native[nonneg_row])))

    def pair_record(row: int, col: int) -> dict[str, Any]:
        query = queries[row]
        reference = references[col]
        return {
            "query": {
                "index": query.index,
                "name": query.name,
                "inchikey": query.inchikey,
                "precursor_mz": query.precursor_mz,
            },
            "reference": {
                "index": reference.index,
                "name": reference.name,
                "inchikey": reference.inchikey,
                "precursor_mz": reference.precursor_mz,
            },
            "same_inchikey": query.inchikey == reference.inchikey,
            "native_signed_cosine": float(native[row, col]),
            "clamped_zero": float(alternatives["clamped_zero"][row, col]),
            "affine_half": float(alternatives["affine_half"][row, col]),
            "nonnegative_coordinate_ablation": float(
                alternatives["nonnegative_coordinate_ablation"][row, col]
            ),
        }

    result: dict[str, Any] = {
        "most_negative_pair": pair_record(min_row, min_col),
        "highest_positive_pair": pair_record(max_row, max_col),
        "query_with_most_negative_candidates": {
            "query": {
                "index": queries[clamp_row].index,
                "name": queries[clamp_row].name,
                "inchikey": queries[clamp_row].inchikey,
            },
            "negative_candidate_count": int(np.sum(native[clamp_row] < 0.0)),
            "candidate_count": int(native.shape[1]),
            "native_min": float(native[clamp_row].min()),
            "native_max": float(native[clamp_row].max()),
        },
        "clamp_preserves_native_ranking": clamp_same_order,
        "largest_absolute_change_nonnegative_ablation": pair_record(
            nonneg_row, nonneg_col
        ),
    }
    if clamp_rank_changed_row is not None:
        result["first_query_where_clamp_changes_full_order"] = {
            "query_index": queries[clamp_rank_changed_row].index,
            "native_min": float(native[clamp_rank_changed_row].min()),
            "negative_candidate_count": int(
                np.sum(native[clamp_rank_changed_row] < 0.0)
            ),
        }
    if best_known is not None:
        _score, row, col = best_known
        result["highest_scoring_known_compound_pair"] = pair_record(row, col)
    return result


def _provenance(
    data_path: Path,
    dataset_sha: str,
    sample_seed: int,
    query_count: int,
    reference_count: int,
    runtime_seconds: float,
    cache_used: bool,
) -> dict[str, Any]:
    import importlib

    import torch  # pyright: ignore[reportMissingImports]

    import msmcp
    import msmcp.models.backends as msmcp_backends
    import msmcp.models.scoring as msmcp_scoring

    checkpoint_records: list[dict[str, Any]] = []
    try:
        dreams_definitions = importlib.import_module("dreams.definitions")
        pretrained = Path(dreams_definitions.PRETRAINED)
        for name in ("embedding_model.ckpt", "ssl_model.ckpt"):
            candidate = pretrained / name
            if candidate.exists():
                checkpoint_records.append(
                    {
                        "name": name,
                        "path": str(candidate),
                        "size_bytes": candidate.stat().st_size,
                        "sha256": _sha256_file(candidate),
                    }
                )
    except Exception as exc:  # pragma: no cover - qualified env should expose it
        checkpoint_records.append({"error": repr(exc)})

    script_path = Path(__file__).resolve()
    return {
        "issue": 103,
        "script": script_path.name,
        "script_sha256": hashlib.sha256(script_path.read_bytes()).hexdigest(),
        "dataset": {
            "path": str(data_path),
            "sha256": dataset_sha,
            "expected_sha256": EXPECTED_DATASET_SHA256,
            "sha256_verified": dataset_sha == EXPECTED_DATASET_SHA256,
            "filter": FILTER_DESCRIPTION,
        },
        "sample": {
            "seed": sample_seed,
            "query_count": query_count,
            "reference_count": reference_count,
            "design": (
                "200 query compounds with >=2 eligible spectra contribute one "
                "query spectrum and one same-InChIKey reference; remaining "
                "references are one spectrum from distinct other compounds"
            ),
        },
        "model": {
            "method": "dreams",
            "adapter": "msmcp.models.backends.DreaMSInferenceEmbedder",
            "backend": "real inference",
            "dreams_commit_pinned_by_msmcp": DREAMS_COMMIT,
            "checkpoints": checkpoint_records,
            "expected_embedding_checkpoint_sha256": EXPECTED_CHECKPOINT_SHA256,
            "embedding_checkpoint_sha_verified": any(
                item.get("name") == "embedding_model.ckpt"
                and item.get("sha256") == EXPECTED_CHECKPOINT_SHA256
                for item in checkpoint_records
            ),
            "msmcp_version": getattr(msmcp, "__version__", "unknown"),
            "msmcp_backends_sha256": _sha256_file(
                Path(msmcp_backends.__file__).resolve()
            ),
            "msmcp_scoring_sha256": _sha256_file(
                Path(msmcp_scoring.__file__).resolve()
            ),
            "python": platform.python_version(),
            "numpy": np.__version__,
            "torch": torch.__version__,
        },
        "embedding_cache_used": cache_used,
        "runtime_seconds": runtime_seconds,
    }


def run(
    data_path: Path,
    *,
    query_count: int,
    reference_count: int,
    seed: int,
    embedding_cache: Path | None,
) -> dict[str, Any]:
    started = time.perf_counter()
    if not data_path.exists():
        raise SystemExit(f"dataset not found: {data_path}")
    dataset_sha = _sha256_file(data_path)
    if dataset_sha != EXPECTED_DATASET_SHA256:
        raise SystemExit(
            f"dataset SHA-256 mismatch: got {dataset_sha}, expected "
            f"{EXPECTED_DATASET_SHA256}"
        )
    eligible, total_records, n_eligible = _scan_dataset(data_path)
    queries, references = _select_sample(
        eligible,
        query_count=query_count,
        reference_count=reference_count,
        seed=seed,
    )
    query_indices = [item.index for item in queries]
    reference_indices = [item.index for item in references]
    wanted = set(query_indices) | set(reference_indices)
    spectra = _load_selected_spectra(data_path, wanted)
    cache_key = _embedding_cache_key(dataset_sha, query_indices, reference_indices)
    query_units, reference_units, cache_used = _embed_selected_split(
        spectra,
        query_indices=query_indices,
        reference_indices=reference_indices,
        cache_path=embedding_cache,
        cache_key=cache_key,
    )
    native = _cosine_matrix(query_units, reference_units)
    alternatives = {
        "clamped_zero": np.maximum(native, 0.0),
        "affine_half": (native + 1.0) / 2.0,
        "nonnegative_coordinate_ablation": _cosine_matrix(
            _nonnegative_ablation(query_units),
            _nonnegative_ablation(reference_units),
        ),
    }
    distributions = {
        "native_signed": _distribution(native),
        **{name: _distribution(scores) for name, scores in alternatives.items()},
    }
    ranking = {
        name: _ranking_metrics(
            scores,
            native,
            query_indices,
            reference_indices,
            spectra,
        )
        for name, scores in alternatives.items()
    }
    contract = {
        "fragment_only_all_references": _contract_failures(
            native, queries, references, spectra
        ),
        "generic_precursor_gate": _contextual_failures(
            native,
            queries,
            references,
            spectra,
            instrument_class="generic",
        ),
        "ion_trap_precursor_gate": _contextual_failures(
            native,
            queries,
            references,
            spectra,
            instrument_class="ion_trap",
        ),
    }
    runtime = time.perf_counter() - started
    output = {
        "issue": 103,
        "status": (
            "measurement only; no scoring policy adopted and production "
            "msmcp.search.similarity.v1 contract unchanged"
        ),
        "provenance": _provenance(
            data_path,
            dataset_sha,
            seed,
            query_count,
            reference_count,
            runtime,
            cache_used,
        ),
        "dataset_record_counts": {
            "total_records": total_records,
            "eligible_records": n_eligible,
        },
        "pair_score_distributions": distributions,
        "threshold_pair_counts": {
            "native_signed": _threshold_counts(native),
            **{name: _threshold_counts(score) for name, score in alternatives.items()},
        },
        "current_contract_failure": contract,
        "ranking_comparison_against_native_signed": ranking,
        "representative_cases": _representative_cases(
            native, alternatives, queries, references, spectra
        ),
        "interpretation_constraints": [
            "Agreement or ranking stability is not analytical accuracy.",
            "Raw cosine is a ranking similarity, not an identification probability or calibrated FDR.",
            "The nonnegative_coordinate_ablation is a diagnostic transformation of the same embeddings, not an MSMCP backend.",
            "Results cover one pinned positive-mode MassBank slice and the pinned DreaMS embedding checkpoint.",
            "Clamping creates ties among all negative candidates and preserves positive-score order only.",
            "Affine rescaling maps raw 0.0 to 0.5 and halves score distances; existing numeric cutoffs change meaning.",
        ],
    }
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--queries", type=int, default=200)
    parser.add_argument("--references", type=int, default=800)
    parser.add_argument("--seed", type=int, default=20261217)
    parser.add_argument("--embedding-cache", type=Path, default=None)
    args = parser.parse_args()
    result = run(
        args.data,
        query_count=args.queries,
        reference_count=args.references,
        seed=args.seed,
        embedding_cache=args.embedding_cache,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    compact = {
        "dataset_records": result["dataset_record_counts"],
        "native_negative_frac": result["pair_score_distributions"]["native_signed"][
            "frac_negative"
        ],
        "clamp_negative_frac": result["pair_score_distributions"]["clamped_zero"][
            "frac_negative"
        ],
        "affine_negative_frac": result["pair_score_distributions"]["affine_half"][
            "frac_negative"
        ],
        "nonnegative_negative_frac": result["pair_score_distributions"][
            "nonnegative_coordinate_ablation"
        ]["frac_negative"],
        "failure_rates": {
            key: value.get(
                "query_failure_rate", value.get("query_failure_rate_among_evaluated")
            )
            for key, value in result["current_contract_failure"].items()
        },
        "ranking_top1": {
            key: value["top1_reference_same_frac"]
            for key, value in result["ranking_comparison_against_native_signed"].items()
        },
        "runtime_seconds": result["provenance"]["runtime_seconds"],
    }
    print(json.dumps(compact, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
