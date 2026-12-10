"""Ziel `DomGoal` in der Aufgabendatei (docs/SPEC-WEB-DOM.md, Abschnitte 2 und 6).

- `kind: "dom"` Pflicht, `cdp_url` nur `http://127.0.0.1:<2-5 Ziffern>` (kein Pfad, kein anderer
  Host, kein anderes Schema), `heading` 1-200 Zeichen getrimmt, `lines` mindestens 1 Eintrag, jeder
  1-200 Zeichen getrimmt.
- Fremde Felder oder unbekanntes `kind`: Validierungsfehler.
- `GoalSpec` enthält `FileGoal | ClipboardGoal | DomGoal` (seit SPEC-GNUCASH 2 auch `SqliteGoal`).

Annahme des test-writer: `cdp_url` wird nicht getrimmt (Abschnitt 2 nennt Trimmen nur für `heading`
und `lines`); Leerraum am Rand der URL wird deshalb abgelehnt.
"""

from __future__ import annotations

import json
import re
import typing
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from click_agent.cli import ClipboardGoal, DomGoal, FileGoal, GoalSpec, TaskFile, load_task_file

CDP_URL = re.compile(r"http://127\.0\.0\.1:[0-9]{2,5}")


def task_data(goal: object) -> dict[str, object]:
    return {
        "task": {
            "id": "web",
            "goal": "Fülle das Bestellformular aus und sende es ab.",
            "screen": {"width": 1280, "height": 800},
            "allowed_kinds": ["click", "type_text", "key", "wait"],
        },
        "goal": goal,
        "launch": ["chromium", "http://127.0.0.1:8000/"],
    }


def dom(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "kind": "dom",
        "cdp_url": "http://127.0.0.1:9222",
        "heading": "Danke für Ihre Bestellung",
        "lines": ["name: Max Muster", "menge: 2"],
    }
    data.update(overrides)
    return data


def load(goal: object) -> DomGoal:
    loaded = TaskFile.model_validate(task_data(goal))
    assert isinstance(loaded.goal, DomGoal)
    return loaded.goal


def test_goal_spec_union_contains_dom_goal() -> None:
    # Die genaue Menge prüft tests/test_sqlite_goal_spec.py (SPEC-GNUCASH 2 erweitert die Union).
    assert {FileGoal, ClipboardGoal, DomGoal} <= set(typing.get_args(GoalSpec))


# --- gültige Werte --------------------------------------------------------------------------------


def test_dom_goal_loads_with_all_values() -> None:
    goal = load(dom())
    assert goal.kind == "dom"
    assert goal.cdp_url == "http://127.0.0.1:9222"
    assert goal.heading == "Danke für Ihre Bestellung"
    assert goal.lines == ("name: Max Muster", "menge: 2")


def test_dom_goal_loads_from_disk(tmp_path: Path) -> None:
    path = tmp_path / "web.json"
    path.write_text(json.dumps(task_data(dom())), encoding="utf-8")
    loaded = load_task_file(path)
    assert isinstance(loaded.goal, DomGoal)
    assert loaded.goal.lines == ("name: Max Muster", "menge: 2")


def test_dom_goal_lines_are_a_tuple() -> None:
    assert isinstance(load(dom()).lines, tuple)


@pytest.mark.parametrize(
    "url", ["http://127.0.0.1:92", "http://127.0.0.1:9222", "http://127.0.0.1:65535"]
)
def test_cdp_url_on_localhost_with_port_is_accepted(url: str) -> None:
    assert load(dom(cdp_url=url)).cdp_url == url


@settings(max_examples=100, deadline=None)
@given(st.from_regex(CDP_URL, fullmatch=True))
def test_every_cdp_url_matching_the_pattern_is_kept(url: str) -> None:
    assert load(dom(cdp_url=url)).cdp_url == url


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Danke", "Danke"),
        ("  Danke für Ihre Bestellung \n", "Danke für Ihre Bestellung"),
        ("x" * 200, "x" * 200),
    ],
)
def test_heading_is_trimmed(raw: str, expected: str) -> None:
    assert load(dom(heading=raw)).heading == expected


def test_lines_are_trimmed_each() -> None:
    goal = load(dom(lines=["  name: Max Muster ", "\tmenge: 2\n", "y" * 200]))
    assert goal.lines == ("name: Max Muster", "menge: 2", "y" * 200)


def test_single_line_is_enough() -> None:
    assert load(dom(lines=["agb: ja"])).lines == ("agb: ja",)


# --- abgelehnte Werte -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        pytest.param("http://localhost:9222", id="host-localhost"),
        pytest.param("http://0.0.0.0:9222", id="host-alle"),
        pytest.param("http://10.0.0.5:9222", id="host-fremd"),
        pytest.param("http://evil.example:9222", id="host-name"),
        pytest.param("http://127.0.0.10:9222", id="host-127-0-0-10"),
        pytest.param("http://127.0.0.1.evil.example:9222", id="host-suffix"),
        pytest.param("http://127x0x0x1:9222", id="punkte-nicht-woertlich"),
        pytest.param("http://[::1]:9222", id="ipv6"),
        pytest.param("https://127.0.0.1:9222", id="schema-https"),
        pytest.param("ws://127.0.0.1:9222", id="schema-ws"),
        pytest.param("127.0.0.1:9222", id="ohne-schema"),
        pytest.param("http://127.0.0.1:9222/", id="pfad-schraegstrich"),
        pytest.param("http://127.0.0.1:9222/json/version", id="pfad"),
        pytest.param("http://127.0.0.1:9222?x=1", id="query"),
        pytest.param("http://user@127.0.0.1:9222", id="benutzer"),
        pytest.param("http://127.0.0.1", id="ohne-port"),
        pytest.param("http://127.0.0.1:", id="port-leer"),
        pytest.param("http://127.0.0.1:9", id="port-1-ziffer"),
        pytest.param("http://127.0.0.1:123456", id="port-6-ziffern"),
        pytest.param("http://127.0.0.1:92a2", id="port-buchstabe"),
        pytest.param("http://127.0.0.1:9222\n", id="zeilenumbruch-hinten"),
        pytest.param(" http://127.0.0.1:9222", id="leerzeichen-vorn"),
        pytest.param("http://127.0.0.1:9222 ", id="leerzeichen-hinten"),
        pytest.param("", id="leer"),
    ],
)
def test_cdp_url_with_other_host_scheme_or_path_is_rejected(url: str) -> None:
    with pytest.raises(ValidationError):
        load(dom(cdp_url=url))


@settings(max_examples=200, deadline=None)
@given(st.text(max_size=40).filter(lambda t: CDP_URL.fullmatch(t) is None))
def test_every_cdp_url_outside_the_pattern_is_rejected(url: str) -> None:
    with pytest.raises(ValidationError):
        load(dom(cdp_url=url))


@pytest.mark.parametrize(
    "heading",
    [
        pytest.param("", id="leer"),
        pytest.param("   ", id="nur-leerzeichen"),
        pytest.param("\n\t", id="nur-umbruch"),
        pytest.param("x" * 201, id="201-zeichen"),
    ],
)
def test_heading_outside_limits_is_rejected(heading: str) -> None:
    with pytest.raises(ValidationError):
        load(dom(heading=heading))


@pytest.mark.parametrize(
    "lines",
    [
        pytest.param([], id="leer"),
        pytest.param([""], id="leerer-eintrag"),
        pytest.param(["menge: 2", "  "], id="eintrag-nur-leerzeichen"),
        pytest.param(["x" * 201], id="201-zeichen"),
        pytest.param("menge: 2", id="text-statt-liste"),
    ],
)
def test_invalid_lines_are_rejected(lines: object) -> None:
    with pytest.raises(ValidationError):
        load(dom(lines=lines))


@pytest.mark.parametrize(
    "goal",
    [
        pytest.param(dom(extra="x"), id="fremdes-feld"),
        pytest.param(dom(path="/out/bestellung.txt"), id="feld-von-file"),
        pytest.param(dom(contains=["menge=2"]), id="feld-contains"),
        pytest.param(dom(equals="4862"), id="feld-von-clipboard"),
        pytest.param(dom(script="document.title"), id="feld-script"),
        pytest.param(dom(kind="DOM"), id="kind-gross"),
        pytest.param({k: v for k, v in dom().items() if k != "kind"}, id="kind-fehlt"),
        pytest.param({k: v for k, v in dom().items() if k != "cdp_url"}, id="cdp-url-fehlt"),
        pytest.param({k: v for k, v in dom().items() if k != "heading"}, id="heading-fehlt"),
        pytest.param({k: v for k, v in dom().items() if k != "lines"}, id="lines-fehlt"),
    ],
)
def test_invalid_dom_goal_is_rejected(goal: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        TaskFile.model_validate(task_data(goal))


def test_invalid_dom_goal_in_file_is_value_error(tmp_path: Path) -> None:
    path = tmp_path / "web.json"
    path.write_text(json.dumps(task_data(dom(cdp_url="http://10.0.0.5:9222"))), encoding="utf-8")
    with pytest.raises(ValueError):  # noqa: PT011  (load_task_file meldet ValueError)
        load_task_file(path)


def test_dom_goal_is_frozen() -> None:
    goal = DomGoal.model_validate(dom())
    with pytest.raises(ValidationError):
        goal.cdp_url = "http://10.0.0.5:9222"  # type: ignore[misc]  # frozen: Zuweisung muss scheitern
