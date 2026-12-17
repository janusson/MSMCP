"""Shared fixtures for the MSMCP test suite.

The MCP tools are defined as closures inside each tool module's
``register_tools(mcp)`` function.  The test suite registers them against a
minimal stand-in for the current ``MCPServer`` (the real SDK only receives a
``tool()`` decorator call) and exposes the captured callables as fixtures.
"""

from __future__ import annotations

import base64
import gzip
import os
import sys
import zlib
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest

# Pin embedding backends to the deterministic *mock* embedders for hermetic
# tests (MSMCP_EMBEDDING_BACKEND=mock is the explicit test/dev-only flag): no
# torch / DreaMS imports, no weight downloads, no network.  Adapter tests
# that exercise the real-inference pipeline inject stub models explicitly.
os.environ["MSMCP_EMBEDDING_BACKEND"] = "mock"

# Search tests exercise the dispatch/poll contract and the report's synthetic
# banner using the demonstration library as a stand-in.  In production that path
# is opt-in (``MSMCP_LIBRARY_FALLBACK`` unset refuses an unreadable library), so
# the suite opts in here the way the flag is meant to be used.
# ``tests/test_library_fallback.py`` clears it again to pin what a real
# deployment sees.
os.environ["MSMCP_LIBRARY_FALLBACK"] = "synthetic"

from msmcp.tools import chem, chromatograms, comparability, io, qc, search, similarity


def _enforce_environment_isolation() -> None:
    """Fail fast when pytest is not running against *this* checkout's environment.

    A linked worktree has its own ``.venv``.  If it is not synced, ``uv run
    pytest`` can fall back to another checkout's interpreter and import that
    checkout's ``msmcp`` - silently, because both are importable and the tests
    are collected from the current directory.  A run that exercises one revision
    while importing another is a reproducibility hazard for a scientific tool,
    so this is a hard error rather than a warning.  See AGENTS.md, "Isolated
    worktrees".
    """
    checkout = Path(__file__).resolve().parents[1]

    import msmcp

    msmcp_path = Path(msmcp.__file__).resolve()
    if checkout not in msmcp_path.parents:
        raise RuntimeError(
            f"pytest imported msmcp from {msmcp_path}, which is outside this "
            f"checkout ({checkout}).  The test environment is not isolated.  Run "
            f"`uv sync --extra dev` in this worktree and `unset VIRTUAL_ENV`, then "
            f"invoke pytest through this checkout's own `.venv`.  See AGENTS.md, "
            f"'Isolated worktrees'."
        )

    # The interpreter and pytest must come from this checkout's venv too, so the
    # three cannot resolve to different checkouts.  Guarded on the venv existing
    # so a deliberate external/CI interpreter is not rejected outright.
    # `sys.prefix` (not `sys.executable`) is the reliable signal: uv makes
    # `.venv/bin/python` a symlink to its managed interpreter, so `sys.executable`
    # can report the base path even when the venv is active.
    venv = checkout / ".venv"
    if venv.is_dir():
        prefix = Path(sys.prefix).resolve()
        if prefix != venv.resolve():
            raise RuntimeError(
                f"pytest is running in the environment at {prefix}, which is not "
                f"this checkout's environment ({venv}).  Run `uv sync --extra dev` "
                f"here and invoke pytest through this checkout's `.venv`."
            )
        pytest_path = Path(pytest.__file__).resolve()
        if venv.resolve() not in pytest_path.parents:
            raise RuntimeError(
                f"pytest was imported from {pytest_path}, which is not this "
                f"checkout's environment ({venv})."
            )


_enforce_environment_isolation()


class FakeMCP[T]:
    """Minimal stand-in for ``MCPServer`` that captures registered tools.

    ``tool()`` mirrors the real SDK's decorator signature loosely: it accepts
    the display metadata the tools pass (``title``, ``annotations``, ...) and
    ignores it, because the tests exercise the raw callables rather than the
    protocol surface.  Wire-level assertions live in ``test_tool_schemas.py``,
    which builds the real ``MCPServer``.
    """

    def __init__(self) -> None:
        self.tools: dict[str, Callable[..., T]] = {}

    def tool(self, **kwargs: object) -> Callable[[Callable[..., T]], Callable[..., T]]:
        """Return a decorator that records *fn* and returns it unchanged."""

        def decorator(fn: Callable[..., T]) -> Callable[..., T]:
            self.tools[fn.__name__] = fn
            return fn

        return decorator


@pytest.fixture(scope="session")
def chem_tools() -> dict[str, Callable[..., str]]:
    """Cheminformatics tools keyed by name (``predict_adduct_offset``, ...)."""
    mcp = FakeMCP[str]()
    chem.register_tools(mcp)
    return mcp.tools


@pytest.fixture(scope="session")
def sim_tools() -> dict[str, Callable[..., str]]:
    """Similarity/validation tools keyed by name (``validate_precursor``, ...)."""
    mcp = FakeMCP[str]()
    similarity.register_tools(mcp)
    return mcp.tools


@pytest.fixture(scope="session")
def search_tools() -> dict[str, Callable[..., Awaitable[str]]]:
    """Library-search tools keyed by name (``search_library``, ...)."""
    mcp = FakeMCP[Awaitable[str]]()
    search.register_tools(mcp)
    return mcp.tools


@pytest.fixture(scope="session")
def io_tools() -> dict[str, Callable[..., str]]:
    """I/O tools keyed by name (``load_mzml_summary``)."""
    mcp = FakeMCP[str]()
    io.register_tools(mcp)
    return mcp.tools


@pytest.fixture(scope="session")
def qc_tools() -> dict[str, Callable[..., str]]:
    """QC tools keyed by name (``generate_qc_summary``)."""
    mcp = FakeMCP[str]()
    qc.register_tools(mcp)
    return mcp.tools


@pytest.fixture(scope="session")
def comparability_tools() -> dict[str, Callable[..., Any]]:
    """Comparability tools keyed by name (``assess_acquisition_comparability``)."""
    mcp = FakeMCP[Any]()
    comparability.register_tools(mcp)
    return mcp.tools


@pytest.fixture(scope="session")
def chromatogram_tools() -> dict[str, Callable[..., Any]]:
    """Structured chromatogram tool keyed by ``extract_chromatograms``."""
    mcp = FakeMCP[Any]()
    chromatograms.register_tools(mcp)
    return mcp.tools


# ---------------------------------------------------------------------------
# mzML fixtures — a valid file and a truncated/malformed file
# ---------------------------------------------------------------------------
_NS = "http://psi.hupo.org/ms/mzml"


def _b64_floats(values: list[float], *, compress: bool = False) -> str:
    raw = np.asarray(values, dtype="<f8").tobytes()
    if compress:
        raw = zlib.compress(raw)
    return base64.b64encode(raw).decode()


def _binary_array(kind: str, values: list[float], *, payload: str = "data") -> str:
    """Render one ``binaryDataArray``.

    ``payload`` selects how a zero-length array is written, because real
    producers spell "no peaks" in more than one legal way:

    * ``"data"`` - a base64 payload (the normal case);
    * ``"empty"`` - ``encodedLength="0"`` with a self-closing ``<binary/>``,
      which is what Bruker's mzML export writes for an empty scan and what
      ElementTree reports as ``text is None``;
    * ``"absent"`` - the ``<binary>`` element omitted entirely, which mzML
      1.1.0 permits (``binary`` is ``minOccurs="0"``).
    """
    if kind == "mz":
        acc, name = "MS:1000514", "m/z array"
    else:
        acc, name = "MS:1000515", "intensity array"
    if payload == "data":
        encoded = _b64_floats(values)
        body = f"<binary>{encoded}</binary>"
        length = len(encoded)
    elif payload == "empty":
        body = "<binary/>"
        length = 0
    elif payload == "absent":
        body = ""
        length = 0
    else:
        raise ValueError(f"unknown payload mode {payload!r}")
    return (
        f'<binaryDataArray encodedLength="{length}">'
        f'<cvParam cvRef="MS" accession="{acc}" name="{name}" value=""/>'
        f'<cvParam cvRef="MS" accession="MS:1000523" name="64-bit float" value=""/>'
        f'<cvParam cvRef="MS" accession="MS:1000576" name="no compression" value=""/>'
        f"{body}"
        f"</binaryDataArray>"
    )


def _mzml_xml(spectra: list[dict[str, Any]]) -> str:
    """Render a minimal, valid mzML document for the supplied spectra."""
    spectrum_xml: list[str] = []
    for i, spec in enumerate(spectra):
        index = int(spec.get("index", i))
        ms_level = int(spec.get("ms_level", 1))
        rt = float(spec.get("rt_seconds", i))
        precursor = spec.get("precursor_mz")
        payload_mode = str(spec.get("payload", "data"))

        precursor_xml = ""
        if precursor is not None:
            precursor_xml = (
                f'<precursorList count="1"><precursor>'
                f'<selectedIonList count="1"><selectedIon>'
                f'<cvParam cvRef="MS" accession="MS:1000744" '
                f'name="selected ion m/z" value="{precursor}"/>'
                f"</selectedIon></selectedIonList></precursor></precursorList>"
            )

        polarity_xml = ""
        polarity = spec.get("polarity")
        if polarity == "positive":
            polarity_xml = (
                '<cvParam cvRef="MS" accession="MS:1000130" '
                'name="positive scan" value=""/>'
            )
        elif polarity == "negative":
            polarity_xml = (
                '<cvParam cvRef="MS" accession="MS:1000129" '
                'name="negative scan" value=""/>'
            )

        representation_xml = ""
        representation = spec.get("representation")
        if representation == "centroid":
            representation_xml = (
                '<cvParam cvRef="MS" accession="MS:1000127" '
                'name="centroid spectrum" value=""/>'
            )
        elif representation == "profile":
            representation_xml = (
                '<cvParam cvRef="MS" accession="MS:1000128" '
                'name="profile spectrum" value=""/>'
            )

        spectrum_xml.append(
            f'<spectrum index="{index}" id="scan={index}" '
            f'defaultArrayLength="{spec.get("declared_length", len(spec["mz"]))}">'
            f'<cvParam cvRef="MS" accession="MS:1000511" name="ms level" '
            f'value="{ms_level}"/>'
            f"{polarity_xml}"
            f"{representation_xml}"
            f'<scanList count="1"><scan>'
            f'<cvParam cvRef="MS" accession="MS:1000016" name="scan start time" '
            f'value="{rt}" unitAccession="UO:0000010" unitName="second"/>'
            f"</scan></scanList>"
            f"{precursor_xml}"
            f'<binaryDataArrayList count="2">'
            f"{_binary_array('mz', list(spec['mz']), payload=payload_mode)}"
            f"{_binary_array('intensity', list(spec['intensity']), payload=payload_mode)}"
            f"</binaryDataArrayList>"
            f"</spectrum>"
        )

    return (
        f'<?xml version="1.0" encoding="utf-8"?>'
        f'<mzML xmlns="{_NS}" version="1.1.0">'
        f'<run id="test"/>'
        f'<spectrumList count="{len(spectra)}" defaultDataProcessingRef="dp">'
        f"{''.join(spectrum_xml)}"
        f"</spectrumList>"
        f"</mzML>"
    )


@pytest.fixture()
def valid_mzml(tmp_path: Path) -> Path:
    """A well-formed 3-spectrum mzML file with known TIC and peak counts."""
    path = tmp_path / "valid.mzML"
    spectra: list[dict[str, Any]] = [
        {
            "mz": [100.0, 200.0, 300.0],
            "intensity": [10.0, 20.0, 30.0],
            "precursor_mz": 300.0,
        },
        {"mz": [101.0, 201.0], "intensity": [5.0, 5.0]},
        {"mz": [102.0, 202.0, 302.0, 402.0], "intensity": [1.0, 2.0, 3.0, 4.0]},
    ]
    path.write_text(_mzml_xml(spectra), encoding="utf-8")
    return path


@pytest.fixture()
def ms2_query_mzml(tmp_path: Path) -> Path:
    """A well-formed MS2 query file with stated precursors and ion modes."""
    path = tmp_path / "ms2_query.mzML"
    spectra: list[dict[str, Any]] = [
        {
            "mz": [100.0, 200.0, 300.0],
            "intensity": [10.0, 20.0, 30.0],
            "ms_level": 2,
            "precursor_mz": 300.0,
            "polarity": "positive",
        },
        {
            "mz": [101.0, 201.0],
            "intensity": [5.0, 5.0],
            "ms_level": 2,
            "precursor_mz": 200.0,
            "polarity": "positive",
        },
        {
            "mz": [102.0, 202.0, 302.0, 402.0],
            "intensity": [1.0, 2.0, 3.0, 4.0],
            "ms_level": 2,
            "precursor_mz": 400.0,
            "polarity": "positive",
        },
    ]
    path.write_text(_mzml_xml(spectra), encoding="utf-8")
    return path


@pytest.fixture()
def mzml_with_representation_metadata(tmp_path: Path) -> Path:
    """Centroid, profile and unknown representations in three spectra."""
    path = tmp_path / "representations.mzML"
    path.write_text(
        _mzml_xml(
            [
                {"mz": [100.0], "intensity": [1.0], "representation": "centroid"},
                {"mz": [100.0], "intensity": [2.0], "representation": "profile"},
                {"mz": [100.0], "intensity": [3.0]},
            ]
        ),
        encoding="utf-8",
    )
    return path


@pytest.fixture()
def truncated_mzml(tmp_path: Path) -> Path:
    """An mzML file cut off mid-document so the XML cannot parse."""
    path = tmp_path / "truncated.mzML"
    full = _mzml_xml([{"mz": [100.0, 200.0], "intensity": [10.0, 20.0]}])
    path.write_text(full[: len(full) // 2], encoding="utf-8")
    return path


@pytest.fixture()
def mzml_with_empty_scan(tmp_path: Path) -> Path:
    """A populated scan, then a legitimately empty one, then another.

    Modelled on ``COE001_16ppm_5uL.mzML`` (Bruker maXis QTOF), where 2,495 of
    9,286 spectra are empty and the reader used to abort on the third one.
    """
    path = tmp_path / "empty_scan.mzML"
    spectra: list[dict[str, Any]] = [
        {
            "mz": [100.0, 200.0],
            "intensity": [10.0, 20.0],
            "ms_level": 1,
            "rt_seconds": 1.0,
        },
        {
            "mz": [],
            "intensity": [],
            "ms_level": 2,
            "rt_seconds": 2.0,
            "precursor_mz": 89.50771332,
            "payload": "empty",
        },
        {
            "mz": [150.0, 250.0],
            "intensity": [5.0, 15.0],
            "ms_level": 2,
            "rt_seconds": 3.0,
            "precursor_mz": 200.0,
        },
    ]
    path.write_text(_mzml_xml(spectra), encoding="utf-8")
    return path


@pytest.fixture()
def mzml_with_absent_binary(tmp_path: Path) -> Path:
    """An array that omits ``<binary>`` entirely: schema-legal, zero peaks."""
    path = tmp_path / "absent_binary.mzML"
    spectra: list[dict[str, Any]] = [
        {"mz": [], "intensity": [], "payload": "absent"},
    ]
    path.write_text(_mzml_xml(spectra), encoding="utf-8")
    return path


@pytest.fixture()
def mzml_declares_peaks_with_empty_payload(tmp_path: Path) -> Path:
    """A file declaring peaks and carrying none: corruption, not emptiness."""
    path = tmp_path / "declared_but_empty.mzML"
    spectra: list[dict[str, Any]] = [
        {
            "mz": [100.0, 200.0, 300.0],
            "intensity": [10.0, 20.0, 30.0],
            "payload": "empty",
        },
    ]
    path.write_text(_mzml_xml(spectra), encoding="utf-8")
    return path


@pytest.fixture()
def mzml_declares_more_than_it_supplies(tmp_path: Path) -> Path:
    """One spectrum declaring 3 peaks while its arrays carry 2: short, not empty."""
    path = tmp_path / "short_payload.mzML"
    spectra: list[dict[str, Any]] = [
        {
            "mz": [100.0, 200.0],
            "intensity": [10.0, 20.0],
            "declared_length": 3,
        },
    ]
    path.write_text(_mzml_xml(spectra), encoding="utf-8")
    return path


@pytest.fixture()
def mzml_two_short_payloads(tmp_path: Path) -> Path:
    """Two short spectra, to pin that the report is one line, not two."""
    path = tmp_path / "two_short_payloads.mzML"
    spectra: list[dict[str, Any]] = [
        {"mz": [100.0, 200.0], "intensity": [10.0, 20.0], "declared_length": 4},
        {"mz": [150.0], "intensity": [5.0], "declared_length": 9},
    ]
    path.write_text(_mzml_xml(spectra), encoding="utf-8")
    return path


@pytest.fixture()
def mzml_with_polarity(tmp_path: Path) -> Path:
    """Two MS2 scans: one positive-mode, one negative-mode."""
    path = tmp_path / "polarity.mzML"
    spectra: list[dict[str, Any]] = [
        {
            "mz": [100.0, 200.0],
            "intensity": [10.0, 20.0],
            "ms_level": 2,
            "precursor_mz": 195.0877,
            "polarity": "positive",
        },
        {
            "mz": [100.0, 200.0],
            "intensity": [10.0, 20.0],
            "ms_level": 2,
            "precursor_mz": 181.0707,
            "polarity": "negative",
        },
    ]
    path.write_text(_mzml_xml(spectra), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# MGF fixtures — a valid file plus the malformed cases the reader must reject
# ---------------------------------------------------------------------------
_GOOD_MGF = """# MGF fixture written by the MSMCP test suite
BEGIN IONS
TITLE=caffeine-like
PEPMASS=194.0804 1234.5
CHARGE=1+
RTINSECONDS=120.0
MSLEVEL=2
110.0713 40.0
120.0808 100.0
136.0757 60.0
END IONS
BEGIN IONS
TITLE=glucose-like
PEPMASS=180.0634
RTINMINUTES=3.5
100.0 5.0
200.0 7.5
END IONS
"""


@pytest.fixture()
def valid_mgf(tmp_path: Path) -> Path:
    """A well-formed 2-spectrum MGF file with known peaks and metadata."""
    path = tmp_path / "valid.mgf"
    path.write_text(_GOOD_MGF, encoding="utf-8")
    return path


@pytest.fixture()
def gzipped_mgf(tmp_path: Path) -> Path:
    """The same MGF content, gzip-compressed."""
    path = tmp_path / "valid.mgf.gz"
    path.write_bytes(gzip.compress(_GOOD_MGF.encode("utf-8")))
    return path


@pytest.fixture()
def imzml_fixture(tmp_path: Path) -> Path:
    """A tiny 2-pixel imzML acquisition written with pyimzml.

    The optional imaging extra supplies both the reader and pyimzml writer.
    Skip real imaging integration rather than faking it in a core-only install.
    """
    pytest.importorskip(
        "massflow.data_manager",
        reason="optional imaging backend is absent (uv sync --extra imaging)",
        exc_type=ImportError,
    )
    pyimzml_writer = pytest.importorskip(
        "pyimzml.ImzMLWriter", reason="pyimzml (a MassFlow dependency) is absent"
    )
    base = tmp_path / "acquisition"
    writer = pyimzml_writer.ImzMLWriter(str(base), mode="continuous")
    writer.addSpectrum(
        np.array([100.0, 200.0, 300.0]),
        np.array([10.0, 20.0, 30.0], dtype=np.float32),
        (1, 1, 1),
    )
    writer.addSpectrum(
        np.array([100.0, 200.0, 300.0]),
        np.array([5.0, 15.0, 25.0], dtype=np.float32),
        (1, 2, 1),
    )
    writer.close()
    path = base.with_suffix(".imzML")
    assert path.is_file() and path.with_suffix(".ibd").is_file()
    return path
