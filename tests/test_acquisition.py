"""Independent, pinned source XML checks and adversarial metadata regressions."""

from __future__ import annotations

import hashlib
import json
import xml.etree.ElementTree as ET
from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from msmcp import ingest, mgf, mzml, security
from msmcp.acquisition import InstrumentContext, MGFAcquisition, activation_summary
from msmcp.tools import io, qc, search

DATA = Path(__file__).parent / "data" / "acquisition"
LET7 = DATA / "let7.mzML"
YEAST = DATA / "yeast.mzML"
NS = "{http://psi.hupo.org/ms/mzml}"


def context(path: Path) -> InstrumentContext:
    record = next(mzml.iter_spectra(path)).acquisition
    assert isinstance(record, InstrumentContext)
    return record


@pytest.mark.parametrize(
    ("path", "digest", "energy", "rt"),
    [
        (
            LET7,
            "77da1ed84210d5ef6fdec15304f1bb6ffbb4259117fba5e8c1e2a17326e8080a",
            22,
            14.10438,
        ),
        (
            YEAST,
            "e281957d38c443e9459ba86d717eb06b17fd90b3f27afe74d2fac2cc160c62ea",
            None,
            2655.095703125,
        ),
    ],
)
def test_source_oracle(path: Path, digest: str, energy: int | None, rt: float) -> None:
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    # Independent XPath against upstream bytes. Select a specific spectrum and
    # precursor, so a match in another scan cannot satisfy the check.
    root = ET.parse(path)
    spec = root.find(".//{*}spectrum[@index='0']")
    assert spec is not None
    activation = spec.find("{*}precursorList/{*}precursor/{*}activation")
    assert activation is not None
    terms = [e for e in activation.findall("{*}cvParam")]
    assert any(t.get("accession") == "MS:1000422" for t in terms)
    ev = activation.find("{*}cvParam[@accession='MS:1000045']")
    if energy is None:
        assert ev is None
        assert (
            activation.find("{*}userParam[@name='collision energy'][@value='45']")
            is not None
        )
    else:
        assert ev is not None
        assert (ev.get("value"), ev.get("unitAccession")) == ("22", "UO:0000266")
    record = context(path)
    p = record.precursors[0]
    assert [(t.accession, t.value, t.unit_accession) for t in p.activation] == [
        (t.get("accession"), t.get("value"), t.get("unitAccession")) for t in terms
    ]
    assert p.collision_energy_ev.value == energy
    assert p.normalized_collision_energy_percent.status == "unknown"
    scan = record.scans[0]
    assert scan.reference_source == "run" and scan.configuration_ref == "ic_0"
    assert scan.configuration
    assert "MS:1000484" in [
        t.accession for c in scan.configuration.components for t in c.terms
    ]
    assert scan.terms[0].unit_accession == "UO:0000010"
    assert float(scan.terms[0].value or "") == rt
    assert next(mzml.iter_spectra(path)).retention_time == pytest.approx(rt / 60)
    if path == LET7:
        assert p.derived_isolation_bounds_mz == pytest.approx(
            (2262.920361340041, 2264.320361316199)
        )
        assert [t.value for t in p.selected_ions[0]] == ["2263.62036132812", "3"]


def test_scoped_groups_multiple_scans_and_precursors(tmp_path: Path) -> None:
    tree = ET.parse(LET7)
    root = tree.getroot()
    groups = ET.SubElement(root, NS + "referenceableParamGroupList")
    root.remove(groups)
    root.insert(2, groups)
    group = ET.SubElement(groups, NS + "referenceableParamGroup", id="energy")
    ET.SubElement(
        group,
        NS + "cvParam",
        accession="MS:1000138",
        value="32",
        unitAccession="UO:0000187",
    )
    scanlist = root.find(".//{*}scanList")
    plist = root.find(".//{*}precursorList")
    assert scanlist is not None and plist is not None
    second = deepcopy(plist[0])
    plist.append(second)
    activation = second.find("{*}activation")
    assert activation is not None
    ionlist = second.find("{*}selectedIonList")
    assert ionlist is not None
    ion = ET.SubElement(ionlist, NS + "selectedIon")
    ET.SubElement(ion, NS + "cvParam", accession="MS:1000744", value="100")
    activation.clear()
    ET.SubElement(activation, NS + "referenceableParamGroupRef", ref="energy")
    ET.SubElement(
        activation,
        NS + "cvParam",
        accession="MS:9999999",
        name="collision energy",
        value="90",
    )
    configs = root.find("{*}instrumentConfigurationList")
    assert configs is not None
    alt = ET.SubElement(configs, NS + "instrumentConfiguration", id="IC2")
    component = ET.SubElement(
        ET.SubElement(alt, NS + "componentList"), NS + "analyzer", order="2"
    )
    ET.SubElement(component, NS + "cvParam", accession="MS:1000084")
    ET.SubElement(scanlist, NS + "scan", instrumentConfigurationRef="IC2")
    third_scan = ET.SubElement(
        scanlist, NS + "scan", instrumentConfigurationRef="missing"
    )
    ET.SubElement(third_scan, NS + "referenceableParamGroupRef", ref="unresolved")
    path = tmp_path / "multiple.mzML"
    tree.write(path)
    c = context(path)
    assert [s.reference_source for s in c.scans] == ["run", "scan", "scan"]
    assert c.scans[1].configuration is not None
    assert [t.accession for t in c.scans[1].configuration.components[0].terms] == [
        "MS:1000084"
    ]
    assert c.scans[2].configuration is None
    assert c.unresolved_groups == ("unresolved",)
    assert c.unresolved_references == ("instrumentConfigurationRef:missing",)
    first, last = c.precursors
    assert [i[0].value for i in last.selected_ions] == ["2263.62036132812", "100"]
    assert first.collision_energy_ev.value == 22
    assert last.collision_energy_ev.value is None
    assert last.normalized_collision_energy_percent.value == 32
    assert [t.group_ref for t in last.activation] == ["energy"]
    assert (
        activation_summary(c)
        == "beam-type CID, collision energy 22 eV / method unknown, collision energy 32 % NCE"
    )


@pytest.mark.parametrize(
    ("raw", "unit", "duplicate", "status"),
    [
        ("NaN", "UO:0000266", False, "invalid_value"),
        ("bad", "UO:0000266", False, "invalid_value"),
        ("30", "UO:0000187", False, "unknown_unit"),
        ("30", "", False, "unknown_unit"),
        ("30", "UO:0000266", True, "multiple_values"),
    ],
)
def test_unusable_energy(
    tmp_path: Path, raw: str, unit: str, duplicate: bool, status: str
) -> None:
    tree = ET.parse(LET7)
    a = tree.find(".//{*}activation")
    assert a is not None
    e = a.find("{*}cvParam[@accession='MS:1000045']")
    assert e is not None
    if duplicate:
        a.append(deepcopy(e))
    e.set("unitAccession", unit)
    e.set("value", raw)
    path = tmp_path / "changed.mzML"
    tree.write(path)
    p = context(path).precursors[0]
    assert p.collision_energy_ev.value is None
    assert p.collision_energy_ev.status == status


def test_sparse_mgf(tmp_path: Path) -> None:
    p = tmp_path / "sample.mgf"
    p.write_text("BEGIN IONS\nPEPMASS=170 123\nCHARGE=2-\n55 5\nEND IONS\n")
    spec = next(mgf.iter_spectra(p))
    assert spec.precursor_mz == 170 and spec.charge == 2 and spec.polarity is None
    assert isinstance(spec.acquisition, MGFAcquisition)
    assert spec.acquisition.pepmass == "170 123" and spec.acquisition.charge == "2-"
    assert spec.acquisition.mslevel is None and spec.acquisition.ionmode is None
    assert "unknown" in activation_summary(spec.acquisition)


def test_load_reference_qc_and_search_reports(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    io_tools: dict[str, Callable[..., Any]],
    qc_tools: dict[str, Callable[..., str]],
) -> None:
    for module in (io, qc, ingest, security):
        monkeypatch.setattr(
            module, "DEFAULT_POLICY", security.SecurityPolicy(allowed_root=tmp_path)
        )
    path = tmp_path / "query.mzML"
    path.write_bytes(LET7.read_bytes())
    loaded = io_tools["load_spectrum"](str(path))
    data = json.loads(loaded.model_dump_json())
    record = data["provenance"]["source_acquisition"]
    assert record["precursors"][0]["collision_energy_ev"] == {
        "value": 22,
        "status": "reported",
    }
    # The additive acquisition scopes must survive ingestion into tool output.
    assert record["run_id"] == "ru_0"
    emitted_scan = record["scans"][0]
    assert emitted_scan["configuration"]["id"] == "ic_0"
    assert [c["kind"] for c in emitted_scan["configuration"]["components"]] == [
        "source",
        "analyzer",
        "analyzer",
        "detector",
    ]
    assert len(emitted_scan["scan_windows"]) == 1
    assert "energy 22 eV" in qc_tools["generate_qc_summary"](str(path))
    assert "energy 22 eV" in io_tools["summarise_reference"](loaded.reference)
    library = tmp_path / "library.msp"
    library.write_text("Name: test\nNum Peaks: 1\n250 10\n")
    ctx = search._reference_context(loaded.reference)
    result = search._run_scan(
        search.SearchRequest(
            database_file=str(library),
            experimental_peaks=((250.0, 10.0),),
            spectrum_reference=loaded.reference,
            query_context=ctx,
        )
    )
    assert "beam-type CID, collision energy 22 eV" in result.report
    assert "Library activation comparability: unknown" in result.report
    assert (
        json.loads(json.dumps(result.provenance.to_dict()))["source_acquisition"]
        == record
    )


def test_upstream_conversion_without_instrument_components() -> None:
    path = DATA / "sparse-conversion.mzML"
    assert (
        hashlib.sha256(path.read_bytes()).hexdigest()
        == "c5f4d98e9d0b4ca6d8df49a309dfd5e237b2eeac340f3587278ffce5617c1935"
    )
    xml = ET.parse(path)
    assert xml.find(".//{*}componentList") is None
    assert xml.find(".//{*}activation") is None
    record = context(path)
    assert not record.precursors
    assert activation_summary(record) == "unknown"
    cfg = record.scans[0].configuration
    assert cfg is not None and not cfg.components


def test_unresolved_activation_and_asymmetric_window(tmp_path: Path) -> None:
    tree = ET.parse(LET7)
    act = tree.find(".//{*}precursor/{*}activation")
    upper = tree.find(".//{*}isolationWindow/{*}cvParam[@accession='MS:1000829']")
    assert act is not None and upper is not None
    ET.SubElement(act, NS + "referenceableParamGroupRef", ref="missing")
    upper.set("value", "2")
    path = tmp_path / "partial.mzML"
    tree.write(path)
    p = context(path).precursors[0]
    assert p.collision_energy_ev.status == "unresolved_reference"
    assert p.collision_energy_ev.value is None
    assert p.derived_isolation_bounds_mz == pytest.approx(
        (2262.920361340041, 2265.62036132812)
    )


def test_real_acquisition_preserves_configuration_components_and_scan_windows() -> None:
    let7 = context(LET7)
    assert let7.run_id == "ru_0"
    assert let7.run_default_instrument_configuration_ref == "ic_0"
    assert let7.run_terms == ()
    assert let7.unresolved_references == ()
    assert [t.accession for t in let7.scan_list_terms] == ["MS:1000795"]
    scan = let7.scans[0]
    assert scan.other_terms == ()
    start = next(t for t in scan.terms if t.accession == "MS:1000016")
    assert (start.cv_ref, start.unit_cv_ref) == ("MS", "UO")
    assert len(scan.scan_windows) == 1
    window_terms = {t.accession: t for t in scan.scan_windows[0]}
    assert list(window_terms) == ["MS:1000501", "MS:1000500"]
    assert (
        window_terms["MS:1000501"].value,
        window_terms["MS:1000501"].unit_accession,
    ) == (
        "200",
        "MS:1000040",
    )
    assert (
        window_terms["MS:1000500"].value,
        window_terms["MS:1000500"].unit_name,
    ) == (
        "6000",
        "m/z",
    )

    config = scan.configuration
    assert config is not None and config.id == "ic_0"
    assert config.scan_settings_ref is None and config.scan_settings is None
    config_terms = {t.accession: t for t in config.terms}
    assert config_terms["MS:1001911"].source_name == "Q Exactive"
    assert config_terms["MS:1000529"].value == "Exactive Series slot #2589"
    assert [component.kind for component in config.components] == [
        "source",
        "analyzer",
        "analyzer",
        "detector",
    ]
    source, quadrupole, orbitrap, detector = config.components
    assert {t.accession for t in source.terms} >= {"MS:1000485", "MS:1000398"}
    accuracy = next(t for t in quadrupole.terms if t.accession == "MS:1000014")
    assert accuracy.value == "0"
    assert accuracy.unit_accession == "UO:0000169"
    assert accuracy.unit_name == "parts per million"
    assert "MS:1000081" in {t.accession for t in quadrupole.terms}
    assert "MS:1000484" in {t.accession for t in orbitrap.terms}
    assert "MS:1000028" in {t.accession for t in detector.terms}
    assert "MS:1000624" in {t.accession for t in detector.terms}

    yeast = context(YEAST)
    assert [t.accession for t in yeast.scan_list_terms] == ["MS:1000795"]
    yeast_config = yeast.scans[0].configuration
    assert yeast_config is not None
    assert any(
        t.accession == "MS:1000855" and t.source_name == "LTQ Velos"
        for t in yeast_config.terms
    )
    assert any(component.kind == "detector" for component in yeast_config.components)
    precursor = yeast.precursors[0]
    assert precursor.collision_energy_ev.value is None
    assert any(
        t.accession == "MS:1000509" and t.value == "0" for t in precursor.activation
    )

    sparse = context(DATA / "sparse-conversion.mzML")
    sparse_config = sparse.scans[0].configuration
    assert sparse_config is not None and not sparse_config.components
    assert any(t.accession == "MS:1000031" for t in sparse_config.terms)
    assert (
        sparse_config.scan_settings_ref is None and sparse_config.scan_settings is None
    )


def test_absent_metadata_is_not_defaulted(valid_mzml: Path) -> None:
    record = context(valid_mzml)
    assert record.run_id == "test"
    assert record.run_default_instrument_configuration_ref is None
    assert record.run_terms == ()
    assert record.scan_list_terms == ()
    assert record.unresolved_groups == ()
    assert record.unresolved_references == ()
    scan = record.scans[0]
    assert scan.configuration_ref is None
    assert scan.reference_source is None
    assert scan.configuration is None
    assert scan.other_terms == ()
    assert record.precursors[0].activation == ()
    assert record.precursors[0].activation_other_terms == ()
    assert record.precursors[0].derived_isolation_bounds_mz is None


def test_multiple_configurations_and_scan_settings_resolve_per_scan(
    tmp_path: Path,
) -> None:
    tree = ET.parse(LET7)
    root = tree.getroot()
    configs = root.find("{*}instrumentConfigurationList")
    assert configs is not None
    run = root.find("{*}run")
    assert run is not None
    scanlist = root.find(".//{*}scanList")
    assert scanlist is not None

    settings_list = ET.Element(NS + "scanSettingsList", count="2")
    root.insert(2, settings_list)
    settings1 = ET.SubElement(settings_list, NS + "scanSettings", id="ss1")
    ET.SubElement(
        settings1,
        NS + "cvParam",
        accession="MS:1000918",
        name="target list",
        value="",
    )
    source_list = ET.SubElement(settings1, NS + "sourceFileRefList", count="1")
    ET.SubElement(source_list, NS + "sourceFileRef", ref="sf_ru_0")
    targets = ET.SubElement(settings1, NS + "targetList", count="1")
    target = ET.SubElement(targets, NS + "target")
    ET.SubElement(
        target,
        NS + "cvParam",
        accession="MS:1000827",
        name="isolation window target m/z",
        value="400.2",
        unitAccession="MS:1000040",
        unitName="m/z",
    )
    settings2 = ET.SubElement(settings_list, NS + "scanSettings", id="ss2")
    ET.SubElement(
        settings2,
        NS + "cvParam",
        accession="MS:1000014",
        name="accuracy",
        value="3",
        unitAccession="UO:0000169",
        unitName="parts per million",
    )
    settings2_targets = ET.SubElement(settings2, NS + "targetList", count="2")
    target2 = ET.SubElement(settings2_targets, NS + "target")
    ET.SubElement(
        target2,
        NS + "cvParam",
        accession="MS:1000828",
        name="isolation window lower offset",
        value="0.5",
        unitAccession="MS:1000040",
        unitName="m/z",
    )
    target3 = ET.SubElement(settings2_targets, NS + "target")
    ET.SubElement(
        target3,
        NS + "cvParam",
        accession="MS:1000829",
        name="isolation window upper offset",
        value="1.5",
        unitAccession="MS:1000040",
        unitName="m/z",
    )

    configs[0].set("scanSettingsRef", "ss1")
    alt = ET.SubElement(
        configs,
        NS + "instrumentConfiguration",
        id="IC2",
        scanSettingsRef="ss2",
    )
    ET.SubElement(
        alt,
        NS + "cvParam",
        accession="MS:1001911",
        name="Q Exactive",
    )
    component = ET.SubElement(
        ET.SubElement(alt, NS + "componentList", count="1"),
        NS + "analyzer",
        order="1",
    )
    ET.SubElement(component, NS + "cvParam", accession="MS:1000084", name="TOF")
    ET.SubElement(scanlist, NS + "scan", instrumentConfigurationRef="IC2")
    dangling = ET.SubElement(
        configs,
        NS + "instrumentConfiguration",
        id="IC3",
        scanSettingsRef="missing-settings",
    )
    ET.SubElement(dangling, NS + "cvParam", accession="MS:1000031")
    third_scan = ET.SubElement(scanlist, NS + "scan", instrumentConfigurationRef="IC3")
    ET.SubElement(third_scan, NS + "referenceableParamGroupRef", ref="unresolved")

    path = tmp_path / "multiple-configurations.mzML"
    tree.write(path)
    record = context(path)
    assert [scan.configuration_ref for scan in record.scans] == ["ic_0", "IC2", "IC3"]
    first, second, third = record.scans
    first_config = first.configuration
    assert first_config is not None and first_config.scan_settings is not None
    assert first_config.scan_settings.id == "ss1"
    assert first_config.scan_settings.source_file_refs == ("sf_ru_0",)
    assert [t.accession for t in first_config.scan_settings.terms] == ["MS:1000918"]
    assert len(first_config.scan_settings.targets) == 1
    target_term = first_config.scan_settings.targets[0].terms[0]
    assert (target_term.value, target_term.unit_accession) == ("400.2", "MS:1000040")

    second_config = second.configuration
    assert second_config is not None and second_config.id == "IC2"
    assert second_config.terms[0].accession == "MS:1001911"
    assert second_config.scan_settings is not None
    assert second_config.scan_settings.id == "ss2"
    assert [t.accession for t in second_config.scan_settings.terms] == ["MS:1000014"]
    assert [
        target.terms[0].accession for target in second_config.scan_settings.targets
    ] == ["MS:1000828", "MS:1000829"]
    assert [
        target.terms[0].value for target in second_config.scan_settings.targets
    ] == ["0.5", "1.5"]

    third_config = third.configuration
    assert (
        third_config is not None
        and third_config.scan_settings_ref == "missing-settings"
    )
    assert third_config.scan_settings is None
    assert "scanSettingsRef:missing-settings" in record.unresolved_references
    assert third_config.id == "IC3"


def test_unknown_cv_terms_are_preserved_without_being_interpreted(
    tmp_path: Path,
) -> None:
    tree = ET.parse(LET7)
    root = tree.getroot()
    run = root.find("{*}run")
    assert run is not None
    ET.SubElement(
        run, NS + "cvParam", accession="MS:9999990", name="unknown run", value="r"
    )
    spec = root.find(".//{*}spectrum")
    assert spec is not None
    ET.SubElement(
        spec, NS + "cvParam", accession="MS:9999991", name="unknown spectrum", value="s"
    )
    scan_elem = spec.find(".//{*}scan")
    assert scan_elem is not None
    ET.SubElement(
        scan_elem,
        NS + "cvParam",
        accession="MS:9999992",
        name="unknown scan",
        value="1",
    )
    window = spec.find(".//{*}isolationWindow")
    assert window is not None
    ET.SubElement(
        window, NS + "cvParam", accession="MS:9999993", name="unknown window", value="x"
    )
    ion = spec.find(".//{*}selectedIon")
    assert ion is not None
    ET.SubElement(
        ion, NS + "cvParam", accession="MS:9999994", name="unknown ion", value="7"
    )
    activation = spec.find(".//{*}activation")
    assert activation is not None
    ET.SubElement(
        activation,
        NS + "cvParam",
        accession="MS:9999999",
        name="collision energy",
        value="90",
    )
    cfg = root.find(".//{*}instrumentConfiguration")
    assert cfg is not None
    ET.SubElement(
        cfg, NS + "cvParam", accession="MS:9999995", name="unknown config", value="c"
    )
    analyzer = cfg.find(".//{*}analyzer")
    assert analyzer is not None
    ET.SubElement(
        analyzer,
        NS + "cvParam",
        accession="MS:9999996",
        name="unknown analyzer",
        value="a",
    )
    settings_list = ET.Element(NS + "scanSettingsList", count="1")
    root.insert(2, settings_list)
    settings = ET.SubElement(settings_list, NS + "scanSettings", id="ss")
    ET.SubElement(
        settings,
        NS + "cvParam",
        accession="MS:9999997",
        name="unknown settings",
        value="u",
    )
    target = ET.SubElement(
        ET.SubElement(settings, NS + "targetList", count="1"), NS + "target"
    )
    ET.SubElement(
        target, NS + "cvParam", accession="MS:9999998", name="unknown target", value="t"
    )
    cfg.set("scanSettingsRef", "ss")
    path = tmp_path / "unknown-terms.mzML"
    tree.write(path)
    record = context(path)
    assert [t.accession for t in record.run_terms] == ["MS:9999990"]
    assert "MS:9999991" in [t.accession for t in record.other_spectrum_terms]
    assert [t.accession for t in record.spectrum_terms] == [
        "MS:1000511",
        "MS:1000129",
    ]
    result_scan = record.scans[0]
    assert [t.accession for t in result_scan.other_terms] == ["MS:9999992"]
    config = result_scan.configuration
    assert config is not None
    assert {t.accession for t in config.terms} >= {"MS:1001911", "MS:9999995"}
    assert any(t.accession == "MS:9999996" for c in config.components for t in c.terms)
    assert config.scan_settings is not None
    assert {t.accession for t in config.scan_settings.terms} == {"MS:9999997"}
    assert config.scan_settings.targets[0].terms[0].accession == "MS:9999998"

    precursor = record.precursors[0]
    assert precursor.collision_energy_ev.value == 22
    assert [t.accession for t in precursor.activation] == [
        "MS:1000422",
        "MS:1000045",
    ]
    assert [t.accession for t in precursor.activation_other_terms] == ["MS:9999999"]
    assert [t.accession for t in precursor.isolation_window_other_terms] == [
        "MS:9999993"
    ]
    assert [t.accession for t in precursor.isolation_window] == [
        "MS:1000827",
        "MS:1000828",
        "MS:1000829",
    ]
    assert [
        (index, [t.accession for t in terms])
        for index, terms in precursor.selected_ion_other_terms
    ] == [(0, ["MS:1000042", "MS:9999994"])]
    assert precursor.derived_isolation_bounds_mz == pytest.approx(
        (2262.920361340041, 2264.320361316199)
    )


def test_conflicting_and_malformed_scoped_parameters_are_retained(
    tmp_path: Path,
) -> None:
    tree = ET.parse(LET7)
    root = tree.getroot()
    spec = root.find(".//{*}spectrum")
    assert spec is not None
    ET.SubElement(spec, NS + "cvParam", accession="MS:1000130", name="positive scan")
    window = spec.find(".//{*}isolationWindow")
    assert window is not None
    ET.SubElement(
        window,
        NS + "cvParam",
        accession="MS:1000827",
        name="isolation window target m/z",
        value="999",
        unitAccession="MS:1000040",
        unitName="m/z",
    )
    upper = window.find("{*}cvParam[@accession='MS:1000829']")
    assert upper is not None
    upper.set("value", "NaN")
    path = tmp_path / "conflicts.mzML"
    tree.write(path)
    record = context(path)
    assert [t.accession for t in record.spectrum_terms] == [
        "MS:1000511",
        "MS:1000129",
        "MS:1000130",
    ]
    precursor = record.precursors[0]
    targets = [t for t in precursor.isolation_window if t.accession == "MS:1000827"]
    assert [t.value for t in targets] == ["2263.62036132812", "999"]
    assert precursor.derived_isolation_bounds_mz is None
    assert any(
        t.accession == "MS:1000829" and t.value == "NaN"
        for t in precursor.isolation_window
    )


def test_old_constructors_and_wire_keys_remain_compatible() -> None:
    from msmcp.acquisition import (
        Component,
        Configuration,
        Declaration,
        Precursor,
        Quantity,
        Scan,
    )

    declaration = Declaration("MS:1000511", "ms level", "1", None, None, None)
    component = Component("analyzer", "1", (declaration,))
    configuration = Configuration((component,), None)
    scan = Scan(None, None, None, (), None, None, configuration)
    quantity = Quantity(None, "unknown")
    precursor = Precursor(None, None, None, (), (), (), quantity, quantity, None)
    empty = InstrumentContext(None, (), (scan,), (precursor,), ())
    payload = empty.to_dict()
    assert payload["format"] == "mzML"
    assert "native_id" not in payload
    assert payload["scans"][0]["configuration"]["components"][0]["kind"] == "analyzer"
    assert payload["precursors"][0]["collision_energy_ev"] == {"status": "unknown"}
    assert InstrumentContext(None, (), (), (), ()).to_dict() == {"format": "mzML"}
    record = context(LET7).to_dict()
    assert set(record) >= {
        "format",
        "native_id",
        "spectrum_terms",
        "scans",
        "precursors",
    }
    assert record["format"] == "mzML"
    scan = record["scans"][0]
    assert set(scan) >= {
        "terms",
        "configuration_ref",
        "reference_source",
        "configuration",
    }
    assert set(record["precursors"][0]) >= {
        "selected_ions",
        "isolation_window",
        "activation",
        "collision_energy_ev",
        "normalized_collision_energy_percent",
    }
    assert json.loads(json.dumps(record))["precursors"][0]["collision_energy_ev"] == {
        "value": 22,
        "status": "reported",
    }


def test_additional_activation_methods_and_ramps_stay_source_declarations(
    tmp_path: Path,
) -> None:
    tree = ET.parse(LET7)
    activation = tree.find(".//{*}activation")
    assert activation is not None
    ET.SubElement(activation, NS + "cvParam", accession="MS:1002631", name="EThcD")
    ET.SubElement(activation, NS + "cvParam", accession="MS:1002000", name="LIFT")
    ET.SubElement(
        activation,
        NS + "cvParam",
        accession="MS:1000134",
        name="plasma desorption",
    )
    ET.SubElement(
        activation,
        NS + "cvParam",
        accession="MS:1002013",
        name="collision energy ramp start",
        value="10",
        unitAccession="UO:0000266",
        unitName="electronvolt",
    )
    path = tmp_path / "methods.mzML"
    tree.write(path)
    precursor = context(path).precursors[0]
    assert [t.accession for t in precursor.activation] == [
        "MS:1000422",
        "MS:1000045",
        "MS:1002631",
        "MS:1002000",
        "MS:1000134",
        "MS:1002013",
    ]
    ramp = next(t for t in precursor.activation if t.accession == "MS:1002013")
    assert (ramp.value, ramp.unit_accession) == ("10", "UO:0000266")
    assert precursor.collision_energy_ev.value == 22
    assert precursor.normalized_collision_energy_percent.status == "unknown"
    assert activation_summary(context(path)) == (
        "beam-type CID, EThcD, LIFT, plasma desorption, collision energy 22 eV"
    )


def test_referenceable_parameter_groups_resolve_in_supported_scopes(
    tmp_path: Path,
) -> None:
    tree = ET.parse(LET7)
    root = tree.getroot()
    groups = ET.Element(NS + "referenceableParamGroupList", count="11")
    root.insert(2, groups)

    def add_group(identifier: str, params: list[dict[str, str]]) -> None:
        group = ET.SubElement(groups, NS + "referenceableParamGroup", id=identifier)
        for attributes in params:
            ET.SubElement(group, NS + "cvParam", attributes)

    add_group("g-run", [{"accession": "MS:9999901", "value": "r"}])
    add_group("g-scanlist", [{"accession": "MS:9999902", "value": "s"}])
    add_group("g-scan", [{"accession": "MS:1000800", "value": "30000"}])
    add_group(
        "g-window",
        [
            {
                "accession": "MS:1000501",
                "value": "100",
                "unitAccession": "MS:1000040",
                "unitName": "m/z",
            },
            {
                "accession": "MS:1000500",
                "value": "900",
                "unitAccession": "MS:1000040",
                "unitName": "m/z",
            },
        ],
    )
    add_group(
        "g-config",
        [
            {"accession": "MS:1001911"},
            {"accession": "MS:9999903", "value": "c"},
        ],
    )
    add_group("g-component", [{"accession": "MS:1000084"}])
    add_group(
        "g-settings",
        [
            {"accession": "MS:1000918", "value": ""},
            {"accession": "MS:9999904", "value": "u"},
        ],
    )
    add_group(
        "g-target",
        [
            {
                "accession": "MS:1000827",
                "value": "400.2",
                "unitAccession": "MS:1000040",
                "unitName": "m/z",
            }
        ],
    )
    add_group(
        "g-ion",
        [
            {
                "accession": "MS:1000744",
                "value": "123.4",
                "unitAccession": "MS:1000040",
                "unitName": "m/z",
            },
            {"accession": "MS:1000041", "value": "2"},
        ],
    )
    add_group(
        "g-isolation",
        [
            {
                "accession": "MS:1000827",
                "value": "500",
                "unitAccession": "MS:1000040",
                "unitName": "m/z",
            },
            {
                "accession": "MS:1000828",
                "value": "0.5",
                "unitAccession": "MS:1000040",
                "unitName": "m/z",
            },
            {
                "accession": "MS:1000829",
                "value": "0.5",
                "unitAccession": "MS:1000040",
                "unitName": "m/z",
            },
        ],
    )
    add_group(
        "g-activation",
        [
            {
                "accession": "MS:1000138",
                "value": "35",
                "unitAccession": "UO:0000187",
                "unitName": "percent",
            }
        ],
    )

    run = root.find("{*}run")
    assert run is not None
    run.insert(0, ET.Element(NS + "referenceableParamGroupRef", ref="g-run"))
    spec = root.find(".//{*}spectrum")
    assert spec is not None
    scan_list = spec.find("{*}scanList")
    assert scan_list is not None
    scan_list.insert(0, ET.Element(NS + "referenceableParamGroupRef", ref="g-scanlist"))
    scan = scan_list.find("{*}scan")
    assert scan is not None
    ET.SubElement(scan, NS + "referenceableParamGroupRef", ref="g-scan")
    scan_window = scan.find("{*}scanWindowList/{*}scanWindow")
    assert scan_window is not None
    scan_window.clear()
    ET.SubElement(scan_window, NS + "referenceableParamGroupRef", ref="g-window")

    cfg = root.find(".//{*}instrumentConfiguration")
    assert cfg is not None
    ET.SubElement(cfg, NS + "referenceableParamGroupRef", ref="g-config")
    analyzer = cfg.find(".//{*}analyzer")
    assert analyzer is not None
    ET.SubElement(analyzer, NS + "referenceableParamGroupRef", ref="g-component")
    settings_list = ET.Element(NS + "scanSettingsList", count="1")
    root.insert(2, settings_list)
    settings = ET.SubElement(settings_list, NS + "scanSettings", id="ss")
    ET.SubElement(
        settings,
        NS + "cvParam",
        accession="MS:1000927",
        name="preset scan configuration",
        value="2",
    )
    ET.SubElement(settings, NS + "referenceableParamGroupRef", ref="g-settings")
    target = ET.SubElement(
        ET.SubElement(settings, NS + "targetList", count="1"), NS + "target"
    )
    ET.SubElement(target, NS + "referenceableParamGroupRef", ref="g-target")
    ET.SubElement(target, NS + "referenceableParamGroupRef", ref="missing-target-group")
    cfg.set("scanSettingsRef", "ss")

    precursor = spec.find(".//{*}precursor")
    assert precursor is not None
    ion = precursor.find("{*}selectedIonList/{*}selectedIon")
    assert ion is not None
    ion.clear()
    ET.SubElement(ion, NS + "referenceableParamGroupRef", ref="g-ion")
    window = precursor.find("{*}isolationWindow")
    assert window is not None
    window.clear()
    ET.SubElement(window, NS + "referenceableParamGroupRef", ref="g-isolation")
    activation = precursor.find("{*}activation")
    assert activation is not None
    activation.clear()
    ET.SubElement(activation, NS + "referenceableParamGroupRef", ref="g-activation")

    path = tmp_path / "groups.mzML"
    tree.write(path)
    record = context(path)
    assert [(t.accession, t.group_ref) for t in record.run_terms] == [
        ("MS:9999901", "g-run")
    ]
    assert [(t.accession, t.group_ref) for t in record.scan_list_terms] == [
        ("MS:9999902", "g-scanlist"),
        ("MS:1000795", None),
    ]
    scan_result = record.scans[0]
    assert [(t.accession, t.group_ref) for t in scan_result.terms] == [
        ("MS:1000016", None),
        ("MS:1000800", "g-scan"),
    ]
    assert [
        (t.accession, t.value, t.group_ref) for t in scan_result.scan_windows[0]
    ] == [
        ("MS:1000501", "100", "g-window"),
        ("MS:1000500", "900", "g-window"),
    ]
    config = scan_result.configuration
    assert config is not None
    assert any(
        t.accession == "MS:9999903" and t.group_ref == "g-config" for t in config.terms
    )
    assert any(
        t.accession == "MS:1000084" and t.group_ref == "g-component"
        for t in config.components[1].terms
    )
    assert config.scan_settings is not None
    assert [(t.accession, t.group_ref) for t in config.scan_settings.terms] == [
        ("MS:1000927", None),
        ("MS:1000918", "g-settings"),
        ("MS:9999904", "g-settings"),
    ]
    assert len(config.scan_settings.targets) == 1
    target_term = config.scan_settings.targets[0].terms[0]
    assert (target_term.accession, target_term.value, target_term.group_ref) == (
        "MS:1000827",
        "400.2",
        "g-target",
    )
    assert record.unresolved_groups == ("missing-target-group",)

    precursor_result = record.precursors[0]
    assert [
        (t.accession, t.value, t.group_ref) for t in precursor_result.selected_ions[0]
    ] == [
        ("MS:1000744", "123.4", "g-ion"),
        ("MS:1000041", "2", "g-ion"),
    ]
    assert [
        (t.accession, t.value, t.group_ref) for t in precursor_result.isolation_window
    ] == [
        ("MS:1000827", "500", "g-isolation"),
        ("MS:1000828", "0.5", "g-isolation"),
        ("MS:1000829", "0.5", "g-isolation"),
    ]
    assert precursor_result.derived_isolation_bounds_mz == pytest.approx((499.5, 500.5))
    assert [
        (t.accession, t.value, t.group_ref) for t in precursor_result.activation
    ] == [("MS:1000138", "35", "g-activation")]
    assert precursor_result.normalized_collision_energy_percent.value == 35
    assert precursor_result.collision_energy_ev.status == "unknown"


def test_repeated_scan_declarations_and_windows_preserve_order(tmp_path: Path) -> None:
    tree = ET.parse(LET7)
    root = tree.getroot()
    scan = root.find(".//{*}scan")
    window_list = root.find(".//{*}scanWindowList")
    assert scan is not None and window_list is not None
    ET.SubElement(
        scan,
        NS + "cvParam",
        accession="MS:1000016",
        name="scan start time",
        value="0.5",
        unitAccession="UO:0000031",
        unitName="minute",
    )
    second_window = ET.SubElement(window_list, NS + "scanWindow")
    ET.SubElement(
        second_window,
        NS + "cvParam",
        accession="MS:1000501",
        name="scan window lower limit",
        value="150",
        unitAccession="MS:1000040",
        unitName="m/z",
    )
    ET.SubElement(
        second_window,
        NS + "cvParam",
        accession="MS:1000500",
        name="scan window upper limit",
        value="550",
        unitAccession="MS:1000040",
        unitName="m/z",
    )
    path = tmp_path / "repeated.mzML"
    tree.write(path)
    record = context(path)
    scan_result = record.scans[0]
    assert [
        (t.value, t.unit_accession)
        for t in scan_result.terms
        if t.accession == "MS:1000016"
    ] == [("14.10438", "UO:0000010"), ("0.5", "UO:0000031")]
    assert [
        [(t.accession, t.value) for t in window] for window in scan_result.scan_windows
    ] == [
        [("MS:1000501", "200"), ("MS:1000500", "6000")],
        [("MS:1000501", "150"), ("MS:1000500", "550")],
    ]
    spectrum = next(mzml.iter_spectra(path))
    assert spectrum.retention_time == pytest.approx(14.10438 / 60)


def test_isolation_window_unknown_unit_does_not_supply_bounds(tmp_path: Path) -> None:
    tree = ET.parse(LET7)
    lower = tree.find(".//{*}isolationWindow/{*}cvParam[@accession='MS:1000828']")
    assert lower is not None
    lower.set("unitAccession", "UO:0000010")
    lower.set("unitName", "second")
    path = tmp_path / "unit-mismatch.mzML"
    tree.write(path)
    precursor = context(path).precursors[0]
    term = next(t for t in precursor.isolation_window if t.accession == "MS:1000828")
    assert (term.unit_accession, term.unit_name) == ("UO:0000010", "second")
    assert precursor.derived_isolation_bounds_mz is None
    assert precursor.collision_energy_ev.value == 22


def test_dangling_run_default_configuration_is_not_defaulted(tmp_path: Path) -> None:
    tree = ET.parse(LET7)
    run = tree.find(".//{*}run")
    assert run is not None
    run.set("defaultInstrumentConfigurationRef", "missing-default")
    path = tmp_path / "missing-default.mzML"
    tree.write(path)
    record = context(path)
    assert record.unresolved_references == (
        "instrumentConfigurationRef:missing-default",
    )
    scan = record.scans[0]
    assert scan.reference_source == "run"
    assert scan.configuration_ref == "missing-default"
    assert scan.configuration is None


def test_obsolete_psi_ms_dissociation_term_is_not_classified_as_method(
    tmp_path: Path,
) -> None:
    tree = ET.parse(LET7)
    activation = tree.find(".//{*}activation")
    assert activation is not None
    activation.clear()
    ET.SubElement(
        activation,
        NS + "cvParam",
        accession="MS:1000440",
        name="unimolecular dissociation",
    )
    path = tmp_path / "obsolete-method.mzML"
    tree.write(path)
    record = context(path)
    precursor = record.precursors[0]
    assert precursor.activation == ()
    assert [t.accession for t in precursor.activation_other_terms] == ["MS:1000440"]
    assert precursor.collision_energy_ev.status == "unknown"
    assert precursor.normalized_collision_energy_percent.status == "unknown"
    assert activation_summary(record) == "unknown"


def test_real_qc_calculator_preserves_groups_overrides_unlinked_settings_and_refs() -> (
    None
):
    path = DATA / "qc-calculator.mzML"
    assert (
        hashlib.sha256(path.read_bytes()).hexdigest()
        == "711ac14b666f14817c208bd4d39b738e96ac827574c4639d8f8f6eebbfde9c83"
    )
    spectra = list(mzml.iter_spectra(path))
    assert [spectrum.index for spectrum in spectra] == [0, 1, 2, 3]
    first = spectra[0].acquisition
    assert isinstance(first, InstrumentContext)
    assert first.run_id == "Experiment_x0020_1"
    assert [t.accession for t in first.spectrum_terms] == ["MS:1000130", "MS:1000511"]
    assert first.spectrum_terms[0].group_ref == "CommonMS1SpectrumParams"
    assert [t.accession for t in first.scan_list_terms] == ["MS:1000795"]
    scan = first.scans[0]
    assert scan.configuration_ref == "LCQ_x0020_Deca"
    assert scan.reference_source == "scan"
    assert [t.accession for t in scan.terms] == ["MS:1000016"]
    assert [t.accession for t in scan.other_terms] == ["MS:1000512", "MS:1000616"]
    assert [t.accession for t in scan.scan_windows[0]] == ["MS:1000501", "MS:1000500"]
    config = scan.configuration
    assert config is not None
    # Header scanSettingsList exists in this real file but is not referenced by
    # the configuration; it must not be silently attached.
    assert config.scan_settings_ref is None
    assert config.scan_settings is None
    assert [c.kind for c in config.components] == ["source", "analyzer", "detector"]
    assert [c.order for c in config.components] == ["1", "2", "3"]

    ms2 = spectra[1]
    assert ms2.index == 1
    acq = ms2.acquisition
    assert isinstance(acq, InstrumentContext)
    assert acq.spectrum_terms[0].group_ref == "CommonMS2SpectrumParams"
    precursor = acq.precursors[0]
    assert precursor.spectrum_ref == "scan=19"
    assert precursor.collision_energy_ev.value == 35
    assert precursor.derived_isolation_bounds_mz == pytest.approx((444.8, 445.8))
    assert [
        (index, [t.accession for t in terms])
        for index, terms in precursor.selected_ion_other_terms
    ] == [(0, ["MS:1000042"])]
    assert activation_summary(acq) == "CID, collision energy 35 eV"

    # Spectrum index 2 has no explicit scan configuration ref and no scan CV
    # terms; it still inherits the run default and offsets the empty scan.
    third = spectra[2].acquisition
    assert isinstance(third, InstrumentContext)
    assert third.scans[0].reference_source == "run"
    assert third.scans[0].terms == ()
    assert third.scans[0].configuration is not None

    fourth = spectra[3].acquisition
    assert isinstance(fourth, InstrumentContext)
    assert fourth.source_file_ref == "tiny.wiff"
    assert fourth.data_processing_ref is None
    assert fourth.scans[0].other_terms[0].accession == "MS:1000512"


def test_real_ms2_spectra_preserve_spectrum_provenance_refs_and_windows() -> None:
    path = DATA / "ms2-spectra.mzML"
    assert (
        hashlib.sha256(path.read_bytes()).hexdigest()
        == "2e77719f0f9f4ef039016579ba47b56d54dd949f0e9b1e3f8af539f0ea97175c"
    )
    spectra = list(mzml.iter_spectra(path))
    assert len(spectra) == 20
    for index, spectrum in enumerate(spectra):
        acq = spectrum.acquisition
        assert isinstance(acq, InstrumentContext)
        assert acq.native_id == f"spectrum={index}"
        # Each spectrum came from a different source file in the merged fixture.
        assert acq.source_file_ref == f"sf_sp_{index}"
        assert acq.data_processing_ref == "dp_sp_0"
        scan = acq.scans[0]
        assert scan.reference_source == "run"
        assert len(scan.scan_windows) == 1
        window = {t.accession: t for t in scan.scan_windows[0]}
        assert window["MS:1000501"].unit_accession == "MS:1000040"
        precursor = acq.precursors[0]
        activation = {t.accession: t for t in precursor.activation}
        assert activation["MS:1000422"].value is None
        assert activation["MS:1000509"].value == "28"
        assert activation["MS:1000509"].unit_accession == "UO:0000266"
        assert precursor.collision_energy_ev.status == "unknown"
        assert precursor.collision_energy_ev.value is None
        assert acq.to_dict()["source_file_ref"] == f"sf_sp_{index}"
        assert acq.to_dict()["data_processing_ref"] == "dp_sp_0"

    first = spectra[0].acquisition
    assert isinstance(first, InstrumentContext)
    assert activation_summary(first) == "beam-type CID, collision energy unknown"
    isolation = {t.accession: t for t in first.precursors[0].isolation_window}
    assert isolation["MS:1000827"].value == "678.284423828125"
    assert isolation["MS:1000828"].value == "677.485156238079"
    assert isolation["MS:1000829"].value == "679.085156261921"
    # Preserve source offsets verbatim; do not reinterpret them.
    assert first.precursors[0].derived_isolation_bounds_mz == pytest.approx(
        (
            678.284423828125 - 677.485156238079,
            678.284423828125 + 679.085156261921,
        )
    )


def test_real_precursor_purity_components_and_activation_fixture() -> None:
    path = DATA / "precursor-purity.mzML"
    assert (
        hashlib.sha256(path.read_bytes()).hexdigest()
        == "2f5a1a3590bb5e261d3055041a55cf3888270028d76a1fbf898c9beb78181b44"
    )
    spectra = list(mzml.iter_spectra(path))
    assert len(spectra) == 7
    first = spectra[0].acquisition
    assert isinstance(first, InstrumentContext)
    assert first.data_processing_ref == "dp_sp_0"
    config = first.scans[0].configuration
    assert config is not None
    assert config.id == "ic_0"
    assert [t.accession for t in config.terms] == ["MS:1001911", "MS:1000529"]
    assert [c.kind for c in config.components] == [
        "source",
        "analyzer",
        "analyzer",
        "detector",
    ]
    assert [c.order for c in config.components] == ["1", "2", "3", "4"]
    assert {t.accession for t in config.components[1].terms} >= {
        "MS:1000014",
        "MS:1000081",
    }
    assert {t.accession for t in config.components[2].terms} >= {
        "MS:1000014",
        "MS:1000484",
    }
    assert {t.accession for t in config.components[3].terms} >= {
        "MS:1000028",
        "MS:1000624",
    }

    second = spectra[1].acquisition
    assert isinstance(second, InstrumentContext)
    precursor = second.precursors[0]
    assert precursor.collision_energy_ev.value == 50
    assert precursor.normalized_collision_energy_percent.status == "unknown"
    assert precursor.derived_isolation_bounds_mz == pytest.approx(
        (769.393789466471 - 0.25, 769.393789466471 + 0.25)
    )
    assert activation_summary(second) == "beam-type CID, collision energy 50 eV"
    assert [
        (index, [t.accession for t in terms])
        for index, terms in precursor.selected_ion_other_terms
    ] == [(0, ["MS:1000042"])]


def test_real_sage_adapter_resolves_group_and_preserves_external_precursor_ref() -> (
    None
):
    path = DATA / "sage-adapter.mzML"
    assert (
        hashlib.sha256(path.read_bytes()).hexdigest()
        == "895039fe6b1842f29819828fae9984cf3f7545ba4b1181cada805fcb145ff9e3"
    )
    spectrum = next(mzml.iter_spectra(path))
    acq = spectrum.acquisition
    assert isinstance(acq, InstrumentContext)
    assert acq.native_id == "controllerType=0 controllerNumber=1 scan=30069"
    assert acq.run_id == "b1906_293T_proteinID_01A_QE3_122212"
    assert acq.unresolved_groups == ()
    assert acq.unresolved_references == ()
    scan = acq.scans[0]
    config = scan.configuration
    assert config is not None and config.id == "IC1"
    assert [(t.accession, t.group_ref) for t in config.terms] == [
        ("MS:1001911", "CommonInstrumentParams"),
        ("MS:1000529", "CommonInstrumentParams"),
    ]
    assert [t.value for t in config.terms] == ["", "Exactive Series slot #1"]
    assert [c.kind for c in config.components] == [
        "source",
        "analyzer",
        "analyzer",
        "detector",
    ]
    assert [t.accession for t in scan.other_terms] == [
        "MS:1000512",
        "MS:1000616",
        "MS:1000927",
    ]
    assert [t.accession for t in scan.scan_windows[0]] == ["MS:1000501", "MS:1000500"]
    precursor = acq.precursors[0]
    # The referenced survey scan is not present in this one-spectrum fixture; the
    # identifier is preserved as an identifier, not dereferenced or defaulted.
    assert precursor.spectrum_ref == "controllerType=0 controllerNumber=1 scan=30068"
    assert [t.value for t in precursor.selected_ions[0]] == [
        "643.034396630915",
        "3",
    ]
    assert precursor.collision_energy_ev.value == 25
    assert precursor.derived_isolation_bounds_mz == pytest.approx(
        (643.368408203125 - 1.0, 643.368408203125 + 1.0)
    )


def test_real_multiple_precursors_and_external_scan_refs_preserve_order() -> None:
    path = DATA / "multiple-precursors.mzML"
    assert (
        hashlib.sha256(path.read_bytes()).hexdigest()
        == "ca105478cb7941c14680ccb3e9d9fe97480b96104c7b946268f622d2bcc54a91"
    )
    spectra = list(mzml.iter_spectra(path))
    assert len(spectra) == 6
    first = spectra[0].acquisition
    assert isinstance(first, InstrumentContext)
    assert first.data_processing_ref == "dp_sp_0"
    assert first.scans[0].external_spectrum_id is None
    assert first.precursors == ()

    multi = spectra[1].acquisition
    assert isinstance(multi, InstrumentContext)
    assert multi.source_file_ref is None
    assert [scan.external_spectrum_id for scan in multi.scans] == ["501", "502"]
    assert [len(p.selected_ions) for p in multi.precursors] == [1, 1]
    assert [p.selected_ions[0][0].value for p in multi.precursors] == ["1.2", "2.2"]
    assert [p.selected_ions[0][1].value for p in multi.precursors] == ["2", "3"]
    assert [p.derived_isolation_bounds_mz for p in multi.precursors] == [
        pytest.approx((1.2, 1.2)),
        pytest.approx((2.2, 2.2)),
    ]
    # Both precursors carry generic activation energy 3.4/4.4 eV, which must not
    # become a typed collision energy; method declarations remain source terms.
    assert [
        [(t.accession, t.value) for t in p.activation] for p in multi.precursors
    ] == [
        [("MS:1000509", "3.4"), ("MS:1000133", None)],
        [("MS:1000509", "4.4"), ("MS:1000044", None)],
    ]
    assert all(p.collision_energy_ev.status == "unknown" for p in multi.precursors)
    assert all(
        p.normalized_collision_energy_percent.status == "unknown"
        for p in multi.precursors
    )

    etd = spectra[3].acquisition
    assert isinstance(etd, InstrumentContext)
    assert [scan.external_spectrum_id for scan in etd.scans] == ["501", "502"]
    assert [t.accession for t in etd.precursors[0].activation] == [
        "MS:1000509",
        "MS:1000598",
    ]
    assert [t.accession for t in etd.precursors[1].activation] == [
        "MS:1000509",
        "MS:1000133",
    ]
    fifth = spectra[5].acquisition
    assert isinstance(fifth, InstrumentContext)
    assert [t.accession for t in fifth.precursors[1].activation][-1] == "MS:1000136"


def test_source_file_and_data_processing_refs_reach_provenance(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    io_tools: dict[str, Callable[..., Any]],
) -> None:
    for module in (io, ingest, security):
        monkeypatch.setattr(
            module, "DEFAULT_POLICY", security.SecurityPolicy(allowed_root=tmp_path)
        )
    path = tmp_path / "ms2.mzML"
    path.write_bytes((DATA / "ms2-spectra.mzML").read_bytes())
    loaded = io_tools["load_spectrum"](str(path))
    record = json.loads(loaded.model_dump_json())["provenance"]["source_acquisition"]
    assert record["source_file_ref"] == "sf_sp_0"
    assert record["data_processing_ref"] == "dp_sp_0"
    assert record["precursors"][0]["activation"][0]["accession"] == "MS:1000509"


def test_acquisition_fidelity_receipt_matches_fixture_digests() -> None:
    receipt = json.loads(
        (
            DATA.parents[2] / "validation" / "issue16-acquisition-fidelity.json"
        ).read_text(encoding="utf-8")
    )
    assert receipt["schema"] == "msmcp.issue16_acquisition_fidelity.v1"
    assert receipt["checks_passed"] is True
    fixtures = {entry["local_name"]: entry for entry in receipt["fixtures"]}
    assert len(fixtures) == 8
    for name, entry in fixtures.items():
        path = DATA / name
        assert hashlib.sha256(path.read_bytes()).hexdigest() == entry["sha256"]
        assert entry["checks_passed"] is True
        assert entry["mismatches"] == []
        assert entry["license"].startswith("BSD-3-Clause")
    assert (
        fixtures["multiple-precursors.mzML"]["oracle_raw_declaration_counts"][
            "precursor_spectrum_refs"
        ]
        == 0
    )
    assert (
        fixtures["sage-adapter.mzML"]["oracle_raw_declaration_counts"][
            "precursor_spectrum_refs"
        ]
        == 1
    )
    assert (
        fixtures["qc-calculator.mzML"]["oracle_raw_declaration_counts"][
            "referenceableParamGroup"
        ]
        == 2
    )
    assert (
        fixtures["qc-calculator.mzML"]["oracle_raw_declaration_counts"]["scanSettings"]
        == 1
    )
    assert (
        fixtures["qc-calculator.mzML"]["oracle_raw_declaration_counts"][
            "config_scan_settings_refs"
        ]
        == 0
    )


def test_instrument_model_does_not_supply_activation_or_energy(tmp_path: Path) -> None:
    tree = ET.parse(LET7)
    activation = tree.find(".//{*}activation")
    assert activation is not None
    activation.clear()
    path = tmp_path / "model-only.mzML"
    tree.write(path)
    record = context(path)
    config = record.scans[0].configuration
    assert config is not None
    assert any(t.accession == "MS:1001911" for t in config.terms)
    precursor = record.precursors[0]
    assert precursor.activation == ()
    assert precursor.activation_other_terms == ()
    assert precursor.collision_energy_ev.status == "unknown"
    assert precursor.normalized_collision_energy_percent.status == "unknown"
    assert activation_summary(record) == "unknown"
