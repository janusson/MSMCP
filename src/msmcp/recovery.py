"""Client recovery messages that never interpolate exception diagnostics."""

from msmcp.errors import (
    EmptySpectrumError,
    InaccessiblePathError,
    MalformedFileError,
    MissingDependencyError,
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
    StoreLimitError,
    UnknownReferenceError,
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
        "The selected embedding backend is unavailable. "
        "Configure its local dependencies and checkpoint or choose classical scoring."
    ),
    MalformedFileError: "Check the input format and re-export the file before retrying.",
    UnsupportedFormatError: (
        "Use a supported format. For vendor acquisition files, export to mzML "
        "with a tool such as ProteoWizard MSConvert."
    ),
    MissingDependencyError: (
        "Install the optional dependency for the requested format "
        "(the MSMCP imaging extra for imzML), then restart the server."
    ),
    UnknownReferenceError: "Load the spectrum again and use the returned reference.",
    ExpiredReferenceError: "Load the spectrum again and use the new reference.",
    ReferenceKindError: "Use a spectrum reference returned by load_spectrum.",
    StoreLimitError: "Free unused references with release_reference before retrying.",
}


def recovery_message(exc: BaseException) -> str | None:
    """Return guidance only for explicitly recognized failure types."""
    return _RECOVERY.get(type(exc))
