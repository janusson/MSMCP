"""Bounded investigation of the greedy-matching discrepancy (issue #59).

Compares MSMCP's current classical scorer, matchms ``CosineGreedy`` and the
qualified MassFlow classical engine on the same pinned MassBank ``2026.03``
slice used by :mod:`validation/similarity_validation.py`.

The experiment is deliberately separate from production scoring semantics: it
reports score differences, ranking impact, threshold crossings, stratified
results and inspectable peak assignments, but changes no MSMCP scoring code.

Run with an environment that has matchms==0.33.1 and the qualified MassFlow
checkout/package available, for example from a MassFlow worktree venv::

    PYTHONPATH=<msmcp>/src:<msmcp>/validation \\
      <MassFlow>/.venv/bin/python validation/matching_discrepancy_59.py \\
      --data /path/to/MassBank_NISTformat.msp \\
      --out validation/massbank-2026.03-matching-discrepancy-59.json
"""

# The optional validation dependencies (matchms and MassFlow) are not installed in
# the runtime or the fast CI suite, so their imports must not fail static checks.
# pyright: reportMissingImports=false

from __future__ import annotations

import argparse
import hashlib
import importlib
import importlib.util
import json
import math
import os
import platform
import random
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np

from msmcp.models.scoring import ClassicalScorer

SEED = 20261014
PRIMARY_TOLERANCE = 0.02
TOLERANCES = (0.01, 0.02, 0.05, 0.1)
THRESHOLDS = (0.5, 0.6, 0.8, 0.9, 0.995)
NEAR_DUPLICATE = 0.995
EXACT_AGREEMENT = 1e-9
PAIR_SAMPLE_SIZE = 20000
RANKING_SUBSET = {"seed": 59, "n_queries": 50, "n_references": 1000}
MASSFLOW_SAMPLE_SIZE = 500
MASSFLOW_PUBLIC_SAMPLE_SIZE = 25
TOP_K = (1, 5, 10)
PEAK_TOTAL_BINS = ((0, 100), (101, 200), (201, 400), (401, 10**9))
QUERY_PEAK_BINS = ((5, 10), (11, 25), (26, 50), (51, 100), (101, 300))
CONTEST_BINS = ((0, 0), (1, 1), (2, 2), (3, 4), (5, 10**9))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_similarity_validation() -> Any:
    path = Path(__file__).with_name("similarity_validation.py")
    spec = importlib.util.spec_from_file_location("_matching_inv_sv", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _bin_label(low: int, high: int) -> str:
    if low == high:
        return str(low)
    return f"{low}-{high}" if high < 10**9 else f"{low}+"


def _distribution(
    values: Sequence[int | float] | np.ndarray,
) -> dict[str, float | int | None]:
    array = np.asarray(values, dtype=float)
    if array.size == 0:
        return {
            "n": 0,
            "mean": None,
            "median": None,
            "p95": None,
            "p99": None,
            "max": None,
        }
    return {
        "n": int(array.size),
        "mean": float(np.mean(array)),
        "median": float(np.median(array)),
        "p95": float(np.percentile(array, 95)),
        "p99": float(np.percentile(array, 99)),
        "max": float(np.max(array)),
    }


def _score_diff_metrics(msmcp: np.ndarray, matchms: np.ndarray) -> dict[str, Any]:
    a = np.asarray(msmcp, dtype=float).reshape(-1)
    b = np.asarray(matchms, dtype=float).reshape(-1)
    if a.size != b.size:
        raise ValueError("score arrays must have equal size")
    delta = np.abs(a - b)
    signed = b - a
    differing = delta > EXACT_AGREEMENT
    return {
        "n_pairs": int(a.size),
        "exact_agreement_frac": float(np.mean(delta <= EXACT_AGREEMENT))
        if a.size
        else 0.0,
        "differing_pairs": int(np.sum(differing)),
        "median_abs_delta": float(np.median(delta)) if a.size else 0.0,
        "mean_abs_delta": float(np.mean(delta)) if a.size else 0.0,
        "p95_abs_delta": float(np.percentile(delta, 95)) if a.size else 0.0,
        "p99_abs_delta": float(np.percentile(delta, 99)) if a.size else 0.0,
        "max_abs_delta": float(np.max(delta)) if a.size else 0.0,
        "mean_signed_matchms_minus_msmcp": float(np.mean(signed)) if a.size else 0.0,
        "matchms_higher_pairs": int(np.sum(signed > EXACT_AGREEMENT)),
        "msmcp_higher_pairs": int(np.sum(signed < -EXACT_AGREEMENT)),
    }


def _threshold_metrics(
    msmcp: np.ndarray, matchms: np.ndarray, thresholds: tuple[float, ...]
) -> dict[str, Any]:
    a = np.asarray(msmcp, dtype=float).reshape(-1)
    b = np.asarray(matchms, dtype=float).reshape(-1)
    out: dict[str, Any] = {}
    for threshold in thresholds:
        a_hi = a >= threshold
        b_hi = b >= threshold
        out[f"{threshold:g}"] = {
            "msmcp_above": int(np.sum(a_hi)),
            "matchms_above": int(np.sum(b_hi)),
            "msmcp_only": int(np.sum(a_hi & ~b_hi)),
            "matchms_only": int(np.sum(~a_hi & b_hi)),
            "discordant": int(np.sum(a_hi != b_hi)),
        }
    return out


def _matrix_threshold_metrics(
    msmcp: np.ndarray, matchms: np.ndarray, thresholds: tuple[float, ...]
) -> dict[str, Any]:
    out = _threshold_metrics(msmcp, matchms, thresholds)
    a = np.asarray(msmcp, dtype=float)
    b = np.asarray(matchms, dtype=float)
    for threshold in thresholds:
        a_counts = np.sum(a >= threshold, axis=1)
        b_counts = np.sum(b >= threshold, axis=1)
        entry = out[f"{threshold:g}"]
        entry["queries_with_candidate_count_change"] = int(np.sum(a_counts != b_counts))
        entry["max_abs_candidate_count_change"] = int(
            np.max(np.abs(a_counts - b_counts))
        )
        entry["total_candidate_count_change"] = int(np.sum(b_counts) - np.sum(a_counts))
    return out


def _contest_count(
    query_peaks: tuple[tuple[float, float], ...],
    reference_peaks: tuple[tuple[float, float], ...],
    tolerance: float,
) -> int:
    """Count peaks with >=2 opposite peaks inside the inclusive tolerance."""
    q_mz = sorted(mz for mz, _intensity in query_peaks)
    r_mz = sorted(mz for mz, _intensity in reference_peaks)
    count = 0
    for mz in q_mz:
        lo = int(np.searchsorted(r_mz, mz - tolerance, side="left"))
        hi = int(np.searchsorted(r_mz, mz + tolerance, side="right"))
        if hi - lo >= 2:
            count += 1
    for mz in r_mz:
        lo = int(np.searchsorted(q_mz, mz - tolerance, side="left"))
        hi = int(np.searchsorted(q_mz, mz + tolerance, side="right"))
        if hi - lo >= 2:
            count += 1
    return count


def _pair_metrics(
    msmcp: np.ndarray,
    matchms: np.ndarray,
    contest_counts: np.ndarray,
    peak_totals: np.ndarray,
    tolerance: float,
) -> dict[str, Any]:
    a = np.asarray(msmcp, dtype=float)
    b = np.asarray(matchms, dtype=float)
    contests = np.asarray(contest_counts, dtype=int)
    totals = np.asarray(peak_totals, dtype=int)
    delta = np.abs(a - b)
    differing = delta > EXACT_AGREEMENT
    contested = contests > 0
    out: dict[str, Any] = {
        "tolerance_da": tolerance,
        "overall": _score_diff_metrics(a, b),
        "threshold_crossings": _threshold_metrics(a, b, THRESHOLDS),
        "contested": {
            "pairs": int(np.sum(contested)),
            "frac_of_pairs": float(np.mean(contested)) if a.size else 0.0,
            "differing_pairs": int(np.sum(differing & contested)),
            "frac_differing": float(np.mean(differing[contested]))
            if np.any(contested)
            else 0.0,
            "median_abs_delta": float(np.median(delta[contested]))
            if np.any(contested)
            else 0.0,
            "p95_abs_delta": float(np.percentile(delta[contested], 95))
            if np.any(contested)
            else 0.0,
            "max_abs_delta": float(np.max(delta[contested]))
            if np.any(contested)
            else 0.0,
        },
        "uncontested": {
            "pairs": int(np.sum(~contested)),
            "differing_pairs": int(np.sum(differing & ~contested)),
            "max_abs_delta": float(np.max(delta[~contested]))
            if np.any(~contested)
            else 0.0,
        },
    }
    out["by_total_peaks"] = {}
    for low, high in PEAK_TOTAL_BINS:
        mask = (totals >= low) & (totals <= high)
        entry: dict[str, Any] = {
            "pairs": int(np.sum(mask)),
            "differing_pairs": int(np.sum(differing & mask)),
            "contested_pairs": int(np.sum(contested & mask)),
            "median_abs_delta": float(np.median(delta[mask])) if np.any(mask) else 0.0,
            "p95_abs_delta": float(np.percentile(delta[mask], 95))
            if np.any(mask)
            else 0.0,
            "max_abs_delta": float(np.max(delta[mask])) if np.any(mask) else 0.0,
        }
        out["by_total_peaks"][_bin_label(low, high)] = entry
    out["by_contest_peak_count"] = {}
    for low, high in CONTEST_BINS:
        mask = (contests >= low) & (contests <= high)
        out["by_contest_peak_count"][_bin_label(low, high)] = {
            "pairs": int(np.sum(mask)),
            "differing_pairs": int(np.sum(differing & mask)),
            "frac_differing": float(np.mean(differing[mask])) if np.any(mask) else 0.0,
            "median_abs_delta": float(np.median(delta[mask])) if np.any(mask) else 0.0,
            "p95_abs_delta": float(np.percentile(delta[mask], 95))
            if np.any(mask)
            else 0.0,
            "max_abs_delta": float(np.max(delta[mask])) if np.any(mask) else 0.0,
        }
    return out


def _matchms_specs(records: list[Any]) -> list[Any]:
    from matchms import Spectrum

    return [
        Spectrum(
            mz=np.asarray([peak[0] for peak in record.peaks], dtype=float),
            intensities=np.asarray([peak[1] for peak in record.peaks], dtype=float),
            metadata={"precursor_mz": 0.0, "id": record.uid},
        )
        for record in records
    ]


def _msmcp_matrix(
    queries: list[Any], database: list[Any], tolerance: float
) -> np.ndarray:
    scorer = ClassicalScorer(tolerance=tolerance)
    references = [record.peaks for record in database]
    return np.asarray(
        [scorer.score_many(query.peaks, references) for query in queries],
        dtype=float,
    )


def _score_field(array: np.ndarray) -> str:
    names = array.dtype.names or ()
    if "score" in names:
        return "score"
    return next(name for name in names if name.endswith("_score"))


def _matchms_matrix(
    query_specs: list[Any], database_specs: list[Any], tolerance: float
) -> np.ndarray:
    from matchms import calculate_scores
    from matchms.similarity import CosineGreedy

    greedy = CosineGreedy(tolerance=tolerance)
    full = calculate_scores(database_specs, query_specs, greedy)
    array = full.scores.to_array()
    assert array is not None and array.dtype.names is not None
    field = _score_field(array)
    return np.asarray(array[field], dtype=float).T


def _matchms_pair_values(
    query_specs: list[Any],
    database_specs: list[Any],
    rows: np.ndarray,
    columns: np.ndarray,
    tolerance: float,
) -> np.ndarray:
    """Score sampled (query, database) indices with matchms sparse_array."""
    from matchms.similarity import CosineGreedy

    greedy = CosineGreedy(tolerance=tolerance)
    if hasattr(greedy, "sparse_array"):
        scored = greedy.sparse_array(
            database_specs,
            query_specs,
            np.asarray(rows, dtype=np.intp),
            np.asarray(columns, dtype=np.intp),
            is_symmetric=False,
            progress_bar=False,
        )
        array = np.asarray(scored)
        if array.dtype.names is None:
            raise RuntimeError("matchms sparse_array did not return a structured array")
        return np.asarray(array[_score_field(array)], dtype=float)
    return np.asarray(
        [
            float(
                np.asarray(
                    greedy.pair(database_specs[int(di)], query_specs[int(qi)])
                ).item()[0]
            )
            for qi, di in zip(columns, rows, strict=False)
        ],
        dtype=float,
    )


def _ranking_analysis(
    msmcp: np.ndarray,
    matchms: np.ndarray,
    queries: list[Any],
    database: list[Any],
    truth: dict[str, str],
    *,
    strict: bool,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    n_queries = len(queries)
    top_k_sets: dict[int, dict[str, Any]] = {
        k: {
            "ref_exact": 0,
            "compound_exact": 0,
            "ref_jaccard": [],
            "compound_jaccard": [],
            "both_hit": 0,
            "msmcp_only": 0,
            "matchms_only": 0,
            "neither": 0,
        }
        for k in TOP_K
    }
    same_top1_ref = 0
    same_top1_compound = 0
    all_displacements: list[int] = []
    per_query: list[dict[str, Any]] = []

    for qi, query in enumerate(queries):
        score_a = np.asarray(msmcp[qi], dtype=float).copy()
        score_b = np.asarray(matchms[qi], dtype=float).copy()
        if strict:
            score_a = np.where(score_a < NEAR_DUPLICATE, score_a, -1.0)
            score_b = np.where(score_b < NEAR_DUPLICATE, score_b, -1.0)
        valid_a = np.flatnonzero(score_a >= 0.0)
        valid_b = np.flatnonzero(score_b >= 0.0)
        order_a = valid_a[np.argsort(-score_a[valid_a], kind="mergesort")]
        order_b = valid_b[np.argsort(-score_b[valid_b], kind="mergesort")]

        if order_a.size and order_b.size:
            top1_ref_same = bool(order_a[0] == order_b[0])
            top1_comp_same = bool(
                database[int(order_a[0])].inchikey == database[int(order_b[0])].inchikey
            )
        else:
            top1_ref_same = bool(order_a.size == order_b.size == 0)
            top1_comp_same = top1_ref_same
        same_top1_ref += int(top1_ref_same)
        same_top1_compound += int(top1_comp_same)

        query_record: dict[str, Any] = {
            "uid": query.uid,
            "query_peaks": len(query.peaks),
            "top1_reference_same": top1_ref_same,
            "top1_compound_same": top1_comp_same,
            "top_k": {},
            "max_top10_displacement": None,
        }
        for k in TOP_K:
            top_a = [int(index) for index in order_a[:k]]
            top_b = [int(index) for index in order_b[:k]]
            ids_a = {database[index].uid for index in top_a}
            ids_b = {database[index].uid for index in top_b}
            union_ids = ids_a | ids_b
            ref_jaccard = len(ids_a & ids_b) / len(union_ids) if union_ids else 1.0
            compounds_a = {database[index].inchikey for index in top_a}
            compounds_b = {database[index].inchikey for index in top_b}
            union_compounds = compounds_a | compounds_b
            compound_jaccard = (
                len(compounds_a & compounds_b) / len(union_compounds)
                if union_compounds
                else 1.0
            )
            true_key = truth[query.uid]
            hit_a = any(database[index].inchikey == true_key for index in top_a)
            hit_b = any(database[index].inchikey == true_key for index in top_b)
            outcome = (
                "both_hit"
                if hit_a and hit_b
                else "msmcp_only"
                if hit_a
                else "matchms_only"
                if hit_b
                else "neither"
            )
            bucket = top_k_sets[k]
            bucket["ref_exact"] += int(ids_a == ids_b)
            bucket["compound_exact"] += int(compounds_a == compounds_b)
            bucket["ref_jaccard"].append(ref_jaccard)
            bucket["compound_jaccard"].append(compound_jaccard)
            bucket[outcome] += 1
            query_record["top_k"][str(k)] = {
                "reference_set_same": ids_a == ids_b,
                "reference_jaccard": ref_jaccard,
                "compound_set_same": compounds_a == compounds_b,
                "compound_jaccard": compound_jaccard,
                "known_compound_hit_outcome": outcome,
            }

        if not strict and order_a.size and order_b.size:
            ranks_a = np.empty(len(database), dtype=int)
            ranks_b = np.empty(len(database), dtype=int)
            ranks_a[order_a] = np.arange(1, order_a.size + 1)
            ranks_b[order_b] = np.arange(1, order_b.size + 1)
            union_top10 = set(order_a[:10]) | set(order_b[:10])
            displacements = [
                abs(int(ranks_a[index]) - int(ranks_b[index]))
                for index in union_top10
                if ranks_a[index] and ranks_b[index]
            ]
            all_displacements.extend(displacements)
            if displacements:
                query_record["max_top10_displacement"] = int(max(displacements))
        per_query.append(query_record)

    top_k_summary: dict[str, Any] = {}
    for k in TOP_K:
        bucket = top_k_sets[k]
        top_k_summary[str(k)] = {
            "reference_set_exact_agreement_count": bucket["ref_exact"],
            "reference_set_exact_agreement_frac": bucket["ref_exact"] / n_queries
            if n_queries
            else 0.0,
            "mean_reference_set_jaccard": float(np.mean(bucket["ref_jaccard"]))
            if n_queries
            else 0.0,
            "compound_set_exact_agreement_count": bucket["compound_exact"],
            "compound_set_exact_agreement_frac": bucket["compound_exact"] / n_queries
            if n_queries
            else 0.0,
            "mean_compound_set_jaccard": float(np.mean(bucket["compound_jaccard"]))
            if n_queries
            else 0.0,
            "known_compound_hit_outcomes": {
                key: bucket[key]
                for key in ("both_hit", "msmcp_only", "matchms_only", "neither")
            },
            "known_compound_hit_discordant_queries": (
                bucket["msmcp_only"] + bucket["matchms_only"]
            ),
        }
    displacement_summary = None
    if not strict:
        per_query_values = [
            int(record["max_top10_displacement"])
            for record in per_query
            if record["max_top10_displacement"] is not None
        ]
        displacement_summary = {
            "top10_union_reference_entries": _distribution(all_displacements),
            "per_query_max_top10_displacement": _distribution(per_query_values),
            "queries_with_any_top10_displacement": sum(
                1 for value in per_query_values if value > 0
            ),
            "queries_with_top10_displacement_gt5": sum(
                1 for value in per_query_values if value > 5
            ),
        }
    summary = {
        "n_queries": n_queries,
        "strict_near_duplicate_filter": strict,
        "near_duplicate_cutoff": NEAR_DUPLICATE if strict else None,
        "ranking_rule": "descending score; stable database order breaks ties",
        "top1_reference_record_agreement_count": same_top1_ref,
        "top1_reference_record_disagreement_count": n_queries - same_top1_ref,
        "top1_compound_agreement_count": same_top1_compound,
        "top1_compound_disagreement_count": n_queries - same_top1_compound,
        "top_k": top_k_summary,
        "rank_displacement": displacement_summary,
    }
    return summary, per_query


def _aggregate_per_query(
    records: list[dict[str, Any]],
) -> dict[str, Any]:
    n = len(records)
    if not n:
        return {"n_queries": 0}
    top1_ref = sum(int(r["top1_reference_same"]) for r in records)
    top1_comp = sum(int(r["top1_compound_same"]) for r in records)
    out: dict[str, Any] = {
        "n_queries": n,
        "top1_reference_record_agreement_frac": top1_ref / n,
        "top1_compound_agreement_frac": top1_comp / n,
    }
    for k in TOP_K:
        key = str(k)
        ref_same = sum(int(r["top_k"][key]["reference_set_same"]) for r in records)
        comp_same = sum(int(r["top_k"][key]["compound_set_same"]) for r in records)
        discordant = sum(
            1
            for r in records
            if r["top_k"][key]["known_compound_hit_outcome"]
            in {"msmcp_only", "matchms_only"}
        )
        out[f"top{k}"] = {
            "reference_set_exact_agreement_frac": ref_same / n,
            "compound_set_exact_agreement_frac": comp_same / n,
            "mean_reference_set_jaccard": float(
                np.mean([r["top_k"][key]["reference_jaccard"] for r in records])
            ),
            "known_compound_hit_discordant_queries": discordant,
        }
    displacements = [
        int(r["max_top10_displacement"])
        for r in records
        if r["max_top10_displacement"] is not None
    ]
    out["max_top10_displacement"] = _distribution(displacements)
    out["queries_with_any_top10_displacement"] = sum(
        1 for value in displacements if value > 0
    )
    return out


def _msmcp_assignments(
    query_peaks: tuple[tuple[float, float], ...],
    reference_peaks: tuple[tuple[float, float], ...],
    tolerance: float,
) -> list[dict[str, Any]]:
    """Reproduce ClassicalScorer's query-order nearest matching with indices."""
    import bisect

    ordered_reference = sorted(
        (
            (float(mz), float(intensity), index)
            for index, (mz, intensity) in enumerate(reference_peaks)
        ),
        key=lambda item: (item[0], item[1]),
    )
    ref_mz = [item[0] for item in ordered_reference]
    used: set[int] = set()
    matches: list[dict[str, Any]] = []
    for query_index, (query_mz, query_intensity) in enumerate(query_peaks):
        q_mz = float(query_mz)
        q_int = float(query_intensity)
        lo = bisect.bisect_left(ref_mz, q_mz - tolerance)
        hi = bisect.bisect_right(ref_mz, q_mz + tolerance)
        best_position = -1
        best_distance = float("inf")
        for position in range(lo, hi):
            if position in used:
                continue
            distance = abs(ref_mz[position] - q_mz)
            if distance < best_distance:
                best_distance = distance
                best_position = position
        if best_position < 0:
            continue
        used.add(best_position)
        r_mz, r_int, original_index = ordered_reference[best_position]
        matches.append(
            {
                "query_peak_index": query_index,
                "reference_peak_index": original_index,
                "query_mz": q_mz,
                "reference_mz": r_mz,
                "query_intensity": q_int,
                "reference_intensity": r_int,
                "mz_residual_da": q_mz - r_mz,
                "product": q_int * r_int,
            }
        )
    return matches


def _contested_candidates(
    query_peaks: tuple[tuple[float, float], ...],
    reference_peaks: tuple[tuple[float, float], ...],
    tolerance: float,
    msmcp_pairs: set[tuple[int, int]],
    matchms_pairs: set[tuple[int, int]],
    *,
    limit: int = 40,
) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    for qi, (qmz, qint) in enumerate(query_peaks):
        for ri, (rmz, rint) in enumerate(reference_peaks):
            if abs(float(qmz) - float(rmz)) <= tolerance:
                candidates.append(
                    {
                        "query_peak_index": qi,
                        "reference_peak_index": ri,
                        "query_mz": float(qmz),
                        "reference_mz": float(rmz),
                        "query_intensity": float(qint),
                        "reference_intensity": float(rint),
                        "product": float(qint) * float(rint),
                        "mz_residual_da": float(qmz) - float(rmz),
                        "selected_by_msmcp": (qi, ri) in msmcp_pairs,
                        "selected_by_matchms": (qi, ri) in matchms_pairs,
                    }
                )
    candidates.sort(
        key=lambda item: (
            -item["product"],
            abs(item["mz_residual_da"]),
            item["query_peak_index"],
            item["reference_peak_index"],
        )
    )
    return candidates[:limit]


def _pair_case(
    query: Any,
    reference: Any,
    *,
    tolerance: float,
    msmcp_score: float,
    matchms_score: float,
    engine: Any,
) -> dict[str, Any]:
    from matchms import Spectrum

    greedy_assignments = importlib.import_module(
        "MassFlow.peak_assignment"
    ).greedy_assignments
    msmcp_matches = _msmcp_assignments(query.peaks, reference.peaks, tolerance)
    q_spec = Spectrum(
        mz=np.asarray([peak[0] for peak in query.peaks], dtype=float),
        intensities=np.asarray([peak[1] for peak in query.peaks], dtype=float),
        metadata={"precursor_mz": 0.0, "id": query.uid},
    )
    r_spec = Spectrum(
        mz=np.asarray([peak[0] for peak in reference.peaks], dtype=float),
        intensities=np.asarray([peak[1] for peak in reference.peaks], dtype=float),
        metadata={"precursor_mz": 0.0, "id": reference.uid},
    )
    assignments = greedy_assignments(engine.similarity_function, r_spec, q_spec)
    matchms_matches = [
        {
            "query_peak_index": item.query_index,
            "reference_peak_index": item.reference_index,
            "query_mz": item.query_mz,
            "reference_mz": item.reference_mz,
            "query_intensity": item.query_intensity,
            "reference_intensity": item.reference_intensity,
            "mz_residual_da": item.mz_residual,
            "product": item.product,
            "score_contribution": item.contribution,
        }
        for item in assignments.assignments
    ]
    msmcp_pairs = {
        (item["query_peak_index"], item["reference_peak_index"])
        for item in msmcp_matches
    }
    matchms_pairs = {
        (item["query_peak_index"], item["reference_peak_index"])
        for item in matchms_matches
    }
    contested = _contest_count(query.peaks, reference.peaks, tolerance)
    return {
        "query_uid": query.uid,
        "reference_uid": reference.uid,
        "query_inchikey": query.inchikey,
        "reference_inchikey": reference.inchikey,
        "query_n_peaks": len(query.peaks),
        "reference_n_peaks": len(reference.peaks),
        "tolerance_da": tolerance,
        "contest_count": contested,
        "contested": contested > 0,
        "msmcp_score": float(msmcp_score),
        "matchms_score": float(matchms_score),
        "abs_delta": abs(float(msmcp_score) - float(matchms_score)),
        "signed_matchms_minus_msmcp": float(matchms_score) - float(msmcp_score),
        "msmcp_matched_peaks": len(msmcp_matches),
        "matchms_matched_peaks": len(matchms_matches),
        "msmcp_assignments": msmcp_matches,
        "matchms_assignments": matchms_matches,
        "matchms_unmatched_query_peak_indices": list(
            assignments.unmatched_query_indices
        ),
        "matchms_unmatched_reference_peak_indices": list(
            assignments.unmatched_reference_indices
        ),
        "msmcp_unmatched_query_peak_indices": [
            index
            for index in range(len(query.peaks))
            if index not in {item["query_peak_index"] for item in msmcp_matches}
        ],
        "contested_candidates": _contested_candidates(
            query.peaks,
            reference.peaks,
            tolerance,
            msmcp_pairs,
            matchms_pairs,
        ),
    }


def _massflow_provenance() -> dict[str, Any]:
    import importlib.metadata

    mf_similarity = importlib.import_module("MassFlow.similarity")
    source_file = getattr(mf_similarity, "__file__", None)
    if not source_file:
        raise RuntimeError("MassFlow.similarity has no source file")
    source_path = Path(source_file).resolve()
    package_dir = source_path.parent
    try:
        version = importlib.metadata.version("massflow-msms")
    except importlib.metadata.PackageNotFoundError:
        version = None
    git_commit = None
    git_dirty = None
    git_root = None
    for parent in [package_dir, *package_dir.parents]:
        if (parent / ".git").exists():
            git_root = parent
            break
    if git_root is not None:
        commit_proc = subprocess.run(
            ["git", "-C", str(git_root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        )
        if commit_proc.returncode == 0:
            git_commit = commit_proc.stdout.strip()
        status_proc = subprocess.run(
            ["git", "-C", str(git_root), "status", "--porcelain"],
            capture_output=True,
            text=True,
            check=False,
        )
        if status_proc.returncode == 0:
            git_dirty = bool(status_proc.stdout.strip())
    return {
        "distribution_version": version,
        "git_commit": git_commit,
        "git_worktree_dirty": git_dirty,
        "similarity_source_sha256": _sha256(source_path),
        "peak_assignment_source_sha256": _sha256(package_dir / "peak_assignment.py"),
    }


def _load_massflow() -> tuple[Any, Any, Any]:
    return (
        importlib.import_module("MassFlow.config"),
        importlib.import_module("MassFlow.similarity"),
        importlib.import_module("MassFlow.peak_assignment"),
    )


def _massflow_engine(mf_config: Any, mf_similarity: Any, tolerance: float) -> Any:
    config = mf_config.SimilarityConfig(
        algorithm="cosine",
        search_domain="hybrid",
        ms1_tolerance=0.02,
        ms2_tolerance=tolerance,
        min_score=0.0,
        min_matched_peaks=0,
        peak_assignment_top_n=0,
    )
    return mf_similarity.SimilarityEngine(config)


def _massflow_public_score(engine: Any, query_spec: Any, reference_spec: Any) -> float:
    scores = engine.batch_score([query_spec], [reference_spec])
    value = float(scores[0])
    if not math.isfinite(value):
        raise RuntimeError("MassFlow batch_score returned a non-finite score")
    return value


def run(
    *,
    data_path: Path,
    out_path: Path | None,
    massflow_root: Path | None,
) -> dict[str, Any]:
    begin = time.perf_counter()
    if massflow_root is not None:
        sys.path.insert(0, str(massflow_root.resolve() / "src"))
    sv = _load_similarity_validation()
    import matchms

    dataset_digest = _sha256(data_path)
    if dataset_digest != sv.MASSBANK_SHA256:
        raise SystemExit(
            "dataset SHA-256 mismatch: "
            f"expected {sv.MASSBANK_SHA256}, got {dataset_digest}"
        )
    load_start = time.perf_counter()
    records = sv.load_records(data_path)
    load_seconds = time.perf_counter() - load_start
    rng = random.Random(SEED)
    queries, database, truth = sv.build_sets(records, rng)
    pair_indices = [
        (rng.randrange(len(queries)), rng.randrange(len(database)))
        for _ in range(PAIR_SAMPLE_SIZE)
    ]
    query_specs = _matchms_specs(queries)
    database_specs = _matchms_specs(database)

    mf_config, mf_similarity, _ = _load_massflow()
    mf_provenance = _massflow_provenance()

    # ---- contested example: independent closed-form arithmetic ------------
    contested_example = {
        "tolerance_da": 0.02,
        "query_peaks": [[100.0, 10.0], [100.01, 20.0]],
        "reference_peaks": [[100.0, 15.0]],
        "msmcp_query_order_nearest": 10.0 / math.sqrt(500.0),
        "matchms_product_greedy": 20.0 / math.sqrt(500.0),
        "ratio_matchms_over_msmcp": 2.0,
        "independent_formula": (
            "query norm = sqrt(10^2 + 20^2) = sqrt(500); "
            "reference norm = 15; matched dot = 10*15 or 20*15"
        ),
        "reversed_query_order_msmcp": 20.0 / math.sqrt(500.0),
        "reversed_query_order_matchms": 20.0 / math.sqrt(500.0),
    }

    # ---- paired comparison across tolerances on the fixed 20k sample ------
    sample_queries = np.asarray([q for q, _ in pair_indices], dtype=int)
    sample_references = np.asarray([d for _, d in pair_indices], dtype=int)
    pair_peak_totals = np.asarray(
        [len(queries[q].peaks) + len(database[d].peaks) for q, d in pair_indices],
        dtype=int,
    )
    pair_contest_counts: dict[float, np.ndarray] = {}
    tolerance_pair_metrics: dict[str, Any] = {}
    pair_sample_scores: dict[float, tuple[np.ndarray, np.ndarray]] = {}
    for tolerance in TOLERANCES:
        scorer = ClassicalScorer(tolerance=tolerance)
        msmcp_scores = np.asarray(
            [
                scorer.score(queries[q].peaks, database[d].peaks)
                for q, d in pair_indices
            ],
            dtype=float,
        )
        matchms_scores = _matchms_pair_values(
            query_specs,
            database_specs,
            sample_references,
            sample_queries,
            tolerance,
        )
        pair_sample_scores[tolerance] = (msmcp_scores, matchms_scores)
        contest_counts = np.asarray(
            [
                _contest_count(queries[q].peaks, database[d].peaks, tolerance)
                for q, d in pair_indices
            ],
            dtype=int,
        )
        pair_contest_counts[tolerance] = contest_counts
        tolerance_pair_metrics[f"{tolerance:g}"] = _pair_metrics(
            msmcp_scores,
            matchms_scores,
            contest_counts,
            pair_peak_totals,
            tolerance,
        )

    # ---- MassFlow implementation and public API comparison ----------------
    massflow_tolerance_results: dict[str, Any] = {}
    massflow_public_results: dict[str, Any] = {}
    massflow_primary_engine = _massflow_engine(
        mf_config, mf_similarity, PRIMARY_TOLERANCE
    )
    sample_count = min(MASSFLOW_SAMPLE_SIZE, len(pair_indices))
    for tolerance in TOLERANCES:
        engine = _massflow_engine(mf_config, mf_similarity, tolerance)
        mf_scores = np.asarray(
            [
                float(
                    np.asarray(
                        engine.similarity_function.pair(
                            database_specs[d], query_specs[q]
                        )
                    ).item()[0]
                )
                for q, d in pair_indices[:sample_count]
            ],
            dtype=float,
        )
        matchms_scores = _matchms_pair_values(
            query_specs,
            database_specs,
            np.asarray([d for _, d in pair_indices[:sample_count]]),
            np.asarray([q for q, _ in pair_indices[:sample_count]]),
            tolerance,
        )
        msmcp_scores = np.asarray(
            [
                ClassicalScorer(tolerance=tolerance).score(
                    queries[q].peaks, database[d].peaks
                )
                for q, d in pair_indices[:sample_count]
            ],
            dtype=float,
        )
        massflow_tolerance_results[f"{tolerance:g}"] = {
            "n_pairs": sample_count,
            "massflow_vs_matchms": _score_diff_metrics(mf_scores, matchms_scores),
            "massflow_vs_msmcp": _score_diff_metrics(mf_scores, msmcp_scores),
        }
        public_pairs = pair_indices[: min(MASSFLOW_PUBLIC_SAMPLE_SIZE, sample_count)]
        public_mf_scores: list[float] = []
        public_reference_scores: list[float] = []
        for q, d in public_pairs:
            q_spec = query_specs[q]
            r_spec = database_specs[d]
            public_mf_scores.append(_massflow_public_score(engine, q_spec, r_spec))
            public_reference_scores.append(
                float(
                    np.asarray(engine.similarity_function.pair(r_spec, q_spec)).item()[
                        0
                    ]
                )
            )
        massflow_public_results[f"{tolerance:g}"] = {
            "n_pairs": len(public_pairs),
            "batch_score_vs_similarity_function_max_abs_delta": float(
                np.max(
                    np.abs(
                        np.asarray(public_mf_scores)
                        - np.asarray(public_reference_scores)
                    )
                )
            )
            if public_mf_scores
            else 0.0,
        }

    # ---- primary full-matrix ranking analysis -----------------------------
    primary_start = time.perf_counter()
    primary_msmcp = _msmcp_matrix(queries, database, PRIMARY_TOLERANCE)
    primary_matchms = _matchms_matrix(query_specs, database_specs, PRIMARY_TOLERANCE)
    primary_matrix_seconds = time.perf_counter() - primary_start
    primary_msmcp_cli = primary_msmcp
    primary_matchms_cli = primary_matchms
    primary_ranking_naive, primary_per_query = _ranking_analysis(
        primary_msmcp_cli,
        primary_matchms_cli,
        queries,
        database,
        truth,
        strict=False,
    )
    primary_ranking_strict, _ = _ranking_analysis(
        primary_msmcp_cli,
        primary_matchms_cli,
        queries,
        database,
        truth,
        strict=True,
    )
    peak_density_ranking: dict[str, Any] = {}
    for low, high in QUERY_PEAK_BINS:
        indices = [
            index
            for index, record in enumerate(primary_per_query)
            if low <= int(record["query_peaks"]) <= high
        ]
        peak_density_ranking[_bin_label(low, high)] = _aggregate_per_query(
            [primary_per_query[index] for index in indices]
        )

    # ---- tolerance-stratified bounded ranking subset ----------------------
    subset_rng = random.Random(RANKING_SUBSET["seed"])
    query_indices = sorted(
        subset_rng.sample(range(len(queries)), RANKING_SUBSET["n_queries"])
    )
    reference_indices = sorted(
        subset_rng.sample(range(len(database)), RANKING_SUBSET["n_references"])
    )
    subset_queries = [queries[index] for index in query_indices]
    subset_database = [database[index] for index in reference_indices]
    subset_query_specs = [query_specs[index] for index in query_indices]
    subset_database_specs = [database_specs[index] for index in reference_indices]
    subset_truth = {query.uid: truth[query.uid] for query in subset_queries}
    tolerance_ranking: dict[str, Any] = {}
    for tolerance in TOLERANCES:
        matrix_a = _msmcp_matrix(subset_queries, subset_database, tolerance)
        matrix_b = _matchms_matrix(subset_query_specs, subset_database_specs, tolerance)
        ranking_naive, _ = _ranking_analysis(
            matrix_a,
            matrix_b,
            subset_queries,
            subset_database,
            subset_truth,
            strict=False,
        )
        ranking_strict, _ = _ranking_analysis(
            matrix_a,
            matrix_b,
            subset_queries,
            subset_database,
            subset_truth,
            strict=True,
        )
        tolerance_ranking[f"{tolerance:g}"] = {
            "n_queries": len(subset_queries),
            "n_references": len(subset_database),
            "query_indices": query_indices,
            "reference_indices": reference_indices,
            "naive": ranking_naive,
            "strict": ranking_strict,
        }

    # ---- representative disagreement cases with assignments ---------------
    abs_delta_matrix = np.abs(primary_msmcp_cli - primary_matchms_cli)
    flat_best = int(np.argmax(abs_delta_matrix))
    best_q, best_d = np.unravel_index(flat_best, abs_delta_matrix.shape)
    representative_cases: list[dict[str, Any]] = []

    def _top_indices(scores: np.ndarray, count: int) -> list[int]:
        return [int(index) for index in np.argsort(-scores, kind="mergesort")[:count]]

    max_case = _pair_case(
        queries[int(best_q)],
        database[int(best_d)],
        tolerance=PRIMARY_TOLERANCE,
        msmcp_score=float(primary_msmcp_cli[int(best_q), int(best_d)]),
        matchms_score=float(primary_matchms_cli[int(best_q), int(best_d)]),
        engine=massflow_primary_engine,
    )
    representative_cases.append(
        {
            "case_type": "maximum_absolute_score_difference",
            "pair": max_case,
        }
    )

    top1_disagreements: list[tuple[float, int, int, int]] = []
    for qi in range(len(queries)):
        order_a = _top_indices(primary_msmcp_cli[qi], 1)
        order_b = _top_indices(primary_matchms_cli[qi], 1)
        if order_a and order_b and order_a[0] != order_b[0]:
            score_gap = abs(
                float(primary_msmcp_cli[qi, order_a[0]])
                - float(primary_matchms_cli[qi, order_b[0]])
            )
            top1_disagreements.append((score_gap, qi, order_a[0], order_b[0]))

    def _top1_case(
        candidates: list[tuple[float, int, int, int]],
    ) -> tuple[int, dict[str, Any]] | None:
        if not candidates:
            return None
        candidates.sort(key=lambda item: (-item[0], item[1]))
        _, qi, da, db = candidates[0]
        context = {
            "query_uid": queries[qi].uid,
            "msmcp_top1": {
                "uid": database[da].uid,
                "inchikey": database[da].inchikey,
                "msmcp_score": float(primary_msmcp_cli[qi, da]),
                "matchms_score": float(primary_matchms_cli[qi, da]),
            },
            "matchms_top1": {
                "uid": database[db].uid,
                "inchikey": database[db].inchikey,
                "msmcp_score": float(primary_msmcp_cli[qi, db]),
                "matchms_score": float(primary_matchms_cli[qi, db]),
            },
            "msmcp_top1_pair": _pair_case(
                queries[qi],
                database[da],
                tolerance=PRIMARY_TOLERANCE,
                msmcp_score=float(primary_msmcp_cli[qi, da]),
                matchms_score=float(primary_matchms_cli[qi, da]),
                engine=massflow_primary_engine,
            ),
            "matchms_top1_pair": _pair_case(
                queries[qi],
                database[db],
                tolerance=PRIMARY_TOLERANCE,
                msmcp_score=float(primary_msmcp_cli[qi, db]),
                matchms_score=float(primary_matchms_cli[qi, db]),
                engine=massflow_primary_engine,
            ),
        }
        return qi, context

    top1_ref_qi: int | None = None
    top1_ref_case = _top1_case(top1_disagreements)
    if top1_ref_case is not None:
        top1_ref_qi, ranking_context = top1_ref_case
        representative_cases.append(
            {"case_type": "top1_reference_disagreement", **ranking_context}
        )

    top1_compound_disagreements: list[tuple[float, int, int, int]] = []
    for qi in range(len(queries)):
        order_a = _top_indices(primary_msmcp_cli[qi], 1)
        order_b = _top_indices(primary_matchms_cli[qi], 1)
        if (
            order_a
            and order_b
            and order_a[0] != order_b[0]
            and database[order_a[0]].inchikey != database[order_b[0]].inchikey
        ):
            score_gap = abs(
                float(primary_msmcp_cli[qi, order_a[0]])
                - float(primary_matchms_cli[qi, order_b[0]])
            )
            top1_compound_disagreements.append((score_gap, qi, order_a[0], order_b[0]))
    if top1_compound_disagreements:
        top1_compound_disagreements.sort(key=lambda item: (-item[0], item[1]))
        if top1_ref_qi is not None and top1_compound_disagreements[0][1] == top1_ref_qi:
            top1_compound_disagreements = [
                item for item in top1_compound_disagreements if item[1] != top1_ref_qi
            ]
        compound_case = _top1_case(top1_compound_disagreements)
        if compound_case is not None:
            _, context = compound_case
            representative_cases.append(
                {"case_type": "top1_compound_disagreement", **context}
            )

    top5_worst: tuple[float, int] | None = None
    for qi, record in enumerate(primary_per_query):
        jaccard = float(record["top_k"]["5"]["reference_jaccard"])
        if jaccard < 1.0:
            candidate = (jaccard, qi)
            if top5_worst is None or candidate < top5_worst:
                top5_worst = candidate
    if top5_worst is not None:
        _, qi = top5_worst
        order_a = _top_indices(primary_msmcp_cli[qi], 5)
        order_b = _top_indices(primary_matchms_cli[qi], 5)
        only_a = [index for index in order_a if index not in order_b]
        only_b = [index for index in order_b if index not in order_a]
        changed_index = only_a[0] if only_a else only_b[0]
        representative_cases.append(
            {
                "case_type": "top5_membership_change",
                "query_uid": queries[qi].uid,
                "msmcp_top5": [
                    {
                        "uid": database[index].uid,
                        "inchikey": database[index].inchikey,
                        "score": float(primary_msmcp_cli[qi, index]),
                    }
                    for index in order_a
                ],
                "matchms_top5": [
                    {
                        "uid": database[index].uid,
                        "inchikey": database[index].inchikey,
                        "score": float(primary_matchms_cli[qi, index]),
                    }
                    for index in order_b
                ],
                "changed_pair": _pair_case(
                    queries[qi],
                    database[changed_index],
                    tolerance=PRIMARY_TOLERANCE,
                    msmcp_score=float(primary_msmcp_cli[qi, changed_index]),
                    matchms_score=float(primary_matchms_cli[qi, changed_index]),
                    engine=massflow_primary_engine,
                ),
            }
        )

    threshold_crossing_case: dict[str, Any] | None = None
    for threshold in (0.995, 0.6):
        a_hi = primary_msmcp_cli >= threshold
        b_hi = primary_matchms_cli >= threshold
        crossing = a_hi != b_hi
        if np.any(crossing):
            crossing_indices = np.argwhere(crossing)
            best_cross = max(
                crossing_indices,
                key=lambda pair: (
                    abs(
                        float(primary_msmcp_cli[tuple(pair)])
                        - float(primary_matchms_cli[tuple(pair)])
                    ),
                    -int(pair[0]),
                    -int(pair[1]),
                ),
            )
            qi, di = int(best_cross[0]), int(best_cross[1])
            threshold_crossing_case = {
                "case_type": "threshold_crossing",
                "threshold": threshold,
                "pair": _pair_case(
                    queries[qi],
                    database[di],
                    tolerance=PRIMARY_TOLERANCE,
                    msmcp_score=float(primary_msmcp_cli[qi, di]),
                    matchms_score=float(primary_matchms_cli[qi, di]),
                    engine=massflow_primary_engine,
                ),
            }
            break
    if threshold_crossing_case is not None:
        representative_cases.append(threshold_crossing_case)

    # ---- compile result and provenance ------------------------------------
    result = {
        "issue": 59,
        "run_provenance": {
            "git_commit": subprocess.run(
                ["git", "rev-parse", "HEAD"],
                capture_output=True,
                text=True,
                check=False,
            ).stdout.strip(),
            "git_worktree_dirty": bool(
                subprocess.run(
                    ["git", "status", "--porcelain"],
                    capture_output=True,
                    text=True,
                    check=False,
                ).stdout.strip()
            ),
            "script_sha256": _sha256(Path(__file__)),
            "python": platform.python_version(),
            "numpy": np.__version__,
            "matchms": getattr(matchms, "__version__", "unknown"),
            "massflow": mf_provenance,
            "runtime_seconds": {
                "record_load": round(load_seconds, 3),
                "primary_full_matrix_scoring": round(primary_matrix_seconds, 3),
                "total": round(time.perf_counter() - begin, 3),
            },
        },
        "dataset": {
            "name": "MassBank",
            "release": sv.MASSBANK_TAG,
            "asset": "MassBank_NISTformat.msp",
            "url": sv.MASSBANK_URL,
            "licence": sv.MASSBANK_LICENCE,
            "doi": sv.MASSBANK_DOI,
            "sha256": dataset_digest,
        },
        "parameters": {
            "seed": SEED,
            "primary_tolerance_da": PRIMARY_TOLERANCE,
            "tolerances_da": list(TOLERANCES),
            "thresholds": list(THRESHOLDS),
            "near_duplicate_cosine": NEAR_DUPLICATE,
            "pair_sample_size": PAIR_SAMPLE_SIZE,
            "ranking_subset": RANKING_SUBSET,
            "massflow_sample_pairs": MASSFLOW_SAMPLE_SIZE,
            "massflow_public_sample_pairs": MASSFLOW_PUBLIC_SAMPLE_SIZE,
            "top_k": list(TOP_K),
            "preprocessing": (
                "same raw peak arrays fed to all scorers; MassBank MSP peaks "
                "are m/z-sorted; no noise filtering, centroiding or external "
                "normalization; all scorers L2-normalize over all peaks and use "
                "mz_power=0, intensity_power=1"
            ),
        },
        "counts": {
            "filtered_records": len(records),
            "queries": len(queries),
            "database": len(database),
        },
        "contested_example": contested_example,
        "massflow_comparison": {
            "sample_note": (
                "bounded implementation check on a deterministic prefix of the "
                "agreement pair sample; full matrices compare MSMCP and matchms"
            ),
            "config": {
                "algorithm": "cosine",
                "search_domain": "hybrid",
                "ms2_tolerance_da_by_stratum": list(TOLERANCES),
                "mz_power": 0.0,
                "intensity_power": 1.0,
                "min_score_for_batch_score_probe": 0.0,
                "min_matched_peaks": 0,
                "include_decoys": False,
            },
            "pair_similarity_function": massflow_tolerance_results,
            "public_batch_score_probe": massflow_public_results,
        },
        "pair_sample_by_tolerance": tolerance_pair_metrics,
        "primary_full_matrix": {
            "tolerance_da": PRIMARY_TOLERANCE,
            "score_differences": _score_diff_metrics(
                primary_msmcp_cli, primary_matchms_cli
            ),
            "threshold_crossings": _matrix_threshold_metrics(
                primary_msmcp_cli, primary_matchms_cli, THRESHOLDS
            ),
            "ranking": {
                "naive": primary_ranking_naive,
                "strict_near_duplicate": primary_ranking_strict,
            },
            "ranking_by_query_peak_count": peak_density_ranking,
        },
        "ranking_by_tolerance_bounded_subset": tolerance_ranking,
        "representative_disagreement_cases": representative_cases,
    }
    if out_path is not None:
        out_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument(
        "--massflow-root",
        type=Path,
        default=None,
        help="Optional path to a MassFlow checkout root if it is not installed.",
    )
    args = parser.parse_args(argv)
    if args.data is not None:
        data_path = args.data
    else:
        env_value = os.environ.get("MSMCP_VALIDATION_DATA", "").strip()
        if not env_value:
            print(
                "matching discrepancy investigation: skipped - no dataset supplied.",
                file=sys.stderr,
            )
            return 0
        data_path = Path(env_value)
    if not data_path.is_file():
        print(f"ERROR: dataset not found: {data_path}", file=sys.stderr)
        return 2
    try:
        result = run(
            data_path=data_path,
            out_path=args.out,
            massflow_root=args.massflow_root,
        )
    except ModuleNotFoundError as exc:
        print(
            "ERROR: this investigation needs matchms==0.33.1 and MassFlow "
            f"available in the interpreter: {exc}",
            file=sys.stderr,
        )
        return 2
    primary = result["primary_full_matrix"]
    print(
        json.dumps(
            {
                "counts": result["counts"],
                "primary_score_differences": primary["score_differences"],
                "primary_ranking": {
                    key: primary["ranking"]["naive"][key]
                    for key in (
                        "top1_reference_record_disagreement_count",
                        "top1_compound_disagreement_count",
                    )
                },
                "runtime_seconds": result["run_provenance"]["runtime_seconds"],
                "representative_cases": [
                    case["case_type"]
                    for case in result["representative_disagreement_cases"]
                ],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
