"""Reproduce the contract revision defects and qualify the corrected checker.

Usage::

    python validation/analytical_evidence_contract_qualification.py \
        --original-dir /tmp/analytical-evidence-original \
        --out validation/analytical-evidence-contract-qualification.json

``--original-dir`` must contain the ``af4cd5a`` ``conformance.py`` and its
adjacent schema. The script is read-only with respect to fixtures and does not
modify the contract.
"""

from __future__ import annotations

import argparse
import copy
import decimal
import hashlib
import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CONTRACT_DIR = ROOT / "contracts" / "analytical-evidence" / "v1"
VALID_DIR = CONTRACT_DIR / "examples" / "valid"
INVALID_DIR = CONTRACT_DIR / "examples" / "invalid"
EXPECTED = json.loads(
    (INVALID_DIR / "expected-problems.json").read_text(encoding="utf-8")
)


def _load_checker(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _without_digest(bundle: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(bundle)
    result.pop("content_digest", None)
    return result


def _defect_probes(
    original: ModuleType | None, revised: ModuleType
) -> list[dict[str, Any]]:
    valid = VALID_DIR
    probes: list[dict[str, Any]] = []

    def add(
        name: str, original_accepts: bool | None, revised_problems: list[str]
    ) -> None:
        probes.append(
            {
                "id": name,
                "original_checker_accepted_or_value": original_accepts,
                "revised_checker_problems": revised_problems,
                "resolved": bool(revised_problems),
            }
        )

    # A1: non-finite number and out-of-range integer without optional digest.
    a1 = _without_digest(_read(valid / "msmcp-extract-chromatograms.json"))
    a1["calculations"][0]["parameters"]["bad"] = float("nan")
    add(
        "A1_nonfinite_without_digest",
        not original.check_bundle(a1) if original else None,
        revised.check_bundle(a1),
    )
    a1b = _without_digest(_read(valid / "msmcp-extract-chromatograms.json"))
    a1b["calculations"][0]["parameters"]["too_large"] = 2**53
    add(
        "A1_integer_outside_portable_range_without_digest",
        not original.check_bundle(a1b) if original else None,
        revised.check_bundle(a1b),
    )

    # A2: string-valued conversion source mismatch.
    a2 = _without_digest(_read(valid / "msmcp-extract-chromatograms.json"))
    q = a2["acquisitions"][0]["native_spectrum"]["retention_time"]
    q["source"] = {"value": "1", "unit": "min", "conversion_factor": 60}
    q["value"] = 900
    q["unit"] = "s"
    add(
        "A2_string_source_conversion_mismatch",
        not original.check_bundle(a2) if original else None,
        revised.check_bundle(a2),
    )

    # A3: process-local native spectrum identifier.
    a3 = _without_digest(_read(valid / "msmcp-extract-chromatograms.json"))
    a3["acquisitions"][0]["native_spectrum"]["native_id"] = "ptr:spectrum:1"
    add(
        "A3_process_local_native_id",
        not original.check_bundle(a3) if original else None,
        revised.check_bundle(a3),
    )

    # A4: canonical serialization under reduced ambient decimal precision.
    original_precision: str | None = None
    if original is not None:
        with decimal.localcontext() as context:
            context.prec = 6
            original_precision = original.canonical_bytes(195.08771234567).decode()
    with decimal.localcontext() as context:
        context.prec = 6
        revised_precision = revised.canonical_bytes(195.08771234567).decode()
    probes.append(
        {
            "id": "A4_canonical_serialization_under_context_precision_6",
            "original_checker_accepted_or_value": original_precision,
            "revised_checker_problems": []
            if revised_precision == "195.08771234567"
            else [f"canonical bytes {revised_precision!r}"],
            "resolved": revised_precision == "195.08771234567",
        }
    )

    # A5: reversed confidence interval bounds.
    a5 = _without_digest(_read(valid / "missing-values-and-uncertainty.json"))
    a5["calculations"][0]["outputs"]["mean_mass_error"]["uncertainty"] = {
        "kind": "confidence_interval",
        "lower": 3,
        "upper": 1,
        "level": 0.95,
        "unit": "ppm",
        "basis": "replicate_measurement",
    }
    add(
        "A5_reversed_confidence_interval",
        not original.check_bundle(a5) if original else None,
        revised.check_bundle(a5),
    )

    # A6: prohibited claim word in a finding identifier, without digest.
    a6 = _without_digest(_read(valid / "massflow-library-search.json"))
    a6["findings"][0]["finding_id"] = "identity_confirmed"
    add(
        "A6_prohibited_claim_identifier_without_digest",
        not original.check_bundle(a6) if original else None,
        revised.check_bundle(a6),
    )
    return probes


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--original-dir", type=Path, default=None)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    revised = _load_checker(CONTRACT_DIR / "conformance.py", "revised_conformance")
    original: ModuleType | None = None
    original_metadata: dict[str, Any] | None = None
    if args.original_dir is not None:
        original_path = args.original_dir / "conformance.py"
        original = _load_checker(original_path, "original_conformance")
        original_metadata = {
            "comparison_source": "provided af4cd5a conformance.py + schema copy",
            "conformance_sha256": hashlib.sha256(
                original_path.read_bytes()
            ).hexdigest(),
            "schema_sha256": hashlib.sha256(
                (args.original_dir / "analytical-evidence.schema.json").read_bytes()
            ).hexdigest(),
        }

    valid_paths = sorted(VALID_DIR.glob("*.json"))
    invalid_paths = sorted(
        path
        for path in INVALID_DIR.glob("*.json")
        if path.name != "expected-problems.json"
    )
    revised_valid = {
        path.name: revised.check_bundle(_read(path)) for path in valid_paths
    }
    revised_invalid = {
        path.name: revised.check_bundle(_read(path)) for path in invalid_paths
    }
    original_valid = (
        {path.name: original.check_bundle(_read(path)) for path in valid_paths}
        if original
        else None
    )
    original_invalid = (
        {path.name: original.check_bundle(_read(path)) for path in invalid_paths}
        if original
        else None
    )
    result = {
        "contract": "analytical-evidence",
        "contract_version": "1.0.0",
        "original": original_metadata,
        "revised": {
            "conformance_sha256": hashlib.sha256(
                (CONTRACT_DIR / "conformance.py").read_bytes()
            ).hexdigest(),
            "schema_sha256": hashlib.sha256(
                (CONTRACT_DIR / "analytical-evidence.schema.json").read_bytes()
            ).hexdigest(),
        },
        "fixture_counts": {
            "valid": len(valid_paths),
            "invalid": len(invalid_paths),
            "invalid_expectations": len(EXPECTED),
        },
        "valid_fixtures_conform": all(
            not problems for problems in revised_valid.values()
        ),
        "invalid_fixtures_rejected_with_expected_reason": all(
            revised_invalid[name]
            and any(EXPECTED[name] in problem for problem in revised_invalid[name])
            for name in revised_invalid
        ),
        "defect_probes": _defect_probes(original, revised),
        "new_invalid_fixtures": {
            name: {
                "original_accepted": (
                    not original_invalid[name] if original_invalid is not None else None
                ),
                "revised_accepted": not revised_invalid[name],
                "revised_problems": revised_invalid[name],
            }
            for name in sorted(EXPECTED)
        },
        "new_valid_fixtures": {
            name: {
                "original_admitted": (
                    not original_valid[name] if original_valid is not None else None
                ),
                "revised_admitted": not revised_valid[name],
                "revised_problems": revised_valid[name],
            }
            for name in sorted(revised_valid)
            if name
            in {
                "confidence-interval-and-lineage.json",
                "external-claim-like-identifiers.json",
            }
        },
    }
    args.out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
