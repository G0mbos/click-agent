"""Claude-Code-Hook: schreibt bei jedem Compact automatisch eine Übergabedatei.

Drei Modi als erstes Argument:
- ``pre``   (PreCompact):  Gliederungsanweisung für die Zusammenfassung auf stdout.
- ``post``  (PostCompact): Übergabedatei unter ``<projekt>/.claude/handoffs/`` schreiben.
- ``start`` (SessionStart, source ``compact``): Hinweis auf die Übergabedatei auf stdout.

Fail open: Der Hook endet immer mit Exit 0 und blockiert nie einen Compact.
Nur Standardbibliothek.

Die Tests stehen in ``tests/hooks/test_compact_handoff.py``.
"""

from __future__ import annotations

import json
import re
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import TextIO

# Git-Aufruf: Argumente ohne führendes "git" (z. B. ["status", "--short"]).
# Rückgabe: stdout des Aufrufs oder None bei jedem Fehler.
GitRunner = Callable[[Sequence[str]], str | None]

HANDOFF_DIR = Path(".claude") / "handoffs"
UNKNOWN = "unbekannt"
NO_SUMMARY = "(keine Zusammenfassung geliefert)"
HEADER = "# Übergabe (automatisch beim Compact)"
MAX_INSTRUCTIONS = 10_000
MAX_SLUG = 60
GIT_TIMEOUT_SECONDS = 5
MAX_SUFFIX_TRIES = 1000
SESSION_LABEL = "Session-ID: "
AGENT_PREFIX = "- Agent:"
TIME_PREFIX = "- Zeitpunkt:"
MARKER_NAME = ".letzter-compact.json"
STALE_NOTE = " (möglicherweise veraltet, Zeitpunkt prüfen)"
START_WAIT_SECONDS = 10
START_POLL_SECONDS = 0.2


def project_root() -> Path:
    """Projektwurzel: Elternordner von ``.claude`` relativ zu diesem Skript (nicht cwd)."""
    return Path(__file__).resolve().parents[2]


def instructions() -> str:
    """Feste deutsche Gliederungsanweisung für die Compact-Zusammenfassung (≤ 10.000 Zeichen)."""
    return (
        "Schreibe die Zusammenfassung dieser Sitzung auf Deutsch, damit ein Nachfolger "
        "in frischem Kontext nahtlos weiterarbeiten kann. Verwende genau diese "
        "Gliederung mit diesen Überschriften:\n"
        "\n"
        "## Ziel des Nutzers\n"
        "Was soll am Ende erreicht sein? Auftrag und Akzeptanzkriterien.\n"
        "\n"
        "## Aktueller Stand\n"
        "Was ist erledigt, was läuft gerade, was ist halbfertig? Mit Beleg "
        "(Datei, Testausgabe).\n"
        "\n"
        "## Entscheidungen des Nutzers\n"
        "Alle Vorgaben und Freigaben des Nutzers, mit Datum und Grund, soweit bekannt.\n"
        "\n"
        "## Offene Fragen\n"
        "Was ist ungeklärt oder wartet auf den Nutzer?\n"
        "\n"
        "## Dateien und Commits\n"
        "Geänderte und relevante Dateien (Pfade), Branch, letzte Commits.\n"
        "\n"
        "## Fehler und Irrwege\n"
        "Was wurde versucht und hat nicht funktioniert, damit es nicht wiederholt wird.\n"
        "\n"
        "## Nächste Schritte\n"
        "Genau ein nächster Schritt, danach die Restliste in Reihenfolge.\n"
        "\n"
        "Keine Secrets, Tokens oder personenbezogenen Daten übernehmen, nur Verweise darauf."
    )


def branch_slug(branch: str | None) -> str:
    """Branch-Name als Dateinamen-Bestandteil: nur [a-z0-9-], ≤ 60 Zeichen, sonst ``unbekannt``."""
    if branch is None:
        return UNKNOWN
    slug = re.sub(r"[^a-z0-9]+", "-", branch.lower())[:MAX_SLUG].strip("-")
    return slug or UNKNOWN


def _candidate(root: Path, today: date, slug: str, number: int) -> Path:
    suffix = "" if number == 1 else f"-{number}"
    return root / HANDOFF_DIR / f"{today.isoformat()}-compact-{slug}{suffix}.md"


def handoff_path(root: Path, today: date, slug: str) -> Path:
    """Erster freie Pfad ``<root>/.claude/handoffs/<JJJJ-MM-TT>-compact-<slug>[-N].md``."""
    for number in range(1, MAX_SUFFIX_TRIES + 1):
        path = _candidate(root, today, slug, number)
        if not path.exists():
            return path
    return _candidate(root, today, slug, MAX_SUFFIX_TRIES + 1)


def _one_line(value: str) -> str:
    return " ".join(value.split())


def render_handoff(
    *,
    now: datetime,
    trigger: str,
    session_id: str,
    branch: str,
    last_commit: str,
    status: str,
    summary: str | None,
    agent: tuple[str, str] | None = None,
) -> str:
    """Inhalt der Übergabedatei (Markdown)."""
    body = summary.strip() if summary is not None and summary.strip() else NO_SUMMARY
    agent_lines = [f"{AGENT_PREFIX} {_one_line(agent[0])} ({_one_line(agent[1])})"] if agent else []
    lines = [
        HEADER,
        "",
        f"- Zeitpunkt: {now.strftime('%Y-%m-%d %H:%M')}",
        f"- Auslöser: {_one_line(trigger)}",
        f"- {SESSION_LABEL}{_one_line(session_id)}",
        f"- Branch: {_one_line(branch)}",
        *agent_lines,
        f"- Letzter Commit: {_one_line(last_commit)}",
        "",
        "## git status --short",
        "",
        "```",
        status.strip("\n"),
        "```",
        "",
        "## Zusammenfassung",
        "",
        body,
        "",
    ]
    return "\n".join(lines)


def run_git(args: Sequence[str], cwd: Path) -> str | None:
    """Echter Git-Aufruf per subprocess mit Timeout; jeder Fehler ergibt None."""
    try:
        result = subprocess.run(  # noqa: S603  # festes Programm "git", kein shell=True
            ["git", *args],  # noqa: S607  # git aus dem PATH
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout


def _safe_git(git: GitRunner, args: Sequence[str]) -> str | None:
    try:
        out = git(args)
    except Exception:  # fail open: Git-Probleme dürfen den Hook nie stoppen
        return None
    return out.rstrip() if out is not None else None


def _text(payload: Mapping[str, object], key: str) -> str | None:
    value = payload.get(key)
    return value if isinstance(value, str) else None


def _agent_id(payload: Mapping[str, object]) -> str | None:
    """``agent_id`` des Payloads (Subagent) oder None (Hauptagent)."""
    return _text(payload, "agent_id") or None


def write_marker(payload: Mapping[str, object], root: Path, now: datetime) -> None:
    """Schreibt den Marker ``.letzter-compact.json`` (überschreibt einen vorhandenen)."""
    data = {
        "session_id": _text(payload, "session_id"),
        "zeit": now.isoformat(timespec="seconds"),
        "agent": _agent_id(payload),
    }
    folder = root / HANDOFF_DIR
    folder.mkdir(parents=True, exist_ok=True)
    (folder / MARKER_NAME).write_text(json.dumps(data), encoding="utf-8")


def write_handoff(payload: Mapping[str, object], root: Path, now: datetime, git: GitRunner) -> Path:
    """Schreibt die Übergabedatei (UTF-8, nie überschreiben) und gibt ihren Pfad zurück."""
    branch = (_safe_git(git, ["branch", "--show-current"]) or "").strip() or None
    commit = (_safe_git(git, ["log", "-1", "--oneline"]) or "").strip() or None
    status = _safe_git(git, ["status", "--short"])
    agent_id = _agent_id(payload)
    agent_type = _text(payload, "agent_type")
    content = render_handoff(
        now=now,
        trigger=_text(payload, "trigger") or UNKNOWN,
        session_id=_text(payload, "session_id") or UNKNOWN,
        branch=branch or UNKNOWN,
        last_commit=commit or UNKNOWN,
        status=UNKNOWN if status is None else status,
        summary=_text(payload, "compact_summary"),
        agent=None if agent_id is None else (_one_line(agent_type or "") or UNKNOWN, agent_id),
    )
    slug = branch_slug(branch)
    (root / HANDOFF_DIR).mkdir(parents=True, exist_ok=True)
    for _ in range(MAX_SUFFIX_TRIES):
        path = handoff_path(root, now.date(), slug)
        try:
            with path.open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(content)
        except FileExistsError:
            continue
        return path
    raise FileExistsError(f"keine freie Übergabedatei für {slug}")


@dataclass(frozen=True)
class _Handoff:
    path: Path
    mtime: float
    zeitpunkt: datetime | None
    number: int


def _parse_zeitpunkt(lines: Sequence[str]) -> datetime | None:
    for line in lines:
        text = line.strip()
        if text.startswith(TIME_PREFIX):
            try:
                return datetime.strptime(text.removeprefix(TIME_PREFIX).strip(), "%Y-%m-%d %H:%M")
            except ValueError:
                return None
    return None


def _number(path: Path) -> int:
    match = re.search(r"-(\d+)$", path.stem)
    return int(match.group(1)) if match else 1


def _matching_handoffs(folder: Path, session_id: str, agent_id: str | None) -> list[_Handoff]:
    """Übergaben dieser Session; Hauptagent nur ohne, Subagent nur mit eigener Agent-Zeile."""
    needle = f"{SESSION_LABEL}{_one_line(session_id)}"
    found: list[_Handoff] = []
    for path in folder.glob("*.md"):
        try:
            mtime = path.stat().st_mtime
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        if not any(line.strip().removeprefix("- ") == needle for line in lines):
            continue
        agent_lines = [line.strip() for line in lines if line.strip().startswith(AGENT_PREFIX)]
        if agent_id is None:
            if agent_lines:
                continue
        elif not any(line.endswith(f"({agent_id})") for line in agent_lines):
            continue
        found.append(_Handoff(path, mtime, _parse_zeitpunkt(lines), _number(path)))
    return found


def _marker_time(folder: Path, session_id: str, agent_id: str | None) -> datetime | None:
    """Zeit des Markers, wenn er gültig ist und zu Session und Agent passt, sonst None."""
    try:
        data: object = json.loads((folder / MARKER_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    zeit = data.get("zeit")
    if data.get("session_id") != session_id or data.get("agent") != agent_id:
        return None
    if not isinstance(zeit, str):
        return None
    try:
        parsed = datetime.fromisoformat(zeit)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is None else None


def _newest_since(handoffs: Sequence[_Handoff], since: datetime) -> _Handoff | None:
    ready = [h for h in handoffs if h.zeitpunkt is not None and h.zeitpunkt >= since]
    if not ready:
        return None
    return max(ready, key=lambda h: (h.zeitpunkt or since, h.number))


def session_start_hint(
    payload: Mapping[str, object],
    root: Path,
    *,
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
) -> str | None:
    """Hinweis auf die Übergabe dieser Sitzung, nur bei ``source == "compact"``.

    Mit gültigem Marker wird bis zu ``START_WAIT_SECONDS`` auf die Übergabe dieses
    Compacts gewartet (PostCompact läuft u. U. erst nach SessionStart).
    """
    session_id = _text(payload, "session_id")
    if _text(payload, "source") != "compact" or not session_id:
        return None
    folder = root / HANDOFF_DIR
    if not folder.is_dir():
        return None
    agent_id = _agent_id(payload)
    marker = _marker_time(folder, session_id, agent_id)
    chosen: _Handoff | None = None
    stale = False
    if marker is not None:
        since = marker.replace(second=0, microsecond=0)
        deadline = monotonic() + START_WAIT_SECONDS
        while True:
            chosen = _newest_since(_matching_handoffs(folder, session_id, agent_id), since)
            if chosen is not None or monotonic() >= deadline:
                break
            sleep(START_POLL_SECONDS)
        stale = chosen is None
    if chosen is None:
        candidates = _matching_handoffs(folder, session_id, agent_id)
        if not candidates:
            return None
        chosen = max(candidates, key=lambda h: h.mtime)
    rel = chosen.path.relative_to(root).as_posix()
    note = STALE_NOTE if stale else ""
    return f"Übergabe dieser Sitzung: {rel}{note}. Lies sie, bevor du weiterarbeitest."


def _read_payload(stdin: TextIO) -> Mapping[str, object]:
    data: object = json.loads(stdin.read())
    if not isinstance(data, dict):
        raise ValueError("Hook-Eingabe ist kein JSON-Objekt")
    return {str(key): value for key, value in data.items()}


def _try_write_marker(
    stdin: TextIO, root: Path | None, now: Callable[[], datetime] | None, stderr: TextIO
) -> None:
    """Marker schreiben; jeder Fehler wird nur auf stderr gemeldet (fail open)."""
    try:
        payload = _read_payload(stdin)
        base = root if root is not None else project_root()
        write_marker(payload, base, (now if now is not None else datetime.now)())
    except Exception as error:  # fail open: Marker ist nur eine Hilfe
        stderr.write(f"compact_handoff pre: Marker nicht geschrieben: {type(error).__name__}\n")


def main(
    argv: Sequence[str],
    stdin: TextIO,
    stdout: TextIO,
    stderr: TextIO,
    *,
    root: Path | None = None,
    now: Callable[[], datetime] | None = None,
    git: GitRunner | None = None,
) -> int:
    """Einstieg; ``argv`` ohne Programmnamen (z. B. ``["post"]``). Gibt immer 0 zurück."""
    mode = argv[0] if argv else ""
    try:
        if mode == "pre":
            stdout.write(instructions() + "\n")
            _try_write_marker(stdin, root, now, stderr)
            return 0
        if mode not in {"post", "start"}:
            stderr.write(f"compact_handoff: unbekannter Modus {mode!r} (pre, post, start)\n")
            return 0
        payload = _read_payload(stdin)
        base = root if root is not None else project_root()
        if mode == "post":
            runner: GitRunner = git if git is not None else (lambda args: run_git(args, base))
            clock = now if now is not None else datetime.now
            write_handoff(payload, base, clock(), runner)
        else:
            hint = session_start_hint(payload, base)
            if hint is not None:
                stdout.write(hint + "\n")
    except Exception as error:  # fail open: nie einen Compact blockieren
        stderr.write(f"compact_handoff {mode}: {type(error).__name__}: {error}\n")
    return 0


if __name__ == "__main__":
    import sys

    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:], sys.stdin, sys.stdout, sys.stderr))
