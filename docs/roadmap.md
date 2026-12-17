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

- **`1.0.4` is the current release** — published on PyPI on 2026-12-17 (tag `1.0.4`,
  commit `106e5ca`), with GitHub Release `1.0.4` and a schema-validated
  `server.json`; the public MCP Registry entry awaits owner interactive
  publication. `1.0.3` (tag `98b79b2`) remains published; `1.0.2` (tag `4aa0520`)
  was published on 2026-11-09 and `1.0.0` was the first tagged release. Current
  `main` is ahead of tag `1.0.4` with unreleased acquisition-context changes
  while still declaring 1.0.4; release validation uses tag `1.0.4`. See
  [`distribution.md`](distribution.md) and
  [`deployment-handoff-issue19.md`](deployment-handoff-issue19.md).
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
| `#6` durable job execution | `ARCHITECTURE.md` files it under *Future extension (not v1.0)*; `JobExecutor` is the seam. |
| `#19` distribution: `server.json`, container, release signing | Adoption infrastructure, not correctness. PyPI `1.0.4`, GitHub Release/tag, validated `server.json`, ownership token and verified offline install are complete; public MCP Registry publication awaits owner interactive GitHub authorization. Container publication remains deferred/not justified (see [`distribution.md`](distribution.md)); release signing remains separate. |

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
| `#7` | the `mcp` SDK dispatching `tasks/*` |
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

The latest published release is `1.0.4` (tag `106e5ca`, published to PyPI and
GitHub Release on 2026-12-17), preserving the 1.0.3 reader/maintenance baseline
and adding the validated MCP Registry manifest, ownership token and offline
install documentation. The public MCP Registry publication is the only
remaining issue-#19 owner action. Current `main` has post-tag acquisition-context
changes and still declares version 1.0.4; build/validate release 1.0.4 from tag
`1.0.4`, and bump the version before any future release. The v1.1
acquisition-context criteria remain the next milestone; calibrated significance
(`#12`/`#51`) is explicitly deferred beyond v1.1 and remains a research
question. Nothing here tags or publishes a release.

## Source material

- `docs/audit/2026-09-22-standard-audit.md` — the dated audit, findings F1–F13 and the 16-item
  backlog. Read it as a record of reasoning, not as documentation of the present state.
- `ARCHITECTURE.md` — what the software is, and the v1.0 acceptance criteria it met.
- `CHANGELOG.md` — what each release contains. Released sections are historical; never edit one.
