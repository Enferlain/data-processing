"""The artist-name normalization ladder (bead data-processing-vqv).

Four rungs, each strictly derived from the raw spelling and never
replacing it:

- ``exact``      — the raw spelling, byte-for-byte
- ``nfkc``       — Unicode NFKC normalization plus full casefolding
- ``separator``  — NFKC-casefolded with underscore, hyphen, and space
                   made equivalent (mapped to one canonical separator)
- ``compact``    — NFKC-casefolded with all separators stripped

Qualifiers (``kagure_(karaguren)``) are part of the name at every rung —
the parenthetical is provider artist-tag syntax naming a distinct record,
and the ladder never destroys it.  Every output carries the raw spelling
alongside the derived key; the ladder is pure, deterministic, and
idempotent.

Name agreement is the weakest identity signal: rung membership is
recorded as weak evidence, never as confirmation.
"""

from __future__ import annotations

import unicodedata

RUNGS = ("exact", "nfkc", "separator", "compact")

# Separator equivalence at the ``separator`` rung: the booru families and
# the account platforms spell the same artist with underscores, hyphens,
# or spaces (``knox_is_not_dead`` / ``knox-is-not-dead`` / ``knox is not
# dead``).
_SEPARATORS = ("_", "-", " ")

_CANONICAL_SEPARATOR = "_"


def normalize_nfkc(name: str) -> str:
    """NFKC normalization plus full Unicode casefolding."""
    return unicodedata.normalize("NFKC", name).casefold()


def normalize_separator(name: str) -> str:
    """NFKC-casefolded with underscore, hyphen, and space equivalent."""
    normalized = normalize_nfkc(name)
    for separator in _SEPARATORS[1:]:
        normalized = normalized.replace(separator, _CANONICAL_SEPARATOR)
    return normalized


def normalize_compact(name: str) -> str:
    """NFKC-casefolded with every separator character stripped."""
    normalized = normalize_nfkc(name)
    return "".join(character for character in normalized if character not in _SEPARATORS)


_RUNG_FUNCTIONS = {
    "exact": str,
    "nfkc": normalize_nfkc,
    "separator": normalize_separator,
    "compact": normalize_compact,
}


def rung_key(name: str, rung: str) -> str:
    """The derived key for one name at one rung."""
    try:
        function = _RUNG_FUNCTIONS[rung]
    except KeyError:
        raise ValueError(f"unknown normalization rung: {rung}") from None
    return function(name)


def rung_keys(name: str) -> dict[str, str]:
    """All four rung keys for one name (the raw spelling is the exact key)."""
    return {rung: rung_key(name, rung) for rung in RUNGS}


def strongest_rung(name: str, other: str) -> str | None:
    """The strongest rung at which two raw spellings agree, or None.

    Rungs are ordered exact → nfkc → separator → compact; a stronger rung
    implies the weaker ones agree too (each rung derives from the same raw
    spelling), so the first agreement in ladder order is the strongest.
    """
    for rung in RUNGS:
        if rung_key(name, rung) == rung_key(other, rung):
            return rung
    return None
