"""Conformance suite for the analytical evidence exchange contract, version 1.

The contract lives in ``contracts/analytical-evidence/v1`` and is deliberately
independent of the ``msmcp`` package, so ChromaMCP, MassFlow and downstream
consumers can vendor that directory and run the same checks. These tests pin
the schema, the semantic checker, every example and the canonical serialisation.
"""

from __future__ import annotations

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


# RFC 8785 section 3.2.2.3 and appendix B number serialisation vectors.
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
def test_canonical_numbers_follow_rfc_8785(value: float, expected: str) -> None:
    assert checker.canonical_bytes(value) == expected.encode()


def test_canonical_objects_sort_keys_and_keep_unicode() -> None:
    data = {"b": [True, None, "\u00b5g"], "a": {"\u00e9": 1, "z": "\n"}}
    assert checker.canonical_bytes(data) == (
        '{"a":{"z":"\\n","\u00e9":1},"b":[true,null,"\u00b5g"]}'.encode()
    )


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), 2**53])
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
