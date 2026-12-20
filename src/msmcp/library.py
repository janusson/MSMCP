"""Real spectral-library readers, confined by the acquisition security boundary.

``search_library`` used to treat its ``database_file`` as a seed for a
synthetic in-memory library, so a path was never resolved and nothing validated
it.  This module is the missing other half: it reads a spectral library that the
user already has on disk, in a format they already have it in.

The readers include **MSP / NIST-style text**, the interchange format most
commercial and public libraries ship as; MGF; and a read-only SQLite peak store.
The readers are deliberately strict: a peak line that does not parse raises
:class:`~msmcp.errors.MalformedFileError` rather than being skipped, a
``Num Peaks`` header that disagrees with the peak lines read is an error, and a
peak outside the scoring domain (non-finite or non-positive m/z, non-finite or
negative intensity) is refused with the record named, because silently
dropping, repairing or inventing peaks would change the science.  Acquisitions
are not read through this module, so that strictness does not extend to them:
ingestion still preserves what an acquisition file declares.

Every path crosses the same :class:`~msmcp.security.SecurityPolicy` as
acquisitions — allowed root (symlinks resolved), file-size limit — and is opened
read-only. Text readers use mode ``"rb"``; the SQLite reader uses a read-only,
immutable URI and rejects SQLite sidecars. The reader never needs, or takes,
write access to a library file. That is the security criterion the audit
attaches to this item: the moment a provider opens ``database_file``, an
unvalidated path would be arbitrary file read from an MCP tool.

The provider shape mirrors :class:`~msmcp.models.embeddings.SpectralEmbedder`
and :class:`~msmcp.execution.executor.JobExecutor` — the third use of the same
pattern — so the scan is written against :class:`LibraryProvider` and additional
readers can be added without touching the search pipeline.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
from abc import ABC, abstractmethod
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType
from typing import Final, cast

from msmcp import security
from msmcp.errors import (
    MalformedFileError,
    UnsupportedFormatError,
)
from msmcp.mgf import _iter_spectra_with_fields as iter_mgf_spectra_with_fields
from msmcp.provenance import file_digest
from msmcp.security import SecurityPolicy, resolve_path, validate_file_size

__all__ = [
    "MGF_SUFFIXES",
    "MSP_SUFFIXES",
    "SQLITE_SUFFIXES",
    "LibraryInfo",
    "LibraryProvider",
    "LibrarySpectrum",
    "MGFLibraryProvider",
    "MSPLibraryProvider",
    "SQLiteLibraryProvider",
    "get_library_provider",
    "is_supported_library_path",
    "resolve_library_path",
]

MGF_SUFFIXES: Final[tuple[str, ...]] = (".mgf", ".mgf.gz")
"""File suffixes read as MGF (Mascot Generic Format) libraries."""

MSP_SUFFIXES: Final[tuple[str, ...]] = (".msp", ".msp.gz")
"""File suffixes read as MSP / NIST-style text libraries."""

SQLITE_SUFFIXES: Final[tuple[str, ...]] = (".sqlite", ".db")
"""File suffixes read as SQLite peak store libraries."""

# A header line is ``Key: value`` where the key starts with a letter and may
# contain spaces (``Num Peaks``), underscores (``Precursor_mz``) or a hash
# (``DB#``).  A peak line never matches: it begins with a digit, sign or dot.
_HEADER_RE: Final[re.Pattern[str]] = re.compile(
    r"^([A-Za-z][A-Za-z0-9 _#/.\-]*):\s?(.*)$"
)
_QUOTED_RE: Final[re.Pattern[str]] = re.compile(r'"[^"]*"')

# Normalised (letters/digits only, uppercased) header keys the reader interprets.
#
# They are ordered tuples, never sets: a record may state the same field under
# two spellings (``Name:`` and ``Compound:``), and the first match wins.  Set
# iteration is hash-ordered, so a set here would make the parsed value depend on
# the process's ``PYTHONHASHSEED`` - the same library would report a different
# compound name, formula or ion mode from one run to the next.  The order below
# is the documented precedence.
_NAME_KEYS: Final[tuple[str, ...]] = ("NAME", "COMPOUND")
_FORMULA_KEYS: Final[tuple[str, ...]] = ("FORMULA", "MF", "MOLFORMULA")
_PRECURSOR_KEYS: Final[tuple[str, ...]] = ("PRECURSORMZ", "PMZ")
_NUM_PEAKS_KEYS: Final[tuple[str, ...]] = ("NUMPEAKS",)
_ION_MODE_KEYS: Final[tuple[str, ...]] = (
    "IONMODE",
    "IONIZATIONMODE",
    "POLARITY",
)


_NON_KEY_CHARACTERS: Final[re.Pattern[str]] = re.compile(r"[^A-Z0-9]")
_KEY_CACHE_MAX_CHARS: Final[int] = 128


@lru_cache(maxsize=512)
def _normalise_cached_key(raw: str) -> str:
    """Collapse a short, repeated header key to ``[A-Z0-9]``."""
    return _NON_KEY_CHARACTERS.sub("", raw.upper())


def _normalise_key(raw: str) -> str:
    """Collapse a header key to ``[A-Z0-9]`` so spellings agree.

    Header keys repeat for every record, and resolving one record's metadata
    normalises them across several field tables, so short keys are memoised
    behind a bounded cache.  Long keys bypass the cache so a pathological file
    cannot pin large strings in process memory.
    """
    if len(raw) <= _KEY_CACHE_MAX_CHARS:
        return _normalise_cached_key(raw)
    return _NON_KEY_CHARACTERS.sub("", raw.upper())


def _to_float_or_none(raw: str | None) -> float | None:
    """Parse *raw* as a float, or return ``None`` when it is absent/invalid."""
    if raw is None:
        return None
    try:
        return float(raw.strip())
    except (TypeError, ValueError):
        return None


def _polarity_from_ion_mode(raw: str | None) -> str | None:
    """Map an MSP ``Ion_mode`` value to ``"positive"/"negative"``, else None.

    Libraries spell the field ``Ion_mode: P``/``N`` (GNPS/NIST) or
    ``Positive``/``Negative``; anything unrecognised is left ``None`` so the
    search never filters or flags on a polarity the file did not state.
    """
    if raw is None:
        return None
    token = raw.strip().upper()
    if token in ("P", "POS", "POSITIVE", "+"):
        return "positive"
    if token in ("N", "NEG", "NEGATIVE", "-"):
        return "negative"
    return None


# ---------------------------------------------------------------------------
# Value objects
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class LibrarySpectrum:
    """One library entry: a compound name plus a peak list.

    ``peaks`` is a tuple of ``(m/z, intensity)`` float pairs — the exact value
    the scorer consumes — so a library spectrum never needs a second
    representation.  ``polarity`` models the ``Ion_mode`` field the search
    reports on (``"positive"``/``"negative"``, or ``None`` when the record does
    not state one).  Metadata MSMCP still does not model (collision energy,
    InChIKey, ...) is preserved verbatim in :attr:`metadata` rather than dropped,
    so a later reader can use it without a re-parse.
    """

    index: int
    compound_name: str
    precursor_mz: float | None
    formula: str | None
    peaks: tuple[tuple[float, float], ...]
    polarity: str | None = None
    metadata: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class LibraryInfo:
    """What a provider can say about a library without returning its spectra.

    ``n_spectra`` is the number of spectra that will actually be searched, and
    ``n_records_without_peaks`` counts the records the reader skipped because
    they hold no peaks at all.  Both are reported: a reader that drops records
    without saying how many is as untrustworthy as one that refuses to read the
    file.
    """

    path: str
    name: str
    format: str
    version: str | None
    n_spectra: int
    digest: str | None
    size_bytes: int | None
    n_records_without_peaks: int = 0
    n_repeated_declarations: int = 0


@dataclass(slots=True)
class MSPParseStats:
    """Counters the MSP reader fills in while it streams a library."""

    spectra: int = 0
    records_without_peaks: int = 0
    repeated_declarations: int = 0
    """Header keys declared again within one record; the later value is kept."""


# ---------------------------------------------------------------------------
# The provider interface
# ---------------------------------------------------------------------------
class LibraryProvider(ABC):
    """A spectral library addressable one chunk of spectra at a time.

    The library file is supplied already validated by
    :func:`resolve_library_path`; a provider only ever reads it.
    """

    format: str = "unknown"

    def __init__(self, path: Path, *, max_file_size_bytes: int | None = None) -> None:
        self._path = path
        self._max_file_size_bytes = max_file_size_bytes

    @property
    def path(self) -> Path:
        """The validated, symlink-resolved library file."""
        return self._path

    def _digest(self) -> str | None:
        """Hash the complete validated library within the policy size ceiling.

        Library provenance requires a complete digest.  The general provenance
        helper keeps a 64 MiB cap for cheap metadata records; a library has
        already been validated against its policy's size ceiling, so that
        ceiling is the bound here and a library up to it still gets a SHA-256.
        """
        if self._max_file_size_bytes is None:
            return file_digest(self._path)
        return file_digest(self._path, limit_bytes=self._max_file_size_bytes)

    @abstractmethod
    def describe(self) -> LibraryInfo:
        """Return this library's identity and size."""

    @abstractmethod
    def iter_spectra(self, chunk_size: int = 2000) -> Iterator[list[LibrarySpectrum]]:
        """Stream spectra in chunks; each provider may be iterated repeatedly."""

    def validate(self) -> None:
        """Prove the library opens and parses, using a bounded prefix.

        Reads the first record through the same parser the scan uses, so a file
        that is not the format its suffix claims — or whose first record is
        corrupt — fails **before** a search is dispatched, exactly as a
        malformed query spectrum does on the query path.  An empty library is
        legal and passes: it is searched, finds nothing, and says so.

        Only the first record is read, so corruption that begins further into
        the file cannot be caught here without reading all of it; that case
        surfaces as a failed job carrying the parser's traceback, which the
        poller reports.
        """
        for _chunk in self.iter_spectra(1):
            return


# ---------------------------------------------------------------------------
# Peak domain shared by every library reader
# ---------------------------------------------------------------------------
def _require_scorable_peaks(peaks: Iterable[Sequence[float]], where: str) -> None:
    """Refuse library peaks the scoring domain does not admit, naming *where*.

    A library record feeds a cosine scorer directly, and every scorer requires
    finite positive m/z values with finite non-negative intensities
    (:func:`msmcp.models.scoring._validate_peak_list`).  The query half of the
    pipeline is refused at exactly that boundary before a job is dispatched;
    a library record must be refused where it is read, so the failure names the
    record that is unusable instead of aborting the dispatched scan with
    ``ValueError: reference peak [0] has non-finite intensity`` — an internal
    fault that identifies neither the library nor the record.

    The check is on the *library* boundary only.  Acquisition ingestion keeps
    preserving the arrays a file actually contains, because QC reports
    non-finite and negative intensities rather than presenting a cleaned-up
    file, so the text parsers themselves stay permissive.
    """
    for position, peak in enumerate(peaks, start=1):
        try:
            mz, intensity = float(peak[0]), float(peak[1])
        except (TypeError, ValueError, IndexError) as exc:
            # The declared type is not a guarantee here: a SQLite ``REAL``
            # column is nullable, so a NULL arrives as ``None``.
            raise MalformedFileError(
                f"{where}, peak {position}, is not a numeric "
                f"(m/z, intensity) pair: {peak!r}"
            ) from exc
        if not math.isfinite(mz) or mz <= 0.0:
            raise MalformedFileError(
                f"{where}, peak {position}, has a non-positive or non-finite "
                f"m/z: {mz!r}"
            )
        if not math.isfinite(intensity) or intensity < 0.0:
            raise MalformedFileError(
                f"{where}, peak {position}, has a negative or non-finite "
                f"intensity: {intensity!r}"
            )


# ---------------------------------------------------------------------------
# MSP / NIST-style text
# ---------------------------------------------------------------------------
def _parse_peak_line(line: str, line_number: int) -> list[tuple[float, float]]:
    """Parse one MSP peak line into one or more ``(m/z, intensity)`` pairs.

    Three spellings occur in libraries in the wild, and all three are read:

    ``110.0713 40.0``
        one whitespace-separated pair per line — the ordinary form;
    ``110.0713 40.0; 120.0808 100.0``
        several ``;``-separated pairs on one line;
    ``110.0713:40.0 120.0808:100.0``
        several ``m/z:intensity`` pairs separated by whitespace — the GMD/Golm
        GC-MS exports write this, and they are shipped in the Fiehn/Golm
        libraries as ``GMD_20111121_*_MSP.msp``.

    A group that mixes the spellings is not guessed at: the colon form is
    recognised only when *every* field carries a colon, and the whitespace form
    only when there are exactly two fields.  Anything else raises, so a line is
    never reinterpreted as something shorter than what it actually says.  An
    optional trailing annotation in double quotes is ignored, and a group that
    does not yield two numeric fields is a malformed line, not a peak to skip.
    A pair that parses but is not a usable peak — a non-finite or non-positive
    m/z, a non-finite or negative intensity — is refused by
    :func:`_require_scorable_peaks` with the line number.
    """
    cleaned = _QUOTED_RE.sub(" ", line)
    pairs: list[tuple[float, float]] = []
    for group in cleaned.split(";"):
        if not group.strip():
            continue
        parts = group.split()
        colon_fields = sum(1 for part in parts if ":" in part)
        if colon_fields:
            if colon_fields != len(parts):
                raise MalformedFileError(
                    f"MSP peak line {line_number} mixes the '<m/z> <intensity>' and "
                    f"'<m/z>:<intensity>' spellings: {line!r}"
                )
            for part in parts:
                mz_raw, _, intensity_raw = part.partition(":")
                pairs.append(_pair(mz_raw, intensity_raw, line, line_number))
            continue
        # The whitespace form carries exactly one pair per group.  A longer
        # group is not read as the first two fields and the rest discarded:
        # dropping peaks without saying so is the failure this reader exists to
        # avoid, and the strict `Num Peaks` check only catches it by accident.
        if len(parts) != 2:
            raise MalformedFileError(
                f"MSP peak line {line_number} is not '<m/z> <intensity>': {line!r}"
            )
        pairs.append(_pair(parts[0], parts[1], line, line_number))
    _require_scorable_peaks(pairs, f"MSP peak line {line_number}")
    return pairs


def _pair(
    mz_raw: str, intensity_raw: str, line: str, line_number: int
) -> tuple[float, float]:
    """Parse one ``m/z`` / ``intensity`` field pair, refusing non-numeric input."""
    try:
        return float(mz_raw), float(intensity_raw)
    except ValueError as exc:
        raise MalformedFileError(
            f"MSP peak line {line_number} has a non-numeric value: {line!r}"
        ) from exc


# ---------------------------------------------------------------------------
# Declared-value resolution (#125)
# ---------------------------------------------------------------------------
# A record may declare one field under several spellings (``Formula:`` and
# ``MF:``), or repeat a key.  Every declaration stays in ``metadata``.  What those
# declarations establish is decided here, one order-independent rule per field:
#
#   absent      no declaration of the field is present
#   declared    one distinct usable value
#   equivalent  several declarations that agree under the field's equivalence rule
#   ambiguous   two or more distinct usable values: no value is selected
#   invalid     declarations are present, but none is interpretable
#
# Only ``declared`` and ``equivalent`` yield a value.  An ambiguous or invalid
# field yields none, so a contradiction is never read as evidence for or against
# a compatibility gate.  The name is a display label, not a gate: an ambiguous
# name keeps a deterministic display spelling (the first in precedence order),
# and every spelling stays in ``metadata``.

ELEMENT_SYMBOLS: Final[frozenset[str]] = frozenset(
    [
        "H",
        "He",
        "Li",
        "Be",
        "B",
        "C",
        "N",
        "O",
        "F",
        "Ne",
        "Na",
        "Mg",
        "Al",
        "Si",
        "P",
        "S",
        "Cl",
        "Ar",
        "K",
        "Ca",
        "Sc",
        "Ti",
        "V",
        "Cr",
        "Mn",
        "Fe",
        "Co",
        "Ni",
        "Cu",
        "Zn",
        "Ga",
        "Ge",
        "As",
        "Se",
        "Br",
        "Kr",
        "Rb",
        "Sr",
        "Y",
        "Zr",
        "Nb",
        "Mo",
        "Tc",
        "Ru",
        "Rh",
        "Pd",
        "Ag",
        "Cd",
        "In",
        "Sn",
        "Sb",
        "Te",
        "I",
        "Xe",
        "Cs",
        "Ba",
        "La",
        "Ce",
        "Pr",
        "Nd",
        "Pm",
        "Sm",
        "Eu",
        "Gd",
        "Tb",
        "Dy",
        "Ho",
        "Er",
        "Tm",
        "Yb",
        "Lu",
        "Hf",
        "Ta",
        "W",
        "Re",
        "Os",
        "Ir",
        "Pt",
        "Au",
        "Hg",
        "Tl",
        "Pb",
        "Bi",
        "Po",
        "At",
        "Rn",
        "Fr",
        "Ra",
        "Ac",
        "Th",
        "Pa",
        "U",
        "Np",
        "Pu",
        "Am",
        "Cm",
        "Bk",
        "Cf",
        "Es",
        "Fm",
        "Md",
        "No",
        "Lr",
        "Rf",
        "Db",
        "Sg",
        "Bh",
        "Hs",
        "Mt",
        "Ds",
        "Rg",
        "Cn",
        "Nh",
        "Fl",
        "Mc",
        "Lv",
        "Ts",
        "Og",
    ]
)
_CHARGE_KEYS: Final[tuple[str, ...]] = ("CHARGE", "PRECURSORCHARGE", "IONCHARGE", "Z")
_ADDUCT_KEYS: Final[tuple[str, ...]] = (
    "ADDUCT",
    "PRECURSORTYPE",
    "PRECURSORIONTYPE",
    "IONTYPE",
)
_DECLARATION_FIELDS: Final[tuple[tuple[str, ...], ...]] = (
    _NAME_KEYS,
    _FORMULA_KEYS,
    _PRECURSOR_KEYS,
    _ION_MODE_KEYS,
    _CHARGE_KEYS,
    _ADDUCT_KEYS,
)
_KEY_OWNERS: Final[dict[str, tuple[str, ...]]] = {
    key: keys for keys in _DECLARATION_FIELDS for key in keys
}
_FORMULA_SYNTAX: Final = re.compile(r"(?:[A-Z][a-z]?\d*)+")
_FORMULA_TERM: Final = re.compile(r"([A-Z][a-z]?)(\d*)")
_SIGNED_CHARGE: Final = re.compile(r"([+-]?)(\d+)([+-]?)")
_USABLE_STATUSES: Final[frozenset[str]] = frozenset({"declared", "equivalent"})


@dataclass(frozen=True, slots=True)
class Resolution:
    """What the declarations of one field establish.

    ``value`` is set only for ``declared`` and ``equivalent``.  ``declarations``
    keeps every ``(key, raw value)`` pair in source order.  ``unusable`` counts
    declarations that were present but not interpretable, whatever the status.
    """

    status: str
    value: str | float | int | None
    declarations: tuple[tuple[str, str], ...] = ()
    unusable: int = 0


def _precedence(
    declarations: tuple[tuple[str, str], ...], keys: tuple[str, ...]
) -> str:
    """The raw value of the declaration whose key ranks highest in *keys*."""
    return min(declarations, key=lambda kv: keys.index(_normalise_key(kv[0])))[1]


def _parse_formula(raw: str) -> tuple[tuple[str, int], ...] | None:
    """Element counts of a plain formula, or ``None`` if it is not one.

    Only plain element-count syntax is interpreted.  Isotope labels, charges,
    parentheses, hydrates, zero counts and unknown symbols are not, because
    collapsing them would invent a chemical identity.
    """
    compact = "".join(raw.split())
    if _FORMULA_SYNTAX.fullmatch(compact) is None:
        return None
    counts: dict[str, int] = {}
    for symbol, digits in _FORMULA_TERM.findall(compact):
        if symbol not in ELEMENT_SYMBOLS:
            return None
        count = int(digits) if digits else 1
        if count == 0:
            return None
        counts[symbol] = counts.get(symbol, 0) + count
    return tuple(sorted(counts.items()))


def _parse_signed_charge(raw: str) -> int | None:
    """A signed charge such as ``2+``, ``+2``, ``-2`` or ``2``; ``None`` if invalid."""
    match = _SIGNED_CHARGE.fullmatch("".join(raw.split()))
    if match is None:
        return None
    lead, digits, trail = match.groups()
    if (lead and trail) or int(digits) == 0:
        return None
    magnitude = int(digits)
    return -magnitude if "-" in (lead, trail) else magnitude


def _resolve_name(decls: tuple[tuple[str, str], ...]) -> Resolution:
    if not decls:
        return Resolution("absent", None)
    spellings = {" ".join(raw.casefold().split()) for _, raw in decls}
    display = _precedence(decls, _NAME_KEYS)
    if len(spellings) > 1:
        return Resolution("ambiguous", display, decls)
    return Resolution("declared" if len(decls) == 1 else "equivalent", display, decls)


def _resolve_formula(decls: tuple[tuple[str, str], ...]) -> Resolution:
    if not decls:
        return Resolution("absent", None)
    identities: set[tuple[str, object]] = set()
    unusable = 0
    for _, raw in decls:
        counts = _parse_formula(raw)
        if counts is None:
            unusable += 1
            identities.add(("raw", "".join(raw.split())))
        else:
            identities.add(("counts", counts))
    if len(identities) > 1:
        return Resolution("ambiguous", None, decls, unusable)
    if unusable == len(decls):
        return Resolution("invalid", None, decls, unusable)
    status = "declared" if len(decls) - unusable == 1 else "equivalent"
    return Resolution(status, _precedence(decls, _FORMULA_KEYS), decls, unusable)


def _resolve_polarity(decls: tuple[tuple[str, str], ...]) -> Resolution:
    if not decls:
        return Resolution("absent", None)
    usable = {_polarity_from_ion_mode(raw) for _, raw in decls} - {None}
    unusable = sum(1 for _, raw in decls if _polarity_from_ion_mode(raw) is None)
    if not usable:
        return Resolution("invalid", None, decls, unusable)
    if len(usable) > 1:
        return Resolution("ambiguous", None, decls, unusable)
    status = "declared" if len(decls) - unusable == 1 else "equivalent"
    return Resolution(status, usable.pop(), decls, unusable)


def _resolve_precursor(decls: tuple[tuple[str, str], ...]) -> Resolution:
    if not decls:
        return Resolution("absent", None)
    numbers: list[float] = []
    unusable = 0
    for _, raw in decls:
        number = _to_float_or_none(raw)
        if number is None or not math.isfinite(number) or number <= 0.0:
            unusable += 1
        else:
            numbers.append(number)
    if not numbers:
        return Resolution("invalid", None, decls, unusable)
    if len(set(numbers)) > 1:
        return Resolution("ambiguous", None, decls, unusable)
    status = "declared" if len(decls) - unusable == 1 else "equivalent"
    return Resolution(status, numbers[0], decls, unusable)


def _resolve_charge(decls: tuple[tuple[str, str], ...]) -> Resolution:
    if not decls:
        return Resolution("absent", None)
    charges: list[int] = []
    unusable = 0
    for _, raw in decls:
        charge = _parse_signed_charge(raw)
        if charge is None:
            unusable += 1
        else:
            charges.append(charge)
    if not charges:
        return Resolution("invalid", None, decls, unusable)
    if len(set(charges)) > 1:
        return Resolution("ambiguous", None, decls, unusable)
    status = "declared" if len(decls) - unusable == 1 else "equivalent"
    return Resolution(status, charges[0], decls, unusable)


def _resolve_adduct(decls: tuple[tuple[str, str], ...]) -> Resolution:
    if not decls:
        return Resolution("absent", None)
    forms = {normalise_adduct(raw) for _, raw in decls} - {""}
    unusable = sum(1 for _, raw in decls if not normalise_adduct(raw))
    if not forms:
        return Resolution("invalid", None, decls, unusable)
    if len(forms) > 1:
        return Resolution("ambiguous", None, decls, unusable)
    status = "declared" if len(decls) - unusable == 1 else "equivalent"
    return Resolution(status, forms.pop(), decls, unusable)


def normalise_adduct(value: str) -> str:
    """Compare adducts without depending on spaces or bracket style."""
    return "".join(character for character in value.upper() if character.isalnum())


def resolve_declarations(metadata: Mapping[str, str]) -> dict[str, Resolution]:
    """Resolve every comparability-relevant field of one record's metadata.

    The result does not depend on the order of the metadata mapping; only the
    ``declarations`` tuples keep source order.  Metadata keys are normalised
    and grouped once per record, rather than once per field table, because the
    search scan resolves every library record.
    """
    grouped: dict[tuple[str, ...], list[tuple[str, str]]] = {
        keys: [] for keys in _DECLARATION_FIELDS
    }
    for key, value in metadata.items():
        owner = _KEY_OWNERS.get(_normalise_key(key))
        if owner is None:
            continue
        stripped = value.strip()
        if stripped:
            grouped[owner].append((key, stripped))

    return {
        "name": _resolve_name(tuple(grouped[_NAME_KEYS])),
        "formula": _resolve_formula(tuple(grouped[_FORMULA_KEYS])),
        "polarity": _resolve_polarity(tuple(grouped[_ION_MODE_KEYS])),
        "precursor_mz": _resolve_precursor(tuple(grouped[_PRECURSOR_KEYS])),
        "charge": _resolve_charge(tuple(grouped[_CHARGE_KEYS])),
        "adduct": _resolve_adduct(tuple(grouped[_ADDUCT_KEYS])),
    }


def usable_value(resolution: Resolution) -> str | float | int | None:
    """The value a resolution may supply to a scalar field, or ``None``."""
    return resolution.value if resolution.status in _USABLE_STATUSES else None


def _as_float(value: str | float | int | None) -> float | None:
    if isinstance(value, float | int) and not isinstance(value, bool):
        return float(value)
    return None


def _as_text(value: str | float | int | None) -> str | None:
    return value if isinstance(value, str) else None


def _build_spectrum(
    index: int,
    line_number: int,
    fields: dict[str, str],
    peaks: list[tuple[float, float]],
) -> LibrarySpectrum | None:
    """Turn one accumulated MSP block into a :class:`LibrarySpectrum`.

    Returns ``None`` for a record that holds no peaks — a metadata-only
    deposition, or one whose ``Num Peaks: 0`` says outright that it has none.
    These are ordinary in the public GNPS/MoNA libraries: ``GNPS-LIBRARY.msp``
    has one at record 1,242, ``GNPS-NIST14-MATCHES.msp`` at 20 and
    ``DEREPLICATOR_IDENTIFIED_LIBRARY.msp`` at 57.  An entry with a structure and
    no spectrum has nothing to match against, so it is skipped — and counted by
    the caller, because a reader that drops records silently is no better than
    one that fails outright.

    The declaration is checked *before* that decision either way, so the
    strictness that earns its keep is untouched: a ``Num Peaks`` header that
    disagrees with the peak lines read is still a
    :class:`~msmcp.errors.MalformedFileError`, including the case where it
    declares peaks and none follow.
    """
    resolved = resolve_declarations(fields)
    name = str(resolved["name"].value or "")

    declared_raw = _first(fields, _NUM_PEAKS_KEYS)
    if declared_raw is not None:
        try:
            declared = int(declared_raw.strip())
        except (TypeError, ValueError) as exc:
            raise MalformedFileError(
                f"MSP spectrum #{index} has a non-integer Num Peaks header: "
                f"{declared_raw!r}"
            ) from exc
        if declared != len(peaks):
            raise MalformedFileError(
                f"MSP spectrum #{index} ({name or '<unnamed>'}) declares "
                f"Num Peaks: {declared} but {len(peaks)} peak lines were read "
                f"(ended at line {line_number})."
            )

    if not peaks:
        return None

    return LibrarySpectrum(
        index=index,
        compound_name=name,
        precursor_mz=_as_float(usable_value(resolved["precursor_mz"])),
        formula=_as_text(usable_value(resolved["formula"])),
        peaks=tuple(peaks),
        polarity=_as_text(usable_value(resolved["polarity"])),
        metadata=MappingProxyType(dict(fields)),
    )


def _first(fields: dict[str, str], keys: tuple[str, ...]) -> str | None:
    """Return the value of the highest-precedence key that *fields* carries.

    *keys* is the precedence order (see the module-level key tables), so the
    chosen value never depends on dictionary or set iteration order.
    """
    for key in keys:
        if key in fields:
            return fields[key]
    return None


def _opens_record(
    fields: dict[str, str], peaks: list[tuple[float, float]], key: str
) -> bool:
    """Whether a name-class header line starts a new spectrum.

    A name-class key (``Name``, ``Compound``, ...) normally opens a record, and
    a blank line also separates records.  Two spellings of the name in one
    header block are aliases of one identity, so a second, *different* spelling
    inside the header (no peak lines yet, no name-class key of that spelling yet)
    belongs to the current record.  Every other case opens a new record:

    - the record already has peak lines, so it is complete;
    - the same spelling is repeated, which cannot be an alias of itself;
    - the header has no name-class key yet, so the line starts the next record
      written without a blank separator.

    Repeated non-name keys such as ``Synon`` never open a record; they are
    counted by :class:`MSPParseStats` instead.
    """
    if peaks or key in fields:
        return True
    return not any(existing in _NAME_KEYS for existing in fields)


def iter_msp_spectra(
    path: Path,
    stats: MSPParseStats | None = None,
    *,
    max_bytes: int | None = None,
) -> Iterator[LibrarySpectrum]:
    """Stream :class:`LibrarySpectrum` objects from an MSP file.

    Records are separated by a blank line, or by a name-class header line that
    cannot be an alias of the current record's header (see :func:`_opens_record`).
    A header key declared again within one record keeps its later value, and the
    repetition is counted in *stats* as ``repeated_declarations``.  The reader
    raises on any malformed peak line or mismatched ``Num Peaks`` header,
    so a corrupt record is never silently repaired; a record that holds no peaks
    at all is skipped, and counted in *stats* when one is supplied, rather than
    invented or treated as fatal.
    """
    handle = security.open_text_stream(path, max_bytes=max_bytes)
    fields: dict[str, str] = {}
    peaks: list[tuple[float, float]] = []
    have_content = False
    index = 0
    line_number = 0

    def _emit() -> Iterator[LibrarySpectrum]:
        """Build the accumulated record, yielding it only if it holds peaks."""
        spectrum = _build_spectrum(index, line_number, fields, peaks)
        if spectrum is None:
            if stats is not None:
                stats.records_without_peaks += 1
            return
        if stats is not None:
            stats.spectra += 1
        yield spectrum

    try:
        with security.malformed_stream_errors(path):
            for raw_line in handle:
                line_number += 1
                line = raw_line.strip()
                if not line:
                    if have_content:
                        yield from _emit()
                        index += 1
                        fields, peaks, have_content = {}, [], False
                    continue
                if line.startswith(("#", ";", "!")):
                    continue

                match = _HEADER_RE.match(line)
                if match is None:
                    peaks.extend(_parse_peak_line(line, line_number))
                    have_content = True
                    continue

                key = _normalise_key(match.group(1))
                if (
                    key in _NAME_KEYS
                    and have_content
                    and _opens_record(fields, peaks, key)
                ):
                    # A new record without a separating blank line.
                    yield from _emit()
                    index += 1
                    fields, peaks = {}, []
                if key in fields and stats is not None:
                    # A repeated declaration keeps the later value, as before;
                    # the count makes that loss observable.
                    stats.repeated_declarations += 1
                fields[key] = match.group(2).strip()
                have_content = True

            if have_content:
                yield from _emit()
    finally:
        handle.close()


class MSPLibraryProvider(LibraryProvider):
    """Read a spectral library stored as MSP / NIST-style text."""

    format = "MSP"

    def describe(self) -> LibraryInfo:
        """Count the library's spectra and digest the file it came from.

        The count is taken with the same reader the scan uses, so the number
        reported is the number that will actually be searched — and the records
        the reader skipped for holding no peaks are reported beside it rather
        than left unmentioned.
        """
        stats = MSPParseStats()
        for _spectrum in iter_msp_spectra(
            self._path,
            stats,
            max_bytes=self._max_file_size_bytes,
        ):
            pass
        try:
            size = self._path.stat().st_size
        except OSError:
            size = None
        return LibraryInfo(
            path=str(self._path),
            name=self._path.name,
            format=self.format,
            version="NIST/MSP text",
            n_spectra=stats.spectra,
            digest=self._digest(),
            size_bytes=size,
            n_records_without_peaks=stats.records_without_peaks,
            n_repeated_declarations=stats.repeated_declarations,
        )

    def iter_spectra(self, chunk_size: int = 2000) -> Iterator[list[LibrarySpectrum]]:
        """Yield the library's spectra in chunks of at most *chunk_size*."""
        if chunk_size < 1:
            raise ValueError(f"chunk_size must be positive, got {chunk_size!r}")
        chunk: list[LibrarySpectrum] = []
        for spectrum in iter_msp_spectra(
            self._path,
            max_bytes=self._max_file_size_bytes,
        ):
            chunk.append(spectrum)
            if len(chunk) >= chunk_size:
                yield chunk
                chunk = []
        if chunk:
            yield chunk


class MGFLibraryProvider(LibraryProvider):
    """Read a spectral library stored as MGF (Mascot Generic Format)."""

    format = "MGF"

    def describe(self) -> LibraryInfo:
        """Count the library's spectra and digest the file it came from.

        The count is taken with the same parser the scan uses, so a malformed
        block (including an empty block the parser refuses) is reported here
        rather than producing a count that disagrees with what is searched.
        """
        try:
            size = self._path.stat().st_size
        except OSError:
            size = None
        n_spectra = 0
        for _spectrum, _fields in iter_mgf_spectra_with_fields(
            self._path,
            max_bytes=self._max_file_size_bytes,
        ):
            n_spectra += 1
        return LibraryInfo(
            path=str(self._path),
            name=self._path.name,
            format=self.format,
            version="MGF",
            n_spectra=n_spectra,
            digest=self._digest(),
            size_bytes=size,
            n_records_without_peaks=0,
        )

    def iter_spectra(self, chunk_size: int = 2000) -> Iterator[list[LibrarySpectrum]]:
        """Yield the library's spectra in chunks of at most *chunk_size*."""
        if chunk_size < 1:
            raise ValueError(f"chunk_size must be positive, got {chunk_size!r}")

        chunk: list[LibrarySpectrum] = []
        for spectrum, fields in iter_mgf_spectra_with_fields(
            self._path,
            max_bytes=self._max_file_size_bytes,
        ):
            peaks = tuple(
                zip(spectrum.mz.tolist(), spectrum.intensity.tolist(), strict=True)
            )
            _require_scorable_peaks(
                peaks, f"MGF library spectrum #{spectrum.index or 0}"
            )

            # Preserve every declared header, as the MSP reader does.  The MGF
            # parser exposes normalised scalar fields for the acquisition
            # readers, but dropping other headers (FORMULA, ADDUCT, ...) would
            # make the context gates see them as unstated when they were
            # explicitly supplied.
            metadata = dict(fields)
            if spectrum.ms_level is not None:
                metadata.setdefault("MSLEVEL", str(spectrum.ms_level))
            if spectrum.retention_time is not None:
                metadata.setdefault("RTINMINUTES", str(spectrum.retention_time))
            if spectrum.charge is not None:
                metadata.setdefault("CHARGE", str(spectrum.charge))
            if spectrum.isolation_window is not None:
                metadata.setdefault("ISOLATION_WINDOW", str(spectrum.isolation_window))
            resolved = resolve_declarations(metadata)

            lib_spectrum = LibrarySpectrum(
                index=spectrum.index or 0,
                compound_name=(
                    fields.get("NAME")
                    or fields.get("TITLE")
                    or f"Spectrum {spectrum.index or 0}"
                ),
                precursor_mz=spectrum.precursor_mz,
                formula=_as_text(usable_value(resolved["formula"])),
                peaks=peaks,
                polarity=spectrum.polarity,
                metadata=MappingProxyType(metadata),
            )
            chunk.append(lib_spectrum)
            if len(chunk) >= chunk_size:
                yield chunk
                chunk = []
        if chunk:
            yield chunk


class SQLiteLibraryProvider(LibraryProvider):
    """Read a spectral library stored as a local SQLite peak store.

    The SQLite schema consists of two tables:
    - ``spectra``: ``id`` (INTEGER PRIMARY KEY), ``compound_name`` (TEXT),
      ``precursor_mz`` (REAL), ``formula`` (TEXT), ``polarity`` (INTEGER),
      ``metadata`` (JSON).  Polarity is +1 for positive, -1 for negative,
      and NULL for unknown.
    - ``peaks``: ``spectrum_id`` (INTEGER), ``mz`` (REAL), ``intensity`` (REAL),
      FOREIGN KEY(``spectrum_id``) REFERENCES ``spectra``(``id``).
    """

    format = "SQLite"

    _SIDECAR_SUFFIXES: Final[tuple[str, ...]] = ("-wal", "-shm", "-journal")

    def _ensure_sidecar_free(self) -> None:
        """Require a checkpointed, sidecar-free database for stable provenance.

        SQLite may read committed rows from a WAL or recover a rollback journal
        while opening a database. Those bytes are outside the validated file
        size and the main-file digest, so accepting them would break both
        boundaries. Reject even empty sidecars and open the main file as
        immutable so SQLite will not create or consult sidecars.
        """
        for suffix in self._SIDECAR_SUFFIXES:
            sidecar = Path(f"{self._path}{suffix}")
            try:
                sidecar.lstat()
            except FileNotFoundError:
                continue
            except OSError as exc:
                raise MalformedFileError(
                    f"Cannot inspect SQLite sidecar for '{self._path}': {exc}"
                ) from exc
            raise MalformedFileError(
                "SQLite libraries must be checkpointed and sidecar-free; "
                f"found '{sidecar.name}'."
            )

    @staticmethod
    def _validate_schema(conn: sqlite3.Connection) -> None:
        """Validate required tables and columns, including for empty stores."""
        conn.execute(
            "SELECT id, compound_name, precursor_mz, formula, polarity, metadata "
            "FROM spectra LIMIT 0"
        )
        conn.execute("SELECT spectrum_id, mz, intensity FROM peaks LIMIT 0")

    def _connect(self) -> sqlite3.Connection:
        self._ensure_sidecar_free()
        # as_uri percent-encodes ?, #, %, and other URI path delimiters.
        # immutable=1 prevents SQLite from consulting or creating sidecars.
        uri = f"{self._path.as_uri()}?mode=ro&immutable=1"
        conn = sqlite3.connect(uri, uri=True)
        conn.enable_load_extension(False)

        def authorizer(action, arg1, arg2, dbname, source):
            if action == sqlite3.SQLITE_ATTACH:
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        conn.set_authorizer(authorizer)

        return conn

    def describe(self) -> LibraryInfo:
        """Count the library's spectra and digest the file it came from."""
        try:
            size = self._path.stat().st_size
        except OSError:
            size = None

        n_spectra = 0
        n_records_without_peaks = 0
        try:
            with closing(self._connect()) as conn:
                self._validate_schema(conn)
                row = conn.execute(
                    "SELECT COUNT(*), "
                    "SUM(CASE WHEN EXISTS ("
                    "SELECT 1 FROM peaks WHERE peaks.spectrum_id = spectra.id"
                    ") THEN 1 ELSE 0 END) FROM spectra"
                ).fetchone()
                if row is not None:
                    total, with_peaks = row
                    n_spectra = with_peaks or 0
                    n_records_without_peaks = total - n_spectra
        except sqlite3.Error as e:
            raise MalformedFileError(f"Failed to read SQLite library: {e}") from e

        return LibraryInfo(
            path=str(self._path),
            name=self._path.name,
            format=self.format,
            version="SQLite peak store",
            n_spectra=n_spectra,
            digest=self._digest(),
            size_bytes=size,
            n_records_without_peaks=n_records_without_peaks,
        )

    def iter_spectra(self, chunk_size: int = 2000) -> Iterator[list[LibrarySpectrum]]:
        """Yield the library's spectra in chunks of at most *chunk_size*."""
        if chunk_size < 1:
            raise ValueError(f"chunk_size must be positive, got {chunk_size!r}")

        try:
            with closing(self._connect()) as conn:
                self._validate_schema(conn)
                cursor = conn.cursor()

                variable_limit = conn.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER)
                if variable_limit < 1:
                    raise MalformedFileError(
                        "SQLite reports an invalid SQL variable limit."
                    )

                # Records without peaks are deliberately excluded, matching
                # the MSP provider's search and FDR semantics.
                cursor.execute(
                    "SELECT id, compound_name, precursor_mz, formula, polarity, metadata "
                    "FROM spectra WHERE EXISTS ("
                    "SELECT 1 FROM peaks WHERE peaks.spectrum_id = spectra.id"
                    ") ORDER BY id"
                )

                chunk: list[LibrarySpectrum] = []
                while True:
                    fetch_size = min(chunk_size - len(chunk), variable_limit)
                    spectrum_rows = cursor.fetchmany(fetch_size)
                    if not spectrum_rows:
                        break

                    # Fetch peaks for this batch
                    spectrum_ids = [row[0] for row in spectrum_rows]
                    placeholders = ",".join("?" for _ in spectrum_ids)

                    peaks_cursor = conn.cursor()
                    peaks_cursor.execute(
                        f"SELECT spectrum_id, mz, intensity FROM peaks "
                        f"WHERE spectrum_id IN ({placeholders}) "
                        "ORDER BY spectrum_id, mz",
                        spectrum_ids,
                    )

                    peaks_by_id: dict[int, list[tuple[float, float]]] = {
                        sid: [] for sid in spectrum_ids
                    }
                    for peak_row in peaks_cursor.fetchall():
                        peaks_by_id[peak_row[0]].append((peak_row[1], peak_row[2]))

                    for row in spectrum_rows:
                        sid, name, precursor, formula, polarity_int, metadata_json = row

                        polarity_str = None
                        if polarity_int == 1:
                            polarity_str = "positive"
                        elif polarity_int == -1:
                            polarity_str = "negative"

                        metadata: dict[str, str] = {}
                        if metadata_json not in (None, ""):
                            try:
                                decoded = json.loads(metadata_json)
                            except (TypeError, ValueError) as exc:
                                raise MalformedFileError(
                                    f"Invalid JSON metadata for SQLite spectrum {sid}."
                                ) from exc
                            if not isinstance(decoded, dict) or any(
                                not isinstance(key, str) or not isinstance(value, str)
                                for key, value in decoded.items()
                            ):
                                raise MalformedFileError(
                                    "SQLite metadata must be a JSON object with "
                                    f"string keys and values (spectrum {sid})."
                                )
                            metadata = cast(dict[str, str], decoded)

                        _require_scorable_peaks(
                            peaks_by_id[sid], f"SQLite spectrum {sid}"
                        )
                        lib_spectrum = LibrarySpectrum(
                            index=sid,
                            compound_name=name or f"Spectrum {sid}",
                            precursor_mz=precursor,
                            formula=formula,
                            peaks=tuple(peaks_by_id[sid]),
                            polarity=polarity_str,
                            metadata=MappingProxyType(metadata),
                        )
                        chunk.append(lib_spectrum)

                        if len(chunk) >= chunk_size:
                            yield chunk
                            chunk = []

                if chunk:
                    yield chunk

        except sqlite3.Error as e:
            raise MalformedFileError(f"Failed to read SQLite library: {e}") from e


# ---------------------------------------------------------------------------
# Path resolution and the provider registry
# ---------------------------------------------------------------------------
def is_supported_library_path(path: str | Path) -> bool:
    """Whether *path*'s suffix names a library format MSMCP can read."""
    return _provider_class_for(Path(path).name) is not None


def _provider_class_for(name: str) -> type[LibraryProvider] | None:
    """Return the provider class for *name*'s suffix, or ``None``."""
    lowered = name.lower()
    if lowered.endswith(MSP_SUFFIXES):
        return MSPLibraryProvider
    if lowered.endswith(MGF_SUFFIXES):
        return MGFLibraryProvider
    if lowered.endswith(SQLITE_SUFFIXES):
        return SQLiteLibraryProvider
    return None


def resolve_library_path(
    path: str | Path,
    policy: SecurityPolicy,
) -> Path:
    """Validate a library *path* against *policy* and return it resolved.

    Applies the same boundary as acquisitions — allowed root (symlinks
    resolved), supported format, existence/readability, file-size limit — and
    raises the matching error type.  The returned path is opened read-only by
    the provider; MSMCP never writes to a library file.
    """
    resolved = resolve_path(path, policy)  # PathEscapeError
    if not is_supported_library_path(resolved):
        raise UnsupportedFormatError(
            f"'{resolved.suffix}' is not a supported spectral-library format. "
            f"MSMCP reads MSP/NIST-style text, MGF and SQLite ({', '.join(MSP_SUFFIXES + MGF_SUFFIXES + SQLITE_SUFFIXES)}); the "
            f"path was not opened."
        )
    security.validate_readable_file(resolved)  # InaccessiblePathError
    validate_file_size(resolved, policy)  # FileSizeExceededError
    return resolved


def get_library_provider(path: str | Path, policy: SecurityPolicy) -> LibraryProvider:
    """Resolve *path* through *policy* and return a reader for its format.

    Requires an explicit :class:`~msmcp.security.SecurityPolicy` so a library
    can never be opened without crossing the boundary.

    Raises
    ------
    UnsupportedFormatError
        If no provider reads *path*'s format.
    """
    resolved = resolve_library_path(path, policy)
    provider_class = _provider_class_for(resolved.name)
    if provider_class is None:  # pragma: no cover - guarded by resolve above
        raise UnsupportedFormatError(f"No library reader for '{resolved.name}'.")
    return provider_class(resolved, max_file_size_bytes=policy.max_file_size_bytes)
