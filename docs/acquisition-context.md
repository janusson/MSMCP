# Acquisition context in spectrum and library-search results

`load_spectrum` returns the acquisition record in
`provenance.source_acquisition`. A spectrum reference retains the same record.
The spectrum summary, reference summary, QC summary and completed library-search
report display precursor activation. Read the structured record to inspect
individual scans, selected ions, components and source units. QC groups the
activation labels for its first 20 processed spectra and states the coverage,
and uses the structured selected-ion, isolation-bound and scan-window context for
bounded fragment-region and prior-MS1 isolation-window evidence with explicit
missing/ambiguous statuses, observed other-window interference counts and
per-coincidence diagnostic mass-error/intensity detail with acquisition context.
Text summaries show up to four precursors in source order.

## Evidence and interpretation

The mzML reader records declarations at the place they apply. A scan can
override the run's default instrument configuration. Components describe the
referenced instrument configuration. A quadrupole and an Orbitrap in that list
do not establish which component measured a particular peak. An instrument
model name supplies no resolving power, source temperature or collision energy.

| mzML scope | Supported PSI-MS declarations | Interpretation |
| --- | --- | --- |
| Run | `@id`, `@defaultInstrumentConfigurationRef` and direct CV declarations | Run-level scope. The default configuration applies only where a scan has no explicit configuration reference. |
| Spectrum | MS level 1000511, positive/negative scan 1000130/1000129 | Preserve each declaration, including contradictions. Other direct CV declarations are kept in `other_spectrum_terms`. |
| Scan list | Direct CV declarations on `scanList` | Preserve source order and unknown CV terms in `scan_list_terms`; applies to that spectrum's scan list. |
| Scan | Start time 1000016, mass resolution 1000011, mass resolving power 1000800 | Preserve reported values and units. Resolution and resolving power have distinct meanings. Neither establishes measured performance. Other direct scan CV declarations are kept in `other_terms`. |
| Scan window | Scan window lower/upper limit 1000501/1000500 and any other CV declarations | Preserve each `scanWindow` in source order under `scan_windows` with its stated units. |
| Instrument configuration | ID, direct CV declarations, `scanSettingsRef` | Configuration-level; includes instrument model and serial declarations when present, plus unknown CV terms. The configuration is attached to each scan that explicitly references it or receives the run default. A dangling reference is reported in `unresolved_references` and is not replaced by the run default. |
| Instrument source, analyser and detector | Ordered components (source, analyzer, detector) and all CV declarations on each component | Preserve component order, CV accessions, values and units, including source/analyser/detector settings and unknown CV terms. Category membership alone supplies no measurement. |
| Scan settings | Resolved `scanSettings` `id`, direct CV declarations, `sourceFileRef`s and `targetList/target` CV declarations | Linked only through the referenced configuration's `scanSettingsRef`. Planned inclusion-list targets remain raw CV declarations and are not interpreted. A dangling reference is reported in `unresolved_references`. |
| Selected ion | Selected-ion m/z 1000744, charge state 1000041 | Preserve each ion within its precursor and the source charge value. Other selected-ion CV declarations are retained per ion in `selected_ion_other_terms`. |
| Isolation window | Target 1000827, lower offset 1000828, upper offset 1000829 | Offsets are relative to the target. Derived endpoints require all three unambiguous finite quantities in m/z and a physically admissible interval. Other isolation CV declarations are kept in `isolation_window_other_terms`. |
| Precursor activation | CID 1000133, beam-type CID/HCD 1000422, higher energy beam-type CID 1002481, ETD 1000598, ECD 1000250, EThcD 1002631, ETciD 1003182, UVPD 1003246, NETD 1003247, EAD 1003294 and other non-obsolete PSI-MS dissociation-method terms | Keep methods grouped by precursor. Multiple methods may describe one dissociation sequence. Obsolete and unknown activation CV declarations are kept in `activation_other_terms` and are not classified as methods. |
| Precursor activation energy | Collision energy 1000045, normalized collision energy 1000138, generic activation energy 1000509, collision-energy ramp bounds and supplemental collision energy | Interpret collision energy in eV and normalized collision energy as a percent setting. Retain generic activation energy and ramp/supplemental terms as source declarations; they are not normalized into the typed quantities. |

The numeric identifiers in the table have the `MS:` prefix. Each retained term
carries its accession, owning `cvRef`, any source name, lexical value, unit
accession, unit name, unit CV reference and parameter-group reference. The model
preserves local and external spectrum references as identifiers. It follows
local parameter groups and the scan/run configuration reference. A dangling
configuration reference yields no components. Unresolved parameter-group IDs are
listed in `unresolved_groups`; dangling configuration and scan-settings
references are listed separately in `unresolved_references`. A recorded value
describes the declarations that could be read.

Spectrum-level `sourceFileRef` and `dataProcessingRef` attributes are also
preserved as raw identifiers on the context (`source_file_ref`,
`data_processing_ref`) so merged or converted acquisitions retain which source
file/processing entry a spectrum declared; the corresponding header
`sourceFileList`, `softwareList` and `dataProcessingList` records remain outside
the typed acquisition model. The strings are identifiers only and are not
dereferenced, interpreted or defaulted.

The wire record omits empty optional fields, so existing records and clients see
the same keys for the metadata they already carried; the new scope fields are
additive and appear only when present. An empty precursor or scan still
occupies its original position. Each precursor has separate
`collision_energy_ev` and `normalized_collision_energy_percent` records.
`reported` has a numeric value. `unknown`, `invalid_value`, `unknown_unit`
`multiple_values` and `unresolved_reference` carry no usable value. Percent and eV have no general
conversion. Unitless values, unknown CV accessions and free-text labels cannot
supply either quantity. A generic 0 eV activation-energy term can coexist with
unknown collision energy. `derived_isolation_bounds_mz` is computed from the
reported target and offsets. The existing scalar retention time is in minutes.

The MGF acquisition record retains the last block-local PEPMASS, CHARGE, Z,
MSLEVEL, IONMODE, RTINSECONDS and RTINMINUTES strings, including the intensity
token of PEPMASS when present. Missing keys serialize as null. The existing
numeric fields continue to follow the released reader. A charge sign supplies
no inferred polarity. A direct peak list or imaging spectrum has no typed
mzML/MGF acquisition record.

## Architecture and v1.1 evidence

| Criterion or boundary | Implementation and evidence | Qualification |
| --- | --- | --- |
| Report acquisition parameters bearing on comparability | Optional immutable record on `Spectrum`. `test_source_oracle` checks two external mzMLs. `test_load_reference_qc_and_search_reports` exercises registered I/O and QC tools, reference resolution and the search worker. | Partial. See the supported CV subset above. Configuration, component, scan-window and scan-settings scopes preserve source declarations; they do not establish delivered instrument performance. |
| Expose absence without implying query/library comparability | Each precursor reports unknown collision energy when the supported CV evidence is missing. The library report explicitly labels activation comparability unknown. Sparse upstream conversion, sparse MGF, invalid energy and multiple-scan tests exercise missingness and grouping. | Library entries have no unified activation record. MSP retains free-text metadata, the MGF provider projects selected fields and SQLite reads its store schema. |
| Record parameters in provenance for the result using them | The source record sits alongside operation parameters. Search retains its existing eligibility projection, declared precursor tolerance and actual comparison flag. The configured fragment window and the window used in classical scoring have distinct keys. | File and stored-reference queries carry acquisition evidence. New activation and instrument fields are descriptive. They supply no additional score, exclusion, probability or calibration. |
| Independent real-fixture validation | Eight pinned OpenMS fixtures (let7, yeast, sparse-conversion, qc-calculator, ms2-spectra, precursor-purity, sage-adapter, multiple-precursors) are checked by an independent ElementTree oracle in `validation/issue16_acquisition_fidelity.py`, which compares run/config/component/scan/window/precursor/selected-ion/activation declarations, group and configuration resolution, ordering, refs and unresolved lists; receipt: `validation/issue16-acquisition-fidelity.json`. | Parser fidelity on real-format fixtures only; no fixture establishes delivered instrument settings. Three fixtures have unverified experimental lineage; details and SHA-256 are in `tests/data/acquisition/README.md`. No upstream fixture with a linked `scanSettingsRef` or multiple configurations was found at the pinned commit; those branches remain covered by edited-XML tests only. |
| Issue 16 dependency and compatibility criteria | Standard library XML and dataclasses. Existing scalar fields and constructors continue to work; new fields are optional and additive (`source_file_ref`, `data_processing_ref`). Existing search eligibility and reader tests run in the repository gate. `test_acquisition.py` additionally covers run/scan-list/scan/config/component/scan-window/scan-settings scopes, multiple configurations, referenceable parameter groups, repeated scan declarations, multiple precursors, unknown CV terms, conflicting/malformed values and old constructors. | Independently checked source declarations establish parser fidelity only. XML-edited cases exercise parser behavior and are not independent experimental observations. |

`QueryContext` still carries the released scalar projection for candidate
eligibility. It can represent fewer precursors and scans than the full source
record. In an ambiguous spectrum, consult the ordered source declarations
before interpreting a match. `InstrumentProfile` supplies software choices,
including the diagnostic-ion window used by QC. Those choices provide no
evidence of the instrument that acquired the file.

The reader preserves declarations as raw CV evidence. `userParam` records,
header software/data-processing metadata, external scan dereferencing, vendor
filter strings and inferred parameters remain outside the typed slice. Real
fixtures contain many `userParam` records (including run/scan/configuration and
processing-method parameters), `softwareList`/`dataProcessingList` declarations
and external spectrum identifiers; the oracle counts them in the validation
receipt. Preserving all scoped `userParam`/processing declarations would
materially enlarge per-spectrum provenance and has no validated consumer, so
this slice keeps only raw spectrum-level `sourceFileRef`/`dataProcessingRef`
identifiers plus the existing scan/precursor reference attributes. Planned
inclusion lists are preserved as scan-settings target CV terms without
interpreting their selection semantics. Per-library activation and experimental
validation of additional CV branches remain open. The upstream fixtures cannot
establish actual delivered energy, instrument calibration, identification
accuracy or consistency of an instrument's exported annotations.

## Issue #16 acceptance reconciliation

All four stated acceptance criteria are satisfied on this branch:

- [x] `InstrumentContext` parsed from real mzML and carried into provenance
  (eight pinned real-format fixtures, independent XML oracle, tool-output tests).
- [x] Absent parameters reported as absent, never defaulted (missing
  representation/components, absent collision energy, unitless/generic activation
  declarations, dangling refs and unresolved groups have explicit statuses/lists).
- [x] Tests use real fixtures with and without instrument metadata (the eight
  fixtures include sparse/no-component and unknown-representation cases plus
  rich multi-precursor/multi-scan/component cases).
- [x] No new required dependency (standard library XML/dataclasses only).

Optional extensions not required for issue #16 closure: generic raw
`userParam`/software/data-processing provenance, external survey-scan
dereferencing, vendor filter-string parsing, planned inclusion-list semantics,
and validation of additional per-library activation CV branches. The remaining
non-software prerequisite is independent evidence of delivered instrument
settings; real-file decoder fidelity does not supply it.

The schema defines the scan override, run default, scan windows and scan
settings. Term meanings and units follow the pinned PSI-MS CV.
[mzML 1.1.1 schema](https://github.com/HUPO-PSI/mzML/blob/47c499dad822c63e86c0c2d030ccfffa9f6c28f5/schema/schema_1.1/mzML1.1.1.xsd)
and [PSI-MS controlled vocabulary](https://github.com/HUPO-PSI/psi-ms-CV/blob/a40cf7541ee1dd61cc79c64a24da3bd73b91b746/psi-ms.obo).
