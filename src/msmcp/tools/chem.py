"""Cheminformatics tools: adduct mass shifts &amp; isotope pattern prediction."""

from __future__ import annotations

import logging
import math
import re
from typing import Annotated, Any

from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from msmcp.protocol import ErrorCode, ProtocolError

logger = logging.getLogger("msmcp.tools.chem")

# ======================================================================
# Physical constants (exact masses, Da)
# ======================================================================
PROTIUM_MASS = 1.00782503223  # neutral ¹H atom
PROTON_MASS = 1.00727646688  # CODATA ¹H⁺ reference mass
# Adducts below use the stated neutral-atom/signed-electron convention.
ELECTRON_MASS = 0.00054857990907  # e⁻
NEUTRON_MASS = 1.00866491588  # n
MAX_FORMULA_ATOMS = 10_000
"""Maximum total atom count handled by the exact isotope convolution."""
MAX_IDENTIFIER_LENGTH = 4_096
"""Bound formula/SMILES input size before parsing or optional RDKit work."""

ADDUCT_PATTERN = r"^\[[A-Za-z0-9+-]+\][0-9]*[+-]$"
"""Wire-level syntax constraint for canonical adduct notation (case-insensitive)."""

# Neutral monoisotopic atomic masses used by the adduct table. These are kept
# separate from ionic masses so the signed charge correction is applied once.
_CARBON_ATOM_MASS = 12.00000000000
_NITROGEN_ATOM_MASS = 14.00307400443
_OXYGEN_ATOM_MASS = 15.99491461957
_SODIUM_ATOM_MASS = 22.98976928200
_POTASSIUM_ATOM_MASS = 38.96370648640
_CHLORINE_ATOM_MASS = 34.96885268200

# ======================================================================
# Known adducts — delta = (ion mass) - (neutral M mass) in Da.
#
# Consistent mass convention: write the adduct as its change in neutral-atom
# composition, then convert that composition to the stated net ionic charge by
# subtracting z * ELECTRON_MASS (z is signed). This neglects electron binding /
# ionisation energies, as do the tabulated exact-mass approximations here. Thus
# [M+2H]2+ is 2*H - 2*e, never 2*(H-e) - 2*e. Anions add electron mass because
# z is negative. Neutral losses use neutral atomic masses before charge correction.
# ======================================================================
_ADDUCT_DB: dict[str, dict[str, Any]] = {
    # --- positive mode -------------------------------------------------
    "[M+H]+": {
        "shift": PROTIUM_MASS - ELECTRON_MASS,
        "charge": 1,
        "polarity": "positive",
    },
    "[M+Na]+": {
        "shift": _SODIUM_ATOM_MASS - ELECTRON_MASS,
        "charge": 1,
        "polarity": "positive",
    },
    "[M+K]+": {
        "shift": _POTASSIUM_ATOM_MASS - ELECTRON_MASS,
        "charge": 1,
        "polarity": "positive",
    },
    "[M+NH4]+": {
        "shift": _NITROGEN_ATOM_MASS + 4 * PROTIUM_MASS - ELECTRON_MASS,
        "charge": 1,
        "polarity": "positive",
    },
    "[M+H-H2O]+": {
        "shift": PROTIUM_MASS - (2 * PROTIUM_MASS + _OXYGEN_ATOM_MASS) - ELECTRON_MASS,
        "charge": 1,
        "polarity": "positive",
    },
    "[M+2H]2+": {
        "shift": 2 * PROTIUM_MASS - 2 * ELECTRON_MASS,
        "charge": 2,
        "polarity": "positive",
    },
    "[M+3H]3+": {
        "shift": 3 * PROTIUM_MASS - 3 * ELECTRON_MASS,
        "charge": 3,
        "polarity": "positive",
    },
    "[M+2Na-H]+": {
        "shift": 2 * _SODIUM_ATOM_MASS - PROTIUM_MASS - ELECTRON_MASS,
        "charge": 1,
        "polarity": "positive",
    },
    # --- negative mode -------------------------------------------------
    "[M-H]-": {
        "shift": -PROTIUM_MASS + ELECTRON_MASS,
        "charge": -1,
        "polarity": "negative",
    },
    "[M+Cl]-": {
        "shift": _CHLORINE_ATOM_MASS + ELECTRON_MASS,
        "charge": -1,
        "polarity": "negative",
    },
    "[M+HCOO]-": {
        "shift": (
            PROTIUM_MASS + _CARBON_ATOM_MASS + 2 * _OXYGEN_ATOM_MASS + ELECTRON_MASS
        ),
        "charge": -1,
        "polarity": "negative",
    },
    "[M+CH3COO]-": {
        "shift": (
            2 * _CARBON_ATOM_MASS
            + 3 * PROTIUM_MASS
            + 2 * _OXYGEN_ATOM_MASS
            + ELECTRON_MASS
        ),
        "charge": -1,
        "polarity": "negative",
    },
    "[M-H2O-H]-": {
        "shift": -(2 * PROTIUM_MASS + 15.994914619) - PROTIUM_MASS + ELECTRON_MASS,
        "charge": -1,
        "polarity": "negative",
    },
    "[M+Na-2H]-": {
        "shift": _SODIUM_ATOM_MASS - 2 * PROTIUM_MASS + ELECTRON_MASS,
        "charge": -1,
        "polarity": "negative",
    },
}
"""Canonical adducts with exact-mass shifts."""


# ======================================================================
# Isotope database — (mass / Da, fractional abundance, Δn)
# Δn = nominal neutron-count offset from the monoisotopic isotope
# (e.g. ¹³C → +1, ³⁷Cl → +2).  M+1 / M+2 probabilities are built from
# Δn = 1 / Δn = 2 entries only.
# ======================================================================
_ISOTOPES: dict[str, list[tuple[float, float, int]]] = {
    "C": [(12.000000000, 0.9893, 0), (13.003354835, 0.0107, 1)],
    "H": [(1.007825032, 0.999885, 0), (2.014101778, 0.000115, 1)],
    "N": [(14.003074004, 0.99632, 0), (15.000108898, 0.00368, 1)],
    "O": [
        (15.994914619, 0.99757, 0),
        (16.999131756, 0.00038, 1),
        (17.999159612, 0.00205, 2),
    ],
    "S": [
        (31.972071174, 0.9493, 0),
        (32.971458909, 0.0076, 1),
        (33.967867004, 0.0429, 2),
    ],
    "Cl": [(34.968852690, 0.7578, 0), (36.965902580, 0.2422, 2)],
    "Br": [(78.918337600, 0.5069, 0), (80.916289700, 0.4931, 2)],
    "P": [(30.973761998, 1.0, 0)],
    "F": [(18.998403163, 1.0, 0)],
    "I": [(126.904467700, 1.0, 0)],
    "Na": [(22.989769280, 1.0, 0)],
    "K": [
        (38.963706490, 0.93258, 0),
        (39.963998170, 0.00012, 1),
        (40.961825260, 0.06730, 2),
    ],
    "Si": [
        (27.976926535, 0.9223, 0),
        (28.976494665, 0.0467, 1),
        (29.973770010, 0.0310, 2),
    ],
    "Fe": [
        (53.939609000, 0.05845, 0),
        (55.934936000, 0.91754, 2),
        (56.935393000, 0.02119, 3),
        (57.933274000, 0.00282, 4),
    ],
    "Se": [
        (73.922475934, 0.0089, 0),
        (75.919213700, 0.0937, 2),
        (76.919914200, 0.0763, 3),
        (77.917309100, 0.2377, 4),
        (79.916521800, 0.4961, 6),
        (81.916709500, 0.0873, 8),
    ],
}
"""Isotopes ordered by ascending mass; first entry = the reference isotope.

The first entry is the isotope the reported ``M`` row is built from, which is
the **lightest stable isotope** of each element.  For every element tabulated
here except Fe and Se that is also the most abundant isotope.  For Fe (⁵⁴Fe
5.85 % vs ⁵⁶Fe 91.75 %) and Se (⁷⁴Se 0.89 % vs ⁸⁰Se 49.61 %) it is not, so for
those elements the ``M`` row is not the most abundant isotopologue and the mass
quoted from it is not the IUPAC monoisotopic mass, which uses the most abundant
isotope.  :func:`_reference_isotope_note` states this in the report rather than
leaving a reader to discover it against a reference mass.
"""


# ======================================================================
# Pydantic schemas
# ======================================================================
class AdductInput(BaseModel):
    """Validated input for predict_adduct_offset."""

    adduct_string: str = Field(..., min_length=3, pattern=ADDUCT_PATTERN)


class IsotopeInput(BaseModel):
    """Validated input for annotate_isotopes."""

    identifier: str = Field(..., min_length=1, max_length=MAX_IDENTIFIER_LENGTH)
    is_smiles: bool = False
    isotopologues: int = Field(default=3, ge=1, le=10)


# ======================================================================
# Formula parser
# ======================================================================
_ELEMENT_RE = re.compile(r"([A-Z][a-z]?)(\d*)")


def _parse_formula(formula: str) -> dict[str, int]:
    """Parse a complete chemical formula string into element counts.

    Every input character must belong to a formula token. Repeated element
    symbols are permitted and their positive counts are accumulated.
    """
    composition: dict[str, int] = {}
    total_atoms = 0
    position = 0
    while position < len(formula):
        match = _ELEMENT_RE.match(formula, position)
        if match is None:
            if not composition:
                raise ValueError(f"Could not parse any elements from '{formula}'.")
            raise ValueError(
                f"Malformed formula '{formula}': unexpected text at position {position}."
            )

        el = match.group(1)
        count_str = match.group(2)
        try:
            count = int(count_str) if count_str else 1
        except ValueError as exc:
            raise ValueError(
                f"Invalid atom count for element '{el}' in formula '{formula}'."
            ) from exc
        if count <= 0:
            raise ValueError(
                f"Atom count for element '{el}' must be a positive integer "
                f"in formula '{formula}'."
            )
        if el not in _ISOTOPES:
            raise ValueError(f"Unknown element '{el}' in formula '{formula}'.")
        if total_atoms + count > MAX_FORMULA_ATOMS:
            raise ValueError(
                f"Formula '{formula}' exceeds the maximum of "
                f"{MAX_FORMULA_ATOMS} total atoms."
            )
        total_atoms += count
        composition[el] = composition.get(el, 0) + count
        position = match.end()

    if not composition:
        raise ValueError(f"Could not parse any elements from '{formula}'.")
    return composition


# ======================================================================
# Isotope pattern calculator
# ======================================================================
def _isotope_pattern(
    composition: dict[str, int],
    max_isotopologue: int = 3,
) -> list[tuple[float, float]]:
    """Compute theoretical isotopologue masses and relative abundances.

    Returns ``[(mass_Da, rel_abundance), ...]`` for ``M, M+1, ...`` up to
    ``max_isotopologue`` entries, normalised so the reference isotope is 1.0.
    The reference is the lightest stable isotope of each element (see
    ``_ISOTOPES``), which is the most abundant isotope for all tabulated
    elements except Fe and Se.

    The envelope is the **exact multinomial expansion** of every element's
    isotope pattern, convolved across all atoms: the coefficient of ``x**k`` in
    ``\u220f_element (\u03a3_isotope a_i \u00b7 x**\u0394n_i)**count`` is the relative abundance of
    the ``M+k`` isotopologue.  Doing the expansion in full means an element's
    whole isotope ladder contributes, including the \u0394n \u2265 3 isotopes the earlier
    \u0394n \u2264 2 shortcut dropped (\u2075\u2078Fe is \u0394n = 4, \u2078\u2070Se is \u0394n = 6).  Halogens are the
    clearest case: Cl and Br have no \u0394n = 1 isotope, so a dibromo compound's
    envelope is M, M+2, **M+4** (\u2248 1 : 2 : 1 for Br\u2082), which no \u0394n \u2264 2 shortcut
    can express.  Raise ``max_isotopologue`` to see those higher isotopologues.

    The mass reported for ``M+k`` is the abundance-weighted mean over every
    substitution combination that yields *k* extra neutrons (``k = 2`` is two
    \u00b9\u00b3C, *or* one \u00b9\u2078O, *or* one \u00b9\u00b3C plus one \u00b9\u2075N, ...), which is the
    unresolved peak a unit-resolution instrument reports; the fine structure is
    not resolved.  A substitution shifts the mass by the difference between the
    isotope and the monoisotopic mass of that *element* (\u00b9\u00b3C - \u00b9\u00b2C =
    +1.003355 Da), not by the neutron mass (1.008665 Da): using the neutron mass
    put M+1 about 5.3 mDa (~18 ppm at m/z 300) too high, outside the tolerance
    the rest of this project works to.
    """
    if type(max_isotopologue) is not int or not 1 <= max_isotopologue <= 10:
        raise ValueError("max_isotopologue must be an integer from 1 to 10")
    if not composition or any(
        type(count) is not int or count <= 0 for count in composition.values()
    ):
        raise ValueError("composition must contain positive integer atom counts")
    if sum(composition.values()) > MAX_FORMULA_ATOMS:
        raise ValueError(
            f"composition exceeds the maximum of {MAX_FORMULA_ATOMS} total atoms"
        )

    # --- monoisotopic mass ------------------------------------------------
    mono_mass = 0.0
    for el, count in composition.items():
        mono_mass += _ISOTOPES[el][0][0] * count

    # weight[k]        : relative abundance of exactly k extra neutrons
    # shift_weight[k]  : \u03a3 abundance \u00b7 \u0394mass over those combinations, so the
    #                    abundance-weighted mean shift is shift_weight[k]/weight[k].
    weight = [1.0] + [0.0] * (max_isotopologue - 1)
    shift_weight = [0.0] * max_isotopologue

    for el, count in composition.items():
        isotopes = _ISOTOPES[el]
        mono_el_mass = isotopes[0][0]
        # Normalize each atom's isotope probabilities by its monoisotopic
        # abundance. The final envelope is relative to M, so carrying the tiny
        # absolute probability of an all-monoisotope molecule is unnecessary and
        # can underflow for elements such as selenium.
        mono_abundance = isotopes[0][1]
        if not math.isfinite(mono_abundance) or mono_abundance <= 0.0:
            raise ValueError(f"invalid monoisotopic abundance for element {el!r}")
        atom = [
            (abund / mono_abundance, delta, mass - mono_el_mass)
            for mass, abund, delta in isotopes
        ]
        for _ in range(count):
            new_weight = [0.0] * max_isotopologue
            new_shift = [0.0] * max_isotopologue
            for k in range(max_isotopologue):
                wk = weight[k]
                sk = shift_weight[k]
                if wk == 0.0 and sk == 0.0:
                    continue
                for abund, delta, dm in atom:
                    k2 = k + delta
                    if k2 >= max_isotopologue:
                        continue
                    new_weight[k2] += wk * abund
                    new_shift[k2] += sk * abund + wk * abund * dm
            weight, shift_weight = new_weight, new_shift
            if not all(math.isfinite(value) for value in (*weight, *shift_weight)):
                raise ValueError(
                    "isotope convolution exceeded the finite numeric range"
                )

    # The relative-abundance normalization above leaves the monoisotopic
    # coefficient at one without multiplying tiny absolute probabilities.
    base = weight[0]
    if not math.isfinite(base) or base <= 0.0:
        raise ValueError("monoisotopic coefficient is not finite and positive")
    pattern: list[tuple[float, float]] = []
    for k in range(max_isotopologue):
        wk = weight[k]
        abund = wk / base
        mean_shift = (shift_weight[k] / wk) if wk else 0.0
        pattern.append((mono_mass + mean_shift, abund))
    return pattern


def _reference_isotope_note(composition: dict[str, int]) -> list[str]:
    """Name the elements whose reference isotope is not the most abundant one.

    The pattern is anchored on the lightest stable isotope of every element, so
    ``M`` is the lightest isotopologue.  For Fe and Se that isotope is a minor
    one, which makes the quoted monoisotopic mass differ from the IUPAC value by
    about 2 Da and 6 Da respectively.  The convention is deliberate and pinned
    by tests; naming the isotope each row is built from turns a silent
    discrepancy into a stated one.  Returns an empty list for a formula that does
    not contain such an element, so the common report is unchanged.
    """
    details: list[str] = []
    for element in sorted(composition):
        isotopes = _ISOTOPES[element]
        lightest = isotopes[0]
        most_abundant = max(isotopes, key=lambda isotope: isotope[1])
        if most_abundant[0] == lightest[0]:
            continue
        details.append(
            f"- {element}: M is the lightest stable isotope "
            f"({round(lightest[0])}{element}, {lightest[0]:.4f} Da, "
            f"{lightest[1] * 100:.2f} %); the most abundant is "
            f"{round(most_abundant[0])}{element} ({most_abundant[0]:.4f} Da, "
            f"{most_abundant[1] * 100:.2f} %, "
            f"{most_abundant[0] - lightest[0]:+.4f} Da)."
        )
    if not details:
        return []
    return [
        "",
        "**Reference-isotope convention.** M is the lightest stable isotope of "
        "each element and abundances are relative to it. For the element(s) "
        "below that is not the most abundant isotope, so the monoisotopic mass "
        "quoted above is not the IUPAC value (which uses the most abundant "
        "isotope):",
        "",
        *details,
    ]


# ======================================================================
# Public registration
# ======================================================================
def register_tools(mcp: Any) -> None:
    """Register cheminformatics tools on the supplied MCPServer *mcp* instance."""

    # ------------------------------------------------------------------
    # Tool: predict_adduct_offset
    # ------------------------------------------------------------------
    @mcp.tool(
        title="Predict Adduct Mass Offset",
        annotations=ToolAnnotations(
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    def predict_adduct_offset(
        adduct_string: Annotated[
            str,
            Field(
                min_length=3,
                pattern=ADDUCT_PATTERN,
                description=(
                    "Adduct notation, e.g. '[M+H]+', '[M-H]-' or '[M+Na]+'. "
                    "Must match a canonical bracketed adduct form such as "
                    "'[M+H]+' or '[M+2H]2+' and be one of the supported "
                    "instrument-standard adducts (case-insensitive)."
                ),
            ),
        ],
    ) -> str:
        """Return the exact mass shift that a standard ionisation adduct adds to a neutral molecule.

        Use this to convert a neutral monoisotopic mass into the expected
        precursor m/z for a given ionisation pathway, or to check whether an
        adduct assignment is physically plausible.

        Returns the adduct polarity, charge state, exact mass shift in daltons
        (Da), and the formula for the resulting m/z offset.  Note that for a
        charge state of 1 the reported shift is the direct m/z offset, whereas
        for higher charge states the shift must be divided by the absolute
        charge (the returned offset formula already shows this).

        Only canonical adduct notations from a fixed table are accepted (e.g.
        '[M+H]+', '[M+Na]+', '[M+NH4]+', '[M+H-H2O]+', '[M+2H]2+', '[M-H]-',
        '[M+Cl]-', '[M+HCOO]-'); matching is case-insensitive.  Any other
        string is rejected and the supported adducts are listed, so do not
        invent an adduct that is not offered there.  The adduct string must be
        at least 3 characters long.
        """
        _ = AdductInput(adduct_string=adduct_string)
        canonical = adduct_string.strip()

        entry = _ADDUCT_DB.get(canonical)
        if entry is None:
            # Try case-insensitive fallback
            lower_map = {k.lower(): (k, v) for k, v in _ADDUCT_DB.items()}
            fallback = lower_map.get(canonical.lower())
            if fallback is not None:
                canonical, entry = fallback
            else:
                logger.warning("Rejected non-standard adduct")
                known = "\n".join(f"  {a}" for a in _ADDUCT_DB)
                raise ProtocolError(
                    ErrorCode.INVALID_ADDUCT,
                    "The supplied adduct string is not a recognised ionisation "
                    "adduct. Supported adducts are:\n" + known,
                    recovery=(
                        "Provide a canonical adduct string from the supported "
                        "list above."
                    ),
                    field_paths=("adduct_string",),
                )

        shift = entry["shift"]
        charge = entry["charge"]
        polarity = entry["polarity"]

        # Build a human-readable offset equation
        sign = "+" if shift >= 0 else "-"
        abs_shift = abs(shift)
        if charge == 1:
            offset_expr = f"M {sign} {abs_shift:.6f} Da"
        else:
            offset_expr = f"(M {sign} {abs_shift:.6f}) / |{charge}| Da"

        logger.info(
            "predict_adduct_offset(%r) → %+.6f Da (charge %+d)",
            adduct_string,
            shift,
            charge,
        )

        return (
            f"Adduct: {canonical}\n"
            f"Polarity: {polarity}\n"
            f"Charge state: {charge:+d}\n"
            f"Exact mass shift (Δ): {shift:+.6f} Da\n"
            f"m/z offset for neutral M: {offset_expr}\n\n"
            f"Formula:  m/z = {offset_expr}"
        )

    # ------------------------------------------------------------------
    # Tool: annotate_isotopes
    # ------------------------------------------------------------------
    @mcp.tool(
        title="Annotate Isotope Pattern",
        annotations=ToolAnnotations(
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    def annotate_isotopes(
        identifier: Annotated[
            str,
            Field(
                min_length=1,
                max_length=MAX_IDENTIFIER_LENGTH,
                description=(
                    f"Chemical formula (e.g. 'C6H12O6') or SMILES string, "
                    f"depending on is_smiles; maximum {MAX_IDENTIFIER_LENGTH} characters."
                ),
            ),
        ],
        is_smiles: Annotated[
            bool,
            Field(
                description=(
                    "Set to True when identifier is a SMILES string; leave "
                    "False when it is a chemical formula."
                ),
            ),
        ] = False,
        isotopologues: Annotated[
            int,
            Field(
                ge=1,
                le=10,
                description="How many isotopologue rows to return, from M up "
                "to M+(isotopologues-1). Default 3 (M, M+1, M+2). Raise it for "
                "halogen-rich formulas, whose diagnostic M+4 peak needs more "
                "rows.",
            ),
        ] = 3,
    ) -> str:
        """Predict the theoretical isotope pattern (M, M+1, ...) of a compound.

        Use this to obtain isotopologue masses and relative abundances, for
        example to check a measured isotope envelope against a proposed
        molecular formula or to confirm a monoisotopic mass.

        Returns the monoisotopic mass in daltons (Da) and a Markdown table
        giving the theoretical mass and relative abundance of each isotopologue
        from M up to M+(isotopologues-1), normalised so that the monoisotopic
        peak is 1.0000.  The envelope is the exact multinomial expansion of each
        element's isotopes, so it handles the full isotope ladder: a chlorine-
        or bromine-rich formula carries its signal in M+2 and M+4 (Cl and Br
        have no single-neutron isotope), while ordinary C/H/N/O compounds
        concentrate it in M+1 and M+2.  Raise `isotopologues` to reveal the
        higher peaks a halogen-rich formula carries.

        Each element's envelope is anchored on its lightest stable isotope, so
        the M row is the lightest isotopologue.  For Fe- and Se-containing
        formulas the response states that the most abundant isotope is heavier,
        and that the quoted monoisotopic mass is therefore not the IUPAC value
        built from the most abundant isotope.

        Pass a chemical formula as the identifier by default (for example
        'C6H12O6'); set is_smiles=True only when the identifier is a SMILES
        string.  SMILES resolution requires the optional RDKit dependency: if
        it is missing, the tool raises a structured MISSING_DEPENDENCY error
        and the formula should be supplied instead.  The identifier must be at least one character long, and only
        elements with tabulated isotope data are supported (C, H, N, O, S, P,
        F, Cl, Br, I, Na, K, Si, Fe, Se) - any other element returns an error.
        Formulae are limited to 10,000 total atoms so the exact expansion remains
        bounded for the small-molecule use case.
        """
        _ = IsotopeInput(
            identifier=identifier,
            is_smiles=is_smiles,
            isotopologues=isotopologues,
        )

        # --- SMILES → formula conversion -----------------------------------
        if is_smiles:
            if not _rdkit_available():
                logger.info("RDKit is not installed; refusing SMILES conversion.")
                raise ProtocolError(
                    ErrorCode.MISSING_DEPENDENCY,
                    "SMILES-to-formula conversion requires the optional RDKit "
                    "dependency. Supply a formula such as 'C6H12O6' with "
                    "is_smiles=False, or install the chem extra.",
                    recovery=(
                        "Install the optional chem extra (`uv sync --extra chem` "
                        "or `pip install 'msmcp[chem]'`), or compute the formula "
                        "and resubmit with is_smiles=False."
                    ),
                    category="unsupported_operation",
                    field_paths=("identifier", "is_smiles"),
                )
            formula = _smiles_to_formula(identifier)
            if formula is None:
                logger.warning("RDKit rejected SMILES")
                raise ProtocolError(
                    ErrorCode.INVALID_SMILES,
                    "The identifier is not a valid SMILES string.",
                    recovery=(
                        "Provide a valid SMILES string with is_smiles=True, or "
                        "supply a chemical formula with is_smiles=False."
                    ),
                    field_paths=("identifier",),
                )
            logger.info(
                "SMILES conversion succeeded for %d characters", len(identifier)
            )
        else:
            formula = identifier.strip()

        # --- parse formula --------------------------------------------------
        try:
            composition = _parse_formula(formula)
            pattern = _isotope_pattern(composition, max_isotopologue=isotopologues)
        except ValueError as exc:
            logger.warning("Formula/isotope calculation failed: %s", exc)
            detail = str(exc)
            if "exceeds the maximum" in detail:
                message = (
                    "The chemical formula exceeds the maximum of "
                    f"{MAX_FORMULA_ATOMS} total atoms."
                )
                recovery = "Use a smaller molecular formula."
            elif "Unknown element" in detail:
                message = (
                    "The chemical formula contains an element without "
                    "tabulated isotope data."
                )
                recovery = (
                    "Use only supported elements: C, H, N, O, S, P, F, Cl, Br, "
                    "I, Na, K, Si, Fe, Se."
                )
            elif "malformed" in detail.lower() or "Could not parse" in detail:
                message = "The identifier is not a valid chemical formula."
                recovery = (
                    "Provide a plain chemical formula such as 'C6H12O6', or "
                    "set is_smiles=True with a valid SMILES string."
                )
            elif "Atom count" in detail or "Invalid atom count" in detail:
                message = (
                    "The chemical formula has an invalid atom count; every "
                    "element count must be a positive integer."
                )
                recovery = "Use positive numeric atom counts in the formula."
            else:
                message = "The isotope pattern could not be computed for this input."
                recovery = "Check the chemical formula and isotopologues value."
            raise ProtocolError(
                ErrorCode.INVALID_FORMULA,
                message,
                recovery=recovery,
                field_paths=("identifier",),
            ) from None

        # --- compute isotope pattern ----------------------------------------

        # --- render Markdown table ------------------------------------------
        lines = [
            f"## Isotope Pattern: {formula}",
            "",
            f"Monoisotopic mass: **{pattern[0][0]:.4f} Da**",
            "",
            "| Isotopologue | Theoretical Mass (Da) | Relative Abundance |",
            "|-------------|----------------------|--------------------|",
        ]
        labels = ["M"] + [f"M+{k}" for k in range(1, isotopologues)]
        for (mass, abund), label in zip(pattern, labels, strict=True):
            lines.append(f"| {label:<11} | {mass:>20.4f} | {abund:>18.4f} |")

        lines.extend(
            [
                "",
                "*Abundances are normalised to the monoisotopic peak (M = 1.0000).*",
                *_reference_isotope_note(composition),
            ]
        )

        logger.info(
            "annotate_isotopes(%r, smiles=%s) → %d isotopologues",
            identifier,
            is_smiles,
            len(pattern),
        )

        return "\n".join(lines)


# ======================================================================
# Internal helpers
# ======================================================================
def _rdkit_available() -> bool:
    """Return True when the optional RDKit dependency can be imported."""
    try:
        from rdkit import Chem  # type: ignore[import-untyped]  # noqa: F401
    except ImportError:
        return False
    return True


def _smiles_to_formula(smiles: str) -> str | None:
    """Convert a valid SMILES to a formula using optional RDKit only.

    Fail closed when RDKit is unavailable, rejects the input, or fails during
    conversion. Formula strings are accepted only through the explicit
    ``is_smiles=False`` interface; a SMILES string is never treated as a formula.
    """
    try:
        from rdkit import Chem  # type: ignore[import-untyped]

        mol = Chem.MolFromSmiles(smiles)
        if mol is None:
            logger.warning("RDKit rejected SMILES %r", smiles)
            return None

        from collections import Counter

        mol_with_h = Chem.AddHs(mol)
        counts = Counter(atom.GetSymbol() for atom in mol_with_h.GetAtoms())
        hill_order = sorted(
            counts.keys(),
            key=lambda el: (0 if el == "C" else 1 if el == "H" else 2, el),
        )
        return "".join(
            f"{element}{counts[element] if counts[element] > 1 else ''}"
            for element in hill_order
        )
    except ImportError:
        logger.info("RDKit is not installed; refusing SMILES conversion.")
        return None
    except Exception as exc:
        logger.warning("RDKit SMILES conversion failed: %s", exc)
        return None
