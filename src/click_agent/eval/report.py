"""Bericht der Messreihe: `runs.csv`, `summary.csv`, `bericht.html` (docs/SPEC-MESSREIHE.md, 3.3).

Festlegungen (wo die Spezifikation offen ist):
- CSV mit Kopfzeile, Trennzeichen Komma, UTF-8.
- `runs.csv`: eine Zeile pro `SeriesRun` (auch übersprungene), Spalten mindestens
  `model, task_id, repeat, status, end_state, end_event, steps, duration_s, cost_usd,
  input_tokens, output_tokens, actions, stalled_actions`; bei übersprungenen Läufen sind die
  Ergebnisspalten leer. Kosten als Dezimaltext (`str(Decimal)`), verlustfrei.
- `summary.csv`: eine Zeile pro `Summary`, Spalten mindestens `model, task_id, runs, successes,
  success_rate, invalid, skipped_cost, infrastructure, cost_total, cost_per_success,
  stall_ratio`; `task_id` der Gesamtzeile ist leer, `None`-Werte sind leere Zellen.
- `bericht.html`: eigenständig, ohne `http://`, `https://` oder `//`-URLs (auch kein
  `xmlns` im inline-SVG nötig), ohne `<script>`. Tabelle Aufgabe x Modell, Gesamtzeile mit
  der Beschriftung „Gesamt“, SVG-Balken für Erfolgsquote, Dauer und Kosten. `None` wird
  als Gedankenstrich (U+2013) angezeigt. Alle Texte aus Aufgaben und Ereignissen sind
  HTML-escaped.
- `write_report` legt `out_dir` an, falls es fehlt.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from click_agent.eval.aggregate import SeriesRun, Summary


def render_html(runs: Sequence[SeriesRun], summaries: Sequence[Summary]) -> str:
    """Eigenständiger HTML-Bericht (siehe Modul-Doc)."""
    raise NotImplementedError


def write_report(runs: Sequence[SeriesRun], summaries: Sequence[Summary], out_dir: Path) -> None:
    """Schreibt `runs.csv`, `summary.csv` und `bericht.html` nach `out_dir`."""
    raise NotImplementedError
