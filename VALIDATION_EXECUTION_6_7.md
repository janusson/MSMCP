# Execution reliability and MCP Tasks readiness — issues #6 and #7

Status: **optional durable SQLite job execution implemented; default in-process
executor retained; native MCP Tasks adapter deferred on an explicit installed-SDK
limitation.** No external service or dependency was added.

Artifacts:

- `src/msmcp/execution/sqlite_executor.py` — optional `SqliteJobExecutor`
- `src/msmcp/tools/search.py` — `MSMCP_JOB_DB` selection; default remains
  `LocalAsyncExecutor`; durable-aware not-found message
- `tests/test_sqlite_executor.py` — 35 durable/crash/cancel/search integration tests
- `tests/test_mcp_tasks_readiness.py` — readiness guard and raw stdio `tasks/*` refusal
- `validation/mcp_tasks_readiness.py` — repeatable installed-SDK Tasks check
- `validation/execution_reliability_6_7.py` and
  `validation/execution-reliability-6-7.json` — real installed-console-script
  stdio qualification (completed/restart, cancellation, SIGKILL crash, durable
  completion/cancellation, raw Tasks refusal)

## A. Execution reliability audit (#6)

### What existed

`JobExecutor` exposes `submit`, `status`, `result`, `cancel`, `forget`,
`list_jobs`, `shutdown`. `LocalAsyncExecutor` is the zero-infrastructure
default: worker threads via `asyncio.to_thread`, bounded by an asyncio
semaphore (default 4), TTL on settled records (default 3600 s), and
`MCP`-vocabulary statuses/snapshots (`JobStatusSnapshot.to_task_dict`).

Existing strengths retained:

- Submit returns immediately while blocking work stays off the event loop.
- Failed jobs preserve error + traceback; traceback is server-log only and the
  poller shows a sanitized error.
- A cancelled job is terminal immediately and never returns partial output; a
  late worker result/failure is discarded. A running Python thread cannot be
  interrupted, so a cancelled worker keeps its concurrency slot until it exits.
- TTL bounds retained records; `forget` and `shutdown` drop records.

### Measured workload characteristics

Single-host measurements (Python 3.13.12, worktree environment, classical
scorer, 5-peak query; wall time and process max RSS via `/usr/bin/time -l`):

| Workload | Scan wall time | Max RSS |
|---|---:|---:|
| `examples/caffeine_library.msp` (5 spectra) | 0.004 s | 85.5 MB |
| Synthetic demonstration library 500 spectra | 0.058 s | 87.8 MB |
| Synthetic demonstration library 2,000 spectra | 0.175 s | 98.9 MB |
| Synthetic demonstration library 10,000 spectra | 0.136 s | 95.3 MB |
| Synthetic demonstration library 50,000 spectra | 0.188 s | 100.4 MB |
| Synthetic demonstration library 100,000 spectra | 0.149 s | 96.6 MB |
| Real MassBank `2026.03` full library, 139,006 spectra (137 MB) | **28.8 s** | **170.2 MB** |

The synthetic demo path is sparse/short and does not predict real scans; the
real MassBank scan is the representative long local job on this host (and
embedding scorers are slower still). A completed report is only a few kilobytes
(report 2.7–4.3 kB + provenance 2.2–2.6 kB in these probes), so durable record
storage is tiny; peak memory is dominated by the scan worker, and the default
`max_concurrency=4` bounds simultaneously running scans. With ~29 s real scans,
a server restart/recycling during or after a scan loses work/report under the
in-process default; this justifies a minimal local persistent record store.

### Restart and cancellation consequences (default executor)

- A restart loses all job records: old job IDs answer
  `❌ **Failed (not found)**` with the in-memory/restart explanation. Completed
  reports are gone even if never polled; in-flight work is gone and is not
  resumed (the OS terminates worker threads).
- Cancellation is cooperative/immediate at the record layer: status becomes
  `cancelled` immediately, partial output is discarded, and the worker keeps its
  slot until the thread exits. A cancelled job never later becomes completed.
- Cancellation races are pinned by existing `tests/test_executor.py` and new
  durable race tests.

### File mutation between dispatch and execution

Query peaks and library first-record validation happen at dispatch. The library
body is read inside the worker (`_run_scan`); if a queued job's library file is
changed before execution, the scan reads the file present at execution and its
provenance digest is the digest of that actual file (not the validated earlier
version). This is pinned by
`test_library_mutation_before_queued_execution_uses_actual_digest` in
`tests/test_sqlite_executor.py`: old digest absent, new digest in report and
provenance. Mid-scan mutation is not snapshotted; that remains a documented
limitation shared with the in-process executor.

## Durable backend design

`SqliteJobExecutor` is opt-in via `MSMCP_JOB_DB=/path/to/jobs.sqlite`; unset
keeps `LocalAsyncExecutor` as the default zero-infrastructure option. It stores
job records, timestamps, parameters and serialized results in local SQLite
(WAL, `synchronous=FULL`, `busy_timeout=5000`) with stdlib `sqlite3` only.

Key invariants:

1. **Atomic transitions** — every state change uses `BEGIN IMMEDIATE` and a
   conditional `UPDATE` (`WHERE status = 'working'`, etc.). Completion/failure
   cannot overwrite a concurrent cancellation; cancellation checks terminal
   state and returns it unchanged.
2. **Restart/crash recovery** — startup acquires a single-writer advisory lock
   beside the database, deletes settled records past `expires_at`, and marks
   every non-terminal (`queued`/`running`) row `failed` with
   `Interrupted by process restart or crash before completion; not resumed`.
   It never claims interrupted work resumed or completed.
3. **Cancellation/terminal consistency** — cancellation commits `cancelled`,
   clears any value/error, signals the active worker and schedules TTL. Late
   worker output or exceptions are discarded; terminal snapshots stay unchanged.
   The worker keeps its concurrency slot until the underlying thread exits.
4. **Result and provenance integrity** — results are serialized as tagged JSON
   with an allowlist of MSMCP dataclasses (`SearchOutcome`, `SearchSummary`,
   `Provenance`, `SourceRef`, `ModelInfo`, `SoftwareInfo`, acquisition records),
   never pickle. Stored JSON carries a SHA-256 checksum checked on read; a
   corrupt result raises `ExecutorError` rather than returning bad data.
   Unsupported or oversized (>16 MiB) results fail the job honestly.
5. **Expiration and cleanup** — wall-clock `expires_at` supports restart-safe
   TTL; timers delete settled rows; `purge_expired` provides explicit sweeps;
   startup cleans expired rows; running work is never swept.
6. **File mutation** — same execution-time digest behavior as above; no replay.
7. **Concurrent access and limits** — one executor per job database file via a
   non-blocking advisory lock (second live executor refused); SQLite operations
   serialized with a process lock and atomic transactions; worker concurrency
   capped by `max_concurrency`; parameters/result size bounded; TTL bounds
   database growth.
8. **Default preserved** — `LocalAsyncExecutor` remains the default; tools are
   unchanged apart from executor selection and a durable-specific not-found
   message. `SqliteJobExecutor.shutdown()` clears records matching the local
   contract; `close()` preserves settled disk records for restart and marks
   active work failed (`not resumed`). A `:memory:` store is cleared on close.

Not implemented/claimed:

- The SQLite store is a **durable record store**, not a resumable process
  engine: Python callables are not serialized and interrupted jobs are failed
  honestly, not re-run. Re-running would be a new job, not resumption.
- Single server process per database path (enforced by lock).
- In-flight results are not delivered as partial output.

## B. MCP Tasks inspection (#7)

### Installed SDK and specification

- Installed `mcp` **2.3.0**, `mcp-types` **2.3.0**; supported protocol versions
  `2024-11-05` through `2026-07-28`.
- Official specification: Tasks introduced in **2025-11-25** as experimental
  (`tasks/get`, `tasks/result`, `tasks/cancel`, `tasks/list`,
  `notifications/tasks/status`). In **2026-07-28**, SEP-2663 moved Tasks to the
  official extension **`io.modelcontextprotocol/tasks`** (extension repository
  `modelcontextprotocol/ext-tasks`, Apache-2.0). The current extension has
  server-directed task creation via `tools/call` returning `resultType: "task"`
  and methods `tasks/get`, `tasks/update`, `tasks/cancel` (`tasks/result` is a
  2025-only method; `tasks/list` is removed). The reference package
  `@modelcontextprotocol/ext-tasks` is **TypeScript-only**.
- Installed Python SDK: `mcp_types.methods.CLIENT_REQUESTS`,
  `SERVER_RESULTS` and `SPEC_CLIENT_METHODS` contain **no `tasks/*` methods**
  (source comments explicitly say tasks are deliberately absent). `mcp_types`
  retains 2025 task models, but the `_v2026_07_28` module contains no task
  models. `mcp.server.extension` exposes generic SEP-2133 extension hooks
  (`Extension`, `MethodBinding`), and `MCPServer(extensions=...)` can advertise
  extensions, but no bundled Tasks receiver/extension, no Python 2026 task
  schemas, and no `mcp_ext_tasks` package are installed.

### Decision and qualification

**Native MCP Tasks dispatch is not usable in the installed Python SDK**, so
MSMCP retains `check_search_status` / `cancel_search` and does **not** register
hand-rolled Task methods or invent a competing protocol. Repeatable check:
`python validation/mcp_tasks_readiness.py` (and
`tests/test_mcp_tasks_readiness.py` fails when native dispatch/package appears,
forcing a revisit). Revisit when core request dispatch includes `tasks/*` or an
official Python Tasks extension package is installed/importable.

Real installed-console-script stdio qualification
(`validation/execution-reliability-6-7.json`, 6.6 s):

- Initialize `2025-11-25`: capabilities advertise prompts/resources/tools only;
  no `tasks` capability and no `extensions` map.
- Raw `tasks/get`, `tasks/cancel`, `tasks/result` all return JSON-RPC error
  `-32601 Method not found` with `data` naming the method.
- Default executor: search completes with real-library/uncalibrated disclosure;
  after server restart old job returns `❌ Failed (not found)` + memory
  explanation; running search cancelled via `cancel_search` returns Cancelled and
  no report.
- Durable `MSMCP_JOB_DB`: completed report survives server restart byte-for-byte
  and second poll digests; in-flight search SIGKILLed mid-run is reported after
  restart as `❌ Failed` with `not resumed` and no report; durable cancellation
  stays Cancelled before/after restart with no report.

## Acceptance assessment

| Issue | Criterion | Status |
|---|---|---|
| #6 | Second executor passes contract tests | Met — `SqliteJobExecutor` contract/cancellation/concurrency/TTL suite plus existing `tests/test_executor.py`; 35 new tests. |
| #6 | Records survive restart | Met — close/reopen and real stdio restart for completed/failed/cancelled; crash rows become failed honestly. |
| #6 | Tools unchanged against either executor | Met — `search.set_executor`/`MSMCP_JOB_DB`, same tool round trip and report/provenance; durable-specific unknown-job message only. |
| #6 | Cancellation honest; never partial output | Met — atomic conditional cancellation, late output/errors discarded, slot retained, persistence tests. |
| #6 | Default zero-infrastructure | Met — `LocalAsyncExecutor` default; SQLite stdlib optional; no new dependency. |
| #6 | Measured workload justifies persistence | Met — real 139k-spectrum scan 28.8 s, 170 MB RSS; persistent settled record store justified; in-flight not falsely resumed. |
| #7 | Repeatable SDK detection check | Met — `validation/mcp_tasks_readiness.py` + test. |
| #7 | Tasks-enabled server answers tasks methods | Deferred — installed SDK does not dispatch tasks/* and bundles no official Python Tasks extension. Retained polling protocol; no competing task protocol invented. |
| #7 | Cancellation through Tasks path | Deferred with #7 adapter. |
| #7 | Migration decision recorded | Met — keep `check_search_status`; revisit when official Python dispatch/extension availability changes (documented README/ARCHITECTURE/roadmap). |

## Verification

- `tests/test_sqlite_executor.py`: 35 passed.
- `tests/test_mcp_tasks_readiness.py`: 2 passed.
- Existing `tests/test_executor.py`, `tests/test_search.py`,
  `tests/test_server_contract.py`, `tests/test_smoke_stdio.py`: 101 passed.
- Real installed-package qualification: `validation/execution_reliability_6_7.py`
  completed all scenarios; result JSON script SHA matches.
- Full gate (`make lint`, `make test`, `make eval`) and hosted CI verified on
  the PR head.
