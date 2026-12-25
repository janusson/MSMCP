"""Classical chunk batching must preserve the scalar search contract."""

import gc
import math
import weakref
from collections.abc import Iterator, Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Any

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from msmcp import library, security
from msmcp.errors import MalformedFileError, MsmcpError
from msmcp.instruments import get_profile
from msmcp.models.scoring import (
    ClassicalScorer,
    EmbeddingScorer,
    PeakList,
    SpectrumScorer,
)
from msmcp.tools import search

PEAKS = ((100.0, 1.0), (200.0, 3.0))
CONTEXT = search.QueryContext(
    ms_level=2, precursor_mz=100.0, polarity="positive", source="file"
)


class ScalarClassical(ClassicalScorer):
    """An alternative scorer uses the unchanged per-pair scan path."""


class FixtureProvider(library.LibraryProvider):
    format = "MSP"

    def __init__(self, entries: list[library.LibrarySpectrum]) -> None:
        super().__init__(Path("virtual.msp"))
        self.entries = entries

    def describe(self) -> library.LibraryInfo:
        return library.LibraryInfo(
            str(self.path),
            "virtual",
            self.format,
            "fixture",
            len(self.entries),
            None,
            None,
        )

    def iter_spectra(
        self, chunk_size: int = 2000
    ) -> Iterator[list[library.LibrarySpectrum]]:
        # Exercise a genuinely empty chunk as well as an empty library.
        yield []
        for offset in range(0, len(self.entries), chunk_size):
            yield self.entries[offset : offset + chunk_size]


def entry(
    index: int,
    precursor: float | None = 100.0,
    polarity: str | None = "positive",
    peaks: tuple[tuple[float, float], ...] = PEAKS,
) -> library.LibrarySpectrum:
    return library.LibrarySpectrum(
        index, f"entry {index}", precursor, None, peaks, polarity
    )


def run(
    monkeypatch: pytest.MonkeyPatch,
    entries: list[library.LibrarySpectrum],
    scorer: SpectrumScorer,
    *,
    chunk_size: int = 2,
    context: search.QueryContext | None = CONTEXT,
    peaks: tuple[tuple[float, float], ...] = PEAKS,
    method: search.ScoringMethod = "classical",
) -> search.SearchOutcome:
    monkeypatch.setattr(
        search, "_library_provider_for", lambda _: FixtureProvider(entries)
    )
    monkeypatch.setattr(search, "_build_scorer", lambda *args: scorer)
    return search._run_scan(
        search.SearchRequest(
            database_file="virtual.msp",
            experimental_peaks=peaks,
            scoring_method=method,
            chunk_size=chunk_size,
            query_context=context,
        )
    )


def assert_same(a: search.SearchOutcome, b: search.SearchOutcome) -> None:
    assert a.report == b.report
    assert a.summary == b.summary
    pa, pb = a.provenance.to_dict(), b.provenance.to_dict()
    pa.pop("created_at")
    pb.pop("created_at")
    assert pa == pb


@pytest.mark.parametrize("chunk_size", [1, 2, 3, 100, 2000, 10000])
@pytest.mark.parametrize("context", [None, CONTEXT])
@pytest.mark.parametrize(
    "peaks",
    [
        PEAKS,
        ((200.0, 0.0), (100.0, 0.0)),
        ((200.0, 1e300), (100.0, 1e300), (100.0, 1.0)),
    ],
)
def test_batch_matches_scalar_search(
    monkeypatch: pytest.MonkeyPatch,
    chunk_size: int,
    context: search.QueryContext | None,
    peaks: tuple[tuple[float, float], ...],
) -> None:
    entries = [
        entry(1, peaks=peaks),
        entry(2, peaks=peaks),  # Exact tie must retain provider order.
        entry(3, precursor=None, polarity=None, peaks=peaks),
        entry(4, precursor=900.0, polarity="negative", peaks=peaks),
        entry(5, peaks=((100.0, 0.0),)),
    ]
    batched = run(
        monkeypatch,
        entries,
        ClassicalScorer(),
        chunk_size=chunk_size,
        context=context,
        peaks=peaks,
    )
    scalar = run(
        monkeypatch,
        entries,
        ScalarClassical(),
        chunk_size=chunk_size,
        context=context,
        peaks=peaks,
    )
    assert_same(batched, scalar)
    assert batched.report.index("entry 1") < batched.report.index("entry 2")
    if context is not None:
        assert batched.provenance.parameters["eligibility_counts"] == {
            "matched": 3,
            "unknown": 1,
            "excluded": 1,
        }
        assert batched.provenance.parameters["eligibility_exclusion_reasons"] == {
            "precursor outside declared tolerance; polarity mismatch": 1
        }


@pytest.mark.parametrize("entries", [[], [entry(1, precursor=900.0)]])
def test_empty_and_excluded_chunks_do_not_score(
    monkeypatch: pytest.MonkeyPatch, entries: list[library.LibrarySpectrum]
) -> None:
    scorer = ClassicalScorer()

    def forbidden(*args: Any) -> list[float]:
        raise AssertionError("no eligible candidates")

    monkeypatch.setattr(scorer, "score_many", forbidden)
    assert_same(
        run(monkeypatch, entries, scorer),
        run(monkeypatch, entries, ScalarClassical()),
    )


def test_scores_only_eligible_candidates_in_chunk_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scorer = ClassicalScorer()
    original = scorer.score_many
    batches: list[list[PeakList]] = []

    def capture(query: PeakList, references: Any) -> list[float]:
        refs = list(references)
        batches.append(refs)
        return original(query, refs)

    monkeypatch.setattr(scorer, "score_many", capture)
    entries = [entry(1), entry(2, precursor=900.0), entry(3), entry(4)]
    run(monkeypatch, entries, scorer)
    assert batches == [[PEAKS], [PEAKS, PEAKS]]


@pytest.mark.parametrize("count", [0, 1, 3])
def test_wrong_batch_cardinality_fails(
    monkeypatch: pytest.MonkeyPatch, count: int
) -> None:
    scorer = ClassicalScorer()
    monkeypatch.setattr(scorer, "score_many", lambda *args: [0.0] * count)
    with pytest.raises(MsmcpError, match="incorrect batch score count"):
        run(monkeypatch, [entry(1), entry(2)], scorer)


@pytest.mark.parametrize(
    "score",
    [
        float("nan"),
        float("inf"),
        float("-inf"),
        -0.1,
        1.1,
        math.nextafter(0.0, -math.inf),
        math.nextafter(1.0, math.inf),
    ],
)
def test_invalid_batch_scores_are_not_discarded(
    monkeypatch: pytest.MonkeyPatch, score: float
) -> None:
    scorer = ClassicalScorer()
    # Even if scalar replay succeeds, the original batch error must survive.
    monkeypatch.setattr(scorer, "score_many", lambda *args: [score, 0.0])
    with pytest.raises(MsmcpError, match="invalid similarity score"):
        run(monkeypatch, [entry(1), entry(2)], scorer)


@pytest.mark.parametrize("later_error", ["score", "eligibility"])
def test_earlier_invalid_score_wins_over_later_error(
    monkeypatch: pytest.MonkeyPatch, later_error: str
) -> None:
    scorer = ClassicalScorer()
    original_score = scorer.score

    def invalid_first(query: PeakList, reference: PeakList) -> float:
        return -0.1 if reference[0][0] == 100.0 else original_score(query, reference)

    monkeypatch.setattr(scorer, "score", invalid_first)
    if later_error == "score":
        entries = [entry(1), entry(2, peaks=((300.0, -1.0),))]
    else:
        entries = [entry(1), entry(2, precursor=float("nan"))]
        original_assess = search._assess_eligibility

        def assess(ctx: Any, candidate: Any, profile: Any) -> dict[str, Any]:
            if candidate["id"] == 2:
                raise ValueError("later invalid metadata")
            return original_assess(ctx, candidate, profile)

        monkeypatch.setattr(search, "_assess_eligibility", assess)
    # score_many raises on the later record (or eligibility fails before it runs).
    # Scalar replay must still expose the earlier invalid score.
    with pytest.raises(MsmcpError, match="invalid similarity score"):
        run(monkeypatch, entries, scorer)


def test_earlier_malformed_peaks_win_over_later_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = search._assess_eligibility

    def assess(ctx: Any, candidate: Any, profile: Any) -> dict[str, Any]:
        if candidate["id"] == 2:
            raise ValueError("later metadata")
        return original(ctx, candidate, profile)

    monkeypatch.setattr(search, "_assess_eligibility", assess)
    entries = [entry(1, peaks=((100.0, -1.0),)), entry(2)]
    with pytest.raises(ValueError, match="negative intensity"):
        run(monkeypatch, entries, ClassicalScorer())


def test_malformed_later_record_matches_scalar_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entries = [entry(1), entry(2, peaks=((100.0, float("nan")),))]
    failures = []
    for scorer in (ScalarClassical(), ClassicalScorer()):
        with pytest.raises(ValueError) as error:
            run(monkeypatch, entries, scorer)
        failures.append(str(error.value))
    assert failures[0] == failures[1]


def test_batch_only_fault_is_never_recovered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scorer = ClassicalScorer()

    def broken(*args: Any) -> list[float]:
        raise RuntimeError("batch-only failure")

    monkeypatch.setattr(scorer, "score_many", broken)
    with pytest.raises(RuntimeError, match="batch-only failure"):
        run(monkeypatch, [entry(1)], scorer)


def test_parser_failure_precedes_scoring_of_an_unyielded_chunk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "broken.msp"
    path.write_text(
        "Name: first\nPrecursorMZ: 100\nNum Peaks: 1\n100 1\n\n"
        "Name: broken\nNum Peaks: 1\nnot a peak\n"
    )
    monkeypatch.setattr(
        security, "DEFAULT_POLICY", security.SecurityPolicy(allowed_root=tmp_path)
    )
    scorer = ClassicalScorer()

    def forbidden(*args: Any) -> list[float]:
        raise AssertionError("parser must fail before the chunk is yielded")

    monkeypatch.setattr(scorer, "score_many", forbidden)
    monkeypatch.setattr(search, "_build_scorer", lambda *args: scorer)
    with pytest.raises(MalformedFileError):
        search._run_scan(search.SearchRequest(str(path), PEAKS, chunk_size=2))


def test_alternative_scorer_retains_pairwise_execution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Embedding scorers also take this branch; no new call to score_many.
    scorer = ScalarClassical()

    def forbidden(*args: Any) -> list[float]:
        raise AssertionError("alternative scorers must not batch")

    monkeypatch.setattr(scorer, "score_many", forbidden)
    assert run(monkeypatch, [entry(1)], scorer).summary.n_hits == 1


@pytest.mark.parametrize("method", ["dreams", "lsm-ms2"])
@pytest.mark.parametrize("negative", [False, True])
def test_embedding_execution_uses_signed_contract(
    monkeypatch: pytest.MonkeyPatch, method: search.ScoringMethod, negative: bool
) -> None:
    # Test/dev mock encoders establish routing only, not real model performance.
    scorer = EmbeddingScorer(method)
    original = scorer.score
    calls = []

    def pair(query: PeakList, reference: PeakList) -> float:
        calls.append(reference)
        return -0.25 if negative else original(query, reference)

    def forbidden(*args: Any) -> list[float]:
        raise AssertionError("embedding scoring must not batch")

    monkeypatch.setattr(scorer, "score", pair)
    monkeypatch.setattr(scorer, "score_many", forbidden)
    entries = [entry(1), entry(2)]
    outcome = run(monkeypatch, entries, scorer, method=method)
    assert outcome.summary.n_hits == 2
    assert len(calls) == 2
    assert (
        outcome.provenance.to_dict()["parameters"]["search_result_contract"]
        == "msmcp.search.similarity.embedding.signed.v1"
    )
    assert "raw signed cosine in [-1, 1]" in outcome.report
    if negative:
        assert outcome.summary.top_score == -0.25
        assert "| -0.2500 |" in outcome.report


@pytest.mark.parametrize("method", ["dreams", "lsm-ms2"])
def test_search_accepts_signed_endpoint_roundoff(
    monkeypatch: pytest.MonkeyPatch, method: search.ScoringMethod
) -> None:
    """A scorer returning a valid endpoint plus round-off must be snapped."""
    scorer = EmbeddingScorer(method)
    monkeypatch.setattr(
        scorer, "score", lambda query, reference: math.nextafter(1.0, math.inf)
    )
    outcome = run(monkeypatch, [entry(1)], scorer, method=method)
    assert outcome.summary.top_score == 1.0
    assert "| 1.0000 |" in outcome.report

    monkeypatch.setattr(
        scorer, "score", lambda query, reference: math.nextafter(-1.0, -math.inf)
    )
    outcome = run(monkeypatch, [entry(1)], scorer, method=method)
    assert outcome.summary.top_score == -1.0
    assert "| -1.0000 |" in outcome.report


@pytest.mark.parametrize("method", ["dreams", "lsm-ms2"])
def test_search_embedding_antiparallel_pair_stays_in_contract(
    monkeypatch: pytest.MonkeyPatch, method: search.ScoringMethod
) -> None:
    """Library search must accept a legitimate -1 signed cosine."""
    vector = np.ones(3, dtype=np.float64)

    class OppositeEmbedder:
        def embed_spectrum(self, peaks: np.ndarray) -> np.ndarray:
            return vector if float(peaks[0, 0]) == 100.0 else -vector

    scorer = EmbeddingScorer(method)
    monkeypatch.setattr(scorer, "_embedder", OppositeEmbedder())
    outcome = run(
        monkeypatch,
        [entry(1, peaks=((200.0, 1.0),))],
        scorer,
        peaks=((100.0, 1.0),),
        method=method,
    )
    assert outcome.summary.top_score == -1.0
    assert "| -1.0000 |" in outcome.report


@pytest.mark.parametrize("method", ["dreams", "lsm-ms2"])
@pytest.mark.parametrize(
    "invalid",
    [math.nan, math.inf, -math.inf, 1.0 + 1e-9, -1.0 - 1e-9, 1.01, -1.01],
)
def test_search_embedding_invalid_scores_still_abort(
    monkeypatch: pytest.MonkeyPatch,
    method: search.ScoringMethod,
    invalid: float,
) -> None:
    scorer = EmbeddingScorer(method)
    monkeypatch.setattr(scorer, "score", lambda query, reference: invalid)
    with pytest.raises(MsmcpError, match=r"\[-1, 1\]"):
        run(monkeypatch, [entry(1)], scorer, method=method)


def test_classical_chunk_does_not_mutate_inputs() -> None:
    chunk = [search._library_scan_dict(entry(1))]
    original = repr(chunk)
    search._classical_chunk_scores(
        ClassicalScorer(), list(PEAKS), chunk, CONTEXT, get_profile(None)
    )
    assert repr(chunk) == original


def test_top_hits_retains_bounded_best_in_stable_order() -> None:
    top = search._TopHits(limit=3)
    for index, score in enumerate([0.1, 0.9, 0.5, 0.9, 0.4, 0.95]):
        top.add({"id": index, "score": score})

    assert top.n_hits == 6
    # 0.95 wins; the 0.9 tie keeps the earlier candidate first.
    assert [hit["id"] for hit in top.ordered()] == [5, 1, 3]


def test_top_hits_counts_every_candidate_and_keeps_twenty() -> None:
    top = search._TopHits()
    for index in range(25):
        top.add({"id": index, "score": 1.0})

    assert top.n_hits == 25
    assert [hit["id"] for hit in top.ordered()] == list(range(20))


def test_run_scan_reports_all_hits_but_renders_top_twenty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entries = [entry(index) for index in range(1, 26)]
    outcome = run(monkeypatch, entries, ClassicalScorer())

    assert outcome.summary.n_hits == 25
    assert "Showing the top 20 of 25 candidate(s)" in outcome.report
    assert "entry 20" in outcome.report
    assert "entry 21" not in outcome.report


def test_library_scan_dict_reuses_immutable_payloads() -> None:
    metadata = MappingProxyType({"CHARGE": "2"})
    spectrum = library.LibrarySpectrum(
        1,
        "entry",
        100.0,
        None,
        PEAKS,
        "positive",
        metadata,
    )
    shaped = search._library_scan_dict(spectrum)

    assert shaped["peaks"] is spectrum.peaks
    assert shaped["metadata"] is spectrum.metadata
    assert shaped["metadata"] is metadata
    assert isinstance(shaped["peaks"], tuple)
    mutable_view: Any = shaped["metadata"]
    with pytest.raises(TypeError):
        mutable_view["CHARGE"] = "3"


def _oracle_top_hits(hits: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """Independent previous-behaviour oracle: stable full sort, then slice."""
    return sorted(hits, key=lambda hit: hit["score"], reverse=True)[:limit]


_SCORE_VALUES = st.one_of(
    st.sampled_from([0.0, -0.0, 0.1, 0.25, 0.5, 0.75, 0.9, 1.0]),
    st.floats(
        min_value=0.0,
        max_value=1.0,
        allow_nan=False,
        allow_infinity=False,
    ),
)


@settings(max_examples=100, deadline=None)
@given(
    scores=st.lists(_SCORE_VALUES, max_size=50),
    limit=st.integers(min_value=1, max_value=25),
)
def test_top_hits_property_matches_stable_sort_oracle(
    scores: list[float], limit: int
) -> None:
    """The bounded heap must display exactly the stable full-sort prefix."""
    hits = [{"id": index, "score": score} for index, score in enumerate(scores)]
    top = search._TopHits(limit=limit)
    for hit in hits:
        top.add(hit)

    assert top.n_hits == len(hits)
    assert top.ordered() == _oracle_top_hits(hits, limit)


@pytest.mark.parametrize("size", [0, 1, 19, 20, 21, 25, 100])
@pytest.mark.parametrize(
    "pattern", ["constant", "ascending", "descending", "ties-at-boundary"]
)
def test_top_hits_size_and_tie_boundaries(size: int, pattern: str) -> None:
    if pattern == "constant":
        scores = [0.5] * size
    elif pattern == "ascending":
        scores = [index / max(size, 1) for index in range(size)]
    elif pattern == "descending":
        scores = [(size - index) / max(size, 1) for index in range(size)]
    else:
        scores = [0.9 if index % 3 == 0 else 0.5 for index in range(size)]

    hits = [{"id": index, "score": score} for index, score in enumerate(scores)]
    top = search._TopHits(limit=20)
    for hit in hits:
        top.add(hit)

    assert top.n_hits == size
    assert top.ordered() == _oracle_top_hits(hits, 20)


class _RetainedMarker:
    """Weak-referenceable payload attached to synthetic hit dictionaries."""


def test_top_hits_large_population_retains_only_limit_payloads() -> None:
    top = search._TopHits(limit=20)
    markers: list[weakref.ReferenceType[_RetainedMarker]] = []
    for index in range(1000):
        marker = _RetainedMarker()
        markers.append(weakref.ref(marker))
        top.add(
            {
                "id": index,
                "score": float(index % 7),
                "marker": marker,
            }
        )
        del marker

    gc.collect()
    assert top.n_hits == 1000
    assert len(top.ordered()) == 20
    assert len(top._heap) == 20
    assert sum(ref() is not None for ref in markers) == 20


class FixedScoreScorer(SpectrumScorer):
    """Deterministic scorer keyed by the exact immutable reference payload."""

    name = "fixed"

    def __init__(self, scores: dict[tuple[tuple[float, float], ...], float]) -> None:
        super().__init__()
        self._scores = scores
        self.references: list[PeakList] = []

    def score(self, query: PeakList, reference: PeakList) -> float:
        self.references.append(reference)
        key = tuple((float(mz), float(intensity)) for mz, intensity in reference)
        return self._scores[key]


def _payload(index: int) -> tuple[tuple[float, float], ...]:
    return ((1000.0 + index, float(index + 1)),)


def _candidate(
    index: int,
    peaks: tuple[tuple[float, float], ...],
    *,
    precursor: float | None = CONTEXT.precursor_mz,
    polarity: str | None = CONTEXT.polarity,
    metadata: MappingProxyType[str, str] | None = None,
) -> library.LibrarySpectrum:
    return library.LibrarySpectrum(
        index,
        f"candidate-{index:03d}",
        precursor,
        None,
        peaks,
        polarity,
        metadata if metadata is not None else MappingProxyType({}),
    )


def _report_rows(report: str) -> list[str]:
    return [
        line
        for line in report.splitlines()
        if line.startswith("| ")
        and not line.startswith("| Rank")
        and not line.startswith("|---")
    ]


@pytest.mark.parametrize("count", [0, 1, 19, 20, 21, 25])
def test_bounded_scan_counts_and_rows_across_sizes(
    monkeypatch: pytest.MonkeyPatch, count: int
) -> None:
    peaks = [_payload(index) for index in range(count)]
    entries = [
        _candidate(index, peaks[index], precursor=None, polarity=None)
        for index in range(count)
    ]
    scorer = FixedScoreScorer({peak: 1.0 for peak in peaks})
    outcome = run(monkeypatch, entries, scorer, chunk_size=7, context=None)

    parameters = outcome.provenance.to_dict()["parameters"]
    assert outcome.summary.library_size == count
    assert outcome.summary.n_hits == count
    assert parameters["library_spectra"] == count
    assert parameters["n_hits"] == count
    rows = _report_rows(outcome.report)
    assert len(rows) == min(count, 20)
    for rank, row in enumerate(rows, start=1):
        assert row.split("|")[2].strip() == f"candidate-{rank - 1:03d}"
    if count == 0:
        assert "No context-eligible or context-unknown library candidates." in (
            outcome.report
        )
        assert outcome.summary.top_compound is None
    else:
        assert (
            f"Showing the top {min(count, 20)} of {count} candidate(s)"
            in outcome.report
        )
        assert outcome.summary.top_compound == "candidate-000"


def test_bounded_scan_matches_stable_sort_oracle_across_chunk_sizes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    total = 30
    entries: list[library.LibrarySpectrum] = []
    score_map: dict[tuple[tuple[float, float], ...], float] = {}
    expected_eligible: list[tuple[str, float]] = []
    eligible_peaks: set[tuple[tuple[float, float], ...]] = set()
    excluded_peaks: set[tuple[tuple[float, float], ...]] = set()
    counts = {"matched": 0, "unknown": 0, "excluded": 0}

    for index in range(total):
        peaks = _payload(index)
        if index % 5 == 0:
            category = "excluded"
            precursor: float | None = 900.0
            polarity: str | None = "positive"
            score = 0.99
        elif index % 4 == 0:
            category = "unknown"
            precursor = None
            polarity = None
            score = 0.75 if index % 8 == 0 else 0.5
        else:
            category = "matched"
            precursor = CONTEXT.precursor_mz
            polarity = CONTEXT.polarity
            score = 0.9 if index % 6 == 0 else 0.5
        counts[category] += 1
        entries.append(
            _candidate(
                index,
                peaks,
                precursor=precursor,
                polarity=polarity,
            )
        )
        score_map[peaks] = score
        if category == "excluded":
            excluded_peaks.add(peaks)
        else:
            eligible_peaks.add(peaks)
            expected_eligible.append((f"candidate-{index:03d}", score))

    expected = sorted(expected_eligible, key=lambda item: item[1], reverse=True)[:20]
    reports: list[str] = []
    for chunk_size in (1, 2, 3, 7, 20, 21, 100, 1000):
        scorer = FixedScoreScorer(score_map)
        outcome = run(
            monkeypatch,
            entries,
            scorer,
            chunk_size=chunk_size,
            context=CONTEXT,
        )
        reports.append(outcome.report)
        parameters = outcome.provenance.to_dict()["parameters"]
        assert outcome.summary.n_hits == len(expected_eligible)
        assert parameters["n_hits"] == len(expected_eligible)
        assert parameters["library_spectra"] == total
        assert parameters["eligibility_counts"] == counts
        assert outcome.summary.n_context_matched == counts["matched"]
        assert outcome.summary.n_context_unknown == counts["unknown"]
        assert outcome.summary.n_context_excluded == counts["excluded"]
        assert (
            f"Showing the top {len(expected)} of {len(expected_eligible)} candidate(s)"
            in outcome.report
        )
        rows = _report_rows(outcome.report)
        assert [row.split("|")[2].strip() for row in rows] == [
            name for name, _score in expected
        ]
        assert outcome.summary.top_compound == expected[0][0]
        assert outcome.summary.top_score == pytest.approx(expected[0][1])
        scored_keys = {
            tuple((float(mz), float(intensity)) for mz, intensity in reference)
            for reference in scorer.references
        }
        assert scored_keys == eligible_peaks
        assert not (scored_keys & excluded_peaks)
        assert len(scorer.references) == len(expected_eligible)

    assert all(report == reports[0] for report in reports[1:])


@pytest.mark.parametrize(
    "bad_score",
    [
        float("nan"),
        float("inf"),
        float("-inf"),
        -0.1,
        1.1,
        math.nextafter(0.0, -math.inf),
        math.nextafter(1.0, math.inf),
    ],
)
def test_invalid_scalar_scores_are_rejected_before_retention(
    monkeypatch: pytest.MonkeyPatch, bad_score: float
) -> None:
    good_peaks = _payload(0)
    bad_peaks = _payload(1)
    entries = [
        _candidate(0, good_peaks, precursor=None, polarity=None),
        _candidate(1, bad_peaks, precursor=None, polarity=None),
    ]
    scorer = FixedScoreScorer({good_peaks: 0.5, bad_peaks: bad_score})

    with pytest.raises(MsmcpError, match="invalid similarity score"):
        run(monkeypatch, entries, scorer, chunk_size=1, context=None)


def test_scoring_paths_accept_immutable_provider_payloads_without_mutation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    metadata = MappingProxyType(
        {"PRECURSORMZ": "100.0", "IONMODE": "P", "CHARGE": "1+"}
    )
    peaks = ((100.0, 1.0), (200.0, 3.0))
    spectrum = library.LibrarySpectrum(
        1,
        "entry",
        100.0,
        None,
        peaks,
        "positive",
        metadata,
    )

    class RecordingScorer(SpectrumScorer):
        name = "recording"

        def __init__(self) -> None:
            super().__init__()
            self.references: list[PeakList] = []

        def score(self, query: PeakList, reference: PeakList) -> float:
            self.references.append(reference)
            return 0.5

    recorder = RecordingScorer()
    outcome = run(monkeypatch, [spectrum], recorder, context=CONTEXT)
    assert outcome.summary.n_hits == 1
    assert recorder.references and recorder.references[0] is peaks
    assert (
        run(monkeypatch, [spectrum], ScalarClassical(), context=CONTEXT).summary.n_hits
        == 1
    )

    classical = ClassicalScorer()
    original = classical.score_many
    batch_seen: list[PeakList] = []

    def capture(query: PeakList, references: Any) -> list[float]:
        refs = list(references)
        batch_seen.extend(refs)
        return original(query, refs)

    monkeypatch.setattr(classical, "score_many", capture)
    assert run(monkeypatch, [spectrum], classical, context=CONTEXT).summary.n_hits == 1
    assert batch_seen and batch_seen[0] is peaks

    for method in ("dreams", "lsm-ms2"):
        scorer = EmbeddingScorer(method)
        outcome = run(
            monkeypatch,
            [spectrum],
            scorer,
            context=CONTEXT,
            method=method,
        )
        assert outcome.summary.n_hits == 1

    assert spectrum.peaks == peaks
    assert dict(spectrum.metadata) == {
        "PRECURSORMZ": "100.0",
        "IONMODE": "P",
        "CHARGE": "1+",
    }


class _WeakMetadata(Mapping[str, str]):
    """Weak-referenceable provider metadata used to detect accidental retention."""

    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    def __getitem__(self, key: str) -> str:
        return self._data[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._data)

    def __len__(self) -> int:
        return len(self._data)


class _StreamingProvider(library.LibraryProvider):
    format = "synthetic"

    def __init__(self, size: int) -> None:
        super().__init__(Path("virtual.msp"))
        self._size = size
        self.metadata_refs: list[weakref.ReferenceType[_WeakMetadata]] = []

    def describe(self) -> library.LibraryInfo:
        return library.LibraryInfo(
            path=str(self.path),
            name=self.path.name,
            format=self.format,
            version="synthetic",
            n_spectra=self._size,
            digest=None,
            size_bytes=None,
        )

    def iter_spectra(
        self, chunk_size: int = 2000
    ) -> Iterator[list[library.LibrarySpectrum]]:
        chunk: list[library.LibrarySpectrum] = []
        for index in range(self._size):
            metadata = _WeakMetadata()
            self.metadata_refs.append(weakref.ref(metadata))
            peaks = ((1000.0 + index, 1.0),)
            chunk.append(
                library.LibrarySpectrum(
                    index=index,
                    compound_name=f"candidate-{index:03d}",
                    precursor_mz=None,
                    formula=None,
                    peaks=peaks,
                    polarity=None,
                    metadata=metadata,
                )
            )
            if len(chunk) >= chunk_size:
                yield chunk
                chunk = []
        if chunk:
            yield chunk


def test_scan_does_not_retain_discarded_provider_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _StreamingProvider(64)
    score_map: dict[tuple[tuple[float, float], ...], float] = {
        ((1000.0 + index, 1.0),): float(index % 5) / 5.0 for index in range(64)
    }
    monkeypatch.setattr(search, "_library_provider_for", lambda _: provider)
    monkeypatch.setattr(
        search, "_build_scorer", lambda *_args: FixedScoreScorer(score_map)
    )

    outcome = search._run_scan(
        search.SearchRequest(
            database_file="virtual.msp",
            experimental_peaks=PEAKS,
            chunk_size=7,
        )
    )
    gc.collect()

    assert outcome.summary.n_hits == 64
    assert len(provider.metadata_refs) == 64
    assert all(ref() is None for ref in provider.metadata_refs)
