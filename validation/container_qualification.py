"""Hardened Docker runtime qualification for MSMCP.

Requires a local Docker daemon.  Builds the image, verifies the runtime
identity and read-only application code, then drives the real stdio MCP server
inside a read-only, network-disabled, capability-dropped container and checks
representative acquisition and analytical calls.

Usage::

    python validation/container_qualification.py [--image msmcp:qualification]
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_TOOLS = {
    "ping",
    "load_mzml_summary",
    "list_spectra",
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


def _run(cmd: list[str], *, input_text: str | None = None) -> str:
    proc = subprocess.run(
        cmd,
        input=input_text,
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"command failed ({proc.returncode}): {' '.join(cmd)}\n"
            f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
        )
    return proc.stdout


def _rpc_messages(root: Path) -> list[dict[str, Any]]:
    data = str(root / "caffeine_spectrum.mgf")
    return [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "container-qualification", "version": "1"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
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
                "name": "list_spectra",
                "arguments": {"file_path": data},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "validate_precursor",
                "arguments": {
                    "theoretical_mass": 195.0877,
                    "experimental_mass": 195.0877,
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {
                "name": "load_spectrum",
                "arguments": {"file_path": data, "spectrum_index": 0},
            },
        },
    ]


def qualify(image: str) -> dict[str, Any]:
    examples = ROOT / "examples"
    # 1. Runtime identity and non-writable application tree.
    uid = _run(
        [
            "docker",
            "run",
            "--rm",
            "--read-only",
            "--tmpfs",
            "/tmp",
            "--network",
            "none",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--entrypoint",
            "/usr/bin/id",
            image,
            "-u",
        ]
    ).strip()
    if uid == "0":
        raise RuntimeError("container runs as root")
    write_check = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--read-only",
            "--tmpfs",
            "/tmp",
            "--network",
            "none",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--entrypoint",
            "/bin/sh",
            image,
            "-c",
            "touch /app/probe-write 2>/dev/null && exit 1 || exit 0",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if write_check.returncode != 0:
        raise RuntimeError(
            "application tree is writable at runtime:\n"
            f"{write_check.stdout}\n{write_check.stderr}"
        )

    # 2. Real stdio JSON-RPC session under the hardened runtime.  Keep stdin
    # open until every response arrives; closing it early can exit the server
    # before the final async tool responses are flushed.
    proc = subprocess.Popen(
        [
            "docker",
            "run",
            "--rm",
            "-i",
            "--read-only",
            "--tmpfs",
            "/tmp",
            "--network",
            "none",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "-e",
            "MSMCP_ALLOWED_ROOT=/data",
            "-v",
            f"{examples}:/data:ro",
            image,
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    assert proc.stdin is not None and proc.stdout is not None
    responses: list[dict[str, Any]] = []
    try:
        for message in _rpc_messages(examples):
            proc.stdin.write(json.dumps(message) + "\n")
            proc.stdin.flush()
        deadline = time.monotonic() + 60.0
        while len(responses) < 6 and time.monotonic() < deadline:
            line = proc.stdout.readline()
            if not line:
                break
            if line.strip():
                responses.append(json.loads(line))
        if len(responses) < 6:
            proc.kill()
            raise RuntimeError(
                f"incomplete container responses: {responses}; "
                f"stderr={proc.stderr.read() if proc.stderr else ''}"
            )
        proc.stdin.close()
        proc.wait(timeout=30)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)
    by_id = {response.get("id"): response for response in responses}
    init = by_id.get(1, {}).get("result", {})
    if init.get("serverInfo", {}).get("name") != "MSMCP-MassFlow-Adapter":
        raise RuntimeError(f"unexpected initialize result: {init}")
    tools = {tool["name"] for tool in by_id[2]["result"]["tools"]}
    if tools != EXPECTED_TOOLS:
        raise RuntimeError(f"tool mismatch: {EXPECTED_TOOLS ^ tools}")
    for request_id in (3, 4, 5, 6):
        result = by_id[request_id]["result"]
        if result.get("isError"):
            raise RuntimeError(f"tool call {request_id} failed: {result}")
    load_payload = by_id[6]["result"].get("structuredContent", {})
    if load_payload.get("n_peaks") != 4:
        raise RuntimeError(f"unexpected loaded spectrum payload: {load_payload}")
    return {
        "image": image,
        "container_uid": uid,
        "application_tree_read_only": True,
        "network_disabled": True,
        "capabilities_dropped": True,
        "advertised_tools": len(tools),
        "calls_verified": [
            "ping",
            "list_spectra",
            "validate_precursor",
            "load_spectrum",
        ],
        "load_spectrum_n_peaks": load_payload.get("n_peaks"),
        "passed": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", default="msmcp:qualification")
    args = parser.parse_args()
    if shutil.which("docker") is None:
        print(
            "docker CLI unavailable; container qualification not run", file=sys.stderr
        )
        raise SystemExit(2)
    _run(["docker", "build", "-t", args.image, str(ROOT)])
    report = qualify(args.image)
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
