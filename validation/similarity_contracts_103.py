"""Isolated versioned similarity-contract prototypes for issue #103.

This module is experimental and is not imported by production search.  It
defines explicit contracts for raw signed cosine similarity and distinguishes
mathematical similarity from probability, confidence or statistical
significance.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

CONTRACT_CURRENT: Final = "msmcp.search.similarity.v1"
CONTRACT_SIGNED: Final = "msmcp.search.similarity.embedding.signed.v1alpha"
CONTRACT_AFFINE: Final = "msmcp.search.similarity.embedding.affine.v1alpha"
CONTRACT_CLAMPED: Final = "msmcp.search.similarity.embedding.clamped.v1alpha"


class ScoreContractError(ValueError):
    """Raised when a raw score is outside the contract's declared domain."""


@dataclass(frozen=True, slots=True)
class SimilarityContract:
    """A versioned, explicit scoring domain and its disclosure obligations."""

    identifier: str
    method_scope: str
    input_domain: tuple[float, float]
    output_domain: tuple[float, float]
    transforms_scores: bool
    preserves_strict_order: bool
    preserves_ties: bool
    is_probability: bool
    disclosure: str
    _transform: Callable[[float], float]

    def apply(self, raw_score: float) -> float:
        """Validate *raw_score* in the input domain and apply the contract."""
        value = float(raw_score)
        low, high = self.input_domain
        if not math.isfinite(value) or not low <= value <= high:
            raise ScoreContractError(
                f"{self.identifier}: raw similarity {raw_score!r} is outside "
                f"the declared domain [{low}, {high}]."
            )
        return self._transform(value)


def _identity(value: float) -> float:
    return value


def _affine_half(value: float) -> float:
    return (value + 1.0) / 2.0


def _clamp_zero(value: float) -> float:
    return max(0.0, value)


CURRENT_V1: Final = SimilarityContract(
    identifier=CONTRACT_CURRENT,
    method_scope="current production contract (classical and embedding)",
    input_domain=(0.0, 1.0),
    output_domain=(0.0, 1.0),
    transforms_scores=False,
    preserves_strict_order=True,
    preserves_ties=True,
    is_probability=False,
    disclosure=(
        "Current production contract: scores are finite in [0, 1], fail-closed "
        "outside it; not identification probabilities or calibrated error rates."
    ),
    _transform=_identity,
)

SIGNED_V1ALPHA: Final = SimilarityContract(
    identifier=CONTRACT_SIGNED,
    method_scope="embedding methods only (dreams, lsm-ms2 if available)",
    input_domain=(-1.0, 1.0),
    output_domain=(-1.0, 1.0),
    transforms_scores=False,
    preserves_strict_order=True,
    preserves_ties=True,
    is_probability=False,
    disclosure=(
        "Raw finite cosine in [-1, 1], ordered descending; negative scores mean "
        "anti-correlation/divergence, not a mismatch identifier verdict. "
        "Not a probability, confidence or calibrated FDR."
    ),
    _transform=_identity,
)

AFFINE_V1ALPHA: Final = SimilarityContract(
    identifier=CONTRACT_AFFINE,
    method_scope="embedding methods only, if a [0, 1] client contract is required",
    input_domain=(-1.0, 1.0),
    output_domain=(0.0, 1.0),
    transforms_scores=True,
    preserves_strict_order=True,
    preserves_ties=True,
    is_probability=False,
    disclosure=(
        "Explicit affine transformation (cosine + 1) / 2 into [0, 1]. "
        "0.5 means raw cosine 0 (orthogonal), not 0.5 probability; numeric "
        "cutoffs must be re-qualified. Not confidence or calibrated FDR."
    ),
    _transform=_affine_half,
)

CLAMPED_V1ALPHA: Final = SimilarityContract(
    identifier=CONTRACT_CLAMPED,
    method_scope="prototype only; rejected for production",
    input_domain=(-1.0, 1.0),
    output_domain=(0.0, 1.0),
    transforms_scores=True,
    preserves_strict_order=False,
    preserves_ties=False,
    is_probability=False,
    disclosure=(
        "Prototype diagnostic only: max(0, cosine) collapses all negative "
        "candidates into an artificial tie at zero and destroys their order."
    ),
    _transform=_clamp_zero,
)


def present_signed_similarity(raw_score: float) -> dict[str, object]:
    """Preserve a raw signed score while offering non-probabilistic labels."""
    score = SIGNED_V1ALPHA.apply(raw_score)
    if score < 0.0:
        label = "negative_anti_correlated"
    elif score > 0.0:
        label = "positive_correlated"
    else:
        label = "orthogonal"
    return {
        "contract": CONTRACT_SIGNED,
        "raw_score": score,
        "presentation_label": label,
        "is_probability": False,
    }


__all__ = [
    "AFFINE_V1ALPHA",
    "CLAMPED_V1ALPHA",
    "CONTRACT_AFFINE",
    "CONTRACT_CLAMPED",
    "CONTRACT_CURRENT",
    "CONTRACT_SIGNED",
    "CURRENT_V1",
    "SIGNED_V1ALPHA",
    "ScoreContractError",
    "SimilarityContract",
    "present_signed_similarity",
]
