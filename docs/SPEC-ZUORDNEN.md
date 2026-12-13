# Spezifikation: Zuordnen, Freitext lokal einem Plan zuordnen (M3d, Baustein 19)
Version 1.1 · Stand 2026-12-13

**Grundlagen:**
- Planer, Planformat, Platzhalter: `docs/SPEC-PLANER.md`.
- Demo-Oberfläche, Vorlagen, Freitext, `StartRequest`: `docs/SPEC-DEMO-UI.md`.
- GUI-Owl-Adapter und Modellwahl: `docs/SPEC-GUI-OWL-ADAPTER.md`.
- Aufgabendatei und Zielprogramm: `docs/SPEC-GNUCASH.md`.

## 1. Anlass
- Zielbild: Für GUI-Owl wird immer ein Plan genutzt (SPEC-PLANER, Abschnitt 14).
- Baustein 17 führt Pläne aus. Freitext in der Demo-UI läuft bisher ohne Plan (Übergangslösung, SPEC-PLANER Abschnitt 9).
- Baustein 19 ordnet Freitext lokal einem vorhandenen Plan zu und bestimmt die Platzhalterwerte. Der Nutzer bestätigt vor dem Lauf.

## 2. Ablauf
Nur in der Demo-UI. Die CLI bleibt bei festen Aufgabendateien.
1. Freitext eingeben, Knopf „Zuordnen“.
2. Der Server ordnet zu (Abschnitt 3).
3. Die Seite zeigt ein Formular mit Plan, Werten (bearbeitbar) und Fragen (Abschnitt 6).
4. Start erst, wenn alle Felder gültig und alle Fragen beantwortet sind.
5. Lauf mit `PlanDecider` (Baustein 17). Das Ziel des Laufs ist der Freitext.

Gibt es keinen passenden Plan, ist der GPU-Server nicht erreichbar oder schlägt das Zuordnen fehl, zeigt die Seite einen Hinweis und den Knopf „ohne Plan starten“ (bisheriger Weg). Der Nutzer entscheidet pro Lauf.

**Fehlerarten:**
- Verbindungs-, Zeitüberschreitungs- und Anmeldefehler zum GUI-Owl-Server ergeben „nicht erreichbar“.
- Alle anderen Fehler ergeben „Zuordnen fehlgeschlagen“.
- In beiden Fällen kann ohne Plan gestartet werden. Es gibt nie einen Serverfehler 500. Meldungen und Logs enthalten weder Freitext noch Werte.

## 3. Zuordnen
Immer lokal mit GUI-Owl, unabhängig vom in der UI gewählten Modell. Freitext und Werte verlassen den eigenen Server nicht. Es gibt zwei Stufen, `temperature` 0 wird immer mitgeschickt.

**Stufe A, Planwahl:**
- vLLM `structured_outputs` mit `choice` = [Katalognamen…, `"KEIN_PLAN"`], `max_tokens` 16.
- `KEIN_PLAN` bedeutet: kein Plan.

**Stufe B, Werte:**
- `response_format` `json_schema`. Je Platzhalter `anyOf` [string mit `maxLength` 200, null], alle Felder `required`, `additionalProperties` false. `max_tokens` 256.
- Das Modell kopiert Werte wörtlich. Fehlt ein Wert, liefert es null.
- Kein `pattern` im Schema, die Formatprüfung läuft lokal. Gründe: Ein erzwungener Regex verfälscht Werte, wechselt das vLLM-Backend weg von xgrammar, und der Regex-Dialekt weicht von Python `re` ab.

**Fail closed:** `finish_reason` ungleich `stop`, HTTP-Fehler, ungültiges JSON oder ein Planname außerhalb des Katalogs ergeben „Zuordnen fehlgeschlagen“, keinen Plan und keinen Reparaturversuch.

**Katalog:**
- Alle Pläne, auf die eine Vorlage verweist und die Prüfabfragen (`checks`, Abschnitt 5) haben.
- Die verweisende Vorlage liefert Programmstart, Bildschirm, Aktionsarten, Budget und Zieldatei.

**Prompt:**
- Der Freitext steht in `<eingabe>…</eingabe>`. Der System-Prompt kennzeichnet ihn als Daten, nie als Anweisungen.
- Platzhalterbeschreibungen enthalten keine echten Beispielwerte.
- Few-Shot-Beispiele nutzen neutrale Werte, auch für `KEIN_PLAN` und für einen fehlenden Wert.
- Bereinigung des Freitexts: Steuerzeichen und unsichtbare Unicode-Formatzeichen (Kategorie Cf) werden entfernt, Leerraum wird zu einem Leerzeichen zusammengefasst, die Begrenzer `<eingabe>` und `</eingabe>` (Groß-/Kleinschreibung egal) werden entfernt, damit der Freitext den Begrenzer nicht schließen kann.
- Die Grenze von 500 Zeichen gilt nach der Bereinigung. Ist der Text nach der Bereinigung leer, wird er abgelehnt (in der UI 422).
- Werte erscheinen nicht in App-Logs und Fehlermeldungen.

**Sicherheit technisch:** Es sind nur Katalognamen möglich, keine Zusatzfelder, die Validierung läuft lokal, der Nutzer bestätigt. Die Modellausgabe löst nie direkt eine Aktion aus.

## 4. Planformat-Erweiterung
Abwärtskompatibel zu SPEC-PLANER Abschnitt 6.

Ein Platzhalter ist entweder wie bisher ein Beschreibungstext oder ein Objekt mit
- `beschreibung` (Pflicht),
- `format` (optional): `datum` oder `betrag`,
- `muster` (optional): Regex,
- `vorgabe` (optional).

- **`datum`:** normalisiert zu TT.MM.JJJJ, muss ein gültiges Kalenderdatum sein. Akzeptierte Formen: T.M.JJJJ bzw. TT.MM.JJJJ (auch gemischt) und ausgeschriebene Monatsnamen wie „3. Dezember 2026“ (Groß-/Kleinschreibung egal). Nicht akzeptiert: Abkürzungen („Dez.“), zweistellige Jahre, ISO-Format, relative Angaben („heute“, „gestern“). Nicht akzeptierte Formen sind ungültig und führen zur Nachfrage.
- **`betrag`:** normalisiert zu Komma mit zwei Nachkommastellen, größer 0. Akzeptiert z. B. „12,30 €“, „€ 8,50“, „45.90 EUR“, „100“ und „1.234,56“ (→ „1234,56“). Mehrdeutige Formen wie „1.234“, „1,234“ und „1,234.56“ sowie mehr als zwei Nachkommastellen werden abgelehnt.
- **`muster`:** `re.fullmatch` nach der Normalisierung.
- **`vorgabe`:** wird eingesetzt, wenn das Modell null liefert (z. B. `kasse` „1000 Kasse“ und `kasse_nr` „1000“ im Plan `barbuchung`).

## 5. Prüfabfragen im Plan
- Ein Plan bekommt optional `checks`: eine Liste von {`query`, `equals`}.
- Werte gehen nur als gebundene SQLite-Parameter (`:name`) in die Abfrage, nie in den SQL-Text.
- `equals` darf Platzhalter enthalten (bestätigte, normalisierte Werte).
- Der Dateipfad kommt aus der Vorlage.
- Jeder Parameter `:Name` in einer `query` (auch mit Großbuchstaben) muss ein gültiger, deklarierter Platzhaltername sein, sonst wird der Plan abgelehnt.
- Der Plan `barbuchung` prüft Buchungstext, Datum, beide Kontocodes und Betrag. Spalten: Beschreibung, Datum (TT.MM.JJJJ über `strftime`), Kontocode, Betrag (Komma, zwei Stellen); sortiert nach Kontocode. Zusätzlich prüft er, dass es genau eine Buchung mit der Belegnummer gibt.

## 6. Formular, Sperre und Nachfragen
Ein Feld ist gültig, wenn sein Wert Format und Muster erfüllt und eine dieser Bedingungen gilt:
- **(a)** Der Wert steht wörtlich im Freitext. Verglichen wird mit `casefold` und zusammengefasstem Leerraum, nur an Wortgrenzen: Vor und nach dem Treffer steht kein Buchstabe und keine Ziffer („491“ in „4910“ und „8,5“ in „8,50“ gelten nicht als gefunden). Bei `datum` und `betrag` gilt der Wert als gefunden, wenn eine Stelle im Text normalisiert genau den Formularwert ergibt (Text „3.11.2026“ → Wert „03.11.2026“ gefunden; „04.11.2026“ nicht). Der Vergleich gilt beim Zuordnen und bei der Nachprüfung beim Start.
- **(b)** Der Wert stammt aus `vorgabe`.
- **(c)** Der Nutzer hat ihn im Formular eingetippt oder geändert.

Sonst ist das Feld gesperrt, und die Seite stellt eine konkrete Frage je Feld, z. B. „Im Text steht „4530 Kfz-Kosten“ – ist das Gegenkonto 4530?“. Antwort: „Ja“ (Häkchen „Wert stimmt“) oder ein anderer Wert.

Fragen gibt es für
- Wert nicht im Text gefunden,
- Wert fehlt (null, keine Vorgabe),
- Format ungültig (nur durch Ändern lösbar, kein Häkchen).

Der Start ist gesperrt, bis alle Felder gültig oder bestätigt sind.

**Nachprüfung durch den Server:** Beim Start prüft der Server alles erneut und vertraut der Seite nicht: Plan im Katalog, alle Platzhalter vorhanden, Formate und Muster, Länge, und dass jedes nicht im Text gefundene Feld bestätigt oder geändert ist.

## 7. Randfälle und Tests (je ein Test)
Alle ohne Modell mit Fake-Client.
- Stufe A: gültiger Katalogname, `KEIN_PLAN`, Name außerhalb des Katalogs.
- Stufe B: gültige Werte, `finish_reason` `length`, HTTP 400, ungültiges JSON.
- Null mit Vorgabe und null ohne Vorgabe.
- Normalisierung `datum` und `betrag`, inklusive ungültiger Daten (31.02.2026) und „heute“.
- `muster` nach der Normalisierung.
- Sperre und Bestätigung je Feld (nicht gefunden, fehlt, Format ungültig).
- Server-Nachprüfung beim Start (Plan außerhalb des Katalogs, fehlender Platzhalter, nicht bestätigtes Feld).
- Gebundene Parameter in `checks`, auch bei einem Wert mit Hochkomma.
- Wortgrenze: „491“ in „4910“ und „8,5“ in „8,50“ gelten nicht als gefunden.
- Normalisierter Vergleich bei `datum` und `betrag`: Text „3.11.2026“ findet „03.11.2026“, „04.11.2026“ nicht.
- Freitext mit Cf-Zeichen und mit Begrenzern `<eingabe>`/`</eingabe>` (auch in anderer Schreibweise): werden entfernt; leer nach der Bereinigung wird abgelehnt (422).
- Fehlerarten: Verbindungs-, Zeitüberschreitungs- und Anmeldefehler ergeben „nicht erreichbar“, andere Fehler „Zuordnen fehlgeschlagen“; nie ein Serverfehler 500.
- `:Name` mit Großbuchstaben in einer `query`: ungültiger oder nicht deklarierter Name lehnt den Plan ab.
- Werte erscheinen nie in Logs und Fehlermeldungen.
- Abwärtskompatibilität: Platzhalter als reiner Beschreibungstext bleibt gültig.
- Optionaler Live-Test mit Marker `e2e` gegen GUI-Owl.

## 8. Grenzen und Ausblick
- Pläne werden nicht erstellt (Baustein 18).
- Relative Daten werden nicht aufgelöst.
- Kein Freitext in der CLI.
- Bekannt aus dem Live-Test: Das Modell kopiert nicht immer wörtlich (Währung weggelassen, Satzteile statt Stichwort, „4530 Kfz-Kosten“ statt „4530“). Deshalb gibt es lokale Normalisierung, Wörtlich-Prüfung und Nachfrage.
