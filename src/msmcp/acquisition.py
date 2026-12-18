"""Source declarations for a bounded subset of PSI-MS acquisition metadata."""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from typing import Any, Literal

# Select by accession AND owning mzML element. In particular, a detector's
# resolution is not a scan's mass resolution. Never classify by display name.
SPECTRUM = {"MS:1000511", "MS:1000130", "MS:1000129"}
SCAN = {"MS:1000016", "MS:1000011", "MS:1000800"}
ION = {"MS:1000744", "MS:1000041"}
WINDOW = {"MS:1000827", "MS:1000828", "MS:1000829"}
METHODS = {
    "MS:1000133": "CID",
    "MS:1000134": "plasma desorption",
    "MS:1000135": "post-source decay",
    "MS:1000136": "SID",
    "MS:1000242": "BIRD",
    "MS:1000250": "ECD",
    "MS:1000262": "IRMPD",
    "MS:1000282": "SORI",
    "MS:1000422": "beam-type CID",
    "MS:1000433": "low-energy CID",
    "MS:1000435": "photodissociation",
    "MS:1000598": "ETD",
    "MS:1000599": "PQD",
    "MS:1001880": "in-source CID",
    "MS:1002000": "LIFT",
    "MS:1002472": "trap-type CID",
    "MS:1002481": "higher energy beam-type CID",
    "MS:1002631": "EThcD",
    "MS:1002678": "supplemental beam-type CID",
    "MS:1002679": "supplemental CID",
    "MS:1003182": "ETciD",
    "MS:1003246": "UVPD",
    "MS:1003247": "NETD",
    "MS:1003294": "EAD",
}
ACTIVATION = set(METHODS) | {
    "MS:1000044",  # generic dissociation method
    "MS:1000045",  # collision energy
    "MS:1000138",  # normalized collision energy
    "MS:1000509",  # generic activation energy
    "MS:1002013",  # collision energy ramp start
    "MS:1002014",  # collision energy ramp end
    "MS:1002218",  # percent collision energy ramp start
    "MS:1002219",  # percent collision energy ramp end
    "MS:1002680",  # supplemental collision energy
    "MS:1003181",  # combined dissociation method
}
COMPONENT_KINDS = {"source", "analyzer", "detector"}


_UNIT_NAMES = {
    "UO:0000266": {"ev", "electronvolt", "electron volt"},
    "UO:0000187": {"percent", "%"},
    "MS:1000040": {"m/z"},
}


@dataclass(frozen=True, slots=True)
class Declaration:
    """Verbatim XML attributes. A declaration alone establishes no measurement."""

    accession: str
    source_name: str | None
    value: str | None
    unit_accession: str | None
    unit_name: str | None
    group_ref: str | None
    cv_ref: str | None = None
    unit_cv_ref: str | None = None


Terms = tuple[Declaration, ...]


@dataclass(frozen=True, slots=True)
class Quantity:
    value: float | None
    status: Literal[
        "reported",
        "unknown",
        "invalid_value",
        "unknown_unit",
        "multiple_values",
        "unresolved_reference",
    ]


def _quantity(
    terms: Terms, accession: str, unit: str, *, unresolved: bool = False
) -> Quantity:
    """Resolve a single finite nonnegative quantity, keeping the original terms."""
    if unresolved:
        return Quantity(None, "unresolved_reference")
    values: set[float] = set()
    for term in terms:
        if term.accession != accession:
            continue
        if term.unit_accession != unit or (
            term.unit_name and term.unit_name.strip().lower() not in _UNIT_NAMES[unit]
        ):
            return Quantity(None, "unknown_unit")
        try:
            number = float(term.value or "")
        except ValueError:
            return Quantity(None, "invalid_value")
        if not math.isfinite(number) or number < 0:
            return Quantity(None, "invalid_value")
        values.add(number)
    if len(values) > 1:
        return Quantity(None, "multiple_values")
    return Quantity(values.pop(), "reported") if values else Quantity(None, "unknown")


def _bounds(window: Terms) -> tuple[float, float] | None:
    target, lower, upper = (
        _quantity(window, term, "MS:1000040").value
        for term in ("MS:1000827", "MS:1000828", "MS:1000829")
    )
    if target is None or lower is None or upper is None:
        return None
    if target <= 0 or target < lower or not math.isfinite(target + upper):
        return None
    return target - lower, target + upper


@dataclass(frozen=True, slots=True)
class Precursor:
    spectrum_ref: str | None
    source_file_ref: str | None
    external_spectrum_id: str | None
    selected_ions: tuple[Terms, ...]
    isolation_window: Terms
    activation: Terms
    collision_energy_ev: Quantity
    normalized_collision_energy_percent: Quantity
    derived_isolation_bounds_mz: tuple[float, float] | None
    isolation_window_other_terms: Terms = ()
    activation_other_terms: Terms = ()
    selected_ion_other_terms: tuple[tuple[int, Terms], ...] = ()

    def activation_summary(self) -> str:
        methods = [
            METHODS[t.accession] for t in self.activation if t.accession in METHODS
        ]
        energies = []
        for quantity, unit in (
            (self.collision_energy_ev, "eV"),
            (self.normalized_collision_energy_percent, "% NCE"),
        ):
            if quantity.value is not None:
                energies.append(f"{quantity.value:g} {unit}")
            elif quantity.status != "unknown":
                energies.append(f"unknown ({quantity.status})")
        if not methods and not energies:
            return "unknown"
        return f"{', '.join(methods) or 'method unknown'}, collision energy {', '.join(energies) or 'unknown'}"


@dataclass(frozen=True, slots=True)
class Component:
    kind: str
    order: str | None
    terms: Terms


@dataclass(frozen=True, slots=True)
class ScanTarget:
    """One ``targetList/target`` param group, preserving CV terms verbatim."""

    terms: Terms


@dataclass(frozen=True, slots=True)
class ScanSettings:
    """Resolved ``scanSettings`` declaration referenced by a configuration."""

    id: str | None
    terms: Terms
    targets: tuple[ScanTarget, ...] = ()
    source_file_refs: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Configuration:
    components: tuple[Component, ...]
    scan_settings_ref: str | None
    id: str | None = None
    terms: Terms = ()
    scan_settings: ScanSettings | None = None


@dataclass(frozen=True, slots=True)
class Scan:
    spectrum_ref: str | None
    source_file_ref: str | None
    external_spectrum_id: str | None
    terms: Terms
    configuration_ref: str | None
    reference_source: Literal["scan", "run"] | None
    configuration: Configuration | None
    other_terms: Terms = ()
    scan_windows: tuple[Terms, ...] = ()


def _present_fields(fields: list[tuple[str, Any]]) -> dict[str, Any]:
    """Sparse wire form. Preserve ordered scopes, including empty precursors."""
    return {name: value for name, value in fields if value is not None and value != ()}


@dataclass(frozen=True, slots=True)
class InstrumentContext:
    native_id: str | None
    spectrum_terms: Terms
    scans: tuple[Scan, ...]
    precursors: tuple[Precursor, ...]
    unresolved_groups: tuple[str, ...]
    run_id: str | None = None
    run_default_instrument_configuration_ref: str | None = None
    run_terms: Terms = ()
    other_spectrum_terms: Terms = ()
    unresolved_references: tuple[str, ...] = ()
    scan_list_terms: Terms = ()
    source_file_ref: str | None = None
    data_processing_ref: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"format": "mzML", **asdict(self, dict_factory=_present_fields)}


@dataclass(frozen=True, slots=True)
class MGFAcquisition:
    """Last block-local source declarations used by the released MGF reader."""

    pepmass: str | None
    mslevel: str | None
    ionmode: str | None
    charge: str | None
    z: str | None
    rtinseconds: str | None
    rtinminutes: str | None

    def to_dict(self) -> dict[str, Any]:
        return {"format": "MGF", **asdict(self)}


SourceAcquisition = InstrumentContext | MGFAcquisition


def activation_summary(context: SourceAcquisition | None) -> str:
    if not isinstance(context, InstrumentContext) or not context.precursors:
        return "unknown"
    rows = [p.activation_summary() for p in context.precursors[:4]]
    if len(context.precursors) > len(rows):
        rows.append(f"{len(context.precursors) - len(rows)} more precursors")
    return " / ".join(rows)


class AcquisitionReader:
    """Per-stream header references, resolved only at their use sites."""

    def __init__(self) -> None:
        self.groups: dict[str, ET.Element] = {}
        self.configurations: dict[str, ET.Element] = {}
        self.scan_settings: dict[str, ET.Element] = {}
        self.run_default: str | None = None
        self.run_id: str | None = None
        self.run_element: ET.Element | None = None

    def header(self, event: str, elem: ET.Element) -> None:
        tag = elem.tag.rsplit("}", 1)[-1]
        if event == "start" and tag == "run":
            self.run_default = elem.get("defaultInstrumentConfigurationRef")
            self.run_id = elem.get("id")
            self.run_element = elem
        elif event == "end" and (identifier := elem.get("id")):
            if tag == "referenceableParamGroup":
                self.groups[identifier] = elem
            elif tag == "instrumentConfiguration":
                self.configurations[identifier] = elem
            elif tag == "scanSettings":
                self.scan_settings[identifier] = elem

    @staticmethod
    def _declaration(cv: ET.Element, group: str | None) -> Declaration:
        return Declaration(
            cv.get("accession", ""),
            cv.get("name"),
            cv.get("value"),
            cv.get("unitAccession"),
            cv.get("unitName"),
            group,
            cv.get("cvRef"),
            cv.get("unitCvRef"),
        )

    def terms(
        self,
        elem: ET.Element,
        allowed: set[str] | None,
        missing: list[str],
        other: list[Declaration] | None = None,
    ) -> Terms:
        terms: list[Declaration] = []
        for child in elem:
            tag = child.tag.rsplit("}", 1)[-1]
            group = None
            if tag == "referenceableParamGroupRef":
                group = child.get("ref", "")
                target = self.groups.get(group)
                if target is None:
                    missing.append(group)
                    continue
                params = target.findall("{*}cvParam")
            elif tag == "cvParam":
                params = [child]
            else:
                continue
            for cv in params:
                accession = cv.get("accession", "")
                if allowed is not None and accession not in allowed:
                    if other is not None:
                        other.append(self._declaration(cv, group))
                    continue
                terms.append(self._declaration(cv, group))
        return tuple(terms)

    @staticmethod
    def _note_unresolved(unresolved: list[str], reference: str) -> None:
        if reference not in unresolved:
            unresolved.append(reference)

    def scan_settings_record(
        self, ref: str | None, missing: list[str], unresolved: list[str]
    ) -> ScanSettings | None:
        if ref is None:
            return None
        elem = self.scan_settings.get(ref)
        if elem is None:
            self._note_unresolved(unresolved, f"scanSettingsRef:{ref}")
            return None
        targets = tuple(
            ScanTarget(self.terms(target, None, missing))
            for target in elem.findall("{*}targetList/{*}target")
        )
        source_file_refs = tuple(
            source_ref.get("ref", "")
            for source_ref in elem.findall("{*}sourceFileRefList/{*}sourceFileRef")
            if source_ref.get("ref") is not None
        )
        return ScanSettings(
            elem.get("id", ref),
            self.terms(elem, None, missing),
            targets,
            source_file_refs,
        )

    def scan(self, scan: ET.Element, missing: list[str], unresolved: list[str]) -> Scan:
        explicit = "instrumentConfigurationRef" in scan.attrib
        ref = scan.get("instrumentConfigurationRef") if explicit else self.run_default
        origin: Literal["scan", "run"] | None = None
        if ref is not None:
            origin = "scan" if explicit else "run"
        cfg = self.configurations.get(ref) if ref is not None else None
        configuration = None
        if ref is not None and cfg is None:
            self._note_unresolved(unresolved, f"instrumentConfigurationRef:{ref}")
        if cfg is not None:
            components = []
            for component in cfg.findall("{*}componentList/*"):
                kind = component.tag.rsplit("}", 1)[-1]
                if kind in COMPONENT_KINDS:
                    components.append(
                        Component(
                            kind,
                            component.get("order"),
                            self.terms(component, None, missing),
                        )
                    )
            scan_settings_ref = cfg.get("scanSettingsRef")
            configuration = Configuration(
                tuple(components),
                scan_settings_ref,
                cfg.get("id", ref),
                self.terms(cfg, None, missing),
                self.scan_settings_record(scan_settings_ref, missing, unresolved),
            )
        other: list[Declaration] = []
        terms = self.terms(scan, SCAN, missing, other)
        scan_windows = tuple(
            self.terms(window, None, missing)
            for window in scan.findall("{*}scanWindowList/{*}scanWindow")
        )
        return Scan(
            scan.get("spectrumRef"),
            scan.get("sourceFileRef"),
            scan.get("externalSpectrumID"),
            terms,
            ref,
            origin,
            configuration,
            tuple(other),
            scan_windows,
        )

    def spectrum(self, elem: ET.Element) -> InstrumentContext:
        missing: list[str] = []
        unresolved: list[str] = []
        run_terms = (
            self.terms(self.run_element, None, missing)
            if self.run_element is not None
            else ()
        )
        spectrum_other: list[Declaration] = []
        spectrum_terms = self.terms(elem, SPECTRUM, missing, spectrum_other)
        scan_list_terms = tuple(
            term
            for scan_list in elem.findall("{*}scanList")
            for term in self.terms(scan_list, None, missing)
        )
        scans = tuple(
            self.scan(s, missing, unresolved)
            for s in elem.findall("{*}scanList/{*}scan")
        )
        precursors = []
        for p in elem.findall("{*}precursorList/{*}precursor"):
            ions = []
            ion_other_terms = []
            for ion_index, ion in enumerate(
                p.findall("{*}selectedIonList/{*}selectedIon")
            ):
                ion_other: list[Declaration] = []
                ions.append(self.terms(ion, ION, missing, ion_other))
                if ion_other:
                    ion_other_terms.append((ion_index, tuple(ion_other)))
            missing_window: list[str] = []
            window_other: list[Declaration] = []
            window = tuple(
                t
                for w in p.findall("{*}isolationWindow")
                for t in self.terms(w, WINDOW, missing_window, window_other)
            )
            missing_activation: list[str] = []
            activation_other: list[Declaration] = []
            activation = tuple(
                t
                for a in p.findall("{*}activation")
                for t in self.terms(a, ACTIVATION, missing_activation, activation_other)
            )
            missing.extend(missing_window)
            missing.extend(missing_activation)
            precursors.append(
                Precursor(
                    p.get("spectrumRef"),
                    p.get("sourceFileRef"),
                    p.get("externalSpectrumID"),
                    tuple(ions),
                    window,
                    activation,
                    _quantity(
                        activation,
                        "MS:1000045",
                        "UO:0000266",
                        unresolved=bool(missing_activation),
                    ),
                    _quantity(
                        activation,
                        "MS:1000138",
                        "UO:0000187",
                        unresolved=bool(missing_activation),
                    ),
                    None if missing_window else _bounds(window),
                    tuple(window_other),
                    tuple(activation_other),
                    tuple(ion_other_terms),
                )
            )
        return InstrumentContext(
            elem.get("id"),
            spectrum_terms,
            scans,
            tuple(precursors),
            tuple(missing),
            self.run_id,
            self.run_default,
            run_terms,
            tuple(spectrum_other),
            tuple(unresolved),
            scan_list_terms,
            elem.get("sourceFileRef"),
            elem.get("dataProcessingRef"),
        )
