"""Modellwahl in der CLI: `run --model` (docs/SPEC-GUI-OWL-ADAPTER.md, Abschnitt 9).

Fehlt der Key des gewählten Modells, endet `main` mit 2 und nennt die Variable, nie einen Wert.
`--model gui-owl` braucht keinen Anthropic-Key. Kein Programmstart, kein Netz, kein Warten.
"""

from __future__ import annotations

import json
import socket
import subprocess
import time
from pathlib import Path

import pytest

from click_agent import cli
from click_agent.cli import main

GUI_OWL_KEY = "sk-test-GUIOWL-GEHEIM-1234567890"  # gitleaks:allow (Test-Dummy)
ANTHROPIC_KEY = "sk-test-ANTHROPIC-GEHEIM-0987654321"  # gitleaks:allow (Test-Dummy)
NAMES = ("ANTHROPIC_API_KEY", "GUI_OWL_API_KEY", "GUI_OWL_BASE_URL", "OPENAI_API_KEY")


def _task_data() -> dict[str, object]:
    return {
        "task": {
            "id": "editor",
            "goal": "Schreibe Hallo Welt und speichere.",
            "screen": {"width": 1280, "height": 800},
            "allowed_kinds": ["click", "type_text", "key"],
        },
        "goal": {"path": "/out/notiz.txt", "contains": ["Hallo Welt"]},
        "launch": ["mousepad"],
    }


@pytest.fixture
def forbidden(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[str]:
    """Verbietet Programmstart, Netzwerk und Warten; Köder-`.env` im Arbeitsverzeichnis."""
    calls: list[str] = []

    def no_popen(*_args: object, **_kwargs: object) -> None:
        calls.append("Popen")
        raise AssertionError("Programmstart im Fehlerfall")

    def no_connect(*_args: object, **_kwargs: object) -> None:
        calls.append("connect")
        raise AssertionError("Netzwerk im Fehlerfall")

    def no_sleep(_seconds: float) -> None:
        calls.append("sleep")
        raise AssertionError("Warten im Fehlerfall")

    for name in NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(subprocess, "Popen", no_popen)
    monkeypatch.setattr(cli, "Popen", no_popen, raising=False)
    monkeypatch.setattr(socket.socket, "connect", no_connect)
    monkeypatch.setattr(time, "sleep", no_sleep)
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text(
        "GUI_OWL_API_KEY=sk-test-KOEDER-0000000000\nANTHROPIC_API_KEY=sk-test-KOEDER-1111111111\n",
        encoding="utf-8",
    )
    return calls


def _run(tmp_path: Path, *extra: str, task: str | None = None) -> int:
    path = tmp_path / "aufgabe.json"
    path.write_text(task if task is not None else json.dumps(_task_data()), encoding="utf-8")
    return main(["run", str(path), "--out", str(tmp_path / "out"), *extra])


def _output(capsys: pytest.CaptureFixture[str]) -> str:
    captured = capsys.readouterr()
    return captured.out + captured.err


def test_gui_owl_without_its_key_exits_2_naming_variable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    forbidden: list[str],
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", ANTHROPIC_KEY)
    assert _run(tmp_path, "--model", "gui-owl") == 2
    assert forbidden == []
    output = _output(capsys)
    assert "GUI_OWL_API_KEY" in output
    assert "KOEDER" not in output
    assert ANTHROPIC_KEY not in output


def test_gui_owl_with_invalid_key_exits_2_without_leaking_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    forbidden: list[str],
) -> None:
    monkeypatch.setenv("GUI_OWL_API_KEY", "sk-test-GUIOWL-GEHEIM 1234567890")
    assert _run(tmp_path, "--model", "gui-owl") == 2
    assert forbidden == []
    output = _output(capsys)
    assert "GUI_OWL_API_KEY" in output
    assert "GEHEIM" not in output


def test_gui_owl_with_foreign_base_url_exits_2(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    forbidden: list[str],
) -> None:
    monkeypatch.setenv("GUI_OWL_API_KEY", GUI_OWL_KEY)
    monkeypatch.setenv("GUI_OWL_BASE_URL", "https://evil.example/v1")
    assert _run(tmp_path, "--model", "gui-owl") == 2
    assert forbidden == []
    assert GUI_OWL_KEY not in _output(capsys)


def test_gui_owl_does_not_need_anthropic_key(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    forbidden: list[str],
) -> None:
    """Mit GUI-Owl-Key und ohne Anthropic-Key scheitert der Lauf erst an der Aufgabendatei."""
    monkeypatch.setenv("GUI_OWL_API_KEY", GUI_OWL_KEY)
    assert _run(tmp_path, "--model", "gui-owl", task="{ kein json") == 2
    assert forbidden == []
    output = _output(capsys)
    assert output.strip()
    assert "ANTHROPIC_API_KEY" not in output
    assert GUI_OWL_KEY not in output


@pytest.mark.parametrize("model", [None, "claude-haiku-5-5", "claude-sonnet-5-5"])
def test_claude_models_without_anthropic_key_exit_2_naming_variable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    forbidden: list[str],
    model: str | None,
) -> None:
    monkeypatch.setenv("GUI_OWL_API_KEY", GUI_OWL_KEY)
    extra = () if model is None else ("--model", model)
    assert _run(tmp_path, *extra) == 2
    assert forbidden == []
    output = _output(capsys)
    assert "ANTHROPIC_API_KEY" in output
    assert "KOEDER" not in output
    assert GUI_OWL_KEY not in output


@pytest.mark.parametrize("model", ["gpt-5", "GUI-OWL", "claude-opus-5-5", ""])
def test_unknown_model_is_rejected_by_argument_parser(
    tmp_path: Path, forbidden: list[str], model: str
) -> None:
    with pytest.raises(SystemExit) as info:
        _run(tmp_path, "--model", model)
    assert info.value.code == 2
    assert forbidden == []


def test_model_choice_type_lists_exactly_three_models() -> None:
    from typing import get_args

    assert set(get_args(cli.ModelChoice.__value__)) == {
        "claude-haiku-5-5",
        "claude-sonnet-5-5",
        "gui-owl",
    }
