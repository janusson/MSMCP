"""Independent XML-oracle validation of mzML acquisition metadata decoding (#16).

Each fixture is parsed twice: once by a small independent ElementTree oracle in
this file and once by ``msmcp.mzml`` / ``msmcp.acquisition``.  The script records
provenance (upstream path, commit, licence, SHA-256) and any mismatch, and writes
a deterministic JSON receipt.  It validates parser fidelity only; it does not
establish delivered instrument performance or resolve vendor annotations.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import numpy as np

from msmcp import mzml
from msmcp.acquisition import InstrumentContext

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "tests" / "data" / "acquisition"
DEFAULT_OUTPUT = ROOT / "validation" / "issue16-acquisition-fidelity.json"
OPENMS_COMMIT = "b4234c49110f80aee7b0adfb2a9ae6e01f441605"

SPECTRUM_CV = {"MS:1000511", "MS:1000130", "MS:1000129"}
SCAN_CV = {"MS:1000016", "MS:1000011", "MS:1000800"}
ION_CV = {"MS:1000744", "MS:1000041"}
WINDOW_CV = {"MS:1000827", "MS:1000828", "MS:1000829"}
METHOD_CV = {
    "MS:1000133",
    "MS:1000134",
    "MS:1000135",
    "MS:1000136",
    "MS:1000242",
    "MS:1000250",
    "MS:1000262",
    "MS:1000282",
    "MS:1000422",
    "MS:1000433",
    "MS:1000435",
    "MS:1000598",
    "MS:1000599",
    "MS:1001880",
    "MS:1002000",
    "MS:1002472",
    "MS:1002481",
    "MS:1002631",
    "MS:1002678",
    "MS:1002679",
    "MS:1003182",
    "MS:1003246",
    "MS:1003247",
    "MS:1003294",
}
ACTIVATION_CV = METHOD_CV | {
    "MS:1000044",
    "MS:1000045",
    "MS:1000138",
    "MS:1000509",
    "MS:1002013",
    "MS:1002014",
    "MS:1002218",
    "MS:1002219",
    "MS:1002680",
    "MS:1003181",
}

FIXTURES: dict[str, dict[str, str]] = {
    "let7.mzML": {
        "upstream": "doc/pyopenms/src/data/NucleicAcidSearchEngine_1.mzML",
        "lineage": "Filtered spectrum from minimal_01a.raw, scan 88; redacted distributed copy.",
        "features": "MS2, beam-type CID 22 eV, negative polarity, nanoelectrospray, Q Exactive components, scan window.",
    },
    "yeast.mzML": {
        "upstream": "doc/pyopenms/src/data/SimpleSearchEngine_1.mzML",
        "lineage": "Three processed spectra from KKramer_150612_yeastTAP_4_120min.raw.",
        "features": "MS2, generic activation energy 0 eV + unitless free-text collision energy, LTQ Velos components, sparse energy metadata.",
    },
    "sparse-conversion.mzML": {
        "upstream": "src/tests/topp/FileConverter_2_output.mzML",
        "lineage": "External DTA2D conversion fixture; original experimental lineage unverified.",
        "features": "MS1-only, no components, unknown representation, absent precursor/activation.",
    },
    "qc-calculator.mzML": {
        "upstream": "doc/pyopenms/src/data/QCCalculator_input.mzML",
        "lineage": "OpenMS example/test fixture referencing tiny1.yep/tiny.wiff; original experimental lineage unverified.",
        "features": "indexedmzML wrapper, referenceable spectrum parameter groups, scan-level configuration refs, unlinked scanSettingsList, scan windows, precursor spectrumRef, CID 35 eV, empty spectrum.",
    },
    "ms2-spectra.mzML": {
        "upstream": "doc/pyopenms/src/data/MS2_spectra.mzML",
        "lineage": "Twenty source datasets from OpenMS RNPXL example data; source names/SHA-1 recorded in fileDescription.",
        "features": "20 MS2 spectra, per-spectrum sourceFileRef/dataProcessingRef, scan windows, beam-type CID + generic activation energy 28 eV, Orbitrap components.",
    },
    "precursor-purity.mzML": {
        "upstream": "doc/pyopenms/src/data/PrecursorPurity_input.mzML",
        "lineage": "Processed Q Exactive HeLa test file (Syntaxtest.raw) with OpenMS FileFilter/PeakPickerHiRes processing metadata.",
        "features": "MS1+MS2, Q Exactive four components, beam-type CID 50 eV, isolation windows, scan windows, selected-ion peak intensity terms, processing metadata/userParams present but outside acquisition slice.",
    },
    "sage-adapter.mzML": {
        "upstream": "src/tests/topp/THIRDPARTY/SageAdapter_1.mzML",
        "lineage": "Real Q Exactive 293T protein digest spectrum (b1906_293T_proteinID_01A_QE3_122212.raw), Sage adapter fixture.",
        "features": "Referenceable parameter group resolves instrument model/serial, precursor spectrumRef to non-present MS1, 3+ selected ion, beam-type CID 25 eV, scan window, filter string/preset/ion-injection terms, scan userParam present.",
    },
    "multiple-precursors.mzML": {
        "upstream": "src/tests/topp/FileFilter_11_input.mzML",
        "lineage": "OpenMS mzDataFile_test_1.raw conversion/filter test fixture; original experimental lineage unverified.",
        "features": "Six spectra, multiple scans and externalSpectrumIDs, three spectra with two precursors each in source order, CID/ETD/plasma-desorption/surface-induced-dissociation/generic method declarations, generic activation energy, zero-width isolation offsets, dataProcessingRef.",
    },
}


def _local(elem: ET.Element) -> str:
    return elem.tag.rsplit("}", 1)[-1]


def _mzml_root(path: Path) -> ET.Element:
    root = ET.parse(path).getroot()
    if _local(root) == "mzML":
        return root
    inner = root.find("./{*}mzML")
    if inner is None:
        raise ValueError(f"{path}: no mzML element")
    return inner


def _direct_params(
    elem: ET.Element,
    groups: dict[str, ET.Element],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    cvs: list[dict[str, Any]] = []
    users: list[dict[str, Any]] = []
    for child in elem:
        tag = _local(child)
        group_ref: str | None = None
        if tag == "referenceableParamGroupRef":
            group_ref = child.get("ref")
            target = groups.get(group_ref or "")
            params = list(target) if target is not None else []
        elif tag in {"cvParam", "userParam"}:
            params = [child]
        else:
            continue
        for param in params:
            if _local(param) == "cvParam":
                cvs.append(
                    {
                        "accession": param.get("accession"),
                        "value": param.get("value"),
                        "unit": param.get("unitAccession"),
                        "unit_name": param.get("unitName"),
                        "group": group_ref,
                    }
                )
            elif _local(param) == "userParam":
                users.append(
                    {
                        "name": param.get("name"),
                        "value": param.get("value"),
                        "type": param.get("type"),
                        "group": group_ref,
                    }
                )
    return cvs, users


def _independent_spectra(
    root: ET.Element,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[str], list[str]]:
    groups = {
        elem.get("id", ""): elem
        for elem in root.findall(
            "./{*}referenceableParamGroupList/{*}referenceableParamGroup"
        )
    }
    configs = {
        elem.get("id", ""): elem
        for elem in root.findall(
            "./{*}instrumentConfigurationList/{*}instrumentConfiguration"
        )
    }
    settings = {
        elem.get("id", ""): elem
        for elem in root.findall("./{*}scanSettingsList/{*}scanSettings")
    }
    run = root.find("./{*}run")
    if run is None:
        raise ValueError("missing run")
    run_id = run.get("id")
    default_ref = run.get("defaultInstrumentConfigurationRef")
    run_cvs, run_users = _direct_params(run, groups)
    spectra: list[dict[str, Any]] = []
    missing_groups: list[str] = []
    unresolved_refs: list[str] = []

    def note_group(ref: str | None) -> None:
        if ref is not None and ref not in groups and ref not in missing_groups:
            missing_groups.append(ref)

    def collect_cvs(elem: ET.Element) -> list[dict[str, Any]]:
        cvs, users = _direct_params(elem, groups)
        for item in cvs + users:
            note_group(item["group"])
        return cvs

    for spec in root.findall("./{*}run/{*}spectrumList/{*}spectrum"):
        spec_cvs = collect_cvs(spec)
        scan_list = spec.find("./{*}scanList")
        scan_list_cvs = collect_cvs(scan_list) if scan_list is not None else []
        scans: list[dict[str, Any]] = []
        for scan in spec.findall("./{*}scanList/{*}scan"):
            explicit = "instrumentConfigurationRef" in scan.attrib
            ref = scan.get("instrumentConfigurationRef") if explicit else default_ref
            origin = None if ref is None else ("scan" if explicit else "run")
            cfg_elem = configs.get(ref or "")
            if ref is not None and cfg_elem is None:
                marker = f"instrumentConfigurationRef:{ref}"
                if marker not in unresolved_refs:
                    unresolved_refs.append(marker)
            cfg_obj: dict[str, Any] | None = None
            if cfg_elem is not None:
                cfg_cvs = collect_cvs(cfg_elem)
                components = []
                for comp in cfg_elem.findall("./{*}componentList/*"):
                    if _local(comp) in {"source", "analyzer", "detector"}:
                        components.append(
                            {
                                "kind": _local(comp),
                                "order": comp.get("order"),
                                "cvs": collect_cvs(comp),
                            }
                        )
                settings_ref = cfg_elem.get("scanSettingsRef")
                settings_obj = None
                if settings_ref is not None:
                    settings_elem = settings.get(settings_ref)
                    if settings_elem is None:
                        marker = f"scanSettingsRef:{settings_ref}"
                        if marker not in unresolved_refs:
                            unresolved_refs.append(marker)
                    else:
                        settings_cvs = collect_cvs(settings_elem)
                        targets = [
                            collect_cvs(t)
                            for t in settings_elem.findall("./{*}targetList/{*}target")
                        ]
                        source_refs = [
                            r.get("ref", "")
                            for r in settings_elem.findall(
                                "./{*}sourceFileRefList/{*}sourceFileRef"
                            )
                        ]
                        settings_obj = {
                            "id": settings_elem.get("id", settings_ref),
                            "cvs": settings_cvs,
                            "targets": targets,
                            "source_file_refs": source_refs,
                        }
                cfg_obj = {
                    "id": cfg_elem.get("id", ref),
                    "cvs": cfg_cvs,
                    "components": components,
                    "scan_settings_ref": settings_ref,
                    "scan_settings": settings_obj,
                }
            scan_cvs = collect_cvs(scan)
            windows = [
                collect_cvs(window)
                for window in scan.findall("./{*}scanWindowList/{*}scanWindow")
            ]
            scans.append(
                {
                    "attrs": dict(scan.attrib),
                    "config_ref": ref,
                    "origin": origin,
                    "config": cfg_obj,
                    "cvs": scan_cvs,
                    "windows": windows,
                }
            )
        precursors = []
        for prec in spec.findall("./{*}precursorList/{*}precursor"):
            ions = [
                collect_cvs(ion)
                for ion in prec.findall("./{*}selectedIonList/{*}selectedIon")
            ]
            window = [
                term
                for w in prec.findall("./{*}isolationWindow")
                for term in collect_cvs(w)
            ]
            activation = [
                term for a in prec.findall("./{*}activation") for term in collect_cvs(a)
            ]
            precursors.append(
                {
                    "attrs": dict(prec.attrib),
                    "selected_ions": ions,
                    "isolation_window": window,
                    "activation": activation,
                }
            )
        spectra.append(
            {
                "id": spec.get("id"),
                "index": spec.get("index"),
                "source_file_ref": spec.get("sourceFileRef"),
                "data_processing_ref": spec.get("dataProcessingRef"),
                "cvs": spec_cvs,
                "scan_list_cvs": scan_list_cvs,
                "scans": scans,
                "precursors": precursors,
            }
        )
    header = {
        "run_id": run_id,
        "default_config_ref": default_ref,
        "run_cvs": run_cvs,
        "run_user_params": run_users,
    }
    return header, spectra, missing_groups, unresolved_refs


def _cv_tuples(terms: Any) -> list[list[Any]]:
    return [
        [term.accession, term.value, term.unit_accession, term.unit_name]
        for term in terms
    ]


def _norm_cv_list(items: list[dict[str, Any]]) -> list[list[Any]]:
    return [
        [item["accession"], item["value"], item["unit"], item["unit_name"]]
        for item in items
    ]


def _split_cvs(
    items: list[dict[str, Any]], allowed: set[str]
) -> tuple[list[list[Any]], list[list[Any]]]:
    recognized = [item for item in items if item["accession"] in allowed]
    other = [item for item in items if item["accession"] not in allowed]
    return _norm_cv_list(recognized), _norm_cv_list(other)


def _combine_cvs(terms: Any, other: Any) -> list[list[Any]]:
    # The reader intentionally separates recognized and unknown terms; compare
    # multiset content, while ordering within each scope/list is checked
    # separately through ordered accessions where categories allow it.
    return sorted(_cv_tuples(terms) + _cv_tuples(other), key=repr)


def _norm_cv_sorted(items: list[dict[str, Any]]) -> list[list[Any]]:
    return sorted(_norm_cv_list(items), key=repr)


def _reader_record(context: InstrumentContext) -> dict[str, Any]:
    scans = []
    for scan in context.scans:
        cfg = scan.configuration
        cfg_obj = None
        if cfg is not None:
            settings_obj = None
            if cfg.scan_settings is not None:
                settings_obj = {
                    "id": cfg.scan_settings.id,
                    "cvs": _cv_tuples(cfg.scan_settings.terms),
                    "targets": [
                        _cv_tuples(target.terms) for target in cfg.scan_settings.targets
                    ],
                    "source_file_refs": list(cfg.scan_settings.source_file_refs),
                }
            cfg_obj = {
                "id": cfg.id,
                "cvs": _cv_tuples(cfg.terms),
                "components": [
                    {
                        "kind": component.kind,
                        "order": component.order,
                        "cvs": _cv_tuples(component.terms),
                    }
                    for component in cfg.components
                ],
                "scan_settings_ref": cfg.scan_settings_ref,
                "scan_settings": settings_obj,
            }
        scans.append(
            {
                "attrs": {
                    k: v
                    for k, v in (
                        ("spectrumRef", scan.spectrum_ref),
                        ("sourceFileRef", scan.source_file_ref),
                        ("externalSpectrumID", scan.external_spectrum_id),
                    )
                    if v is not None
                },
                "config_ref": scan.configuration_ref,
                "origin": scan.reference_source,
                "config": cfg_obj,
                "cvs": _combine_cvs(scan.terms, scan.other_terms),
                "windows": [_cv_tuples(window) for window in scan.scan_windows],
            }
        )
    precursors = []
    for prec in context.precursors:
        precursors.append(
            {
                "attrs": {
                    k: v
                    for k, v in (
                        ("spectrumRef", prec.spectrum_ref),
                        ("sourceFileRef", prec.source_file_ref),
                        ("externalSpectrumID", prec.external_spectrum_id),
                    )
                    if v is not None
                },
                "selected_ions": [_cv_tuples(ion) for ion in prec.selected_ions],
                "selected_ion_other_terms": [
                    [index, _cv_tuples(terms)]
                    for index, terms in prec.selected_ion_other_terms
                ],
                "isolation_window": _cv_tuples(prec.isolation_window),
                "isolation_window_other_terms": _cv_tuples(
                    prec.isolation_window_other_terms
                ),
                "activation": _cv_tuples(prec.activation),
                "activation_other_terms": _cv_tuples(prec.activation_other_terms),
            }
        )
    return {
        "id": context.native_id,
        "source_file_ref": context.source_file_ref,
        "data_processing_ref": context.data_processing_ref,
        "cvs": _combine_cvs(context.spectrum_terms, context.other_spectrum_terms),
        "scan_list_cvs": _cv_tuples(context.scan_list_terms),
        "scans": scans,
        "precursors": precursors,
    }


def _expected_record(spec: dict[str, Any]) -> dict[str, Any]:
    scans = []
    for scan in spec["scans"]:
        cfg = scan["config"]
        cfg_obj = None
        if cfg is not None:
            settings = cfg["scan_settings"]
            settings_obj = None
            if settings is not None:
                settings_obj = {
                    "id": settings["id"],
                    "cvs": _norm_cv_list(settings["cvs"]),
                    "targets": [_norm_cv_list(t) for t in settings["targets"]],
                    "source_file_refs": settings["source_file_refs"],
                }
            cfg_obj = {
                "id": cfg["id"],
                "cvs": _norm_cv_list(cfg["cvs"]),
                "components": [
                    {
                        "kind": c["kind"],
                        "order": c["order"],
                        "cvs": _norm_cv_list(c["cvs"]),
                    }
                    for c in cfg["components"]
                ],
                "scan_settings_ref": cfg["scan_settings_ref"],
                "scan_settings": settings_obj,
            }
        scan_attrs = {
            key: value
            for key, value in scan["attrs"].items()
            if key in {"spectrumRef", "sourceFileRef", "externalSpectrumID"}
        }
        scans.append(
            {
                "attrs": scan_attrs,
                "config_ref": scan["config_ref"],
                "origin": scan["origin"],
                "config": cfg_obj,
                "cvs": _norm_cv_sorted(scan["cvs"]),
                "windows": [_norm_cv_list(w) for w in scan["windows"]],
            }
        )
    precursors = []
    for p in spec["precursors"]:
        selected = []
        selected_other = []
        for index, ion in enumerate(p["selected_ions"]):
            recognized, other = _split_cvs(ion, ION_CV)
            selected.append(recognized)
            if other:
                selected_other.append([index, other])
        window, window_other = _split_cvs(p["isolation_window"], WINDOW_CV)
        activation, activation_other = _split_cvs(p["activation"], ACTIVATION_CV)
        precursors.append(
            {
                "attrs": p["attrs"],
                "selected_ions": selected,
                "selected_ion_other_terms": selected_other,
                "isolation_window": window,
                "isolation_window_other_terms": window_other,
                "activation": activation,
                "activation_other_terms": activation_other,
            }
        )
    return {
        "id": spec["id"],
        "source_file_ref": spec["source_file_ref"],
        "data_processing_ref": spec["data_processing_ref"],
        "cvs": _norm_cv_sorted(spec["cvs"]),
        "scan_list_cvs": _norm_cv_list(spec["scan_list_cvs"]),
        "scans": scans,
        "precursors": precursors,
    }


def _normalise_reader_record(record: dict[str, Any]) -> dict[str, Any]:
    out = dict(record)
    out["cvs"] = sorted(record["cvs"], key=repr)
    out["scan_list_cvs"] = sorted(record["scan_list_cvs"], key=repr)
    scans = []
    for scan in record["scans"]:
        item = dict(scan)
        cfg = scan["config"]
        if cfg is not None:
            settings = cfg["scan_settings"]
            settings_obj = None
            if settings is not None:
                settings_obj = {
                    "id": settings["id"],
                    "cvs": settings["cvs"],
                    "targets": settings["targets"],
                    "source_file_refs": settings["source_file_refs"],
                }
            item["config"] = {
                "id": cfg["id"],
                "cvs": cfg["cvs"],
                "components": [
                    {
                        "kind": c["kind"],
                        "order": c["order"],
                        "cvs": c["cvs"],
                    }
                    for c in cfg["components"]
                ],
                "scan_settings_ref": cfg["scan_settings_ref"],
                "scan_settings": settings_obj,
            }
        scans.append(item)
    out["scans"] = scans
    out["precursors"] = [
        {
            "attrs": p["attrs"],
            "selected_ions": p["selected_ions"],
            "selected_ion_other_terms": p["selected_ion_other_terms"],
            "isolation_window": p["isolation_window"],
            "isolation_window_other_terms": p["isolation_window_other_terms"],
            "activation": p["activation"],
            "activation_other_terms": p["activation_other_terms"],
        }
        for p in record["precursors"]
    ]
    return out


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _oracle_raw_counts(root: ET.Element) -> dict[str, int]:
    counts: dict[str, int] = {}
    for local_name in (
        "userParam",
        "software",
        "dataProcessing",
        "sourceFile",
        "referenceableParamGroup",
        "scanSettings",
    ):
        counts[local_name] = sum(
            1 for elem in root.iter() if _local(elem) == local_name
        )
    counts["precursor_spectrum_refs"] = sum(
        1
        for elem in root.iter()
        if _local(elem) == "precursor" and elem.get("spectrumRef") is not None
    )
    counts["scan_external_spectrum_ids"] = sum(
        1
        for elem in root.iter()
        if _local(elem) == "scan" and elem.get("externalSpectrumID") is not None
    )
    counts["config_scan_settings_refs"] = sum(
        1
        for elem in root.iter()
        if _local(elem) == "instrumentConfiguration"
        and elem.get("scanSettingsRef") is not None
    )
    return counts


def build_report() -> dict[str, Any]:
    fixtures: list[dict[str, Any]] = []
    all_ok = True
    for name, meta in FIXTURES.items():
        path = DATA / name
        root = _mzml_root(path)
        header, expected_spectra, missing_groups, unresolved_refs = (
            _independent_spectra(root)
        )
        spectra = list(mzml.iter_spectra(path))
        reader_contexts = [
            spectrum.acquisition
            for spectrum in spectra
            if isinstance(spectrum.acquisition, InstrumentContext)
        ]
        mismatches: list[str] = []
        if len(reader_contexts) != len(expected_spectra):
            mismatches.append(
                f"spectrum count reader={len(reader_contexts)} expected={len(expected_spectra)}"
            )
        for index, (context, expected_spec) in enumerate(
            zip(reader_contexts, expected_spectra, strict=False)
        ):
            observed = _normalise_reader_record(_reader_record(context))
            expected = _expected_record(expected_spec)
            if observed != expected:
                # Record concise mismatch paths without dumping embedded arrays.
                for key in expected:
                    if observed.get(key) != expected[key]:
                        mismatches.append(f"spectrum[{index}].{key}")
        first = reader_contexts[0] if reader_contexts else None
        observed_header = {
            "run_id": first.run_id if first is not None else None,
            "default_config_ref": (
                first.run_default_instrument_configuration_ref
                if first is not None
                else None
            ),
            "run_cvs": _cv_tuples(first.run_terms) if first is not None else [],
            "run_user_params": [],
        }
        expected_header = {
            "run_id": header["run_id"],
            "default_config_ref": header["default_config_ref"],
            "run_cvs": _norm_cv_list(header["run_cvs"]),
            "run_user_params": [],
        }
        if observed_header != expected_header:
            for key in expected_header:
                if observed_header.get(key) != expected_header[key]:
                    mismatches.append(f"header.{key}")
        for context in reader_contexts:
            if list(context.unresolved_groups) != missing_groups:
                mismatches.append("unresolved_groups")
                break
            if list(context.unresolved_references) != unresolved_refs:
                mismatches.append("unresolved_references")
                break
        passed = not mismatches
        all_ok = all_ok and passed
        fixtures.append(
            {
                "local_name": name,
                "upstream_path": meta["upstream"],
                "upstream_url": (
                    f"https://github.com/OpenMS/OpenMS/blob/{OPENMS_COMMIT}/"
                    f"{meta['upstream']}"
                ),
                "upstream_commit": OPENMS_COMMIT,
                "license": "BSD-3-Clause (tests/data/acquisition/OpenMS-LICENSE.txt)",
                "sha256": _sha256(path),
                "lineage": meta["lineage"],
                "features": meta["features"],
                "spectra": len(reader_contexts),
                "oracle_raw_declaration_counts": _oracle_raw_counts(root),
                "user_params_compared": False,
                "user_param_note": "userParam, software and dataProcessing "
                "declarations are counted by the oracle but are outside the "
                "current acquisition slice; see docs/acquisition-context.md.",
                "expected_unresolved_groups": missing_groups,
                "expected_unresolved_references": unresolved_refs,
                "checks_passed": passed,
                "mismatches": mismatches,
            }
        )
    return {
        "schema": "msmcp.issue16_acquisition_fidelity.v1",
        "issue": 16,
        "purpose": "Independent XML-oracle comparison of MSMCP acquisition metadata "
        "decoding against pinned real-format OpenMS fixtures. Parser fidelity only; "
        "not analytical validation of delivered instrument settings. userParam, "
        "software and dataProcessing declarations are counted for traceability but "
        "are not interpreted or compared as acquisition fields.",
        "environment": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "platform": platform.platform(),
        },
        "checks_passed": all_ok,
        "fixtures": fixtures,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    report = build_report()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    if not report["checks_passed"]:
        raise SystemExit("acquisition fidelity validation failed")
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
