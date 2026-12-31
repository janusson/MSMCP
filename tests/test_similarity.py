"""Tests for the similarity & validation tools.

Covers ``validate_precursor`` (ppm mass-error math, boundary conditions
around the 5.0 ppm threshold), the greedy peak-matching logic behind
``_cosine``, and the deep-embedding scoring methods (DreaMS / LSM-MS2)
provided by the foundation-model adapters.
"""

from __future__ import annotations

import math
import uuid
from collections.abc import Callable, Iterator

import numpy as np
import pytest
from pydantic import ValidationError

from msmcp.errors import MsmcpError
from msmcp.mzml import Spectrum
from msmcp.protocol import ErrorCode, ProtocolError
from msmcp.state import store as reference_store
from msmcp.state.pointers import UnknownReferenceError
from msmcp.tools.similarity import _cosine, _cosine_over_all_peaks, _match_peaks


def _displayed_score(report: str) -> float:
    """The score as the tool displays it: four decimals, ±5e-5 of the real value."""
    return float(report.split("Cosine Similarity: **")[1].split("**")[0])


def _arr(*peaks: tuple[float, float]) -> np.ndarray:
    """Build an (N, 2) float64 peak array from (m/z, intensity) pairs."""
    return np.asarray(peaks, dtype=np.float64)


# ---------------------------------------------------------------------------
# validate_precursor — ppm math and the 5.0 ppm boundary
# ---------------------------------------------------------------------------
class TestValidatePrecursor:
    """Boundary values chosen so the arithmetic is exact in float64:
    |1e6 - 999995| / 1e6 * 1e6 == 5.0 exactly."""

    def test_zero_error_passes(self, sim_tools: dict[str, Callable[..., str]]) -> None:
        out = sim_tools["validate_precursor"](
            theoretical_mass=123.456, experimental_mass=123.456
        )
        assert out.startswith("VALIDATION PASSED")
        assert "Mass error:         0.00 ppm" in out

    @pytest.mark.parametrize(
        ("theoretical", "experimental"),
        [
            (1_000_000.0, 999_995.0),  # exactly -5.0 ppm (lower bound, inclusive)
            (1_000_000.0, 1_000_005.0),  # exactly +5.0 ppm (upper bound, inclusive)
        ],
    )
    def test_boundary_exactly_5ppm_passes(
        self,
        sim_tools: dict[str, Callable[..., str]],
        theoretical: float,
        experimental: float,
    ) -> None:
        out = sim_tools["validate_precursor"](
            theoretical_mass=theoretical, experimental_mass=experimental
        )
        assert out.startswith("VALIDATION PASSED")
        assert "Mass error:         5.00 ppm" in out
        assert "consistent with the hypothesised compound" in out

    @pytest.mark.parametrize(
        ("theoretical", "experimental"),
        [
            (1_000_000.0, 999_994.999),  # 5.001 ppm → just outside
            (1_000_000.0, 1_000_005.001),  # 5.001 ppm → just outside
        ],
    )
    def test_just_outside_5ppm_is_rejected(
        self,
        sim_tools: dict[str, Callable[..., str]],
        theoretical: float,
        experimental: float,
    ) -> None:
        out = sim_tools["validate_precursor"](
            theoretical_mass=theoretical, experimental_mass=experimental
        )
        assert out.startswith("VALIDATION REJECTED")
        assert "exceeds the 5.0 ppm acceptance threshold" in out

    def test_well_below_5ppm_passes(
        self, sim_tools: dict[str, Callable[..., str]]
    ) -> None:
        out = sim_tools["validate_precursor"](
            theoretical_mass=100.0,
            experimental_mass=100.0004,  # 4.0 ppm
        )
        assert out.startswith("VALIDATION PASSED")
        assert "Mass error:         4.00 ppm" in out

    def test_well_above_5ppm_is_rejected(
        self, sim_tools: dict[str, Callable[..., str]]
    ) -> None:
        out = sim_tools["validate_precursor"](
            theoretical_mass=100.0,
            experimental_mass=100.0006,  # 6.0 ppm
        )
        assert out.startswith("VALIDATION REJECTED")
        assert "Mass error:         6.00 ppm" in out

    @pytest.mark.parametrize(
        ("theoretical", "experimental"),
        [(0.0, 100.0), (-1.0, 100.0), (100.0, 0.0), (100.0, -5.0)],
    )
    def test_non_positive_masses_raise_validation_error(
        self,
        sim_tools: dict[str, Callable[..., str]],
        theoretical: float,
        experimental: float,
    ) -> None:
        with pytest.raises(ValidationError):
            sim_tools["validate_precursor"](
                theoretical_mass=theoretical, experimental_mass=experimental
            )

    @pytest.mark.parametrize("invalid", [float("nan"), float("inf"), float("-inf")])
    @pytest.mark.parametrize("field", ["theoretical_mass", "experimental_mass"])
    def test_nonfinite_masses_raise_validation_error(
        self,
        sim_tools: dict[str, Callable[..., str]],
        invalid: float,
        field: str,
    ) -> None:
        masses = {"theoretical_mass": 100.0, "experimental_mass": 100.0}
        masses[field] = invalid
        with pytest.raises(ValidationError):
            sim_tools["validate_precursor"](**masses)


# ---------------------------------------------------------------------------
# _match_peaks — greedy one-to-one matching within tolerance
# ---------------------------------------------------------------------------
class TestMatchPeaks:
    def test_perfect_match(self) -> None:
        query = _arr((100.0, 1.0), (200.0, 2.0))
        reference = _arr((100.0, 1.0), (200.0, 2.0))
        q_matched, r_matched, unmatched = _match_peaks(query, reference, 0.02)
        assert unmatched == []
        assert q_matched.tolist() == [1.0, 2.0]
        assert r_matched.tolist() == [1.0, 2.0]
        assert _cosine(q_matched, r_matched) == pytest.approx(1.0)

    def test_tolerance_boundary_is_inclusive(self) -> None:
        """A query peak exactly ±tolerance Da away must still match."""
        reference = _arr((100.0, 9.0))
        q_hi, _, u_hi = _match_peaks(_arr((101.0, 5.0)), reference, 1.0)
        q_lo, _, u_lo = _match_peaks(_arr((99.0, 5.0)), reference, 1.0)
        assert u_hi == [] and u_lo == []
        assert q_hi.tolist() == [5.0] and q_lo.tolist() == [5.0]

    @pytest.mark.parametrize("mz", [101.1, 98.899999])
    def test_just_outside_tolerance_is_unmatched(self, mz: float) -> None:
        _, _, unmatched = _match_peaks(_arr((mz, 5.0)), _arr((100.0, 9.0)), 1.0)
        assert unmatched == [0]

    def test_greedy_one_to_one_consumes_reference(self) -> None:
        """Two query peaks, one reference: only the first can match."""
        q_matched, r_matched, unmatched = _match_peaks(
            _arr((100.01, 5.0), (100.02, 6.0)), _arr((100.0, 10.0)), 0.1
        )
        assert unmatched == [1]
        assert q_matched.tolist() == [5.0]
        assert r_matched.tolist() == [10.0]

    def test_closest_candidate_wins(self) -> None:
        """Among unused references, the nearest m/z is selected."""
        _, r_matched, unmatched = _match_peaks(
            _arr((100.0, 1.0)), _arr((99.9, 2.0), (100.05, 3.0)), 0.2
        )
        assert unmatched == []
        assert r_matched.tolist() == [3.0]  # 100.05 is 0.05 Da; 99.9 is 0.1 Da

    def test_consumed_reference_is_not_reused(self) -> None:
        """Second query peak must fall through to the next-closest ref."""
        _, r_matched, unmatched = _match_peaks(
            _arr((100.0, 1.0), (100.0, 2.0)),
            _arr((100.0, 10.0), (99.95, 20.0)),
            0.1,
        )
        assert unmatched == []
        assert r_matched.tolist() == [10.0, 20.0]

    def test_no_reference_within_tolerance(self) -> None:
        q_matched, r_matched, unmatched = _match_peaks(
            _arr((150.0, 1.0), (160.0, 2.0)), _arr((100.0, 9.0)), 0.02
        )
        assert unmatched == [0, 1]
        assert len(q_matched) == 0 and len(r_matched) == 0
        assert _cosine(q_matched, r_matched) == 0.0

    def test_matched_vectors_follow_query_order(self) -> None:
        query = _arr((200.0, 2.0), (100.0, 1.0))
        reference = _arr((100.0, 1.0), (200.0, 2.0))
        q_matched, r_matched, unmatched = _match_peaks(query, reference, 0.02)
        assert unmatched == []
        assert q_matched.tolist() == [2.0, 1.0]  # query order preserved
        assert r_matched.tolist() == [2.0, 1.0]  # intensities pair up correctly


# ---------------------------------------------------------------------------
# _cosine — vector math
# ---------------------------------------------------------------------------
class TestCosine:
    def test_empty_vectors(self) -> None:
        assert _cosine(np.array([]), np.array([])) == 0.0

    def test_zero_norm_returns_zero(self) -> None:
        assert _cosine(np.array([0.0, 0.0]), np.array([1.0, 1.0])) == 0.0

    def test_identical_vectors(self) -> None:
        a = np.array([1.0, 2.0, 3.0])
        assert _cosine(a, a) == pytest.approx(1.0)

    def test_orthogonal_vectors(self) -> None:
        assert _cosine(np.array([1.0, 0.0]), np.array([0.0, 1.0])) == pytest.approx(
            0.0, abs=1e-12
        )

    def test_known_value_3d(self) -> None:
        # 32 / (√14 · √77)
        assert _cosine(np.array([1.0, 2.0, 3.0]), np.array([4.0, 5.0, 6.0])) == (
            pytest.approx(0.9746318462, abs=1e-9)
        )

    def test_45_degree_vectors(self) -> None:
        assert _cosine(np.array([1.0, 0.0]), np.array([1.0, 1.0])) == pytest.approx(
            0.7071067812, abs=1e-9
        )

    def test_scale_invariant(self) -> None:
        assert _cosine(np.array([1.0, 2.0]), np.array([2.0, 4.0])) == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# compute_cosine — end-to-end
# ---------------------------------------------------------------------------
class TestComputeCosine:
    @pytest.mark.parametrize("intensity", [1e308, 1e-308])
    @pytest.mark.parametrize("extra_peak", [False, True])
    def test_extreme_finite_intensities_preserve_full_vector_cosine(
        self,
        sim_tools: dict[str, Callable[..., str]],
        intensity: float,
        extra_peak: bool,
    ) -> None:
        query = [[100.0, intensity], [200.0, intensity]]
        reference = [[100.0, intensity], [200.0, intensity]]
        if extra_peak:
            query.append([300.0, intensity])
        out = sim_tools["compute_cosine"](query_peaks=query, reference_peaks=reference)
        expected = math.sqrt(2.0 / 3.0) if extra_peak else 1.0
        assert _displayed_score(out) == pytest.approx(expected, abs=5e-5)

    def test_identical_spectra(self, sim_tools: dict[str, Callable[..., str]]) -> None:
        peaks = [[100.0, 50.0], [200.0, 100.0], [300.0, 25.0]]
        out = sim_tools["compute_cosine"](query_peaks=peaks, reference_peaks=peaks)
        assert "Cosine Similarity: **1.0000**" in out
        assert "Matched: 3 / 3 query peaks (100.0%)" in out
        assert "All query peaks were matched to the reference spectrum." in out

    def test_partial_match_reports_unmatched_peaks(
        self, sim_tools: dict[str, Callable[..., str]]
    ) -> None:
        query = [[100.0, 50.0], [200.0, 100.0], [999.0, 10.0]]
        reference = [[100.0, 50.0], [200.0, 100.0]]
        out = sim_tools["compute_cosine"](query_peaks=query, reference_peaks=reference)
        assert "Matched: 2 / 3 query peaks (66.7%)" in out
        assert "Unmatched query peaks" in out
        assert "999.0000" in out

    def test_negative_intensity_returns_error(
        self, sim_tools: dict[str, Callable[..., str]]
    ) -> None:
        with pytest.raises(ValidationError):
            sim_tools["compute_cosine"](
                query_peaks=[[100.0, -1.0]], reference_peaks=[[100.0, 1.0]]
            )

    @pytest.mark.parametrize(
        ("mz", "intensity"),
        [
            (0.0, 1.0),
            (-100.0, 1.0),
            (float("nan"), 1.0),
            (100.0, float("nan")),
            (float("inf"), 1.0),
            (100.0, float("inf")),
        ],
    )
    def test_invalid_inline_peaks_return_validation_error(
        self, sim_tools, mz: float, intensity: float
    ) -> None:
        with pytest.raises(ValidationError):
            sim_tools["compute_cosine"](
                query_peaks=[[mz, intensity]], reference_peaks=[[100.0, 1.0]]
            )

    def test_referenced_invalid_peaks_raise_sanitized_peak_error(
        self,
        sim_tools: dict[str, Callable[..., str]],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from msmcp.tools import similarity as similarity_module

        monkeypatch.setattr(
            similarity_module,
            "_peaks_from_reference",
            lambda _: [[100.0, -1.0]],
        )
        with pytest.raises(ProtocolError) as caught:
            sim_tools["compute_cosine"](
                query_reference="ptr:peak-list:" + "a" * 24,
                reference_peaks=[[100.0, 1.0]],
            )
        info = caught.value.info
        assert info.code is ErrorCode.INVALID_PEAK
        assert "negative intensity" in info.message
        assert "-1.0" not in info.message
        assert info.field_paths == ("query_reference[0]",)

    def test_empty_peak_list_raises_validation_error(
        self, sim_tools: dict[str, Callable[..., str]]
    ) -> None:
        with pytest.raises(ValidationError):
            sim_tools["compute_cosine"](query_peaks=[], reference_peaks=[[100.0, 1.0]])

    def test_non_positive_tolerance_raises_validation_error(
        self, sim_tools: dict[str, Callable[..., str]]
    ) -> None:
        with pytest.raises(ValidationError):
            sim_tools["compute_cosine"](
                query_peaks=[[100.0, 1.0]],
                reference_peaks=[[100.0, 1.0]],
                ms2_tolerance=0.0,
            )


class TestCosinePenalisesUnmatchedIntensity:
    """Invariants the score has to satisfy to mean anything.

    Each of these failed before the score was normalised over all peaks: a
    spectrum sharing one coincidental peak with the query scored exactly 1.0,
    which is indistinguishable from an identical spectrum.
    """

    def test_single_coincidental_match_does_not_score_like_an_identity(
        self, sim_tools: dict[str, Callable[..., str]]
    ) -> None:
        """Two spectra of similar structure that share one peak score 0.033, not 1.0."""
        query = [[100.0, 1.0], [200.0, 2.0], [300.0, 5.0]]
        reference = [[100.0, 1.0], [400.0, 2.0], [500.0, 5.0]]
        out = sim_tools["compute_cosine"](query_peaks=query, reference_peaks=reference)
        # One shared peak out of three, equal intensity vectors → 1/30.
        assert _displayed_score(out) == pytest.approx(1.0 / 30.0, abs=6e-5)
        assert "Cosine Similarity: **1.0000**" not in out
        q_arr = _arr((100.0, 1.0), (200.0, 2.0), (300.0, 5.0))
        r_arr = _arr((100.0, 1.0), (400.0, 2.0), (500.0, 5.0))
        q_matched, r_matched, _ = _match_peaks(q_arr, r_arr, 0.02)
        assert _cosine_over_all_peaks(q_matched, r_matched, q_arr, r_arr) == (
            pytest.approx(1.0 / 30.0, rel=1e-12)
        )

    def test_score_is_the_explained_fraction_of_the_query(
        self, sim_tools: dict[str, Callable[..., str]]
    ) -> None:
        """With one reference peak, the score is the query intensity it explains."""
        query = [[100.0, 1.0], [200.0, 2.0], [300.0, 5.0]]
        out = sim_tools["compute_cosine"](
            query_peaks=query, reference_peaks=[[100.005, 9000.0]]
        )
        score = _displayed_score(out)
        assert score == pytest.approx(1.0 / math.sqrt(30.0), abs=6e-5)
        # Scale-free in the reference: the absolute intensity must not matter.
        out_scaled = sim_tools["compute_cosine"](
            query_peaks=query, reference_peaks=[[100.005, 9.0e6]]
        )
        assert _displayed_score(out_scaled) == pytest.approx(score, rel=1e-9)

    def test_identical_spectra_still_score_one(
        self, sim_tools: dict[str, Callable[..., str]]
    ) -> None:
        peaks = [[100.0, 50.0], [200.0, 100.0], [300.0, 25.0]]
        out = sim_tools["compute_cosine"](query_peaks=peaks, reference_peaks=peaks)
        assert "Cosine Similarity: **1.0000**" in out

    def test_score_rises_monotonically_with_the_explained_fraction(
        self, sim_tools: dict[str, Callable[..., str]]
    ) -> None:
        """Adding query peaks the reference does not explain must lower the score."""
        reference = [[100.0, 50.0], [200.0, 100.0], [300.0, 25.0]]

        def score(query: list[list[float]]) -> float:
            out = sim_tools["compute_cosine"](
                query_peaks=query, reference_peaks=reference
            )
            return float(out.split("Cosine Similarity: **")[1].split("**")[0])

        identical = score(reference)
        two_of_three = score([[100.0, 50.0], [200.0, 100.0]])
        one_of_three = score([[100.0, 50.0]])
        assert identical > two_of_three > one_of_three


# ---------------------------------------------------------------------------
# compute_cosine — foundation-model embedding scoring
# ---------------------------------------------------------------------------
class TestComputeCosineEmbeddings:
    def test_dreams_embedding_scoring(
        self, sim_tools: dict[str, Callable[..., str]]
    ) -> None:
        peaks = [[110.0713, 40.0], [120.0808, 100.0], [136.0757, 60.0]]
        out = sim_tools["compute_cosine"](
            query_peaks=peaks, reference_peaks=peaks, scoring_method="dreams"
        )
        assert "Cosine Similarity (DreaMS): **1.0000**" in out
        assert (
            "Scoring method: DreaMS deep embedding "
            "(1024-d, L2-normalised, mock (dev/test-only, not a learned model))"
        ) in out
        assert "Matched:" not in out  # no per-peak counts in embedding space
        assert "raw signed cosine in [-1, 1]" in out

    def test_lsm_ms2_embedding_scoring(
        self, sim_tools: dict[str, Callable[..., str]]
    ) -> None:
        peaks = [[110.0713, 40.0], [120.0808, 100.0], [136.0757, 60.0]]
        out = sim_tools["compute_cosine"](
            query_peaks=peaks, reference_peaks=peaks, scoring_method="lsm-ms2"
        )
        assert "Cosine Similarity (LSM-MS2): **1.0000**" in out
        assert (
            "LSM-MS2 deep embedding (1024-d, L2-normalised, "
            "mock (dev/test-only, not a learned model))"
        ) in out

    def test_disjoint_spectra_score_zero_in_embedding_space(
        self, sim_tools: dict[str, Callable[..., str]]
    ) -> None:
        out = sim_tools["compute_cosine"](
            query_peaks=[[100.0, 50.0]],
            reference_peaks=[[900.0, 50.0]],
            scoring_method="dreams",
        )
        assert "**0.0000**" in out

    @pytest.mark.parametrize(
        ("method", "peaks"),
        [
            ("dreams", [[100.0, 13.7], [117.3, 27.4]]),
            ("lsm-ms2", [[100.0, 13.7], [117.3, 27.4]]),
            ("lsm-ms2", [[100.0, 8.0], [117.3, 21.4]]),
        ],
    )
    def test_mock_backend_identical_spectrum_scores_one(
        self,
        sim_tools: dict[str, Callable[..., str]],
        method: str,
        peaks: list[list[float]],
    ) -> None:
        """A valid self-match must not fail the signed contract guard on roundoff."""
        out = sim_tools["compute_cosine"](
            query_peaks=peaks,
            reference_peaks=peaks,
            scoring_method=method,
        )
        assert "**1.0000**" in out
        assert "mock (dev/test-only, not a learned model)" in out

    @pytest.mark.parametrize(
        "bad_vector",
        [
            np.array([math.nan, 0.0]),
            np.array([math.inf, 0.0]),
            np.array([-math.inf, 0.0]),
        ],
    )
    def test_non_finite_embedding_score_fails_closed(
        self,
        sim_tools: dict[str, Callable[..., str]],
        monkeypatch: pytest.MonkeyPatch,
        bad_vector: np.ndarray,
    ) -> None:
        from msmcp.tools import similarity as similarity_module

        class BadEmbedder:
            name = "DreaMS"
            backend_label = "test stub"
            embedding_dim = 2

            def embed_spectrum(self, peaks: np.ndarray) -> np.ndarray:
                return bad_vector

        monkeypatch.setattr(
            similarity_module, "get_embedder", lambda method: BadEmbedder()
        )
        with pytest.raises(MsmcpError, match=r"invalid similarity score.*\[-1, 1\]"):
            sim_tools["compute_cosine"](
                query_peaks=[[100.0, 1.0]],
                reference_peaks=[[100.0, 1.0]],
                scoring_method="dreams",
            )

    @pytest.mark.parametrize(
        ("method", "embedder_name"),
        [("dreams", "DreaMS"), ("lsm-ms2", "LSM-MS2")],
    )
    @pytest.mark.parametrize(
        ("reference_vector", "expected_score"),
        [
            (np.ones(3, dtype=np.float64), "1.0000"),
            (-np.ones(3, dtype=np.float64), "-1.0000"),
        ],
    )
    def test_unit_cosine_roundoff_stays_within_contract(
        self,
        sim_tools: dict[str, Callable[..., str]],
        monkeypatch: pytest.MonkeyPatch,
        method: str,
        embedder_name: str,
        reference_vector: np.ndarray,
        expected_score: str,
    ) -> None:
        """Valid self/opposite matches must not fail the [-1, 1] guard on roundoff."""
        from msmcp.tools import similarity as similarity_module

        class FixedEmbedder:
            name = embedder_name
            backend_label = "test stub"
            embedding_dim = 3

            def embed_spectrum(self, peaks: np.ndarray) -> np.ndarray:
                return (
                    reference_vector
                    if float(peaks[0, 0]) == 200.0
                    else np.ones(3, dtype=np.float64)
                )

        monkeypatch.setattr(
            similarity_module, "get_embedder", lambda method: FixedEmbedder()
        )
        out = sim_tools["compute_cosine"](
            query_peaks=[[100.0, 1.0]],
            reference_peaks=[[200.0, 1.0]],
            scoring_method=method,
        )
        assert f"Cosine Similarity ({embedder_name}): **{expected_score}**" in out

    def test_partial_overlap_scores_between_zero_and_one(
        self, sim_tools: dict[str, Callable[..., str]]
    ) -> None:
        shared = [[110.0713, 40.0], [120.0808, 100.0]]
        superset = [[110.0713, 40.0], [120.0808, 100.0], [500.1, 55.0], [700.2, 45.0]]
        out = sim_tools["compute_cosine"](
            query_peaks=shared, reference_peaks=superset, scoring_method="lsm-ms2"
        )
        header = out.splitlines()[0]
        score = float(header.split("**")[1])
        assert 0.0 < score < 1.0

    def test_classical_output_states_method(
        self, sim_tools: dict[str, Callable[..., str]]
    ) -> None:
        peaks = [[100.0, 50.0], [200.0, 100.0]]
        out = sim_tools["compute_cosine"](query_peaks=peaks, reference_peaks=peaks)
        assert "Scoring method: classical (greedy peak matching)" in out

    @pytest.mark.parametrize("bad", ["specter2", "cosine", "DreaMS", ""])
    def test_invalid_scoring_method_raises_validation_error(
        self, sim_tools: dict[str, Callable[..., str]], bad: str
    ) -> None:
        with pytest.raises(ValidationError):
            sim_tools["compute_cosine"](
                query_peaks=[[100.0, 1.0]],
                reference_peaks=[[100.0, 1.0]],
                scoring_method=bad,
            )


# ---------------------------------------------------------------------------
# compute_cosine — server-side data references
# ---------------------------------------------------------------------------
def _body_without_source_lines(report: str) -> str:
    """The report with its two provenance lines removed, for identity checks."""
    return "\n".join(
        line
        for line in report.splitlines()
        if not line.startswith(("Query source:", "Reference source:"))
    )


@pytest.fixture()
def stored_peaks() -> Iterator[Callable[..., str]]:
    """Register peak lists server-side, releasing each one after the test."""
    identifiers: list[str] = []

    def store(*peaks: tuple[float, float]) -> str:
        reference = reference_store.store_peak_list(_arr(*peaks))
        identifiers.append(reference.identifier)
        return reference.identifier

    yield store
    for identifier in identifiers:
        reference_store.release(identifier)


class TestComputeCosineDataReferences:
    """``compute_cosine`` accepts a server-side reference on either side.

    The point of the data-reference design is that an agent which has already
    loaded a spectrum can score it without pushing the peak list back through
    the conversation.  These tests hold the tool to that contract, and to the
    rule that a bad handle fails loudly instead of scoring zero.
    """

    def test_reference_scores_identically_to_the_same_inline_peaks(
        self,
        sim_tools: dict[str, Callable[..., str]],
        stored_peaks: Callable[..., str],
    ) -> None:
        """Dereferencing is a spelling of the same request, not a second path."""
        query = [(100.0, 50.0), (200.0, 100.0), (300.0, 25.0)]
        reference = [(100.0, 50.0), (200.0, 100.0)]
        query_reference = stored_peaks(*query)

        inline = sim_tools["compute_cosine"](
            query_peaks=[list(peak) for peak in query],
            reference_peaks=[list(peak) for peak in reference],
        )
        via_reference = sim_tools["compute_cosine"](
            query_reference=query_reference,
            reference_peaks=[list(peak) for peak in reference],
        )

        assert _displayed_score(via_reference) == _displayed_score(inline)
        # Not just the score: every matching detail is byte-identical too.
        assert _body_without_source_lines(via_reference) == _body_without_source_lines(
            inline
        )

    def test_reference_on_both_sides(
        self,
        sim_tools: dict[str, Callable[..., str]],
        stored_peaks: Callable[..., str],
    ) -> None:
        peaks = [(100.0, 1.0), (200.0, 2.0)]
        out = sim_tools["compute_cosine"](
            query_reference=stored_peaks(*peaks),
            reference_reference=stored_peaks(*peaks),
        )
        assert "Cosine Similarity: **1.0000**" in out
        assert "All query peaks were matched to the reference spectrum." in out

    def test_spectrum_reference_pairs_both_arrays(
        self, sim_tools: dict[str, Callable[..., str]]
    ) -> None:
        """A stored *spectrum* dereferences to its paired m/z and intensity arrays."""
        spectrum = Spectrum(
            index=0,
            ms_level=2,
            retention_time=1.5,
            precursor_mz=200.0,
            mz=np.asarray([100.0, 200.0], dtype=np.float64),
            intensity=np.asarray([1.0, 2.0], dtype=np.float64),
        )
        reference = reference_store.store_spectrum(spectrum)
        try:
            out = sim_tools["compute_cosine"](
                query_reference=reference.identifier,
                reference_peaks=[[100.0, 1.0], [200.0, 2.0]],
            )
        finally:
            reference_store.release(reference.identifier)
        assert "Cosine Similarity: **1.0000**" in out
        assert "Matched: 2 / 2 query peaks (100.0%)" in out

    def test_report_names_the_source_of_each_side(
        self,
        sim_tools: dict[str, Callable[..., str]],
        stored_peaks: Callable[..., str],
    ) -> None:
        """A score has to be traceable to where its peaks came from."""
        query_reference = stored_peaks((100.0, 50.0), (200.0, 100.0))
        out = sim_tools["compute_cosine"](
            query_reference=query_reference,
            reference_peaks=[[100.0, 50.0]],
        )
        assert (
            f"Query source: reference `{query_reference}` (peaks held server-side)"
            in out
        )
        assert "Reference source: inline peak list (1 peak)" in out

    def test_embedding_report_also_names_the_source(
        self,
        sim_tools: dict[str, Callable[..., str]],
        stored_peaks: Callable[..., str],
    ) -> None:
        peaks = [(110.0713, 40.0), (120.0808, 100.0)]
        query_reference = stored_peaks(*peaks)
        inline = sim_tools["compute_cosine"](
            query_peaks=[list(peak) for peak in peaks],
            reference_peaks=[list(peak) for peak in peaks],
            scoring_method="dreams",
        )
        via_reference = sim_tools["compute_cosine"](
            query_reference=query_reference,
            reference_peaks=[list(peak) for peak in peaks],
            scoring_method="dreams",
        )
        assert (
            f"Query source: reference `{query_reference}` (peaks held server-side)"
            in via_reference
        )
        assert _body_without_source_lines(via_reference) == _body_without_source_lines(
            inline
        )

    def test_unknown_reference_raises_rather_than_scoring_zero(
        self, sim_tools: dict[str, Callable[..., str]]
    ) -> None:
        """A handle that names nothing must not look like a real result."""
        with pytest.raises(UnknownReferenceError, match="No live data reference"):
            sim_tools["compute_cosine"](
                query_reference=f"ptr:peak-list:{uuid.uuid4().hex}",
                reference_peaks=[[100.0, 1.0]],
            )

    def test_stale_reference_raises_rather_than_scoring_zero(
        self,
        sim_tools: dict[str, Callable[..., str]],
        stored_peaks: Callable[..., str],
    ) -> None:
        """A reference released between calls is stale, not empty.

        (An *expired* reference raises ``ExpiredReferenceError`` from the store;
        both are hard failures, which is the property that matters here.)
        """
        query_reference = stored_peaks((100.0, 50.0))
        reference_store.release(query_reference)
        with pytest.raises(UnknownReferenceError):
            sim_tools["compute_cosine"](
                query_reference=query_reference,
                reference_peaks=[[100.0, 1.0]],
            )

    @pytest.mark.parametrize(
        ("kwargs", "match"),
        [
            pytest.param(
                {
                    "query_peaks": [[100.0, 1.0]],
                    "query_reference": "ptr:peak-list:abc",
                    "reference_peaks": [[100.0, 1.0]],
                },
                "exactly one of query_peaks",
                id="both-query-sources",
            ),
            pytest.param(
                {
                    "query_peaks": [[100.0, 1.0]],
                    "reference_peaks": [[100.0, 1.0]],
                    "reference_reference": "ptr:peak-list:abc",
                },
                "exactly one of reference_peaks",
                id="both-reference-sources",
            ),
            pytest.param(
                {"reference_peaks": [[100.0, 1.0]]},
                "exactly one of query_peaks",
                id="neither-query-source",
            ),
            pytest.param(
                {"query_peaks": [[100.0, 1.0]]},
                "exactly one of reference_peaks",
                id="neither-reference-source",
            ),
        ],
    )
    def test_each_side_needs_exactly_one_source(
        self,
        sim_tools: dict[str, Callable[..., str]],
        kwargs: dict[str, object],
        match: str,
    ) -> None:
        with pytest.raises(ValidationError, match=match):
            sim_tools["compute_cosine"](**kwargs)

    @pytest.mark.parametrize("side", ["query", "reference"])
    def test_blank_reference_is_rejected(
        self, sim_tools: dict[str, Callable[..., str]], side: str
    ) -> None:
        kwargs: dict[str, object] = {"reference_peaks": [[100.0, 1.0]]}
        kwargs[f"{side}_reference"] = "   "
        if side == "reference":
            kwargs["query_peaks"] = [[100.0, 1.0]]
        with pytest.raises(
            ValidationError, match=f"{side}_reference must not be empty"
        ):
            sim_tools["compute_cosine"](**kwargs)
