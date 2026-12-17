"""Repeatable installed-SDK readiness check for MCP Tasks (issue #7).

Run:
    python validation/mcp_tasks_readiness.py

The check is offline and inspects the installed SDK's actual dispatch tables,
not only its version.  It reports whether native Tasks request methods are
dispatched by the installed Python SDK or whether an official Python Tasks
extension implementation is importable.  MSMCP intentionally retains its
application-level polling tools until one of those conditions is true.
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import json
import sys
from typing import Any

TASKS_METHODS = (
    "tasks/get",
    "tasks/result",
    "tasks/cancel",
    "tasks/list",
    "tasks/update",
)
OFFICIAL_EXTENSION_ID = "io.modelcontextprotocol/tasks"


def readiness_snapshot() -> dict[str, Any]:
    from mcp_types import methods as method_maps
    from mcp_types.version import KNOWN_PROTOCOL_VERSIONS

    versions = list(KNOWN_PROTOCOL_VERSIONS)
    client_dispatch: dict[str, list[str]] = {}
    result_dispatch: dict[str, list[str]] = {}
    for task_method in TASKS_METHODS:
        client_dispatch[task_method] = sorted(
            version
            for (method, version) in method_maps.CLIENT_REQUESTS
            if method == task_method
        )
        result_dispatch[task_method] = sorted(
            version
            for (method, version) in method_maps.SERVER_RESULTS
            if method == task_method
        )
    spec_client_methods = sorted(
        method
        for method in method_maps.SPEC_CLIENT_METHODS
        if method.startswith("tasks/")
    )
    monolith_methods = sorted(
        method
        for method in method_maps.MONOLITH_REQUESTS
        if method.startswith("tasks/")
    )

    task_models: list[str] = []
    try:
        import mcp_types as types_module

        task_models = sorted(
            name
            for name in dir(types_module)
            if "Task" in name and not name.startswith("_")
        )
    except Exception as exc:  # pragma: no cover - defensive for future SDKs
        task_models = [f"unavailable: {exc!r}"]

    modern_task_models: list[str] = []
    try:
        import mcp_types._v2026_07_28 as modern_types

        modern_task_models = sorted(
            name
            for name in dir(modern_types)
            if "Task" in name and not name.startswith("_")
        )
    except Exception as exc:  # pragma: no cover
        modern_task_models = [f"unavailable: {exc!r}"]

    generic_extension_hooks = False
    bundled_extension_identifiers: list[str] = []
    try:
        from mcp.server.extension import Extension, MethodBinding

        generic_extension_hooks = callable(MethodBinding) and isinstance(
            Extension, type
        )
        bundled_extension_identifiers = sorted(
            {
                str(subclass.__dict__.get("identifier", ""))
                for subclass in Extension.__subclasses__()
                if subclass.__dict__.get("identifier")
            }
        )
    except Exception:
        generic_extension_hooks = False

    official_python_packages = {
        name: importlib.util.find_spec(name) is not None
        for name in (
            "mcp_ext_tasks",
            "mcp.server.tasks",
            "mcp.tasks",
        )
    }
    official_python_extension_present = any(official_python_packages.values())
    core_tasks_dispatch = any(client_dispatch.values())
    bundled_tasks_extension = OFFICIAL_EXTENSION_ID in bundled_extension_identifiers
    native_tasks_available = (
        core_tasks_dispatch
        or bundled_tasks_extension
        or official_python_extension_present
    )

    def dist_version(name: str) -> str | None:
        try:
            return importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            return None

    return {
        "issue": 7,
        "ready_for_native_tasks_adapter": native_tasks_available,
        "decision": (
            "Register native MCP Tasks operations"
            if native_tasks_available
            else "Defer; retain application-level polling tools (check_search_status)"
        ),
        "installed": {
            "python": sys.version.split()[0],
            "mcp": dist_version("mcp"),
            "mcp_types": dist_version("mcp-types"),
            "msmcp": dist_version("msmcp"),
        },
        "supported_protocol_versions": versions,
        "core_request_dispatch": client_dispatch,
        "core_result_dispatch": result_dispatch,
        "spec_client_task_methods": spec_client_methods,
        "monolith_task_methods": monolith_methods,
        "task_types_present_in_monolith": task_models,
        "task_types_present_in_2026_07_28": modern_task_models,
        "generic_extension_hooks_present": generic_extension_hooks,
        "bundled_extension_identifiers": bundled_extension_identifiers,
        "official_python_tasks_packages": official_python_packages,
        "exact_upstream_limitation": (
            "Installed mcp 2.3.0 exposes mcp_types Task models and SEP-2133 "
            "extension hooks, but its core CLIENT_REQUESTS/SERVER_RESULTS maps "
            "and SPEC_CLIENT_METHODS contain no tasks/* methods (comments in "
            "mcp_types.methods mark tasks/* 'deliberately absent'). The 2025-11-25 "
            "core Tasks experiment is not dispatched, and the current 2026-07-28 "
            "Tasks extension (io.modelcontextprotocol/tasks; tasks/get, tasks/update, "
            "tasks/cancel) has only a TypeScript reference package "
            "@modelcontextprotocol/ext-tasks; no Python receiver implementations or "
            "2026 task models are bundled in the installed SDK. Implementing the "
            "extension manually would add an unqualified client/server protocol "
            "surface rather than adapting native SDK dispatch, so MSMCP does not "
            "invent or emulate it. check_search_status remains the supported interface."
        ),
        "recheck_rule": (
            "Revisit when core_request_dispatch contains tasks/* for any supported "
            "protocol version, or when an official Python tasks extension is "
            "installed/importable and advertises io.modelcontextprotocol/tasks."
        ),
    }


def main() -> None:
    print(json.dumps(readiness_snapshot(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
