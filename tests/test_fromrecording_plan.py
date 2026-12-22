"""Plan aus Vorführung bauen, speichern, per CLI erzeugen (click_agent.fromrecording, Baustein 20).

Unit (Feld `quelle`, Vorlage laden, build_plan), Fehlerfälle (Platzhalter, ungültige Vorlage,
Name, Überschreiben, unlesbare Plandatei), Rundlauf speichern/laden (auch property-based),
Contract (echte Vorlage sandbox/plans/vorlagen/barbuchung.yaml), Integration über `cli.main`.
"""

from __future__ import annotations

import re
import tempfile
from pathlib import Path

import pytest
from fromrecording_helpers import DASH, corrected_barbuchung, doc, vorlage_yaml
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from click_agent import cli, fromrecording
from click_agent.cli import main
from click_agent.domain.actions import Wait
from click_agent.fromrecording import (
    PlanSpeicherError,
    PlanVorlage,
    SchritteError,
    build_plan,
    load_vorlage,
    parse_schritte,
    save_recorded_plan,
)
from click_agent.planfile import (
    ClickStep,
    KeyStep,
    Placeholder,
    Plan,
    PlanCheck,
    PlanError,
    PlanStep,
    TypeTextStep,
    WaitStep,
    load_plan,
    load_plan_file,
)

REPO = Path(__file__).resolve().parents[1]
VORLAGE_BARBUCHUNG = REPO / "sandbox" / "plans" / "vorlagen" / "barbuchung.yaml"


def _vorlage() -> PlanVorlage:
    return PlanVorlage(
        description="Testvorlage",
        placeholders={
            "beleg": Placeholder(beschreibung="Belegnummer"),
            "betrag": Placeholder(beschreibung="Geldbetrag", format="betrag"),
        },
        checks=(PlanCheck(query="SELECT count(*) FROM t WHERE num=:beleg", equals="1"),),
    )


def _steps() -> tuple[PlanStep, ...]:
    return (
        ClickStep(kind="click", target="Num cell"),
        TypeTextStep(kind="type_text", text="{beleg}"),
        KeyStep(kind="key", keys=("Tab",)),
        TypeTextStep(kind="type_text", text="{betrag}"),
    )


def _plan() -> Plan:
    return Plan.model_validate(
        {
            "description": "Testplan",
            "placeholders": {"beleg": "Belegnummer"},
            "steps": [{"kind": "type_text", "text": "{beleg}"}],
            "quelle": "nutzer",
        }
    )


# --- planfile.Plan.quelle -------------------------------------------------------------------------


def test_plan_without_quelle_stays_valid_and_is_none(tmp_path: Path) -> None:
    path = tmp_path / "p.yaml"
    path.write_text(
        "plans:\n  p:\n    description: d\n    placeholders: {}\n"
        "    steps:\n      - {kind: key, keys: [Tab]}\n",
        encoding="utf-8",
    )
    assert load_plan_file(path).plans["p"].quelle is None


def test_plan_quelle_nutzer_is_loaded(tmp_path: Path) -> None:
    path = tmp_path / "p.yaml"
    path.write_text(
        "plans:\n  p:\n    description: d\n    placeholders: {}\n    quelle: nutzer\n"
        "    steps:\n      - {kind: key, keys: [Tab]}\n",
        encoding="utf-8",
    )
    assert load_plan_file(path).plans["p"].quelle == "nutzer"


@pytest.mark.parametrize("quelle", ["modell", "Nutzer", "", "claude"])
def test_plan_quelle_other_values_are_rejected(tmp_path: Path, quelle: str) -> None:
    path = tmp_path / "p.yaml"
    path.write_text(
        f"plans:\n  p:\n    description: d\n    placeholders: {{}}\n    quelle: '{quelle}'\n"
        "    steps:\n      - {kind: key, keys: [Tab]}\n",
        encoding="utf-8",
    )
    with pytest.raises(PlanError):
        load_plan_file(path)


def test_plan_quelle_rejected_on_direct_validation() -> None:
    with pytest.raises(ValidationError):
        Plan.model_validate(
            {
                "description": "d",
                "placeholders": {},
                "steps": [{"kind": "key", "keys": ["Tab"]}],
                "quelle": "modell",
            }
        )


# --- Vorlage laden --------------------------------------------------------------------------------


def test_load_vorlage_accepts_short_and_long_placeholder_form(tmp_path: Path) -> None:
    path = tmp_path / "v.yaml"
    path.write_text(vorlage_yaml(), encoding="utf-8")
    vorlage = load_vorlage(path)
    assert vorlage.description == "Testvorlage"
    assert vorlage.placeholders == {
        "beleg": Placeholder(beschreibung="Belegnummer"),
        "betrag": Placeholder(beschreibung="Geldbetrag", format="betrag"),
    }
    assert vorlage.checks == (
        PlanCheck(query="SELECT count(*) FROM transactions WHERE num=:beleg", equals="1"),
    )


def test_load_vorlage_checks_are_optional(tmp_path: Path) -> None:
    path = tmp_path / "v.yaml"
    path.write_text("description: d\nplaceholders:\n  beleg: Belegnummer\n", encoding="utf-8")
    assert load_vorlage(path).checks == ()


@pytest.mark.parametrize(
    "content",
    [
        pytest.param("description: QZXgeheim42\nplaceholders: [unclosed\n", id="kaputtes-yaml"),
        pytest.param("- QZXgeheim42\n", id="liste"),
        pytest.param("QZXgeheim42\n", id="skalar"),
        pytest.param("", id="leer"),
        pytest.param("placeholders: {}\n# QZXgeheim42\n", id="description-fehlt"),
        pytest.param(vorlage_yaml(extra="steps: [QZXgeheim42]\n"), id="steps-unerlaubt"),
        pytest.param(vorlage_yaml(extra="quelle: nutzer\n"), id="quelle-unerlaubt"),
        pytest.param(
            "description: d\nplaceholders:\n  beleg:\n"
            "    beschreibung: b\n    format: QZXgeheim42\n",
            id="format-unbekannt",
        ),
    ],
)
def test_invalid_vorlage_is_rejected_without_raw_content(tmp_path: Path, content: str) -> None:
    path = tmp_path / "v.yaml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(SchritteError) as caught:
        load_vorlage(path)
    assert "QZXgeheim42" not in str(caught.value)


def test_missing_vorlage_file_is_schritte_error(tmp_path: Path) -> None:
    with pytest.raises(SchritteError):
        load_vorlage(tmp_path / "fehlt.yaml")


def test_vorlage_model_is_frozen_and_forbids_extra_fields() -> None:
    vorlage = _vorlage()
    with pytest.raises(ValidationError):
        vorlage.description = "anders"  # type: ignore[misc]  # frozen soll zur Laufzeit greifen
    with pytest.raises(ValidationError):
        PlanVorlage.model_validate({"description": "d", "placeholders": {}, "steps": []})


# --- build_plan -----------------------------------------------------------------------------------


def test_build_plan_takes_steps_and_vorlage_and_marks_quelle_nutzer() -> None:
    vorlage = _vorlage()
    plan = build_plan(_steps(), vorlage)
    assert plan.quelle == "nutzer"
    assert plan.steps == _steps()
    assert plan.description == vorlage.description
    assert plan.placeholders == vorlage.placeholders
    assert plan.checks == vorlage.checks


def test_build_plan_accepts_a_list_of_steps() -> None:
    assert build_plan(list(_steps()), _vorlage()).steps == _steps()


@pytest.mark.parametrize(
    "step",
    [
        pytest.param(TypeTextStep(kind="type_text", text="{konto}"), id="text"),
        pytest.param(ClickStep(kind="click", target="Row {konto}"), id="klickziel"),
    ],
)
def test_undeclared_placeholder_in_steps_is_rejected(step: PlanStep) -> None:
    with pytest.raises(SchritteError, match="konto"):
        build_plan((*_steps(), step), _vorlage())


def test_placeholder_used_only_in_checks_is_accepted() -> None:
    steps = (TypeTextStep(kind="type_text", text="{betrag}"),)
    assert build_plan(steps, _vorlage()).steps == steps


def test_placeholder_used_nowhere_is_rejected() -> None:
    vorlage = PlanVorlage(
        description="d",
        placeholders={
            "beleg": Placeholder(beschreibung="Belegnummer"),
            "rest": Placeholder(beschreibung="Unbenutzt"),
        },
    )
    steps = (TypeTextStep(kind="type_text", text="{beleg}"),)
    with pytest.raises(SchritteError, match="rest"):
        build_plan(steps, vorlage)


@pytest.mark.parametrize("fmt", ["betrag", "datum"])
def test_placeholder_with_format_used_nowhere_is_rejected(fmt: str) -> None:
    vorlage = PlanVorlage.model_validate(
        {
            "description": "d",
            "placeholders": {
                "beleg": "Belegnummer",
                "rest": {"beschreibung": "Unbenutzt", "format": fmt},
            },
        }
    )
    steps = (TypeTextStep(kind="type_text", text="{beleg}"),)
    with pytest.raises(SchritteError, match="rest"):
        build_plan(steps, vorlage)


def test_cli_vorlage_placeholder_unused_in_steps_and_checks_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    only_beleg = doc([("Text", '"{beleg}"')])
    schritte, vorlage, plans_dir = _inputs(tmp_path, only_beleg)
    assert _exit_code(_argv(schritte, vorlage, plans_dir)) == 2
    assert "betrag" in capsys.readouterr().err
    assert list(plans_dir.iterdir()) == []


def test_build_plan_with_empty_steps_is_rejected() -> None:
    with pytest.raises(SchritteError):
        build_plan((), PlanVorlage(description="d", placeholders={}))


# --- echte Vorlage und korrigierte Beispieldatei --------------------------------------------------


def test_real_barbuchung_vorlage_matches_specification() -> None:
    vorlage = load_vorlage(VORLAGE_BARBUCHUNG)
    assert vorlage.description == "Barbuchung im Kassenbuch 1000 Kasse (vom Nutzer vorgeführt)"
    assert vorlage.placeholders == {
        "datum": Placeholder(beschreibung="Belegdatum", format="datum"),
        "beleg": Placeholder(beschreibung="Belegnummer"),
        "text": Placeholder(beschreibung="Buchungstext"),
        "gegenkonto": Placeholder(beschreibung="Kontonummer des Gegenkontos"),
        "betrag": Placeholder(beschreibung="Geldbetrag", format="betrag"),
    }
    gnucash = load_plan_file(REPO / "sandbox" / "plans" / "gnucash.yaml").plans["barbuchung"]
    assert len(vorlage.checks) == len(gnucash.checks)
    for own, reference in zip(vorlage.checks, gnucash.checks, strict=True):
        assert own.query == reference.query
        assert own.equals == reference.equals.replace("{kasse_nr}", "1000").replace(
            "{konto}", "{gegenkonto}"
        )
    assert "{gegenkonto}" in vorlage.checks[-1].equals
    assert "1000" in vorlage.checks[-1].equals


def test_corrected_example_and_real_vorlage_give_a_valid_resolvable_plan(tmp_path: Path) -> None:
    plan = build_plan(parse_schritte(corrected_barbuchung()), load_vorlage(VORLAGE_BARBUCHUNG))
    assert plan.quelle == "nutzer"
    assert len(plan.steps) == 18
    path = save_recorded_plan("barbuchung_vorgefuehrt", plan, tmp_path)
    values = {
        "datum": "01.02.2026",
        "beleg": "T-1",
        "text": "Testbuchung",
        "gegenkonto": "4900",
        "betrag": "1,00",
    }
    resolved = load_plan(path, "barbuchung_vorgefuehrt", values)
    assert len(resolved.steps) == 18


# --- Speichern ------------------------------------------------------------------------------------


def test_save_writes_kebab_case_file_that_loads_back_equal(tmp_path: Path) -> None:
    plan = _plan()
    path = save_recorded_plan("bar_buchung_2", plan, tmp_path)
    assert path == tmp_path / "bar-buchung-2.yaml"
    loaded = load_plan_file(path)
    assert loaded.plans == {"bar_buchung_2": plan}
    assert loaded.plans["bar_buchung_2"].quelle == "nutzer"


def test_save_creates_missing_plans_dir(tmp_path: Path) -> None:
    target = tmp_path / "neu" / "plans"
    path = save_recorded_plan("p", _plan(), target)
    assert load_plan_file(path).plans == {"p": _plan()}


@pytest.mark.parametrize(
    "name",
    ["", "Bar", "1bar", "_bar", "bar-buchung", "bar buchung", "../bar", "bar/x", "bär", "bar\n"],
)
def test_invalid_name_is_rejected_and_nothing_written(tmp_path: Path, name: str) -> None:
    with pytest.raises(PlanSpeicherError):
        save_recorded_plan(name, _plan(), tmp_path)
    assert list(tmp_path.rglob("*")) == []


def test_existing_file_is_never_overwritten(tmp_path: Path) -> None:
    existing = tmp_path / "bar-buchung.yaml"
    existing.write_text("# unverändert\n", encoding="utf-8")
    with pytest.raises(PlanSpeicherError):
        save_recorded_plan("bar_buchung", _plan(), tmp_path)
    assert existing.read_text(encoding="utf-8") == "# unverändert\n"


def test_second_save_with_same_name_fails_and_keeps_first(tmp_path: Path) -> None:
    path = save_recorded_plan("bar", _plan(), tmp_path)
    before = path.read_bytes()
    with pytest.raises(PlanSpeicherError):
        save_recorded_plan("bar", _plan(), tmp_path)
    assert path.read_bytes() == before


def test_name_taken_in_other_plan_file_is_rejected(tmp_path: Path) -> None:
    other = tmp_path / "gnucash.yaml"
    other.write_text(
        "plans:\n  bar:\n    description: d\n    placeholders: {}\n"
        "    steps:\n      - {kind: key, keys: [Tab]}\n",
        encoding="utf-8",
    )
    with pytest.raises(PlanSpeicherError):
        save_recorded_plan("bar", _plan(), tmp_path)
    assert not (tmp_path / "bar.yaml").exists()


def test_unreadable_other_plan_file_fails_closed(tmp_path: Path) -> None:
    (tmp_path / "kaputt.yaml").write_text("plans: [QZXgeheim42\n", encoding="utf-8")
    with pytest.raises(PlanSpeicherError) as caught:
        save_recorded_plan("bar", _plan(), tmp_path)
    assert not (tmp_path / "bar.yaml").exists()
    assert "QZXgeheim42" not in str(caught.value)


def test_vorlagen_subfolder_is_not_treated_as_plan_file(tmp_path: Path) -> None:
    (tmp_path / "vorlagen").mkdir()
    (tmp_path / "vorlagen" / "barbuchung.yaml").write_text(
        VORLAGE_BARBUCHUNG.read_text(encoding="utf-8"), encoding="utf-8"
    )
    path = save_recorded_plan("barbuchung_vorgefuehrt", _plan(), tmp_path)
    assert path == tmp_path / "barbuchung-vorgefuehrt.yaml"


_PLAN_NAME = st.from_regex(r"[a-z][a-z0-9_]{0,15}", fullmatch=True)
_DESCRIPTION = st.text(
    alphabet=st.characters(categories=("L", "M", "N", "P", "S", "Z", "Cc")), max_size=40
)
_TARGET = st.text(
    alphabet=st.characters(categories=("L", "M", "N", "P", "S", "Z", "Cc")), min_size=1, max_size=30
).map(lambda t: t.replace("{", "(").replace("}", ")"))


@settings(deadline=None, max_examples=50)
@given(name=_PLAN_NAME, description=_DESCRIPTION, target=_TARGET)
def test_saved_plan_round_trips(name: str, description: str, target: str) -> None:
    plan = Plan.model_validate(
        {
            "description": description,
            "placeholders": {"beleg": "Belegnummer"},
            "steps": [
                {"kind": "click", "target": target},
                {"kind": "type_text", "text": "{beleg}"},
                {"kind": "key", "keys": ["ctrl", "s"]},
            ],
            "quelle": "nutzer",
        }
    )
    with tempfile.TemporaryDirectory() as folder:
        path = save_recorded_plan(name, plan, Path(folder))
        assert path.name == name.replace("_", "-") + ".yaml"
        assert load_plan_file(path).plans == {name: plan}


# --- CLI ------------------------------------------------------------------------------------------


def _exit_code(argv: list[str]) -> int:
    try:
        return main(argv)
    except SystemExit as stop:
        return stop.code if isinstance(stop.code, int) else 1


def _inputs(tmp_path: Path, schritte: str, vorlage: str | None = None) -> tuple[Path, Path, Path]:
    schritte_path = tmp_path / "schritte.txt"
    schritte_path.write_text(schritte, encoding="utf-8")
    vorlage_path = tmp_path / "vorlage.yaml"
    vorlage_path.write_text(vorlage if vorlage is not None else vorlage_yaml(), encoding="utf-8")
    plans_dir = tmp_path / "plans"
    plans_dir.mkdir()
    return schritte_path, vorlage_path, plans_dir


def _argv(schritte: Path, vorlage: Path, plans_dir: Path, name: str = "bar") -> list[str]:
    return [
        "plan",
        "from-recording",
        "--schritte",
        str(schritte),
        "--vorlage",
        str(vorlage),
        "--name",
        name,
        "--plans-dir",
        str(plans_dir),
    ]


def _valid_schritte() -> str:
    return doc(
        [
            ("Klick", f"Num cell [GUI-Owl] (x=1, y=2) {DASH} Bild s001.png"),
            ("Text", '"{beleg}"'),
            ("Text", '"{betrag}"'),
        ]
    )


def test_cli_writes_plan_and_prints_path(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    schritte, vorlage, plans_dir = _inputs(tmp_path, _valid_schritte())
    assert _exit_code(_argv(schritte, vorlage, plans_dir, "bar_neu")) == 0
    expected = plans_dir / "bar-neu.yaml"
    assert capsys.readouterr().out.strip() == str(expected)
    plan = load_plan_file(expected).plans["bar_neu"]
    assert plan.quelle == "nutzer"
    assert plan.steps == (
        ClickStep(kind="click", target="Num cell"),
        TypeTextStep(kind="type_text", text="{beleg}"),
        TypeTextStep(kind="type_text", text="{betrag}"),
    )
    assert plan.description == "Testvorlage"
    assert plan.placeholders["betrag"] == Placeholder(beschreibung="Geldbetrag", format="betrag")


def test_cli_plans_dir_defaults_to_sandbox_plans(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    schritte, vorlage, _ = _inputs(tmp_path, _valid_schritte())
    monkeypatch.chdir(tmp_path)
    argv = ["plan", "from-recording", "--schritte", str(schritte), "--vorlage", str(vorlage)]
    assert _exit_code([*argv, "--name", "bar"]) == 0
    written = tmp_path / "sandbox" / "plans" / "bar.yaml"
    assert written.is_file()
    assert Path(capsys.readouterr().out.strip()).resolve() == written.resolve()


def test_cli_rejects_raw_recording_with_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    raw = doc([("Klick", f"(x=29, y=229) {DASH} Bild s002.png")])
    schritte, vorlage, plans_dir = _inputs(tmp_path, raw)
    assert _exit_code(_argv(schritte, vorlage, plans_dir)) == 2
    captured = capsys.readouterr()
    assert "Ziel nicht benannt" in captured.err
    assert captured.out == ""
    assert list(plans_dir.iterdir()) == []


def test_cli_broken_text_error_does_not_leak_value(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    schritte, vorlage, plans_dir = _inputs(tmp_path, doc([("Text", '"QZXgeheim42')]))
    assert _exit_code(_argv(schritte, vorlage, plans_dir)) == 2
    captured = capsys.readouterr()
    assert captured.err.strip()
    assert "QZXgeheim42" not in captured.err + captured.out


def test_cli_invalid_vorlage_exit_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    schritte, vorlage, plans_dir = _inputs(tmp_path, _valid_schritte(), "- kaputt\n")
    assert _exit_code(_argv(schritte, vorlage, plans_dir)) == 2
    assert capsys.readouterr().err.strip()


def test_cli_undeclared_placeholder_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    schritte, vorlage, plans_dir = _inputs(tmp_path, doc([("Text", '"{konto}"')]))
    assert _exit_code(_argv(schritte, vorlage, plans_dir)) == 2
    assert "konto" in capsys.readouterr().err
    assert list(plans_dir.iterdir()) == []


@pytest.mark.parametrize("name", ["Bar", "bar-x", "../bar"])
def test_cli_invalid_name_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    schritte, vorlage, plans_dir = _inputs(tmp_path, _valid_schritte())
    assert _exit_code(_argv(schritte, vorlage, plans_dir, name)) == 2
    assert capsys.readouterr().err.strip()
    assert list(plans_dir.iterdir()) == []


def test_cli_existing_plan_exit_2_and_untouched(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    schritte, vorlage, plans_dir = _inputs(tmp_path, _valid_schritte())
    existing = plans_dir / "bar.yaml"
    existing.write_text("# alt\n", encoding="utf-8")
    assert _exit_code(_argv(schritte, vorlage, plans_dir)) == 2
    assert capsys.readouterr().err.strip()
    assert existing.read_text(encoding="utf-8") == "# alt\n"


def test_cli_other_error_exit_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def failing_save(name: str, plan: Plan, plans_dir: Path) -> Path:
        raise OSError("Datenträger voll")

    monkeypatch.setattr(fromrecording, "save_recorded_plan", failing_save)
    monkeypatch.setattr(cli, "save_recorded_plan", failing_save, raising=False)
    schritte, vorlage, plans_dir = _inputs(tmp_path, _valid_schritte())
    assert _exit_code(_argv(schritte, vorlage, plans_dir)) == 1
    captured = capsys.readouterr()
    assert captured.err.strip()
    assert captured.out == ""


def test_cli_missing_schritte_file_fails_with_message(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, vorlage, plans_dir = _inputs(tmp_path, _valid_schritte())
    code = _exit_code(_argv(tmp_path / "fehlt.txt", vorlage, plans_dir))
    assert code in (1, 2)
    assert capsys.readouterr().err.strip()
    assert list(plans_dir.iterdir()) == []


@pytest.mark.parametrize("missing", ["--schritte", "--vorlage", "--name"])
def test_cli_required_options(tmp_path: Path, missing: str) -> None:
    schritte, vorlage, plans_dir = _inputs(tmp_path, _valid_schritte())
    argv = _argv(schritte, vorlage, plans_dir)
    index = argv.index(missing)
    del argv[index : index + 2]
    assert _exit_code(argv) == 2


def test_cli_error_messages_name_step_not_line_content(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    text = doc([("Text", '"QZXgeheim42"'), ("Rechtsklick", "Menu")])
    schritte, vorlage, plans_dir = _inputs(tmp_path, text)
    assert _exit_code(_argv(schritte, vorlage, plans_dir)) == 2
    err = capsys.readouterr().err
    assert re.search(r"Schritt 2", err)
    assert "QZXgeheim42" not in err


# --- Warten im Rundlauf ---------------------------------------------------------------------------


def test_wait_step_survives_build_save_and_load(tmp_path: Path) -> None:
    text = doc(
        [
            ("Klick", "Num cell"),
            ("Warten", "1,5"),
            ("Text", '"{beleg}"'),
            ("Taste", "Tab"),
            ("Text", '"{betrag}"'),
        ]
    )
    plan = build_plan(parse_schritte(text), _vorlage())
    path = save_recorded_plan("mit_warten", plan, tmp_path)
    loaded = load_plan_file(path).plans["mit_warten"]
    assert loaded == plan
    assert loaded.steps[1] == WaitStep(kind="wait", seconds=1.5)
    resolved = load_plan(path, "mit_warten", {"beleg": "T-1", "betrag": "1,00"})
    assert resolved.steps[1] == Wait(seconds=1.5)
