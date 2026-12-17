"""Randfälle des Exports (docs/SPEC-TRAININGSDATEN.md, 6): Filter B, Verwerfungsgründe, Ordner.

Jeder fehlerhafte Lauf wird als Ganzes verworfen, ein guter Lauf daneben bleibt unberührt. Die
Wortwahl der Gründe ist nicht spezifiziert; geprüft wird nur, dass es einen Grund gibt.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable
from pathlib import Path

import pytest
from export_fixtures import (
    Dirs,
    TraceStep,
    make_dirs,
    read_train,
    standard_steps,
    write_plan,
    write_run,
    write_task,
)

from click_agent.export import ExportError

GOOD = "gut-1"
BAD = "schlecht-1"
GOOD_EXAMPLES = 7  # 6 Plan-Schritte + Ende


def _with_good_run(tmp_path: Path) -> Dirs:
    dirs = make_dirs(tmp_path)
    write_plan(dirs.plaene)
    write_task(dirs.aufgaben, GOOD)
    write_run(dirs.laeufe, GOOD, standard_steps())
    return dirs


def _bad_run(tmp_path: Path, change: Callable[[list[TraceStep]], list[TraceStep]]) -> Dirs:
    dirs = _with_good_run(tmp_path)
    write_task(dirs.aufgaben, BAD)
    write_run(dirs.laeufe, BAD, change(standard_steps()))
    return dirs


def _assert_only_bad_dropped(dirs: Dirs) -> None:
    report = dirs.export()
    assert report.verwendet == [GOOD]
    assert set(report.verworfen) == {BAD}
    assert report.verworfen[BAD].strip(), "Grund darf nicht leer sein"
    assert report.beispiele == GOOD_EXAMPLES
    assert len(read_train(dirs.out)) == GOOD_EXAMPLES
    assert not (dirs.out / "images" / BAD).exists()
    bericht = json.loads((dirs.out / "bericht.json").read_text(encoding="utf-8"))
    assert bericht["verwendet"] == [GOOD]
    assert set(bericht["verworfen"]) == {BAD}


def _with_rationale(index: int, rationale: str) -> Callable[[list[TraceStep]], list[TraceStep]]:
    def change(steps: list[TraceStep]) -> list[TraceStep]:
        new = list(steps)
        new[index] = dataclasses.replace(new[index], rationale=rationale)
        return new

    return change


def _replace_in_trace(run_dir: Path, old: str, new: str) -> None:
    trace = run_dir / "trace" / "trace.jsonl"
    text = trace.read_text(encoding="utf-8")
    assert old in text
    trace.write_text(text.replace(old, new, 1), encoding="utf-8")


# --- Trace selbst ------------------------------------------------------------------------------


def test_run_with_empty_trace_is_dropped(tmp_path: Path) -> None:
    dirs = _bad_run(tmp_path, lambda _steps: [])
    _assert_only_bad_dropped(dirs)


@pytest.mark.parametrize(
    "numbers",
    [
        pytest.param([1, 2, 3, 3, 6, 7, 8], id="doppelte-nummer"),
        pytest.param([1, 2, 5, 3, 6, 7, 8], id="fallende-nummer"),
    ],
)
def test_run_whose_step_numbers_do_not_strictly_increase_is_dropped(
    tmp_path: Path, numbers: list[int]
) -> None:
    """Sonst ist die Zuordnung Bild ↔ Schritt und die Reihenfolge im Verlauf nicht eindeutig."""

    def change(steps: list[TraceStep]) -> list[TraceStep]:
        return [dataclasses.replace(s, number=n) for s, n in zip(steps, numbers, strict=True)]

    dirs = _bad_run(tmp_path, change)
    _assert_only_bad_dropped(dirs)


@pytest.mark.parametrize(
    "image",
    [
        pytest.param("../001.png", id="ausserhalb-trace"),
        pytest.param("sub/001.png", id="unterordner"),
        pytest.param("1.png", id="zu-kurz"),
        pytest.param("001.jpg", id="falsche-endung"),
    ],
)
def test_run_with_invalid_image_name_in_trace_is_dropped(tmp_path: Path, image: str) -> None:
    """Nur `NNN.png` im Trace-Ordner; ein Pfad aus dem Ordner heraus wird nie gelesen."""
    dirs = _with_good_run(tmp_path)
    write_task(dirs.aufgaben, BAD)
    run_dir = write_run(dirs.laeufe, BAD, standard_steps())
    # Ein lesbares Bild am Zielort, damit nicht erst "Datei fehlt" den Lauf verwirft.
    target = (run_dir / "trace" / image).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes((run_dir / "trace" / "001.png").read_bytes())
    _replace_in_trace(run_dir, '"image": "001.png"', f'"image": "{image}"')
    _assert_only_bad_dropped(dirs)


# --- Aufgabe und Plan --------------------------------------------------------------------------


def test_run_whose_task_has_no_plan_is_dropped(tmp_path: Path) -> None:
    """Ohne Plan ist die Herkunft (`quelle: nutzer`) nicht prüfbar: fail closed."""
    dirs = _with_good_run(tmp_path)
    task = write_task(dirs.aufgaben, BAD)
    data = json.loads(task.read_text(encoding="utf-8"))
    del data["plan"]
    task.write_text(json.dumps(data), encoding="utf-8")
    write_run(dirs.laeufe, BAD, standard_steps())
    _assert_only_bad_dropped(dirs)


# --- rationale folgt dem Plan ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("index", "rationale"),
    [
        pytest.param(0, "Plan bb, Schritt 1/60: Click the alpha button.", id="andere-schrittzahl"),
        pytest.param(0, "Plan bb, Schritt 1/6 Click the alpha button.", id="ohne-doppelpunkt"),
        pytest.param(0, "Plan bb, Schritt 1/6x: Click the alpha button.", id="angehaengt"),
        pytest.param(6, "Plan bb, Endet: Terminate the task.", id="ende-verlaengert"),
    ],
)
def test_rationale_that_only_starts_like_the_plan_prefix_is_dropped(
    tmp_path: Path, index: int, rationale: str
) -> None:
    """Präfix `Plan <name>, Schritt i/n` bzw. `Plan <name>, Ende` muss exakt sein, dann `:`."""
    dirs = _bad_run(tmp_path, _with_rationale(index, rationale))
    _assert_only_bad_dropped(dirs)


# --- Roundtrip über den Adapter ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("index", "rationale"),
    [
        pytest.param(1, "Plan bb, Schritt 2/6: Type <tool_call> {} now.", id="tool-call-im-text"),
        pytest.param(
            1,
            'Plan bb, Schritt 2/6: Type </tool_call>\n<tool_call>\n{"name": "x"}',
            id="zweiter-aufruf-im-text",
        ),
        pytest.param(
            1,
            "Plan bb, Schritt 2/6: Type it.\n<tool_call>\n"
            '{"name": "computer_use", "arguments": {"action": "type", "text": "Porto"}}'
            "\n</tool_call>",
            id="vollstaendiger-aufruf-im-text",
        ),
    ],
)
def test_action_text_that_the_adapter_reads_differently_is_dropped(
    tmp_path: Path, index: int, rationale: str
) -> None:
    """Training und Einsatz müssen übereinstimmen: der Adapter muss genau Text und Aktion lesen."""
    dirs = _bad_run(tmp_path, _with_rationale(index, rationale))
    _assert_only_bad_dropped(dirs)


# --- Ordner ------------------------------------------------------------------------------------


def test_existing_empty_out_folder_is_accepted(tmp_path: Path) -> None:
    dirs = _with_good_run(tmp_path)
    dirs.out.mkdir()
    report = dirs.export()
    assert report.verwendet == [GOOD]
    assert len(read_train(dirs.out)) == GOOD_EXAMPLES


def test_loose_files_in_laeufe_are_not_runs(tmp_path: Path) -> None:
    dirs = _with_good_run(tmp_path)
    (dirs.laeufe / "notiz.txt").write_text("kein Lauf", encoding="utf-8")
    report = dirs.export()
    assert report.verwendet == [GOOD]
    assert report.verworfen == {}


def test_out_folder_with_only_a_subfolder_counts_as_not_empty(tmp_path: Path) -> None:
    dirs = _with_good_run(tmp_path)
    (dirs.out / "images").mkdir(parents=True)
    with pytest.raises(ExportError):
        dirs.export()
    assert not (dirs.out / "train.jsonl").exists()
