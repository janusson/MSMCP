"""Reproducible statistical validation investigation for issues #12 and #51.

Opt-in research harness; production search is not modified and no p-value,
q-value or FDR claim is activated.  It constructs identity-disjoint MassBank
partitions, measures null score distributions for known-negative targets and
permutation decoys, evaluates the existing fitted GPD tail against held-out
survival and bounded/mixture alternatives, quantifies sample-size and
uncertainty floors, tests empirical FDR where ground truth supports it, and
records performance up to a 100,000-spectrum target.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import random
import time
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from msmcp.library import LibrarySpectrum, iter_msp_spectra
from msmcp.models.null_model import P_FLOOR, TailFit, fit_upper_tail
from msmcp.models.scoring import ClassicalScorer

EXPECTED_DATASET_SHA256 = (
    "cf49e1b293f1c8c1b4a645123638826eea70db656bd76e09ea0c47a1a56fc269"
)
SEED = 20261218
TOLERANCE_DA = 0.02
NEAR_DUPLICATE_SCORE = 0.95
POS_QUERY_TARGET = 200
POS_LIBRARY_TARGET = 10_000
NEG_QUERY_TARGET = 100
NEG_LIBRARY_TARGET = 2_000
EVAL_QUERY_TARGET = 100
EVAL_WRONG_TARGET = 1_900
DECOY_TRAIN = 2_000
DECOY_HOLDOUT = 2_000
EVAL_DECOY_N = 5_000
SCORE_THRESHOLDS = (0.0, 0.01, 0.05, 0.1, 0.2, 0.3, 0.5, 0.7, 0.9)
P_ALPHAS = (0.001, 0.005, 0.01, 0.05, 0.1, 0.25, 0.5)
PRECURSOR_GATES: dict[str, tuple[str, float]] = {
    "generic_5ppm": ("ppm", 5.0),
    "tof_15ppm": ("ppm", 15.0),
    "ion_trap_0.5Da": ("Da", 0.5),
}
MODEL_NAMES = (
    "empirical",
    "fitted_gpd",
    "fitted_gpd_tail05",
    "fitted_gpd_tail20",
    "beta_positive",
)


@dataclass(frozen=True, slots=True)
class Meta:
    index: int
    inchikey: str
    skeleton: str
    precursor_mz: float
    polarity: str
    n_peaks: int
    name: str


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _profile_digest(peaks: Sequence[tuple[float, float]]) -> str:
    """Canonical exact/same-profile digest after L2 intensity normalisation."""
    pairs = sorted((round(float(mz), 4), float(i)) for mz, i in peaks)
    norm = math.sqrt(math.fsum(i * i for _mz, i in pairs))
    if norm == 0.0:
        return "zero"
    canonical = ";".join(f"{mz:.4f}:{(i / norm):.6f}" for mz, i in pairs)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _eligible_meta(spectrum: LibrarySpectrum) -> Meta | None:
    if spectrum.polarity not in ("positive", "negative"):
        return None
    if spectrum.metadata.get("SPECTRUMTYPE") != "MS2":
        return None
    inchikey = spectrum.metadata.get("INCHIKEY", "").strip()
    if not inchikey:
        return None
    skeleton = inchikey.split("-")[0]
    precursor = spectrum.precursor_mz
    if (
        precursor is None
        or not math.isfinite(precursor)
        or not 100.0 <= precursor <= 1200.0
    ):
        return None
    if not 5 <= len(spectrum.peaks) <= 300:
        return None
    if not any(mz < precursor for mz, _i in spectrum.peaks):
        return None
    return Meta(
        index=spectrum.index,
        inchikey=inchikey,
        skeleton=skeleton,
        precursor_mz=float(precursor),
        polarity=spectrum.polarity,
        n_peaks=len(spectrum.peaks),
        name=spectrum.compound_name,
    )


def _scan_metadata(
    path: Path,
) -> tuple[dict[str, list[Meta]], int]:
    by_polarity: dict[str, list[Meta]] = {"positive": [], "negative": []}
    total = 0
    for spectrum in iter_msp_spectra(path):
        total += 1
        meta = _eligible_meta(spectrum)
        if meta is not None:
            by_polarity[meta.polarity].append(meta)
    return by_polarity, total


def _load_selected(path: Path, indices: set[int]) -> dict[int, LibrarySpectrum]:
    selected: dict[int, LibrarySpectrum] = {}
    for spectrum in iter_msp_spectra(path):
        if spectrum.index in indices:
            selected[spectrum.index] = spectrum
            if len(selected) == len(indices):
                break
    missing = indices - set(selected)
    if missing:
        raise RuntimeError(f"{len(missing)} selected spectra not found")
    return selected


def _group_by_skeleton(metas: Sequence[Meta]) -> dict[str, list[Meta]]:
    groups: dict[str, list[Meta]] = defaultdict(list)
    for meta in metas:
        groups[meta.skeleton].append(meta)
    for values in groups.values():
        values.sort(key=lambda item: item.index)
    return groups


def _select_candidate_splits(
    positive: Sequence[Meta],
    negative: Sequence[Meta],
    rng: random.Random,
) -> dict[str, Any]:
    pos_groups = _group_by_skeleton(positive)
    neg_groups = _group_by_skeleton(negative)
    pos_keys = sorted(pos_groups)
    rng.shuffle(pos_keys)
    used_pos: set[str] = set()

    qnull_skeletons = pos_keys[: POS_QUERY_TARGET + 25]
    used_pos.update(qnull_skeletons)
    qnull_indices = [rng.choice(pos_groups[sk]).index for sk in qnull_skeletons]

    full_groups: dict[str, list[Meta]] = defaultdict(list)
    for meta in positive:
        full_groups[meta.inchikey].append(meta)
    for values in full_groups.values():
        values.sort(key=lambda item: item.index)
    full_keys = [
        key
        for key, values in sorted(full_groups.items())
        if len(values) >= 2 and values[0].skeleton not in used_pos
    ]
    rng.shuffle(full_keys)
    qeval_indices: list[int] = []
    qeval_selected_keys = 0
    for key in full_keys:
        if qeval_selected_keys >= EVAL_QUERY_TARGET + 35:
            break
        group = full_groups[key]
        skeleton = group[0].skeleton
        if skeleton in used_pos:
            continue
        chosen = rng.sample(group, 2)
        qeval_indices.extend([chosen[0].index, chosen[1].index])
        used_pos.add(skeleton)
        qeval_selected_keys += 1

    remaining_pos = [sk for sk in sorted(pos_groups) if sk not in used_pos]
    rng.shuffle(remaining_pos)
    lnull_indices: list[int] = []
    lnull_used_sk: set[str] = set()
    per_sk: dict[str, int] = defaultdict(int)
    all_remaining_records = [meta for sk in remaining_pos for meta in pos_groups[sk]]
    rng.shuffle(all_remaining_records)
    for meta in all_remaining_records:
        if per_sk[meta.skeleton] >= 5:
            continue
        lnull_indices.append(meta.index)
        per_sk[meta.skeleton] += 1
        lnull_used_sk.add(meta.skeleton)
        if len(lnull_indices) >= POS_LIBRARY_TARGET + 800:
            break

    remaining_wrong_sk = [sk for sk in remaining_pos if sk not in lnull_used_sk]
    rng.shuffle(remaining_wrong_sk)
    lwrong_indices = [
        rng.choice(pos_groups[sk]).index
        for sk in remaining_wrong_sk[: EVAL_WRONG_TARGET + 300]
    ]

    neg_keys = sorted(neg_groups)
    rng.shuffle(neg_keys)
    qneg_skeletons = neg_keys[: NEG_QUERY_TARGET + 20]
    used_neg = set(qneg_skeletons)
    qneg_indices = [rng.choice(neg_groups[sk]).index for sk in qneg_skeletons]
    remaining_neg = [sk for sk in sorted(neg_groups) if sk not in used_neg]
    rng.shuffle(remaining_neg)
    lneg_indices: list[int] = []
    per_neg: dict[str, int] = defaultdict(int)
    neg_records = [meta for sk in remaining_neg for meta in neg_groups[sk]]
    rng.shuffle(neg_records)
    for meta in neg_records:
        if per_neg[meta.skeleton] >= 5:
            continue
        lneg_indices.append(meta.index)
        per_neg[meta.skeleton] += 1
        if len(lneg_indices) >= NEG_LIBRARY_TARGET + 400:
            break

    return {
        "qnull_indices": qnull_indices,
        "qeval_indices": qeval_indices,
        "lnull_indices": lnull_indices,
        "lwrong_indices": lwrong_indices,
        "qneg_indices": qneg_indices,
        "lneg_indices": lneg_indices,
    }


def _max_scores(
    scorer: ClassicalScorer,
    left: Sequence[LibrarySpectrum],
    right: Sequence[LibrarySpectrum],
) -> tuple[np.ndarray, np.ndarray]:
    """Return ``(max_forward_per_right, max_symmetric_per_right)``.

    Forward scores are computed for all pairs.  Reverse scores are checked only
    for pairs at or above a prefilter (0.90), which catches the classical
    scorer's occasional asymmetry without doubling all scoring work.
    """
    right_peaks = [spectrum.peaks for spectrum in right]
    forward = np.zeros((len(left), len(right)), dtype=np.float64)
    for row, query in enumerate(left):
        forward[row] = scorer.score_many(query.peaks, right_peaks)
    symmetric = forward.copy()
    high_rows, high_cols = np.where(forward >= 0.90)
    for row, col in zip(high_rows.tolist(), high_cols.tolist(), strict=True):
        reverse = scorer.score(right[col].peaks, left[row].peaks)
        if reverse > symmetric[row, col]:
            symmetric[row, col] = reverse
    return forward.max(axis=0), symmetric.max(axis=0)


def _filter_query_set(
    candidates: Sequence[LibrarySpectrum],
    scorer: ClassicalScorer,
    target: int,
) -> tuple[list[LibrarySpectrum], dict[str, int]]:
    accepted: list[LibrarySpectrum] = []
    rejected_duplicate = 0
    rejected_near = 0
    digests: set[str] = set()
    for query in candidates:
        if len(accepted) >= target:
            break
        digest = _profile_digest(query.peaks)
        if digest in digests:
            rejected_duplicate += 1
            continue
        near = False
        for prior in accepted:
            fwd = scorer.score(query.peaks, prior.peaks)
            rev = scorer.score(prior.peaks, query.peaks)
            if max(fwd, rev) >= NEAR_DUPLICATE_SCORE:
                near = True
                break
        if near:
            rejected_near += 1
            continue
        digests.add(digest)
        accepted.append(query)
    return accepted, {
        "candidates": len(candidates),
        "accepted": len(accepted),
        "rejected_exact_duplicate": rejected_duplicate,
        "rejected_near_duplicate": rejected_near,
    }


def _filter_library(
    queries: Sequence[LibrarySpectrum],
    candidates: Sequence[LibrarySpectrum],
    scorer: ClassicalScorer,
    target: int,
    *,
    extra_protect: Sequence[LibrarySpectrum] = (),
) -> tuple[list[LibrarySpectrum], np.ndarray, dict[str, Any]]:
    """Deduplicate and remove cross-partition near-duplicate library spectra."""
    query_digests = {_profile_digest(q.peaks) for q in queries}
    protect_digests = {_profile_digest(item.peaks) for item in extra_protect}
    unique: list[LibrarySpectrum] = []
    seen: set[str] = set()
    exact_duplicate = 0
    for spectrum in candidates:
        digest = _profile_digest(spectrum.peaks)
        if digest in seen:
            exact_duplicate += 1
            continue
        seen.add(digest)
        unique.append(spectrum)
    protected_queries = list(queries) + list(extra_protect)
    max_forward, max_symmetric = _max_scores(scorer, protected_queries, unique)
    query_forward = max_forward
    query_symmetric = max_symmetric
    n_query = len(queries)
    near_removed = 0
    kept: list[LibrarySpectrum] = []
    kept_cols: list[int] = []
    for col, spectrum in enumerate(unique):
        digest = _profile_digest(spectrum.peaks)
        if digest in query_digests or digest in protect_digests:
            continue
        if query_forward[col] >= NEAR_DUPLICATE_SCORE or (
            query_symmetric[col] >= NEAR_DUPLICATE_SCORE
        ):
            near_removed += 1
            continue
        if len(kept) >= target:
            continue
        kept.append(spectrum)
        kept_cols.append(col)
    selected_matrix = np.zeros((n_query, len(kept_cols)), dtype=np.float64)
    if kept_cols:
        # Re-score only selected columns? The forward matrix was computed for
        # query rows against all unique columns; recompute cheaply here to keep
        # exact asymmetric scorer semantics for the final partition.
        ref_peaks = [spectrum.peaks for spectrum in kept]
        for row, query in enumerate(queries):
            selected_matrix[row] = scorer.score_many(query.peaks, ref_peaks)
    pair_forward = selected_matrix
    pair_symmetric = pair_forward.copy()
    hr, hc = np.where(pair_forward >= 0.90)
    for row, col in zip(hr.tolist(), hc.tolist(), strict=True):
        rev = scorer.score(kept[col].peaks, queries[row].peaks)
        if rev > pair_symmetric[row, col]:
            pair_symmetric[row, col] = rev
    info = {
        "candidates": len(candidates),
        "unique_profiles": len(unique),
        "exact_profile_duplicates": exact_duplicate,
        "cross_partition_exact_removed": sum(
            1
            for spectrum in unique
            if _profile_digest(spectrum.peaks) in query_digests
            or _profile_digest(spectrum.peaks) in protect_digests
        ),
        "cross_partition_near_removed": near_removed,
        "accepted": len(kept),
        "max_cross_partition_forward": float(pair_forward.max())
        if pair_forward.size
        else 0.0,
        "max_cross_partition_symmetric": float(pair_symmetric.max())
        if pair_symmetric.size
        else 0.0,
    }
    return kept, selected_matrix, info


def _decoy_spectrum(
    peaks: Sequence[tuple[float, float]], rng: random.Random
) -> list[tuple[float, float]]:
    """Same permutation strategy as legacy ``search._decoy_spectrum``."""
    intensities = [point[1] for point in peaks]
    order = sorted(range(len(peaks)), key=lambda i: peaks[i][0])
    permuted = list(intensities)
    for _ in range(4):
        rng.shuffle(permuted)
        if permuted != intensities:
            break
    else:
        return [(peaks[i][0], intensities[i]) for i in order]
    return [(peaks[i][0], permuted[j]) for j, i in enumerate(order)]


def _permutable(peaks: Sequence[tuple[float, float]]) -> bool:
    return len(peaks) >= 2 and len({point[1] for point in peaks}) >= 2


def _sample_decoy_scores(
    scorer: ClassicalScorer,
    query: LibrarySpectrum,
    source_library: Sequence[LibrarySpectrum],
    n_decoys: int,
    rng: random.Random,
) -> np.ndarray:
    pool = [spectrum for spectrum in source_library if _permutable(spectrum.peaks)]
    if not pool:
        raise RuntimeError("no permutable spectra in library")
    decoys = [
        _decoy_spectrum(pool[rng.randrange(len(pool))].peaks, rng)
        for _ in range(n_decoys)
    ]
    return np.asarray(scorer.score_many(query.peaks, decoys), dtype=np.float64)


def _decoy_source_spectra(
    source_library: Sequence[LibrarySpectrum], n_decoys: int, rng: random.Random
) -> list[list[tuple[float, float]]]:
    pool = [spectrum for spectrum in source_library if _permutable(spectrum.peaks)]
    if not pool:
        raise RuntimeError("no permutable spectra in library")
    return [
        _decoy_spectrum(pool[rng.randrange(len(pool))].peaks, rng)
        for _ in range(n_decoys)
    ]


def _score_decoys(
    scorer: ClassicalScorer,
    queries: Sequence[LibrarySpectrum],
    source_library: Sequence[LibrarySpectrum],
    n_decoys: int,
    seed: int,
) -> np.ndarray:
    matrix = np.zeros((len(queries), n_decoys), dtype=np.float64)
    for row, query in enumerate(queries):
        rng = random.Random(seed + 1009 * row)
        decoys = _decoy_source_spectra(source_library, n_decoys, rng)
        matrix[row] = scorer.score_many(query.peaks, decoys)
    return matrix


@dataclass(frozen=True, slots=True)
class CalibrationModel:
    name: str
    fit: TailFit | None = None
    beta_a: float = 0.0
    beta_b: float = 0.0
    positive_weight: float = 1.0
    empirical_sorted: np.ndarray | None = None

    def survival(self, scores: np.ndarray) -> np.ndarray:
        arr = np.asarray(scores, dtype=np.float64)
        if self.name == "empirical":
            assert self.empirical_sorted is not None
            n = self.empirical_sorted.size
            count_ge = n - np.searchsorted(self.empirical_sorted, arr, side="left")
            return np.minimum(1.0, (1.0 + count_ge) / (1.0 + n))
        if self.fit is not None:
            fit = self.fit
            out = np.empty_like(arr, dtype=np.float64)
            body = arr <= fit.threshold
            if np.any(body):
                n = fit.n
                null = np.asarray(fit.null_sorted, dtype=np.float64)
                count_ge = n - np.searchsorted(null, arr[body], side="left")
                out[body] = np.minimum(1.0, (1.0 + count_ge) / (1.0 + n))
            tail = ~body
            if np.any(tail):
                excess = arr[tail] - fit.threshold
                if fit.xi == 0.0:
                    survival = np.exp(-excess / fit.sigma)
                else:
                    base = 1.0 + fit.xi * excess / fit.sigma
                    survival = np.where(
                        base <= 0.0,
                        0.0,
                        np.power(np.maximum(base, 1e-300), -1.0 / fit.xi),
                    )
                values = (fit.n_exceed / fit.n) * survival
                out[tail] = np.minimum(1.0, np.maximum(values, P_FLOOR))
            return out
        # Zero-inflated Beta on positive scores (bounded support [0, 1]).
        from scipy.special import betainc  # type: ignore[import-untyped]  # pyright: ignore[reportMissingImports]

        out = np.ones_like(arr, dtype=np.float64)
        positive = arr > 0.0
        if np.any(positive):
            clipped = np.clip(arr[positive], 0.0, 1.0)
            sf = betainc(
                self.beta_b,
                self.beta_a,
                np.clip(1.0 - clipped, 0.0, 1.0),
            )
            out[positive] = np.maximum(self.positive_weight * sf, P_FLOOR)
        return np.minimum(1.0, out)


def _fit_beta_positive(scores: np.ndarray) -> tuple[float, float, float]:
    positive = scores[scores > 0.0]
    positive_weight = 1.0 - float(np.mean(scores <= 0.0))
    if positive.size < 2:
        return 1.0, 1.0, positive_weight
    mean = float(np.mean(positive))
    var = float(np.var(positive, ddof=1))
    if mean <= 0.0 or mean >= 1.0 or var <= 0.0:
        return 1.0, 1.0, positive_weight
    common = mean * (1.0 - mean) / var - 1.0
    if common <= 0.0:
        return 1.0, 1.0, positive_weight
    return mean * common, (1.0 - mean) * common, positive_weight


def _fit_models(train_scores: np.ndarray) -> dict[str, CalibrationModel]:
    sorted_scores = np.sort(np.asarray(train_scores, dtype=np.float64))
    empirical = CalibrationModel(name="empirical", empirical_sorted=sorted_scores)
    fitted = CalibrationModel(
        name="fitted_gpd", fit=fit_upper_tail(sorted_scores.tolist())
    )
    tail05 = CalibrationModel(
        name="fitted_gpd_tail05",
        fit=fit_upper_tail(sorted_scores.tolist(), tail_fraction=0.05),
    )
    tail20 = CalibrationModel(
        name="fitted_gpd_tail20",
        fit=fit_upper_tail(sorted_scores.tolist(), tail_fraction=0.20),
    )
    a, b, weight = _fit_beta_positive(sorted_scores)
    beta = CalibrationModel(
        name="beta_positive",
        beta_a=a,
        beta_b=b,
        positive_weight=weight,
    )
    return {
        empirical.name: empirical,
        fitted.name: fitted,
        tail05.name: tail05,
        tail20.name: tail20,
        beta.name: beta,
    }


def _bh_qvalues(p_values: np.ndarray) -> np.ndarray:
    n = p_values.size
    if n == 0:
        return np.asarray([], dtype=np.float64)
    order = np.argsort(p_values, kind="stable")
    sorted_p = p_values[order]
    ranks = np.arange(1, n + 1, dtype=np.float64)
    q_sorted = sorted_p * n / ranks
    q_sorted = np.minimum.accumulate(q_sorted[::-1])[::-1]
    q_sorted = np.clip(q_sorted, 0.0, 1.0)
    q_values = np.empty(n, dtype=np.float64)
    q_values[order] = q_sorted
    return q_values


def _tdc_qvalues(
    target_scores: np.ndarray,
    decoy_scores: np.ndarray,
) -> np.ndarray:
    """Threshold-based target-decoy q-values with a fixed decoy sample."""
    n_targets = target_scores.size
    n_decoy = decoy_scores.size
    if n_targets == 0:
        return np.asarray([], dtype=np.float64)
    decoy_sorted = np.sort(decoy_scores)
    order = np.argsort(-target_scores, kind="stable")
    sorted_target = target_scores[order]
    fdr_by_rank = np.empty(n_targets, dtype=np.float64)
    for idx, score in enumerate(sorted_target):
        target_ge = idx + 1
        decoy_ge = n_decoy - int(np.searchsorted(decoy_sorted, score, side="left"))
        expected_false = 1.0 + decoy_ge * n_targets / n_decoy
        fdr_by_rank[idx] = min(1.0, expected_false / target_ge)
    q_sorted = np.minimum.accumulate(fdr_by_rank[::-1])[::-1]
    q_values = np.empty(n_targets, dtype=np.float64)
    q_values[order] = q_sorted
    return q_values


def _summary_stats(values: np.ndarray) -> dict[str, Any]:
    flat = np.asarray(values, dtype=np.float64).ravel()
    if flat.size == 0:
        return {"n": 0}
    percentiles = {
        f"p{p:g}": float(np.percentile(flat, p))
        for p in (1, 5, 10, 25, 50, 75, 90, 95, 99, 99.9)
    }
    return {
        "n": int(flat.size),
        "min": float(flat.min()),
        "max": float(flat.max()),
        "mean": float(flat.mean()),
        "std": float(flat.std()),
        "zero_count": int(np.sum(flat == 0.0)),
        "zero_fraction": float(np.mean(flat == 0.0)),
        "positive_count": int(np.sum(flat > 0.0)),
        **percentiles,
    }


def _bootstrap_mean_ci(
    values: Sequence[float] | np.ndarray,
    *,
    seed: int,
    n_boot: int = 1000,
) -> dict[str, float]:
    arr = np.asarray(values, dtype=np.float64)
    if arr.size == 0:
        return {"mean": 0.0, "ci_low": 0.0, "ci_high": 0.0}
    rng = np.random.default_rng(seed)
    indices = rng.integers(0, arr.size, size=(n_boot, arr.size))
    means = arr[indices].mean(axis=1)
    return {
        "mean": float(arr.mean()),
        "ci_low": float(np.percentile(means, 2.5)),
        "ci_high": float(np.percentile(means, 97.5)),
    }


def _precursor_mask(
    query_precursor: float,
    library_precursors: np.ndarray,
    unit: str,
    value: float,
) -> np.ndarray:
    diff = np.abs(library_precursors - query_precursor)
    if unit == "Da":
        return diff <= value
    return diff <= value * 1e-6 * query_precursor


def _distribution_strata(
    scores: np.ndarray,
    queries: Sequence[LibrarySpectrum],
    references: Sequence[LibrarySpectrum],
    *,
    query_meta: Mapping[int, Meta],
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "overall": _summary_stats(scores),
        "precursor_gates": {},
        "query_peak_bins": {},
    }
    prec = np.asarray([ref.precursor_mz or 0.0 for ref in references], dtype=np.float64)
    for name, (unit, value) in PRECURSOR_GATES.items():
        selected_rows = []
        n_pairs = 0
        n_queries = 0
        for row, query in enumerate(queries):
            q_prec = query.precursor_mz or 0.0
            mask = _precursor_mask(q_prec, prec, unit, value)
            count = int(mask.sum())
            if count:
                n_queries += 1
                n_pairs += count
                selected_rows.append(scores[row, mask])
        values = (
            np.concatenate(selected_rows)
            if selected_rows
            else np.asarray([], dtype=np.float64)
        )
        result["precursor_gates"][name] = {
            "eligible_pairs": n_pairs,
            "queries_with_eligible": n_queries,
            "stats": _summary_stats(values),
        }
    bins = [
        ("5-20", 5, 20),
        ("21-50", 21, 50),
        ("51-100", 51, 100),
        ("101-300", 101, 300),
    ]
    for label, low, high in bins:
        rows = [
            row for row, query in enumerate(queries) if low <= len(query.peaks) <= high
        ]
        if rows:
            result["query_peak_bins"][label] = {
                "queries": len(rows),
                "n_pairs": int(len(rows) * scores.shape[1]),
                "stats": _summary_stats(scores[rows]),
            }
        else:
            result["query_peak_bins"][label] = {"queries": 0}
    return result


def _survival_curve(scores: np.ndarray, thresholds: Sequence[float]) -> dict[str, Any]:
    flat = scores.ravel()
    n = flat.size
    counts = []
    for threshold in thresholds:
        count = int(np.sum(flat >= threshold))
        counts.append(
            {
                "threshold": float(threshold),
                "count_ge": count,
                "fraction_ge": count / n if n else 0.0,
            }
        )
    return {"n": int(n), "points": counts}


def _model_calibration(
    train_decoys: np.ndarray,
    holdout_decoys: np.ndarray,
    target_scores: np.ndarray,
) -> dict[str, Any]:
    models = _fit_models(train_decoys)
    output: dict[str, Any] = {
        "models": {},
        "fit_parameters": {},
    }
    for name, model in models.items():
        model_out: dict[str, Any] = {
            "holdout_decoy": {},
            "known_negative_target": {},
        }
        for eval_name, eval_scores in (
            ("holdout_decoy", holdout_decoys),
            ("known_negative_target", target_scores),
        ):
            p_values = model.survival(eval_scores)
            cal: dict[str, Any] = {
                "n_scores": int(eval_scores.size),
                "alpha_cdf": {},
                "score_survival": {},
            }
            for alpha in P_ALPHAS:
                frac = float(np.mean(p_values <= alpha))
                cal["alpha_cdf"][f"{alpha:g}"] = {
                    "fraction_p_le_alpha": frac,
                    "excess_over_alpha": frac - alpha,
                }
            for threshold in SCORE_THRESHOLDS:
                observed = float(np.mean(eval_scores >= threshold))
                predicted = float(
                    model.survival(np.asarray([threshold], dtype=np.float64))[0]
                )
                cal["score_survival"][f"{threshold:g}"] = {
                    "observed": observed,
                    "predicted": predicted,
                }
            model_out[eval_name] = cal
        output["models"][name] = model_out
        if model.fit is not None:
            fit = model.fit
            parameters = {
                "model": fit.model,
                "threshold": fit.threshold,
                "n_exceed": fit.n_exceed,
                "xi": fit.xi,
                "sigma": fit.sigma,
                "p_at_1": fit.smallest_attainable_p(),
                "q_floor_m100000": fit.smallest_attainable_q(100_000),
            }
        elif model.name == "empirical":
            assert model.empirical_sorted is not None
            empirical_p = 1.0 / (model.empirical_sorted.size + 1.0)
            parameters = {
                "model": "empirical decoy count",
                "p_at_1": empirical_p,
                "q_floor_m100000": min(1.0, empirical_p * 100_000),
            }
        else:
            parameters = {
                "beta_a": model.beta_a,
                "beta_b": model.beta_b,
                "positive_weight": model.positive_weight,
                "p_at_1": P_FLOOR,
                "q_floor_m100000": min(1.0, P_FLOOR * 100_000),
            }
        output["fit_parameters"][name] = parameters
    return output


def _aggregate_calibration(
    records: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    """Aggregate per-query model calibration without storing huge arrays."""
    agg: dict[str, Any] = {}
    if not records:
        return agg
    for name in MODEL_NAMES:
        model_agg: dict[str, Any] = {
            "holdout_decoy": {},
            "known_negative_target": {},
            "fit_parameters": {},
        }
        # Parameter medians/quantiles
        if name.startswith("fitted_gpd"):
            keys = ("threshold", "xi", "sigma", "p_at_1", "q_floor_m100000")
            params = {
                key: np.asarray(
                    [record["fit_parameters"][name][key] for record in records],
                    dtype=np.float64,
                )
                for key in keys
            }
            fit_summary: dict[str, Any] = {
                key: _summary_stats(values) for key, values in params.items()
            }
            fit_summary["q_floor_gt_fdr_queries"] = int(
                np.sum(params["q_floor_m100000"] > 0.05)
            )
            fit_summary["q_floor_gt_1_queries"] = int(
                np.sum(params["q_floor_m100000"] >= 1.0)
            )
            fit_summary["fallback_to_exponential_queries"] = int(
                sum(
                    "exponential"
                    in str(record["fit_parameters"][name].get("model", ""))
                    for record in records
                )
            )
            fit_summary["threshold_zero_queries"] = int(
                np.sum(params["threshold"] <= 0.0)
            )
            fit_summary["xi_near_upper_limit_queries"] = int(
                np.sum(params["xi"] >= 0.49)
            )
            model_agg["fit_parameters"] = fit_summary
        else:
            for key in (
                "beta_a",
                "beta_b",
                "positive_weight",
                "p_at_1",
                "q_floor_m100000",
            ):
                if key in records[0]["fit_parameters"][name]:
                    values = np.asarray(
                        [record["fit_parameters"][name][key] for record in records],
                        dtype=np.float64,
                    )
                    model_agg["fit_parameters"][key] = _summary_stats(values)
        for eval_name in ("holdout_decoy", "known_negative_target"):
            alphas = {}
            for alpha in P_ALPHAS:
                key = f"{alpha:g}"
                fracs = [
                    record["models"][name][eval_name]["alpha_cdf"][key][
                        "fraction_p_le_alpha"
                    ]
                    for record in records
                ]
                alphas[key] = _bootstrap_mean_ci(
                    fracs, seed=SEED + int(alpha * 1_000_000)
                )
                alphas[key]["alpha"] = alpha
                alphas[key]["excess_over_alpha"] = alphas[key]["mean"] - alpha
                alphas[key]["excess_ci_low"] = alphas[key]["ci_low"] - alpha
                alphas[key]["excess_ci_high"] = alphas[key]["ci_high"] - alpha
            thresholds = {}
            for threshold in SCORE_THRESHOLDS:
                key = f"{threshold:g}"
                obs = [
                    record["models"][name][eval_name]["score_survival"][key]["observed"]
                    for record in records
                ]
                pred = [
                    record["models"][name][eval_name]["score_survival"][key][
                        "predicted"
                    ]
                    for record in records
                ]
                obs_arr = np.asarray(obs, dtype=np.float64)
                pred_arr = np.asarray(pred, dtype=np.float64)
                thresholds[key] = {
                    "mean_observed": float(obs_arr.mean()),
                    "mean_predicted": float(pred_arr.mean()),
                    "mean_difference_observed_minus_predicted": float(
                        (obs_arr - pred_arr).mean()
                    ),
                    "mean_ratio_observed_to_predicted": (
                        float(obs_arr.mean() / pred_arr.mean())
                        if pred_arr.mean() > 0.0
                        else None
                    ),
                    "queries_observed_gt_predicted": int(np.sum(obs_arr > pred_arr)),
                }
            model_agg[eval_name] = {
                "alpha_cdf": alphas,
                "score_survival": thresholds,
            }
        agg[name] = model_agg
    return agg


def _sample_size_experiment(
    query: LibrarySpectrum,
    library: Sequence[LibrarySpectrum],
    scorer: ClassicalScorer,
    seed: int,
) -> dict[str, Any]:
    rng = random.Random(seed)
    n_total = 40_000
    scores = _sample_decoy_scores(scorer, query, library, n_total, rng)
    train_large = scores[:20_000]
    holdout = scores[20_000:]
    thresholds = (0.05, 0.1, 0.2, 0.3, 0.5)
    rows = []
    for n in (500, 1_000, 2_000, 5_000, 10_000, 20_000):
        train = train_large[:n]
        fit = fit_upper_tail(train.tolist())
        row: dict[str, Any] = {
            "n": n,
            "model": fit.model,
            "threshold": fit.threshold,
            "xi": fit.xi,
            "sigma": fit.sigma,
            "p_at_1": fit.smallest_attainable_p(),
            "q_floor_m100000_fitted": fit.smallest_attainable_q(100_000),
            "empirical_floor_p": 1.0 / (n + 1),
            "empirical_floor_q_m100000": min(1.0, 100_000 / (n + 1)),
            "zero_exceedance_95_upper_p": 1.0 - 0.05 ** (1.0 / n),
            "zero_exceedance_95_upper_q_m100000": min(
                1.0, 100_000 * (1.0 - 0.05 ** (1.0 / n))
            ),
            "survival": {},
        }
        vec = np.asarray(thresholds, dtype=np.float64)
        predicted = CalibrationModel(name="fitted", fit=fit).survival(vec)
        for threshold, pred in zip(thresholds, predicted.tolist(), strict=True):
            observed = float(np.mean(holdout >= threshold))
            count = int(np.sum(holdout >= threshold))
            row["survival"][f"{threshold:g}"] = {
                "predicted": pred,
                "holdout_observed": observed,
                "holdout_count_ge": count,
            }
        rows.append(row)
    # Bootstrap tail uncertainty at n=2,000 and n=20,000 on this query.
    boot_rng = np.random.default_rng(seed + 17)
    bootstrap: dict[str, Any] = {}
    for n in (2_000, 20_000):
        p1_values = []
        p05_values = []
        for _ in range(300):
            sample = boot_rng.choice(train_large, size=n, replace=True)
            fit = fit_upper_tail(sample.tolist())
            p1_values.append(fit.smallest_attainable_p())
            p05_values.append(
                float(
                    CalibrationModel(name="fitted", fit=fit).survival(
                        np.asarray([0.5])
                    )[0]
                )
            )
        bootstrap[str(n)] = {
            "p_at_1": _summary_stats(np.asarray(p1_values)),
            "p_at_0.5": _summary_stats(np.asarray(p05_values)),
            "p_at_1_ci95": [
                float(np.percentile(p1_values, 2.5)),
                float(np.percentile(p1_values, 97.5)),
            ],
        }
    return {
        "n_holdout": int(holdout.size),
        "rows": rows,
        "bootstrap": bootstrap,
        "required_n_zero_exceedance_95_q_le_0.05_m100000": math.ceil(
            -math.log(0.05) / 5e-7
        ),
    }


def _evaluate_eval_fdr(
    scores: np.ndarray,
    true_columns: Sequence[int],
    decoys: np.ndarray,
    library_sizes: Sequence[int],
) -> dict[str, Any]:
    n_queries = scores.shape[0]
    fitted_models: list[dict[str, CalibrationModel]] = [
        _fit_models(decoys[row]) for row in range(n_queries)
    ]
    full_p_values: dict[str, np.ndarray] = {}
    for method in MODEL_NAMES:
        matrix = np.zeros(scores.shape, dtype=np.float64)
        for row in range(n_queries):
            matrix[row] = fitted_models[row][method].survival(scores[row])
        full_p_values[method] = matrix
    results: dict[str, Any] = {}
    for m in library_sizes:
        if m > scores.shape[1]:
            continue
        true_cols_sorted = sorted(set(true_columns))
        true_col_set = set(true_cols_sorted)
        wrong_take: list[int] = []
        for col in range(scores.shape[1]):
            if col not in true_col_set:
                wrong_take.append(col)
            if len(true_cols_sorted) + len(wrong_take) >= m:
                break
        chosen_cols = sorted(true_cols_sorted + wrong_take)
        col_map = {col: idx for idx, col in enumerate(chosen_cols)}
        size_results: dict[str, Any] = {}
        for method in [*MODEL_NAMES, "tdc"]:
            q_cutoffs = (0.05, 0.10, 0.20)
            rows: dict[str, Any] = {}
            q_values_matrix: list[np.ndarray] = []
            for row in range(n_queries):
                row_scores = scores[row, chosen_cols]
                if method == "tdc":
                    q_values_matrix.append(_tdc_qvalues(row_scores, decoys[row]))
                else:
                    p_values = full_p_values[method][row, chosen_cols]
                    q_values_matrix.append(_bh_qvalues(p_values))
            true_local = [col_map[true_columns[row]] for row in range(n_queries)]
            for cutoff in q_cutoffs:
                per_query_fdp: list[float] = []
                per_query_disc: list[int] = []
                per_query_false: list[int] = []
                per_query_true_hit: list[int] = []
                total_disc = 0
                total_false = 0
                for row in range(n_queries):
                    selected = q_values_matrix[row] <= cutoff
                    discoveries = int(np.sum(selected))
                    false_discoveries = int(
                        np.sum(selected & (np.arange(m) != true_local[row]))
                    )
                    true_hit = 1 if bool(selected[true_local[row]]) else 0
                    total_disc += discoveries
                    total_false += false_discoveries
                    per_query_disc.append(discoveries)
                    per_query_false.append(false_discoveries)
                    per_query_true_hit.append(true_hit)
                    per_query_fdp.append(
                        false_discoveries / discoveries if discoveries else 0.0
                    )
                fdp_array = np.asarray(per_query_fdp, dtype=np.float64)
                batch = _bootstrap_mean_ci(
                    fdp_array, seed=SEED + m + int(cutoff * 1000)
                )
                rows[f"q{cutoff:g}"] = {
                    "total_discoveries": total_disc,
                    "total_false_discoveries": total_false,
                    "pooled_fdp": total_false / total_disc if total_disc else None,
                    "batch_fdr": batch["mean"],
                    "batch_fdr_ci95": [batch["ci_low"], batch["ci_high"]],
                    "queries_with_discoveries": int(
                        np.sum(np.asarray(per_query_disc) > 0)
                    ),
                    "queries_with_true_discovery": int(sum(per_query_true_hit)),
                    "power_true_compound_discovered": float(
                        np.mean(per_query_true_hit)
                    ),
                    "mean_discoveries_per_query": float(np.mean(per_query_disc)),
                    "mean_false_discoveries_per_query": float(np.mean(per_query_false)),
                }
            size_results[method] = rows
        results[str(m)] = size_results
    return results


def _performance_benchmark(
    path: Path,
    query: LibrarySpectrum,
    decoy_library: Sequence[LibrarySpectrum],
    *,
    max_library: int = 100_000,
) -> dict[str, Any]:
    checkpoints = {100, 1_000, 5_000, 10_000, 25_000, 50_000, 100_000}
    scorer = ClassicalScorer(TOLERANCE_DA)
    started_parse = time.perf_counter()
    n_scored = 0
    score_time = 0.0
    chunk: list[Sequence[tuple[float, float]]] = []
    boundaries: list[tuple[int, float]] = []
    for spectrum in iter_msp_spectra(path):
        if len(spectrum.peaks) < 2:
            continue
        chunk.append(spectrum.peaks)
        if len(chunk) >= 2_000:
            t0 = time.perf_counter()
            scorer.score_many(query.peaks, chunk)
            score_time += time.perf_counter() - t0
            n_scored += len(chunk)
            boundaries.append((n_scored, score_time))
            chunk = []
            if n_scored >= max_library:
                break
    if chunk and n_scored < max_library:
        t0 = time.perf_counter()
        scorer.score_many(query.peaks, chunk)
        score_time += time.perf_counter() - t0
        n_scored += len(chunk)
        boundaries.append((n_scored, score_time))
    parse_time = time.perf_counter() - started_parse - score_time
    boundary_n = np.asarray([0.0] + [item[0] for item in boundaries], dtype=np.float64)
    boundary_t = np.asarray([0.0] + [item[1] for item in boundaries], dtype=np.float64)
    cumulative: dict[str, Any] = {}
    for checkpoint in sorted(checkpoints):
        if n_scored >= checkpoint:
            time_at = float(np.interp(checkpoint, boundary_n, boundary_t))
            cumulative[str(checkpoint)] = {
                "library_spectra": checkpoint,
                "target_scan_scoring_seconds": time_at,
                "seconds_per_pair": time_at / checkpoint,
            }
    # Fixed decoy sample cost (20,000 as in NULL_SAMPLE_SIZE) and fit cost.
    rng = random.Random(SEED + 991)
    t0 = time.perf_counter()
    decoys = _decoy_source_spectra(decoy_library, 20_000, rng)
    decor_gen_time = time.perf_counter() - t0
    t0 = time.perf_counter()
    decoy_scores = scorer.score_many(query.peaks, decoys)
    decoy_score_time = time.perf_counter() - t0
    t0 = time.perf_counter()
    fit_upper_tail(decoy_scores)
    fit_time = time.perf_counter() - t0
    for item in cumulative.values():
        library_spectra = item["library_spectra"]
        item["legacy_40x_decoy_scoring_seconds_estimated"] = (
            item["seconds_per_pair"] * 40 * library_spectra
        )
        item["fixed_20000_decoy_scoring_seconds"] = decoy_score_time
        item["fixed_20000_decoy_generation_seconds"] = decor_gen_time
        item["fit_20000_seconds"] = fit_time
    # Cross-check measured fixed decoy per-pair time against target per-pair.
    return {
        "records_scored": n_scored,
        "max_library_target": max_library,
        "target_scan_scoring_seconds_single_query": score_time,
        "target_scan_seconds_per_pair": score_time / n_scored if n_scored else 0.0,
        "parse_and_iteration_seconds": parse_time,
        "checkpoints": cumulative,
        "fixed_decoy_sample": {
            "n_decoys": 20_000,
            "generation_seconds": decor_gen_time,
            "scoring_seconds": decoy_score_time,
            "fit_seconds": fit_time,
            "total_fixed_seconds": decor_gen_time + decoy_score_time + fit_time,
        },
        "legacy_multiplier_40": {
            "note": (
                "Estimated from measured target-scan seconds/pair x 40 x library "
                "size; each legacy decoy was scored like a target spectrum."
            )
        },
    }


def _select_eval_library(
    qeval: Sequence[LibrarySpectrum],
    true_refs: Sequence[LibrarySpectrum],
    lwrong_candidates: Sequence[LibrarySpectrum],
    scorer: ClassicalScorer,
) -> tuple[
    list[LibrarySpectrum],
    list[LibrarySpectrum],
    list[int],
    dict[str, Any],
]:
    """Build evaluation library with true refs plus wrong refs, guarded for leakage."""
    info: dict[str, Any] = {}
    # Filter true-reference pairs: query/ref must not be exact profile copies.
    accepted_queries: list[LibrarySpectrum] = []
    accepted_refs: list[LibrarySpectrum] = []
    for query, ref in zip(qeval, true_refs, strict=True):
        if _profile_digest(query.peaks) == _profile_digest(ref.peaks):
            continue
        accepted_queries.append(query)
        accepted_refs.append(ref)
    info["queries_with_distinct_true_profile"] = len(accepted_queries)
    # Keep a deterministic set; callers selected enough candidates.
    accepted_queries = accepted_queries[:EVAL_QUERY_TARGET]
    accepted_refs = accepted_refs[: len(accepted_queries)]
    # Prepare evaluation wrong library with protection against query and true refs.
    wrong, _, wrong_info = _filter_library(
        accepted_queries,
        lwrong_candidates,
        scorer,
        EVAL_WRONG_TARGET,
        extra_protect=accepted_refs,
    )
    info["wrong_library"] = wrong_info
    # Remove any query whose own true ref is near-duplicate to another query or
    # whose true ref is near-duplicate to another true ref, keeping evaluation
    # ground truth unambiguous.  Scores are cheap at this size.
    keep_indices: list[int] = []
    for i, (query, _ref) in enumerate(
        zip(accepted_queries, accepted_refs, strict=True)
    ):
        ambiguous = False
        for j, (_other_query, other_ref) in enumerate(
            zip(accepted_queries, accepted_refs, strict=True)
        ):
            if i == j:
                continue
            if (
                max(
                    scorer.score(query.peaks, other_ref.peaks),
                    scorer.score(other_ref.peaks, query.peaks),
                )
                >= NEAR_DUPLICATE_SCORE
            ):
                ambiguous = True
                break
        if not ambiguous:
            keep_indices.append(i)
    final_queries = [accepted_queries[i] for i in keep_indices]
    final_refs = [accepted_refs[i] for i in keep_indices]
    info["queries_final"] = len(final_queries)
    info["queries_removed_cross_near_duplicate"] = len(accepted_queries) - len(
        final_queries
    )
    # Arrange library in shuffled order so tie-breaking does not favor true target.
    entries: list[tuple[LibrarySpectrum, int | None]] = []
    for index, ref in enumerate(final_refs):
        entries.append((ref, index))
    for ref in wrong:
        entries.append((ref, None))
    rng = random.Random(SEED + 12345)
    rng.shuffle(entries)
    library = [entry[0] for entry in entries]
    true_columns = [0] * len(final_queries)
    for col, (_ref, true_index) in enumerate(entries):
        if true_index is not None:
            true_columns[true_index] = col
    return final_queries, library, true_columns, info


def _plots(results: Mapping[str, Any], plots_dir: Path) -> list[str]:
    import matplotlib  # type: ignore[import-not-found]  # pyright: ignore[reportMissingImports]

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt  # type: ignore[import-not-found]  # pyright: ignore[reportMissingImports]

    plots_dir.mkdir(parents=True, exist_ok=True)
    paths: list[str] = []

    # 1. Null score survival (positive scores; zero mass annotated separately).
    survival = results["null_characterization"]["positive"]["score_survival"]
    fig, ax = plt.subplots(figsize=(8, 5))
    series = [
        ("known_negative_target", "known-negative targets", "-o"),
        ("permutation_decoy", "permutation decoys", "--s"),
    ]
    for key, label, style in series:
        points = [point for point in survival[key]["points"] if point["threshold"] > 0]
        ax.loglog(
            [p["threshold"] for p in points],
            [max(p["fraction_ge"], 1e-8) for p in points],
            style,
            label=label,
            markersize=4,
        )
    for gate_name, gate_data in survival["precursor_gates"].items():
        points = [
            point
            for point in gate_data["known_negative_target"]["points"]
            if point["threshold"] > 0
        ]
        if points:
            ax.loglog(
                [p["threshold"] for p in points],
                [max(p["fraction_ge"], 1e-8) for p in points],
                ":",
                label=f"targets {gate_name}",
            )
    ax.set_xlabel("classical cosine score threshold")
    ax.set_ylabel("empirical survival P(score >= t)")
    ax.set_title("MassBank 2026.03 positive-mode null score survival")
    ax.grid(True, which="both", alpha=0.3)
    ax.legend(fontsize=8)
    fig.tight_layout()
    path = plots_dir / "null-score-survival.svg"
    fig.savefig(path)
    plt.close(fig)
    paths.append(path.name)

    # 2. p-value calibration ECDF for models on held-out decoys/targets.
    calibration = results["null_calibration"]["positive"]["aggregate"]
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.5), sharey=True)
    for ax, eval_name, title in (
        (axes[0], "holdout_decoy", "held-out permutation decoys"),
        (axes[1], "known_negative_target", "known-negative target pairs"),
    ):
        alphas = sorted(P_ALPHAS)
        for model_name in MODEL_NAMES:
            means = [
                calibration[model_name][eval_name]["alpha_cdf"][f"{a:g}"]["mean"]
                for a in alphas
            ]
            ax.plot(alphas, means, marker="o", label=model_name)
        ax.plot(
            [min(alphas), max(alphas)],
            [min(alphas), max(alphas)],
            "k--",
            label="uniform",
        )
        ax.set_xscale("log")
        ax.set_xlabel("p-value threshold alpha")
        ax.set_title(title)
        ax.grid(True, which="both", alpha=0.3)
    axes[0].set_ylabel("fraction of p-values <= alpha")
    axes[1].legend(fontsize=7)
    fig.tight_layout()
    path = plots_dir / "pvalue-calibration.svg"
    fig.savefig(path)
    plt.close(fig)
    paths.append(path.name)

    # 3. Upper-tail survival: fitted models vs held-out observed.
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.5), sharey=True)
    for ax, eval_name, title in (
        (axes[0], "holdout_decoy", "held-out decoy tail"),
        (axes[1], "known_negative_target", "known-negative target tail"),
    ):
        thresholds = [t for t in SCORE_THRESHOLDS if t > 0]
        observed = [
            calibration["fitted_gpd"][eval_name]["score_survival"][f"{t:g}"][
                "mean_observed"
            ]
            for t in thresholds
        ]
        ax.loglog(thresholds, [max(v, 1e-8) for v in observed], "ko-", label="observed")
        for model_name in MODEL_NAMES:
            if model_name == "empirical":
                continue
            predicted = [
                calibration[model_name][eval_name]["score_survival"][f"{t:g}"][
                    "mean_predicted"
                ]
                for t in thresholds
            ]
            ax.loglog(
                thresholds,
                [max(v, 1e-12) for v in predicted],
                marker="s",
                label=model_name,
            )
        ax.set_xlabel("score threshold")
        ax.set_title(title)
        ax.grid(True, which="both", alpha=0.3)
    axes[0].set_ylabel("mean survival probability")
    axes[1].legend(fontsize=7)
    fig.tight_layout()
    path = plots_dir / "tail-calibration.svg"
    fig.savefig(path)
    plt.close(fig)
    paths.append(path.name)

    # 4. Significance floors vs library size.
    floors = results["uncertainty_and_floors"]
    sizes = floors["library_sizes"]
    fig, ax = plt.subplots(figsize=(8, 5))
    for label, key, style in (
        ("empirical floor n=2,000", "empirical_floor_n2000", "o-"),
        ("empirical floor n=20,000", "empirical_floor_n20000", "s-"),
        ("95% upper floor n=2,000", "upper95_floor_n2000", "o--"),
        ("95% upper floor n=20,000", "upper95_floor_n20000", "s--"),
        ("fitted GPD median point floor", "fitted_gpd_median_floor", "^-"),
    ):
        ax.plot(sizes, floors[key], style, label=label)
    ax.axhline(0.05, color="k", linestyle=":", label="FDR 0.05")
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel("library size m (targets tested)")
    ax.set_ylabel("minimum attainable BH q (top rank)")
    ax.set_title("Significance floor scaling")
    ax.grid(True, which="both", alpha=0.3)
    ax.legend(fontsize=8)
    fig.tight_layout()
    path = plots_dir / "significance-floors.svg"
    fig.savefig(path)
    plt.close(fig)
    paths.append(path.name)

    # 5. Computational scaling.
    perf = results["performance"]
    checkpoints = perf["checkpoints"]
    xs = sorted(int(k) for k in checkpoints)
    target = [checkpoints[str(x)]["target_scan_scoring_seconds"] for x in xs]
    legacy = [
        checkpoints[str(x)]["legacy_40x_decoy_scoring_seconds_estimated"] for x in xs
    ]
    fixed = [checkpoints[str(x)]["fixed_20000_decoy_scoring_seconds"] for x in xs]
    fig, ax = plt.subplots(figsize=(8, 5))
    ax.loglog(xs, target, "o-", label="one target scan (measured)")
    ax.loglog(xs, legacy, "s--", label="legacy 40x decoy scoring (estimated)")
    ax.loglog(xs, fixed, "^:", label="fixed 20,000 decoy scoring (measured)")
    ax.set_xlabel("library spectra")
    ax.set_ylabel("seconds per query")
    ax.set_title("Computational scaling")
    ax.grid(True, which="both", alpha=0.3)
    ax.legend(fontsize=8)
    fig.tight_layout()
    path = plots_dir / "performance-scaling.svg"
    fig.savefig(path)
    plt.close(fig)
    paths.append(path.name)

    return paths


def run(
    data_path: Path,
    *,
    out_path: Path,
    plots_dir: Path | None,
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
    rng = random.Random(SEED)
    by_polarity, total_records = _scan_metadata(data_path)
    splits = _select_candidate_splits(
        by_polarity["positive"], by_polarity["negative"], rng
    )
    wanted = set()
    for key in (
        "qnull_indices",
        "qeval_indices",
        "lnull_indices",
        "lwrong_indices",
        "qneg_indices",
        "lneg_indices",
    ):
        wanted.update(splits[key])
    spectra = _load_selected(data_path, wanted)
    scorer = ClassicalScorer(TOLERANCE_DA)
    pos_meta = {meta.index: meta for meta in by_polarity["positive"]}
    neg_meta = {meta.index: meta for meta in by_polarity["negative"]}

    # Build query sets, rejecting exact/near duplicate query spectra.
    qnull, qnull_filter = _filter_query_set(
        [spectra[i] for i in splits["qnull_indices"]],
        scorer,
        POS_QUERY_TARGET,
    )
    qneg, qneg_filter = _filter_query_set(
        [spectra[i] for i in splits["qneg_indices"]],
        scorer,
        NEG_QUERY_TARGET,
    )
    qeval_candidates: list[LibrarySpectrum] = []
    true_candidates: list[LibrarySpectrum] = []
    raw_eval = splits["qeval_indices"]
    for pos in range(0, len(raw_eval) - 1, 2):
        q = spectra[raw_eval[pos]]
        r = spectra[raw_eval[pos + 1]]
        if _profile_digest(q.peaks) != _profile_digest(r.peaks):
            qeval_candidates.append(q)
            true_candidates.append(r)
    # Filter evaluation queries for near duplicates while preserving pairs.
    qeval: list[LibrarySpectrum] = []
    trefs: list[LibrarySpectrum] = []
    eval_digests: set[str] = set()
    for query, ref in zip(qeval_candidates, true_candidates, strict=True):
        if len(qeval) >= EVAL_QUERY_TARGET:
            break
        digest = _profile_digest(query.peaks)
        if digest in eval_digests:
            continue
        near = False
        for prior in qeval:
            if (
                max(
                    scorer.score(query.peaks, prior.peaks),
                    scorer.score(prior.peaks, query.peaks),
                )
                >= NEAR_DUPLICATE_SCORE
            ):
                near = True
                break
        if near:
            continue
        eval_digests.add(digest)
        qeval.append(query)
        trefs.append(ref)

    # Libraries and cross-partition leakage guards.
    lnull, scores_qnull_library, lnull_info = _filter_library(
        qnull,
        [spectra[i] for i in splits["lnull_indices"]],
        scorer,
        POS_LIBRARY_TARGET,
    )
    lneg, scores_qneg_library, lneg_info = _filter_library(
        qneg,
        [spectra[i] for i in splits["lneg_indices"]],
        scorer,
        NEG_LIBRARY_TARGET,
    )
    eval_queries, eval_library, true_columns, eval_info = _select_eval_library(
        qeval,
        trefs,
        [spectra[i] for i in splits["lwrong_indices"]],
        scorer,
    )
    scores_eval_library = np.zeros(
        (len(eval_queries), len(eval_library)), dtype=np.float64
    )
    for row, query in enumerate(eval_queries):
        scores_eval_library[row] = scorer.score_many(
            query.peaks, [spectrum.peaks for spectrum in eval_library]
        )

    # Null score distributions: positive and negative held-out slices.
    positive_null: dict[str, Any] = {}
    negative_null: dict[str, Any] = {}
    positive_null["score_stats"] = _distribution_strata(
        scores_qnull_library, qnull, lnull, query_meta=pos_meta
    )
    negative_null["score_stats"] = _distribution_strata(
        scores_qneg_library, qneg, lneg, query_meta=neg_meta
    )
    positive_null["permutation_decoys"] = _score_decoys(
        scorer, qnull[:50], lnull, 2_000, SEED + 77
    )
    negative_null["permutation_decoys"] = _score_decoys(
        scorer, qneg[:30], lneg, 2_000, SEED + 88
    )

    # Per-query decoy model calibration on positive and negative slices.
    calib_records_pos: list[dict[str, Any]] = []
    calib_records_neg: list[dict[str, Any]] = []
    for slice_name, queries, library, target_matrix, records in (
        (
            "positive",
            qnull,
            lnull,
            scores_qnull_library,
            calib_records_pos,
        ),
        (
            "negative",
            qneg,
            lneg,
            scores_qneg_library,
            calib_records_neg,
        ),
    ):
        for row, query in enumerate(queries):
            decoy_rng = random.Random(
                SEED + 5003 * row + (0 if slice_name == "positive" else 1)
            )
            decoys = _decoy_source_spectra(
                library, DECOY_TRAIN + DECOY_HOLDOUT, decoy_rng
            )
            decoy_scores = np.asarray(
                scorer.score_many(query.peaks, decoys), dtype=np.float64
            )
            train = decoy_scores[:DECOY_TRAIN]
            holdout = decoy_scores[DECOY_TRAIN:]
            record = _model_calibration(train, holdout, target_matrix[row])
            records.append(record)

    null_calibration = {
        "positive": {
            "aggregate": _aggregate_calibration(calib_records_pos),
            "queries": len(calib_records_pos),
            "decoy_train": DECOY_TRAIN,
            "decoy_holdout": DECOY_HOLDOUT,
        },
        "negative": {
            "aggregate": _aggregate_calibration(calib_records_neg),
            "queries": len(calib_records_neg),
            "decoy_train": DECOY_TRAIN,
            "decoy_holdout": DECOY_HOLDOUT,
        },
    }

    # Score survival curves for target vs permutation decoys and strata.
    precursor_exchangeability = _precursor_decoy_exchangeability(
        scores_qnull_library,
        qnull,
        lnull,
        scorer,
        SEED + 6151,
    )
    null_characterization = {
        "positive": {
            "precursor_gate_exchangeability": precursor_exchangeability,
            "score_survival": {
                "known_negative_target": _survival_curve(
                    scores_qnull_library, SCORE_THRESHOLDS
                ),
                "permutation_decoy": _survival_curve(
                    positive_null["permutation_decoys"], SCORE_THRESHOLDS
                ),
                "precursor_gates": {
                    name: {
                        "known_negative_target": _precursor_survival(
                            scores_qnull_library,
                            qnull,
                            lnull,
                            unit,
                            value,
                            SCORE_THRESHOLDS,
                        ),
                        "unconditional_permutation_decoy": _survival_curve(
                            positive_null["permutation_decoys"],
                            SCORE_THRESHOLDS,
                        ),
                    }
                    for name, (unit, value) in PRECURSOR_GATES.items()
                },
            },
            "score_stats": positive_null["score_stats"],
            "permutation_decoy_stats": _summary_stats(
                positive_null["permutation_decoys"]
            ),
            "exchangeability": _exchangeability_metrics(
                scores_qnull_library,
                positive_null["permutation_decoys"],
            ),
        },
        "negative": {
            "score_survival": {
                "known_negative_target": _survival_curve(
                    scores_qneg_library, SCORE_THRESHOLDS
                ),
                "permutation_decoy": _survival_curve(
                    negative_null["permutation_decoys"], SCORE_THRESHOLDS
                ),
            },
            "score_stats": negative_null["score_stats"],
            "permutation_decoy_stats": _summary_stats(
                negative_null["permutation_decoys"]
            ),
            "exchangeability": _exchangeability_metrics(
                scores_qneg_library,
                negative_null["permutation_decoys"],
            ),
        },
    }

    # Library-size dependence on positive null slice.
    library_size_results: dict[str, Any] = {}
    for size in (100, 500, 2_000, 5_000, len(lnull)):
        if size > len(lnull):
            continue
        sub = scores_qnull_library[:, :size]
        maxima = sub.max(axis=1)
        library_size_results[str(size)] = {
            "library_size": size,
            "pair_zero_fraction": float(np.mean(sub == 0.0)),
            "pair_mean": float(sub.mean()),
            "query_max_stats": _summary_stats(maxima),
            "exceedances": {
                f"{threshold:g}": int(np.sum(sub >= threshold))
                for threshold in (0.05, 0.1, 0.2, 0.3, 0.5)
            },
        }
    null_characterization["library_size_dependence"] = library_size_results

    # Sample-size experiment and uncertainty floors.
    sample_size = _sample_size_experiment(qnull[0], lnull, scorer, SEED + 4242)
    floor_library_sizes = [
        100,
        200,
        500,
        1_000,
        2_000,
        5_000,
        10_000,
        25_000,
        50_000,
        100_000,
    ]
    fitted_p1 = np.asarray(
        [
            record["fit_parameters"]["fitted_gpd"]["p_at_1"]
            for record in calib_records_pos
        ],
        dtype=np.float64,
    )
    median_p1 = float(np.median(fitted_p1)) if fitted_p1.size else 0.0
    empirical_n2000_uncapped = [m / (2000 + 1) for m in floor_library_sizes]
    empirical_n20000_uncapped = [m / (20000 + 1) for m in floor_library_sizes]
    empirical_n2000 = [min(1.0, value) for value in empirical_n2000_uncapped]
    empirical_n20000 = [min(1.0, value) for value in empirical_n20000_uncapped]
    upper95_n2000_uncapped = [
        m * (1.0 - 0.05 ** (1.0 / 2000)) for m in floor_library_sizes
    ]
    upper95_n20000_uncapped = [
        m * (1.0 - 0.05 ** (1.0 / 20000)) for m in floor_library_sizes
    ]
    upper95_n2000 = [min(1.0, value) for value in upper95_n2000_uncapped]
    upper95_n20000 = [min(1.0, value) for value in upper95_n20000_uncapped]
    fitted_floor_uncapped = [m * median_p1 for m in floor_library_sizes]
    fitted_floor = [min(1.0, value) for value in fitted_floor_uncapped]
    uncertainty_and_floors = {
        "library_sizes": floor_library_sizes,
        "empirical_floor_n2000": empirical_n2000,
        "empirical_floor_n20000": empirical_n20000,
        "upper95_floor_n2000": upper95_n2000,
        "upper95_floor_n20000": upper95_n20000,
        "empirical_floor_n2000_uncapped": empirical_n2000_uncapped,
        "empirical_floor_n20000_uncapped": empirical_n20000_uncapped,
        "upper95_floor_n2000_uncapped": upper95_n2000_uncapped,
        "upper95_floor_n20000_uncapped": upper95_n20000_uncapped,
        "fitted_gpd_median_floor": fitted_floor,
        "fitted_gpd_median_floor_uncapped": fitted_floor_uncapped,
        "median_fitted_p_at_1": median_p1,
        "fitted_p_at_1_quantiles": _summary_stats(fitted_p1),
        "sample_size_experiment": sample_size,
        "note": (
            "Upper 95% floor uses the zero-exceedance one-sided binomial bound "
            "1 - 0.05^(1/n) per decoy sample and BH top-rank factor m; the "
            "fitted GPD point floor is not uncertainty-qualified."
        ),
    }

    # Ground-truth FDR evaluation.
    eval_decoys = _score_decoys(
        scorer, eval_queries, eval_library, EVAL_DECOY_N, SEED + 31337
    )
    eval_sizes = sorted(
        {200, 500, 1000, len(eval_library)} & set(range(100, len(eval_library) + 1))
    )
    eval_fdr = _evaluate_eval_fdr(
        scores_eval_library,
        true_columns,
        eval_decoys,
        eval_sizes,
    )
    eval_true_scores = np.asarray(
        [
            scores_eval_library[row, true_columns[row]]
            for row in range(len(eval_queries))
        ],
        dtype=np.float64,
    )
    eval_top1_true = 0
    for row in range(len(eval_queries)):
        if int(np.argmax(scores_eval_library[row])) == true_columns[row]:
            eval_top1_true += 1

    # Performance benchmark up to 100k target.
    performance = _performance_benchmark(
        data_path, qnull[0], lnull, max_library=100_000
    )

    # Counterexample extraction from aggregated calibration and score samples.
    counterexamples = _extract_counterexamples(
        scores_qnull_library,
        qnull,
        lnull,
        calib_records_pos,
        positive_null["permutation_decoys"],
        sample_size,
        uncertainty_and_floors,
        eval_true_scores,
        eval_fdr,
    )

    results: dict[str, Any] = {
        "issue": "12, 51",
        "status": (
            "research validation only; p-values, q-values and FDR filtering "
            "remain disabled in production search"
        ),
        "provenance": {
            "dataset": {
                "filename": data_path.name,
                "sha256": dataset_sha,
                "expected_sha256": EXPECTED_DATASET_SHA256,
                "sha256_verified": dataset_sha == EXPECTED_DATASET_SHA256,
                "release": "MassBank 2026.03 (NIST format, CC-BY-4.0; DOI 10.5281/zenodo.3378723)",
                "total_records": total_records,
                "eligible_positive": len(by_polarity["positive"]),
                "eligible_negative": len(by_polarity["negative"]),
                "eligibility_filter": (
                    "MS2, positive or negative, InChIKey present, precursor 100-1200 "
                    "Da, 5-300 peaks, at least one peak below precursor"
                ),
            },
            "design": {
                "seed": SEED,
                "tolerance_da": TOLERANCE_DA,
                "near_duplicate_cosine_threshold": NEAR_DUPLICATE_SCORE,
                "identity_unit": "InChIKey connectivity block (first 14 chars)",
                "positive_splits": {
                    "qnull_requested": POS_QUERY_TARGET,
                    "lnull_requested": POS_LIBRARY_TARGET,
                    "lnull_compound_skeletons": len(
                        {
                            spectrum.metadata.get("INCHIKEY", "").split("-")[0]
                            for spectrum in lnull
                        }
                    ),
                    "lneg_compound_skeletons": len(
                        {
                            spectrum.metadata.get("INCHIKEY", "").split("-")[0]
                            for spectrum in lneg
                        }
                    ),
                    "eval_library_compound_skeletons": len(
                        {
                            spectrum.metadata.get("INCHIKEY", "").split("-")[0]
                            for spectrum in eval_library
                        }
                    ),
                    "qnull_filter": qnull_filter,
                    "qneg_filter": qneg_filter,
                    "lnull": lnull_info,
                    "qneg_library": lneg_info,
                    "eval": eval_info,
                },
                "decoy_generation": (
                    "legacy permutation strategy: keep m/z, deterministically "
                    "shuffle intensities (up to 4 attempts), skip non-permutable "
                    "spectra; fit and held-out decoys are separate fixed draws"
                ),
                "python": platform.python_version(),
                "script_sha256": hashlib.sha256(
                    Path(__file__).resolve().read_bytes()
                ).hexdigest(),
            },
            "sample_sizes": {
                "qnull": len(qnull),
                "lnull": len(lnull),
                "qneg": len(qneg),
                "lneg": len(lneg),
                "eval_queries": len(eval_queries),
                "eval_library": len(eval_library),
                "eval_wrong_references": len(eval_library) - len(true_columns),
                "decoy_train_per_query": DECOY_TRAIN,
                "decoy_holdout_per_query": DECOY_HOLDOUT,
                "eval_decoy_per_query": EVAL_DECOY_N,
                "eval_library_sizes_tested": eval_sizes,
            },
        },
        "null_characterization": null_characterization,
        "null_calibration": null_calibration,
        "uncertainty_and_floors": uncertainty_and_floors,
        "ground_truth_evaluation": {
            "n_queries": len(eval_queries),
            "library_size": len(eval_library),
            "true_top1_count": eval_top1_true,
            "true_top1_fraction": eval_top1_true / len(eval_queries),
            "true_target_score_stats": _summary_stats(eval_true_scores),
            "fdr_by_library_size": eval_fdr,
        },
        "performance": performance,
        "counterexamples": counterexamples,
        "limitations": [
            "One MassBank 2026.03 release/slice; positive-mode primary and negative-mode transfer slice.",
            "Ground-truth identity is the library InChIKey annotation; label errors are not independently audited.",
            "Permutation decoys are synthetic null draws, not independent experimental acquisitions; known-negative target pairs include structural analogs, so exchangeability is not assumed.",
            "Rank dependence and correlated pairs within a query mean pair-level counts are not independent trials; query-level calibration and bootstrap CIs are reported.",
            "All score calibration is classical cosine at +/-0.02 Da; embedding and other scorers are not validated.",
            "Fitted-tail point floors do not include model-selection uncertainty; bootstrap and zero-exceedance bounds are reported separately.",
        ],
        "runtime_seconds": time.perf_counter() - started,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(results, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    results["plots"] = _plots(results, plots_dir) if plots_dir is not None else []
    out_path.write_text(
        json.dumps(results, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    return results


def _precursor_survival(
    scores: np.ndarray,
    queries: Sequence[LibrarySpectrum],
    references: Sequence[LibrarySpectrum],
    unit: str,
    value: float,
    thresholds: Sequence[float],
) -> dict[str, Any]:
    prec = np.asarray([ref.precursor_mz or 0.0 for ref in references], dtype=np.float64)
    selected = []
    for row, query in enumerate(queries):
        mask = _precursor_mask(query.precursor_mz or 0.0, prec, unit, value)
        selected.append(scores[row, mask])
    if not selected:
        return {"n": 0, "points": []}
    values = np.concatenate(selected) if selected else np.asarray([], dtype=np.float64)
    return _survival_curve(values, thresholds)


def _precursor_decoy_exchangeability(
    scores: np.ndarray,
    queries: Sequence[LibrarySpectrum],
    library: Sequence[LibrarySpectrum],
    scorer: ClassicalScorer,
    seed: int,
) -> dict[str, Any]:
    """Compare known-negative target tails with precursor-matched decoys."""
    prec = np.asarray([ref.precursor_mz or 0.0 for ref in library], dtype=np.float64)
    output: dict[str, Any] = {}
    for gate_name, (unit, value) in PRECURSOR_GATES.items():
        target_values: list[np.ndarray] = []
        decoy_values: list[float] = []
        queries_with_gate = 0
        decoy_queries = 0
        for row, query in enumerate(queries):
            mask = _precursor_mask(query.precursor_mz or 0.0, prec, unit, value)
            candidates = [library[int(col)] for col in np.flatnonzero(mask)]
            if not candidates:
                continue
            queries_with_gate += 1
            target_values.append(scores[row, mask])
            permutable = [ref for ref in candidates if _permutable(ref.peaks)]
            if not permutable:
                continue
            decoy_queries += 1
            rng = random.Random(seed + 7919 * row + len(gate_name))
            decoys = [
                _decoy_spectrum(permutable[rng.randrange(len(permutable))].peaks, rng)
                for _ in range(100)
            ]
            decoy_values.extend(scorer.score_many(query.peaks, decoys))
        target_concat = (
            np.concatenate(target_values)
            if target_values
            else np.asarray([], dtype=np.float64)
        )
        decoy_array = np.asarray(decoy_values, dtype=np.float64)
        output[gate_name] = {
            "gate": {"unit": unit, "value": value},
            "queries_with_eligible_targets": queries_with_gate,
            "queries_with_eligible_permutable_decoys": decoy_queries,
            "target_pairs": int(target_concat.size),
            "target_stats": _summary_stats(target_concat),
            "precursor_matched_decoy_stats": _summary_stats(decoy_array),
            "exchangeability": _exchangeability_metrics(target_concat, decoy_array)
            if target_concat.size and decoy_array.size
            else {},
        }
    return output


def _exchangeability_metrics(
    target_scores: np.ndarray,
    decoy_scores: np.ndarray,
) -> dict[str, Any]:
    target = np.asarray(target_scores, dtype=np.float64).ravel()
    decoy = np.asarray(decoy_scores, dtype=np.float64).ravel()
    grid = np.union1d(
        np.quantile(target, [0.5, 0.75, 0.9, 0.95, 0.99]),
        np.quantile(decoy, [0.5, 0.75, 0.9, 0.95, 0.99]),
    )
    cdf_diff = []
    for value in grid.tolist():
        cdf_diff.append(
            abs(float(np.mean(target <= value)) - float(np.mean(decoy <= value)))
        )
    out: dict[str, Any] = {
        "target_n": int(target.size),
        "decoy_n": int(decoy.size),
        "zero_fraction_target": float(np.mean(target == 0.0)),
        "zero_fraction_decoy": float(np.mean(decoy == 0.0)),
        "mean_target": float(target.mean()),
        "mean_decoy": float(decoy.mean()),
        "quantile_comparison": {},
        "max_absolute_cdf_difference_on_grid": max(cdf_diff) if cdf_diff else 0.0,
        "survival_ratio_target_to_decoy": {},
    }
    for q in (0.5, 0.9, 0.99, 0.999):
        out["quantile_comparison"][f"p{q * 100:g}"] = {
            "target": float(np.percentile(target, q * 100)),
            "decoy": float(np.percentile(decoy, q * 100)),
        }
    for threshold in (0.05, 0.1, 0.2, 0.3, 0.5):
        t_frac = float(np.mean(target >= threshold))
        d_frac = float(np.mean(decoy >= threshold))
        out["survival_ratio_target_to_decoy"][f"{threshold:g}"] = {
            "target_fraction": t_frac,
            "decoy_fraction": d_frac,
            "ratio": t_frac / d_frac if d_frac > 0.0 else None,
            "target_count": int(np.sum(target >= threshold)),
            "decoy_count": int(np.sum(decoy >= threshold)),
        }
    return out


def _extract_counterexamples(
    target_matrix: np.ndarray,
    queries: Sequence[LibrarySpectrum],
    library: Sequence[LibrarySpectrum],
    calibration_records: Sequence[dict[str, Any]],
    decoy_scores: np.ndarray,
    sample_size: dict[str, Any],
    floors: dict[str, Any],
    eval_true_scores: np.ndarray,
    eval_fdr: dict[str, Any],
) -> dict[str, Any]:
    # Worst optimistic tail: query whose fitted p at score 0.5 is farthest below
    # held-out decoy empirical survival at 0.5.
    worst = None
    for row, record in enumerate(calibration_records):
        fit = record["models"]["fitted_gpd"]["holdout_decoy"]["score_survival"]["0.5"]
        diff = fit["observed"] - fit["predicted"]
        if worst is None or diff > worst["gap_observed_minus_fitted"]:
            worst = {
                "query_index": queries[row].index,
                "query_name": queries[row].compound_name,
                "score_threshold": 0.5,
                "fitted_survival": fit["predicted"],
                "heldout_decoy_observed": fit["observed"],
                "gap_observed_minus_fitted": diff,
            }
    # Highest known-negative target pair after leakage guards.
    flat_idx = int(np.argmax(target_matrix))
    row, col = divmod(flat_idx, target_matrix.shape[1])
    known_wrong_high = {
        "query_index": queries[row].index,
        "query_name": queries[row].compound_name,
        "reference_index": library[col].index,
        "reference_name": library[col].compound_name,
        "score": float(target_matrix[row, col]),
        "query_precursor_mz": queries[row].precursor_mz,
        "reference_precursor_mz": library[col].precursor_mz,
    }
    # Selected floor row at m=100,000 and sample-size n=2,000.
    idx_100k = floors["library_sizes"].index(100_000)
    sample_row = sample_size["rows"][2]  # n=2,000
    eval_200 = eval_fdr.get("200", {})
    fitted_200 = eval_200.get("fitted_gpd", {}).get("q0.05", {})
    empirical_200 = eval_200.get("empirical", {}).get("q0.05", {})
    return {
        "optimistic_tail_example": worst,
        "highest_known_negative_target_pair": known_wrong_high,
        "empirical_fdr_counterexample_m200": {
            "nominal_q": 0.05,
            "fitted_gpd": {
                "batch_fdr": fitted_200.get("batch_fdr"),
                "batch_fdr_ci95": fitted_200.get("batch_fdr_ci95"),
                "total_discoveries": fitted_200.get("total_discoveries"),
                "total_false_discoveries": fitted_200.get("total_false_discoveries"),
                "pooled_fdp": fitted_200.get("pooled_fdp"),
                "power": fitted_200.get("power_true_compound_discovered"),
            },
            "empirical": {
                "batch_fdr": empirical_200.get("batch_fdr"),
                "batch_fdr_ci95": empirical_200.get("batch_fdr_ci95"),
                "total_discoveries": empirical_200.get("total_discoveries"),
                "total_false_discoveries": empirical_200.get("total_false_discoveries"),
                "pooled_fdp": empirical_200.get("pooled_fdp"),
                "power": empirical_200.get("power_true_compound_discovered"),
            },
        },
        "fitted_floor_at_100000": {
            "median_fitted_p_at_1": floors["median_fitted_p_at_1"],
            "fitted_gpd_point_q_floor_m100000": floors["fitted_gpd_median_floor"][
                idx_100k
            ],
            "fitted_gpd_point_q_floor_m100000_uncapped": floors[
                "fitted_gpd_median_floor_uncapped"
            ][idx_100k],
            "empirical_floor_n2000_q_m100000": floors["empirical_floor_n2000"][
                idx_100k
            ],
            "empirical_floor_n2000_q_m100000_uncapped": floors[
                "empirical_floor_n2000_uncapped"
            ][idx_100k],
            "upper95_floor_n2000_q_m100000": floors["upper95_floor_n2000"][idx_100k],
            "upper95_floor_n2000_q_m100000_uncapped": floors[
                "upper95_floor_n2000_uncapped"
            ][idx_100k],
            "fdr_threshold": 0.05,
        },
        "sample_size_floor_example_n2000": {
            "fitted_p_at_1": sample_row["p_at_1"],
            "fitted_q_floor_m100000": sample_row["q_floor_m100000_fitted"],
            "empirical_floor_p": sample_row["empirical_floor_p"],
            "empirical_floor_q_m100000": sample_row["empirical_floor_q_m100000"],
            "zero_exceedance_95_upper_p": sample_row["zero_exceedance_95_upper_p"],
            "zero_exceedance_95_upper_q_m100000": sample_row[
                "zero_exceedance_95_upper_q_m100000"
            ],
            "required_n_for_95_upper_q_le_0.05_at_m100000": sample_size[
                "required_n_zero_exceedance_95_q_le_0.05_m100000"
            ],
        },
        "eval_true_top_scores_available": eval_true_scores.tolist()[:5],
        "eval_fdr_library_sizes": sorted(eval_fdr, key=int),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--plots-dir", type=Path, default=None)
    args = parser.parse_args()
    result = run(
        args.data,
        out_path=args.out,
        plots_dir=args.plots_dir,
    )
    print(
        json.dumps(
            {
                "positive_pairs": result["provenance"]["sample_sizes"]["qnull"]
                * result["provenance"]["sample_sizes"]["lnull"],
                "negative_pairs": result["provenance"]["sample_sizes"]["qneg"]
                * result["provenance"]["sample_sizes"]["lneg"],
                "eval_library": result["provenance"]["sample_sizes"]["eval_library"],
                "runtime_seconds": result["runtime_seconds"],
                "plots": result.get("plots", []),
            },
            indent=2,
            allow_nan=False,
        )
    )


if __name__ == "__main__":
    main()
