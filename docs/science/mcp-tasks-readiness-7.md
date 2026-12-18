# MCP Tasks upstream readiness recheck — issue #7

Date: 2026-12-18. Baseline: `origin/main`
`ef7efd1952cda40be3345bb36221ffdc46c4992f`; installed `mcp 2.3.0`
(`mcp_types 2.3.0`), Python 3.13.18. PyPI metadata check confirmed `2.3.0` is
the current released `mcp` version at this date.

## Check run

`uv run python validation/mcp_tasks_readiness.py` was rerun and its JSON saved
as `validation/mcp-tasks-readiness-2026-12-18.json`.

Verified result:

- `ready_for_native_tasks_adapter: false`
- `core_request_dispatch` and `core_result_dispatch` contain no `tasks/*`
  methods for any installed supported protocol version (`2024-11-05` through
  `2026-07-28`);
- `bundled_extension_identifiers: []`; official Python tasks packages
  (`mcp.tasks`, `mcp.server.tasks`, `mcp_ext_tasks`) are absent;
- the installed SDK exposes generic SEP-2133 extension hooks and monolith task
  type models, but does **not** dispatch the 2025-11-25 core Tasks experimental
  methods or bundle a Python receiver for the 2026-07-28 Tasks extension
  (`io.modelcontextprotocol/tasks`, whose reference package is TypeScript-only);
- existing MSMCP behavior remains method-not-found with no Tasks capability
  advertised (`tests/test_mcp_tasks_readiness.py`).

## Decision

**DEFER — UPSTREAM BLOCKER.** Do not implement a proprietary imitation of MCP
Tasks. Recheck on each `mcp` upgrade: revisit only when core request dispatch
advertises `tasks/*` or an official Python Tasks extension package is
installable/importable; otherwise retain `check_search_status`/`cancel_search`
and the documented readiness check.
