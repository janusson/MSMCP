"""Contradictory and equivalent declarations in library records (#125).

A record may declare one field under several spellings, or repeat a key.  Every
declaration stays in ``metadata``.  These tests pin what those declarations
establish: equivalent declarations resolve to one value; contradictory ones are
``ambiguous`` and supply no scalar value and no gate outcome; uninterpretable
ones are ``invalid``; absent declarations are ``absent``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from msmcp import security
from msmcp.instruments import get_profile
from msmcp.library import resolve_declarations
from msmcp.security import SecurityPolicy
from msmcp.tools.search import (
    QueryContext,
    SearchRequest,
    _assess_eligibility,
    _run_scan,
)

QUERY_PEAKS: list[tuple[float, float]] = [
    (110.0713, 40.0),
    (120.0808, 100.0),
    (136.0757, 60.0),
    (138.0662, 420.0),
]

EQUIVALENT: list[tuple[str, dict[str, str], Any]] = [
    ("name", {"NAME": "Caffeine", "COMPOUND": "  caffeine "}, "Caffeine"),
    ("formula", {"FORMULA": "C8H10N4O2", "MF": "C8 H10 N4 O2"}, "C8H10N4O2"),
    ("formula", {"FORMULA": "C8H10N4O2", "MOLFORMULA": "N4C8H10O2"}, "C8H10N4O2"),
    ("polarity", {"IONMODE": "P", "POLARITY": "positive"}, "positive"),
    ("precursor_mz", {"PRECURSORMZ": "300.1", "PMZ": "300.100"}, 300.1),
    ("charge", {"CHARGE": "2+", "Z": "+2"}, 2),
    ("adduct", {"ADDUCT": "[M+H]+", "IONTYPE": "M+H"}, "MH"),
]

AMBIGUOUS: list[tuple[str, dict[str, str]]] = [
    ("name", {"NAME": "Caffeine", "COMPOUND": "Theophylline"}),
    ("formula", {"FORMULA": "C8H10N4O2", "MF": "CH4"}),
    ("formula", {"FORMULA": "C8H10N4O2", "MF": "C8H10N4O2[13C]"}),
    ("polarity", {"IONMODE": "P", "POLARITY": "N"}),
    ("precursor_mz", {"PRECURSORMZ": "300.1", "PMZ": "300.2"}),
    ("charge", {"CHARGE": "2+", "Z": "2-"}),
    ("adduct", {"ADDUCT": "[M+H]+", "IONTYPE": "[M+Na]+"}),
]

INVALID: list[tuple[str, dict[str, str]]] = [
    ("formula", {"FORMULA": "C8H10N4O2[13C]"}),
    ("formula", {"FORMULA": "C0H4"}),
    ("formula", {"FORMULA": "Xx2"}),
    ("polarity", {"IONMODE": "X"}),
    ("precursor_mz", {"PRECURSORMZ": "0"}),
    ("precursor_mz", {"PRECURSORMZ": "inf"}),
    ("precursor_mz", {"PRECURSORMZ": "nan"}),
    ("precursor_mz", {"PRECURSORMZ": "-5"}),
    ("precursor_mz", {"PRECURSORMZ": "abc"}),
    ("charge", {"CHARGE": "0"}),
    ("charge", {"CHARGE": "two"}),
]


class TestResolution:
    def test_no_declarations_are_absent(self) -> None:
        resolved = resolve_declarations({})
        assert {r.status for r in resolved.values()} == {"absent"}
        assert all(r.value is None for r in resolved.values())

    def test_single_declarations_are_declared(self) -> None:
        resolved = resolve_declarations(
            {
                "NAME": "A",
                "FORMULA": "C2H6",
                "IONMODE": "P",
                "PRECURSORMZ": "300.1",
                "CHARGE": "2+",
                "ADDUCT": "[M+H]+",
            }
        )
        assert resolved["name"].status == "declared"
        assert resolved["formula"].value == "C2H6"
        assert resolved["polarity"].value == "positive"
        assert resolved["precursor_mz"].value == pytest.approx(300.1)
        assert resolved["charge"].value == 2
        assert resolved["adduct"].value == "MH"
        assert resolved["formula"].declarations == (("FORMULA", "C2H6"),)

    @pytest.mark.parametrize(("field", "metadata", "value"), EQUIVALENT)
    def test_equivalent_declarations_resolve_to_one_value(
        self, field: str, metadata: dict[str, str], value: Any
    ) -> None:
        resolution = resolve_declarations(metadata)[field]
        assert resolution.status == "equivalent"
        assert resolution.value == value
        assert resolution.unusable == 0

    @pytest.mark.parametrize(("field", "metadata"), AMBIGUOUS)
    def test_contradictory_declarations_are_ambiguous_with_no_gate_value(
        self, field: str, metadata: dict[str, str]
    ) -> None:
        resolution = resolve_declarations(metadata)[field]
        assert resolution.status == "ambiguous"
        if field != "name":  # a name keeps a display spelling; nothing else does
            assert resolution.value is None
        assert resolution.declarations  # every spelling is still visible

    @pytest.mark.parametrize(("field", "metadata"), INVALID)
    def test_uninterpretable_declarations_are_invalid(
        self, field: str, metadata: dict[str, str]
    ) -> None:
        resolution = resolve_declarations(metadata)[field]
        assert resolution.status == "invalid"
        assert resolution.value is None

    def test_one_usable_and_one_unusable_declaration_is_declared_and_counted(
        self,
    ) -> None:
        resolution = resolve_declarations({"POLARITY": "N", "IONMODE": "X"})["polarity"]
        assert resolution.status == "declared"
        assert resolution.value == "negative"
        assert resolution.unusable == 1

    def test_declarations_keep_source_order(self) -> None:
        resolution = resolve_declarations({"MF": "C1", "FORMULA": "C2"})["formula"]
        assert resolution.declarations == (("MF", "C1"), ("FORMULA", "C2"))

    def test_unsupported_formula_is_never_equivalent_to_its_plain_form(self) -> None:
        # Isotope labels are not interpreted, so they cannot be collapsed.
        resolution = resolve_declarations(
            {"FORMULA": "C8H10N4O2", "MF": "C8H10N4O2[13C]"}
        )["formula"]
        assert resolution.status == "ambiguous"

    def test_keys_are_normalised_across_case_punctuation_and_length(self) -> None:
        # Spelling variants collapse to the same field key; a key longer than
        # the memoisation threshold takes the uncached path with the same result.
        long_key = "Precursor_mz" + "!" * 120
        resolved = resolve_declarations(
            {
                "ion mode": "P",
                "Pre-Cursor Charge": "2+",
                long_key: "300.1",
                "Adduct": "[M+H]+",
                "Name ": "Caffeine",
            }
        )
        assert resolved["name"].value == "Caffeine"
        assert resolved["polarity"].value == "positive"
        assert resolved["precursor_mz"].value == pytest.approx(300.1)
        assert resolved["charge"].value == 2
        assert resolved["adduct"].value == "MH"
        assert resolved["formula"].status == "absent"

    def test_unrelated_bare_values_are_ignored_before_declaration_parsing(self) -> None:
        # Keys this module does not interpret are skipped without touching values.
        metadata: dict[str, Any] = {
            "COMMENT": "not a declaration",
            "NAME": "  ",
            "OPAQUE": None,
        }
        resolved = resolve_declarations(metadata)
        assert resolved["name"].status == "absent"
        assert resolved["precursor_mz"].status == "absent"


_ITEMS: list[tuple[str, str]] = [
    ("FORMULA", "C8H10N4O2"),
    ("MF", "C8 H10 N4 O2"),
    ("IONMODE", "P"),
    ("POLARITY", "N"),
    ("PRECURSORMZ", "300.1"),
    ("PMZ", "300.100"),
    ("CHARGE", "2+"),
    ("Z", "-2"),
    ("ADDUCT", "[M+H]+"),
    ("IONTYPE", "[M+Na]+"),
    ("NAME", "Caffeine"),
    ("COMPOUND", "caffeine"),
]


def _snapshot(metadata: dict[str, str]) -> dict[str, tuple[str, object, int]]:
    return {
        field: (r.status, r.value, r.unusable)
        for field, r in resolve_declarations(metadata).items()
    }


class TestOrderIndependence:
    @settings(max_examples=80, deadline=None)
    @given(order=st.permutations(_ITEMS))
    def test_resolution_does_not_depend_on_declaration_order(
        self, order: list[tuple[str, str]]
    ) -> None:
        reference = _snapshot(dict(_ITEMS))
        assert _snapshot(dict(order)) == reference


def _assess(metadata: dict[str, str], **context: Any) -> dict[str, Any]:
    query = QueryContext(
        ms_level=2,
        precursor_mz=context.pop("precursor_mz", 100.0),
        polarity=context.pop("polarity", "positive"),
        source="file",
        **context,
    )
    candidate = {
        "precursor_mz": _scalar_precursor(metadata),
        "polarity": None,
        "metadata": metadata,
    }
    return _assess_eligibility(query, candidate, get_profile(None))


def _scalar_precursor(metadata: dict[str, str]) -> float | None:
    """A scalar the reader would supply for a precursor with one declaration."""
    resolved = resolve_declarations(metadata)["precursor_mz"]
    if resolved.status in {"declared", "equivalent"} and isinstance(
        resolved.value, float
    ):
        return resolved.value
    return None


class TestEligibilityUnderContradiction:
    def test_ambiguous_polarity_is_unknown_not_matched_and_not_excluded(self) -> None:
        result = _assess({"IONMODE": "P", "POLARITY": "N", "PRECURSORMZ": "100.0"})
        assert result["status"] == "unknown"
        assert "reference polarity ambiguous" in str(result["reason"])
        assert "polarity" in result["ambiguous_fields"]

    def test_ambiguous_polarity_cannot_bypass_a_definitive_precursor_exclusion(
        self,
    ) -> None:
        result = _assess({"IONMODE": "P", "POLARITY": "N", "PRECURSORMZ": "900.0"})
        assert result["status"] == "excluded"
        assert "precursor outside declared tolerance" in str(result["reason"])

    def test_ambiguous_precursor_gives_no_precursor_evidence(self) -> None:
        result = _assess({"PRECURSORMZ": "100.0", "PMZ": "200.0"})
        assert result["status"] == "unknown"
        assert "reference precursor m/z ambiguous" in str(result["reason"])
        assert result["precursor_applied"] is False

    def test_ambiguous_charge_and_adduct_are_unknown(self) -> None:
        charge = _assess({"CHARGE": "2+", "Z": "2-", "PRECURSORMZ": "100.0"}, charge=2)
        assert charge["status"] == "unknown"
        assert "reference charge ambiguous" in str(charge["reason"])

        adduct = _assess(
            {"ADDUCT": "[M+H]+", "IONTYPE": "[M+Na]+", "PRECURSORMZ": "100.0"},
            adduct="[M+H]+",
        )
        assert adduct["status"] == "unknown"
        assert "reference adduct ambiguous" in str(adduct["reason"])

    def test_reason_text_never_contains_the_declared_values(self) -> None:
        # Contradictory P and N declarations: the reason names the field only.
        result = _assess({"IONMODE": "P", "POLARITY": "N", "PRECURSORMZ": "100.0"})
        reason = str(result["reason"])
        assert reason == "reference polarity ambiguous"
        assert "P" not in reason and "N" not in reason

    def test_single_unambiguous_mismatch_is_still_excluded(self) -> None:
        result = _assess({"IONMODE": "N", "PRECURSORMZ": "100.0"})
        assert result["status"] == "excluded"
        assert result["reason"] == "polarity mismatch"

    def test_ambiguous_name_alone_does_not_change_the_gate_outcome(self) -> None:
        result = _assess(
            {"NAME": "A", "COMPOUND": "B", "IONMODE": "P", "PRECURSORMZ": "100.0"}
        )
        assert result["status"] == "matched"
        assert result["ambiguous_fields"] == ("name",)


MSP_WITH_CONTRADICTION = """\
Name: Ambiguous candidate
IonMode: P
Polarity: N
PrecursorMZ: 100.0000
Num Peaks: 4
110.0713 40.0
120.0808 100.0
136.0757 60.0
138.0662 420.0

Name: Clean candidate
Ion_mode: P
PrecursorMZ: 100.0000
Num Peaks: 4
110.0713 40.0
120.0808 100.0
136.0757 60.0
138.0662 420.0
"""

MSP_CLEAN = MSP_WITH_CONTRADICTION.split("\n\n")[1]


def _run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str
) -> tuple[str, dict[str, Any], Any]:
    monkeypatch.setattr(
        security, "DEFAULT_POLICY", SecurityPolicy(allowed_root=tmp_path)
    )
    library = tmp_path / "library.msp"
    library.write_text(text, encoding="utf-8")
    context = QueryContext(
        ms_level=2,
        precursor_mz=100.0,
        polarity="positive",
        source="file",
    )
    outcome = _run_scan(
        SearchRequest(
            database_file=str(library),
            experimental_peaks=tuple(QUERY_PEAKS),
            experimental_file="query.mgf",
            query_context=context,
            query_polarity="positive",
        )
    )
    return outcome.report, outcome.provenance.to_dict()["parameters"], outcome


class TestReportAndProvenance:
    def test_contradictions_are_reported_and_counted_under_policy_v2(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        report, parameters, _ = _run(tmp_path, monkeypatch, MSP_WITH_CONTRADICTION)

        assert parameters["eligibility_policy"] == (
            "ms2_precursor_polarity_charge_adduct.v2"
        )
        assert parameters["library_ambiguous_declarations"] == {"polarity": 1}
        assert "Contradictory library declarations are not resolved" in report
        assert "polarity" in report
        assert parameters["eligibility_counts"]["unknown"] == 1
        assert parameters["eligibility_counts"]["matched"] == 1

    def test_clean_library_has_no_contradiction_entries(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        report, parameters, _ = _run(tmp_path, monkeypatch, MSP_CLEAN)

        assert "library_ambiguous_declarations" not in parameters
        assert "Contradictory library declarations" not in report

    def test_contradictory_alternatives_are_not_rendered_into_the_report(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The display name is the NAME spelling; the conflicting COMPOUND text is
        # kept in metadata only and must not reach the report.
        hostile = "|`<injected>`| ZZ-MARKUP"
        text = (
            "Name: Display name\n"
            f"Compound: {hostile}\n"
            "Num Peaks: 4\n110.0713 40.0\n120.0808 100.0\n136.0757 60.0\n"
            "138.0662 420.0\n"
            "IonMode: P\nPrecursorMZ: 100.0\n\n"
        )
        report, parameters, outcome = _run(tmp_path, monkeypatch, text)
        assert hostile not in report
        assert "ZZ-MARKUP" not in report
        assert parameters["library_ambiguous_declarations"] == {"name": 1}
        assert "Display name" in report
        assert outcome is not None
