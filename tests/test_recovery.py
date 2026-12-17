"""Recovery guidance and MCP-boundary error translation."""

from __future__ import annotations

import os
import sys
import textwrap

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.types import CallToolResult

from msmcp.errors import (
    MissingDependencyError,
    MissingImagingDependencyError,
    MissingNumpressDependencyError,
    MsmcpError,
)
from msmcp.recovery import recovery_message
from msmcp.server import MSMCPServer, mcp


def _result(value: object) -> CallToolResult:
    assert isinstance(value, CallToolResult)
    return value


def _text(result: object) -> str:
    content = getattr(result, "content", [])
    return "\n".join(
        getattr(item, "text", "")
        for item in content
        if getattr(item, "type", "") == "text"
    )


def test_missing_dependency_guidance_distinguishes_imaging_and_numpress() -> None:
    imaging = recovery_message(
        MissingImagingDependencyError("secret /private/run.imzML")
    )
    numpress = recovery_message(
        MissingNumpressDependencyError("secret /private/run.mzML")
    )
    generic = recovery_message(MissingDependencyError("secret /private/run.mzML"))

    assert imaging is not None
    assert "imaging extra" in imaging
    assert "uv sync --extra imaging" in imaging
    assert "pynumpress" not in imaging
    assert numpress is not None
    assert "pynumpress==0.1.5" in numpress
    assert "numpress" in numpress
    assert "uv sync --extra numpress" in numpress
    assert "imaging extra" not in numpress
    assert generic is not None
    assert "imaging extra" not in generic
    assert "pynumpress" not in generic
    for guidance in (imaging, numpress, generic):
        assert "secret" not in guidance
        assert "/private" not in guidance


def test_untyped_domain_error_gets_generic_recovery_guidance() -> None:
    message = recovery_message(MsmcpError("secret /private/run.mzML"))
    assert message is not None
    assert "Check the input" in message
    assert "server log" in message
    assert "secret" not in message
    assert recovery_message(RuntimeError("boom")) is None


async def test_server_translates_domain_errors_without_diagnostics() -> None:
    server = MSMCPServer("test")

    @server.tool()
    def missing_numpress() -> str:
        """Raise a missing Numpress dependency."""
        raise MissingNumpressDependencyError("secret /private/run.mzML")

    @server.tool()
    def base_domain_error() -> str:
        """Raise a bare domain error."""
        raise MsmcpError("secret /private/run.mzML")

    missing = _result(await server.call_tool("missing_numpress", {}))
    assert missing.is_error is True
    assert isinstance(missing.structured_content, dict)
    error = missing.structured_content["error"]
    assert error["code"] == "MISSING_DEPENDENCY"
    assert error["category"] == "unsupported_operation"
    assert "pynumpress==0.1.5" in error["recovery"]
    text = _text(missing)
    assert "pynumpress==0.1.5" in text
    assert "secret" not in text
    assert "/private" not in text

    base = _result(await server.call_tool("base_domain_error", {}))
    assert base.is_error is True
    assert isinstance(base.structured_content, dict)
    base_error = base.structured_content["error"]
    assert base_error["code"] == "EXECUTION_FAILED"
    assert "Check the input" in base_error["recovery"]
    assert "secret" not in _text(base)


async def test_server_hides_unexpected_failure_diagnostics() -> None:
    server = MSMCPServer("test")

    @server.tool()
    def crash() -> str:
        """Raise an unexpected error."""
        raise RuntimeError("secret /private/run.mzML")

    result = _result(await server.call_tool("crash", {}))
    assert result.is_error is True
    assert isinstance(result.structured_content, dict)
    error = result.structured_content["error"]
    assert error["code"] == "INTERNAL_ERROR"
    assert error["category"] == "execution_failure"
    text = _text(result)
    assert "internal error" in text.lower()
    assert "secret" not in text
    assert "/private" not in text


async def test_server_validation_error_uses_schema_guidance() -> None:
    result = _result(
        await mcp.call_tool(
            "load_mzml_summary", {"file_path": "x.mzML", "max_spectra": 0}
        )
    )
    assert result.is_error is True
    assert isinstance(result.structured_content, dict)
    error = result.structured_content["error"]
    assert error["code"] == "INVALID_ARGUMENT"
    assert error["field_paths"] == ["max_spectra"]
    assert "greater than or equal to 1" in error["message"]
    assert error["recovery"]


async def test_server_rejects_unknown_arguments() -> None:
    result = _result(
        await mcp.call_tool("load_mzml_summary", {"file_path": "x.mzML", "bogus": 1})
    )
    assert result.is_error is True
    assert isinstance(result.structured_content, dict)
    error = result.structured_content["error"]
    assert error["code"] == "UNKNOWN_ARGUMENT"
    assert error["field_paths"] == ["bogus"]
    assert "bogus" in _text(result)


async def test_stdio_boundary_guidance_and_error_hiding() -> None:
    script = textwrap.dedent(
        """
        from msmcp.errors import MissingNumpressDependencyError
        from msmcp.server import MSMCPServer

        server = MSMCPServer("msmcp-boundary-test")

        @server.tool()
        def missing_numpress() -> str:
            '''Raise a missing Numpress dependency.'''
            raise MissingNumpressDependencyError("secret /private/run.mzML")

        @server.tool()
        def unexpected_failure() -> str:
            '''Raise an unexpected error.'''
            raise RuntimeError("secret /private/run.mzML")

        server.run(transport="stdio")
        """
    )
    params = StdioServerParameters(
        command=sys.executable,
        args=["-c", script],
        env={
            **os.environ,
            "MSMCP_EMBEDDING_BACKEND": "mock",
            "MSMCP_ALLOWED_ROOT": os.getcwd(),
        },
    )
    async with (
        stdio_client(params) as (read, write),
        ClientSession(read, write, read_timeout_seconds=30) as session,
    ):
        await session.initialize()
        missing = await session.call_tool("missing_numpress", {})
        assert missing.is_error
        assert missing.structured_content["error"]["code"] == "MISSING_DEPENDENCY"
        missing_text = _text(missing)
        assert "pynumpress==0.1.5" in missing_text
        assert "secret" not in missing_text
        assert "/private" not in missing_text

        crash = await session.call_tool("unexpected_failure", {})
        assert crash.is_error
        assert crash.structured_content["error"]["code"] == "INTERNAL_ERROR"
        crash_text = _text(crash)
        assert "internal error" in crash_text.lower()
        assert "secret" not in crash_text
        assert "/private" not in crash_text
