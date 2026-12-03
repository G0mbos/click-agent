"""Tests für `scripts/check_tests_unchanged.py` (Regel T1, Spezifikation: docs/HARNESS-REGELN.md).

Jeder Test legt ein eigenes temporäres Git-Repo an. Das Skript wird aus dem Repo heraus
aufgerufen (Arbeitsverzeichnis = Projektwurzel), wie beim `verifier`.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from check_tests_unchanged import main

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_tests_unchanged.py"
GIT = shutil.which("git")

pytestmark = pytest.mark.skipif(GIT is None, reason="git nicht installiert")


def git(repo: Path, *args: str) -> str:
    assert GIT is not None
    result = subprocess.run(  # noqa: S603  # feste Argumente, kein shell=True
        [GIT, *args], cwd=repo, check=True, capture_output=True, text=True
    )
    return result.stdout.strip()


def write(repo: Path, relative: str, content: str) -> None:
    path = repo / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Git-Repo mit einem Basis-Commit, der zwei Testdateien und eine Code-Datei enthält."""
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    git(tmp_path, "init", "-b", "feat/x")
    git(tmp_path, "config", "user.name", "Test")
    git(tmp_path, "config", "user.email", "test@example.invalid")
    git(tmp_path, "config", "commit.gpgsign", "false")
    git(tmp_path, "config", "core.autocrlf", "false")
    write(tmp_path, "tests/test_a.py", "def test_a() -> None:\n    assert True\n")
    write(tmp_path, "tests/sub/test_b.py", "def test_b() -> None:\n    assert True\n")
    write(tmp_path, "src/pkg/mod.py", "X = 1\n")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-m", "Tests vom test-writer")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def assert_reported(output: str, letter: str, path: str) -> None:
    """Eine Ausgabezeile nennt den Git-Buchstaben (M, D, R) und den Pfad mit `/`."""
    pattern = re.compile(rf"(^|\s){letter}\d*(\s|:).*{re.escape(path)}")
    assert any(pattern.search(line) for line in output.splitlines()), output


def base_commit(repo: Path) -> str:
    return git(repo, "rev-parse", "HEAD")


def run_check(base: str, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    code = main(["--base", base])
    captured = capsys.readouterr()
    return code, captured.out + captured.err


def test_no_changes_passes(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, _ = run_check(base_commit(repo), capsys)
    assert code == 0


def test_changes_outside_tests_pass(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    base = base_commit(repo)
    write(repo, "src/pkg/mod.py", "X = 2\n")
    write(repo, "src/pkg/neu.py", "Y = 1\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-m", "Implementierung")

    code, _ = run_check(base, capsys)

    assert code == 0


def test_new_untracked_test_file_passes(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    base = base_commit(repo)
    write(repo, "tests/test_hilfe.py", "def test_h() -> None:\n    assert True\n")

    code, _ = run_check(base, capsys)

    assert code == 0


def test_new_committed_test_file_passes(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    base = base_commit(repo)
    write(repo, "tests/sub/test_neu.py", "def test_n() -> None:\n    assert True\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-m", "Hilfstest")

    code, _ = run_check(base, capsys)

    assert code == 0


def test_unstaged_modification_fails(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    base = base_commit(repo)
    write(repo, "tests/test_a.py", "def test_a() -> None:\n    assert 1\n")

    code, output = run_check(base, capsys)

    assert code == 1
    assert_reported(output, "M", "tests/test_a.py")


def test_staged_modification_fails(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    base = base_commit(repo)
    write(repo, "tests/sub/test_b.py", "# geändert\n")
    git(repo, "add", "tests/sub/test_b.py")

    code, output = run_check(base, capsys)

    assert code == 1
    assert_reported(output, "M", "tests/sub/test_b.py")


def test_committed_modification_after_base_fails(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base = base_commit(repo)
    write(repo, "tests/test_a.py", "def test_a() -> None:\n    pass\n")
    git(repo, "commit", "-am", "Test aufgeweicht")

    code, output = run_check(base, capsys)

    assert code == 1
    assert_reported(output, "M", "tests/test_a.py")


def test_staged_change_reverted_in_worktree_still_fails(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base = base_commit(repo)
    original = (repo / "tests/test_a.py").read_text(encoding="utf-8")
    write(repo, "tests/test_a.py", "# im Index geändert\n")
    git(repo, "add", "tests/test_a.py")
    write(repo, "tests/test_a.py", original)

    code, output = run_check(base, capsys)

    assert code == 1
    assert_reported(output, "M", "tests/test_a.py")


def test_staged_mode_change_fails(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    base = base_commit(repo)
    git(repo, "update-index", "--chmod=+x", "tests/test_a.py")

    code, output = run_check(base, capsys)

    assert code == 1
    assert_reported(output, "M", "tests/test_a.py")


def test_deleted_test_file_fails(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    base = base_commit(repo)
    (repo / "tests/test_a.py").unlink()

    code, output = run_check(base, capsys)

    assert code == 1
    assert_reported(output, "D", "tests/test_a.py")


def test_staged_deletion_fails(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    base = base_commit(repo)
    git(repo, "rm", "-q", "tests/sub/test_b.py")

    code, output = run_check(base, capsys)

    assert code == 1
    assert_reported(output, "D", "tests/sub/test_b.py")


def test_renamed_test_file_fails(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    base = base_commit(repo)
    git(repo, "mv", "tests/test_a.py", "tests/test_umbenannt.py")

    code, output = run_check(base, capsys)

    assert code == 1
    assert_reported(output, "R", "tests/test_a.py")


def test_all_affected_files_are_listed(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    base = base_commit(repo)
    write(repo, "tests/test_a.py", "# geändert\n")
    (repo / "tests/sub/test_b.py").unlink()

    code, output = run_check(base, capsys)

    assert code == 1
    assert_reported(output, "M", "tests/test_a.py")
    assert_reported(output, "D", "tests/sub/test_b.py")


def test_unknown_commit_exits_with_2(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, output = run_check("0123456789abcdef0123456789abcdef01234567", capsys)
    assert code == 2
    assert output.strip()


def test_garbage_commit_name_exits_with_2(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, output = run_check("gibt-es-nicht", capsys)
    assert code == 2
    assert output.strip()


def test_outside_git_repo_exits_with_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    no_repo = tmp_path / "kein-repo"
    no_repo.mkdir()
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    monkeypatch.chdir(no_repo)

    code, output = run_check("HEAD", capsys)

    assert code == 2
    assert output.strip()


def test_script_entry_point_reports_modification(repo: Path) -> None:
    base = base_commit(repo)
    write(repo, "tests/test_a.py", "# geändert\n")

    result = subprocess.run(  # noqa: S603  # sys.executable mit festem Skriptpfad
        [sys.executable, str(SCRIPT), "--base", base],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )

    assert result.returncode == 1
    assert_reported(result.stdout + result.stderr, "M", "tests/test_a.py")
