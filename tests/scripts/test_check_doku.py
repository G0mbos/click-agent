"""Tests für `scripts/check_doku.py` (Regel R2, Spezifikation: docs/HARNESS-REGELN.md,
Abschnitt „Spezifikation `scripts/check_doku.py` (R2, 2026-12-08)“).

Geprüft werden das feste Format von `docs/PROTOKOLL.md` und Herkunftsformeln in der
versionierten Doku. Fehler werden als `datei:zeile: meldung` mit Datei relativ zur Wurzel (mit
`/`) erwartet; Exit 1 bei Fehlern, sonst 0.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import io
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

import pytest
from check_doku import main
from hypothesis import given, settings
from hypothesis import strategies as st

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_doku.py"
PROTOKOLL = "docs/PROTOKOLL.md"
DASH = "\u2013"  # Gedankenstrich (U+2013)

HEAD = (
    "# Protokoll: Entscheidungslog\n"
    "\n"
    "> Neueste Einträge stehen oben.\n"
    "\n"
    "**Format:**\n"
    "```\n"
    f"## JJJJ-MM-TT {DASH} Titel\n"
    "**Problem:** …\n"
    "**Gewählt:** … („Entscheidung des Nutzers“ steht hier nur als Beispiel)\n"
    "**Erkenntnis:** im Code-Block egal\n"
    "### auch egal\n"
    "```\n"
    "\n"
    "---\n"
    "\n"
)

ENTRY_A = (
    f"## 2026-12-08 {DASH} GPU-Server verfügbar\n"
    "**Problem:** Meilenstein 3 braucht einen GPU-Server.\n"
    "**Ansätze:** Eigener Server oder Cloud.\n"
    "**Gewählt:** Server des Projektpartners, weil er bereitsteht.\n"
    "**Verworfen:** Cloud, wegen Kosten.\n"
    "**Ergebnis:** 20 GB VRAM.\n"
    "\n"
)

ENTRY_B = (
    f"## 2026-12-07 {DASH} Repo öffentlich\n"
    "**Problem:** Ein externer Prüfer braucht Lesezugriff. Warum? "
    "Bei GitHub Free gibt es keine Rolle Read.\n"
    "**Gewählt:** Repo öffentlich, weil es nichts **Vertrauliches** enthält.\n"
    "- **mutmut:** Listenpunkt mit Fettdruck ist kein Feld.\n"
    "  **Eingerückt:** ist auch kein Feld.\n"
    "Text mit **Fett:** mitten in der Zeile.\n"
    "Der Nutzer bestätigt die Rückfrage.\n"
    "\n"
)

VALID_PROTOKOLL = HEAD + ENTRY_A + ENTRY_B


def write(root: Path, relative: str, content: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def make_project(root: Path) -> None:
    write(root, "CLAUDE.md", "# Projekt\nDer Nutzer entscheidet über Kosten.\n")
    write(root, "README.md", "# Click Agent\nEin Agent für den Nutzer.\n")
    write(root, PROTOKOLL, VALID_PROTOKOLL)
    write(root, "docs/PROJEKT.md", "# Projekt\nZiel und Scope.\n")
    write(root, "docs/sub/y.md", "# Unterordner\nNichts Besonderes.\n")


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """Gültiges Mini-Projekt ohne Fehler."""
    make_project(tmp_path)
    return tmp_path


def run_check(root: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    code = main(["--root", str(root)])
    captured = capsys.readouterr()
    return code, captured.out + captured.err


def error_lines(output: str) -> list[str]:
    return [line for line in output.splitlines() if re.match(r"^\S.*:\d+: \S", line)]


def error_locations(output: str) -> set[str]:
    """Menge der `datei:zeile` aus allen Fehlerzeilen."""
    locations: set[str] = set()
    for line in error_lines(output):
        match = re.match(r"^(.*?:\d+):", line)
        assert match is not None
        locations.add(match.group(1))
    return locations


def protokoll_with(entry: str) -> str:
    """Kopf + gültiger Eintrag A + der zu prüfende Eintrag."""
    return HEAD + ENTRY_A + entry


def line_of(content: str, needle: str) -> int:
    """1-basierte Zeilennummer der ersten Zeile, die `needle` enthält."""
    for number, line in enumerate(content.splitlines(), start=1):
        if needle in line:
            return number
    raise AssertionError(f"{needle!r} nicht gefunden")


def assert_single_error_at(output: str, code: int, relative: str, line: int) -> None:
    assert code == 1, output
    assert f"{relative}:{line}:" in output, output
    assert error_locations(output) == {f"{relative}:{line}"}, output


# ---------------------------------------------------------------------------
# Grundfälle
# ---------------------------------------------------------------------------


def test_valid_project_passes(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, output = run_check(project, capsys)
    assert code == 0, output
    assert error_lines(output) == []


def test_missing_protokoll_is_an_error(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (project / PROTOKOLL).unlink()

    code, output = run_check(project, capsys)

    assert code == 1
    assert "PROTOKOLL.md" in output


def test_protokoll_with_only_head_passes(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(project, PROTOKOLL, HEAD)

    code, output = run_check(project, capsys)

    assert code == 0, output


# ---------------------------------------------------------------------------
# Überschriften der Ebene 2
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "heading",
    [
        "## 2026-12-09 - Bindestrich statt Gedankenstrich",
        "## 2026-12-09 — Geviertstrich statt Gedankenstrich",
        f"## 2026-02-30 {DASH} Ungültiges Datum",
        f"## 2026-13-01 {DASH} Ungültiger Monat",
        f"## 26-12-09 {DASH} Kurzes Jahr",
        f"## 2026-12-9 {DASH} Einstelliger Tag",
        f"## 2026-12-09 {DASH} ",
        f"## 2026-12-09 {DASH}",
        f"## 2026-12-09 {DASH}    ",
        "## Titel ohne Datum",
        f"## 2026-12-09{DASH}Titel ohne Leerzeichen",
    ],
)
def test_malformed_level_two_heading_is_reported(
    project: Path, capsys: pytest.CaptureFixture[str], heading: str
) -> None:
    entry = f"{heading}\n**Problem:** Etwas fehlt.\n**Gewählt:** Etwas tun.\n\n"
    content = protokoll_with(entry)
    write(project, PROTOKOLL, content)

    code, output = run_check(project, capsys)

    assert_single_error_at(output, code, PROTOKOLL, line_of(content, heading.rstrip()))


@pytest.mark.parametrize("level", ["###", "####"])
def test_deeper_heading_inside_entry_is_reported(
    project: Path, capsys: pytest.CaptureFixture[str], level: str
) -> None:
    entry = (
        f"## 2026-12-09 {DASH} Mit Unterabschnitt\n"
        "**Problem:** Etwas fehlt.\n"
        "**Gewählt:** Etwas tun.\n"
        f"{level} Details\n"
        "Mehr Text.\n\n"
    )
    content = protokoll_with(entry)
    write(project, PROTOKOLL, content)

    code, output = run_check(project, capsys)

    assert_single_error_at(output, code, PROTOKOLL, line_of(content, f"{level} Details"))


def test_deeper_heading_in_head_is_allowed(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(project, PROTOKOLL, "# Protokoll\n### Hinweis im Kopf\nText.\n\n" + ENTRY_A)

    code, output = run_check(project, capsys)

    assert code == 0, output


# ---------------------------------------------------------------------------
# Felder
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "field",
    [
        "**Erkenntnis:** Etwas gelernt.",
        "**Gewählt (Nutzer):** Variante A.",
        "**Offen:** Noch zu klären.",
        "**Nächster Schritt:** Weiter.",
        "**Folge:** Etwas passiert.",
        "**problem:** kleingeschrieben.",
        "**Ansatz:** Einzahl.",
    ],
)
def test_unknown_field_name_is_reported(
    project: Path, capsys: pytest.CaptureFixture[str], field: str
) -> None:
    entry = (
        f"## 2026-12-09 {DASH} Unbekanntes Feld\n"
        "**Problem:** Etwas fehlt.\n"
        "**Gewählt:** Etwas tun.\n"
        f"{field}\n\n"
    )
    content = protokoll_with(entry)
    write(project, PROTOKOLL, content)

    code, output = run_check(project, capsys)

    # `Gewählt (Nutzer)` ist zugleich eine Herkunftsformel `(Nutzer` auf derselben Zeile.
    assert code == 1, output
    assert error_locations(output) == {f"{PROTOKOLL}:{line_of(content, field)}"}, output


@pytest.mark.parametrize(
    "line",
    [
        "- **mutmut:** Listenpunkt.",
        "* **mutmut:** Listenpunkt mit Stern.",
        "1. **Schritt:** Nummerierter Listenpunkt.",
        "  **Eingerückt:** kein Feld.",
        "Ein Satz mit **Fett:** mitten im Text.",
        "> **Zitat:** kein Feld.",
    ],
)
def test_bold_text_that_is_not_a_field_is_allowed(
    project: Path, capsys: pytest.CaptureFixture[str], line: str
) -> None:
    entry = (
        f"## 2026-12-09 {DASH} Fettdruck\n"
        "**Problem:** Etwas fehlt.\n"
        "**Gewählt:** Etwas tun.\n"
        f"{line}\n\n"
    )
    write(project, PROTOKOLL, protokoll_with(entry))

    code, output = run_check(project, capsys)

    assert code == 0, output


def test_fields_in_code_block_inside_entry_are_ignored(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    entry = (
        f"## 2026-12-09 {DASH} Beispiel im Code-Block\n"
        "**Problem:** Etwas fehlt.\n"
        "**Gewählt:** Etwas tun.\n"
        "```\n"
        "**Erkenntnis:** im Code-Block\n"
        "**Problem:** doppelt, aber im Code-Block?\n"
        "### Überschrift im Code-Block\n"
        "## 2026-99-99 - kaputt im Code-Block\n"
        "```\n\n"
    )
    write(project, PROTOKOLL, protokoll_with(entry))

    code, output = run_check(project, capsys)

    assert code == 0, output


def test_head_is_not_checked_for_fields(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    head = (
        "# Protokoll\n"
        "**Format:** siehe unten.\n"
        "**Erkenntnis:** im Kopf erlaubt.\n"
        "**Problem:** im Kopf darf das eine Frage sein?\n\n"
    )
    write(project, PROTOKOLL, head + ENTRY_A)

    code, output = run_check(project, capsys)

    assert code == 0, output


@pytest.mark.parametrize("missing", ["Problem", "Gewählt"])
def test_missing_required_field_is_reported(
    project: Path, capsys: pytest.CaptureFixture[str], missing: str
) -> None:
    fields = {"Problem": "**Problem:** Etwas fehlt.\n", "Gewählt": "**Gewählt:** Etwas tun.\n"}
    del fields[missing]
    heading = f"## 2026-12-09 {DASH} Ohne {missing}"
    entry = heading + "\n" + "".join(fields.values()) + "**Verworfen:** Nichts.\n\n"
    content = protokoll_with(entry)
    write(project, PROTOKOLL, content)

    code, output = run_check(project, capsys)

    # Festlegung 2026-12-08: fehlendes Pflichtfeld → Zeile der Überschrift.
    assert_single_error_at(output, code, PROTOKOLL, line_of(content, heading))


@pytest.mark.parametrize("name", ["Problem", "Gewählt", "Ansätze", "Verworfen", "Ergebnis"])
def test_duplicate_field_is_reported(
    project: Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    heading = f"## 2026-12-09 {DASH} Doppelt {name}"
    entry = (
        f"{heading}\n"
        "**Problem:** Etwas fehlt.\n"
        "**Ansätze:** A oder B.\n"
        "**Gewählt:** Etwas tun.\n"
        "**Verworfen:** B.\n"
        "**Ergebnis:** Gut.\n"
        f"**{name}:** Noch einmal.\n\n"
    )
    content = protokoll_with(entry)
    write(project, PROTOKOLL, content)

    code, output = run_check(project, capsys)

    # Festlegung 2026-12-08: doppeltes Feld → Zeile des zweiten Vorkommens.
    assert_single_error_at(output, code, PROTOKOLL, line_of(content, f"**{name}:** Noch einmal."))


def test_entry_with_only_required_fields_passes(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    entry = f"## 2026-12-09 {DASH} Minimal\n**Problem:** Etwas fehlt.\n**Gewählt:** Etwas tun.\n\n"
    write(project, PROTOKOLL, protokoll_with(entry))

    code, output = run_check(project, capsys)

    assert code == 0, output


def test_fields_are_counted_per_entry(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # Zwei Einträge mit je einem Problem: kein Duplikat über Eintragsgrenzen hinweg.
    write(project, PROTOKOLL, HEAD + ENTRY_A + ENTRY_A.replace("2026-12-08", "2026-12-01"))

    code, output = run_check(project, capsys)

    assert code == 0, output


# ---------------------------------------------------------------------------
# Problem ist keine Frage
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "problem",
    [
        "**Problem:** Sollen wir den Server nutzen?",
        "**Problem:** Sollen wir den Server nutzen?   ",
        "**Problem:** Sollen wir den Server nutzen ?",
    ],
)
def test_problem_ending_with_question_mark_is_reported(
    project: Path, capsys: pytest.CaptureFixture[str], problem: str
) -> None:
    entry = f"## 2026-12-09 {DASH} Frage\n{problem}\n**Gewählt:** Etwas tun.\n\n"
    content = protokoll_with(entry)
    write(project, PROTOKOLL, content)

    code, output = run_check(project, capsys)

    assert_single_error_at(output, code, PROTOKOLL, line_of(content, "**Problem:** Sollen"))


def test_multiline_problem_ending_with_question_mark_is_reported(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    entry = (
        f"## 2026-12-09 {DASH} Mehrzeilig\n"
        "**Problem:** Der Server ist knapp.\n"
        "Reicht der Speicher?\n"
        "\n"
        "**Gewählt:** Quantisieren.\n\n"
    )
    content = protokoll_with(entry)
    write(project, PROTOKOLL, content)

    code, output = run_check(project, capsys)

    # Festlegung 2026-12-08: Problem mit `?` am Ende → Zeile des Feldes `Problem`.
    assert_single_error_at(output, code, PROTOKOLL, line_of(content, "**Problem:** Der Server"))


def test_multiline_problem_ending_with_statement_passes(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    entry = (
        f"## 2026-12-09 {DASH} Mehrzeilig ohne Frage\n"
        "**Problem:** Reicht der Speicher?\n"
        "Nein, er ist zu knapp.\n"
        "**Gewählt:** Quantisieren.\n\n"
    )
    write(project, PROTOKOLL, protokoll_with(entry))

    code, output = run_check(project, capsys)

    assert code == 0, output


def test_problem_text_ends_at_blank_line(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # Eine Frage nach der Leerzeile gehört nicht mehr zum Feld Problem.
    entry = (
        f"## 2026-12-09 {DASH} Leerzeile\n"
        "**Problem:** Der Server ist knapp.\n"
        "\n"
        "Bleibt die Frage offen?\n"
        "**Gewählt:** Quantisieren.\n\n"
    )
    write(project, PROTOKOLL, protokoll_with(entry))

    code, output = run_check(project, capsys)

    assert code == 0, output


def test_question_mark_in_other_fields_is_allowed(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    entry = (
        f"## 2026-12-09 {DASH} Frage in anderen Feldern\n"
        "**Problem:** Der Server ist knapp.\n"
        "**Gewählt:** Quantisieren, oder?\n"
        "**Ergebnis:** Reicht das?\n\n"
    )
    write(project, PROTOKOLL, protokoll_with(entry))

    code, output = run_check(project, capsys)

    assert code == 0, output


# ---------------------------------------------------------------------------
# Herkunftsformeln
# ---------------------------------------------------------------------------

ORIGIN_PHRASES = (
    "Entscheidung des Nutzers",
    "Entscheidungen des Nutzers",
    "Vorgabe des Nutzers",
    "Wunsch des Nutzers",
    "Angabe des Nutzers",
    "Wahl des Nutzers",
    "Idee des Nutzers",
    "Vorgabe Nutzer",
    "(Nutzer",
    "Nutzer will",
    "Nutzer wollte",
    "Nutzer möchte",
    "Nutzer wünscht",
)

ORIGIN_FILES = ("CLAUDE.md", "README.md", "docs/x.md", "docs/sub/y.md")


def origin_text(phrase: str) -> str:
    return f"Kein Problem in Zeile 2.\nHier steht etwas: {phrase} und mehr Text.\n"


@pytest.mark.parametrize("relative", ORIGIN_FILES)
@pytest.mark.parametrize("phrase", ORIGIN_PHRASES)
def test_origin_phrase_is_reported_with_line(
    project: Path, capsys: pytest.CaptureFixture[str], phrase: str, relative: str
) -> None:
    write(project, relative, "# Titel\n" + origin_text(phrase))

    code, output = run_check(project, capsys)

    assert_single_error_at(output, code, relative, 3)


@pytest.mark.parametrize("transform", [str.upper, str.lower, str.swapcase])
@pytest.mark.parametrize("phrase", ORIGIN_PHRASES)
def test_origin_phrase_is_case_insensitive(
    project: Path, capsys: pytest.CaptureFixture[str], phrase: str, transform: Callable[[str], str]
) -> None:
    variant = transform(phrase)
    write(project, "docs/x.md", f"# Titel\n{variant}\n")

    code, output = run_check(project, capsys)

    assert_single_error_at(output, code, "docs/x.md", 2)


@pytest.mark.parametrize("phrase", ORIGIN_PHRASES)
def test_origin_phrase_in_protokoll_entry_is_reported(
    project: Path, capsys: pytest.CaptureFixture[str], phrase: str
) -> None:
    entry = (
        f"## 2026-12-09 {DASH} Herkunft\n"
        "**Problem:** Etwas fehlt.\n"
        f"**Gewählt:** Variante A ({phrase}).\n\n"
    )
    content = protokoll_with(entry)
    write(project, PROTOKOLL, content)

    code, output = run_check(project, capsys)

    assert_single_error_at(output, code, PROTOKOLL, line_of(content, "**Gewählt:** Variante A"))


@pytest.mark.parametrize("phrase", ORIGIN_PHRASES)
def test_origin_phrase_in_protokoll_head_is_reported(
    project: Path, capsys: pytest.CaptureFixture[str], phrase: str
) -> None:
    content = f"# Protokoll\n\nHinweis: {phrase} gilt.\n\n" + ENTRY_A
    write(project, PROTOKOLL, content)

    code, output = run_check(project, capsys)

    assert_single_error_at(output, code, PROTOKOLL, 3)


@pytest.mark.parametrize("phrase", ORIGIN_PHRASES)
def test_origin_phrase_in_code_span_is_ignored(
    project: Path, capsys: pytest.CaptureFixture[str], phrase: str
) -> None:
    write(project, "docs/x.md", f"# Titel\nDie Formel `{phrase}` ist verboten.\n")

    code, output = run_check(project, capsys)

    assert code == 0, output


@pytest.mark.parametrize("phrase", ORIGIN_PHRASES)
def test_origin_phrase_in_code_block_is_ignored(
    project: Path, capsys: pytest.CaptureFixture[str], phrase: str
) -> None:
    write(project, "CLAUDE.md", f"# Titel\n```\n{phrase}\n```\nDanach normal.\n")

    code, output = run_check(project, capsys)

    assert code == 0, output


def test_code_span_does_not_hide_phrase_outside_it(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(project, "docs/x.md", "# Titel\n`code` und Entscheidung des Nutzers.\n")

    code, output = run_check(project, capsys)

    assert_single_error_at(output, code, "docs/x.md", 2)


def test_line_after_code_block_is_checked_again(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(project, "docs/x.md", "# Titel\n```\nok\n```\nVorgabe des Nutzers.\n")

    code, output = run_check(project, capsys)

    assert_single_error_at(output, code, "docs/x.md", 5)


@pytest.mark.parametrize(
    "text",
    [
        "Der Nutzer entscheidet.",
        "Rückfrage an den Nutzer.",
        "Nutzer, Agent und Sandbox.",
        "Die Nutzeroberfläche zeigt den Bildschirm.",
    ],
)
def test_word_nutzer_alone_is_allowed(
    project: Path, capsys: pytest.CaptureFixture[str], text: str
) -> None:
    write(project, "docs/x.md", f"# Titel\n{text}\n")

    code, output = run_check(project, capsys)

    assert code == 0, output


@pytest.mark.parametrize(
    "relative",
    [
        "sandbox/README.md",
        "sandbox/CLAUDE.md",
        ".claude/rules/a.md",
        ".claude/agents/doku.md",
        "CLAUDE.local.md",
        "src/click_agent/notiz.md",
        "docs/ARBEITSWEISE.html",
        "docs/notiz.txt",
    ],
)
def test_files_outside_the_checked_scope_are_ignored(
    project: Path, capsys: pytest.CaptureFixture[str], relative: str
) -> None:
    write(project, relative, "# Titel\nEntscheidung des Nutzers.\n")

    code, output = run_check(project, capsys)

    assert code == 0, output


# ---------------------------------------------------------------------------
# Mehrere Fehler, Ausgabeformat
# ---------------------------------------------------------------------------


def test_all_errors_are_reported_not_only_the_first(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    entry = (
        "## 2026-12-09 - Bindestrich\n"
        "**Problem:** Etwas fehlt.\n"
        "**Gewählt:** Etwas tun.\n"
        "**Erkenntnis:** Unbekannt.\n\n"
    )
    content = protokoll_with(entry)
    write(project, PROTOKOLL, content)
    write(project, "CLAUDE.md", "# P\nVorgabe des Nutzers.\nNutzer will mehr.\n")
    write(project, "docs/sub/y.md", "ok\nok\n(Nutzer)\n")

    code, output = run_check(project, capsys)

    assert code == 1
    expected = {
        f"{PROTOKOLL}:{line_of(content, '## 2026-12-09 - Bindestrich')}",
        f"{PROTOKOLL}:{line_of(content, '**Erkenntnis:** Unbekannt.')}",
        "CLAUDE.md:2",
        "CLAUDE.md:3",
        "docs/sub/y.md:3",
    }
    assert error_locations(output) == expected, output


def test_error_paths_use_forward_slashes(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(project, "docs/sub/y.md", "Wunsch des Nutzers.\n")

    code, output = run_check(project, capsys)

    assert code == 1
    assert "docs/sub/y.md:1:" in output
    assert "\\" not in "".join(error_lines(output))


def test_error_paths_are_relative_to_root(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(project, "docs/x.md", "Idee des Nutzers.\n")

    code, output = run_check(project, capsys)

    assert code == 1
    assert error_lines(output)
    assert all(line.startswith("docs/x.md:1:") for line in error_lines(output)), output


# ---------------------------------------------------------------------------
# Aufruf ohne Argumente (pre-commit)
# ---------------------------------------------------------------------------


def run_script(cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603  # sys.executable mit festem Skriptpfad
        [sys.executable, str(SCRIPT)],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=60,
    )


def test_without_arguments_valid_project_passes(project: Path) -> None:
    result = run_script(project)

    assert result.returncode == 0, result.stdout + result.stderr


def test_without_arguments_the_working_directory_is_the_root(project: Path) -> None:
    write(project, "docs/x.md", "Erste Zeile.\nWahl des Nutzers.\n")

    result = run_script(project)

    assert result.returncode == 1
    assert "docs/x.md:2:" in result.stdout + result.stderr


# ---------------------------------------------------------------------------
# Property-based
# ---------------------------------------------------------------------------

ALLOWED_FIELDS = ("Problem", "Ansätze", "Gewählt", "Verworfen", "Ergebnis")

# Text ohne Zeilenumbruch, Markdown-Sonderzeichen und Wörter, die Herkunftsformeln bilden.
PLAIN_TEXT = st.text(
    alphabet=st.characters(
        whitelist_categories=("Lu", "Ll", "Nd"), whitelist_characters=" .,;:!-()"
    ),
    min_size=1,
    max_size=60,
).filter(lambda text: "nutzer" not in text.lower() and text.strip() != "")


def check_protokoll(content: str) -> tuple[int, str]:
    """Eigenes Projekt pro Beispiel (Hypothesis verträgt keine function-scoped Fixtures)."""
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        make_project(root)
        write(root, PROTOKOLL, content)
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
            code = main(["--root", str(root)])
        return code, buffer.getvalue()


@settings(max_examples=40, deadline=None)
@given(
    date=st.dates(min_value=dt.date(2000, 1, 1), max_value=dt.date(2099, 12, 31)),
    title=PLAIN_TEXT,
    problem=PLAIN_TEXT.filter(lambda text: not text.rstrip().endswith("?")),
    chosen=PLAIN_TEXT,
)
def test_property_well_formed_entry_passes(
    date: dt.date, title: str, problem: str, chosen: str
) -> None:
    entry = (
        f"## {date.isoformat()} {DASH} {title.strip()}\n"
        f"**Problem:** {problem}\n"
        f"**Gewählt:** {chosen}\n\n"
    )
    code, output = check_protokoll(HEAD + entry)
    assert code == 0, output


@settings(max_examples=40, deadline=None)
@given(problem=PLAIN_TEXT, trailing=st.sampled_from(["", " ", "  "]))
def test_property_problem_ending_with_question_mark_fails(problem: str, trailing: str) -> None:
    entry = (
        f"## 2026-12-09 {DASH} Titel\n**Problem:** {problem}?{trailing}\n**Gewählt:** Etwas.\n\n"
    )
    code, output = check_protokoll(HEAD + entry)
    assert code == 1, output


@settings(max_examples=40, deadline=None)
@given(
    name=st.text(
        alphabet=st.characters(whitelist_categories=("Lu", "Ll"), whitelist_characters=" ()"),
        min_size=1,
        max_size=20,
    ).filter(
        lambda name: (
            name.strip() == name and name not in ALLOWED_FIELDS and "nutzer" not in name.lower()
        )
    )
)
def test_property_any_other_field_name_fails(name: str) -> None:
    entry = (
        f"## 2026-12-09 {DASH} Titel\n"
        "**Problem:** Etwas fehlt.\n"
        "**Gewählt:** Etwas tun.\n"
        f"**{name}:** Text.\n\n"
    )
    code, output = check_protokoll(HEAD + entry)
    assert code == 1, output
