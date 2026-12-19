"""Startzustand im Startskript und im Image (docs/SPEC-GNUCASH.md, Abschnitt 13).

`sandbox/gnucash/start.sh <aufgaben-id> [startzustand]` und das Dockerfile laufen nur im
Container. Geprüft wird deshalb (a) statisch der Text der Dateien und (b), wo ohne GnuCash möglich,
das Verhalten mit bash und Ersatzprogrammen im PATH: Ein ungültiger Startzustand bricht mit Exit 2
ab, bevor irgendein Programm gestartet oder eine Datei angelegt wird.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

SANDBOX = Path(__file__).resolve().parents[2] / "sandbox"
START = SANDBOX / "gnucash" / "start.sh"
DOCKERFILE = SANDBOX / "Dockerfile"
ZUSTAENDE = ("aufgeklappt", "kasse-offen", "fremdes-konto")
BASH = shutil.which("bash")

# Programme, die start.sh aufruft bzw. aufrufen könnte; die Ersatzprogramme protokollieren nur.
FAKES = ("mkdir", "cp", "rm", "gnucash", "xdotool", "sleep", "python3", "touch", "ln", "mv")


def _script() -> str:
    return START.read_text(encoding="utf-8")


def _code_lines() -> list[str]:
    """Skriptzeilen ohne Kommentare und Leerzeilen."""
    return [
        line.strip()
        for line in _script().splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


# --- statisch: start.sh --------------------------------------------------------------------------


def test_start_script_names_all_three_states() -> None:
    code = "\n".join(_code_lines())
    for zustand in ZUSTAENDE:
        assert zustand in code, zustand


def test_start_script_sets_gnc_data_home_to_a_fixed_absolute_directory() -> None:
    zuweisungen = [
        line for line in _code_lines() if re.search(r"\bGNC_DATA_HOME=", line) is not None
    ]
    assert zuweisungen, "GNC_DATA_HOME wird nicht gesetzt"
    for line in zuweisungen:
        wert = line.split("GNC_DATA_HOME=", 1)[1].split()[0].strip("\"'")
        assert wert.startswith("/"), line
        assert "$" not in wert, line  # fest, nicht aus Argumenten abgeleitet
    assert any("export" in line for line in _code_lines() if "GNC_DATA_HOME" in line)


def test_start_script_creates_books_directory() -> None:
    assert any(
        line.startswith("mkdir") and "books" in line and "GNC_DATA_HOME" in line
        for line in _code_lines()
    )


def test_start_script_removes_old_gcm_files_of_the_book_including_numbered_ones() -> None:
    """Alte `.gcm` des Buchs (auch `<id>.gnucash_2.gcm` usw.) werden gelöscht."""
    loeschen = [line for line in _code_lines() if line.startswith("rm") and ".gcm" in line]
    assert loeschen, "keine rm-Zeile für .gcm-Dateien"
    assert any(
        "books/" in line and "$id.gnucash" in line.replace("${id}", "$id") and "*" in line
        for line in loeschen
    ), loeschen


def test_start_script_calls_make_gcm_with_system_python_and_book_specific_target() -> None:
    aufrufe = [line for line in _code_lines() if "make_gcm.py" in line]
    assert len(aufrufe) == 1, aufrufe
    aufruf = aufrufe[0].replace("${", "$").replace("}", "")
    assert re.search(r"/usr/bin/python3\s+/opt/gnucash/make_gcm\.py\b", aufruf), aufruf
    assert '"$file"' in aufruf, aufruf
    assert '"$GNC_DATA_HOME/books/$id.gnucash.gcm"' in aufruf, aufruf


def test_start_script_creates_gcm_before_starting_gnucash() -> None:
    code = _code_lines()
    gcm = next(i for i, line in enumerate(code) if "make_gcm.py" in line)
    start = next(i for i, line in enumerate(code) if line.startswith("exec gnucash"))
    assert gcm < start


def test_start_script_still_execs_gnucash_with_the_book_file() -> None:
    assert 'exec gnucash "$file"' in _code_lines()


# --- statisch: Dockerfile ------------------------------------------------------------------------


def test_dockerfile_installs_make_gcm_into_opt_gnucash() -> None:
    text = DOCKERFILE.read_text(encoding="utf-8")
    assert "make_gcm.py" in text
    assert "/opt/gnucash/make_gcm.py" in text
    assert not re.search(r"rm\s+(-\w+\s+)*/opt/gnucash/make_gcm\.py", text)


def test_dockerfile_disables_since_last_run_dialog() -> None:
    text = DOCKERFILE.read_text(encoding="utf-8")
    assert "[org.gnucash.GnuCash.dialogs.sxs.since-last-run]" in text
    assert "show-at-file-open=false" in text
    assert "show-notify-window-at-file-open=false" in text


def test_dockerfile_keeps_tip_of_the_day_disabled() -> None:
    text = DOCKERFILE.read_text(encoding="utf-8")
    assert "[org.gnucash.GnuCash.dialogs.totd]" in text
    assert "show-at-startup=false" in text


# --- Verhalten mit bash und Ersatzprogrammen -----------------------------------------------------


@pytest.fixture
def fakebin(tmp_path: Path) -> tuple[Path, Path]:
    """Verzeichnis mit protokollierenden Ersatzprogrammen; liefert (Verzeichnis, Protokoll)."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "aufrufe.log"
    log.touch()
    for name in FAKES:
        fake = bindir / name
        fake.write_text(
            f'#!/bin/sh\necho "{name} $*" >> "$FAKE_LOG"\nexit 0\n', encoding="utf-8", newline="\n"
        )
        fake.chmod(0o755)
    return bindir, log


def _run_start(fakebin: tuple[Path, Path], *args: str) -> subprocess.CompletedProcess[str]:
    assert BASH is not None
    bindir, log = fakebin
    env = dict(os.environ)
    env["PATH"] = f"{bindir}{os.pathsep}{env.get('PATH', '')}"
    env["FAKE_LOG"] = str(log)
    return subprocess.run(  # noqa: S603 (fester Interpreter, Argumente aus dem Test)
        [BASH, START.as_posix(), *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
        check=False,
    )


needs_bash = pytest.mark.skipif(BASH is None, reason="bash nicht vorhanden")


@needs_bash
@pytest.mark.parametrize(
    "zustand", ["zugeklappt", "Aufgeklappt", "kasse_offen", "aufgeklappt;rm", "1"]
)
def test_invalid_state_exits_2_before_anything_runs(
    fakebin: tuple[Path, Path], zustand: str
) -> None:
    result = _run_start(fakebin, "gnucash-porto-nutzer", zustand)
    assert result.returncode == 2, (result.returncode, result.stderr)
    assert result.stderr.strip()
    _, log = fakebin
    assert log.read_text(encoding="utf-8") == ""


@needs_bash
def test_invalid_id_still_exits_2_before_anything_runs(fakebin: tuple[Path, Path]) -> None:
    result = _run_start(fakebin, "Ungueltig/../x", "aufgeklappt")
    assert result.returncode == 2
    _, log = fakebin
    assert log.read_text(encoding="utf-8") == ""
