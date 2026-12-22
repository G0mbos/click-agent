"""Property-Tests für den Export (docs/SPEC-TRAININGSDATEN.md, 6).

- Roundtrip: Ziel-Antwort → `parse_reply` + `_map_action` ergibt genau die aufgezeichnete Aktion,
  für beliebige Bildschirmgrößen und beliebige Klickpunkte, die GUI-Owl treffen kann.
- Bilder: Anzahl `<image>` == Anzahl Bilder <= 5; `loss` nur bei der letzten Nachricht `true`.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from export_fixtures import (
    IMAGE_TAG,
    TraceStep,
    assert_reply_matches,
    content,
    images,
    make_dirs,
    messages,
    png,
    point_for,
    read_train,
    target,
    write_plan,
    write_run,
    write_task,
)
from hypothesis import given, settings
from hypothesis import strategies as st

from click_agent.domain.actions import Action, Click, Finish, Key, TypeText, Wait
from click_agent.domain.task import ScreenSize

_TEXT = (
    st.text(
        alphabet=st.characters(categories=("L", "N", "Zs", "P", "S"), exclude_characters="<>"),
        min_size=1,
        max_size=80,
    )
    .map(str.strip)
    .filter(bool)
)
_CHORDS = st.sampled_from(
    [("tab",), ("enter",), ("ctrl", "s"), ("shift", "tab"), ("escape",), ("ctrl", "shift", "a")]
)
_SECONDS = st.sampled_from([0.5, 1.0, 1.5, 2.0, 2.25, 3.0, 10.0, 0.1])


def _one_step_export(
    screen: ScreenSize, plan_step: dict[str, object], action: Action, text: str | None
) -> str:
    """Exportiert einen Lauf mit einem Plan-Schritt + Ende; liefert die erste Ziel-Antwort."""
    with tempfile.TemporaryDirectory() as folder:
        dirs = make_dirs(Path(folder))
        write_plan(dirs.plaene, [plan_step])
        write_task(dirs.aufgaben, "p", screen=screen)
        image = png(screen.width, screen.height, (10, 20, 30))
        rationale = "Plan bb, Schritt 1/1" + (f": {text}" if text is not None else "")
        steps = [
            TraceStep(number=1, action=action, rationale=rationale, image=image),
            TraceStep(
                number=2,
                action=Finish(claimed="success", reason="Plan bb vollständig ausgeführt"),
                rationale="Plan bb, Ende: Done.",
                image=image,
            ),
        ]
        write_run(dirs.laeufe, "p", steps)
        report = dirs.export()
        assert report.verwendet == ["p"], report.verworfen
        return target(read_train(dirs.out)[0])


_SCREENS = st.builds(
    ScreenSize, width=st.integers(min_value=50, max_value=2600), height=st.integers(50, 1700)
)
_COORD = st.integers(min_value=0, max_value=1000)


@settings(max_examples=40, deadline=None)
@given(screen=_SCREENS, x=_COORD, y=_COORD, count=st.sampled_from([1, 2]), text=_TEXT)
def test_click_reply_roundtrips_to_the_recorded_click(
    screen: ScreenSize, x: int, y: int, count: int, text: str
) -> None:
    action = Click(point=point_for(x, y, screen), count=count)
    kind = "click" if count == 1 else "double_click"
    reply = _one_step_export(screen, {"kind": kind, "target": "Ziel"}, action, text)
    assert_reply_matches(reply, text, action, screen)


@settings(max_examples=40, deadline=None)
@given(typed=_TEXT.filter(lambda t: "{" not in t and "}" not in t), text=_TEXT)
def test_type_reply_roundtrips_to_the_recorded_text(typed: str, text: str) -> None:
    screen = ScreenSize(width=320, height=200)
    action = TypeText(text=typed)
    reply = _one_step_export(screen, {"kind": "type_text", "text": typed}, action, text)
    assert_reply_matches(reply, text, action, screen)


@settings(max_examples=25, deadline=None)
@given(chord=_CHORDS, text=_TEXT)
def test_key_reply_roundtrips_to_the_recorded_keys(chord: tuple[str, ...], text: str) -> None:
    screen = ScreenSize(width=320, height=200)
    action = Key(keys=chord)
    reply = _one_step_export(screen, {"kind": "key", "keys": list(chord)}, action, text)
    assert_reply_matches(reply, text, action, screen)


@settings(max_examples=25, deadline=None)
@given(seconds=_SECONDS)
def test_wait_reply_roundtrips_to_the_recorded_wait(seconds: float) -> None:
    screen = ScreenSize(width=320, height=200)
    action = Wait(seconds=seconds)
    reply = _one_step_export(screen, {"kind": "wait", "seconds": seconds}, action, None)
    assert_reply_matches(reply, f"Wait {seconds!r} seconds.", action, screen)


@settings(max_examples=30, deadline=None)
@given(length=st.integers(min_value=1, max_value=12))
def test_image_tags_equal_images_at_most_five_and_only_last_reply_has_loss(length: int) -> None:
    screen = ScreenSize(width=64, height=40)
    with tempfile.TemporaryDirectory() as folder:
        dirs = make_dirs(Path(folder))
        write_plan(dirs.plaene, [{"kind": "key", "keys": ["tab"]}] * length)
        write_task(dirs.aufgaben, "p", screen=screen)
        steps = [
            TraceStep(
                number=n + 1,
                action=Key(keys=("tab",)),
                rationale=f"Plan bb, Schritt {n + 1}/{length}: Press Tab.",
                image=png(64, 40, (n * 7 % 256, 0, 0)),
            )
            for n in range(length)
        ]
        steps.append(
            TraceStep(
                number=length + 1,
                action=Finish(claimed="success", reason="fertig"),
                rationale="Plan bb, Ende: Done.",
                image=png(64, 40, (0, 0, 0)),
            )
        )
        write_run(dirs.laeufe, "p", steps)
        report = dirs.export()
        examples = read_train(dirs.out)
    assert report.beispiele == length + 1
    assert len(examples) == length + 1
    for example in examples:
        msgs = messages(example)
        tags = sum(content(m).count(IMAGE_TAG) for m in msgs)
        assert tags == len(images(example)) <= 5
        assert msgs[-1]["loss"] is True
        assert all(m.get("loss") is not True for m in msgs[:-1])
        assert all(("loss" in m) == (m["role"] == "assistant") for m in msgs)
