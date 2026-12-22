"""Zufallswerte und Splitgruppen des Generators (docs/SPEC-TRAININGSDATEN.md, Abschnitte 6/7).

Unit- und Property-Tests für `erzeuge_werte`: Formate, Bereiche, Kontogruppen je Split.
"""

from __future__ import annotations

import datetime
import random
import re
from decimal import Decimal
from typing import get_args

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from click_agent.generator import Konto, Split, erzeuge_werte
from click_agent.planfile import Placeholder
from click_agent.values import normalize

KONTEN = (
    Konto(code="4120", text="Gehälter", zurueckgehalten=False),
    Konto(code="4190", text="Aushilfslöhne", zurueckgehalten=True),
    Konto(code="4210", text="Miete und Nebenkosten", zurueckgehalten=False),
    Konto(code="4520", text="Kfz-Versicherungen", zurueckgehalten=True),
    Konto(code="4910", text="Porto", zurueckgehalten=False),
)
SPLITS: tuple[Split, ...] = get_args(Split.__value__)
NICHT_ZURUECK = {(k.code, k.text) for k in KONTEN if not k.zurueckgehalten}
NUR_ZURUECK = {(k.code, k.text) for k in KONTEN if k.zurueckgehalten}
GRUPPE: dict[str, set[tuple[str, str]]] = {
    "training": NICHT_ZURUECK,
    "messung-a": NICHT_ZURUECK,
    "messung-b": NUR_ZURUECK,
    "messung-c": NICHT_ZURUECK,
    "messung-c2": NICHT_ZURUECK,
    "messung-d": NICHT_ZURUECK,
}


def _rng(seed: int) -> random.Random:
    return random.Random(seed)  # noqa: S311 (Testdaten, kein Krypto; Generator verlangt Random)


DATUM = re.compile(r"[0-9]{2}\.[0-9]{2}\.2026")
BELEG = re.compile(r"K-[0-9]{4}")
BETRAG = re.compile(r"[0-9]{1,3},[0-9]{2}")


def test_split_literal_has_exactly_the_six_specified_splits() -> None:
    assert set(SPLITS) == {
        "training",
        "messung-a",
        "messung-b",
        "messung-c",
        "messung-c2",
        "messung-d",
    }


def _pruefe_formate(werte: dict[str, str]) -> None:
    assert set(werte) == {"datum", "beleg", "text", "gegenkonto", "betrag"}
    assert DATUM.fullmatch(werte["datum"])
    datum = datetime.datetime.strptime(werte["datum"], "%d.%m.%Y").date()
    assert datum.year == 2026
    assert BELEG.fullmatch(werte["beleg"])
    assert 1 <= int(werte["beleg"][2:]) <= 9999
    assert BETRAG.fullmatch(werte["betrag"])
    assert Decimal("0.50") <= Decimal(werte["betrag"].replace(",", ".")) <= Decimal("500.00")
    # Werte sind schon normalisiert: die Zuordnung (values.normalize) ändert sie nicht.
    assert (
        normalize(Placeholder(beschreibung="d", format="datum"), werte["datum"]) == werte["datum"]
    )
    assert (
        normalize(Placeholder(beschreibung="b", format="betrag"), werte["betrag"])
        == (werte["betrag"])
    )


@settings(deadline=None, max_examples=200)
@given(seed=st.integers(), split=st.sampled_from(SPLITS))
def test_values_have_valid_formats_for_any_seed(seed: int, split: Split) -> None:
    _pruefe_formate(erzeuge_werte(_rng(seed), KONTEN, split))


@settings(deadline=None, max_examples=200)
@given(seed=st.integers(), split=st.sampled_from(SPLITS))
def test_account_and_text_come_from_the_same_account_of_the_split_group(
    seed: int, split: Split
) -> None:
    werte = erzeuge_werte(_rng(seed), KONTEN, split)
    assert (werte["gegenkonto"], werte["text"]) in GRUPPE[split]


@settings(deadline=None, max_examples=50)
@given(seed=st.integers(), split=st.sampled_from(SPLITS))
def test_same_seed_gives_same_values(seed: int, split: Split) -> None:
    erste = erzeuge_werte(_rng(seed), KONTEN, split)
    zweite = erzeuge_werte(_rng(seed), KONTEN, split)
    assert erste == zweite


@pytest.mark.parametrize("split", ["training", "messung-a", "messung-c", "messung-c2", "messung-d"])
def test_non_b_splits_never_use_held_out_account(split: Split) -> None:
    rng = _rng(7)
    codes = {erzeuge_werte(rng, KONTEN, split)["gegenkonto"] for _ in range(300)}
    assert codes == {code for code, _ in NICHT_ZURUECK}


def test_split_b_uses_only_held_out_accounts() -> None:
    rng = _rng(7)
    codes = {erzeuge_werte(rng, KONTEN, "messung-b")["gegenkonto"] for _ in range(300)}
    assert codes == {code for code, _ in NUR_ZURUECK}


def test_values_vary_across_draws() -> None:
    rng = _rng(42)
    werte = [erzeuge_werte(rng, KONTEN, "training") for _ in range(200)]
    for name in ("datum", "beleg", "betrag"):
        assert len({w[name] for w in werte}) > 50, name


def test_amounts_and_dates_cover_the_range() -> None:
    rng = _rng(3)
    werte = [erzeuge_werte(rng, KONTEN, "messung-a") for _ in range(2000)]
    betraege = [Decimal(w["betrag"].replace(",", ".")) for w in werte]
    assert min(betraege) < Decimal(50)
    assert max(betraege) > Decimal(450)
    monate = {w["datum"][3:5] for w in werte}
    assert len(monate) == 12


def test_single_account_in_group_is_always_chosen() -> None:
    konten = (
        Konto(code="4120", text="Gehälter", zurueckgehalten=False),
        Konto(code="4190", text="Aushilfslöhne", zurueckgehalten=True),
    )
    rng = _rng(1)
    for _ in range(20):
        werte = erzeuge_werte(rng, konten, "messung-b")
        assert (werte["gegenkonto"], werte["text"]) == ("4190", "Aushilfslöhne")
