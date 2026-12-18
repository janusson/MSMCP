"""Hermetic checks for the committed imzML ingestion benchmark receipt."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RECEIPT = ROOT / "validation" / "imzml-ingestion-benchmark.json"


def test_receipt_records_all_cases_and_boundary_failures() -> None:
    report = json.loads(RECEIPT.read_text(encoding="utf-8"))
    assert report["schema"] == "msmcp.imzml_ingestion_benchmark.v1"
    assert report["issue"] == 3
    assert report["checks_passed"] is True
    assert set(report["cases"]) == {"small", "medium", "large"}
    for name, case in report["cases"].items():
        assert case["checks_passed"] is True
        assert all(case["checks"].values()), name
        fixture = case["fixture"]
        assert fixture["synthetic"] is True
        assert fixture["width"] * fixture["height"] == fixture["expected_pixels"]
        assert len(fixture["header_sha256"]) == 64
        assert len(fixture["ibd_sha256"]) == 64
        boundaries = case["boundaries"]
        assert boundaries["oversize_header"]["error_type"] == "FileSizeExceededError"
        assert boundaries["oversize_ibd"]["error_type"] == "FileSizeExceededError"
        assert boundaries["missing_ibd"]["error_type"] == "InaccessiblePathError"
        assert boundaries["malformed_header"]["error_type"] == "MalformedFileError"
        assert boundaries["truncated_ibd"]["error_type"] == "MalformedFileError"
        assert boundaries["all_empty"]["error_type"] == "MalformedFileError"
        assert boundaries["pixel_ceiling"]["error_type"] == "SpectrumCountExceededError"
        assert boundaries["mixed_empty"]["ok"] is True
        assert boundaries["mixed_empty_detail"]["empty_spectra"] == 1
        assert boundaries["resolve_backend"]["backend"] == "massflow.imzML"
    assert report["environment"]["versions"]["massflow"] == "0.1.4"
    assert report["environment"]["machine"]["platform"]
