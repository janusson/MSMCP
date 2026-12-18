"""Hermetic checks for the MCP Registry manifest and distribution metadata."""

from __future__ import annotations

import importlib.metadata
import json
import re
import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SERVER_NAME = "io.github.janusson/msmcp"
CURRENT_SCHEMA = (
    "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json"
)
REPOSITORY_ID = "1327095941"


def _manifest() -> dict[str, Any]:
    payload = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))
    assert isinstance(payload, dict)
    return payload


def _pyproject() -> dict[str, Any]:
    payload = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert isinstance(payload, dict)
    return payload


def _has_mcp_name(text: str, server_name: str) -> bool:
    return (
        re.search(
            r"mcp-name:\s*" + re.escape(server_name) + r"(?=$|\s|<|-->)",
            text,
        )
        is not None
    )


def test_registry_manifest_matches_package_identity() -> None:
    manifest = _manifest()
    bundle = _pyproject()
    project = bundle["project"]
    assert manifest["$schema"] == CURRENT_SCHEMA
    assert manifest["name"] == SERVER_NAME
    assert manifest["title"] == "MSMCP"
    assert 1 <= len(manifest["description"]) <= 100
    assert manifest["version"] == project["version"]
    assert manifest["version"] == importlib.metadata.version("msmcp")
    assert manifest["repository"] == {
        "url": project["urls"]["Repository"],
        "source": "github",
        "id": REPOSITORY_ID,
    }
    assert manifest["websiteUrl"] == project["urls"]["Homepage"]
    compact = json.dumps(manifest, separators=(",", ":"), ensure_ascii=False)
    assert len(compact.encode("utf-8")) <= 131_072


def test_registry_package_declares_stdio_pypi_distribution() -> None:
    manifest = _manifest()
    packages = manifest["packages"]
    assert len(packages) == 1
    package = packages[0]
    assert package["registryType"] == "pypi"
    assert package["registryBaseUrl"] == "https://pypi.org"
    assert package["identifier"] == "msmcp"
    assert package["version"] == manifest["version"]
    assert package["runtimeHint"] == "uvx"
    assert package["transport"] == {"type": "stdio"}
    assert "fileSha256" not in package
    env_names = [item["name"] for item in package["environmentVariables"]]
    assert env_names == ["MSMCP_ALLOWED_ROOT"]
    env = package["environmentVariables"][0]
    assert env["isRequired"] is False
    assert env["format"] == "string"
    assert all(
        len(value.encode("utf-8")) <= 4096
        for item in package.values()
        for value in [str(item)]
    )


def test_readme_carries_registry_ownership_token() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert _has_mcp_name(readme, SERVER_NAME)
    assert not _has_mcp_name(f"mcp-name: {SERVER_NAME}.", SERVER_NAME)
    assert not _has_mcp_name(f"mcp-name: {SERVER_NAME}_extra", SERVER_NAME)


def test_readme_is_declared_as_package_metadata() -> None:
    bundle = _pyproject()
    assert bundle["project"]["readme"] == "README.md"


def test_console_script_points_at_real_server_main() -> None:
    scripts = _pyproject()["project"]["scripts"]
    assert scripts == {"msmcp": "msmcp.server:main"}
    entry_points = [
        entry
        for entry in importlib.metadata.entry_points(group="console_scripts")
        if entry.name == "msmcp"
    ]
    assert len(entry_points) == 1
    assert entry_points[0].value == "msmcp.server:main"
    assert callable(entry_points[0].load())


def test_package_metadata_declares_mit_licence() -> None:
    bundle = _pyproject()
    assert bundle["project"]["license"] == "MIT"
    assert "LICENSE" in bundle["project"]["license-files"]
    assert (ROOT / "LICENSE").is_file()
    assert "MIT License" in (ROOT / "LICENSE").read_text(encoding="utf-8")


def test_dockerfile_declares_hardened_non_root_runtime() -> None:
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert re.search(r"^FROM \S+@sha256:[0-9a-f]{64}$", text, re.MULTILINE)
    assert "RUN uv sync --frozen --no-dev" in text
    assert "chmod -R a-w /app" in text
    assert "USER 10001:10001" in text
    assert not re.search(r"^USER\s+(?:root|0)(?::|$)", text, re.MULTILINE)
    assert 'ENTRYPOINT ["/app/.venv/bin/msmcp"]' in text
    assert '"uv", "run"' not in text
    assert "UV_NO_SYNC=1" in text
    assert "MSMCP_ALLOWED_ROOT=/data" in text


def test_container_qualification_script_covers_hardened_runtime() -> None:
    text = (ROOT / "validation" / "container_qualification.py").read_text(
        encoding="utf-8"
    )
    for flag in ("--read-only", "--network", "none", "--cap-drop", "ALL"):
        assert flag in text
    assert "no-new-privileges" in text
