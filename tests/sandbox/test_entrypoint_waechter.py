"""Treffer-Wächter im Container über `CLICK_AGENT_WAECHTER` (Auftrag „Treffer-Wächter“, Teil 3).

Festgelegt: `sandbox/entrypoint.sh` hängt bei normalen Läufen `--waechter` an den run-Aufruf,
wenn `CLICK_AGENT_WAECHTER` genau `1` ist; sonst nicht. Kombinierbar mit `CLICK_AGENT_TRACE` und
`CLICK_AGENT_MODEL`. Der ui-Modus bleibt unberührt.

Kein Docker: wie `test_entrypoint_model.py` läuft das Skript mit bash gegen Stub-Programme; der
`python`-Stub schreibt die Argumente von `python -m click_agent ...` in eine Datei.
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
CONTROLLED = ("CLICK_AGENT_MODEL", "CLICK_AGENT_TRACE", "CLICK_AGENT_WAECHTER")


def find_bash() -> str | None:
    if sys.platform == "win32":
        candidate = Path("C:/Program Files/Git/bin/bash.exe")
        return str(candidate) if candidate.is_file() else None
    return shutil.which("bash")


BASH = find_bash()
pytestmark = pytest.mark.skipif(BASH is None, reason="bash nicht verfügbar")


def posix(path: Path) -> str:
    text = path.resolve().as_posix()
    if sys.platform == "win32" and len(text) > 1 and text[1] == ":":
        return f"/{text[0].lower()}{text[2:]}"
    return text


def run_entrypoint(
    tmp_path: Path,
    task: str,
    waechter: str | None,
    trace: str | None = None,
    model: str | None = None,
) -> tuple[int, list[str], str]:
    """Gibt Rückgabecode, Argumente des `python -m`-Aufrufs und den OUT-Pfad (bash-Sicht) zurück."""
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

    env = {k: v for k, v in os.environ.items() if k not in CONTROLLED}
    env["PATH"] = f"{posix(stubs)}:/usr/bin:/bin"
    env["ARGS_LOG"] = posix(log)
    if waechter is not None:
        env["CLICK_AGENT_WAECHTER"] = waechter
    if trace is not None:
        env["CLICK_AGENT_TRACE"] = trace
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
    return completed.returncode, args, posix(out)


RUN_PREFIX = ["-m", "click_agent", "run", "/app/sandbox/tasks/gnucash-porto.json"]


def test_waechter_variable_one_adds_waechter_flag(tmp_path: Path) -> None:
    rc, args, out = run_entrypoint(tmp_path, "gnucash-porto", "1")
    assert rc == 0
    assert args[:4] == RUN_PREFIX
    assert args.count("--waechter") == 1
    assert args[args.index("--out") + 1] == out


def test_waechter_flag_has_no_value_attached(tmp_path: Path) -> None:
    """`--waechter` ist ein Schalter: das nächste Argument (falls vorhanden) ist eine Option."""
    rc, args, _ = run_entrypoint(tmp_path, "gnucash-porto", "1")
    assert rc == 0
    position = args.index("--waechter")
    assert position + 1 == len(args) or args[position + 1].startswith("--")


def test_waechter_and_trace_and_model_are_combined(tmp_path: Path) -> None:
    rc, args, out = run_entrypoint(tmp_path, "gnucash-porto", "1", trace="1", model="gui-owl")
    assert rc == 0
    assert args[:4] == RUN_PREFIX
    assert args.count("--waechter") == 1
    assert args[args.index("--trace") + 1] == f"{out}/trace"
    assert args[args.index("--model") + 1] == "gui-owl"


def test_trace_without_waechter_adds_no_waechter_flag(tmp_path: Path) -> None:
    rc, args, out = run_entrypoint(tmp_path, "gnucash-porto", None, trace="1")
    assert rc == 0
    assert "--waechter" not in args
    assert args[args.index("--trace") + 1] == f"{out}/trace"


def test_without_waechter_variable_no_waechter_flag(tmp_path: Path) -> None:
    rc, args, _ = run_entrypoint(tmp_path, "gnucash-porto", None)
    assert rc == 0
    assert args[:3] == ["-m", "click_agent", "run"]
    assert "--waechter" not in args


@pytest.mark.parametrize("value", ["", "0", "true", "yes", " 1", "1 ", "11"])
def test_other_values_mean_no_waechter_flag(tmp_path: Path, value: str) -> None:
    rc, args, _ = run_entrypoint(tmp_path, "gnucash-porto", value)
    assert rc == 0
    assert args[:3] == ["-m", "click_agent", "run"]
    assert "--waechter" not in args


def test_ui_mode_ignores_waechter_variable(tmp_path: Path) -> None:
    rc, args, _ = run_entrypoint(tmp_path, "ui", "1")
    assert rc == 0
    assert args[:3] == ["-m", "click_agent", "ui"]
    assert "--waechter" not in args
