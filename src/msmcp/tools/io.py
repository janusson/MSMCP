"""I/O tools: MS ingestion, server-side data references and compact summaries.

Two kinds of result are produced here, deliberately:

* **compact text** for a human or model to read directly (``load_mzml_summary``,
  ``summarise_reference``);
* a **data reference** for anything large, so a peak table never has to pass
  through MCP/JSON to be usable by the next tool (``load_spectrum``).

The reference flow is the important one::

    load_spectrum(file) -> "ptr:spectrum:<id>"   # a few dozen tokens
    summarise_reference("ptr:spectrum:<id>")     # no re-read of the file
    release_reference("ptr:spectrum:<id>")       # deterministic cleanup

`load_spectrum` registers the parsed spectrum with the server-side store and
returns metadata plus provenance, but never the peaks themselves.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from typing import Annotated, Any

import numpy as np
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field, field_validator

from msmcp import ingest
from msmcp.acquisition import activation_summary
from msmcp.errors import InaccessiblePathError, MsmcpError, SpectrumIndexError
from msmcp.mzml import declared_spectrum_count, resolve_mzml_path
from msmcp.mzml import iter_spectra as iter_mzml_spectra
from msmcp.provenance import SourceRef, provenance_for
from msmcp.reporting import UNTRUSTED_DATA_NOTE, escape_inline
from msmcp.security import (
    DEFAULT_POLICY,
    SpectrumCountExceededError,
    validate_spectrum_count,
)
from msmcp.state import store as reference_store
from msmcp.state.pointers import DataReference, StoreLimitError

logger = logging.getLogger("msmcp.tools.io")


# ---------------------------------------------------------------------------
# Pydantic schemas
#
# These models enforce argument constraints inside the tool body.  The
# human-readable parameter descriptions deliberately live on the tool
# *signature* instead: the MCP SDK builds ``inputSchema`` from the signature,
# so only ``Annotated`` fields there are ever shown to the host LLM.
# ---------------------------------------------------------------------------
REFERENCE_PATTERN = r"^ptr:[a-z-]+:[A-Za-z0-9_-]+$"
"""Wire-level syntax constraint for server-side data references."""


class MzMLParseInput(BaseModel):
    """Validated input for the load_mzml_summary tool."""

    file_path: str = Field(..., min_length=1)
    max_spectra: int = Field(default=5, ge=1, le=50)
    noise_threshold: float = Field(default=0.0, ge=0.0)


class LoadSpectrumInput(BaseModel):
    """Validated input for the load_spectrum tool."""

    file_path: str = Field(..., min_length=1)
    spectrum_index: int = Field(default=0, ge=0, le=DEFAULT_POLICY.max_spectra - 1)


class DescribeSpectraInput(BaseModel):
    """Validated input for the describe_spectra tool."""

    file_path: str = Field(..., min_length=1)
    spectrum_indices: list[Annotated[int, Field(ge=0)]] = Field(
        ..., min_length=1, max_length=DEFAULT_POLICY.max_spectra
    )

    @field_validator("spectrum_indices")
    @classmethod
    def _distinct(cls, value: list[int]) -> list[int]:
        if len(set(value)) != len(value):
            raise ValueError("spectrum_indices must not repeat an index")
        return value


class ReferenceInput(BaseModel):
    """Validated input for reference-resolving tools."""

    reference: str = Field(..., min_length=1, pattern=REFERENCE_PATTERN)


class ReleaseReferenceInput(BaseModel):
    """Validated input for release_reference (idempotent on unknown values)."""

    reference: str = Field(..., min_length=1)


class ListSpectraInput(BaseModel):
    """Validated input for the list_spectra tool."""

    file_path: str = Field(..., min_length=1)
    ms_level: int | None = Field(default=None, ge=1)
    max_spectra: int = Field(default=200, ge=1, le=1000)
    min_peaks: int = Field(default=0, ge=0)


class SpectrumReferenceResult(BaseModel):
    """Structured result of ``load_spectrum``.

    Describes the registered spectrum in full without containing it: the peaks
    stay on the server behind ``reference``.
    """

    reference: str = Field(description="Opaque server-side data reference.")
    kind: str = Field(description="Data kind held by the reference.")
    format: str = Field(description="Detected source format, e.g. 'mzML'.")
    backend: str = Field(description="Reader that parsed the file.")
    source: str = Field(description="Path the spectrum was read from.")
    spectrum_index: int = Field(description="Index of the spectrum within the source.")
    ms_level: int | None = Field(description="MS level, when the source states it.")
    retention_time: float | None = Field(description="Retention time in minutes.")
    precursor_mz: float | None = Field(description="Precursor m/z, when present.")
    coordinate: list[int] | None = Field(
        description="(x, y, z) pixel for imaging sources; null otherwise."
    )
    n_peaks: int = Field(description="Number of peaks held server-side.")
    mz_range: list[float] | None = Field(description="[min m/z, max m/z], or null.")
    tic: float = Field(description="Total ion current (sum of all intensities).")
    n_bytes: int | None = Field(description="Size of the stored peak arrays.")
    provenance: dict[str, Any] = Field(
        description="Structured provenance for this derived object."
    )


class SpectrumRecord(BaseModel):
    """Identity and totals of one spectrum, with the meanings ``load_spectrum`` uses."""

    spectrum_index: int = Field(description="Index of the spectrum within the source.")
    ms_level: int | None = Field(description="MS level, when the source states it.")
    retention_time: float | None = Field(description="Retention time in minutes.")
    precursor_mz: float | None = Field(description="Precursor m/z, when present.")
    coordinate: list[int] | None = Field(
        description="(x, y, z) pixel for imaging sources; null otherwise."
    )
    n_peaks: int = Field(description="Number of peaks in the spectrum.")
    mz_range: list[float] | None = Field(description="[min m/z, max m/z], or null.")
    tic: float = Field(description="Total ion current (sum of all intensities).")


class SpectrumRecordsResult(BaseModel):
    """Structured result of ``describe_spectra``: complete, in request order."""

    format: str = Field(description="Detected source format, e.g. 'mzML'.")
    backend: str = Field(description="Reader that parsed the file.")
    source: str = Field(description="Path the spectra were read from.")
    n_spectra: int = Field(description="Number of records, one per requested index.")
    spectra: list[SpectrumRecord] = Field(
        description="One record per requested index, in the order requested."
    )
    provenance: dict[str, Any] = Field(
        description="Structured provenance shared by every record."
    )


# ---------------------------------------------------------------------------
# Formatting helpers (token-efficient, fixed precision)
# ---------------------------------------------------------------------------
def _fmt_mz(val: float) -> str:
    """m/z values -> 4 decimal places."""
    return f"{val:.4f}"


def _fmt_rt(val: float) -> str:
    """Retention time -> 2 decimal places."""
    return f"{val:.2f}"


def _fmt_intensity(val: float) -> str:
    """Intensity -> scientific notation above 1e6, otherwise 2 decimal places."""
    return f"{val:.2e}" if abs(val) >= 1e6 else f"{val:.2f}"


def _fmt_ms_level(level: int | None) -> str:
    """MS level -> ``MS1``/``MS2``/..., or ``N/A`` when the file does not state it."""
    return f"MS{level}" if level is not None else "N/A"


# ---------------------------------------------------------------------------
# Per-spectrum summary builder
# ---------------------------------------------------------------------------
def _summarise_spectrum(
    spectrum: Any,
    noise_threshold: float,
    *,
    top_n: int = 10,
) -> str:
    """Return a compact text block describing one spectrum."""
    lines: list[str] = []

    idx = _maybe_int(getattr(spectrum, "index", None))
    ms_level = _maybe_int(getattr(spectrum, "ms_level", None))
    rt = getattr(spectrum, "retention_time", None)
    coordinate = getattr(spectrum, "coordinate", None)

    header = f"Spectrum #{idx}  |  MS{ms_level}  |  RT: {_safe_fmt(rt, _fmt_rt)} min"
    if coordinate is not None:
        header += f"  |  pixel {tuple(coordinate)}"
    activation = activation_summary(getattr(spectrum, "acquisition", None))
    lines.append(f"{header}  |  Activation: {activation}")

    mz = _to_float64(getattr(spectrum, "mz", None))
    intensity = _to_float64(getattr(spectrum, "intensity", None))

    if mz is None or intensity is None or len(mz) == 0:
        lines.append("  (no peak data)")
        return "\n".join(lines)

    # Total ion current is the exact sum of *all* intensities, computed before
    # any noise thresholding so the number remains truthful.
    tic = float(np.sum(intensity, dtype=np.float64))
    lines.append(f"  TIC: {_fmt_intensity(tic)}")

    if noise_threshold > 0.0:
        keep = intensity >= noise_threshold
        mz = mz[keep]
        intensity = intensity[keep]

    n_peaks = len(mz)
    lines.append(f"  Peaks (>={noise_threshold:.1f}): {n_peaks}")

    if n_peaks == 0:
        lines.append("  (all peaks below noise threshold)")
        return "\n".join(lines)

    order = np.argsort(intensity)[::-1]  # descending
    show = min(top_n, n_peaks)
    lines.append(f"  Top {show} peaks (m/z -> intensity):")
    for i in range(show):
        peak = int(order[i])
        lines.append(f"    {_fmt_mz(mz[peak])} -> {_fmt_intensity(intensity[peak])}")

    base_peak = int(np.argmax(intensity))
    lines.append(
        f"  Base peak: {_fmt_mz(mz[base_peak])}  "
        f"({_fmt_intensity(intensity[base_peak])})"
    )
    lines.append("")  # blank separator between spectra
    return "\n".join(lines)


def _provenance_block(provenance: dict[str, Any] | None) -> str:
    """Render provenance as a compact, model-readable footer."""
    if not provenance:
        return ""
    software = provenance.get("software", {}).get("versions", {})
    versions = ", ".join(f"{name} {version}" for name, version in software.items())
    sources = provenance.get("sources") or []
    lines = [
        "",
        "-" * 50,
        f"Provenance: {provenance.get('operation')} at {provenance.get('created_at')}",
    ]
    for source in sources:
        path = (
            escape_inline(source.get("path"))
            if source.get("path") is not None
            else "unknown"
        )
        digest = (
            escape_inline(source.get("digest"))
            if source.get("digest") is not None
            else "unknown"
        )
        lines.append(
            f"  source: {path} "
            f"(format={source.get('format')}, reader={source.get('backend')}, "
            f"digest={digest})"
        )
    if provenance.get("parents"):
        lines.append(f"  parent references: {', '.join(provenance['parents'])}")
    if provenance.get("model"):
        lines.append(f"  model: {provenance['model']}")
    if versions:
        lines.append(f"  software: {versions}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Low-level helpers
# ---------------------------------------------------------------------------
def _to_float64(arr: Any) -> np.ndarray | None:
    """Coerce to float64, returning None for missing or non-1-D input."""
    if arr is None:
        return None
    try:
        out = np.asarray(arr, dtype=np.float64)
        return out if out.ndim == 1 else None
    except (ValueError, TypeError):
        return None


def _maybe_int(val: Any) -> int | str:
    """Return the integer value, or '?' when it is missing or non-numeric."""
    if val is None:
        return "?"
    try:
        return int(val)
    except (TypeError, ValueError):
        return "?"


def _safe_fmt(val: Any, fmt_fn: Callable[[float], str]) -> str:
    """Apply *fmt_fn* to *val*, returning 'N/A' for None."""
    return "N/A" if val is None else fmt_fn(float(val))


# ===================================================================
# Public tools
# ===================================================================
def register_tools(mcp: Any) -> None:
    """Register I/O tools on the supplied MCPServer *mcp* instance."""

    @mcp.tool(
        title="Summarise an mzML file",
        annotations=ToolAnnotations(
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    def load_mzml_summary(
        file_path: Annotated[
            str,
            Field(
                min_length=1,
                description="Path to a local .mzML file, absolute or relative "
                "to the server working directory.",
            ),
        ],
        max_spectra: Annotated[
            int,
            Field(
                ge=1,
                le=50,
                description="How many spectra to summarise. Raise it to look "
                "further into the run.",
            ),
        ] = 5,
        noise_threshold: Annotated[
            float,
            Field(
                ge=0.0,
                description="Minimum absolute intensity; peaks below this are "
                "omitted. 0.0 keeps every peak.",
            ),
        ] = 0.0,
    ) -> str:
        """Summarise the first spectra of a local .mzML file as compact text.

        For each spectrum reports MS level, retention time, total ion current,
        peak count, the ten most intense peaks and the base peak.  Use it to
        inspect an acquisition before scoring or searching it.

        Output is capped at *max_spectra* spectra to stay inside the context
        window; the footer states the file's total spectrum count.
        """
        _ = MzMLParseInput(
            file_path=file_path,
            max_spectra=max_spectra,
            noise_threshold=noise_threshold,
        )
        validate_spectrum_count(max_spectra, DEFAULT_POLICY)
        resolved_path = resolve_mzml_path(file_path, DEFAULT_POLICY)

        total = declared_spectrum_count(resolved_path)
        header = [
            f"File: {escape_inline(os.path.basename(file_path))}",
            "Format: MZML  (reader: msmcp.mzml)",
            "-" * 50,
            UNTRUSTED_DATA_NOTE,
        ]

        body: list[str] = []
        count = 0
        for spectrum in iter_mzml_spectra(resolved_path):
            if count >= max_spectra:
                break
            body.append(_summarise_spectrum(spectrum, noise_threshold))
            count += 1

        footer = ["-" * 50, f"Summarised {count} of {total} total spectra."]
        if total > max_spectra:
            footer.append(
                "(Additional spectra omitted - raise `max_spectra` to see more.)"
            )

        logger.info(
            "load_mzml_summary(file=%r, spectra=%d, total=%d, noise=%.2f)",
            file_path,
            count,
            total,
            noise_threshold,
        )
        return "\n".join(header + body + footer)

    @mcp.tool(
        title="List spectra in an MS file",
        annotations=ToolAnnotations(
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    def list_spectra(
        file_path: Annotated[
            str,
            Field(
                min_length=1,
                description="Path to a local MS file (.mzML, .mzML.gz, .mgf "
                "or .imzML), absolute or relative to the server working "
                "directory.",
            ),
        ],
        ms_level: Annotated[
            int | None,
            Field(
                ge=1,
                description="Only list spectra at this MS level (for example 2 "
                "for MS/MS). Leave unset to list every level.",
            ),
        ] = None,
        max_spectra: Annotated[
            int,
            Field(
                ge=1,
                le=1000,
                description="Maximum number of spectra to list; the scan "
                "stops once this many match.",
            ),
        ] = 200,
        min_peaks: Annotated[
            int,
            Field(
                ge=0,
                description="Only list spectra with at least this many peaks. "
                "0 lists spectra with no peaks too.",
            ),
        ] = 0,
    ) -> str:
        """List the spectra in a local MS file as a compact index table.

        Reads .mzML, .mzML.gz, .mgf and .imzML (imaging) files; the reader is
        chosen from the file extension.  For each spectrum reports its index,
        MS level, retention time, precursor m/z and peak count, so you can
        choose which spectrum to hand to `load_spectrum` or search.

        Use it before `load_spectrum`: an MS/MS library search needs an MS2
        query, and a real LC-MS run interleaves MS1 survey scans with the MS2
        spectra worth searching.  Filter with `ms_level=2` and `min_peaks` to
        see the candidates without reading every spectrum's peaks.

        The scan stops as soon as `max_spectra` matches are collected, and it
        never reads more than the server's per-request spectrum budget
        (`MSMCP_MAX_SPECTRA`); the footer says which ceiling stopped it, so a
        truncated listing never looks like a complete one.  It is slower than
        `load_mzml_summary` on large runs but far cheaper than loading every
        spectrum, and spectra the filter excludes are still counted.
        """
        validated = ListSpectraInput(
            file_path=file_path,
            ms_level=ms_level,
            max_spectra=max_spectra,
            min_peaks=min_peaks,
        )
        validate_spectrum_count(validated.max_spectra, DEFAULT_POLICY)
        source = ingest.resolve_source(validated.file_path, DEFAULT_POLICY)

        # Two independent ceilings apply: the security policy's per-request scan
        # budget (how much of the file may be read at all) and the caller's
        # `max_spectra` (how many matching rows to list).  Both are reported.
        scan_budget = DEFAULT_POLICY.max_spectra
        rows: list[str] = []
        examined = 0
        row_capped = False
        scan_capped = False
        for spectrum in source.iter_spectra():
            if examined >= scan_budget:
                scan_capped = True
                break
            examined += 1
            level = spectrum.ms_level
            if validated.ms_level is not None and level != validated.ms_level:
                continue
            peak_count = spectrum.n_peaks
            if peak_count < validated.min_peaks:
                continue
            index = spectrum.index if spectrum.index is not None else "?"
            rows.append(
                f"| {index} | {_fmt_ms_level(level)} "
                f"| {_safe_fmt(spectrum.retention_time, _fmt_rt)} "
                f"| {_safe_fmt(spectrum.precursor_mz, _fmt_mz)} "
                f"| {peak_count} |"
            )
            if len(rows) >= validated.max_spectra:
                row_capped = True
                break

        filters: list[str] = []
        if validated.ms_level is not None:
            filters.append(f"MS level == {validated.ms_level}")
        if validated.min_peaks > 0:
            filters.append(f"at least {validated.min_peaks} peaks")
        filter_desc = "; ".join(filters) if filters else "none"

        if row_capped:
            listed = (
                f"**Listed:** {len(rows)} spectra (stopped at the "
                f"`max_spectra` limit of {validated.max_spectra}; more may follow)."
            )
        elif scan_capped:
            listed = (
                f"**Listed:** {len(rows)} of the first {examined} spectra "
                f"(the `MSMCP_MAX_SPECTRA` scan budget of {scan_budget} was "
                f"reached before the file was exhausted)."
            )
        else:
            listed = f"**Listed:** {len(rows)} of {examined} spectra in the file."

        lines = [
            "## Spectrum Index",
            "",
            UNTRUSTED_DATA_NOTE,
            "",
            f"**File:** `{escape_inline(os.path.basename(file_path))}`",
            f"**Format:** {source.format}  (reader: `{source.backend}`)",
            f"**Filter:** {filter_desc}",
            listed,
            "",
        ]
        if rows:
            lines.append("| Index | MS | RT (min) | Precursor m/z | Peaks |")
            lines.append("|---|---|---|---|---|")
            lines.extend(rows)
            lines.append("")
            lines.append(
                "Pass an `index` to `load_spectrum` to load the spectrum you "
                "want, then search or score that reference."
            )
        else:
            lines.append("_No spectra matched the filter._")

        logger.info(
            "list_spectra(file=%r, ms_level=%s, listed=%d, examined=%d, "
            "row_capped=%s, scan_capped=%s)",
            file_path,
            validated.ms_level,
            len(rows),
            examined,
            row_capped,
            scan_capped,
        )
        return "\n".join(lines)

    @mcp.tool(
        title="Load a spectrum as a server-side reference",
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=False,
        ),
    )
    def load_spectrum(
        file_path: Annotated[
            str,
            Field(
                min_length=1,
                description="Path to a local .mzML, .mzML.gz, .mgf or .imzML "
                "file. The reader is chosen from the file extension.",
            ),
        ],
        spectrum_index: Annotated[
            int,
            Field(
                ge=0,
                le=DEFAULT_POLICY.max_spectra - 1,
                description=(
                    "Zero-based index of the spectrum to load. The index must be "
                    "below the configured per-request spectrum limit."
                ),
            ),
        ] = 0,
    ) -> SpectrumReferenceResult:
        """Load one spectrum server-side and return its data reference.

        The peaks stay on the server: this returns a short ``ptr:spectrum:...``
        reference plus metadata and provenance, never the peak arrays.  Pass the
        reference to other tools (for example `compute_cosine` or
        `search_library`) so a large spectrum never has to be copied through the
        conversation.

        Use `summarise_reference` to read the spectrum's contents and
        `release_reference` when you are done with it.  References expire
        automatically after a retention period.
        """
        validated = LoadSpectrumInput(
            file_path=file_path, spectrum_index=spectrum_index
        )
        if validated.spectrum_index >= DEFAULT_POLICY.max_spectra:
            raise SpectrumCountExceededError(
                f"spectrum_index={validated.spectrum_index} requires reading "
                f"{validated.spectrum_index + 1} spectra, exceeding the configured "
                f"max_spectra={DEFAULT_POLICY.max_spectra} request limit."
            )
        source = ingest.resolve_source(validated.file_path, DEFAULT_POLICY)
        before = _source_state(source)

        spectrum = None
        for current, candidate in enumerate(source.iter_spectra()):
            if current == validated.spectrum_index:
                spectrum = candidate
                break
        if spectrum is None:
            raise SpectrumIndexError(
                f"`{escape_inline(validated.file_path)}` contains no spectrum at index "
                f"{validated.spectrum_index}.  The file was read successfully, "
                f"so the index is out of range; check the file's spectrum count."
            )

        source_ref = _digested_source(source, before)
        provenance = provenance_for(
            "load_spectrum",
            acquisition=spectrum.acquisition,
            parameters={
                "spectrum_index": validated.spectrum_index,
                "source_format": source.format,
                "reader_backend": source.backend,
            },
            sources=(source_ref,),
        )
        try:
            reference = reference_store.store_spectrum(spectrum, provenance=provenance)
        except StoreLimitError as exc:
            raise StoreLimitError(
                f"{exc}  Release references you no longer need with "
                f"`release_reference` before storing more data."
            ) from exc

        mz = np.asarray(spectrum.mz, dtype=np.float64)
        logger.info(
            "load_spectrum(file=%r, index=%d) -> %s (%d peaks)",
            file_path,
            validated.spectrum_index,
            reference.identifier,
            mz.size,
        )
        return _reference_result(
            reference=reference,
            source_path=str(source.path),
            fmt=source.format,
            backend=source.backend,
            spectrum_index=validated.spectrum_index,
            ms_level=spectrum.ms_level,
            retention_time=spectrum.retention_time,
            precursor_mz=spectrum.precursor_mz,
            coordinate=list(spectrum.coordinate) if spectrum.coordinate else None,
            mz=mz,
            tic=spectrum.tic,
        )

    @mcp.tool(
        title="Describe many spectra from one read of a file",
        annotations=ToolAnnotations(
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    def describe_spectra(
        file_path: Annotated[
            str,
            Field(
                min_length=1,
                description="Path to a local .mzML, .mzML.gz, .mgf or .imzML "
                "file. The reader is chosen from the file extension.",
            ),
        ],
        spectrum_indices: Annotated[
            list[Annotated[int, Field(ge=0)]],
            Field(
                min_length=1,
                max_length=DEFAULT_POLICY.max_spectra,
                description=(
                    "Zero-based indices of the spectra to describe, without "
                    "repeats. Each must be below the configured per-request "
                    "spectrum limit."
                ),
            ),
        ],
    ) -> SpectrumRecordsResult:
        """Describe many spectra by exact index from a single read of the file.

        For each index returns the MS level, retention time, precursor m/z, peak
        count, m/z range and TIC that `load_spectrum` reports, plus one SHA-256
        digest of the source.  The file is parsed once and hashed once however
        many indices are asked for, so use this instead of repeated
        `load_spectrum` calls to check many scans.

        No peaks are returned and nothing is stored: use `load_spectrum` when a
        later tool needs a reference to the spectrum, or its full acquisition
        record.

        The answer is complete or it is an error.  If any index does not exist,
        or the file changes during the read, no record is returned.
        """
        validated = DescribeSpectraInput(
            file_path=file_path, spectrum_indices=spectrum_indices
        )
        last = max(validated.spectrum_indices)
        if last >= DEFAULT_POLICY.max_spectra:
            raise SpectrumCountExceededError(
                f"spectrum index {last} requires reading {last + 1} spectra, "
                f"exceeding the configured "
                f"max_spectra={DEFAULT_POLICY.max_spectra} request limit."
            )
        source = ingest.resolve_source(validated.file_path, DEFAULT_POLICY)
        before = _source_state(source)

        wanted = set(validated.spectrum_indices)
        found: dict[int, SpectrumRecord] = {}
        for current, spectrum in enumerate(source.iter_spectra()):
            if current in wanted:
                found[current] = SpectrumRecord(
                    spectrum_index=current,
                    ms_level=spectrum.ms_level,
                    retention_time=spectrum.retention_time,
                    precursor_mz=spectrum.precursor_mz,
                    coordinate=(
                        list(spectrum.coordinate) if spectrum.coordinate else None
                    ),
                    tic=spectrum.tic,
                    **_peak_extent(np.asarray(spectrum.mz, dtype=np.float64)),
                )
            if current >= last:
                break
        missing = sorted(wanted - found.keys())
        if missing:
            raise SpectrumIndexError(
                f"`{escape_inline(validated.file_path)}` contains no spectrum at "
                f"index {missing[0]} ({len(missing)} of {len(wanted)} requested "
                f"indices are out of range); no record returned.  Check the "
                f"file's spectrum count."
            )

        source_ref = _digested_source(source, before)
        provenance = provenance_for(
            "describe_spectra",
            parameters={
                "n_spectra": len(wanted),
                "source_format": source.format,
                "reader_backend": source.backend,
            },
            sources=(source_ref,),
        )
        logger.info("describe_spectra(file=%r, spectra=%d)", file_path, len(wanted))
        return SpectrumRecordsResult(
            format=source.format,
            backend=source.backend,
            source=str(source.path),
            n_spectra=len(found),
            spectra=[found[index] for index in validated.spectrum_indices],
            provenance=provenance.to_dict(),
        )

    @mcp.tool(
        title="Summarise a referenced spectrum",
        annotations=ToolAnnotations(
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    def summarise_reference(
        reference: Annotated[
            str,
            Field(
                min_length=1,
                pattern=REFERENCE_PATTERN,
                description="A data reference returned by load_spectrum, e.g. "
                "'ptr:spectrum:1a2b...'.",
            ),
        ],
    ) -> str:
        """Summarise a spectrum held behind a data reference.

        Reads the peaks from server memory: the source file is not opened
        again, and nothing large is transferred.  Use it to inspect data you
        have already loaded with `load_spectrum`.

        Reports the same compact per-spectrum block as `load_mzml_summary`,
        followed by the provenance of the referenced object.
        """
        validated = ReferenceInput(reference=reference)
        spectrum = reference_store.resolve_spectrum(validated.reference)
        stored = reference_store.reference_summary(validated.reference)

        tic = float(np.sum(np.asarray(spectrum.intensity, dtype=np.float64)))
        body = _summarise_spectrum(spectrum, 0.0)
        lines = [
            f"Reference: {escape_inline(validated.reference)}",
            f"Held server-side: {stored.get('shape')} ({stored.get('n_bytes')} bytes)",
            "-" * 50,
            UNTRUSTED_DATA_NOTE,
            "",
            body,
        ]
        provenance = stored.get("provenance")
        if provenance is not None:
            lines.append(_provenance_block(provenance))
        lines.append(f"  TIC recomputed from stored peaks: {_fmt_intensity(tic)}")

        logger.info("summarise_reference(%s)", validated.reference)
        return "\n".join(lines)

    @mcp.tool(
        title="Release a data reference",
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=True,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    def release_reference(
        reference: Annotated[
            str,
            Field(
                min_length=1,
                description="A data reference returned by load_spectrum, e.g. "
                "'ptr:spectrum:1a2b...'. Releasing an unknown or already "
                "released value is a safe no-op.",
            ),
        ],
    ) -> str:
        """Release a server-side data reference you no longer need.

        Frees the stored peaks immediately instead of waiting for the retention
        period to expire.  Releasing is idempotent: releasing an already-released
        or unknown reference reports that it was already gone rather than
        failing, so a retry after a lost response is always safe.
        """
        validated = ReleaseReferenceInput(reference=reference)
        removed = reference_store.release(validated.reference)
        shown_reference = escape_inline(validated.reference)

        if removed:
            logger.info("release_reference(%s): released", validated.reference)
            return (
                f"Released `{shown_reference}`.  The stored peaks are no "
                f"longer available; re-load them with `load_spectrum` if needed."
            )
        return (
            f"`{shown_reference}` was not held by the server (already "
            f"released, expired, or never created).  No action taken."
        )


def _source_state(source: ingest.Source) -> os.stat_result:
    """The source's stat record before a read, for :func:`_digested_source`."""
    try:
        return source.path.stat()
    except OSError as exc:
        raise InaccessiblePathError(
            f"Source could not be inspected before reading: "
            f"`{escape_inline(str(source.path))}`"
        ) from exc


def _digested_source(source: ingest.Source, before: os.stat_result) -> SourceRef:
    """The digest of the bytes just parsed, or an error.

    The digest covers every byte the size policy admits (the same bound
    extract_chromatograms requires a complete content digest under), so a
    readable source is never left without one merely for being large. The stat
    identity is rechecked after hashing: a digest must describe the bytes the
    spectra were parsed from, so a source that changed is refused. A digest
    proves content equality, not who produced the file.
    """
    source_ref = SourceRef.from_path(
        source.path,
        format=source.format,
        backend=source.backend,
        digest_limit_bytes=DEFAULT_POLICY.max_file_size_bytes,
    )
    try:
        after = source.path.stat()
    except OSError as exc:
        raise MsmcpError(
            "Source changed or became inaccessible while it was read; "
            "no spectrum returned."
        ) from exc
    if any(
        getattr(before, key) != getattr(after, key)
        for key in ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")
    ):
        raise MsmcpError("Source changed while it was read; no spectrum returned.")
    if source_ref.digest is None:
        raise MsmcpError(
            "Source content digest could not be completed within the "
            "configured file-size budget; no spectrum returned."
        )
    return source_ref


def _peak_extent(mz: np.ndarray) -> dict[str, Any]:
    """Peak count and m/z range, as both spectrum tools report them."""
    return {
        "n_peaks": int(mz.size),
        "mz_range": [float(mz.min()), float(mz.max())] if mz.size else None,
    }


def _reference_result(
    *,
    reference: DataReference,
    source_path: str,
    fmt: str,
    backend: str,
    spectrum_index: int,
    ms_level: int | None,
    retention_time: float | None,
    precursor_mz: float | None,
    coordinate: list[int] | None,
    mz: np.ndarray,
    tic: float,
) -> SpectrumReferenceResult:
    """Assemble the structured ``load_spectrum`` result."""
    return SpectrumReferenceResult(
        reference=reference.identifier,
        kind=reference.kind.value,
        format=fmt,
        backend=backend,
        source=source_path,
        spectrum_index=spectrum_index,
        ms_level=ms_level,
        retention_time=retention_time,
        precursor_mz=precursor_mz,
        coordinate=coordinate,
        **_peak_extent(mz),
        tic=tic,
        n_bytes=reference.n_bytes,
        provenance=(reference.provenance.to_dict() if reference.provenance else {}),
    )
