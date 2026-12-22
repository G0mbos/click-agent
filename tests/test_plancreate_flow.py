"""Plan erstellen: Gesamtablauf mit zwei Freigaben und Kommandozeile (SPEC-PLAN-ERSTELLEN, 2, 8).

Integration über `create_flow` mit Fake-GUI-Owl, Fake-Claude und Fake-Probelauf. Festgelegt im
Auftrag zu Baustein 18:
- Fehler beim Anonymisieren → Meldung anzeigen, Rückgabe 1, Claude wird nicht gefragt;
- ohne `--testdaten`: Freigabe 1 zeigt den anonymisierten Text und die Hinweise; nein → 1;
- mit `--testdaten`: keine Freigabe, aber ein Vermerk im Log;
- Scheitern → Grund anzeigen, 1, nichts gespeichert; Freigabe 2 vor dem Speichern; nein → 1;
- `SaveError` → 1; Erfolg → 0; echte Werte nur in `out/plan-werte/<name>.json`;
- das Log `out/plan-erstellen-<zeitstempel>.jsonl` enthält nie echte Werte.
CLI: nur das Parsen; `create_flow` wird ersetzt, es entstehen keine Modellaufrufe.
"""

from __future__ import annotations

import json
import socket
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from plancreate_fakes import (
    ANON_TEXT,
    HAIKU,
    OWL_MODEL,
    PROGRAM,
    REAL_RAW,
    REAL_VALUES,
    SONNET,
    USER_TEXT,
    FakeChatClient,
    FakeClaude,
    FakeProber,
    claude_connection_error,
    draft_reply,
    feedback,
    invalid_draft_reply,
    leaked,
    owl_server_error,
    standard_owl_reply,
)

from click_agent import cli, plancreate
from click_agent.cli import main
from click_agent.plancreate import MAX_ROUNDS, CreateDeps, create_flow

HINT_TEXT = USER_TEXT + " Konto 4910."
SECRETS = [*REAL_RAW, *REAL_VALUES]


@dataclass
class Ui:
    """Freigaben und Anzeigen; `answers` sind die Antworten der Freigaben der Reihe nach."""

    answers: list[bool] = field(default_factory=list)
    prompts: list[str] = field(default_factory=list)
    shown: list[str] = field(default_factory=list)
    on_confirm: Callable[[int], None] | None = None

    def confirm(self, prompt: str) -> bool:
        self.prompts.append(prompt)
        if self.on_confirm is not None:
            self.on_confirm(len(self.prompts))
        assert self.answers, "unerwartete Freigabe"
        return self.answers.pop(0)

    def show(self, message: str) -> None:
        self.shown.append(message)


@dataclass
class Setup:
    deps: CreateDeps
    ui: Ui
    owl: FakeChatClient
    claude: FakeClaude
    prober: FakeProber
    plans: Path
    tasks: Path
    out: Path


def setup(
    tmp_path: Path,
    *,
    answers: list[bool] | None = None,
    owl: FakeChatClient | None = None,
    claude: FakeClaude | None = None,
    prober: FakeProber | None = None,
) -> Setup:
    ui = Ui(answers=[True, True] if answers is None else answers)
    owl = FakeChatClient(standard_owl_reply()) if owl is None else owl
    claude = FakeClaude(draft_reply()) if claude is None else claude
    prober = FakeProber(feedback(True)) if prober is None else prober
    plans, tasks, out = tmp_path / "plans", tmp_path / "tasks", tmp_path / "out"
    plans.mkdir()
    tasks.mkdir()
    deps = CreateDeps(
        gui_owl=owl,
        gui_owl_model=OWL_MODEL,
        claude=claude,
        claude_model=SONNET,
        prober=prober,
        confirm=ui.confirm,
        show=ui.show,
        plans_dir=plans,
        tasks_dir=tasks,
        out=out,
    )
    return Setup(deps, ui, owl, claude, prober, plans, tasks, out)


def saved(s: Setup) -> list[str]:
    return sorted(p.name for p in [*s.plans.iterdir(), *s.tasks.iterdir()])


def logs(s: Setup) -> list[Path]:
    return sorted(s.out.glob("plan-erstellen-*.jsonl")) if s.out.exists() else []


def log_text(s: Setup) -> str:
    return "".join(p.read_text(encoding="utf-8") for p in logs(s))


# --- Erfolg ---------------------------------------------------------------------------------------


def test_successful_flow_saves_plan_and_returns_zero(tmp_path: Path) -> None:
    s = setup(tmp_path)
    assert create_flow(USER_TEXT, PROGRAM, s.deps, testdaten=False) == 0
    assert saved(s) == ["bankgebuehr.json", "bankgebuehr.yaml"]
    assert len(s.ui.prompts) == 2
    assert len(s.owl.requests) == 1
    assert len(s.claude.requests) == 1
    assert len(s.prober.drafts) == 1


def test_first_approval_shows_anonymized_text_and_hints(tmp_path: Path) -> None:
    s = setup(tmp_path)
    create_flow(HINT_TEXT, PROGRAM, s.deps, testdaten=False)
    first = s.ui.prompts[0]
    assert ANON_TEXT in first
    assert "4910" in first


def test_first_approval_happens_before_claude_is_asked(tmp_path: Path) -> None:
    s = setup(tmp_path)
    calls_at_confirm: list[int] = []
    s.ui.on_confirm = lambda _n: calls_at_confirm.append(len(s.claude.requests))
    create_flow(USER_TEXT, PROGRAM, s.deps, testdaten=False)
    assert calls_at_confirm[0] == 0


def test_second_approval_happens_before_saving(tmp_path: Path) -> None:
    s = setup(tmp_path)
    files_at_confirm: list[list[str]] = []
    s.ui.on_confirm = lambda _n: files_at_confirm.append(saved(s))
    create_flow(USER_TEXT, PROGRAM, s.deps, testdaten=False)
    assert files_at_confirm == [[], []]


def test_real_values_are_written_to_value_file(tmp_path: Path) -> None:
    """Annahme: die Werte-Datei ist ein JSON-Objekt Platzhaltername → normalisierter Wert."""
    s = setup(tmp_path)
    create_flow(USER_TEXT, PROGRAM, s.deps, testdaten=False)
    data = json.loads((s.out / "plan-werte" / "bankgebuehr.json").read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    assert data["betrag"] == "12,30"
    assert data["datum"] == "03.11.2026"
    assert data["zweck"] == "Kontofuehrung Dezember"


def test_log_is_written_without_real_values(tmp_path: Path) -> None:
    s = setup(tmp_path)
    create_flow(USER_TEXT, PROGRAM, s.deps, testdaten=False)
    assert len(logs(s)) == 1
    text = log_text(s)
    assert text
    for line in text.splitlines():
        json.loads(line)
    assert leaked(text, SECRETS) == []


def test_saved_plan_and_template_contain_no_real_values(tmp_path: Path) -> None:
    s = setup(tmp_path)
    create_flow(USER_TEXT, PROGRAM, s.deps, testdaten=False)
    for path in [*s.plans.iterdir(), *s.tasks.iterdir()]:
        assert leaked(path.read_text(encoding="utf-8"), SECRETS) == [], path.name


def test_shown_messages_contain_no_real_values(tmp_path: Path) -> None:
    s = setup(tmp_path)
    create_flow(USER_TEXT, PROGRAM, s.deps, testdaten=False)
    assert leaked("\n".join(s.ui.shown), SECRETS) == []


# --- Testdaten ------------------------------------------------------------------------------------


def test_testdaten_skip_both_approvals(tmp_path: Path) -> None:
    s = setup(tmp_path, answers=[])
    assert create_flow(USER_TEXT, PROGRAM, s.deps, testdaten=True) == 0
    assert s.ui.prompts == []
    assert saved(s) == ["bankgebuehr.json", "bankgebuehr.yaml"]


def test_testdaten_are_noted_in_log(tmp_path: Path) -> None:
    """Annahme: der Vermerk enthält das Wort „testdaten“ (Groß-/Kleinschreibung egal)."""
    s = setup(tmp_path, answers=[])
    create_flow(USER_TEXT, PROGRAM, s.deps, testdaten=True)
    assert "testdaten" in log_text(s).casefold()


# --- Abbruch durch den Menschen -------------------------------------------------------------------


def test_rejecting_first_approval_stops_before_claude(tmp_path: Path) -> None:
    s = setup(tmp_path, answers=[False])
    assert create_flow(USER_TEXT, PROGRAM, s.deps, testdaten=False) == 1
    assert s.claude.requests == []
    assert s.prober.drafts == []
    assert saved(s) == []


def test_rejecting_second_approval_saves_nothing(tmp_path: Path) -> None:
    s = setup(tmp_path, answers=[True, False])
    assert create_flow(USER_TEXT, PROGRAM, s.deps, testdaten=False) == 1
    assert len(s.claude.requests) == 1
    assert saved(s) == []
    assert not (s.out / "plan-werte" / "bankgebuehr.json").exists()


# --- Fehler ---------------------------------------------------------------------------------------


def test_braces_are_shown_and_claude_is_not_asked(tmp_path: Path) -> None:
    s = setup(tmp_path, answers=[])
    assert create_flow("Buche {betrag} heute", PROGRAM, s.deps, testdaten=False) == 1
    assert s.ui.shown == ["Text enthält geschweifte Klammern"]
    assert s.owl.requests == []
    assert s.claude.requests == []
    assert saved(s) == []


def test_anonymize_failure_is_shown_and_claude_is_not_asked(tmp_path: Path) -> None:
    s = setup(tmp_path, answers=[], owl=FakeChatClient(owl_server_error()))
    assert create_flow(USER_TEXT, PROGRAM, s.deps, testdaten=True) == 1
    assert s.ui.shown == ["Anonymisierung fehlgeschlagen"]
    assert s.claude.requests == []
    assert leaked(log_text(s), SECRETS) == []


def test_empty_text_never_reaches_a_model(tmp_path: Path) -> None:
    """Annahme: der ValueError aus `clean_text` endet mit 1 oder als ValueError, nie im Modell."""
    s = setup(tmp_path, answers=[])
    try:
        code = create_flow("   ", PROGRAM, s.deps, testdaten=True)
    except ValueError:
        code = 1
    assert code == 1
    assert s.owl.requests == []
    assert s.claude.requests == []


def test_failed_creation_shows_reason_and_saves_nothing(tmp_path: Path) -> None:
    claude = FakeClaude(*(invalid_draft_reply() for _ in range(MAX_ROUNDS + 1)))
    s = setup(tmp_path, answers=[True], claude=claude, prober=FakeProber())
    assert create_flow(USER_TEXT, PROGRAM, s.deps, testdaten=False) == 1
    assert s.ui.shown[-1] == f"Keine erfolgreiche Version nach {MAX_ROUNDS} Korrekturen"
    assert len(s.ui.prompts) == 1
    assert saved(s) == []
    assert leaked(log_text(s), SECRETS) == []


def test_unreachable_claude_is_shown(tmp_path: Path) -> None:
    s = setup(tmp_path, answers=[], claude=FakeClaude(claude_connection_error()))
    assert create_flow(USER_TEXT, PROGRAM, s.deps, testdaten=True) == 1
    assert s.ui.shown[-1] == "Claude nicht erreichbar"
    assert saved(s) == []


def test_existing_plan_returns_one_and_keeps_old_file(tmp_path: Path) -> None:
    s = setup(tmp_path)
    old = s.plans / "bankgebuehr.yaml"
    old.write_text("plans: {}\n", encoding="utf-8")
    assert create_flow(USER_TEXT, PROGRAM, s.deps, testdaten=False) == 1
    assert old.read_text(encoding="utf-8") == "plans: {}\n"
    assert not (s.tasks / "bankgebuehr.json").exists()
    assert "Plan existiert bereits" in s.ui.shown


# --- Kommandozeile --------------------------------------------------------------------------------

ENV_NAMES = ("ANTHROPIC_API_KEY", "GUI_OWL_API_KEY", "GUI_OWL_BASE_URL", "OPENAI_API_KEY")
ANTHROPIC_DUMMY = "sk-test-PLAN-ERSTELLEN-0000"  # gitleaks:allow (Test-Dummy)
GUI_OWL_DUMMY = "sk-test-PLAN-ERSTELLEN-1111"  # gitleaks:allow (Test-Dummy)


@dataclass
class FlowCall:
    text: str
    program: str
    deps: CreateDeps
    testdaten: bool


@pytest.fixture
def flow_calls(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[FlowCall]:
    """Ersetzt `create_flow`; ohne Netz, mit erfundenen Schlüsseln (keine echten Secrets)."""
    calls: list[FlowCall] = []

    def fake_flow(text: str, program: str, deps: CreateDeps, *, testdaten: bool) -> int:
        calls.append(FlowCall(text, program, deps, testdaten))
        return 0

    def no_connect(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("Netzwerk in Parser-Test")

    monkeypatch.setattr(plancreate, "create_flow", fake_flow)
    monkeypatch.setattr(cli, "create_flow", fake_flow, raising=False)
    monkeypatch.setattr(socket.socket, "connect", no_connect)
    monkeypatch.chdir(tmp_path)
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", ANTHROPIC_DUMMY)
    monkeypatch.setenv("GUI_OWL_API_KEY", GUI_OWL_DUMMY)
    monkeypatch.setenv("GUI_OWL_BASE_URL", "http://127.0.0.1:9/v1")
    return calls


def exit_code(argv: list[str]) -> int:
    try:
        return main(argv)
    except SystemExit as stop:
        return stop.code if isinstance(stop.code, int) else 1


def test_cli_passes_text_program_and_defaults(flow_calls: list[FlowCall], tmp_path: Path) -> None:
    out = tmp_path / "ausgabe"
    assert exit_code(["plan", "create", "--program", "gnucash", "--out", str(out), "Buche X"]) == 0
    (call,) = flow_calls
    assert call.text == "Buche X"
    assert call.program == "gnucash"
    assert call.testdaten is False
    assert call.deps.claude_model == SONNET
    assert call.deps.out == out


def test_cli_testdaten_and_haiku(flow_calls: list[FlowCall], tmp_path: Path) -> None:
    argv = ["plan", "create", "--program", "gnucash", "--testdaten", "--model", "haiku"]
    assert exit_code([*argv, "--out", str(tmp_path / "o"), "Buche Y"]) == 0
    (call,) = flow_calls
    assert call.testdaten is True
    assert call.deps.claude_model == HAIKU


def test_cli_returns_result_of_flow(
    flow_calls: list[FlowCall], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def failing_flow(text: str, program: str, deps: CreateDeps, *, testdaten: bool) -> int:
        flow_calls.append(FlowCall(text, program, deps, testdaten))
        return 1

    monkeypatch.setattr(plancreate, "create_flow", failing_flow)
    monkeypatch.setattr(cli, "create_flow", failing_flow, raising=False)
    argv = ["plan", "create", "--program", "gnucash", "--out", str(tmp_path / "o"), "Buche Z"]
    assert exit_code(argv) == 1
    assert len(flow_calls) == 1


@pytest.mark.parametrize(
    "argv",
    [
        pytest.param(["plan", "create", "--program", "excel", "Buche"], id="programm-unbekannt"),
        pytest.param(["plan", "create", "Buche"], id="programm-fehlt"),
        pytest.param(["plan", "create", "--program", "gnucash"], id="text-fehlt"),
        pytest.param(
            ["plan", "create", "--program", "gnucash", "--model", "gpt", "Buche"],
            id="modell-unbekannt",
        ),
        pytest.param(["plan", "loeschen", "--program", "gnucash", "Buche"], id="befehl-unbekannt"),
    ],
)
def test_cli_rejects_invalid_arguments_with_exit_2(
    flow_calls: list[FlowCall], argv: list[str]
) -> None:
    assert exit_code(argv) == 2
    assert flow_calls == []
