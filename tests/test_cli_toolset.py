"""Feld `toolset` in der Vorlage und `web.json` (docs/SPEC-BROWSER-TOOLSET.md, Abschnitt 8).

- `toolset: Literal["computer", "browser"] = "computer"`; `browser` verlangt ein `DomGoal`.
- `web.json` nutzt den Browser-Modus mit `click_ref`, `fill_ref` und `ConfirmElement`.
- `rechner.json` bleibt beim Computer-Modus.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from click_agent.cli import DomGoal, TaskFile, load_task_file
from click_agent.domain.actions import ActionKind
from click_agent.domain.task import ConfirmElement, ConfirmKey, ConfirmRegion, Region

REPO = Path(__file__).resolve().parent.parent
TASKS = REPO / "sandbox" / "tasks"


def _file_goal() -> dict[str, object]:
    return {"path": "/out/notiz.txt", "contains": ["Hallo"]}


def _clipboard_goal() -> dict[str, object]:
    return {"kind": "clipboard", "window_class": "galculator", "equals": "4862"}


def _dom_goal() -> dict[str, object]:
    return {
        "kind": "dom",
        "cdp_url": "http://127.0.0.1:9222",
        "heading": "Danke für Ihre Bestellung",
        "lines": ["name: Max Muster"],
    }


def _data(goal: dict[str, object], **extra: object) -> dict[str, object]:
    data: dict[str, object] = {
        "task": {
            "id": "web",
            "goal": "Fülle das Formular aus.",
            "screen": {"width": 1280, "height": 800},
            "allowed_kinds": ["click", "click_ref", "fill_ref"],
        },
        "goal": goal,
        "launch": ["chromium", "http://127.0.0.1:8000/"],
    }
    data.update(extra)
    return data


def _load(tmp_path: Path, data: dict[str, object]) -> TaskFile:
    path = tmp_path / "aufgabe.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return load_task_file(path)


@pytest.mark.parametrize("goal", [_file_goal, _clipboard_goal, _dom_goal])
def test_toolset_defaults_to_computer(tmp_path: Path, goal: object) -> None:
    assert callable(goal)
    loaded = _load(tmp_path, _data(goal()))
    assert loaded.toolset == "computer"


def test_explicit_computer_toolset_is_accepted(tmp_path: Path) -> None:
    assert _load(tmp_path, _data(_file_goal(), toolset="computer")).toolset == "computer"


def test_browser_toolset_with_dom_goal_is_accepted(tmp_path: Path) -> None:
    loaded = _load(tmp_path, _data(_dom_goal(), toolset="browser"))
    assert loaded.toolset == "browser"
    assert isinstance(loaded.goal, DomGoal)


@pytest.mark.parametrize("goal", [_file_goal, _clipboard_goal], ids=["file", "clipboard"])
def test_browser_toolset_without_dom_goal_is_rejected_on_load(tmp_path: Path, goal: object) -> None:
    assert callable(goal)
    with pytest.raises(ValueError):  # noqa: PT011
        _load(tmp_path, _data(goal(), toolset="browser"))


@pytest.mark.parametrize("value", ["Browser", "web", "", "dom", 1, None])
def test_unknown_toolset_is_rejected_on_load(tmp_path: Path, value: object) -> None:
    with pytest.raises(ValueError):  # noqa: PT011
        _load(tmp_path, _data(_dom_goal(), toolset=value))


# --- Beispielvorlagen -------------------------------------------------------------------------


def test_web_task_uses_browser_toolset() -> None:
    assert load_task_file(TASKS / "web.json").toolset == "browser"


def test_web_task_allows_click_ref_and_fill_ref() -> None:
    kinds = load_task_file(TASKS / "web.json").task.allowed_kinds
    assert {ActionKind.CLICK_REF, ActionKind.FILL_REF} <= kinds
    # Ausweichen auf Screenshot und Koordinaten bleibt möglich (Abschnitt 1).
    assert {ActionKind.CLICK, ActionKind.TYPE_TEXT, ActionKind.KEY} <= kinds


def test_web_task_confirms_order_button_by_element() -> None:
    rules = load_task_file(TASKS / "web.json").task.confirm_rules
    assert ConfirmElement(role="button", name="Bestellen") in rules


def test_web_task_keeps_region_and_enter_rule() -> None:
    rules = load_task_file(TASKS / "web.json").task.confirm_rules
    regions = [r for r in rules if isinstance(r, ConfirmRegion)]
    assert [r.region for r in regions] == [Region(x=50, y=565, width=230, height=75)]
    assert any(isinstance(r, ConfirmKey) and r.keys == ("enter",) for r in rules)


def test_rechner_task_stays_on_computer_toolset() -> None:
    loaded = load_task_file(TASKS / "rechner.json")
    assert loaded.toolset == "computer"
    assert ActionKind.CLICK_REF not in loaded.task.allowed_kinds
    assert ActionKind.FILL_REF not in loaded.task.allowed_kinds
