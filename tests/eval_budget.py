"""Checkout-root normalisation for the evaluation context-budget measurement.

The budget in ``notebooks/eval_msmcp.ipynb`` measures each tool response as a
host receives it.  Provenance and artifact paths embed the checkout root, so the
same commit measures differently in checkouts at different locations.

This module replaces only the verified checkout-root prefix with a fixed
placeholder, so a regression comparison does not depend on where the repository
lives.  The normalised figure is a comparability measure.  It is not the number
of bytes an MCP client receives, and it is never used to change a response.
"""

from __future__ import annotations

import json
import re

CHECKOUT_PLACEHOLDER = "<msmcp-checkout>"

# The root is replaced only as a whole path prefix: it must not follow a
# character that could continue a path segment (so ``/x/MSMCP`` does not match
# inside ``/y/x/MSMCP``), and it must be followed by a separator, a delimiter
# or the end of the text (so ``/x/MSMCP`` does not match ``/x/MSMCP-old``).
_NOT_PATH_BEFORE = r"(?<![A-Za-z0-9_.\-])"
_PATH_BOUNDARY_AFTER = r"(?=[/\\\"'\s,)\]}]|$)"

_WINDOWS_LIKE = re.compile(r"^[A-Za-z]:|\\")


def root_variants(root: str) -> tuple[str, ...]:
    """Spellings the checkout root can take inside a serialised response.

    The root is included as given and JSON-escaped, since a Windows path's
    backslashes are doubled inside JSON.  A Windows-looking root is also
    included with forward slashes, because some producers emit ``as_posix()``
    paths.  Longest first, so a root is never shadowed by a prefix of itself.
    """
    if not root:
        raise ValueError("checkout root must be a non-empty string")
    forms = {root}
    if _WINDOWS_LIKE.search(root):
        forms.add(root.replace("\\", "/"))
    escaped = {json.dumps(form)[1:-1] for form in forms}
    return tuple(sorted(forms | escaped, key=len, reverse=True))


def normalise_checkout_root(text: str, root: str) -> str:
    """Replace each whole-path occurrence of *root* with the placeholder.

    Idempotent: a second call finds nothing left to replace.
    """
    normalised = text
    for variant in root_variants(root):
        pattern = _NOT_PATH_BEFORE + re.escape(variant) + _PATH_BOUNDARY_AFTER
        normalised = re.sub(pattern, CHECKOUT_PLACEHOLDER, normalised)
    return normalised


def measured_bytes(text: str) -> int:
    """Length of *text* in UTF-8 bytes."""
    return len(text.encode("utf-8"))
