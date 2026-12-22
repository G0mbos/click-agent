"""Freitext und Vorlagen (docs/SPEC-DEMO-UI.md, Abschnitte 4, 5 und 11.3; SPEC-RECHNER.md, 4).

`build_run_plan` ist pur: übernimmt Programmstart, Bildschirm, Aktionsarten und Bestätigungsregeln
aus der Vorlage, ersetzt Ziel (und bei Freitext die ID), begrenzt das Budget und entscheidet über
die Zielprüfung. Ungültige Anfragen (die 422-Fälle) scheitern mit `ValueError` (auch
`ValidationError`), egal ob schon `StartRequest` oder erst `build_run_plan` sie ablehnt.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError
from ui_fakes import (
    EDITOR_GOAL,
    RECHNER_GOAL,
    WEB_GOAL,
    clipboard_goal_data,
    clipboard_template,
    dom_goal_data,
    dom_template,
    repo_root,
    start_request,
    template,
    template_data,
)

import click_agent.sandbox.goal as goal_module
import click_agent.ui.plan as plan_module
from click_agent.cli import ClipboardGoal, DomGoal, FileGoal, TaskFile
from click_agent.core.budget import BudgetLimits
from click_agent.sandbox.commands import CommandRunner
from click_agent.sandbox.dom import DomGoalCheck
from click_agent.sandbox.goal import ClipboardGoalCheck, FileGoalCheck
from click_agent.ui.plan import StartRequest, build_run_plan, load_templates


def build(data: dict[str, object], name: str = "editor") -> None:
    """Validiert und baut; wirft bei ungültiger Anfrage."""
    build_run_plan(template(), name, StartRequest.model_validate(data))


def request_data(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "template": "editor",
        "goal": "Öffne ein Fenster.",
        "max_cost_usd": "0.10",
    }
    data.update(overrides)
    return data


# --- Vorlagenziel: geprüft ------------------------------------------------------------------------


def test_template_goal_is_verified_with_goal_file() -> None:
    tpl = template()
    result = build_run_plan(tpl, "editor", start_request(EDITOR_GOAL))
    assert result.verified is True
    assert result.goal == tpl.goal
    assert isinstance(result.goal, FileGoal)
    assert result.goal.path == "/out/notiz.txt"
    assert result.task.id == "editor"
    assert result.task.goal == EDITOR_GOAL


def test_template_goal_with_surrounding_whitespace_counts_as_template() -> None:
    result = build_run_plan(template(), "editor", start_request(f"  {EDITOR_GOAL}\n "))
    assert result.verified is True
    assert result.goal == template().goal
    assert result.task.id == "editor"


def test_plan_takes_launch_screen_kinds_and_rules_from_template() -> None:
    tpl = template()
    for goal in (EDITOR_GOAL, "Etwas ganz anderes."):
        result = build_run_plan(tpl, "editor", start_request(goal))
        assert result.launch == tpl.launch
        assert result.startup_seconds == tpl.startup_seconds
        assert result.task.screen == tpl.task.screen
        assert result.task.allowed_kinds == tpl.task.allowed_kinds
        assert result.task.confirm_rules == tpl.task.confirm_rules


# --- Freitext: ungeprüft --------------------------------------------------------------------------


def test_free_text_is_not_verified_and_has_no_goal() -> None:
    result = build_run_plan(template(), "editor", start_request("Öffne das Hilfe-Menü."))
    assert result.verified is False
    assert result.goal is None


def test_free_text_replaces_goal_and_id() -> None:
    result = build_run_plan(template(), "editor", start_request("Öffne das Hilfe-Menü."))
    assert result.task.goal == "Öffne das Hilfe-Menü."
    assert result.task.id == "editor-freitext"


@pytest.mark.parametrize("name", ["editor", "notizen"])
def test_plan_carries_the_template_name(name: str) -> None:
    for goal in (EDITOR_GOAL, "Öffne das Hilfe-Menü."):
        assert build_run_plan(template(), name, start_request(goal)).template_name == name


def test_goal_is_stored_trimmed() -> None:
    result = build_run_plan(template(), "editor", start_request("  Öffne das Menü.\t "))
    assert result.task.goal == "Öffne das Menü."


def test_free_text_id_uses_the_template_name() -> None:
    result = build_run_plan(template(), "notizen", start_request("Öffne das Hilfe-Menü."))
    assert result.task.id == "notizen-freitext"


def test_goal_of_another_template_is_free_text() -> None:
    result = build_run_plan(template(), "editor", start_request(WEB_GOAL))
    assert result.verified is False
    assert result.goal is None


# --- Zwischenablage-Ziel (docs/SPEC-RECHNER.md, Abschnitt 4) --------------------------------------


def test_clipboard_template_goal_is_verified_with_clipboard_goal() -> None:
    tpl = clipboard_template()
    result = build_run_plan(tpl, "rechner", start_request(RECHNER_GOAL, "rechner"))
    assert result.verified is True
    assert result.goal == tpl.goal
    assert isinstance(result.goal, ClipboardGoal)
    assert result.goal.window_class == "galculator"
    assert result.goal.equals == "4862"
    assert result.task.id == "rechner"


def test_free_text_on_clipboard_template_has_no_goal() -> None:
    result = build_run_plan(
        clipboard_template(), "rechner", start_request("Rechne 1 + 1.", "rechner")
    )
    assert result.verified is False
    assert result.goal is None
    assert result.task.id == "rechner-freitext"


# --- DOM-Ziel (docs/SPEC-WEB-DOM.md, Abschnitt 4) -------------------------------------------------


def test_dom_template_goal_is_verified_with_dom_goal() -> None:
    tpl = dom_template()
    result = build_run_plan(tpl, "web", start_request(WEB_GOAL, "web"))
    assert result.verified is True
    assert result.goal == tpl.goal
    assert isinstance(result.goal, DomGoal)
    assert result.goal.cdp_url == "http://127.0.0.1:9222"
    assert result.goal.heading == "Danke für Ihre Bestellung"
    assert result.goal.lines == ("name: Max Muster", "menge: 2")
    assert result.task.id == "web"


def test_free_text_on_dom_template_has_no_goal() -> None:
    result = build_run_plan(dom_template(), "web", start_request("Öffne die Hilfe.", "web"))
    assert result.verified is False
    assert result.goal is None
    assert result.task.id == "web-freitext"


def test_run_plan_has_goal_instead_of_goal_file_fields() -> None:
    # Spezifikation RECHNER 4: `goal` ersetzt `goal_file` und `goal_contains`.
    fields = set(type(build_run_plan(template(), "editor", start_request())).model_fields)
    assert "goal" in fields
    assert not fields & {"goal_file", "goal_contains"}


@settings(max_examples=50, deadline=None)
@given(
    use_template_goal=st.booleans(),
    other=st.text(min_size=1, max_size=80).filter(lambda t: t.strip() != ""),
    clipboard=st.booleans(),
)
def test_goal_is_template_goal_exactly_when_verified(
    use_template_goal: bool, other: str, clipboard: bool
) -> None:
    tpl = clipboard_template() if clipboard else template()
    goal_text = tpl.task.goal if use_template_goal else other
    result = build_run_plan(tpl, "vorlage", start_request(goal_text, "vorlage"))
    assert result.verified is (goal_text.strip() == tpl.task.goal.strip())
    if result.verified:
        assert result.goal == tpl.goal
    else:
        assert result.goal is None


def test_claimed_goal_check_no_longer_exists() -> None:
    """Abschnitte 4 und 5 (Version 1.4): Freitext läuft mit `goal_check=None`, der Mensch bestätigt.

    Eine Zielprüfung, die immer `True` liefert, darf es nicht mehr geben (ERFOLG ohne Prüfung).
    """
    assert not hasattr(plan_module, "ClaimedGoalCheck")


def test_live_wiring_does_not_use_claimed_goal_check() -> None:
    """Abschnitt 11.3: `ui/live.py` übergibt bei `RunPlan.goal=None` den Wert `goal_check=None`.

    `live.py` läuft nur im Container (`pragma: no cover`); ohne X11 und Modell ist die Verdrahtung
    hier nicht ausführbar. Geprüft wird deshalb nur am Quelltext, dass sie keine Ersatz-Zielprüfung
    mehr baut, die immer `True` liefert.
    """
    live = Path(plan_module.__file__).with_name("live.py").read_text(encoding="utf-8")
    assert "ClaimedGoalCheck" not in live


def test_live_wiring_uses_goal_check_for() -> None:
    """Abschnitt 11.3: `ui/live.py` baut die Zielprüfung nur über `goal_check_for`."""
    live = Path(plan_module.__file__).with_name("live.py").read_text(encoding="utf-8")
    assert "goal_check_for" in live


# --- goal_check_for (Abschnitt 5 und 11.3) --------------------------------------------------------


def goal_check_for(plan: object, runner: CommandRunner) -> object:
    """Ruft `plan.goal_check_for` erst zur Laufzeit auf.

    Über `getattr` statt Import, damit mypy und das Sammeln der übrigen Tests grün bleiben, solange
    die Funktion noch fehlt; die Tests scheitern dann einzeln mit `AttributeError`.
    """
    func: Callable[..., Any] = getattr(plan_module, "goal_check_for")  # noqa: B009
    return func(plan, runner)


class RecordingRunner:
    """`CommandRunner`, der jeden Aufruf merkt und keine Fenster findet (leere Ausgabe)."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []

    def run(self, argv: Sequence[str], *, timeout: float) -> bytes:
        self.calls.append(tuple(argv))
        return b""

    def run_detached(self, argv: Sequence[str], *, timeout: float) -> None:
        self.calls.append(tuple(argv))


@pytest.mark.parametrize(
    ("tpl_factory", "name"),
    [(template, "editor"), (clipboard_template, "rechner"), (dom_template, "web")],
)
def test_goal_check_for_free_text_is_none_and_runner_unused(
    tpl_factory: Callable[[], TaskFile], name: str
) -> None:
    plan = build_run_plan(tpl_factory(), name, start_request("Öffne das Hilfe-Menü.", name))
    runner = RecordingRunner()
    assert goal_check_for(plan, runner) is None
    assert runner.calls == []


def test_goal_check_for_file_goal_is_file_goal_check() -> None:
    plan = build_run_plan(template(), "editor", start_request(EDITOR_GOAL))
    runner = RecordingRunner()
    check = goal_check_for(plan, runner)
    assert isinstance(check, FileGoalCheck)
    assert runner.calls == []


def test_goal_check_for_clipboard_goal_is_clipboard_goal_check() -> None:
    plan = build_run_plan(clipboard_template(), "rechner", start_request(RECHNER_GOAL, "rechner"))
    check = goal_check_for(plan, RecordingRunner())
    assert isinstance(check, ClipboardGoalCheck)


def test_goal_check_for_clipboard_check_uses_the_given_runner() -> None:
    plan = build_run_plan(clipboard_template(), "rechner", start_request(RECHNER_GOAL, "rechner"))
    runner = RecordingRunner()
    check = goal_check_for(plan, runner)
    assert isinstance(check, ClipboardGoalCheck)
    assert check.check(plan.task) is False  # kein Fenster gefunden → nicht erreicht
    assert runner.calls != []
    assert any("galculator" in argv for argv in runner.calls)


def test_goal_check_for_dom_goal_is_dom_goal_check() -> None:
    # Bauen öffnet keine Verbindung (CdpPageReader verbindet erst beim Lesen).
    plan = build_run_plan(dom_template(), "web", start_request(WEB_GOAL, "web"))
    runner = RecordingRunner()
    check = goal_check_for(plan, runner)
    assert isinstance(check, DomGoalCheck)
    assert runner.calls == []


@settings(max_examples=50, deadline=None)
@given(
    use_template_goal=st.booleans(),
    other=st.text(min_size=1, max_size=80).filter(lambda t: t.strip() != ""),
    kind=st.sampled_from(["file", "clipboard", "dom"]),
)
def test_goal_check_for_is_none_exactly_when_not_verified(
    use_template_goal: bool, other: str, kind: str
) -> None:
    factories: dict[str, Callable[[], TaskFile]] = {
        "file": template,
        "clipboard": clipboard_template,
        "dom": dom_template,
    }
    tpl = factories[kind]()
    goal_text = tpl.task.goal if use_template_goal else other
    plan = build_run_plan(tpl, "vorlage", start_request(goal_text, "vorlage"))
    runner = RecordingRunner()
    check = goal_check_for(plan, runner)
    assert (check is None) is (plan.goal is None)
    assert (check is None) is (not plan.verified)
    assert runner.calls == []  # Bauen allein führt keine Befehle aus


# --- Budget ---------------------------------------------------------------------------------------


def test_budget_takes_cost_from_request() -> None:
    result = build_run_plan(template(), "editor", start_request(cost="0.07"))
    assert isinstance(result.budget, BudgetLimits)
    assert result.budget.max_cost_usd == Decimal("0.07")


@pytest.mark.parametrize(("template_steps", "expected"), [(25, 25), (30, 30), (31, 30), (100, 30)])
def test_max_steps_is_capped_at_30(template_steps: int, expected: int) -> None:
    result = build_run_plan(template(max_steps=template_steps), "editor", start_request())
    assert result.budget.max_steps == expected


@pytest.mark.parametrize(
    ("template_seconds", "expected"), [(240, 240), (300, 300), (301, 300), (900, 300)]
)
def test_max_seconds_is_capped_at_300(template_seconds: float, expected: float) -> None:
    result = build_run_plan(template(max_seconds=template_seconds), "editor", start_request())
    assert result.budget.max_seconds == expected


@pytest.mark.parametrize("cost", ["0.01", "0.10", "0.30", "0.3"])
def test_cost_inside_limits_is_accepted(cost: str) -> None:
    result = build_run_plan(template(), "editor", start_request(cost=cost))
    assert result.budget.max_cost_usd == Decimal(cost)


@settings(max_examples=50, deadline=None)
@given(
    steps=st.integers(min_value=1, max_value=500),
    seconds=st.integers(min_value=1, max_value=5000),
    cents=st.integers(min_value=1, max_value=30),
)
def test_budget_never_exceeds_server_limits(steps: int, seconds: int, cents: int) -> None:
    cost = Decimal(cents) / 100
    result = build_run_plan(
        template(max_steps=steps, max_seconds=seconds), "editor", start_request(cost=str(cost))
    )
    assert result.budget.max_steps == min(steps, 30)
    assert result.budget.max_seconds == min(seconds, 300)
    assert result.budget.max_cost_usd == cost


# --- 422-Fälle ------------------------------------------------------------------------------------


@pytest.mark.parametrize("cost", ["0", "0.00", "-0.01", "0.31", "0.300001", "1", "abc"])
def test_cost_outside_limits_is_rejected(cost: str) -> None:
    with pytest.raises(ValueError):  # noqa: PT011  (ValidationError ist ein ValueError)
        build(request_data(max_cost_usd=cost))


@pytest.mark.parametrize("goal", ["", "   ", "\n\t "])
def test_empty_goal_is_rejected(goal: str) -> None:
    with pytest.raises(ValueError):  # noqa: PT011
        build(request_data(goal=goal))


def test_goal_with_500_characters_is_accepted() -> None:
    result = build_run_plan(template(), "editor", start_request("a" * 500))
    assert result.task.goal == "a" * 500


def test_goal_with_500_characters_after_trimming_is_accepted() -> None:
    result = build_run_plan(template(), "editor", start_request("  " + "a" * 500 + "  "))
    assert result.task.goal == "a" * 500


def test_goal_with_501_characters_is_rejected() -> None:
    with pytest.raises(ValueError):  # noqa: PT011
        build(request_data(goal="a" * 501))


@pytest.mark.parametrize("cost", [0.1, 1, Decimal("0.10")])
def test_cost_must_be_a_string(cost: object) -> None:
    # Abschnitt 13.10: nur String (strict); als JSON-Zahl 422.
    with pytest.raises(ValidationError):
        StartRequest.model_validate(request_data(max_cost_usd=cost))


def test_cost_as_json_number_is_rejected() -> None:
    with pytest.raises(ValidationError):
        StartRequest.model_validate_json(json.dumps(request_data(max_cost_usd=0.1)))


def test_unknown_field_is_rejected() -> None:
    with pytest.raises(ValidationError):
        StartRequest.model_validate(request_data(max_steps=100))


@pytest.mark.parametrize("missing", ["template", "goal", "max_cost_usd"])
def test_missing_field_is_rejected(missing: str) -> None:
    data = request_data()
    del data[missing]
    with pytest.raises(ValidationError):
        StartRequest.model_validate(data)


# --- Vorlagen laden -------------------------------------------------------------------------------


def write(path: Path, data: dict[str, object]) -> None:
    path.write_text(json.dumps(data), encoding="utf-8")


def test_load_templates_uses_file_stem_as_name(tmp_path: Path) -> None:
    write(tmp_path / "editor.json", template_data())
    write(tmp_path / "web.json", template_data(task_id="web", goal_path="/out/bestellung.txt"))
    loaded = load_templates(tmp_path)
    assert set(loaded) == {"editor", "web"}
    assert isinstance(loaded["editor"], TaskFile)
    assert loaded["web"].task.id == "web"


def test_load_templates_ignores_other_files(tmp_path: Path) -> None:
    write(tmp_path / "editor.json", template_data())
    (tmp_path / "liesmich.txt").write_text("kein JSON", encoding="utf-8")
    assert set(load_templates(tmp_path)) == {"editor"}


@pytest.mark.parametrize(
    "goal_path",
    ["/tmp/notiz.txt", "/outside/notiz.txt", "/out", "/out/../etc/passwd", "notiz.txt", "out/x"],  # noqa: S108
)
def test_template_with_goal_outside_out_is_rejected(tmp_path: Path, goal_path: str) -> None:
    write(tmp_path / "editor.json", template_data(goal_path=goal_path))
    with pytest.raises(ValueError):  # noqa: PT011
        load_templates(tmp_path)


def rechner_data() -> dict[str, object]:
    return template_data(task_id="rechner", goal_spec=clipboard_goal_data())


def test_clipboard_template_needs_no_out_path(tmp_path: Path) -> None:
    # Die Pfadregel /out/ gilt nur für FileGoal (Spezifikation RECHNER 4).
    write(tmp_path / "rechner.json", rechner_data())
    loaded = load_templates(tmp_path)
    assert set(loaded) == {"rechner"}
    assert isinstance(loaded["rechner"].goal, ClipboardGoal)


def test_file_and_clipboard_templates_load_together(tmp_path: Path) -> None:
    write(tmp_path / "rechner.json", rechner_data())
    write(tmp_path / "web.json", template_data(task_id="web", goal_path="/out/bestellung.txt"))
    loaded = load_templates(tmp_path)
    assert isinstance(loaded["rechner"].goal, ClipboardGoal)
    assert isinstance(loaded["web"].goal, FileGoal)


def test_file_template_outside_out_is_still_rejected_next_to_clipboard(tmp_path: Path) -> None:
    write(tmp_path / "rechner.json", rechner_data())
    write(tmp_path / "web.json", template_data(task_id="web", goal_path="/tmp/x.txt"))  # noqa: S108
    with pytest.raises(ValueError):  # noqa: PT011
        load_templates(tmp_path)


def test_dom_template_needs_no_out_path(tmp_path: Path) -> None:
    # Spezifikation WEB-DOM 4: Die Pfadregel /out/ gilt nur für FileGoal.
    write(tmp_path / "web.json", template_data(task_id="web", goal_spec=dom_goal_data()))
    loaded = load_templates(tmp_path)
    assert set(loaded) == {"web"}
    assert isinstance(loaded["web"].goal, DomGoal)


def test_dom_clipboard_and_file_templates_load_together(tmp_path: Path) -> None:
    write(tmp_path / "web.json", template_data(task_id="web", goal_spec=dom_goal_data()))
    write(tmp_path / "rechner.json", rechner_data())
    write(tmp_path / "editor.json", template_data())
    loaded = load_templates(tmp_path)
    assert isinstance(loaded["web"].goal, DomGoal)
    assert isinstance(loaded["rechner"].goal, ClipboardGoal)
    assert isinstance(loaded["editor"].goal, FileGoal)


def test_file_template_outside_out_is_still_rejected_next_to_dom(tmp_path: Path) -> None:
    write(tmp_path / "web.json", template_data(task_id="web", goal_spec=dom_goal_data()))
    write(tmp_path / "editor.json", template_data(goal_path="/tmp/x.txt"))  # noqa: S108
    with pytest.raises(ValueError):  # noqa: PT011
        load_templates(tmp_path)


def test_template_goal_in_subfolder_of_out_is_accepted(tmp_path: Path) -> None:
    write(tmp_path / "editor.json", template_data(goal_path="/out/sub/notiz.txt"))
    assert set(load_templates(tmp_path)) == {"editor"}


def test_task_file_title_is_optional() -> None:
    assert TaskFile.model_validate(template_data(title="Mousepad")).title == "Mousepad"
    TaskFile.model_validate(template_data(title=None))


def test_sandbox_templates_load_with_titles() -> None:
    # Spezifikation RECHNER 5 und 6: editor.json entfällt, rechner.json kommt dazu.
    # Spezifikation WEB-DOM 5: web.json nutzt Chromium und ein DOM-Ziel statt einer Datei.
    # Spezifikation GNUCASH 9: Die drei GnuCash-Aufgaben erscheinen automatisch als Vorlagen.
    # Spezifikation MESSREIHE 4: dazu die sieben neuen GnuCash-Aufgaben der Messreihe.
    # Spezifikation PLANER 8: dazu die Porto-Buchung mit Plan.
    # Spezifikation TRAININGSDATEN: dazu die Porto-Buchung mit dem Plan aus der Aufnahme
    # des Nutzers.
    gnucash = (
        "gnucash-porto",
        "gnucash-porto-plan",
        "gnucash-porto-nutzer",
        "gnucash-erloes",
        "gnucash-lieferant",
        "gnucash-kunde",
        "gnucash-konto",
        "gnucash-tanken",
        "gnucash-miete",
        "gnucash-privat",
        "gnucash-buero-vst",
        "gnucash-bankgebuehr",
    )
    loaded = load_templates(repo_root() / "sandbox" / "tasks")
    assert set(loaded) == {"rechner", "web", *gnucash}
    assert loaded["web"].title == "Bestellformular (Chromium)"
    assert loaded["rechner"].title == "Taschenrechner (galculator)"
    assert isinstance(loaded["web"].goal, DomGoal)
    assert isinstance(loaded["rechner"].goal, ClipboardGoal)
    for name in gnucash:
        assert type(loaded[name].goal).__name__ == "SqliteGoal"
        assert loaded[name].title is not None


# --- SqliteGoal (docs/SPEC-GNUCASH.md, Abschnitte 2 und 9) ----------------------------------------


def sqlite_goal_data(path: str = "/out/gnucash/gnucash-porto.gnucash") -> dict[str, object]:
    return {
        "kind": "sqlite",
        "path": path,
        "checks": [{"query": "SELECT count(*) FROM vendors", "equals": "1"}],
    }


def gnucash_data(path: str = "/out/gnucash/gnucash-porto.gnucash") -> dict[str, object]:
    return template_data(task_id="gnucash-porto", goal_spec=sqlite_goal_data(path))


def test_sqlite_template_under_out_is_accepted(tmp_path: Path) -> None:
    write(tmp_path / "gnucash-porto.json", gnucash_data())
    loaded = load_templates(tmp_path)
    assert set(loaded) == {"gnucash-porto"}
    assert type(loaded["gnucash-porto"].goal).__name__ == "SqliteGoal"


@pytest.mark.parametrize(
    "goal_path",
    [
        "/tmp/x.gnucash",  # noqa: S108
        "/outside/x.gnucash",
        "/out",
        "/out/../etc/passwd",
        "/out/gnucash/../../opt/gnucash/mandant.gnucash",
        "/opt/gnucash/mandant.gnucash",
        "x.gnucash",
        "out/gnucash/x.gnucash",
    ],
)
def test_sqlite_template_with_path_outside_out_is_rejected(tmp_path: Path, goal_path: str) -> None:
    write(tmp_path / "gnucash-porto.json", gnucash_data(goal_path))
    with pytest.raises(ValueError):  # noqa: PT011
        load_templates(tmp_path)


def test_sqlite_template_outside_out_is_rejected_next_to_valid_templates(tmp_path: Path) -> None:
    write(tmp_path / "rechner.json", rechner_data())
    write(tmp_path / "editor.json", template_data())
    write(tmp_path / "gnucash-porto.json", gnucash_data("/tmp/x.gnucash"))  # noqa: S108
    with pytest.raises(ValueError):  # noqa: PT011
        load_templates(tmp_path)


def test_goal_check_for_sqlite_goal_is_sqlite_goal_check() -> None:
    sqlite_check_type = getattr(goal_module, "SqliteGoalCheck")  # noqa: B009  (Test-first)
    tpl = template(task_id="gnucash-porto", goal=EDITOR_GOAL, goal_spec=sqlite_goal_data())
    plan = build_run_plan(tpl, "gnucash-porto", start_request(EDITOR_GOAL, "gnucash-porto"))
    runner = RecordingRunner()
    check = goal_check_for(plan, runner)
    assert isinstance(check, sqlite_check_type)
    assert runner.calls == []
