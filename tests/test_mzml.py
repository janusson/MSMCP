"""Tests for the mzML reader, I/O tool, and error taxonomy."""

from __future__ import annotations

import base64
import xml.etree.ElementTree as ET
import zlib
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest

from msmcp.errors import (
    InaccessiblePathError,
    MalformedFileError,
    MissingDependencyError,
    UnsupportedFormatError,
)
from msmcp.mzml import (
    _decode_binary,
    declared_spectrum_count,
    iter_spectra,
    resolve_mzml_path,
)
from msmcp.security import FileSizeExceededError, SecurityPolicy
from msmcp.tools import io


# ---------------------------------------------------------------------------
# Parser: binary decoding
# ---------------------------------------------------------------------------
class TestDecodeBinary:
    def test_plain_float64(self) -> None:
        arr = np.array([1.0, 2.5, -3.0], dtype="<f8")
        payload = base64.b64encode(arr.tobytes()).decode()
        assert _decode_binary(
            payload, compression="none", precision="64"
        ) == pytest.approx(arr)

    def test_zlib_float64(self) -> None:
        arr = np.array([1.0, 2.5, -3.0], dtype="<f8")
        payload = base64.b64encode(zlib.compress(arr.tobytes())).decode()
        assert _decode_binary(
            payload, compression="zlib", precision="64"
        ) == pytest.approx(arr)

    def test_zlib_array_beyond_the_byte_budget_is_refused(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A zlib array inside a plain mzML is bounded by its *inflated* size.

        A ``.mzML`` is not gzip, so ``security.bounded_stream`` never sees this
        payload; the parser must bound it, or a tiny file could carry an array
        that inflates far past ``max_file_size_bytes``.
        """
        from msmcp import security

        monkeypatch.setattr(
            security,
            "DEFAULT_POLICY",
            SecurityPolicy(max_file_size_bytes=4096),
        )
        # 4 MiB of zeros compresses to a few KB but inflates past the budget.
        payload = base64.b64encode(zlib.compress(b"\x00" * (4 << 20))).decode()
        with pytest.raises(FileSizeExceededError, match="inflates beyond"):
            _decode_binary(payload, compression="zlib", precision="64")

    def test_float32(self) -> None:
        arr32 = np.array([1.0, -2.0, 3.5], dtype="<f4")
        payload = base64.b64encode(arr32.tobytes()).decode()
        assert _decode_binary(
            payload, compression="none", precision="32"
        ) == pytest.approx(arr32.astype("f8"))

    def test_bad_base64_is_malformed(self) -> None:
        with pytest.raises(MalformedFileError, match="base64"):
            _decode_binary("!!!not-base64!!!", compression="none", precision="64")

    def test_truncated_zlib_is_malformed(self) -> None:
        """A truncated zlib stream stays a MalformedFileError, not a partial read.

        The bounded decompressor replaces ``zlib.decompress``; it must preserve
        that a stream missing its end marker is refused, not silently returned
        with the bytes it managed to inflate.
        """
        arr = np.array([1.0, 2.0, 3.0], dtype="<f8")
        blob = zlib.compress(arr.tobytes())
        payload = base64.b64encode(blob[: len(blob) // 2]).decode()
        with pytest.raises(MalformedFileError, match="zlib"):
            _decode_binary(payload, compression="zlib", precision="64")

    def test_numpress_missing_dependency(self) -> None:
        with pytest.raises(MissingDependencyError, match="pynumpress"):
            _decode_binary("", compression="numpress", precision="64")


# ---------------------------------------------------------------------------
# Parser: spectrum iteration and counts
# ---------------------------------------------------------------------------
class TestMzMLParser:
    def test_declared_spectrum_count(self, valid_mzml: Path) -> None:
        assert declared_spectrum_count(valid_mzml) == 3

    def test_spectrum_tic_and_counts(self, valid_mzml: Path) -> None:
        spectra = list(iter_spectra(valid_mzml))
        assert len(spectra) == 3
        assert [s.tic for s in spectra] == pytest.approx([60.0, 10.0, 10.0])
        assert [s.n_peaks for s in spectra] == [3, 2, 4]

    def test_spectrum_metadata(self, valid_mzml: Path) -> None:
        first = next(iter_spectra(valid_mzml))
        assert first.index == 0
        assert first.ms_level == 1
        assert first.precursor_mz == pytest.approx(300.0)
        assert first.retention_time == pytest.approx(0.0)
        assert first.retention_time_source_value == pytest.approx(0.0)
        assert first.retention_time_source_unit_accession == "UO:0000010"
        assert first.retention_time_source_unit_name == "second"

    def test_scan_time_uses_explicit_name_without_accession(
        self, valid_mzml: Path, tmp_path: Path
    ) -> None:
        source = valid_mzml.read_text()
        original = 'value="0.0" unitAccession="UO:0000010" unitName="second"'
        assert original in source
        path = tmp_path / "name-only.mzML"
        path.write_text(source.replace(original, 'value="120.0" unitName="second"', 1))

        first = next(iter_spectra(path))
        assert first.retention_time == pytest.approx(2.0)
        assert first.retention_time_source_value == pytest.approx(120.0)
        assert first.retention_time_source_unit_accession is None
        assert first.retention_time_source_unit_name == "second"

    @pytest.mark.parametrize(
        ("unit_accession", "source_value", "minutes"),
        [
            ("UO:0000010", "120.0", 2.0),  # second
            ("UO:0000031", "2.0", 2.0),  # minute
        ],
    )
    def test_scan_time_uses_unit_accession_without_unit_name(
        self,
        valid_mzml: Path,
        tmp_path: Path,
        unit_accession: str,
        source_value: str,
        minutes: float,
    ) -> None:
        source = valid_mzml.read_text()
        original = 'value="0.0" unitAccession="UO:0000010" unitName="second"'
        assert original in source
        path = tmp_path / "accession-only.mzML"
        path.write_text(
            source.replace(
                original,
                f'value="{source_value}" unitAccession="{unit_accession}"',
                1,
            )
        )

        first = next(iter_spectra(path))
        assert first.retention_time == pytest.approx(minutes)
        assert first.retention_time_source_value == pytest.approx(float(source_value))
        assert first.retention_time_source_unit_accession == unit_accession
        assert first.retention_time_source_unit_name is None

    @pytest.mark.parametrize(
        "replacement",
        [
            'value="120.0" unitAccession="UO:0000010" unitName="minute"',
            'value="120.0" unitAccession="MS:1000038" unitName="second"',
        ],
    )
    def test_scan_time_refuses_conflicting_accession_and_name(
        self, valid_mzml: Path, tmp_path: Path, replacement: str
    ) -> None:
        source = valid_mzml.read_text()
        original = 'value="0.0" unitAccession="UO:0000010" unitName="second"'
        assert original in source
        path = tmp_path / "conflicting-units.mzML"
        path.write_text(source.replace(original, replacement, 1))

        with pytest.raises(MalformedFileError, match="conflict"):
            list(iter_spectra(path))

    @pytest.mark.parametrize(
        "replacement",
        [
            'value="120.0"',
            'value="120.0" unitAccession="UO:9999999" unitName="second"',
        ],
    )
    def test_scan_time_refuses_unidentified_unit(
        self, valid_mzml: Path, tmp_path: Path, replacement: str
    ) -> None:
        source = valid_mzml.read_text()
        original = 'value="0.0" unitAccession="UO:0000010" unitName="second"'
        assert original in source
        path = tmp_path / "unit-unknown.mzML"
        path.write_text(source.replace(original, replacement, 1))

        with pytest.raises(MalformedFileError, match="unit"):
            list(iter_spectra(path))

    @pytest.mark.parametrize("source_value", ["NaN", "Infinity"])
    def test_scan_time_refuses_nonfinite_value(
        self, valid_mzml: Path, tmp_path: Path, source_value: str
    ) -> None:
        source = valid_mzml.read_text()
        original = 'value="0.0" unitAccession="UO:0000010" unitName="second"'
        assert original in source
        path = tmp_path / "nonfinite-time.mzML"
        path.write_text(
            source.replace(original, original.replace("0.0", source_value), 1)
        )

        with pytest.raises(MalformedFileError, match="finite"):
            list(iter_spectra(path))

    def test_spectrum_refuses_unequal_mz_and_intensity_arrays(
        self, valid_mzml: Path, tmp_path: Path
    ) -> None:
        tree = ET.parse(valid_mzml)
        namespace = {"mz": "http://psi.hupo.org/ms/mzml"}
        spectra = tree.findall(".//mz:spectrum", namespace)
        assert len(spectra) == 3
        arrays = spectra[1].findall(".//mz:binaryDataArray", namespace)
        intensity = next(
            array
            for array in arrays
            if any(
                cv.get("accession") == "MS:1000515"
                for cv in array.findall("mz:cvParam", namespace)
            )
        )
        binary = intensity.find("mz:binary", namespace)
        assert binary is not None
        payload = base64.b64encode(np.asarray([5.0], dtype="<f8").tobytes())
        binary.text = payload.decode()
        intensity.set("encodedLength", str(len(payload)))
        path = tmp_path / "unequal-arrays.mzML"
        tree.write(path, encoding="utf-8", xml_declaration=True)

        with pytest.raises(
            MalformedFileError, match=r"m/z.*intensity.*length"
        ) as excinfo:
            list(iter_spectra(path))
        assert path.name in str(excinfo.value)
        assert "scan=1" in str(excinfo.value)
        assert "(2 and 1)" in str(excinfo.value)

    def test_truncated_file_is_malformed(self, truncated_mzml: Path) -> None:
        with pytest.raises(MalformedFileError):
            list(iter_spectra(truncated_mzml))

    def test_truncated_gzip_is_reported_as_malformed(self, tmp_path: Path) -> None:
        """gzip integrity failures are the file being wrong, not an internal bug.

        ``gzip.GzipFile`` raises ``EOFError``/``BadGzipFile`` while the parser is
        iterating, and neither is an ``MsmcpError``; uncaught they reach the job
        executor as an internal failure the caller can only see as "server log".
        """
        import gzip

        payload = gzip.compress(
            b"<mzML><run><spectrumList count='0'/></run></mzML>" * 16
        )
        path = tmp_path / "truncated.mzML.gz"
        path.write_bytes(payload[: len(payload) // 2])
        with pytest.raises(MalformedFileError, match="corrupt or truncated"):
            list(iter_spectra(path))
        with pytest.raises(MalformedFileError, match="corrupt or truncated"):
            declared_spectrum_count(path)

    def test_corrupt_gzip_crc_is_reported_as_malformed(self, tmp_path: Path) -> None:
        import gzip

        payload = bytearray(
            gzip.compress(b"<mzML><run><spectrumList count='0'/></run></mzML>")
        )
        payload[-6] ^= 0xFF  # last four bytes are the CRC32
        path = tmp_path / "bad_crc.mzML.gz"
        path.write_bytes(bytes(payload))
        with pytest.raises(MalformedFileError, match="corrupt or truncated"):
            list(iter_spectra(path))

    def test_polarity_is_parsed_when_the_file_states_it(
        self, mzml_with_polarity: Path
    ) -> None:
        spectra = list(iter_spectra(mzml_with_polarity))
        assert [s.polarity for s in spectra] == ["positive", "negative"]

    def test_polarity_is_none_when_the_file_omits_it(self, valid_mzml: Path) -> None:
        # No polarity cvParam → None, never a guessed default.
        assert all(s.polarity is None for s in iter_spectra(valid_mzml))


# ---------------------------------------------------------------------------
# Conforming per-peak arrays the reader does not score
# ---------------------------------------------------------------------------
_MZML_NS = "http://psi.hupo.org/ms/mzml"


def _array_xml(accession: str, name: str, values: list[float]) -> str:
    encoded = base64.b64encode(np.asarray(values, dtype="<f8").tobytes()).decode()
    return (
        '<binaryDataArray encodedLength="0">'
        f'<cvParam cvRef="MS" accession="{accession}" name="{name}" value=""/>'
        '<cvParam cvRef="MS" accession="MS:1000523" name="64-bit float" value=""/>'
        '<cvParam cvRef="MS" accession="MS:1000576" name="no compression" value=""/>'
        f"<binary>{encoded}</binary>"
        "</binaryDataArray>"
    )


def _mzml_with_array_sets(array_sets: list[str]) -> str:
    joined = "".join(array_sets)
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        f'<mzML xmlns="{_MZML_NS}" version="1.1.0"><run id="t">'
        '<spectrumList count="1">'
        '<spectrum index="0" id="scan=1" defaultArrayLength="3">'
        '<cvParam cvRef="MS" accession="MS:1000511" name="ms level" value="2"/>'
        f'<binaryDataArrayList count="{len(array_sets)}">{joined}'
        "</binaryDataArrayList></spectrum></spectrumList></run></mzML>"
    )


class TestUnscoredBinaryArrays:
    """A per-peak array MSMCP does not score must not fail the whole file.

    mzML permits any number of ``binaryDataArray`` elements per spectrum, each
    typed by its cvParams, and producers routinely place arrays beside m/z and
    intensity — ion mobility is standard in timsTOF/DTIMS/FAIMS exports, and
    charge-state and signal-to-noise arrays also occur.  The reader refused any
    array that was neither m/z nor intensity, so a conforming acquisition was
    rejected as ``MalformedFileError`` and every mzML-reading tool was blocked.
    """

    @pytest.mark.parametrize(
        ("accession", "name"),
        [
            ("MS:1002816", "mean ion mobility array"),  # timsTOF / DTIMS
            ("MS:1003154", "deconvoluted ion mobility array"),
            ("MS:1000516", "charge array"),
            ("MS:1000517", "signal to noise array"),
        ],
    )
    def test_an_extra_per_peak_array_is_skipped_not_refused(
        self, tmp_path: Path, accession: str, name: str
    ) -> None:
        path = tmp_path / "extra.mzML"
        path.write_text(
            _mzml_with_array_sets(
                [
                    _array_xml("MS:1000514", "m/z array", [100.0, 200.0, 300.0]),
                    _array_xml("MS:1000515", "intensity array", [10.0, 20.0, 30.0]),
                    _array_xml(accession, name, [0.9, 0.8, 0.7]),
                ]
            ),
            encoding="utf-8",
        )

        (spectrum,) = list(iter_spectra(path))
        assert spectrum.mz.tolist() == [100.0, 200.0, 300.0]
        assert spectrum.intensity.tolist() == [10.0, 20.0, 30.0]
        assert spectrum.tic == pytest.approx(60.0)

    def test_an_array_claiming_both_roles_is_still_malformed(
        self, tmp_path: Path
    ) -> None:
        """The real error is kept: one array cannot be both m/z and intensity."""
        ambiguous = (
            '<binaryDataArray encodedLength="0">'
            '<cvParam cvRef="MS" accession="MS:1000514" name="m/z array" value=""/>'
            '<cvParam cvRef="MS" accession="MS:1000515" name="intensity array" value=""/>'
            '<cvParam cvRef="MS" accession="MS:1000523" name="64-bit float" value=""/>'
            "<binary>AAAAAA==</binary>"
            "</binaryDataArray>"
        )
        path = tmp_path / "ambiguous-roles.mzML"
        path.write_text(_mzml_with_array_sets([ambiguous]), encoding="utf-8")

        with pytest.raises(MalformedFileError, match="declares both"):
            list(iter_spectra(path))

    def test_a_spectrum_with_only_unscored_arrays_is_still_refused(
        self, tmp_path: Path
    ) -> None:
        """Skipping extra arrays does not weaken the missing-array guard."""
        path = tmp_path / "no-scored-arrays.mzML"
        path.write_text(
            _mzml_with_array_sets(
                [_array_xml("MS:1002816", "mean ion mobility array", [0.9, 0.8, 0.7])]
            ),
            encoding="utf-8",
        )

        with pytest.raises(MalformedFileError, match="missing an m/z or intensity"):
            list(iter_spectra(path))


# ---------------------------------------------------------------------------
# Error taxonomy at the access boundary
# ---------------------------------------------------------------------------
class TestErrorTaxonomy:
    @pytest.mark.parametrize("ext", [".mgf", ".raw", ".d", ".txt"])
    def test_unsupported_formats(self, tmp_path: Path, ext: str) -> None:
        path = tmp_path / f"data{ext}"
        path.write_text("x")
        policy = SecurityPolicy(allowed_root=tmp_path)
        with pytest.raises(UnsupportedFormatError):
            resolve_mzml_path(path, policy)


# ---------------------------------------------------------------------------
# Tool-level behaviour
# ---------------------------------------------------------------------------
class TestLoadMzMLSummary:
    def test_summary(
        self,
        io_tools: dict[str, Callable[..., str]],
        valid_mzml: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(
            io, "DEFAULT_POLICY", SecurityPolicy(allowed_root=valid_mzml.parent)
        )
        out = io_tools["load_mzml_summary"](str(valid_mzml))
        assert "valid.mzML" in out
        assert "Summarised 3 of 3 total spectra." in out
        assert "TIC:" in out

    def test_summary_respects_max_spectra(
        self,
        io_tools: dict[str, Callable[..., str]],
        valid_mzml: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(
            io, "DEFAULT_POLICY", SecurityPolicy(allowed_root=valid_mzml.parent)
        )
        out = io_tools["load_mzml_summary"](str(valid_mzml), max_spectra=2)
        assert "Summarised 2 of 3 total spectra." in out

    def test_missing_file_raises(
        self,
        io_tools: dict[str, Callable[..., str]],
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(io, "DEFAULT_POLICY", SecurityPolicy(allowed_root=tmp_path))
        with pytest.raises(InaccessiblePathError):
            io_tools["load_mzml_summary"](str(tmp_path / "missing.mzML"))

    def test_truncated_file_raises(
        self,
        io_tools: dict[str, Callable[..., str]],
        truncated_mzml: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(
            io, "DEFAULT_POLICY", SecurityPolicy(allowed_root=truncated_mzml.parent)
        )
        with pytest.raises(MalformedFileError):
            io_tools["load_mzml_summary"](str(truncated_mzml))


# ---------------------------------------------------------------------------
# Zero-length arrays: real acquisitions contain legally empty scans
# ---------------------------------------------------------------------------
class TestEmptyBinaryArrays:
    """An empty array is data (no peaks), not a missing payload.

    ``COE001_16ppm_5uL.mzML`` (Bruker maXis QTOF) carries 4,990 zero-length
    arrays across 2,495 of its 9,286 spectra, written as ``encodedLength="0"``
    with a self-closing ``<binary/>``.  The reader treated every one of them as
    corruption and aborted the whole file at its third spectrum, so a real
    acquisition could not be read at all.
    """

    def test_zero_length_array_yields_an_empty_spectrum(
        self, mzml_with_empty_scan: Path
    ) -> None:
        """An empty scan parses, and does not stop the spectra after it."""
        spectra = list(iter_spectra(mzml_with_empty_scan))

        assert len(spectra) == 3
        empty = spectra[1]
        assert empty.ms_level == 2
        assert empty.mz.size == 0
        assert empty.intensity.size == 0
        assert empty.precursor_mz == pytest.approx(89.50771332)
        # The reader keeps going: the scan after the empty one still arrives.
        assert spectra[2].mz.size == 2
        assert spectra[2].precursor_mz == pytest.approx(200.0)

    def test_empty_arrays_are_read_only(self, mzml_with_empty_scan: Path) -> None:
        """Empty arrays share the immutability of every other decoded array."""
        empty = list(iter_spectra(mzml_with_empty_scan))[1]
        assert not empty.mz.flags.writeable
        assert not empty.intensity.flags.writeable

    def test_absent_binary_element_is_an_empty_array(
        self, mzml_with_absent_binary: Path
    ) -> None:
        """``<binary>`` has ``minOccurs="0"``: omitting it still means no peaks."""
        spectra = list(iter_spectra(mzml_with_absent_binary))
        assert spectra[0].mz.size == 0
        assert spectra[0].intensity.size == 0

    def test_declared_peaks_with_an_empty_payload_is_malformed(
        self, mzml_declares_peaks_with_empty_payload: Path
    ) -> None:
        """Emptiness is legal; a declaration that contradicts it is not.

        Strictness is kept where it earns its keep: a file that says it has
        three peaks and carries none is corruption, exactly as a ``Num Peaks``
        header that disagrees with the peak lines is in the MSP reader.
        """
        with pytest.raises(MalformedFileError, match="declares"):
            list(iter_spectra(mzml_declares_peaks_with_empty_payload))


# ---------------------------------------------------------------------------
# A declaration the arrays cannot supply: reported, not refused
# ---------------------------------------------------------------------------
class TestDeclaredLengthMismatch:
    """A declaration the arrays cannot supply is reported, not refused.

    Emptiness in a spectrum that declares peaks is unambiguous corruption and
    still raises.  A payload that decodes to *fewer* values than the spectrum
    claims is a different case: it may be a writer's bookkeeping rather than
    corruption, and refusing the file would make a released server reject data it
    accepts today.  It is reported once per file instead — visible without the
    breakage — and the decoded arrays, which are what every downstream tool
    actually uses, are yielded as they are.
    """

    def test_a_short_payload_is_read_and_reported(
        self,
        mzml_declares_more_than_it_supplies: Path,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """The file is read; the inconsistency is named once, at WARNING."""
        with caplog.at_level("WARNING", logger="msmcp.mzml"):
            spectra = list(iter_spectra(mzml_declares_more_than_it_supplies))

        assert len(spectra) == 1
        assert spectra[0].mz.size == 2  # read as decoded, not padded or refused
        assert spectra[0].intensity.size == 2

        assert "declare a peak count" in caplog.text
        assert "1 spectrum" in caplog.text

    def test_a_consistent_file_is_not_reported(
        self, valid_mzml: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """No warning when the declaration and the arrays agree."""
        with caplog.at_level("WARNING", logger="msmcp.mzml"):
            list(iter_spectra(valid_mzml))

        assert caplog.text == ""

    def test_the_report_is_one_line_per_file_not_per_spectrum(
        self,
        mzml_two_short_payloads: Path,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Aggregated on purpose: a systematically off writer must not spam."""
        with caplog.at_level("WARNING", logger="msmcp.mzml"):
            list(iter_spectra(mzml_two_short_payloads))

        warnings = [r for r in caplog.records if r.levelno >= 30]
        assert len(warnings) == 1
        assert "2 spectrum" in warnings[0].getMessage()
