"""Validate ``server.json`` against the authoritative MCP Registry schema.

This is an opt-in release/registry check, not part of server startup or the
offline test suite.  It fetches the schema URL declared in the manifest unless
``--schema-file`` supplies an already downloaded copy, and optionally checks the
public registry's ``/v0/validate`` endpoint (which does not replace the
publish-time PyPI ownership check).

Run from the repository root::

    uv run --no-sync python validation/registry_manifest.py
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import re
import urllib.request
from pathlib import Path
from typing import Any

CURRENT_SCHEMA_URL = (
    "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json"
)
OFFICIAL_VALIDATE_URL = "https://registry.modelcontextprotocol.io/v0/validate"


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _has_mcp_name(text: str, server_name: str) -> bool:
    return (
        re.search(
            r"mcp-name:\s*" + re.escape(server_name) + r"(?=$|\s|<|-->)",
            text,
        )
        is not None
    )


def _load_schema(manifest: dict[str, Any], schema_file: Path | None) -> tuple[Any, str]:
    schema_url = manifest.get("$schema")
    if schema_url != CURRENT_SCHEMA_URL:
        raise ValueError(
            f"manifest $schema is {schema_url!r}; expected the current schema "
            f"{CURRENT_SCHEMA_URL!r}"
        )
    if schema_file is not None:
        raw = schema_file.read_bytes()
        source = str(schema_file)
    else:
        request = urllib.request.Request(
            schema_url, headers={"User-Agent": "msmcp-registry-validator"}
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read()
        source = schema_url
    schema = json.loads(raw.decode("utf-8"))
    if schema.get("$id") != CURRENT_SCHEMA_URL:
        raise ValueError(
            f"schema from {source} has unexpected $id {schema.get('$id')!r}"
        )
    return schema, hashlib.sha256(raw).hexdigest()


def _official_validate(manifest: dict[str, Any]) -> dict[str, Any]:
    request = urllib.request.Request(
        OFFICIAL_VALIDATE_URL,
        data=json.dumps(manifest).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "User-Agent": "msmcp-registry-validator",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        payload = json.loads(response.read().decode("utf-8"))
    return payload if isinstance(payload, dict) else {"raw": payload}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", nargs="?", default="server.json", type=Path)
    parser.add_argument("--schema-file", type=Path, default=None)
    parser.add_argument("--official-validate", action="store_true")
    args = parser.parse_args()

    manifest = _read_json(args.manifest)
    if not isinstance(manifest, dict):
        raise SystemExit("server.json must contain a JSON object")
    schema, schema_sha256 = _load_schema(manifest, args.schema_file)

    jsonschema = importlib.import_module("jsonschema")
    validator_class = jsonschema.validators.validator_for(schema)
    validator = validator_class(schema)
    errors = sorted(
        validator.iter_errors(manifest), key=lambda error: list(error.absolute_path)
    )
    error_messages = [
        {"path": list(error.absolute_path), "message": error.message}
        for error in errors
    ]

    readme_path = args.manifest.parent / "README.md"
    readme = readme_path.read_text(encoding="utf-8") if readme_path.is_file() else ""
    ownership_token_present = _has_mcp_name(readme, str(manifest.get("name", "")))

    result: dict[str, Any] = {
        "manifest": str(args.manifest),
        "schema_url": CURRENT_SCHEMA_URL,
        "schema_sha256": schema_sha256,
        "schema_valid": not errors,
        "schema_errors": error_messages,
        "readme_ownership_token_present": ownership_token_present,
    }
    if args.official_validate:
        result["official_validate"] = _official_validate(manifest)
    print(json.dumps(result, indent=2, sort_keys=True))
    if errors or not ownership_token_present:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
