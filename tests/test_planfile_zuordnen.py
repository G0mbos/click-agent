"""Planformat-Erweiterung für das Zuordnen (docs/SPEC-ZUORDNEN.md, Abschnitte 4, 5 und 7).

Festgelegt im Auftrag zu Baustein 19:
- Ein Platzhalter ist ein Text (= Beschreibung, abwärtskompatibel) oder ein Objekt
  `Placeholder(beschreibung, format, muster, vorgabe)`; nicht kompilierbares `muster` und leere
  `vorgabe` sind `PlanError` beim Laden.
- `Plan.checks: tuple[PlanCheck(query, equals), ...] = ()`. Jeder `:` gefolgt von Buchstabe oder
  Unterstrich in `query` (erfasst mit `:([A-Za-z_][A-Za-z0-9_]*)`) muss ein gültiger Name
  (`[a-z_][a-z0-9_]*`) und ein deklarierter Platzhalter sein, sonst `PlanError` (Entscheidung des
  Nutzers 2026-12-13: auch `:Beleg`, `:beleg2X`); `equals` wird wie `text`/`target` streng
  geprüft (nur deklarierte `{name}`, keine losen Klammern).
- `load_plan_file(path)` ist öffentlich und wirft dieselben Fehler wie `load_plan`.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from click_agent.domain.actions import TypeText
from click_agent.planfile import (
    Placeholder,
    PlanCheck,
    PlanError,
    PlanFile,
    load_plan,
    load_plan_file,
)

BASE = """\
plans:
  buchung:
    description: Buchung
    placeholders:
{placeholders}
    steps:
      - kind: type_text
        text: "{{beleg}}"
{checks}"""


def write(tmp_path: Path, placeholders: str, checks: str = "") -> Path:
    path = tmp_path / "plan.yaml"
    path.write_text(BASE.format(placeholders=placeholders, checks=checks), encoding="utf-8")
    return path


def checks_block(query: str, equals: str) -> str:
    return f"""\
    checks:
      - query: {query!r}
        equals: {equals!r}
"""


SIMPLE = "      beleg: Belegnummer"
OBJECT = """\
      beleg: Belegnummer
      datum:
        beschreibung: Belegdatum
        format: datum
      betrag:
        beschreibung: Geldbetrag
        format: betrag
        muster: "[0-9]+,[0-9]{2}"
      kasse:
        beschreibung: Kontoname der Kasse
        vorgabe: 1000 Kasse"""


# --- Platzhalter ----------------------------------------------------------------------------------


def test_text_placeholder_becomes_description(tmp_path: Path) -> None:
    plan = load_plan_file(write(tmp_path, SIMPLE)).plans["buchung"]
    assert plan.placeholders == {"beleg": Placeholder(beschreibung="Belegnummer")}


def test_object_placeholders_are_loaded(tmp_path: Path) -> None:
    plan = load_plan_file(write(tmp_path, OBJECT)).plans["buchung"]
    assert plan.placeholders["datum"] == Placeholder(beschreibung="Belegdatum", format="datum")
    assert plan.placeholders["betrag"].muster == "[0-9]+,[0-9]{2}"
    assert plan.placeholders["betrag"].format == "betrag"
    assert plan.placeholders["kasse"].vorgabe == "1000 Kasse"
    assert plan.placeholders["kasse"].format is None


def test_load_plan_file_returns_plan_file(tmp_path: Path) -> None:
    assert isinstance(load_plan_file(write(tmp_path, SIMPLE)), PlanFile)


def test_text_placeholder_still_works_with_load_plan(tmp_path: Path) -> None:
    """Abwärtskompatibilität (Abschnitt 7): reiner Beschreibungstext bleibt gültig."""
    resolved = load_plan(write(tmp_path, SIMPLE), "buchung", {"beleg": "K-1"})
    assert resolved.steps == (TypeText(text="K-1"),)


def test_load_plan_with_object_placeholders(tmp_path: Path) -> None:
    values = {"beleg": "K-1", "datum": "03.11.2026", "betrag": "8,50", "kasse": "1000 Kasse"}
    resolved = load_plan(write(tmp_path, OBJECT), "buchung", values)
    assert resolved.steps == (TypeText(text="K-1"),)


def test_load_plan_does_not_fill_vorgabe(tmp_path: Path) -> None:
    """`load_plan` bleibt unverändert: Die Vorgabe setzt nur das Zuordnen ein, nicht der Lader."""
    values = {"beleg": "K-1", "datum": "03.11.2026", "betrag": "8,50"}
    with pytest.raises(PlanError):
        load_plan(write(tmp_path, OBJECT), "buchung", values)


@pytest.mark.parametrize(
    "placeholder",
    [
        "      beleg:\n        beschreibung: B\n        format: uhrzeit",
        "      beleg:\n        beschreibung: B\n        muster: '[0-9'",
        "      beleg:\n        beschreibung: B\n        muster: '(?P<x'",
        "      beleg:\n        beschreibung: B\n        vorgabe: ''",
        "      beleg:\n        format: datum",
        "      beleg:\n        beschreibung: B\n        beispiel: K-1",
        "      beleg: 42",
    ],
    ids=[
        "unknown-format",
        "muster-not-compilable",
        "muster-open-group",
        "empty-vorgabe",
        "missing-beschreibung",
        "extra-key",
        "not-text-or-object",
    ],
)
def test_invalid_placeholder_object_is_plan_error(tmp_path: Path, placeholder: str) -> None:
    path = write(tmp_path, placeholder)
    with pytest.raises(PlanError):
        load_plan_file(path)
    with pytest.raises(PlanError):
        load_plan(path, "buchung", {"beleg": "K-1"})


def test_placeholder_is_frozen() -> None:
    placeholder = Placeholder(beschreibung="B")
    with pytest.raises(ValueError, match="frozen"):
        placeholder.beschreibung = "C"  # type: ignore[misc]  # Absicht: frozen prüfen


# --- Prüfabfragen ---------------------------------------------------------------------------------


def test_plan_without_checks_has_empty_checks(tmp_path: Path) -> None:
    assert load_plan_file(write(tmp_path, SIMPLE)).plans["buchung"].checks == ()


def test_checks_are_loaded(tmp_path: Path) -> None:
    query = "SELECT count(*) FROM transactions WHERE num=:beleg"
    path = write(tmp_path, SIMPLE, checks_block(query, "1"))
    assert load_plan_file(path).plans["buchung"].checks == (PlanCheck(query=query, equals="1"),)


def test_equals_may_use_declared_placeholders(tmp_path: Path) -> None:
    query = "SELECT description FROM transactions WHERE num=:beleg"
    path = write(tmp_path, OBJECT, checks_block(query, "{beleg}|{datum}|{betrag}"))
    assert load_plan_file(path).plans["buchung"].checks[0].equals == "{beleg}|{datum}|{betrag}"


@pytest.mark.parametrize(
    ("query", "equals"),
    [
        ("SELECT 1 WHERE :fremd = 1", "1"),  # Parameter nicht deklariert
        ("", "1"),  # leere Abfrage
        ("SELECT 1 WHERE :beleg = 1", "{fremd}"),  # equals mit undeklariertem Platzhalter
        ("SELECT 1 WHERE :beleg = 1", "{beleg"),  # lose Klammer
        ("SELECT 1 WHERE :beleg = 1", "beleg}"),
        ("SELECT 1 WHERE :beleg = 1", "{{beleg}}"),
        ("SELECT 1 WHERE :beleg = 1", "{Beleg}"),  # ungültiger Name
        ("SELECT 1 WHERE :Beleg = 1", "1"),  # Großbuchstabe im Parameter
        ("SELECT 1 WHERE :beleg2X = 1", "1"),
        ("SELECT 1 WHERE :BELEG = 1", "1"),
        ("SELECT 1 WHERE :beleg = 1 OR :_Fremd = 2", "1"),
    ],
    ids=[
        "undeclared-param",
        "empty-query",
        "undeclared-equals",
        "open-brace",
        "close-brace",
        "double-brace",
        "invalid-name",
        "uppercase-param",
        "mixed-case-param",
        "all-caps-param",
        "second-param-uppercase",
    ],
)
def test_invalid_check_is_plan_error(tmp_path: Path, query: str, equals: str) -> None:
    path = write(tmp_path, SIMPLE, checks_block(query, equals))
    with pytest.raises(PlanError):
        load_plan_file(path)


def test_check_with_extra_key_is_plan_error(tmp_path: Path) -> None:
    block = "    checks:\n      - query: SELECT 1\n        equals: '1'\n        params: {}\n"
    with pytest.raises(PlanError):
        load_plan_file(write(tmp_path, SIMPLE, block))


def test_query_parameters_may_repeat_and_mix(tmp_path: Path) -> None:
    query = "SELECT count(*) FROM t WHERE num=:beleg AND d=:datum OR num=:beleg"
    path = write(tmp_path, OBJECT, checks_block(query, "1"))
    assert load_plan_file(path).plans["buchung"].checks[0].query == query


# --- Fehler beim Lesen wie load_plan --------------------------------------------------------------


def test_missing_file_is_plan_error(tmp_path: Path) -> None:
    with pytest.raises(PlanError):
        load_plan_file(tmp_path / "fehlt.yaml")


def test_invalid_yaml_is_plan_error(tmp_path: Path) -> None:
    path = tmp_path / "kaputt.yaml"
    path.write_text("plans: [unclosed", encoding="utf-8")
    with pytest.raises(PlanError):
        load_plan_file(path)


def test_unsafe_yaml_tag_is_plan_error(tmp_path: Path) -> None:
    path = tmp_path / "unsicher.yaml"
    path.write_text("plans: !!python/object/apply:os.system ['echo x']\n", encoding="utf-8")
    with pytest.raises(PlanError):
        load_plan_file(path)


def test_colon_not_followed_by_a_name_is_not_a_parameter(tmp_path: Path) -> None:
    """Nur `:` + Buchstabe/Unterstrich ist ein Parameter; `:%`, `:5` und `::` nicht."""
    query = "SELECT strftime('%H:%M', post_date), 1:5 FROM transactions WHERE num=:beleg"
    path = write(tmp_path, SIMPLE, checks_block(query, "1"))
    assert load_plan_file(path).plans["buchung"].checks[0].query == query


# --- Nachtests aus Mutation Testing: genaue Klammer-Meldung in equals ----------------------------


@pytest.mark.parametrize(
    "equals", ["{", "}", "}{", "{beleg", "beleg}", "{{beleg}}", "{a{beleg}}", "{beleg} }"]
)
def test_brace_error_in_equals_names_the_check(tmp_path: Path, equals: str) -> None:
    path = write(tmp_path, SIMPLE, checks_block("SELECT 1 WHERE :beleg = 1", equals))
    with pytest.raises(PlanError) as caught:
        load_plan_file(path)
    message = "checks[1].equals: einzelne, doppelte oder verschachtelte geschweifte Klammern"
    assert str(caught.value).endswith(message)
