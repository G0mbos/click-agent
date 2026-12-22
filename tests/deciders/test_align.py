"""Buchungstext angleichen (docs/SPEC-PLANER.md, Abschnitt 16): `align_text` und `AlignDecider`.

`align_text` liefert die erste Vorgabe, zu der der getippte Text als Ganzes passt (Groß-/Klein-
schreibung, ausgeschriebene Abkürzung ab 3 Buchstaben, „und“ statt „u.“), sonst den Text selbst.
`AlignDecider` wendet das nur auf `TypeText` an und vermerkt eine Änderung in der Begründung.
"""

from __future__ import annotations

import subprocess
import sys
from decimal import Decimal

import pytest
from gui_owl_fakes import context
from hypothesis import given
from hypothesis import strategies as st

from click_agent.core.protocols import Decision, DecisionContext, DecisionError, Usage
from click_agent.deciders.align import AlignDecider, align_text
from click_agent.domain.actions import Action, Click, Finish, Key, Point, RequestInput, TypeText

WERBUNG = "nicht abzugsfähige Betriebsausg. aus Werbe-, Repräs.- u. Reisekosten"
STROM = "Gas, Wasser, Strom (Verwaltung, Vertrieb)"
HINT = "(Text an Vorgabe angeglichen)"

# --- Passt ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "typed",
    [
        pytest.param(
            "nicht abzugsfähige Betriebsausgaben aus Werbe-, Repräs.- u. Reisekosten",
            id="betriebsausgaben",
        ),
        pytest.param("N" + WERBUNG[1:], id="nicht-gross"),
        pytest.param(
            "Nicht abzugsfähige Betriebsausgaben aus Werbe-, Repräs.- u. Reisekosten",
            id="gross-und-ausgeschrieben",
        ),
        pytest.param(
            "nicht abzugsfähige Betriebsausg. aus Werbe-, Repräsentations- u. Reisekosten",
            id="vor-bindestrich",
        ),
        pytest.param(
            "nicht abzugsfähige Betriebsausg. aus Werbe-, Repräs.- und Reisekosten", id="und"
        ),
        pytest.param(
            "NICHT ABZUGSFÄHIGE BETRIEBSAUSGABEN AUS WERBE-, REPRÄSENTATIONS- UND REISEKOSTEN",
            id="alles-zusammen-gross",
        ),
        pytest.param(WERBUNG, id="schon-exakt"),
    ],
)
def test_spelling_variants_become_the_expected_text(typed: str) -> None:
    assert align_text(typed, [WERBUNG]) == WERBUNG


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        pytest.param("Büromaterial", "Büromat.", id="ein-wort"),
        pytest.param("Abcd", "Abc.", id="drei-buchstaben-ein-weiterer"),
        pytest.param("Bürobedarf", "BÜRObed.", id="umlaut-gross"),
        pytest.param("Porto und Telefon", "Porto u. Telefon", id="und-in-der-mitte"),
        pytest.param("Porto UND Telefon", "Porto u. Telefon", id="und-gross"),
        pytest.param("gas, wasser, strom (verwaltung, vertrieb)", STROM, id="regex-zeichen"),
        pytest.param("RABATT 5% [A+B]* ^x$ a|b?", "Rabatt 5% [A+B]* ^x$ a|b?", id="regex-alle"),
    ],
)
def test_other_values_match_by_the_same_rules(typed: str, expected: str) -> None:
    assert align_text(typed, [expected]) == expected


def test_first_matching_value_wins() -> None:
    expected = ["Porto", "Büromat.", "Büromaterial"]
    assert align_text("büromaterial", expected) == "Büromat."


def test_values_that_do_not_match_are_skipped() -> None:
    assert align_text("Betriebsausgaben", ["Porto", STROM, "Betriebsausg."]) == "Betriebsausg."


# --- Passt nicht ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        pytest.param("Buchenkosten", "Buchführungskosten", id="verstuemmelt"),
        pytest.param("Betriebsausgaben Werbekosten", "Betriebsausg. aus Werbekosten", id="fehlt"),
        pytest.param("Porto und Verpackung", "Porto", id="zusatz-hinten"),
        pytest.param("Das Porto", "Porto", id="zusatz-vorn"),
        pytest.param("Büromaterial Papier", "Büromat.", id="zusatz-nach-abkuerzung"),
        pytest.param("Portokosten", "Porto", id="laenger-ohne-abkuerzung"),
        pytest.param("Fahrtkosten", "Reisekosten", id="anderes-wort"),
        pytest.param("Betreuungsausgaben", "Betriebsausg.", id="anderer-wortanfang"),
        pytest.param("Miete 2025", "Miete 2026", id="andere-ziffer"),
        pytest.param("Büromat1", "Büromat.", id="ziffer-statt-buchstabe"),
        pytest.param("Büromaterial2", "Büromat.", id="ziffer-nach-abkuerzung"),
        pytest.param("Gas Wasser, Strom", "Gas, Wasser, Strom", id="komma-fehlt"),
        pytest.param("Gas; Wasser", "Gas, Wasser", id="anderes-satzzeichen"),
        pytest.param("Werbe Kosten", "Werbe-Kosten", id="bindestrich-fehlt"),
        pytest.param("Porto  Telefon", "Porto Telefon", id="doppeltes-leerzeichen"),
        pytest.param("PortoTelefon", "Porto Telefon", id="leerzeichen-fehlt"),
        pytest.param(" Porto", "Porto", id="leerzeichen-vorn"),
        pytest.param("Porto\n", "Porto", id="zeilenumbruch-hinten"),
        pytest.param("Porto\tTelefon", "Porto Telefon", id="tabulator"),
        pytest.param("Betriebsausg.", "Betriebsausgaben", id="modell-kuerzt-ab"),
        pytest.param("Porto u. Telefon", "Porto und Telefon", id="modell-kuerzt-und-ab"),
        pytest.param("Betriebsausg", "Betriebsausg.", id="nur-punkt-fehlt"),
        pytest.param("Betriebsausgaben.", "Betriebsausg.", id="ausgeschrieben-mit-punkt"),
        pytest.param("Betriebsaus.", "Betriebsausg.", id="staerker-abgekuerzt"),
        pytest.param("Nummer 5", "Nr. 5", id="zwei-buchstaben"),
        pytest.param("Nrx 5", "Nr. 5", id="zwei-buchstaben-gleicher-anfang"),
        pytest.param("Seite 5", "S. 5", id="ein-buchstabe"),
        pytest.param("Porto unter Telefon", "Porto u. Telefon", id="unter-statt-u"),
        pytest.param("Porto u Telefon", "Porto u. Telefon", id="u-ohne-punkt"),
        pytest.param("Porto & Telefon", "Porto u. Telefon", id="kaufmaennisches-und"),
        pytest.param("Aund Telefon", "Au. Telefon", id="u-am-wortende"),
        pytest.param("GasX Wasser", "Gas. Wasser (a)", id="klammer-fehlt"),
        pytest.param("axb", "a.b", id="punkt-ist-kein-platzhalter"),
        pytest.param("", "Porto", id="leer"),
    ],
)
def test_content_differences_stay_visible(typed: str, expected: str) -> None:
    assert align_text(typed, [expected]) == typed


@pytest.mark.parametrize("typed", ["03.11.2026", "K-0815", "4910", "1000", "8,50"])
def test_other_fields_are_not_touched(typed: str) -> None:
    assert align_text(typed, [WERBUNG, STROM]) == typed


def test_without_expected_values_nothing_changes() -> None:
    assert align_text("Betriebsausgaben", []) == "Betriebsausgaben"


# --- Invarianten ----------------------------------------------------------------------------------

_LETTERS = "abgntuzäöüßABNUÄÖÜ"
_TOKEN = st.one_of(
    st.text(_LETTERS, min_size=1, max_size=6),
    st.text(_LETTERS, min_size=1, max_size=5).map(lambda word: word + "."),
    st.sampled_from(["u.", "und", "Repräs.-", "(a)", "12,50"]),
)
_PHRASE = st.lists(_TOKEN, min_size=1, max_size=5).map(" ".join)


@given(typed=st.text(), expected=st.lists(st.text(min_size=1), max_size=4))
def test_result_is_the_typed_text_or_an_expected_value(typed: str, expected: list[str]) -> None:
    assert align_text(typed, expected) in [typed, *expected]


@given(typed=_PHRASE, expected=st.lists(_PHRASE, max_size=4))
def test_result_for_similar_phrases_is_typed_or_expected_and_idempotent(
    typed: str, expected: list[str]
) -> None:
    once = align_text(typed, expected)
    assert once in [typed, *expected]
    assert align_text(once, expected) == once


@given(value=st.text(min_size=1))
def test_exact_text_is_unchanged(value: str) -> None:
    assert align_text(value, [value]) == value


@given(value=_PHRASE, extra=st.sampled_from([" x", "7", "!", ","]))
def test_appended_content_never_matches(value: str, extra: str) -> None:
    typed = value + extra
    assert align_text(typed, [value]) == typed


@given(
    words=st.lists(st.text("abgntz", min_size=3, max_size=6), min_size=1, max_size=5),
    ending=st.text("abgntz", min_size=1, max_size=6),
)
def test_written_out_abbreviations_always_match(words: list[str], ending: str) -> None:
    expected = " ".join(word + "." for word in words)
    typed = " ".join(word + ending for word in words)
    assert align_text(typed, [expected]) == expected


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        pytest.param("'abc' * 2000 + '!'", "'abc.' * 40", id="abkuerzungen-ohne-trennung"),
        pytest.param("'abcd ' * 5000 + '!'", "'abc. ' * 5000", id="lange-texte"),
        pytest.param("'a' * 50000 + '!'", "'aaa.'", id="ein-langes-wort"),
    ],
)
def test_long_texts_finish_quickly(typed: str, expected: str) -> None:
    """Eigener Prozess, weil sich eine explodierende Regex-Suche sonst nicht abbrechen lässt."""
    code = (
        "from click_agent.deciders.align import align_text\n"
        f"typed = {typed}\n"
        f"assert align_text(typed, [{expected}]) == typed\n"
    )
    done = subprocess.run(  # noqa: S603  (eigener Interpreter, fester Code)
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=30, check=False
    )
    assert done.returncode == 0, done.stderr[-500:]


# --- AlignDecider ---------------------------------------------------------------------------------


class FixedDecider:
    """Liefert immer dieselbe Entscheidung oder wirft den vorbereiteten Fehler."""

    def __init__(self, result: Decision | DecisionError) -> None:
        self.result = result
        self.contexts: list[DecisionContext] = []

    def decide(self, ctx: DecisionContext) -> Decision:
        self.contexts.append(ctx)
        if isinstance(self.result, DecisionError):
            raise self.result
        return self.result


def usage() -> Usage:
    return Usage(input_tokens=11, output_tokens=7, cost_usd=Decimal("0.02"))


def decide(action: Action, rationale: str = "Tippe den Text.") -> Decision:
    inner = FixedDecider(Decision(action=action, usage=usage(), rationale=rationale))
    return AlignDecider(inner, ["Büromat."]).decide(context())


def test_typed_text_is_aligned_and_noted_in_the_rationale() -> None:
    decision = decide(TypeText(text="büromaterial", expectation="Text steht im Feld"))
    assert decision.action == TypeText(text="Büromat.", expectation="Text steht im Feld")
    assert decision.usage == usage()
    assert decision.rationale == f"Tippe den Text. {HINT}"


def test_empty_rationale_gets_only_the_note() -> None:
    assert decide(TypeText(text="Büromaterial"), rationale="").rationale == HINT


@pytest.mark.parametrize("text", ["Büromat.", "Porto", "4910"])
@pytest.mark.parametrize("rationale", ["Tippe den Text.", ""])
def test_unchanged_text_leaves_the_decision_unchanged(text: str, rationale: str) -> None:
    action = TypeText(text=text)
    expected = Decision(action=action, usage=usage(), rationale=rationale)
    assert decide(action, rationale) == expected


def test_other_actions_are_not_touched() -> None:
    actions: list[Action] = [
        Click(point=Point(x=1, y=2)),
        Key(keys=("Tab",)),
        RequestInput(question="Büromaterial"),
        Finish(claimed="success", reason="Büromaterial"),
    ]
    for action in actions:
        expected = Decision(action=action, usage=usage(), rationale="Büromaterial")
        assert decide(action, "Büromaterial") == expected


def test_inner_decider_gets_the_same_context() -> None:
    inner = FixedDecider(Decision(action=TypeText(text="Porto"), usage=usage()))
    ctx = context()
    AlignDecider(inner, ["Porto"]).decide(ctx)
    assert inner.contexts == [ctx]


def test_decision_error_passes_through_with_usage() -> None:
    error = DecisionError("Leere Antwort des Modells", usage())
    with pytest.raises(DecisionError) as caught:
        AlignDecider(FixedDecider(error), ["Porto"]).decide(context())
    assert caught.value is error
    assert caught.value.usage == usage()
