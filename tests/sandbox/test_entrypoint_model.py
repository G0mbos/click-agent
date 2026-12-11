"""Modellwahl im Container über `CLICK_AGENT_MODEL` (docs/SPEC-MESSREIHE.md, Abschnitt 2).

Kein Docker: `sandbox/entrypoint.sh` läuft mit bash gegen Stub-Programme (Xvfb, ffmpeg, python ...).
Der `python`-Stub schreibt die Argumente von `python -m click_agent ...` in eine Datei.
Nur `OUT=/out` wird in der Kopie auf ein temporäres Verzeichnis umgebogen.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
ENTRYPOINT = REPO / "sandbox" / "entrypoint.sh"

STUB_OK = "#!/usr/bin/env bash\nexit 0\n"
STUB_PYTHON = (
    "#!/usr/bin/env bash\n"
    'if [ "${1:-}" = "-m" ]; then printf \'%s\\n\' "$@" > "$ARGS_LOG"; fi\n'
    "exit 0\n"
)
STUBS = ("Xvfb", "xdpyinfo", "openbox", "ffmpeg", "x11vnc", "import", "xdotool", "chromium")


def find_bash() -> str | None:
    if sys.platform == "win32":
        # Git Bash; das `bash.exe` in System32 ist WSL und sieht die Windows-Pfade anders.
        candidate = Path("C:/Program Files/Git/bin/bash.exe")
        return str(candidate) if candidate.is_file() else None
    return shutil.which("bash")


BASH = find_bash()
pytestmark = pytest.mark.skipif(BASH is None, reason="bash nicht verfügbar")


def posix(path: Path) -> str:
    """Pfad so, wie bash ihn im PATH versteht (Git Bash: `/c/...`)."""
    text = path.resolve().as_posix()
    if sys.platform == "win32" and len(text) > 1 and text[1] == ":":
        return f"/{text[0].lower()}{text[2:]}"
    return text


def run_entrypoint(tmp_path: Path, task: str, model: str | None) -> tuple[int, list[str]]:
    assert BASH is not None
    out = tmp_path / "out"
    out.mkdir()
    stubs = tmp_path / "bin"
    stubs.mkdir()
    for name in STUBS:
        (stubs / name).write_bytes(STUB_OK.encode())
    (stubs / "python").write_bytes(STUB_PYTHON.encode())
    for stub in stubs.iterdir():
        stub.chmod(0o755)
    script = ENTRYPOINT.read_bytes().replace(b"\nOUT=/out\n", f"\nOUT={posix(out)}\n".encode())
    assert f"OUT={posix(out)}".encode() in script, "Zeile OUT=/out nicht gefunden"
    copy = tmp_path / "entrypoint.sh"
    copy.write_bytes(script)
    log = tmp_path / "args.log"

    env = {k: v for k, v in os.environ.items() if k != "CLICK_AGENT_MODEL"}
    env["PATH"] = f"{posix(stubs)}:/usr/bin:/bin"
    env["ARGS_LOG"] = posix(log)
    if model is not None:
        env["CLICK_AGENT_MODEL"] = model
    completed = subprocess.run(  # noqa: S603  (fester Aufruf, keine Shell)
        [BASH, posix(copy), task],
        env=env,
        capture_output=True,
        timeout=60,
        check=False,
    )
    args = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    return completed.returncode, args


def model_values(args: list[str]) -> list[str]:
    return [args[i + 1] for i, item in enumerate(args[:-1]) if item == "--model"]


def test_model_variable_is_passed_as_model_option(tmp_path: Path) -> None:
    rc, args = run_entrypoint(tmp_path, "gnucash-porto", "gui-owl")
    assert rc == 0
    assert args[:4] == ["-m", "click_agent", "run", "/app/sandbox/tasks/gnucash-porto.json"]
    assert "--out" in args
    assert model_values(args) == ["gui-owl"]


def test_cloud_model_is_passed_unchanged(tmp_path: Path) -> None:
    _, args = run_entrypoint(tmp_path, "gnucash-kunde", "claude-haiku-5-5")
    assert args[3] == "/app/sandbox/tasks/gnucash-kunde.json"
    assert model_values(args) == ["claude-haiku-5-5"]


def test_without_variable_no_model_option(tmp_path: Path) -> None:
    rc, args = run_entrypoint(tmp_path, "gnucash-porto", None)
    assert rc == 0
    assert args[:4] == ["-m", "click_agent", "run", "/app/sandbox/tasks/gnucash-porto.json"]
    assert "--model" not in args


def test_empty_variable_means_no_model_option(tmp_path: Path) -> None:
    rc, args = run_entrypoint(tmp_path, "gnucash-porto", "")
    assert rc == 0
    assert args[:3] == ["-m", "click_agent", "run"]
    assert "--model" not in args


def test_model_value_stays_one_argument(tmp_path: Path) -> None:
    # Kein Word-Splitting: ein Wert mit Leerzeichen darf keine weiteren Optionen einschleusen;
    # die CLI lehnt ihn dann über `choices` ab.
    _, args = run_entrypoint(tmp_path, "gnucash-porto", "gui-owl --out /etc")
    assert model_values(args) == ["gui-owl --out /etc"]
    assert args.count("--out") == 1
