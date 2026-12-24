"""End-to-end smoke test of the MCPServer over a real stdio transport.

Launches ``python -m msmcp.server`` as a child process and drives a JSON-RPC
session over the stdio pipe: the ``initialize`` handshake,
``notifications/initialized``, ``tools/list``, and a ``tools/call`` on
``ping``.

A reader thread drains stdout while a main-thread loop waits for the expected
responses; stdin is only closed once every response has been received.
Closing stdin at EOF shuts the server down, which can drop an in-flight final
response — a real MCP host keeps the pipe open for the whole session, so this
test must do the same.

This test exercises the production server over the real transport.
Everything it asserts is invisible to the in-process suite: the handshake
negotiates the requested protocol version, every tool is registered and
documented on the wire, ``ping`` reports operational, the server exits cleanly
once stdin closes, and — critically — **every stdout line is a well-formed
JSON-RPC response**.
Any stray logging on stdout would corrupt the framing and fail the JSON parse,
which is what makes this the guard for the "never write to stdout on stdio"
rule.
"""

from __future__ import annotations

import importlib.metadata
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

EXPECTED_RESPONSES = 8  # initialize, tools/list, ping, five error responses

EXPECTED_TOOLS = {
    "ping",
    "load_mzml_summary",
    "list_spectra",
    "describe_spectra",
    "load_spectrum",
    "extract_chromatograms",
    "assess_acquisition_comparability",
    "summarise_reference",
    "release_reference",
    "predict_adduct_offset",
    "annotate_isotopes",
    "validate_precursor",
    "compute_cosine",
    "generate_qc_summary",
    "search_library",
    "check_search_status",
    "cancel_search",
}


def test_stdio_jsonrpc_session(tmp_path: Path, valid_mzml: Path) -> None:
    imzml = tmp_path / "sample.imzML"
    imzml.write_text("<imzML/>", encoding="utf-8")
    imzml.with_suffix(".ibd").write_bytes(b"payload")
    proc = subprocess.Popen(
        [sys.executable, "-m", "msmcp.server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=tmp_path,
        env={**os.environ, "MSMCP_ALLOWED_ROOT": str(tmp_path)},
    )
    assert proc.stdin is not None and proc.stdout is not None
    assert proc.stderr is not None

    try:
        _run_session(proc, valid_mzml, imzml)
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=30)


def _run_session(proc: subprocess.Popen[str], acquisition: Path, imzml: Path) -> None:
    root = acquisition.parent
    msgs = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "smoke-test", "version": "0.0.1"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "ping", "arguments": {}},
        },
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "load_mzml_summary",
                "arguments": {"file_path": str(root / "missing & sample.mzML")},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "load_mzml_summary",
                "arguments": {"file_path": str(root.parent / "outside.mzML")},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {
                "name": "search_library",
                "arguments": {
                    "experimental_file": str(acquisition),
                    "database_file": "library.msp",
                    "spectrum_index": 0,
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {
                "name": "load_mzml_summary",
                "arguments": {"file_path": str(acquisition), "max_spectra": 999},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 8,
            "method": "tools/call",
            "params": {
                "name": "list_spectra",
                "arguments": {"file_path": str(imzml)},
            },
        },
    ]

    # --- drain both pipes on reader threads ---------------------------------
    # stderr must be drained concurrently, not read after exit: the server logs
    # at INFO, and a full pipe buffer would deadlock the child mid-session.
    stdout_lines: list[str] = []
    stderr_lines: list[str] = []

    def _drain(stream: Any, sink: list[str]) -> None:
        for line in stream:
            sink.append(line)

    readers = [
        threading.Thread(target=_drain, args=(proc.stdout, stdout_lines), daemon=True),
        threading.Thread(target=_drain, args=(proc.stderr, stderr_lines), daemon=True),
    ]
    for reader in readers:
        reader.start()

    # --- write the session; keep stdin open until all responses arrive ------
    assert proc.stdin is not None
    for m in msgs:
        proc.stdin.write(json.dumps(m) + "\n")
    proc.stdin.flush()

    deadline = time.monotonic() + 60.0
    responses: list[dict[str, Any]] = []
    while time.monotonic() < deadline:
        # Parsing fails loudly on any non-JSON line, i.e. on stray stdout output.
        responses = [json.loads(line) for line in stdout_lines if line.strip()]
        if len(responses) >= EXPECTED_RESPONSES:
            break
        time.sleep(0.05)
    else:
        pytest.fail(
            "timeout waiting for server responses; "
            f"stdout={stdout_lines!r} stderr={stderr_lines[-5:]!r}"
        )

    assert proc.stdin is not None
    proc.stdin.close()
    proc.wait(timeout=30)
    for reader in readers:
        reader.join(timeout=5)

    # --- initialization handshake ------------------------------------------
    by_id = {resp.get("id"): resp for resp in responses}
    init_resp = by_id.get(1)
    assert init_resp is not None, "no response to initialize"
    assert "error" not in init_resp, init_resp
    init_result = init_resp["result"]
    assert init_result.get("protocolVersion") == "2025-06-18", init_result
    assert init_result.get("serverInfo", {}).get("name") == "MSMCP-MassFlow-Adapter"
    assert "tools" in init_result.get("capabilities", {}), init_result

    # --- the version it advertises is the installed distribution's ---------
    # A hardcoded version here and a hardcoded version in the startup log
    # drifted apart once: 1.0.0 over the wire, "v0.1.0" in the log.  The
    # distribution metadata is the only source both may read.
    server_info = init_result.get("serverInfo", {})
    expected_version = importlib.metadata.version("msmcp")
    assert server_info.get("version") == expected_version, server_info
    startup = [ln for ln in stderr_lines if "Starting MSMCP-MassFlow-Adapter" in ln]
    assert startup, f"no startup line on stderr: {stderr_lines[:5]!r}"
    assert f"v{expected_version}" in startup[0], startup[0]

    # --- tools/list: exactly the tools EXPECTED_TOOLS names ----------------
    list_resp = by_id.get(2)
    assert list_resp is not None, "no response to tools/list"
    assert "error" not in list_resp, list_resp
    tool_names = {t["name"] for t in list_resp["result"]["tools"]}
    assert tool_names == EXPECTED_TOOLS, f"tool mismatch: {EXPECTED_TOOLS ^ tool_names}"

    # --- every tool reaches the host documented ----------------------------
    for tool in list_resp["result"]["tools"]:
        assert tool.get("description"), f"{tool['name']} has no description"
        for param, spec in tool.get("inputSchema", {}).get("properties", {}).items():
            assert spec.get("description"), (
                f"{tool['name']}.{param} reaches the host with no description"
            )

    # --- tools/call: ping reports operational ------------------------------
    ping_resp = by_id.get(3)
    assert ping_resp is not None, "no response to ping tools/call"
    assert "error" not in ping_resp, ping_resp
    assert "operational" in json.dumps(ping_resp["result"])

    for request_id, recovery_text in (
        (4, "exists and is readable"),
        (5, "inside the configured allowed root"),
        (6, "Choose an MS2 spectrum using list_spectra"),
    ):
        refusal = by_id[request_id]["result"]
        assert refusal["isError"] is True
        text = refusal["content"][0]["text"]
        assert recovery_text in text
        assert str(root.parent) not in text
        assert "missing & sample" not in text
        assert "outside.mzML" not in text
        assert acquisition.name not in text
        assert "Traceback" not in text

    validation = by_id[7]["result"]
    assert validation["isError"] is True
    validation_text = validation["content"][0]["text"]
    error = validation["structuredContent"]["error"]
    assert error["code"] == "INVALID_ARGUMENT"
    assert error["field_paths"] == ["max_spectra"]
    assert error["recovery"]
    assert "Error [INVALID_ARGUMENT]" in validation_text
    assert "max_spectra" in validation_text

    imaging = by_id[8]["result"]
    assert imaging["isError"] is True
    imaging_text = imaging["content"][0]["text"]
    assert "imaging extra" in imaging_text
    assert "uv sync --extra imaging" in imaging_text
    assert "pynumpress" not in imaging_text
    assert str(root) not in imaging_text
    assert imzml.name not in imaging_text

    assert proc.returncode == 0, f"server exited {proc.returncode}: {stderr_lines[-5:]}"
