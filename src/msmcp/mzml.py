"""Dependency-free mzML reader for MSMCP.

MassFlow 0.1.x targets imzML / zarr imaging data and ships no mzML reader, so
MSMCP parses mzML itself with the standard library.  This is the deliberate
fallback for a format the MassFlow layer does not cover - not a duplicate of
it: :mod:`msmcp.massflow_io` reads imzML through MassFlow, and
:mod:`msmcp.ingest` dispatches a path to whichever of the two applies.  The
reader understands the subset of the format required for truthful summaries:

- ``<spectrumList count="...">`` — the declared number of spectra;
- each ``<spectrum>`` — MS level, retention time, precursor m/z;
- each ``<binaryDataArray>`` — base64-encoded m/z and intensity arrays
  (64- or 32-bit little-endian floats, optionally zlib-compressed).  Any
  additional per-peak array (ion mobility, charge, signal-to-noise, ...)
  is conforming mzML and is skipped rather than refused.  A skipped array is
  not decoded, length- or encoding-checked, interpreted or reported, so this
  is compatibility, not ion-mobility or charge analysis.  Skipping is not
  scientifically neutral in general: if the retained peaks depend on a skipped
  array's values, no output represents that dependence and analyses built on
  it are not supported.  Compatibility with native ion-mobility acquisitions
  has not been verified.

Standard mzML needs no external dependency.  MS-Numpress-compressed arrays
(linear, PIC and SLOF, optionally zlib-wrapped) are decoded through the
optional ``pynumpress`` package; without it the reader reports
:class:`~msmcp.errors.MissingDependencyError` instead of guessing.
"""

from __future__ import annotations

import base64
import binascii
import gzip
import importlib
import logging
import math
import struct
import xml.etree.ElementTree as ET
import zlib
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import IO, cast

import numpy as np

from msmcp import security
from msmcp.acquisition import AcquisitionReader, SourceAcquisition
from msmcp.errors import (
    MalformedFileError,
    MissingNumpressDependencyError,
    UnsupportedFormatError,
)
from msmcp.security import (
    DEFAULT_POLICY,
    SecurityPolicy,
    resolve_path,
    validate_file_size,
)

logger = logging.getLogger("msmcp.mzml")

__all__ = [
    "Spectrum",
    "declared_spectrum_count",
    "iter_spectra",
    "resolve_mzml_path",
]

_ACC_MZ_ARRAY = "MS:1000514"
_ACC_INTENSITY_ARRAY = "MS:1000515"
_ACC_32BIT_FLOAT = "MS:1000521"
_ACC_64BIT_FLOAT = "MS:1000523"
_ACC_ZLIB_COMPRESSION = "MS:1000574"
_ACC_NUMPRESS_LINEAR = "MS:1002312"
_ACC_NUMPRESS_PIC = "MS:1002313"
_ACC_NUMPRESS_SLOF = "MS:1002314"
_ACC_NUMPRESS_LINEAR_ZLIB = "MS:1002746"
_ACC_NUMPRESS_PIC_ZLIB = "MS:1002747"
_ACC_NUMPRESS_SLOF_ZLIB = "MS:1002748"
_ACC_NO_COMPRESSION = "MS:1000576"
_ACC_MS_LEVEL = "MS:1000511"
_ACC_SCAN_START_TIME = "MS:1000016"
_ACC_SELECTED_ION_MZ = "MS:1000744"
_ACC_CHARGE_STATE = "MS:1000041"
_ACC_ISOLATION_WINDOW_LOWER = "MS:1000828"
_ACC_ISOLATION_WINDOW_UPPER = "MS:1000829"
_ACC_POSITIVE_SCAN = "MS:1000130"
_ACC_NEGATIVE_SCAN = "MS:1000129"
_ACC_CENTROID_SPECTRUM = "MS:1000127"
_ACC_PROFILE_SPECTRUM = "MS:1000128"

_SCAN_TIME_UNITS = {
    "UO:0000010": "second",
    "UO:0000031": "minute",
    "MS:1000038": "minute",  # obsolete PSI-MS term
    "MS:1000039": "second",  # obsolete PSI-MS term
}
_SCAN_TIME_UNIT_NAMES = {
    "second": "second",
    "seconds": "second",
    "minute": "minute",
    "minutes": "minute",
}

_NUMPRESS_ACCESSIONS = frozenset(
    {
        _ACC_NUMPRESS_LINEAR,
        _ACC_NUMPRESS_PIC,
        _ACC_NUMPRESS_SLOF,
        _ACC_NUMPRESS_LINEAR_ZLIB,
        _ACC_NUMPRESS_PIC_ZLIB,
        _ACC_NUMPRESS_SLOF_ZLIB,
    }
)
_NUMPRESS_CODECS = {
    _ACC_NUMPRESS_LINEAR: ("linear", False),
    _ACC_NUMPRESS_PIC: ("pic", False),
    _ACC_NUMPRESS_SLOF: ("slof", False),
    _ACC_NUMPRESS_LINEAR_ZLIB: ("linear", True),
    _ACC_NUMPRESS_PIC_ZLIB: ("pic", True),
    _ACC_NUMPRESS_SLOF_ZLIB: ("slof", True),
}


@dataclass(frozen=True, slots=True)
class Spectrum:
    """A single parsed spectrum.

    Immutable by construction: the instance fields cannot be reassigned and the
    ``mz`` / ``intensity`` buffers are read-only, so a parsed spectrum can be
    handed to several tools (and stored in the data-reference registry) without
    any of them being able to alter what the others see.

    ``coordinate`` is populated only for imaging sources (imzML, via MassFlow),
    where a spectrum is identified by its ``(x, y, z)`` pixel rather than by a
    scan index; for LC-MS sources it stays ``None``.

    ``retention_time`` is always in minutes. The source value, accession, and
    unit name retain the mzML scan-time declaration when one is present.
    """

    index: int | None
    ms_level: int | None
    retention_time: float | None  # minutes
    precursor_mz: float | None
    mz: np.ndarray
    intensity: np.ndarray
    coordinate: tuple[int, int, int] | None = None
    polarity: str | None = None
    """``"positive"`` / ``"negative"`` when the file states the ion mode.

    ``None`` when the source does not declare it (many MGF files, and any
    spectrum that carries neither the positive- nor the negative-scan cvParam),
    so a tool never has to invent one.
    """
    charge: int | None = None
    """Stated precursor charge magnitude, when the source declares one."""

    isolation_window: float | None = None
    """Stated precursor isolation-window width in m/z, when declared."""

    retention_time_source_value: float | None = None
    retention_time_source_unit_accession: str | None = None
    retention_time_source_unit_name: str | None = None

    representation: str | None = None
    """``"centroid"`` or ``"profile"`` when stated by the spectrum CV terms."""

    native_id: str | None = None
    """Exact mzML spectrum/@id; never inferred from index or ordinal."""
    source_warnings: tuple[str, ...] = ()

    acquisition: SourceAcquisition | None = None

    @property
    def tic(self) -> float:
        """Total ion current: the exact sum of the intensity array."""
        return float(np.sum(self.intensity, dtype=np.float64))

    @property
    def n_peaks(self) -> int:
        """Number of peaks in the spectrum."""
        return int(self.mz.size)


@dataclass(frozen=True, slots=True)
class _ScanStartTime:
    minutes: float
    source_value: float
    source_unit_accession: str | None
    source_unit_name: str | None


# ---------------------------------------------------------------------------
# Path resolution + access boundary
# ---------------------------------------------------------------------------
def resolve_mzml_path(
    path: str | Path,
    policy: SecurityPolicy = DEFAULT_POLICY,
) -> Path:
    """Validate *path* and return the resolved mzML file to read.

    Applies the filesystem boundary (allowed root + file-size limit) and then
    the truthful access checks: supported extension, existence, regular file,
    and readability.  Each failure raises a distinct error type.
    """
    resolved = resolve_path(path, policy)  # PathEscapeError
    _check_supported_format(resolved)  # UnsupportedFormatError
    security.validate_readable_file(resolved)  # InaccessiblePathError
    validate_file_size(resolved, policy)  # FileSizeExceededError
    return resolved


def _check_supported_format(path: Path) -> None:
    name = path.name.lower()

    if name.endswith(".mzml") or name.endswith(".mzml.gz"):
        return

    if name.endswith(".raw") or name.endswith(".d"):
        raise UnsupportedFormatError(
            f"Unsupported vendor format '{path.suffix}'. Thermo .raw and "
            f"Agilent/Bruker .d files cannot be parsed directly; convert to "
            f".mzML with ProteoWizard MSConvert and retry."
        )

    if name.endswith(".imzml"):
        raise UnsupportedFormatError(
            "Unsupported format '.imzML' for the mzML reader: imaging MS data "
            "is read through MassFlow.  Use the imaging-aware ingestion path "
            "(MassFlow) instead of the mzML reader."
        )

    if name.endswith(".mgf"):
        raise UnsupportedFormatError(
            "Unsupported format '.mgf' for the mzML reader: use the MGF "
            "reader instead (the ingestion layer selects it automatically)."
        )

    raise UnsupportedFormatError(
        f"Unrecognised file extension '{path.suffix}'. The mzML reader accepts "
        f"only .mzML and .mzML.gz."
    )


# ---------------------------------------------------------------------------
# Low-level XML / binary decoding
# ---------------------------------------------------------------------------
def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(elem: ET.Element, name: str) -> ET.Element | None:
    for child in elem:
        if _local(child.tag) == name:
            return child
    return None


def _to_int_or_none(raw: str | None) -> int | None:
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _to_float_or_none(raw: str | None) -> float | None:
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _declared_mz(raw: str | None) -> float | None:
    """Parse a declared selected-ion m/z, or ``None`` when it is not declared.

    A declared value must be a finite, positive m/z.  Like the scan start time,
    a declaration the parser cannot use is malformed rather than absent: an
    ``inf``/``nan``/``0``/negative precursor would otherwise travel into the
    search's precursor gate and be compared as though it were a measurement.
    """
    if raw is None:
        return None
    value = _to_float_or_none(raw)
    if value is None or not math.isfinite(value) or value <= 0.0:
        raise MalformedFileError(
            f"Selected ion m/z must be a finite positive number, got {raw!r}."
        )
    return value


def _open_binary(path: Path, max_bytes: int | None = None) -> IO[bytes]:
    """Open *path* for binary reading, transparently handling gzip.

    A gzip payload is wrapped so the file-size ceiling applies to the
    *decompressed* bytes read, not only to the bytes on disk (see
    :func:`msmcp.security.bounded_stream`).
    """
    handle = path.open("rb")
    magic = handle.read(2)
    handle.seek(0)
    if magic == b"\x1f\x8b":
        buffered = gzip.GzipFile(fileobj=handle)
        bounded = security.bounded_stream(
            buffered,
            max_bytes
            if max_bytes is not None
            else security.DEFAULT_POLICY.max_file_size_bytes,
        )
        return cast(IO[bytes], bounded)
    return handle


def _zlib_decompress_bounded(raw: bytes, max_bytes: int) -> bytes:
    """zlib-decompress an mzML ``<binary>`` payload, bounded by *max_bytes*.

    The ``.gz`` readers bound the *file-level* inflate (see
    :func:`msmcp.security.bounded_stream`), but a plain ``.mzML`` carries its
    arrays as base64-encoded zlib blobs that inflate inside the parser, so the
    file-level guard never sees them.  Without a ceiling here a small file could
    still make the server materialise an arbitrarily large array — the same
    unbounded-blob concern the byte budget exists to close.  The decompressor is
    driven with a hard output limit, so the budget is enforced as the data is
    produced rather than after it has been materialised.

    Raises :class:`~msmcp.errors.MalformedFileError` for corrupt or truncated
    zlib and :class:`~msmcp.security.FileSizeExceededError` when the inflated
    array would exceed the budget.
    """

    def _malformed() -> MalformedFileError:
        return MalformedFileError("mzML <binary> payload failed zlib decompression.")

    def _too_large() -> security.FileSizeExceededError:
        return security.FileSizeExceededError(
            f"A zlib-compressed mzML <binary> payload inflates beyond the "
            f"configured maximum of {max_bytes} bytes; refusing to read further.  "
            f"A compressed array is bounded by its inflated size, not only by "
            f"the bytes on disk."
        )

    if max_bytes <= 0:
        try:
            return zlib.decompress(raw)
        except zlib.error as exc:
            raise _malformed() from exc

    decompressor = zlib.decompressobj()
    try:
        out = decompressor.decompress(raw, max_bytes + 1)
    except zlib.error as exc:
        raise _malformed() from exc
    # ``unconsumed_tail`` is non-empty when the output limit was hit with input
    # still to process: the stream inflates past the budget, so stop now rather
    # than materialise any more of it.
    if len(out) > max_bytes or decompressor.unconsumed_tail:
        raise _too_large()
    try:
        out += decompressor.flush()
    except zlib.error as exc:
        raise _malformed() from exc
    if len(out) > max_bytes:
        raise _too_large()
    if not decompressor.eof or decompressor.unused_data:
        raise _malformed()
    return out


def _numpress_integer_count(raw: bytes, *, offset: int, linear: bool = False) -> int:
    """Check packed integers and, for linear, native signed-64 arithmetic.

    Reconstruct only the two predictor states, using Python integers. Counting
    valid residuals alone cannot protect the native decoder: a long stream can
    overflow its signed predictor even though every residual fits in int32.
    """
    nibble_count = (len(raw) - offset) * 2
    previous, current = struct.unpack("<II", raw[8:16]) if linear else (0, 0)
    int64_min, int64_max = -(1 << 63), (1 << 63) - 1

    def nibble_at(index: int) -> int:
        byte = raw[offset + index // 2]
        return byte >> 4 if index % 2 == 0 else byte & 0x0F

    pos = 0
    count = 0
    while pos < nibble_count:
        if pos == nibble_count - 1 and pos % 2 == 1 and nibble_at(pos) == 0:
            break
        head = nibble_at(pos)
        pos += 1
        payload_nibbles = 8 - (head if head <= 8 else head - 8)
        if pos + payload_nibbles > nibble_count:
            raise MalformedFileError("Malformed MS-Numpress integer stream.")
        if linear:
            value = (1 << 32) - (1 << (4 * payload_nibbles)) if head > 8 else 0
            for shift in range(payload_nibbles):
                value |= nibble_at(pos + shift) << (4 * shift)
            residual = value - (1 << 32) if value >= (1 << 31) else value
            delta = current - previous
            prediction = current + delta
            following = prediction + residual
            if any(
                state < int64_min or state > int64_max
                for state in (delta, prediction, following)
            ):
                raise MalformedFileError(
                    "MS-Numpress linear prediction exceeds signed 64-bit range."
                )
            previous, current = current, following
        pos += payload_nibbles
        count += 1
    return count


def _validate_numpress(raw: bytes, *, codec: str, max_bytes: int) -> int:
    """Preflight payload structure before invoking pynumpress's native decoder."""
    # Conservative per-allocation bounds for pynumpress 0.1.5's vector wrappers.
    # Check before scanning attacker-controlled integers, not after counting them.
    decoder_reserve = len(raw) * (16 if codec in {"linear", "pic"} else 4)
    if decoder_reserve > max_bytes:
        raise security.FileSizeExceededError(
            "MS-Numpress decoding exceeds the configured byte limit."
        )
    if codec == "pic":
        count = _numpress_integer_count(raw, offset=0)
    elif codec == "linear":
        if len(raw) == 8:
            count = 0
        elif len(raw) == 12:
            count = 1
        elif len(raw) >= 16:
            count = 2 + _numpress_integer_count(raw, offset=16, linear=True)
        else:
            raise MalformedFileError("Malformed MS-Numpress linear header or values.")
    else:
        if len(raw) < 8 or (len(raw) - 8) % 2:
            raise MalformedFileError("Malformed MS-Numpress SLOF payload length.")
        count = (len(raw) - 8) // 2

    if count * np.dtype(np.float64).itemsize > max_bytes:
        raise security.FileSizeExceededError(
            "MS-Numpress decoding exceeds the configured byte limit."
        )
    if codec in {"linear", "slof"} and len(raw) >= 8:
        fixed_point = struct.unpack(">d", raw[:8])[0]
        if count and (not math.isfinite(fixed_point) or fixed_point <= 0):
            raise MalformedFileError("Malformed MS-Numpress fixed-point value.")
    return count


def _decode_binary(
    text: str,
    *,
    compression: str,
    precision: str,
    max_bytes: int | None = None,
) -> np.ndarray:
    """Decode a ``<binary>`` payload into a float64 array."""
    byte_budget = (
        max_bytes
        if max_bytes is not None
        else security.DEFAULT_POLICY.max_file_size_bytes
    )
    if compression.startswith("numpress"):
        try:
            decoder = importlib.import_module("pynumpress")
        except ImportError as exc:
            raise MissingNumpressDependencyError(
                "MS-Numpress decoding requires pynumpress==0.1.5. "
                "Install the MSMCP numpress extra and retry."
            ) from exc
        if getattr(decoder, "__version__", None) != "0.1.5":
            raise MissingNumpressDependencyError(
                "MS-Numpress decoding requires the qualified pynumpress==0.1.5. "
                "Install the MSMCP numpress extra and retry."
            )
        codec = compression.removeprefix("numpress-")
        if codec == "numpress":
            codec = "linear"  # retain the internal compatibility name
        if codec.endswith("-zlib"):
            codec = codec.removesuffix("-zlib")
        clean = "".join(text.split())
        if byte_budget <= 0 or len(clean) > 4 * ((byte_budget + 2) // 3):
            raise security.FileSizeExceededError(
                "MS-Numpress encoded input exceeds the configured byte limit."
            )
        try:
            raw = base64.b64decode(clean, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise MalformedFileError(
                "mzML <binary> payload is not valid base64."
            ) from exc
        if len(raw) > byte_budget:
            raise security.FileSizeExceededError(
                "MS-Numpress encoded input exceeds the configured byte limit."
            )
        if compression.endswith("-zlib"):
            raw = _zlib_decompress_bounded(raw, byte_budget)
        count = _validate_numpress(raw, codec=codec, max_bytes=byte_budget)
        if count == 0:
            return _empty_array()
        try:
            if codec == "linear" and count == 1:
                fixed_point = struct.unpack(">d", raw[:8])[0]
                decoded = np.array([struct.unpack("<I", raw[8:12])[0] / fixed_point])
            else:
                decoded = getattr(decoder, f"decode_{codec}")(raw)
            array = np.asarray(decoded, dtype=np.float64)
        except (OverflowError, RuntimeError, TypeError, ValueError) as exc:
            raise MalformedFileError(
                "MS-Numpress decoder rejected the encoded values."
            ) from exc
        if array.ndim != 1 or array.size != count or not np.all(np.isfinite(array)):
            raise MalformedFileError("MS-Numpress decoder returned invalid values.")
        array.setflags(write=False)
        return array

    clean = "".join(text.split())
    try:
        raw = base64.b64decode(clean, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise MalformedFileError("mzML <binary> payload is not valid base64.") from exc

    if compression == "zlib":
        raw = _zlib_decompress_bounded(raw, byte_budget)

    dtype = np.dtype("<f8") if precision == "64" else np.dtype("<f4")
    if len(raw) % dtype.itemsize:
        raise MalformedFileError(
            "mzML <binary> payload length is not a multiple of the element size."
        )
    array = np.frombuffer(raw, dtype=dtype).astype(np.float64, copy=False)
    # Peaks are read-only: a decoded array is shared with every consumer of the
    # spectrum, so no caller may mutate it in place.
    array.setflags(write=False)
    return array


def _binary_array_cv_accessions(elem: ET.Element) -> set[str]:
    return {
        child.get("accession", "")
        for child in elem
        if _local(child.tag) == "cvParam" and child.get("accession")
    }


def _empty_array() -> np.ndarray:
    """A zero-length, read-only float64 array — a spectrum with no peaks."""
    array = np.empty(0, dtype=np.float64)
    array.setflags(write=False)
    return array


def _parse_binary_data_array(
    elem: ET.Element, *, declared_length: int | None, max_bytes: int | None = None
) -> tuple[np.ndarray, str] | None:
    """Decode one binary array, or return ``None`` for an array MSMCP ignores.

    mzML allows any number of ``binaryDataArray`` elements per spectrum, each
    typed by its cvParams, and producers routinely place arrays beside m/z and
    intensity: ion mobility (``MS:1002816``/``MS:1003154``, standard in timsTOF,
    DTIMS and FAIMS exports), charge state (``MS:1000516``) and signal-to-noise
    (``MS:1000517``).  Those arrays are conforming and unused here, so they are
    returned as ``None`` and skipped; refusing them would reject a valid
    acquisition outright.  Only a single array that claims *both* roles is
    malformed.  Skipping is a compatibility decision, not a scientific one: its
    values are never read, so it is appropriate only when the retained peaks do
    not depend on them (see the module docstring).

    Otherwise the array is decoded, treating an empty payload as "no peaks".
    A zero-length ``binaryDataArray`` is legal mzML and means exactly that: the
    spectrum has no peaks.  Real acquisitions are full of them — an MS1 with
    nothing above threshold, an MS2 whose fragments were all below it.  A
    producer writes one either as a self-closing ``<binary/>``, which
    ElementTree reports as ``text is None``, or by omitting ``<binary>``
    entirely, which the schema permits (``minOccurs="0"``).

    Emptiness and corruption are told apart by the spectrum's declared
    ``defaultArrayLength``: an *empty* payload, or a payload that decodes to no
    values, in a spectrum that declares peaks is still an error, on the same
    principle as an MSP ``Num Peaks`` header that disagrees with the peak lines
    beneath it.  This includes a Numpress stream truncated to its header.

    The decoded length *is* compared against the declaration, by
    :func:`iter_spectra` rather than here, and it is **reported rather than
    raised** — see that function for why the two cases are treated differently.
    """
    accessions = _binary_array_cv_accessions(elem)

    is_mz = _ACC_MZ_ARRAY in accessions
    is_intensity = _ACC_INTENSITY_ARRAY in accessions
    if is_mz and is_intensity:
        raise MalformedFileError(
            "A binaryDataArray declares both an m/z and an intensity array."
        )
    if not is_mz and not is_intensity:
        return None
    kind = "mz" if is_mz else "intensity"

    if {_ACC_32BIT_FLOAT, _ACC_64BIT_FLOAT} <= accessions:
        raise MalformedFileError("A binaryDataArray has conflicting float precisions.")
    if _ACC_64BIT_FLOAT in accessions:
        precision = "64"
    elif _ACC_32BIT_FLOAT in accessions:
        precision = "32"
    else:
        precision = "64"  # common default when a producer omits the cvParam

    numpress_accessions = accessions & _NUMPRESS_ACCESSIONS
    if len(numpress_accessions) > 1:
        raise MalformedFileError(
            "A binaryDataArray has conflicting MS-Numpress codecs."
        )
    if _ACC_NO_COMPRESSION in accessions and (
        numpress_accessions or _ACC_ZLIB_COMPRESSION in accessions
    ):
        raise MalformedFileError("A binaryDataArray has conflicting compression terms.")
    if numpress_accessions:
        codec, with_zlib = _NUMPRESS_CODECS[next(iter(numpress_accessions))]
        with_zlib = with_zlib or _ACC_ZLIB_COMPRESSION in accessions
        compression = f"numpress-{codec}" + ("-zlib" if with_zlib else "")
    elif _ACC_ZLIB_COMPRESSION in accessions:
        compression = "zlib"
    else:
        compression = "none"

    binary = _child(elem, "binary")
    payload = None if binary is None else binary.text
    if payload is None or not payload.strip():
        if declared_length:
            raise MalformedFileError(
                f"A spectrum declares {declared_length} peaks but its {kind} "
                f"array carries no <binary> payload."
            )
        return _empty_array(), kind

    decoded = _decode_binary(
        payload,
        compression=compression,
        precision=precision,
        max_bytes=max_bytes,
    )
    if declared_length and decoded.size == 0:
        raise MalformedFileError(
            f"A spectrum declares {declared_length} peaks but its {kind} "
            "array decodes to no values."
        )
    return decoded, kind


def _extract_scan_start_time(elem: ET.Element) -> _ScanStartTime | None:
    for scan in elem:
        if _local(scan.tag) != "scan":
            continue
        for cv in scan:
            if (
                _local(cv.tag) == "cvParam"
                and cv.get("accession") == _ACC_SCAN_START_TIME
            ):
                value = _to_float_or_none(cv.get("value"))
                if value is None or not math.isfinite(value):
                    raise MalformedFileError(
                        "Scan start time must have a finite numeric value."
                    )
                accession = cv.get("unitAccession")
                name = cv.get("unitName")
                if accession:
                    unit = _SCAN_TIME_UNITS.get(accession)
                    if unit is None:
                        raise MalformedFileError(
                            f"Unsupported scan start time unit accession {accession!r}."
                        )
                elif name:
                    unit = _SCAN_TIME_UNIT_NAMES.get(name.strip().lower())
                    if unit is None:
                        raise MalformedFileError(
                            f"Unsupported scan start time unit name {name!r}."
                        )
                else:
                    raise MalformedFileError("Scan start time has no unit.")

                if name:
                    named_unit = _SCAN_TIME_UNIT_NAMES.get(name.strip().lower())
                    if named_unit is None:
                        raise MalformedFileError(
                            f"Unsupported scan start time unit name {name!r}."
                        )
                    if named_unit != unit:
                        raise MalformedFileError(
                            "Scan start time unit accession and name conflict."
                        )

                minutes = value / 60.0 if unit == "second" else value
                return _ScanStartTime(minutes, value, accession, name)
    return None


def _extract_selected_ion(elem: ET.Element) -> tuple[float | None, int | None]:
    """Return the selected-ion m/z and charge magnitude, when declared."""
    for precursor in elem:
        if _local(precursor.tag) != "precursor":
            continue
        for selected_ion_list in precursor:
            if _local(selected_ion_list.tag) != "selectedIonList":
                continue
            for selected_ion in selected_ion_list:
                if _local(selected_ion.tag) != "selectedIon":
                    continue
                mz: float | None = None
                charge: int | None = None
                for cv in selected_ion:
                    if _local(cv.tag) != "cvParam":
                        continue
                    if cv.get("accession") == _ACC_SELECTED_ION_MZ:
                        mz = _declared_mz(cv.get("value"))
                    elif cv.get("accession") == _ACC_CHARGE_STATE:
                        raw_charge = _to_int_or_none(cv.get("value"))
                        if raw_charge is not None:
                            charge = abs(raw_charge)
                if mz is not None or charge is not None:
                    return mz, charge
    return None, None


def _extract_isolation_window(elem: ET.Element) -> float | None:
    """Return the stated isolation-window width (m/z), or ``None``."""
    for precursor in elem:
        if _local(precursor.tag) != "precursor":
            continue
        for window in precursor:
            if _local(window.tag) != "isolationWindow":
                continue
            lower: float | None = None
            upper: float | None = None
            for cv in window:
                if _local(cv.tag) != "cvParam":
                    continue
                if cv.get("accession") == _ACC_ISOLATION_WINDOW_LOWER:
                    lower = _to_float_or_none(cv.get("value"))
                elif cv.get("accession") == _ACC_ISOLATION_WINDOW_UPPER:
                    upper = _to_float_or_none(cv.get("value"))
            if lower is not None and upper is not None:
                width = lower + upper
                return width if math.isfinite(width) and width > 0.0 else None
    return None


def _extract_precursor_mz(elem: ET.Element) -> float | None:
    for precursor in elem:
        if _local(precursor.tag) != "precursor":
            continue
        for selected_ion_list in precursor:
            if _local(selected_ion_list.tag) != "selectedIonList":
                continue
            for selected_ion in selected_ion_list:
                if _local(selected_ion.tag) != "selectedIon":
                    continue
                for cv in selected_ion:
                    if (
                        _local(cv.tag) == "cvParam"
                        and cv.get("accession") == _ACC_SELECTED_ION_MZ
                    ):
                        return _declared_mz(cv.get("value"))
    return None


def _parse_spectrum(elem: ET.Element, *, max_bytes: int | None = None) -> Spectrum:
    index = _to_int_or_none(elem.get("index"))
    ms_level: int | None = None
    retention_time: float | None = None
    scan_time: _ScanStartTime | None = None
    precursor_mz: float | None = None
    precursor_charge: int | None = None
    isolation_window: float | None = None
    polarity: str | None = None
    representations: set[str] = set()

    for child in elem:
        tag = _local(child.tag)
        if tag == "cvParam" and child.get("accession") == _ACC_MS_LEVEL:
            ms_level = _to_int_or_none(child.get("value"))
        elif tag == "cvParam" and child.get("accession") == _ACC_POSITIVE_SCAN:
            polarity = "positive"
        elif tag == "cvParam" and child.get("accession") == _ACC_NEGATIVE_SCAN:
            polarity = "negative"
        elif tag == "cvParam" and child.get("accession") == _ACC_CENTROID_SPECTRUM:
            representations.add("centroid")
        elif tag == "cvParam" and child.get("accession") == _ACC_PROFILE_SPECTRUM:
            representations.add("profile")
        elif tag == "scanList":
            scan_time = _extract_scan_start_time(child)
            retention_time = scan_time.minutes if scan_time is not None else None
        elif tag == "precursorList":
            precursor_mz, precursor_charge = _extract_selected_ion(child)
            if precursor_mz is None:
                precursor_mz = _extract_precursor_mz(child)
            isolation_window = _extract_isolation_window(child)

    binary_data_array_list = _child(elem, "binaryDataArrayList")
    if binary_data_array_list is None:
        raise MalformedFileError("A spectrum is missing its binaryDataArrayList.")

    declared_length = _to_int_or_none(elem.get("defaultArrayLength"))
    mz: np.ndarray | None = None
    intensity: np.ndarray | None = None
    for binary_data_array in binary_data_array_list:
        if _local(binary_data_array.tag) != "binaryDataArray":
            continue
        parsed = _parse_binary_data_array(
            binary_data_array,
            declared_length=declared_length,
            max_bytes=max_bytes,
        )
        if parsed is None:
            # A conforming per-peak array MSMCP does not score (ion mobility,
            # charge state, signal-to-noise, ...): skip it, do not refuse.
            continue
        arr, kind = parsed
        if kind == "mz":
            if mz is not None:
                raise MalformedFileError("A spectrum has duplicate m/z binary arrays.")
            mz = arr
        elif kind == "intensity":
            if intensity is not None:
                raise MalformedFileError(
                    "A spectrum has duplicate intensity binary arrays."
                )
            intensity = arr

    if mz is None or intensity is None:
        raise MalformedFileError(
            "A spectrum is missing an m/z or intensity binary array."
        )
    if mz.size != intensity.size:
        raise MalformedFileError(
            f"Spectrum m/z and intensity arrays have different lengths "
            f"({mz.size} and {intensity.size})."
        )

    return Spectrum(
        index=index,
        native_id=elem.get("id"),
        source_warnings=("declared_array_length_mismatch",)
        if declared_length is not None
        and (mz.size != declared_length or intensity.size != declared_length)
        else (),
        ms_level=ms_level,
        retention_time=retention_time,
        precursor_mz=precursor_mz,
        mz=mz,
        intensity=intensity,
        polarity=polarity,
        charge=precursor_charge,
        isolation_window=isolation_window,
        retention_time_source_value=(
            scan_time.source_value if scan_time is not None else None
        ),
        retention_time_source_unit_accession=(
            scan_time.source_unit_accession if scan_time is not None else None
        ),
        retention_time_source_unit_name=(
            scan_time.source_unit_name if scan_time is not None else None
        ),
        representation=next(iter(representations))
        if len(representations) == 1
        else None,
    )


# ---------------------------------------------------------------------------
# Public iteration / counting
# ---------------------------------------------------------------------------
def iter_spectra(
    path: str | Path, policy: SecurityPolicy | None = None
) -> Iterator[Spectrum]:
    """Stream spectra from *path*, one at a time.

    Unequal decoded m/z and intensity arrays are refused. A spectrum whose
    paired arrays do not supply the ``defaultArrayLength`` it declares is
    **reported, not refused**: the decoded spectrum is yielded as it is, and
    one warning names the count once the file has been read through.
    Refusing the file would make a released server reject data it accepts today
    on the strength of a writer's bookkeeping, while the decoded arrays are what
    every downstream tool actually uses.  The warning is what makes the
    inconsistency visible without the breakage.

    The warning is aggregated deliberately.  A writer whose lengths are off is
    off for every spectrum it writes, and a per-spectrum line would bury the
    signal under thousands of copies of itself.
    """
    resolved = Path(path)
    effective = policy if policy is not None else security.DEFAULT_POLICY
    handle = _open_binary(resolved, effective.max_file_size_bytes)
    mismatched_spectra = 0
    try:
        with security.malformed_stream_errors(resolved):
            acquisition = AcquisitionReader()
            for event, elem in ET.iterparse(handle, events=("start", "end")):
                acquisition.header(event, elem)
                if event == "end" and _local(elem.tag) == "spectrum":
                    try:
                        declared = _to_int_or_none(elem.get("defaultArrayLength"))
                        spectrum = _parse_spectrum(
                            elem, max_bytes=effective.max_file_size_bytes
                        )
                        if declared is not None and (
                            spectrum.mz.size != declared
                            or spectrum.intensity.size != declared
                        ):
                            mismatched_spectra += 1
                        yield replace(spectrum, acquisition=acquisition.spectrum(elem))
                    except MalformedFileError as exc:
                        scan_id = elem.get("id") or f"index={elem.get('index', '?')}"
                        raise MalformedFileError(
                            f"{resolved} spectrum {scan_id}: {exc}"
                        ) from exc
                    finally:
                        elem.clear()
            if mismatched_spectra:
                logger.warning(
                    "%s: %d spectrum/spectra declare a peak count their binary arrays "
                    "do not supply; they were read as decoded and nothing was refused.",
                    resolved,
                    mismatched_spectra,
                )
    except ET.ParseError as exc:
        raise MalformedFileError(f"Malformed mzML: {exc}") from exc
    finally:
        handle.close()


def declared_spectrum_count(path: str | Path) -> int:
    """Return the ``spectrumList/@count`` declared in *path*."""
    resolved = Path(path)
    handle = _open_binary(resolved)
    try:
        with security.malformed_stream_errors(resolved):
            for event, elem in ET.iterparse(handle, events=("start",)):
                if event == "start" and _local(elem.tag) == "spectrumList":
                    raw = elem.get("count")
                    if raw is None:
                        return 0
                    try:
                        return int(raw)
                    except ValueError as exc:
                        raise MalformedFileError(
                            "spectrumList/@count is not an integer."
                        ) from exc
            raise MalformedFileError("The file contains no spectrumList element.")
    except ET.ParseError as exc:
        raise MalformedFileError(f"Malformed mzML: {exc}") from exc
    finally:
        handle.close()
