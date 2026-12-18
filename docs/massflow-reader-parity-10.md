# MassFlow reader parity review package — issue #10

Date: 2026-12-18. Baseline: MSMCP `origin/main`
`ef7efd1952cda40be3345bb36221ffdc46c4992f`; analytical MassFlow `origin/main`
`052ec45` (includes PR #170 after the previously probed `cd1bbc8`).

**Disposition: DEFER — UPSTREAM BLOCKER. Owner confirmed 2026-12-18: wait for
the additive MassFlow raw-reader API.** MSMCP keeps its own mzML and MGF
readers. No MassFlow dependency is added to MSMCP and no production semantics
change.

## Authoritative inspection

`git diff cd1bbc8..origin/main -- src/MassFlow/io.py src/MassFlow/similarity.py
src/MassFlow/peak_assignment.py` is empty on MassFlow `origin/main` `052ec45`:
the reader implementation is unchanged from the earlier interoperability
probe. `MassFlow/io.py::load_spectra` dispatches:

- mzML to `_mzml_spectra_with_native_identity`, which explicitly skips every
  spectrum whose mzML `ms level` is not `2` (`if raw_spectrum.get("ms level") !=
  2: continue`);
- MGF to `matchms.importing.load_from_mgf`;
- MSP to `matchms.importing.load_from_msp`;
- mzXML to a matchms loader; SQLite/Zarr to MassFlow stores.

It then passes all formats through `_validate_spectra_iterator`, which rejects
spectra missing a precursor, empty peak arrays, non-finite or non-positive m/z,
non-positive intensities, non-monotonic m/z, and duplicate m/z values. The
existing probe's 29/29 characterization checks still describe the current
reader; no new upstream capability closes the gaps below.

## Exact blockers to MSMCP migration

| Capability | MSMCP requirement | Current MassFlow reader | Consequence / evidence |
|---|---|---|---|
| MS1 information | Preserve every scan, including MS1 survey scans, in source order with native IDs | mzML loader drops every non-MS2 spectrum | `sparse-conversion.mzML` returns 0/8 spectra (MSMCP 8/8); `let7` 1/1 and `yeast` 3/3 match only because those fixtures contain only MS2 or MS2-visible records in the probe |
| Acquisition and scan context | Preserve declared `InstrumentContext`: selected ions, isolation bounds/offsets, activation method/energy, scan settings, representation, instrument configuration/components | Loader returns matchms scalar metadata; no lossless `InstrumentContext` mapping | Cannot serve QC/MS1 isolation/comparability tools or issue #16 context |
| Precursor metadata | Preserve absent vs invalid vs declared precursor; multiple precursors and explicit `precursor/@spectrumRef` | Requires a scalar precursor for query validation; matchms parser loses richer selected-ion structure | Missing precursor is rejected in query path; multi-precursor/ref semantics not represented |
| Retention time | Preserve original value, unit, source field/accession and normalized minutes | Loader keeps raw value/unit metadata differently per format; normalization deferred to processing | Provenance/unit parity not established across mzML/MGF |
| Instrument/acquisition metadata | Lossless declared terms with scopes and source accessions; absent stays absent | `parse_mzml_mzxml_metadata` subset; component/config declarations outside the reader contract | Issue #16 fidelity contract cannot be met |
| Source identity and provenance | Backend id, source digest, native ID, scan ordinal, and file-level provenance per result | Library path computes `massflow_source_sha256` for library records; query loader exposes backend-specific metadata; no MSMCP-compatible provenance object | Downstream would need a wrapper to reconstruct provenance and could not recover dropped scans |
| Format-specific semantics | MGF strict typed errors and raw missingness; MSP comments/aliases/`m/z:intensity`/metadata-only records handled; gzip ceiling; SQLite read-only immutable/sidecar-free | MGF/MSP rely on matchms; earlier probe showed commented MSP crashes and malformed MSP can yield zero spectra; MassFlow SQLite store opens/upgrades writable schema | Not equivalent at the security and scientific-missingness boundary |
| Security boundary | Allowed root, symlink resolution, file-size/inflated-size ceiling, read-only opens, typed domain errors | `load_spectra` has no MSMCP policy wrapper and raises raw dependency errors for malformed inputs | MSMCP would have to revalidate every input before/after, defeating delegation |

## Upstream review package (MassFlow)

The narrow upstream change that would make parity review possible is an
**additive raw reader API**, not a silent change to the existing MS2 search
loader:

1. Add a read-only, lazy raw-reader entry point (for example
   `MassFlow.io.iter_raw_spectra(path, *, format=None, include_all_ms_levels=True,
   preserve_acquisition=True)` or equivalent) with a documented versioned
   return contract. Leave `load_spectra` behavior backward compatible for
   existing search callers.
2. Return each source spectrum in file order with:
   - native file ID and source ordinal;
   - all MS levels, including MS1 and empty scans, without silently filtering;
   - peaks (float64 arrays) preserving source missingness/zero/negative values
     until an explicit validation layer is requested;
   - precursor records, selected-ion peaks, isolation window offsets/bounds,
     activation terms and energies, retention time source value/unit,
     representation (centroid/profile/unknown), instrument configuration and
     component declarations;
   - explicit absence/rejection statuses rather than dropping malformed
     records.
3. Make validation opt-in (`validate=True` or a separate processing layer) and
   expose typed errors for malformed input, with an explicit policy parameter
   for allowed root/size/read-only behavior. Never mutate SQLite stores or
   consult sidecars when opened for MSMCP-style read-only use.
4. Stabilize format semantics for gzip, MGF missingness, MSP comments/aliases/
   `m/z:intensity`, and SQLite sidecars. Preserve current search behavior via a
   compatibility adapter.
5. Record the backend/module/version/source digest in a per-read provenance
   record; do not infer provenance from package versions.

Parity acceptance tests for the upstream branch should use the pinned OpenMS
fixtures (BSD-3-Clause; see `tests/data/acquisition/` in MSMCP) plus synthetic
boundary inputs from `validation/massflow_compat_probe.py`: all spectra/levels/
IDs, byte-identical peaks and TIC where both parse, metadata term equality or
documented equivalence, typed malformed-input failures, out-of-root/symlink/
oversize refusals, and non-mutating read-only SQLite open.

An implementable upstream patch is intentionally not written here: changing
MassFlow's loader to preserve all levels/context while keeping its existing
search pipeline backward compatible is a cross-project API and test-suite
change, not a small isolated fix, and it has not been coordinated with the
MassFlow maintainers.

## Downstream review package (MSMCP)

- Keep `src/msmcp/mzml.py` and `src/msmcp/mgf.py` as production core readers.
- Keep optional lowercase `massflow` only for imzML imaging; never install the
  analytical `MassFlow` package into the same environment.
- Keep `backend` provenance explicit (`msmcp.mzML` / `msmcp.mgf`).
- Re-run the existing check with:
  `make massflow-compat-check MASSFLOW_ROOT=/absolute/path/to/MassFlow`.
  The check is documented in `docs/massflow-interop.md` and its JSON evidence
  is `validation/massflow-interop-2026-12-17-hardening.json`.
- Only after upstream meets the additive raw-reader contract and a parity probe
  shows equivalent outputs may MSMCP add an opt-in backend switch, retaining
  its own readers as fallback for at least one release with backend provenance
  reported on every result.

## Decision

**DEFER — UPSTREAM BLOCKER.** The blocker is now explicit and reviewable on
both sides; the issue's documented-check criterion is satisfied and the
remaining acceptance criteria cannot be met without upstream reader changes.
