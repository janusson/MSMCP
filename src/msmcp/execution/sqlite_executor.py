"""Optional durable job records backed by local SQLite.

:class:`~msmcp.execution.executor.LocalAsyncExecutor` is the zero-infrastructure
default.  This module adds an opt-in :class:`SqliteJobExecutor` for deployments
where a server restart must not erase a completed report or misreport an
interrupted job.  It stores job state and serialized results in a single local
SQLite file selected with ``MSMCP_JOB_DB``; no daemon, broker, network service
or extra Python package is required.

Honesty boundaries
------------------
* Work runs in the server process on a worker thread, exactly like the local
  executor.  A SQLite record does **not** serialize a Python callable, so an
  in-flight job cannot be resumed after a crash or restart.  Startup recovery
  transitions any ``queued``/``running`` record to ``failed`` with an explicit
  ``Interrupted by process restart or crash before completion; not resumed``
  message.  It never reports interrupted work as completed or resumed.
* Completed/failed/cancelled records (including the report and provenance) are
  preserved across restart until their TTL expires.
* Results are encoded as JSON with an allowlist of MSMCP dataclasses, not
  pickle.  A stored result is checksummed and verified on read; a corrupt or
  unsupported result cannot be silently returned.
* Cancellation marks the durable record ``cancelled`` immediately and discards
  any late worker result.  A running Python thread cannot be interrupted, so it
  keeps its concurrency slot until it actually exits, matching the local
  executor.
* The job database is single-writer.  A process holds an advisory lock beside
  the database file; a second live executor over the same path is refused with
  an actionable error rather than corrupting leases or recovery state.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import hashlib
import importlib
import json
import logging
import math
import os
import sqlite3
import threading
import time
import traceback as traceback_module
import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Final, cast

from mcp.types import TaskStatus

from msmcp.execution.executor import (
    _TERMINAL_STATUSES,
    DEFAULT_JOB_TTL_SECONDS,
    DEFAULT_MAX_CONCURRENCY,
    ExecutorError,
    JobExecutor,
    JobHandle,
    JobPhase,
    JobResult,
    JobStatusSnapshot,
    UnknownJobError,
)

logger = logging.getLogger("msmcp.execution")

__all__ = ["SqliteJobExecutor"]

_SCHEMA_VERSION: Final[int] = 1
_MAX_RESULT_BYTES: Final[int] = 16 * 1024 * 1024
_INTERRUPTED_MESSAGE: Final[str] = (
    "Interrupted by process restart or crash before completion; not resumed"
)
_CLOSED_MESSAGE: Final[str] = "Executor closed before job completed; not resumed"
_TYPE_KEY: Final[str] = "__msmcp_type__"
_ALLOWED_DATACLASS_MODULES: Final[frozenset[str]] = frozenset(
    {
        "msmcp.acquisition",
        "msmcp.provenance",
        "msmcp.tools.search",
    }
)


def _summarise_exception(exc: BaseException) -> str:
    text = str(exc).strip()
    return f"{type(exc).__name__}: {text}" if text else type(exc).__name__


def _encode_value(value: Any) -> Any:
    """Encode *value* into a JSON tree with explicit type tags.

    Only JSON primitives, lists/tuples, mappings and dataclasses from the
    allowlisted MSMCP modules are accepted.  Anything else raises ``TypeError``
    so the durable executor can fail the job rather than store a value it
    cannot faithfully restore.
    """
    if value is None or isinstance(value, (bool, int, float, str)):
        if isinstance(value, float) and not math.isfinite(value):
            raise TypeError("non-finite float cannot be persisted")
        return value
    if isinstance(value, Mapping):
        return {
            _TYPE_KEY: "mapping",
            "items": [
                [_encode_value(key), _encode_value(item)] for key, item in value.items()
            ],
        }
    if isinstance(value, tuple):
        return {
            _TYPE_KEY: "tuple",
            "items": [_encode_value(item) for item in value],
        }
    if isinstance(value, list):
        return {
            _TYPE_KEY: "list",
            "items": [_encode_value(item) for item in value],
        }
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        module = type(value).__module__
        if module not in _ALLOWED_DATACLASS_MODULES:
            raise TypeError(
                f"dataclass {module}.{type(value).__qualname__} is not in the "
                "durable result allowlist"
            )
        return {
            _TYPE_KEY: "dataclass",
            "module": module,
            "qualname": type(value).__qualname__,
            "fields": {
                field.name: _encode_value(getattr(value, field.name))
                for field in dataclasses.fields(value)
            },
        }
    if isinstance(value, Path):
        return str(value)
    raise TypeError(
        f"value of type {type(value).__module__}.{type(value).__qualname__} "
        "cannot be persisted without unsafe pickle"
    )


def _resolve_dataclass(module_name: str, qualname: str) -> type[Any]:
    if module_name not in _ALLOWED_DATACLASS_MODULES:
        raise ValueError(f"dataclass module {module_name!r} is not allowed")
    module = importlib.import_module(module_name)
    target: Any = module
    for part in qualname.split("."):
        target = getattr(target, part)
    if not isinstance(target, type) or not dataclasses.is_dataclass(target):
        raise ValueError(f"{module_name}.{qualname} is not a dataclass")
    if target.__module__ not in _ALLOWED_DATACLASS_MODULES:
        raise ValueError(f"dataclass {module_name}.{qualname} is not allowed")
    return target


def _decode_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, list):
        return [_decode_value(item) for item in value]
    if not isinstance(value, dict):
        raise ValueError(f"unexpected JSON value type {type(value).__name__}")
    tag = value.get(_TYPE_KEY)
    if tag == "mapping":
        items = value.get("items")
        if not isinstance(items, list):
            raise ValueError("malformed persisted mapping")
        decoded: dict[Any, Any] = {}
        for pair in items:
            if not isinstance(pair, list) or len(pair) != 2:
                raise ValueError("malformed persisted mapping item")
            key = _decode_value(pair[0])
            if not isinstance(key, str):
                raise ValueError("persisted mapping keys must be strings")
            decoded[key] = _decode_value(pair[1])
        return decoded
    if tag in {"tuple", "list"}:
        items = value.get("items")
        if not isinstance(items, list):
            raise ValueError(f"malformed persisted {tag}")
        decoded_items = [_decode_value(item) for item in items]
        return tuple(decoded_items) if tag == "tuple" else decoded_items
    if tag == "dataclass":
        module_name = value.get("module")
        qualname = value.get("qualname")
        fields = value.get("fields")
        if (
            not isinstance(module_name, str)
            or not isinstance(qualname, str)
            or not isinstance(fields, dict)
        ):
            raise ValueError("malformed persisted dataclass")
        cls = _resolve_dataclass(module_name, qualname)
        allowed_fields = {field.name for field in dataclasses.fields(cls)}
        if not set(fields) <= allowed_fields:
            raise ValueError(
                f"persisted dataclass fields do not match {module_name}.{qualname}"
            )
        kwargs = {name: _decode_value(item) for name, item in fields.items()}
        return cls(**kwargs)
    raise ValueError("persisted JSON object has no recognized type tag")


def _dumps_value(value: Any) -> tuple[str, str]:
    encoded = _encode_value(value)
    text = json.dumps(
        encoded,
        allow_nan=False,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    if len(text.encode("utf-8")) > _MAX_RESULT_BYTES:
        raise ValueError(
            f"serialized result is {len(text.encode('utf-8'))} bytes, exceeding "
            f"the {_MAX_RESULT_BYTES}-byte durable result limit"
        )
    checksum = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return text, checksum


def _loads_value(text: str, checksum: str | None) -> Any:
    raw = text.encode("utf-8")
    if checksum is not None and hashlib.sha256(raw).hexdigest() != checksum:
        raise ExecutorError("Stored job result failed its integrity checksum.")
    return _decode_value(json.loads(text))


class _DatabaseLease:
    """Advisory single-writer lease held beside a file-backed job database."""

    def __init__(self, db_path: Path) -> None:
        self._path = db_path.with_name(f"{db_path.name}.lock")
        self._fd: int | None = None
        fd = os.open(self._path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            if os.name == "nt":  # pragma: no cover - exercised on Windows hosts
                import msvcrt

                module: Any = msvcrt
                if os.fstat(fd).st_size == 0:
                    os.write(fd, b"0")
                os.lseek(fd, 0, os.SEEK_SET)
                module.locking(fd, module.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            os.close(fd)
            raise ExecutorError(
                f"Job database '{db_path}' is already in use by another live "
                "executor (single-writer lock). Use one server process per "
                "job database, or close the existing executor first."
            ) from exc
        self._fd = fd

    def close(self) -> None:
        fd = self._fd
        if fd is None:
            return
        self._fd = None
        try:
            if os.name == "nt":  # pragma: no cover - exercised on Windows hosts
                import msvcrt

                module: Any = msvcrt
                os.lseek(fd, 0, os.SEEK_SET)
                module.locking(fd, module.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            os.close(fd)


class SqliteJobExecutor(JobExecutor):
    """A durable :class:`JobExecutor` stored in a local SQLite database.

    Parameters
    ----------
    db_path
        SQLite file path.  ``None`` uses ``MSMCP_JOB_DB`` when set, otherwise
        ``":memory:"``.  A file-backed database is single-writer and uses an
        advisory lock beside the file.
    max_concurrency
        In-process worker thread ceiling, identical to the local executor.
    default_ttl_seconds
        Retention for settled jobs.  ``None`` retains forever.
    clock / monotonic / id_factory
        Injectable for deterministic tests, as in the local executor.
    """

    durable = True

    def __init__(
        self,
        db_path: str | Path | None = None,
        *,
        max_concurrency: int = DEFAULT_MAX_CONCURRENCY,
        default_ttl_seconds: float | None = DEFAULT_JOB_TTL_SECONDS,
        clock: Callable[[], float] = time.time,
        monotonic: Callable[[], float] = time.monotonic,
        id_factory: Callable[[], str] | None = None,
    ) -> None:
        if max_concurrency <= 0:
            raise ValueError("max_concurrency must be positive")
        if default_ttl_seconds is not None and default_ttl_seconds < 0:
            raise ValueError("default_ttl_seconds must be non-negative or None")

        if db_path is None:
            env_db = os.environ.get("MSMCP_JOB_DB")
            db_path = env_db if env_db else ":memory:"
        self._db_path = str(db_path)
        self._is_memory = self._db_path == ":memory:" or self._db_path.startswith(
            "file::memory:"
        )
        self._max_concurrency = max_concurrency
        self._default_ttl_seconds = default_ttl_seconds
        self._clock = clock
        self._monotonic = monotonic
        self._id_factory = id_factory or (lambda: uuid.uuid4().hex)

        self._lock = threading.RLock()
        self._semaphore: asyncio.Semaphore | None = None
        self._active_tasks: dict[str, asyncio.Task[None]] = {}
        self._cancel_events: dict[str, asyncio.Event] = {}
        self._cleanup_tasks: set[asyncio.Task[None]] = set()
        self._expiry_scheduled: set[str] = set()
        self._closed = False
        self._lease: _DatabaseLease | None = None

        if not self._is_memory and not self._db_path.startswith("file:"):
            path = Path(self._db_path).expanduser()
            path.parent.mkdir(parents=True, exist_ok=True)
            self._db_path = str(path)
            self._lease = _DatabaseLease(path)
        elif not self._is_memory:
            raise ValueError(
                "SqliteJobExecutor accepts a filesystem path or ':memory:'; "
                "SQLite URI paths are not supported"
            )

        try:
            self._conn = sqlite3.connect(
                self._db_path,
                check_same_thread=False,
                isolation_level=None,
                timeout=30.0,
            )
            self._conn.row_factory = sqlite3.Row
            self._conn.enable_load_extension(False)
            if not self._is_memory:
                self._conn.execute("PRAGMA journal_mode=WAL")
                self._conn.execute("PRAGMA synchronous=FULL")
                self._conn.execute("PRAGMA busy_timeout=5000")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._init_schema()
            self._recover_on_startup()
        except BaseException:
            with contextlib.suppress(Exception):
                self._conn.close()
            if self._lease is not None:
                self._lease.close()
            raise

    # -- schema, transactions and recovery -------------------------------
    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            if self._closed:
                raise ExecutorError("Executor is closed")
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except BaseException:
                with contextlib.suppress(sqlite3.Error):
                    self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")

    def _init_schema(self) -> None:
        with self._lock:
            version = int(self._conn.execute("PRAGMA user_version").fetchone()[0])
            existing = self._conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='jobs'"
            ).fetchone()
            if version not in (0, _SCHEMA_VERSION):
                raise ExecutorError(
                    f"Unsupported job database schema version {version}; "
                    f"this build supports version {_SCHEMA_VERSION}."
                )
            if existing is not None:
                columns = {
                    str(row[1]) for row in self._conn.execute("PRAGMA table_info(jobs)")
                }
                required = {
                    "job_id",
                    "operation",
                    "parameters",
                    "created_at",
                    "updated_at",
                    "status",
                    "phase",
                    "status_message",
                    "value_json",
                    "value_sha256",
                    "error",
                    "traceback",
                    "ttl_seconds",
                    "expires_at",
                }
                if not required <= columns:
                    raise ExecutorError(
                        "Existing job database has an incompatible schema; "
                        "refusing to guess or migrate destructive state."
                    )
            with self._conn:
                self._conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS jobs (
                        job_id TEXT PRIMARY KEY,
                        operation TEXT NOT NULL,
                        parameters TEXT NOT NULL,
                        created_at REAL NOT NULL,
                        updated_at REAL NOT NULL,
                        status TEXT NOT NULL,
                        phase TEXT NOT NULL,
                        status_message TEXT,
                        value_json TEXT,
                        value_sha256 TEXT,
                        error TEXT,
                        traceback TEXT,
                        ttl_seconds REAL,
                        expires_at REAL
                    )
                    """
                )
                self._conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_jobs_phase_expiry "
                    "ON jobs(phase, expires_at)"
                )
                self._conn.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")

    def _recover_on_startup(self) -> None:
        """Clean expired rows and fail interrupted in-flight work honestly."""
        now = self._clock()
        with self._transaction() as conn:
            conn.execute(
                """
                DELETE FROM jobs
                WHERE phase = 'settled'
                  AND expires_at IS NOT NULL
                  AND expires_at <= ?
                """,
                (now,),
            )
            interrupted = conn.execute(
                """
                SELECT job_id, ttl_seconds
                FROM jobs
                WHERE status NOT IN ('completed', 'failed', 'cancelled')
                   OR phase IN ('queued', 'running')
                """
            ).fetchall()
            for row in interrupted:
                ttl = cast(float | None, row["ttl_seconds"])
                expires = (now + ttl) if ttl is not None else None
                conn.execute(
                    """
                    UPDATE jobs
                    SET status = 'failed',
                        phase = 'settled',
                        status_message = ?,
                        value_json = NULL,
                        value_sha256 = NULL,
                        error = ?,
                        traceback = NULL,
                        updated_at = ?,
                        expires_at = ?
                    WHERE job_id = ?
                    """,
                    (
                        _INTERRUPTED_MESSAGE,
                        _INTERRUPTED_MESSAGE,
                        now,
                        expires,
                        row["job_id"],
                    ),
                )
        if interrupted:
            logger.warning(
                "Recovered %d interrupted job(s) as failed; they were not resumed",
                len(interrupted),
            )

    # -- introspection ---------------------------------------------------
    @property
    def max_concurrency(self) -> int:
        return self._max_concurrency

    @property
    def db_path(self) -> str:
        """The SQLite database path (or ``":memory:"``)."""
        return self._db_path

    def __len__(self) -> int:
        with self._lock:
            if self._closed:
                return 0
            row = self._conn.execute("SELECT COUNT(*) FROM jobs").fetchone()
            return int(row[0]) if row else 0

    def _limits(self) -> asyncio.Semaphore:
        if self._semaphore is None:
            self._semaphore = asyncio.Semaphore(self._max_concurrency)
        return self._semaphore

    def _get_row(self, job_id: str) -> sqlite3.Row:
        with self._lock:
            if self._closed:
                raise UnknownJobError(
                    f"No job {job_id!r} is known to this executor; it is closed."
                )
            row = self._conn.execute(
                """
                SELECT job_id, operation, parameters, created_at, updated_at,
                       status, phase, status_message, value_json, value_sha256,
                       error, traceback, ttl_seconds, expires_at
                FROM jobs
                WHERE job_id = ?
                """,
                (job_id,),
            ).fetchone()
        if row is None:
            raise UnknownJobError(
                f"No job {job_id!r} is known to this job store. It was never "
                "submitted, was forgotten, or its retention period expired."
            )
        return row

    @staticmethod
    def _snapshot(row: sqlite3.Row) -> JobStatusSnapshot:
        return JobStatusSnapshot(
            job_id=str(row["job_id"]),
            operation=str(row["operation"]),
            status=cast(TaskStatus, row["status"]),
            phase=cast(JobPhase, row["phase"]),
            status_message=cast(str | None, row["status_message"]),
            created_at=float(row["created_at"]),
            last_updated_at=float(row["updated_at"]),
            ttl_seconds=cast(float | None, row["ttl_seconds"]),
        )

    # -- submitting ------------------------------------------------------
    def submit(
        self,
        operation: str,
        fn: Callable[[], Any],
        *,
        parameters: Mapping[str, Any] | None = None,
        ttl_seconds: float | None = None,
    ) -> JobHandle:
        if not callable(fn):
            raise TypeError("fn must be callable")
        if self._closed:
            raise ExecutorError("Executor is closed")
        ttl = ttl_seconds if ttl_seconds is not None else self._default_ttl_seconds
        if ttl is not None and ttl < 0:
            raise ValueError("ttl_seconds must be non-negative or None")
        now = self._clock()
        job_id = self._id_factory()
        try:
            parameters_text = json.dumps(
                dict(parameters or {}),
                allow_nan=False,
                default=str,
                sort_keys=True,
            )
        except (TypeError, ValueError):
            parameters_text = json.dumps(
                {str(key): str(value) for key, value in (parameters or {}).items()}
            )
        with self._transaction() as conn:
            conn.execute(
                """
                INSERT INTO jobs (
                    job_id, operation, parameters, created_at, updated_at,
                    status, phase, status_message, ttl_seconds, expires_at
                ) VALUES (?, ?, ?, ?, ?, 'working', 'queued', 'queued', ?, NULL)
                """,
                (job_id, operation, parameters_text, now, now, ttl),
            )
        cancel_event = asyncio.Event()
        self._cancel_events[job_id] = cancel_event
        try:
            task = asyncio.create_task(self._run(job_id, fn, cancel_event, ttl))
        except BaseException:
            self._cancel_events.pop(job_id, None)
            with contextlib.suppress(Exception), self._transaction() as conn:
                conn.execute("DELETE FROM jobs WHERE job_id = ?", (job_id,))
            raise
        self._active_tasks[job_id] = task
        logger.info("Submitted durable job %s (%s)", job_id, operation)
        return JobHandle(job_id=job_id, operation=operation, created_at=now)

    async def _run(
        self,
        job_id: str,
        fn: Callable[[], Any],
        cancel_event: asyncio.Event,
        ttl: float | None,
    ) -> None:
        settled = False
        try:
            if cancel_event.is_set():
                return
            async with self._limits():
                if cancel_event.is_set():
                    return
                if not self._mark_running(job_id):
                    return
                worker = asyncio.create_task(asyncio.to_thread(fn))
                try:
                    value = await asyncio.shield(worker)
                except asyncio.CancelledError:
                    # Keep the concurrency slot until the unkillable thread exits.
                    while not worker.done():
                        try:
                            await asyncio.shield(worker)
                        except asyncio.CancelledError:
                            continue
                        except Exception as exc:
                            logger.debug(
                                "Discarded late %s from cancelled job %s",
                                type(exc).__name__,
                                job_id,
                            )
                            break
                    if not worker.cancelled():
                        worker.exception()
                    raise
                if cancel_event.is_set():
                    return
                try:
                    value_json, value_sha256 = _dumps_value(value)
                except (TypeError, ValueError, OverflowError) as exc:
                    message = (
                        "Job result could not be persisted durably: "
                        f"{_summarise_exception(exc)}"
                    )
                    settled = self._settle(
                        job_id,
                        "failed",
                        message,
                        error=message,
                        traceback_text="".join(
                            traceback_module.format_exception(
                                type(exc), exc, exc.__traceback__
                            )
                        ),
                        ttl=ttl,
                    )
                    return
                settled = self._settle(
                    job_id,
                    "completed",
                    "completed",
                    value_json=value_json,
                    value_sha256=value_sha256,
                    ttl=ttl,
                )
        except asyncio.CancelledError:
            if not cancel_event.is_set():
                self._settle(job_id, "cancelled", "cancelled", ttl=ttl)
            raise
        except Exception as exc:
            if cancel_event.is_set():
                logger.debug(
                    "Discarded late %s from cancelled job %s",
                    type(exc).__name__,
                    job_id,
                )
                return
            logger.exception("Job %s failed", job_id)
            message = _summarise_exception(exc)
            settled = self._settle(
                job_id,
                "failed",
                message,
                error=message,
                traceback_text="".join(
                    traceback_module.format_exception(type(exc), exc, exc.__traceback__)
                ),
                ttl=ttl,
            )
        finally:
            self._active_tasks.pop(job_id, None)
            self._cancel_events.pop(job_id, None)
            if settled or cancel_event.is_set():
                self._schedule_expiry(job_id, ttl)

    def _mark_running(self, job_id: str) -> bool:
        now = self._clock()
        with self._transaction() as conn:
            cursor = conn.execute(
                """
                UPDATE jobs
                SET phase = 'running', status_message = 'running', updated_at = ?
                WHERE job_id = ? AND status = 'working' AND phase = 'queued'
                """,
                (now, job_id),
            )
            return cursor.rowcount > 0

    def _settle(
        self,
        job_id: str,
        status: TaskStatus,
        message: str,
        *,
        value_json: str | None = None,
        value_sha256: str | None = None,
        error: str | None = None,
        traceback_text: str | None = None,
        ttl: float | None = None,
    ) -> bool:
        now = self._clock()
        expires = (now + ttl) if ttl is not None else None
        with self._transaction() as conn:
            cursor = conn.execute(
                """
                UPDATE jobs
                SET status = ?,
                    phase = 'settled',
                    status_message = ?,
                    value_json = ?,
                    value_sha256 = ?,
                    error = ?,
                    traceback = ?,
                    updated_at = ?,
                    expires_at = ?
                WHERE job_id = ? AND status = 'working'
                """,
                (
                    status,
                    message,
                    value_json,
                    value_sha256,
                    error,
                    traceback_text,
                    now,
                    expires,
                    job_id,
                ),
            )
            return cursor.rowcount > 0

    # -- retention -------------------------------------------------------
    def _schedule_expiry(self, job_id: str, ttl_seconds: float | None) -> None:
        if ttl_seconds is None or self._closed:
            return
        if job_id in self._expiry_scheduled:
            return
        with self._lock:
            if self._closed:
                return
            row = self._conn.execute(
                "SELECT phase FROM jobs WHERE job_id = ?", (job_id,)
            ).fetchone()
            if row is None or row["phase"] != "settled":
                return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._expiry_scheduled.add(job_id)
        task = loop.create_task(self._expire_later(job_id, ttl_seconds))
        self._cleanup_tasks.add(task)

        def _done(_task: asyncio.Task[None]) -> None:
            self._cleanup_tasks.discard(_task)
            self._expiry_scheduled.discard(job_id)

        task.add_done_callback(_done)

    async def _expire_later(self, job_id: str, delay_seconds: float) -> None:
        try:
            await asyncio.sleep(delay_seconds)
        except asyncio.CancelledError:
            raise
        if self._closed:
            return
        with contextlib.suppress(ExecutorError), self._transaction() as conn:
            cursor = conn.execute(
                "DELETE FROM jobs WHERE job_id = ? AND phase = 'settled'",
                (job_id,),
            )
            if cursor.rowcount > 0:
                logger.info("Expired settled job %s from the durable store", job_id)

    # -- polling ---------------------------------------------------------
    def status(self, job_id: str) -> JobStatusSnapshot:
        with self._lock:
            return self._snapshot(self._get_row(job_id))

    def result(self, job_id: str) -> JobResult:
        with self._lock:
            row = self._get_row(job_id)
            value: Any | None = None
            value_json = row["value_json"]
            if value_json is not None:
                value = _loads_value(str(value_json), row["value_sha256"])
            return JobResult(
                job_id=str(row["job_id"]),
                status=cast(TaskStatus, row["status"]),
                phase=cast(JobPhase, row["phase"]),
                value=value,
                error=cast(str | None, row["error"]),
                traceback=cast(str | None, row["traceback"]),
            )

    def list_jobs(self) -> tuple[JobStatusSnapshot, ...]:
        with self._lock:
            if self._closed:
                return ()
            rows = self._conn.execute(
                """
                SELECT job_id, operation, parameters, created_at, updated_at,
                       status, phase, status_message, value_json, value_sha256,
                       error, traceback, ttl_seconds, expires_at
                FROM jobs
                ORDER BY created_at ASC, rowid ASC
                """
            ).fetchall()
            return tuple(self._snapshot(row) for row in rows)

    # -- cancellation and teardown ---------------------------------------
    def cancel(self, job_id: str) -> JobStatusSnapshot:
        with self._transaction() as conn:
            row = conn.execute(
                """
                SELECT job_id, operation, created_at, updated_at, status, phase,
                       status_message, ttl_seconds
                FROM jobs WHERE job_id = ?
                """,
                (job_id,),
            ).fetchone()
            if row is None:
                raise UnknownJobError(
                    f"No job {job_id!r} is known to this job store. It was never "
                    "submitted, was forgotten, or its retention period expired."
                )
            if row["status"] in _TERMINAL_STATUSES:
                return self._snapshot(row)
            now = self._clock()
            ttl = cast(float | None, row["ttl_seconds"])
            expires = (now + ttl) if ttl is not None else None
            cursor = conn.execute(
                """
                UPDATE jobs
                SET status = 'cancelled',
                    phase = 'settled',
                    status_message = 'cancelled',
                    value_json = NULL,
                    value_sha256 = NULL,
                    error = NULL,
                    traceback = NULL,
                    updated_at = ?,
                    expires_at = ?
                WHERE job_id = ?
                  AND status NOT IN ('completed', 'failed', 'cancelled')
                """,
                (now, expires, job_id),
            )
            if cursor.rowcount == 0:
                current = conn.execute(
                    """
                    SELECT job_id, operation, created_at, updated_at, status, phase,
                           status_message, ttl_seconds
                    FROM jobs WHERE job_id = ?
                    """,
                    (job_id,),
                ).fetchone()
                if current is None:
                    raise UnknownJobError(f"No job {job_id!r} is known.")
                return self._snapshot(current)
            snapshot = JobStatusSnapshot(
                job_id=job_id,
                operation=str(row["operation"]),
                status="cancelled",
                phase="settled",
                status_message="cancelled",
                created_at=float(row["created_at"]),
                last_updated_at=now,
                ttl_seconds=ttl,
            )
        self._signal_cancel(job_id)
        self._schedule_expiry(job_id, cast(float | None, row["ttl_seconds"]))
        logger.info("Cancellation requested for durable job %s", job_id)
        return snapshot

    def _signal_cancel(self, job_id: str) -> None:
        event = self._cancel_events.get(job_id)
        if event is not None:
            event.set()
        task = self._active_tasks.get(job_id)
        if task is not None and not task.done():
            task.cancel()

    def forget(self, job_id: str) -> bool:
        if self._closed:
            return False
        with self._transaction() as conn:
            cursor = conn.execute("DELETE FROM jobs WHERE job_id = ?", (job_id,))
            removed = cursor.rowcount > 0
        if removed:
            self._signal_cancel(job_id)
            self._expiry_scheduled.discard(job_id)
        return removed

    def purge_expired(self) -> int:
        if self._closed:
            return 0
        now = self._clock()
        with self._transaction() as conn:
            cursor = conn.execute(
                """
                DELETE FROM jobs
                WHERE phase = 'settled'
                  AND expires_at IS NOT NULL
                  AND expires_at <= ?
                """,
                (now,),
            )
            return cursor.rowcount

    def shutdown(self) -> None:
        """Cancel outstanding work and clear job records (Local contract)."""
        self._cancel_runtime_tasks()
        with contextlib.suppress(ExecutorError), self._transaction() as conn:
            conn.execute("DELETE FROM jobs")

    def _cancel_runtime_tasks(self) -> None:
        for job_id in list(self._active_tasks):
            self._signal_cancel(job_id)
        for task in list(self._cleanup_tasks):
            task.cancel()
        self._cleanup_tasks.clear()
        self._expiry_scheduled.clear()

    def close(self) -> None:
        """Close the store, preserving settled disk-backed records.

        In-flight jobs cannot resume after the executor closes; they are marked
        failed explicitly.  Completed/failed/cancelled records on disk are kept
        for the next executor (until their TTL) so a restart can retrieve them.
        An in-memory store is cleared on close, matching ``shutdown``.
        """
        if self._closed:
            return
        active_ids = list(self._active_tasks)
        for job_id in active_ids:
            event = self._cancel_events.get(job_id)
            if event is not None:
                event.set()
            task = self._active_tasks.get(job_id)
            if task is not None and not task.done():
                task.cancel()
        for task in list(self._cleanup_tasks):
            task.cancel()
        self._cleanup_tasks.clear()
        self._expiry_scheduled.clear()
        try:
            now = self._clock()
            with self._transaction() as conn:
                if self._is_memory:
                    conn.execute("DELETE FROM jobs")
                else:
                    rows = conn.execute(
                        """
                        SELECT job_id, ttl_seconds FROM jobs
                        WHERE status NOT IN ('completed', 'failed', 'cancelled')
                        """
                    ).fetchall()
                    for row in rows:
                        ttl = cast(float | None, row["ttl_seconds"])
                        conn.execute(
                            """
                            UPDATE jobs
                            SET status = 'failed',
                                phase = 'settled',
                                status_message = ?,
                                value_json = NULL,
                                value_sha256 = NULL,
                                error = ?,
                                traceback = NULL,
                                updated_at = ?,
                                expires_at = ?
                            WHERE job_id = ?
                            """,
                            (
                                _CLOSED_MESSAGE,
                                _CLOSED_MESSAGE,
                                now,
                                (now + ttl) if ttl is not None else None,
                                row["job_id"],
                            ),
                        )
        finally:
            with self._lock:
                self._closed = True
                with contextlib.suppress(sqlite3.Error):
                    self._conn.close()
            for task in list(self._active_tasks.values()):
                if not task.done():
                    task.cancel()
            self._active_tasks.clear()
            self._cancel_events.clear()
            if self._lease is not None:
                self._lease.close()
                self._lease = None

    def __enter__(self) -> SqliteJobExecutor:
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()
