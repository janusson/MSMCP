"""Tests for packaging, PEP 561 compliance, and type marker distribution.

These tests ensure the msmcp package exports its type information to downstream
type checkers (PEP 561) and packages the `py.typed` marker in distribution archives.
"""

from __future__ import annotations

import importlib.resources
from pathlib import Path

from mypy import api as mypy_api

import msmcp


def test_py_typed_marker_file_exists() -> None:
    """The PEP 561 marker file must exist in the top-level msmcp package directory."""
    pkg_dir = Path(msmcp.__file__).resolve().parent
    py_typed = pkg_dir / "py.typed"
    assert py_typed.is_file(), f"Expected PEP 561 marker at {py_typed}"


def test_py_typed_accessible_via_importlib_resources() -> None:
    """Downstream tooling querying package resources must locate py.typed."""
    resource = importlib.resources.files("msmcp").joinpath("py.typed")
    assert resource.is_file(), "importlib.resources failed to find msmcp/py.typed"


def test_downstream_typechecker_analyzes_msmcp_types(tmp_path: Path) -> None:
    """Mypy must be able to type-check imports from msmcp without import-untyped errors."""
    test_script = tmp_path / "consumer.py"
    test_script.write_text(
        "import msmcp\n"
        "from msmcp.errors import MsmcpError\n"
        "from msmcp.library import LibrarySpectrum\n"
        "from msmcp.mzml import Spectrum\n\n"
        "def check_type(spec: Spectrum) -> int | None:\n"
        "    return spec.ms_level\n",
        encoding="utf-8",
    )
    stdout, stderr, exit_code = mypy_api.run(
        [
            str(test_script),
            "--no-error-summary",
        ]
    )
    assert exit_code == 0, (
        f"Mypy failed on consumer code:\nSTDOUT:\n{stdout}\nSTDERR:\n{stderr}"
    )
