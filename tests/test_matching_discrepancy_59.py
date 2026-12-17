"""Regression fixtures for the greedy-matching discrepancy (issue #59).

SYNTHETIC spectra only. The expected MSMCP scores use the current query-order
nearest-neighbour rule; the product-greedy expectations are independent
closed-form/greedy arithmetic for matchms-style maximum-intensity-product
matching. These pin the documented difference without adding a matchms
dependency to the fast suite or changing production scoring.
"""

from __future__ import annotations

import bisect
import functools
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from msmcp.models.scoring import ClassicalScorer
from msmcp.tools.similarity import _cosine_over_all_peaks, _match_peaks

FIXTURE = Path(__file__).parent / "data" / "matching_discrepancy_59.json"
PEAKS = list[tuple[float, float]]


def _fixture() -> dict[str, Any]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _pairs(raw: list[list[int]]) -> list[tuple[int, int]]:
    return [(int(qi), int(ri)) for qi, ri in raw]


def _cosine_score(
    query: PEAKS, reference: PEAKS, matched_pairs: list[tuple[int, int]]
) -> float:
    if not matched_pairs:
        return 0.0
    query_norm = math.sqrt(math.fsum(intensity**2 for _mz, intensity in query))
    reference_norm = math.sqrt(math.fsum(intensity**2 for _mz, intensity in reference))
    if query_norm == 0.0 or reference_norm == 0.0:
        return 0.0
    dot = math.fsum(query[qi][1] * reference[ri][1] for qi, ri in matched_pairs)
    return dot / (query_norm * reference_norm)


def _query_order_nearest_pairs(
    query: PEAKS, reference: PEAKS, tolerance: float
) -> list[tuple[int, int]]:
    ordered = sorted(
        (mz, intensity, index) for index, (mz, intensity) in enumerate(reference)
    )
    mz_values = [item[0] for item in ordered]
    used: set[int] = set()
    pairs: list[tuple[int, int]] = []
    for qi, (qmz, _qint) in enumerate(query):
        lo = bisect.bisect_left(mz_values, qmz - tolerance)
        hi = bisect.bisect_right(mz_values, qmz + tolerance)
        best = -1
        best_distance = float("inf")
        for position in range(lo, hi):
            if position in used:
                continue
            distance = abs(mz_values[position] - qmz)
            if distance < best_distance:
                best_distance = distance
                best = position
        if best >= 0:
            used.add(best)
            pairs.append((qi, ordered[best][2]))
    return pairs


def _product_greedy_pairs(
    query: PEAKS, reference: PEAKS, tolerance: float
) -> list[tuple[int, int]]:
    candidates: list[tuple[float, int, int]] = []
    for qi, (qmz, qint) in enumerate(query):
        for ri, (rmz, rint) in enumerate(reference):
            if abs(qmz - rmz) <= tolerance:
                candidates.append((qint * rint, qi, ri))
    candidates.sort(key=lambda item: -item[0])
    used_q: set[int] = set()
    used_r: set[int] = set()
    pairs: list[tuple[int, int]] = []
    for _product, qi, ri in candidates:
        if qi in used_q or ri in used_r:
            continue
        used_q.add(qi)
        used_r.add(ri)
        pairs.append((qi, ri))
    return pairs


def _exhaustive_optimal_pairs(
    query: PEAKS, reference: PEAKS, tolerance: float
) -> tuple[float, list[tuple[int, int]]]:
    """Independent recursive maximum-weight one-to-one assignment oracle."""

    @functools.cache
    def search(qi: int, used_mask: int) -> tuple[float, tuple[tuple[int, int], ...]]:
        if qi >= len(query):
            return 0.0, ()
        best_value, best_pairs = search(qi + 1, used_mask)
        qmz, qint = query[qi]
        for ri, (rmz, rint) in enumerate(reference):
            if used_mask & (1 << ri):
                continue
            if not (qmz - tolerance <= rmz <= qmz + tolerance):
                continue
            product = qint * rint
            sub_value, sub_pairs = search(qi + 1, used_mask | (1 << ri))
            value = product + sub_value
            if value > best_value + 1e-15 or (
                abs(value - best_value) <= 1e-15 and ((qi, ri), *sub_pairs) < best_pairs
            ):
                best_value, best_pairs = value, ((qi, ri), *sub_pairs)
        return best_value, best_pairs

    total, pairs = search(0, 0)
    return float(total), list(pairs)


@pytest.mark.parametrize(
    "case",
    _fixture()["cases"],
    ids=lambda case: str(case["id"]),
)
def test_fixture_arithmetic_matches_both_rules(case: dict[str, Any]) -> None:
    query = [(float(mz), float(intensity)) for mz, intensity in case["query_peaks"]]
    reference = [
        (float(mz), float(intensity)) for mz, intensity in case["reference_peaks"]
    ]
    tolerance = float(case["tolerance_da"])

    scorer = ClassicalScorer(tolerance=tolerance)
    msmcp_score = scorer.score(query, reference)
    assert msmcp_score == pytest.approx(case["expected_msmcp_query_order_nearest"])
    assert scorer.score_many(query, [reference]) == [pytest.approx(msmcp_score)]
    q_arr = np.asarray(query, dtype=np.float64)
    r_arr = np.asarray(reference, dtype=np.float64)
    matched_q, matched_r, _ = _match_peaks(q_arr, r_arr, tolerance)
    assert _cosine_over_all_peaks(matched_q, matched_r, q_arr, r_arr) == pytest.approx(
        msmcp_score
    )
    assert _query_order_nearest_pairs(query, reference, tolerance) == _pairs(
        case["msmcp_query_order_pairs"]
    )

    greedy_pairs = _product_greedy_pairs(query, reference, tolerance)
    greedy_score = _cosine_score(query, reference, greedy_pairs)
    assert greedy_score == pytest.approx(case["expected_product_greedy"])
    assert set(greedy_pairs) == set(_pairs(case["product_greedy_pairs"]))

    optimal_sum, optimal_pairs = _exhaustive_optimal_pairs(query, reference, tolerance)
    q_norm = math.sqrt(math.fsum(intensity**2 for _mz, intensity in query))
    r_norm = math.sqrt(math.fsum(intensity**2 for _mz, intensity in reference))
    optimal_score = optimal_sum / (q_norm * r_norm)
    if "expected_optimal_assignment" in case:
        assert optimal_score == pytest.approx(case["expected_optimal_assignment"])
        assert set(optimal_pairs) == set(_pairs(case["optimal_assignment_pairs"]))
        # Optimal assignment can never be worse than nearest or product greedy.
        assert optimal_score >= msmcp_score - 1e-12
        assert optimal_score >= greedy_score - 1e-12


def test_contested_example_closed_form_and_query_order_dependence() -> None:
    case = next(
        item
        for item in _fixture()["cases"]
        if item["id"] == "issue_59_contested_single_reference"
    )
    query = [(100.0, 10.0), (100.01, 20.0)]
    reversed_query = list(reversed(query))
    reference = [(100.0, 15.0)]
    scorer = ClassicalScorer(tolerance=0.02)

    assert scorer.score(query, reference) == pytest.approx(10.0 / math.sqrt(500.0))
    assert scorer.score(reversed_query, reference) == pytest.approx(
        20.0 / math.sqrt(500.0)
    )
    assert case["expected_msmcp_reversed_query_order"] == pytest.approx(
        20.0 / math.sqrt(500.0)
    )


def test_query_reference_reversal_asymmetry_fixture() -> None:
    case = next(
        item
        for item in _fixture()["cases"]
        if item["id"] == "query_reference_reversal_asymmetry"
    )
    query = [(100.0, 10.0), (100.03, 10.0)]
    reference = [(100.04, 5.0), (100.08, 5.0)]
    scorer = ClassicalScorer(tolerance=0.05)
    assert scorer.score(query, reference) == pytest.approx(1.0)
    assert scorer.score(reference, query) == pytest.approx(0.5)
    assert case["expected_msmcp_query_reference_reversed"] == 0.5
    assert case["expected_product_greedy"] == 1.0
    assert case["expected_optimal_assignment"] == 1.0


def test_investigation_optimal_oracle_agrees_with_independent_fixture_oracle() -> None:
    module = _investigation_module()
    for case in _fixture()["cases"]:
        query = [(float(mz), float(intensity)) for mz, intensity in case["query_peaks"]]
        reference = [
            (float(mz), float(intensity)) for mz, intensity in case["reference_peaks"]
        ]
        tolerance = float(case["tolerance_da"])
        total, pairs = module._optimal_assignment_pairs_exhaustive(
            query, reference, tolerance
        )
        expected_total, expected_pairs = _exhaustive_optimal_pairs(
            query, reference, tolerance
        )
        assert total == pytest.approx(expected_total)
        assert set(pairs) == set(expected_pairs)
        assert set(pairs) == set(_pairs(case["optimal_assignment_pairs"]))


def test_threshold_crossing_fixture_is_above_and_below_near_duplicate_cutoff() -> None:
    case = next(
        item for item in _fixture()["cases"] if item["id"] == "threshold_crossing_0995"
    )
    threshold = float(case["near_duplicate_threshold"])
    assert case["expected_msmcp_query_order_nearest"] < threshold
    assert case["expected_product_greedy"] >= threshold


def _investigation_module() -> Any:
    import importlib.util
    import sys

    path = (
        Path(__file__).resolve().parents[1]
        / "validation"
        / "matching_discrepancy_59.py"
    )
    spec = importlib.util.spec_from_file_location("_matching_discrepancy_59", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_investigation_metric_helpers_keep_contests_and_crossings_distinct() -> None:
    module = _investigation_module()
    contested_query = ((100.0, 10.0), (100.01, 20.0))
    contested_ref = ((100.0, 15.0),)
    uncontested_query = ((100.0, 10.0), (200.0, 20.0))
    uncontested_ref = ((100.01, 5.0), (200.01, 7.0))
    assert module._contest_count(contested_query, contested_ref, 0.02) == 1
    assert module._contest_count(uncontested_query, uncontested_ref, 0.02) == 0

    msmcp = np.asarray([0.02, 0.4, 0.99])
    matchms = np.asarray([0.9998, 0.4, 0.6])
    differences = module._score_diff_metrics(msmcp, matchms)
    assert differences["exact_agreement_frac"] == pytest.approx(1.0 / 3.0)
    assert differences["matchms_higher_pairs"] == 1
    assert differences["msmcp_higher_pairs"] == 1
    crossings = module._threshold_metrics(msmcp, matchms, (0.995,))
    assert crossings["0.995"] == {
        "msmcp_above": 0,
        "matchms_above": 1,
        "msmcp_only": 0,
        "matchms_only": 1,
        "discordant": 1,
    }


def test_ranking_analysis_reports_disagreement_and_displacement() -> None:
    from types import SimpleNamespace

    module = _investigation_module()
    queries = [SimpleNamespace(uid="Q", inchikey="KEY-A", peaks=())]
    database = [
        SimpleNamespace(uid="A", inchikey="KEY-A", peaks=()),
        SimpleNamespace(uid="B", inchikey="KEY-B", peaks=()),
        SimpleNamespace(uid="C", inchikey="KEY-C", peaks=()),
    ]
    msmcp = np.asarray([[0.9, 0.8, 0.1]])
    matchms = np.asarray([[0.8, 0.9, 0.1]])
    summary, per_query = module._ranking_analysis(
        msmcp,
        matchms,
        queries,
        database,
        {"Q": "KEY-A"},
        strict=False,
    )
    assert summary["top1_reference_record_disagreement_count"] == 1
    assert summary["top1_compound_disagreement_count"] == 1
    assert summary["top_k"]["5"]["reference_set_exact_agreement_count"] == 1
    assert summary["rank_displacement"]["queries_with_any_top10_displacement"] == 1
    assert per_query[0]["max_top10_displacement"] == 1
