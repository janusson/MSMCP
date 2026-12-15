"""Parity between MSMCP's two greedy cosine matchers.

``compute_cosine`` (:mod:`msmcp.tools.similarity`) and library search
(:class:`msmcp.models.scoring.ClassicalScorer`) each implement the same rule
twice: visit the query peaks in order, match each to the nearest unused
reference peak inside the m/z window, and normalise the matched dot product over
the full intensity norms.  Nothing compared the two implementations, so the same
pair of spectra could have scored differently in the two tools - and a score is
the one number this project asks a reader to trust.

These tests pin the agreement on randomised, tie-heavy and boundary inputs.
They are software-contract tests about one deterministic calculation; they say
nothing about identification accuracy or a calibrated error rate.
"""

from __future__ import annotations

import random
from collections.abc import Callable

import pytest

from msmcp.models.scoring import DEFAULT_TOLERANCE, ClassicalScorer

Peaks = list[tuple[float, float]]

# The report prints the score to four decimals, so a displayed value can differ
# from the computed one by half a unit in the last place.
_DISPLAY_TOLERANCE = 5e-5


def _tool_score(
    sim_tools: dict[str, Callable[..., str]],
    query: Peaks,
    reference: Peaks,
    *,
    tolerance: float = DEFAULT_TOLERANCE,
) -> float:
    """The score ``compute_cosine`` reports, read back from its Markdown report."""
    report = sim_tools["compute_cosine"](
        query_peaks=[list(peak) for peak in query],
        reference_peaks=[list(peak) for peak in reference],
        ms2_tolerance=tolerance,
    )
    if report.startswith("ERROR:"):
        raise AssertionError(f"compute_cosine refused a valid pair: {report}")
    return float(report.split("Cosine Similarity: **")[1].split("**")[0])


def _assert_parity(
    sim_tools: dict[str, Callable[..., str]],
    query: Peaks,
    reference: Peaks,
    *,
    tolerance: float = DEFAULT_TOLERANCE,
) -> None:
    """The tool and the scorer must return the same score for the same pair."""
    expected = ClassicalScorer(tolerance).score(query, reference)
    displayed = _tool_score(sim_tools, query, reference, tolerance=tolerance)
    assert displayed == pytest.approx(expected, abs=_DISPLAY_TOLERANCE), (
        f"compute_cosine ({displayed:.4f}) and ClassicalScorer ({expected:.6f}) "
        f"disagree for query={query} reference={reference} "
        f"tolerance={tolerance:g}"
    )
    assert 0.0 <= expected <= 1.0


def _random_pair(rng: random.Random) -> tuple[Peaks, Peaks]:
    """Two peak lists with realistic m/z and intensity ties."""

    def _peaks(count: int) -> Peaks:
        return [
            (round(rng.uniform(100.0, 101.0), 3), float(rng.randint(1, 100)))
            for _ in range(count)
        ]

    return _peaks(rng.randint(1, 6)), _peaks(rng.randint(1, 6))


class TestToolAndScorerAgree:
    def test_identical_spectra_score_one(
        self, sim_tools: dict[str, Callable[..., str]]
    ) -> None:
        peaks: Peaks = [(100.0, 10.0), (150.0, 20.0), (200.0, 5.0)]

        _assert_parity(sim_tools, peaks, peaks)
        assert _tool_score(sim_tools, peaks, peaks) == pytest.approx(1.0)

    def test_shared_single_peak_is_not_a_perfect_score(
        self, sim_tools: dict[str, Callable[..., str]]
    ) -> None:
        query: Peaks = [(100.0, 10.0), (110.0, 90.0)]
        reference: Peaks = [(100.0, 10.0), (900.0, 90.0)]

        _assert_parity(sim_tools, query, reference)
        assert _tool_score(sim_tools, query, reference) < 0.5

    def test_all_zero_intensities_score_zero(
        self, sim_tools: dict[str, Callable[..., str]]
    ) -> None:
        query: Peaks = [(100.0, 0.0), (150.0, 0.0)]
        reference: Peaks = [(100.0, 0.0)]

        _assert_parity(sim_tools, query, reference)
        assert _tool_score(sim_tools, query, reference) == pytest.approx(0.0)

    def test_duplicate_mz_competition_agrees(
        self, sim_tools: dict[str, Callable[..., str]]
    ) -> None:
        """Two query peaks contesting one reference peak is the greedy tie case."""
        query: Peaks = [(100.0, 10.0), (100.01, 20.0)]
        reference: Peaks = [(100.005, 15.0)]

        _assert_parity(sim_tools, query, reference)
        # Greedy is query-order dependent; the first query peak wins here.
        assert _tool_score(sim_tools, query, reference) < 1.0

    def test_reference_with_fewer_peaks_than_query_agrees(
        self, sim_tools: dict[str, Callable[..., str]]
    ) -> None:
        rng = random.Random(11)
        query, reference = _random_pair(rng)

        _assert_parity(sim_tools, query, reference)

    @pytest.mark.parametrize("seed", range(12))
    def test_randomised_pairs_agree(
        self, sim_tools: dict[str, Callable[..., str]], seed: int
    ) -> None:
        query, reference = _random_pair(random.Random(seed))

        _assert_parity(sim_tools, query, reference)

    @pytest.mark.parametrize("tolerance", [0.01, 0.02, 0.05, 0.5])
    @pytest.mark.parametrize("seed", range(4))
    def test_agreement_holds_for_every_window(
        self,
        sim_tools: dict[str, Callable[..., str]],
        tolerance: float,
        seed: int,
    ) -> None:
        query, reference = _random_pair(random.Random(1000 + seed))

        _assert_parity(sim_tools, query, reference, tolerance=tolerance)


class TestWindowBoundary:
    """Both matchers must include and exclude the window edge identically."""

    @pytest.mark.parametrize(
        ("offset", "matched"),
        [
            (0.0, True),
            (0.02, True),  # exactly at the +window edge (inclusive)
            (-0.02, True),  # exactly at the -window edge (inclusive)
            (0.0201, False),
            (-0.0201, False),
        ],
    )
    def test_edge_inclusion_agrees(
        self,
        sim_tools: dict[str, Callable[..., str]],
        offset: float,
        matched: bool,
    ) -> None:
        query: Peaks = [(100.0, 50.0)]
        reference: Peaks = [(100.0 + offset, 50.0)]

        _assert_parity(sim_tools, query, reference)
        expected = 1.0 if matched else 0.0
        assert _tool_score(sim_tools, query, reference) == pytest.approx(
            expected, abs=_DISPLAY_TOLERANCE
        )
