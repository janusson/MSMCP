# MassFlow data-access interoperability — issues #10 and #3

Assessed on 2026-12-17. This is a bounded software-interoperability and
performance-characterisation record, not scientific validation, a release
decision or a throughput guarantee. No MassFlow repository was modified.

## Inspected references

| Reference | Revision / version | Findings |
|---|---|---|
| MSMCP `origin/main` | `a56ae15296e267b6a9d737bf1690663ddc7c29b5` | Core readers own mzML/MGF. Optional imaging extra is `massflow>=0.1.2,<0.2`; `uv.lock` pins the published imaging package `massflow==0.1.3`. |
| Analytical MassFlow `main` | `cd1bbc81cfedfcd39a4da714faf499f6c8004303` (merged PR #168, 2026-12-17) | Distribution `massflow-msms 0.1.0a1`, import package `MassFlow`, Python `>=3.13,<3.14`. **Not published on PyPI** (`massflow-msms` metadata 404). Its `MassFlow.io.load_spectra` still reads mzML/MGF/MSP through pyteomics/matchms and behaves as characterised below. |
| Analytical MassFlow PR #169 / #170 | open drafts (2026-12-17) | PR #169 adds qualified-contract/validation/interoperability documentation; PR #170 prepares an MVB-1 dataset validator. Neither changes the published-reader availability or mzML/MGF parity gaps. |
| Published PyPI `massflow` | `0.1.4` (imaging framework, separate project/NeoNexusX lineage; wheel SHA-256 `42b4b9dc8bcbf5305647bc1bd007156fc060ecca5dc0514a2fe3f20bc97c26bb`) | Exposes lowercase `massflow.data_manager.MSDataManagerImzML` for imzML. Its wheel contains no analytical `MassFlow.io`/library reader. MSMCP's locked `0.1.3` and published `0.1.4` were both exercised for imaging only; no analytical MassFlow engine is installed. |

The two projects no longer share a distribution name in the analytical PR #168
tree (`massflow` imaging vs `massflow-msms` analytical), but their import package
names differ only by case (`massflow` vs `MassFlow`). Keep them in separate
environments; do not install the analytical candidate into MSMCP's production
environment.

Executable evidence:
[`validation/massflow-interop-2026-12-17.json`](../validation/massflow-interop-2026-12-17.json)
(produced by `validation/massflow_compat_probe.py` + `massflow_compat_child.py`
in each project's own environment, against an exported read-only archive of
analytical MassFlow main `cd1bbc8`), and the protocol-hardening rerun on the
1.1.0 candidate:
[`validation/massflow-interop-2026-12-17-hardening.json`](../validation/massflow-interop-2026-12-17-hardening.json)
(29/29 characterization checks passed; differences from the earlier receipt are
version/fingerprint metadata, the added `data_processing_ref` acquisition fields
and descriptive runtime timings). Reproduce with:

```bash
make massflow-compat-check MASSFLOW_ROOT=/absolute/path/to/MassFlow
```

`all_characterization_checks_passed` means the recorded behavioural differences
were reproduced, not that the backends are equivalent.

## Capability matrix and issue #10 verdict

| Capability | MSMCP `a56ae15` | Analytical MassFlow main `cd1bbc8` | Published `massflow 0.1.4` | Consequence |
|---|---|---|---|---|
| mzML ingestion | `msmcp.mzml`, dependency-free standard subset, optional MS-Numpress; all MS levels; typed errors | `MassFlow.io.load_spectra` → pyteomics/matchms; **filters to MS level 2 only**; strips acquisition context; unnormalised retention metadata | None | **Not equivalent.** MassFlow cannot serve as canonical reader for QC/chromatograms/MS1 isolation; MSMCP keeps its reader. |
| MGF ingestion | `msmcp.mgf`, strict typed errors, preserves missing precursor/zero intensity/TIC; `MGFLibraryProvider` | matchms `load_from_mgf` validation rejects missing precursor/non-positive intensity; RT raw seconds | None | Differing missingness/RT/rejection semantics; no delegation. |
| MSP ingestion | `MSPLibraryProvider`, comments, alias headers, `m/z:intensity`, metadata-only records excluded, typed errors | matchms `load_from_msp`; comments can raise raw `KeyError`/`IndexError`; malformed records can yield zero spectra without rejection | None | Not safe as canonical reader. |
| SQLite storage/libraries | read-only immutable two-table schema, sidecars refused, typed errors | writable `SpectralDatabase`, schema/provenance upgrades on open; mutates MSMCP stores on failed open | Not an MS/MS library reader | Schemas incompatible; no adapter justified. |
| Peak arrays / TIC | read-only float64, exact TIC, file order, all MS levels | Shared MS2 arrays byte-identical/TIC exact on let7/yeast; writable arrays; MS1 dropped | Imaging objects | Narrow MS2 parser parity only. |
| Native IDs / scan order | All scans in file order with native `spectrum/@id` | MS2-only order; IDs retained | n/a | MS1 removal breaks scan-order/completeness. |
| Retention time | Minutes with source value/unit/accession | Loader retains raw `retention_time` list / `scan_start_time`; normalisation deferred to processing | n/a | Needs conversion/provenance if ever adapted. |
| Acquisition metadata | `InstrumentContext`: scan terms/units, instrument configuration/components, selected ions, isolation, activation, refs | No isolation/activation/instrument context in `load_spectra` metadata | n/a | Cannot replace issue #16 context. |
| Malformed input / limits | Typed domain errors; allowed-root/symlink/size/pixel/request caps | Raw dependency exceptions or silent zero spectra; no security policy on `load_spectra` | Imaging has its own behaviour | Wrapper would need full revalidation; not a drop-in boundary. |
| Provenance | Immutable provenance with actual backend, digest, parameters, versions | Raw source digest/record IDs in library metadata; run schema v2 elsewhere | Imaging metadata only | Preserve MSMCP backend identity; never infer from version. |
| Dependency footprint | Core small; imaging optional | ~346 MiB peak RSS / heavy matchms/polars/zarr/pyteomics stack in probe environment | Heavy imaging stack | No reason to add analytical dependency for fallback readers. |

**Decision:** MassFlow cannot currently serve as the canonical reader for mzML,
MGF or imzML ingestion. Keep MSMCP's mzML/MGF readers as the production core and
the published lowercase `massflow` package as the optional imzML backend.

Pinned fixture probe results (OpenMS let7/yeast/sparse-conversion; SHA-256
unchanged; independent child environments):

- MSMCP preserves all 1/3/8 scans and native IDs; MassFlow returns 1/3/**0**
  (drops all MS1).
- Shared MS2 peaks and TIC match exactly; precursor m/z, charge and polarity
  match; MassFlow arrays are writable where MSMCP arrays are read-only.
- MSMCP reports minutes with source units and full acquisition context;
  MassFlow leaves retention-time metadata unnormalised and omits
  isolation/activation/instrument context.
- Boundary probes: MSMCP refuses outside-root, symlink-escape, oversize and
  malformed inputs with typed errors and supports commented MSP; MassFlow's
  `load_spectra` has no security policy, accepts outside/symlink/oversize paths,
  raises raw parser errors on malformed MGF/mzML, crashes on commented MSP and
  silently returns zero spectra for malformed MSP.
- SQLite probe: MSMCP rejects MassFlow's schema without mutation; opening an
  MSMCP store with MassFlow adds/upgrades tables before failing; MassFlow
  creates a missing store; MSMCP read-only/sidecar-free fails closed.
- Runtime (20 repeats, same host; descriptive only): MSMCP ~36.8 MiB peak RSS
  and 0.48–0.71 ms median parse on the tiny fixtures; MassFlow ~346 MiB peak RSS
  and 0.65–1.22 ms median parse.

## imzML ingestion benchmark and safe operating envelope (issue #3)

Evidence:
[`validation/imzml-ingestion-benchmark.json`](../validation/imzml-ingestion-benchmark.json)
and the protocol-hardening rerun on the 1.1.0 candidate
[`validation/imzml-ingestion-benchmark-hardening.json`](../validation/imzml-ingestion-benchmark-hardening.json)
(checks passed on `msmcp 1.1.0`, locked `massflow 0.1.3`, `pyimzml 1.5.5`).
The first receipt was produced by `validation/imzml_ingestion_benchmark.py` running in an isolated
environment with published `massflow 0.1.4` + `pyimzml 1.5.5` (MSMCP imaging
tests were also run against the lock-pinned `massflow 0.1.3`). The benchmark
generates deterministic synthetic processed-mode imzML/ibd files with pyimzml
and spawns a fresh child process for each measurement.

Hardware: Apple M4 (10 logical CPUs), 16 GiB RAM, macOS 27.3 arm64, Python
3.13.18, NumPy 2.5.5, massflow 0.1.4, pyimzml 1.5.5. Numbers are descriptive
single-run measurements with process import/startup overhead included; they are
not a throughput guarantee.

| Case | Pixels | Peaks/pixel | Header / ibd | `declared_spectrum_count` | Full iteration | Peak RSS (count / full) | Per-spectrum after initial load |
|---|---:|---:|---:|---:|---:|---:|---:|
| small | 1,024 (32×32) | 50 | 2.3 / 0.6 MiB | 411 ms | 225 ms | 103.2 / 104.2 MiB | 0.015 ms |
| medium | 16,384 (128×128) | 100 | 37.2 / 18.8 MiB | 770 ms | 1,002 ms | 113.6 / 138.7 MiB | 0.015 ms |
| large | 65,536 (256×256) | 100 | 148.9 / 75.0 MiB | 2,543 ms | 3,546 ms | 144.0 / 243.9 MiB | 0.015 ms |

Observations:

- Loading is dominated by parsing the large imzML XML header / materialising one
  lightweight placeholder per pixel (`declared_spectrum_count` took ~2.7 s for
  65,536 pixels). Resolving each pixel's arrays through the lazy backend is fast
  (~0.015 ms/pixel after the initial load) because `SpectrumImzML.resolve_data`
  opens the `.ibd` and reads the small external array on demand.
- `iterate_limit` (first 1,000 pixels) is dominated by the same head load; the
  first spectrum arrives only after that load. Tool-level request caps
  (`MSMCP_MAX_SPECTRA`, default 1,000) bound spectra processed/returned by a
  request, but they do **not** bound placeholder creation at acquisition load.
- Peak RSS rises with pixel count and is higher during full iteration than
  during count-only loading; this is why the reader now enforces a separate
  pixel ceiling before yielding any spectrum.

### Enforced ceiling

`SecurityPolicy.max_imzml_pixels` (environment `MSMCP_MAX_IMZML_PIXELS`, default
**262,144** pixels, i.e. 512×512) is checked immediately after MassFlow's head
load and before any spectrum is returned. Exceeding it raises
`SpectrumCountExceededError` and closes the manager; it never silently truncates
or continues thrashing. The 500 MiB per-file size limit still applies to both
`.imzML` and `.ibd`; typical processed-mode headers exhaust that size limit
before 262k pixels. The pixel ceiling is an independent guard for compact/empty
pixel files and is configurable for larger hardware after benchmarking. The
benchmark measured up to 256×256; extrapolation beyond that is an engineering
guard, not a measured qualification.

### Failure modes verified at the boundary

The benchmark's boundary child verifies:

- oversize `.imzML` header and oversize `.ibd` → `FileSizeExceededError`;
- missing `.ibd` → `InaccessiblePathError`;
- malformed header, truncated `.ibd` and all-empty pixel run →
  `MalformedFileError`;
- mixed empty pixels → preserved as an empty `Spectrum` (count/order intact),
  not dropped or treated as read failure;
- pixel ceiling > limit → `SpectrumCountExceededError`; equal limit reads;
- request-level spectrum cap validation →
  `SpectrumCountExceededError`;
- backend provenance reports `massflow.imzML`.

No parallel readers were introduced and `InstrumentContext` is unchanged for
imzML (the imaging backend does not supply mzML `InstrumentContext`).

## Upstream engineering handoff (no MassFlow changes made)

If analytical MassFlow wants to become a canonical reader for MSMCP, the
acceptance bar is:

1. **Published installable package** (`massflow-msms` wheel/sdist) with a
   documented reader API and version; currently only source main/PRs exist.
2. **All MS levels and source order** preserved with native IDs, including MS1
   and empty spectra; counts match file declarations.
3. **Lossless acquisition metadata mapping** (retention time value/unit/source,
   polarity, precursor m/z/charge, isolation window, activation method/energy,
   instrument configuration/components, representation) or an explicit refusal
   instead of dropping `InstrumentContext` fields.
4. **Raw missingness vs eligibility separation** (missing precursor/zero
   intensity retained at ingestion; filtering/rejection reported separately)
   with typed malformed-input errors.
5. **Caller security wrapper contract**: allowed root, symlink resolution, file
   size and pixel/spectrum limits applied before parse; read-only library/storage
   open with no mutation of existing stores.
6. **Provenance contract**: actual backend/module/version/source digest and
   parameters per result; library and similarity semantics kept separate.

Acceptance tests to add upstream: pinned mzML fixtures with MS1/MS2 and
metadata parity, malformed MGF/MSP/MSP comments, boundary path/size tests,
read-only SQLite cross-open, and a large synthetic imzML benchmark with memory
and time figures. MSMCP should retain its own readers as documented fallback for
at least one release after any upstream adoption, behind an explicit backend
switch and with real `backend` reporting in provenance.

## Issue #10/#3 reconciliation

- **Issue #10** remains open: readiness signal is only partially met by an
  unreleased analytical candidate, and equivalence is not established (MS1 and
  acquisition context lost). No canonical delegation is introduced; the
  documented support check and migration/fallback requirements are recorded
  here. Keep MSMCP readers.
- **Issue #3** is addressed by the repeatable benchmark, measured figures,
  enforced `max_imzml_pixels` ceiling and boundary/failure-mode coverage above;
  issue closure remains an owner decision after review.
