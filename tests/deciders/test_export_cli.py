"""CLI `trainingsdaten exportieren` (docs/SPEC-TRAININGSDATEN.md, 6).

Exit 0 bei Erfolg (auch mit verworfenen Läufen) und Zusammenfassung; Exit 2 bei `ExportError`
(Rückgabewert von `main`, wie beim Generator) oder bei ungültigen Argumenten (argparse).
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest
from export_fixtures import (
    Dirs,
    make_dirs,
    read_train,
    standard_steps,
    write_plan,
    write_run,
    write_task,
)

from click_agent import cli


def _args(dirs: Dirs) -> list[str]:
    return [
        "trainingsdaten",
        "exportieren",
        "--laeufe",
        str(dirs.laeufe),
        "--aufgaben",
        str(dirs.aufgaben),
        "--plaene",
        str(dirs.plaene),
        "--out",
        str(dirs.out),
    ]


def _one_used_two_dropped(tmp_path: Path) -> Dirs:
    dirs = make_dirs(tmp_path)
    write_plan(dirs.plaene)
    write_task(dirs.aufgaben, "gut")
    write_run(dirs.laeufe, "gut", standard_steps())
    write_task(dirs.aufgaben, "ziel-falsch", goal="Ein anderes Ziel.")
    write_run(dirs.laeufe, "ziel-falsch", standard_steps())
    write_run(dirs.laeufe, "ohne-aufgabe", standard_steps())
    return dirs


def test_cli_exports_and_prints_summary(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    dirs = _one_used_two_dropped(tmp_path)
    assert cli.main(_args(dirs)) == 0
    output = capsys.readouterr().out.lower()
    assert re.search(r"\b1\b[^\n]*verwendet|verwendet\D*\b1\b", output), output
    assert re.search(r"\b2\b[^\n]*verworfen|verworfen\D*\b2\b", output), output
    assert re.search(r"\b7\b[^\n]*beispiele|beispiele\D*\b7\b", output), output
    assert len(read_train(dirs.out)) == 7
    assert (dirs.out / "bericht.json").is_file()


def test_cli_non_empty_out_returns_2_and_reports_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dirs = _one_used_two_dropped(tmp_path)
    dirs.out.mkdir()
    (dirs.out / "alt.txt").write_text("bleibt", encoding="utf-8")
    assert cli.main(_args(dirs)) == 2
    assert capsys.readouterr().err.strip()
    assert [p.name for p in dirs.out.iterdir()] == ["alt.txt"]


def test_cli_missing_runs_folder_returns_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dirs = _one_used_two_dropped(tmp_path)
    dirs.laeufe = tmp_path / "fehlt"
    assert cli.main(_args(dirs)) == 2
    assert capsys.readouterr().err.strip()


@pytest.mark.parametrize("missing", ["--laeufe", "--aufgaben", "--plaene", "--out"])
def test_cli_missing_argument_exits_2(
    tmp_path: Path, missing: str, capsys: pytest.CaptureFixture[str]
) -> None:
    dirs = make_dirs(tmp_path)
    args = _args(dirs)
    index = args.index(missing)
    del args[index : index + 2]
    with pytest.raises(SystemExit) as exit_info:
        cli.main(args)
    assert exit_info.value.code == 2
    assert missing in capsys.readouterr().err


def test_cli_as_module_exits_0(tmp_path: Path) -> None:
    dirs = _one_used_two_dropped(tmp_path)
    result = subprocess.run(  # noqa: S603  (fester Aufruf des eigenen Moduls)
        [sys.executable, "-m", "click_agent", *_args(dirs)],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert (dirs.out / "train.jsonl").is_file()
