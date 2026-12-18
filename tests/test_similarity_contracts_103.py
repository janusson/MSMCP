"""Synthetic tests for isolated similarity-contract prototypes (issue #103)."""

from __future__ import annotations

import itertools
import math
import sys
from pathlib import Path
from typing import Any

import pytest


def _contracts() -> Any:
    import importlib.util

    path = (
        Path(__file__).resolve().parents[1]
        / "validation"
        / "similarity_contracts_103.py"
    )
    spec = importlib.util.spec_from_file_location("similarity_contracts_103", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("score", [-1.0, -0.30254, 0.0, 0.98671, 1.0])
def test_signed_contract_preserves_raw_cosine_and_fails_closed(score: float) -> None:
    c = _contracts()
    assert c.SIGNED_V1ALPHA.apply(score) == score
    assert c.SIGNED_V1ALPHA.is_probability is False
    assert "not a probability" in c.SIGNED_V1ALPHA.disclosure.lower()
    for invalid in (-1.0001, 1.0001, math.nan, math.inf):
        with pytest.raises(c.ScoreContractError):
            c.SIGNED_V1ALPHA.apply(invalid)


def test_current_contract_rejects_signed_negative_but_accepts_unit_interval() -> None:
    c = _contracts()
    assert c.CURRENT_V1.apply(0.0) == 0.0
    assert c.CURRENT_V1.apply(1.0) == 1.0
    with pytest.raises(c.ScoreContractError):
        c.CURRENT_V1.apply(-0.01)


def test_affine_contract_preserves_order_ties_and_maps_orthogonal_to_half() -> None:
    c = _contracts()
    scores = [-0.30254, -0.1, -0.1, 0.0, 0.25, 0.98671]
    signed = [c.SIGNED_V1ALPHA.apply(value) for value in scores]
    affine = [c.AFFINE_V1ALPHA.apply(value) for value in scores]
    assert c.AFFINE_V1ALPHA.apply(0.0) == pytest.approx(0.5)
    assert c.AFFINE_V1ALPHA.apply(-0.30254) == pytest.approx(0.34873)
    assert affine == sorted(affine)
    assert [math.isclose(a, b) for a, b in itertools.pairwise(affine)] == [
        math.isclose(a, b) for a, b in itertools.pairwise(signed)
    ]
    assert affine[1] == affine[2]
    assert "re-qualified" in c.AFFINE_V1ALPHA.disclosure


def test_clamped_contract_creates_artificial_ties_among_negatives() -> None:
    c = _contracts()
    assert c.CLAMPED_V1ALPHA.apply(-0.30254) == 0.0
    assert c.CLAMPED_V1ALPHA.apply(-0.1) == 0.0
    assert c.CLAMPED_V1ALPHA.preserves_strict_order is False
    assert c.CLAMPED_V1ALPHA.preserves_ties is False
    assert "tie" in c.CLAMPED_V1ALPHA.disclosure.lower()


def test_presentation_preserves_raw_score_without_probability_semantics() -> None:
    c = _contracts()
    negative = c.present_signed_similarity(-0.30254)
    zero = c.present_signed_similarity(0.0)
    positive = c.present_signed_similarity(0.98671)
    assert negative["raw_score"] == -0.30254
    assert negative["presentation_label"] == "negative_anti_correlated"
    assert zero["presentation_label"] == "orthogonal"
    assert positive["presentation_label"] == "positive_correlated"
    assert all(item["is_probability"] is False for item in (negative, zero, positive))
