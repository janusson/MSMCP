"""Spectral library search, executed through the pluggable job executor.

``search_library`` submits the CPU-bound scan to a
:class:`~msmcp.execution.executor.JobExecutor` and returns immediately with a
job ID; ``check_search_status`` polls it and ``cancel_search`` stops it.  The
tools depend only on the executor interface, so the server does not need to
know whether execution is thread-based (the default), process-based or
delegated to an orchestrator.

Honesty about the data
----------------------
The **library** side is real whenever ``database_file`` names a format MSMCP can
read: an MSP/NIST-style text, MGF, or SQLite library is resolved through the same
:class:`~msmcp.security.SecurityPolicy` as acquisitions (allowed root, size
limit, read-only) and searched for real — see :mod:`msmcp.library`.  A path with
no reader is refused: a plausible-looking hit table from fabricated spectra is
the single most dangerous thing this server could emit.  The deterministic
in-memory library, seeded from the file name, is a demonstration reachable only
through the exact opt-in ``MSMCP_LIBRARY_FALLBACK=synthetic``, and the report
says *that* too: the banner always names which of the two paths produced the
hits.

The **query** spectrum is always real data: either read from disk through the
ingestion layer, or dereferenced from the server-side reference store.  There
is deliberately no synthetic-query mode - a pipeline demonstration that
generates its own input cannot tell you anything about real data.
"""

from __future__ import annotations

import asyncio
import heapq
import logging
import math
import os
import random
import re
import sqlite3
import zlib
from collections import OrderedDict
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Final, Literal

import numpy as np
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field, model_validator

from msmcp import ingest, library, library_validation, security
from msmcp.acquisition import SourceAcquisition, activation_summary
from msmcp.errors import (
    EmptySpectrumError,
    MsmcpError,
    SpectrumIndexError,
    UnsupportedFormatError,
    UnsupportedSearchMSLevelError,
)
from msmcp.execution import (
    JobExecutor,
    JobStatusSnapshot,
    LocalAsyncExecutor,
    UnknownJobError,
)
from msmcp.instruments import (
    DEFAULT_INSTRUMENT_CLASS,
    INSTRUMENT_CLASS_NAMES,
    InstrumentClass,
    InstrumentProfile,
    get_profile,
)
from msmcp.library import (
    LibraryInfo,
    LibraryProvider,
    Resolution,
    normalise_adduct,
    resolve_declarations,
)
from msmcp.library_validation import ValidationReceipt
from msmcp.models import get_embedder
from msmcp.models.backends import LSM_MS2_CKPT_ENV
from msmcp.models.scoring import (
    EMBEDDING_SCORER_METHODS,
    SIGNED_EMBEDDING_CONTRACT,
    ClassicalScorer,
    SpectrumScorer,
    get_scorer,
    similarity_contract_for,
)
from msmcp.models.scoring import (
    _validate_peak_list as _validate_score_peak_list,
)
from msmcp.mzml import Spectrum
from msmcp.protocol import ErrorCode, ProtocolError
from msmcp.provenance import ModelInfo, Provenance, SourceRef, provenance_for
from msmcp.reporting import UNTRUSTED_DATA_NOTE, escape_inline, escape_table_cell
from msmcp.state import store as reference_store
from msmcp.state.pointers import ReferenceKindError

logger = logging.getLogger("msmcp.tools.search")

ScoringMethod = Literal["classical", "dreams", "lsm-ms2"]
JOB_ID_PATTERN = r"^[0-9a-f]{32}$"
REFERENCE_PATTERN = r"^ptr:[a-z-]+:[A-Za-z0-9_-]+$"


# ======================================================================
# Pydantic schemas
#
# These models enforce argument constraints inside the tool bodies.  The
# human-readable parameter descriptions live on the tool *signatures*, which
# is what the MCP SDK turns into the wire schema.
# ======================================================================
class SearchInput(BaseModel):
    """Validated input for the search_library tool.

    The experimental spectrum comes from exactly one of ``experimental_file``
    (read from disk) or ``spectrum_reference`` (already registered server-side).
    A file may hold thousands of spectra, so ``spectrum_index`` names the one to
    search; it is meaningless with a reference, which already names one spectrum.
    """

    experimental_file: str | None = None
    spectrum_reference: str | None = Field(default=None, pattern=REFERENCE_PATTERN)
    database_file: str = Field(..., min_length=1)
    scoring_method: ScoringMethod = "classical"
    chunk_size: int = Field(default=2000, ge=100, le=10000)
    instrument_class: InstrumentClass | None = None
    spectrum_index: int | None = Field(
        default=None, ge=0, le=security.DEFAULT_POLICY.max_spectra - 1
    )

    @model_validator(mode="after")
    def _exactly_one_query_source(self) -> SearchInput:
        sources = {
            "experimental_file": self.experimental_file,
            "spectrum_reference": self.spectrum_reference,
        }
        supplied = {name: value for name, value in sources.items() if value is not None}
        empty = sorted(name for name, value in supplied.items() if not value.strip())
        if empty:
            raise ValueError(f"{', '.join(empty)} must not be empty")
        if len(supplied) != 1:
            raise ValueError(
                "provide exactly one of experimental_file (read from disk) or "
                "spectrum_reference (already loaded server-side); got "
                f"{sorted(supplied) or 'neither'}"
            )
        if self.spectrum_index is not None and self.spectrum_reference is not None:
            raise ValueError(
                "spectrum_index selects a spectrum inside experimental_file, so "
                "it cannot be combined with spectrum_reference, which already "
                "names exactly one spectrum"
            )
        return self


@dataclass(frozen=True, slots=True)
class QueryContext:
    """Acquisition context that a query spectrum declares, if any.

    Library search is only context-aware when the query actually carries the
    fields that make it comparable to a library record.  ``ms_level`` and
    ``precursor_mz`` come from the source file/reference; ``polarity``,
    ``charge`` and ``isolation_window`` are carried when the reader found them.
    A direct peak-list reference has none of these, which is recorded as
    ``source="unknown"`` rather than guessed.
    """

    ms_level: int | None = None
    precursor_mz: float | None = None
    polarity: str | None = None
    charge: int | None = None
    adduct: str | None = None
    isolation_window: float | None = None
    source: Literal["file", "reference", "unknown"] = "unknown"

    acquisition: SourceAcquisition | None = None

    @property
    def has_usable_precursor(self) -> bool:
        """True when the query states a precursor m/z that can be compared.

        A stated precursor is only comparable when it is a physical m/z: finite
        and greater than zero.  A file that declares ``PEPMASS=0`` (or a
        non-finite value such as ``nan``/``inf``) states nothing a candidate's
        precursor can be measured against, so it is not used as a gate.  Using
        it would not degrade gracefully: zero divides by zero in the ppm
        calculation, and ``nan``/``inf`` makes the comparison false for every
        candidate, which reads as "no library compound matches this precursor"
        instead of "the query did not state a usable precursor".
        """
        mz = self.precursor_mz
        return mz is not None and math.isfinite(mz) and mz > 0.0

    @property
    def usable_for_library_search(self) -> bool:
        """True when the query is MS2 evidence with a usable precursor."""
        return self.ms_level == 2 and self.has_usable_precursor

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-safe record for provenance."""
        return {
            "ms_level": self.ms_level,
            "precursor_mz": self.precursor_mz,
            "polarity": self.polarity,
            "charge": self.charge,
            "adduct": self.adduct,
            "isolation_window": self.isolation_window,
            "source": self.source,
            "usable_for_library_search": self.usable_for_library_search,
        }


class StatusInput(BaseModel):
    """Validated input for check_search_status and cancel_search."""

    job_id: str = Field(..., pattern=JOB_ID_PATTERN)


class PollInput(BaseModel):
    """Validated input for the check_search_status tool.

    Separate from :class:`StatusInput` because polling takes one extra argument:
    the report is delivered once, and ``full_report`` re-requests it.
    """

    job_id: str = Field(..., pattern=JOB_ID_PATTERN)
    full_report: bool = False


# ======================================================================
# Legacy decoy helpers retained for offline investigation and regression tests.
# Production search does not call them: wrong-compound calibration is unvalidated.
# ======================================================================
NULL_SAMPLE_SIZE: Final[int] = 20_000

_NULL_BATCH: Final[int] = 5_000
"""Decoy scores computed per :meth:`SpectrumScorer.score_many` call."""

_COMPOUNDS: list[tuple[str, str, float]] = [
    ("Caffeine", "C8H10N4O2", 194.0804),
    ("Theobromine", "C7H8N4O2", 180.0647),
    ("Theophylline", "C7H8N4O2", 180.0647),
    ("Paraxanthine", "C7H8N4O2", 180.0647),
    ("Glucose", "C6H12O6", 180.0634),
    ("Fructose", "C6H12O6", 180.0634),
    ("Sucrose", "C12H22O11", 342.1162),
    ("Lactose", "C12H22O11", 342.1162),
    ("Aspirin", "C9H8O4", 180.0423),
    ("Ibuprofen", "C13H18O2", 206.1307),
    ("Acetaminophen", "C8H9NO2", 151.0633),
    ("Diazepam", "C16H13ClN2O", 284.0716),
    ("Morphine", "C17H19NO3", 285.1365),
    ("Codeine", "C18H21NO3", 299.1521),
    ("Cocaine", "C17H21NO4", 303.1471),
    ("Nicotine", "C10H14N2", 162.1157),
    ("Serotonin", "C10H12N2O", 176.0950),
    ("Dopamine", "C8H11NO2", 153.0790),
    ("Epinephrine", "C9H13NO3", 183.0895),
    ("Histamine", "C5H9N3", 111.0796),
    ("Atropine", "C17H23NO3", 289.1678),
    ("Quinine", "C20H24N2O2", 324.1838),
    ("Reserpine", "C33H40N2O9", 608.2734),
    ("Penicillin G", "C16H18N2O4S", 334.0987),
    ("Tetracycline", "C22H24N2O8", 444.1533),
    ("Erythromycin", "C37H67NO13", 733.4612),
    ("Chloramphenicol", "C11H12Cl2N2O5", 322.0123),
    ("Warfarin", "C19H16O4", 308.1049),
    ("Testosterone", "C19H28O2", 288.2089),
    ("Estradiol", "C18H24O2", 272.1776),
    ("Cortisol", "C21H30O5", 362.2093),
    ("Cholesterol", "C27H46O", 386.3549),
    ("ATP", "C10H16N5O13P3", 506.9957),
    ("NADH", "C21H27N7O14P2", 663.1091),
    ("Glutathione", "C10H17N3O6S", 307.0838),
    ("Melatonin", "C13H16N2O2", 232.1212),
    ("Taxol", "C47H51NO14", 853.3310),
    ("Vancomycin", "C66H75Cl2N9O24", 1447.4300),
    ("Cyclosporin A", "C62H111N11O12", 1201.8410),
    ("Rapamycin", "C51H79NO13", 913.5551),
]


def _stable_seed(text: str) -> int:
    """Deterministic 31-bit seed derived from *text*.

    ``hash()`` is salted per process (``PYTHONHASHSEED``), so it must not be
    used for reproducible seeding; CRC32 is stable across runs.
    """
    return zlib.crc32(text.encode("utf-8")) & 0x7FFFFFFF


def _generate_peak_list(
    precursor_mz: float,
    num_peaks: int,
    rng: random.Random,
) -> list[tuple[float, float]]:
    """Synthesize a realistic-looking MS/MS peak list."""
    peaks: list[tuple[float, float]] = []
    frag_masses: list[float] = []
    for _ in range(num_peaks):
        frag_masses.append(rng.uniform(50.0, precursor_mz * 0.95))

    frag_masses.sort()
    for fm in frag_masses:
        intensity = rng.expovariate(1.0 / 500.0) * rng.uniform(0.5, 2.0)
        peaks.append((round(fm, 4), round(intensity, 2)))

    peaks.append(
        (
            round(precursor_mz + rng.uniform(-0.1, 0.1), 4),
            round(rng.uniform(100, 1000), 2),
        )
    )
    return peaks


def _build_mock_database(
    n_spectra: int = 2500,
    seed: int = 42,
) -> sqlite3.Connection:
    """Create an in-memory SQLite spectral library with synthetic spectra."""
    rng = random.Random(seed)
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA journal_mode=OFF")

    conn.execute(
        "CREATE TABLE spectra ("
        "  id INTEGER PRIMARY KEY,"
        "  compound_name TEXT NOT NULL,"
        "  formula TEXT NOT NULL,"
        "  precursor_mz REAL NOT NULL"
        ")"
    )
    conn.execute(
        "CREATE TABLE peaks ("
        "  spectrum_id INTEGER NOT NULL,"
        "  mz REAL NOT NULL,"
        "  intensity REAL NOT NULL,"
        "  FOREIGN KEY(spectrum_id) REFERENCES spectra(id)"
        ")"
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_peaks_spec ON peaks(spectrum_id)")

    for spec_id in range(1, n_spectra + 1):
        compound_idx = rng.randrange(len(_COMPOUNDS))
        name, formula, base_mass = _COMPOUNDS[compound_idx]
        precursor_mz = round(base_mass + rng.gauss(0, 0.05), 4)

        conn.execute(
            "INSERT INTO spectra VALUES (?, ?, ?, ?)",
            (spec_id, name, formula, precursor_mz),
        )

        n_peaks = rng.randint(8, 40)
        for mz_val, int_val in _generate_peak_list(precursor_mz, n_peaks, rng):
            conn.execute(
                "INSERT INTO peaks VALUES (?, ?, ?)",
                (spec_id, mz_val, int_val),
            )

    conn.commit()
    logger.info("Built synthetic library: %d spectra", n_spectra)
    return conn


# ======================================================================
# Chunked iterator (memory-safe scan)
# ======================================================================
def _iter_spectra_chunked(
    conn: sqlite3.Connection,
    chunk_size: int = 2000,
) -> Any:
    """Yield (chunk_id, list_of_spectrum_dicts) from the database."""
    total = conn.execute("SELECT COUNT(*) FROM spectra").fetchone()[0]
    offset = 0
    chunk_id = 0

    while offset < total:
        rows = conn.execute(
            "SELECT id, compound_name, formula, precursor_mz "
            "FROM spectra ORDER BY id LIMIT ? OFFSET ?",
            (chunk_size, offset),
        ).fetchall()

        spectra: list[dict[str, Any]] = []
        for row in rows:
            spec_id, name, formula, precursor_mz = row
            peak_rows = conn.execute(
                "SELECT mz, intensity FROM peaks WHERE spectrum_id=? ORDER BY mz",
                (spec_id,),
            ).fetchall()
            spectra.append(
                {
                    "id": spec_id,
                    "compound_name": name,
                    "formula": formula,
                    "precursor_mz": precursor_mz,
                    "peaks": peak_rows,
                }
            )

        yield (chunk_id, spectra)
        chunk_id += 1
        offset += chunk_size


# ======================================================================
# Cosine similarity
# ======================================================================
def _cosine(
    peaks_a: list[tuple[float, float]],
    peaks_b: list[tuple[float, float]],
    tolerance: float | None = None,
) -> float:
    """Reference spelling of the classical score, delegated to the scorer.

    Kept as the stable entry point the audit probes and the scorer-agreement
    tests call.  There is one implementation of the matching and normalisation —
    :class:`~msmcp.models.scoring.ClassicalScorer` — and this is a thin alias for
    it, not a second copy.  *tolerance* defaults to the generic instrument
    class's documented window rather than a local literal.
    """
    window = get_profile(None).ms2_tolerance_da if tolerance is None else tolerance
    return ClassicalScorer(window).score(peaks_a, peaks_b)


# ======================================================================
# Scorer routing — classical peak matching vs. foundation-model embeddings
# ======================================================================
def _build_scorer(
    scoring_method: str,
    ms2_tolerance_da: float | None = None,
) -> SpectrumScorer:
    """Return the scorer for *scoring_method* and its m/z window.

    ``classical`` scores matched peak intensities with greedy m/z alignment; the
    foundation-model methods score whole-spectrum embeddings produced by the
    corresponding real ``SpectralEmbedder`` adapter.  Both are
    :class:`~msmcp.models.scoring.SpectrumScorer` implementations, so the scan and
    its null model are written once against the interface.

    ``ms2_tolerance_da`` defaults to the generic instrument class's documented
    window, so the window is a parameter even when the caller does not set one.
    """
    window = (
        get_profile(None).ms2_tolerance_da
        if ms2_tolerance_da is None
        else ms2_tolerance_da
    )
    return get_scorer(scoring_method, window)


def _scoring_label(
    scoring_method: str,
    ms2_tolerance_da: float | None = None,
) -> str:
    """Human-readable scoring description for report headers."""
    if scoring_method == "classical":
        window = (
            get_profile(None).ms2_tolerance_da
            if ms2_tolerance_da is None
            else ms2_tolerance_da
        )
        return f"classical (greedy peak matching, ±{window:g} Da)"
    embedder = get_embedder(scoring_method)
    return (
        f"{embedder.name} deep embedding ({embedder.embedding_dim}-d, "
        f"{embedder.backend_label})"
    )


def _model_info(scoring_method: str) -> ModelInfo | None:
    """Describe the model behind an embedding-scored search, if any."""
    if scoring_method == "classical":
        return None
    embedder = get_embedder(scoring_method)
    return ModelInfo(
        name=embedder.name,
        backend=embedder.backend,
        embedding_dim=embedder.embedding_dim,
        checkpoint=os.environ.get(LSM_MS2_CKPT_ENV),
    )


def _decoy_spectrum(
    peaks: list[tuple[float, float]],
    rng: random.Random,
) -> list[tuple[float, float]]:
    """Return a decoy of *peaks* for the null score distribution.

    The decoy keeps the acquired m/z values and the intensity *distribution* but
    permutes the intensities across the m/z positions, so the fragment masses no
    longer explain the intensities.  That is the property the score is supposed
    to measure, and it is what makes the null a representable "this spectrum is
    not the right one" case.

    The previous implementation shuffled the ``(mz, intensity)`` pair list, which
    is a no-op for every scorer in this module: the classical scorer sorts the
    reference by m/z before matching, the mock embedders hash peaks
    order-independently by design, and the real DreaMS preprocessor sorts by m/z.
    The "decoy" scores were therefore bit-identical to the target scores and the
    FDR/p-value column was calibrated against a copy of the target distribution.

    A spectrum with fewer than two peaks, or with all-equal intensities, carries
    no intensity pattern to permute; callers should skip such spectra rather than
    count a decoy that equals its target.
    """
    if len(peaks) < 2:
        raise ValueError("a decoy needs at least two peaks")
    intensities = [p[1] for p in peaks]
    order = sorted(range(len(peaks)), key=lambda i: peaks[i][0])
    permuted = list(intensities)
    for _ in range(4):
        rng.shuffle(permuted)
        if permuted != intensities:
            break
    else:  # all intensities equal: rotate, which is still a no-op numerically
        return [(peaks[i][0], intensities[i]) for i in order]
    return [(peaks[i][0], permuted[j]) for j, i in enumerate(order)]


def _permutable(peaks: list[tuple[float, float]]) -> bool:
    """True when *peaks* has an intensity pattern a decoy can actually break."""
    return len(peaks) >= 2 and len({p[1] for p in peaks}) >= 2


# ======================================================================
# FDR / p-value calculations
# ======================================================================
def _benjamini_hochberg(p_values: list[float]) -> list[float]:
    """Return q-values via the Benjamini-Hochberg procedure."""
    n = len(p_values)
    indexed = sorted(enumerate(p_values), key=lambda x: x[1])
    q_values = [0.0] * n
    for rank, (orig_idx, p) in enumerate(indexed, start=1):
        q = min(p * n / rank, 1.0)
        q_values[orig_idx] = q
    for i in range(n - 2, -1, -1):
        q_values[indexed[i][0]] = min(
            q_values[indexed[i][0]], q_values[indexed[i + 1][0]]
        )
    return q_values


def _estimate_empirical_p(
    target_scores: list[float],
    null_scores: list[float],
) -> list[float]:
    """Estimate empirical p-values from a null score distribution.

    p = (1 + #null_scores >= target_score) / (1 + #null_scores)

    The comparison is inclusive.  Counting only *strictly greater* null scores
    (``side="right"``) makes every tied score look significant, and ties are not
    an edge case: a real library's null distribution is dominated by scores of
    exactly zero, so the strict comparison handed a passing p-value to spectra
    with no shared fragments at all.
    """
    null_arr = np.sort(np.asarray(null_scores, dtype=np.float64))
    n_null = len(null_arr)
    p_vals: list[float] = []
    for s in target_scores:
        below = np.searchsorted(null_arr, s, side="left")
        count_ge = n_null - below
        p = (1.0 + count_ge) / (1.0 + n_null)
        p_vals.append(p)
    return p_vals


# ======================================================================
# Experimental spectrum sources
# ======================================================================
def _peaks_from_reference(reference: str) -> list[tuple[float, float]]:
    """Resolve a registered spectrum or peak list into ``(mz, intensity)`` pairs.

    Resolution happens on the event loop, before the job is submitted, so a
    stale or mistyped reference fails immediately and loudly instead of
    surfacing later as a failed background job.
    """
    peaks = np.asarray(reference_store.peak_list_of(reference), dtype=np.float64)
    if peaks.ndim != 2 or peaks.shape[1] != 2 or peaks.shape[0] == 0:
        raise MsmcpError(
            f"Reference {reference!r} does not hold a usable peak list; got "
            f"shape {peaks.shape}."
        )
    return [(float(mz), float(intensity)) for mz, intensity in peaks]


def _context_from_spectrum(
    spectrum: Spectrum, source: Literal["file", "reference"]
) -> QueryContext:
    """Copy the acquisition context a parsed spectrum actually declares."""
    return QueryContext(
        ms_level=spectrum.ms_level,
        precursor_mz=spectrum.precursor_mz,
        polarity=spectrum.polarity,
        charge=getattr(spectrum, "charge", None),
        isolation_window=getattr(spectrum, "isolation_window", None),
        source=source,
        acquisition=spectrum.acquisition,
    )


def _reference_context(reference: str) -> QueryContext:
    """Context from a spectrum reference; unknown for a raw peak list."""
    try:
        spectrum = reference_store.resolve_spectrum(reference)
    except ReferenceKindError:
        return QueryContext(source="unknown")
    return _context_from_spectrum(spectrum, "reference")


def _spectrum_label(spectrum: Spectrum, spectrum_index: int) -> str:
    """Name one spectrum the way the dispatch reply reports it."""
    if spectrum.ms_level == 1:
        level = "MS1"
    elif spectrum.ms_level == 2:
        level = "MS2"
    elif spectrum.ms_level is None:
        level = "MS level not declared"
    else:
        level = f"MS{spectrum.ms_level}"

    parts = [f"spectrum #{spectrum_index}", level]
    if spectrum.retention_time is not None:
        parts.append(f"RT {spectrum.retention_time:.3f} min")
    if spectrum.precursor_mz is not None:
        parts.append(f"precursor m/z {spectrum.precursor_mz:.4f}")
    parts.append(f"{spectrum.mz.size} peaks")
    return "(" + ", ".join(parts) + ")"


def _peaks_from_file(
    file_path: str, spectrum_index: int
) -> tuple[list[tuple[float, float]], str, QueryContext]:
    """Read one spectrum of *file_path* as a real experimental peak list.

    Returns the peaks, a label naming their source and the stated ion mode. The file
    is opened through the ingestion layer, so the query of a search is always
    genuine data and a missing or malformed file fails loudly instead of quietly
    producing a synthetic stand-in.

    The spectrum is selected by index **and reported**, because the first
    spectrum of a real LC-MS/MS file is normally an MS1 survey scan: a search
    that silently used it would compare an MS1 against an MS2 library and
    present the result as though it meant something.  An empty scan — ordinary
    in real acquisitions — is refused rather than dispatched, since a search
    with no query peaks cannot return anything meaningful.
    """
    policy = ingest.DEFAULT_POLICY
    if spectrum_index >= policy.max_spectra:
        raise security.SpectrumCountExceededError(
            f"spectrum_index={spectrum_index} requires reading {spectrum_index + 1} "
            f"spectra, exceeding the configured max_spectra={policy.max_spectra} "
            "request limit."
        )
    source = ingest.resolve_source(file_path, policy)
    for current, candidate in enumerate(source.iter_spectra()):
        if current != spectrum_index:
            continue
        peaks = [
            (float(mz), float(intensity))
            for mz, intensity in zip(candidate.mz, candidate.intensity, strict=True)
        ]
        if not peaks:
            raise EmptySpectrumError(
                f"Spectrum #{spectrum_index} of `{escape_inline(file_path)}` "
                f"contains no peaks, "
                f"so there is nothing to search.  Empty scans are ordinary in "
                f"real acquisitions; call `load_mzml_summary` to find a "
                f"populated one and pass its index."
            )
        return (
            peaks,
            _spectrum_label(candidate, spectrum_index),
            _context_from_spectrum(candidate, "file"),
        )

    raise SpectrumIndexError(
        f"`{escape_inline(file_path)}` contains no spectrum at index "
        f"{spectrum_index}.  The file was read successfully, so the index is "
        f"out of range; check the file's spectrum count."
    )


# ======================================================================
# The search itself — CPU-bound, run on an executor worker thread
# ======================================================================
@dataclass(frozen=True, slots=True)
class SearchRequest:
    """Everything the CPU-bound scan needs, resolved before dispatch.

    ``experimental_peaks`` is real data: the tool resolves either a file or a
    server-side reference into peaks *before* submitting the job, so the scan
    itself never touches the filesystem.
    """

    database_file: str
    experimental_peaks: tuple[tuple[float, float], ...]
    scoring_method: ScoringMethod = "classical"
    chunk_size: int = 2000
    experimental_file: str | None = None
    spectrum_reference: str | None = None
    instrument_class: str | None = None
    query_spectrum_index: int | None = None
    query_polarity: str | None = None
    query_context: QueryContext | None = None
    library_validation_mode: str = "cached"
    library_validation_status: str = "unvalidated"
    library_validation_receipt: ValidationReceipt | None = None


@dataclass(frozen=True, slots=True)
class SearchSummary:
    """The headline numbers of a finished scan, without the report text.

    Rendered by :func:`_digest_lines` when a client polls a job whose report it
    has already been given, so a repeat poll costs a few hundred bytes instead
    of the whole report.
    """

    library_size: int
    library_synthetic: bool
    library_format: str | None
    query_peaks: int
    query_source: str
    mode: str
    threshold: float | None
    n_hits: int
    top_compound: str | None
    top_score: float | None
    top_significance: float | None
    query_context_status: str = "unavailable"
    precursor_tolerance_applied: bool = False
    n_context_matched: int = 0
    n_context_unknown: int = 0
    n_context_excluded: int = 0


@dataclass(frozen=True, slots=True)
class SearchOutcome:
    """The report, its provenance, and the numbers a repeat poll needs."""

    report: str
    provenance: Any
    summary: SearchSummary


class _TopHits:
    """Retain only the best-scoring candidates while counting every hit.

    The scan streams a library, so keeping one dict per candidate would make
    memory grow with the library even though the report shows at most twenty
    rows.  A bounded min-heap keeps that promise: ``add`` is O(log k) and
    ``ordered`` is O(k log k) for the fixed display size ``k``.

    Ties keep the candidate seen first, matching the stable ``sorted`` order
    the unbounded implementation used.
    """

    __slots__ = ("_heap", "_limit", "_seen", "n_hits")

    def __init__(self, limit: int = 20) -> None:
        if limit <= 0:
            raise ValueError(f"limit must be positive, got {limit!r}")
        self._limit = limit
        self._heap: list[tuple[float, int, dict[str, Any]]] = []
        self._seen = 0
        self.n_hits = 0

    def add(self, hit: dict[str, Any]) -> None:
        """Consider *hit*; keep it only if it ranks in the best ``limit``."""
        entry = (float(hit["score"]), -self._seen, hit)
        self._seen += 1
        self.n_hits += 1
        if len(self._heap) < self._limit:
            heapq.heappush(self._heap, entry)
        elif entry > self._heap[0]:
            heapq.heapreplace(self._heap, entry)

    def ordered(self) -> list[dict[str, Any]]:
        """Return the retained hits: score descending, then first-seen order."""
        return [
            hit
            for _score, _order, hit in sorted(
                self._heap, key=lambda item: (-item[0], -item[1])
            )
        ]


def _library_spec(database_file: str) -> tuple[int, int]:
    """Deterministic ``(n_spectra, seed)`` for the synthetic library of a path.

    Seeded from the file *name*, not from the full path.  The fallback never
    opens the file, so the directories above it carry no meaning -- and seeding
    from an absolute path made one commit generate a different placeholder
    library in every checkout, which is a reproducibility defect rather than a
    feature.

    Kept as its own function so tests can rebuild the exact library a scan uses
    (e.g. to take a real library spectrum as a known true-positive query)
    without duplicating the seeding order.
    """
    rng = random.Random(_stable_seed(Path(database_file).name))
    return rng.randint(500, 5000), rng.randint(0, 2**31)


ENV_LIBRARY_FALLBACK: Final = "MSMCP_LIBRARY_FALLBACK"
"""Environment variable selecting what an unreadable library path does.

``refuse`` (the default) fails closed.  ``synthetic`` enables the labelled
demonstration library, exactly as ``MSMCP_EMBEDDING_BACKEND=mock`` enables the
mock embedders: a fabricated library that answers a real search is a scientific
hazard, so it is never reached by accident.  Like that flag, the value is
compared exactly — no case folding, no whitespace stripping — so anything
other than the literal ``synthetic`` refuses.
"""

LIBRARY_FALLBACK_REFUSE: Final = "refuse"
LIBRARY_FALLBACK_SYNTHETIC: Final = "synthetic"


def synthetic_library_allowed() -> bool:
    """Whether an unsupported library path may use the synthetic demo library.

    True only for the exact value ``synthetic``.  A near-miss (``Synthetic``,
    ``synthetic `` with a trailing space, ``synth``) is not normalised into the
    flag: a typo must never be able to enable a fabrication.
    """
    return os.environ.get(ENV_LIBRARY_FALLBACK) == LIBRARY_FALLBACK_SYNTHETIC


def _refuse_unsupported_library(database_file: str) -> None:
    """Raise unless the caller opted into the synthetic demonstration library.

    The local diagnostic quotes the file name as inert text.
    """
    if synthetic_library_allowed():
        return
    selected = os.environ.get(ENV_LIBRARY_FALLBACK, "")
    # Set, but to something that is neither the default nor the flag: say so,
    # or the reader who typed ``Synthetic`` is told only to set what they set.
    not_honoured = (
        f" {ENV_LIBRARY_FALLBACK} is set, but not to that exact value "
        "(lowercase, no surrounding whitespace), so it was not honoured."
        if selected not in ("", LIBRARY_FALLBACK_REFUSE)
        else ""
    )
    raise UnsupportedFormatError(
        f"'{escape_inline(Path(database_file).name)}' is not a spectral library "
        "MSMCP can read, so the search was not run. MSMCP reads MSP/NIST text "
        "(.msp, .msp.gz), MGF (.mgf, .mgf.gz) and SQLite (.sqlite, .db); a path "
        "in any other format is refused rather than answered from a fabricated "
        "library. To run the labelled demonstration library on purpose, set "
        f"{ENV_LIBRARY_FALLBACK}={LIBRARY_FALLBACK_SYNTHETIC}.{not_honoured}"
    )


def _library_provider_for(database_file: str) -> LibraryProvider | None:
    """Return a real provider for *database_file*, or ``None`` for the fallback.

    A path whose suffix names a supported library format is resolved through the
    security boundary — allowed root (symlinks resolved), size limit, read-only
    — and any failure propagates rather than being papered over.  A path no
    reader understands returns ``None``; the caller then refuses it, or uses the
    labelled synthetic library when that demonstration was opted into.

    The policy is looked up at call time (``security.DEFAULT_POLICY``) so a test
    or embedder can substitute one, matching how ingestion resolves its paths.
    """
    if not library.is_supported_library_path(database_file):
        return None
    return library.get_library_provider(database_file, security.DEFAULT_POLICY)


def _validate_library_for_dispatch(
    database_file: str,
    library_provider: LibraryProvider | None,
) -> tuple[str, str, ValidationReceipt | None]:
    """Run pre-dispatch library validation off the event loop.

    Full strict parsing and content hashing can take seconds on large
    libraries, so the async tool awaits this helper through
    :func:`asyncio.to_thread`.  Cached mode reuses content-bound receipts and
    keeps the bounded first-record probe on a miss; strict mode completes a
    full parse before dispatch and caches the receipt when possible.
    """
    validation_mode = library_validation.validation_mode_from_env()
    library_validation_status = "synthetic"
    validation_receipt: ValidationReceipt | None = None
    if library_provider is not None:
        cache_dir = library_validation.validation_cache_dir_from_env()
        lookup = library_validation.prepare_dispatch(
            database_file,
            security.DEFAULT_POLICY,
            cache_dir,
            mode=validation_mode,
        )
        if lookup.status == "validated":
            validation_receipt = lookup.receipt
            library_validation_status = (
                "full_preflight" if validation_mode == "strict" else "cached_receipt"
            )
        else:
            # Cached mode preserves immediate dispatch on a cold library;
            # the bounded prefix probe still catches first-record corruption.
            library_provider.validate()
            library_validation_status = "first_record_probe"
    return validation_mode, library_validation_status, validation_receipt


def _library_scan_dict(spectrum: library.LibrarySpectrum) -> dict[str, Any]:
    """Shape a :class:`~msmcp.library.LibrarySpectrum` for the scan loop.

    ``peaks`` and ``metadata`` are already immutable (a tuple of pairs and a
    read-only mapping), so they are handed on by reference.  Copying them once
    per spectrum would allocate twice per library entry for no safety gain.
    """
    return {
        "id": spectrum.index,
        "compound_name": spectrum.compound_name,
        "formula": spectrum.formula,
        "precursor_mz": spectrum.precursor_mz,
        "peaks": spectrum.peaks,
        "polarity": spectrum.polarity,
        "metadata": spectrum.metadata,
    }


def _precursor_delta(
    query_mz: float,
    candidate_mz: float,
    tolerance: Any,
) -> tuple[bool, float]:
    """Return ``(within_tolerance, delta)`` in the profile's declared unit."""
    if tolerance.unit == "ppm":
        delta = (candidate_mz - query_mz) / query_mz * 1_000_000.0
    else:
        delta = candidate_mz - query_mz
    return abs(delta) <= tolerance.value, delta


def _declared_value(
    resolution: Resolution, fallback: Any, label: str
) -> tuple[Any, str | None]:
    """The value a field may supply to a gate, or the reason it cannot.

    A declared or equivalent field supplies its value.  An ambiguous or
    uninterpretable field supplies nothing, whatever a scalar fallback says, so a
    contradiction can neither satisfy nor fail a gate.  An absent field uses the
    scalar the reader supplied, when there is one.
    """
    if resolution.status in ("declared", "equivalent"):
        return resolution.value, None
    if resolution.status == "ambiguous":
        return None, f"reference {label} ambiguous"
    if resolution.status == "invalid":
        return None, f"reference {label} not interpretable"
    if fallback is None:
        return None, f"reference {label} not stated"
    return fallback, None


def _assess_eligibility(
    context: QueryContext,
    candidate: dict[str, Any],
    profile: InstrumentProfile,
) -> dict[str, Any]:
    """Decide whether *candidate* is compatible with the query context.

    The policy is deliberately conservative and visible: an MS1 query is not
    MS/MS evidence and is refused before dispatch; a candidate whose stated
    precursor is outside the profile window, or whose stated polarity, charge
    or adduct conflicts with the query, is excluded before ranking.  A candidate
    that simply does not state one of those fields stays in the ranking but is
    labelled ``unknown``, never promoted to a context-matched identification.  The
    same holds for a field whose declarations contradict each other or cannot be
    interpreted: such a field supplies no value to a gate (see
    :func:`msmcp.library.resolve_declarations`), and the reason names the field.
    """
    if context.ms_level == 1 or context.ms_level not in (None, 2):
        return {
            "status": "excluded",
            "reason": "query_is_not_ms2",
            "precursor_applied": False,
        }

    unknown: list[str] = []
    excluded: list[str] = []
    precursor_applied = False
    precursor_delta: float | None = None
    resolved = resolve_declarations(candidate.get("metadata") or {})
    ambiguous_fields = tuple(
        name
        for name, resolution in resolved.items()
        if resolution.status == "ambiguous"
    )

    if context.precursor_mz is None:
        unknown.append("query precursor m/z not stated")
    elif not context.has_usable_precursor:
        unknown.append("query precursor m/z unusable (not finite and positive)")
    else:
        candidate_mz, reason = _declared_value(
            resolved["precursor_mz"], candidate.get("precursor_mz"), "precursor m/z"
        )
        if reason is not None:
            unknown.append(reason)
        else:
            precursor_applied = True
            within, precursor_delta = _precursor_delta(
                context.precursor_mz, float(candidate_mz), profile.precursor_tolerance
            )
            if not within:
                excluded.append("precursor outside declared tolerance")

    if context.polarity is not None:
        candidate_polarity, reason = _declared_value(
            resolved["polarity"], candidate.get("polarity"), "polarity"
        )
        if reason is not None:
            unknown.append(reason)
        elif candidate_polarity != context.polarity:
            excluded.append("polarity mismatch")

    if context.charge is not None:
        signed_charge, reason = _declared_value(resolved["charge"], None, "charge")
        if reason is not None:
            unknown.append(reason)
        elif abs(int(signed_charge)) != context.charge:
            excluded.append("charge mismatch")

    if context.adduct is not None:
        candidate_adduct, reason = _declared_value(resolved["adduct"], None, "adduct")
        if reason is not None:
            unknown.append(reason)
        elif candidate_adduct != normalise_adduct(context.adduct):
            excluded.append("adduct mismatch")

    if excluded:
        status = "excluded"
    elif unknown:
        status = "unknown"
    else:
        status = "matched"
    return {
        "status": status,
        "reason": "; ".join(excluded or unknown) or None,
        "precursor_applied": precursor_applied,
        "precursor_delta": precursor_delta,
        "ambiguous_fields": ambiguous_fields,
    }


def _validate_similarity_score(score: float, scoring_method: str) -> None:
    low, high = (
        (-1.0, 1.0) if scoring_method in EMBEDDING_SCORER_METHODS else (0.0, 1.0)
    )
    if not math.isfinite(score) or not low <= score <= high:
        raise MsmcpError(
            f"{scoring_method} scorer returned invalid similarity score "
            f"{score!r}; expected a finite value in [{low:g}, {high:g}]. "
            "Check the scoring backend and input spectra before retrying."
        )


def _classical_chunk_scores(
    scorer: ClassicalScorer,
    query: list[tuple[float, float]],
    chunk: list[dict[str, Any]],
    context: QueryContext,
    profile: InstrumentProfile,
) -> tuple[list[dict[str, Any]], list[float]]:
    """Batch pure classical work, preserving the original first failure.

    Eligibility and eager scoring can encounter a later error before an earlier
    score is checked. On failure only, replay the original per-candidate order.
    This is safe only for the built-in, stateless ClassicalScorer; a failed batch
    never becomes a successful search, even if replay itself finds no error.
    """
    try:
        assessments = [_assess_eligibility(context, spec, profile) for spec in chunk]
        eligible = [
            spec["peaks"]
            for spec, assessment in zip(chunk, assessments, strict=True)
            if assessment["status"] != "excluded"
        ]
        scores = scorer.score_many(query, eligible) if eligible else []
        if len(scores) != len(eligible):
            raise MsmcpError(
                "classical scorer returned an incorrect batch score count: "
                f"expected {len(eligible)}, got {len(scores)}."
            )
        for score in scores:
            _validate_similarity_score(score, "classical")
        return assessments, scores
    except Exception:
        # Do not mask an earlier invalid score/record with a later batch error.
        # Both operations are pure; counters and output are updated by the caller.
        for spec in chunk:
            assessment = _assess_eligibility(context, spec, profile)
            if assessment["status"] != "excluded":
                _validate_similarity_score(
                    scorer.score(query, spec["peaks"]), "classical"
                )
        raise


def _run_scan(request: SearchRequest) -> SearchOutcome:
    """Run the full library search and return the report with its provenance.

    The library is read from disk when ``database_file`` names a readable
    library format (:mod:`msmcp.library`, routed through the security boundary);
    otherwise a deterministic synthetic library is generated and the report
    says so.  The query spectrum is real data resolved before dispatch.  The
    chunked scan, similarity ranking and report formatting are the same on either
    path. Significance is uncalibrated for every library size.

    This function is CPU-bound; the executor runs it on a worker thread so the
    MCP event loop stays responsive.
    """
    scoring_method = request.scoring_method
    database_file = request.database_file
    chunk_size = request.chunk_size
    profile = get_profile(request.instrument_class)
    ms2_tolerance_da = profile.ms2_tolerance_da
    context = request.query_context or QueryContext(
        polarity=request.query_polarity,
        source=(
            "file"
            if request.experimental_file
            else "reference"
            if request.spectrum_reference
            else "unknown"
        ),
    )
    if context.ms_level == 1:
        raise MsmcpError(
            "the query spectrum is an MS1 survey scan. Library search compares "
            "MS2 fragment spectra, so an MS1 spectrum is not evidence for an "
            "MS2 library match. Choose an MS2 spectrum with `list_spectra` or "
            "`load_mzml_summary` and pass its index."
        )
    if context.ms_level not in (None, 2):
        raise MsmcpError(
            f"the query spectrum is MS{context.ms_level}. This library search "
            "compares MS2 fragment spectra; choose an MS2 spectrum."
        )

    scorer = _build_scorer(scoring_method, ms2_tolerance_da)
    # A real library (MSP/NIST text or MGF) is read through the security boundary; a
    # path with no reader is refused unless the synthetic demonstration library
    # was opted into.
    provider = _library_provider_for(database_file)
    if provider is None:
        _refuse_unsupported_library(database_file)
    library_info: LibraryInfo | None = None
    conn: sqlite3.Connection | None = None
    if provider is not None:
        library_info = provider.describe()
        n_spectra = library_info.n_spectra
    else:
        n_spectra, library_seed = _library_spec(database_file)
        conn = _build_mock_database(n_spectra=n_spectra, seed=library_seed)
    try:
        exp_peaks = list(request.experimental_peaks)
        if not exp_peaks:
            raise MsmcpError(
                "the search query has no peaks; a search cannot run against an "
                "empty spectrum."
            )
        logger.info("Scoring %d real query peaks", len(exp_peaks))

        # Wrong-compound null admissibility is unvalidated. Return candidates
        # by similarity without statistical discovery claims. Context-incompatible
        # candidates are excluded before ranking; context-unknown candidates stay
        # in the ranking but are labelled as such.
        top_hits = _TopHits(limit=20)
        eligibility_counts: dict[str, int] = {
            "matched": 0,
            "unknown": 0,
            "excluded": 0,
        }
        exclusion_reasons: dict[str, int] = {}
        ambiguous_declarations: dict[str, int] = {}
        precursor_gate_applied = False
        references_stating_precursor = 0
        logger.info("Scanning %d spectra in chunks of %d", n_spectra, chunk_size)

        def _chunks() -> Iterator[tuple[int, list[dict[str, Any]]]]:
            if provider is not None:
                for chunk_id, spectra in enumerate(provider.iter_spectra(chunk_size)):
                    yield chunk_id, [_library_scan_dict(s) for s in spectra]
            else:
                assert conn is not None
                yield from _iter_spectra_chunked(conn, chunk_size)

        for chunk_id, chunk in _chunks():
            if type(scorer) is ClassicalScorer:
                assessments, scores = _classical_chunk_scores(
                    scorer, exp_peaks, chunk, context, profile
                )
                batch_scores = iter(scores)
            else:
                # Embeddings and alternative scorers keep their original path.
                assessments = []
                batch_scores = None
            for index, spec in enumerate(chunk):
                if spec["precursor_mz"] is not None:
                    references_stating_precursor += 1
                assessment = (
                    assessments[index]
                    if batch_scores is not None
                    else _assess_eligibility(context, spec, profile)
                )
                status = str(assessment["status"])
                eligibility_counts[status] += 1
                for ambiguous_field in assessment.get("ambiguous_fields", ()):
                    ambiguous_declarations[ambiguous_field] = (
                        ambiguous_declarations.get(ambiguous_field, 0) + 1
                    )
                precursor_gate_applied = precursor_gate_applied or bool(
                    assessment["precursor_applied"]
                )
                if status == "excluded":
                    reason = str(assessment["reason"])
                    exclusion_reasons[reason] = exclusion_reasons.get(reason, 0) + 1
                    continue
                score = (
                    next(batch_scores)
                    if batch_scores is not None
                    else scorer.score(exp_peaks, spec["peaks"])
                )
                _validate_similarity_score(score, scoring_method)
                top_hits.add(
                    {
                        "id": spec["id"],
                        "compound_name": spec["compound_name"],
                        "formula": spec["formula"],
                        "precursor_mz": spec["precursor_mz"],
                        "score": score,
                        "polarity": spec.get("polarity"),
                        "context_status": status,
                        "context_reason": assessment["reason"],
                        "precursor_delta": assessment["precursor_delta"],
                    }
                )
            logger.debug("Chunk %d: processed %d spectra", chunk_id, len(chunk))

        if (
            provider is not None
            and request.library_validation_receipt is not None
            and not library_validation.receipt_is_current(
                database_file,
                request.library_validation_receipt,
                security.DEFAULT_POLICY,
            )
        ):
            raise library_validation.ValidationReceiptError(
                f"Library `{escape_inline(database_file)}` changed after its "
                "validation receipt was checked; the result is not reported as "
                "currently validated."
            )

        hits = top_hits.ordered()
        n_hits = top_hits.n_hits
        top_n = len(hits)
        lines = _report_banner(request, database_file, n_spectra, library_info)
        lines.extend(["", UNTRUSTED_DATA_NOTE, ""])

        if request.spectrum_reference:
            query_line = (
                f"Query spectrum: reference "
                f"`{escape_inline(request.spectrum_reference)}` "
                f"({len(exp_peaks)} real peaks, held server-side)"
            )
        else:
            query_line = (
                f"Query spectrum: `{escape_inline(request.experimental_file)}` "
                f"({len(exp_peaks)} real peaks, read from disk)"
            )
        lines.append(query_line)
        context_parts: list[str] = []
        if context.ms_level is not None:
            context_parts.append(f"MS{context.ms_level}")
        if context.precursor_mz is not None:
            context_parts.append(f"precursor m/z {context.precursor_mz:.4f}")
        if context.polarity is not None:
            context_parts.append(f"ion mode {context.polarity}")
        if context.charge is not None:
            context_parts.append(f"charge {context.charge}")
        if context.isolation_window is not None:
            context_parts.append(f"isolation window {context.isolation_window:g} m/z")
        if context_parts:
            lines.append("Query context: " + ", ".join(context_parts))
        else:
            lines.append(
                "Query context: unavailable for eligibility (fragment-only exploratory ranking)"
            )
        lines.append(
            "Query precursor activation: " + activation_summary(context.acquisition)
        )
        lines.append("Library activation comparability: unknown (not assessed).")
        lines.append(
            f"Scoring method: {_scoring_label(scoring_method, ms2_tolerance_da)}"
        )
        if similarity_contract_for(scoring_method) == SIGNED_EMBEDDING_CONTRACT:
            lines.append(
                "Similarity contract: raw signed cosine in [-1, 1] "
                "(negative means anti-correlation/divergence, not a mismatch "
                "verdict; not a probability, confidence or calibrated FDR)."
            )
        lines.append(
            f"Instrument class: {profile.instrument_class} "
            f"(configured MS2 window ±{ms2_tolerance_da:g} Da)"
        )
        lines.append("")

        lines.extend(
            [
                "> ⚠️ **SIGNIFICANCE UNCALIBRATED.** Wrong-compound null "
                "admissibility and false-discovery-rate control have not been validated. "
                "These are similarity-ranked candidates; no p-values, q-values, "
                "or 5% error-rate guarantee are provided.",
                "",
            ]
        )
        if precursor_gate_applied:
            lines.append(
                "Context gate: precursor m/z within "
                f"±{profile.precursor_tolerance.describe()}; polarity, charge and "
                "adduct compared when both query and reference state them."
            )
        elif not context.usable_for_library_search:
            lines.append(
                "Context gate: not applied — the query does not state a usable "
                "MS2 precursor m/z. Ranking is fragment-only exploratory and is "
                "not a context-aware library match."
            )
        else:
            # The query did state a precursor; the library did not.  Saying the
            # query lacked one would blame the wrong side of the comparison.
            lines.append(
                "Context gate: not evaluable — the query states a usable MS2 "
                f"precursor m/z {context.precursor_mz:.4f}, but "
                f"{references_stating_precursor} of {n_spectra} library spectra "
                "state one, so precursor compatibility was never checked. "
                "Ranking is fragment-only exploratory and is not a context-aware "
                "library match."
            )
        reason_text = (
            ", ".join(
                f"{reason} ({count})" for reason, count in exclusion_reasons.items()
            )
            or "none"
        )
        lines.append(
            f"Context eligibility: {eligibility_counts['matched']} matched, "
            f"{eligibility_counts['unknown']} unknown, "
            f"{eligibility_counts['excluded']} excluded before ranking "
            f"(reasons: {reason_text})."
        )
        if ambiguous_declarations:
            contradictory = ", ".join(sorted(ambiguous_declarations))
            lines.append(
                "Contradictory library declarations are not resolved and no value "
                f"is taken from them for gates: {contradictory}. The affected "
                "candidates stay in their own status, and every spelling is kept in "
                "the record's metadata."
            )
        lines.append("")

        if not hits:
            lines.append(
                "**No context-eligible or context-unknown library candidates.**"
            )
        else:
            lines.extend(
                [
                    f"Showing the top {top_n} of {n_hits} candidate(s), "
                    "ranked by similarity; no significance filter applied:",
                    "",
                    "| Rank | Compound | Score | Precursor m/z | Formula | Polarity | Context |",
                    "|------|----------|-------|---------------|---------|----------|---------|",
                ]
            )
            for i, h in enumerate(hits[:top_n], start=1):
                lines.append(
                    f"| {i} | {escape_table_cell(h['compound_name'])} | {h['score']:.4f} | "
                    f"{_cell_precursor(h['precursor_mz'])} | "
                    f"{_cell_formula(h['formula'])} | "
                    f"{_cell_polarity(h.get('polarity'), context.polarity)} | "
                    f"{_cell_context(h)} |"
                )
            unknown_shown = sum(
                1 for hit in hits[:top_n] if hit["context_status"] == "unknown"
            )
            if unknown_shown:
                lines.extend(
                    [
                        "",
                        f"⚠ {unknown_shown} of the candidates shown do not state all "
                        "the context needed to verify compatibility. They remain "
                        "ranked as exploratory candidates, not context-matched "
                        "identifications.",
                    ]
                )

        provenance = _search_provenance(
            request,
            n_spectra,
            len(exp_peaks),
            library_info,
            profile,
            context=context,
            eligibility_counts=eligibility_counts,
            exclusion_reasons=exclusion_reasons,
            ambiguous_declarations=ambiguous_declarations,
            precursor_gate_applied=precursor_gate_applied,
            n_hits=n_hits,
        )
        lines.append("")
        lines.append("---")
        if library_info is not None:
            lines.append(
                f"*Provenance: {provenance.operation}, method "
                f"`{scoring_method}`; query source "
                f"`{escape_inline(request.spectrum_reference or request.experimental_file)}`.  "
                f"Library: {library_info.format} read from disk "
                f"({n_spectra:,} spectra), `{escape_inline(database_file)}`.*"
            )
        else:
            lines.append(
                f"*Provenance: {provenance.operation}, method "
                f"`{scoring_method}`; query source "
                f"`{escape_inline(request.spectrum_reference or request.experimental_file)}`.  "
                f"Library: synthetic ({n_spectra:,} spectra), not read from "
                f"`{escape_inline(database_file)}`.*"
            )

        logger.info(
            "_run_scan(db=%r, n=%d, mode=%s) -> %d hits (top %.4f)",
            database_file,
            n_spectra,
            "uncalibrated similarity ranking",
            n_hits,
            hits[0]["score"] if hits else 0.0,
        )
        summary = SearchSummary(
            library_size=n_spectra,
            library_synthetic=library_info is None,
            library_format=library_info.format if library_info is not None else None,
            query_peaks=len(exp_peaks),
            query_source=request.spectrum_reference
            or request.experimental_file
            or "unknown",
            mode="uncalibrated similarity ranking",
            threshold=None,
            n_hits=n_hits,
            top_compound=hits[0]["compound_name"] if hits else None,
            top_score=hits[0]["score"] if hits else None,
            top_significance=None,
            query_context_status=(
                "matched" if context.usable_for_library_search else "unavailable"
            ),
            precursor_tolerance_applied=precursor_gate_applied,
            n_context_matched=eligibility_counts["matched"],
            n_context_unknown=eligibility_counts["unknown"],
            n_context_excluded=eligibility_counts["excluded"],
        )
        return SearchOutcome(
            report="\n".join(lines), provenance=provenance, summary=summary
        )

    finally:
        if conn is not None:
            conn.close()


def _report_banner(
    request: SearchRequest,
    database_file: str,
    n_spectra: int,
    library_info: LibraryInfo | None,
) -> list[str]:
    """Return the mandatory truthfulness banner for a search report.

    The banner precedes the hit table so it survives a host that only forwards
    the head of a tool result, and it always names which library answered the
    query: a real file read from disk, or the labelled synthetic fallback.  The
    query is real in both cases and the banner never claims otherwise.
    """
    if library_info is not None:
        digest = escape_inline(
            library_info.digest or "not computed (file exceeds the digest limit)"
        )
        return [
            "> ✅  **REAL LIBRARY — READ FROM DISK.**",
            ">",
            f"> The library below was read from disk as {library_info.format} "
            f"({library_info.version or 'text'}) and searched for real.  Hits are "
            f"candidate library matches ranked by the stated scorer, "
            f"not validated compound identifications.",
            ">",
            f"> Library digest: `{digest}`",
            "",
            "## Spectral Library Search Results",
            "",
            f"Requested database: `{escape_inline(database_file)}` — "
            f"{library_info.format} library read from disk "
            f"({n_spectra:,} spectra)",
        ]
    return [
        "> ⚠️  **SYNTHETIC LIBRARY — NOT A COMPOUND IDENTIFICATION.**",
        ">",
        "> The query spectrum is real data, but the spectral library it was "
        "searched against is synthetic: no reader recognises this library path, "
        "so it was not opened and the library was generated in memory.",
        ">",
        "> Treat this as a demonstration of scanning and similarity ranking "
        "applied to a real query.  Do not report these compounds "
        "as findings.",
        "",
        "## Spectral Library Search Results",
        "",
        f"Requested database: `{escape_inline(database_file)}` — not opened "
        f"(unsupported library format; substituted a synthetic library of "
        f"{n_spectra:,} spectra)",
    ]


def _search_provenance(
    request: SearchRequest,
    n_spectra: int,
    n_query_peaks: int,
    library_info: LibraryInfo | None,
    profile: InstrumentProfile,
    *,
    context: QueryContext,
    eligibility_counts: dict[str, int],
    exclusion_reasons: dict[str, int],
    ambiguous_declarations: dict[str, int],
    precursor_gate_applied: bool,
    n_hits: int,
) -> Provenance:
    """Build the provenance record for one search.

    Record the applied scoring window and uncalibrated status. The historical
    FDR threshold and small-library floor remain profile metadata for backwards
    compatibility; neither is applied as a filter or a calibration criterion.
    """
    sources = []
    if request.experimental_file:
        sources.append(
            SourceRef.from_path(
                request.experimental_file,
                format=None,
                backend="msmcp.ingest",
            )
        )
    parameters: dict[str, Any] = {
        "scoring_method": request.scoring_method,
        "chunk_size": request.chunk_size,
        "library_spectra": n_spectra,
        "n_hits": n_hits,
        "query_peaks": n_query_peaks,
        "query_is_real_data": True,
        "instrument_class": profile.instrument_class,
        "ms2_tolerance_da": profile.ms2_tolerance_da,
        "ms2_tolerance_used_da": (
            profile.ms2_tolerance_da
            if request.scoring_method == "classical"
            and eligibility_counts["matched"] + eligibility_counts["unknown"] > 0
            else None
        ),
        "declared_precursor_tolerance": profile.precursor_tolerance.to_dict(),
        "precursor_tolerance_applied": precursor_gate_applied,
        "precursor_tolerance_used": (
            profile.precursor_tolerance.to_dict() if precursor_gate_applied else None
        ),
        "precursor_tolerance_reason": (
            "applied to MS2 query with stated precursor"
            if precursor_gate_applied
            else "not applied: no query/reference precursor comparison"
        ),
        "query_context": context.to_dict(),
        "eligibility_policy": "ms2_precursor_polarity_charge_adduct.v2",
        "eligibility_counts": dict(eligibility_counts),
        "eligibility_exclusion_reasons": dict(exclusion_reasons),
        **(
            {
                "library_ambiguous_declarations": dict(
                    sorted(ambiguous_declarations.items())
                )
            }
            if ambiguous_declarations
            else {}
        ),
        "fdr_threshold": profile.fdr_threshold,
        "small_library_threshold": profile.small_library_threshold,
        "instrument_defaults_provenance": profile.provenance,
        "null_decoy_scores": 0,
        "null_model": "none (uncalibrated; similarity ranking only)",
        "search_result_contract": similarity_contract_for(request.scoring_method),
        "library_validation_mode": request.library_validation_mode,
        "library_validation_status": request.library_validation_status,
        "significance_status": "uncalibrated",
        "significance_threshold": None,
        "multiple_testing_method": None,
        "fdr_control_validated": False,
        "significance_filter_applied": False,
        "candidate_ranking": "descending similarity score",
    }
    if request.query_spectrum_index is not None:
        parameters["query_spectrum_index"] = request.query_spectrum_index
    if context.polarity is not None:
        parameters["query_polarity"] = context.polarity
    if library_info is None:
        parameters["library_synthetic"] = True
        parameters["database_file_not_opened"] = request.database_file
    else:
        parameters["library_synthetic"] = False
        parameters["library_format"] = library_info.format
        parameters["library_digest"] = library_info.digest
        parameters["library_records_without_peaks"] = (
            library_info.n_records_without_peaks
        )
        if library_info.n_repeated_declarations:
            # Only reported when the file repeats a header key, so ordinary
            # libraries keep their provenance unchanged.
            parameters["library_repeated_declarations"] = (
                library_info.n_repeated_declarations
            )
        sources.append(
            SourceRef.from_path(
                library_info.path,
                format=library_info.format,
                backend="msmcp.library",
            )
        )
    return provenance_for(
        "search_library",
        acquisition=context.acquisition,
        parameters=parameters,
        sources=tuple(sources),
        parents=(request.spectrum_reference,) if request.spectrum_reference else (),
        model=_model_info(request.scoring_method),
    )


# ======================================================================
# Execution
# ======================================================================
def _default_executor() -> JobExecutor:
    """Build the process-wide executor selected by the environment.

    The zero-infrastructure in-process executor remains the default.  Setting
    ``MSMCP_JOB_DB`` to a local path opts into the optional SQLite record store
    so settled jobs survive a server restart; interrupted work is reported as
    failed and is never silently resumed.
    """
    db_path = os.environ.get("MSMCP_JOB_DB")
    if db_path:
        from msmcp.execution.sqlite_executor import SqliteJobExecutor

        return SqliteJobExecutor(db_path)
    return LocalAsyncExecutor()


_EXECUTOR: JobExecutor = _default_executor()
"""The process-wide executor that runs library searches.

Only the :class:`~msmcp.execution.executor.JobExecutor` interface is used, so
this can be swapped for a process-based or orchestrated implementation without
touching the tools below.
"""


def get_executor() -> JobExecutor:
    """Return the executor currently configured for library searches."""
    return _EXECUTOR


def set_executor(executor: JobExecutor) -> None:
    """Replace the executor used for library searches (tests/embedding)."""
    if not isinstance(executor, JobExecutor):
        raise TypeError("executor must be a JobExecutor")
    global _EXECUTOR
    _EXECUTOR = executor


_TERMINAL = frozenset({"completed", "failed", "cancelled"})

# ---------------------------------------------------------------------------
# Report delivery — the report is handed out once, then digested
# ---------------------------------------------------------------------------
_DELIVERED_LIMIT: Final[int] = 1024
"""How many delivered job IDs are remembered before the oldest is forgotten."""

_delivered_reports: OrderedDict[str, None] = OrderedDict()


def _claim_report(job_id: str) -> bool:
    """Record that *job_id*'s report is being handed out; True if it is the first.

    Bounded on purpose: the oldest entry is dropped once
    :data:`_DELIVERED_LIMIT` job IDs have been remembered, so a long-lived
    server cannot accumulate one entry per search it ever ran.  Forgetting a
    job ID costs at most one extra delivery of a report that is still inside
    its retention window, which is harmless next to its context cost.
    """
    if job_id in _delivered_reports:
        return False
    _delivered_reports[job_id] = None
    while len(_delivered_reports) > _DELIVERED_LIMIT:
        _delivered_reports.popitem(last=False)
    return True


def _cell_formula(value: Any) -> str:
    """Render a formula cell, using an em dash when the library had none.

    The value came from the library file, so it is escaped as a table cell
    rather than interpolated into the Markdown row verbatim.
    """
    return escape_table_cell(value) if value else "—"


def _cell_precursor(value: Any) -> str:
    """Render a precursor m/z cell, or an em dash when it is unknown."""
    return f"{value:.4f}" if isinstance(value, int | float) else "—"


def _cell_polarity(value: Any, query_polarity: str | None) -> str:
    """Render a hit's stated ion mode, marking a mismatch without filtering."""
    if not value:
        return "—"
    polarity = str(value)
    return (
        f"{polarity} ⚠" if query_polarity and polarity != query_polarity else polarity
    )


def _context_note(context: QueryContext) -> str:
    """One-line description of the query context for a dispatch reply."""
    parts: list[str] = []
    if context.ms_level is not None:
        parts.append(f"MS{context.ms_level}")
    if context.precursor_mz is not None:
        parts.append(f"precursor m/z {context.precursor_mz:.4f}")
    if context.polarity is not None:
        parts.append(f"ion mode {context.polarity}")
    if context.charge is not None:
        parts.append(f"charge {context.charge}")
    if context.isolation_window is not None:
        parts.append(f"isolation window {context.isolation_window:g} m/z")
    if not parts:
        return "unavailable for eligibility (fragment-only exploratory ranking)"
    if not context.usable_for_library_search:
        return ", ".join(parts) + " (precursor gate unavailable)"
    return ", ".join(parts) + " (precursor gate enabled)"


def _cell_context(hit: dict[str, Any]) -> str:
    """Render a hit's context status without overstating a match."""
    status = str(hit.get("context_status") or "unknown")
    if status == "matched":
        return "matched"
    reason = hit.get("context_reason")
    return f"unknown: {reason}" if reason else "unknown"


def _digest_lines(job_id: str, summary: SearchSummary) -> str:
    """Render the short repeat-poll answer for an already-delivered report.

    The point of the digest is context: a client that polls a finished job
    repeatedly should not keep paying for the whole report, so this carries the
    numbers a reader needs to decide whether to ask for the report again - and
    the synthetic-library warning, because a digest that drops the warning
    would be the one place the honesty banner could be missed.
    """
    if summary.top_compound is not None and summary.top_score is not None:
        label = "q" if summary.mode == "FDR" else "p"
        compound = escape_inline(summary.top_compound)
        top = (
            f"`{compound}`, score {summary.top_score:.4f}"
            f" ({label} = {summary.top_significance:.4f})"
            if summary.top_significance is not None
            else f"`{compound}`, score {summary.top_score:.4f}"
        )
    else:
        top = "no library candidates"

    if summary.library_synthetic:
        library_line = (
            f"- Library: {summary.library_size:,} synthetic spectra (not read "
            f"from disk)"
        )
        warning = "> ⚠️  **Synthetic library** — not compound identifications."
    else:
        library_line = (
            f"- Library: {summary.library_size:,} "
            f"{summary.library_format or 'library'} spectra (read from disk)"
        )
        warning = (
            "> ✅  **Real library** — candidate matches, not validated identifications."
        )

    return "\n".join(
        [
            f"✅ **Completed** — search job `{job_id}` finished; its report was "
            f"already returned.",
            "",
            UNTRUSTED_DATA_NOTE,
            "",
            library_line,
            f"- Query: {summary.query_peaks} real peaks from "
            f"`{escape_inline(summary.query_source)}`",
            f"- {summary.mode}: {summary.n_hits} candidate(s)",
            f"- Context: {summary.n_context_matched} matched, "
            f"{summary.n_context_unknown} unknown, "
            f"{summary.n_context_excluded} excluded before ranking",
            "> ⚠️ **SIGNIFICANCE UNCALIBRATED.** No error-rate guarantee.",
            f"- Top hit: {top}",
            "",
            "Poll again with `full_report=True` to fetch the full report; other "
            "polls keep returning this digest.",
            "",
            warning,
        ]
    )


def _status_lines(snapshot: JobStatusSnapshot, job_id: str) -> str:
    """Render a non-terminal or unusual job state as text for the poller."""
    if snapshot.phase == "queued":
        return (
            f"⏳ **Pending** — search job `{job_id}` has been queued and "
            f"will start shortly.  Poll again in a moment."
        )
    if snapshot.phase == "running":
        return (
            f"🔄 **Running** — search job `{job_id}` is scanning the "
            f"spectral library and computing statistics.  Poll again "
            f"shortly."
        )
    return (
        f"⚠️  **Unexpected state** — search job `{job_id}` is in status "
        f"`{snapshot.status}`.  This may indicate an internal error."
    )


def _valid_job_id(job_id: str) -> bool:
    """Whether *job_id* is syntactically a job identifier this server issues."""
    return re.fullmatch(JOB_ID_PATTERN, job_id) is not None


# ======================================================================
# Public registration
# ======================================================================
def register_tools(mcp: Any) -> None:
    """Register the async library-search tools on the MCPServer instance."""

    # ------------------------------------------------------------------
    # Tool 1 — Dispatcher
    # ------------------------------------------------------------------
    @mcp.tool(
        title="Search a spectral library (async)",
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=True,
        ),
    )
    async def search_library(
        database_file: Annotated[
            str,
            Field(
                min_length=1,
                description="Path to the spectral library.  MSP/NIST-style "
                "text (.msp, .msp.gz), MGF (.mgf, .mgf.gz), and SQLite (.sqlite, .db) "
                "are read from disk through the security "
                "boundary; a path in an unsupported format is refused unless "
                "the server runs with MSMCP_LIBRARY_FALLBACK=synthetic, which "
                "substitutes a labelled synthetic demonstration library.",
            ),
        ],
        experimental_file: Annotated[
            str | None,
            Field(
                description="Path to the experimental spectrum file, read for "
                "real through the ingestion layer.  Provide this or "
                "spectrum_reference, not both.",
            ),
        ] = None,
        spectrum_index: Annotated[
            int | None,
            Field(
                ge=0,
                le=ingest.DEFAULT_POLICY.max_spectra - 1,
                description="Zero-based index of the spectrum to search inside "
                "experimental_file (default 0).  A real LC-MS/MS file starts "
                "with an MS1 survey scan, so check which spectrum you want with "
                "load_mzml_summary or load_spectrum first — the reply always "
                "names the spectrum that was used.",
            ),
        ] = None,
        spectrum_reference: Annotated[
            str | None,
            Field(
                pattern=REFERENCE_PATTERN,
                description="A spectrum reference from load_spectrum of the "
                "form 'ptr:<kind>:<id>', used as the query instead of a file "
                "path.  Provide this or experimental_file, not both.",
            ),
        ] = None,
        scoring_method: Annotated[
            ScoringMethod,
            Field(
                description="'classical' is greedy peak matching and never "
                "uses the network; 'dreams' and 'lsm-ms2' are real "
                "foundation-model embeddings that need the optional ML backend "
                "installed or the job fails. The optional model backends may "
                "download weights on first use unless pre-provisioned locally "
                "(MSMCP_DREAMS_CKPT / MSMCP_LSM_MS2_CKPT).",
            ),
        ] = "classical",
        chunk_size: Annotated[
            int,
            Field(
                ge=100,
                le=10000,
                description="Spectra read per database batch.  Affects only "
                "memory and I/O batching, not the result.",
            ),
        ] = 2000,
        instrument_class: Annotated[
            InstrumentClass | None,
            Field(
                description=(
                    "Instrument class whose documented defaults set the "
                    "experimental thresholds this scan applies — the MS2 m/z "
                    f"window (default '{DEFAULT_INSTRUMENT_CLASS}').  The "
                    "class and the values used are recorded in the report and "
                    "its provenance.  One of: "
                    + ", ".join(INSTRUMENT_CLASS_NAMES)
                    + "."
                ),
            ),
        ] = None,
    ) -> str:
        """Start a background spectral-library search and return a job ID.

        The **library** is read for real when `database_file` names a format
        MSMCP can read (MSP/NIST-style text, MGF, and SQLite: `.msp` / `.msp.gz` / `.mgf` / `.mgf.gz` / `.sqlite` / `.db`).  The path is
        resolved through the same security boundary as acquisitions — allowed
        root, size limit, read-only — so a library outside the allowed root, a
        missing file or an unsupported format is refused before a job is
        dispatched.  A path with no reader is refused for the same reason: a
        fabricated library that answers a real search would be a scientific
        hazard.  Setting ``MSMCP_LIBRARY_FALLBACK=synthetic`` opts into the
        deterministic demonstration library instead, and the report then says
        so; never treat a synthetic-library hit as a compound identification.

        The **query** spectrum can be real: pass `spectrum_reference` from
        `load_spectrum` (peaks already server-side), or `experimental_file` with
        `spectrum_index` to read one from disk.  The reply names the spectrum it
        used — index, MS level, retention time, precursor m/z and peak count —
        because the first spectrum of a real LC/MS run is normally an MS1 survey
        scan.  An MS1 (or non-MS2) query is refused: it is not evidence for an
        MS2 library match.  A spectrum with no peaks is refused rather than
        dispatched.  The chunked scan and similarity ranking use the selected
        library in every case.

        When the query is MS2 and states a usable precursor m/z (a finite value
        greater than zero), the declared instrument-class precursor tolerance is
        applied before ranking; candidates whose stated polarity, charge or
        adduct conflicts with the query are also excluded.  A query that states
        no precursor - or a non-physical one (0, negative, NaN or infinite) -
        is reported with the gate not applied, as fragment-only exploratory
        ranking, because such a value cannot be compared with a library
        precursor.  Candidates that omit a field remain ranked but are labelled
        *unknown*, and a direct peak-list query (no acquisition context) is
        reported as fragment-only exploratory.  The report and provenance
        record the eligibility counts, exclusion reasons and only the tolerances
        actually applied.  Significance is uncalibrated; no statistical
        error-rate claim is made.

        The MS2 m/z matching window comes from the named `instrument_class`
        (default 'generic'). The class and matching window are stated in the
        report and recorded in provenance. No significance threshold is applied,
        and ranked scores are not identification probabilities or error rates.
        Classical similarity scores remain finite in `[0, 1]`; embedding
        methods (`dreams`, `lsm-ms2`) report the raw signed cosine in `[-1, 1]`
        under their own versioned contract, where a negative score means
        anti-correlation/divergence and is not a mismatch identifier verdict.
        Scoring requires finite positive m/z coordinates and finite
        non-negative intensities; non-positive coordinates and signed
        baseline-corrected peaks are rejected, not clipped or scored as cosine
        similarity.

        Classical scoring is fully offline. The optional `dreams` and `lsm-ms2`
        embedding backends may access the network on first use to download
        model weights; set MSMCP_DREAMS_CKPT / MSMCP_LSM_MS2_CKPT to local
        checkpoints for offline inference, otherwise the job fails with an
        actionable error.

        Returns immediately with a job ID, because the scan takes far longer
        than a request timeout.  Poll `check_search_status` with that ID to
        collect the report.  This tool does not return results directly.
        """
        validated = SearchInput(
            experimental_file=experimental_file,
            spectrum_reference=spectrum_reference,
            database_file=database_file,
            scoring_method=scoring_method,
            chunk_size=chunk_size,
            instrument_class=instrument_class,
            spectrum_index=spectrum_index,
        )

        # An unreadable library is refused before a job is dispatched, and the
        # reason is raised as a *deliberate* tool error rather than a crash: the
        # SDK replaces a crashing exception's text with a generic message, and
        # "set MSMCP_LIBRARY_FALLBACK=synthetic to run the demo library" is the
        # one thing the caller needs to read.
        if not library.is_supported_library_path(validated.database_file):
            try:
                _refuse_unsupported_library(validated.database_file)
            except UnsupportedFormatError as exc:
                configured = os.environ.get(ENV_LIBRARY_FALLBACK, "")
                opt_in_hint = (
                    f" {ENV_LIBRARY_FALLBACK} is set, but not to that exact value."
                    if configured not in ("", LIBRARY_FALLBACK_REFUSE)
                    else ""
                )
                raise ProtocolError(
                    ErrorCode.UNSUPPORTED_FORMAT,
                    "The input is not a spectral library MSMCP can read, "
                    "so the search was not run. "
                    "Use MSP (.msp, .msp.gz), MGF (.mgf, .mgf.gz), or SQLite "
                    "(.sqlite, .db). For the labelled demonstration library, set "
                    f"{ENV_LIBRARY_FALLBACK}={LIBRARY_FALLBACK_SYNTHETIC}."
                    f"{opt_in_hint}",
                    recovery=(
                        "Provide a supported library file, or set "
                        f"{ENV_LIBRARY_FALLBACK}={LIBRARY_FALLBACK_SYNTHETIC} "
                        "to use the labelled synthetic demonstration library."
                    ),
                    category="unsupported_operation",
                    field_paths=("database_file",),
                ) from exc

        # Resolve real query data *before* dispatch, so a bad reference or an
        # unreadable file fails here and now rather than inside a job.
        exp_peaks: tuple[tuple[float, float], ...] = ()
        query_label = ""
        query_spectrum_index: int | None = None
        query_context = QueryContext(source="unknown")
        if validated.spectrum_reference is not None:
            exp_peaks = tuple(_peaks_from_reference(validated.spectrum_reference))
            query_context = _reference_context(validated.spectrum_reference)
            query_label = (
                f"`{escape_inline(validated.spectrum_reference)}` "
                f"({len(exp_peaks)} real peaks, "
                f"read from the server-side store)"
            )
        elif validated.experimental_file is not None:
            # Resolve the default here rather than at the call site, so the
            # *effective* index is what travels into the request and the
            # provenance.  A file search that falls back to spectrum 0 is still
            # searching a spectrum, and the record has to say which one — the
            # silent default is the very bug this parameter exists to expose.
            query_spectrum_index = (
                0 if validated.spectrum_index is None else validated.spectrum_index
            )
            placed_peaks, description, query_context = _peaks_from_file(
                validated.experimental_file, query_spectrum_index
            )
            exp_peaks = tuple(placed_peaks)
            query_label = (
                f"`{escape_inline(validated.experimental_file)}` {description}"
            )

        if query_context.ms_level == 1:
            raise UnsupportedSearchMSLevelError(
                f"{query_label} is an MS1 survey scan. Library search compares "
                "MS2 fragment spectra, so an MS1 spectrum is not evidence for an "
                "MS2 library match. Choose an MS2 spectrum with `list_spectra` "
                "or `load_mzml_summary` and pass its index."
            )
        if query_context.ms_level not in (None, 2):
            raise UnsupportedSearchMSLevelError(
                f"{query_label} is MS{query_context.ms_level}. Library search "
                "compares MS2 fragment spectra; choose an MS2 spectrum."
            )

        # Cosine scoring requires finite m/z/intensities and non-negative
        # intensities. Refuse an invalid real query before scheduling a job.
        try:
            _validate_score_peak_list(exp_peaks, "query")
        except ValueError as exc:
            raise ProtocolError(
                ErrorCode.INVALID_PEAK,
                "The query spectrum contains peak coordinates outside the "
                "scoring domain.",
                recovery=(
                    "Use a query spectrum with finite positive m/z values and "
                    "finite non-negative intensities, or check the source file."
                ),
                field_paths=(
                    (
                        "spectrum_reference"
                        if validated.spectrum_reference is not None
                        else "experimental_file"
                    ),
                ),
            ) from exc

        # Validate the library before dispatch — not just its path.  Resolving
        # it (allowed root, size, readability) makes an out-of-root or missing
        # library an immediate tool error; the bounded parse probe does the same
        # for a file that is not the format its suffix claims, matching the
        # query path, which also reads its first spectrum here rather than
        # inside the job.  A path with no reader returns None; it was refused
        # above unless the synthetic demonstration library was opted into.
        library_provider = _library_provider_for(validated.database_file)
        (
            validation_mode,
            library_validation_status,
            validation_receipt,
        ) = await asyncio.to_thread(
            _validate_library_for_dispatch,
            validated.database_file,
            library_provider,
        )

        request = SearchRequest(
            database_file=validated.database_file,
            experimental_peaks=exp_peaks,
            scoring_method=validated.scoring_method,
            chunk_size=validated.chunk_size,
            experimental_file=validated.experimental_file,
            spectrum_reference=validated.spectrum_reference,
            instrument_class=validated.instrument_class,
            query_spectrum_index=query_spectrum_index,
            query_polarity=query_context.polarity,
            query_context=query_context,
            library_validation_mode=validation_mode,
            library_validation_status=library_validation_status,
            library_validation_receipt=validation_receipt,
        )

        handle = _EXECUTOR.submit(
            "search_library",
            lambda: _run_scan(request),
            parameters={
                "database_file": validated.database_file,
                "scoring_method": validated.scoring_method,
                "chunk_size": validated.chunk_size,
                "spectrum_reference": validated.spectrum_reference,
                "experimental_file": validated.experimental_file,
                "instrument_class": validated.instrument_class,
                "spectrum_index": validated.spectrum_index,
            },
        )

        logger.info(
            "Dispatched search job %s (db=%r, method=%s, query_peaks=%d)",
            handle.job_id,
            validated.database_file,
            validated.scoring_method,
            len(exp_peaks),
        )

        database_label = escape_inline(validated.database_file)
        if library_provider is not None:
            validation_note = {
                "full_preflight": (
                    "Full pre-dispatch validation completed; a content-bound "
                    "receipt is stored when the cache is writable."
                ),
                "cached_receipt": (
                    "A content-bound validation receipt matched the current "
                    "library bytes and parser version."
                ),
                "first_record_probe": (
                    "Only the first-record probe ran before dispatch (not a "
                    "whole-library validation); set "
                    f"{library_validation.ENV_LIBRARY_VALIDATION_MODE}=strict "
                    "for full pre-dispatch validation."
                ),
            }[library_validation_status]
            library_note = (
                f"✅ Library `{database_label}` will be read from disk "
                f"({library_provider.format}) through the security boundary and "
                f"searched for real. Validation: {validation_note}"
            )
        else:
            library_note = (
                f"⚠️  `{database_label}` is not a supported library "
                f"format, so nothing is opened: a **synthetic** library is "
                f"substituted.  The final report repeats this warning — do not "
                f"treat its hits as compound identifications."
            )

        context_note = _context_note(query_context)
        return (
            f"## Search Dispatched\n\n"
            f"{UNTRUSTED_DATA_NOTE}\n\n"
            f"**Job ID:** `{handle.job_id}`\n\n"
            f"**Query:** {query_label}\n\n"
            f"**Query context:** {context_note}\n\n"
            f"{library_note}\n\n"
            f"Poll for the report with:\n\n"
            f'    check_search_status(job_id="{handle.job_id}")\n'
            f'    cancel_search(job_id="{handle.job_id}")\n'
        )

    # ------------------------------------------------------------------
    # Tool 2 — Poller
    # ------------------------------------------------------------------
    @mcp.tool(
        title="Check search status",
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=False,
        ),
    )
    async def check_search_status(
        job_id: Annotated[
            str,
            Field(
                min_length=1,
                pattern=JOB_ID_PATTERN,
                description="The 32-character lowercase hexadecimal job ID "
                "returned by search_library.",
            ),
        ],
        full_report: Annotated[
            bool,
            Field(
                description="Request the whole report again after it has "
                "already been returned once.  Leave it false to keep repeat "
                "polls small.",
            ),
        ] = False,
    ) -> str:
        """Fetch the current state, or the report, of a background search.

        Pass the job ID returned by `search_library`.  While the job is queued
        or scanning this returns a short status line, so poll again after a
        pause.

        The finished report is delivered **once**: the first poll after the job
        completes returns the full Markdown report, and any later poll returns
        a short digest of it (library size, hit count, top hit) so that a client
        which keeps polling does not pull the whole report into its context
        again.  Pass `full_report=True` to get the report itself back when it is
        no longer in context.  A failed or cancelled job is reported as such on
        every poll.

        A job the server no longer knows about (for example after a restart)
        is reported as failed rather than as pending, so it is always safe to
        keep polling.
        """
        _ = PollInput(job_id=job_id, full_report=full_report)

        if not _valid_job_id(job_id):
            raise ProtocolError(
                ErrorCode.INVALID_ARGUMENT,
                "The supplied job_id is not a valid job identifier.",
                recovery=(
                    "Use the 32-character lowercase hexadecimal job ID returned "
                    "by search_library."
                ),
                field_paths=("job_id",),
            )

        try:
            snapshot = _EXECUTOR.status(job_id)
        except UnknownJobError:
            if getattr(_EXECUTOR, "durable", False):
                return (
                    f"❌ **Failed (not found)** — no search job `{job_id}` exists "
                    f"in the durable job store.\n\n"
                    f"It may never have been submitted, may have been forgotten, "
                    f"or its retention period expired.  A job interrupted by a "
                    f"server restart is reported as `failed` with an explicit "
                    f"not-resumed message; if this ID is absent, re-dispatch it "
                    f"with `search_library`."
                )
            return (
                f"❌ **Failed (not found)** — no search job `{job_id}` exists "
                f"in this server process.\n\n"
                f"Job state is held in memory and does **not** survive a server "
                f"restart.  If the server restarted after this job ID was "
                f"returned, the job has been lost and must be treated as "
                f"failed — re-dispatch it with `search_library`."
            )

        if snapshot.status not in _TERMINAL:
            return _status_lines(snapshot, job_id)

        outcome = _EXECUTOR.result(job_id)

        if outcome.status == "completed":
            payload = outcome.value
            if payload is None or payload.report is None:
                raise ProtocolError(
                    ErrorCode.EXECUTION_FAILED,
                    "The search job completed without returning a report.",
                    recovery=(
                        "Retry the search with search_library; check the server "
                        "log if the failure persists."
                    ),
                    category="execution_failure",
                )
            first_delivery = _claim_report(job_id)
            if full_report or first_delivery:
                logger.info(
                    "check_search_status(%s): returning the full report (%s)",
                    job_id,
                    "re-requested" if full_report else "first delivery",
                )
                return payload.report
            logger.info(
                "check_search_status(%s): report already delivered; digest",
                job_id,
            )
            return _digest_lines(job_id, payload.summary)

        if outcome.status == "failed":
            logger.info("check_search_status(%s): reporting failure", job_id)
            # The traceback is kept for the server's stderr log only: it
            # contains absolute paths, interpreter details and internal source
            # lines that a client does not need (see the security review).
            detail = snapshot.status_message or "Check the server log."
            return (
                f"❌ **Failed** — search job `{job_id}` failed:\n\n"
                f"{detail}\n\n"
                f"The full diagnostic, including the traceback, was written to "
                f"the server's log."
            )

        logger.info("check_search_status(%s): reporting cancellation", job_id)
        return (
            f"🚫 **Cancelled** — search job `{job_id}` was cancelled by the "
            f"client.\n\n"
            f"Any partial work was discarded; dispatch a new search if "
            f"needed."
        )

    # ------------------------------------------------------------------
    # Tool 3 — Cancellation
    # ------------------------------------------------------------------
    @mcp.tool(
        title="Cancel a search",
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=True,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    async def cancel_search(
        job_id: Annotated[
            str,
            Field(
                min_length=1,
                pattern=JOB_ID_PATTERN,
                description="The 32-character lowercase hexadecimal job ID "
                "returned by search_library.",
            ),
        ],
    ) -> str:
        """Abort a queued or running background search.

        Pass the job ID returned by `search_library`.  A job that has already
        finished is reported as such rather than cancelled.  A scan that has
        already started may not stop instantly, but its partial work is
        discarded instead of being returned.

        Poll `check_search_status` afterwards to confirm the job reached the
        cancelled state.
        """
        _ = StatusInput(job_id=job_id)

        if not _valid_job_id(job_id):
            raise ProtocolError(
                ErrorCode.INVALID_ARGUMENT,
                "The supplied job_id is not a valid job identifier.",
                recovery=(
                    "Use the 32-character lowercase hexadecimal job ID returned "
                    "by search_library."
                ),
                field_paths=("job_id",),
            )

        try:
            before = _EXECUTOR.status(job_id)
        except UnknownJobError:
            return (
                f"❓ **Unknown Job** — no search job found with ID `{job_id}`.  "
                f"Double-check the job ID or dispatch a new search."
            )

        if before.is_terminal:
            return (
                f"⚠️ **Not Cancelled** — search job `{job_id}` is already "
                f"`{before.status}` and cannot be cancelled."
            )

        _EXECUTOR.cancel(job_id)
        logger.info("Cancellation requested for search job %s", job_id)
        return (
            f"## Search Cancelled\n\n"
            f"**Job ID:** `{job_id}`\n\n"
            f"Cancellation requested.  Poll `check_search_status` to confirm "
            f"the job reaches the `cancelled` state."
        )
