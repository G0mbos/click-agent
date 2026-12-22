"""Laden der Generator-Eingaben (docs/SPEC-TRAININGSDATEN.md, Abschnitt 6: Generator).

Unit-Tests für `load_auftraege` und `load_konten`: Normalfall, echte Repo-Dateien, Fehlerpfade.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from click_agent.generator import Auftraege, GeneratorError, Konto, load_auftraege, load_konten

ROOT = Path(__file__).resolve().parents[1]
VORLAGEN = ROOT / "sandbox" / "plans" / "vorlagen"

GUT = "Am {datum} Beleg {beleg}: {text} auf {gegenkonto} über {betrag} €."
GUT2 = "{betrag} € für {text} ({gegenkonto}), Beleg {beleg} vom {datum}."
ANDERS = "Kassenbeleg {beleg}: {betrag} € am {datum}, {text}, Konto {gegenkonto}."


def _yaml(training: list[str], zurueck: list[str], quelle: str = "nutzer") -> str:
    lines = [f"quelle: {quelle}", "training:"]
    lines += [f'  - "{t}"' for t in training]
    lines.append("zurueckgehalten:")
    lines += [f'  - "{t}"' for t in zurueck]
    return "\n".join(lines) + "\n"


def _write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


# --- Aufträge ---------------------------------------------------------------------------------


def test_load_auftraege_reads_training_and_held_out_texts(tmp_path: Path) -> None:
    path = _write(tmp_path, "a.yaml", "# Kommentar\n" + _yaml([GUT, GUT2], [ANDERS]))
    auftraege = load_auftraege(path)
    assert auftraege == Auftraege(quelle="nutzer", training=(GUT, GUT2), zurueckgehalten=(ANDERS,))


def test_load_auftraege_allows_placeholder_used_twice(tmp_path: Path) -> None:
    text = GUT + " Nochmals: {betrag} €."
    auftraege = load_auftraege(_write(tmp_path, "a.yaml", _yaml([text], [ANDERS])))
    assert auftraege.training == (text,)


def test_auftraege_is_frozen(tmp_path: Path) -> None:
    auftraege = load_auftraege(_write(tmp_path, "a.yaml", _yaml([GUT], [ANDERS])))
    with pytest.raises(ValidationError):
        auftraege.training = ()  # type: ignore[misc]  # frozen: Zuweisung muss scheitern


def test_real_auftraege_file_is_from_user_with_three_training_and_one_held_out_text() -> None:
    auftraege = load_auftraege(VORLAGEN / "barbuchung-auftraege.yaml")
    assert auftraege.quelle == "nutzer"
    assert len(auftraege.training) == 3
    assert len(auftraege.zurueckgehalten) == 1
    assert not set(auftraege.training) & set(auftraege.zurueckgehalten)


@pytest.mark.parametrize(
    "fehlender",
    ["{datum}", "{beleg}", "{text}", "{gegenkonto}", "{betrag}"],
)
def test_training_text_missing_a_placeholder_is_rejected(tmp_path: Path, fehlender: str) -> None:
    text = GUT.replace(fehlender, "X")
    with pytest.raises(GeneratorError):
        load_auftraege(_write(tmp_path, "a.yaml", _yaml([GUT2, text], [ANDERS])))


def test_held_out_text_missing_a_placeholder_is_rejected(tmp_path: Path) -> None:
    text = ANDERS.replace("{gegenkonto}", "4910")
    with pytest.raises(GeneratorError):
        load_auftraege(_write(tmp_path, "a.yaml", _yaml([GUT], [text])))


@pytest.mark.parametrize("fremd", ["{konto}", "{Betrag}", "{ datum }", "{}"])
def test_text_with_unknown_brace_placeholder_is_rejected(tmp_path: Path, fremd: str) -> None:
    with pytest.raises(GeneratorError):
        load_auftraege(_write(tmp_path, "a.yaml", _yaml([GUT + " " + fremd], [ANDERS])))


@pytest.mark.parametrize(
    "inhalt",
    [
        'quelle: nutzer\ntraining: []\nzurueckgehalten:\n  - "' + ANDERS + '"\n',
        'quelle: nutzer\ntraining:\n  - "' + GUT + '"\nzurueckgehalten: []\n',
        'quelle: nutzer\nzurueckgehalten:\n  - "' + ANDERS + '"\n',
        'training:\n  - "' + GUT + '"\nzurueckgehalten:\n  - "' + ANDERS + '"\n',
        _yaml([GUT], [ANDERS]) + "extra: 1\n",
        "quelle: nutzer\ntraining: [unclosed\n",
        "- nur\n- eine\n- liste\n",
        "",
    ],
    ids=[
        "training_leer",
        "zurueckgehalten_leer",
        "training_fehlt",
        "quelle_fehlt",
        "unbekanntes_feld",
        "kaputtes_yaml",
        "keine_abbildung",
        "leere_datei",
    ],
)
def test_invalid_auftraege_file_is_rejected(tmp_path: Path, inhalt: str) -> None:
    with pytest.raises(GeneratorError):
        load_auftraege(_write(tmp_path, "a.yaml", inhalt))


@pytest.mark.parametrize("quelle", ["modell", "claude", "Nutzer"])
def test_auftraege_with_other_source_than_user_are_rejected(tmp_path: Path, quelle: str) -> None:
    with pytest.raises(GeneratorError):
        load_auftraege(_write(tmp_path, "a.yaml", _yaml([GUT], [ANDERS], quelle=quelle)))


def test_missing_auftraege_file_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(GeneratorError):
        load_auftraege(tmp_path / "fehlt.yaml")


# --- Konten -----------------------------------------------------------------------------------

KOPF = "code;text;zurueckgehalten"


def _csv(*zeilen: str, kopf: str = KOPF) -> str:
    return "\n".join([kopf, *zeilen]) + "\n"


def test_load_konten_reads_rows_in_order_and_skips_comment_lines(tmp_path: Path) -> None:
    inhalt = "# Kommentar 1\n# Kommentar 2\n" + _csv(
        "4120;Gehälter;nein", "# mitten drin", "4190;Aushilfslöhne;ja", "4910;Porto;nein"
    )
    konten = load_konten(_write(tmp_path, "k.csv", inhalt))
    assert konten == (
        Konto(code="4120", text="Gehälter", zurueckgehalten=False),
        Konto(code="4190", text="Aushilfslöhne", zurueckgehalten=True),
        Konto(code="4910", text="Porto", zurueckgehalten=False),
    )


def test_load_konten_accepts_code_just_above_cash_account(tmp_path: Path) -> None:
    konten = load_konten(_write(tmp_path, "k.csv", _csv("1001;Knapp;nein", "9999;Hoch;ja")))
    assert [k.code for k in konten] == ["1001", "9999"]


def test_real_konten_file_has_35_accounts_with_both_groups() -> None:
    konten = load_konten(VORLAGEN / "barbuchung-konten.csv")
    assert len(konten) == 35
    assert sum(k.zurueckgehalten for k in konten) == 5
    assert all(k.code > "1000" for k in konten)
    assert Konto(code="4120", text="Gehälter", zurueckgehalten=False) in konten


@pytest.mark.parametrize(
    "inhalt",
    [
        _csv("4120;Gehälter;nein", "4190;Aushilfe;ja", kopf="code;text"),
        _csv("4120;Gehälter;nein", "4190;Aushilfe;ja", kopf="code,text,zurueckgehalten"),
        _csv("4120;Gehälter;nein", "4190;Aushilfe;ja", kopf="Code;Text;Zurueckgehalten"),
        _csv("4120;Gehälter;nein", "4190;Aushilfe;ja", kopf="text;code;zurueckgehalten"),
        "4120;Gehälter;nein\n4190;Aushilfe;ja\n",
        "",
        "# nur Kommentar\n",
    ],
    ids=[
        "kopf_zu_kurz",
        "kopf_mit_komma",
        "kopf_gross",
        "kopf_vertauscht",
        "kopf_fehlt",
        "leer",
        "nur_kommentar",
    ],
)
def test_konten_with_invalid_header_are_rejected(tmp_path: Path, inhalt: str) -> None:
    with pytest.raises(GeneratorError):
        load_konten(_write(tmp_path, "k.csv", inhalt))


@pytest.mark.parametrize(
    "zeile",
    [
        "412;Kurz;nein",
        "41200;Lang;nein",
        "41a0;Buchstabe;nein",
        " 4120;Leerzeichen;nein",
        "1000;Kasse;nein",
        "0999;Klein;nein",
        "0001;Sehr klein;nein",
        "4130;;nein",
        "4130;Text {mit} Klammer;nein",
        "4130;Text { offen;nein",
        "4130;Text } zu;nein",
        "4130;Text | mit Spaltentrenner;nein",  # | trennt die Spalten im equals der checks
        "4130;|;nein",
        "4130;Porto;vielleicht",
        "4130;Porto;Ja",
        "4130;Porto;",
        "4130;Porto",
        "4130;Porto;nein;extra",
    ],
)
def test_konto_row_with_invalid_field_is_rejected(tmp_path: Path, zeile: str) -> None:
    inhalt = _csv("4120;Gehälter;nein", "4190;Aushilfe;ja", zeile)
    with pytest.raises(GeneratorError):
        load_konten(_write(tmp_path, "k.csv", inhalt))


def test_duplicate_account_codes_are_rejected(tmp_path: Path) -> None:
    inhalt = _csv("4120;Gehälter;nein", "4190;Aushilfe;ja", "4120;Nochmal;nein")
    with pytest.raises(GeneratorError):
        load_konten(_write(tmp_path, "k.csv", inhalt))


@pytest.mark.parametrize("gruppe", ["ja", "nein"])
def test_konten_without_account_in_one_group_are_rejected(tmp_path: Path, gruppe: str) -> None:
    inhalt = _csv(f"4120;Gehälter;{gruppe}", f"4190;Aushilfe;{gruppe}")
    with pytest.raises(GeneratorError):
        load_konten(_write(tmp_path, "k.csv", inhalt))


def test_missing_konten_file_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(GeneratorError):
        load_konten(tmp_path / "fehlt.csv")


def test_konten_file_not_utf8_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "k.csv"
    path.write_bytes(_csv("4120;Gehälter;nein", "4190;Aushilfe;ja").encode("utf-16"))
    with pytest.raises(GeneratorError):
        load_konten(path)
