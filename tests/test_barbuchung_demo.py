"""Vollautomatischer Ablauf `scripts/barbuchung_demo.sh` (Auftrag vom 2026-12-21).

Aufruf: `scripts/barbuchung_demo.sh [--modell owl-ft|sonnet] [--seed N] [--out DIR] [--image NAME]`
(Defaults: owl-ft, 1, out/demo, click-agent-sandbox).
1. Aufgabe erzeugen mit `uv run python -m click_agent trainingsdaten erzeugen ... --split messung-a
   --anzahl 1 --seed <seed> --out <out>`.
2. `docker run --rm -i [--env-file .env] -e CLICK_AGENT_OHNE_PLAN=1 -e CLICK_AGENT_TRACE=1
   <Modell-Variablen> -v <abs out>/run:/out -v <abs out>/tasks:/app/sandbox/tasks:ro
   -v <abs out>/plans:/app/sandbox/plans:ro <image> <aufgaben-id>`; Ausgabe nach
   `<out>/run/stdout.txt`, Exit-Code nach `<out>/run/exit.txt`; `MSYS_NO_PATHCONV=1` für docker.
3. Zusammenfassung auf stdout (ID, Modell, Exit-Code, Video `<out>/run/<id>.mp4`, Ereignisdatei);
   das Skript endet mit dem Exit-Code des Containers.
Fehler (unbekannte Option, unbekanntes Modell, Seed keine nichtnegative Ganzzahl, Out nicht leer)
→ Exit 2 mit Meldung auf stderr, ohne uv oder docker aufzurufen. `--help` → Usage, Exit 0.

Entscheidung (Test-Writer): Das Skript arbeitet relativ zum **aktuellen Verzeichnis** (relative
Pfade, `.env`, Default-Out). Der Test ruft es über den absoluten Pfad im Repo mit
`cwd=tmp_path` auf.
Unter Windows muss der Host-Teil der Mounts ein Laufwerkspfad sein (`C:/...`), weil
`MSYS_NO_PATHCONV=1` die Umwandlung durch Git Bash abschaltet; unter Linux ein absoluter Pfad.

`uv` und `docker` sind Ersatzskripte vorne im PATH: Sie protokollieren ihre Argumente (eine Zeile
je Argument), `uv` legt die erwarteten Dateien an, `docker` schreibt Text auf stdout/stderr und
endet mit dem vorgegebenen Exit-Code. Kein echter Docker- oder Modell-Aufruf.
"""

from __future__ import annotations

import itertools
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "barbuchung_demo.sh"
TASK_ID = "bb-messung-a-0001"
GIT_BASH = Path("C:/Program Files/Git/bin/bash.exe")
CYGPATH = Path("C:/Program Files/Git/usr/bin/cygpath.exe")


def _find_bash() -> str | None:
    if shutil.which("bash") is None:
        return None
    if sys.platform == "win32":  # nicht die WSL-bash aus System32
        return str(GIT_BASH) if GIT_BASH.is_file() else None
    return shutil.which("bash")


BASH = _find_bash()
pytestmark = pytest.mark.skipif(BASH is None, reason="bash (Git Bash) nicht vorhanden")

FAKE_UV = """#!/bin/sh
printf '%s\\n' "$@" > "$FAKE_DIR/uv.args"
if [ "${FAKE_UV_EXIT:-0}" != 0 ]; then echo "uv-fehler" >&2; exit "$FAKE_UV_EXIT"; fi
out=""
prev=""
for a in "$@"; do
  if [ "$prev" = "--out" ]; then out="$a"; fi
  prev="$a"
done
mkdir -p "$out/tasks" "$out/plans"
echo '{}' > "$out/tasks/bb-messung-a-0001.json"
echo 'plans: {}' > "$out/plans/barbuchung-nutzer.yaml"
echo '{"id": "bb-messung-a-0001"}' > "$out/werte.jsonl"
exit 0
"""

FAKE_DOCKER = """#!/bin/sh
printf '%s\\n' "$@" > "$FAKE_DIR/docker.args"
printf '%s' "${MSYS_NO_PATHCONV:-}" > "$FAKE_DIR/docker.msys"
echo "CONTAINER-STDOUT-4711"
echo "CONTAINER-STDERR-0815" >&2
exit "${FAKE_DOCKER_EXIT:-0}"
"""


@dataclass(frozen=True)
class Lauf:
    code: int
    stdout: str
    stderr: str
    cwd: Path
    fakes: Path

    def args(self, programm: str) -> list[str] | None:
        datei = self.fakes / f"{programm}.args"
        if not datei.exists():
            return None
        return datei.read_text(encoding="utf-8").splitlines()

    def docker(self) -> list[str]:
        args = self.args("docker")
        assert args is not None, "docker wurde nicht aufgerufen"
        return args

    def uv(self) -> list[str]:
        args = self.args("uv")
        assert args is not None, "uv wurde nicht aufgerufen"
        return args


def _run(
    tmp_path: Path,
    *args: str,
    docker_exit: int = 0,
    uv_exit: int = 0,
    env_file: bool = False,
) -> Lauf:
    assert BASH is not None
    cwd = tmp_path / "work"
    cwd.mkdir(exist_ok=True)
    fakes = tmp_path / "fakes"
    fakes.mkdir(exist_ok=True)
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    for name, text in (("uv", FAKE_UV), ("docker", FAKE_DOCKER)):
        stub = bindir / name
        stub.write_text(text, encoding="utf-8", newline="\n")
        stub.chmod(0o755)
    if env_file:
        (cwd / ".env").write_text("DUMMY_NICHT_GEHEIM=1\n", encoding="utf-8")
    env = dict(os.environ)
    env["PATH"] = f"{bindir}{os.pathsep}{env.get('PATH', '')}"
    env["FAKE_DIR"] = fakes.as_posix()
    env["FAKE_DOCKER_EXIT"] = str(docker_exit)
    env["FAKE_UV_EXIT"] = str(uv_exit)
    env.pop("MSYS_NO_PATHCONV", None)
    result = subprocess.run(  # noqa: S603 (fester Interpreter, Argumente aus dem Test)
        [BASH, SCRIPT.as_posix(), *args],
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=120,
        check=False,
    )
    return Lauf(result.returncode, result.stdout, result.stderr, cwd, fakes)


def _host(value: str, cwd: Path) -> Path:
    """Pfad aus einem Argument des Skripts als aufgelöster Host-Pfad (auch Git-Bash-Form)."""
    if sys.platform == "win32" and value.startswith("/") and CYGPATH.is_file():
        value = subprocess.run(  # noqa: S603 (festes Programm aus Git for Windows)
            [str(CYGPATH), "-m", value], capture_output=True, text=True, check=True, timeout=30
        ).stdout.strip()
    path = Path(value)
    return (path if path.is_absolute() else cwd / path).resolve()


def _env_pairs(args: list[str]) -> dict[str, str]:
    """Alle `-e NAME=WERT` des docker-Aufrufs."""
    paare: dict[str, str] = {}
    for flag, wert in itertools.pairwise(args):
        if flag == "-e":
            name, _, inhalt = wert.partition("=")
            paare[name] = inhalt
    return paare


def _mounts(args: list[str]) -> list[str]:
    return [wert for flag, wert in itertools.pairwise(args) if flag == "-v"]


def _mount_host(args: list[str], suffix: str) -> str:
    treffer = [m for m in _mounts(args) if m.endswith(suffix)]
    assert len(treffer) == 1, (suffix, _mounts(args))
    return treffer[0][: -len(suffix)]


def _assert_absolute_host(host: str) -> None:
    if sys.platform == "win32":
        assert re.match(r"^[A-Za-z]:[/\\]", host), f"kein Laufwerkspfad für Docker: {host}"
    else:
        assert host.startswith("/"), host


def _uv_value(args: list[str], option: str) -> str:
    assert option in args, (option, args)
    return args[args.index(option) + 1]


# --- Schritt 1: Aufgabe erzeugen -----------------------------------------------------------------
def test_uv_generates_one_messung_a_task_with_defaults(tmp_path: Path) -> None:
    lauf = _run(tmp_path)
    assert lauf.code == 0, lauf.stderr
    args = lauf.uv()
    assert args[:6] == ["run", "python", "-m", "click_agent", "trainingsdaten", "erzeugen"]
    assert _uv_value(args, "--aufgabe") == "sandbox/tasks/gnucash-porto-nutzer.json"
    assert _uv_value(args, "--auftraege") == "sandbox/plans/vorlagen/barbuchung-auftraege.yaml"
    assert _uv_value(args, "--konten") == "sandbox/plans/vorlagen/barbuchung-konten.csv"
    assert _uv_value(args, "--split") == "messung-a"
    assert _uv_value(args, "--anzahl") == "1"
    assert _uv_value(args, "--seed") == "1"
    assert _host(_uv_value(args, "--out"), lauf.cwd) == (lauf.cwd / "out" / "demo").resolve()
    assert len(args) == 6 + 2 * 7


def test_seed_and_out_options_are_passed_to_uv(tmp_path: Path) -> None:
    lauf = _run(tmp_path, "--seed", "42", "--out", "ergebnis/x")
    assert lauf.code == 0, lauf.stderr
    args = lauf.uv()
    assert _uv_value(args, "--seed") == "42"
    assert _host(_uv_value(args, "--out"), lauf.cwd) == (lauf.cwd / "ergebnis" / "x").resolve()


def test_seed_zero_is_valid(tmp_path: Path) -> None:
    lauf = _run(tmp_path, "--seed", "0")
    assert lauf.code == 0, lauf.stderr
    assert _uv_value(lauf.uv(), "--seed") == "0"


def test_absolute_out_directory_is_used(tmp_path: Path) -> None:
    ziel = tmp_path / "absolut" / "demo"
    lauf = _run(tmp_path, "--out", ziel.as_posix())
    assert lauf.code == 0, lauf.stderr
    assert _host(_uv_value(lauf.uv(), "--out"), lauf.cwd) == ziel.resolve()
    assert (ziel / "run" / "exit.txt").is_file()


def test_failing_generation_stops_before_docker(tmp_path: Path) -> None:
    lauf = _run(tmp_path, uv_exit=1)
    assert lauf.code != 0
    assert lauf.args("docker") is None


# --- Schritt 2: Container ------------------------------------------------------------------------
def test_docker_run_basics_image_and_task_id_with_defaults(tmp_path: Path) -> None:
    lauf = _run(tmp_path)
    assert lauf.code == 0, lauf.stderr
    args = lauf.docker()
    assert args[0] == "run"
    assert "--rm" in args
    assert "-i" in args
    assert args[-2:] == ["click-agent-sandbox", TASK_ID]


def test_image_option_replaces_the_image(tmp_path: Path) -> None:
    lauf = _run(tmp_path, "--image", "mein-image:test")
    assert lauf.code == 0, lauf.stderr
    assert lauf.docker()[-2:] == ["mein-image:test", TASK_ID]


def test_owl_ft_is_default_and_sets_gui_owl_variables(tmp_path: Path) -> None:
    lauf = _run(tmp_path)
    assert lauf.code == 0, lauf.stderr
    env = _env_pairs(lauf.docker())
    assert env["CLICK_AGENT_OHNE_PLAN"] == "1"
    assert env["CLICK_AGENT_TRACE"] == "1"
    assert env["CLICK_AGENT_MODEL"] == "gui-owl"
    assert env["GUI_OWL_MODEL"] == "owl-ft"


def test_explicit_owl_ft_equals_default(tmp_path: Path) -> None:
    lauf = _run(tmp_path, "--modell", "owl-ft")
    assert lauf.code == 0, lauf.stderr
    env = _env_pairs(lauf.docker())
    assert env["CLICK_AGENT_MODEL"] == "gui-owl"
    assert env["GUI_OWL_MODEL"] == "owl-ft"


def test_sonnet_sets_claude_model_and_no_gui_owl_model(tmp_path: Path) -> None:
    lauf = _run(tmp_path, "--modell", "sonnet")
    assert lauf.code == 0, lauf.stderr
    env = _env_pairs(lauf.docker())
    assert env["CLICK_AGENT_MODEL"] == "claude-sonnet-5-5"
    assert "GUI_OWL_MODEL" not in env
    assert env["CLICK_AGENT_OHNE_PLAN"] == "1"
    assert env["CLICK_AGENT_TRACE"] == "1"


def test_docker_mounts_run_tasks_and_plans_of_the_out_directory(tmp_path: Path) -> None:
    lauf = _run(tmp_path)
    assert lauf.code == 0, lauf.stderr
    args = lauf.docker()
    out = (lauf.cwd / "out" / "demo").resolve()
    erwartet = {
        ":/out": out / "run",
        ":/app/sandbox/tasks:ro": out / "tasks",
        ":/app/sandbox/plans:ro": out / "plans",
    }
    assert len(_mounts(args)) == 3, _mounts(args)
    for suffix, ziel in erwartet.items():
        host = _mount_host(args, suffix)
        _assert_absolute_host(host)
        assert _host(host, lauf.cwd) == ziel, (suffix, host)


def test_docker_options_come_before_the_image(tmp_path: Path) -> None:
    lauf = _run(tmp_path, env_file=True)
    args = lauf.docker()
    image = args.index("click-agent-sandbox")
    for flag in ("-e", "-v", "--env-file", "--rm", "-i"):
        positionen = [i for i, a in enumerate(args) if a == flag]
        assert positionen, flag
        assert max(positionen) < image, flag


def test_env_file_is_passed_when_present(tmp_path: Path) -> None:
    lauf = _run(tmp_path, env_file=True)
    assert lauf.code == 0, lauf.stderr
    args = lauf.docker()
    assert args.count("--env-file") == 1
    wert = args[args.index("--env-file") + 1]
    assert _host(wert, lauf.cwd) == (lauf.cwd / ".env").resolve()


def test_no_env_file_option_without_env_file(tmp_path: Path) -> None:
    lauf = _run(tmp_path)
    assert lauf.code == 0, lauf.stderr
    assert "--env-file" not in lauf.docker()
    assert not any(a.startswith("--env-file") for a in lauf.docker())


def test_env_file_content_is_not_printed(tmp_path: Path) -> None:
    lauf = _run(tmp_path, env_file=True)
    assert "DUMMY_NICHT_GEHEIM" not in lauf.stdout
    assert "DUMMY_NICHT_GEHEIM" not in lauf.stderr
    assert "DUMMY_NICHT_GEHEIM" not in "\n".join(lauf.docker())


def test_docker_runs_with_msys_no_pathconv(tmp_path: Path) -> None:
    lauf = _run(tmp_path)
    assert lauf.code == 0, lauf.stderr
    assert (lauf.fakes / "docker.msys").read_text(encoding="utf-8") == "1"


def test_container_output_goes_to_stdout_txt(tmp_path: Path) -> None:
    lauf = _run(tmp_path)
    assert lauf.code == 0, lauf.stderr
    text = (lauf.cwd / "out" / "demo" / "run" / "stdout.txt").read_text(encoding="utf-8")
    assert "CONTAINER-STDOUT-4711" in text


@pytest.mark.parametrize("code", [0, 1, 3, 42])
def test_container_exit_code_is_written_and_returned(tmp_path: Path, code: int) -> None:
    lauf = _run(tmp_path, docker_exit=code)
    assert lauf.code == code, lauf.stderr
    exit_txt = lauf.cwd / "out" / "demo" / "run" / "exit.txt"
    assert exit_txt.read_text(encoding="utf-8").strip() == str(code)
    assert (lauf.cwd / "out" / "demo" / "run" / "stdout.txt").is_file()


def test_empty_existing_out_directory_is_accepted(tmp_path: Path) -> None:
    (tmp_path / "work" / "out" / "demo").mkdir(parents=True)
    lauf = _run(tmp_path)
    assert lauf.code == 0, lauf.stderr
    assert lauf.args("docker") is not None


# --- Schritt 3: Zusammenfassung ------------------------------------------------------------------
@pytest.mark.parametrize(("modell", "code"), [("owl-ft", 0), ("sonnet", 3)])
def test_summary_names_id_model_exit_code_video_and_events(
    tmp_path: Path, modell: str, code: int
) -> None:
    lauf = _run(tmp_path, "--modell", modell, docker_exit=code)
    assert lauf.code == code, lauf.stderr
    text = lauf.stdout.replace("\\", "/")
    assert TASK_ID in text
    assert modell in text
    assert re.search(rf"(?i)exit\S*\s*\S*\s*{code}\b", text), text
    assert f"run/{TASK_ID}.mp4" in text
    assert re.search(r"(?i)ereignis", text), text


# --- Fehlerfälle: Exit 2, nichts gestartet -------------------------------------------------------
@pytest.mark.parametrize(
    "args",
    [
        ["--modell", "gpt"],
        ["--modell", "Sonnet"],
        ["--modell", ""],
        ["--seed", "-1"],
        ["--seed", "abc"],
        ["--seed", "1.5"],
        ["--seed", ""],
        ["--seed", "1;rm"],
        ["--unbekannt"],
        ["extra-argument"],
        ["--seed"],
        ["--modell"],
        ["--out"],
        ["--image"],
    ],
    ids=[
        "modell-gpt",
        "modell-gross",
        "modell-leer",
        "seed-negativ",
        "seed-text",
        "seed-komma",
        "seed-leer",
        "seed-injection",
        "unbekannte-option",
        "positionsargument",
        "seed-ohne-wert",
        "modell-ohne-wert",
        "out-ohne-wert",
        "image-ohne-wert",
    ],
)
def test_invalid_arguments_exit_2_without_starting_anything(
    tmp_path: Path, args: list[str]
) -> None:
    lauf = _run(tmp_path, *args)
    assert lauf.code == 2, (lauf.code, lauf.stdout, lauf.stderr)
    assert lauf.stderr.strip()
    assert lauf.args("uv") is None
    assert lauf.args("docker") is None
    assert not (lauf.cwd / "out").exists()


def test_non_empty_out_directory_exits_2_and_is_left_unchanged(tmp_path: Path) -> None:
    out = tmp_path / "work" / "out" / "demo"
    out.mkdir(parents=True)
    alt = out / "alt.txt"
    alt.write_text("bleibt", encoding="utf-8")
    lauf = _run(tmp_path)
    assert lauf.code == 2, (lauf.code, lauf.stderr)
    assert lauf.stderr.strip()
    assert lauf.args("uv") is None
    assert lauf.args("docker") is None
    assert sorted(p.name for p in out.iterdir()) == ["alt.txt"]
    assert alt.read_text(encoding="utf-8") == "bleibt"


def test_help_prints_usage_and_starts_nothing(tmp_path: Path) -> None:
    lauf = _run(tmp_path, "--help")
    assert lauf.code == 0, lauf.stderr
    for teil in ("--modell", "--seed", "--out", "--image", "owl-ft", "sonnet"):
        assert teil in lauf.stdout, teil
    assert lauf.args("uv") is None
    assert lauf.args("docker") is None
    assert not (lauf.cwd / "out").exists()


# --- statisch ------------------------------------------------------------------------------------
def test_script_uses_strict_bash_mode() -> None:
    assert SCRIPT.is_file(), "scripts/barbuchung_demo.sh fehlt"
    text = SCRIPT.read_text(encoding="utf-8")
    assert text.startswith("#!")
    assert "bash" in text.splitlines()[0]
    assert re.search(r"^\s*set -euo pipefail\b", text, re.MULTILINE)
    assert "\r" not in text
