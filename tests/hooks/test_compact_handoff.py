"""Tests für `.claude/hooks/compact_handoff.py` (Übergabedatei bei jedem Compact).

Spezifikation: Auftrag des Hauptagenten (2026-12-13), Hook-Schnittstelle laut
code.claude.com/docs/en/hooks (PreCompact, PostCompact, SessionStart).

Kernforderungen:
- ``pre`` liefert eine feste Gliederungsanweisung (≤ 10.000 Zeichen).
- ``post`` schreibt eine neue Übergabedatei unter ``<wurzel>/.claude/handoffs/``
  und überschreibt nie.
- ``start`` verweist nach einem Compact auf die Übergabedatei der Session.
- Fail open: immer Exit 0, Fehler nur auf stderr.
- Kein Pfadausbruch über Branch-Namen oder Session-ID.

Kein Test schreibt in das echte Repo: Alle Wurzeln liegen in ``tmp_path``.
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from pathlib import Path

import compact_handoff as ch
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

REPO_ROOT = Path(__file__).resolve().parents[2]
HOOK_SCRIPT = REPO_ROOT / ".claude" / "hooks" / "compact_handoff.py"
SETTINGS_FILE = REPO_ROOT / ".claude" / "settings.json"

NOW = datetime(2026, 12, 13, 14, 5, 9)
TODAY = NOW.date()
SESSION = "sess-4711-abcdef"
TRANSCRIPT = "transcripts/sitzung.jsonl"
HEADINGS = (
    "Ziel des Nutzers",
    "Aktueller Stand",
    "Entscheidungen des Nutzers",
    "Offene Fragen",
    "Dateien und Commits",
    "Fehler und Irrwege",
    "Nächste Schritte",
)
HINT_PREFIX = "Übergabe dieser Sitzung: "
HINT_SUFFIX = ". Lies sie, bevor du weiterarbeitest."


# --- Hilfen ---------------------------------------------------------------------------


class FakeGit:
    """Fake für den Git-Aufruf: antwortet je nach Unterbefehl, zeichnet Aufrufe auf."""

    def __init__(
        self,
        *,
        branch: str | None = "feat/zielprogramm-gnucash",
        commit: str | None = "6b162e5 Doku: Spezifikation Planer",
        status: str | None = " M docs/PROTOKOLL.md\n?? src/neu.py",
    ) -> None:
        self.branch = branch
        self.commit = commit
        self.status = status
        self.calls: list[list[str]] = []

    def __call__(self, args: Sequence[str]) -> str | None:
        parts = list(args)
        self.calls.append(parts)
        if parts and parts[0] == "git":
            parts = parts[1:]
        if "log" in parts:
            return self.commit
        if "status" in parts:
            return self.status
        return self.branch


def no_git(args: Sequence[str]) -> str | None:
    """Git nicht verfügbar bzw. kein Repo: jeder Aufruf scheitert."""
    return None


def raising_git(args: Sequence[str]) -> str | None:
    raise OSError("git nicht gefunden")


def post_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "session_id": SESSION,
        "transcript_path": TRANSCRIPT,
        "cwd": "/irgendwo/anders",
        "hook_event_name": "PostCompact",
        "trigger": "auto",
        "compact_summary": "Bisher: Tests für den Hook geschrieben.\nNächstes: grün machen.",
    }
    payload.update(overrides)
    return payload


def start_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "session_id": SESSION,
        "transcript_path": TRANSCRIPT,
        "cwd": "/irgendwo/anders",
        "hook_event_name": "SessionStart",
        "source": "compact",
    }
    payload.update(overrides)
    return payload


def handoffs(root: Path) -> Path:
    return root / ".claude" / "handoffs"


def is_inside(path: Path, folder: Path) -> bool:
    return path.resolve().is_relative_to(folder.resolve())


def run_main(
    argv: Sequence[str],
    stdin_text: str,
    root: Path,
    git: ch.GitRunner | None = None,
) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = ch.main(
        argv,
        io.StringIO(stdin_text),
        out,
        err,
        root=root,
        now=lambda: NOW,
        git=git if git is not None else FakeGit(),
    )
    return code, out.getvalue(), err.getvalue()


def accepted_hints(root: Path, path: Path) -> set[str]:
    """Relativer Pfad in POSIX- oder Betriebssystem-Schreibweise (Spezifikation offen)."""
    rel = path.relative_to(root)
    return {f"{HINT_PREFIX}{form}{HINT_SUFFIX}" for form in (rel.as_posix(), str(rel))}


# --- pre: Gliederungsanweisung ---------------------------------------------------------


def test_instructions_demand_all_required_headings() -> None:
    text = ch.instructions()
    for heading in HEADINGS:
        assert heading in text, heading


def test_instructions_fit_the_precompact_limit() -> None:
    text = ch.instructions()
    assert 0 < len(text) <= 10_000


def test_instructions_are_fixed_text() -> None:
    assert ch.instructions() == ch.instructions()


@pytest.mark.parametrize("trigger", ["manual", "auto"])
def test_pre_prints_instructions_regardless_of_trigger(tmp_path: Path, trigger: str) -> None:
    payload = {
        "session_id": SESSION,
        "transcript_path": TRANSCRIPT,
        "cwd": str(tmp_path),
        "hook_event_name": "PreCompact",
        "trigger": trigger,
        "custom_instructions": None,
    }
    code, out, _ = run_main(["pre"], json.dumps(payload), tmp_path)
    assert code == 0
    assert out.strip() == ch.instructions().strip()


def test_pre_does_not_write_a_handoff(tmp_path: Path) -> None:
    payload = {"session_id": SESSION, "hook_event_name": "PreCompact", "trigger": "auto"}
    run_main(["pre"], json.dumps(payload), tmp_path)
    # Seit 2026-12-15 schreibt pre die Markerdatei .letzter-compact.json, aber nie eine Übergabe.
    assert not handoffs(tmp_path).exists() or not list(handoffs(tmp_path).glob("*.md"))


# --- branch_slug ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("branch", "expected"),
    [
        ("feat/zielprogramm-gnucash", "feat-zielprogramm-gnucash"),
        ("Feature/GROSS", "feature-gross"),
        ("feature/ÄÖ_x", "feature-x"),
        ("fix//doppelt__unter", "fix-doppelt-unter"),
        ("../../x", "x"),
        ("a\\b", "a-b"),
        ("-rand-", "rand"),
        ("main", "main"),
        ("v1.2.3", "v1-2-3"),
    ],
)
def test_branch_slug_examples(branch: str, expected: str) -> None:
    assert ch.branch_slug(branch) == expected


@pytest.mark.parametrize("branch", [None, "", "///", "...", "ÄÖÜ", "   "])
def test_branch_slug_without_usable_branch_is_unknown(branch: str | None) -> None:
    assert ch.branch_slug(branch) == "unbekannt"


def test_branch_slug_is_cut_to_60_characters() -> None:
    assert ch.branch_slug("a" * 100) == "a" * 60


def test_branch_slug_cut_does_not_leave_trailing_dash() -> None:
    # Nach dem Kürzen auf 60 stünde ein "-" am Ende; es muss weg.
    assert ch.branch_slug("a" * 59 + "/bbbb") == "a" * 59


SLUG_RE = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


@given(st.none() | st.text())
def test_branch_slug_property_safe_charset_and_length(branch: str | None) -> None:
    slug = ch.branch_slug(branch)
    assert slug
    assert len(slug) <= 60
    assert SLUG_RE.fullmatch(slug), slug


@given(st.none() | st.text())
def test_branch_slug_property_is_idempotent(branch: str | None) -> None:
    slug = ch.branch_slug(branch)
    assert ch.branch_slug(slug) == slug


# --- handoff_path ---------------------------------------------------------------------


def test_handoff_path_uses_date_and_slug(tmp_path: Path) -> None:
    path = ch.handoff_path(tmp_path, date(2026, 1, 5), "feat-x")
    assert path == handoffs(tmp_path) / "2026-01-05-compact-feat-x.md"


def test_handoff_path_adds_suffix_when_file_exists(tmp_path: Path) -> None:
    folder = handoffs(tmp_path)
    folder.mkdir(parents=True)
    (folder / "2026-12-13-compact-main.md").write_text("alt", encoding="utf-8")
    assert ch.handoff_path(tmp_path, TODAY, "main") == folder / "2026-12-13-compact-main-2.md"


def test_handoff_path_counts_up_past_existing_suffixes(tmp_path: Path) -> None:
    folder = handoffs(tmp_path)
    folder.mkdir(parents=True)
    for name in ("2026-12-13-compact-main.md", "2026-12-13-compact-main-2.md"):
        (folder / name).write_text("alt", encoding="utf-8")
    assert ch.handoff_path(tmp_path, TODAY, "main") == folder / "2026-12-13-compact-main-3.md"


def test_handoff_path_ignores_other_dates_and_branches(tmp_path: Path) -> None:
    folder = handoffs(tmp_path)
    folder.mkdir(parents=True)
    (folder / "2026-12-12-compact-main.md").write_text("alt", encoding="utf-8")
    (folder / "2026-12-13-compact-other.md").write_text("alt", encoding="utf-8")
    assert ch.handoff_path(tmp_path, TODAY, "main") == folder / "2026-12-13-compact-main.md"


# --- render_handoff -------------------------------------------------------------------


def render(*, summary: str | None = "Zusammenfassung mit Ümlauten\nzweite Zeile") -> str:
    return ch.render_handoff(
        now=NOW,
        trigger="manual",
        session_id=SESSION,
        branch="feat/zielprogramm-gnucash",
        last_commit="6b162e5 Doku: Spezifikation Planer",
        status=" M docs/PROTOKOLL.md\n?? src/neu.py",
        summary=summary,
    )


def test_render_starts_with_header() -> None:
    assert render().splitlines()[0] == "# Übergabe (automatisch beim Compact)"


def test_render_contains_metadata() -> None:
    text = render()
    for value in (
        "2026-12-13",
        "14:05",
        "manual",
        SESSION,
        "feat/zielprogramm-gnucash",
        "6b162e5 Doku: Spezifikation Planer",
    ):
        assert value in text, value


def test_render_puts_git_status_in_code_block() -> None:
    text = render()
    _, sep, rest = text.partition("## git status --short")
    assert sep
    match = re.search(r"```[^\n]*\n(.*?)```", rest, re.DOTALL)
    assert match is not None
    assert " M docs/PROTOKOLL.md" in match.group(1)
    assert "?? src/neu.py" in match.group(1)


def test_render_has_sections_in_order() -> None:
    text = render()
    header = text.index("# Übergabe (automatisch beim Compact)")
    status = text.index("## git status --short")
    summary = text.index("## Zusammenfassung")
    assert header < status < summary


def test_render_keeps_summary_verbatim_after_heading() -> None:
    summary = "Zeile 1\n\n## Unterüberschrift im Original\n- Punkt `code`\n"
    text = render(summary=summary)
    after = text.split("## Zusammenfassung", 1)[1]
    assert summary.strip() in after


@pytest.mark.parametrize("summary", [None, "", "   \n"])
def test_render_without_summary_shows_note(summary: str | None) -> None:
    after = render(summary=summary).split("## Zusammenfassung", 1)[1]
    assert "(keine Zusammenfassung geliefert)" in after


# --- write_handoff --------------------------------------------------------------------


def test_write_handoff_creates_folder_and_file(tmp_path: Path) -> None:
    path = ch.write_handoff(post_payload(), tmp_path, NOW, FakeGit())
    assert path == handoffs(tmp_path) / "2026-12-13-compact-feat-zielprogramm-gnucash.md"
    assert path.is_file()


def test_write_handoff_content(tmp_path: Path) -> None:
    path = ch.write_handoff(post_payload(trigger="manual"), tmp_path, NOW, FakeGit())
    text = path.read_text(encoding="utf-8")
    assert text.splitlines()[0] == "# Übergabe (automatisch beim Compact)"
    for value in (
        "2026-12-13",
        "manual",
        SESSION,
        "feat/zielprogramm-gnucash",
        "6b162e5 Doku: Spezifikation Planer",
        " M docs/PROTOKOLL.md",
        "## git status --short",
        "## Zusammenfassung",
    ):
        assert value in text, value
    after = text.split("## Zusammenfassung", 1)[1]
    assert "Bisher: Tests für den Hook geschrieben.\nNächstes: grün machen." in after


def test_write_handoff_is_utf8(tmp_path: Path) -> None:
    path = ch.write_handoff(
        post_payload(compact_summary="Größe ändern, Maß prüfen"), tmp_path, NOW, FakeGit()
    )
    assert "Größe ändern, Maß prüfen" in path.read_bytes().decode("utf-8")


def test_write_handoff_never_overwrites(tmp_path: Path) -> None:
    first = ch.write_handoff(post_payload(compact_summary="erste"), tmp_path, NOW, FakeGit())
    second = ch.write_handoff(post_payload(compact_summary="zweite"), tmp_path, NOW, FakeGit())
    third = ch.write_handoff(post_payload(compact_summary="dritte"), tmp_path, NOW, FakeGit())
    assert first.name == "2026-12-13-compact-feat-zielprogramm-gnucash.md"
    assert second.name == "2026-12-13-compact-feat-zielprogramm-gnucash-2.md"
    assert third.name == "2026-12-13-compact-feat-zielprogramm-gnucash-3.md"
    assert "erste" in first.read_text(encoding="utf-8")
    assert "zweite" in second.read_text(encoding="utf-8")


def test_write_handoff_uses_given_root_not_payload_cwd(tmp_path: Path) -> None:
    other = tmp_path / "anderes_cwd"
    other.mkdir()
    root = tmp_path / "wurzel"
    root.mkdir()
    path = ch.write_handoff(post_payload(cwd=str(other)), root, NOW, FakeGit())
    assert is_inside(path, handoffs(root))
    assert not (other / ".claude").exists()


def test_write_handoff_uses_local_date_of_clock(tmp_path: Path) -> None:
    late = datetime(2027, 1, 1, 23, 59, 59)
    path = ch.write_handoff(post_payload(), tmp_path, late, FakeGit())
    assert path.name.startswith("2027-01-01-compact-")


@pytest.mark.parametrize("git", [no_git, raising_git], ids=["git-none", "git-raises"])
def test_write_handoff_survives_git_failure(tmp_path: Path, git: ch.GitRunner) -> None:
    path = ch.write_handoff(post_payload(), tmp_path, NOW, git)
    assert path.name == "2026-12-13-compact-unbekannt.md"
    text = path.read_text(encoding="utf-8")
    assert "unbekannt" in text
    assert SESSION in text


def test_write_handoff_partial_git_failure_marks_only_failed_part(tmp_path: Path) -> None:
    path = ch.write_handoff(post_payload(), tmp_path, NOW, FakeGit(commit=None))
    assert path.name == "2026-12-13-compact-feat-zielprogramm-gnucash.md"
    text = path.read_text(encoding="utf-8")
    assert "unbekannt" in text
    assert " M docs/PROTOKOLL.md" in text


def test_write_handoff_queries_git_for_branch_commit_and_status(tmp_path: Path) -> None:
    git = FakeGit()
    ch.write_handoff(post_payload(), tmp_path, NOW, git)
    flat = [" ".join(call) for call in git.calls]
    assert any("log" in call and "-1" in call and "--oneline" in call for call in flat), flat
    assert any("status" in call and "--short" in call for call in flat), flat


@pytest.mark.parametrize("summary", [None, "", "missing"])
def test_write_handoff_without_summary_still_writes_note(
    tmp_path: Path, summary: str | None
) -> None:
    payload = post_payload()
    if summary == "missing":
        del payload["compact_summary"]
    else:
        payload["compact_summary"] = summary
    path = ch.write_handoff(payload, tmp_path, NOW, FakeGit())
    assert "(keine Zusammenfassung geliefert)" in path.read_text(encoding="utf-8")


# --- Sicherheit: kein Pfadausbruch ----------------------------------------------------


@pytest.mark.parametrize(
    "branch", ["../../x", "..\\..\\x", "a\\b", "/etc/passwd", "C:\\Windows\\x", "..", "a/../../b"]
)
def test_malicious_branch_stays_in_handoffs(tmp_path: Path, branch: str) -> None:
    root = tmp_path / "wurzel"
    root.mkdir()
    path = ch.write_handoff(post_payload(), root, NOW, FakeGit(branch=branch))
    assert path.parent.resolve() == handoffs(root).resolve()
    assert path.is_file()


@pytest.mark.parametrize("session_id", ["../../boese", "..\\..\\boese", "/abs/pfad", "x/y"])
def test_session_id_is_not_used_in_path(tmp_path: Path, session_id: str) -> None:
    root = tmp_path / "wurzel"
    root.mkdir()
    path = ch.write_handoff(post_payload(session_id=session_id), root, NOW, FakeGit())
    assert path.parent.resolve() == handoffs(root).resolve()
    assert path.name == "2026-12-13-compact-feat-zielprogramm-gnucash.md"
    assert not (tmp_path / "boese").exists()


@settings(max_examples=40, deadline=None)
@given(branch=st.none() | st.text(max_size=80), session_id=st.text(max_size=40))
def test_property_handoff_always_inside_handoffs(branch: str | None, session_id: str) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "wurzel"
        root.mkdir()
        path = ch.write_handoff(
            post_payload(session_id=session_id), root, NOW, FakeGit(branch=branch)
        )
        assert path.parent.resolve() == handoffs(root).resolve()
        assert path.is_file()


@settings(max_examples=40, deadline=None)
@given(slug_source=st.none() | st.text(max_size=80), days=st.integers(0, 3650))
def test_property_handoff_path_inside_handoffs(slug_source: str | None, days: int) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        path = ch.handoff_path(
            root, date(2020, 1, 1) + timedelta(days=days), ch.branch_slug(slug_source)
        )
        assert path.parent == handoffs(root)
        assert path.suffix == ".md"


# --- session_start_hint ---------------------------------------------------------------


def make_handoff(root: Path, name: str, content: str, mtime: float) -> Path:
    folder = handoffs(root)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(content, encoding="utf-8")
    os.utime(path, (mtime, mtime))
    return path


def test_hint_points_to_handoff_of_this_session(tmp_path: Path) -> None:
    path = make_handoff(tmp_path, "2026-12-13-compact-main.md", f"Session-ID: {SESSION}", 1000)
    hint = ch.session_start_hint(start_payload(), tmp_path)
    assert hint in accepted_hints(tmp_path, path)


def test_hint_picks_newest_matching_handoff(tmp_path: Path) -> None:
    make_handoff(tmp_path, "2026-12-12-compact-main.md", f"Session-ID: {SESSION}", 1000)
    newest = make_handoff(tmp_path, "2026-12-13-compact-main.md", f"Session-ID: {SESSION}", 3000)
    make_handoff(tmp_path, "2026-12-13-compact-main-2.md", "Session-ID: fremde-session", 5000)
    hint = ch.session_start_hint(start_payload(), tmp_path)
    assert hint in accepted_hints(tmp_path, newest)


def test_hint_after_real_write(tmp_path: Path) -> None:
    path = ch.write_handoff(post_payload(), tmp_path, NOW, FakeGit())
    hint = ch.session_start_hint(start_payload(), tmp_path)
    assert hint in accepted_hints(tmp_path, path)


def test_no_hint_without_matching_handoff(tmp_path: Path) -> None:
    make_handoff(tmp_path, "2026-12-13-compact-main.md", "Session-ID: fremde-session", 1000)
    assert ch.session_start_hint(start_payload(), tmp_path) is None


def test_no_hint_without_handoff_folder(tmp_path: Path) -> None:
    assert ch.session_start_hint(start_payload(), tmp_path) is None


@pytest.mark.parametrize("source", ["startup", "resume", "clear", None, ""])
def test_no_hint_for_other_sources(tmp_path: Path, source: str | None) -> None:
    make_handoff(tmp_path, "2026-12-13-compact-main.md", f"Session-ID: {SESSION}", 1000)
    payload = start_payload(source=source)
    if source is None:
        del payload["source"]
    assert ch.session_start_hint(payload, tmp_path) is None


def test_no_hint_without_session_id(tmp_path: Path) -> None:
    make_handoff(tmp_path, "2026-12-13-compact-main.md", f"Session-ID: {SESSION}", 1000)
    payload = start_payload()
    del payload["session_id"]
    assert ch.session_start_hint(payload, tmp_path) is None


# --- main: Modi und fail open ---------------------------------------------------------


def test_main_post_writes_handoff(tmp_path: Path) -> None:
    code, _, _ = run_main(["post"], json.dumps(post_payload()), tmp_path)
    assert code == 0
    files = list(handoffs(tmp_path).iterdir())
    assert [f.name for f in files] == ["2026-12-13-compact-feat-zielprogramm-gnucash.md"]
    assert SESSION in files[0].read_text(encoding="utf-8")


def test_main_start_prints_hint(tmp_path: Path) -> None:
    path = ch.write_handoff(post_payload(), tmp_path, NOW, FakeGit())
    code, out, _ = run_main(["start"], json.dumps(start_payload()), tmp_path)
    assert code == 0
    assert out.strip() in accepted_hints(tmp_path, path)


@pytest.mark.parametrize("source", ["startup", "resume", "clear"])
def test_main_start_silent_for_other_sources(tmp_path: Path, source: str) -> None:
    ch.write_handoff(post_payload(), tmp_path, NOW, FakeGit())
    code, out, _ = run_main(["start"], json.dumps(start_payload(source=source)), tmp_path)
    assert code == 0
    assert out == ""


def test_main_start_silent_without_handoff(tmp_path: Path) -> None:
    code, out, _ = run_main(["start"], json.dumps(start_payload()), tmp_path)
    assert code == 0
    assert out == ""


@pytest.mark.parametrize("mode", ["pre", "post", "start"])
@pytest.mark.parametrize("stdin_text", ["", "{kaputt", "[1, 2]", "null", '"text"'])
def test_main_invalid_json_fails_open(tmp_path: Path, mode: str, stdin_text: str) -> None:
    code, _, _ = run_main([mode], stdin_text, tmp_path)
    assert code == 0


@pytest.mark.parametrize("mode", ["post", "start"])
def test_main_invalid_json_reports_on_stderr(tmp_path: Path, mode: str) -> None:
    code, out, err = run_main([mode], "{kaputt", tmp_path)
    assert code == 0
    assert err.strip()
    assert out == ""


@pytest.mark.parametrize("argv", [[], ["unbekannt"], ["PRE"]])
def test_main_unknown_mode_fails_open(tmp_path: Path, argv: list[str]) -> None:
    code, out, err = run_main(argv, json.dumps(post_payload()), tmp_path)
    assert code == 0
    assert err.strip()
    assert out == ""
    assert not handoffs(tmp_path).exists()


def test_main_post_with_missing_fields_fails_open(tmp_path: Path) -> None:
    code, _, _ = run_main(["post"], "{}", tmp_path)
    assert code == 0


def test_main_post_write_error_fails_open(tmp_path: Path) -> None:
    blocker = tmp_path / ".claude"
    blocker.mkdir()
    (blocker / "handoffs").write_text("kein Ordner", encoding="utf-8")
    code, _, err = run_main(["post"], json.dumps(post_payload()), tmp_path)
    assert code == 0
    assert err.strip()


def test_main_post_git_failure_fails_open(tmp_path: Path) -> None:
    code, _, _ = run_main(["post"], json.dumps(post_payload()), tmp_path, git=raising_git)
    assert code == 0
    assert (handoffs(tmp_path) / "2026-12-13-compact-unbekannt.md").is_file()


# --- Projektwurzel und echter Git-Aufruf ----------------------------------------------


def test_project_root_is_parent_of_claude_folder() -> None:
    assert ch.project_root().resolve() == REPO_ROOT.resolve()


def test_run_git_returns_output() -> None:
    out = ch.run_git(["--version"], REPO_ROOT)
    assert out is not None
    assert out.strip().startswith("git version")


def test_run_git_failure_returns_none(tmp_path: Path) -> None:
    assert ch.run_git(["definitiv-kein-git-befehl"], tmp_path) is None


def test_run_git_outside_repo_returns_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    assert ch.run_git(["rev-parse", "--abbrev-ref", "HEAD"], tmp_path) is None


# --- Integration: Skript als Subprozess in einer tmp-Kopie ----------------------------


def install_copy(tmp_path: Path) -> Path:
    """Kopiert das Skript nach ``<tmp>/proj/.claude/hooks``; Projektwurzel ist dann ``proj``."""
    root = tmp_path / "proj"
    hooks = root / ".claude" / "hooks"
    hooks.mkdir(parents=True)
    shutil.copy2(HOOK_SCRIPT, hooks / "compact_handoff.py")
    return root


def run_script(
    root: Path, mode: str, stdin: bytes, cwd: Path
) -> subprocess.CompletedProcess[bytes]:
    env = {k: v for k, v in os.environ.items() if k not in {"PYTHONPATH", "PYTHONIOENCODING"}}
    env.pop("PYTHONUTF8", None)
    env["GIT_CEILING_DIRECTORIES"] = str(root.parent)
    return subprocess.run(  # noqa: S603  # sys.executable mit festen Argumenten
        [sys.executable, str(root / ".claude" / "hooks" / "compact_handoff.py"), mode],
        input=stdin,
        capture_output=True,
        env=env,
        cwd=cwd,
        timeout=60,
        check=False,
    )


def test_script_pre_prints_instructions(tmp_path: Path) -> None:
    root = install_copy(tmp_path)
    payload = {"session_id": SESSION, "hook_event_name": "PreCompact", "trigger": "auto"}
    result = run_script(root, "pre", json.dumps(payload).encode("utf-8"), cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    out = result.stdout.decode("utf-8")
    for heading in HEADINGS:
        assert heading in out, heading


def test_script_post_then_start_roundtrip(tmp_path: Path) -> None:
    root = install_copy(tmp_path)
    other_cwd = tmp_path / "woanders"
    other_cwd.mkdir()
    before = date.today()
    summary = "Größe geändert, Maß geprüft."
    post = run_script(
        root,
        "post",
        json.dumps(post_payload(cwd=str(other_cwd), compact_summary=summary)).encode("utf-8"),
        cwd=other_cwd,
    )
    after = date.today()
    assert post.returncode == 0, post.stderr
    assert not (other_cwd / ".claude").exists()

    files = sorted(handoffs(root).glob("*.md"))
    assert len(files) == 1
    assert files[0].name in {f"{day.isoformat()}-compact-unbekannt.md" for day in (before, after)}
    text = files[0].read_text(encoding="utf-8")
    assert text.startswith("# Übergabe (automatisch beim Compact)")
    assert SESSION in text
    assert summary in text

    start = run_script(root, "start", json.dumps(start_payload()).encode("utf-8"), cwd=other_cwd)
    assert start.returncode == 0, start.stderr
    assert start.stdout.decode("utf-8").strip() in accepted_hints(root, files[0])


@pytest.mark.parametrize("mode", ["pre", "post", "start"])
def test_script_broken_json_exits_zero(tmp_path: Path, mode: str) -> None:
    root = install_copy(tmp_path)
    result = run_script(root, mode, b"{kaputt", cwd=tmp_path)
    assert result.returncode == 0
    assert b"Traceback" not in result.stderr


def test_script_unknown_mode_exits_zero(tmp_path: Path) -> None:
    root = install_copy(tmp_path)
    result = run_script(root, "quatsch", json.dumps(post_payload()).encode("utf-8"), cwd=tmp_path)
    assert result.returncode == 0
    assert result.stderr.strip()
    assert not handoffs(root).exists()


def test_script_write_error_exits_zero(tmp_path: Path) -> None:
    root = install_copy(tmp_path)
    (root / ".claude" / "handoffs").write_text("kein Ordner", encoding="utf-8")
    result = run_script(root, "post", json.dumps(post_payload()).encode("utf-8"), cwd=tmp_path)
    assert result.returncode == 0
    assert result.stderr.strip()
    assert b"Traceback" not in result.stderr


# --- Contract: Einträge in .claude/settings.json --------------------------------------

EXPECTED_GUARD_ENTRY = {
    "matcher": "Bash|PowerShell|Edit|Write|NotebookEdit",
    "hooks": [
        {
            "type": "command",
            "command": "python",
            "args": ["${CLAUDE_PROJECT_DIR}/.claude/hooks/guard.py"],
            "timeout": 20,
            "onFailure": "block",
            "statusMessage": "Guard prüft Regeln (docs/HARNESS-REGELN.md)",
        }
    ],
}
HOOK_ARG = "${CLAUDE_PROJECT_DIR}/.claude/hooks/compact_handoff.py"


def load_settings() -> dict[str, object]:
    data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def event_entries(event: str) -> list[dict[str, object]]:
    hooks = load_settings().get("hooks")
    assert isinstance(hooks, dict)
    entries = hooks.get(event, [])
    assert isinstance(entries, list)
    return entries


def compact_hooks(event: str, mode: str) -> list[tuple[dict[str, object], dict[str, object]]]:
    """(Eintrag, Hook) für alle Hooks des Events, die compact_handoff.py mit ``mode`` starten."""
    found: list[tuple[dict[str, object], dict[str, object]]] = []
    for entry in event_entries(event):
        inner = entry.get("hooks", [])
        assert isinstance(inner, list)
        for hook in inner:
            assert isinstance(hook, dict)
            if hook.get("command") == "python" and hook.get("args") == [HOOK_ARG, mode]:
                found.append((entry, hook))
    return found


@pytest.mark.parametrize(
    ("event", "mode"), [("PreCompact", "pre"), ("PostCompact", "post"), ("SessionStart", "start")]
)
def test_settings_register_compact_hook(event: str, mode: str) -> None:
    found = compact_hooks(event, mode)
    assert len(found) == 1, f"{event}: genau ein Eintrag für compact_handoff.py {mode} erwartet"
    _, hook = found[0]
    assert hook.get("type") == "command"
    timeout = hook.get("timeout")
    assert isinstance(timeout, int | float)
    assert timeout > 0
    assert hook.get("onFailure") != "block"


def test_settings_session_start_hook_only_on_compact() -> None:
    found = compact_hooks("SessionStart", "start")
    assert len(found) == 1
    entry, _ = found[0]
    assert entry.get("matcher") == "compact"


def test_settings_idle_compaction_disabled() -> None:
    assert load_settings().get("idleCompaction") is False


def test_settings_guard_entry_unchanged() -> None:
    assert event_entries("PreToolUse") == [EXPECTED_GUARD_ENTRY]


# =====================================================================================
# Markerdatei, Subagent-Übergaben und Warten auf PostCompact (Spezifikation 2026-12-15)
#
# Fehlerbild 2026-12-15: Nach einem Auto-Compact zeigte der Hinweis auf eine alte
# Übergabe (15:51, beim Compact eines Subagents mit derselben session_id geschrieben),
# obwohl PostCompact um 17:28 die richtige Datei ``...-2.md`` schrieb. Ursachen:
# (1) SessionStart läuft vor dem Ende von PostCompact, (2) Subagent-Übergaben tragen die
# Session-ID des Hauptagenten.
# =====================================================================================

MARKER_NAME = ".letzter-compact.json"
STALE_NOTE = " (möglicherweise veraltet, Zeitpunkt prüfen)"
MARKER_TIME = datetime(2026, 12, 15, 17, 28, 41)
OLD_TIME = datetime(2026, 12, 15, 15, 51, 0)
BASE_NAME = "2026-12-15-compact-feat-plan-erstellen"
AGENT_ID = "a1b2c3"
AGENT_TYPE = "test-writer"


class RunawayLoopError(BaseException):
    """Bricht eine Warteschleife ab, die nie endet (BaseException: kein fail open fängt sie)."""


class FakeClock:
    """Gefälschte Uhr: ``sleep`` rückt ``monotonic`` vor und führt Aktionen nach n Polls aus."""

    def __init__(self, actions: dict[int, list[tuple[Path, str]]] | None = None) -> None:
        self.start = 1000.0
        self.now = self.start
        self.sleeps: list[float] = []
        self.actions: dict[int, list[tuple[Path, str]]] = actions or {}

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        if len(self.sleeps) >= 1000:
            raise RunawayLoopError("Warteschleife endet nicht")
        self.sleeps.append(seconds)
        self.now += seconds
        for action in self.actions.get(len(self.sleeps), []):
            path, content = action
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")

    @property
    def waited(self) -> float:
        return self.now - self.start


def marker_file(root: Path) -> Path:
    return handoffs(root) / MARKER_NAME


def write_marker(
    root: Path,
    *,
    session_id: str = SESSION,
    zeit: datetime = MARKER_TIME,
    agent: str | None = None,
) -> Path:
    path = marker_file(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"session_id": session_id, "zeit": zeit.isoformat(timespec="seconds"), "agent": agent}
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def handoff_text(
    *,
    zeitpunkt: datetime | None,
    session_id: str = SESSION,
    agent: tuple[str, str] | None = None,
) -> str:
    """Übergabe im Format von ``render_handoff``; ``agent`` = (agent_type, agent_id)."""
    lines = [ch.HEADER, ""]
    if zeitpunkt is not None:
        lines.append(f"- Zeitpunkt: {zeitpunkt.strftime('%Y-%m-%d %H:%M')}")
    lines += ["- Auslöser: auto", f"- Session-ID: {session_id}", "- Branch: feat/plan-erstellen"]
    if agent is not None:
        lines.append(f"- Agent: {agent[0]} ({agent[1]})")
    lines += ["- Letzter Commit: 342655a x", "", "## Zusammenfassung", "", "Text", ""]
    return "\n".join(lines)


def put_handoff(
    root: Path,
    name: str,
    *,
    zeitpunkt: datetime | None,
    mtime: float,
    session_id: str = SESSION,
    agent: tuple[str, str] | None = None,
) -> Path:
    text = handoff_text(zeitpunkt=zeitpunkt, session_id=session_id, agent=agent)
    return make_handoff(root, name, text, mtime)


def hint_with(payload: dict[str, object], root: Path, clock: FakeClock) -> str | None:
    return ch.session_start_hint(payload, root, sleep=clock.sleep, monotonic=clock.monotonic)


def stale_hints(root: Path, path: Path) -> set[str]:
    rel = path.relative_to(root)
    return {f"{HINT_PREFIX}{form}{STALE_NOTE}{HINT_SUFFIX}" for form in (rel.as_posix(), str(rel))}


def sub_payload(**overrides: object) -> dict[str, object]:
    return start_payload(agent_id=AGENT_ID, agent_type=AGENT_TYPE, **overrides)


def read_marker(root: Path) -> dict[str, object]:
    data = json.loads(marker_file(root).read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


# --- Konstanten -----------------------------------------------------------------------


def test_start_wait_constants() -> None:
    assert ch.START_WAIT_SECONDS == 10
    assert ch.START_POLL_SECONDS == 0.2


def test_settings_session_start_timeout_covers_wait() -> None:
    _, hook = compact_hooks("SessionStart", "start")[0]
    timeout = hook.get("timeout")
    assert isinstance(timeout, int | float)
    assert timeout >= ch.START_WAIT_SECONDS + 5


# --- pre: Markerdatei -----------------------------------------------------------------


def pre_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "session_id": SESSION,
        "transcript_path": TRANSCRIPT,
        "hook_event_name": "PreCompact",
        "trigger": "auto",
        "custom_instructions": None,
    }
    payload.update(overrides)
    return payload


def test_pre_writes_marker_for_main_agent(tmp_path: Path) -> None:
    code, out, _ = run_main(["pre"], json.dumps(pre_payload()), tmp_path)
    assert code == 0
    assert out.strip() == ch.instructions().strip()
    data = read_marker(tmp_path)
    assert set(data) == {"session_id", "zeit", "agent"}
    assert data["session_id"] == SESSION
    assert data["agent"] is None
    zeit = data["zeit"]
    assert isinstance(zeit, str)
    assert re.match(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", zeit)
    assert datetime.fromisoformat(zeit) == NOW


def test_pre_marker_records_subagent_id(tmp_path: Path) -> None:
    payload = pre_payload(agent_id=AGENT_ID, agent_type=AGENT_TYPE)
    run_main(["pre"], json.dumps(payload), tmp_path)
    assert read_marker(tmp_path)["agent"] == AGENT_ID


@pytest.mark.parametrize("agent_id", [42, None, ["a"]])
def test_pre_marker_treats_non_string_agent_id_as_main(tmp_path: Path, agent_id: object) -> None:
    run_main(["pre"], json.dumps(pre_payload(agent_id=agent_id)), tmp_path)
    assert read_marker(tmp_path)["agent"] is None


def test_pre_overwrites_existing_marker(tmp_path: Path) -> None:
    write_marker(tmp_path, session_id="alte-session", zeit=OLD_TIME, agent="alt")
    run_main(["pre"], json.dumps(pre_payload()), tmp_path)
    data = read_marker(tmp_path)
    assert data["session_id"] == SESSION
    assert data["agent"] is None
    assert data["zeit"] == NOW.isoformat(timespec="seconds")


def test_pre_marker_write_error_keeps_stdout_and_exit(tmp_path: Path) -> None:
    blocker = tmp_path / ".claude"
    blocker.mkdir()
    (blocker / "handoffs").write_text("kein Ordner", encoding="utf-8")
    code, out, _ = run_main(["pre"], json.dumps(pre_payload()), tmp_path)
    assert code == 0
    assert out.strip() == ch.instructions().strip()


@pytest.mark.parametrize("stdin_text", ["", "{kaputt", "[1, 2]", "null"])
def test_pre_broken_json_still_prints_instructions(tmp_path: Path, stdin_text: str) -> None:
    code, out, _ = run_main(["pre"], stdin_text, tmp_path)
    assert code == 0
    assert out.strip() == ch.instructions().strip()
    assert not marker_file(tmp_path).exists()


# --- post: Agent-Zeile ----------------------------------------------------------------


def agent_lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("- Agent:")]


def header_block(text: str) -> list[str]:
    lines = text.splitlines()
    return lines[: lines.index("## git status --short")]


def test_post_subagent_writes_agent_line_in_header(tmp_path: Path) -> None:
    payload = post_payload(agent_id=AGENT_ID, agent_type=AGENT_TYPE)
    text = ch.write_handoff(payload, tmp_path, NOW, FakeGit()).read_text(encoding="utf-8")
    assert agent_lines(text) == [f"- Agent: {AGENT_TYPE} ({AGENT_ID})"]
    assert agent_lines(text)[0] in header_block(text)


@pytest.mark.parametrize("agent_type", [None, 7])
def test_post_subagent_without_type_is_unknown(tmp_path: Path, agent_type: object) -> None:
    payload = post_payload(agent_id=AGENT_ID)
    if agent_type is not None:
        payload["agent_type"] = agent_type
    text = ch.write_handoff(payload, tmp_path, NOW, FakeGit()).read_text(encoding="utf-8")
    assert agent_lines(text) == [f"- Agent: unbekannt ({AGENT_ID})"]


def test_post_agent_line_is_single_line(tmp_path: Path) -> None:
    payload = post_payload(agent_id=AGENT_ID, agent_type="test\nwriter\r\n")
    text = ch.write_handoff(payload, tmp_path, NOW, FakeGit()).read_text(encoding="utf-8")
    assert agent_lines(text) == [f"- Agent: test writer ({AGENT_ID})"]


@pytest.mark.parametrize("agent_id", ["missing", None, 42])
def test_post_main_agent_has_no_agent_line(tmp_path: Path, agent_id: object) -> None:
    payload = post_payload(agent_type=AGENT_TYPE)
    if agent_id != "missing":
        payload["agent_id"] = agent_id
    text = ch.write_handoff(payload, tmp_path, NOW, FakeGit()).read_text(encoding="utf-8")
    assert agent_lines(text) == []


def test_post_agent_line_is_the_only_difference(tmp_path: Path) -> None:
    main_root, sub_root = tmp_path / "haupt", tmp_path / "sub"
    main_text = ch.write_handoff(post_payload(), main_root, NOW, FakeGit()).read_text(
        encoding="utf-8"
    )
    sub = post_payload(agent_id=AGENT_ID, agent_type=AGENT_TYPE)
    sub_text = ch.write_handoff(sub, sub_root, NOW, FakeGit()).read_text(encoding="utf-8")
    without = [line for line in sub_text.splitlines() if not line.startswith("- Agent:")]
    assert without == main_text.splitlines()


# --- start: Agent-Regeln ohne Marker --------------------------------------------------


def test_hint_main_ignores_newer_subagent_handoff(tmp_path: Path) -> None:
    main = put_handoff(tmp_path, f"{BASE_NAME}.md", zeitpunkt=OLD_TIME, mtime=1000)
    put_handoff(
        tmp_path, f"{BASE_NAME}-2.md", zeitpunkt=MARKER_TIME, mtime=5000, agent=("x", AGENT_ID)
    )
    clock = FakeClock()
    assert hint_with(start_payload(), tmp_path, clock) in accepted_hints(tmp_path, main)
    assert clock.sleeps == []


def test_hint_main_none_when_only_subagent_handoffs(tmp_path: Path) -> None:
    put_handoff(tmp_path, f"{BASE_NAME}.md", zeitpunkt=OLD_TIME, mtime=1000, agent=("x", "a"))
    assert hint_with(start_payload(), tmp_path, FakeClock()) is None


def test_hint_subagent_picks_own_handoff(tmp_path: Path) -> None:
    own = put_handoff(
        tmp_path, f"{BASE_NAME}.md", zeitpunkt=OLD_TIME, mtime=1000, agent=(AGENT_TYPE, AGENT_ID)
    )
    put_handoff(tmp_path, f"{BASE_NAME}-2.md", zeitpunkt=OLD_TIME, mtime=3000)
    put_handoff(tmp_path, f"{BASE_NAME}-3.md", zeitpunkt=OLD_TIME, mtime=5000, agent=("x", "fremd"))
    assert hint_with(sub_payload(), tmp_path, FakeClock()) in accepted_hints(tmp_path, own)


def test_hint_subagent_id_must_match_exactly(tmp_path: Path) -> None:
    put_handoff(
        tmp_path, f"{BASE_NAME}.md", zeitpunkt=OLD_TIME, mtime=1000, agent=("x", f"{AGENT_ID}0")
    )
    put_handoff(
        tmp_path, f"{BASE_NAME}-2.md", zeitpunkt=OLD_TIME, mtime=2000, agent=("x", AGENT_ID[:-1])
    )
    assert hint_with(sub_payload(), tmp_path, FakeClock()) is None


def test_hint_subagent_ignores_main_handoffs(tmp_path: Path) -> None:
    put_handoff(tmp_path, f"{BASE_NAME}.md", zeitpunkt=OLD_TIME, mtime=1000)
    assert hint_with(sub_payload(), tmp_path, FakeClock()) is None


def test_hint_subagent_needs_same_session(tmp_path: Path) -> None:
    put_handoff(
        tmp_path,
        f"{BASE_NAME}.md",
        zeitpunkt=OLD_TIME,
        mtime=1000,
        session_id="fremde-session",
        agent=(AGENT_TYPE, AGENT_ID),
    )
    assert hint_with(sub_payload(), tmp_path, FakeClock()) is None


def test_hint_after_real_subagent_write(tmp_path: Path) -> None:
    payload = post_payload(agent_id=AGENT_ID, agent_type=AGENT_TYPE)
    path = ch.write_handoff(payload, tmp_path, NOW, FakeGit())
    assert hint_with(sub_payload(), tmp_path, FakeClock()) in accepted_hints(tmp_path, path)
    assert hint_with(start_payload(), tmp_path, FakeClock()) is None


# --- start: Warten auf die Übergabe dieses Compacts -----------------------------------


def test_hint_with_marker_and_ready_handoff_does_not_sleep(tmp_path: Path) -> None:
    write_marker(tmp_path)
    path = put_handoff(tmp_path, f"{BASE_NAME}.md", zeitpunkt=MARKER_TIME, mtime=1000)
    clock = FakeClock()
    assert hint_with(start_payload(), tmp_path, clock) in accepted_hints(tmp_path, path)
    assert clock.sleeps == []


def test_hint_accepts_handoff_from_same_minute_as_marker(tmp_path: Path) -> None:
    write_marker(tmp_path, zeit=datetime(2026, 12, 15, 17, 28, 59))
    path = put_handoff(
        tmp_path, f"{BASE_NAME}.md", zeitpunkt=datetime(2026, 12, 15, 17, 28), mtime=1000
    )
    clock = FakeClock()
    assert hint_with(start_payload(), tmp_path, clock) in accepted_hints(tmp_path, path)
    assert clock.sleeps == []


def test_regression_hint_waits_for_postcompact_instead_of_old_subagent_handoff(
    tmp_path: Path,
) -> None:
    """Fehler 2026-12-15: Subagent-Übergabe 15:51 statt ``-2.md`` von 17:28."""
    put_handoff(tmp_path, f"{BASE_NAME}.md", zeitpunkt=OLD_TIME, mtime=9000)  # altes Format
    write_marker(tmp_path)
    late = handoffs(tmp_path) / f"{BASE_NAME}-2.md"
    clock = FakeClock({3: [(late, handoff_text(zeitpunkt=datetime(2026, 12, 15, 17, 28)))]})
    assert hint_with(start_payload(), tmp_path, clock) in accepted_hints(tmp_path, late)
    assert len(clock.sleeps) == 3
    assert all(s == pytest.approx(ch.START_POLL_SECONDS) for s in clock.sleeps)


def test_hint_waits_while_only_subagent_has_new_handoff(tmp_path: Path) -> None:
    write_marker(tmp_path)
    put_handoff(
        tmp_path, f"{BASE_NAME}.md", zeitpunkt=MARKER_TIME, mtime=9000, agent=("x", AGENT_ID)
    )
    late = handoffs(tmp_path) / f"{BASE_NAME}-2.md"
    clock = FakeClock({2: [(late, handoff_text(zeitpunkt=MARKER_TIME))]})
    assert hint_with(start_payload(), tmp_path, clock) in accepted_hints(tmp_path, late)
    assert len(clock.sleeps) == 2


def test_hint_waits_while_only_other_session_has_new_handoff(tmp_path: Path) -> None:
    write_marker(tmp_path)
    put_handoff(tmp_path, f"{BASE_NAME}.md", zeitpunkt=MARKER_TIME, mtime=9000, session_id="fremd")
    late = handoffs(tmp_path) / f"{BASE_NAME}-2.md"
    clock = FakeClock({4: [(late, handoff_text(zeitpunkt=MARKER_TIME))]})
    assert hint_with(start_payload(), tmp_path, clock) in accepted_hints(tmp_path, late)
    assert len(clock.sleeps) == 4


def test_hint_subagent_waits_for_own_handoff(tmp_path: Path) -> None:
    write_marker(tmp_path, agent=AGENT_ID)
    put_handoff(tmp_path, f"{BASE_NAME}.md", zeitpunkt=MARKER_TIME, mtime=9000)
    put_handoff(
        tmp_path, f"{BASE_NAME}-2.md", zeitpunkt=MARKER_TIME, mtime=9000, agent=("x", "fremd")
    )
    late = handoffs(tmp_path) / f"{BASE_NAME}-3.md"
    text = handoff_text(zeitpunkt=MARKER_TIME, agent=(AGENT_TYPE, AGENT_ID))
    clock = FakeClock({2: [(late, text)]})
    assert hint_with(sub_payload(), tmp_path, clock) in accepted_hints(tmp_path, late)
    assert len(clock.sleeps) == 2


def test_hint_timeout_falls_back_to_newest_with_stale_note(tmp_path: Path) -> None:
    write_marker(tmp_path)
    put_handoff(tmp_path, f"{BASE_NAME}.md", zeitpunkt=datetime(2026, 12, 15, 9, 0), mtime=1000)
    newest = put_handoff(tmp_path, f"{BASE_NAME}-2.md", zeitpunkt=OLD_TIME, mtime=2000)
    put_handoff(
        tmp_path, f"{BASE_NAME}-3.md", zeitpunkt=OLD_TIME, mtime=3000, agent=("x", AGENT_ID)
    )
    clock = FakeClock()
    assert hint_with(start_payload(), tmp_path, clock) in stale_hints(tmp_path, newest)
    assert all(0 < s <= ch.START_POLL_SECONDS + 1e-9 for s in clock.sleeps)
    assert clock.waited >= ch.START_WAIT_SECONDS - ch.START_POLL_SECONDS
    assert clock.waited <= ch.START_WAIT_SECONDS + ch.START_POLL_SECONDS + 1e-9


def test_hint_timeout_without_any_handoff_returns_none(tmp_path: Path) -> None:
    write_marker(tmp_path)
    clock = FakeClock()
    assert hint_with(start_payload(), tmp_path, clock) is None
    assert clock.waited >= ch.START_WAIT_SECONDS - ch.START_POLL_SECONDS
    assert clock.waited <= ch.START_WAIT_SECONDS + ch.START_POLL_SECONDS + 1e-9


def test_hint_handoff_without_zeitpunkt_is_no_candidate_while_waiting(tmp_path: Path) -> None:
    write_marker(tmp_path)
    path = put_handoff(tmp_path, f"{BASE_NAME}.md", zeitpunkt=None, mtime=9000)
    clock = FakeClock()
    assert hint_with(start_payload(), tmp_path, clock) in stale_hints(tmp_path, path)
    assert clock.waited >= ch.START_WAIT_SECONDS - ch.START_POLL_SECONDS


def test_hint_prefers_latest_zeitpunkt_over_mtime(tmp_path: Path) -> None:
    write_marker(tmp_path)
    later = put_handoff(
        tmp_path, f"{BASE_NAME}.md", zeitpunkt=datetime(2026, 12, 15, 17, 30), mtime=1000
    )
    put_handoff(tmp_path, f"{BASE_NAME}-2.md", zeitpunkt=MARKER_TIME, mtime=9000)
    assert hint_with(start_payload(), tmp_path, FakeClock()) in accepted_hints(tmp_path, later)


def test_hint_tie_breaks_by_highest_number_not_lexically(tmp_path: Path) -> None:
    write_marker(tmp_path)
    for number, mtime in ((1, 9000), (2, 8000), (9, 7000), (10, 1000)):
        suffix = "" if number == 1 else f"-{number}"
        put_handoff(tmp_path, f"{BASE_NAME}{suffix}.md", zeitpunkt=MARKER_TIME, mtime=mtime)
    expected = handoffs(tmp_path) / f"{BASE_NAME}-10.md"
    assert hint_with(start_payload(), tmp_path, FakeClock()) in accepted_hints(tmp_path, expected)


# --- start: Marker gilt nicht → kein Warten, Auswahl wie bisher -----------------------


@pytest.mark.parametrize(
    "marker_text",
    [
        "{kaputt",
        "[]",
        "null",
        json.dumps({"session_id": "fremde-session", "zeit": "2026-12-15T17:28:41", "agent": None}),
        json.dumps({"session_id": SESSION, "zeit": "2026-12-15T17:28:41", "agent": "fremd"}),
        json.dumps({"session_id": SESSION, "agent": None}),
        json.dumps({"session_id": SESSION, "zeit": "gestern", "agent": None}),
        json.dumps({"session_id": SESSION, "zeit": 5, "agent": None}),
    ],
    ids=[
        "kaputt",
        "liste",
        "null",
        "fremde-session",
        "fremder-agent",
        "ohne-zeit",
        "zeit-unlesbar",
        "zeit-zahl",
    ],
)
def test_hint_invalid_or_foreign_marker_does_not_wait(tmp_path: Path, marker_text: str) -> None:
    folder = handoffs(tmp_path)
    folder.mkdir(parents=True)
    (folder / MARKER_NAME).write_text(marker_text, encoding="utf-8")
    put_handoff(tmp_path, f"{BASE_NAME}.md", zeitpunkt=OLD_TIME, mtime=1000)
    newest = put_handoff(tmp_path, f"{BASE_NAME}-2.md", zeitpunkt=OLD_TIME, mtime=3000)
    clock = FakeClock()
    assert hint_with(start_payload(), tmp_path, clock) in accepted_hints(tmp_path, newest)
    assert clock.sleeps == []


def test_hint_main_marker_does_not_make_subagent_wait(tmp_path: Path) -> None:
    write_marker(tmp_path, agent=None)
    own = put_handoff(
        tmp_path, f"{BASE_NAME}.md", zeitpunkt=OLD_TIME, mtime=1000, agent=(AGENT_TYPE, AGENT_ID)
    )
    clock = FakeClock()
    assert hint_with(sub_payload(), tmp_path, clock) in accepted_hints(tmp_path, own)
    assert clock.sleeps == []


def test_marker_alone_is_never_chosen_as_handoff(tmp_path: Path) -> None:
    write_marker(tmp_path, session_id="fremde-session")
    clock = FakeClock()
    assert hint_with(start_payload(session_id="fremde-session"), tmp_path, clock) is None


@pytest.mark.parametrize("source", ["startup", "resume", "clear"])
def test_hint_other_source_never_waits(tmp_path: Path, source: str) -> None:
    write_marker(tmp_path)
    clock = FakeClock()
    assert hint_with(start_payload(source=source), tmp_path, clock) is None
    assert clock.sleeps == []


# --- Property-based -------------------------------------------------------------------


@settings(max_examples=40, deadline=None)
@given(offset=st.integers(-180, 180), second=st.integers(0, 59))
def test_property_candidate_iff_zeitpunkt_not_before_marker_minute(
    offset: int, second: int
) -> None:
    marker_time = datetime(2026, 12, 15, 17, 28, second)
    file_time = datetime(2026, 12, 15, 17, 28) + timedelta(minutes=offset)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        write_marker(root, zeit=marker_time)
        path = put_handoff(root, f"{BASE_NAME}.md", zeitpunkt=file_time, mtime=1000)
        clock = FakeClock()
        hint = hint_with(start_payload(), root, clock)
        if offset >= 0:
            assert hint in accepted_hints(root, path)
            assert clock.sleeps == []
        else:
            assert hint in stale_hints(root, path)
            assert clock.waited >= ch.START_WAIT_SECONDS - ch.START_POLL_SECONDS


@settings(max_examples=30, deadline=None)
@given(numbers=st.sets(st.integers(1, 30), min_size=1, max_size=6))
def test_property_tie_break_picks_highest_number(numbers: set[int]) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        write_marker(root)
        for number in numbers:
            suffix = "" if number == 1 else f"-{number}"
            # mtime fällt mit der Nummer: mtime darf den Gleichstand nicht entscheiden
            put_handoff(
                root, f"{BASE_NAME}{suffix}.md", zeitpunkt=MARKER_TIME, mtime=10_000 - number
            )
        top = max(numbers)
        expected = handoffs(root) / (f"{BASE_NAME}.md" if top == 1 else f"{BASE_NAME}-{top}.md")
        assert hint_with(start_payload(), root, FakeClock()) in accepted_hints(root, expected)


@settings(max_examples=25, deadline=None)
@given(polls=st.integers(1, 45))
def test_property_handoff_found_on_the_poll_it_appears(polls: int) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        write_marker(root)
        put_handoff(root, f"{BASE_NAME}.md", zeitpunkt=OLD_TIME, mtime=9000)
        late = handoffs(root) / f"{BASE_NAME}-2.md"
        clock = FakeClock({polls: [(late, handoff_text(zeitpunkt=MARKER_TIME))]})
        assert hint_with(start_payload(), root, clock) in accepted_hints(root, late)
        assert len(clock.sleeps) == polls


# --- Integration über main ------------------------------------------------------------


def test_main_pre_post_start_points_to_handoff_of_this_compact(tmp_path: Path) -> None:
    # Ältere Übergabe derselben Session (altes Format, ohne Agent-Zeile) mit neuerer mtime.
    put_handoff(
        tmp_path,
        "2026-12-13-compact-alt.md",
        zeitpunkt=datetime(2026, 12, 13, 11, 0),
        mtime=time.time() + 3600,
    )
    run_main(["pre"], json.dumps(pre_payload()), tmp_path)
    run_main(["post"], json.dumps(post_payload()), tmp_path)
    new = handoffs(tmp_path) / "2026-12-13-compact-feat-zielprogramm-gnucash.md"
    assert new.is_file()
    code, out, _ = run_main(["start"], json.dumps(start_payload()), tmp_path)
    assert code == 0
    assert out.strip() in accepted_hints(tmp_path, new)


def test_main_subagent_roundtrip_points_to_own_handoff(tmp_path: Path) -> None:
    main_file = ch.write_handoff(post_payload(), tmp_path, NOW, FakeGit())
    os.utime(main_file, (time.time() + 3600, time.time() + 3600))
    agent = {"agent_id": AGENT_ID, "agent_type": AGENT_TYPE}
    run_main(["pre"], json.dumps(pre_payload(**agent)), tmp_path)
    run_main(["post"], json.dumps(post_payload(**agent)), tmp_path)
    own = handoffs(tmp_path) / "2026-12-13-compact-feat-zielprogramm-gnucash-2.md"
    assert agent_lines(own.read_text(encoding="utf-8")) == [f"- Agent: {AGENT_TYPE} ({AGENT_ID})"]
    code, out, _ = run_main(["start"], json.dumps(start_payload(**agent)), tmp_path)
    assert code == 0
    assert out.strip() in accepted_hints(tmp_path, own)


@pytest.mark.parametrize("marker_text", ["{kaputt", "", "[1]"])
def test_main_start_with_broken_marker_fails_open(tmp_path: Path, marker_text: str) -> None:
    path = ch.write_handoff(post_payload(), tmp_path, NOW, FakeGit())
    (handoffs(tmp_path) / MARKER_NAME).write_text(marker_text, encoding="utf-8")
    code, out, _ = run_main(["start"], json.dumps(start_payload()), tmp_path)
    assert code == 0
    assert out.strip() in accepted_hints(tmp_path, path)


def test_script_pre_post_start_roundtrip_with_marker(tmp_path: Path) -> None:
    root = install_copy(tmp_path)
    for mode, payload in (("pre", pre_payload()), ("post", post_payload())):
        result = run_script(root, mode, json.dumps(payload).encode("utf-8"), cwd=tmp_path)
        assert result.returncode == 0, result.stderr
    assert (handoffs(root) / MARKER_NAME).is_file()
    files = sorted(handoffs(root).glob("*.md"))
    assert len(files) == 1
    started = time.monotonic()
    start = run_script(root, "start", json.dumps(start_payload()).encode("utf-8"), cwd=tmp_path)
    assert start.returncode == 0, start.stderr
    assert start.stdout.decode("utf-8").strip() in accepted_hints(root, files[0])
    assert time.monotonic() - started < ch.START_WAIT_SECONDS
