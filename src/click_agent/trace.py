"""Lauf-Aufzeichnung: pro Schritt Bild und Entscheidung (docs/SPEC-TRAININGSDATEN.md, Abschnitt 6).

Der Wrapper hüllt einen Decider; er schreibt nie in einen belegten Ordner.
"""

from __future__ import annotations

import json
from pathlib import Path

from click_agent.core.protocols import Decider, Decision, DecisionContext

_LINE_BREAKS: dict[str | int, str | int | None] = {
    "\x85": "\\u0085",
    "\u2028": "\\u2028",
    "\u2029": "\\u2029",
}


def _one_line(text: str) -> str:
    """Escapt Zeichen, die `str.splitlines` trennt, aber JSON roh lässt (U+0085, U+2028/2029)."""
    return text.translate(str.maketrans(_LINE_BREAKS))


class TraceError(ValueError):
    """Der Ausgabeordner der Aufzeichnung ist nicht nutzbar (belegt, Datei, Bild existiert)."""


class TraceDecider:
    """Hüllt einen Decider und schreibt je Entscheidung `NNN.png` und eine Zeile `trace.jsonl`."""

    inner: Decider
    out_dir: Path

    def __init__(self, inner: Decider, out_dir: Path) -> None:
        if out_dir.is_file():
            msg = f"Aufzeichnungsordner ist eine Datei: {out_dir}"
            raise TraceError(msg)
        if out_dir.is_dir() and any(out_dir.iterdir()):
            msg = f"Aufzeichnungsordner ist nicht leer: {out_dir}"
            raise TraceError(msg)
        out_dir.mkdir(parents=True, exist_ok=True)
        self.inner = inner
        self.out_dir = out_dir

    def decide(self, ctx: DecisionContext) -> Decision:
        step = len(ctx.history) + 1
        decision = self.inner.decide(ctx)
        name = f"{step:03d}.png"
        try:
            with (self.out_dir / name).open("xb") as image:
                image.write(ctx.observation.image)
        except FileExistsError as error:
            msg = f"Bild existiert bereits: {self.out_dir / name}"
            raise TraceError(msg) from error
        line = {
            "step": step,
            "image": name,
            "goal": ctx.task.goal,
            "action": decision.action.model_dump(mode="json"),
            "rationale": decision.rationale,
        }
        with (self.out_dir / "trace.jsonl").open("a", encoding="utf-8", newline="\n") as log:
            log.write(_one_line(json.dumps(line, ensure_ascii=False)) + "\n")
        return decision
