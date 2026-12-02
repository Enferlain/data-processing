"""The artist-name normalization ladder (bead data-processing-vqv).

Four rungs measured per name — exact, NFKC-casefolded,
separator-equivalent, compact — with raw spellings and qualifiers
preserved at every rung.  The audit's alias shapes pin the behavior:
``knoxisnotdead`` ↔ ``knox_is_not_dead`` (separator equivalence) and
``kagure`` vs ``kagure_(karaguren)`` (qualifiers are part of the name).
"""

from __future__ import annotations

import pytest

from media_catalog.lexical import (
    RUNGS,
    normalize_compact,
    normalize_nfkc,
    normalize_separator,
    rung_key,
    rung_keys,
    strongest_rung,
)


def test_exact_rung_is_the_raw_spelling() -> None:
    assert rung_key("Knox_Is_Not_Dead", "exact") == "Knox_Is_Not_Dead"
    assert rung_key("kagure_(karaguren)", "exact") == "kagure_(karaguren)"


def test_nfkc_rung_casefolds_but_keeps_separators() -> None:
    assert normalize_nfkc("KnoxIsNotDead") == "knoxisnotdead"
    assert normalize_nfkc("Knox_Is_Not_Dead") == "knox_is_not_dead"
    # Full-width ASCII folds to its compatibility form.
    assert normalize_nfkc("ｋｎｏｘ") == "knox"  # noqa: RUF001


def test_separator_rung_makes_underscore_hyphen_space_equivalent() -> None:
    assert (
        normalize_separator("knox_is_not_dead")
        == normalize_separator("knox-is-not-dead")
        == normalize_separator("knox is not dead")
        == "knox_is_not_dead"
    )
    # The audit's alias shape agrees at this rung.
    assert normalize_separator("knoxisnotdead") == "knoxisnotdead"
    assert normalize_separator("knox_is_not_dead") != normalize_separator("knoxisnotdead")


def test_compact_rung_strips_all_separators() -> None:
    assert (
        normalize_compact("knox_is_not_dead")
        == normalize_compact("knox-is-not-dead")
        == normalize_compact("knox is not dead")
        == normalize_compact("knoxisnotdead")
        == "knoxisnotdead"
    )


def test_qualifiers_are_never_destroyed() -> None:
    # ``kagure`` and ``kagure_(karaguren)`` are DISTINCT records on the
    # provider: the qualifier is part of the name at every rung.
    for rung in RUNGS:
        assert rung_key("kagure", rung) != rung_key("kagure_(karaguren)", rung), rung
    # And the qualified form keeps its parenthetical through compact.
    assert normalize_compact("kagure_(karaguren)") == "kagure(karaguren)"


def test_rung_keys_carries_all_rungs() -> None:
    keys = rung_keys("Knox-Is-Not-Dead")
    assert set(keys) == set(RUNGS)
    assert keys["exact"] == "Knox-Is-Not-Dead"
    assert keys["nfkc"] == "knox-is-not-dead"
    assert keys["separator"] == "knox_is_not_dead"
    assert keys["compact"] == "knoxisnotdead"


def test_strongest_rung_orders_agreement() -> None:
    # Exact agreement is the strongest rung.
    assert strongest_rung("butterchalk", "butterchalk") == "exact"
    # Case-only difference agrees at nfkc (the first rung where they meet).
    assert strongest_rung("ButterChalk", "butterchalk") == "nfkc"
    # Separator-only difference agrees at the separator rung.
    assert strongest_rung("knox_is_not_dead", "knox-is-not-dead") == "separator"
    # The audit's alias shape needs compact.
    assert strongest_rung("knoxisnotdead", "knox_is_not_dead") == "compact"
    # Distinct records never agree.
    assert strongest_rung("kagure", "kagure_(karaguren)") is None


def test_rung_key_rejects_unknown_rungs() -> None:
    with pytest.raises(ValueError, match="unknown normalization rung"):
        rung_key("x", "fuzzy")


def test_ladder_is_idempotent() -> None:
    for name in ("Kagure", "kagure_(karaguren)", "ＢＣｈａｌｋ"):  # noqa: RUF001
        once = rung_keys(name)
        assert rung_keys(once["exact"]) == once
