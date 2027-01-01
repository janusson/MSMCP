# Roadmap

This is the maintained plan of record for MSMCP: where the repository is, what the next milestone
requires, and what is deliberately not being done. It replaced issue #11, which held the same
content in a place with no history, no diff and no review.

**Live ordering lives on the [MSMCP Core board](https://github.com/users/janusson/projects/9)** —
its `Plan` field carries `Now` → `Next` → `Later` → `Blocked upstream` → `Out of scope`. This
document is the narrative and the acceptance criteria; the board is the queue. Where they disagree,
the acceptance criteria here win, because they are the thing a release is judged against.

Nothing is deleted from either. Completed and abandoned work stays in the record.

---

## Where the repository is

- **`1.1.0` was published** on PyPI and GitHub
  Release on 2026-12-17 (tag `1.1.0`, commit
  `4f5a89eb5cbcf9400c8c194c76158c62c77f40fa`), with schema-validated
  `server.json`; the public MCP Registry entry remains absent and awaits owner
  interactive publication (verified 2027-01-01). **`1.2.1` corrective release
  source is verified through baseline `main`**
  `34fa38ec1bf4bcbe4de3e238008eb44ff01a98ce` (PR #166 `c85962c`, PR #165
  `af0f2b0`, PR #169 `34fa38e`; hosted CI run `53034324785` passed `gate` and
  `container` on that baseline), with a docs-only reconciliation commit
  requiring final-commit hosted CI; NOT yet tagged or published pending
  explicit owner approval; `1.2.0` was withheld and is superseded (see
  [`release-1.2.1-candidate.md`](release-1.2.1-candidate.md)): signed embedding
  score contract (#103), cached/strict library-validation receipts (#2),
  concise documentation, endpoint round-off correction, and preserved
  deferred-adoption records. [PyPI](https://pypi.org/project/msmcp/#history)
  currently shows `1.1.0` as latest; `1.2.0`/`1.2.1` are not published. `1.1.0` added acquisition-context validation (#16),
  bounded acquisition-aware QC evidence (#17), the comparability slice (#18),
  local library fixes (#2), optional durable SQLite jobs (#6), and the
  MassFlow/imzML qualification (#10/#3); its evidence is tracked in
  [`RELEASE_READINESS.md`](../RELEASE_READINESS.md). `1.0.4` (tag `106e5ca`),
  `1.0.3` (commit `98b79b2`), `1.0.2` (commit `4aa0520`) and `1.0.0` (commit
  `a58e50a`) are earlier tagged releases. See
  [`distribution.md`](distribution.md) and
  [`registry-publication-1.1.0.md`](registry-publication-1.1.0.md).
  `main` is protected by a required `gate` status check (`ruff format --check`,
  `ruff check`, `mypy`, `basedpyright`, `pytest`, `make eval`) and forbids deletion
  and force-push. MSMCP is now in maintenance/feature-freeze mode.
- **The spectral-library reader shipped in `1.0.2`, `1.0.3`, `1.0.4` and `1.1.0`.** It reads real MSP/NIST text,
  MGF, and local SQLite peak stores from disk through the same security boundary
  as an acquisition.
- **Search significance is uncalibrated.** Following investigation into the decoy
  null model (`#12`, `msmcp.models.null_model`), uncalibrated significance claims
  (p/q-values and FDR filtering) were formally withdrawn from production search
  in commit `7d53d68`. Production `search_library` performs similarity ranking
  with explicit uncalibrated disclosure (see [`VALIDATION_SIGNIFICANCE.md`](../VALIDATION_SIGNIFICANCE.md)).
  `msmcp.models.null_model` remains available for offline research.
- **What the reader can do today.** It opens MSP/NIST-style libraries (`.msp`,
  `.msp.gz`), MGF (`.mgf`, `.mgf.gz`), and local SQLite peak stores (`.sqlite`,
  `.db`) through the same security boundary as an acquisition and searches them
  for real. It reads the `m/z:intensity` spelling Fiehn/Golm GMD exports use,
  skips and counts metadata-only records rather than failing, and refuses an
  empty query spectrum before dispatch. Verified against `GNPS-LIBRARY.msp`
  (15,749 records), a 96-library collection, and a real Bruker maXis acquisition.
- **What it cannot do.** The scan is exhaustive, so its cost stays linear in
  library size. Production search reports similarity rankings without calibrated
  p-values, q-values, or false-discovery-rate control.
- **Optional durable job records (#6).** The default executor remains the
  zero-infrastructure in-process `LocalAsyncExecutor`; setting `MSMCP_JOB_DB`
  selects local SQLite `SqliteJobExecutor`, preserving settled reports/results
  across restart and reporting interrupted work as failed (never resumed). See
  [`VALIDATION_EXECUTION_6_7.md`](../VALIDATION_EXECUTION_6_7.md).

---

## v1.1 — library format coverage and acquisition context

### Why this milestone exists

Initial iterations attempted to report statistical significance via decoy-null fitting,
but synthetic decoy permutations cannot establish wrong-compound null calibration.
Production significance reporting was withdrawn to ensure MSMCP remains scientifically
honest: LLMs must reason about evidence, not manufactured statistics.

What v1.1 defines:
1. Complete library format coverage (MSP, MGF, and documented SQLite peak stores — implemented).
2. Acquisition context gating (MS level, precursor m/z, polarity, charge, isolation window —
   implemented in search) and preservation of declared mzML acquisition context in provenance
   (real-fixture validated in 1.1.0; vendor/undelivered properties remain absent).
3. Honest reporting of similarity scores as ranking scores, with explicit uncalibrated disclosure.

Calibrated statistical significance, identification confidence and false-discovery-rate
estimation are **deferred beyond v1.1** by scope decision. They are not v1.1 criteria. Their
restoration conditions remain binding on any future work and are recorded in
[`ARCHITECTURE.md`](../ARCHITECTURE.md#calibrated-search-significance-explicitly-deferred-beyond-v11-12--51--72).

### Acceptance criteria

They live in [`ARCHITECTURE.md`](../ARCHITECTURE.md#acceptance-criteria-for-v11), directly after the
v1.0 criteria they follow. They are deliberately not repeated here: two copies of a contract drift,
and this repository has already been bitten by exactly that.

### Originally deferred beyond the 1.0.2 baseline

| Item | Current state |
|---|---|
| `#17` acquisition-aware confidence | Bounded acquisition-evidence layer integrated in 1.1.0: representation-aware noise-floor applicability, centroided fragment-region observations, observed prior-MS1 window composition, diagnostic coincidence and isolation-interference primitives. Numeric noise floor/isolation purity still require validated background/transmission data. |
| `#18` calibration, alignment, comparability tools | First vertical slice integrated in 1.1.0 (`assess_acquisition_comparability`); file-level extraction, automatic anchor correspondence and real calibrant validation remain future work. |
| `#12`, `#51` calibrated significance, identification confidence, FDR estimation | Deferred beyond v1.1 by explicit scope decision. Restoration needs independently confirmed identities and held-out validation; see `ARCHITECTURE.md`. Research questions, not release work. |
| `#3` whole-slide imzML benchmark | Measured and bounded in 1.1.0 (`MSMCP_MAX_IMZML_PIXELS` ceiling and benchmark receipt). |
| `#6` durable job execution | Optional local SQLite durable records implemented (`MSMCP_JOB_DB`, `SqliteJobExecutor`); default remains zero-infrastructure `LocalAsyncExecutor`; interrupted work is reported failed, never falsely resumed. |
| `#19` distribution: `server.json`, container, release signing | PyPI and GitHub releases, validated `server.json`, ownership token and verified offline install are complete; public MCP Registry publication awaits owner interactive GitHub authorization. Container publication remains deferred/not justified (see [`distribution.md`](distribution.md)); release signing remains separate. |

---

## Scientific validation

Where the repository makes *scientific* claims, it records the evidence for them
separately from the software tests — a passing suite says the code matches its
tests, not that the science is right.

| Capability | Status | Evidence |
|---|---|---|
| Exact mass / isotope envelope; mzML ingestion | **VALIDATED** (independent references) | `SCIENTIFIC_VALIDATION.md` §3, §4 |
| Spectral similarity / library search | **PARTIAL** — independently compared, recovery measured, limits stated | `VALIDATION_SIMILARITY.md` |
| Statistical significance / FDR (`#12`, `#51`) | **NOT VALIDATED** | `SCIENTIFIC_VALIDATION.md` §6 |

`#54` (independent similarity / library-search validation) is **complete**:
MSMCP's `ClassicalScorer` was compared against `matchms` `CosineGreedy` on a
pinned MassBank release (release, DOI and SHA-256 fixed; the dataset stays
outside the repository) and held-out library recovery was measured. It does
**not** establish identification confidence, a calibrated FDR, or end-to-end
analytical correctness, and the matching-policy discrepancy is quantified in
`VALIDATION_MATCHING_59.md` (issue #59), including product-greedy and optimal
one-to-one assignment comparisons; production semantics remain unchanged pending
owner approval. `#12`/`#51` (the search-null floor) stays a separate research
problem; a 2026-12-17 real-data held-out validation
(`VALIDATION_NULL_MODEL_12_51.md`) is a negative result for the fitted GPD and
tested alternatives, and the null model remains unchanged and inactive in
production.

The harness is opt-in (`make validate-similarity`); `matchms` is not a runtime
dependency.

---

## Waiting on someone else

Not work — conditions to watch. These cannot be started, and every agent session that sees them in a
todo column will re-propose them, which is why they are listed here instead.

| Issue | Waiting on |
|---|---|
| `#7` | official Python `mcp` SDK dispatching `tasks/*` or shipping the `io.modelcontextprotocol/tasks` extension receiver (see `validation/mcp_tasks_readiness.py`) |
| `#9` | upstream publishing public LSM-MS2 inference weights |
| `#10` | MassFlow shipping an equivalent mzML/MGF reader (analytical `main` `cd1bbc8` still drops MS1 and acquisition context; see `docs/massflow-interop.md`) |
| `#19` | Owner interactive `mcp-publisher login github` / registry publication (the package is on PyPI; no registry entry yet) |

## Out of scope — preserved, closed as not planned

Kept so the reasoning is not lost. Each carries a full account of what the work would have involved
and what would have to change first.

| Issue | Why |
|---|---|
| `#20` online / cross-database connectors | Would break the offline, credential-free deployment posture. |
| `#21` authenticated remote MCP transport | stdio-only by design; anyone who can drive the host LLM can drive the server. |
| `#22` instrument control and hardware actuation | Belongs to a different project. The MCP layer must never be the only barrier between a model and physical hardware. |

## Version policy and maintenance-only transition

`1.1.0` (tag `1.1.0` at commit
`4f5a89eb5cbcf9400c8c194c76158c62c77f40fa`) was published to PyPI and GitHub
Release on 2026-12-17. `1.2.1` (corrective; `1.2.0` withheld) adds the
owner-adopted signed embedding contract (#103), cached/strict library
validation receipts (#2) and the embedding cosine endpoint round-off
correction; it is verified through baseline `main` `34fa38e` with hosted CI
passed on that baseline, but a docs-only reconciliation follow-up requires
final-commit CI and it is not yet tagged or published. Publishing any version
requires explicit owner approval. The public MCP Registry
publication remains an owner interactive action
([`registry-publication-1.2.1.md`](registry-publication-1.2.1.md)); the
Registry entry is absent at every version, including published `1.1.0`.

The repository is now in **maintenance-only mode**. Changes are limited to:
confirmed correctness defects, security, dependency/MCP compatibility,
material usability problems and scientifically justified analytical
corrections. Recurring research assignments, speculative feature work and
promotion of unvalidated claims are not accepted. Calibrated significance
(`#12`/`#51`) remains disabled/offline research only; #59 matching-policy
alternatives and MassFlow reader parity (#10) remain deferred; Analytical Data
Exchange (#152) is not adopted. Deferred items and conditions are recorded in
[`post-release-programme-2026-12-18.md`](post-release-programme-2026-12-18.md)
and [`science/analytical-data-exchange-152-deferral.md`](science/analytical-data-exchange-152-deferral.md).

## Source material

- `docs/audit/2026-09-22-standard-audit.md` — the dated audit, findings F1–F13 and the 16-item
  backlog. Read it as a record of reasoning, not as documentation of the present state.
- `ARCHITECTURE.md` — what the software is, and the v1.0 acceptance criteria it met.
- `CHANGELOG.md` — what each release contains. Released sections are historical; never edit one.
