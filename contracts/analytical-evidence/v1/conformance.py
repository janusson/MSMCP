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
import re
import sys
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

__all__ = [
    "CONTRACT_MAJOR",
    "CONTRACT_MINOR",
    "CONVERSION_RELATIVE_TOLERANCE",
    "MAX_SAFE_INTEGER",
    "SCHEMA_PATH",
    "canonical_bytes",
    "check_bundle",
    "compute_content_digest",
    "load_schema",
]

SCHEMA_PATH = Path(__file__).with_name("analytical-evidence.schema.json")
CONTRACT_MAJOR = 1
CONTRACT_MINOR = 0
MAX_SAFE_INTEGER = (1 << 53) - 1
CONVERSION_RELATIVE_TOLERANCE = 1e-12
_NUMERIC_STRING_RE = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?")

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
_UNIT_DIMENSIONS: dict[str, str] = {
    **{unit: "time" for unit in _TIME_UNITS_IN_SECONDS},
    **{unit: "mass" for unit in _MASS_UNITS_IN_DA},
    "m/z": "mass_to_charge",
    "eV": "energy",
    "NCE": "dimensionless",
    "%": "dimensionless",
    "ppm": "dimensionless",
    "dimensionless": "dimensionless",
    "count": "count",
}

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


def load_schema() -> dict[str, Any]:
    """Return the contract schema as a mapping."""
    loaded: dict[str, Any] = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    return loaded


# ---------------------------------------------------------------------------
# Canonical serialisation (contract canonical JSON profile)
# ---------------------------------------------------------------------------
# The profile uses RFC 8785-style layout for finite IEEE-754 binary64 numbers
# and UTF-16BE object-key ordering.  It does not claim full RFC 8785 compliance;
# the supported profile and fixed vectors are documented in README and tested
# here.  Serialization is independent of ambient decimal precision/rounding.
def _canonical_number(value: int | float) -> str:
    """Serialise a contract-portable JSON number deterministically."""
    if isinstance(value, bool):  # pragma: no cover - guarded by caller
        raise TypeError("booleans are not numbers here")
    if isinstance(value, int):
        if abs(value) > MAX_SAFE_INTEGER:
            raise ValueError(
                "integers outside the portable range "
                "[-9007199254740991, 9007199254740991] are not supported"
            )
        return str(value)
    if not isinstance(value, float):
        raise TypeError(f"unsupported numeric type: {type(value).__name__}")
    if not math.isfinite(value):
        raise ValueError("NaN and infinity are not JSON numbers; use null")
    if value == 0:
        return "0"
    sign = "-" if value < 0 else ""
    text = repr(abs(value)).lower()
    if "e" in text:
        mantissa, exponent_text = text.split("e", 1)
        exponent = int(exponent_text)
    else:
        mantissa = text
        exponent = 0
    if "." in mantissa:
        whole, fraction = mantissa.split(".", 1)
        digits = whole + fraction
        exponent -= len(fraction)
    else:
        digits = mantissa
    digits = digits.lstrip("0") or "0"
    while len(digits) > 1 and digits.endswith("0"):
        digits = digits[:-1]
        exponent += 1
    k = len(digits)
    n = exponent + k  # value = 0.digits * 10**n
    if k <= n <= 21:
        rendered = digits + "0" * (n - k)
    elif 0 < n <= 21:
        rendered = digits[:n] + "." + digits[n:]
    elif -6 < n <= 0:
        rendered = "0." + "0" * (-n) + digits
    else:
        e = n - 1
        mantissa_text = digits if k == 1 else digits[0] + "." + digits[1:]
        rendered = f"{mantissa_text}e{'+' if e > 0 else '-'}{abs(e)}"
    return sign + rendered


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
    """Return deterministic UTF-8 canonical serialisation for the contract profile."""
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


def _numeric_problems(node: Any, location: str = "") -> list[str]:
    """Validate the supported numeric profile for every nested JSON value."""
    problems: list[str] = []
    if isinstance(node, Mapping):
        for key, child in node.items():
            problems.extend(_numeric_problems(child, f"{location}/{key}"))
    elif isinstance(node, (list, tuple)):
        for index, child in enumerate(node):
            problems.extend(_numeric_problems(child, f"{location}/{index}"))
    elif isinstance(node, bool) or node is None or isinstance(node, str):
        return problems
    elif isinstance(node, int):
        if abs(node) > MAX_SAFE_INTEGER:
            problems.append(
                f"{location or '/'}: integer {node} is outside the portable "
                "integer range [-9007199254740991, 9007199254740991]"
            )
    elif isinstance(node, float):
        if not math.isfinite(node):
            problems.append(
                f"{location or '/'}: non-finite numeric value {node!r} is outside "
                "the supported finite binary64 numeric domain"
            )
    else:
        problems.append(
            f"{location or '/'}: unsupported numeric/JSON value type {type(node).__name__}"
        )
    return problems


def _parse_contract_number(value: Any) -> float | None:
    """Return a finite float for a permitted number/numeric string, else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        if abs(value) > MAX_SAFE_INTEGER:
            return None
        return float(value)
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        if _NUMERIC_STRING_RE.fullmatch(value) is None:
            return None
        try:
            parsed = float(value)
        except (ValueError, OverflowError):
            return None
        return parsed if math.isfinite(parsed) else None
    return None


def _unit_dimension(unit: str) -> tuple[str | None, ...] | None:
    parts = unit.split("·")
    dimensions = tuple(_UNIT_DIMENSIONS.get(part) for part in parts)
    if any(dimension is None for dimension in dimensions):
        return None
    return dimensions


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= CONVERSION_RELATIVE_TOLERANCE * max(1.0, abs(a), abs(b))


def _conversion_factor(source_unit: str, target_unit: str) -> float | None:
    for table in _CONVERSION_TABLES:
        if source_unit in table and target_unit in table:
            return table[source_unit] / table[target_unit]
    return None


def _is_process_local_handle(value: Any) -> bool:
    return isinstance(value, str) and value.casefold().startswith("ptr:")


def _check_quantity(location: str, quantity: Mapping[str, Any]) -> list[str]:
    problems: list[str] = []
    value = quantity.get("value")
    unit = quantity.get("unit")
    source = quantity.get("source")
    if isinstance(source, Mapping):
        factor_raw = source.get("conversion_factor")
        source_value_raw = source.get("value")
        source_unit = source.get("unit")
        source_value = _parse_contract_number(source_value_raw)
        factor = _parse_contract_number(factor_raw)
        if source_value is None:
            problems.append(
                f"{location}/source/value: {source_value_raw!r} is not a "
                "permitted finite numeric representation"
            )
        if factor is None:
            problems.append(
                f"{location}/source/conversion_factor: {factor_raw!r} is not a "
                "permitted finite positive number"
            )
        if isinstance(source_unit, str) and isinstance(unit, str):
            if source_unit == unit:
                if factor is not None and not _close(factor, 1.0):
                    problems.append(
                        f"{location}: same unit {unit!r} needs conversion_factor 1"
                    )
            else:
                source_dim = _unit_dimension(source_unit)
                target_dim = _unit_dimension(unit)
                if (
                    source_dim is not None
                    and target_dim is not None
                    and source_dim != target_dim
                ):
                    problems.append(
                        f"{location}: conversion from {source_unit!r} "
                        f"(dimension {source_dim!r}) to {unit!r} "
                        f"(dimension {target_dim!r}) is not dimensionally compatible"
                    )
                else:
                    expected = _conversion_factor(source_unit, unit)
                    if (
                        expected is not None
                        and factor is not None
                        and not _close(factor, expected)
                    ):
                        problems.append(
                            f"{location}: conversion_factor {factor_raw} from "
                            f"{source_unit} to {unit} should be {expected!r}"
                        )
        target_value = _parse_contract_number(value) if value is not None else None
        if (
            source_value is not None
            and factor is not None
            and target_value is not None
            and not _close(source_value * factor, target_value)
        ):
            problems.append(
                f"{location}: value {value} is not source.value {source_value_raw} "
                f"times conversion_factor {factor_raw}"
            )
    uncertainty = quantity.get("uncertainty")
    if isinstance(uncertainty, Mapping):
        if uncertainty.get("unit") != unit:
            problems.append(
                f"{location}: uncertainty unit must equal the quantity unit {unit!r}"
            )
        kind = uncertainty.get("kind")
        if kind == "confidence_interval":
            lower = _parse_contract_number(uncertainty.get("lower"))
            upper = _parse_contract_number(uncertainty.get("upper"))
            level = _parse_contract_number(uncertainty.get("level"))
            if lower is None or upper is None:
                problems.append(
                    f"{location}/uncertainty: confidence_interval bounds must be "
                    "finite numbers"
                )
            elif lower > upper:
                problems.append(
                    f"{location}/uncertainty: confidence_interval lower bound "
                    f"{lower!r} exceeds upper bound {upper!r}"
                )
            if level is None or not 0.0 < level < 1.0:
                problems.append(
                    f"{location}/uncertainty: confidence_interval level must be "
                    "finite and strictly between 0 and 1"
                )
        elif kind == "expanded_uncertainty":
            coverage = _parse_contract_number(uncertainty.get("coverage_factor"))
            value_num = _parse_contract_number(uncertainty.get("value"))
            if coverage is None or value_num is None:
                problems.append(
                    f"{location}/uncertainty: expanded_uncertainty requires finite "
                    "numeric value and coverage_factor"
                )
        elif kind == "standard_uncertainty" and (
            _parse_contract_number(uncertainty.get("value")) is None
        ):
            problems.append(
                f"{location}/uncertainty: standard_uncertainty requires a "
                "finite numeric value"
            )
    return problems


def _semantic_problems(bundle: Mapping[str, Any]) -> list[str]:
    problems = _numeric_problems(bundle, "")
    if problems:
        # Numeric portability is validated recursively for every bundle,
        # independently of the optional content digest; stop before arithmetic
        # or canonical serialization so no ambient float/decimal edge escapes.
        return problems

    acquisitions: dict[str, Mapping[str, Any]] = {}
    calculations: dict[str, Mapping[str, Any]] = {}
    findings: dict[str, Mapping[str, Any]] = {}
    for kind, key, store in (
        ("acquisitions", "acquisition_id", acquisitions),
        ("calculations", "calculation_id", calculations),
        ("findings", "finding_id", findings),
    ):
        for index, item in enumerate(bundle.get(kind, [])):
            identifier = item[key]
            if _is_process_local_handle(identifier):
                problems.append(
                    f"/{kind}/{index}: process-local handle {identifier!r} is "
                    "not a portable identifier"
                )
            if identifier in store:
                problems.append(f"/{kind}/{index}: duplicate {key} {identifier!r}")
            store[identifier] = item

    def check_claim(text_location: str, text: str) -> None:
        token = _prohibited(text)
        if token is not None:
            problems.append(
                f"{text_location}: prohibited claim word {token!r} in {text!r}"
            )

    # Claim vocabulary applies to producer-scoped, semantically meaningful
    # identifiers.  Opaque/external identifiers such as native_spectrum.native_id,
    # reference_id, feature_id and candidate_id are deliberately exempt.
    for index, acq in enumerate(bundle.get("acquisitions", [])):
        check_claim(f"/acquisitions/{index}/acquisition_id", acq["acquisition_id"])
        group = acq.get("acquisition_group_id")
        if isinstance(group, str) and _is_process_local_handle(group):
            problems.append(
                f"/acquisitions/{index}/acquisition_group_id: process-local handle "
                f"{group!r} is not portable"
            )
        native = acq.get("native_spectrum")
        if isinstance(native, Mapping):
            native_id = native.get("native_id")
            if _is_process_local_handle(native_id):
                problems.append(
                    f"/acquisitions/{index}/native_spectrum/native_id: "
                    f"process-local handle {native_id!r} is not a portable native "
                    "spectrum identifier"
                )
    for index, calc in enumerate(bundle.get("calculations", [])):
        check_claim(f"/calculations/{index}/calculation_id", calc["calculation_id"])
        check_claim(f"/calculations/{index}/operation", calc["operation"])
        method = calc.get("method")
        if isinstance(method, Mapping):
            check_claim(f"/calculations/{index}/method/id", method["id"])
    for index, finding in enumerate(bundle.get("findings", [])):
        check_claim(f"/findings/{index}/finding_id", finding["finding_id"])
        subject = finding["subject"]
        for field in ("series_id", "observation_id"):
            if field in subject:
                check_claim(f"/findings/{index}/subject/{field}", subject[field])
        for field in (
            "feature_id",
            "candidate_id",
            "reference_id",
            "series_id",
            "observation_id",
        ):
            if field in subject and _is_process_local_handle(subject[field]):
                problems.append(
                    f"/findings/{index}/subject/{field}: process-local handle "
                    f"{subject[field]!r} is not a portable reference"
                )
        criteria = finding.get("criteria")
        if isinstance(criteria, Mapping):
            check_claim(f"/findings/{index}/criteria/id", criteria["id"])
        vocabulary = finding.get("status_vocabulary")
        if isinstance(vocabulary, Mapping):
            check_claim(f"/findings/{index}/status_vocabulary/id", vocabulary["id"])
            for position, status_text in enumerate(vocabulary.get("statuses", [])):
                check_claim(
                    f"/findings/{index}/status_vocabulary/statuses/{position}",
                    status_text,
                )
        check_claim(f"/findings/{index}/status", finding["status"])
        check_claim(f"/findings/{index}/domain", finding["domain"])
        for position, reason in enumerate(finding.get("reasons", [])):
            check_claim(f"/findings/{index}/reasons/{position}", reason)

    # Reference integrity and acyclic calculation inputs.
    graph: dict[str, list[str]] = {}
    direct_acquisitions: dict[str, set[str]] = {}
    for index, calc in enumerate(bundle.get("calculations", [])):
        calc_id = calc["calculation_id"]
        edges = graph.setdefault(calc_id, [])
        direct = direct_acquisitions.setdefault(calc_id, set())
        for position, ref in enumerate(calc["inputs"]):
            where = f"/calculations/{index}/inputs/{position}"
            if "acquisition_id" in ref and ref["acquisition_id"] not in acquisitions:
                problems.append(
                    f"{where}: unknown acquisition_id {ref['acquisition_id']!r}"
                )
            elif "acquisition_id" in ref:
                direct.add(ref["acquisition_id"])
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

    closure_cache: dict[str, set[str]] = {}

    def acquisition_closure(
        calc_id: str, seen: frozenset[str] = frozenset()
    ) -> set[str]:
        if calc_id in closure_cache:
            return set(closure_cache[calc_id])
        if calc_id in seen or calc_id not in calculations:
            return set()
        result = set(direct_acquisitions.get(calc_id, set()))
        next_seen = seen | {calc_id}
        for child in graph.get(calc_id, []):
            result.update(acquisition_closure(child, next_seen))
        closure_cache[calc_id] = result
        return set(result)

    for index, finding in enumerate(bundle.get("findings", [])):
        where = f"/findings/{index}"
        valid_calc_ids: list[str] = []
        for calc_id in finding["calculation_ids"]:
            if calc_id not in calculations:
                problems.append(
                    f"{where}/calculation_ids: unknown calculation_id {calc_id!r}"
                )
            else:
                valid_calc_ids.append(calc_id)
        subject = finding["subject"]
        subject_acquisitions = list(subject.get("acquisition_ids", []))
        if "acquisition_id" in subject:
            subject_acquisitions.append(subject["acquisition_id"])
        for acq_id in subject_acquisitions:
            if acq_id not in acquisitions:
                problems.append(f"{where}/subject: unknown acquisition_id {acq_id!r}")
        reachable: set[str] = set()
        for calc_id in valid_calc_ids:
            reachable.update(acquisition_closure(calc_id))
        for acq_id in subject_acquisitions:
            if acq_id in acquisitions and acq_id not in reachable:
                problems.append(
                    f"{where}/subject: acquisition_id {acq_id!r} is not in the "
                    "transitive input lineage of any cited calculation"
                )
        observation_id = subject.get("observation_id")
        if isinstance(observation_id, str):
            bound_refs = set(subject_acquisitions)
            for acq_id in subject_acquisitions:
                acq = acquisitions.get(acq_id)
                if acq is not None:
                    native = acq.get("native_spectrum")
                    if isinstance(native, Mapping) and isinstance(
                        native.get("native_id"), str
                    ):
                        bound_refs.add(native["native_id"])
            if not subject_acquisitions:
                problems.append(
                    f"{where}/subject/observation_id: observation reference "
                    f"{observation_id!r} requires a subject acquisition_id to bind to"
                )
            elif observation_id not in bound_refs:
                problems.append(
                    f"{where}/subject/observation_id: {observation_id!r} does not "
                    "match a subject acquisition_id or that acquisition's "
                    "native_spectrum.native_id"
                )

        vocabulary = finding.get("status_vocabulary")
        if (
            isinstance(vocabulary, Mapping)
            and finding["status"] not in vocabulary["statuses"]
        ):
            problems.append(
                f"{where}/status: {finding['status']!r} is not in vocabulary "
                f"{vocabulary['id']} {vocabulary['version']}"
            )
        for position, score in enumerate(finding.get("scores", [])):
            check_claim(f"{where}/scores/{position}/name", score["name"])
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
    version_parts = str(bundle["contract_version"]).split(".")
    major, minor = int(version_parts[0]), int(version_parts[1])
    if major != CONTRACT_MAJOR:  # pragma: no cover - the schema pins major 1
        return [f"/contract_version: unsupported major version {major}"]
    if minor > CONTRACT_MINOR:
        return [
            f"/contract_version: unsupported minor version {minor} "
            f"for contract {CONTRACT_MAJOR}.{CONTRACT_MINOR}.x"
        ]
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
