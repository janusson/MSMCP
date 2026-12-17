"""Issue #7 readiness guard and raw tasks/* stdio refusal."""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

PROTOCOL_VERSION = "2025-11-25"


def _readiness() -> dict[str, Any]:
    result = subprocess.run(
        [sys.executable, "validation/mcp_tasks_readiness.py"],
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(Path("src").resolve())},
    )
    return json.loads(result.stdout)


def test_tasks_readiness_check_detects_current_sdk_limitation() -> None:
    snapshot = _readiness()
    assert snapshot["ready_for_native_tasks_adapter"] is False
    assert snapshot["decision"].startswith("Defer")
    assert snapshot["core_request_dispatch"] == {
        "tasks/cancel": [],
        "tasks/get": [],
        "tasks/list": [],
        "tasks/result": [],
        "tasks/update": [],
    }
    assert snapshot["spec_client_task_methods"] == []
    assert snapshot["generic_extension_hooks_present"] is True
    assert snapshot["official_python_tasks_packages"]["mcp_ext_tasks"] is False
    limitation = snapshot["exact_upstream_limitation"]
    assert "mcp 2.3.0" in limitation
    assert "deliberately absent" in limitation
    assert "@modelcontextprotocol/ext-tasks" in limitation


def _raw_stdio_tasks_probe() -> tuple[dict[str, Any], dict[str, Any]]:
    proc = subprocess.Popen(
        [sys.executable, "-m", "msmcp.server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
        env={**os.environ, "MSMCP_EMBEDDING_BACKEND": "mock"},
    )
    assert (
        proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
    )
    stdin, stdout, stderr = proc.stdin, proc.stdout, proc.stderr
    lines: queue.Queue[str] = queue.Queue()
    errors: list[str] = []

    def drain_stdout() -> None:
        for line in stdout:
            lines.put(line)
        lines.put("")

    def drain_stderr() -> None:
        errors.extend(stderr.read().splitlines(keepends=True))

    out_reader = threading.Thread(target=drain_stdout, daemon=True)
    err_reader = threading.Thread(target=drain_stderr, daemon=True)
    out_reader.start()
    err_reader.start()
    try:
        requests = [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "tasks-readiness-test", "version": "0"},
                },
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
        ]
        for request_id, method in enumerate(
            ("tasks/get", "tasks/cancel", "tasks/result"), start=2
        ):
            requests.append(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "method": method,
                    "params": {"taskId": "not-a-real-task"},
                }
            )
        for request in requests:
            stdin.write(json.dumps(request) + "\n")
        stdin.flush()
        answers: dict[int, dict[str, Any]] = {}
        while len(answers) < len(requests) - 1:
            try:
                line = lines.get(timeout=10)
            except queue.Empty:  # pragma: no cover - hung server
                raise AssertionError(
                    f"no raw stdio answer; stderr={''.join(errors)[-500:]}"
                ) from None
            if not line:
                raise AssertionError("server closed stdout before answering")
            message = json.loads(line)
            if "id" in message:
                answers[message["id"]] = message
        stdin.close()
        proc.wait(timeout=10)
        out_reader.join(timeout=2)
        err_reader.join(timeout=2)
        return answers[1], {
            method: answers[i]
            for i, method in enumerate(
                ("tasks/get", "tasks/cancel", "tasks/result"), start=2
            )
        }
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)
        if not stdin.closed:
            stdin.close()
        if not stdout.closed:
            stdout.close()
        if not stderr.closed:
            stderr.close()


def test_raw_tasks_methods_are_method_not_found_and_not_advertised() -> None:
    init, task_answers = _raw_stdio_tasks_probe()
    assert "error" not in init, init
    capabilities = init["result"]["capabilities"]
    assert "tasks" not in capabilities
    assert "extensions" not in capabilities
    for method, answer in task_answers.items():
        assert "error" in answer, (method, answer)
        assert answer["error"]["code"] == -32601, (method, answer)
        assert answer["error"]["data"] == method
