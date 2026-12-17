"""Conformance checker for the analytical evidence exchange contract, version 1.

Usage::

    python conformance.py bundle.json [more.json ...]

Exit status 0 means every file conforms; 1 means at least one does not; 2 means
a usage or read error. Each problem is printed as ``path: location: message``.

The checker has two layers:

1. **Structure** - the JSON Schema in ``analytical-evidence.schema.json``
   (draft 2020-12), checked with ``jsonschema``.
2. **Semantics** - rules a JSON Schema cannot express: identifier uniqueness,
   reference integrity, acyclic calculation inputs, extension-domain status
   vocabularies, unit-conversion arithmetic, retention-time units, prohibited
   claim vocabulary, error-rate score semantics and the optional
   ``content_digest``.

It depends only on the standard library plus ``jsonschema`` so that every
producer and consumer can vendor this directory and run the same checks without
depending on one another's packages. Passing these checks establishes that a
bundle is well formed and internally consistent. It does not establish that any
measurement, score or finding is scientifically correct.
"""

from __future__ import annotations

import hashlib
import json
import math
import sys
from collections.abc import Iterator, Mapping
from decimal import Decimal
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

__all__ = [
    "CONTRACT_MAJOR",
    "SCHEMA_PATH",
    "canonical_bytes",
    "check_bundle",
    "compute_content_digest",
    "load_schema",
]

SCHEMA_PATH = Path(__file__).with_name("analytical-evidence.schema.json")
CONTRACT_MAJOR = 1

# Multiplicative factors between units the contract can convert exactly.
# ``value = source.value * factor`` converts the source unit to the target unit.
_SECOND = 1.0
_MINUTE = 60.0
_TIME_UNITS_IN_SECONDS: dict[str, float] = {
    "s": _SECOND,
    "UO:0000010": _SECOND,
    "MS:1000039": _SECOND,
    "min": _MINUTE,
    "UO:0000031": _MINUTE,
    "MS:1000038": _MINUTE,
}
_MASS_UNITS_IN_DA: dict[str, float] = {"Da": 1.0, "mDa": 1e-3, "UO:0000221": 1.0}
_CONVERSION_TABLES = (_TIME_UNITS_IN_SECONDS, _MASS_UNITS_IN_DA)

# Words that turn a record into a claim the contract does not support. Checked
# as whole tokens of identifiers, statuses and reasons (split on ``_``, ``.``,
# ``-``), not in free-text explanations or limitations, where a sentence such as
# "identity was not established" is legitimate.
_PROHIBITED_TOKENS = frozenset(
    {
        "confirmed",
        "validated",
        "certified",
        "compliant",
        "guaranteed",
        "identified",
        "overall",
    }
)

# Score names that carry error-rate semantics and therefore need an explicit
# calibration status other than ``not_applicable``.
_ERROR_RATE_SUFFIXES = ("q_value", "p_value", "fdr", "e_value")

_RELATIVE_TOLERANCE = 1e-12


def load_schema() -> dict[str, Any]:
    """Return the contract schema as a mapping."""
    loaded: dict[str, Any] = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    return loaded


# ---------------------------------------------------------------------------
# Canonical serialisation (RFC 8785, JSON Canonicalization Scheme)
# ---------------------------------------------------------------------------
def _canonical_number(value: int | float) -> str:
    """Serialise a JSON number as ECMAScript ``Number.prototype.toString`` does.

    Python's ``repr`` already yields the shortest round-tripping digits, which is
    what ECMAScript uses; only the layout (fixed versus exponent notation) differs.
    """
    if isinstance(value, bool):  # pragma: no cover - guarded by caller
        raise TypeError("booleans are not numbers here")
    if isinstance(value, int):
        if abs(value) >= 2**53:
            raise ValueError("integers beyond 2**53 are not portable JSON numbers")
        return str(value)
    if not math.isfinite(value):
        raise ValueError("NaN and infinity are not JSON numbers; use null")
    if value == 0:
        return "0"
    sign = "-" if value < 0 else ""
    digits_tuple = Decimal(repr(abs(value))).normalize().as_tuple()
    digits = "".join(str(d) for d in digits_tuple.digits)
    exponent = digits_tuple.exponent
    if not isinstance(exponent, int):  # pragma: no cover - finite by now
        raise ValueError("non-finite decimal")
    k = len(digits)
    n = exponent + k  # value = 0.digits * 10**n
    if k <= n <= 21:
        text = digits + "0" * (n - k)
    elif 0 < n <= 21:
        text = digits[:n] + "." + digits[n:]
    elif -6 < n <= 0:
        text = "0." + "0" * (-n) + digits
    else:
        e = n - 1
        mantissa = digits if k == 1 else digits[0] + "." + digits[1:]
        text = f"{mantissa}e{'+' if e > 0 else '-'}{abs(e)}"
    return sign + text


def _canonical(value: Any) -> str:
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, (int, float)):
        return _canonical_number(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, Mapping):
        keys = sorted(value, key=lambda key: str(key).encode("utf-16-be"))
        members = (
            f"{json.dumps(str(k), ensure_ascii=False)}:{_canonical(value[k])}"
            for k in keys
        )
        return "{" + ",".join(members) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(_canonical(item) for item in value) + "]"
    raise TypeError(f"not JSON data: {type(value).__name__}")


def canonical_bytes(value: Any) -> bytes:
    """Return the RFC 8785 canonical UTF-8 serialisation of JSON data."""
    return _canonical(value).encode("utf-8")


def compute_content_digest(bundle: Mapping[str, Any]) -> dict[str, str]:
    """Digest a bundle with ``content_digest`` and ``volatile`` removed."""
    stable = {
        k: v for k, v in bundle.items() if k not in ("content_digest", "volatile")
    }
    return {
        "algorithm": "sha256",
        "scope": "content",
        "hex": hashlib.sha256(canonical_bytes(stable)).hexdigest(),
    }


# ---------------------------------------------------------------------------
# Semantic checks
# ---------------------------------------------------------------------------
def _walk_quantities(
    node: Any, location: str
) -> Iterator[tuple[str, Mapping[str, Any]]]:
    """Yield every quantity object (a mapping with ``value`` and ``unit``)."""
    if isinstance(node, Mapping):
        if "unit" in node and "value" in node and "scorer" not in node:
            yield location, node
        for key, child in node.items():
            if key in ("parameters", "declared_conditions", "volatile"):
                continue
            yield from _walk_quantities(child, f"{location}/{key}")
    elif isinstance(node, list):
        for index, child in enumerate(node):
            yield from _walk_quantities(child, f"{location}/{index}")


def _walk_keys(node: Any, location: str) -> Iterator[tuple[str, str]]:
    if isinstance(node, Mapping):
        for key, child in node.items():
            yield f"{location}/{key}", str(key)
            yield from _walk_keys(child, f"{location}/{key}")
    elif isinstance(node, list):
        for index, child in enumerate(node):
            yield from _walk_keys(child, f"{location}/{index}")


def _prohibited(text: str) -> str | None:
    for token in text.replace("-", "_").replace(".", "_").lower().split("_"):
        if token in _PROHIBITED_TOKENS:
            return token
    return None


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= _RELATIVE_TOLERANCE * max(1.0, abs(a), abs(b))


def _conversion_factor(source_unit: str, target_unit: str) -> float | None:
    for table in _CONVERSION_TABLES:
        if source_unit in table and target_unit in table:
            return table[source_unit] / table[target_unit]
    return None


def _check_quantity(location: str, quantity: Mapping[str, Any]) -> list[str]:
    problems: list[str] = []
    value = quantity.get("value")
    unit = quantity.get("unit")
    source = quantity.get("source")
    if isinstance(source, Mapping) and isinstance(value, (int, float)):
        factor = source.get("conversion_factor")
        source_value = source.get("value")
        source_unit = source.get("unit")
        if isinstance(source_unit, str) and isinstance(unit, str):
            expected = _conversion_factor(source_unit, unit)
            if source_unit == unit and isinstance(factor, (int, float)) and factor != 1:
                problems.append(
                    f"{location}: same unit {unit!r} needs conversion_factor 1"
                )
            elif (
                expected is not None
                and isinstance(factor, (int, float))
                and not _close(float(factor), expected)
            ):
                problems.append(
                    f"{location}: conversion_factor {factor} from {source_unit} "
                    f"to {unit} should be {expected!r}"
                )
        if (
            isinstance(source_value, (int, float))
            and isinstance(factor, (int, float))
            and not _close(float(source_value) * float(factor), float(value))
        ):
            problems.append(
                f"{location}: value {value} is not source.value {source_value} "
                f"times conversion_factor {factor}"
            )
    uncertainty = quantity.get("uncertainty")
    if isinstance(uncertainty, Mapping) and uncertainty.get("unit") != unit:
        problems.append(
            f"{location}: uncertainty unit must equal the quantity unit {unit!r}"
        )
    return problems


def _semantic_problems(bundle: Mapping[str, Any]) -> list[str]:
    problems: list[str] = []
    acquisitions: dict[str, Mapping[str, Any]] = {}
    calculations: dict[str, Mapping[str, Any]] = {}
    for kind, key, store in (
        ("acquisitions", "acquisition_id", acquisitions),
        ("calculations", "calculation_id", calculations),
        ("findings", "finding_id", {}),
    ):
        for index, item in enumerate(bundle.get(kind, [])):
            identifier = item[key]
            if identifier in store:
                problems.append(f"/{kind}/{index}: duplicate {key} {identifier!r}")
            store[identifier] = item

    # Reference integrity and acyclic calculation inputs.
    graph: dict[str, list[str]] = {}
    for index, calc in enumerate(bundle.get("calculations", [])):
        edges = graph.setdefault(calc["calculation_id"], [])
        for position, ref in enumerate(calc["inputs"]):
            where = f"/calculations/{index}/inputs/{position}"
            if "acquisition_id" in ref and ref["acquisition_id"] not in acquisitions:
                problems.append(
                    f"{where}: unknown acquisition_id {ref['acquisition_id']!r}"
                )
            if "calculation_id" in ref:
                if ref["calculation_id"] not in calculations:
                    problems.append(
                        f"{where}: unknown calculation_id {ref['calculation_id']!r}"
                    )
                else:
                    edges.append(ref["calculation_id"])
    state: dict[str, int] = {}

    def visit(node: str) -> bool:
        if state.get(node) == 1:
            return True
        if state.get(node) == 2:
            return False
        state[node] = 1
        cyclic = any(visit(child) for child in graph.get(node, []))
        state[node] = 2
        return cyclic

    for node in sorted(graph):
        if node not in state and visit(node):
            problems.append(f"/calculations: input cycle through {node!r}")

    for index, finding in enumerate(bundle.get("findings", [])):
        where = f"/findings/{index}"
        for calc_id in finding["calculation_ids"]:
            if calc_id not in calculations:
                problems.append(
                    f"{where}/calculation_ids: unknown calculation_id {calc_id!r}"
                )
        subject = finding["subject"]
        subject_acquisitions = list(subject.get("acquisition_ids", []))
        if "acquisition_id" in subject:
            subject_acquisitions.append(subject["acquisition_id"])
        for acq_id in subject_acquisitions:
            if acq_id not in acquisitions:
                problems.append(f"{where}/subject: unknown acquisition_id {acq_id!r}")
        vocabulary = finding.get("status_vocabulary")
        if (
            isinstance(vocabulary, Mapping)
            and finding["status"] not in vocabulary["statuses"]
        ):
            problems.append(
                f"{where}/status: {finding['status']!r} is not in vocabulary "
                f"{vocabulary['id']} {vocabulary['version']}"
            )
        for text_location, text in [
            (f"{where}/status", finding["status"]),
            (f"{where}/domain", finding["domain"]),
        ] + [
            (f"{where}/reasons/{i}", r)
            for i, r in enumerate(finding.get("reasons", []))
        ]:
            token = _prohibited(text)
            if token is not None:
                problems.append(
                    f"{text_location}: prohibited claim word {token!r} in {text!r}"
                )
        for position, score in enumerate(finding.get("scores", [])):
            if (
                score["name"].endswith(_ERROR_RATE_SUFFIXES)
                and score["calibration_status"] == "not_applicable"
            ):
                problems.append(
                    f"{where}/scores/{position}: {score['name']} has error-rate semantics; "
                    "calibration_status cannot be not_applicable"
                )

    for index, acq in enumerate(bundle.get("acquisitions", [])):
        rt = acq.get("native_spectrum", {}).get("retention_time")
        if isinstance(rt, Mapping):
            unit = rt.get("unit")
            if unit not in _TIME_UNITS_IN_SECONDS and not (
                unit == "unknown" and rt.get("value") is None
            ):
                problems.append(
                    f"/acquisitions/{index}/native_spectrum/retention_time: unit {unit!r} "
                    "is not a time unit (a value with an unknown unit is refused)"
                )

    for location, key in _walk_keys(
        {k: v for k, v in bundle.items() if k != "volatile"}, ""
    ):
        if "/parameters/" in location or "/declared_conditions/" in location:
            continue
        token = _prohibited(key)
        if token is not None:
            problems.append(
                f"{location}: prohibited claim word {token!r} in field name"
            )

    for location, quantity in _walk_quantities(bundle, ""):
        problems.extend(_check_quantity(location, quantity))

    declared = bundle.get("content_digest")
    if isinstance(declared, Mapping):
        actual = compute_content_digest(bundle)
        if declared.get("hex") != actual["hex"]:
            problems.append(
                f"/content_digest: declared {declared.get('hex')} but computed {actual['hex']}"
            )
    return problems


def check_bundle(bundle: Any) -> list[str]:
    """Return every conformance problem in ``bundle``; an empty list conforms."""
    validator = Draft202012Validator(load_schema())
    structural = sorted(
        validator.iter_errors(bundle), key=lambda error: list(error.absolute_path)
    )
    if structural:
        return [
            f"/{'/'.join(str(p) for p in error.absolute_path)}: {error.message}"
            for error in structural
        ]
    major = int(str(bundle["contract_version"]).split(".")[0])
    if major != CONTRACT_MAJOR:  # pragma: no cover - the schema pins major 1
        return [f"/contract_version: unsupported major version {major}"]
    return _semantic_problems(bundle)


def main(argv: list[str] | None = None) -> int:
    paths = list(sys.argv[1:] if argv is None else argv)
    if not paths:
        print("usage: conformance.py bundle.json [more.json ...]", file=sys.stderr)
        return 2
    failed = False
    for name in paths:
        try:
            document = json.loads(Path(name).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"{name}: unreadable: {exc}", file=sys.stderr)
            return 2
        problems = check_bundle(document)
        for problem in problems:
            print(f"{name}: {problem}")
        if problems:
            failed = True
        else:
            print(
                f"{name}: conforms to analytical-evidence {document['contract_version']}"
            )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
