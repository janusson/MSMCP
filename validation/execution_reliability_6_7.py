"""Qualify execution reliability and MCP Tasks readiness over real stdio.

This is an opt-in evidence script (not part of the fast unit gate).  It launches
the installed MSMCP console script/module as a real JSON-RPC stdio server and
exercises:

* default in-process executor completion and loss across process restart;
* cancellation of an in-flight search with no partial report;
* optional ``MSMCP_JOB_DB`` durable completion/report survival across restart;
* SIGKILL crash simulation: an interrupted job is reported as failed and never
  as resumed/resumed-success;
* durable cancellation persistence across restart;
* raw ``tasks/get``, ``tasks/cancel`` and ``tasks/result`` requests receiving
  JSON-RPC ``METHOD_NOT_FOUND`` with no Tasks/extension capability advertised.

Run with the checkout's installed console script, for example::

    uv run python validation/execution_reliability_6_7.py \
        --out validation/execution-reliability-6-7.json
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import queue
import shlex
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

QUERY_MGF = """\
BEGIN IONS
TITLE=Caffeine MS2 query
PEPMASS=195.0877
MSLEVEL=2
IONMODE=POSITIVE
CHARGE=1+
110.0713 40.0
120.0808 100.0
136.0757 60.0
138.0662 420.0
500.1 55.0
END IONS
"""

SMALL_MSP = """\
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

Name: Theobromine
Formula: C7H8N4O2
PrecursorMZ: 181.0720
Ion_mode: P
Num Peaks: 3
110.0713 12.0
163.0601 510.0
181.0720 8.0
"""

PROTOCOL_VERSION = "2025-11-25"


def _server_command(explicit: str | None) -> tuple[list[str], str]:
    if explicit:
        return shlex.split(explicit), "explicit"
    candidate = Path(sys.executable).with_name("msmcp")
    if candidate.is_file():
        return [str(candidate)], "installed-console-script"
    return [sys.executable, "-m", "msmcp.server"], "module"


def _write_slow_library(path: Path, records: int = 25_000) -> None:
    chunks: list[str] = []
    for index in range(records):
        mz = 100.0 + (index % 500) * 0.37
        chunks.append(
            f"Name: Slow compound {index}\n"
            f"Formula: C{5 + index % 20}H{8 + index % 30}N2O2\n"
            f"PrecursorMZ: {150.0 + index % 700:.4f}\n"
            "Ion_mode: P\n"
            "Num Peaks: 4\n"
            f"{mz:.4f} 10.0\n"
            f"{mz + 1.2345:.4f} 20.0\n"
            f"{mz + 12.3456:.4f} 30.0\n"
            f"{mz + 23.4567:.4f} 40.0\n\n"
        )
    path.write_text("".join(chunks), encoding="utf-8")


class StdioSession:
    """Minimal real stdio JSON-RPC client for one server process."""

    def __init__(self, command: list[str], env: dict[str, str], cwd: Path) -> None:
        self.proc = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            env=env,
            cwd=str(cwd),
            start_new_session=True,
        )
        if (
            self.proc.stdin is None
            or self.proc.stdout is None
            or self.proc.stderr is None
        ):
            raise RuntimeError("stdin/stdout/stderr were not all opened")
        self._stdin = self.proc.stdin
        self._stdout = self.proc.stdout
        self._stderr = self.proc.stderr
        self._next_id = 0
        self._answers: queue.Queue[str] = queue.Queue()
        self._stderr_lines: list[str] = []
        self._stdout_reader = threading.Thread(target=self._read_stdout, daemon=True)
        self._stderr_reader = threading.Thread(target=self._read_stderr, daemon=True)
        self._stdout_reader.start()
        self._stderr_reader.start()

    def _read_stdout(self) -> None:
        assert self._stdout is not None
        for line in self._stdout:
            self._answers.put(line)
        self._answers.put("")

    def _read_stderr(self) -> None:
        assert self._stderr is not None
        for line in self._stderr:
            self._stderr_lines.append(line)

    def request(
        self,
        method: str,
        params: dict[str, Any] | None,
        *,
        timeout: float = 60.0,
    ) -> dict[str, Any]:
        self._next_id += 1
        request_id = self._next_id
        self._stdin.write(
            json.dumps(
                {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
            )
            + "\n"
        )
        self._stdin.flush()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                line = self._answers.get(timeout=0.1)
            except queue.Empty:
                if self.proc.poll() is not None:
                    raise RuntimeError(
                        f"server exited before answering {method}; stderr={self.stderr()[-1000:]}"
                    ) from None
                continue
            if not line:
                raise RuntimeError(f"server closed stdout while waiting for {method}")
            message = json.loads(line)
            if message.get("id") == request_id:
                return message
        raise TimeoutError(f"no response to {method}; stderr={self.stderr()[-1000:]}")

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        self._stdin.write(
            json.dumps({"jsonrpc": "2.0", "method": method, "params": params or {}})
            + "\n"
        )
        self._stdin.flush()

    def initialize(self) -> dict[str, Any]:
        response = self.request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {
                    "name": "execution-reliability-qualification",
                    "version": "1",
                },
            },
        )
        if "error" in response:
            raise RuntimeError(f"initialize failed: {response}")
        self.notify("notifications/initialized", {})
        return response["result"]

    def call_tool(self, name: str, arguments: dict[str, Any]) -> tuple[bool, str]:
        response = self.request(
            "tools/call", {"name": name, "arguments": arguments}, timeout=120.0
        )
        if "error" in response:
            raise RuntimeError(f"tools/call {name} failed: {response['error']}")
        result = response["result"]
        text = "\n".join(
            item.get("text", "")
            for item in result.get("content", [])
            if isinstance(item, dict)
        )
        return bool(result.get("isError")), text

    def stop(self) -> None:
        try:
            if self._stdin and not self._stdin.closed:
                self._stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=10)
        self._stdout_reader.join(timeout=2)
        self._stderr_reader.join(timeout=2)

    def kill_hard(self) -> None:
        os.killpg(self.proc.pid, signal.SIGKILL)
        self.proc.wait(timeout=10)
        self._stdout_reader.join(timeout=2)
        self._stderr_reader.join(timeout=2)

    def stderr(self) -> str:
        return "".join(self._stderr_lines)


def _poll_until(
    session: StdioSession,
    job_id: str,
    predicate: Any,
    *,
    timeout: float = 120.0,
    full_report: bool = False,
) -> str:
    deadline = time.monotonic() + timeout
    last = ""
    while time.monotonic() < deadline:
        _error, last = session.call_tool(
            "check_search_status",
            {"job_id": job_id, "full_report": full_report},
        )
        if predicate(last):
            return last
        time.sleep(0.05)
    raise TimeoutError(f"job {job_id} did not meet predicate; last={last!r}")


def _extract_job_id(dispatch_text: str) -> str:
    marker = "**Job ID:** `"
    start = dispatch_text.index(marker) + len(marker)
    end = dispatch_text.index("`", start)
    return dispatch_text[start:end]


def _new_env(
    root: Path,
    *,
    job_db: Path | None = None,
) -> dict[str, str]:
    env = dict(os.environ)
    env["MSMCP_ALLOWED_ROOT"] = str(root)
    env.pop("MSMCP_LIBRARY_FALLBACK", None)
    env.pop("MSMCP_JOB_DB", None)
    if job_db is not None:
        env["MSMCP_JOB_DB"] = str(job_db)
    return env


def _wait_for_working(session: StdioSession, job_id: str, timeout: float = 15.0) -> str:
    deadline = time.monotonic() + timeout
    last = ""
    while time.monotonic() < deadline:
        _error, last = session.call_tool("check_search_status", {"job_id": job_id})
        if "Running" in last or "Pending" in last or "Completed" in last:
            return last
        time.sleep(0.02)
    return last


def qualify(server_command: list[str], command_kind: str) -> dict[str, Any]:
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="msmcp-exec-qual-") as raw:
        root = Path(raw).resolve()
        query = root / "query.mgf"
        query.write_text(QUERY_MGF, encoding="utf-8")
        small = root / "small.msp"
        small.write_text(SMALL_MSP, encoding="utf-8")
        slow = root / "slow.msp"
        _write_slow_library(slow)
        library_sha = hashlib.sha256(slow.read_bytes()).hexdigest()
        env_default = _new_env(root)
        env_durable = _new_env(root, job_db=root / "jobs.sqlite")

        evidence: dict[str, Any] = {
            "command_kind": command_kind,
            "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "versions": {
                "python": sys.version.split()[0],
                "msmcp": importlib.metadata.version("msmcp"),
                "mcp": importlib.metadata.version("mcp"),
            },
            "slow_library": {
                "records": 25_000,
                "sha256": library_sha,
                "purpose": "in-flight cancellation and SIGKILL restart simulation",
            },
        }

        # 1. Default in-memory executor: complete, then restart loses job.
        server = StdioSession(server_command, env_default, root)
        try:
            init = server.initialize()
            capabilities = init.get("capabilities", {})
            evidence["default_in_memory"] = {
                "protocol": init.get("protocolVersion"),
                "capabilities": capabilities,
                "raw_tasks_responses": {},
            }
            for method in ("tasks/get", "tasks/cancel", "tasks/result"):
                response = server.request(method, {"taskId": "not-a-real-task"})
                evidence["default_in_memory"]["raw_tasks_responses"][method] = (
                    response.get("error", response)
                )
            is_error, dispatch = server.call_tool(
                "search_library",
                {
                    "experimental_file": str(query),
                    "database_file": str(small),
                },
            )
            assert not is_error, dispatch
            job_id = _extract_job_id(dispatch)
            report = _poll_until(
                server, job_id, lambda text: "Spectral Library Search Results" in text
            )
            evidence["default_in_memory"].update(
                {
                    "job_id": job_id,
                    "completed_report_has_real_library": "REAL LIBRARY" in report,
                    "completed_report_has_uncalibrated_disclosure": "SIGNIFICANCE UNCALIBRATED"
                    in report,
                }
            )
        finally:
            server.stop()

        restarted = StdioSession(server_command, env_default, root)
        try:
            restarted.initialize()
            _error, lost = restarted.call_tool(
                "check_search_status", {"job_id": job_id}
            )
            evidence["default_in_memory"].update(
                {
                    "lost_after_restart_text_start": lost.startswith(
                        "❌ **Failed (not found)**"
                    ),
                    "lost_after_restart_mentions_memory": "held in memory" in lost,
                }
            )
        finally:
            restarted.stop()

        # 2. Default in-memory cancellation of a running search.
        server = StdioSession(server_command, env_default, root)
        try:
            server.initialize()
            is_error, dispatch = server.call_tool(
                "search_library",
                {"experimental_file": str(query), "database_file": str(slow)},
            )
            assert not is_error, dispatch
            slow_job = _extract_job_id(dispatch)
            status_before = _wait_for_working(server, slow_job)
            _error, cancel_text = server.call_tool(
                "cancel_search", {"job_id": slow_job}
            )
            _error, status_after = server.call_tool(
                "check_search_status", {"job_id": slow_job}
            )
            evidence["default_in_memory"]["cancellation"] = {
                "status_before": status_before.splitlines()[0],
                "cancel_acknowledged": "Search Cancelled" in cancel_text,
                "status_after": status_after.splitlines()[0],
                "no_partial_report": "Spectral Library Search Results"
                not in status_after,
            }
        finally:
            server.stop()

        # 3. Durable completed search survives restart with report intact.
        server = StdioSession(server_command, env_durable, root)
        try:
            server.initialize()
            is_error, dispatch = server.call_tool(
                "search_library",
                {"experimental_file": str(query), "database_file": str(small)},
            )
            assert not is_error, dispatch
            durable_job = _extract_job_id(dispatch)
            durable_report = _poll_until(
                server,
                durable_job,
                lambda text: "Spectral Library Search Results" in text,
            )
        finally:
            server.stop()

        restarted = StdioSession(server_command, env_durable, root)
        try:
            restarted.initialize()
            _error, after_restart = restarted.call_tool(
                "check_search_status",
                {"job_id": durable_job, "full_report": True},
            )
            _error, digest = restarted.call_tool(
                "check_search_status", {"job_id": durable_job}
            )
            evidence["durable_completed"] = {
                "job_id": durable_job,
                "report_survived_restart": after_restart == durable_report,
                "aligned_report_to_full_report": after_restart == durable_report,
                "second_poll_is_digest": "**Completed**" in digest
                and "Spectral Library Search Results" not in digest,
                "real_library_banner": "REAL LIBRARY" in after_restart,
            }
        finally:
            restarted.stop()

        # 4. SIGKILL in-flight job -> failed honestly after restart, not resumed.
        server = StdioSession(server_command, env_durable, root)
        try:
            server.initialize()
            is_error, dispatch = server.call_tool(
                "search_library",
                {"experimental_file": str(query), "database_file": str(slow)},
            )
            assert not is_error, dispatch
            killed_job = _extract_job_id(dispatch)
            status_before_kill = _wait_for_working(server, killed_job)
            server.kill_hard()
        finally:
            if server.proc.poll() is None:
                server.kill_hard()

        restarted = StdioSession(server_command, env_durable, root)
        try:
            restarted.initialize()
            _error, failed_text = restarted.call_tool(
                "check_search_status", {"job_id": killed_job}
            )
            evidence["durable_crash"] = {
                "job_id": killed_job,
                "status_before_kill": status_before_kill.splitlines()[0],
                "reported_failed": failed_text.startswith("❌ **Failed**"),
                "explicit_not_resumed": "not resumed" in failed_text,
                "no_report": "Spectral Library Search Results" not in failed_text,
            }
        finally:
            restarted.stop()

        # 5. Durable cancellation survives restart and never returns a report.
        server = StdioSession(server_command, env_durable, root)
        try:
            server.initialize()
            is_error, dispatch = server.call_tool(
                "search_library",
                {"experimental_file": str(query), "database_file": str(slow)},
            )
            assert not is_error, dispatch
            cancel_job = _extract_job_id(dispatch)
            _wait_for_working(server, cancel_job)
            _error, cancel_text = server.call_tool(
                "cancel_search", {"job_id": cancel_job}
            )
            _error, cancelled_status = server.call_tool(
                "check_search_status", {"job_id": cancel_job}
            )
        finally:
            server.stop()

        restarted = StdioSession(server_command, env_durable, root)
        try:
            restarted.initialize()
            _error, after_restart_cancel = restarted.call_tool(
                "check_search_status", {"job_id": cancel_job}
            )
            evidence["durable_cancellation"] = {
                "job_id": cancel_job,
                "cancel_acknowledged": "Search Cancelled" in cancel_text,
                "cancelled_before_restart": "**Cancelled**" in cancelled_status,
                "cancelled_after_restart": "**Cancelled**" in after_restart_cancel,
                "no_report": "Spectral Library Search Results"
                not in after_restart_cancel,
            }
        finally:
            restarted.stop()

        evidence["runtime_seconds"] = round(time.perf_counter() - started, 3)
        return evidence


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-command", default=None)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    command, kind = _server_command(args.server_command)
    result = qualify(command, kind)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
