"""Machine-readable MCP tool error contract.

Every failed tool call returns a :class:`~mcp_types.CallToolResult` with
``isError=True`` and a stable structured payload::

    {
      "error": {
        "code": "INVALID_ARGUMENT",
        "category": "invalid_request",
        "message": "Human-readable, input-free explanation.",
        "field_paths": ["max_spectra"],
        "recovery": "Actionable next step."
      }
    }

The contract deliberately omits raw caller values, filesystem paths,
tracebacks and implementation exception text.  Domain outcomes that are
scientifically valid negatives (for example ``validate_precursor`` returning
``VALIDATION REJECTED`` or ``assess_acquisition_comparability`` returning an
``insufficient_evidence`` status) are *not* errors and never pass through this
module; only invalid requests, execution failures and unsupported operations do.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal

from mcp_types import CallToolResult, TextContent
from pydantic import ValidationError

from msmcp.errors import (
    EmptySpectrumError,
    InaccessiblePathError,
    MalformedFileError,
    MissingDependencyError,
    MissingImagingDependencyError,
    MissingNumpressDependencyError,
    MsmcpError,
    SpectrumIndexError,
    UnsupportedFormatError,
    UnsupportedSearchMSLevelError,
)
from msmcp.models.backends import EmbeddingBackendUnavailable
from msmcp.security import (
    FileSizeExceededError,
    PathEscapeError,
    SpectrumCountExceededError,
)
from msmcp.state.pointers import (
    ExpiredReferenceError,
    ReferenceKindError,
    ReferencePayloadError,
    StoreLimitError,
    UnknownReferenceError,
)

ErrorCategory = Literal["invalid_request", "execution_failure", "unsupported_operation"]


class ErrorCode(StrEnum):
    """Stable public error codes for failed tool calls."""

    INVALID_ARGUMENT = "INVALID_ARGUMENT"
    UNKNOWN_ARGUMENT = "UNKNOWN_ARGUMENT"
    CONFLICTING_ARGUMENTS = "CONFLICTING_ARGUMENTS"
    INVALID_PEAK = "INVALID_PEAK"
    INVALID_ADDUCT = "INVALID_ADDUCT"
    INVALID_FORMULA = "INVALID_FORMULA"
    INVALID_SMILES = "INVALID_SMILES"
    UNKNOWN_TOOL = "UNKNOWN_TOOL"
    PATH_OUT_OF_ROOT = "PATH_OUT_OF_ROOT"
    FILE_INACCESSIBLE = "FILE_INACCESSIBLE"
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    SPECTRUM_LIMIT_EXCEEDED = "SPECTRUM_LIMIT_EXCEEDED"
    SPECTRUM_INDEX_OUT_OF_RANGE = "SPECTRUM_INDEX_OUT_OF_RANGE"
    UNSUPPORTED_MS_LEVEL = "UNSUPPORTED_MS_LEVEL"
    EMPTY_SPECTRUM = "EMPTY_SPECTRUM"
    MALFORMED_FILE = "MALFORMED_FILE"
    UNSUPPORTED_FORMAT = "UNSUPPORTED_FORMAT"
    MISSING_DEPENDENCY = "MISSING_DEPENDENCY"
    BACKEND_UNAVAILABLE = "BACKEND_UNAVAILABLE"
    EMBEDDING_FAILED = "EMBEDDING_FAILED"
    REFERENCE_INVALID = "REFERENCE_INVALID"
    REFERENCE_EXPIRED = "REFERENCE_EXPIRED"
    REFERENCE_KIND_MISMATCH = "REFERENCE_KIND_MISMATCH"
    REFERENCE_PAYLOAD_INVALID = "REFERENCE_PAYLOAD_INVALID"
    REFERENCE_STORE_LIMIT = "REFERENCE_STORE_LIMIT"
    EXECUTION_FAILED = "EXECUTION_FAILED"
    INTERNAL_ERROR = "INTERNAL_ERROR"


@dataclass(frozen=True, slots=True)
class ToolErrorInfo:
    """A safe, serialisable error description."""

    code: ErrorCode
    message: str
    recovery: str
    category: ErrorCategory = "invalid_request"
    field_paths: tuple[str, ...] = ()

    def to_payload(self) -> dict[str, Any]:
        error: dict[str, Any] = {
            "code": self.code.value,
            "category": self.category,
            "message": self.message,
            "recovery": self.recovery,
        }
        if self.field_paths:
            error["field_paths"] = list(self.field_paths)
        return {"error": error}

    def render_text(self) -> str:
        lines = [f"Error [{self.code.value}]: {self.message}"]
        if self.field_paths:
            lines.append("Field(s): " + ", ".join(self.field_paths))
        lines.append(f"Recovery: {self.recovery}")
        return "\n".join(lines)


class ProtocolError(MsmcpError):
    """A tool-level error with a stable public code and safe client guidance."""

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        *,
        recovery: str,
        category: ErrorCategory = "invalid_request",
        field_paths: Sequence[str] = (),
    ) -> None:
        super().__init__(message)
        self.info = ToolErrorInfo(
            code=code,
            message=message,
            recovery=recovery,
            category=category,
            field_paths=tuple(field_paths),
        )


def sanitize_field_path(parts: Iterable[str | int]) -> str:
    """Render a Pydantic-style location as a safe, single-line field path.

    Only identifier-like names and numeric indices are kept verbatim.  Any
    other character is replaced so an attacker-supplied unknown argument key
    cannot inject newlines or Markdown into the error message.
    """
    rendered = ""
    for part in parts:
        if isinstance(part, int):
            rendered += f"[{part}]"
            continue
        cleaned = re.sub(r"[^A-Za-z0-9_-]", "?", str(part))[:64] or "<field>"
        if rendered:
            rendered += f".{cleaned}"
        else:
            rendered = cleaned
    return rendered or "<arguments>"


def _clean_message(message: str, limit: int = 300) -> str:
    """Strip control characters/newlines and bound length."""
    cleaned = " ".join(str(message).replace("\r", " ").replace("\n", " ").split())
    return cleaned[:limit]


def _base_field(field: str | None) -> str:
    if not field:
        return ""
    return re.split(r"[.\[]", field, maxsplit=1)[0]


def recovery_for_field(field: str | None) -> str:
    base = _base_field(field)
    if base in {"query_peaks", "reference_peaks"}:
        return (
            "Provide peaks as [[m/z, intensity], ...] with exactly two finite "
            "numbers per peak: m/z > 0 and intensity >= 0."
        )
    if base == "job_id":
        return (
            "Use the 32-character lowercase hexadecimal job ID returned by "
            "search_library."
        )
    if base == "reference":
        return (
            "Use a live reference string of the form 'ptr:<kind>:<id>' returned "
            "by a tool; reload with load_spectrum if it expired."
        )
    if base == "adduct_string":
        return (
            "Use one of the supported canonical adduct strings listed in the "
            "tool description (for example '[M+H]+' or '[M-H]-')."
        )
    if base == "identifier":
        return (
            "Provide a chemical formula such as 'C6H12O6' (or, with "
            "is_smiles=True and RDKit installed, a SMILES string)."
        )
    if base in {"file_path", "experimental_file", "database_file"}:
        return (
            "Provide a path to an existing readable file inside "
            "MSMCP_ALLOWED_ROOT; check the path and permissions."
        )
    return "Correct the listed field(s) to match the tool's input schema and retry."


# ---------------------------------------------------------------------------
# Exception -> safe error information
# ---------------------------------------------------------------------------
_RECOVERY_PATH_ESCAPE = "Choose a file inside the configured allowed root."
_RECOVERY_INACCESSIBLE = (
    "Check the file exists and is readable inside the allowed root."
)
_RECOVERY_TOO_LARGE = "Choose a smaller input within the configured file size limit."
_RECOVERY_SPECTRUM_COUNT = "Choose a smaller spectrum range or a lower scan index."
_RECOVERY_SPECTRUM_INDEX = "Choose a populated spectrum index using list_spectra."
_RECOVERY_UNSUPPORTED_MS = "Choose an MS2 spectrum using list_spectra with ms_level=2."
_RECOVERY_EMPTY = "Choose a populated scan using list_spectra with min_peaks=1."
_RECOVERY_MALFORMED = "Check the input format and re-export the file before retrying."
_RECOVERY_UNSUPPORTED_FORMAT = (
    "Use a supported format. For vendor acquisition files, export to mzML "
    "with a tool such as ProteoWizard MSConvert."
)
_RECOVERY_IMAGING = (
    "Reading imzML requires the optional imaging extra. Install it with "
    "`uv sync --extra imaging` or `pip install 'msmcp[imaging]'`, then "
    "restart the server."
)
_RECOVERY_NUMPRESS = (
    "Reading MS-Numpress arrays requires the qualified pynumpress==0.1.5 "
    "decoder. Install it with `uv sync --extra numpress` or "
    "`pip install 'msmcp[numpress]'`, then restart the server."
)
_RECOVERY_DEPENDENCY = (
    "Install the optional dependency for the requested format, then restart the server."
)
_RECOVERY_BACKEND = (
    "The selected embedding backend is unavailable. Install its optional ML "
    "dependencies and configure a local checkpoint (MSMCP_DREAMS_CKPT or "
    "MSMCP_LSM_MS2_CKPT) for offline inference, or choose classical scoring "
    "which is fully offline."
)
_RECOVERY_REFERENCE_UNKNOWN = "Load the spectrum again and use the returned reference."
_RECOVERY_REFERENCE_EXPIRED = "Load the spectrum again and use the new reference."
_RECOVERY_REFERENCE_KIND = "Use a spectrum reference returned by load_spectrum."
_RECOVERY_REFERENCE_PAYLOAD = (
    "Create a new spectrum reference with load_spectrum; the reference does "
    "not hold a usable payload."
)
_RECOVERY_STORE_LIMIT = "Free unused references with release_reference before retrying."
_RECOVERY_DOMAIN = (
    "The request could not be completed as stated. Check the input and retry; "
    "see the server log if it persists."
)
_RECOVERY_INTERNAL = (
    "The tool failed with an internal error; no partial result was returned. "
    "Check the server log for diagnostics."
)

# Tool-name -> unambiguous path argument for domain path errors.
_TOOL_PATH_FIELD: dict[str, str] = {
    "load_mzml_summary": "file_path",
    "list_spectra": "file_path",
    "describe_spectra": "file_path",
    "load_spectrum": "file_path",
    "extract_chromatograms": "file_path",
    "generate_qc_summary": "file_path",
}
_TOOL_REFERENCE_FIELD: dict[str, str] = {
    "summarise_reference": "reference",
    "release_reference": "reference",
}


def _info_for_known_exception(
    exc: BaseException,
    tool_name: str | None,
) -> ToolErrorInfo | None:
    if isinstance(exc, ProtocolError):
        return exc.info
    if isinstance(exc, PathEscapeError):
        field = _TOOL_PATH_FIELD.get(tool_name or "")
        return ToolErrorInfo(
            code=ErrorCode.PATH_OUT_OF_ROOT,
            category="invalid_request",
            message="The requested path resolves outside the configured allowed root.",
            recovery=_RECOVERY_PATH_ESCAPE,
            field_paths=(field,) if field else (),
        )
    if isinstance(exc, InaccessiblePathError):
        field = _TOOL_PATH_FIELD.get(tool_name or "")
        return ToolErrorInfo(
            code=ErrorCode.FILE_INACCESSIBLE,
            category="invalid_request",
            message=(
                "The requested file does not exist, is not a regular file, or "
                "cannot be read."
            ),
            recovery=_RECOVERY_INACCESSIBLE,
            field_paths=(field,) if field else (),
        )
    if isinstance(exc, FileSizeExceededError):
        field = _TOOL_PATH_FIELD.get(tool_name or "")
        return ToolErrorInfo(
            code=ErrorCode.FILE_TOO_LARGE,
            category="invalid_request",
            message="The input exceeds the configured file-size limit.",
            recovery=_RECOVERY_TOO_LARGE,
            field_paths=(field,) if field else (),
        )
    if isinstance(exc, SpectrumCountExceededError):
        return ToolErrorInfo(
            code=ErrorCode.SPECTRUM_LIMIT_EXCEEDED,
            category="invalid_request",
            message="The requested spectrum range exceeds the configured request limit.",
            recovery=_RECOVERY_SPECTRUM_COUNT,
        )
    if isinstance(exc, SpectrumIndexError):
        return ToolErrorInfo(
            code=ErrorCode.SPECTRUM_INDEX_OUT_OF_RANGE,
            category="invalid_request",
            message="The requested spectrum index is out of range for this file.",
            recovery=_RECOVERY_SPECTRUM_INDEX,
            field_paths=(
                "spectrum_indices"
                if tool_name == "describe_spectra"
                else "spectrum_index",
            ),
        )
    if isinstance(exc, UnsupportedSearchMSLevelError):
        return ToolErrorInfo(
            code=ErrorCode.UNSUPPORTED_MS_LEVEL,
            category="invalid_request",
            message="Library search requires an MS2 query spectrum.",
            recovery=_RECOVERY_UNSUPPORTED_MS,
        )
    if isinstance(exc, EmptySpectrumError):
        return ToolErrorInfo(
            code=ErrorCode.EMPTY_SPECTRUM,
            category="invalid_request",
            message="The requested spectrum contains no peaks.",
            recovery=_RECOVERY_EMPTY,
        )
    if isinstance(exc, MalformedFileError):
        return ToolErrorInfo(
            code=ErrorCode.MALFORMED_FILE,
            category="execution_failure",
            message="The input file could not be parsed as the declared format.",
            recovery=_RECOVERY_MALFORMED,
        )
    if isinstance(exc, UnsupportedFormatError):
        return ToolErrorInfo(
            code=ErrorCode.UNSUPPORTED_FORMAT,
            category="unsupported_operation",
            message="The input format is not supported by this tool.",
            recovery=_RECOVERY_UNSUPPORTED_FORMAT,
        )
    if isinstance(exc, MissingImagingDependencyError):
        return ToolErrorInfo(
            code=ErrorCode.MISSING_DEPENDENCY,
            category="unsupported_operation",
            message="Reading imzML requires the optional imaging extra.",
            recovery=_RECOVERY_IMAGING,
        )
    if isinstance(exc, MissingNumpressDependencyError):
        return ToolErrorInfo(
            code=ErrorCode.MISSING_DEPENDENCY,
            category="unsupported_operation",
            message=(
                "Reading MS-Numpress arrays requires the qualified pynumpress decoder."
            ),
            recovery=_RECOVERY_NUMPRESS,
        )
    if isinstance(exc, MissingDependencyError):
        return ToolErrorInfo(
            code=ErrorCode.MISSING_DEPENDENCY,
            category="unsupported_operation",
            message="An optional dependency required for this operation is not installed.",
            recovery=_RECOVERY_DEPENDENCY,
        )
    if isinstance(exc, EmbeddingBackendUnavailable):
        return ToolErrorInfo(
            code=ErrorCode.BACKEND_UNAVAILABLE,
            category="unsupported_operation",
            message="The selected embedding backend is not available.",
            recovery=_RECOVERY_BACKEND,
        )
    if isinstance(exc, ExpiredReferenceError):
        field = _TOOL_REFERENCE_FIELD.get(tool_name or "")
        return ToolErrorInfo(
            code=ErrorCode.REFERENCE_EXPIRED,
            category="invalid_request",
            message="The supplied reference has expired.",
            recovery=_RECOVERY_REFERENCE_EXPIRED,
            field_paths=(field,) if field else (),
        )
    if isinstance(exc, ReferenceKindError):
        field = _TOOL_REFERENCE_FIELD.get(tool_name or "")
        return ToolErrorInfo(
            code=ErrorCode.REFERENCE_KIND_MISMATCH,
            category="invalid_request",
            message=(
                "The supplied reference holds a different kind of data than "
                "this operation requires."
            ),
            recovery=_RECOVERY_REFERENCE_KIND,
            field_paths=(field,) if field else (),
        )
    if isinstance(exc, UnknownReferenceError):
        field = _TOOL_REFERENCE_FIELD.get(tool_name or "")
        return ToolErrorInfo(
            code=ErrorCode.REFERENCE_INVALID,
            category="invalid_request",
            message=(
                "The supplied reference is not valid or is not known to this "
                "server process."
            ),
            recovery=_RECOVERY_REFERENCE_UNKNOWN,
            field_paths=(field,) if field else (),
        )
    if isinstance(exc, ReferencePayloadError):
        field = _TOOL_REFERENCE_FIELD.get(tool_name or "")
        return ToolErrorInfo(
            code=ErrorCode.REFERENCE_PAYLOAD_INVALID,
            category="execution_failure",
            message="The referenced data is not usable for this operation.",
            recovery=_RECOVERY_REFERENCE_PAYLOAD,
            field_paths=(field,) if field else (),
        )
    if isinstance(exc, StoreLimitError):
        return ToolErrorInfo(
            code=ErrorCode.REFERENCE_STORE_LIMIT,
            category="execution_failure",
            message="The server-side reference store has reached its configured limit.",
            recovery=_RECOVERY_STORE_LIMIT,
        )
    if isinstance(exc, MsmcpError):
        return ToolErrorInfo(
            code=ErrorCode.EXECUTION_FAILED,
            category="execution_failure",
            message="The request could not be completed as stated.",
            recovery=_RECOVERY_DOMAIN,
        )
    return None


def _issue_code(field: str, message: str, etype: str) -> ErrorCode:
    if etype == "extra_forbidden":
        return ErrorCode.UNKNOWN_ARGUMENT
    if etype == "value_error" and (
        "exactly one of" in message or "cannot be combined" in message
    ):
        return ErrorCode.CONFLICTING_ARGUMENTS
    base = _base_field(field)
    if base in {"query_peaks", "reference_peaks"}:
        return ErrorCode.INVALID_PEAK
    if base == "adduct_string":
        return ErrorCode.INVALID_ADDUCT
    return ErrorCode.INVALID_ARGUMENT


def info_for_validation_error(exc: ValidationError) -> ToolErrorInfo:
    """Convert a Pydantic validation error into a safe structured error."""
    issues: list[str] = []
    fields: list[str] = []
    first_code: ErrorCode | None = None
    first_recovery: str | None = None
    for error in exc.errors():
        loc = tuple(error.get("loc", ()))
        field = sanitize_field_path(loc) if loc else ""
        etype = str(error.get("type", ""))
        raw_msg = str(error.get("msg", ""))
        ctx = error.get("ctx") or {}
        nested = ctx.get("error") if isinstance(ctx, dict) else None
        if isinstance(nested, ProtocolError):
            info = nested.info
            if first_code is None:
                first_code = info.code
                first_recovery = info.recovery
            if field:
                fields.append(field)
            issues.append(f"{field}: {info.message}" if field else info.message)
            continue
        message = _clean_message(raw_msg) or "Invalid argument value."
        if message.startswith("Value error, "):
            message = message[len("Value error, ") :]
        if etype == "missing":
            message = "Required argument is missing."
        code = _issue_code(field, message, etype)
        if not field and code is ErrorCode.CONFLICTING_ARGUMENTS:
            for name in re.findall(
                r"\b(?:query_peaks|query_reference|reference_peaks|"
                r"reference_reference|experimental_file|spectrum_reference)\b",
                message,
            ):
                if name not in fields:
                    fields.append(name)
        if first_code is None:
            first_code = code
            if code is ErrorCode.CONFLICTING_ARGUMENTS:
                first_recovery = (
                    "Provide exactly one source for each mutually exclusive input "
                    "pair and retry."
                )
            else:
                first_recovery = recovery_for_field(field)
        if field:
            fields.append(field)
        issues.append(f"{field}: {message}" if field else message)
    summary = issues[0] if len(issues) == 1 else "Invalid or missing arguments."
    return ToolErrorInfo(
        code=first_code or ErrorCode.INVALID_ARGUMENT,
        category="invalid_request",
        message=summary,
        recovery=first_recovery or recovery_for_field(fields[0] if fields else None),
        field_paths=tuple(dict.fromkeys(fields)),
    )


def info_for_exception(
    exc: BaseException,
    tool_name: str | None = None,
) -> ToolErrorInfo:
    """Translate any tool failure into the stable public error contract."""
    cause = getattr(exc, "__cause__", None)
    if isinstance(cause, ValidationError):
        return info_for_validation_error(cause)
    for candidate in (cause, exc):
        if isinstance(candidate, BaseException):
            info = _info_for_known_exception(candidate, tool_name)
            if info is not None:
                return info
    text = _clean_message(str(exc))
    if text.startswith("Unknown tool"):
        return ToolErrorInfo(
            code=ErrorCode.UNKNOWN_TOOL,
            category="invalid_request",
            message="The requested tool is not available.",
            recovery="Call tools/list to see the available tool names.",
        )
    return ToolErrorInfo(
        code=ErrorCode.INTERNAL_ERROR,
        category="execution_failure",
        message="The tool failed with an internal error.",
        recovery=_RECOVERY_INTERNAL,
    )


def error_result(info: ToolErrorInfo) -> CallToolResult:
    """Build the MCP ``CallToolResult`` for a failed tool call."""
    return CallToolResult(
        content=[TextContent(type="text", text=info.render_text())],
        structured_content=info.to_payload(),
        is_error=True,
    )


def error_info_payload(
    code: ErrorCode,
    message: str,
    *,
    recovery: str,
    category: ErrorCategory = "invalid_request",
    field_paths: Sequence[str] = (),
) -> ToolErrorInfo:
    """Convenience constructor for one-off error info records."""
    return ToolErrorInfo(
        code=code,
        message=message,
        recovery=recovery,
        category=category,
        field_paths=tuple(field_paths),
    )
