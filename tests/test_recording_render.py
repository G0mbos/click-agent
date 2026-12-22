"""Textformat zum Korrigieren (click_agent.recording.render_text).

Unit (exaktes Format), Randfälle (Grenzen, Escaping, Steuerzeichen), Property-based
(deterministisch, lückenlos nummeriert, Escaping umkehrbar).
"""

from __future__ import annotations

import json
import re

import pytest
from hypothesis import given
from hypothesis import strategies as st
from recording_helpers import click, keystep, typed

from click_agent.recording import Step, render_text

HEADER = (
    "# Vorführung barbuchung \u2013 automatisch aus Eingaben erzeugt, bitte prüfen und ergänzen\n"
    "# Platzhalter: {datum} {betrag} {text} {beleg} {gegenkonto}\n"
    "\n"
)


def _render(steps: list[Step]) -> str:
    return render_text(steps, bildbreite=1280, bildhoehe=800)


def test_example_from_specification_exactly() -> None:
    steps = [click(412, 233, "s001.png"), typed("Kassa"), keystep("Tab")]
    assert _render(steps) == (
        HEADER + "1. Aktion: Klick\n"
        "   Ziel: (x=412, y=233) \u2013 Bild s001.png\n"
        "   Action:\n"
        "2. Aktion: Text\n"
        '   Ziel: "Kassa"\n'
        "   Action:\n"
        "3. Aktion: Taste\n"
        "   Ziel: Tab\n"
        "   Action:\n"
    )


def test_click_without_image_omits_image_part() -> None:
    assert _render([click(5, 6, None)]) == (
        HEADER + "1. Aktion: Klick\n   Ziel: (x=5, y=6)\n   Action:\n"
    )


def test_double_click_name() -> None:
    step = Step(kind="double_click", x=10, y=20, bild="s002.png")
    assert _render([step]) == (
        HEADER + "1. Aktion: Doppelklick\n   Ziel: (x=10, y=20) \u2013 Bild s002.png\n   Action:\n"
    )


def test_right_click_name() -> None:
    step = Step(kind="right_click", x=10, y=20, bild=None)
    assert _render([step]) == (
        HEADER + "1. Aktion: Rechtsklick\n   Ziel: (x=10, y=20)\n   Action:\n"
    )


def test_scroll_down_target() -> None:
    step = Step(kind="scroll", x=300, y=400, richtung="down", anzahl=3)
    assert _render([step]) == (
        HEADER + "1. Aktion: Scrollen\n   Ziel: runter \u00d73 bei (x=300, y=400)\n   Action:\n"
    )


def test_scroll_up_target() -> None:
    step = Step(kind="scroll", x=1, y=2, richtung="up", anzahl=1)
    assert _render([step]) == (
        HEADER + "1. Aktion: Scrollen\n   Ziel: hoch \u00d71 bei (x=1, y=2)\n   Action:\n"
    )


def test_key_combination_target_is_shown_verbatim() -> None:
    assert _render([keystep("ctrl+shift+s")]) == (
        HEADER + "1. Aktion: Taste\n   Ziel: ctrl+shift+s\n   Action:\n"
    )


def test_text_with_umlauts_and_euro_is_kept() -> None:
    assert _render([typed("8,50 € Gebühr")]) == (
        HEADER + '1. Aktion: Text\n   Ziel: "8,50 € Gebühr"\n   Action:\n'
    )


def test_quotes_and_backslashes_in_text_are_escaped() -> None:
    assert _render([typed('a"b\\c')]) == (
        HEADER + '1. Aktion: Text\n   Ziel: "a\\"b\\\\c"\n   Action:\n'
    )


@pytest.mark.parametrize("bad", ["a\nb", "\t", "x\r", "\x00", "\x1f", "ok\x1bnot"])
def test_control_characters_in_text_are_rejected(bad: str) -> None:
    with pytest.raises(ValueError, match=r"."):
        _render([typed(bad)])


def test_output_ends_with_exactly_one_newline() -> None:
    text = _render([keystep("Tab"), keystep("Return")])
    assert text.endswith("\n")
    assert not text.endswith("\n\n")


def test_numbering_continues_beyond_nine() -> None:
    text = _render([keystep("Tab")] * 12)
    assert "\n10. Aktion: Taste\n" in text
    assert "\n12. Aktion: Taste\n" in text


@pytest.mark.parametrize(
    "step",
    [
        click(1280, 10),
        click(10, 800),
        click(5000, 5000),
        Step(kind="double_click", x=1280, y=0),
        Step(kind="right_click", x=0, y=800),
        Step(kind="scroll", x=1281, y=0, richtung="up", anzahl=1),
    ],
)
def test_coordinates_outside_image_are_rejected(step: Step) -> None:
    with pytest.raises(ValueError, match=r"."):
        _render([step])


def test_coordinates_on_last_pixel_are_accepted() -> None:
    text = _render([click(1279, 799), click(0, 0)])
    assert "Ziel: (x=1279, y=799)" in text
    assert "Ziel: (x=0, y=0)" in text


def test_bounds_come_from_arguments() -> None:
    step = click(700, 500)
    assert "(x=700, y=500)" in render_text([step], bildbreite=701, bildhoehe=501)
    with pytest.raises(ValueError, match=r"."):
        render_text([step], bildbreite=700, bildhoehe=501)
    with pytest.raises(ValueError, match=r"."):
        render_text([step], bildbreite=701, bildhoehe=500)


# --- Property-based -------------------------------------------------------------------------------

# Zeichen ab 0x20 ohne Surrogates: keine Steuerzeichen < 0x20 (kein filter nötig).
_SAFE_TEXT = st.text(
    alphabet=st.characters(min_codepoint=0x20, exclude_categories=["Cs"]),
    min_size=1,
    max_size=40,
)


@st.composite
def _steps(draw: st.DrawFn) -> Step:
    choice = draw(st.integers(0, 5))
    x = draw(st.integers(0, 1279))
    y = draw(st.integers(0, 799))
    bild = draw(st.one_of(st.none(), st.from_regex(r"s[0-9]{3}\.png", fullmatch=True)))
    if choice == 0:
        return click(x, y, bild)
    if choice == 1:
        return Step(kind="double_click", x=x, y=y, bild=bild)
    if choice == 2:
        return Step(kind="right_click", x=x, y=y, bild=bild)
    if choice == 3:
        return Step(
            kind="scroll",
            x=x,
            y=y,
            richtung=draw(st.sampled_from(["up", "down"])),
            anzahl=draw(st.integers(1, 50)),
        )
    if choice == 4:
        return keystep(draw(st.sampled_from(["Tab", "Return", "ctrl+i", "shift+Tab", "F4"])))
    return typed(draw(_SAFE_TEXT))


@given(st.lists(_steps(), max_size=25))
def test_render_is_deterministic_and_numbered_without_gaps(steps: list[Step]) -> None:
    first = _render(steps)
    assert first == _render(steps)
    assert first.startswith(HEADER)
    numbers = [int(m) for m in re.findall(r"^(\d+)\. Aktion: ", first, flags=re.MULTILINE)]
    assert numbers == list(range(1, len(steps) + 1))
    assert first.endswith("\n")
    assert not first.endswith("\n\n") or not steps
    body = first[len(HEADER) :].split("\n")
    assert len(body) == 3 * len(steps) + 1  # drei Zeilen pro Schritt, dann das Dateiende
    assert body[-1] == ""


@given(_SAFE_TEXT)
def test_text_target_escaping_is_reversible(text: str) -> None:
    rendered = _render([typed(text)])
    target_line = rendered[len(HEADER) :].split("\n")[1]
    prefix = "   Ziel: "
    assert target_line.startswith(prefix)
    assert json.loads(target_line[len(prefix) :]) == text


@given(st.integers(0, 1279), st.integers(0, 799))
def test_click_inside_image_shows_its_coordinates(x: int, y: int) -> None:
    assert f"   Ziel: (x={x}, y={y})\n" in _render([click(x, y)])
