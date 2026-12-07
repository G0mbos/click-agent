"""`ConsoleHumanGate` (Spezifikation: docs/SPEC-SANDBOX.md, Abschnitt 5).

Nur `ja` (Groß-/Kleinschreibung und Rand-Leerraum egal) bestätigt; alles andere, `EOFError` und
`KeyboardInterrupt` ergeben `False` (fail closed). Ein- und Ausgabe sind ersetzt.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from click_agent.core.protocols import HumanGate
from click_agent.domain.actions import Click, Point, TypeText
from click_agent.sandbox.human import ConsoleHumanGate

REASON = "Klick auf Bestellen ist unumkehrbar"


class Console:
    """Liefert eine feste Antwort (oder wirft) und sammelt alles, was gezeigt wird."""

    def __init__(self, answer: str | BaseException) -> None:
        self.answer = answer
        self.shown: list[str] = []

    def read_line(self, prompt: str) -> str:
        self.shown.append(prompt)
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer

    def write(self, text: str) -> None:
        self.shown.append(text)


def ask(answer: str | BaseException) -> tuple[bool, str]:
    console = Console(answer)
    gate = ConsoleHumanGate(read_line=console.read_line, write=console.write)
    result = gate.confirm(TypeText(text="Max Muster"), REASON)
    return result, "\n".join(console.shown)


def test_console_gate_satisfies_protocol() -> None:
    read: Callable[[str], str] = Console("ja").read_line
    gate: HumanGate = ConsoleHumanGate(read_line=read)
    assert gate is not None


# --- ask (docs/SPEC-RUECKFRAGE.md, Abschnitt 1) --------------------------------------------------


def test_ask_shows_question_and_returns_the_line() -> None:
    console = Console("Konto 42")
    gate = ConsoleHumanGate(read_line=console.read_line, write=console.write)
    assert gate.ask("Welches Konto?") == "Konto 42"
    assert "Welches Konto?" in "\n".join(console.shown)


@pytest.mark.parametrize("error", [EOFError(), KeyboardInterrupt()], ids=["eof", "abbruch"])
def test_ask_on_eof_or_interrupt_returns_none(error: BaseException) -> None:
    console = Console(error)
    gate = ConsoleHumanGate(read_line=console.read_line, write=console.write)
    assert gate.ask("Welches Konto?") is None


@pytest.mark.parametrize("answer", ["ja", "JA", "jA", "\t Ja \r\n"])
def test_ja_in_any_case_with_surrounding_whitespace_confirms(answer: str) -> None:
    assert ask(answer)[0] is True


@pytest.mark.parametrize("answer", ["", "nein", "yes", "jaa", "ja bitte", "j a"])
def test_anything_else_rejects(answer: str) -> None:
    assert ask(answer)[0] is False


@pytest.mark.parametrize("error", [EOFError(), KeyboardInterrupt()])
def test_eof_or_interrupt_rejects(error: BaseException) -> None:
    assert ask(error)[0] is False


@settings(max_examples=200, deadline=None)
@given(answer=st.text(max_size=12))
def test_only_ja_after_strip_and_lower_confirms(answer: str) -> None:
    assert ask(answer)[0] is (answer.strip().lower() == "ja")


def test_question_shows_reason_and_action_json() -> None:
    action = TypeText(text="Max Muster")
    console = Console("nein")
    ConsoleHumanGate(read_line=console.read_line, write=console.write).confirm(action, REASON)
    shown = "\n".join(console.shown)
    assert REASON in shown
    assert action.model_dump_json() in shown


def test_question_shows_click_action_json() -> None:
    action = Click(point=Point(x=640, y=400))
    console = Console("ja")
    ConsoleHumanGate(read_line=console.read_line, write=console.write).confirm(action, "Grund")
    assert action.model_dump_json() in "\n".join(console.shown)
