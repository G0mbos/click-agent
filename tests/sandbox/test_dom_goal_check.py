"""`PageText`, `PageReader`, `DomGoalCheck`, `CdpPageReader` und `build_goal_check` für `DomGoal`.

Spezifikation: docs/SPEC-WEB-DOM.md, Abschnitte 1, 3 und 6.

Ohne Bildschirm und ohne Browser: `FakeReader` erfüllt `PageReader` und liefert vorgegebene Seiten
(oder wirft). `CdpPageReader` wird nur erzeugt, nie gelesen; dass er dabei keine Verbindung aufbaut,
prüft ein lokaler Socket, der nie angesprochen werden darf.
"""

from __future__ import annotations

import dataclasses
import socket
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from click_agent.cli import DomGoal
from click_agent.core.protocols import GoalCheck
from click_agent.domain.actions import ActionKind
from click_agent.domain.task import ScreenSize, Task
from click_agent.sandbox.dom import CdpPageReader, DomGoalCheck, PageReader, PageText
from click_agent.sandbox.goal import build_goal_check

HEADING = "Danke für Ihre Bestellung"


def order_lines() -> tuple[str, ...]:
    """Die Zeilen aus `web.json` (Spezifikation Abschnitt 5)."""
    return (
        "name: Max Muster",
        "email: max@example.com",
        "produkt: Kaffee",
        "menge: 2",
        "agb: ja",
    )


def thanks_page(
    lines: Sequence[str] | None = None, headings: tuple[str, ...] = (HEADING,)
) -> PageText:
    """Danke-Seite wie vom Demo-Server: Überschrift, dann eine Zeile pro Wert."""
    body = [*headings, *(order_lines() if lines is None else lines)]
    return PageText(headings=headings, text="\n".join(body))


def form_page() -> PageText:
    return PageText(
        headings=("Bestellformular",),
        text="Bestellformular\nName\nE-Mail\nProdukt\nKaffee\nMenge\nAGB akzeptieren\nBestellen",
    )


@dataclass
class FakeReader:
    """`PageReader` ohne Browser.

    - `answers`: Antwort je Aufruf von `read_pages`; die letzte gilt für alle weiteren Aufrufe.
    - Ist eine Antwort eine Ausnahme, wird sie geworfen.
    """

    answers: list[Sequence[PageText] | Exception]
    calls: int = 0

    def read_pages(self) -> Sequence[PageText]:
        answer = self.answers[min(self.calls, len(self.answers) - 1)]
        self.calls += 1
        if isinstance(answer, Exception):
            raise answer
        return answer


def reader(*pages: PageText) -> PageReader:
    return FakeReader([list(pages)])


def make_task() -> Task:
    """Unveränderlicher Beispiel-Task; ohne Fixture nutzbar in Hypothesis-Tests."""
    return Task(
        id="web",
        goal="Fülle das Bestellformular aus und sende es ab.",
        screen=ScreenSize(width=1280, height=800),
        allowed_kinds=frozenset({ActionKind.CLICK}),
    )


@pytest.fixture
def task() -> Task:
    return make_task()


def check(pages_reader: PageReader, task: Task, lines: tuple[str, ...] | None = None) -> bool:
    goal_check: GoalCheck = DomGoalCheck(
        pages_reader, HEADING, order_lines() if lines is None else lines
    )
    return goal_check.check(task)


# --- PageText ------------------------------------------------------------------------------------


def test_page_text_keeps_headings_and_text() -> None:
    page = PageText(headings=("A", "B"), text="A\nB\nC")
    assert page.headings == ("A", "B")
    assert page.text == "A\nB\nC"


def test_page_text_is_frozen() -> None:
    page = PageText(headings=("A",), text="A")
    with pytest.raises(dataclasses.FrozenInstanceError):
        page.text = "B"  # type: ignore[misc]  # frozen: Zuweisung muss scheitern


def test_page_text_compares_by_value() -> None:
    assert PageText(headings=("A",), text="x") == PageText(headings=("A",), text="x")


# --- DomGoalCheck: Normalfall ---------------------------------------------------------------------


def test_matching_thanks_page_meets_goal(task: Task) -> None:
    assert check(reader(thanks_page()), task) is True


def test_heading_among_several_h1_is_enough(task: Task) -> None:
    page = thanks_page(headings=("Kaffee-Shop", HEADING))
    assert check(reader(page), task) is True


def test_extra_lines_on_the_page_do_not_matter(task: Task) -> None:
    lines = ["Ihre Angaben:", *order_lines(), "Zurück zum Formular"]
    assert check(reader(thanks_page(lines)), task) is True


def test_single_expected_line_is_enough(task: Task) -> None:
    assert check(reader(thanks_page()), task, ("menge: 2",)) is True


# --- DomGoalCheck: Überschrift --------------------------------------------------------------------


@pytest.mark.parametrize(
    "headings",
    [
        pytest.param(("Bestellformular",), id="andere-ueberschrift"),
        pytest.param((), id="keine-ueberschrift"),
        pytest.param((HEADING + "!",), id="mit-zusatz"),
        pytest.param(("Vielen " + HEADING,), id="ueberschrift-nur-als-teil"),
        pytest.param((HEADING.lower(),), id="kleinschreibung"),
        pytest.param(("Danke für  Ihre Bestellung",), id="doppeltes-leerzeichen-innen"),
    ],
)
def test_wrong_or_missing_heading_fails(task: Task, headings: tuple[str, ...]) -> None:
    assert check(reader(thanks_page(headings=headings)), task) is False


def test_heading_only_in_body_text_is_not_a_heading(task: Task) -> None:
    # Die Überschrift zählt nur aus `headings` (alle h1), nicht aus dem Fließtext.
    page = PageText(headings=("Kaffee-Shop",), text="\n".join([HEADING, *order_lines()]))
    assert check(reader(page), task) is False


@pytest.mark.parametrize("padded", [f"  {HEADING}", f"{HEADING} \n", f"\t{HEADING}\r\n"])
def test_whitespace_around_heading_is_ignored(task: Task, padded: str) -> None:
    page = PageText(headings=(padded,), text="\n".join([padded, *order_lines()]))
    assert check(reader(page), task) is True


# --- DomGoalCheck: Zeilen -------------------------------------------------------------------------


@pytest.mark.parametrize("missing", order_lines())
def test_missing_line_fails(task: Task, missing: str) -> None:
    lines = [line for line in order_lines() if line != missing]
    assert check(reader(thanks_page(lines)), task) is False


@pytest.mark.parametrize(
    ("expected", "on_page"),
    [
        pytest.param("menge: 2", "menge: 20", id="praefix-menge-20"),
        pytest.param("menge: 2", "menge: 2.5", id="praefix-dezimal"),
        pytest.param("name: Max Muster", "name: Max Mustermann", id="praefix-name"),
        pytest.param("agb: ja", "xagb: ja", id="suffix"),
        pytest.param("menge: 2", "Ihre Angaben: menge: 2", id="mitten-in-zeile"),
        pytest.param("menge: 2", "menge:  2", id="leerraum-innen"),
        pytest.param("produkt: Kaffee", "produkt: kaffee", id="gross-klein"),
    ],
)
def test_line_must_match_a_whole_line(task: Task, expected: str, on_page: str) -> None:
    lines = [on_page if line == expected else line for line in order_lines()]
    assert check(reader(thanks_page(lines)), task) is False


def test_all_values_in_one_line_do_not_count(task: Task) -> None:
    page = PageText(headings=(HEADING,), text=HEADING + "\n" + " ".join(order_lines()))
    assert check(reader(page), task) is False


@pytest.mark.parametrize(
    "pad",
    [
        pytest.param(("  ", "  "), id="leerzeichen"),
        pytest.param(("\t", "\t"), id="tab"),
        pytest.param(("", "\r"), id="crlf"),
        pytest.param((" \t", " "), id="gemischt"),
    ],
)
def test_whitespace_at_line_edges_is_ignored(task: Task, pad: tuple[str, str]) -> None:
    left, right = pad
    lines = [f"{left}{line}{right}" for line in order_lines()]
    assert check(reader(thanks_page(lines)), task) is True


def test_empty_lines_on_the_page_do_not_matter(task: Task) -> None:
    lines = ["", *(x for line in order_lines() for x in (line, "", "   ")), ""]
    assert check(reader(thanks_page(lines)), task) is True


# --- DomGoalCheck: mehrere Seiten -----------------------------------------------------------------


@pytest.mark.parametrize("position", [0, 1, 2])
def test_one_matching_page_among_several_is_enough(task: Task, position: int) -> None:
    pages = [form_page(), PageText(headings=(), text="about:blank"), form_page()]
    pages[position] = thanks_page()
    assert check(reader(*pages), task) is True


def test_no_pages_fail(task: Task) -> None:
    assert check(reader(), task) is False


def test_form_page_alone_fails(task: Task) -> None:
    assert check(reader(form_page()), task) is False


def test_lines_split_over_two_pages_fail(task: Task) -> None:
    first = thanks_page(order_lines()[:2])
    second = thanks_page(order_lines()[2:])
    assert check(reader(first, second), task) is False


def test_heading_and_lines_on_different_pages_fail(task: Task) -> None:
    only_heading = PageText(headings=(HEADING,), text=HEADING)
    only_lines = PageText(headings=("Kaffee-Shop",), text="\n".join(order_lines()))
    assert check(reader(only_heading, only_lines), task) is False


# --- DomGoalCheck: Fehler (fail closed) -----------------------------------------------------------


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(RuntimeError("Browser nicht erreichbar"), id="runtime"),
        pytest.param(TimeoutError("Zeit abgelaufen"), id="timeout"),
        pytest.param(ConnectionRefusedError("Port 9222 zu"), id="verbindung"),
        pytest.param(OSError("Socket"), id="os"),
        pytest.param(ValueError("kaputt"), id="value"),
        pytest.param(type("PlaywrightError", (Exception,), {})("Target closed"), id="eigene"),
    ],
)
def test_reader_error_fails_closed(task: Task, error: Exception) -> None:
    fake = FakeReader([error])
    assert check(fake, task) is False
    assert fake.calls == 1


# --- DomGoalCheck: zerstörungsfrei, mehrmals prüfbar ----------------------------------------------


def test_every_check_reads_the_pages_again(task: Task) -> None:
    # Abschnitt 1: Der Laufkern kann mehrmals prüfen; jede Prüfung sieht den aktuellen Stand.
    fake = FakeReader([[form_page()], [thanks_page()], RuntimeError("weg"), [thanks_page()]])
    goal_check = DomGoalCheck(fake, HEADING, order_lines())
    results = [goal_check.check(task) for _ in range(4)]
    assert results == [False, True, False, True]
    assert fake.calls == 4


def test_same_page_twice_gives_true_twice(task: Task) -> None:
    fake = FakeReader([[thanks_page()]])
    goal_check = DomGoalCheck(fake, HEADING, order_lines())
    assert [goal_check.check(task), goal_check.check(task)] == [True, True]


# --- Property-Tests -------------------------------------------------------------------------------

LINE = st.text(alphabet="ab: ", min_size=1, max_size=8).map(str.strip).filter(bool)


@settings(max_examples=150, deadline=None)
@given(data=st.data(), expected=st.lists(LINE, min_size=1, max_size=6, unique=True))
def test_order_of_lines_does_not_matter(data: st.DataObject, expected: list[str]) -> None:
    task = make_task()
    on_page = data.draw(st.permutations(expected))
    asked = tuple(data.draw(st.permutations(expected)))
    assert check(reader(thanks_page(on_page)), task, asked) is True


@settings(max_examples=150, deadline=None)
@given(
    expected=st.lists(LINE, min_size=1, max_size=6, unique=True),
    extra=st.lists(st.text(alphabet="ab: \t", max_size=8), max_size=6),
    index=st.integers(min_value=0, max_value=20),
)
def test_extra_lines_never_break_a_match(expected: list[str], extra: list[str], index: int) -> None:
    task = make_task()
    lines = list(expected)
    for line in extra:
        lines.insert(index % (len(lines) + 1), line)
    assert check(reader(thanks_page(lines)), task, tuple(expected)) is True


def _oracle(pages: Sequence[PageText], heading: str, lines: tuple[str, ...]) -> bool:
    """Abschnitt 3 wörtlich: eine Seite mit passender Überschrift und allen Zeilen."""
    for page in pages:
        page_lines = {line.strip() for line in page.text.split("\n")}
        if any(h.strip() == heading for h in page.headings) and all(
            line in page_lines for line in lines
        ):
            return True
    return False


PAGE = st.builds(
    PageText,
    headings=st.lists(st.sampled_from(["H", " H", "H ", "h", "HH", ""]), max_size=3).map(tuple),
    text=st.lists(st.text(alphabet="ab \t", max_size=4), max_size=6).map("\n".join),
)


@settings(max_examples=300, deadline=None)
@given(
    pages=st.lists(PAGE, max_size=3),
    lines=st.lists(st.text(alphabet="ab", min_size=1, max_size=3), min_size=1, max_size=3),
)
def test_result_matches_the_specified_rule(pages: list[PageText], lines: list[str]) -> None:
    task = make_task()
    goal_check = DomGoalCheck(reader(*pages), "H", tuple(lines))
    assert goal_check.check(task) is _oracle(pages, "H", tuple(lines))


# --- CdpPageReader und build_goal_check -----------------------------------------------------------


@dataclass
class RecordingRunner:
    """`CommandRunner`, der nichts ausführt; ein DOM-Ziel darf ihn nicht benutzen."""

    calls: list[tuple[str, ...]] = field(default_factory=list)

    def run(self, argv: Sequence[str], *, timeout: float) -> bytes:
        self.calls.append(tuple(argv))
        return b""

    def run_detached(self, argv: Sequence[str], *, timeout: float) -> None:
        self.calls.append(tuple(argv))


@pytest.fixture
def silent_port() -> Iterator[tuple[socket.socket, int]]:
    """Ein lokaler Port, der lauscht; jede Verbindung dorthin wäre ein Fehler."""
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    server.settimeout(0.3)
    try:
        yield server, int(server.getsockname()[1])
    finally:
        server.close()


def assert_no_connection(server: socket.socket) -> None:
    try:
        connection, _ = server.accept()
    except TimeoutError:
        return
    connection.close()
    pytest.fail("Beim Erzeugen wurde eine Verbindung aufgebaut.")


def test_cdp_page_reader_does_not_connect_when_created(
    silent_port: tuple[socket.socket, int],
) -> None:
    server, port = silent_port
    page_reader: PageReader = CdpPageReader(f"http://127.0.0.1:{port}")
    assert page_reader is not None
    CdpPageReader(f"http://127.0.0.1:{port}", timeout_ms=100)
    assert_no_connection(server)


def dom_goal(port: int = 9222) -> DomGoal:
    return DomGoal.model_validate(
        {
            "kind": "dom",
            "cdp_url": f"http://127.0.0.1:{port}",
            "heading": HEADING,
            "lines": list(order_lines()),
        }
    )


def test_build_goal_check_for_dom_goal_gives_dom_goal_check() -> None:
    runner = RecordingRunner()
    goal_check = build_goal_check(dom_goal(), runner)
    assert isinstance(goal_check, DomGoalCheck)
    assert runner.calls == []


def test_build_goal_check_for_dom_goal_does_not_connect(
    silent_port: tuple[socket.socket, int],
) -> None:
    server, port = silent_port
    runner = RecordingRunner()
    goal_check = build_goal_check(dom_goal(port), runner)
    assert isinstance(goal_check, DomGoalCheck)
    assert_no_connection(server)
    assert runner.calls == []
