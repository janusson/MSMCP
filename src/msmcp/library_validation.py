"""Content-bound validation receipts for local spectral libraries (issue #2).

``search_library`` resolves and validates library paths through the security
boundary before dispatch.  The default ``cached`` mode reuses a receipt only
while the library's exact bytes and parser identity are unchanged and falls
back to the bounded first-record probe on a miss.  ``strict`` mode performs a
complete parse before dispatch and stores a receipt; receipt caching is best
effort and never turns a successful validation into a dispatch failure.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import sys
import tempfile
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final, Literal

from msmcp.errors import MsmcpError
from msmcp.library import get_library_provider, resolve_library_path
from msmcp.security import SecurityPolicy

logger = logging.getLogger("msmcp.library_validation")

RECEIPT_SCHEMA_VERSION = "msmcp.library-validation-receipt.v1"
LIBRARY_PARSER_VERSION = "msmcp.library.providers.v1"
_VALIDATION_MODES = frozenset({"cached", "strict", "deferred"})
ENV_LIBRARY_VALIDATION_MODE: Final = "MSMCP_LIBRARY_VALIDATION_MODE"
ENV_LIBRARY_VALIDATION_CACHE: Final = "MSMCP_LIBRARY_VALIDATION_CACHE"
LIBRARY_VALIDATION_MODE_CACHED: Final = "cached"
LIBRARY_VALIDATION_MODE_STRICT: Final = "strict"


class ValidationReceiptError(MsmcpError):
    """Raised when a stored validation receipt is malformed or unusable."""


@dataclass(frozen=True, slots=True)
class ContentIdentity:
    """Stable identity of the bytes a validation actually covered."""

    sha256: str
    size_bytes: int


@dataclass(frozen=True, slots=True)
class ValidationReceipt:
    """A content- and parser-bound record that a complete parse succeeded."""

    schema_version: str
    content_sha256: str
    size_bytes: int
    format: str
    parser_id: str
    parser_version: str
    n_spectra: int
    validated_at: str


@dataclass(frozen=True, slots=True)
class ValidationLookup:
    """Result of a pre-dispatch validation lookup."""

    status: Literal["validated", "unvalidated"]
    receipt: ValidationReceipt | None
    cache_hit: bool


def validation_mode_from_env() -> Literal["cached", "strict"]:
    """Return the configured dispatch validation mode (default ``cached``)."""
    raw = os.environ.get(ENV_LIBRARY_VALIDATION_MODE, LIBRARY_VALIDATION_MODE_CACHED)
    if raw == LIBRARY_VALIDATION_MODE_CACHED:
        return "cached"
    if raw == LIBRARY_VALIDATION_MODE_STRICT:
        return "strict"
    raise ValidationReceiptError(
        f"{ENV_LIBRARY_VALIDATION_MODE} must be 'cached' or 'strict', got {raw!r}."
    )


def validation_cache_dir_from_env() -> Path:
    """Return the local validation-receipt cache directory.

    ``MSMCP_LIBRARY_VALIDATION_CACHE`` overrides the default.  The default is a
    user-local cache path; no network or repository writes are involved.
    """
    override = os.environ.get(ENV_LIBRARY_VALIDATION_CACHE, "").strip()
    if override:
        return Path(override).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "msmcp" / "library-validation"
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA")
        base = Path(local) if local else Path.home() / "AppData" / "Local"
        return base / "msmcp" / "library-validation"
    xdg = os.environ.get("XDG_CACHE_HOME", "").strip()
    base = Path(xdg).expanduser() if xdg else Path.home() / ".cache"
    return base / "msmcp" / "library-validation"


def content_identity(path: Path) -> ContentIdentity:
    """Hash the complete file while detecting mutation during the read.

    The returned digest is over the actual bytes read, not a cached stat or
    path name.  The open file descriptor is checked before and after reading,
    and the path is checked to still name that inode; a mutation or replacement
    during hashing is refused rather than producing a receipt bound to an
    ambiguous state.
    """
    try:
        path_stat = path.stat()
        digest = hashlib.sha256()
        total = 0
        with path.open("rb") as handle:
            opened = os.fstat(handle.fileno())
            if (opened.st_dev, opened.st_ino) != (
                path_stat.st_dev,
                path_stat.st_ino,
            ):
                raise ValidationReceiptError(
                    f"Library path '{path}' changed while it was being opened."
                )
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
                total += len(block)
            finished = os.fstat(handle.fileno())
        after = path.stat()
    except OSError as exc:
        raise ValidationReceiptError(
            f"Could not read library content identity: {exc}"
        ) from exc
    signature_before = (
        opened.st_dev,
        opened.st_ino,
        opened.st_size,
        opened.st_mtime_ns,
    )
    signature_finished = (
        finished.st_dev,
        finished.st_ino,
        finished.st_size,
        finished.st_mtime_ns,
    )
    signature_after = (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
    if (
        signature_before != signature_finished
        or signature_finished != signature_after
        or total != finished.st_size
    ):
        raise ValidationReceiptError(
            f"Library '{path}' changed while its content identity was being read."
        )
    return ContentIdentity(sha256=digest.hexdigest(), size_bytes=total)


def _parser_identity(format_name: str, provider_class: str, parser_version: str) -> str:
    return f"{format_name.lower()}:{provider_class}:{parser_version}"


def _receipt_path(cache_dir: Path, identity: ContentIdentity, parser_id: str) -> Path:
    parser_key = hashlib.sha256(parser_id.encode("utf-8")).hexdigest()[:16]
    return cache_dir / f"{identity.sha256}-{parser_key}.json"


def _validate_receipt_payload(payload: object) -> ValidationReceipt:
    if not isinstance(payload, dict):
        raise ValidationReceiptError("Validation receipt must be a JSON object.")
    expected = {
        "schema_version": str,
        "content_sha256": str,
        "size_bytes": int,
        "format": str,
        "parser_id": str,
        "parser_version": str,
        "n_spectra": int,
        "validated_at": str,
    }
    if set(payload) != set(expected):
        raise ValidationReceiptError("Validation receipt has unexpected fields.")
    for key, kind in expected.items():
        value = payload[key]
        if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
            raise ValidationReceiptError(
                f"Validation receipt field '{key}' has an invalid type."
            )
    if payload["schema_version"] != RECEIPT_SCHEMA_VERSION:
        raise ValidationReceiptError(
            "Validation receipt schema version is unsupported."
        )
    if payload["size_bytes"] < 0 or payload["n_spectra"] < 0:
        raise ValidationReceiptError("Validation receipt counts cannot be negative.")
    if len(payload["content_sha256"]) != 64:
        raise ValidationReceiptError("Validation receipt content digest is invalid.")
    return ValidationReceipt(**payload)


def _read_receipt(
    cache_dir: Path,
    identity: ContentIdentity,
    format_name: str,
    parser_id: str,
    parser_version: str,
) -> ValidationReceipt | None:
    path = _receipt_path(cache_dir, identity, parser_id)
    try:
        stat = path.lstat()
    except FileNotFoundError:
        return None
    except OSError:
        return None
    # A cache entry is untrusted input: never follow a symlink planted in the
    # cache, and treat malformed or stale entries as a cache miss.
    if path.is_symlink() or not path.is_file() or stat.st_nlink != 1:
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        receipt = _validate_receipt_payload(payload)
    except (OSError, UnicodeError, json.JSONDecodeError, ValidationReceiptError):
        return None
    if (
        receipt.content_sha256 != identity.sha256
        or receipt.size_bytes != identity.size_bytes
        or receipt.format != format_name
        or receipt.parser_id != parser_id
        or receipt.parser_version != parser_version
    ):
        return None
    return receipt


def _write_receipt(
    cache_dir: Path,
    identity: ContentIdentity,
    parser_id: str,
    receipt: ValidationReceipt,
) -> None:
    cache_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = _receipt_path(cache_dir, identity, parser_id)
    if target.is_symlink():
        raise ValidationReceiptError(
            f"Refusing to replace symlink cache entry '{target}'."
        )
    fd, temp_name = tempfile.mkstemp(prefix=".receipt-", suffix=".json", dir=cache_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(asdict(receipt), handle, sort_keys=True)
            handle.write("\n")
        os.chmod(temp_name, 0o600)
        os.replace(temp_name, target)
    except OSError as exc:
        with contextlib.suppress(OSError):
            os.unlink(temp_name)
        raise ValidationReceiptError(
            f"Could not write validation receipt: {exc}"
        ) from exc


def validate_and_store(
    path: str | Path,
    policy: SecurityPolicy,
    cache_dir: str | Path,
    *,
    parser_version: str = LIBRARY_PARSER_VERSION,
    now: datetime | None = None,
) -> ValidationReceipt:
    """Fully parse *path* and try to store a receipt for its current content.

    This is the slow path: every spectrum is parsed through the provider's
    streaming reader, including records after the first one.  The write uses a
    temporary file in the same cache directory and ``os.replace`` so a reader
    never observes a partially written receipt.  Cache failures are logged and
    do not invalidate a successful full parse; the returned receipt still
    proves the current bytes passed validation.
    """
    resolved = resolve_library_path(path, policy)
    provider = get_library_provider(resolved, policy)
    identity = content_identity(resolved)
    parser_id = _parser_identity(
        provider.format, type(provider).__name__, parser_version
    )
    n_spectra = 0
    for chunk in provider.iter_spectra():
        n_spectra += len(chunk)
    if content_identity(resolved) != identity:
        raise ValidationReceiptError(
            f"Library '{resolved}' changed while full validation was running."
        )
    timestamp = (now or datetime.now(UTC)).isoformat()
    receipt = ValidationReceipt(
        schema_version=RECEIPT_SCHEMA_VERSION,
        content_sha256=identity.sha256,
        size_bytes=identity.size_bytes,
        format=provider.format,
        parser_id=parser_id,
        parser_version=parser_version,
        n_spectra=n_spectra,
        validated_at=timestamp,
    )
    cache_path = Path(cache_dir)
    try:
        _write_receipt(cache_path, identity, parser_id, receipt)
    except (OSError, ValidationReceiptError) as exc:
        logger.warning(
            "Validation succeeded but its receipt could not be cached: %s", exc
        )
    return receipt


def prepare_dispatch(
    path: str | Path,
    policy: SecurityPolicy,
    cache_dir: str | Path,
    *,
    mode: Literal["cached", "strict", "deferred"] = "cached",
    parser_version: str = LIBRARY_PARSER_VERSION,
    now: datetime | None = None,
) -> ValidationLookup:
    """Resolve a validation lookup according to the requested dispatch policy.

    ``cached`` computes the current content identity and reuses only a receipt
    whose schema, digest, size, format and parser identity all match.
    ``strict`` always parses the complete library before returning.
    ``deferred`` does no full parse and returns ``unvalidated`` so the caller can
    report job-state validation explicitly instead of claiming a receipt.
    """
    if mode not in _VALIDATION_MODES:
        raise ValueError(f"Unsupported validation mode: {mode!r}")
    resolved = resolve_library_path(path, policy)
    provider = get_library_provider(resolved, policy)
    parser_id = _parser_identity(
        provider.format, type(provider).__name__, parser_version
    )
    if mode == "deferred":
        return ValidationLookup(status="unvalidated", receipt=None, cache_hit=False)
    if mode == "strict":
        receipt = validate_and_store(
            resolved,
            policy,
            cache_dir,
            parser_version=parser_version,
            now=now,
        )
        return ValidationLookup(status="validated", receipt=receipt, cache_hit=False)

    identity = content_identity(resolved)
    cached = _read_receipt(
        Path(cache_dir),
        identity,
        provider.format,
        parser_id,
        parser_version,
    )
    if cached is not None:
        return ValidationLookup(status="validated", receipt=cached, cache_hit=True)
    return ValidationLookup(status="unvalidated", receipt=None, cache_hit=False)


def receipt_is_current(
    path: str | Path,
    receipt: ValidationReceipt,
    policy: SecurityPolicy,
) -> bool:
    """Recheck a receipt after a scan, closing the lookup-to-scan TOCTOU window.

    A caller that used a cached receipt to dispatch should compare the receipt
    against the file after the scan (or against the same open bytes) before
    reporting the result as validated.  Any content, size, format or parser
    change makes this return ``False``; the caller must not overwrite the
    result with a current-validation claim.
    """
    try:
        resolved = resolve_library_path(path, policy)
        provider = get_library_provider(resolved, policy)
        identity = content_identity(resolved)
    except (OSError, MsmcpError, ValidationReceiptError):
        return False
    parser_id = _parser_identity(
        provider.format, type(provider).__name__, receipt.parser_version
    )
    return (
        receipt.schema_version == RECEIPT_SCHEMA_VERSION
        and receipt.content_sha256 == identity.sha256
        and receipt.size_bytes == identity.size_bytes
        and receipt.format == provider.format
        and receipt.parser_id == parser_id
    )
