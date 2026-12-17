"""Dependency-free MGF (Mascot Generic Format) reader for MSMCP.

MGF is a widely used interchange format for peak lists, and MassFlow 0.1.x
provides no reader for it (MassFlow targets imzML/zarr imaging data), so MSMCP
owns this small text parser.  It is deliberately strict: a peak line that does
not parse raises :class:`~msmcp.errors.MalformedFileError` rather than being
skipped, because silently dropping peaks would change the science.

Understood fields, all optional except the peak lines themselves:

``PEPMASS``
    Precursor m/z.  ``PEPMASS=<mz> [intensity]``; only the m/z is retained.  A
    declared value must be finite and greater than zero, otherwise the file is
    malformed.
``RTINSECONDS`` / ``RTINMINUTES``
    Retention time, normalised to minutes.  A declared value must be finite,
    otherwise the file is malformed; an absent field means the retention time
    is unknown.
``MSLEVEL``
    MS level.  Absent means unknown, which is reported as ``None`` rather than
    guessed.
``IONMODE``
    Ion polarity (``POSITIVE``/``NEGATIVE``, or ``P``/``N``), when present, is
    reported as ``"positive"``/``"negative"``; an unstated or unrecognised
    value is left ``None`` rather than assumed.
``TITLE`` / ``CHARGE`` / ``SCANS``
    Metadata that MSMCP does not currently model; accepted and ignored.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from pathlib import Path
from typing import Final

import numpy as np

from msmcp import security
from msmcp.acquisition import MGFAcquisition
from msmcp.errors import (
    MalformedFileError,
    UnsupportedFormatError,
)
from msmcp.mzml import Spectrum
from msmcp.security import (
    DEFAULT_POLICY,
    SecurityPolicy,
    resolve_path,
    validate_file_size,
)

__all__ = ["declared_spectrum_count", "iter_spectra", "resolve_mgf_path"]

_BEGIN: Final[str] = "BEGIN IONS"
_END: Final[str] = "END IONS"


def resolve_mgf_path(
    path: str | Path,
    policy: SecurityPolicy = DEFAULT_POLICY,
) -> Path:
    """Validate *path* and return the resolved MGF file to read.

    Applies the filesystem boundary (allowed root + file-size limit) and then
    the access checks: supported extension, existence, regular file, and
    readability.  Each failure raises a distinct error type.
    """
    resolved = resolve_path(path, policy)  # PathEscapeError
    name = resolved.name.lower()
    if not (name.endswith(".mgf") or name.endswith(".mgf.gz")):
        raise UnsupportedFormatError(
            f"'{resolved.suffix}' is not an MGF file.  Expected a .mgf or .mgf.gz file."
        )
    security.validate_readable_file(resolved)
    validate_file_size(resolved, policy)  # FileSizeExceededError
    return resolved


def _to_float_or_none(raw: str | None) -> float | None:
    if raw is None:
        return None
    try:
        return float(raw.split()[0])
    except (TypeError, ValueError, IndexError):
        return None


def _to_int_or_none(raw: str | None) -> int | None:
    if raw is None:
        return None
    try:
        return int(raw.strip())
    except (TypeError, ValueError):
        return None


def _polarity_from_fields(fields: dict[str, str]) -> str | None:
    """Map an explicit ``IONMODE`` value to ``"positive"/"negative"``, else None.

    Only an explicitly stated ion mode is reported; a file that leaves it out
    yields ``None`` so no tool has to assume a polarity.
    """
    raw = fields.get("IONMODE")
    if raw is None:
        return None
    token = raw.strip().upper()
    if token in ("POSITIVE", "POS", "P", "+"):
        return "positive"
    if token in ("NEGATIVE", "NEG", "N", "-"):
        return "negative"
    return None


def _declared_minutes(raw: str | None, key: str, index: int) -> float | None:
    """Parse one declared retention-time field, refusing an unusable value.

    A field the file does not carry is ``None``: the spectrum states no
    retention time, and no tool has to invent one.  A field that *is* present
    but is not a finite number is a different case - the declaration is
    malformed, not absent - so it raises instead of being reported as ``None``
    (which would hide the corrupt value) or as ``inf``/``nan`` (which would
    present it as a measurement).  The mzML reader applies the same rule to
    ``scan start time``.
    """
    if raw is None:
        return None
    value = _to_float_or_none(raw)
    if value is None or not math.isfinite(value):
        raise MalformedFileError(
            f"MGF spectrum #{index} declares a non-numeric or non-finite {key}: {raw!r}"
        )
    return value


def _declared_precursor_mz(raw: str | None, index: int) -> float | None:
    """Parse ``PEPMASS``, refusing a value that is not a physical m/z.

    Absent stays ``None``.  A declared value must be finite and greater than
    zero: a precursor of ``0``, ``-1``, ``inf`` or ``nan`` is not a mass any
    downstream comparison can use, and passing it through would let it be
    compared as though it were one.
    """
    if raw is None:
        return None
    value = _to_float_or_none(raw)
    if value is None or not math.isfinite(value) or value <= 0.0:
        raise MalformedFileError(
            f"MGF spectrum #{index} declares PEPMASS={raw!r}, which is not a "
            f"finite positive m/z."
        )
    return value


def _charge_from_fields(fields: dict[str, str]) -> int | None:
    """Return the stated charge magnitude from ``CHARGE``/``Z``, else ``None``.

    MGF spells charge as ``2+``, ``2-`` or ``2``.  Only the magnitude is kept:
    the sign belongs to the ion mode, which is reported separately and never
    inferred here.
    """
    raw = fields.get("CHARGE") or fields.get("Z")
    if raw is None:
        return None
    token = raw.strip().rstrip("+- ")
    try:
        charge = abs(int(token))
    except (TypeError, ValueError):
        return None
    return charge or None


def _parse_peak_line(line: str, line_number: int) -> tuple[float, float]:
    """Parse one ``<m/z> <intensity>`` peak line."""
    parts = line.split()
    if len(parts) < 2:
        raise MalformedFileError(
            f"MGF peak line {line_number} is not '<m/z> <intensity>': {line!r}"
        )
    try:
        return float(parts[0]), float(parts[1])
    except ValueError as exc:
        raise MalformedFileError(
            f"MGF peak line {line_number} has a non-numeric value: {line!r}"
        ) from exc


def _build_spectrum(
    index: int, fields: dict[str, str], peaks: list[tuple[float, float]]
) -> Spectrum:
    """Turn one accumulated MGF block into a :class:`Spectrum`."""
    if not peaks:
        raise MalformedFileError(
            f"MGF spectrum #{index} (TITLE={fields.get('TITLE', '<none>')!r}) "
            f"contains no peak lines."
        )

    mz = np.array([peak[0] for peak in peaks], dtype=np.float64)
    intensity = np.array([peak[1] for peak in peaks], dtype=np.float64)
    mz.setflags(write=False)
    intensity.setflags(write=False)

    retention_time_seconds = _declared_minutes(
        fields.get("RTINSECONDS"), "RTINSECONDS", index
    )
    retention_time: float | None
    if retention_time_seconds is not None:
        retention_time = retention_time_seconds / 60.0
    else:
        retention_time = _declared_minutes(
            fields.get("RTINMINUTES"), "RTINMINUTES", index
        )

    return Spectrum(
        index=index,
        acquisition=MGFAcquisition(
            pepmass=fields.get("PEPMASS"),
            mslevel=fields.get("MSLEVEL"),
            ionmode=fields.get("IONMODE"),
            charge=fields.get("CHARGE"),
            z=fields.get("Z"),
            rtinseconds=fields.get("RTINSECONDS"),
            rtinminutes=fields.get("RTINMINUTES"),
        ),
        ms_level=_to_int_or_none(fields.get("MSLEVEL")),
        retention_time=retention_time,
        precursor_mz=_declared_precursor_mz(fields.get("PEPMASS"), index),
        mz=mz,
        intensity=intensity,
        polarity=_polarity_from_fields(fields),
        charge=_charge_from_fields(fields),
    )


def iter_spectra(path: str | Path) -> Iterator[Spectrum]:
    """Read an MGF file as a stream of Spectra.

    The file is read strictly and malformed inputs are refused. The yielded
    objects have read-only numpy arrays.

    Parameters
    ----------
    path : str | Path
        Path to the MGF file. Gzip is supported and detected from the .gz
        extension.

    Yields
    ------
    Spectrum
        The validated spectra in file order.

    Raises
    ------
    MalformedFileError
        A block is opened but never closed, a peak line does not parse, the
        bytes are not valid UTF-8 text, or a .gz payload is corrupt or
        truncated.
    """
    for spectrum, _ in _iter_spectra_with_fields(path):
        yield spectrum


def _iter_spectra_with_fields(
    path: str | Path,
    *,
    max_bytes: int | None = None,
) -> Iterator[tuple[Spectrum, dict[str, str]]]:
    """Stream spectra from *path*, one at a time.

    Raises
    ------
    MalformedFileError
        A block is opened but never closed, a peak line does not parse, the
        bytes are not valid UTF-8 text, or a ``.gz`` payload is corrupt or
        truncated.
    """
    resolved = Path(path)
    handle = security.open_text_stream(resolved, max_bytes=max_bytes)
    index = 0
    try:
        with security.malformed_stream_errors(resolved):
            fields: dict[str, str] = {}
            peaks: list[tuple[float, float]] = []
            inside = False

            for line_number, raw_line in enumerate(handle, start=1):
                line = raw_line.strip()
                if not line or line.startswith(("#", ";", "!")):
                    continue

                upper = line.upper()
                if upper == _BEGIN:
                    if inside:
                        raise MalformedFileError(
                            f"MGF block at line {line_number} starts before the "
                            f"previous block was closed with '{_END}'."
                        )
                    inside = True
                    fields = {}
                    peaks = []
                    continue

                if upper == _END:
                    if not inside:
                        raise MalformedFileError(
                            f"MGF file has an '{_END}' at line {line_number} with "
                            f"no matching '{_BEGIN}'."
                        )
                    yield (_build_spectrum(index, fields, peaks), fields)
                    index += 1
                    inside = False
                    fields = {}
                    peaks = []
                    continue

                if not inside:
                    # Preamble before the first block is legal MGF; ignore it.
                    continue

                if "=" in line:
                    key, _, value = line.partition("=")
                    fields[key.strip().upper()] = value.strip()
                else:
                    peaks.append(_parse_peak_line(line, line_number))

            if inside:
                raise MalformedFileError(
                    f"MGF file ends inside an unclosed '{_BEGIN}' block."
                )
    finally:
        handle.close()


def declared_spectrum_count(
    path: str | Path,
    *,
    max_bytes: int | None = None,
) -> int:
    """Count ``BEGIN IONS`` blocks in *path*.

    MGF has no declared header count, so this is a full scan of the file; it
    exists so callers can report truthful totals before summarising a subset.
    """
    resolved = Path(path)
    handle = security.open_text_stream(resolved, max_bytes=max_bytes)
    count = 0
    try:
        with security.malformed_stream_errors(resolved):
            for raw_line in handle:
                if raw_line.strip().upper() == _BEGIN:
                    count += 1
    finally:
        handle.close()
    return count
