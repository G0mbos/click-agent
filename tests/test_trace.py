"""Lauf-Aufzeichnung `TraceDecider` (docs/SPEC-TRAININGSDATEN.md, Abschnitt 6).

Festgelegt im Auftrag „Lauf-Aufzeichnung“ (Modul `click_agent.trace`):
- `TraceError(ValueError)`.
- `TraceDecider(inner, out_dir)` erfüllt `Decider`, legt `out_dir` mit Eltern an; ein nicht leerer
  Ordner oder eine Datei an dieser Stelle → `TraceError` (nie Läufe mischen oder überschreiben).
- `decide(ctx)`: n = len(ctx.history) + 1; ruft `inner.decide(ctx)`. Wirft inner, wird nichts
  geschrieben und die Ausnahme unverändert weitergereicht. Sonst `out_dir/{n:03d}.png` exklusiv
  (Bytes unverändert; existiert → `TraceError`) und eine UTF-8-JSON-Zeile an `trace.jsonl` mit genau
  `step`, `image`, `goal`, `action` (model_dump(mode="json")), `rationale`. Rückgabe: dasselbe
  Entscheidungsobjekt.
Echte Dateien in `tmp_path`, Fake-Decider statt Modell.
"""

from __future__ import annotations

import json
import string
import tempfile
from collections.abc import Callable, Sequence
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import TypeAdapter

from click_agent.core.protocols import (
    Decider,
    Decision,
    DecisionContext,
    DecisionError,
    Observation,
    StepOutcome,
    StepRecord,
    Usage,
)
from click_agent.domain.actions import (
    KNOWN_KEYS,
    Action,
    ActionKind,
    Click,
    ClickRef,
    Drag,
    FillRef,
    Finish,
    Key,
    Point,
    RequestInput,
    Scroll,
    TypeText,
    Wait,
)
from click_agent.domain.task import ScreenSize, Task
from click_agent.trace import TraceDecider, TraceError

SCREEN = ScreenSize(width=1280, height=800)
PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR-fake-\xff\xfe\x00bytes"
GOAL = "Buche 12,34 € Porto für „Büro“"
ACTION_ADAPTER: TypeAdapter[Action] = TypeAdapter(Action)
TRACE_KEYS = {"step", "image", "goal", "action", "rationale"}


def make_task(goal: str = GOAL) -> Task:
    return Task(
        id="t-trace",
        goal=goal,
        screen=SCREEN,
        allowed_kinds=frozenset({ActionKind.CLICK, ActionKind.TYPE_TEXT, ActionKind.KEY}),
    )


def make_ctx(done: int = 0, image: bytes = PNG_BYTES, goal: str = GOAL) -> DecisionContext:
    history = tuple(
        StepRecord(step=i + 1, action=None, outcome=StepOutcome.EXECUTED, detail="")
        for i in range(done)
    )
    return DecisionContext(
        task=make_task(goal),
        observation=Observation(fingerprint=f"fp-{done}", size=SCREEN, image=image),
        history=history,
    )


def decision(action: Action | None = None, rationale: str = "Feld Betrag anklicken") -> Decision:
    return Decision(
        action=action if action is not None else Click(point=Point(x=10, y=20)),
        usage=Usage(input_tokens=12, output_tokens=3, cost_usd=Decimal("0.001")),
        rationale=rationale,
    )


class FakeDecider:
    """Gibt die vorgegebenen Entscheidungen der Reihe nach zurück (Ausnahmen werden geworfen)."""

    def __init__(self, script: Sequence[Decision | Exception]) -> None:
        self._script = list(script)
        self.seen: list[DecisionContext] = []

    def decide(self, ctx: DecisionContext) -> Decision:
        self.seen.append(ctx)
        item = self._script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class RaisingDecider:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def decide(self, ctx: DecisionContext) -> Decision:
        raise self.error


def read_lines(out_dir: Path) -> list[dict[str, object]]:
    text = (out_dir / "trace.jsonl").read_bytes().decode("utf-8")
    return [json.loads(line) for line in text.splitlines()]


def contents(out_dir: Path) -> list[str]:
    return sorted(p.name for p in out_dir.iterdir())


# --- Fehlerklasse und Protokoll ------------------------------------------------------------------


def test_trace_error_is_value_error() -> None:
    assert issubclass(TraceError, ValueError)


def test_trace_decider_satisfies_decider_protocol(tmp_path: Path) -> None:
    inner = FakeDecider([decision()])
    wrapped: Decider = TraceDecider(inner, tmp_path / "trace")
    assert wrapped.decide(make_ctx()).action == Click(point=Point(x=10, y=20))


def test_inner_is_public(tmp_path: Path) -> None:
    inner = FakeDecider([])
    assert TraceDecider(inner, tmp_path / "trace").inner is inner


# --- Ausgabeordner -------------------------------------------------------------------------------


def test_missing_out_dir_is_created_with_parents(tmp_path: Path) -> None:
    out_dir = tmp_path / "a" / "b" / "trace"
    TraceDecider(FakeDecider([]), out_dir)
    assert out_dir.is_dir()
    assert contents(out_dir) == []


def test_existing_empty_out_dir_is_accepted(tmp_path: Path) -> None:
    out_dir = tmp_path / "trace"
    out_dir.mkdir()
    TraceDecider(FakeDecider([decision()]), out_dir).decide(make_ctx())
    assert contents(out_dir) == ["001.png", "trace.jsonl"]


@pytest.mark.parametrize(
    "fill",
    [
        lambda d: (d / "trace.jsonl").write_text("{}\n", encoding="utf-8"),
        lambda d: (d / "001.png").write_bytes(b"alt"),
        lambda d: (d / ".hidden").write_bytes(b""),
        lambda d: (d / "sub").mkdir(),
    ],
    ids=["old-trace", "old-image", "hidden-file", "subdir"],
)
def test_non_empty_out_dir_is_rejected_and_left_untouched(
    tmp_path: Path, fill: Callable[[Path], object]
) -> None:
    out_dir = tmp_path / "trace"
    out_dir.mkdir()
    fill(out_dir)
    before = {p.name: (p.read_bytes() if p.is_file() else None) for p in out_dir.iterdir()}

    with pytest.raises(TraceError):
        TraceDecider(FakeDecider([decision()]), out_dir)

    after = {p.name: (p.read_bytes() if p.is_file() else None) for p in out_dir.iterdir()}
    assert after == before


def test_out_dir_that_is_a_file_is_rejected(tmp_path: Path) -> None:
    out_file = tmp_path / "trace"
    out_file.write_bytes(b"keine Aufzeichnung")
    with pytest.raises(TraceError):
        TraceDecider(FakeDecider([]), out_file)
    assert out_file.read_bytes() == b"keine Aufzeichnung"


# --- Ein Schritt ---------------------------------------------------------------------------------


def test_decide_returns_the_same_decision_object(tmp_path: Path) -> None:
    expected = decision()
    result = TraceDecider(FakeDecider([expected]), tmp_path / "trace").decide(make_ctx())
    assert result is expected


def test_inner_receives_the_context(tmp_path: Path) -> None:
    inner = FakeDecider([decision()])
    ctx = make_ctx(done=2)
    TraceDecider(inner, tmp_path / "trace").decide(ctx)
    assert inner.seen == [ctx]


def test_first_step_writes_image_bytes_unchanged(tmp_path: Path) -> None:
    out_dir = tmp_path / "trace"
    TraceDecider(FakeDecider([decision()]), out_dir).decide(make_ctx())
    assert (out_dir / "001.png").read_bytes() == PNG_BYTES


def test_step_number_is_history_length_plus_one(tmp_path: Path) -> None:
    out_dir = tmp_path / "trace"
    TraceDecider(FakeDecider([decision()]), out_dir).decide(make_ctx(done=4))
    assert contents(out_dir) == ["005.png", "trace.jsonl"]
    [line] = read_lines(out_dir)
    assert line["step"] == 5
    assert line["image"] == "005.png"


def test_step_number_above_999_is_not_truncated(tmp_path: Path) -> None:
    out_dir = tmp_path / "trace"
    TraceDecider(FakeDecider([decision()]), out_dir).decide(make_ctx(done=999))
    assert (out_dir / "1000.png").read_bytes() == PNG_BYTES
    assert read_lines(out_dir)[0]["image"] == "1000.png"


def test_trace_line_has_exactly_the_specified_fields(tmp_path: Path) -> None:
    out_dir = tmp_path / "trace"
    action = TypeText(text="12,34", expectation="Betrag steht im Feld")
    TraceDecider(FakeDecider([decision(action, "Betrag eintippen")]), out_dir).decide(make_ctx())

    [line] = read_lines(out_dir)
    assert set(line) == TRACE_KEYS
    assert line == {
        "step": 1,
        "image": "001.png",
        "goal": GOAL,
        "action": action.model_dump(mode="json"),
        "rationale": "Betrag eintippen",
    }


def test_trace_file_is_utf8_with_one_object_per_line(tmp_path: Path) -> None:
    out_dir = tmp_path / "trace"
    TraceDecider(FakeDecider([decision(rationale="Feld „Größe“ wählen")]), out_dir).decide(
        make_ctx()
    )
    raw = (out_dir / "trace.jsonl").read_bytes()
    text = raw.decode("utf-8")
    assert text.endswith("\n")
    assert len(text.splitlines()) == 1
    line = json.loads(text.splitlines()[0])
    assert line["goal"] == GOAL
    assert line["rationale"] == "Feld „Größe“ wählen"


def test_empty_rationale_is_written_as_empty_string(tmp_path: Path) -> None:
    out_dir = tmp_path / "trace"
    plain = Decision(action=Click(point=Point(x=1, y=1)), usage=Usage())
    TraceDecider(FakeDecider([plain]), out_dir).decide(make_ctx())
    assert read_lines(out_dir)[0]["rationale"] == ""


def test_usage_is_not_part_of_the_trace(tmp_path: Path) -> None:
    out_dir = tmp_path / "trace"
    TraceDecider(FakeDecider([decision()]), out_dir).decide(make_ctx())
    assert "usage" not in read_lines(out_dir)[0]


ALL_KINDS: list[Action] = [
    Click(point=Point(x=640, y=400), button="right", count=2, expectation="Menü offen"),
    Drag(start=Point(x=0, y=0), end=Point(x=1279, y=799)),
    Scroll(point=Point(x=5, y=6), dx=0, dy=-3),
    TypeText(text='Porto\nZeile 2 "zitiert"'),
    Key(keys=("ctrl", "s")),
    Wait(seconds=1.5),
    ClickRef(ref="ref_12", role="button", name="Speichern", nth=0),
    FillRef(ref="ref_3", role="checkbox", name="AGB", nth=1, value=True),
    FillRef(ref="ref_4", role="textbox", name="Betrag", nth=0, value="12,34"),
    RequestInput(question="Welches Konto?"),
    Finish(claimed="success", reason="Buchung gespeichert"),
]


@pytest.mark.parametrize("action", ALL_KINDS, ids=lambda a: a.kind.value)
def test_action_json_validates_back_to_the_same_action(tmp_path: Path, action: Action) -> None:
    out_dir = tmp_path / "trace"
    TraceDecider(FakeDecider([decision(action)]), out_dir).decide(make_ctx())
    stored = read_lines(out_dir)[0]["action"]
    assert ACTION_ADAPTER.validate_python(stored) == action


# --- Mehrere Schritte ----------------------------------------------------------------------------


def test_consecutive_steps_append_lines_in_order(tmp_path: Path) -> None:
    out_dir = tmp_path / "trace"
    actions: list[Action] = [
        Click(point=Point(x=1, y=2)),
        TypeText(text="8,50"),
        Finish(claimed="success", reason="fertig"),
    ]
    images = [b"bild-1", b"bild-2", b"bild-3"]
    tracer = TraceDecider(
        FakeDecider([decision(a, f"r{i}") for i, a in enumerate(actions)]), out_dir
    )
    for done, image in enumerate(images):
        tracer.decide(make_ctx(done=done, image=image))

    lines = read_lines(out_dir)
    assert [line["step"] for line in lines] == [1, 2, 3]
    assert [line["image"] for line in lines] == ["001.png", "002.png", "003.png"]
    assert [line["rationale"] for line in lines] == ["r0", "r1", "r2"]
    assert [ACTION_ADAPTER.validate_python(line["action"]) for line in lines] == actions
    assert [(out_dir / f"00{n}.png").read_bytes() for n in (1, 2, 3)] == images


# --- Fehlerpfade beim Schreiben ------------------------------------------------------------------


@pytest.mark.parametrize(
    "error",
    [DecisionError("Modell lieferte Unsinn"), RuntimeError("Netz weg")],
    ids=["decision-error", "runtime-error"],
)
def test_inner_error_propagates_unchanged_and_writes_nothing(
    tmp_path: Path, error: Exception
) -> None:
    out_dir = tmp_path / "trace"
    tracer = TraceDecider(RaisingDecider(error), out_dir)

    with pytest.raises(type(error)) as caught:
        tracer.decide(make_ctx())

    assert caught.value is error
    assert contents(out_dir) == []


def test_inner_error_after_good_step_leaves_earlier_trace_intact(tmp_path: Path) -> None:
    out_dir = tmp_path / "trace"
    error = DecisionError("kaputt")
    tracer = TraceDecider(FakeDecider([decision(), error]), out_dir)
    tracer.decide(make_ctx(done=0))
    before_lines = read_lines(out_dir)

    with pytest.raises(DecisionError) as caught:
        tracer.decide(make_ctx(done=1))

    assert caught.value is error
    assert contents(out_dir) == ["001.png", "trace.jsonl"]
    assert read_lines(out_dir) == before_lines


def test_existing_image_is_not_overwritten(tmp_path: Path) -> None:
    out_dir = tmp_path / "trace"
    tracer = TraceDecider(FakeDecider([decision(), decision()]), out_dir)
    tracer.decide(make_ctx(done=0, image=b"erstes"))

    with pytest.raises(TraceError):
        tracer.decide(make_ctx(done=0, image=b"zweites"))

    assert (out_dir / "001.png").read_bytes() == b"erstes"
    assert len(read_lines(out_dir)) == 1


def test_image_created_after_start_is_not_overwritten(tmp_path: Path) -> None:
    out_dir = tmp_path / "trace"
    tracer = TraceDecider(FakeDecider([decision()]), out_dir)
    (out_dir / "001.png").write_bytes(b"fremd")

    with pytest.raises(TraceError):
        tracer.decide(make_ctx())

    assert (out_dir / "001.png").read_bytes() == b"fremd"
    assert not (out_dir / "trace.jsonl").exists() or read_lines(out_dir) == []


# --- Eigenschaften (Hypothesis) ------------------------------------------------------------------

safe_text = st.text(
    alphabet=st.characters(codec="utf-8"), max_size=40
)  # keine Surrogate: UTF-8 kann sie nicht kodieren
points = st.builds(
    Point, x=st.integers(min_value=0, max_value=1279), y=st.integers(min_value=0, max_value=799)
)
actions: st.SearchStrategy[Action] = st.one_of(
    st.builds(Click, point=points, count=st.integers(min_value=1, max_value=3)),
    st.builds(Drag, start=points, end=points),
    st.builds(
        Scroll,
        point=points,
        dx=st.integers(min_value=-20, max_value=20),
        dy=st.integers(min_value=1, max_value=20),
    ),
    st.builds(TypeText, text=st.text(alphabet=string.printable + "äöüß€„“", min_size=1)),
    st.builds(Key, keys=st.sampled_from(sorted(KNOWN_KEYS)).map(lambda k: (k,))),
    st.builds(Wait, seconds=st.floats(min_value=0.01, max_value=30.0)),
    st.builds(Finish, claimed=st.sampled_from(["success", "failure"]), reason=safe_text),
)
steps = st.lists(st.tuples(st.binary(max_size=64), actions, safe_text), min_size=1, max_size=8)


@settings(deadline=None, max_examples=40)
@given(steps=steps, goal=safe_text)
def test_trace_mirrors_every_decision_and_image(
    steps: list[tuple[bytes, Action, str]], goal: str
) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        out_dir = Path(tmp) / "trace"
        decisions = [decision(action, rationale) for _, action, rationale in steps]
        tracer = TraceDecider(FakeDecider(decisions), out_dir)
        returned = [
            tracer.decide(make_ctx(done=i, image=image, goal=goal))
            for i, (image, _, _) in enumerate(steps)
        ]

        lines = read_lines(out_dir)
        images = sorted(p.name for p in out_dir.glob("*.png"))
        assert len(lines) == len(steps)
        assert images == [f"{n:03d}.png" for n in range(1, len(steps) + 1)]
        assert all(r is d for r, d in zip(returned, decisions, strict=True))
        for n, (line, (image, action, rationale)) in enumerate(
            zip(lines, steps, strict=True), start=1
        ):
            assert set(line) == TRACE_KEYS
            assert line["step"] == n
            assert line["image"] == f"{n:03d}.png"
            assert line["goal"] == goal
            assert line["rationale"] == rationale
            assert ACTION_ADAPTER.validate_python(line["action"]) == action
            assert (out_dir / f"{n:03d}.png").read_bytes() == image
