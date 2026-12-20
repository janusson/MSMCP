"""Tests for the isolated content-bound library validation receipt prototype."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from msmcp.errors import MalformedFileError
from msmcp.library_validation import (
    RECEIPT_SCHEMA_VERSION,
    ValidationReceiptError,
    content_identity,
    prepare_dispatch,
    receipt_is_current,
    validate_and_store,
)
from msmcp.security import SecurityPolicy

MSP = """\
Name: Caffeine
PrecursorMZ: 195.0877
Num Peaks: 2
110.0713 40.0
120.0808 20.0

Name: Theobromine
PrecursorMZ: 181.0720
Num Peaks: 1
110.0713 10.0
"""


def _library(tmp_path: Path, text: str = MSP, name: str = "library.msp") -> Path:
    root = tmp_path / "root"
    root.mkdir(exist_ok=True)
    path = root / name
    path.write_text(text, encoding="utf-8")
    return path


def test_strict_validation_writes_content_bound_receipt_and_warm_lookup_hits(
    tmp_path: Path,
) -> None:
    path = _library(tmp_path)
    policy = SecurityPolicy(allowed_root=path.parent)
    cache = tmp_path / "cache"
    when = datetime(2026, 12, 18, 1, 2, 3, tzinfo=UTC)

    cold = prepare_dispatch(path, policy, cache, mode="strict", now=when)

    assert cold.status == "validated"
    assert cold.cache_hit is False
    assert cold.receipt is not None
    assert cold.receipt.schema_version == RECEIPT_SCHEMA_VERSION
    assert cold.receipt.n_spectra == 2
    assert cold.receipt.format == "MSP"
    assert cold.receipt.validated_at == when.isoformat()
    warm = prepare_dispatch(path, policy, cache, mode="cached")
    assert warm.status == "validated"
    assert warm.cache_hit is True
    assert warm.receipt == cold.receipt


def test_content_mutation_invalidates_receipt(tmp_path: Path) -> None:
    path = _library(tmp_path)
    policy = SecurityPolicy(allowed_root=path.parent)
    cache = tmp_path / "cache"
    validate_and_store(path, policy, cache)
    before = prepare_dispatch(path, policy, cache, mode="cached")
    assert before.status == "validated"

    path.write_text(MSP + "\nName: Added\nNum Peaks: 1\n200.0 1.0\n", encoding="utf-8")
    after = prepare_dispatch(path, policy, cache, mode="cached")
    assert after.status == "unvalidated"
    assert after.cache_hit is False
    assert after.receipt is None


def test_parser_version_change_invalidates_receipt(tmp_path: Path) -> None:
    path = _library(tmp_path)
    policy = SecurityPolicy(allowed_root=path.parent)
    cache = tmp_path / "cache"
    validate_and_store(path, policy, cache, parser_version="parser-v1")
    assert prepare_dispatch(
        path, policy, cache, mode="cached", parser_version="parser-v1"
    ).cache_hit
    assert (
        prepare_dispatch(
            path, policy, cache, mode="cached", parser_version="parser-v2"
        ).status
        == "unvalidated"
    )


def test_corrupt_and_symlink_cache_entries_are_cache_misses(tmp_path: Path) -> None:
    path = _library(tmp_path)
    policy = SecurityPolicy(allowed_root=path.parent)
    cache = tmp_path / "cache"
    receipt = validate_and_store(path, policy, cache)
    cache_files = list(cache.glob("*.json"))
    assert len(cache_files) == 1
    cache_files[0].write_text("{corrupt", encoding="utf-8")

    assert prepare_dispatch(path, policy, cache, mode="cached").status == "unvalidated"

    # A symlink planted at the cache path must not be followed.
    target = tmp_path / "elsewhere.json"
    target.write_text(cache_files[0].read_text(encoding="utf-8"), encoding="utf-8")
    cache_files[0].unlink()
    cache_files[0].symlink_to(target)
    assert prepare_dispatch(path, policy, cache, mode="cached").status == "unvalidated"
    assert receipt.content_sha256


def test_full_validation_catches_late_record_corruption(tmp_path: Path) -> None:
    broken = MSP + "\nName: Broken\nNum Peaks: 2\n110.0 1.0\nnot-a-peak\n"
    path = _library(tmp_path, broken)
    policy = SecurityPolicy(allowed_root=path.parent)
    cache = tmp_path / "cache"

    with pytest.raises(MalformedFileError):
        validate_and_store(path, policy, cache)
    assert not cache.exists() or not list(cache.glob("*.json"))


def test_deferred_mode_returns_unvalidated_without_creating_cache(
    tmp_path: Path,
) -> None:
    path = _library(tmp_path)
    policy = SecurityPolicy(allowed_root=path.parent)
    cache = tmp_path / "cache"
    result = prepare_dispatch(path, policy, cache, mode="deferred")
    assert result.status == "unvalidated"
    assert result.receipt is None
    assert not cache.exists()


def test_content_identity_detects_mutation_and_symlink_is_resolved(
    tmp_path: Path,
) -> None:
    path = _library(tmp_path)
    identity = content_identity(path)
    assert identity.size_bytes == path.stat().st_size
    assert len(identity.sha256) == 64

    link = path.parent / "alias.msp"
    link.symlink_to(path)
    policy = SecurityPolicy(allowed_root=path.parent)
    assert (
        prepare_dispatch(link, policy, tmp_path / "cache", mode="strict").receipt
        is not None
    )


def test_cache_directory_and_receipt_permissions(tmp_path: Path) -> None:
    path = _library(tmp_path)
    policy = SecurityPolicy(allowed_root=path.parent)
    cache = tmp_path / "cache"
    validate_and_store(path, policy, cache)
    assert cache.stat().st_mode & 0o777 == 0o700
    receipt_file = next(cache.glob("*.json"))
    assert receipt_file.stat().st_mode & 0o777 == 0o600


def test_mutation_during_validation_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import msmcp.library_validation as lv
    from msmcp.library import get_library_provider

    path = _library(tmp_path)
    policy = SecurityPolicy(allowed_root=path.parent)
    real_factory = get_library_provider

    class MutatingProvider:
        def __init__(self) -> None:
            real = real_factory(path, policy)
            self.format = real.format
            self._real = real

        def iter_spectra(self, chunk_size: int = 2000):
            path.write_text(
                MSP + "\nName: Late\nNum Peaks: 1\n300.0 1.0\n", encoding="utf-8"
            )
            yield from self._real.iter_spectra(chunk_size)

    monkeypatch.setattr(
        lv, "get_library_provider", lambda *_a, **_k: MutatingProvider()
    )
    with pytest.raises(ValidationReceiptError, match="changed while full validation"):
        validate_and_store(path, policy, tmp_path / "cache")


def test_receipt_is_current_detects_post_lookup_mutation(tmp_path: Path) -> None:
    path = _library(tmp_path)
    policy = SecurityPolicy(allowed_root=path.parent)
    cache = tmp_path / "cache"
    lookup = prepare_dispatch(path, policy, cache, mode="strict")
    assert lookup.receipt is not None
    assert receipt_is_current(path, lookup.receipt, policy)
    path.write_text(
        MSP + "\nName: Changed\nNum Peaks: 1\n210.0 2.0\n", encoding="utf-8"
    )
    assert not receipt_is_current(path, lookup.receipt, policy)


def test_cache_failure_does_not_fail_successful_strict_validation(
    tmp_path: Path,
) -> None:
    path = _library(tmp_path)
    policy = SecurityPolicy(allowed_root=path.parent)
    blocker = tmp_path / "cache-is-a-file"
    blocker.write_text("not a directory", encoding="utf-8")

    receipt = validate_and_store(path, policy, blocker)
    assert receipt.n_spectra == 2
    strict = prepare_dispatch(path, policy, blocker, mode="strict")
    assert strict.status == "validated"
    assert strict.receipt is not None
    assert prepare_dispatch(path, policy, blocker, mode="cached").status == (
        "unvalidated"
    )
    assert blocker.read_text(encoding="utf-8") == "not a directory"


def test_content_identity_wraps_io_failure(tmp_path: Path) -> None:
    missing = tmp_path / "missing.msp"
    with pytest.raises(ValidationReceiptError, match="content identity"):
        content_identity(missing)


def test_invalid_mode_is_rejected(tmp_path: Path) -> None:
    path = _library(tmp_path)
    policy = SecurityPolicy(allowed_root=path.parent)
    with pytest.raises(ValueError):
        prepare_dispatch(path, policy, tmp_path / "cache", mode="bogus")  # type: ignore[arg-type]


def test_env_mode_and_cache_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from msmcp.library_validation import (
        ENV_LIBRARY_VALIDATION_CACHE,
        ENV_LIBRARY_VALIDATION_MODE,
        validation_cache_dir_from_env,
        validation_mode_from_env,
    )

    monkeypatch.delenv(ENV_LIBRARY_VALIDATION_MODE, raising=False)
    assert validation_mode_from_env() == "cached"
    monkeypatch.setenv(ENV_LIBRARY_VALIDATION_MODE, "strict")
    assert validation_mode_from_env() == "strict"
    monkeypatch.setenv(ENV_LIBRARY_VALIDATION_MODE, "bogus")
    with pytest.raises(ValidationReceiptError, match=r"cached.*strict"):
        validation_mode_from_env()

    override = tmp_path / "custom-validation-cache"
    monkeypatch.setenv(ENV_LIBRARY_VALIDATION_CACHE, str(override))
    assert validation_cache_dir_from_env() == override


async def test_strict_preflight_refuses_late_record_corruption_before_dispatch(
    search_tools: dict[str, object],
    ms2_query_mzml: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from msmcp import ingest, security

    monkeypatch.setenv("MSMCP_LIBRARY_VALIDATION_MODE", "strict")
    monkeypatch.setenv("MSMCP_LIBRARY_VALIDATION_CACHE", str(tmp_path / "cache"))
    root = tmp_path / "root"
    root.mkdir()
    query = root / "query.mzML"
    query.write_text(ms2_query_mzml.read_text(encoding="utf-8"), encoding="utf-8")
    bad = root / "late_broken.msp"
    bad.write_text(
        "Name: Good\nPrecursorMZ: 195.0877\nNum Peaks: 1\n110.0713 40.0\n\n"
        "Name: Broken\nNum Peaks: 2\n110.0713 40.0\nnot-a-peak\n",
        encoding="utf-8",
    )
    policy = SecurityPolicy(allowed_root=root)
    monkeypatch.setattr(ingest, "DEFAULT_POLICY", policy)
    monkeypatch.setattr(security, "DEFAULT_POLICY", policy)

    search_library = search_tools["search_library"]
    assert callable(search_library)
    with pytest.raises(MalformedFileError, match="peak line"):
        await search_library(  # type: ignore[misc]
            experimental_file=str(query), database_file=str(bad)
        )
    assert not (tmp_path / "cache").exists() or not list(
        (tmp_path / "cache").glob("*.json")
    )


async def test_cached_receipt_is_used_for_dispatch_and_reported(
    search_tools: dict[str, object],
    ms2_query_mzml: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from msmcp import ingest, security
    from msmcp.library_validation import validate_and_store

    monkeypatch.delenv("MSMCP_LIBRARY_VALIDATION_MODE", raising=False)
    cache = tmp_path / "cache"
    monkeypatch.setenv("MSMCP_LIBRARY_VALIDATION_CACHE", str(cache))
    root = tmp_path / "root"
    root.mkdir()
    query = root / "query.mzML"
    query.write_text(ms2_query_mzml.read_text(encoding="utf-8"), encoding="utf-8")
    library_path = root / "good.msp"
    library_path.write_text(MSP, encoding="utf-8")
    policy = SecurityPolicy(allowed_root=root)
    monkeypatch.setattr(ingest, "DEFAULT_POLICY", policy)
    monkeypatch.setattr(security, "DEFAULT_POLICY", policy)
    validate_and_store(library_path, policy, cache)

    search_library = search_tools["search_library"]
    assert callable(search_library)
    dispatched = await search_library(  # type: ignore[misc]
        experimental_file=str(query), database_file=str(library_path)
    )
    assert "content-bound validation receipt matched" in dispatched
    assert "first-record probe" not in dispatched


async def test_strict_search_succeeds_when_cache_is_unwritable(
    search_tools: dict[str, object],
    ms2_query_mzml: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from msmcp import ingest, security

    monkeypatch.setenv("MSMCP_LIBRARY_VALIDATION_MODE", "strict")
    cache_blocker = tmp_path / "cache-is-a-file"
    cache_blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv("MSMCP_LIBRARY_VALIDATION_CACHE", str(cache_blocker))
    root = tmp_path / "root"
    root.mkdir()
    query = root / "query.mzML"
    query.write_text(ms2_query_mzml.read_text(encoding="utf-8"), encoding="utf-8")
    library_path = root / "good.msp"
    library_path.write_text(MSP, encoding="utf-8")
    policy = SecurityPolicy(allowed_root=root)
    monkeypatch.setattr(ingest, "DEFAULT_POLICY", policy)
    monkeypatch.setattr(security, "DEFAULT_POLICY", policy)

    search_library = search_tools["search_library"]
    assert callable(search_library)
    dispatched = await search_library(  # type: ignore[misc]
        experimental_file=str(query), database_file=str(library_path)
    )
    assert "Full pre-dispatch validation completed" in dispatched
    assert "cache is writable" in dispatched


async def test_search_fails_if_library_changes_during_scan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from msmcp import security
    from msmcp.library import get_library_provider
    from msmcp.tools import search

    path = _library(tmp_path)
    policy = SecurityPolicy(allowed_root=path.parent)
    cache = tmp_path / "cache"
    lookup = prepare_dispatch(path, policy, cache, mode="strict")
    assert lookup.receipt is not None
    real_provider = get_library_provider(path, policy)
    monkeypatch.setattr(security, "DEFAULT_POLICY", policy)

    class MutatingProvider:
        format = real_provider.format

        def describe(self) -> object:
            return real_provider.describe()

        def iter_spectra(self, chunk_size: int = 2000) -> object:
            yield from real_provider.iter_spectra(chunk_size)
            path.write_text(
                MSP + "\nName: Changed\nNum Peaks: 1\n300.0 1.0\n",
                encoding="utf-8",
            )

    monkeypatch.setattr(
        search,
        "_library_provider_for",
        lambda _database_file: MutatingProvider(),
    )
    request = search.SearchRequest(
        database_file=str(path),
        experimental_peaks=((110.0713, 40.0),),
        scoring_method="classical",
        chunk_size=100,
        query_context=search.QueryContext(
            ms_level=2,
            precursor_mz=195.0877,
            polarity="positive",
            source="file",
        ),
        library_validation_mode="strict",
        library_validation_status="full_preflight",
        library_validation_receipt=lookup.receipt,
    )
    with pytest.raises(ValidationReceiptError, match="changed after its validation"):
        search._run_scan(request)


async def test_search_runs_library_validation_off_the_event_loop_thread(
    search_tools: dict[str, object],
    ms2_query_mzml: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import threading

    from msmcp import ingest, library_validation, security

    monkeypatch.setenv("MSMCP_LIBRARY_VALIDATION_CACHE", str(tmp_path / "cache"))
    root = tmp_path / "root"
    root.mkdir()
    query = root / "query.mzML"
    query.write_text(ms2_query_mzml.read_text(encoding="utf-8"), encoding="utf-8")
    library_path = root / "good.msp"
    library_path.write_text(MSP, encoding="utf-8")
    policy = SecurityPolicy(allowed_root=root)
    monkeypatch.setattr(ingest, "DEFAULT_POLICY", policy)
    monkeypatch.setattr(security, "DEFAULT_POLICY", policy)

    observed: dict[str, object] = {}
    real_prepare = library_validation.prepare_dispatch

    def spy(*args: object, **kwargs: object) -> object:
        observed["validation_thread"] = threading.current_thread()
        return real_prepare(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(library_validation, "prepare_dispatch", spy)
    search_library = search_tools["search_library"]
    assert callable(search_library)
    await search_library(  # type: ignore[misc]
        experimental_file=str(query), database_file=str(library_path)
    )
    assert observed["validation_thread"] is not threading.main_thread()
