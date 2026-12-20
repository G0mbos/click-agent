"""Aufnahmemodus mit Startzustand im Container (docs/SPEC-TRAININGSDATEN.md, Abschnitt 3, Block
„Startzustand bei der Aufnahme (2026-12-20)“).

Festgelegt: `entrypoint.sh record <id> [<zustand>]` prüft den optionalen Zustand gegen
`aufgeklappt`, `kasse-offen`, `fremdes-konto`. Gültig → der launch-Befehl der Aufgabe bekommt den
Zustand als letztes Argument; ungültig → Exit 2, bevor x11vnc, Recorder oder das Programm starten.
Ohne Zustand bleibt der launch-Befehl unverändert.

Kein Docker: wie `test_entrypoint_ohne_plan.py` läuft eine Kopie des Skripts mit bash gegen
protokollierende Ersatzprogramme. In der Kopie zeigen `/app/sandbox/` und `OUT` in den tmp-Ordner;
der launch-Befehl der Test-Aufgabe ist ein Skript, das seine Argumente protokolliert. Xvfb startet
vor dem Aufnahmemodus, ist hier aber nur ein Ersatzprogramm.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
ENTRYPOINT = REPO / "sandbox" / "entrypoint.sh"
ZUSTAENDE = ("aufgeklappt", "kasse-offen", "fremdes-konto")
TASK_ID = "rec-test"

# Ersatzprogramme, die nur ihren Aufruf protokollieren.
STUBS = ("Xvfb", "xdpyinfo", "openbox", "ffmpeg", "x11vnc", "python3", "import", "xdotool")
STUB_LOG = '#!/usr/bin/env bash\necho "$(basename "$0") $*" >> "$STARTS_LOG"\nexit 0\n'
# `python`: JSON-Auswertung des launch-Befehls an das echte Python (ohne \r), der Recorder-Server
# wartet kurz auf den Start des Programms und endet dann; alles andere endet sofort.
STUB_PYTHON = (
    "#!/usr/bin/env bash\n"
    'echo "python $*" >> "$STARTS_LOG"\n'
    'case "${2:-}" in *json.load*) "$REAL_PYTHON" "$@" | tr -d \'\\r\'; '
    'exit "${PIPESTATUS[0]}";; esac\n'
    'case "${1:-}" in *record_server.py)\n'
    '  for _ in $(seq 1 50); do [ -s "$LAUNCH_LOG" ] && break; sleep 0.1; done;;\n'
    "esac\n"
    "exit 0\n"
)
STUB_LAUNCH = '#!/usr/bin/env bash\nprintf \'%s\\n\' "$@" > "$LAUNCH_LOG"\nexit 0\n'


def find_bash() -> str | None:
    if sys.platform == "win32":
        candidate = Path("C:/Program Files/Git/bin/bash.exe")
        return str(candidate) if candidate.is_file() else None
    return shutil.which("bash")


BASH = find_bash()
needs_bash = pytest.mark.skipif(BASH is None, reason="bash nicht verfügbar")


def posix(path: Path) -> str:
    text = path.resolve().as_posix()
    if sys.platform == "win32" and len(text) > 1 and text[1] == ":":
        return f"/{text[0].lower()}{text[2:]}"
    return text


def mixed(path: Path) -> str:
    """Pfad, den bash (auch Git Bash) und das native Python gleichermaßen verstehen."""
    return path.resolve().as_posix()


def _record_mode_text() -> str:
    text = ENTRYPOINT.read_text(encoding="utf-8")
    match = re.search(r"^record_mode\(\) \{\n(.*?)^\}", text, re.MULTILINE | re.DOTALL)
    assert match is not None, "Funktion record_mode nicht gefunden"
    return match.group(1)


def _code(text: str) -> str:
    return "\n".join(
        line for line in text.splitlines() if line.strip() and not line.strip().startswith("#")
    )


# --- statisch ------------------------------------------------------------------------------------


def test_record_mode_names_all_three_states() -> None:
    code = _code(_record_mode_text())
    for zustand in ZUSTAENDE:
        assert zustand in code, zustand


# --- Verhalten mit bash und Ersatzprogrammen -----------------------------------------------------


def run_record(tmp_path: Path, *args: str) -> tuple[int, str, list[str] | None]:
    """Rückgabecode, Protokoll der gestarteten Programme, launch-Argumente (oder None)."""
    assert BASH is not None
    out = tmp_path / "out"
    out.mkdir()
    app = tmp_path / "app" / "sandbox"
    (app / "tasks").mkdir(parents=True)
    (app / "tools").mkdir()
    stubs = tmp_path / "bin"
    stubs.mkdir()
    for name in STUBS:
        (stubs / name).write_bytes(STUB_LOG.encode())
    (stubs / "python").write_bytes(STUB_PYTHON.encode())
    launch = tmp_path / "start.sh"
    launch.write_bytes(STUB_LAUNCH.encode())
    for stub in [*stubs.iterdir(), launch]:
        stub.chmod(0o755)
    task = {"launch": [mixed(launch), TASK_ID]}
    (app / "tasks" / f"{TASK_ID}.json").write_text(json.dumps(task), encoding="utf-8")

    script = ENTRYPOINT.read_bytes()
    script = script.replace(b"\nOUT=/out\n", f"\nOUT={mixed(out)}\n".encode())
    script = script.replace(b"/usr/bin/python3 ", b"python3 ")
    script = script.replace(b"/app/sandbox/", f"{mixed(app)}/".encode())
    assert f"OUT={mixed(out)}".encode() in script, "Zeile OUT=/out nicht gefunden"
    copy = tmp_path / "entrypoint.sh"
    copy.write_bytes(script)

    starts = tmp_path / "starts.log"
    starts.touch()
    launch_log = tmp_path / "launch.log"
    env = dict(os.environ)
    env["PATH"] = f"{posix(stubs)}:/usr/bin:/bin"
    env["STARTS_LOG"] = mixed(starts)
    env["LAUNCH_LOG"] = mixed(launch_log)
    env["REAL_PYTHON"] = mixed(Path(sys.executable))
    completed = subprocess.run(  # noqa: S603  (fester Aufruf, keine Shell)
        [BASH, posix(copy), "record", *args],
        env=env,
        capture_output=True,
        timeout=60,
        check=False,
    )
    launched = launch_log.read_text(encoding="utf-8").splitlines() if launch_log.exists() else None
    return completed.returncode, starts.read_text(encoding="utf-8"), launched


@needs_bash
def test_record_without_state_launches_task_unchanged(tmp_path: Path) -> None:
    rc, starts, launched = run_record(tmp_path, TASK_ID)
    assert rc == 0, starts
    assert launched == [TASK_ID]
    assert "record_server.py" in starts


@needs_bash
@pytest.mark.parametrize("zustand", ZUSTAENDE)
def test_record_with_state_appends_it_to_launch(tmp_path: Path, zustand: str) -> None:
    rc, starts, launched = run_record(tmp_path, TASK_ID, zustand)
    assert rc == 0, starts
    assert launched == [TASK_ID, zustand]


@needs_bash
@pytest.mark.parametrize(
    "zustand", ["zugeklappt", "Aufgeklappt", "kasse_offen", "aufgeklappt;rm", "../x", " "]
)
def test_record_with_invalid_state_exits_2_before_recorder_or_program(
    tmp_path: Path, zustand: str
) -> None:
    rc, starts, launched = run_record(tmp_path, TASK_ID, zustand)
    assert rc == 2, starts
    assert launched is None
    assert "x11vnc" not in starts
    assert "record_server.py" not in starts
    assert "record_input.py" not in starts
