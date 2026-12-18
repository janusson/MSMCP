"""Conformance suite for the analytical evidence exchange contract, version 1.

The contract lives in ``contracts/analytical-evidence/v1`` and is deliberately
independent of the ``msmcp`` package, so ChromaMCP, MassFlow and downstream
consumers can vendor that directory and run the same checks. These tests pin
the schema, the semantic checker, every example and the canonical serialisation.
"""

from __future__ import annotations

import copy
import decimal
import hashlib
import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from msmcp.provenance import file_digest

CONTRACT_DIR = (
    Path(__file__).resolve().parents[1] / "contracts" / "analytical-evidence" / "v1"
)
VALID_DIR = CONTRACT_DIR / "examples" / "valid"
INVALID_DIR = CONTRACT_DIR / "examples" / "invalid"
EXPECTED: dict[str, str] = json.loads(
    (INVALID_DIR / "expected-problems.json").read_text(encoding="utf-8")
)
VECTORS: dict[str, Any] = json.loads(
    (CONTRACT_DIR / "canonicalization-vectors.json").read_text(encoding="utf-8")
)


def _load_checker() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "analytical_evidence_conformance", CONTRACT_DIR / "conformance.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checker = _load_checker()


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _examples(directory: Path) -> list[Path]:
    return sorted(
        p for p in directory.glob("*.json") if p.name != "expected-problems.json"
    )


def test_schema_is_a_valid_draft_2020_12_schema() -> None:
    Draft202012Validator.check_schema(checker.load_schema())


@pytest.mark.parametrize("path", _examples(VALID_DIR), ids=lambda p: p.name)
def test_valid_examples_conform(path: Path) -> None:
    assert checker.check_bundle(_read(path)) == []


@pytest.mark.parametrize("path", _examples(INVALID_DIR), ids=lambda p: p.name)
def test_invalid_examples_fail_for_their_stated_reason(path: Path) -> None:
    problems = checker.check_bundle(_read(path))
    assert problems, f"{path.name} unexpectedly conforms"
    assert any(EXPECTED[path.name] in problem for problem in problems), problems


def test_every_invalid_example_has_exactly_one_expectation() -> None:
    assert {p.name for p in _examples(INVALID_DIR)} == set(EXPECTED)


def test_valid_examples_cover_each_built_in_domain() -> None:
    domains = {
        finding["domain"]
        for path in _examples(VALID_DIR)
        for finding in _read(path)["findings"]
    }
    assert {
        "historical_statistical_control",
        "method_acceptance",
        "spectral_similarity",
    } <= domains
    assert any(domain.startswith("x-") for domain in domains)


# Number layout regression vectors for the documented contract canonical profile
# (RFC 8785-style layout; not a claim of full RFC 8785 compliance).
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0.0, "0"),
        (-0.0, "0"),
        (1.0, "1"),
        (4.50, "4.5"),
        (2e-3, "0.002"),
        (1e-7, "1e-7"),
        (0.000001, "0.000001"),
        (1e21, "1e+21"),
        (1e20, "100000000000000000000"),
        (1e30, "1e+30"),
        (333333333.33333329, "333333333.3333333"),
        (-1.5e-12, "-1.5e-12"),
        (5e-324, "5e-324"),
        (1.7976931348623157e308, "1.7976931348623157e+308"),
        (295147905179352830000.0, "295147905179352830000"),
        (9007199254740991, "9007199254740991"),
    ],
)
def test_canonical_number_vectors(value: float, expected: str) -> None:
    assert checker.canonical_bytes(value) == expected.encode()


def test_canonical_objects_sort_keys_and_keep_unicode() -> None:
    data = {"b": [True, None, "\u00b5g"], "a": {"\u00e9": 1, "z": "\n"}}
    assert checker.canonical_bytes(data) == (
        '{"a":{"z":"\\n","\u00e9":1},"b":[true,null,"\u00b5g"]}'.encode()
    )


@pytest.mark.parametrize("vector", VECTORS["vectors"], ids=lambda v: v["name"])
def test_fixed_canonical_byte_and_digest_vectors(vector: dict[str, Any]) -> None:
    value = json.loads(vector["input_json"])
    canonical = checker.canonical_bytes(value)
    assert canonical == vector["canonical_utf8"].encode("utf-8")
    assert hashlib.sha256(canonical).hexdigest() == vector["canonical_sha256"]


def test_fixed_content_digest_vectors() -> None:
    for vector in VECTORS["content_digest_vectors"]:
        assert (
            checker.compute_content_digest(vector["bundle_a"])
            == vector["expected_content_digest"]
        )
        assert (
            checker.compute_content_digest(vector["bundle_b"])
            == vector["expected_content_digest"]
        )


@pytest.mark.parametrize(
    ("precision", "rounding"),
    [
        (6, decimal.ROUND_HALF_EVEN),
        (6, decimal.ROUND_DOWN),
        (28, decimal.ROUND_UP),
        (3, decimal.ROUND_CEILING),
    ],
)
def test_canonicalization_is_independent_of_decimal_context(
    precision: int, rounding: str
) -> None:
    values = [
        195.08771234567,
        -0.0,
        1e-7,
        1e20,
        1.7976931348623157e308,
        {"z": [1.25, 100.0, 0.000001], "a": {"nested": -1.5e-12}},
    ]
    expected = [checker.canonical_bytes(item) for item in values]
    with decimal.localcontext() as context:
        context.prec = precision
        context.rounding = rounding
        assert [checker.canonical_bytes(item) for item in values] == expected


@pytest.mark.parametrize(
    "bad", [float("nan"), float("inf"), float("-inf"), 2**53, -(2**53)]
)
def test_canonical_form_refuses_unportable_numbers(bad: float | int) -> None:
    with pytest.raises(ValueError):
        checker.canonical_bytes({"x": bad})


def test_content_digest_ignores_volatile_and_member_order() -> None:
    bundle = _read(VALID_DIR / "chromamcp-trend-qc.json")
    reordered = dict(reversed(list(bundle.items())))
    reordered["volatile"] = {"created_at": "2030-01-01T00:00:00+00:00", "host": "other"}
    assert checker.compute_content_digest(reordered) == bundle["content_digest"]
    assert checker.check_bundle(reordered) == []


def test_msmcp_file_digest_maps_onto_the_contract_digest(tmp_path: Path) -> None:
    # MSMCP spells digests "sha256:<hex>"; ChromaMCP and MassFlow record bare hex
    # or "file:<hex>". The contract carries the algorithm and scope explicitly.
    source = tmp_path / "scan.mzML"
    source.write_bytes(b"<mzML/>")
    spelled = file_digest(source)
    assert spelled is not None
    algorithm, hex_digest = spelled.split(":", 1)
    contract_digest = {"algorithm": algorithm, "scope": "content", "hex": hex_digest}
    assert hex_digest == hashlib.sha256(b"<mzML/>").hexdigest()
    schema = checker.load_schema()
    validator = Draft202012Validator(
        {"$ref": "#/$defs/content_digest", "$defs": schema["$defs"]}
    )
    assert list(validator.iter_errors(contract_digest)) == []


def test_command_line_exit_codes(capsys: pytest.CaptureFixture[str]) -> None:
    good = str(VALID_DIR / "msmcp-extract-chromatograms.json")
    bad = str(INVALID_DIR / "cross-domain-status.json")
    assert checker.main([good]) == 0
    assert checker.main([good, bad]) == 1
    assert checker.main([]) == 2
    output = capsys.readouterr().out
    assert "conforms to analytical-evidence 1.0.0" in output
    assert "is not one of" in output


# ---------------------------------------------------------------------------
# Revision regression tests: six conformance findings + compatibility/lineage
# ---------------------------------------------------------------------------
def _without_digest(bundle: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(bundle)
    result.pop("content_digest", None)
    return result


@pytest.mark.parametrize(
    "bad_value",
    [float("nan"), float("inf"), float("-inf"), 2**53, -(2**53)],
)
@pytest.mark.parametrize("with_digest", [False, True])
def test_nonportable_numbers_rejected_independently_of_digest(
    bad_value: float | int, with_digest: bool
) -> None:
    bundle = _without_digest(_read(VALID_DIR / "msmcp-extract-chromatograms.json"))
    bundle["calculations"][0]["parameters"]["nested"] = {"value": [{"x": bad_value}]}
    if with_digest:
        bundle["content_digest"] = {
            "algorithm": "sha256",
            "scope": "content",
            "hex": "0" * 64,
        }
    problems = checker.check_bundle(bundle)
    assert problems
    assert any("non-finite" in p or "portable integer range" in p for p in problems)


def test_extreme_finite_and_integer_boundaries_are_supported() -> None:
    bundle = _without_digest(_read(VALID_DIR / "msmcp-extract-chromatograms.json"))
    bundle["calculations"][0]["parameters"]["edges"] = [
        5e-324,
        1.7976931348623157e308,
        9007199254740991,
        -9007199254740991,
    ]
    assert checker.check_bundle(bundle) == []


def test_conversion_string_inputs_and_arithmetic_errors() -> None:
    base = _without_digest(_read(VALID_DIR / "msmcp-extract-chromatograms.json"))
    q = base["acquisitions"][0]["native_spectrum"]["retention_time"]
    # Valid string-valued source: 734.21 seconds -> 734.21/60 min.
    q["source"] = {
        "value": "734.21",
        "unit": "UO:0000010",
        "conversion_factor": 0.016666666666666666,
    }
    q["value"] = 734.21 / 60.0
    q["unit"] = "min"
    assert checker.check_bundle(base) == []

    # Mismatch via string source must not bypass arithmetic validation.
    bad = copy.deepcopy(base)
    bad_q = bad["acquisitions"][0]["native_spectrum"]["retention_time"]
    bad_q["source"] = {"value": "1", "unit": "min", "conversion_factor": 60}
    bad_q["value"] = 900
    bad_q["unit"] = "s"
    problems = checker.check_bundle(bad)
    assert any("is not source.value" in p for p in problems)

    # Malformed or non-finite numeric string representations are rejected.
    for bad_text in ("1 minute", "NaN", "Infinity", "+1", "01", "1e400"):
        malformed = copy.deepcopy(base)
        malformed["acquisitions"][0]["native_spectrum"]["retention_time"]["source"][
            "value"
        ] = bad_text
        assert checker.check_bundle(malformed)


@pytest.mark.parametrize(
    ("source_unit", "target_unit"),
    [("min", "Da"), ("ppm", "s"), ("eV", "count")],
)
def test_incompatible_conversion_dimensions_rejected(
    source_unit: str, target_unit: str
) -> None:
    bundle = _without_digest(_read(VALID_DIR / "msmcp-extract-chromatograms.json"))
    bundle["calculations"][0]["outputs"]["converted"] = {
        "value": 1,
        "unit": target_unit,
        "source": {
            "value": 1,
            "unit": source_unit,
            "conversion_factor": 1,
        },
    }
    problems = checker.check_bundle(bundle)
    assert any("not dimensionally compatible" in p for p in problems)


def test_portable_native_and_nested_references() -> None:
    valid = _read(VALID_DIR / "external-claim-like-identifiers.json")
    assert checker.check_bundle(valid) == []
    for handle in ("ptr:spectrum:1", "PTR:spectrum:1", "ptr:chrom:2"):
        native = _without_digest(_read(VALID_DIR / "msmcp-extract-chromatograms.json"))
        native["acquisitions"][0]["native_spectrum"]["native_id"] = handle
        assert checker.check_bundle(native)
        nested = _without_digest(_read(VALID_DIR / "extension-domain.json"))
        nested["findings"][0]["subject"]["observation_id"] = handle
        assert checker.check_bundle(nested)


def test_confidence_interval_semantics_and_missing_uncertainty() -> None:
    valid = _read(VALID_DIR / "confidence-interval-and-lineage.json")
    assert checker.check_bundle(valid) == []
    # Missing uncertainty remains permissible.
    no_unc = _without_digest(valid)
    del no_unc["calculations"][-1]["outputs"]["mean_mass_error"]["uncertainty"]
    assert checker.check_bundle(no_unc) == []
    # Confidence interval does not require the estimate to lie inside bounds.
    outside = _without_digest(valid)
    outside["calculations"][-1]["outputs"]["mean_mass_error"]["value"] = 9.9
    assert checker.check_bundle(outside) == []
    # Reversed bounds, non-finite bounds, bad level and mismatched unit are rejected.
    for mutation, expected in [
        (lambda u: u.update(lower=3.0, upper=1.0), "lower bound"),
        (lambda u: u.update(lower=float("nan")), "non-finite"),
        (lambda u: u.update(lower=1.0, upper=float("inf")), "non-finite"),
        (lambda u: u.update(level=0.0), "level"),
        (lambda u: u.update(level=1.0), "level"),
        (lambda u: u.update(unit="s"), "uncertainty unit"),
    ]:
        bad = _without_digest(valid)
        uncertainty = bad["calculations"][-1]["outputs"]["mean_mass_error"][
            "uncertainty"
        ]
        mutation(uncertainty)
        problems = checker.check_bundle(bad)
        assert any(expected in p for p in problems), (expected, problems)


def test_claim_vocabulary_applies_to_semantic_identifiers_not_external_ids() -> None:
    # External/native identifiers may contain claim-like tokens (positive fixture).
    assert (
        checker.check_bundle(_read(VALID_DIR / "external-claim-like-identifiers.json"))
        == []
    )
    base = _without_digest(_read(VALID_DIR / "massflow-library-search.json"))
    for field in ("finding_id",):
        bad = copy.deepcopy(base)
        bad["findings"][0][field] = "identity_confirmed"
        problems = checker.check_bundle(bad)
        assert any("prohibited claim word 'confirmed'" in p for p in problems)
    # Producer-scoped acquisition/calculation/score names are also checked.
    bad_acq = copy.deepcopy(base)
    bad_acq["acquisitions"][0]["acquisition_id"] = "validated_query"
    assert any(
        "prohibited claim word 'validated'" in p for p in checker.check_bundle(bad_acq)
    )
    bad_calc = copy.deepcopy(base)
    bad_calc["calculations"][0]["calculation_id"] = "overall_search"
    assert any(
        "prohibited claim word 'overall'" in p for p in checker.check_bundle(bad_calc)
    )


def test_version_compatibility_rules() -> None:
    base = _without_digest(_read(VALID_DIR / "msmcp-extract-chromatograms.json"))
    for accepted in ("1.0.0", "1.0.99"):
        bundle = copy.deepcopy(base)
        bundle["contract_version"] = accepted
        assert checker.check_bundle(bundle) == []
    for rejected in ("1.1.0", "1.99.0"):
        bundle = copy.deepcopy(base)
        bundle["contract_version"] = rejected
        problems = checker.check_bundle(bundle)
        assert any("unsupported minor version" in p for p in problems)
    # Strict closed-object schema rejects unknown fields.
    unknown = copy.deepcopy(base)
    unknown["unknown_field"] = True
    assert checker.check_bundle(unknown)
    # Open maps remain available for run-specific extension data.
    open_map = copy.deepcopy(base)
    open_map["calculations"][0]["parameters"]["x_vendor_note"] = {"a": 1}
    assert checker.check_bundle(open_map) == []


def test_evidence_binding_structural_lineage_and_observation_limits() -> None:
    valid = _read(VALID_DIR / "confidence-interval-and-lineage.json")
    assert checker.check_bundle(valid) == []
    # A subject acquisition outside the cited calculation's transitive inputs fails.
    bad = _without_digest(valid)
    bad["acquisitions"].append(
        copy.deepcopy(bad["acquisitions"][0]) | {"acquisition_id": "mgf-4"}
    )
    bad["findings"][0]["subject"]["acquisition_id"] = "mgf-4"
    bad["findings"][0]["subject"]["observation_id"] = "mgf-4"
    problems = checker.check_bundle(bad)
    assert any("not in the transitive input lineage" in p for p in problems)
    # Observation reference must bind to subject acquisition identity or native_id.
    bad_obs = _without_digest(valid)
    bad_obs["findings"][0]["subject"]["observation_id"] = "other-scan"
    problems = checker.check_bundle(bad_obs)
    assert any("does not match a subject acquisition_id" in p for p in problems)
    # Removing the subject acquisition while keeping observation_id fails binding.
    bad_unbound = _without_digest(valid)
    del bad_unbound["findings"][0]["subject"]["acquisition_id"]
    problems = checker.check_bundle(bad_unbound)
    assert any("requires a subject acquisition_id" in p for p in problems)
