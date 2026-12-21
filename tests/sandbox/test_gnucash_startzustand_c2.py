"""Neue Startzustände (Messung C2) im Startskript `sandbox/gnucash/start.sh` und Abgrenzung zum
Aufnahmemodus (docs/SPEC-GNUCASH.md, Abschnitt 13; Auftrag Messung C2 vom 2026-12-21).

- `start.sh <id> <zustand>` akzeptiert `bank-offen`, `zwei-register`, `kasse-journal`,
  `teilweise-aufgeklappt` (zusätzlich zu den alten drei); Unbekanntes bleibt Exit 2.
- Der Aufnahmemodus (`entrypoint.sh record`) und `click-agent record --startzustand` akzeptieren
  die neuen Zustände NICHT: sie dürfen nie in Trainingsdaten landen.

Verhalten mit bash und protokollierenden Ersatzprogrammen wie in `test_gnucash_startzustand.py`.
Im Test fehlt `/usr/bin/python3` bzw. `/opt/gnucash/make_gcm.py`, deshalb endet ein gültiger Aufruf
mit einem umgebungsabhängigen Fehler (Exit 127 oder 2); entscheidend ist, dass die Prüfung des
Startzustands bestanden wird (keine Meldung „Ungueltiger Startzustand“, das Skript kopiert danach
das Buch und bereitet den UI-Zustand vor).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from click_agent import cli

SANDBOX = Path(__file__).resolve().parents[2] / "sandbox"
START = SANDBOX / "gnucash" / "start.sh"
ENTRYPOINT = SANDBOX / "entrypoint.sh"
ALTE = ("aufgeklappt", "kasse-offen", "fremdes-konto")
NEUE = ("bank-offen", "zwei-register", "kasse-journal", "teilweise-aufgeklappt")
BASH = shutil.which("bash")
FAKES = ("mkdir", "cp", "rm", "gnucash", "xdotool", "sleep", "python3", "touch", "ln", "mv")

needs_bash = pytest.mark.skipif(BASH is None, reason="bash nicht vorhanden")


def _code(text: str) -> str:
    return "\n".join(
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    )


# --- statisch ------------------------------------------------------------------------------------
def test_start_script_names_all_four_new_states() -> None:
    code = _code(START.read_text(encoding="utf-8"))
    for zustand in NEUE:
        assert zustand in code, zustand


def test_record_mode_does_not_accept_new_states() -> None:
    text = ENTRYPOINT.read_text(encoding="utf-8")
    match = re.search(r"^record_mode\(\) \{\n(.*?)^\}", text, re.MULTILINE | re.DOTALL)
    assert match is not None, "Funktion record_mode nicht gefunden"
    code = _code(match.group(1))
    for zustand in NEUE:
        assert zustand not in code, zustand


# --- Verhalten mit bash und Ersatzprogrammen -----------------------------------------------------
@pytest.fixture
def fakebin(tmp_path: Path) -> tuple[Path, Path]:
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


@needs_bash
@pytest.mark.parametrize("zustand", [*ALTE, *NEUE])
def test_valid_state_passes_validation(fakebin: tuple[Path, Path], zustand: str) -> None:
    """Die Prüfung des Startzustands wird bestanden: keine Ablehnung, das Skript arbeitet weiter.

    Der Exit-Code taugt nicht als Kriterium: start.sh ruft danach `/usr/bin/python3` mit absolutem
    Pfad auf (nicht per PATH ersetzbar). Je nach Umgebung fehlt der Interpreter (Exit 127) oder das
    Skript `/opt/gnucash/make_gcm.py` (Python: Exit 2). Geprüft wird deshalb, dass die Schritte
    nach der Prüfung (Buch kopieren, UI-Zustand vorbereiten) über die Ersatzprogramme liefen.
    """
    result = _run_start(fakebin, "gnucash-porto-nutzer", zustand)
    assert "Ungueltig" not in result.stderr, result.stderr
    _, log = fakebin
    aufrufe = log.read_text(encoding="utf-8").splitlines()
    buch = "/out/gnucash/gnucash-porto-nutzer.gnucash"
    assert f"cp /opt/gnucash/mandant.gnucash {buch}" in aufrufe, (aufrufe, result.stderr)
    assert "mkdir -p /tmp/gnc-data/books" in aufrufe, (aufrufe, result.stderr)


@needs_bash
@pytest.mark.parametrize(
    "zustand", ["bank_offen", "Bank-offen", "zwei-register;rm", "teilweise", "kasse-journal2"]
)
def test_near_miss_of_new_state_exits_2_before_anything_runs(
    fakebin: tuple[Path, Path], zustand: str
) -> None:
    result = _run_start(fakebin, "gnucash-porto-nutzer", zustand)
    assert result.returncode == 2, (result.returncode, result.stderr)
    assert result.stderr.strip()
    _, log = fakebin
    assert log.read_text(encoding="utf-8") == ""


# --- CLI record: neue Zustände nie im Training ---------------------------------------------------
@pytest.mark.parametrize("zustand", NEUE)
def test_cli_record_rejects_new_states(
    tmp_path: Path, zustand: str, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["record", "--task", "gnucash-porto-nutzer", "--out", str(tmp_path / "o")]
    with pytest.raises(SystemExit) as stop:
        cli.main([*argv, "--startzustand", zustand])
    assert stop.value.code == 2
    assert capsys.readouterr().err.strip()
    assert not (tmp_path / "o").exists()
