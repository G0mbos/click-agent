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

import csv
import io
from collections.abc import Callable, Sequence
from decimal import Decimal
from html import escape
from pathlib import Path

from click_agent.eval.aggregate import SeriesRun, Summary
from click_agent.model_choice import ModelChoice

DASH = "\u2013"
TOTAL_LABEL = "Gesamt"

RUN_COLUMNS = (
    "model",
    "task_id",
    "repeat",
    "status",
    "end_state",
    "end_event",
    "steps",
    "duration_s",
    "cost_usd",
    "input_tokens",
    "output_tokens",
    "actions",
    "stalled_actions",
)
SUMMARY_COLUMNS = (
    "model",
    "task_id",
    "runs",
    "successes",
    "success_rate",
    "invalid",
    "skipped_cost",
    "infrastructure",
    "duration_median_s",
    "duration_success_median_s",
    "steps_median",
    "steps_success_median",
    "cost_total",
    "cost_per_success",
    "stall_ratio",
)

# Je Modell eine Farbe (hell, dunkel); die Namen stehen immer als Text daneben.
_COLORS = (("#2a6fdb", "#7aa9f0"), ("#c9661b", "#eba15f"), ("#2b8a5a", "#6fcf9e"))

_STYLE = """
:root { color-scheme: light dark; --fg: #1d2330; --bg: #ffffff; --grid: #d6dbe4; --muted: #5a6475;
  --c0: #2a6fdb; --c1: #c9661b; --c2: #2b8a5a; }
@media (prefers-color-scheme: dark) {
  :root { --fg: #e6e9ef; --bg: #161a22; --grid: #3a4252; --muted: #a2abbb;
    --c0: #7aa9f0; --c1: #eba15f; --c2: #6fcf9e; }
}
body { font-family: system-ui, sans-serif; margin: 1.5rem auto; max-width: 70rem; padding: 0 1rem;
  color: var(--fg); background: var(--bg); }
table { border-collapse: collapse; font-size: 0.85rem; margin: 1rem 0; }
th, td { border-bottom: 1px solid var(--grid); padding: 0.25rem 0.6rem; text-align: right; }
th:first-child, td:first-child { text-align: left; }
tr.total td { font-weight: 600; border-top: 2px solid var(--grid); }
svg { width: 100%; max-width: 44rem; height: auto; display: block; }
svg text { fill: var(--fg); font-size: 11px; }
svg .muted { fill: var(--muted); }
.legend span { margin-right: 1.2rem; }
.swatch { display: inline-block; width: 0.8rem; height: 0.8rem; margin-right: 0.3rem; }
"""


def _cell(value: object | None) -> str:
    return "" if value is None else str(value)


def _runs_csv(runs: Sequence[SeriesRun]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(RUN_COLUMNS)
    for run in runs:
        r = run.result
        writer.writerow(
            [
                run.model,
                run.task_id,
                run.repeat,
                run.status,
                _cell(r and r.end_state),
                _cell(r and r.end_event),
                _cell(r and r.steps),
                _cell(r and r.duration_s),
                _cell(r and r.cost_usd),
                _cell(r and r.input_tokens),
                _cell(r and r.output_tokens),
                _cell(r and r.actions),
                _cell(r and r.stalled_actions),
            ]
        )
    return out.getvalue()


def _summary_csv(summaries: Sequence[Summary]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(SUMMARY_COLUMNS)
    for s in summaries:
        writer.writerow(
            [
                s.model,
                _cell(s.task_id),
                s.runs,
                s.successes,
                _cell(s.success_rate),
                s.invalid,
                s.skipped_cost,
                s.infrastructure,
                _cell(s.duration.median),
                _cell(s.duration_success.median),
                _cell(s.steps.median),
                _cell(s.steps_success.median),
                s.cost_total,
                _cell(s.cost_per_success),
                _cell(s.stall_ratio),
            ]
        )
    return out.getvalue()


def _number(value: float | None, digits: int = 1) -> str:
    return DASH if value is None else f"{value:.{digits}f}"


def _money(value: Decimal | None) -> str:
    return DASH if value is None else f"${value:.4f}"


def _percent(value: float | None) -> str:
    return DASH if value is None else f"{value * 100:.0f} %"


def _order(summaries: Sequence[Summary]) -> tuple[list[ModelChoice], list[str]]:
    models: list[ModelChoice] = []
    tasks: list[str] = []
    for s in summaries:
        if s.model not in models:
            models.append(s.model)
        if s.task_id is not None and s.task_id not in tasks:
            tasks.append(s.task_id)
    return models, tasks


_TABLE_HEAD = (
    "Erfolg",
    "Dauer (Median, s)",
    "Schritte (Median)",
    "Kosten",
    "Kosten je Erfolg",
    "Stillstand",
    "Übersprungen",
    "Ungültig",
    "Infrastruktur",
)


def _table_cells(s: Summary | None) -> list[str]:
    if s is None:
        return [DASH] * len(_TABLE_HEAD)
    return [
        f"{s.successes}/{s.runs} ({_percent(s.success_rate)})",
        _number(s.duration.median),
        _number(s.steps.median),
        _money(s.cost_total),
        _money(s.cost_per_success),
        _percent(s.stall_ratio),
        str(s.skipped_cost),
        str(s.invalid),
        str(s.infrastructure),
    ]


def _table(summaries: Sequence[Summary], models: list[ModelChoice], tasks: list[str]) -> str:
    lookup = {(s.model, s.task_id): s for s in summaries}
    rows = ["<table>", "<thead>", '<tr><th rowspan="2">Aufgabe</th>']
    rows += [f'<th colspan="{len(_TABLE_HEAD)}">{escape(model)}</th>' for model in models]
    rows.append("</tr><tr>")
    rows += [f"<th>{escape(h)}</th>" for _ in models for h in _TABLE_HEAD]
    rows.append("</tr></thead><tbody>")
    for task in [*tasks, None]:
        label = TOTAL_LABEL if task is None else task
        rows.append('<tr class="total">' if task is None else "<tr>")
        rows.append(f"<td>{escape(label)}</td>")
        for model in models:
            rows += [f"<td>{escape(c)}</td>" for c in _table_cells(lookup.get((model, task)))]
        rows.append("</tr>")
    rows.append("</tbody></table>")
    return "\n".join(rows)


def _causes(summaries: Sequence[Summary]) -> str:
    rows = ["<table>", "<tr><th>Modell</th><th>Endursache</th><th>Anzahl</th></tr>"]
    for s in summaries:
        if s.task_id is None:
            rows += [
                f"<tr><td>{escape(s.model)}</td><td>{escape(cause)}</td><td>{count}</td></tr>"
                for cause, count in sorted(s.end_events.items())
            ]
    rows.append("</table>")
    return "\n".join(rows)


def _chart(
    title: str,
    summaries: Sequence[Summary],
    models: list[ModelChoice],
    tasks: list[str],
    value: Callable[[Summary], float | None],
    fmt: Callable[[float | None], str],
) -> str:
    """Waagrechte Balken je Aufgabe und Modell; fehlende Werte zeigen nur den Gedankenstrich."""
    lookup = {(s.model, s.task_id): s for s in summaries}
    labels = [*tasks, None]
    values = {
        (m, t): (value(lookup[m, t]) if (m, t) in lookup else None) for m in models for t in labels
    }
    top = max((v for v in values.values() if v is not None), default=0.0) or 1.0
    label_w, bar_w, row_h, gap = 150, 380, 14, 10
    height = len(labels) * (len(models) * row_h + gap) + 6
    parts = [
        f'<svg viewBox="0 0 {label_w + bar_w + 90} {height}" role="img" '
        f'aria-label="{escape(title, quote=True)}">',
        f"<title>{escape(title)}</title>",
    ]
    y = 4
    for task in labels:
        name = TOTAL_LABEL if task is None else task
        parts.append(f'<text x="0" y="{y + 10}">{escape(name)}</text>')
        for index, model in enumerate(models):
            v = values[model, task]
            width = 0.0 if v is None else bar_w * v / top
            color = f"var(--c{index % len(_COLORS)})"
            parts.append(
                f'<rect x="{label_w}" y="{y}" width="{width:.1f}" height="{row_h - 4}" rx="2" '
                f'fill="{color}"><title>{escape(model)}: {escape(fmt(v))}</title></rect>'
            )
            parts.append(
                f'<text class="muted" x="{label_w + width + 4:.1f}" y="{y + 9}">'
                f"{escape(fmt(v))}</text>"
            )
            y += row_h
        y += gap
    parts.append("</svg>")
    return f"<h3>{escape(title)}</h3>\n" + "\n".join(parts)


def _legend(models: list[ModelChoice]) -> str:
    items = [
        f'<span><span class="swatch" style="background: var(--c{i % len(_COLORS)})"></span>'
        f"{escape(model)}</span>"
        for i, model in enumerate(models)
    ]
    return '<p class="legend">' + "".join(items) + "</p>"


def render_html(runs: Sequence[SeriesRun], summaries: Sequence[Summary]) -> str:
    """Eigenständiger HTML-Bericht (siehe Modul-Doc)."""
    models, tasks = _order(summaries)
    charts = [
        _chart(
            "Erfolgsquote",
            summaries,
            models,
            tasks,
            lambda s: None if s.success_rate is None else s.success_rate * 100,
            lambda v: DASH if v is None else f"{v:.0f} %",
        ),
        _chart(
            "Dauer (Median, Sekunden)",
            summaries,
            models,
            tasks,
            lambda s: s.duration.median,
            _number,
        ),
        _chart(
            "Kosten gesamt (US-Dollar)",
            summaries,
            models,
            tasks,
            lambda s: float(s.cost_total),
            lambda v: DASH if v is None else f"${v:.4f}",
        ),
    ]
    return "\n".join(
        [
            "<!DOCTYPE html>",
            '<html lang="de">',
            '<head><meta charset="utf-8"><title>Messreihe</title>',
            f"<style>{_STYLE}</style></head>",
            "<body>",
            "<h1>Messreihe</h1>",
            f"<p>{len(runs)} Läufe, {len(models)} Modelle, {len(tasks)} Aufgaben.</p>",
            _legend(models),
            _table(summaries, models, tasks),
            *charts,
            "<h3>Endursachen (Gesamt je Modell)</h3>",
            _causes(summaries),
            "</body></html>",
            "",
        ]
    )


def write_report(runs: Sequence[SeriesRun], summaries: Sequence[Summary], out_dir: Path) -> None:
    """Schreibt `runs.csv`, `summary.csv` und `bericht.html` nach `out_dir`."""
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "runs.csv").write_bytes(_runs_csv(runs).encode("utf-8"))
    (out_dir / "summary.csv").write_bytes(_summary_csv(summaries).encode("utf-8"))
    (out_dir / "bericht.html").write_bytes(render_html(runs, summaries).encode("utf-8"))
