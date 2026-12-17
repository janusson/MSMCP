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

- **`1.0.3` is the current release** — published on PyPI on 2026-12-17 (tag `1.0.3`,
  commit `98b79b2`). `1.0.2` (tag `4aa0520`) was published on 2026-11-09 and `1.0.0`
  (commit `a58e50a`) was the first tagged release. The tree also prepares a `1.0.4`
  registry-ready candidate; see [`distribution.md`](distribution.md).
  `main` is protected by a required `gate` status check (`ruff format --check`,
  `ruff check`, `mypy`, `basedpyright`, `pytest`, `make eval`) and forbids deletion
  and force-push.
- **The spectral-library reader shipped in `1.0.2` and `1.0.3`.** It reads real MSP/NIST text,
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
2. Acquisition context gating (MS level, precursor m/z, polarity, charge, isolation window — partially implemented).
3. Honest reporting of similarity scores as ranking scores, with explicit uncalibrated disclosure.

Calibrated statistical significance, identification confidence and false-discovery-rate
estimation are **deferred beyond v1.1** by scope decision. They are not v1.1 criteria. Their
restoration conditions remain binding on any future work and are recorded in
[`ARCHITECTURE.md`](../ARCHITECTURE.md#calibrated-search-significance-explicitly-deferred-beyond-v11-12--51--72).

### Acceptance criteria

They live in [`ARCHITECTURE.md`](../ARCHITECTURE.md#acceptance-criteria-for-v11), directly after the
v1.0 criteria they follow. They are deliberately not repeated here: two copies of a contract drift,
and this repository has already been bitten by exactly that.

### Explicitly not v1.1

| Item | Why not |
|---|---|
| `#17` acquisition-aware confidence | Depends on `#16` and on real acquisitions. Sequenced next, not now. |
| `#18` calibration, alignment, comparability tools | Depends on `#17`. This is the "are two calibrations comparable" question, and it is a milestone of its own. |
| `#12`, `#51` calibrated significance, identification confidence, FDR estimation | Deferred beyond v1.1 by explicit scope decision. Restoration needs independently confirmed identities and held-out validation; see `ARCHITECTURE.md`. Research questions, not release work. |
| `#3` whole-slide imzML benchmark | Measurement, not capability. |
| `#19` distribution: `server.json`, container, release signing | Adoption infrastructure, not correctness. PyPI publication is done (`1.0.3`); the `1.0.4` candidate adds the validated registry manifest, ownership token and tested offline install docs. Container publication is not justified now (see [`distribution.md`](distribution.md)); release signing remains separate. |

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
analytical correctness, and the greedy-matching discrepancy is documented, not
resolved. `#12`/`#51` (the search-null floor) stays a separate research problem
and the null model is unchanged until held-out decoy data exists.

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
| `#10` | MassFlow shipping an mzML and/or MGF reader |

## Out of scope — preserved, closed as not planned

Kept so the reasoning is not lost. Each carries a full account of what the work would have involved
and what would have to change first.

| Issue | Why |
|---|---|
| `#20` online / cross-database connectors | Would break the offline, credential-free deployment posture. |
| `#21` authenticated remote MCP transport | stdio-only by design; anyone who can drive the host LLM can drive the server. |
| `#22` instrument control and hardware actuation | Belongs to a different project. The MCP layer must never be the only barrier between a model and physical hardware. |

## Version policy

The latest published release is `1.0.3` (tag `98b79b2`, published 2026-12-17), containing the
MSP, MGF and SQLite library readers and the 1.0.3 maintenance corrections. This tree declares the
next `1.0.4` registry-ready candidate (`server.json`, PyPI README ownership token, offline
installation documentation); it is not tagged or published pending owner approval. The version
stays at the latest published tag for future feature work until the v1.1 acquisition-context
criteria are met; format coverage is already implemented. Calibrated significance (`#12`/`#51`)
is explicitly deferred beyond v1.1 and remains a research question, not a v1.1 criterion.
Nothing here tags or publishes a release.

## Source material

- `docs/audit/2026-09-22-standard-audit.md` — the dated audit, findings F1–F13 and the 16-item
  backlog. Read it as a record of reasoning, not as documentation of the present state.
- `ARCHITECTURE.md` — what the software is, and the v1.0 acceptance criteria it met.
- `CHANGELOG.md` — what each release contains. Released sections are historical; never edit one.
