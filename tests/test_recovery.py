"""Recovery guidance and MCP-boundary error translation."""

from __future__ import annotations

import os
import sys
import textwrap

import pytest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError

from msmcp.errors import (
    MissingDependencyError,
    MissingImagingDependencyError,
    MissingNumpressDependencyError,
    MsmcpError,
)
from msmcp.recovery import recovery_message
from msmcp.server import MSMCPServer, mcp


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

    with pytest.raises(ToolError) as caught:
        await server.call_tool("missing_numpress", {})
    assert type(caught.value) is ToolError
    assert "pynumpress==0.1.5" in str(caught.value)
    assert "secret" not in str(caught.value)
    assert "/private" not in str(caught.value)

    with pytest.raises(ToolError) as caught_base:
        await server.call_tool("base_domain_error", {})
    assert type(caught_base.value) is ToolError
    assert "Check the input" in str(caught_base.value)
    assert "secret" not in str(caught_base.value)


async def test_server_hides_unexpected_failure_diagnostics() -> None:
    server = MSMCPServer("test")

    @server.tool()
    def crash() -> str:
        """Raise an unexpected error."""
        raise RuntimeError("secret /private/run.mzML")

    with pytest.raises(UnexpectedToolError) as caught:
        await server.call_tool("crash", {})
    assert "Error executing tool crash" in str(caught.value)
    assert "secret" not in str(caught.value)
    assert "/private" not in str(caught.value)


async def test_server_validation_error_uses_schema_guidance() -> None:
    with pytest.raises(ToolError) as caught:
        await mcp.call_tool(
            "load_mzml_summary", {"file_path": "x.mzML", "max_spectra": 0}
        )
    assert str(caught.value) == (
        "Check the tool's input schema and correct the arguments."
    )
    assert "max_spectra" not in str(caught.value)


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
        missing_text = _text(missing)
        assert "pynumpress==0.1.5" in missing_text
        assert "secret" not in missing_text
        assert "/private" not in missing_text

        crash = await session.call_tool("unexpected_failure", {})
        assert crash.is_error
        crash_text = _text(crash)
        assert "Error executing tool unexpected_failure" in crash_text
        assert "secret" not in crash_text
        assert "/private" not in crash_text
