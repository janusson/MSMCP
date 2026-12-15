"""Every supported library format crosses the same boundary checks (#2).

``tests/test_library.py`` pins the security boundary and the pre-dispatch probe
with MSP libraries.  These tests repeat those paths for each format
``get_library_provider`` accepts (MSP, MGF and the SQLite peak store), so a
format cannot be added that skips a check.

The libraries are written to disk by the test.  The MGF copy carries the same
three spectra as the MSP ground truth, and the SQLite copy is built from the
MSP file by MSMCP's own reader with the schema in ``docs/sqlite_schema.md``.
These are synthetic fixtures written by the test suite, not real acquisitions
or published libraries; they show that each reader round-trips the same
content through ``search_library``, not that any library is chemically right.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest

from msmcp.errors import MalformedFileError
from msmcp.library import get_library_provider
from msmcp.security import PathEscapeError, SecurityPolicy
from msmcp.tools.search import SearchRequest, _run_scan

SearchTool = Callable[..., Awaitable[str]]

# The same synthetic ground truth as tests/test_library.py.
GROUND_TRUTH_MSP = """\
# Ground-truth MSP library written by the MSMCP test suite
Name: Caffeine
Formula: C8H10N4O2
PrecursorMZ: 195.0877
Ion_mode: P
Num Peaks: 5
110.0713 40.0
120.0808 100.0
136.0757 60.0
138.0662 420.0
500.1 55.0

Name: Theobromine
Formula: C7H8N4O2
PrecursorMZ: 181.0720
Ion_mode: P
Num Peaks: 3
110.0713 12.0
163.0601 510.0
181.0720 8.0

Name: Glucose
Formula: C6H12O6
PrecursorMZ: 181.0707
Ion_mode: N
Num Peaks: 3
85.0284 30.0
127.0390 45.0
163.0601 100.0
"""

GROUND_TRUTH_MGF = """\
BEGIN IONS
TITLE=Caffeine
PEPMASS=195.0877
IONMODE=POSITIVE
MSLEVEL=2
110.0713 40.0
120.0808 100.0
136.0757 60.0
138.0662 420.0
500.1 55.0
END IONS

BEGIN IONS
TITLE=Theobromine
PEPMASS=181.0720
IONMODE=POSITIVE
MSLEVEL=2
110.0713 12.0
163.0601 510.0
181.0720 8.0
END IONS

BEGIN IONS
TITLE=Glucose
PEPMASS=181.0707
IONMODE=NEGATIVE
MSLEVEL=2
85.0284 30.0
127.0390 45.0
163.0601 100.0
END IONS
"""

CAFFEINE_PEAKS: tuple[tuple[float, float], ...] = (
    (110.0713, 40.0),
    (120.0808, 100.0),
    (136.0757, 60.0),
    (138.0662, 420.0),
    (500.1, 55.0),
)

FORMATS = ("MSP", "MGF", "SQLite")


def _build_sqlite_from_msp(msp: Path, db: Path) -> None:
    """Build a peak store from ``msp`` the way ``docs/sqlite_schema.md`` does."""
    conn = sqlite3.connect(db)
    try:
        conn.execute(
            "CREATE TABLE spectra (id INTEGER PRIMARY KEY, compound_name TEXT, "
            "precursor_mz REAL, formula TEXT, polarity INTEGER, metadata JSON)"
        )
        conn.execute(
            "CREATE TABLE peaks (spectrum_id INTEGER, mz REAL, intensity REAL, "
            "FOREIGN KEY(spectrum_id) REFERENCES spectra(id))"
        )
        provider = get_library_provider(msp, SecurityPolicy(allowed_root=msp.parent))
        for chunk in provider.iter_spectra(chunk_size=1000):
            for spectrum in chunk:
                polarity = {"positive": 1, "negative": -1}.get(spectrum.polarity or "")
                conn.execute(
                    "INSERT INTO spectra VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        spectrum.index,
                        spectrum.compound_name,
                        spectrum.precursor_mz,
                        spectrum.formula,
                        polarity,
                        json.dumps(dict(spectrum.metadata)),
                    ),
                )
                conn.executemany(
                    "INSERT INTO peaks VALUES (?, ?, ?)",
                    [(spectrum.index, float(mz), float(i)) for mz, i in spectrum.peaks],
                )
        conn.commit()
    finally:
        conn.close()


def _write_library(directory: Path, fmt: str, stem: str = "library") -> Path:
    """Write the ground-truth library in ``fmt`` under ``directory``."""
    if fmt == "MSP":
        path = directory / f"{stem}.msp"
        path.write_text(GROUND_TRUTH_MSP, encoding="utf-8")
    elif fmt == "MGF":
        path = directory / f"{stem}.mgf"
        path.write_text(GROUND_TRUTH_MGF, encoding="utf-8")
    else:
        staging = directory / f"{stem}_source.msp"
        staging.write_text(GROUND_TRUTH_MSP, encoding="utf-8")
        path = directory / f"{stem}.sqlite"
        _build_sqlite_from_msp(staging, path)
        staging.unlink()
    return path


def _write_malformed_library(directory: Path, fmt: str) -> Path:
    """Write a library whose suffix promises ``fmt`` but whose content is broken."""
    if fmt == "MSP":
        path = directory / "broken.msp"
        path.write_text("Name: Broken\nNum Peaks: 5\n100.0 1.0\n", encoding="utf-8")
    elif fmt == "MGF":
        path = directory / "broken.mgf"
        path.write_text(
            "BEGIN IONS\nTITLE=Broken\nPEPMASS=100.0\nnot-a-peak line\nEND IONS\n",
            encoding="utf-8",
        )
    else:
        path = directory / "broken.sqlite"
        path.write_bytes(b"Not a sqlite database")
    return path


def _use_policy(monkeypatch: pytest.MonkeyPatch, policy: SecurityPolicy) -> None:
    from msmcp import ingest, security

    monkeypatch.setattr(ingest, "DEFAULT_POLICY", policy)
    monkeypatch.setattr(security, "DEFAULT_POLICY", policy)


@pytest.mark.parametrize("fmt", FORMATS)
def test_each_format_round_trips_through_the_scan(
    fmt: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Same content, any format: same top hit, and provenance names the file."""
    library = _write_library(tmp_path, fmt)
    _use_policy(monkeypatch, SecurityPolicy(allowed_root=tmp_path))

    outcome = _run_scan(
        SearchRequest(
            database_file=str(library),
            experimental_peaks=CAFFEINE_PEAKS,
            experimental_file="caffeine_experimental.mzML",
        )
    )

    assert "REAL LIBRARY" in outcome.report
    assert "SYNTHETIC LIBRARY" not in outcome.report
    # The caffeine record ranks first in every format.  It is identified by
    # its precursor rather than its name, because the MGF reader labels
    # records by position ("Spectrum 0") rather than by TITLE.
    rank_one = next(
        line for line in outcome.report.splitlines() if line.startswith("| 1 |")
    )
    cells = [cell.strip() for cell in rank_one.strip("|").split("|")]
    assert cells[2] == "1.0000"
    assert cells[3] == "195.0877"
    record = outcome.provenance.to_dict()
    parameters = record["parameters"]
    assert parameters["library_synthetic"] is False
    assert parameters["library_format"] == fmt
    assert parameters["library_spectra"] == 3
    assert str(parameters["library_digest"]).startswith("sha256:")
    sources = [s for s in record["sources"] if s["path"] == str(library)]
    assert len(sources) == 1
    assert sources[0]["digest"] == parameters["library_digest"]


@pytest.mark.parametrize("fmt", FORMATS)
def test_scan_refuses_each_format_outside_the_root(
    fmt: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An out-of-root library is refused before it is opened, whatever its format."""
    allowed = tmp_path / "allowed"
    outside = tmp_path / "outside"
    allowed.mkdir()
    outside.mkdir()
    evil = _write_library(outside, fmt, stem="evil")
    _use_policy(monkeypatch, SecurityPolicy(allowed_root=allowed))

    with pytest.raises(PathEscapeError, match="outside the allowed root"):
        _run_scan(
            SearchRequest(
                database_file=str(evil),
                experimental_peaks=CAFFEINE_PEAKS,
                experimental_file="caffeine_experimental.mzML",
            )
        )


@pytest.mark.parametrize("fmt", FORMATS)
async def test_search_library_refuses_each_format_outside_the_root(
    fmt: str,
    search_tools: dict[str, SearchTool],
    ms2_query_mzml: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The tool refuses an out-of-root library before dispatching a job."""
    allowed = tmp_path / "allowed"
    outside = tmp_path / "outside"
    allowed.mkdir()
    outside.mkdir()
    query = allowed / "query.mzML"
    query.write_text(ms2_query_mzml.read_text(encoding="utf-8"), encoding="utf-8")
    evil = _write_library(outside, fmt, stem="evil")
    _use_policy(monkeypatch, SecurityPolicy(allowed_root=allowed))

    with pytest.raises(PathEscapeError, match="outside the allowed root"):
        await search_tools["search_library"](
            experimental_file=str(query), database_file=str(evil)
        )


@pytest.mark.parametrize("fmt", FORMATS)
async def test_search_library_refuses_each_malformed_format_before_dispatch(
    fmt: str,
    search_tools: dict[str, SearchTool],
    ms2_query_mzml: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A malformed library is a typed tool error, not a job that fails later."""
    root = tmp_path / "root"
    root.mkdir()
    query = root / "query.mzML"
    query.write_text(ms2_query_mzml.read_text(encoding="utf-8"), encoding="utf-8")
    broken = _write_malformed_library(root, fmt)
    _use_policy(monkeypatch, SecurityPolicy(allowed_root=root))

    with pytest.raises(MalformedFileError):
        await search_tools["search_library"](
            experimental_file=str(query), database_file=str(broken)
        )
