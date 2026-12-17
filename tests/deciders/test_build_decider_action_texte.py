"""Integration: Action-Texte für direkte Schritte über `decider_for_task` mit Wächter und Trace.

Festgelegt im Auftrag „Action-Texte für direkte Schritte“ (2026-12-16): Mit `--waechter` fragt
der `PlanDecider` GUI-Owl auch bei `type_text`, `key` und am Planende, jeweils mit einem
Action-Text als Ziel. In `trace.jsonl` steht deshalb für diese Zeilen hinter dem Präfix
(`Plan probe, Schritt i/n: ` bzw. `Plan probe, Ende: `) der Action-Text des Modells.
Änderung 2026-12-17 (Hinweis mit vorgegebener Aktion): `key` bekommt als Ziel
`The next action is already decided: action=… Perform exactly this action and describe it in the
Action line.`
Notlösung 2026-12-17 (vom Nutzer freigegeben): `wait` fragt GUI-Owl nie, auch mit Wächter;
ausgeführt wird die geplante Dauer, die Trace-Zeile hat als rationale nur das Präfix.
Änderung 2026-12-17 (Hinweis an der richtigen Stelle): Die Sätze gehen nicht mehr als Ziel, sondern
als `Hint for this step: …` in die letzte user-Nachricht; die Instruction behält den Aufgabentext,
der Trace ebenso.
Entscheidung 2026-12-17 nach Probeläufen: Für Klick-Schritte gilt das nicht mehr; dort ist der
Klick-Satz wieder die Instruction (`Instruction: Click on … `), ohne `Hint for this step`.
Änderung 2026-12-17 (Diagnose: die Instruction steht nur im ältesten Abschnitt des Bildfensters):
Klick-Schritte bekommen zusätzlich `Hint for this step: Click on …` vor dem Bild in der letzten
user-Nachricht; die Instruction bleibt der Klick-Satz. Ein nicht gefragter Warte-Schritt steht im
Verlauf als mechanischer Text `Action: Wait {s} seconds.` + `<tool_call>`, nicht als
`Action: (no valid reply)`.
Der Trace behält in allen Zeilen den Aufgabentext als goal.
Ohne Netz: Die echte Client-Fabrik bekommt einen `httpx2.MockTransport`.
"""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from pathlib import Path

import anthropic
import httpx2
import openai
import pytest
from claude_fakes import context, make_task, observation
from gui_owl_fakes import (
    DATA_SENTENCE,
    all_text,
    answer,
    completion_json,
    messages_of,
    parts_of,
    screen_1280,
    text_of,
    user_text,
)
from openai.types.chat import ChatCompletion
from png_tools import solid_png
from pydantic import SecretStr

from click_agent import cli
from click_agent.core.protocols import DecisionContext, StepOutcome, StepRecord
from click_agent.deciders import gui_owl_client
from click_agent.deciders.claude import ClaudeConfig
from click_agent.deciders.claude_client import ClaudeSettings
from click_agent.deciders.gui_owl import GuiOwlConfig
from click_agent.deciders.gui_owl_client import GuiOwlSettings
from click_agent.domain.actions import Click, Finish, Key, Point, TypeText, Wait
from click_agent.taskfile import load_task_file

USER_GOAL = "Öffne die Datei bericht.txt"  # Default von claude_fakes.make_task
GUI_OWL_KEY = "sk-test-GUIOWL-GEHEIM-1234567890"  # gitleaks:allow (Test-Dummy)
GUI_OWL_URL = "http://127.0.0.1:8123/v1"
ENV_NAMES = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_AUTH_TOKEN",
    "GUI_OWL_API_KEY",
    "GUI_OWL_BASE_URL",
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
)

PLAN_YAML = """\
plans:
  probe:
    description: Probe
    placeholders: {}
    steps:
      - kind: type_text
        text: "abc"
      - kind: key
        keys: [enter]
      - kind: wait
        seconds: 1.5
      - kind: click
        target: "ziel-a"
        bereich: [600, 380, 680, 420]
"""

# GUI-Owl-Koordinaten (0..1000) auf 1280x800: [500, 500] → (640, 400), im Bereich.
TYPE_OK = answer("Type abc.", "type", text="abc")
TYPE_WRONG = answer("Type abd.", "type", text="abd")
KEY_OK = answer("Press enter.", "key", keys=["Return"])
CLICK_OK = answer("Click.", "left_click", coordinate=[500, 500])
END_OK = answer("All done.", "terminate", status="success")
END_FAIL = answer("Not done.", "terminate", status="failure")


class Wire:
    """GUI-Owl antwortet der Reihe nach mit den gegebenen Antworten."""

    def __init__(self, replies: Sequence[ChatCompletion]) -> None:
        self.replies = list(replies)
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        if not request.url.path.endswith("/chat/completions"):
            raise AssertionError(f"Unerwarteter Request: {request.url}")
        if len(self.requests) >= len(self.replies):
            raise AssertionError("GUI-Owl öfter gefragt als erwartet")
        self.requests.append(request)
        return httpx2.Response(200, json=completion_json(self.replies[len(self.requests) - 1]))

    def body(self, index: int) -> dict[str, object]:
        loaded: dict[str, object] = json.loads(self.requests[index].content)
        return loaded


@pytest.fixture(autouse=True)
def _isolated(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)


def _install(monkeypatch: pytest.MonkeyPatch, recorder: Wire) -> Wire:
    def fake_openai(settings: GuiOwlSettings, config: GuiOwlConfig) -> openai.OpenAI:
        http_client = openai.DefaultHttpx2Client(transport=httpx2.MockTransport(recorder))
        return gui_owl_client.build_openai(settings, config, http_client=http_client)

    def forbidden_anthropic(settings: ClaudeSettings, config: ClaudeConfig) -> anthropic.Anthropic:
        raise AssertionError("Claude darf hier nicht gebaut werden")

    monkeypatch.setattr(cli, "build_openai", fake_openai)
    monkeypatch.setattr(cli, "build_anthropic", forbidden_anthropic)
    return recorder


def _gui_owl() -> GuiOwlSettings:
    return GuiOwlSettings(
        gui_owl_api_key=SecretStr(GUI_OWL_KEY), gui_owl_base_url=GUI_OWL_URL, _env_file=None
    )


def _write_task(root: Path) -> Path:
    (root / "tasks").mkdir(parents=True)
    (root / "plans").mkdir()
    (root / "plans" / "probe.yaml").write_text(PLAN_YAML, encoding="utf-8")
    data: dict[str, object] = {
        "task": {
            "id": "probe",
            "goal": "Probe.",
            "screen": {"width": 1280, "height": 800},
            "allowed_kinds": ["click", "type_text", "key", "wait"],
        },
        "goal": {"kind": "file", "path": "/out/x.txt", "contains": ["x"]},
        "launch": ["/bin/true"],
        "plan": {"file": "probe.yaml", "name": "probe", "values": {}},
    }
    path = root / "tasks" / "probe.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _ctx(done: int) -> DecisionContext:
    screen = screen_1280()
    history = tuple(
        StepRecord(step=n + 1, action=None, outcome=StepOutcome.EXECUTED, detail="")
        for n in range(done)
    )
    return context(
        history,
        task=make_task(screen),
        obs=observation(screen, image=solid_png(screen.width, screen.height)),
    )


def _run_plan(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, replies: Sequence[ChatCompletion]
) -> tuple[Wire, list[dict[str, object]], list[object]]:
    recorder = _install(monkeypatch, Wire(replies))
    path = _write_task(tmp_path / "sandbox")
    trace_dir = tmp_path / "trace"
    decider = cli.decider_for_task(
        "gui-owl", load_task_file(path), path, None, _gui_owl(), trace=trace_dir, waechter=True
    )
    actions: list[object] = [decider.decide(_ctx(done)).action for done in range(5)]
    raw = (trace_dir / "trace.jsonl").read_text(encoding="utf-8").splitlines()
    return recorder, [json.loads(line) for line in raw], actions


REPLIES = [TYPE_OK, KEY_OK, CLICK_OK, END_OK]
KEY_HINT = (
    "The next action is already decided: action=key with keys enter. "
    "Perform exactly this action and describe it in the Action line."
)


def test_trace_has_action_text_after_prefix_for_every_step(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    replies = REPLIES

    recorder, lines, _ = _run_plan(monkeypatch, tmp_path, replies)

    assert [line["rationale"] for line in lines] == [
        "Plan probe, Schritt 1/4: Type abc.",
        "Plan probe, Schritt 2/4: Press enter.",
        "Plan probe, Schritt 3/4",
        "Plan probe, Schritt 4/4: Click.",
        "Plan probe, Ende: All done.",
    ]
    assert len(recorder.requests) == 4


def test_wait_step_does_not_ask_gui_owl_and_keeps_planned_seconds(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    recorder, lines, actions = _run_plan(monkeypatch, tmp_path, REPLIES)

    assert actions[2] == Wait(seconds=1.5)
    assert len(recorder.requests) == 4
    # Nur Nutzernachrichten: der offizielle Tool-Prompt (System) nennt `action=wait` immer.
    assert not any("already decided: action=wait" in user_text(recorder.body(i)) for i in range(4))
    assert lines[2]["rationale"] == "Plan probe, Schritt 3/4"


def test_planned_actions_are_executed_not_model_values(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _, lines, actions = _run_plan(monkeypatch, tmp_path, REPLIES)

    assert actions == [
        TypeText(text="abc"),
        Key(keys=("enter",)),
        Wait(seconds=1.5),
        Click(point=Point(x=640, y=400), count=1, button="left"),
        Finish(claimed="success", reason="Plan probe vollständig ausgeführt"),
    ]
    assert [line["action"] for line in lines][2] == Wait(seconds=1.5).model_dump(mode="json")


# Anfrage-Index → Satz. Direkte Schritte und Ende: Satz als Hinweis, Aufgabentext als Instruction.
# Wait (Schritt 3) erzeugt keine Anfrage, daher ist der Klick Anfrage 2 und das Ende Anfrage 3.
EXPECTED_HINTS = {
    0: "Type 'abc'.",
    1: KEY_HINT,
    3: "The task is complete. Finish.",
}
# Klick-Schritt (Entscheidung 2026-12-17 nach Probeläufen): Klick-Satz ist die Instruction,
# seit der Änderung 2026-12-17 zusätzlich der Hinweis.
CLICK_INDEX = 2
CLICK_SENTENCE = "Click on ziel-a."


def test_gui_owl_gets_direct_step_texts_as_hint_in_last_user_message(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    recorder, _, _ = _run_plan(monkeypatch, tmp_path, REPLIES)

    assert len(recorder.requests) == 4
    for index, hint in EXPECTED_HINTS.items():
        messages = messages_of(recorder.body(index))
        assert messages[-1]["role"] == "user"
        assert f"Hint for this step: {hint}" in text_of(messages[-1])
        assert sum(f"Hint for this step: {hint}" in text_of(m) for m in messages) == 1


def test_gui_owl_instruction_keeps_user_task_goal_on_direct_steps(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    recorder, _, _ = _run_plan(monkeypatch, tmp_path, REPLIES)

    for index, hint in EXPECTED_HINTS.items():
        text = all_text(recorder.body(index))
        assert f"Instruction: {USER_GOAL} {DATA_SENTENCE}" in text
        assert f"Instruction: {hint}" not in text


def test_gui_owl_click_step_gets_click_sentence_as_instruction_and_as_hint(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    recorder, _, _ = _run_plan(monkeypatch, tmp_path, REPLIES)

    messages = messages_of(recorder.body(CLICK_INDEX))
    text = all_text(recorder.body(CLICK_INDEX))
    assert f"Instruction: {CLICK_SENTENCE} {DATA_SENTENCE}" in text
    assert f"Instruction: {USER_GOAL}" not in text
    assert messages[-1]["role"] == "user"
    assert f"Hint for this step: {CLICK_SENTENCE}" in text_of(messages[-1])
    assert sum(f"Hint for this step: {CLICK_SENTENCE}" in text_of(m) for m in messages) == 1


# --- Klick nach Warten mit echtem Verlauf (Änderung 2026-12-17) ----------------------------------

PLANNED_HISTORY = (TypeText(text="abc"), Key(keys=("enter",)), Wait(seconds=1.5))
WAIT_TEXT = (
    "Action: Wait 1.5 seconds.\n<tool_call>\n"
    '{"name": "computer_use", "arguments": {"action": "wait", "time": 1.5}}\n'
    "</tool_call>"
)


def _ctx_with_actions(done: int) -> DecisionContext:
    """Wie `_ctx`, aber der Verlauf enthält die tatsächlich ausgeführten Plan-Aktionen."""
    screen = screen_1280()
    history = tuple(
        StepRecord(step=n + 1, action=PLANNED_HISTORY[n], outcome=StepOutcome.EXECUTED, detail="")
        for n in range(done)
    )
    return context(
        history,
        task=make_task(screen),
        obs=observation(screen, image=solid_png(screen.width, screen.height)),
    )


def _click_request_after_wait(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> list[dict[str, object]]:
    recorder = _install(monkeypatch, Wire([TYPE_OK, KEY_OK, CLICK_OK]))
    path = _write_task(tmp_path / "sandbox")
    decider = cli.decider_for_task(
        "gui-owl", load_task_file(path), path, None, _gui_owl(), waechter=True
    )
    actions = [decider.decide(_ctx_with_actions(done)).action for done in range(4)]
    assert actions[2] == Wait(seconds=1.5)
    assert len(recorder.requests) == 3  # Warten fragt GUI-Owl nicht
    return messages_of(recorder.body(2))


def test_click_after_wait_has_hint_before_image_in_last_user_message(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    messages = _click_request_after_wait(monkeypatch, tmp_path)

    last = messages[-1]
    assert last["role"] == "user"
    parts = parts_of(last)
    assert parts[-1]["type"] == "image_url"
    assert parts[-2:-1] == [{"type": "text", "text": f"Hint for this step: {CLICK_SENTENCE}"}]


def test_click_after_wait_keeps_click_sentence_as_instruction(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    messages = _click_request_after_wait(monkeypatch, tmp_path)

    text = "\n".join(text_of(m) for m in messages)
    assert f"Instruction: {CLICK_SENTENCE} {DATA_SENTENCE}" in text
    assert f"Instruction: {USER_GOAL}" not in text


def test_click_after_wait_shows_wait_as_mechanical_reply_not_no_valid_reply(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    messages = _click_request_after_wait(monkeypatch, tmp_path)

    replies = [m["content"] for m in messages if m["role"] == "assistant"]
    assert replies[-1] == WAIT_TEXT
    assert "Action: (no valid reply)" not in replies
    assert "(no valid action)" not in "\n".join(text_of(m) for m in messages)


def test_trace_records_user_goal_and_no_hint(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _, lines, _ = _run_plan(monkeypatch, tmp_path, REPLIES)

    assert [line["goal"] for line in lines] == [USER_GOAL] * 5
    raw = json.dumps(lines)
    assert "Hint for this step" not in raw
    assert "already decided" not in raw
    assert "Type 'abc'." not in raw
    assert "Click on ziel-a." not in raw


def test_wrong_text_is_retried_and_only_accepted_attempt_is_traced(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    replies = [TYPE_WRONG, TYPE_OK, KEY_OK, CLICK_OK, END_FAIL, END_OK]

    recorder, lines, actions = _run_plan(monkeypatch, tmp_path, replies)

    assert len(recorder.requests) == 6
    assert len(lines) == 5
    assert lines[0]["rationale"] == "Plan probe, Schritt 1/4: Type abc."
    assert lines[4]["rationale"] == "Plan probe, Ende: All done."
    assert actions[0] == TypeText(text="abc")


def test_wait_step_is_not_retried_even_if_next_reply_is_terminate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Die Antwort nach der Taste geht an den Klick, nicht an den Wait-Schritt."""
    replies = [TYPE_OK, KEY_OK, CLICK_OK, END_OK]

    recorder, lines, actions = _run_plan(monkeypatch, tmp_path, replies)

    assert len(recorder.requests) == 4
    assert actions[2] == Wait(seconds=1.5)
    assert actions[3] == Click(point=Point(x=640, y=400), count=1, button="left")
    assert lines[2]["rationale"] == "Plan probe, Schritt 3/4"
