"""Tests für den Start von `.claude/hooks/guard.py` (Fehler vor `main()`).

Spezifikation (Hauptagent, 2026-12-07, ergänzt docs/HARNESS-REGELN.md):
1. `MIN_PYTHON == (3, 12)`; `python_too_old(version)` gibt `None` zurück, wenn
   `version >= (3, 12)`, sonst eine Meldung mit „3.12“ und der gefundenen Version.
2. Beim Start (als Skript und beim Import) mit zu altem Python: Meldung auf stderr, Exit 2.
3. Fehlt ein Import (z. B. die Nachbarmodule `shell_analysis`, `shell_parser`): stderr
   beginnt mit „Guard:“ und nennt das fehlende Modul, Exit 2, keine Ausgabe auf stdout.
4. Der Hook bleibt in `.claude/settings.json` fail closed registriert (`onFailure: block`).

Exit 2 ist für Claude-Code-Hooks „blockieren“: Ein kaputter Guard darf nie erlauben.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import cast

import guard
import pytest
from hypothesis import given
from hypothesis import strategies as st

REPO = Path(__file__).resolve().parents[2]
HOOKS_DIR = REPO / ".claude" / "hooks"
GUARD_SCRIPT = HOOKS_DIR / "guard.py"
SETTINGS = REPO / ".claude" / "settings.json"
NEIGHBOURS = ("shell_analysis", "shell_parser")

PythonTooOld = Callable[[tuple[int, ...]], str | None]


def python_too_old_func() -> PythonTooOld:
    """Typisierter Zugriff auf die neue Funktion, solange guard.py sie noch nicht hat.

    Fehlt sie, scheitert der Test mit einer klaren Meldung statt mit einem Importfehler,
    der die ganze Datei (und mypy) rot machen würde.
    """
    func: object = getattr(guard, "python_too_old", None)
    assert callable(func), "guard.python_too_old fehlt (Spezifikation Punkt 1)"
    return cast(PythonTooOld, func)  # Signatur laut Spezifikation


def version_text(version: tuple[int, ...]) -> str:
    return f"{version[0]}.{version[1]}"


def hook_stdin(project: Path) -> str:
    payload: dict[str, object] = {
        "session_id": "test",
        "cwd": str(project),
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": "echo hallo"},
    }
    return json.dumps(payload)


def clean_env(project: Path) -> dict[str, str]:
    """Umgebung ohne PYTHONPATH, damit die Nachbarmodule nicht von dort kommen."""
    env = {k: v for k, v in os.environ.items() if k not in {"PYTHONPATH", "CLAUDE_PROJECT_DIR"}}
    env["CLAUDE_PROJECT_DIR"] = str(project)
    return env


def run_python(args: list[str], *, stdin: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603  # sys.executable mit festen Argumenten
        [sys.executable, *args],
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=clean_env(cwd),
        cwd=cwd,
        timeout=60,
        check=False,
    )


# --- Unit: python_too_old -------------------------------------------------------------


def test_min_python_is_3_12() -> None:
    assert getattr(guard, "MIN_PYTHON", None) == (3, 12)


@pytest.mark.parametrize("version", [(3, 12), (3, 12, 0), (3, 13, 1), (4, 0)])
def test_supported_python_versions_are_accepted(version: tuple[int, ...]) -> None:
    assert python_too_old_func()(version) is None


@pytest.mark.parametrize("version", [(3, 11), (3, 10), (3, 11, 9), (2, 7)])
def test_too_old_python_message_names_minimum_and_found_version(
    version: tuple[int, ...],
) -> None:
    message = python_too_old_func()(version)

    assert message is not None
    assert "3.12" in message
    assert version_text(version) in message


version_tuples = st.tuples(st.integers(0, 20), st.integers(0, 40)) | st.tuples(
    st.integers(0, 20), st.integers(0, 40), st.integers(0, 40)
)


@given(version=version_tuples)
def test_python_too_old_matches_tuple_comparison(version: tuple[int, ...]) -> None:
    message = python_too_old_func()(version)

    if version >= (3, 12):
        assert message is None
    else:
        assert message is not None
        assert "3.12" in message
        assert version_text(version) in message


# --- Integration: fehlende Nachbarmodule ----------------------------------------------


@pytest.mark.parametrize("missing", NEIGHBOURS)
def test_missing_neighbour_module_blocks_with_guard_message(tmp_path: Path, missing: str) -> None:
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    shutil.copy2(GUARD_SCRIPT, hooks / "guard.py")
    for name in NEIGHBOURS:
        if name != missing:
            shutil.copy2(HOOKS_DIR / f"{name}.py", hooks / f"{name}.py")

    result = run_python([str(hooks / "guard.py")], stdin=hook_stdin(tmp_path), cwd=tmp_path)

    assert result.returncode == 2, result.stderr
    assert result.stderr.startswith("Guard:"), result.stderr
    assert missing in result.stderr
    assert "Traceback" not in result.stderr
    assert result.stdout == ""


# --- Integration: zu altes Python (simuliert über ein Starter-Skript) -----------------

STARTER = """\
import runpy
import sys

hooks_dir, fake, mode = sys.argv[1], sys.argv[2], sys.argv[3]
if fake != "echt":
    major, minor = (int(part) for part in fake.split("."))
    sys.version_info = (major, minor, 0, "final", 0)
sys.path.insert(0, hooks_dir)
sys.argv = [hooks_dir + "/guard.py"]
if mode == "skript":
    runpy.run_path(hooks_dir + "/guard.py", run_name="__main__")
else:
    import guard  # noqa: F401
"""


def run_starter(tmp_path: Path, fake: str, mode: str) -> subprocess.CompletedProcess[str]:
    starter = tmp_path / "starter.py"
    starter.write_text(STARTER, encoding="utf-8")
    return run_python(
        [str(starter), str(HOOKS_DIR), fake, mode], stdin=hook_stdin(tmp_path), cwd=tmp_path
    )


def test_starter_with_real_version_runs_guard_normally(tmp_path: Path) -> None:
    """Kontrolle: Das Starter-Skript selbst verfälscht den normalen Lauf nicht."""
    result = run_starter(tmp_path, "echt", "skript")

    assert result.returncode == 0, result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize("mode", ["skript", "import"])
@pytest.mark.parametrize("fake", ["3.10", "3.11"])
def test_too_old_python_blocks_start_with_message(tmp_path: Path, fake: str, mode: str) -> None:
    result = run_starter(tmp_path, fake, mode)

    assert result.returncode == 2, result.stderr
    assert "3.12" in result.stderr
    assert fake in result.stderr
    assert "Traceback" not in result.stderr
    assert result.stdout == ""


# --- Regression: Registrierung in .claude/settings.json -------------------------------


def test_settings_register_guard_fail_closed_for_all_mutating_tools() -> None:
    settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
    entries = settings["hooks"]["PreToolUse"]
    guard_hooks = [
        (entry, hook)
        for entry in entries
        for hook in entry["hooks"]
        if any(str(arg).endswith("/.claude/hooks/guard.py") for arg in hook.get("args", []))
    ]

    assert len(guard_hooks) == 1
    entry, hook = guard_hooks[0]
    assert hook["type"] == "command"
    assert hook["onFailure"] == "block"
    assert "guard.py" not in hook["command"]  # exec form: Pfad steht in args
    matcher = set(entry["matcher"].split("|"))
    assert {"Bash", "PowerShell", "Edit", "Write", "NotebookEdit"} <= matcher
