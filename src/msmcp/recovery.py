"""Client recovery messages that never interpolate exception diagnostics."""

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

_DEFAULT_DOMAIN_RECOVERY = (
    "The request could not be completed as stated. Check the input and retry; "
    "see the server log if it persists."
)

_RECOVERY: dict[type[BaseException], str] = {
    PathEscapeError: "Choose a file inside the configured allowed root.",
    InaccessiblePathError: "Check the file exists and is readable inside the allowed root.",
    FileSizeExceededError: "Choose a smaller input within the configured file size limit.",
    SpectrumCountExceededError: "Choose a smaller spectrum range or a lower scan index.",
    SpectrumIndexError: "Choose a populated spectrum index using list_spectra.",
    UnsupportedSearchMSLevelError: (
        "Choose an MS2 spectrum using list_spectra with ms_level=2."
    ),
    EmptySpectrumError: "Choose a populated scan using list_spectra with min_peaks=1.",
    EmbeddingBackendUnavailable: (
        "The selected embedding backend is unavailable. Install its optional ML "
        "dependencies and configure a local checkpoint (MSMCP_DREAMS_CKPT or "
        "MSMCP_LSM_MS2_CKPT) for offline inference, or choose classical scoring "
        "which is fully offline."
    ),
    MalformedFileError: "Check the input format and re-export the file before retrying.",
    UnsupportedFormatError: (
        "Use a supported format. For vendor acquisition files, export to mzML "
        "with a tool such as ProteoWizard MSConvert."
    ),
    MissingImagingDependencyError: (
        "Reading imzML requires the optional imaging extra. Install it with "
        "`uv sync --extra imaging` or `pip install 'msmcp[imaging]'`, then "
        "restart the server."
    ),
    MissingNumpressDependencyError: (
        "Reading MS-Numpress arrays requires the qualified pynumpress==0.1.5 "
        "decoder. Install it with `uv sync --extra numpress` or "
        "`pip install 'msmcp[numpress]'`, then restart the server."
    ),
    MissingDependencyError: (
        "Install the optional dependency for the requested format, then "
        "restart the server."
    ),
    UnknownReferenceError: "Load the spectrum again and use the returned reference.",
    ExpiredReferenceError: "Load the spectrum again and use the new reference.",
    ReferenceKindError: "Use a spectrum reference returned by load_spectrum.",
    ReferencePayloadError: (
        "Create a new spectrum reference with load_spectrum; the reference does "
        "not hold a usable payload."
    ),
    StoreLimitError: "Free unused references with release_reference before retrying.",
}


def recovery_message(exc: BaseException) -> str | None:
    """Return guidance only for recognized failure types."""
    message = _RECOVERY.get(type(exc))
    if message is not None:
        return message
    if isinstance(exc, MsmcpError):
        return _DEFAULT_DOMAIN_RECOVERY
    return None
