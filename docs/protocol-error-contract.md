# MCP tool error contract (v1.1.0)

This document defines the machine-readable error contract introduced for the
`1.1.0` candidate hardening pass. It applies to every exposed MCP tool and is
enforced at the server boundary by `src/msmcp/server.py` and
`src/msmcp/protocol.py`.

## Result shape

A failed tool call returns a `CallToolResult` with `isError: true` and a stable
`structuredContent` object:

```json
{
  "error": {
    "code": "INVALID_ARGUMENT",
    "category": "invalid_request",
    "message": "Human-readable, input-free explanation.",
    "field_paths": ["max_spectra"],
    "recovery": "Actionable next step."
  }
}
```

The text content carries the same information in a compact form:

```text
Error [INVALID_ARGUMENT]: ...
Field(s): max_spectra
Recovery: ...
```

`field_paths` are sanitized: only identifier-like names, hyphens, underscores and
numeric indices are retained; other characters are replaced. Raw caller values,
filesystem paths, tracebacks and implementation exception text are never
included. Server-side diagnostics stay on stderr.

## Categories

| Category | Meaning | Examples |
|---|---|---|
| `invalid_request` | The caller's arguments violate the schema or policy. Correct the request and retry. | `INVALID_ARGUMENT`, `UNKNOWN_ARGUMENT`, `CONFLICTING_ARGUMENTS`, `INVALID_PEAK`, `INVALID_ADDUCT`, `INVALID_FORMULA`, `INVALID_SMILES`, `UNKNOWN_TOOL`, `PATH_OUT_OF_ROOT`, `FILE_INACCESSIBLE`, `FILE_TOO_LARGE`, `SPECTRUM_LIMIT_EXCEEDED`, `SPECTRUM_INDEX_OUT_OF_RANGE`, `UNSUPPORTED_MS_LEVEL`, `EMPTY_SPECTRUM`, `REFERENCE_INVALID`, `REFERENCE_EXPIRED`, `REFERENCE_KIND_MISMATCH` |
| `execution_failure` | The request was valid but the operation could not complete. | `MALFORMED_FILE`, `EMBEDDING_FAILED`, `REFERENCE_PAYLOAD_INVALID`, `REFERENCE_STORE_LIMIT`, `EXECUTION_FAILED`, `INTERNAL_ERROR` |
| `unsupported_operation` | The request names a valid but unsupported format, dependency or backend. | `UNSUPPORTED_FORMAT`, `MISSING_DEPENDENCY`, `BACKEND_UNAVAILABLE` |

## Public error codes

Codes are stable strings (see `ErrorCode` in `src/msmcp/protocol.py`). Existing
codes are not renamed or removed within the 1.1 series; new codes may be added
for new failure modes.

`INVALID_ARGUMENT`, `UNKNOWN_ARGUMENT`, `CONFLICTING_ARGUMENTS`, `INVALID_PEAK`,
`INVALID_ADDUCT`, `INVALID_FORMULA`, `INVALID_SMILES`, `UNKNOWN_TOOL`,
`PATH_OUT_OF_ROOT`, `FILE_INACCESSIBLE`, `FILE_TOO_LARGE`,
`SPECTRUM_LIMIT_EXCEEDED`, `SPECTRUM_INDEX_OUT_OF_RANGE`,
`UNSUPPORTED_MS_LEVEL`, `EMPTY_SPECTRUM`, `MALFORMED_FILE`,
`UNSUPPORTED_FORMAT`, `MISSING_DEPENDENCY`, `BACKEND_UNAVAILABLE`,
`EMBEDDING_FAILED`, `REFERENCE_INVALID`, `REFERENCE_EXPIRED`,
`REFERENCE_KIND_MISMATCH`, `REFERENCE_PAYLOAD_INVALID`,
`REFERENCE_STORE_LIMIT`, `EXECUTION_FAILED`, `INTERNAL_ERROR`.

## Scientific negatives are not protocol errors

A scientifically valid negative finding or an absence of analytical evidence is a
normal successful tool result (`isError: false`), not an error:

- `validate_precursor` returns `VALIDATION REJECTED` for a mass outside the
  declared tolerance.
- `assess_acquisition_comparability` returns `insufficient_evidence` or
  `not_comparable` statuses with explicit reasons.
- `generate_qc_summary` reports unsupported noise-floor applicability, missing
  isolation context and bounded coverage in its report.
- `check_search_status` reports a well-formed but unknown job ID as a
  `Failed (not found)` status because the job state is process-local.
- `release_reference` on an unknown reference is an idempotent no-op.

Malformed job IDs and malformed reference strings are invalid requests and return
the structured error contract; unknown-but-well-formed identifiers remain status
results as documented by each tool.

## Schema/runtime consistency

- Every tool's advertised `inputSchema` declares
  `additionalProperties: false`. The server rejects unknown arguments before
  dispatch with `UNKNOWN_ARGUMENT` and sanitized `field_paths`.
- Advertised constraints are enforced at runtime: peak tuples are exactly two
  finite numbers with `m/z > 0` and intensity `>= 0`, bounded to 100,000 peaks per
  inline side; adduct strings match a canonical bracketed pattern; job IDs match
  `^[0-9a-f]{32}$`; resolvable references match `^ptr:[a-z-]+:[A-Za-z0-9_-]+$`;
  `release_reference` keeps its idempotent free-form input.
- Mutual-exclusion rules (one source per side in `compute_cosine`; one query
  source in `search_library`) remain enforced and report
  `CONFLICTING_ARGUMENTS` with the involved field names.
- Tool annotations are truthful: reference allocation (`load_spectrum`),
  background job creation (`search_library`) and report consumption
  (`check_search_status`) are not read-only; `release_reference` and
  `cancel_search` declare destructive mutation; `compute_cosine` and
  `search_library` declare `openWorldHint: true` because optional embedding
  backends may download model weights when selected.

## SDK extension dependency

The contract uses only public `MCPServer` override points: `list_tools()` adds
`additionalProperties: false`, and `call_tool()` performs pre-dispatch
unknown-argument checks and translates failures. It does not read or mutate
private `_tool_manager` internals. `tests/test_protocol_contract.py` and
`tests/test_tool_schemas.py` fail if the SDK behaviour or the advertised schema
drifts from this contract.
