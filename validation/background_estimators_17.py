"""Deterministic synthetic and real-fixture validation for issue #17 primitives.

Synthetic scenarios have known generating distributions; the real OpenMS
fixtures are centroided peak lists, not background ground truth.  For those
fixtures the script reports (a) the required not-applicable status under the
centroid origin contract and (b) a clearly labelled diagnostic misuse check
that shows what a median+k*MAD threshold would do if centroid peaks were
incorrectly declared background.  It does not claim analytical validation of
instrument noise or isolation purity.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
from pathlib import Path
from typing import Any

import numpy as np

from msmcp import mzml
from msmcp.background_evidence import (
    BACKGROUND_ESTIMATORS,
    characterize_background,
)

ROOT = Path(__file__).resolve().parent.parent
ACQUISITION = ROOT / "tests" / "data" / "acquisition"
DEFAULT_OUTPUT = ROOT / "validation" / "background-estimators-17.json"
SYNTHETIC_SEED = 20261217
VALIDATION_SEED = 20261218
K = 3.0
SAMPLE_SIZE = 2000
VALIDATION_SIZE = 200_000


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _status_summary(model: Any) -> dict[str, Any]:
    return {
        "status": model.status,
        "selector": model.estimator,
        "k": model.k,
        "n_total": model.n_total,
        "n_finite": model.n_finite,
        "n_positive": model.n_positive,
        "n_zero": model.n_zero,
        "n_negative": model.n_negative,
        "n_nonfinite": model.n_nonfinite,
        "median": model.median,
        "mad": model.mad,
        "iqr": model.iqr,
        "scale": model.scale,
        "threshold": model.threshold,
    }


def _tail_fraction(values: np.ndarray, threshold: float | None) -> float | None:
    if threshold is None or not math.isfinite(threshold):
        return None
    return float(np.count_nonzero(values > threshold) / values.size)


def _synthetic_study() -> dict[str, Any]:
    rng = np.random.default_rng(SYNTHETIC_SEED)
    vrng = np.random.default_rng(VALIDATION_SEED)
    distributions = {
        "gaussian": (
            rng.normal(loc=10.0, scale=2.0, size=SAMPLE_SIZE),
            vrng.normal(loc=10.0, scale=2.0, size=VALIDATION_SIZE),
            "Gaussian(loc=10, scale=2); true 3-sigma tail above median+3*scale=16 "
            "is about 0.00135",
        ),
        "lognormal": (
            rng.lognormal(mean=math.log(10.0), sigma=0.5, size=SAMPLE_SIZE),
            vrng.lognormal(mean=math.log(10.0), sigma=0.5, size=VALIDATION_SIZE),
            "Lognormal(median=10, sigma_log=0.5); Gaussian scale factors are not "
            "distribution-free and no tail calibration is claimed",
        ),
        "student_t3": (
            np.abs(10.0 + 2.0 * rng.standard_t(df=3.0, size=SAMPLE_SIZE)),
            np.abs(10.0 + 2.0 * vrng.standard_t(df=3.0, size=VALIDATION_SIZE)),
            "Heavy-tailed t(df=3) shifted to median 10 and folded to the "
            "nonnegative intensity domain as a diagnostic stress case; not a "
            "validated noise model",
        ),
    }
    comparison: dict[str, Any] = {}
    for name, (sample, validation, description) in distributions.items():
        per_estimator: dict[str, Any] = {}
        for estimator in BACKGROUND_ESTIMATORS:
            model = characterize_background(
                sample,
                origin="declared_background",
                estimator=estimator,  # type: ignore[arg-type]
                k=K,
                min_samples=8,
            )
            entry = _status_summary(model)
            entry["independent_validation_tail_fraction"] = _tail_fraction(
                validation, model.threshold
            )
            per_estimator[estimator] = entry
        comparison[name] = {
            "description": description,
            "estimators": per_estimator,
        }

    status_scenarios: dict[str, Any] = {}
    scenarios: dict[str, tuple[np.ndarray, dict[str, Any]]] = {
        "sparse_four_samples": (
            np.asarray([1.0, 2.0, 3.0, 4.0]),
            {"min_samples": 8},
        ),
        "zero_mad_constant_mode": (
            np.asarray([2.0] * 20),
            {"min_samples": 8},
        ),
        "zero_censored_70_percent": (
            np.concatenate([np.zeros(14), np.arange(1.0, 7.0)]),
            {"min_samples": 8, "zero_fraction_limit": 0.5},
        ),
        "saturated_20_percent": (
            np.concatenate([np.arange(1.0, 17.0), np.full(4, 100.0)]),
            {
                "min_samples": 8,
                "saturation_value": 100.0,
                "saturation_fraction_limit": 0.05,
            },
        ),
        "negative_values_present": (
            np.asarray([-1.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0]),
            {"min_samples": 8},
        ),
    }
    for name, (sample, kwargs) in scenarios.items():
        model = characterize_background(
            sample,
            origin="declared_background",
            estimator="mad_scaled",
            k=K,
            **kwargs,
        )
        status_scenarios[name] = _status_summary(model)

    return {
        "seed": SYNTHETIC_SEED,
        "validation_seed": VALIDATION_SEED,
        "sample_size": SAMPLE_SIZE,
        "validation_size": VALIDATION_SIZE,
        "k": K,
        "estimator_comparison": comparison,
        "status_scenarios": status_scenarios,
    }


def _real_fixture_study() -> dict[str, Any]:
    metadata = {
        "let7.mzML": {
            "upstream": "OpenMS NucleicAcidSearchEngine_1.mzML",
            "source": "https://github.com/OpenMS/OpenMS/blob/"
            "b4234c49110f80aee7b0adfb2a9ae6e01f441605/doc/pyopenms/src/"
            "data/NucleicAcidSearchEngine_1.mzML",
            "license": "BSD-3-Clause (see tests/data/acquisition/OpenMS-LICENSE.txt)",
            "representation": "centroid",
        },
        "yeast.mzML": {
            "upstream": "OpenMS SimpleSearchEngine_1.mzML",
            "source": "https://github.com/OpenMS/OpenMS/blob/"
            "b4234c49110f80aee7b0adfb2a9ae6e01f441605/doc/pyopenms/src/"
            "data/SimpleSearchEngine_1.mzML",
            "license": "BSD-3-Clause (see tests/data/acquisition/OpenMS-LICENSE.txt)",
            "representation": "centroid/unspecified",
        },
        "sparse-conversion.mzML": {
            "upstream": "OpenMS FileConverter_2_output.mzML",
            "source": "https://github.com/OpenMS/OpenMS/blob/"
            "b4234c49110f80aee7b0adfb2a9ae6e01f441605/src/tests/topp/"
            "FileConverter_2_output.mzML",
            "license": "BSD-3-Clause (see tests/data/acquisition/OpenMS-LICENSE.txt)",
            "representation": "unknown",
        },
    }
    files: dict[str, Any] = {}
    misuse_statuses: dict[str, int] = {}
    for name, info in metadata.items():
        path = ACQUISITION / name
        spectra = list(mzml.iter_spectra(path))
        records: list[dict[str, Any]] = []
        for ordinal, spectrum in enumerate(spectra):
            guarded = characterize_background(
                spectrum.intensity,
                origin="centroid_peaks",
                representation=spectrum.representation,
                estimator="mad_scaled",
                k=K,
                min_samples=8,
            )
            misuse = characterize_background(
                spectrum.intensity,
                origin="declared_background",
                representation=spectrum.representation,
                estimator="mad_scaled",
                k=K,
                min_samples=8,
            )
            misuse_statuses[misuse.status] = misuse_statuses.get(misuse.status, 0) + 1
            records.append(
                {
                    "ordinal": ordinal,
                    "spectrum_index": spectrum.index,
                    "ms_level": spectrum.ms_level,
                    "representation": spectrum.representation,
                    "n_values": int(np.asarray(spectrum.intensity).size),
                    "required_applicability": _status_summary(guarded),
                    "diagnostic_misuse_only_if_centroid_peaks_declared_background": (
                        _status_summary(misuse)
                    ),
                }
            )
        files[name] = {
            **info,
            "path": str(path.relative_to(ROOT)),
            "sha256": _sha256(path),
            "spectra": records,
        }
    return {
        "note": "The OpenMS fixtures are real experimental centroided peak "
        "distributions, not background ground truth. The guarded result is "
        "not_applicable_centroid_peak_list/unknown; the misuse block is a "
        "diagnostic counter-example only and is never a reported threshold.",
        "files": files,
        "diagnostic_misuse_status_counts": misuse_statuses,
    }


def build_report() -> dict[str, Any]:
    return {
        "schema": "msmcp.background_estimators_17.v1",
        "issue": 17,
        "purpose": "Deterministic software/estimator comparison; not analytical "
        "validation of instrument noise, fragment authenticity or purity.",
        "environment": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "platform": platform.platform(),
        },
        "synthetic": _synthetic_study(),
        "real_experimental_fixtures": _real_fixture_study(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    report = build_report()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
