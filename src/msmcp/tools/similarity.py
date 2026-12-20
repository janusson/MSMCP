"""Similarity & validation tools: mass-error checks and spectral matching.

Scoring backends
----------------
* ``classical`` - greedy one-to-one peak matching within a Da tolerance,
  scored with cosine similarity on the matched intensities.
* ``dreams`` / ``lsm-ms2`` - whole-spectrum embeddings produced by the real
  foundation-model adapters in :mod:`msmcp.models.backends`.  These require
  real inference; when a backend is unavailable in production mode, the tool
  raises
  :class:`~msmcp.models.backends.EmbeddingBackendUnavailable` instead of
  returning a result that looks learned.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Sequence
from typing import Annotated, Any, Literal

import numpy as np
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field, model_validator

from msmcp.errors import MsmcpError
from msmcp.instruments import (
    DEFAULT_INSTRUMENT_CLASS,
    INSTRUMENT_CLASS_NAMES,
    InstrumentClass,
    get_profile,
)
from msmcp.models import EmbeddingBackendUnavailable, get_embedder
from msmcp.models.scoring import validate_similarity_score
from msmcp.protocol import ErrorCode, ProtocolError, recovery_for_field
from msmcp.reporting import UNTRUSTED_DATA_NOTE, escape_inline
from msmcp.state import store as reference_store

logger = logging.getLogger("msmcp.tools.similarity")

MAX_PEAKS = 100_000
"""Upper bound on inline peaks per side of compute_cosine."""

PeakTuple = tuple[
    Annotated[
        float,
        Field(
            gt=0.0,
            allow_inf_nan=False,
            description="Finite positive m/z in Da.",
        ),
    ],
    Annotated[
        float,
        Field(
            ge=0.0,
            allow_inf_nan=False,
            description="Finite non-negative intensity.",
        ),
    ],
]
"""Wire-level peak tuple: exactly [m/z, intensity] with physical bounds."""


# ======================================================================
# Pydantic schemas
# ======================================================================
class ValidatePrecursorInput(BaseModel):
    """Input for the validate_precursor tool."""

    theoretical_mass: float = Field(..., gt=0.0, allow_inf_nan=False)
    experimental_mass: float = Field(..., gt=0.0, allow_inf_nan=False)
    instrument_class: InstrumentClass | None = None


class ComputeCosineInput(BaseModel):
    """Input for the compute_cosine tool.

    Each side of the comparison comes from exactly one source: an inline
    ``*_peaks`` array, or a ``*_reference`` naming a spectrum or peak list that
    is already registered in the server-side store.  The mutual exclusion is
    enforced here rather than documented, so a caller that supplies both (or
    neither) is told which one to drop instead of being silently ignored.
    """

    query_peaks: list[PeakTuple] | None = Field(
        default=None, min_length=1, max_length=MAX_PEAKS
    )
    query_reference: str | None = None
    reference_peaks: list[PeakTuple] | None = Field(
        default=None, min_length=1, max_length=MAX_PEAKS
    )
    reference_reference: str | None = None
    ms2_tolerance: float | None = Field(default=None, gt=0.0, le=1.0)
    scoring_method: Literal["classical", "dreams", "lsm-ms2"] = "classical"
    instrument_class: InstrumentClass | None = None

    @model_validator(mode="after")
    def _exactly_one_source_per_side(self) -> ComputeCosineInput:
        """Require exactly one peak source per side, mirroring ``SearchInput``."""
        for side, peaks, reference in (
            ("query", self.query_peaks, self.query_reference),
            ("reference", self.reference_peaks, self.reference_reference),
        ):
            sources = {f"{side}_peaks": peaks, f"{side}_reference": reference}
            supplied = {
                name: value for name, value in sources.items() if value is not None
            }
            empty = sorted(
                name
                for name, value in supplied.items()
                if isinstance(value, str) and not value.strip()
            )
            if empty:
                raise ValueError(f"{', '.join(empty)} must not be empty")
            if len(supplied) != 1:
                raise ValueError(
                    f"provide exactly one of {side}_peaks (inline [m/z, intensity] "
                    f"pairs) or {side}_reference (a spectrum or peak-list reference "
                    f"already registered server-side); got "
                    f"{sorted(supplied) or 'neither'}"
                )
        return self


# ======================================================================
# Helpers
# ======================================================================
def _validate_peak_list(
    peaks: Sequence[Sequence[float]],
    label: str,
    field_path: str,
) -> np.ndarray:
    """Convert a raw peak list into float64, raising a sanitized tool error.

    The message names the peak index and the rule violated but never echoes the
    caller's coordinate values.
    """
    if not peaks:
        raise ProtocolError(
            ErrorCode.INVALID_PEAK,
            f"{label} peak list must contain at least one peak.",
            recovery=recovery_for_field(field_path),
            field_paths=(field_path,),
        )
    for index, peak in enumerate(peaks):
        peak_path = f"{field_path}[{index}]"
        if len(peak) != 2:
            raise ProtocolError(
                ErrorCode.INVALID_PEAK,
                f"{label} peak at index {index} must contain exactly an m/z and "
                "an intensity value.",
                recovery=recovery_for_field(field_path),
                field_paths=(peak_path,),
            )
        try:
            mz, intensity = float(peak[0]), float(peak[1])
        except (TypeError, ValueError):
            raise ProtocolError(
                ErrorCode.INVALID_PEAK,
                f"{label} peak at index {index} contains a non-numeric coordinate.",
                recovery=recovery_for_field(field_path),
                field_paths=(peak_path,),
            ) from None
        if not math.isfinite(mz):
            raise ProtocolError(
                ErrorCode.INVALID_PEAK,
                f"{label} peak at index {index} has a non-finite m/z.",
                recovery=recovery_for_field(field_path),
                field_paths=(peak_path,),
            )
        if mz <= 0.0:
            raise ProtocolError(
                ErrorCode.INVALID_PEAK,
                f"{label} peak at index {index} has a non-positive m/z.",
                recovery=recovery_for_field(field_path),
                field_paths=(peak_path,),
            )
        if not math.isfinite(intensity):
            raise ProtocolError(
                ErrorCode.INVALID_PEAK,
                f"{label} peak at index {index} has a non-finite intensity.",
                recovery=recovery_for_field(field_path),
                field_paths=(peak_path,),
            )
        if intensity < 0.0:
            raise ProtocolError(
                ErrorCode.INVALID_PEAK,
                f"{label} peak at index {index} has a negative intensity.",
                recovery=recovery_for_field(field_path),
                field_paths=(peak_path,),
            )
    return np.asarray(peaks, dtype=np.float64)


def _peaks_from_reference(reference: str) -> list[list[float]]:
    """Dereference a registered spectrum or peak list into ``[m/z, intensity]`` pairs.

    Mirrors ``search_library``'s query resolution: a malformed, stale, expired
    or never-registered reference raises out of the store rather than being
    scored as an empty spectrum, so a bad handle can never look like a result.
    """
    peaks = np.asarray(reference_store.peak_list_of(reference), dtype=np.float64)
    if peaks.ndim != 2 or peaks.shape[1] != 2 or peaks.shape[0] == 0:
        raise MsmcpError(
            f"Reference {reference!r} does not hold a usable peak list; got "
            f"shape {peaks.shape}."
        )
    return [[float(mz), float(intensity)] for mz, intensity in peaks]


def _source_label(
    inline: Sequence[Sequence[float]] | None, reference: str | None
) -> str:
    """Name where one side's peaks came from, for the response body."""
    if reference is not None:
        return f"reference `{escape_inline(reference)}` (peaks held server-side)"
    count = len(inline) if inline else 0
    return f"inline peak list ({count} {'peak' if count == 1 else 'peaks'})"


def _fmt_mz(val: float) -> str:
    return f"{val:.4f}"


def _fmt_intensity(val: float) -> str:
    return f"{val:.2e}" if abs(val) >= 1e6 else f"{val:.2f}"


# ======================================================================
# Core: cosine similarity (classical / analytical implementation)
# ======================================================================
def _match_peaks(
    query: np.ndarray,  # (N, 2)  [mz, intensity]
    reference: np.ndarray,  # (M, 2)
    tolerance: float,
) -> tuple[np.ndarray, np.ndarray, list[int]]:
    """Greedy peak matching within *tolerance* Da.

    Returns
    -------
    q_intensities : (K,) float64  - intensity vector for matched query peaks
    r_intensities : (K,) float64  - intensity vector for matched ref peaks
    unmatched_q   : list[int]     - indices of query peaks with no match
    """
    # Match the scorer's deterministic (m/z, intensity) tie-break.
    ref_order = np.lexsort((reference[:, 1], reference[:, 0]))
    ref_sorted = reference[ref_order]

    matched_q_int: list[float] = []
    matched_r_int: list[float] = []
    unmatched_q: list[int] = []

    # Track which reference peaks have been consumed (greedy, one-to-one)
    ref_used = np.zeros(len(reference), dtype=bool)

    for qi, (qmz, qint) in enumerate(query):
        # Find reference peaks within tolerance
        lo = np.searchsorted(ref_sorted[:, 0], qmz - tolerance, side="left")
        hi = np.searchsorted(ref_sorted[:, 0], qmz + tolerance, side="right")

        if lo >= hi:
            unmatched_q.append(qi)
            continue

        # Choose the closest m/z among candidates not yet used
        candidates = ref_sorted[lo:hi]
        candidate_indices = ref_order[lo:hi]

        best_offset = float("inf")
        best_idx = -1
        best_rint = 0.0

        for j in range(len(candidates)):
            global_idx = candidate_indices[j]
            if ref_used[global_idx]:
                continue
            offset = abs(candidates[j, 0] - qmz)
            if offset < best_offset:
                best_offset = offset
                best_idx = global_idx
                best_rint = candidates[j, 1]

        if best_idx < 0:
            unmatched_q.append(qi)
        else:
            ref_used[best_idx] = True
            matched_q_int.append(qint)
            matched_r_int.append(best_rint)

    q_vec = np.array(matched_q_int, dtype=np.float64)
    r_vec = np.array(matched_r_int, dtype=np.float64)
    return q_vec, r_vec, unmatched_q


def _cosine(a: np.ndarray, b: np.ndarray) -> float:
    """Cosine similarity between two non-negative vectors."""
    if len(a) == 0:
        return 0.0
    dot = np.dot(a, b)
    norm_a = np.linalg.norm(a)
    norm_b = np.linalg.norm(b)
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return float(dot / (norm_a * norm_b))


def _cosine_over_all_peaks(
    matched_q: np.ndarray,
    matched_r: np.ndarray,
    full_q: np.ndarray,
    full_r: np.ndarray,
) -> float:
    """Cosine of the matched pairs, normalised over *all* peaks in both spectra.

    Greedy one-to-one matching decides which peaks correspond, so the numerator
    stays the dot product of the matched intensities.  The denominator, however,
    is built from the full intensity vector of each spectrum.

    Normalising over the matched peaks alone (the previous behaviour) makes the
    score scale-free in the wrong way: a spectrum whose single peak happens to
    land within the m/z tolerance returns exactly 1.0 and is indistinguishable
    from an identical spectrum.  Unmatched intensity is information — it is the
    part of the spectrum the match failed to explain — and it has to lower the
    score.

    Consequence for interpretation: **1.0 means the matched peaks carry all of
    the intensity in both spectra**, not that the two spectra are identical.
    """
    if matched_q.size == 0 or full_q.size == 0 or full_r.size == 0:
        return 0.0
    scale_q = float(np.max(full_q[:, 1]))
    scale_r = float(np.max(full_r[:, 1]))
    if scale_q == 0.0 or scale_r == 0.0:
        return 0.0
    norm_q = float(np.linalg.norm(full_q[:, 1] / scale_q))
    norm_r = float(np.linalg.norm(full_r[:, 1] / scale_r))
    normalised_q = (matched_q / scale_q) / norm_q
    normalised_r = (matched_r / scale_r) / norm_r
    return min(1.0, float(np.dot(normalised_q, normalised_r)))


# ======================================================================
# Core: deep-embedding scoring (foundation-model adapters)
# ======================================================================
def _embedding_score(
    query: np.ndarray,
    reference: np.ndarray,
    n_query: int,
    n_ref: int,
    method: str,
    source_lines: list[str],
) -> str:
    """Score two peak lists in deep-embedding space and render the report.

    *source_lines* records where each side's peaks came from, so an
    embedding-space score is as traceable as a classical one.
    """
    embedder = get_embedder(method)
    try:
        q_emb = embedder.embed_spectrum(query)
        r_emb = embedder.embed_spectrum(reference)
    except EmbeddingBackendUnavailable:
        raise  # availability failures keep their dedicated public error code
    except Exception as exc:  # adapters must never crash the tool
        logger.warning("%s embedding failed: %s", embedder.name, exc)
        raise ProtocolError(
            ErrorCode.EMBEDDING_FAILED,
            f"{embedder.name} embedding inference failed.",
            recovery=(
                "Check the local model checkpoint and server log, or use "
                "scoring_method='classical'."
            ),
            category="execution_failure",
        ) from None

    # Unit-normalise both embeddings and score with the dot product u·v.
    # The adapters already return L2-normalised vectors, but normalising
    # again keeps the dot product well-defined for any embedder.
    u = q_emb.astype(np.float64)
    v = r_emb.astype(np.float64)
    u_norm = np.linalg.norm(u)
    v_norm = np.linalg.norm(v)
    if not (math.isfinite(float(u_norm)) and math.isfinite(float(v_norm))):
        score = math.nan
    elif u_norm == 0.0 or v_norm == 0.0:
        score = 0.0
    else:
        score = float(np.dot(u / u_norm, v / v_norm))
    validate_similarity_score(score, method)

    backend_label = embedder.backend_label
    source_block = "".join(f"{line}\n" for line in source_lines)

    logger.info(
        "compute_cosine(method=%s, query=%d, ref=%d) → %.4f",
        method,
        n_query,
        n_ref,
        score,
    )

    return (
        f"Cosine Similarity ({embedder.name}): **{score:.4f}**\n"
        "\n"
        f"Scoring method: {embedder.name} deep embedding "
        f"({embedder.embedding_dim}-d, L2-normalised, {backend_label})\n"
        f"Query peaks: {n_query} | Reference peaks: {n_ref}\n"
        f"{source_block}"
        f"{UNTRUSTED_DATA_NOTE}\n"
        "\n"
        "Similarity contract: raw signed cosine in [-1, 1] "
        "(negative means anti-correlation/divergence, not a mismatch "
        "verdict; not a probability, confidence or calibrated FDR).\n"
        "\n"
        "Similarity is computed in embedding space: whole-spectrum\n"
        "fragmentation patterns are compared rather than individual\n"
        "peak matches, so no matched-peak counts are reported."
    )


# ======================================================================
# Public registration
# ======================================================================
def register_tools(mcp: Any) -> None:
    """Register similarity & validation tools on the MCPServer *mcp* instance."""

    # ------------------------------------------------------------------
    # Tool: validate_precursor
    # ------------------------------------------------------------------
    @mcp.tool(
        title="Validate Precursor Mass",
        annotations=ToolAnnotations(
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    def validate_precursor(
        theoretical_mass: Annotated[
            float,
            Field(
                gt=0.0,
                allow_inf_nan=False,
                description="Finite, positive exact monoisotopic mass of the hypothesised compound (Da).",
            ),
        ],
        experimental_mass: Annotated[
            float,
            Field(
                gt=0.0,
                allow_inf_nan=False,
                description="Finite, positive experimentally observed precursor m/z (Da).",
            ),
        ],
        instrument_class: Annotated[
            InstrumentClass | None,
            Field(
                description=(
                    "Instrument class whose documented default precursor "
                    f"tolerance is applied (default '{DEFAULT_INSTRUMENT_CLASS}' "
                    "— MSMCP's v1.0 5.0 ppm gate).  Accurate-mass classes "
                    "tolerate ppm; unit-resolution classes (ion_trap, "
                    "triple_quad) use a Da window.  One of: "
                    + ", ".join(INSTRUMENT_CLASS_NAMES)
                    + "."
                ),
            ),
        ] = None,
    ) -> str:
        """Check whether an observed precursor mass matches a theoretical mass.

        Use this before interpreting an MS/MS spectrum to confirm that the
        precursor ion is physically consistent with the hypothesised compound,
        or to discriminate between candidate molecular formulas, adducts or
        charge states.

        Both masses must be given in daltons (Da) and must be greater than 0;
        the theoretical mass is the exact monoisotopic mass of the neutral (or
        already ionised) species being compared, and the experimental mass is
        the observed precursor m/z.

        Returns the mass error together with a PASSED or REJECTED verdict.  The
        acceptance window is not a fixed number: it comes from the instrument
        class named by `instrument_class` (default 'generic', the 5.0 ppm gate
        MSMCP has used since v1.0).  Accurate-mass classes express the window in
        ppm; unit-resolution classes (ion_trap, triple_quad) use a dalton
        window, because a ppm gate is meaningless on an instrument that cannot
        resolve fractions of a nominal mass.  The class and the window actually
        applied are stated in the result, so a verdict is never separated from
        the assumption behind it.  A rejection means the observation is
        inconsistent with the hypothesis under that assumption, and the formula,
        adduct assignment or instrument calibration should be reconsidered.
        """
        _ = ValidatePrecursorInput(
            theoretical_mass=theoretical_mass,
            experimental_mass=experimental_mass,
            instrument_class=instrument_class,
        )
        profile = get_profile(instrument_class)
        tolerance = profile.precursor_tolerance

        if tolerance.unit == "ppm":
            error = abs(theoretical_mass - experimental_mass) / theoretical_mass * 1e6
        else:
            error = abs(theoretical_mass - experimental_mass)
        passed = error <= tolerance.value

        logger.info(
            "validate_precursor(theo=%.4f, exp=%.4f, class=%s) → %.2f %s (%s)",
            theoretical_mass,
            experimental_mass,
            profile.instrument_class,
            error,
            tolerance.unit,
            "PASS" if passed else "REJECT",
        )

        class_line = (
            f"Instrument class:  {profile.instrument_class} "
            f"(precursor tolerance {tolerance.describe()})"
        )
        if passed:
            return (
                f"VALIDATION PASSED\n"
                f"Theoretical mass:  {theoretical_mass:.6f} Da\n"
                f"Experimental mass:  {experimental_mass:.6f} Da\n"
                f"Mass error:         {error:.2f} {tolerance.unit}\n"
                f"{class_line}\n\n"
                f"The observed precursor is consistent with the hypothesised "
                f"compound (≤ {tolerance.describe()} threshold)."
            )
        else:
            return (
                f"VALIDATION REJECTED\n"
                f"Theoretical mass:  {theoretical_mass:.6f} Da\n"
                f"Experimental mass:  {experimental_mass:.6f} Da\n"
                f"Mass error:         {error:.2f} {tolerance.unit}\n"
                f"{class_line}\n\n"
                f"The mass error exceeds the {tolerance.describe()} "
                f"acceptance threshold. "
                f"The observed spectrum is **physically invalid** for the "
                f"hypothesised compound under the {profile.instrument_class} "
                f"class assumption.  Reconsider the molecular formula, "
                f"adduct assignment, or instrument calibration."
            )

    # ------------------------------------------------------------------
    # Tool: compute_cosine
    # ------------------------------------------------------------------
    @mcp.tool(
        title="Compute MS/MS Cosine Similarity",
        annotations=ToolAnnotations(
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=True,
        ),
    )
    def compute_cosine(
        query_peaks: Annotated[
            list[PeakTuple] | None,
            Field(
                min_length=1,
                max_length=MAX_PEAKS,
                description=(
                    "Query spectrum peaks as [[m/z, intensity], ...]; each peak "
                    "must be a two-element list with finite positive m/z and "
                    "finite non-negative intensity. Provide this or "
                    "query_reference, not both."
                ),
            ),
        ] = None,
        query_reference: Annotated[
            str | None,
            Field(
                description=(
                    "A reference from load_spectrum (or a stored peak list), "
                    "used as the query instead of inline peaks.  Provide this "
                    "or query_peaks, not both."
                ),
            ),
        ] = None,
        reference_peaks: Annotated[
            list[PeakTuple] | None,
            Field(
                min_length=1,
                max_length=MAX_PEAKS,
                description=(
                    "Reference spectrum peaks as [[m/z, intensity], ...]; each "
                    "peak must be a two-element list with finite positive m/z "
                    "and finite non-negative intensity. Provide this or "
                    "reference_reference, not both."
                ),
            ),
        ] = None,
        reference_reference: Annotated[
            str | None,
            Field(
                description=(
                    "A reference from load_spectrum (or a stored peak list), "
                    "used as the reference spectrum instead of inline peaks.  "
                    "Provide this or reference_peaks, not both."
                ),
            ),
        ] = None,
        ms2_tolerance: Annotated[
            float | None,
            Field(
                gt=0.0,
                le=1.0,
                description=(
                    "m/z matching tolerance in Da; must be greater than 0 and "
                    "at most 1.0.  Leave unset to use the default for the "
                    "instrument class (0.02 Da for 'generic')."
                ),
            ),
        ] = None,
        instrument_class: Annotated[
            InstrumentClass | None,
            Field(
                description=(
                    "Instrument class whose documented default m/z window is "
                    "used when ms2_tolerance is not given (default "
                    f"'{DEFAULT_INSTRUMENT_CLASS}').  One of: "
                    + ", ".join(INSTRUMENT_CLASS_NAMES)
                    + "."
                ),
            ),
        ] = None,
        scoring_method: Annotated[
            Literal["classical", "dreams", "lsm-ms2"],
            Field(
                description=(
                    "Scoring method: 'classical' performs greedy one-to-one "
                    "peak matching within ms2_tolerance, while 'dreams' and "
                    "'lsm-ms2' compare whole-spectrum embeddings from the "
                    "corresponding foundation model."
                ),
            ),
        ] = "classical",
    ) -> str:
        """Score the similarity between an experimental MS/MS spectrum and a reference spectrum.

        Use this for spectral library matching, to rank candidate reference
        spectra against an unknown query spectrum, or to judge how well a
        proposed structure explains the observed fragmentation.

        Each side comes from exactly one source.  Either pass peaks directly as
        [[m/z, intensity], ...] lists in daltons — each list needs at least one
        peak, intensities must be non-negative, and intensities should be on a
        consistent scale within each spectrum — or pass a `query_reference` /
        `reference_reference` naming data already loaded server-side, which
        keeps a large spectrum out of the conversation.  Supplying both sources
        for the same side, or neither, is rejected.

        Returns a classical cosine score in [0, 1], the number of matched
        peaks and the percentage of query peaks matched, and a list of the
        most intense unmatched query peaks, which point at structural
        differences to investigate.  The score is the dot product of the
        matched peak intensities normalised over **all** peaks in each
        spectrum, so 1.0 means the matched peaks account for all of the
        intensity in both spectra — not that the two spectra are identical; a
        spectrum that shares a single peak with the query scores near zero,
        not 1.0.  The response names the source of each side, so a score is
        traceable back to where its peaks came from.

        With scoring_method='classical' (the default) query peaks are matched
        to the closest unused reference peak within ms2_tolerance Da (greedy,
        one-to-one), so the tolerance must be greater than 0 and at most 1.0.
        When ms2_tolerance is left unset it is the documented default for the
        named `instrument_class` (0.02 Da for 'generic'); the response states
        the window applied and where it came from.
        With 'dreams' or 'lsm-ms2' the comparison happens in whole-spectrum
        embedding space instead and no peak-matching counts are reported; the
        score is the raw signed cosine in [-1, 1] under
        `msmcp.search.similarity.embedding.signed.v1`, where negative means
        anti-correlation/divergence, not a mismatch verdict or probability.
        Those methods need the corresponding foundation model to be installed,
        otherwise the tool raises a structured BACKEND_UNAVAILABLE error
        rather than returning a score.  These optional model backends may
        access the network on first use to download model weights (DreaMS), so
        only 'classical' scoring is guaranteed offline.  Set
        MSMCP_DREAMS_CKPT to a pre-provisioned local DreaMS checkpoint (or
        MSMCP_LSM_MS2_CKPT for LSM-MS2) for offline embedding inference.
        """
        validated = ComputeCosineInput(
            query_peaks=query_peaks,
            query_reference=query_reference,
            reference_peaks=reference_peaks,
            reference_reference=reference_reference,
            ms2_tolerance=ms2_tolerance,
            scoring_method=scoring_method,
            instrument_class=instrument_class,
        )

        # The tolerance is a parameter, not a literal: an explicit ms2_tolerance
        # wins, otherwise it is the default documented for the instrument class.
        profile = get_profile(validated.instrument_class)
        tolerance = (
            validated.ms2_tolerance
            if validated.ms2_tolerance is not None
            else profile.ms2_tolerance_da
        )
        tolerance_source = (
            "explicit ms2_tolerance"
            if validated.ms2_tolerance is not None
            else f"instrument class '{profile.instrument_class}'"
        )

        # --- resolve server-side references ---------------------------------
        # Dereferencing happens before scoring, so a stale, expired or mistyped
        # handle raises instead of contributing an empty spectrum and scoring
        # zero.  The dereferenced peaks then take the identical code path as
        # inline peaks, so the two spellings score identically.
        q_source = (
            _peaks_from_reference(validated.query_reference)
            if validated.query_reference is not None
            else validated.query_peaks
        )
        r_source = (
            _peaks_from_reference(validated.reference_reference)
            if validated.reference_reference is not None
            else validated.reference_peaks
        )
        if q_source is None or r_source is None:
            # Unreachable: ComputeCosineInput requires one source per side.  The
            # raise exists so the types are narrowed without an unchecked cast.
            raise MsmcpError("compute_cosine needs one peak source per side.")

        # --- validate & convert peak lists ----------------------------------
        q_field = (
            "query_reference"
            if validated.query_reference is not None
            else "query_peaks"
        )
        r_field = (
            "reference_reference"
            if validated.reference_reference is not None
            else "reference_peaks"
        )
        q_arr = _validate_peak_list(q_source, "Query", q_field)
        r_arr = _validate_peak_list(r_source, "Reference", r_field)

        q_label = _source_label(validated.query_peaks, validated.query_reference)
        r_label = _source_label(
            validated.reference_peaks, validated.reference_reference
        )
        source_lines = [f"Query source: {q_label}", f"Reference source: {r_label}"]

        n_query = len(q_arr)
        n_ref = len(r_arr)

        # --- foundation-model embedding scoring -----------------------------
        if scoring_method != "classical":
            return _embedding_score(
                q_arr, r_arr, n_query, n_ref, scoring_method, source_lines
            )

        # --- classical greedy matching --------------------------------------
        q_matched, r_matched, unmatched_q_idx = _match_peaks(
            q_arr,
            r_arr,
            tolerance,
        )

        # --- cosine ---------------------------------------------------------
        score = _cosine_over_all_peaks(q_matched, r_matched, q_arr, r_arr)

        n_matched = len(q_matched)
        pct_matched = (n_matched / n_query * 100) if n_query > 0 else 0.0

        # --- unmatched query peaks (sorted by intensity, descending) --------
        unmatched_lines: list[str] = []
        if unmatched_q_idx:
            # Sort unmatched indices by intensity descending
            order = sorted(unmatched_q_idx, key=lambda i: q_arr[i, 1], reverse=True)
            # Show up to 15 most intense unmatched peaks
            unmatched_lines.append(
                "Unmatched query peaks (most intense first; these fragments may indicate"
                " structural differences):"
            )
            unmatched_lines.append(f"  {'m/z':>10}  {'Intensity':>12}")
            unmatched_lines.append(f"  {'─' * 10}  {'─' * 12}")
            for i in order[:15]:
                unmatched_lines.append(
                    f"  {_fmt_mz(q_arr[i, 0]):>10}  {_fmt_intensity(q_arr[i, 1]):>12}"
                )
            if len(order) > 15:
                unmatched_lines.append(
                    f"  ... and {len(order) - 15} more unmatched peaks"
                )

        # --- used ref peaks -------------------------------------------------
        n_ref_used = n_matched  # one-to-one matching
        pct_ref_used = (n_ref_used / n_ref * 100) if n_ref > 0 else 0.0

        # --- assemble output ------------------------------------------------
        lines = [
            f"Cosine Similarity: **{score:.4f}**",
            "",
            "Scoring method: classical (greedy peak matching)",
            *source_lines,
            UNTRUSTED_DATA_NOTE,
            f"Matched: {n_matched} / {n_query} query peaks ({pct_matched:.1f}%)",
            f"Reference peaks utilised: {n_ref_used} / {n_ref} ({pct_ref_used:.1f}%)",
            f"MS/MS tolerance: ±{tolerance:.3f} Da ({tolerance_source})",
            "",
        ]

        if unmatched_lines:
            lines.extend(unmatched_lines)
        else:
            lines.append("All query peaks were matched to the reference spectrum.")

        logger.info(
            "compute_cosine(query=%d, ref=%d, tol=%.3f, class=%s) → %.4f "
            "(%d matched, %d unmatched)",
            n_query,
            n_ref,
            tolerance,
            profile.instrument_class,
            score,
            n_matched,
            len(unmatched_q_idx),
        )

        return "\n".join(lines)
