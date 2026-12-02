"""Tests for the MGF reader.

MGF is one of the two formats MSMCP parses itself (MassFlow ships no MGF
reader), so the parser is tested directly: the metadata it maps, the counts it
reports, gzip handling, and — most importantly — the malformed inputs it
refuses.  A parser that silently skips an unparseable peak line would change
the science without saying so.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from msmcp.errors import (
    InaccessiblePathError,
    MalformedFileError,
    UnsupportedFormatError,
)
from msmcp.mgf import declared_spectrum_count, iter_spectra, resolve_mgf_path
from msmcp.security import (
    FileSizeExceededError,
    PathEscapeError,
    SecurityPolicy,
)


class TestParsing:
    def test_spectrum_count(self, valid_mgf: Path) -> None:
        assert declared_spectrum_count(valid_mgf) == 2

    def test_metadata_is_mapped(self, valid_mgf: Path) -> None:
        first = next(iter_spectra(valid_mgf))
        assert first.index == 0
        assert first.ms_level == 2
        assert first.precursor_mz == pytest.approx(194.0804)
        # RTINSECONDS is normalised to minutes.
        assert first.retention_time == pytest.approx(2.0)
        assert first.coordinate is None

    def test_peak_arrays_and_derived_values(self, valid_mgf: Path) -> None:
        first = next(iter_spectra(valid_mgf))
        assert first.n_peaks == 3
        assert first.tic == pytest.approx(200.0)
        np.testing.assert_allclose(first.mz, [110.0713, 120.0808, 136.0757])
        np.testing.assert_allclose(first.intensity, [40.0, 100.0, 60.0])

    def test_seconds_and_minutes_units(self, valid_mgf: Path) -> None:
        second = list(iter_spectra(valid_mgf))[1]
        assert second.retention_time == pytest.approx(3.5)

    def test_absent_ms_level_is_none_not_guessed(self, valid_mgf: Path) -> None:
        second = list(iter_spectra(valid_mgf))[1]
        assert second.ms_level is None

    def test_peak_arrays_are_read_only(self, valid_mgf: Path) -> None:
        first = next(iter_spectra(valid_mgf))
        assert not first.mz.flags.writeable
        assert not first.intensity.flags.writeable

    def test_gzip_is_transparent(self, gzipped_mgf: Path) -> None:
        spectra = list(iter_spectra(gzipped_mgf))
        assert len(spectra) == 2
        assert spectra[0].n_peaks == 3
        assert declared_spectrum_count(gzipped_mgf) == 2

    def test_preamble_outside_a_block_is_ignored(self, tmp_path: Path) -> None:
        path = tmp_path / "preamble.mgf"
        path.write_text(
            "COM=written by some tool\n"
            "# a comment\n"
            "BEGIN IONS\nPEPMASS=100.0\n120.0 1.0\nEND IONS\n",
            encoding="utf-8",
        )
        spectra = list(iter_spectra(path))
        assert len(spectra) == 1
        assert spectra[0].precursor_mz == pytest.approx(100.0)

    def test_empty_file_has_no_spectra(self, tmp_path: Path) -> None:
        path = tmp_path / "empty.mgf"
        path.write_text("", encoding="utf-8")
        assert declared_spectrum_count(path) == 0
        assert list(iter_spectra(path)) == []


class TestMalformedInput:
    def test_non_numeric_peak_line_is_rejected(self, tmp_path: Path) -> None:
        path = tmp_path / "bad_peak.mgf"
        path.write_text(
            "BEGIN IONS\nPEPMASS=100.0\nabc 1.0\nEND IONS\n", encoding="utf-8"
        )
        with pytest.raises(MalformedFileError, match="non-numeric"):
            list(iter_spectra(path))

    def test_short_peak_line_is_rejected(self, tmp_path: Path) -> None:
        path = tmp_path / "short_peak.mgf"
        path.write_text("BEGIN IONS\n120.0\nEND IONS\n", encoding="utf-8")
        with pytest.raises(MalformedFileError, match="m/z"):
            list(iter_spectra(path))

    def test_unclosed_block_is_rejected(self, tmp_path: Path) -> None:
        path = tmp_path / "unclosed.mgf"
        path.write_text("BEGIN IONS\nPEPMASS=100.0\n120.0 1.0\n", encoding="utf-8")
        with pytest.raises(MalformedFileError, match="unclosed"):
            list(iter_spectra(path))

    def test_nested_begin_is_rejected(self, tmp_path: Path) -> None:
        path = tmp_path / "nested.mgf"
        path.write_text(
            "BEGIN IONS\n120.0 1.0\nBEGIN IONS\n130.0 2.0\nEND IONS\n",
            encoding="utf-8",
        )
        with pytest.raises(MalformedFileError, match="before the"):
            list(iter_spectra(path))

    def test_end_without_begin_is_rejected(self, tmp_path: Path) -> None:
        path = tmp_path / "stray_end.mgf"
        path.write_text("END IONS\n", encoding="utf-8")
        with pytest.raises(MalformedFileError, match="no matching"):
            list(iter_spectra(path))

    def test_block_without_peaks_is_rejected(self, tmp_path: Path) -> None:
        path = tmp_path / "no_peaks.mgf"
        path.write_text("BEGIN IONS\nPEPMASS=100.0\nEND IONS\n", encoding="utf-8")
        with pytest.raises(MalformedFileError, match="no peak lines"):
            list(iter_spectra(path))

    @pytest.mark.parametrize(
        ("field", "value", "match"),
        [
            ("PEPMASS", "0", "finite positive m/z"),
            ("PEPMASS", "-1", "finite positive m/z"),
            ("PEPMASS", "inf", "finite positive m/z"),
            ("PEPMASS", "-inf", "finite positive m/z"),
            ("PEPMASS", "nan", "finite positive m/z"),
            ("PEPMASS", "not-a-number", "finite positive m/z"),
            ("RTINSECONDS", "inf", "RTINSECONDS"),
            ("RTINSECONDS", "nan", "RTINSECONDS"),
            ("RTINSECONDS", "abc", "RTINSECONDS"),
            ("RTINMINUTES", "inf", "RTINMINUTES"),
            ("RTINMINUTES", "n/a", "RTINMINUTES"),
        ],
    )
    def test_a_declared_scalar_must_be_usable(
        self, tmp_path: Path, field: str, value: str, match: str
    ) -> None:
        """A declared value the parser cannot use is malformed, not absent.

        Reporting ``None`` would hide the corrupt declaration; reporting
        ``inf``/``nan`` would present it as a measurement to every downstream
        tool.  A *missing* field is still ``None`` - only a declared one is
        checked (see ``test_absent_scalars_stay_none``).
        """
        path = tmp_path / "bad_scalar.mgf"
        path.write_text(
            f"BEGIN IONS\n{field}={value}\n120.0 1.0\nEND IONS\n",
            encoding="utf-8",
        )

        with pytest.raises(MalformedFileError, match=match):
            list(iter_spectra(path))

    def test_absent_scalars_stay_none(self, tmp_path: Path) -> None:
        """An absent declaration is unknown, never an error and never guessed."""
        path = tmp_path / "no_scalars.mgf"
        path.write_text("BEGIN IONS\n120.0 1.0\nEND IONS\n", encoding="utf-8")

        (spectrum,) = list(iter_spectra(path))
        assert spectrum.retention_time is None
        assert spectrum.precursor_mz is None

    def test_precursor_intensity_after_the_mz_is_still_accepted(
        self, tmp_path: Path
    ) -> None:
        """``PEPMASS=<mz> <intensity>`` keeps its m/z; the extra field is legal."""
        path = tmp_path / "pepmass_intensity.mgf"
        path.write_text(
            "BEGIN IONS\nPEPMASS=445.34 1234.5\n120.0 1.0\nEND IONS\n",
            encoding="utf-8",
        )

        (spectrum,) = list(iter_spectra(path))
        assert spectrum.precursor_mz == pytest.approx(445.34)

    def test_non_utf8_bytes_are_reported_not_raised_raw(self, tmp_path: Path) -> None:
        """A Latin-1 title must not escape as UnicodeDecodeError.

        Some vendor exports are not UTF-8.  The bytes are still refused — the
        text is never silently re-decoded, which would change the metadata the
        report quotes — but the refusal is a MalformedFileError that names the
        encoding, not an internal error the caller only sees as a failed job.
        """
        path = tmp_path / "latin1.mgf"
        path.write_bytes(b"BEGIN IONS\nTITLE=Caf\xe9\n120.0 1.0\nEND IONS\n")
        with pytest.raises(MalformedFileError, match="not valid utf-8 text"):
            list(iter_spectra(path))
        with pytest.raises(MalformedFileError, match="not valid utf-8 text"):
            declared_spectrum_count(path)

    def test_truncated_gzip_is_reported_as_malformed(self, tmp_path: Path) -> None:
        """A gzip payload that ends early must not escape as EOFError."""
        import gzip

        path = tmp_path / "truncated.mgf.gz"
        payload = gzip.compress(b"BEGIN IONS\n120.0 1.0\nEND IONS\n" * 32)
        path.write_bytes(payload[: len(payload) // 2])
        with pytest.raises(MalformedFileError, match="corrupt or truncated"):
            list(iter_spectra(path))
        with pytest.raises(MalformedFileError, match="corrupt or truncated"):
            declared_spectrum_count(path)

    def test_corrupt_gzip_crc_is_reported_as_malformed(self, tmp_path: Path) -> None:
        """A CRC mismatch is the caller's data being wrong, not an internal bug."""
        import gzip

        path = tmp_path / "bad_crc.mgf.gz"
        payload = bytearray(gzip.compress(b"BEGIN IONS\n120.0 1.0\nEND IONS\n"))
        payload[-6] ^= 0xFF  # last four bytes are the CRC32
        path.write_bytes(bytes(payload))
        with pytest.raises(MalformedFileError, match="corrupt or truncated"):
            list(iter_spectra(path))


class TestPathBoundary:
    def test_resolves_a_valid_path(self, valid_mgf: Path) -> None:
        policy = SecurityPolicy(allowed_root=valid_mgf.parent)
        assert resolve_mgf_path(valid_mgf, policy) == valid_mgf.resolve()

    def test_wrong_extension_is_unsupported(self, tmp_path: Path) -> None:
        path = tmp_path / "data.mzML"
        path.write_text("x", encoding="utf-8")
        policy = SecurityPolicy(allowed_root=tmp_path)
        with pytest.raises(UnsupportedFormatError, match="not an MGF file"):
            resolve_mgf_path(path, policy)

    def test_missing_file(self, tmp_path: Path) -> None:
        policy = SecurityPolicy(allowed_root=tmp_path)
        with pytest.raises(InaccessiblePathError, match="not found"):
            resolve_mgf_path(tmp_path / "missing.mgf", policy)

    def test_directory_is_not_a_file(self, tmp_path: Path) -> None:
        directory = tmp_path / "data.mgf"
        directory.mkdir()
        policy = SecurityPolicy(allowed_root=tmp_path)
        with pytest.raises(InaccessiblePathError, match="Not a regular file"):
            resolve_mgf_path(directory, policy)

    def test_path_escape_is_refused(self, tmp_path: Path, valid_mgf: Path) -> None:
        root = tmp_path / "root"
        root.mkdir()
        policy = SecurityPolicy(allowed_root=root)
        with pytest.raises(PathEscapeError):
            resolve_mgf_path(valid_mgf, policy)

    def test_file_size_limit(self, tmp_path: Path) -> None:
        path = tmp_path / "big.mgf"
        path.write_bytes(b"x" * 1024)
        policy = SecurityPolicy(allowed_root=tmp_path, max_file_size_bytes=10)
        with pytest.raises(FileSizeExceededError):
            resolve_mgf_path(path, policy)


class TestMgfPolarity:
    def test_ionmode_maps_to_polarity(self, tmp_path: Path) -> None:
        path = tmp_path / "ion.mgf"
        path.write_text(
            "BEGIN IONS\nPEPMASS=195.0877\nMSLEVEL=2\nIONMODE=POSITIVE\n"
            "110.07 40.0\nEND IONS\n"
            "BEGIN IONS\nPEPMASS=181.0707\nIONMODE=N\n100.0 5.0\nEND IONS\n",
            encoding="utf-8",
        )
        spectra = list(iter_spectra(path))
        assert [s.polarity for s in spectra] == ["positive", "negative"]

    def test_unstated_ionmode_is_none(self, valid_mgf: Path) -> None:
        assert all(s.polarity is None for s in iter_spectra(valid_mgf))
