"""Regression tests for the owner-adopted signed embedding contract (#103)."""

from __future__ import annotations

import math

import pytest

from msmcp.errors import MsmcpError
from msmcp.models.scoring import (
    CLASSICAL_SIMILARITY_CONTRACT,
    SIGNED_EMBEDDING_CONTRACT,
    similarity_contract_for,
    validate_similarity_score,
)
from msmcp.tools import search


def test_contract_ids_are_method_specific() -> None:
    assert similarity_contract_for("classical") == CLASSICAL_SIMILARITY_CONTRACT
    assert similarity_contract_for("dreams") == SIGNED_EMBEDDING_CONTRACT
    assert similarity_contract_for("lsm-ms2") == SIGNED_EMBEDDING_CONTRACT
    with pytest.raises(ValueError, match="Unknown scoring method"):
        similarity_contract_for("unknown")


def test_classical_stays_bounded_to_unit_interval() -> None:
    for score in (0.0, 0.5, 1.0):
        validate_similarity_score(score, "classical")
    for invalid in (-0.01, 1.01, math.nan, math.inf, -math.inf):
        with pytest.raises(MsmcpError, match=r"\[0, 1\]"):
            validate_similarity_score(invalid, "classical")


@pytest.mark.parametrize("method", ["dreams", "lsm-ms2"])
def test_embedding_accepts_finite_signed_cosine_and_fails_closed(
    method: search.ScoringMethod,
) -> None:
    for score in (-1.0, -0.30254, 0.0, 0.98671, 1.0):
        validate_similarity_score(score, method)
    for invalid in (-1.01, 1.01, math.nan, math.inf, -math.inf):
        with pytest.raises(MsmcpError, match=r"\[-1, 1\]"):
            validate_similarity_score(invalid, method)


def test_classical_validation_stays_exact() -> None:
    """Endpoint tolerance applies only to the signed embedding contract."""
    for invalid in (
        math.nextafter(0.0, -math.inf),
        math.nextafter(1.0, math.inf),
        1.0 + 5e-13,
    ):
        with pytest.raises(MsmcpError, match=r"\[0, 1\]"):
            validate_similarity_score(invalid, "classical")


@pytest.mark.parametrize("method", ["dreams", "lsm-ms2"])
def test_embedding_endpoint_roundoff_snaps_to_bound(
    method: search.ScoringMethod,
) -> None:
    for raw, expected in (
        (math.nextafter(1.0, math.inf), 1.0),
        (math.nextafter(-1.0, -math.inf), -1.0),
        (1.0 + 5e-13, 1.0),
        (-1.0 - 5e-13, -1.0),
    ):
        snapped = validate_similarity_score(raw, method)
        assert snapped == expected
        assert -1.0 <= snapped <= 1.0
    for valid in (-1.0, -0.5, 0.0, 0.5, 1.0):
        assert validate_similarity_score(valid, method) == valid


@pytest.mark.parametrize("method", ["dreams", "lsm-ms2"])
def test_embedding_genuinely_out_of_range_is_rejected(
    method: search.ScoringMethod,
) -> None:
    for invalid in (
        1.0 + 1e-9,
        -1.0 - 1e-9,
        1.01,
        -1.01,
        2.0,
        -2.0,
        math.nan,
        math.inf,
        -math.inf,
    ):
        with pytest.raises(MsmcpError, match=r"\[-1, 1\]"):
            validate_similarity_score(invalid, method)
