"""Ablauf `click-agent record` (click_agent.recording: record_flow, record_docker_argv; CLI).

Integration mit Fake-Sandbox (kein Docker), Sicherheit (kein Überschreiben, Container immer
geschlossen, Port nur lokal, keine Keys, Meldungen ohne Werte), CLI-Schnittstelle.
"""

from __future__ import annotations

import importlib
import json
from collections.abc import Callable
from pathlib import Path

import pytest
from recording_helpers import click, keystep, typed

from click_agent.cli import main
from click_agent.recording import (
    RecordDeps,
    parse_events_jsonl,
    record_docker_argv,
    record_flow,
    render_text,
    to_steps,
)

REPO = Path(__file__).resolve().parent.parent
TASKS = REPO / "sandbox" / "tasks"
TASK_ID = "gnucash-porto"  # Bildschirm 1280 x 800
URL = "http://127.0.0.1:6080/vnc.html?autoconnect=1"
PNG_1 = b"\x89PNG\r\n\x1a\nbild-eins"
PNG_2 = b"\x89PNG\r\n\x1a\nbild-zwei"


def _events_jsonl(*, click_x: int = 412) -> str:
    lines = [
        {"t": 0.5, "kind": "press", "x": click_x, "y": 233, "button": 1, "bild": "s001.png"},
        {"t": 1.0, "kind": "key", "keysym": "K", "modifiers": ["shift"]},
        {"t": 1.1, "kind": "key", "keysym": "a", "modifiers": []},
        {"t": 1.2, "kind": "key", "keysym": "s", "modifiers": []},
        {"t": 1.3, "kind": "key", "keysym": "s", "modifiers": []},
        {"t": 1.4, "kind": "key", "keysym": "a", "modifiers": []},
        {"t": 2.0, "kind": "key", "keysym": "Tab", "modifiers": []},
        {"t": 3.0, "kind": "press", "x": 600, "y": 300, "button": 1, "bild": "s002.png"},
    ]
    return "".join(json.dumps(line) + "\n" for line in lines)


class FakeSandbox:
    """Merkt sich Aufrufe in `log`; kann an einer Stelle mit einer Ausnahme scheitern."""

    def __init__(
        self,
        log: list[str],
        *,
        events: str | None = None,
        bilder: dict[str, bytes] | None = None,
        fail_at: str | None = None,
        error: BaseException | None = None,
    ) -> None:
        self.log = log
        self.events = _events_jsonl() if events is None else events
        self.bilder = {"s001.png": PNG_1, "s002.png": PNG_2} if bilder is None else bilder
        self.fail_at = fail_at
        self.error = error if error is not None else RuntimeError("docker kaputt")
        self.started: list[str] = []
        self.zustaende: list[str | None] = []
        self.closed = 0

    def _maybe_fail(self, where: str) -> None:
        if self.fail_at == where:
            raise self.error

    def start(self, task_id: str, startzustand: str | None = None) -> str:
        self.log.append("start")
        self.started.append(task_id)
        self.zustaende.append(startzustand)
        self._maybe_fail("start")
        return URL

    def stop_recording(self) -> tuple[str, dict[str, bytes]]:
        self.log.append("stop_recording")
        self._maybe_fail("stop_recording")
        return self.events, dict(self.bilder)

    def close(self) -> None:
        self.log.append("close")
        self.closed += 1


class Harness:
    def __init__(self, sandbox: FakeSandbox, *, wait_error: BaseException | None = None) -> None:
        self.sandbox = sandbox
        self.shown: list[str] = []
        self.wait_error = wait_error

    def wait(self, prompt: str) -> object:
        self.sandbox.log.append("wait")
        if self.wait_error is not None:
            raise self.wait_error
        return ""

    def show(self, text: str) -> None:
        self.sandbox.log.append("show")
        self.shown.append(text)

    def deps(self, tasks_dir: Path = TASKS) -> RecordDeps:
        return RecordDeps(sandbox=self.sandbox, wait=self.wait, show=self.show, tasks_dir=tasks_dir)


def _harness(
    *,
    events: str | None = None,
    bilder: dict[str, bytes] | None = None,
    fail_at: str | None = None,
    wait_error: BaseException | None = None,
) -> Harness:
    sandbox = FakeSandbox([], events=events, bilder=bilder, fail_at=fail_at)
    return Harness(sandbox, wait_error=wait_error)


def _run(harness: Harness, task_id: str, out: Path) -> int | None:
    """Ergebnis von record_flow; None, wenn eine Ausnahme (z. B. KeyboardInterrupt) durchgeht."""
    try:
        return record_flow(task_id, out, harness.deps())
    except (Exception, KeyboardInterrupt):
        return None


def _outside_files(tmp_path: Path, out: Path) -> list[Path]:
    return [p for p in tmp_path.rglob("*") if p.is_file() and out not in p.parents]


# --- Erfolgsfall ----------------------------------------------------------------------------------


def test_successful_recording_returns_zero_and_writes_files(tmp_path: Path) -> None:
    harness = _harness()
    out = tmp_path / "vorfuehrung"
    assert record_flow(TASK_ID, out, harness.deps()) == 0
    assert (out / "events.jsonl").read_text(encoding="utf-8") == _events_jsonl()
    assert (out / "s001.png").read_bytes() == PNG_1
    assert (out / "s002.png").read_bytes() == PNG_2


def test_steps_file_is_rendered_from_events_with_task_screen(tmp_path: Path) -> None:
    harness = _harness()
    out = tmp_path / "vorfuehrung"
    record_flow(TASK_ID, out, harness.deps())
    expected = render_text(
        to_steps(parse_events_jsonl(_events_jsonl())), bildbreite=1280, bildhoehe=800
    )
    assert (out / "schritte.txt").read_text(encoding="utf-8") == expected


def test_steps_file_content_matches_demonstration(tmp_path: Path) -> None:
    harness = _harness()
    out = tmp_path / "vorfuehrung"
    record_flow(TASK_ID, out, harness.deps())
    expected = render_text(
        [click(412, 233, "s001.png"), typed("Kassa"), keystep("Tab"), click(600, 300, "s002.png")],
        bildbreite=1280,
        bildhoehe=800,
    )
    assert (out / "schritte.txt").read_text(encoding="utf-8") == expected


def test_sandbox_is_started_with_the_task_id(tmp_path: Path) -> None:
    harness = _harness()
    record_flow(TASK_ID, tmp_path / "o", harness.deps())
    assert harness.sandbox.started == [TASK_ID]


def test_url_is_shown_to_user(tmp_path: Path) -> None:
    harness = _harness()
    record_flow(TASK_ID, tmp_path / "o", harness.deps())
    assert any(URL in text for text in harness.shown)


def test_recording_stops_only_after_user_pressed_enter(tmp_path: Path) -> None:
    """Fachlicher Grund: Enter beendet die Vorführung; vorher darf nichts gestoppt werden."""
    harness = _harness()
    record_flow(TASK_ID, tmp_path / "o", harness.deps())
    log = harness.sandbox.log
    assert log.index("start") < log.index("wait") < log.index("stop_recording")
    assert log.count("wait") == 1


def test_container_is_closed_exactly_once_at_the_end(tmp_path: Path) -> None:
    harness = _harness()
    record_flow(TASK_ID, tmp_path / "o", harness.deps())
    assert harness.sandbox.closed == 1
    log = harness.sandbox.log
    assert log.index("close") > log.index("stop_recording")


def test_no_files_outside_out_directory(tmp_path: Path) -> None:
    harness = _harness()
    out = tmp_path / "o"
    record_flow(TASK_ID, out, harness.deps())
    assert _outside_files(tmp_path, out) == []


def test_empty_recording_gives_header_only_steps_file(tmp_path: Path) -> None:
    harness = _harness(events="", bilder={})
    out = tmp_path / "o"
    assert record_flow(TASK_ID, out, harness.deps()) == 0
    assert (out / "events.jsonl").read_text(encoding="utf-8") == ""
    assert (out / "schritte.txt").read_text(encoding="utf-8") == render_text(
        [], bildbreite=1280, bildhoehe=800
    )


# --- Eingaben prüfen, bevor etwas startet ---------------------------------------------------------


def test_existing_out_directory_is_rejected_without_start(tmp_path: Path) -> None:
    out = tmp_path / "o"
    out.mkdir()
    (out / "alt.txt").write_text("bleibt", encoding="utf-8")
    harness = _harness()
    assert record_flow(TASK_ID, out, harness.deps()) == 2
    assert harness.sandbox.started == []
    assert (out / "alt.txt").read_text(encoding="utf-8") == "bleibt"
    assert sorted(p.name for p in out.iterdir()) == ["alt.txt"]
    assert harness.shown  # Meldung an den Nutzer


def test_existing_out_file_is_rejected_without_start(tmp_path: Path) -> None:
    out = tmp_path / "o"
    out.write_text("datei", encoding="utf-8")
    harness = _harness()
    assert record_flow(TASK_ID, out, harness.deps()) == 2
    assert harness.sandbox.started == []
    assert out.read_text(encoding="utf-8") == "datei"


def test_unknown_task_is_rejected_without_start(tmp_path: Path) -> None:
    harness = _harness()
    out = tmp_path / "o"
    assert record_flow("gibt-es-nicht", out, harness.deps()) == 2
    assert harness.sandbox.started == []
    assert not out.exists()


@pytest.mark.parametrize(
    "task_id", ["../tasks/gnucash-porto", "..", "gnucash-porto/../gnucash-porto", "/etc/passwd", ""]
)
def test_task_id_with_path_parts_is_rejected_without_start(tmp_path: Path, task_id: str) -> None:
    harness = _harness()
    assert record_flow(task_id, tmp_path / "o", harness.deps()) == 2
    assert harness.sandbox.started == []


def test_invalid_task_file_is_rejected_without_start(tmp_path: Path) -> None:
    tasks = tmp_path / "tasks"
    tasks.mkdir()
    (tasks / "kaputt.json").write_text('{"title": 1}', encoding="utf-8")
    harness = _harness()
    assert record_flow("kaputt", tmp_path / "o", harness.deps(tasks)) == 2
    assert harness.sandbox.started == []


# --- Container wird immer geschlossen -------------------------------------------------------------


def test_container_closed_when_start_fails(tmp_path: Path) -> None:
    harness = _harness(fail_at="start")
    result = _run(harness, TASK_ID, tmp_path / "o")
    assert result != 0
    assert harness.sandbox.closed >= 1


def test_container_closed_when_stop_recording_fails(tmp_path: Path) -> None:
    harness = _harness(fail_at="stop_recording")
    result = _run(harness, TASK_ID, tmp_path / "o")
    assert result != 0
    assert harness.sandbox.closed >= 1


def test_container_closed_on_keyboard_interrupt_while_waiting(tmp_path: Path) -> None:
    harness = _harness(wait_error=KeyboardInterrupt())
    result = _run(harness, TASK_ID, tmp_path / "o")
    assert result != 0
    assert harness.sandbox.closed >= 1


def test_container_closed_when_events_are_invalid(tmp_path: Path) -> None:
    bad = '{"t": 0.1, "kind": "key", "keysym": "geheim4711"}\n'
    harness = _harness(events=bad)
    result = _run(harness, TASK_ID, tmp_path / "o")
    assert result not in (0, None)
    assert harness.sandbox.closed >= 1


# --- Fehler beim Auswerten ------------------------------------------------------------------------


def test_invalid_events_message_has_no_line_content(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bad = '{"t": 0.1, "kind": "key", "keysym": "geheim4711"}\n'
    harness = _harness(events=bad)
    record_flow(TASK_ID, tmp_path / "o", harness.deps())
    captured = capsys.readouterr()
    everything = "\n".join(harness.shown) + captured.out + captured.err
    assert "geheim4711" not in everything


def test_click_outside_task_screen_fails_but_keeps_raw_events(tmp_path: Path) -> None:
    """Die Vorführung ist wertvoll: events.jsonl bleibt, auch wenn der Text nicht entsteht."""
    harness = _harness(events=_events_jsonl(click_x=1300))
    out = tmp_path / "o"
    result = record_flow(TASK_ID, out, harness.deps())
    assert result not in (0, None)
    assert (out / "events.jsonl").read_text(encoding="utf-8") == _events_jsonl(click_x=1300)
    assert harness.sandbox.closed >= 1


@pytest.mark.parametrize("name", ["../boese.png", "..\\boese.png", "sub/x.png", "/abs.png", ".."])
def test_image_name_with_path_parts_is_never_written_outside(tmp_path: Path, name: str) -> None:
    out = tmp_path / "a" / "o"
    out.parent.mkdir()
    harness = _harness(bilder={"s001.png": PNG_1, name: b"boese"})
    result = _run(harness, TASK_ID, out)
    assert result != 0
    assert _outside_files(tmp_path, out) == []
    assert not (tmp_path / "a" / "boese.png").exists()
    assert harness.sandbox.closed >= 1


# --- Docker-Aufruf (Port nur lokal, keine Keys) ---------------------------------------------------


def _argv() -> list[str]:
    return record_docker_argv(
        TASK_ID, image="click-agent-sandbox", container_name="click-agent-record", port=6080
    )


def _published(argv: list[str]) -> list[str]:
    values: list[str] = []
    for i, arg in enumerate(argv):
        if arg in ("-p", "--publish"):
            values.append(argv[i + 1])
        elif arg.startswith(("--publish=", "-p=")):
            values.append(arg.split("=", 1)[1])
    return values


def test_docker_argv_starts_container_with_image_and_name() -> None:
    argv = _argv()
    assert argv[:2] == ["docker", "run"]
    assert "--rm" in argv
    assert "click-agent-sandbox" in argv
    assert argv[argv.index("--name") + 1] == "click-agent-record"


def test_docker_argv_passes_task_id() -> None:
    assert any(TASK_ID in arg for arg in _argv()[_argv().index("click-agent-sandbox") :])


def test_docker_argv_publishes_port_only_on_localhost() -> None:
    published = _published(_argv())
    assert published, "noVNC muss veröffentlicht werden"
    assert all(value.startswith("127.0.0.1:") for value in published)
    assert any(value.startswith("127.0.0.1:6080:") for value in published)


def test_docker_argv_uses_requested_port() -> None:
    argv = record_docker_argv(TASK_ID, image="img", container_name="c", port=16080)
    assert any(value.startswith("127.0.0.1:16080:") for value in _published(argv))


def test_docker_argv_has_no_keys_and_no_extra_privileges() -> None:
    argv = _argv()
    joined = " ".join(argv)
    assert "--env-file" not in argv
    assert "API_KEY" not in joined
    assert "--privileged" not in argv
    assert "--network=host" not in argv
    assert not any(arg == "--network" and argv[i + 1] == "host" for i, arg in enumerate(argv[:-1]))


# --- CLI ------------------------------------------------------------------------------------------


def test_cli_record_with_unknown_task_exits_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(REPO)
    out = tmp_path / "o"
    assert main(["record", "--task", "gibt-es-nicht", "--out", str(out)]) == 2
    assert not out.exists()
    assert "gibt-es-nicht" in capsys.readouterr().err


def test_cli_record_with_existing_out_exits_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(REPO)
    out = tmp_path / "o"
    out.mkdir()
    assert main(["record", "--task", TASK_ID, "--out", str(out)]) == 2
    assert list(out.iterdir()) == []


@pytest.mark.parametrize(
    "argv",
    [["record"], ["record", "--task", TASK_ID], ["record", "--out", "x"]],
)
def test_cli_record_requires_task_and_out(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as info:
        main(argv)
    assert info.value.code == 2
    assert "required" in capsys.readouterr().err


# --- Startzustand (docs/SPEC-TRAININGSDATEN.md, Abschnitt 3, Block „Startzustand bei der Aufnahme
# (2026-12-20)“) ----------------------------------------------------------------------------------
# `record_flow` und `record_docker_argv` werden über `Callable[..., ...]` aufgerufen, damit mypy
# schon vor der Erweiterung der Signaturen um `startzustand` sauber bleibt.

STARTZUSTAENDE = ("aufgeklappt", "kasse-offen", "fremdes-konto")
UNGUELTIGE_ZUSTAENDE = ("zugeklappt", "Aufgeklappt", "kasse_offen", "", "../aufgeklappt", "a b")
_RECORD_FLOW: Callable[..., int] = record_flow
_RECORD_DOCKER_ARGV: Callable[..., list[str]] = record_docker_argv


def _argv_mit(startzustand: str | None) -> list[str]:
    return _RECORD_DOCKER_ARGV(
        TASK_ID,
        image="click-agent-sandbox",
        container_name="click-agent-record",
        port=6080,
        startzustand=startzustand,
    )


def test_docker_argv_without_state_ends_with_record_and_task_id() -> None:
    argv = _argv()
    assert argv[-3:] == ["click-agent-sandbox", "record", TASK_ID]


def test_docker_argv_with_explicit_none_state_is_unchanged() -> None:
    assert _argv_mit(None) == _argv()


@pytest.mark.parametrize("zustand", STARTZUSTAENDE)
def test_docker_argv_appends_state_as_last_element(zustand: str) -> None:
    argv = _argv_mit(zustand)
    assert argv == [*_argv(), zustand]
    assert argv[-4:] == ["click-agent-sandbox", "record", TASK_ID, zustand]


@pytest.mark.parametrize("zustand", STARTZUSTAENDE)
def test_docker_argv_with_state_keeps_localhost_port_and_no_privileges(zustand: str) -> None:
    argv = _argv_mit(zustand)
    assert all(value.startswith("127.0.0.1:") for value in _published(argv))
    assert "no-new-privileges" in argv
    assert "--privileged" not in argv
    assert "--env-file" not in argv
    assert not any(arg in ("-v", "--volume", "--mount") for arg in argv)


@pytest.mark.parametrize("zustand", STARTZUSTAENDE)
def test_record_flow_passes_state_to_sandbox_start(tmp_path: Path, zustand: str) -> None:
    harness = _harness()
    assert _RECORD_FLOW(TASK_ID, tmp_path / "o", harness.deps(), startzustand=zustand) == 0
    assert harness.sandbox.started == [TASK_ID]
    assert harness.sandbox.zustaende == [zustand]


def test_record_flow_without_state_starts_sandbox_without_state(tmp_path: Path) -> None:
    harness = _harness()
    assert record_flow(TASK_ID, tmp_path / "o", harness.deps()) == 0
    assert harness.sandbox.zustaende == [None]


@pytest.mark.parametrize("zustand", UNGUELTIGE_ZUSTAENDE)
def test_record_flow_rejects_unknown_state_without_start(tmp_path: Path, zustand: str) -> None:
    harness = _harness()
    out = tmp_path / "o"
    assert _RECORD_FLOW(TASK_ID, out, harness.deps(), startzustand=zustand) == 2
    assert harness.sandbox.started == []
    assert not out.exists()


class _FlowSpy:
    """Ersetzt `record_flow` in der CLI; merkt sich die Argumente, startet nichts."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, Path, str | None]] = []

    def __call__(
        self, task_id: str, out: Path, deps: RecordDeps, startzustand: str | None = None
    ) -> int:
        self.calls.append((task_id, out, startzustand))
        return 0


class _NoDockerSandbox:
    """Ersetzt `DockerRecordingSandbox` in der CLI; schlägt bei jeder Nutzung fehl."""

    def __init__(self, **_kwargs: object) -> None:
        pass

    def start(self, task_id: str, startzustand: str | None = None) -> str:
        raise AssertionError("kein Container im Test")

    def stop_recording(self) -> tuple[str, dict[str, bytes]]:
        raise AssertionError("kein Container im Test")

    def close(self) -> None:
        pass


@pytest.fixture
def flow_spy(monkeypatch: pytest.MonkeyPatch) -> _FlowSpy:
    spy = _FlowSpy()
    monkeypatch.chdir(REPO)
    monkeypatch.setattr("click_agent.cli.record_flow", spy)
    monkeypatch.setattr("click_agent.cli.DockerRecordingSandbox", _NoDockerSandbox)
    return spy


def _cli_code(argv: list[str]) -> int:
    try:
        return main(argv)
    except SystemExit as stop:  # argparse beendet bei ungültigen Argumenten mit SystemExit(2)
        return int(stop.code or 0)


@pytest.mark.parametrize("zustand", STARTZUSTAENDE)
def test_cli_record_passes_state_to_record_flow(
    tmp_path: Path, flow_spy: _FlowSpy, zustand: str
) -> None:
    out = tmp_path / "o"
    argv = ["record", "--task", TASK_ID, "--startzustand", zustand, "--out", str(out)]
    assert _cli_code(argv) == 0
    assert flow_spy.calls == [(TASK_ID, out, zustand)]


def test_cli_record_without_state_passes_none(tmp_path: Path, flow_spy: _FlowSpy) -> None:
    out = tmp_path / "o"
    assert _cli_code(["record", "--task", TASK_ID, "--out", str(out)]) == 0
    assert flow_spy.calls == [(TASK_ID, out, None)]


@pytest.mark.parametrize("zustand", UNGUELTIGE_ZUSTAENDE)
def test_cli_record_with_unknown_state_exits_2_before_any_container(
    tmp_path: Path, flow_spy: _FlowSpy, zustand: str
) -> None:
    out = tmp_path / "o"
    argv = ["record", "--task", TASK_ID, "--startzustand", zustand, "--out", str(out)]
    assert _cli_code(argv) == 2
    assert flow_spy.calls == []
    assert not out.exists()


def test_cli_record_states_match_generator_states() -> None:
    generator = importlib.import_module("click_agent.generator")
    assert tuple(generator.STARTZUSTAENDE) == STARTZUSTAENDE
