"""schritte.txt einlesen (click_agent.fromrecording.parse_schritte, Baustein 20).

Unit (Arten, Ziel-Bereinigung, Kommentare), Fehlerfälle (Nummerierung, fehlende Zeilen,
nicht unterstützte Arten, kaputter Text ohne Inhalt in der Meldung), Property-based
(Rundlauf über das Textformat; rohe Ausgabe von `render_text` wird immer abgelehnt).
"""

from __future__ import annotations

import json
import re
from typing import Literal

import pytest
from fromrecording_helpers import DASH, corrected_barbuchung, doc
from hypothesis import given, settings
from hypothesis import strategies as st

from click_agent.fromrecording import SchritteError, parse_schritte
from click_agent.planfile import (
    ClickStep,
    DoubleClickStep,
    KeyStep,
    PlanStep,
    TypeTextStep,
    WaitStep,
)
from click_agent.recording import Step, render_text

WHERE = re.compile(r"(Schritt|Zeile) \d+")


# --- Arten ----------------------------------------------------------------------------------------


def test_click_becomes_click_step_with_target() -> None:
    assert parse_schritte(doc([("Klick", "Save button")])) == (
        ClickStep(kind="click", target="Save button"),
    )


def test_double_click_becomes_double_click_step() -> None:
    assert parse_schritte(doc([("Doppelklick", "Account row Cash")])) == (
        DoubleClickStep(kind="double_click", target="Account row Cash"),
    )


def test_text_is_json_decoded_into_type_text_step() -> None:
    assert parse_schritte(doc([("Text", '"{datum}"')])) == (
        TypeTextStep(kind="type_text", text="{datum}"),
    )


def test_text_keeps_escapes_and_outer_whitespace() -> None:
    ziel = json.dumps(' a "b" \\ c ', ensure_ascii=False)
    (step,) = parse_schritte(doc([("Text", ziel)]))
    assert step == TypeTextStep(kind="type_text", text=' a "b" \\ c ')


@pytest.mark.parametrize(
    ("ziel", "keys"),
    [
        pytest.param("ctrl+s", ("ctrl", "s"), id="akkord"),
        pytest.param("Tab", ("Tab",), id="tab"),
        pytest.param("Return", ("Return",), id="return"),
        pytest.param("ctrl+shift+Tab", ("ctrl", "shift", "Tab"), id="drei-tasten"),
    ],
)
def test_key_is_split_at_plus(ziel: str, keys: tuple[str, ...]) -> None:
    assert parse_schritte(doc([("Taste", ziel)])) == (KeyStep(kind="key", keys=keys),)


def test_steps_keep_their_order() -> None:
    text = doc([("Klick", "Field A"), ("Text", '"x"'), ("Taste", "Tab"), ("Doppelklick", "B")])
    assert parse_schritte(text) == (
        ClickStep(kind="click", target="Field A"),
        TypeTextStep(kind="type_text", text="x"),
        KeyStep(kind="key", keys=("Tab",)),
        DoubleClickStep(kind="double_click", target="B"),
    )


# --- Kommentare, Leerzeilen, Action ---------------------------------------------------------------


def test_blank_and_comment_lines_are_ignored_also_between_steps() -> None:
    text = (
        "# Kopf\n\n"
        "1. Aktion: Klick\n   Ziel: Field A\n   Action:\n"
        "\n   # eingerückter Kommentar\n# Kommentar\n\n"
        "2. Aktion: Taste\n   Ziel: Tab\n   Action:\n\n"
    )
    assert parse_schritte(text) == (
        ClickStep(kind="click", target="Field A"),
        KeyStep(kind="key", keys=("Tab",)),
    )


def test_action_content_is_ignored() -> None:
    plain = parse_schritte(doc([("Klick", "Field A")]))
    assert parse_schritte(doc([("Klick", "Field A")], action=" irgendwas {x} 123")) == plain


def test_windows_line_endings_are_accepted() -> None:
    text = doc([("Klick", "Field A"), ("Taste", "Tab")]).replace("\n", "\r\n")
    assert parse_schritte(text) == (
        ClickStep(kind="click", target="Field A"),
        KeyStep(kind="key", keys=("Tab",)),
    )


# --- Ziel bereinigen ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("ziel", "target"),
    [
        pytest.param(
            f"Arrow next to Assets [GUI-Owl] (x=7, y=179) {DASH} Bild s001.png",
            "Arrow next to Assets",
            id="marker-koordinaten-bild",
        ),
        pytest.param(f"Num cell (x=139, y=190) {DASH} Bild s005.png", "Num cell", id="ohne-marker"),
        pytest.param("Num cell (x=139, y=190)", "Num cell", id="ohne-bild"),
        pytest.param("Num cell [GUI-Owl]", "Num cell", id="nur-marker"),
        pytest.param("  Konten   column \t cell  ", "Konten column cell", id="leerraum"),
        pytest.param("Cell (x=1, y=2) in row 3", "Cell in row 3", id="koordinaten-mitte"),
        pytest.param("{gegenkonto} entry in the list", "{gegenkonto} entry in the list", id="pl"),
    ],
)
def test_click_target_is_cleaned(ziel: str, target: str) -> None:
    assert parse_schritte(doc([("Klick", ziel)])) == (ClickStep(kind="click", target=target),)


def test_double_click_target_is_cleaned_too() -> None:
    ziel = f"Account row [GUI-Owl] (x=100, y=246) {DASH} Bild s003.png"
    assert parse_schritte(doc([("Doppelklick", ziel)])) == (
        DoubleClickStep(kind="double_click", target="Account row"),
    )


@pytest.mark.parametrize(
    "ziel",
    [
        pytest.param(f"(x=29, y=229) {DASH} Bild s002.png", id="nur-koordinaten-und-bild"),
        pytest.param("(x=29, y=229)", id="nur-koordinaten"),
        pytest.param(f"BITTE SELBST BENENNEN (x=29, y=229) {DASH} Bild s002.png", id="hinweis"),
        pytest.param("Save button BITTE SELBST BENENNEN", id="hinweis-mit-text"),
        pytest.param(f"[GUI-Owl] (x=1, y=1) {DASH} Bild s1.png", id="nur-marker"),
        pytest.param("   ", id="leer"),
    ],
)
def test_unnamed_target_is_rejected_with_step_number(ziel: str) -> None:
    text = doc([("Taste", "Tab"), ("Klick", ziel)])
    with pytest.raises(SchritteError, match=r"Schritt 2: Ziel nicht benannt"):
        parse_schritte(text)


def test_unnamed_double_click_target_is_rejected() -> None:
    with pytest.raises(SchritteError, match=r"Schritt 1: Ziel nicht benannt"):
        parse_schritte(doc([("Doppelklick", f"(x=1, y=2) {DASH} Bild s1.png")]))


def test_corrected_example_with_18_steps_parses() -> None:
    steps = parse_schritte(corrected_barbuchung())
    assert len(steps) == 18
    assert steps[0] == ClickStep(kind="click", target="Expand arrow next to Assets")
    assert steps[2] == DoubleClickStep(kind="double_click", target="Account row 1000 Cash")
    assert steps[9] == TypeTextStep(kind="type_text", text="{gegenkonto}")
    assert steps[11:14] == (KeyStep(kind="key", keys=("Tab",)),) * 3
    assert steps[16] == KeyStep(kind="key", keys=("ctrl", "s"))


# --- Fehler: Struktur und Nummerierung ------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("", id="leer"),
        pytest.param("# nur Kommentar\n\n   # noch einer\n", id="nur-kommentare"),
    ],
)
def test_no_steps_is_rejected(text: str) -> None:
    with pytest.raises(SchritteError):
        parse_schritte(text)


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(doc([("Klick", "A")]).replace("1. Aktion", "2. Aktion"), id="beginnt-bei-2"),
        pytest.param(doc([("Klick", "A")]).replace("1. Aktion", "0. Aktion"), id="beginnt-bei-0"),
        pytest.param(
            doc([("Klick", "A"), ("Klick", "B"), ("Klick", "C")]).replace("2. Aktion", "3. Aktion"),
            id="doppelt",
        ),
        pytest.param(
            doc([("Klick", "A"), ("Klick", "B")]).replace("2. Aktion", "3. Aktion"), id="luecke"
        ),
        pytest.param(doc([("Klick", "A")]).replace("1. Aktion", "Aktion"), id="ohne-nummer"),
    ],
)
def test_wrong_numbering_is_rejected(text: str) -> None:
    with pytest.raises(SchritteError) as caught:
        parse_schritte(text)
    assert WHERE.search(str(caught.value))


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("1. Aktion: Klick\n   Action:\n", id="ziel-fehlt"),
        pytest.param("1. Aktion: Klick\n   Ziel: A\n", id="action-fehlt-am-ende"),
        pytest.param(
            "1. Aktion: Klick\n   Ziel: A\n2. Aktion: Klick\n   Ziel: B\n   Action:\n",
            id="action-fehlt-vor-naechstem",
        ),
        pytest.param("1. Aktion: Klick\n   Action:\n   Ziel: A\n", id="reihenfolge"),
        pytest.param("   Ziel: A\n   Action:\n", id="aktion-fehlt"),
        pytest.param("1. Aktion: Klick\n   Ziel: A\n   Ziel: B\n   Action:\n", id="ziel-doppelt"),
        pytest.param("1. Aktion: Klick\n   Ziel: A\n   Action:\nunsinn\n", id="fremde-zeile"),
    ],
)
def test_incomplete_or_malformed_step_is_rejected_with_location(text: str) -> None:
    with pytest.raises(SchritteError) as caught:
        parse_schritte(text)
    assert WHERE.search(str(caught.value))


@pytest.mark.parametrize(
    ("art", "ziel", "reason"),
    [
        pytest.param("Rechtsklick", "Context menu", "nicht unterstützt", id="rechtsklick"),
        pytest.param("Scrollen", "runter \u00d73 bei (x=1, y=2)", "nicht unterstützt", id="scroll"),
        pytest.param("Wischen", "A", "unbekannt", id="unbekannt"),
        pytest.param("klick", "A", "unbekannt", id="kleinschreibung"),
        pytest.param("warten", "1", "unbekannt", id="warten-kleinschreibung"),
    ],
)
def test_unsupported_or_unknown_kind_is_rejected(art: str, ziel: str, reason: str) -> None:
    with pytest.raises(SchritteError, match=reason) as caught:
        parse_schritte(doc([("Taste", "Tab"), (art, ziel)]))
    assert "Schritt 2" in str(caught.value)


# --- Fehler: Text und Taste -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "ziel",
    [
        pytest.param('"QZXgeheim42', id="anfuehrung-offen"),
        pytest.param("QZXgeheim42", id="ohne-anfuehrung"),
        pytest.param('"QZXgeheim42" und mehr', id="nachlauf"),
        pytest.param('["QZXgeheim42"]', id="liste"),
        pytest.param('{"a": "QZXgeheim42"}', id="objekt"),
    ],
)
def test_broken_text_is_rejected_without_its_content(ziel: str) -> None:
    with pytest.raises(SchritteError) as caught:
        parse_schritte(doc([("Klick", "A"), ("Text", ziel)]))
    message = str(caught.value)
    assert "Schritt 2" in message
    assert "QZXgeheim42" not in message
    assert "geheim" not in message


@pytest.mark.parametrize(
    "ziel",
    [pytest.param('""', id="leer"), pytest.param("42", id="zahl"), pytest.param("null", id="null")],
)
def test_text_must_be_non_empty_string(ziel: str) -> None:
    with pytest.raises(SchritteError, match="Schritt 1"):
        parse_schritte(doc([("Text", ziel)]))


@pytest.mark.parametrize(
    "ziel",
    [
        pytest.param("", id="leer"),
        pytest.param("ctrl+", id="leere-taste"),
        pytest.param("ctrl+ctrl", id="doppelt"),
        pytest.param("+", id="nur-plus"),
    ],
)
def test_invalid_key_chord_is_rejected(ziel: str) -> None:
    with pytest.raises(SchritteError, match="Schritt 1"):
        parse_schritte(doc([("Taste", ziel)]))


def test_error_after_text_step_does_not_leak_earlier_text() -> None:
    text = doc([("Text", '"QZXgeheim42"'), ("Klick", "(x=1, y=1)")])
    with pytest.raises(SchritteError) as caught:
        parse_schritte(text)
    assert "QZXgeheim42" not in str(caught.value)


# --- Property-based -------------------------------------------------------------------------------

_WORD = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=1, max_size=8)
_NAME = st.lists(_WORD, min_size=1, max_size=4).map(" ".join)
# Ohne Steuer-, Zeilen- und Absatztrenner (die Aufnahme liefert sie nie).
_TYPED = st.text(
    alphabet=st.characters(categories=("L", "M", "N", "P", "S", "Zs")), min_size=1, max_size=20
)
_KEY_NAMES = ("ctrl", "shift", "alt", "Tab", "Return", "Escape", "s", "a", "F5")
_CHORD = st.lists(st.sampled_from(_KEY_NAMES), min_size=1, max_size=3, unique=True).map(tuple)
_SUFFIX = st.tuples(
    st.booleans(), st.integers(0, 2000), st.integers(0, 2000), st.integers(1, 999)
).map(
    lambda t: (" [GUI-Owl]" if t[0] else "") + f" (x={t[1]}, y={t[2]}) {DASH} Bild s{t[3]:03d}.png"
)


@st.composite
def _entry(draw: st.DrawFn) -> tuple[str, str, PlanStep]:
    kind = draw(st.sampled_from(("Klick", "Doppelklick", "Text", "Taste")))
    if kind in ("Klick", "Doppelklick"):
        name = draw(_NAME)
        suffix = draw(st.one_of(st.just(""), _SUFFIX))
        step: PlanStep = (
            ClickStep(kind="click", target=name)
            if kind == "Klick"
            else DoubleClickStep(kind="double_click", target=name)
        )
        return kind, name + suffix, step
    if kind == "Text":
        typed = draw(_TYPED)
        return (
            kind,
            json.dumps(typed, ensure_ascii=False),
            TypeTextStep(kind="type_text", text=typed),
        )
    keys = draw(_CHORD)
    return kind, "+".join(keys), KeyStep(kind="key", keys=keys)


@settings(deadline=None)
@given(st.lists(_entry(), min_size=1, max_size=12))
def test_round_trip_through_text_format(entries: list[tuple[str, str, PlanStep]]) -> None:
    text = doc([(kind, ziel) for kind, ziel, _ in entries])
    assert parse_schritte(text) == tuple(step for _, _, step in entries)


_PRINTABLE = st.text(alphabet=st.characters(min_codepoint=0x20, max_codepoint=0x7E), min_size=1)


@st.composite
def _raw_recording(draw: st.DrawFn) -> tuple[list[Step], int]:
    """Rohe Aufnahme: Text- und Tastenschritte und mindestens ein Klick nur mit Koordinaten."""
    before = draw(
        st.lists(
            st.one_of(
                _PRINTABLE.map(lambda text: Step(kind="type", text=text)),
                _CHORD.map(lambda keys: Step(kind="key", keys="+".join(keys))),
            ),
            max_size=5,
        )
    )
    x, y = draw(st.integers(0, 1279)), draw(st.integers(0, 799))
    bild = draw(st.one_of(st.none(), st.integers(1, 999).map(lambda n: f"s{n:03d}.png")))
    kind: Literal["click", "double_click"] = draw(st.sampled_from(("click", "double_click")))
    after = draw(
        st.lists(
            st.tuples(st.integers(0, 1279), st.integers(0, 799)).map(
                lambda p: Step(kind="click", x=p[0], y=p[1])
            ),
            max_size=3,
        )
    )
    return [*before, Step(kind=kind, x=x, y=y, bild=bild), *after], len(before) + 1


@settings(deadline=None)
@given(_raw_recording())
def test_unedited_render_text_output_is_rejected(recording: tuple[list[Step], int]) -> None:
    steps, first_click = recording
    text = render_text(steps, bildbreite=1280, bildhoehe=800)
    with pytest.raises(SchritteError, match=rf"Schritt {first_click}: Ziel nicht benannt"):
        parse_schritte(text)


@settings(deadline=None)
@given(st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=6, max_size=12))
def test_broken_json_never_appears_in_message(secret: str) -> None:
    value = "QZX" + secret
    with pytest.raises(SchritteError) as caught:
        parse_schritte(doc([("Text", '"' + value)]))
    assert value not in str(caught.value)


# --- Warten ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("ziel", "seconds"),
    [
        pytest.param("1.5", 1.5, id="punkt"),
        pytest.param("1,5", 1.5, id="komma"),
        pytest.param("2", 2.0, id="ganzzahl"),
        pytest.param("  0,25  ", 0.25, id="leerraum-am-rand"),
        pytest.param("0.001", 0.001, id="kleinster-wert"),
        pytest.param("30", 30.0, id="obergrenze"),
        pytest.param("30,000", 30.0, id="obergrenze-mit-nullen"),
    ],
)
def test_wait_becomes_wait_step_with_seconds(ziel: str, seconds: float) -> None:
    assert parse_schritte(doc([("Warten", ziel)])) == (WaitStep(kind="wait", seconds=seconds),)


def test_wait_action_content_is_ignored() -> None:
    steps = parse_schritte(doc([("Warten", "1")], action=" wait(seconds=99)"))
    assert steps == (WaitStep(kind="wait", seconds=1.0),)


def test_wait_between_other_steps_keeps_order() -> None:
    steps = parse_schritte(doc([("Klick", "OK button"), ("Warten", "1,5"), ("Taste", "Tab")]))
    assert steps == (
        ClickStep(kind="click", target="OK button"),
        WaitStep(kind="wait", seconds=1.5),
        KeyStep(kind="key", keys=("Tab",)),
    )


@pytest.mark.parametrize(
    "ziel",
    [
        pytest.param("", id="leer"),
        pytest.param("   ", id="nur-leerraum"),
        pytest.param("abc", id="keine-zahl"),
        pytest.param("1.5s", id="einheit"),
        pytest.param("1..5", id="doppelter-punkt"),
        pytest.param("0", id="null"),
        pytest.param("0,0", id="null-dezimal"),
        pytest.param("-1", id="negativ"),
        pytest.param("-0.5", id="negativ-dezimal"),
        pytest.param("nan", id="nan"),
        pytest.param("inf", id="inf"),
        pytest.param("30.001", id="knapp-ueber-obergrenze"),
        pytest.param("31", id="ueber-obergrenze"),
    ],
)
def test_invalid_wait_time_is_rejected_with_step_number(ziel: str) -> None:
    with pytest.raises(SchritteError) as caught:
        parse_schritte(doc([("Taste", "Tab"), ("Warten", ziel)]))
    message = str(caught.value)
    assert "Schritt 2" in message
    assert "Wartezeit" in message


@st.composite
def _wait_text(draw: st.DrawFn) -> tuple[str, float]:
    millis = draw(st.integers(min_value=1, max_value=30_000))
    whole, frac = divmod(millis, 1000)
    sep = draw(st.sampled_from((".", ",")))
    digits = f"{frac:03d}"
    if draw(st.booleans()):
        digits = digits.rstrip("0")
    number = f"{whole}{sep}{digits}" if digits else str(whole)
    pad_left = draw(st.sampled_from(("", " ", "  ", "\t")))
    pad_right = draw(st.sampled_from(("", " ", "  ", "\t")))
    return pad_left + number + pad_right, millis / 1000


@settings(deadline=None)
@given(_wait_text())
def test_wait_seconds_round_trip_with_point_or_comma(entry: tuple[str, float]) -> None:
    ziel, seconds = entry
    assert parse_schritte(doc([("Warten", ziel)])) == (WaitStep(kind="wait", seconds=seconds),)
