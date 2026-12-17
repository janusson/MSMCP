"""Pluggable execution of long-running operations.

The MCP server needs to start work that outlives a single ``tools/call`` and
report on it afterwards.  *How* that work runs is a deployment decision, not
an architectural one, so the server depends only on the :class:`JobExecutor`
interface:

* :class:`~msmcp.execution.executor.LocalAsyncExecutor` - the default, running
  CPU-bound work on worker threads of the server's own event loop with
  in-process job state.
* :class:`~msmcp.execution.sqlite_executor.SqliteJobExecutor` - optional local
  SQLite job records selected by ``MSMCP_JOB_DB``; settled jobs survive restart
  while interrupted work is reported as failed and never claimed as resumed.
* A future process-based, distributed or Prefect-backed executor can implement
  the same three operations (submit / status / cancel) without any tool code
  changing.

Prefect/external infrastructure are deliberately *not* dependencies: the
interface plus the optional stdlib SQLite store cover local durable records.

Statuses use the MCP task vocabulary (:data:`mcp.types.TaskStatus`) so a
snapshot can be rendered into an MCP ``Task`` without translation.
"""

from msmcp.execution.executor import (
    ExecutorError,
    JobExecutor,
    JobHandle,
    JobResult,
    JobStatusSnapshot,
    LocalAsyncExecutor,
    UnknownJobError,
)
from msmcp.execution.sqlite_executor import SqliteJobExecutor

__all__ = [
    "ExecutorError",
    "JobExecutor",
    "JobHandle",
    "JobResult",
    "JobStatusSnapshot",
    "LocalAsyncExecutor",
    "SqliteJobExecutor",
    "UnknownJobError",
]
