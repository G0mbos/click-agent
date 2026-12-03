"""Tests für `scripts/check_doc_refs.py` (Regel R1, Spezifikation: docs/HARNESS-REGELN.md).

Projektwurzel: `--root <pfad>`, ohne Argument das aktuelle Arbeitsverzeichnis (siehe Docstring
des Skripts). Fehler werden als `datei:zeile: meldung` mit Datei relativ zur Wurzel erwartet.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest
from check_doc_refs import main

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_doc_refs.py"


def write(root: Path, relative: str, content: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """Gültiges Mini-Projekt ohne Fehler."""
    write(
        tmp_path,
        "CLAUDE.md",
        "# Projekt\n"
        "Siehe [Regeln](docs/regeln.md) und [Ordner](docs/).\n"
        "Abschnitt: [Teil](docs/regeln.md#abschnitt-2).\n"
        "Extern: [Doku](https://example.com/x.md), [alt](http://example.com/y.md).\n"
        "Kontakt: [Mail](mailto:team@example.com) oder team@example.com.\n"
        "Sprung: [oben](#projekt).\n"
        "@docs/regeln.md\n",
    )
    write(
        tmp_path,
        "docs/regeln.md",
        "# Regeln\nZurück zur [Übersicht](../CLAUDE.md). Daneben: [B](sub/b.md).\n@sub/b.md\n",
    )
    write(tmp_path, "docs/sub/b.md", "# B\nHoch: [Regeln](../regeln.md)\n")
    write(tmp_path, ".claude/rules/code.md", "# Code\nSiehe [Regeln](../../docs/regeln.md).\n")
    return tmp_path


def run_check(root: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    code = main(["--root", str(root)])
    captured = capsys.readouterr()
    return code, captured.out + captured.err


def error_lines(output: str) -> list[str]:
    return [line for line in output.splitlines() if re.match(r"^\S.*:\d+: \S", line)]


def test_valid_project_passes(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, output = run_check(project, capsys)
    assert code == 0, output


def test_broken_link_in_claude_md_reports_file_and_line(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(project, "CLAUDE.md", "# P\n\nSiehe [weg](docs/fehlt.md).\n")

    code, output = run_check(project, capsys)

    assert code == 1
    assert "CLAUDE.md:3:" in output


def test_link_is_resolved_relative_to_its_file(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # regeln.md liegt in docs/, nicht in docs/sub/: relativ zu docs/sub/b.md existiert es nicht.
    write(project, "docs/sub/b.md", "# B\nFalsch: [Regeln](regeln.md)\n")

    code, output = run_check(project, capsys)

    assert code == 1
    assert "docs/sub/b.md:2:" in output


def test_broken_link_with_anchor_is_reported(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(project, "docs/neu.md", "[x](fehlt.md#abschnitt)\n")

    code, output = run_check(project, capsys)

    assert code == 1
    assert "docs/neu.md:1:" in output


def test_broken_link_in_claude_rules_is_reported(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(project, ".claude/rules/sub/x.md", "# X\n[weg](../nichts.md)\n")

    code, output = run_check(project, capsys)

    assert code == 1
    assert ".claude/rules/sub/x.md:2:" in output


def test_external_and_anchor_only_links_are_ignored(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(
        project,
        "docs/extern.md",
        "[a](https://example.com/fehlt.md) [b](http://example.com/fehlt.md)\n"
        "[c](mailto:niemand@example.com) [d](#nur-anker)\n",
    )

    code, output = run_check(project, capsys)

    assert code == 0, output


def test_missing_at_import_is_reported(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(project, "CLAUDE.md", "# P\nImport:\n@docs/fehlt.md\n")

    code, output = run_check(project, capsys)

    assert code == 1
    assert "CLAUDE.md:3:" in output


def test_at_import_is_resolved_relative_to_its_file(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(project, "docs/imp.md", "@sub/b.md\n@../CLAUDE.md\n@b.md\n")

    code, output = run_check(project, capsys)

    assert code == 1
    assert "docs/imp.md:3:" in output
    assert "docs/imp.md:1:" not in output
    assert "docs/imp.md:2:" not in output


def test_at_in_code_spans_blocks_and_emails_is_ignored(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(
        project,
        "docs/code.md",
        "Inline `@docs/fehlt.md` ist Code.\n"
        "Mail an jemand@example.com oder team@firma.de.\n"
        "Erwähnung von @developer und @verifier.\n"
        "```\n"
        "@docs/auch-fehlt.md\n"
        "```\n"
        "~~~text\n"
        "@noch/einer.md\n"
        "~~~\n",
    )

    code, output = run_check(project, capsys)

    assert code == 0, output


def test_missing_claude_md_is_an_error(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (project / "CLAUDE.md").unlink()

    code, output = run_check(project, capsys)

    assert code == 1
    assert "CLAUDE.md" in output


def test_links_in_code_spans_and_blocks_are_ignored(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(
        project,
        "docs/beispiel.md",
        "So sieht ein Link aus: `[x](fehlt.md)`.\n"
        "```markdown\n"
        "[y](auch-fehlt.md)\n"
        "![z](bild-fehlt.png)\n"
        "```\n",
    )

    code, output = run_check(project, capsys)

    assert code == 0, output


def test_broken_image_is_reported(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(project, "docs/bild.md", "# Bild\n![Diagramm](img/fehlt.png)\n")

    code, output = run_check(project, capsys)

    assert code == 1
    assert "docs/bild.md:2:" in output


def test_existing_image_passes(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (project / "docs" / "img").mkdir()
    (project / "docs" / "img" / "da.png").write_bytes(b"\x89PNG")
    write(project, "docs/bild.md", "![Diagramm](img/da.png)\n")

    code, output = run_check(project, capsys)

    assert code == 0, output


def test_link_title_is_stripped(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(project, "docs/titel.md", "[a](regeln.md \"Die Regeln\") [b](sub/b.md 'B')\n")

    code, output = run_check(project, capsys)

    assert code == 0, output


def test_broken_link_with_title_is_reported(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(project, "docs/titel.md", '[a](fehlt.md "Titel")\n')

    code, output = run_check(project, capsys)

    assert code == 1
    assert "docs/titel.md:1:" in output


def test_percent_encoded_link_is_decoded(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(project, "docs/mit leerzeichen.md", "# Leer\n")
    write(project, "docs/kodiert.md", "[a](mit%20leerzeichen.md)\n")

    code, output = run_check(project, capsys)

    assert code == 0, output


def test_claude_md_with_200_lines_passes(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(project, "CLAUDE.md", "".join(f"Zeile {i}\n" for i in range(1, 201)))

    code, output = run_check(project, capsys)

    assert code == 0, output


def test_claude_md_with_201_lines_fails(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(project, "CLAUDE.md", "".join(f"Zeile {i}\n" for i in range(1, 202)))

    code, output = run_check(project, capsys)

    assert code == 1
    assert "CLAUDE.md" in output


def test_all_errors_are_reported_not_only_the_first(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(
        project,
        "CLAUDE.md",
        "[a](fehlt-1.md)\n[b](fehlt-2.md)\n@docs/fehlt-3.md\n"
        + "".join(f"Zeile {i}\n" for i in range(4, 210)),
    )
    write(project, "docs/x.md", "ok\n[c](fehlt-4.md)\n")

    code, output = run_check(project, capsys)

    assert code == 1
    for location in ("CLAUDE.md:1:", "CLAUDE.md:2:", "CLAUDE.md:3:", "docs/x.md:2:"):
        assert location in output
    assert len(error_lines(output)) >= 5


def test_without_arguments_the_working_directory_is_the_root(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(project, "docs/x.md", "[c](fehlt.md)\n")

    result = subprocess.run(  # noqa: S603  # sys.executable mit festem Skriptpfad
        [sys.executable, str(SCRIPT)],
        cwd=project,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=60,
    )

    assert result.returncode == 1
    assert "docs/x.md:1:" in result.stdout + result.stderr


def test_without_arguments_valid_project_passes(project: Path) -> None:
    result = subprocess.run(  # noqa: S603  # sys.executable mit festem Skriptpfad
        [sys.executable, str(SCRIPT)],
        cwd=project,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=60,
    )

    assert result.returncode == 0, result.stdout + result.stderr
