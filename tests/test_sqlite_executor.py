"""Durable SQLite JobExecutor contract, recovery and search-tool tests."""

from __future__ import annotations

import asyncio
import logging
import sqlite3
import threading
import time
import uuid
from collections.abc import Awaitable, Callable
from functools import partial
from pathlib import Path
from typing import Any, cast

import pytest

from msmcp.acquisition import MGFAcquisition
from msmcp.execution import (
    ExecutorError,
    JobExecutor,
    LocalAsyncExecutor,
    SqliteJobExecutor,
    UnknownJobError,
)
from msmcp.execution import sqlite_executor as sqlite_module
from msmcp.provenance import ModelInfo, SourceRef, provenance_for
from msmcp.security import SecurityPolicy
from msmcp.tools import search
from msmcp.tools.search import SearchOutcome, SearchSummary


def _identity(value: int) -> int:
    return value


class FakeClock:
    def __init__(self) -> None:
        self.wall = 1_700_000_000.0
        self.mono = 1_000.0

    def time(self) -> float:
        return self.wall

    def monotonic(self) -> float:
        return self.mono

    def advance(self, seconds: float) -> None:
        self.wall += seconds
        self.mono += seconds


def make_executor(
    db_path: str | Path | None = ":memory:",
    **kwargs: Any,
) -> tuple[SqliteJobExecutor, FakeClock]:
    clock = FakeClock()
    kwargs.setdefault("clock", clock.time)
    kwargs.setdefault("monotonic", clock.monotonic)
    kwargs.setdefault("id_factory", lambda: uuid.uuid4().hex)
    built = SqliteJobExecutor(db_path, **kwargs)
    return built, clock


async def wait_settled(exec_: JobExecutor, job_id: str, timeout: float = 10.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if exec_.status(job_id).is_terminal:
            return
        await asyncio.sleep(0.01)
    pytest.fail(f"job {job_id} never settled")


class TestInterfaceAndSchema:
    def test_is_job_executor_and_durable(self, tmp_path: Path) -> None:
        exec_, _ = make_executor(tmp_path / "jobs.sqlite")
        try:
            assert isinstance(exec_, JobExecutor)
            assert exec_.durable is True
            assert LocalAsyncExecutor.durable is False
            assert exec_.db_path == str(tmp_path / "jobs.sqlite")
        finally:
            exec_.close()

    def test_default_is_memory_and_reads_env(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("MSMCP_JOB_DB", raising=False)
        mem, _ = make_executor()
        try:
            assert mem.db_path == ":memory:"
        finally:
            mem.close()
        db = tmp_path / "env.sqlite"
        monkeypatch.setenv("MSMCP_JOB_DB", str(db))
        from_env, _ = make_executor(db_path=None)
        try:
            assert from_env.db_path == str(db)
        finally:
            from_env.close()

    def test_invalid_configuration(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="max_concurrency"):
            SqliteJobExecutor(tmp_path / "x.sqlite", max_concurrency=0)
        with pytest.raises(ValueError, match="ttl_seconds"):
            SqliteJobExecutor(tmp_path / "x.sqlite", default_ttl_seconds=-1)

    def test_single_writer_lock_refused_and_released(self, tmp_path: Path) -> None:
        db = tmp_path / "lock.sqlite"
        first, _ = make_executor(db)
        try:
            with pytest.raises(ExecutorError, match="already in use"):
                SqliteJobExecutor(db)
        finally:
            first.close()
        second, _ = make_executor(db)
        try:
            assert second.list_jobs() == ()
        finally:
            second.close()

    def test_incompatible_schema_refused(self, tmp_path: Path) -> None:
        db = tmp_path / "bad.sqlite"
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE jobs (job_id TEXT)")
        conn.execute("PRAGMA user_version = 1")
        conn.commit()
        conn.close()
        with pytest.raises(ExecutorError, match="incompatible schema"):
            SqliteJobExecutor(db)


class TestSubmissionAndResults:
    async def test_submit_complete_survives_restart(self, tmp_path: Path) -> None:
        db = tmp_path / "complete.sqlite"
        exec1, clock = make_executor(db)
        try:
            handle = exec1.submit("op", lambda: {"answer": 42}, parameters={"chunk": 7})
            assert handle.operation == "op"
            await wait_settled(exec1, handle.job_id)
            snap = exec1.status(handle.job_id)
            assert snap.status == "completed"
            assert snap.phase == "settled"
            assert snap.to_task_dict()["task_id"] == handle.job_id
            assert exec1.result(handle.job_id).value == {"answer": 42}
        finally:
            exec1.close()

        clock.advance(1.0)
        exec2, _ = make_executor(db)
        try:
            snap2 = exec2.status(handle.job_id)
            assert snap2.status == "completed"
            assert snap2.created_at == snap.created_at
            assert snap2.last_updated_at == snap.last_updated_at
            assert snap2.to_task_dict() == snap.to_task_dict()
            outcome = exec2.result(handle.job_id)
            assert outcome.status == "completed"
            assert outcome.value == {"answer": 42}
            assert outcome.error is None
            assert outcome.traceback is None
        finally:
            exec2.close()

    async def test_blocking_work_does_not_block_event_loop(self) -> None:
        exec_, _ = make_executor()
        try:
            ticks = 0

            def slow() -> str:
                threading.Event().wait(0.05)
                return "done"

            handle = exec_.submit("op", slow)
            while not exec_.status(handle.job_id).is_terminal:
                ticks += 1
                await asyncio.sleep(0.005)
            assert ticks > 0
            assert exec_.result(handle.job_id).value == "done"
        finally:
            exec_.close()

    async def test_failure_has_error_and_traceback(self, tmp_path: Path) -> None:
        db = tmp_path / "fail.sqlite"
        exec_, _ = make_executor(db)
        try:

            def boom() -> None:
                raise RuntimeError("synthetic durable failure")

            handle = exec_.submit("op", boom)
            await wait_settled(exec_, handle.job_id)
            out = exec_.result(handle.job_id)
            assert out.status == "failed"
            assert out.value is None
            assert "RuntimeError" in (out.error or "")
            assert "synthetic durable failure" in (out.error or "")
            assert "Traceback" in (out.traceback or "")
        finally:
            exec_.close()

    async def test_search_outcome_and_provenance_round_trip(
        self, tmp_path: Path
    ) -> None:
        db = tmp_path / "outcome.sqlite"
        acquisition = MGFAcquisition(
            pepmass="195.0877",
            mslevel="2",
            ionmode="POSITIVE",
            charge="1+",
            z=None,
            rtinseconds="10",
            rtinminutes=None,
        )
        provenance = provenance_for(
            "search_library",
            parameters={
                "scoring_method": "classical",
                "nested": {"list": [1, 2.5, None, True]},
                "tuple": (1, 2),
            },
            sources=(
                SourceRef(
                    path="query.mzML",
                    format="mzML",
                    backend="msmcp.mzml",
                    size_bytes=10,
                    digest="sha256:" + "0" * 64,
                ),
            ),
            parents=("ptr:spectrum:abc",),
            model=ModelInfo(
                name="DreaMS", backend="hf", embedding_dim=1024, checkpoint="x"
            ),
            acquisition=acquisition,
        )
        value = SearchOutcome(
            report="# report\n",
            provenance=provenance,
            summary=SearchSummary(
                library_size=3,
                library_synthetic=False,
                library_format="MSP",
                query_peaks=5,
                query_source="file",
                mode="similarity ranking",
                threshold=None,
                n_hits=2,
                top_compound="Caffeine",
                top_score=1.0,
                top_significance=None,
            ),
        )
        exec1, _ = make_executor(db)
        try:
            handle = exec1.submit("search_library", lambda: value)
            await wait_settled(exec1, handle.job_id)
            assert exec1.result(handle.job_id).value == value
        finally:
            exec1.close()
        exec2, _ = make_executor(db)
        try:
            loaded = exec2.result(handle.job_id).value
            assert loaded == value
            assert loaded is not None
            assert loaded.report == value.report
            assert loaded.provenance.to_dict() == provenance.to_dict()
            assert loaded.summary == value.summary
        finally:
            exec2.close()

    async def test_unsupported_result_fails_honestly(self) -> None:
        exec_, _ = make_executor()
        try:
            handle = exec_.submit("op", lambda: object())
            await wait_settled(exec_, handle.job_id)
            out = exec_.result(handle.job_id)
            assert out.status == "failed"
            assert out.value is None
            assert "could not be persisted" in (out.error or "")
        finally:
            exec_.close()

    async def test_result_size_limit_fails_honestly(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(sqlite_module, "_MAX_RESULT_BYTES", 100)
        exec_, _ = make_executor()
        try:
            handle = exec_.submit("op", lambda: "x" * 200)
            await wait_settled(exec_, handle.job_id)
            out = exec_.result(handle.job_id)
            assert out.status == "failed"
            assert out.value is None
            assert "durable result limit" in (out.error or "")
        finally:
            exec_.close()

    async def test_corrupt_stored_result_is_refused(self, tmp_path: Path) -> None:
        db = tmp_path / "corrupt.sqlite"
        exec_, _ = make_executor(db)
        handle = exec_.submit("op", lambda: {"ok": True})
        await wait_settled(exec_, handle.job_id)
        exec_.close()
        conn = sqlite3.connect(db)
        conn.execute(
            "UPDATE jobs SET value_json = ? WHERE job_id = ?",
            ('{"__msmcp_type__":"mapping","items":[["ok",false]]}', handle.job_id),
        )
        conn.commit()
        conn.close()
        exec2, _ = make_executor(db)
        try:
            assert exec2.status(handle.job_id).status == "completed"
            with pytest.raises(ExecutorError, match="checksum"):
                exec2.result(handle.job_id)
        finally:
            exec2.close()

    async def test_unknown_job_and_running_placeholder(self) -> None:
        exec_, _ = make_executor(max_concurrency=1)
        try:
            for call in (exec_.status, exec_.result, exec_.cancel):
                with pytest.raises(UnknownJobError, match="No job"):
                    call("missing")
            release = threading.Event()
            handle = exec_.submit("op", release.wait)
            try:
                out = exec_.result(handle.job_id)
                assert out.status == "working"
                assert out.value is None and out.error is None
            finally:
                release.set()
                await wait_settled(exec_, handle.job_id)
        finally:
            exec_.close()


class TestCancellationAndRaces:
    async def test_queued_job_cancelled_never_runs(self) -> None:
        exec_, _ = make_executor(max_concurrency=1)
        release = threading.Event()
        try:
            first = exec_.submit("blocker", release.wait)
            second = exec_.submit("queued", lambda: "wrong")
            cancel = exec_.cancel(second.job_id)
            assert cancel.status == "cancelled"
            release.set()
            await wait_settled(exec_, first.job_id)
            await asyncio.sleep(0.05)
            assert exec_.result(second.job_id).status == "cancelled"
            assert exec_.result(second.job_id).value is None
        finally:
            release.set()
            exec_.close()

    async def test_cancelled_worker_holds_slot_and_discards_late_output(self) -> None:
        exec_, _ = make_executor(max_concurrency=1)
        started = threading.Event()
        release = threading.Event()
        follower_started = threading.Event()
        try:

            def work() -> str:
                started.set()
                release.wait(5)
                return "late secret output"

            first = exec_.submit("first", work)
            assert await asyncio.to_thread(started.wait, 2)

            def follower_work() -> bool:
                follower_started.set()
                return True

            follower = exec_.submit("follower", follower_work)
            cancelled = exec_.cancel(first.job_id)
            assert cancelled.status == "cancelled"
            assert exec_.result(first.job_id).value is None
            assert not await asyncio.to_thread(follower_started.wait, 0.15)
            release.set()
            await wait_settled(exec_, follower.job_id)
            assert exec_.result(follower.job_id).value is True
            assert exec_.result(first.job_id).status == "cancelled"
            assert exec_.result(first.job_id).value is None
            assert exec_.result(first.job_id).error is None
        finally:
            release.set()
            exec_.close()

    async def test_cancel_terminal_is_idempotent_and_keeps_snapshot(self) -> None:
        exec_, _ = make_executor()
        try:
            handle = exec_.submit("op", lambda: 1)
            await wait_settled(exec_, handle.job_id)
            completed = exec_.status(handle.job_id)
            assert exec_.cancel(handle.job_id) == completed
            assert exec_.result(handle.job_id).value == 1
        finally:
            exec_.close()

    async def test_cancel_completion_race_is_terminal_consistent(self) -> None:
        exec_, _ = make_executor(max_concurrency=4)
        try:
            for index in range(30):
                handle = exec_.submit("race", partial(_identity, index))
                exec_.cancel(handle.job_id)
                await wait_settled(exec_, handle.job_id)
                snap = exec_.status(handle.job_id)
                out = exec_.result(handle.job_id)
                assert snap.status == out.status
                assert snap.is_terminal
                if snap.status == "cancelled":
                    assert out.value is None
                    assert out.error is None
                    assert out.traceback is None
                elif snap.status == "completed":
                    assert isinstance(out.value, int)
                # No terminal state may change after another poll/cancel.
                assert exec_.status(handle.job_id) == snap
        finally:
            exec_.close()

    async def test_concurrent_cancel_and_poll_from_threads(self) -> None:
        exec_, _ = make_executor(max_concurrency=1)
        release = threading.Event()
        try:
            handle = exec_.submit("blocker", release.wait)
            await asyncio.sleep(0.02)
            results: list[Any] = []
            errors: list[BaseException] = []

            def worker() -> None:
                try:
                    results.append(exec_.status(handle.job_id))
                    results.append(exec_.cancel(handle.job_id))
                    results.append(exec_.result(handle.job_id))
                except BaseException as exc:  # pragma: no cover
                    errors.append(exc)

            threads = [threading.Thread(target=worker) for _ in range(4)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=5)
            release.set()
            await wait_settled(exec_, handle.job_id)
            assert not errors
            assert all(
                snapshot.status in {"working", "cancelled", "completed"}
                for snapshot in results
                if hasattr(snapshot, "status")
            )
            final = exec_.status(handle.job_id)
            assert final.status == "cancelled"
            assert exec_.result(handle.job_id).value is None
        finally:
            release.set()
            exec_.close()

    async def test_cancel_before_task_starts_expires_under_ttl(self) -> None:
        exec_, _ = make_executor(default_ttl_seconds=0.0)
        try:
            ran = threading.Event()
            handle = exec_.submit("op", ran.set)
            assert exec_.cancel(handle.job_id).status == "cancelled"
            for _ in range(100):
                if len(exec_) == 0:
                    break
                await asyncio.sleep(0)
            assert len(exec_) == 0
            with pytest.raises(UnknownJobError):
                exec_.status(handle.job_id)
            assert not ran.is_set()
        finally:
            exec_.close()

    async def test_late_worker_failure_hidden_after_cancel(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level(logging.DEBUG, logger="msmcp.execution")
        exec_, _ = make_executor(max_concurrency=1)
        started = threading.Event()
        release = threading.Event()
        try:

            def fail_late() -> None:
                started.set()
                release.wait(5)
                raise RuntimeError("secret late failure")

            handle = exec_.submit("op", fail_late)
            assert await asyncio.to_thread(started.wait, 2)
            cancelled = exec_.cancel(handle.job_id)
            release.set()
            await asyncio.sleep(0.1)
            assert exec_.status(handle.job_id) == cancelled
            out = exec_.result(handle.job_id)
            assert out.value is None and out.error is None and out.traceback is None
            records = [r for r in caplog.records if r.name == "msmcp.execution"]
            assert all("secret late failure" not in r.getMessage() for r in records)
        finally:
            release.set()
            exec_.close()


class TestDurabilityAndRecovery:
    async def test_cancelled_failed_completed_survive_restart(
        self, tmp_path: Path
    ) -> None:
        db = tmp_path / "states.sqlite"
        exec1, _ = make_executor(db, max_concurrency=2)
        try:
            completed = exec1.submit("ok", lambda: "done")
            failed = exec1.submit("bad", lambda: 1 / 0)
            release = threading.Event()
            cancelled = exec1.submit("blocked", release.wait)
            await wait_settled(exec1, completed.job_id)
            await wait_settled(exec1, failed.job_id)
            exec1.cancel(cancelled.job_id)
            release.set()
            await asyncio.sleep(0.05)
        finally:
            exec1.close()
        exec2, _ = make_executor(db)
        try:
            assert exec2.result(completed.job_id).value == "done"
            assert exec2.result(failed.job_id).status == "failed"
            assert exec2.result(cancelled.job_id).status == "cancelled"
            assert exec2.result(cancelled.job_id).value is None
        finally:
            exec2.close()

    def test_startup_fails_interrupted_jobs_and_cleans_expired(
        self, tmp_path: Path
    ) -> None:
        db = tmp_path / "crash.sqlite"
        clock = FakeClock()
        conn = sqlite3.connect(db)
        conn.execute(
            """
            CREATE TABLE jobs (
                job_id TEXT PRIMARY KEY, operation TEXT NOT NULL,
                parameters TEXT NOT NULL, created_at REAL NOT NULL,
                updated_at REAL NOT NULL, status TEXT NOT NULL,
                phase TEXT NOT NULL, status_message TEXT,
                value_json TEXT, value_sha256 TEXT, error TEXT,
                traceback TEXT, ttl_seconds REAL, expires_at REAL
            )
            """
        )
        conn.execute("PRAGMA user_version = 1")
        rows = [
            ("running", "search_library", "working", "running", 3600.0, None),
            ("queued", "search_library", "working", "queued", 3600.0, None),
            ("expired", "op", "completed", "settled", 60.0, clock.wall - 1),
            ("fresh", "op", "completed", "settled", 60.0, clock.wall + 30),
        ]
        for job_id, op, status, phase, ttl, expires in rows:
            conn.execute(
                "INSERT INTO jobs VALUES (?, ?, '{}', ?, ?, ?, ?, ?, NULL, NULL, NULL, NULL, ?, ?)",
                (
                    job_id,
                    op,
                    clock.wall,
                    clock.wall,
                    status,
                    phase,
                    status,
                    ttl,
                    expires,
                ),
            )
        conn.commit()
        conn.close()
        exec_, _ = make_executor(db)
        try:
            for job_id in ("running", "queued"):
                snap = exec_.status(job_id)
                assert snap.status == "failed"
                assert snap.phase == "settled"
                assert "not resumed" in (snap.status_message or "")
                out = exec_.result(job_id)
                assert out.value is None
                assert out.error is not None and "not resumed" in out.error
            with pytest.raises(UnknownJobError):
                exec_.status("expired")
            assert exec_.status("fresh").status == "completed"
        finally:
            exec_.close()

    async def test_ttl_expiry_and_remaining_ttl_across_restart(
        self, tmp_path: Path
    ) -> None:
        db = tmp_path / "ttl.sqlite"
        exec1, clock = make_executor(db, default_ttl_seconds=100.0)
        try:
            handle = exec1.submit("op", lambda: "ok")
            await wait_settled(exec1, handle.job_id)
            assert exec1.purge_expired() == 0
        finally:
            exec1.close()
        clock.advance(30)
        exec2 = SqliteJobExecutor(db, clock=clock.time, monotonic=clock.monotonic)
        try:
            assert exec2.status(handle.job_id).status == "completed"
            clock.advance(75)
            assert exec2.purge_expired() == 1
            with pytest.raises(UnknownJobError):
                exec2.status(handle.job_id)
        finally:
            exec2.close()

    async def test_forget_and_shutdown_clear_records(self, tmp_path: Path) -> None:
        db = tmp_path / "clear.sqlite"
        exec_, _ = make_executor(db)
        try:
            handle = exec_.submit("op", lambda: 1)
            await wait_settled(exec_, handle.job_id)
            assert exec_.forget(handle.job_id) is True
            assert exec_.forget(handle.job_id) is False
            with pytest.raises(UnknownJobError):
                exec_.status(handle.job_id)
            again = exec_.submit("op", lambda: 2)
            await wait_settled(exec_, again.job_id)
            exec_.shutdown()
            assert len(exec_) == 0
            assert exec_.list_jobs() == ()
        finally:
            exec_.close()

    async def test_close_marks_active_failed_and_preserves_settled(
        self, tmp_path: Path
    ) -> None:
        db = tmp_path / "close.sqlite"
        exec1, _ = make_executor(db, max_concurrency=1)
        completed = exec1.submit("ok", lambda: "done")
        await wait_settled(exec1, completed.job_id)
        started = threading.Event()
        release = threading.Event()

        def active_work() -> None:
            started.set()
            release.wait(5)

        active = exec1.submit("active", active_work)
        try:
            assert await asyncio.to_thread(started.wait, 2)
            exec1.close()
        finally:
            release.set()
        exec1.close()  # idempotent
        exec2, _ = make_executor(db)
        try:
            assert exec2.result(completed.job_id).value == "done"
            snap = exec2.status(active.job_id)
            assert snap.status == "failed"
            assert "not resumed" in (snap.status_message or "")
        finally:
            exec2.close()


class TestConcurrencyAndRetention:
    async def test_concurrency_cap_and_list_jobs(self) -> None:
        exec_, _ = make_executor(max_concurrency=2)
        gate = threading.Event()
        lock = threading.Lock()
        active = 0
        peak = 0
        try:

            def work() -> str:
                nonlocal active, peak
                with lock:
                    active += 1
                    peak = max(peak, active)
                gate.wait(5)
                with lock:
                    active -= 1
                return "ok"

            handles = [exec_.submit("op", work) for _ in range(5)]
            for _ in range(50):
                await asyncio.sleep(0.01)
                if any(exec_.status(h.job_id).phase == "queued" for h in handles):
                    break
            assert peak <= 2
            assert any(exec_.status(h.job_id).phase == "queued" for h in handles)
            gate.set()
            for handle in handles:
                await wait_settled(exec_, handle.job_id)
            assert peak <= 2
            listed = {snap.job_id for snap in exec_.list_jobs()}
            assert listed == {handle.job_id for handle in handles}
        finally:
            gate.set()
            exec_.close()

    async def test_timer_expires_settled_job(self) -> None:
        exec_, _ = make_executor(default_ttl_seconds=60.0)
        try:
            handle = exec_.submit("op", lambda: 1, ttl_seconds=0.05)
            await wait_settled(exec_, handle.job_id)
            await asyncio.sleep(0.2)
            with pytest.raises(UnknownJobError):
                exec_.status(handle.job_id)
        finally:
            exec_.close()

    async def test_purge_never_drops_running_work(self) -> None:
        exec_, clock = make_executor(default_ttl_seconds=1.0)
        release = threading.Event()
        try:
            handle = exec_.submit("op", release.wait)
            clock.advance(100)
            assert exec_.purge_expired() == 0
            assert not exec_.status(handle.job_id).is_terminal
        finally:
            release.set()
            exec_.close()

    async def test_shutdown_clears_records_and_keeps_slot_until_worker_exits(
        self,
    ) -> None:
        exec_, _ = make_executor(max_concurrency=1)
        started = threading.Event()
        release = threading.Event()
        follower_started = threading.Event()
        try:

            def first() -> None:
                started.set()
                release.wait(5)

            job = exec_.submit("first", first)
            assert await asyncio.to_thread(started.wait, 2)
            assert exec_.cancel(job.job_id).status == "cancelled"
            exec_.shutdown()
            assert len(exec_) == 0
            assert exec_.list_jobs() == ()

            def follower() -> bool:
                follower_started.set()
                return True

            next_job = exec_.submit("follower", follower)
            assert not await asyncio.to_thread(follower_started.wait, 0.15)
            release.set()
            await wait_settled(exec_, next_job.job_id)
            assert exec_.result(next_job.job_id).value is True
        finally:
            release.set()
            exec_.close()


LIBRARY_MSP = """\
Name: Caffeine
Formula: C8H10N4O2
PrecursorMZ: 195.0877
Ion_mode: P
Num Peaks: 5
110.0713 40.0
120.0808 100.0
136.0757 60.0
138.0662 420.0
500.1 55.0
"""

LIBRARY_MSP_MUTATED = """\
Name: Mutated compound
Formula: C7H8N4O2
PrecursorMZ: 195.0877
Ion_mode: P
Num Peaks: 2
100.0 10.0
200.0 20.0
"""


class TestDurableSearchIntegration:
    async def test_search_report_and_provenance_survive_restart(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        search_tools: dict[str, Callable[..., Awaitable[str]]],
        ms2_query_mzml: Path,
    ) -> None:
        from msmcp import ingest, security

        root = tmp_path / "root"
        root.mkdir()
        library = root / "library.msp"
        library.write_text(LIBRARY_MSP, encoding="utf-8")
        query = root / "query.mzML"
        query.write_text(ms2_query_mzml.read_text(encoding="utf-8"), encoding="utf-8")
        policy = SecurityPolicy(allowed_root=root)
        monkeypatch.setattr(ingest, "DEFAULT_POLICY", policy)
        monkeypatch.setattr(security, "DEFAULT_POLICY", policy)
        db = tmp_path / "search.sqlite"
        exec1, _ = make_executor(db)
        search.set_executor(exec1)
        job_id = ""
        try:
            dispatched = await search_tools["search_library"](
                experimental_file=str(query), database_file=str(library)
            )
            job_id = dispatched.split("`")[1]
            await wait_settled(exec1, job_id)
            before = exec1.result(job_id).value
            assert isinstance(before, SearchOutcome)
            before_provenance = before.provenance.to_dict()
        finally:
            exec1.close()
        exec2, _ = make_executor(db)
        search.set_executor(exec2)
        try:
            report = await search_tools["check_search_status"](job_id=job_id)
            assert "REAL LIBRARY" in report
            assert "Spectral Library Search Results" in report
            after = exec2.result(job_id).value
            assert isinstance(after, SearchOutcome)
            assert after.report == before.report
            assert after.provenance.to_dict() == before_provenance
            assert after.summary == before.summary
            digest = await search_tools["check_search_status"](job_id=job_id)
            assert "**Completed**" in digest
            assert "Spectral Library Search Results" not in digest
        finally:
            exec2.close()
            search.set_executor(LocalAsyncExecutor())

    async def test_interrupted_search_reports_failed_after_restart(
        self,
        tmp_path: Path,
        search_tools: dict[str, Callable[..., Awaitable[str]]],
    ) -> None:
        db = tmp_path / "interrupted.sqlite"
        bootstrap, _ = make_executor(db)
        bootstrap.close()
        job_id = "a" * 32
        conn = sqlite3.connect(db)
        conn.execute(
            """
            INSERT INTO jobs VALUES (?, 'search_library', '{}', ?, ?, 'working',
              'running', 'running', NULL, NULL, NULL, NULL, 3600.0, NULL)
            """,
            (job_id, time.time(), time.time()),
        )
        conn.commit()
        conn.close()
        restarted, _ = make_executor(db)
        search.set_executor(restarted)
        try:
            out = await search_tools["check_search_status"](job_id=job_id)
            assert out.startswith("❌ **Failed**")
            assert "Interrupted by process restart or crash" in out
            assert "not resumed" in out
            assert "Spectral Library Search Results" not in out
        finally:
            restarted.close()
            search.set_executor(LocalAsyncExecutor())

    async def test_unknown_durable_job_message_is_store_aware(
        self,
        tmp_path: Path,
        search_tools: dict[str, Callable[..., Awaitable[str]]],
    ) -> None:
        exec_, _ = make_executor(tmp_path / "unknown.sqlite")
        search.set_executor(exec_)
        try:
            text = await search_tools["check_search_status"](job_id="b" * 32)
            assert text.startswith("❌ **Failed (not found)**")
            assert "durable job store" in text
            assert "held in memory" not in text
        finally:
            exec_.close()
            search.set_executor(LocalAsyncExecutor())

    async def test_cancelled_search_survives_restart_without_report(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        search_tools: dict[str, Callable[..., Awaitable[str]]],
        ms2_query_mzml: Path,
    ) -> None:
        from msmcp import ingest, security

        root = tmp_path / "root"
        root.mkdir()
        library = root / "library.msp"
        library.write_text(LIBRARY_MSP, encoding="utf-8")
        query = root / "query.mzML"
        query.write_text(ms2_query_mzml.read_text(encoding="utf-8"), encoding="utf-8")
        policy = SecurityPolicy(allowed_root=root)
        monkeypatch.setattr(ingest, "DEFAULT_POLICY", policy)
        monkeypatch.setattr(security, "DEFAULT_POLICY", policy)
        db = tmp_path / "cancel.sqlite"
        exec1, _ = make_executor(db, max_concurrency=1)
        search.set_executor(exec1)
        release = threading.Event()
        blocker = exec1.submit("blocker", release.wait)
        job_id = ""
        try:
            dispatched = await search_tools["search_library"](
                experimental_file=str(query), database_file=str(library)
            )
            job_id = dispatched.split("`")[1]
            cancelled = await search_tools["cancel_search"](job_id=job_id)
            assert "Search Cancelled" in cancelled
            assert exec1.status(job_id).status == "cancelled"
        finally:
            release.set()
            await wait_settled(exec1, blocker.job_id)
            exec1.close()
        exec2, _ = make_executor(db)
        search.set_executor(exec2)
        try:
            poll = await search_tools["check_search_status"](job_id=job_id)
            assert "**Cancelled**" in poll
            assert "Spectral Library Search Results" not in poll
            assert exec2.result(job_id).value is None
        finally:
            exec2.close()
            search.set_executor(LocalAsyncExecutor())

    async def test_library_mutation_before_queued_execution_uses_actual_digest(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        search_tools: dict[str, Callable[..., Awaitable[str]]],
        ms2_query_mzml: Path,
    ) -> None:
        from msmcp import ingest, security
        from msmcp.provenance import file_digest

        root = tmp_path / "root"
        root.mkdir()
        library = root / "library.msp"
        library.write_text(LIBRARY_MSP, encoding="utf-8")
        query = root / "query.mzML"
        query.write_text(ms2_query_mzml.read_text(encoding="utf-8"), encoding="utf-8")
        old_digest = file_digest(library)
        policy = SecurityPolicy(allowed_root=root)
        monkeypatch.setattr(ingest, "DEFAULT_POLICY", policy)
        monkeypatch.setattr(security, "DEFAULT_POLICY", policy)
        db = tmp_path / "mutate.sqlite"
        exec_, _ = make_executor(db, max_concurrency=1)
        search.set_executor(exec_)
        release = threading.Event()
        try:
            blocker = exec_.submit("blocker", release.wait)
            while exec_.status(blocker.job_id).phase != "running":
                await asyncio.sleep(0.01)
            dispatched = await search_tools["search_library"](
                experimental_file=str(query), database_file=str(library)
            )
            job_id = dispatched.split("`")[1]
            assert exec_.status(job_id).phase == "queued"
            library.write_text(LIBRARY_MSP_MUTATED, encoding="utf-8")
            new_digest = file_digest(library)
            assert old_digest != new_digest
            release.set()
            await wait_settled(exec_, blocker.job_id)
            await wait_settled(exec_, job_id)
            outcome = exec_.result(job_id).value
            assert isinstance(outcome, SearchOutcome)
            assert (
                outcome.provenance.to_dict()["parameters"]["library_digest"]
                == new_digest
            )
            assert outcome.report.count(new_digest or "missing") == 1
            assert old_digest is not None and old_digest not in outcome.report
        finally:
            release.set()
            exec_.close()
            search.set_executor(LocalAsyncExecutor())

    async def test_default_executor_uses_env_without_changing_default(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("MSMCP_JOB_DB", raising=False)
        default = search._default_executor()
        try:
            assert isinstance(default, LocalAsyncExecutor)
        finally:
            default.shutdown()
        db = tmp_path / "selected.sqlite"
        monkeypatch.setenv("MSMCP_JOB_DB", str(db))
        selected = cast(SqliteJobExecutor, search._default_executor())
        try:
            assert selected.durable
        finally:
            selected.close()
