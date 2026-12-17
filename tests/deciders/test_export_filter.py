"""Export: Filter (Variante B) und Fehlerpfade (docs/SPEC-TRAININGSDATEN.md, 6).

Jeder Verwerfungsgrund verwirft genau den betroffenen Lauf; ein guter Lauf daneben wird trotzdem
exportiert. Ungültige Ordner führen zu `ExportError`.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable
from pathlib import Path

import pytest
from export_fixtures import (
    BEREICH_ALPHA,
    Dirs,
    TraceStep,
    event_line,
    examples_of,
    make_dirs,
    point_for,
    read_train,
    screen_1280,
    standard_steps,
    success_events,
    write_plan,
    write_run,
    write_task,
)

from click_agent.domain.actions import Action, Click, Finish, Key, Point, TypeText, Wait
from click_agent.domain.task import ScreenSize
from click_agent.export import ExportError

GOOD = "gut-1"
BAD = "schlecht-1"


def _with_good_run(tmp_path: Path) -> Dirs:
    dirs = make_dirs(tmp_path)
    write_plan(dirs.plaene)
    write_task(dirs.aufgaben, GOOD)
    write_run(dirs.laeufe, GOOD, standard_steps())
    return dirs


def _assert_only_bad_dropped(dirs: Dirs) -> None:
    report = dirs.export()
    assert report.verwendet == [GOOD]
    assert set(report.verworfen) == {BAD}
    assert report.verworfen[BAD].strip(), "Grund darf nicht leer sein"
    assert report.beispiele == 7
    assert len(read_train(dirs.out)) == 7
    assert examples_of(dirs.out, BAD) == []
    assert not (dirs.out / "images" / BAD).exists()
    bericht = json.loads((dirs.out / "bericht.json").read_text(encoding="utf-8"))
    assert set(bericht["verworfen"]) == {BAD}


def _bad_run(tmp_path: Path, change: Callable[[list[TraceStep]], list[TraceStep]]) -> Dirs:
    dirs = _with_good_run(tmp_path)
    write_task(dirs.aufgaben, BAD)
    write_run(dirs.laeufe, BAD, change(standard_steps()))
    return dirs


def _replace(
    steps: list[TraceStep],
    index: int,
    *,
    number: int | None = None,
    action: Action | None = None,
    rationale: str | None = None,
    goal: str | None = None,
) -> list[TraceStep]:
    old = steps[index]
    new = list(steps)
    new[index] = dataclasses.replace(
        old,
        number=old.number if number is None else number,
        action=old.action if action is None else action,
        rationale=old.rationale if rationale is None else rationale,
        goal=old.goal if goal is None else goal,
    )
    return new


# --- 1. Endzustand -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("event", "from_state", "to_state"),
    [
        ("goal_not_met", "goal_check", "fehlgeschlagen"),
        ("budget_exhausted", "decide", "abgebrochen"),
        ("goal_met", "goal_check", "fehlgeschlagen"),
    ],
)
def test_run_without_goal_met_into_erfolg_is_dropped(
    tmp_path: Path, event: str, from_state: str, to_state: str
) -> None:
    dirs = _with_good_run(tmp_path)
    write_task(dirs.aufgaben, BAD)
    events = [*success_events(8)[:2], event_line(2, event, from_state, to_state, 8)]
    write_run(dirs.laeufe, BAD, standard_steps(), events=events)
    _assert_only_bad_dropped(dirs)


def test_run_whose_goal_met_is_not_the_last_event_is_dropped(tmp_path: Path) -> None:
    dirs = _with_good_run(tmp_path)
    write_task(dirs.aufgaben, BAD)
    events = [*success_events(8), event_line(3, "crash", "erfolg", "fehlgeschlagen", 8)]
    write_run(dirs.laeufe, BAD, standard_steps(), events=events)
    _assert_only_bad_dropped(dirs)


def test_run_with_empty_events_file_is_dropped(tmp_path: Path) -> None:
    dirs = _with_good_run(tmp_path)
    write_task(dirs.aufgaben, BAD)
    write_run(dirs.laeufe, BAD, standard_steps(), events=[])
    _assert_only_bad_dropped(dirs)


# --- 2. Herkunft -------------------------------------------------------------------------------


def test_run_with_plan_without_quelle_nutzer_is_dropped(tmp_path: Path) -> None:
    dirs = _with_good_run(tmp_path)
    write_plan(dirs.plaene, file="fremd.yaml", quelle=None)
    write_task(dirs.aufgaben, BAD, plan_file="fremd.yaml")
    write_run(dirs.laeufe, BAD, standard_steps())
    _assert_only_bad_dropped(dirs)


# --- 3. Plan-Schritte in der rationale ----------------------------------------------------------


def _drop(index: int) -> Callable[[list[TraceStep]], list[TraceStep]]:
    return lambda steps: [s for i, s in enumerate(steps) if i != index]


def _duplicate(index: int) -> Callable[[list[TraceStep]], list[TraceStep]]:
    def change(steps: list[TraceStep]) -> list[TraceStep]:
        new = [*steps[: index + 1], steps[index], *steps[index + 1 :]]
        return [_replace([s], 0, number=n + 1)[0] for n, s in enumerate(new)]

    return change


def _swap(i: int, j: int) -> Callable[[list[TraceStep]], list[TraceStep]]:
    def change(steps: list[TraceStep]) -> list[TraceStep]:
        a, b = steps[i], steps[j]
        new = _replace(steps, i, action=b.action, rationale=b.rationale)
        return _replace(new, j, action=a.action, rationale=a.rationale)

    return change


def _rationale(index: int, text: str) -> Callable[[list[TraceStep]], list[TraceStep]]:
    return lambda steps: _replace(steps, index, rationale=text)


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(_drop(1), id="schritt-fehlt"),
        pytest.param(_drop(6), id="ende-fehlt"),
        pytest.param(_duplicate(1), id="schritt-doppelt"),
        pytest.param(_duplicate(6), id="ende-doppelt"),
        pytest.param(_swap(1, 4), id="reihenfolge"),
        pytest.param(_rationale(0, "Click the alpha button."), id="ohne-praefix"),
        pytest.param(
            _rationale(0, "Plan anderer, Schritt 1/6: Click the alpha button."), id="anderer-plan"
        ),
        pytest.param(
            _rationale(0, "Plan bb, Schritt 1/7: Click the alpha button."), id="falsches-n"
        ),
        pytest.param(
            _rationale(6, "Plan bb, Schritt 7/6: Terminate the task with success."),
            id="ende-als-schritt",
        ),
        pytest.param(
            lambda steps: [
                *steps,
                TraceStep(
                    number=9,
                    action=Click(point=point_for(150, 150, screen_1280())),
                    rationale="Plan bb, Schritt 6/6: Click the gamma tab.",
                    image=steps[0].image,
                ),
            ],
            id="schritt-nach-ende",
        ),
    ],
)
def test_run_whose_rationales_do_not_follow_the_plan_is_dropped(
    tmp_path: Path, change: Callable[[list[TraceStep]], list[TraceStep]]
) -> None:
    _assert_only_bad_dropped(_bad_run(tmp_path, change))


def test_gaps_in_trace_step_numbers_are_normal(tmp_path: Path) -> None:
    dirs = make_dirs(tmp_path)
    write_plan(dirs.plaene)
    write_task(dirs.aufgaben, GOOD)
    steps = [_replace([s], 0, number=3 * n + 2)[0] for n, s in enumerate(standard_steps())]
    write_run(dirs.laeufe, GOOD, steps)
    report = dirs.export()
    assert report.verwendet == [GOOD]
    assert report.beispiele == 7


# --- 4. Bereich und Aktionsart ------------------------------------------------------------------


def test_click_one_pixel_outside_bereich_is_dropped(tmp_path: Path) -> None:
    screen = ScreenSize(width=1000, height=1000)  # 1:1, jeder Pixel ist erreichbar
    dirs = _with_good_run(tmp_path)
    write_task(dirs.aufgaben, BAD, screen=screen)
    x1, y1, _, _ = BEREICH_ALPHA
    steps = _replace(standard_steps(screen), 0, action=Click(point=point_for(x1 - 1, y1, screen)))
    write_run(dirs.laeufe, BAD, steps)
    _assert_only_bad_dropped(dirs)


def test_double_click_below_bereich_is_dropped(tmp_path: Path) -> None:
    screen = ScreenSize(width=1000, height=1000)
    dirs = _with_good_run(tmp_path)
    write_task(dirs.aufgaben, BAD, screen=screen)
    steps = _replace(
        standard_steps(screen), 3, action=Click(point=point_for(350, 351, screen), count=2)
    )
    write_run(dirs.laeufe, BAD, steps)
    _assert_only_bad_dropped(dirs)


def test_click_point_that_no_coordinate_0_to_1000_reaches_is_dropped(tmp_path: Path) -> None:
    """Bei 1280 px Breite trifft `to_screen` x=4 nie (3 → 3, 4 → 5): kein exakter Roundtrip."""
    screen = screen_1280()
    assert all(point_for(c, 0, screen).x != 4 for c in range(1001))  # Voraussetzung des Tests
    steps = _replace(standard_steps(), 5, action=Click(point=Point(x=4, y=400)))  # ohne Bereich
    _assert_only_bad_dropped(_bad_run(tmp_path, lambda _: steps))


def test_click_anywhere_is_fine_when_the_plan_step_has_no_bereich(tmp_path: Path) -> None:
    dirs = make_dirs(tmp_path)
    write_plan(dirs.plaene)
    write_task(dirs.aufgaben, GOOD)
    steps = _replace(standard_steps(), 5, action=Click(point=point_for(0, 0, screen_1280())))
    write_run(dirs.laeufe, GOOD, steps)
    assert dirs.export().verwendet == [GOOD]


@pytest.mark.parametrize(
    ("index", "action"),
    [
        pytest.param(0, Key(keys=("tab",)), id="klick-als-taste"),
        pytest.param(
            0, Click(point=point_for(117, 156, screen_1280()), count=2), id="klick-doppelt"
        ),
        pytest.param(
            0, Click(point=point_for(117, 156, screen_1280()), button="right"), id="rechtsklick"
        ),
        pytest.param(3, Click(point=point_for(273, 406, screen_1280())), id="doppel-als-einfach"),
        pytest.param(1, Key(keys=("enter",)), id="text-als-taste"),
        pytest.param(4, TypeText(text="s"), id="taste-als-text"),
        pytest.param(2, Key(keys=("tab",)), id="warten-als-taste"),
        pytest.param(1, Wait(seconds=1.0), id="text-als-warten"),
        pytest.param(6, Wait(seconds=1.0), id="ende-ohne-finish"),
        pytest.param(6, Finish(claimed="failure", reason="x"), id="ende-mit-failure"),
    ],
)
def test_action_kind_that_does_not_match_the_plan_step_is_dropped(
    tmp_path: Path, index: int, action: Click | Key | TypeText | Wait | Finish
) -> None:
    _assert_only_bad_dropped(
        _bad_run(tmp_path, lambda steps: _replace(steps, index, action=action))
    )


# --- 5. Ziel ---------------------------------------------------------------------------------


def test_run_whose_trace_goal_differs_from_the_task_goal_is_dropped(tmp_path: Path) -> None:
    dirs = _with_good_run(tmp_path)
    write_task(dirs.aufgaben, BAD, goal="Ein ganz anderes Ziel.")
    write_run(dirs.laeufe, BAD, standard_steps())
    _assert_only_bad_dropped(dirs)


def test_run_with_one_trace_line_of_another_goal_is_dropped(tmp_path: Path) -> None:
    _assert_only_bad_dropped(
        _bad_run(tmp_path, lambda steps: _replace(steps, 3, goal="Anderes Ziel."))
    )


# --- Leerer Action-Text ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("index", "rationale"),
    [
        pytest.param(0, "Plan bb, Schritt 1/6", id="klick-ohne-text"),
        pytest.param(0, "Plan bb, Schritt 1/6: ", id="klick-leerer-text"),
        pytest.param(4, "Plan bb, Schritt 5/6", id="taste-ohne-text"),
        pytest.param(1, "Plan bb, Schritt 2/6", id="text-ohne-text"),
    ],
)
def test_empty_action_text_for_non_wait_steps_is_dropped(
    tmp_path: Path, index: int, rationale: str
) -> None:
    _assert_only_bad_dropped(
        _bad_run(tmp_path, lambda steps: _replace(steps, index, rationale=rationale))
    )


# --- 6. Kaputte oder fehlende Dateien je Lauf ---------------------------------------------


def _break_trace_json(run_dir: Path) -> None:
    path = run_dir / "trace" / "trace.jsonl"
    lines = path.read_text(encoding="utf-8").splitlines()
    lines[2] = lines[2][:-5]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _break_events_json(run_dir: Path) -> None:
    (path,) = run_dir.glob("events-*.jsonl")
    path.write_text(path.read_text(encoding="utf-8") + "{kaputt\n", encoding="utf-8")


def _second_events_file(run_dir: Path) -> None:
    (run_dir / "events-schlecht-1-20261217-130000.jsonl").write_text(
        "".join(f"{line}\n" for line in success_events(8)), encoding="utf-8"
    )


def _no_events_file(run_dir: Path) -> None:
    (path,) = run_dir.glob("events-*.jsonl")
    path.unlink()


@pytest.mark.parametrize(
    "damage",
    [
        pytest.param(lambda d: (d / "trace" / "trace.jsonl").unlink(), id="ohne-trace"),
        pytest.param(lambda d: (d / "trace" / "005.png").unlink(), id="bild-fehlt"),
        pytest.param(
            lambda d: (d / "trace" / "005.png").write_bytes(b"kein png"), id="bild-kaputt"
        ),
        pytest.param(_break_trace_json, id="trace-json-kaputt"),
        pytest.param(_break_events_json, id="events-json-kaputt"),
        pytest.param(_no_events_file, id="ohne-events"),
        pytest.param(_second_events_file, id="zwei-events"),
    ],
)
def test_run_with_missing_or_broken_files_is_dropped(
    tmp_path: Path, damage: Callable[[Path], None]
) -> None:
    dirs = _with_good_run(tmp_path)
    write_task(dirs.aufgaben, BAD)
    damage(write_run(dirs.laeufe, BAD, standard_steps()))
    _assert_only_bad_dropped(dirs)


def test_run_without_task_file_is_dropped(tmp_path: Path) -> None:
    dirs = _with_good_run(tmp_path)
    write_run(dirs.laeufe, BAD, standard_steps())
    _assert_only_bad_dropped(dirs)


def test_run_with_broken_task_file_is_dropped(tmp_path: Path) -> None:
    dirs = _with_good_run(tmp_path)
    write_task(dirs.aufgaben, BAD).write_text("{kaputt", encoding="utf-8")
    write_run(dirs.laeufe, BAD, standard_steps())
    _assert_only_bad_dropped(dirs)


def test_run_whose_plan_file_is_missing_is_dropped(tmp_path: Path) -> None:
    dirs = _with_good_run(tmp_path)
    write_task(dirs.aufgaben, BAD, plan_file="fehlt.yaml")
    write_run(dirs.laeufe, BAD, standard_steps())
    _assert_only_bad_dropped(dirs)


def test_run_whose_plan_name_is_not_in_the_plan_file_is_dropped(tmp_path: Path) -> None:
    dirs = _with_good_run(tmp_path)
    write_task(dirs.aufgaben, BAD, plan_name="gibt_es_nicht")
    write_run(dirs.laeufe, BAD, standard_steps())
    _assert_only_bad_dropped(dirs)


def test_run_with_invalid_plan_file_is_dropped(tmp_path: Path) -> None:
    dirs = _with_good_run(tmp_path)
    (dirs.plaene / "kaputt.yaml").write_text("plans: [nicht: gueltig", encoding="utf-8")
    write_task(dirs.aufgaben, BAD, plan_file="kaputt.yaml")
    write_run(dirs.laeufe, BAD, standard_steps())
    _assert_only_bad_dropped(dirs)


# --- Ordnerfehler → ExportError ------------------------------------------------------------------


@pytest.mark.parametrize("which", ["laeufe", "aufgaben", "plaene"])
def test_missing_input_folder_raises_export_error(tmp_path: Path, which: str) -> None:
    dirs = _with_good_run(tmp_path)
    setattr(dirs, which, tmp_path / "fehlt")
    with pytest.raises(ExportError):
        dirs.export()
    assert not dirs.out.exists()


@pytest.mark.parametrize("which", ["laeufe", "aufgaben", "plaene"])
def test_input_path_that_is_a_file_raises_export_error(tmp_path: Path, which: str) -> None:
    dirs = _with_good_run(tmp_path)
    datei = tmp_path / "datei.txt"
    datei.write_text("x", encoding="utf-8")
    setattr(dirs, which, datei)
    with pytest.raises(ExportError):
        dirs.export()


def test_non_empty_out_folder_raises_export_error_and_is_left_untouched(tmp_path: Path) -> None:
    dirs = _with_good_run(tmp_path)
    dirs.out.mkdir()
    (dirs.out / "alt.txt").write_text("bleibt", encoding="utf-8")
    with pytest.raises(ExportError):
        dirs.export()
    assert [p.name for p in dirs.out.iterdir()] == ["alt.txt"]
    assert (dirs.out / "alt.txt").read_text(encoding="utf-8") == "bleibt"


def test_out_path_that_is_a_file_raises_export_error(tmp_path: Path) -> None:
    dirs = _with_good_run(tmp_path)
    dirs.out.write_text("x", encoding="utf-8")
    with pytest.raises(ExportError):
        dirs.export()


def test_export_error_is_a_value_error() -> None:
    assert issubclass(ExportError, ValueError)


def test_all_runs_dropped_gives_empty_train_file_and_report(tmp_path: Path) -> None:
    dirs = make_dirs(tmp_path)
    write_plan(dirs.plaene, quelle=None)
    write_task(dirs.aufgaben, BAD)
    write_run(dirs.laeufe, BAD, standard_steps())
    report = dirs.export()
    assert report.verwendet == []
    assert set(report.verworfen) == {BAD}
    assert report.beispiele == 0
    assert (dirs.out / "train.jsonl").read_text(encoding="utf-8") == ""
