"""Browser-Umgebung (docs/SPEC-BROWSER-TOOLSET.md, Abschnitt 6).

Echte `X11Environment` mit Fake-Runner und Fake-Uhr, dazu ein Fake-`PageDriver`. Ein gemeinsames
Ereignisprotokoll hält Driver-Aufrufe, Befehle, Sleeps und Screenshots in Reihenfolge fest.
`settle_timeout=0` macht `settle()` vorhersagbar: genau ein Sleep von `settle_delay`.
`CdpPageDriver` ist laut Spezifikation `pragma: no cover` und wird hier nicht getestet.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import pytest
from sandbox_fakes import FakeClock, FakeCommandRunner, png

from click_agent.core.protocols import Environment, ExecutionError, PageElement
from click_agent.domain.actions import (
    Click,
    ClickRef,
    ExecutableAction,
    FillRef,
    Key,
    Point,
    TypeText,
)
from click_agent.domain.task import ScreenSize
from click_agent.sandbox.browser import BrowserEnvironment, PageDriver
from click_agent.sandbox.x11 import X11Environment, xdotool_commands

SCREEN = ScreenSize(width=64, height=40)
SETTLE_DELAY = 0.3
SNAPSHOT = '- heading "Shop" [level=1]\n- textbox "Name"\n- button "Bestellen"'
VISIBLE = "Shop\nName\nBestellen"

type Events = list[tuple[str, object]]


@dataclass
class FakePageDriver:
    """Liefert festen Baum und Text; zeichnet `click`/`fill` auf; wirft auf Wunsch."""

    events: Events
    snapshot: str = SNAPSHOT
    text: str = VISIBLE
    snapshot_error: Exception | None = None
    text_error: Exception | None = None
    action_error: Exception | None = None
    calls: list[tuple[object, ...]] = field(default_factory=list)

    def aria_snapshot(self) -> str:
        if self.snapshot_error is not None:
            raise self.snapshot_error
        return self.snapshot

    def visible_text(self) -> str:
        if self.text_error is not None:
            raise self.text_error
        return self.text

    def click(self, role: str, name: str, nth: int) -> None:
        self._record(("click", role, name, nth))

    def fill(self, role: str, name: str, nth: int, value: str | bool) -> None:
        self._record(("fill", role, name, nth, value))

    def _record(self, call: tuple[object, ...]) -> None:
        self.calls.append(call)
        self.events.append(("driver", call))
        if self.action_error is not None:
            raise self.action_error


class Rig:
    def __init__(self, image: bytes | None = None) -> None:
        self.events: Events = []
        self.image = image if image is not None else png(64, 40, (10, 20, 30))
        self.clock = FakeClock(events=self.events)
        self.runner = FakeCommandRunner(screenshot=self._shot, on_command=self._command)
        self.driver = FakePageDriver(self.events)
        self.x11 = X11Environment(
            self.runner,
            SCREEN,
            sleep=self.clock.sleep,
            monotonic=self.clock.monotonic,
            settle_delay=SETTLE_DELAY,
            settle_timeout=0.0,
        )
        self.env = BrowserEnvironment(self.x11, self.driver)

    def _shot(self, _done: int) -> bytes:
        self.events.append(("screenshot", None))
        return self.image

    def _command(self, argv: tuple[str, ...]) -> None:
        self.events.append(("command", argv))


def kinds(events: Sequence[tuple[str, object]]) -> list[str]:
    return [kind for kind, _ in events]


def order_click(nth: int = 0) -> ClickRef:
    return ClickRef(ref="ref_2", role="button", name="Bestellen", nth=nth)


def name_fill(value: str | bool = "Max Muster") -> FillRef:
    return FillRef(ref="ref_1", role="textbox", name="Name", nth=0, value=value)


# --- Schnittstelle ------------------------------------------------------------------------------


def test_browser_environment_fulfils_environment_protocol() -> None:
    env: Environment = Rig().env
    assert env is not None


def test_fake_driver_fulfils_page_driver_protocol() -> None:
    driver: PageDriver = FakePageDriver([])
    assert driver.aria_snapshot() == SNAPSHOT


def test_x11_settle_is_public_and_waits_settle_delay() -> None:
    rig = Rig()
    rig.x11.settle()
    assert rig.clock.sleeps == [SETTLE_DELAY]


# --- observe ------------------------------------------------------------------------------------


def test_observe_keeps_screenshot_fingerprint_and_size_of_x11() -> None:
    rig = Rig()
    plain = X11Environment(
        FakeCommandRunner(screenshot=lambda _n: rig.image), SCREEN, sleep=lambda _s: None
    ).observe()
    obs = rig.env.observe()
    assert obs.image == rig.image
    assert obs.fingerprint == plain.fingerprint
    assert obs.size == plain.size


def test_observe_adds_annotated_tree_text_and_elements() -> None:
    obs = Rig().env.observe()
    assert obs.page is not None
    assert obs.page.tree == (
        '- heading "Shop" [level=1]\n- textbox "Name" [ref_1]\n- button "Bestellen" [ref_2]'
    )
    assert obs.page.text == VISIBLE
    assert obs.page.elements == (
        PageElement(ref="ref_1", role="textbox", name="Name", nth=0),
        PageElement(ref="ref_2", role="button", name="Bestellen", nth=0),
    )


def test_page_text_does_not_change_fingerprint() -> None:
    first = Rig()
    second = Rig()
    second.driver.text = "ganz anderer Text"
    second.driver.snapshot = '- link "Woanders"'
    assert first.env.observe().fingerprint == second.env.observe().fingerprint


def test_refs_stay_stable_across_observations_of_one_environment() -> None:
    rig = Rig()
    rig.env.observe()
    rig.driver.snapshot = '- button "Bestellen"\n- link "Neu"\n- textbox "Name"'
    page = rig.env.observe().page
    assert page is not None
    assert {e.name: e.ref for e in page.elements} == {
        "Bestellen": "ref_2",
        "Name": "ref_1",
        "Neu": "ref_3",
    }


@pytest.mark.parametrize("which", ["snapshot", "text"])
def test_observe_returns_screenshot_without_page_when_driver_fails(which: str) -> None:
    rig = Rig()
    if which == "snapshot":
        rig.driver.snapshot_error = RuntimeError("CDP weg")
    else:
        rig.driver.text_error = TimeoutError("zu langsam")
    obs = rig.env.observe()
    assert obs.page is None
    assert obs.image == rig.image


# --- execute: Refs ----------------------------------------------------------------------------


def test_click_ref_calls_driver_click_then_settles() -> None:
    rig = Rig()
    rig.env.execute(order_click(nth=1))
    assert rig.driver.calls == [("click", "button", "Bestellen", 1)]
    assert rig.events == [
        ("driver", ("click", "button", "Bestellen", 1)),
        ("sleep", SETTLE_DELAY),
    ]
    assert rig.runner.commands == []


@pytest.mark.parametrize("value", ["Max Muster", True, False])
def test_fill_ref_calls_driver_fill_with_value_then_settles(value: str | bool) -> None:
    rig = Rig()
    rig.env.execute(name_fill(value))
    assert rig.driver.calls == [("fill", "textbox", "Name", 0, value)]
    assert type(rig.driver.calls[0][-1]) is type(value)
    assert kinds(rig.events) == ["driver", "sleep"]
    assert rig.runner.commands == []


def test_ref_action_uses_role_name_nth_not_ref() -> None:
    rig = Rig()
    rig.env.execute(ClickRef(ref="ref_999", role="link", name="Impressum", nth=3))
    assert rig.driver.calls == [("click", "link", "Impressum", 3)]


@pytest.mark.parametrize(
    "error",
    [RuntimeError("veraltete Ref"), TimeoutError("Timeout"), ValueError("falscher Typ"), OSError()],
)
@pytest.mark.parametrize("make_action", [order_click, name_fill], ids=["click_ref", "fill_ref"])
def test_driver_error_during_ref_action_becomes_execution_error(
    error: Exception, make_action: Callable[[], ExecutableAction]
) -> None:
    rig = Rig()
    rig.driver.action_error = error
    with pytest.raises(ExecutionError):
        rig.env.execute(make_action())


# --- execute: andere Aktionen ------------------------------------------------------------------


@pytest.mark.parametrize(
    "make_action",
    [
        lambda: Click(point=Point(x=5, y=6)),
        lambda: TypeText(text="hallo"),
        lambda: Key(keys=("enter",)),
    ],
    ids=["click", "type_text", "key"],
)
def test_other_actions_go_to_x11_as_xdotool_commands(
    make_action: Callable[[], ExecutableAction],
) -> None:
    action = make_action()
    rig = Rig()
    rig.env.execute(action)
    assert rig.driver.calls == []
    assert rig.runner.commands == list(xdotool_commands(action))
