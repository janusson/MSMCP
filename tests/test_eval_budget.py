"""Regression tests for the eval budget's checkout-root normalisation."""

from __future__ import annotations

import json

from eval_budget import (
    CHECKOUT_PLACEHOLDER,
    measured_bytes,
    normalise_checkout_root,
    root_variants,
)

SHORT_ROOT = "/work/MSMCP"
LONG_ROOT = "/private/tmp/some-scratch-area/nested/checkout-with-a-long-name/MSMCP"


def _payload(root: str) -> str:
    """A response shaped like the real ones: provenance and artifact paths."""
    return json.dumps(
        {
            "provenance": {"source": f"{root}/notebooks/.eval_artifacts/a.mzML"},
            "hits": [f"{root}/notebooks/.eval_artifacts/b.mzML"],
            "note": "no path here",
        }
    )


def test_equivalent_payloads_under_different_roots_normalise_identically() -> None:
    short, long = _payload(SHORT_ROOT), _payload(LONG_ROOT)

    assert len(long) > len(short)
    assert normalise_checkout_root(short, SHORT_ROOT) == normalise_checkout_root(
        long, LONG_ROOT
    )
    assert measured_bytes(normalise_checkout_root(long, LONG_ROOT)) == measured_bytes(
        normalise_checkout_root(short, SHORT_ROOT)
    )


def test_only_the_checkout_root_is_replaced() -> None:
    text = _payload(SHORT_ROOT)
    normalised = normalise_checkout_root(text, SHORT_ROOT)

    assert SHORT_ROOT not in normalised
    assert f"{CHECKOUT_PLACEHOLDER}/notebooks/.eval_artifacts/a.mzML" in normalised
    assert "no path here" in normalised


def test_windows_root_is_matched_in_json_escaped_form() -> None:
    windows_root = "C:\\Users\\dev\\MSMCP"
    posix_root = "/Users/dev/MSMCP"

    windows_text = _payload(windows_root)
    assert "\\\\" in windows_text  # JSON doubles the backslashes

    assert normalise_checkout_root(windows_text, windows_root) == (
        normalise_checkout_root(_payload(posix_root), posix_root)
    )


def test_forward_slash_form_of_a_windows_root_is_matched() -> None:
    windows_root = "C:\\Users\\dev\\MSMCP"
    text = json.dumps({"source": "C:/Users/dev/MSMCP/notebooks/a.mzML"})

    normalised = normalise_checkout_root(text, windows_root)
    assert "C:/Users" not in normalised
    assert CHECKOUT_PLACEHOLDER in normalised


def test_lookalike_paths_are_not_replaced() -> None:
    lookalikes = [
        f"{SHORT_ROOT}-old/notebooks/a.mzML",  # longer name, same prefix
        "/other/work/MSMCP/notebooks/a.mzML",  # root embedded after a segment
        f"prefix{SHORT_ROOT}/a.mzML",  # root glued to a preceding word
    ]
    for text in lookalikes:
        assert normalise_checkout_root(text, SHORT_ROOT) == text


def test_normalisation_is_idempotent() -> None:
    once = normalise_checkout_root(_payload(LONG_ROOT), LONG_ROOT)
    assert normalise_checkout_root(once, LONG_ROOT) == once


def test_text_without_the_root_is_unchanged() -> None:
    text = json.dumps({"tool": "ping", "status": "ok"})
    assert normalise_checkout_root(text, LONG_ROOT) == text


def test_longer_root_is_not_shadowed_by_a_prefix_of_itself() -> None:
    nested = "/work/MSMCP/deeper"
    assert root_variants(nested)[0] == nested  # longest form is tried first
    text = json.dumps({"a": f"{nested}/x.mzML"})
    assert normalise_checkout_root(text, nested) == json.dumps(
        {"a": f"{CHECKOUT_PLACEHOLDER}/x.mzML"}
    )


def test_measured_bytes_counts_utf8_bytes_not_characters() -> None:
    assert measured_bytes("abc") == 3
    assert measured_bytes("⚠") == 3  # one character, three UTF-8 bytes
