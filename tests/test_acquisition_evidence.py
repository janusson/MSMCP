"""Independent arithmetic and status tests for acquisition-aware QC evidence."""

from __future__ import annotations

import base64
import json
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from conftest import _binary_array  # type: ignore[import-not-found]

from msmcp import mzml
from msmcp.acquisition import InstrumentContext
from msmcp.acquisition_evidence import (
    AcquisitionEvidenceTracker,
    SpectrumEvidence,
    fragment_region_evidence,
    noise_floor_status,
)
from msmcp.mzml import Spectrum
from msmcp.security import SecurityPolicy
from msmcp.tools import qc

DATA = Path(__file__).parent / "data"
FIXTURE = DATA / "acquisition_evidence_fixtures.json"
ACQUISITION = DATA / "acquisition"


def _fixture() -> dict[str, Any]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _cv(
    accession: str,
    name: str = "",
    value: str | None = None,
    *,
    unit_accession: str | None = None,
    unit_name: str | None = None,
) -> str:
    attrs = ['cvRef="MS"', f'accession="{accession}"', f'name="{name}"']
    if value is not None:
        attrs.append(f'value="{value}"')
    if unit_accession is not None:
        attrs.append(f'unitAccession="{unit_accession}"')
    if unit_name is not None:
        attrs.append(f'unitName="{unit_name}"')
    return "<cvParam " + " ".join(attrs) + "/>"


def _selected_ion_xml(ion: dict[str, Any]) -> str:
    parts = []
    if ion.get("mz") is not None:
        parts.append(
            _cv(
                "MS:1000744",
                "selected ion m/z",
                str(ion["mz"]),
                unit_accession=ion.get("unit_accession", "MS:1000040"),
                unit_name=ion.get("unit_name", "m/z"),
            )
        )
    if ion.get("charge") is not None:
        parts.append(_cv("MS:1000041", "charge state", str(ion["charge"])))
    return "<selectedIon>" + "".join(parts) + "</selectedIon>"


def _precursor_xml(precursor: dict[str, Any]) -> str:
    attrs = []
    if precursor.get("spectrum_ref") is not None:
        attrs.append(f'spectrumRef="{precursor["spectrum_ref"]}"')
    attr_text = (" " + " ".join(attrs)) if attrs else ""
    parts = [f"<precursor{attr_text}>"]
    isolation_parts = []
    for key, accession, name in (
        ("target", "MS:1000827", "isolation window target m/z"),
        ("lower", "MS:1000828", "isolation window lower offset"),
        ("upper", "MS:1000829", "isolation window upper offset"),
    ):
        if precursor.get(key) is not None:
            isolation_parts.append(
                _cv(
                    accession,
                    name,
                    str(precursor[key]),
                    unit_accession="MS:1000040",
                    unit_name="m/z",
                )
            )
    for extra in precursor.get("extra_window_cv", []):
        isolation_parts.append(_cv(**extra))
    if isolation_parts:
        parts.append(
            "<isolationWindow>" + "".join(isolation_parts) + "</isolationWindow>"
        )
    ions = precursor.get("selected_ions", [])
    if ions:
        parts.append(
            f'<selectedIonList count="{len(ions)}">'
            + "".join(_selected_ion_xml(ion) for ion in ions)
            + "</selectedIonList>"
        )
    parts.append(
        "<activation>"
        + _cv(
            precursor.get("activation", "MS:1000422"),
            "beam-type collision-induced dissociation",
        )
        + "</activation>"
    )
    parts.append("</precursor>")
    return "".join(parts)


def _spectrum_xml(spectrum: dict[str, Any]) -> str:
    index = spectrum.get("index", 0)
    peaks = spectrum.get("peaks", [])
    mz_values = [float(mz) for mz, _ in peaks]
    intensity_values = [float(value) for _, value in peaks]
    parts = [
        f'<spectrum index="{index}" id="{spectrum.get("id", f"scan={index}")}" '
        f'defaultArrayLength="{len(peaks)}">'
    ]
    if spectrum.get("ms_level") is not None:
        parts.append(_cv("MS:1000511", "ms level", str(spectrum["ms_level"])))
    polarity = spectrum.get("polarity")
    if polarity == "positive":
        parts.append(_cv("MS:1000130", "positive scan"))
    elif polarity == "negative":
        parts.append(_cv("MS:1000129", "negative scan"))
    representation = spectrum.get("representation")
    if representation == "centroid":
        parts.append(_cv("MS:1000127", "centroid spectrum"))
    elif representation == "profile":
        parts.append(_cv("MS:1000128", "profile spectrum"))
    for extra in spectrum.get("extra_spectrum_cv", []):
        parts.append(_cv(**extra))
    scan_parts = []
    rt_min = spectrum.get("rt_min")
    if rt_min is not None:
        scan_parts.append(
            _cv(
                "MS:1000016",
                "scan start time",
                str(float(rt_min) * 60.0),
                unit_accession="UO:0000010",
                unit_name="second",
            )
        )
    parts.append(f'<scanList count="1"><scan>{"".join(scan_parts)}</scan></scanList>')
    precursors = spectrum.get("precursors")
    if precursors is None and spectrum.get("precursor") is not None:
        precursors = [spectrum["precursor"]]
    if precursors:
        parts.append(
            f'<precursorList count="{len(precursors)}">'
            + "".join(_precursor_xml(item) for item in precursors)
            + "</precursorList>"
        )
    parts.append(
        '<binaryDataArrayList count="2">'
        + _binary_array("mz", mz_values)
        + _binary_array("intensity", intensity_values)
        + "</binaryDataArrayList></spectrum>"
    )
    return "".join(parts)


def _mzml_document(
    spectra: list[dict[str, Any]],
    *,
    transmission: str | None = None,
) -> str:
    header = ""
    if transmission is not None:
        header = (
            '<instrumentConfigurationList count="1">'
            '<instrumentConfiguration id="ic_0">'
            + _cv("MS:1001911", "Q Exactive")
            + '<componentList count="1"><analyzer order="1">'
            + _cv("MS:1000084", "time-of-flight")
            + _cv("MS:1000236", "transmission", transmission)
            + "</analyzer></componentList></instrumentConfiguration>"
            "</instrumentConfigurationList>"
        )
        run_attrs = 'id="run" defaultInstrumentConfigurationRef="ic_0"'
    else:
        run_attrs = 'id="run"'
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<mzML xmlns="http://psi.hupo.org/ms/mzml" version="1.1.0">'
        + header
        + f'<run {run_attrs}><spectrumList count="{len(spectra)}" '
        'defaultDataProcessingRef="dp">'
        + "".join(_spectrum_xml(item) for item in spectra)
        + "</spectrumList></run></mzML>"
    )


def _write(path: Path, spectra: list[dict[str, Any]], **kwargs: Any) -> list[Spectrum]:
    path.write_text(_mzml_document(spectra, **kwargs), encoding="utf-8")
    return list(mzml.iter_spectra(path))


def _spectrum(
    *,
    index: int = 0,
    ms_level: int | None,
    precursor_mz: float | None = 300.0,
    mz: list[float],
    intensity: list[float],
    representation: str | None = "centroid",
) -> Spectrum:
    return Spectrum(
        index=index,
        ms_level=ms_level,
        retention_time=None,
        precursor_mz=precursor_mz,
        mz=np.asarray(mz, dtype=np.float64),
        intensity=np.asarray(intensity, dtype=np.float64),
        representation=representation,
    )


def test_noise_floor_applicability_is_explicit_by_representation() -> None:
    centroid = noise_floor_status("centroid")
    profile = noise_floor_status("profile")
    unknown = noise_floor_status(None)
    assert centroid.status == "unsupported_centroided_peak_list"
    assert profile.status == "unsupported_profile_without_validated_noise_model"
    assert unknown.status == "unsupported_representation_unknown"
    assert "retained features" in centroid.detail
    assert "validated" in profile.detail
    assert "ambiguous" in unknown.detail


def test_fragment_region_matches_independent_fixture_arithmetic() -> None:
    case = _fixture()["fragment_region"]
    peaks = [(float(mz), float(intensity)) for mz, intensity in case["peaks"]]
    spectrum = _spectrum(
        ms_level=int(case["ms_level"]),
        representation=str(case["representation"]),
        precursor_mz=float(case["precursor_mz"]),
        mz=[mz for mz, _ in peaks],
        intensity=[intensity for _, intensity in peaks],
    )
    evidence = fragment_region_evidence(spectrum)
    assert evidence.status == "evaluated"
    assert evidence.fragment_peak_count == case["expected_fragment_peak_count"]
    assert (
        evidence.at_or_above_precursor_peak_count
        == case["expected_at_or_above_precursor_peak_count"]
    )
    assert evidence.fragment_region_intensity == pytest.approx(
        case["expected_fragment_region_intensity"]
    )
    assert evidence.total_positive_intensity == pytest.approx(
        case["expected_total_positive_intensity"]
    )
    assert evidence.fragment_region_intensity_fraction == pytest.approx(
        case["expected_fragment_region_intensity_fraction"]
    )
    assert evidence.precursor is not None
    assert evidence.precursor.source == "spectrum_scalar"


@pytest.mark.parametrize(
    ("ms_level", "representation", "precursor_mz", "expected_status"),
    [
        (1, "centroid", 300.0, "not_applicable_not_tandem"),
        (None, "centroid", 300.0, "not_evaluated_ms_level_unavailable"),
        (2, "profile", 300.0, "not_evaluated_profile_representation"),
        (2, None, 300.0, "not_evaluated_representation_unknown"),
        (2, "centroid", None, "not_evaluated_precursor_missing"),
        (2, "centroid", float("nan"), "not_evaluated_precursor_ambiguous"),
    ],
)
def test_fragment_region_statuses_preserve_missing_and_representation(
    ms_level: int | None,
    representation: str | None,
    precursor_mz: float | None,
    expected_status: str,
) -> None:
    spectrum = _spectrum(
        ms_level=ms_level,
        representation=representation,
        precursor_mz=precursor_mz,
        mz=[100.0, 200.0],
        intensity=[2.0, 4.0],
    )
    evidence = fragment_region_evidence(spectrum)
    assert evidence.status == expected_status
    assert evidence.fragment_region_intensity_fraction is None


def test_fragment_region_excludes_nonpositive_nonfinite_values_and_reports_fraction() -> (
    None
):
    spectrum = _spectrum(
        ms_level=2,
        mz=[100.0, 150.0, 200.0, 250.0, 300.0],
        intensity=[10.0, 0.0, 30.0, -2.0, float("nan")],
    )
    evidence = fragment_region_evidence(spectrum)
    assert evidence.status == "evaluated"
    # 100 and 200 are finite positive below precursor; 150 zero, 250 negative,
    # and 300 (also NaN intensity) are excluded.
    assert evidence.fragment_peak_count == 2
    assert evidence.at_or_above_precursor_peak_count == 0
    assert evidence.excluded_peak_count == 3
    assert evidence.fragment_region_intensity_fraction == pytest.approx(1.0)


def test_fragment_region_empty_positive_intensity_is_not_perfect_authenticity() -> None:
    spectrum = _spectrum(ms_level=2, mz=[100.0], intensity=[0.0])
    evidence = fragment_region_evidence(spectrum)
    assert evidence.status == "evaluated_no_positive_intensity"
    assert evidence.fragment_peak_count == 0
    assert evidence.at_or_above_precursor_peak_count == 0
    assert evidence.fragment_region_intensity_fraction is None


def test_mzml_selected_ion_conflicts_and_units_are_preserved(tmp_path: Path) -> None:
    base = {
        "ms_level": 2,
        "representation": "centroid",
        "polarity": "positive",
        "rt_min": 1.0,
        "peaks": [(100.0, 5.0), (500.0, 20.0)],
    }
    valid = _write(
        tmp_path / "valid.mzML",
        [
            {
                **base,
                "precursor": {
                    "spectrum_ref": None,
                    "selected_ions": [{"mz": 500.0}],
                },
            }
        ],
    )[0]
    assert isinstance(valid.acquisition, InstrumentContext)
    resolution = fragment_region_evidence(valid).precursor
    assert resolution is not None
    assert resolution.mz == 500.0
    assert resolution.status == "unambiguous_mzml_selected_ion"
    assert resolution.unit_status == "mz_unit"

    no_unit = _write(
        tmp_path / "no-unit.mzML",
        [
            {
                **base,
                "precursor": {
                    "selected_ions": [
                        {"mz": 500.0, "unit_accession": None, "unit_name": None}
                    ]
                },
            }
        ],
    )[0]
    resolution = fragment_region_evidence(no_unit).precursor
    assert resolution is not None and resolution.unit_status == "unit_not_stated"

    conflicting = _write(
        tmp_path / "conflicting.mzML",
        [
            {
                **base,
                "precursor": {
                    "selected_ions": [{"mz": 500.0}, {"mz": 501.0}],
                },
            }
        ],
    )[0]
    assert fragment_region_evidence(conflicting).status == (
        "not_evaluated_precursor_ambiguous"
    )

    wrong_unit = _write(
        tmp_path / "wrong-unit.mzML",
        [
            {
                **base,
                "precursor": {
                    "selected_ions": [
                        {
                            "mz": 500.0,
                            "unit_accession": "UO:0000010",
                            "unit_name": "second",
                        }
                    ]
                },
            }
        ],
    )[0]
    resolution = fragment_region_evidence(wrong_unit).precursor
    assert resolution is not None
    assert resolution.mz is None
    assert resolution.unit_status == "unsupported_or_conflicting_unit"
    assert fragment_region_evidence(wrong_unit).status == (
        "not_evaluated_precursor_ambiguous"
    )

    multiple = _write(
        tmp_path / "multiple-precursors.mzML",
        [
            {
                **base,
                "precursors": [
                    {"selected_ions": [{"mz": 500.0}]},
                    {"selected_ions": [{"mz": 600.0}]},
                ],
            }
        ],
    )[0]
    resolution = fragment_region_evidence(multiple).precursor
    assert resolution is not None and resolution.status == "multiple_precursors"


def test_isolation_evidence_matches_independent_fixture_arithmetic(
    tmp_path: Path,
) -> None:
    case = _fixture()["isolation_window"]
    ms1_peaks = [tuple(peak) for peak in case["ms1_peaks"]]
    ms2_peaks = [(100.0, 10.0), (500.0, 20.0)]
    spectra = _write(
        tmp_path / "ms1-ms2.mzML",
        [
            {
                "index": 0,
                "id": "scan=0",
                "ms_level": 1,
                "representation": "centroid",
                "polarity": "positive",
                "rt_min": case["ms1_rt_min"],
                "peaks": ms1_peaks,
            },
            {
                "index": 1,
                "id": "scan=1",
                "ms_level": 2,
                "representation": "centroid",
                "polarity": "positive",
                "rt_min": case["ms2_rt_min"],
                "peaks": ms2_peaks,
                "precursor": {
                    "spectrum_ref": "scan=0",
                    "target": case["precursor_mz"],
                    "lower": 1.0,
                    "upper": 1.0,
                    "selected_ions": [{"mz": case["precursor_mz"]}],
                },
                "extra_spectrum_cv": [
                    {
                        "accession": "MS:1003167",
                        "name": "MSn-1 isolation window precursor purity",
                        "value": "0.42",
                    }
                ],
            },
        ],
    )
    tracker = AcquisitionEvidenceTracker()
    ms1 = tracker.observe(spectra[0], 0)
    assert ms1.noise_floor.status == "unsupported_centroided_peak_list"
    assert ms1.isolation.status == "not_applicable_not_tandem"
    assert ms1.fragment_region.status == "not_applicable_not_tandem"

    ms2 = tracker.observe(spectra[1], 1)
    fragment = ms2.fragment_region
    assert fragment.status == "evaluated"
    assert fragment.fragment_peak_count == 1
    assert fragment.at_or_above_precursor_peak_count == 1
    assert fragment.fragment_region_intensity_fraction == pytest.approx(10.0 / 30.0)

    isolation = ms2.isolation
    assert isolation.status == "observed_ms1_window_composition"
    assert isolation.association == "explicit_spectrum_ref"
    assert isolation.associated_ms1_native_id == "scan=0"
    assert isolation.associated_ms1_index == 0
    assert isolation.associated_ms1_scan_ordinal == 0
    assert isolation.timing_gap_min == pytest.approx(case["expected_timing_gap_min"])
    assert isolation.isolation_bounds_mz == pytest.approx(tuple(case["bounds_mz"]))
    assert isolation.precursor_mz == pytest.approx(case["precursor_mz"])
    assert isolation.ms1_representation == "centroid"
    assert isolation.window_peak_count == case["expected_window_peak_count"]
    assert isolation.window_total_intensity == pytest.approx(
        case["expected_window_total_intensity"]
    )
    assert isolation.precursor_peak_mz == pytest.approx(
        case["expected_precursor_peak_mz"]
    )
    assert isolation.precursor_peak_residual_da == pytest.approx(
        case["expected_precursor_peak_residual_da"]
    )
    assert isolation.precursor_intensity_fraction == pytest.approx(
        case["expected_precursor_intensity_fraction"]
    )
    assert isolation.transmission.status == "not_stated"
    assert isolation.declared_purity.status == "reported"
    assert isolation.declared_purity.value == pytest.approx(0.42)
    assert [term.accession for term in isolation.declared_purity.terms] == [
        "MS:1003167"
    ]


def test_temporal_association_requires_timing_and_matching_polarity(
    tmp_path: Path,
) -> None:
    def run_pair(
        name: str,
        *,
        ms1: dict[str, Any] | None = None,
        ms2_updates: dict[str, Any] | None = None,
        spectrum_ref: str | None = None,
    ) -> SpectrumEvidence:
        ms1_spectrum: dict[str, Any] = {
            "index": 0,
            "id": "scan=0",
            "ms_level": 1,
            "representation": "centroid",
            "polarity": "positive",
            "rt_min": 1.0,
            "peaks": [(499.5, 20.0), (500.0, 60.0), (500.5, 20.0)],
        }
        if ms1:
            ms1_spectrum.update(ms1)
        ms2_spectrum: dict[str, Any] = {
            "index": 1,
            "id": "scan=1",
            "ms_level": 2,
            "representation": "centroid",
            "polarity": "positive",
            "rt_min": 1.1,
            "peaks": [(100.0, 5.0), (500.0, 10.0)],
            "precursor": {
                "spectrum_ref": spectrum_ref,
                "target": 500.0,
                "lower": 1.0,
                "upper": 1.0,
                "selected_ions": [{"mz": 500.0}],
            },
        }
        if ms2_updates:
            ms2_spectrum.update(ms2_updates)
        spectra = _write(tmp_path / f"{name}.mzML", [ms1_spectrum, ms2_spectrum])
        tracker = AcquisitionEvidenceTracker()
        tracker.observe(spectra[0], 0)
        return tracker.observe(spectra[1], 1)

    temporal = run_pair("temporal")
    assert temporal.isolation.status == "observed_ms1_window_composition"
    assert temporal.isolation.association == "nearest_preceding_ms1"
    assert temporal.isolation.timing_gap_min == pytest.approx(0.1)

    conflict = run_pair("polarity", ms2_updates={"polarity": "negative"})
    assert conflict.isolation.status == "ms1_ms2_polarity_conflict"

    missing_polarity = run_pair("missing-polarity", ms1={"polarity": None})
    assert missing_polarity.isolation.status == "ms1_polarity_unavailable_or_unknown"

    missing_time = run_pair("missing-time", ms1={"rt_min": None})
    assert missing_time.isolation.status == "retention_time_unavailable"

    reversed_time = run_pair(
        "reversed-time", ms1={"rt_min": 2.0}, ms2_updates={"rt_min": 1.0}
    )
    assert reversed_time.isolation.status == "ms1_retention_time_after_ms2"

    unresolved = run_pair("unresolved-ref", spectrum_ref="missing-ms1")
    assert unresolved.isolation.status == (
        "explicit_spectrum_ref_unresolved_in_processed_ms1_history"
    )
    assert unresolved.isolation.associated_ms1_native_id is None

    profile_ms1 = run_pair(
        "profile-ms1",
        ms1={"representation": "profile"},
    )
    assert profile_ms1.isolation.status == "ms1_representation_profile_unsupported"

    unknown_ms1 = run_pair("unknown-ms1", ms1={"representation": None})
    assert unknown_ms1.isolation.status == "ms1_representation_unknown"


@pytest.mark.parametrize(
    ("precursor_updates", "expected_status"),
    [
        ({"lower": None, "upper": None}, "isolation_bounds_unavailable"),
        (
            {
                "extra_window_cv": [
                    {"accession": "MS:1000828", "name": "x", "value": "9"}
                ]
            },
            "isolation_bounds_unavailable",
        ),
        ({"target": 520.0}, "precursor_outside_declared_isolation_bounds"),
    ],
)
def test_isolation_bounds_missing_conflicting_and_outside_are_explicit(
    tmp_path: Path,
    precursor_updates: dict[str, Any],
    expected_status: str,
) -> None:
    precursor: dict[str, Any] = {
        "target": 500.0,
        "lower": 1.0,
        "upper": 1.0,
        "selected_ions": [{"mz": 500.0}],
    }
    precursor.update(precursor_updates)
    spectra = _write(
        tmp_path / "bounds.mzML",
        [
            {
                "index": 0,
                "id": "scan=0",
                "ms_level": 1,
                "representation": "centroid",
                "polarity": "positive",
                "rt_min": 1.0,
                "peaks": [(499.5, 20.0), (500.0, 60.0), (500.5, 20.0)],
            },
            {
                "index": 1,
                "id": "scan=1",
                "ms_level": 2,
                "representation": "centroid",
                "polarity": "positive",
                "rt_min": 1.1,
                "peaks": [(100.0, 5.0), (500.0, 10.0)],
                "precursor": precursor,
            },
        ],
    )
    tracker = AcquisitionEvidenceTracker()
    tracker.observe(spectra[0], 0)
    evidence = tracker.observe(spectra[1], 1)
    assert evidence.isolation.status == expected_status


def test_isolation_without_ms1_peaks_and_without_history(tmp_path: Path) -> None:
    spectra = _write(
        tmp_path / "no-ms1.mzML",
        [
            {
                "index": 0,
                "id": "scan=0",
                "ms_level": 2,
                "representation": "centroid",
                "polarity": "positive",
                "rt_min": 1.0,
                "peaks": [(100.0, 5.0), (500.0, 10.0)],
                "precursor": {
                    "target": 500.0,
                    "lower": 1.0,
                    "upper": 1.0,
                    "selected_ions": [{"mz": 500.0}],
                },
            }
        ],
    )
    tracker = AcquisitionEvidenceTracker()
    assert tracker.observe(spectra[0], 0).isolation.status == "no_preceding_ms1"

    with_history = _write(
        tmp_path / "empty-window.mzML",
        [
            {
                "index": 0,
                "id": "scan=0",
                "ms_level": 1,
                "representation": "centroid",
                "polarity": "positive",
                "rt_min": 1.0,
                "peaks": [(100.0, 20.0), (900.0, 30.0)],
            },
            {
                "index": 1,
                "id": "scan=1",
                "ms_level": 2,
                "representation": "centroid",
                "polarity": "positive",
                "rt_min": 1.1,
                "peaks": [(100.0, 5.0), (500.0, 10.0)],
                "precursor": {
                    "target": 500.0,
                    "lower": 1.0,
                    "upper": 1.0,
                    "selected_ions": [{"mz": 500.0}],
                },
            },
        ],
    )
    tracker2 = AcquisitionEvidenceTracker()
    tracker2.observe(with_history[0], 0)
    assert (
        tracker2.observe(with_history[1], 1).isolation.status
        == "no_ms1_peaks_in_isolation_window"
    )


def test_declared_purity_and_transmission_terms_are_preserved_not_verified(
    tmp_path: Path,
) -> None:
    def build_purity(name: str, values: list[str]) -> SpectrumEvidence:
        spectra = _write(
            tmp_path / f"{name}.mzML",
            [
                {
                    "index": 0,
                    "id": "scan=0",
                    "ms_level": 1,
                    "representation": "centroid",
                    "polarity": "positive",
                    "rt_min": 1.0,
                    "peaks": [(500.0, 100.0)],
                },
                {
                    "index": 1,
                    "id": "scan=1",
                    "ms_level": 2,
                    "representation": "centroid",
                    "polarity": "positive",
                    "rt_min": 1.1,
                    "peaks": [(100.0, 5.0), (500.0, 10.0)],
                    "precursor": {
                        "target": 500.0,
                        "lower": 1.0,
                        "upper": 1.0,
                        "selected_ions": [{"mz": 500.0}],
                    },
                    "extra_spectrum_cv": [
                        {
                            "accession": "MS:1003167",
                            "name": "MSn-1 isolation window precursor purity",
                            "value": value,
                        }
                        for value in values
                    ],
                },
            ],
            transmission="0.75",
        )
        tracker = AcquisitionEvidenceTracker()
        tracker.observe(spectra[0], 0)
        return tracker.observe(spectra[1], 1)

    reported = build_purity("purity-reported", ["0.42"])
    assert reported.isolation.declared_purity.status == "reported"
    assert reported.isolation.declared_purity.value == pytest.approx(0.42)
    assert reported.isolation.transmission.status == (
        "declared_without_mz_resolved_window_profile"
    )
    assert [term.accession for term in reported.isolation.transmission.terms] == [
        "MS:1000236"
    ]
    input_evidence = reported.isolation
    assert input_evidence.precursor_intensity_fraction == pytest.approx(1.0)

    invalid = build_purity("purity-invalid", ["1.5"])
    assert invalid.isolation.declared_purity.status == "invalid_value"
    assert invalid.isolation.declared_purity.value is None

    conflicting = build_purity("purity-conflict", ["0.4", "0.6"])
    assert conflicting.isolation.declared_purity.status == "multiple_values"
    assert conflicting.isolation.declared_purity.value is None


def test_bounded_ms1_history_and_peak_budget_are_explicit(tmp_path: Path) -> None:
    spectra = _write(
        tmp_path / "history.mzML",
        [
            {
                "index": 0,
                "id": "scan=0",
                "ms_level": 1,
                "representation": "centroid",
                "polarity": "positive",
                "rt_min": 1.0,
                "peaks": [(500.0, 100.0)],
            },
            {
                "index": 1,
                "id": "scan=1",
                "ms_level": 1,
                "representation": "centroid",
                "polarity": "positive",
                "rt_min": 1.1,
                "peaks": [(500.0, 80.0)],
            },
            {
                "index": 2,
                "id": "scan=2",
                "ms_level": 2,
                "representation": "centroid",
                "polarity": "positive",
                "rt_min": 1.2,
                "peaks": [(100.0, 5.0), (500.0, 10.0)],
                "precursor": {
                    "spectrum_ref": "scan=0",
                    "target": 500.0,
                    "lower": 1.0,
                    "upper": 1.0,
                    "selected_ions": [{"mz": 500.0}],
                },
            },
        ],
    )
    tracker = AcquisitionEvidenceTracker(max_ms1_history=1)
    tracker.observe(spectra[0], 0)
    tracker.observe(spectra[1], 1)
    evidence = tracker.observe(spectra[2], 2)
    assert evidence.isolation.status == (
        "explicit_spectrum_ref_unresolved_in_processed_ms1_history"
    )

    budget_spectra = _write(
        tmp_path / "budget.mzML",
        [
            {
                "index": 0,
                "id": "scan=0",
                "ms_level": 1,
                "representation": "centroid",
                "polarity": "positive",
                "rt_min": 1.0,
                "peaks": [(499.5, 20.0), (500.0, 60.0)],
            },
            {
                "index": 1,
                "id": "scan=1",
                "ms_level": 2,
                "representation": "centroid",
                "polarity": "positive",
                "rt_min": 1.1,
                "peaks": [(100.0, 5.0), (500.0, 10.0)],
                "precursor": {
                    "target": 500.0,
                    "lower": 1.0,
                    "upper": 1.0,
                    "selected_ions": [{"mz": 500.0}],
                },
            },
        ],
    )
    tracker_budget = AcquisitionEvidenceTracker(max_ms1_peak_values=2)
    tracker_budget.observe(budget_spectra[0], 0)
    budget_evidence = tracker_budget.observe(budget_spectra[1], 1)
    assert budget_evidence.isolation.status == "ms1_peak_budget_exceeded"


def _decode_peak_arrays(spectrum_root: Any) -> list[tuple[float, float]]:
    import zlib

    mz_array: list[float] = []
    intensity_array: list[float] = []
    for binary in spectrum_root.findall("{*}binaryDataArrayList/{*}binaryDataArray"):
        accessions = {child.get("accession") for child in binary.findall("{*}cvParam")}
        text = binary.find("{*}binary").text or ""
        raw = base64.b64decode(text)
        if "MS:1000574" in accessions:
            raw = zlib.decompress(raw)
        dtype = "<f4" if "MS:1000521" in accessions else "<f8"
        values = [float(value) for value in np.frombuffer(raw, dtype=dtype)]
        if "MS:1000514" in accessions:
            mz_array = values
        elif "MS:1000515" in accessions:
            intensity_array = values
    return list(zip(mz_array, intensity_array, strict=True))


def test_experimental_acquisition_fixtures_have_expected_fragment_evidence() -> None:
    import xml.etree.ElementTree as ET

    let7 = list(mzml.iter_spectra(ACQUISITION / "let7.mzML"))
    let7_evidence = AcquisitionEvidenceTracker().observe(let7[0], 0)
    assert let7_evidence.fragment_region.status == "evaluated"
    assert let7_evidence.fragment_region.precursor is not None
    assert let7_evidence.fragment_region.precursor.source == "mzml_selected_ion"
    assert let7_evidence.isolation.status == "no_preceding_ms1"
    root = ET.parse(ACQUISITION / "let7.mzML")
    spectrum_root = root.find(".//{*}spectrum")
    assert spectrum_root is not None
    peaks = _decode_peak_arrays(spectrum_root)
    precursor_mz = 2263.62036132812
    below = [peak for peak in peaks if peak[0] < precursor_mz]
    total = math.fsum(intensity for _, intensity in peaks)
    below_total = math.fsum(intensity for _, intensity in below)
    assert let7_evidence.fragment_region.fragment_peak_count == len(below)
    assert let7_evidence.fragment_region.at_or_above_precursor_peak_count == (
        len(peaks) - len(below)
    )
    assert let7_evidence.fragment_region.fragment_region_intensity_fraction == (
        pytest.approx(below_total / total)
    )

    yeast = list(mzml.iter_spectra(ACQUISITION / "yeast.mzML"))
    tracker = AcquisitionEvidenceTracker()
    for ordinal, spectrum in enumerate(yeast):
        evidence = tracker.observe(spectrum, ordinal)
        assert evidence.noise_floor.status == "unsupported_centroided_peak_list"
        assert evidence.fragment_region.status == "evaluated"
        assert evidence.isolation.status == "no_preceding_ms1"
        assert evidence.isolation.association is None

    sparse = list(mzml.iter_spectra(ACQUISITION / "sparse-conversion.mzML"))
    sparse_evidence = AcquisitionEvidenceTracker().observe(sparse[0], 0)
    assert sparse_evidence.noise_floor.status == ("unsupported_representation_unknown")
    assert sparse_evidence.fragment_region.status == "not_applicable_not_tandem"
    assert sparse_evidence.isolation.status == "not_applicable_not_tandem"


def test_qc_report_surfaces_bounded_evidence_and_limits(
    tmp_path: Path,
    qc_tools: dict[str, Callable[..., str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case = _fixture()["isolation_window"]
    path = tmp_path / "evidence.mzML"
    _write(
        path,
        [
            {
                "index": 0,
                "id": "scan=0",
                "ms_level": 1,
                "representation": "centroid",
                "polarity": "positive",
                "rt_min": case["ms1_rt_min"],
                "peaks": [tuple(peak) for peak in case["ms1_peaks"]],
            },
            {
                "index": 1,
                "id": "scan=1",
                "ms_level": 2,
                "representation": "centroid",
                "polarity": "positive",
                "rt_min": case["ms2_rt_min"],
                "peaks": [(100.0, 10.0), (500.0, 20.0)],
                "precursor": {
                    "spectrum_ref": "scan=0",
                    "target": case["precursor_mz"],
                    "lower": 1.0,
                    "upper": 1.0,
                    "selected_ions": [{"mz": case["precursor_mz"]}],
                },
                "extra_spectrum_cv": [
                    {
                        "accession": "MS:1003167",
                        "name": "MSn-1 isolation window precursor purity",
                        "value": "0.42",
                    }
                ],
            },
        ],
        transmission="0.75",
    )
    monkeypatch.setattr(qc, "DEFAULT_POLICY", SecurityPolicy(allowed_root=tmp_path))
    report = qc_tools["generate_qc_summary"](str(path))
    assert (
        "### Acquisition-Aware Evidence (bounded; not confidence or purity)" in report
    )
    assert "Noise floor not estimated" in report
    assert "unsupported_centroided_peak_list" in report
    assert "Fragment region" in report
    assert "observed_ms1_window_composition" in report
    assert "explicit_spectrum_ref" in report
    assert "frac=0.6" in report
    assert "other=3" in report
    assert "other_frac=0.4" in report
    assert "nearest_other=nearest_other_peak_tie" in report
    assert "#### Diagnostic Match Detail" in report
    assert "No attributable diagnostic m/z coincidences were observed." in report
    assert "declared=0.4200" in report
    assert "tx=declared_without_mz_resolved_window_profile" in report
    assert "equal-transmission assumption" in report
    assert "Isolation purity is not estimated" in report
    assert "not confidence or purity" in report
    assert "Signal-to-Noise Ratio" not in report


def test_qc_diagnostic_detail_reports_error_intensity_and_context(
    tmp_path: Path,
    qc_tools: dict[str, Callable[..., str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "diagnostic.mzML"
    _write(
        path,
        [
            {
                "index": 0,
                "id": "scan=0",
                "ms_level": 2,
                "representation": "centroid",
                "polarity": "positive",
                "rt_min": 1.0,
                "peaks": [(136.08, 25.0), (300.0, 75.0)],
                "precursor": {
                    "target": 300.0,
                    "lower": 1.0,
                    "upper": 1.0,
                    "selected_ions": [{"mz": 300.0}],
                },
            }
        ],
    )
    monkeypatch.setattr(qc, "DEFAULT_POLICY", SecurityPolicy(allowed_root=tmp_path))
    report = qc_tools["generate_qc_summary"](str(path))
    # 136.08 - 136.0757 = +0.0043 Da; +/-0.0043/136.0757*1e6 = 31.6 ppm.
    assert "#0 Tyrosine immonium: ref=136.0757 obs=136.0800" in report
    assert "err=+0.0043Da (31.6ppm)" in report
    assert "I=25 (frac=0.25)" in report
    assert "ctx=beam-type CID" in report
    assert "bg=not_evaluated_no_declared_background_model" in report
    assert "without a declared model" in report


def test_qc_report_surfaces_profile_noise_floor_unsupported(
    tmp_path: Path,
    qc_tools: dict[str, Callable[..., str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "profile.mzML"
    _write(
        path,
        [
            {
                "index": 0,
                "id": "scan=0",
                "ms_level": 2,
                "representation": "profile",
                "polarity": "positive",
                "rt_min": 1.0,
                "peaks": [(100.0, 10.0), (101.0, 50.0), (300.0, 20.0)],
                "precursor": {
                    "target": 300.0,
                    "lower": 1.0,
                    "upper": 1.0,
                    "selected_ions": [{"mz": 300.0}],
                },
            }
        ],
    )
    monkeypatch.setattr(qc, "DEFAULT_POLICY", SecurityPolicy(allowed_root=tmp_path))
    report = qc_tools["generate_qc_summary"](str(path))
    assert "unsupported_profile_without_validated_noise_model" in report
    assert "not_evaluated_profile_representation" in report
    assert "Noise floor not estimated (no numeric floor or k*MAD)" in report


def test_multiple_precursors_and_tied_ms1_peak_are_explicit(tmp_path: Path) -> None:
    multiple = _write(
        tmp_path / "multiple.mzML",
        [
            {
                "index": 0,
                "id": "scan=0",
                "ms_level": 1,
                "representation": "centroid",
                "polarity": "positive",
                "rt_min": 1.0,
                "peaks": [(500.0, 100.0)],
            },
            {
                "index": 1,
                "id": "scan=1",
                "ms_level": 2,
                "representation": "centroid",
                "polarity": "positive",
                "rt_min": 1.1,
                "peaks": [(100.0, 5.0), (500.0, 10.0)],
                "precursors": [
                    {
                        "target": 500.0,
                        "lower": 1.0,
                        "upper": 1.0,
                        "selected_ions": [{"mz": 500.0}],
                    },
                    {
                        "target": 500.0,
                        "lower": 1.0,
                        "upper": 1.0,
                        "selected_ions": [{"mz": 500.0}],
                    },
                ],
            },
        ],
    )
    tracker = AcquisitionEvidenceTracker()
    tracker.observe(multiple[0], 0)
    assert (
        tracker.observe(multiple[1], 1).isolation.status
        == "not_evaluated_multiple_precursors"
    )

    tied = _write(
        tmp_path / "tied.mzML",
        [
            {
                "index": 0,
                "id": "scan=0",
                "ms_level": 1,
                "representation": "centroid",
                "polarity": "positive",
                "rt_min": 1.0,
                "peaks": [(499.5, 20.0), (500.5, 60.0)],
            },
            {
                "index": 1,
                "id": "scan=1",
                "ms_level": 2,
                "representation": "centroid",
                "polarity": "positive",
                "rt_min": 1.1,
                "peaks": [(100.0, 5.0), (500.0, 10.0)],
                "precursor": {
                    "target": 500.0,
                    "lower": 1.0,
                    "upper": 1.0,
                    "selected_ions": [{"mz": 500.0}],
                },
            },
        ],
    )
    tracker2 = AcquisitionEvidenceTracker()
    tracker2.observe(tied[0], 0)
    tied_evidence = tracker2.observe(tied[1], 1).isolation
    assert tied_evidence.status == "ambiguous_ms1_precursor_peak_tie"
    assert tied_evidence.precursor_intensity_fraction is None
