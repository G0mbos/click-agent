# Protokoll: Entscheidungslog

> Wird in **jeder** Claude-Session fortgeführt. Neueste Einträge stehen oben.
> Pro Thema: das Problem, die Ansätze, die Entscheidung mit Grund und die verworfenen Alternativen.
> Es enthält nur Arbeitsweise und Entscheidungswege, keine Lernfragen, Sitzungsnotizen oder persönlichen Angaben.
> Kurze Ergebnisse stehen zusätzlich in `docs/PROJEKT.md` (Entscheidungen bzw. Risiken), Details bleiben hier.
> Geschrieben nur vom Subagent `doku` (D3); Form geprüft von `scripts/check_doku.py` (R2).

**Format:**
```
## JJJJ-MM-TT – Titel
**Problem:** …
**Ansätze:** … (falls es mehrere gab)
**Gewählt:** … (mit sachlichem Grund)
**Verworfen:** … (mit Grund)
**Ergebnis:** eine Zeile mit Messzahlen (optional, z. B. mutmut-Score, Testanzahl)
```

---

## 2026-12-22 – Buchungstext angleichen und Endmessung
**Problem:** `owl-ft` schreibt in Freitextfeldern teils Abkürzungen aus („Betriebsausgaben“ statt „Betriebsausg.“). Die Buchung stimmt, die zeichengenaue Zielprüfung lehnt sie ab. Eine Abnahmeschwelle war noch nicht festgelegt.
**Ansätze:** Den getippten Text vor der Ausführung an den bestätigten Vorgabewert angleichen, wenn er nur in Großschreibung oder ausgeschriebenen Abkürzungen abweicht; die Zielprüfung bleibt zeichengenau.
**Gewählt:** Angleichung im Decider (`docs/SPEC-PLANER.md`, Abschnitt 16). Grund: Gebucht wird der bestätigte Vorgabetext. Abnahmeschwelle: mindestens 28/30 richtig und keine falsche Buchung als Erfolg gemeldet. Hauptmaßstab: Buchung am Ende richtig (`docs/SPEC-MESSREIHE.md`, Abschnitt 12).
**Ergebnis:** Kontrolle (Aufgaben 18 und 24 der Zwischenmessung) 2/2 zeichengenau. Endmessung mit `owl-ft`, Commit 37a7935, 30 neue Aufgaben (Seed 202), nacheinander: 29/30 richtig und zeichengenau (Wilson 95 % etwa 83–99 %), Median 100 s, keine Angleichung nötig, 0 falsche Buchungen als Erfolg gemeldet; Schwelle erfüllt. Fehlschlag Aufgabe 20: Soll und Haben vertauscht (einmal Tab statt zweimal), von der Zielprüfung erkannt, Buchung blieb gespeichert. Details: `docs/BERICHT.md`, Abschnitt 3a.

## 2026-12-22 – Prüfung der Trainingsdaten: wahrscheinliche Ursache für Training 2 bis 4
**Problem:** Die Verschlechterung durch Training 2 bis 4 war nicht erklärt, für Training 4 gar nicht.
**Gewählt:** kein Training 5. Grund: Die Endmessung mit `owl-ft` erfüllt die Abnahmeschwelle.
**Ergebnis:** Wahrscheinlich, nicht bewiesen:
- **Zwei Wege:** Ab Training 2 gab es zwei Wege für dieselbe Buchungszeile. Normal: Datum direkt tippen, Gegenkontofeld anklicken, Reiter mit X schließen. Sonderfälle: Datumsfeld anklicken, Strg+A, Tab zum Gegenkonto, Knopf „Schließen“. Sonderweg in Training 2 bei 72 von 118, in Training 4 bei 36 von 131 Läufen. Alle 8 Läufe von `owl-ft2`, die die Buchungszeile erreichten, nahmen den Sonderweg; alle 5 Fehlläufe von `owl-ft4` klickten nach dem Öffnen zuerst ins Datumsfeld.
- **Export:** Strg+A als `["a","ctrl"]` (die Modelle drückten teils nur „a“) und Umlaute als `\u00e4`, siehe Eintrag „Export der Trainingsdaten“.
- **Einschränkung:** `owl-ft2` und `owl-ft3` wurden nur mit bis zu 3 gleichzeitigen Läufen gemessen, das kann Antworten verändern. `owl-ft4` nacheinander: 1/6, `owl-ft` 6/6 auf denselben Aufgaben.
- **Falsches Konto beim Start:** Beim ersten Schritt auf 6 Startbildern schließen `owl-ft` und `owl-ft4` es in 0 von 6 Fällen. `owl-ft` hat solche Daten nie gesehen, Training 2 enthielt 25, Training 4 12 Beispiele, immer mit Konto 4910. Folge: Der Startbildschirm muss stimmen.

## 2026-12-22 – Export der Trainingsdaten: Tastenreihenfolge und Umlaute
**Problem:** Eine Prüfung aller Trainingsdaten ergab zwei Abweichungen im `<tool_call>`.
- **Tastenreihenfolge:** Strg+A steht in allen Beispielen als `["a", "ctrl"]` (Training 2: 72, Training 4: 36; in Training 1 kommt Strg+A nicht vor). In den Messläufen drückte `owl-ft2` in 4 von 9 Fällen nur „a“, `owl-ft4` in 2 von 10, `owl-ft3` in 0 von 17.
- **Umlaute:** Sie stehen in allen Trainings als `\u00xx` (Training 1: 10, Training 2: 37, Training 4: 38 Beispiele), das Basismodell antwortet mit echten Zeichen. Ein Zusammenhang mit den getippten `%C3%A4` ist möglich, aber nicht belegt.

**Ansätze:** Reihenfolge schon in `Key` ändern; nur im Export ordnen; Daten unverändert lassen.
**Gewählt:** nur im Export ordnen und Umlaute als echte Zeichen schreiben (`docs/SPEC-TRAININGSDATEN.md`, Abschnitt 6). Grund: `Key` wird auch für Bestätigungsregeln und Vergleiche genutzt, dort ist die sortierte Form richtig; die Ausführung setzt Modifier ohnehin zuerst.
**Verworfen:** `Key` ändern (betrifft Policy und Vergleiche); Daten so lassen (der Fehler käme in jedes weitere Training).
**Ergebnis:** Ohne Befund: Der Systemprompt ist gleich wie im Einsatz, der Loss liegt nur auf der letzten Antwort, alle Bilder sind vorhanden, getippte Werte stehen im Auftrag, es gibt keine doppelten Beispiele und keinen Lauf in train und val. Vorhandene Adapter bleiben unverändert, die Reparatur wirkt erst bei neu exportierten Daten.

## 2026-12-22 – Fester Auftragssatz statt weiterem Training
**Problem:** `owl-ft` scheitert in Messung A in 5 von 30 Läufen an der Buchung selbst; 4 davon mit derselben Formulierung („Für das Aufwandskonto …“). Über Messung A und B sind mit „Erfasse eine Barzahlung …“ 18 von 20 Läufen fachlich richtig (ein Lauf mit Exit 0 hatte die Richtung vertauscht), mit „Für das Aufwandskonto …“ 5 von 15.
**Ansätze:** Training 5; zweiter Versuch mit Hinweis nach einem verbotenen Fenster; fester Auftragssatz.
**Gewählt:** fester Auftragssatz im Plan (`docs/SPEC-PLANER.md`, Abschnitt 15) plus Reparatur prozentkodierter Umlaute (`docs/SPEC-GUI-OWL-ADAPTER.md`, Abschnitt 13); lokale Messungen nur noch nacheinander (`docs/SPEC-MESSREIHE.md`, Abschnitt 12). Grund: wirkt ohne Training.
**Verworfen:** Training 5 (ca. 8 h, Ursache der Verschlechterung war offen); zweiter Versuch mit Hinweis (im Zwischenstand kein Lauf mehr im falschen Fenster).
**Ergebnis:** 30 neue Aufgaben (Seed 201, nacheinander): 30/30 richtig, 28/30 zeichengenau; ohne die Wiederholung der Aufgaben 18 und 19 (zuerst an getippten `%C3%A4` gescheitert) 28/30 richtig. 21 Läufe mit von Hand eingesetztem Satz, 9 mit der Umsetzung. Andere Aufgaben als in Messung A, kein direkter Vergleich.

## 2026-12-22 – Training 4: mehr Normalstart-Daten, trotzdem schlechter als owl-ft
**Problem:** Training 2 und die zweite Epoche (`owl-ft2`, `owl-ft3`) waren schlechter als `owl-ft`, weil 62 % der Beispiele aus Sonder-Startzuständen stammten (Eintrag 2026-12-21). Die Zusammensetzung der Daten sollte korrigiert werden: mehr Läufe vom normalen Start, Sonderfälle nur noch zur Hälfte.
**Ansätze:** Neue Normalstart-Läufe: 50 oder 100. Sonderfälle aus Sammlung 2: alle, die Hälfte oder keine. Startpunkt: neu vom Basismodell oder ab Adapter `owl-ft`.
**Gewählt:** 50 neue Normalstart-Läufe, die Hälfte der Sonderfälle, Start ab `owl-ft`. Grund: 50 Läufe genügen, um den Anteil des normalen Starts über die Hälfte zu heben; ab `owl-ft` baut das Training auf dem Modell auf, das 77 % schafft, und dauert ca. 8–10 h statt 16–20 h. Danach als Schranke ein Kurztest mit 6 echten Läufen statt einer vollen Messung. Nach dem Ergebnis bleibt `owl-ft` das Ergebnis des Proof of Concept. Grund: Zwei weitere Trainings (mehr Daten, weiter trainiert) haben das Ergebnis verschlechtert; ein viertes Training ohne Ursachenanalyse wäre ungezielt.
- **Daten (Sammlung 3):** 50 neue Aufgaben vom normalen Start (Generator `--split training --anzahl 50 --seed 31`, Basismodell mit Plan als Hinweis und Treffer-Wächter, 3 parallel), 49 erfolgreich, 1 verworfen (Filter B) → 931 Beispiele. Dazu alle 874 Beispiele aus Training 1 und von den Sonderfällen aus Sammlung 2 je Startzustand 12 Läufe (`aufgeklappt`, `kasse-offen`, `fremdes-konto`; 708 Beispiele), bevorzugt Läufe, die mit Strg+S speichern und das Datum direkt tippen. Gesamt 2513 train, val unverändert (116). Anteil normaler Start 72 % (Training 2: 38 %).
- **Training:** ab Adapter `owl-ft` (checkpoint-110 aus Training 1), 1 Epoche, lr 5e-5, sonst Einstellungen wie Training 1; 158 Schritte, ca. 8 h. Start-Loss 0,134 (Adapter geladen). eval_loss 0,1071 → 0,0914 → 0,0856 → 0,0849 (Auswertung alle 40 Schritte). Adapter `owl-ft4` = checkpoint-158.
- **Kurztest** (6 echte Läufe, Aufgaben 0001–0006 aus Messung A, 3 parallel): `owl-ft4` 2/6, `owl-ft` 5/6 auf denselben Aufgaben. Gemäß der Schranke keine volle Messung.
- **Fehlerbilder `owl-ft4`:** Der Doppelklick auf „1000 Kasse“ gelingt; die Fehler liegen beim Ausfüllen der Buchungszeile: Datum nicht übernommen (2 Läufe), Buchungstext ausgeschrieben statt wie vorgegeben, Kontonummer und Betrag in falschen Feldern, Gegenkonto fehlt, einmal Schleife im Kalender (wiederholter Klick auf „Februar“). Die Harness fing alle 4 Fehlschläge ab (Zielprüfung bzw. Schleifenerkennung); keine falsche Buchung wurde als Erfolg gezählt.
- **Offener Punkt:** Warum verschlechtern zusätzliche Normalstart-Läufe das Ergebnis? Ansatz: die neuen Aufzeichnungen (Sammlung 3) mit denen aus Training 1 vergleichen (Action-Texte, Feldreihenfolge, Tab statt Klick, Datumseingabe).
**Verworfen:** Sofortige weitere Untersuchung und ein neues Training (ca. 30–60 min Analyse plus ca. 8 h Training), weil zuerst die Ursache der Verschlechterung offen ist. 100 statt 50 Normalstart-Läufe sowie alle oder keine Sonderfälle; Neustart vom Basismodell (16–20 h).
**Ergebnis:** `owl-ft4` 2/6 im Kurztest gegenüber `owl-ft` 5/6; `owl-ft` bleibt das eingesetzte Modell (Messung A: lokal 23/30 = 77 %, Sonnet 5.5 28/30 = 93 %). Details: `docs/BERICHT.md`, Abschnitt 5a.

## 2026-12-21 – Training 2 und 3 schlechter als Training 1, Ursache in den Trainingsdaten
**Problem:** Training 2 (Daten Sammlung 1+2: 2288 train, 116 val; Einstellungen wie Training 1 bis auf 1 statt 2 Epochen) ergab den Adapter `owl-ft2` (checkpoint-143, eval_loss 0,0809, eval_token_acc 0,9686, 8 h 32 min). In der Messung war er deutlich schlechter als `owl-ft`: Probe 1/3 (3 parallele Läufe), Messung A nach 6 fertigen Läufen abgebrochen, 1/6 gegenüber 5/6 mit `owl-ft` auf denselben Aufgaben. Fehlerbilder: Betrag in „Empfangen“ (Richtung vertauscht), danach Schleife auf ausgegrautem „Schließen“; Erfolg gemeldet, Ziel fehlt. Eine zweite Epoche (Adapter `owl-ft3`) besserte das nicht.
**Ansätze:** Zweite Epoche als Resume von Training 2, als Neustart mit 2 Epochen (ca. 17 h) oder als neuer Lauf ab dem Adapter checkpoint-143. Für die Ursache: Einstellungen, Format der Anfrage, Bildschirm, Zusammensetzung der Daten.
**Gewählt:** Zweite Epoche als neuer Lauf ab checkpoint-143 von Training 2 mit lr 5e-5 und frischem Lernplan. Grund: Ein Resume entfällt, weil der Lernplan schon bei 0 war; der Neustart mit 2 Epochen hätte ca. 17 h gedauert. eval_loss 0,0875 (Schritt 20) → 0,0779 (Schritt 143, bester). Danach die Ursache untersucht (2026-12-21) und folgende Entscheidungen getroffen:
- **Eingesetztes Modell:** `owl-ft` bleibt (Bericht und Demo unverändert).
- **Maßstab:** das erreichte Ergebnis (Zielprüfung), nicht die Übereinstimmung einzelner Schritte mit den Trainingsdaten; ein anderer Weg zum gleichen Ergebnis ist in Ordnung.
- **Training 4 (geplant):** mehr Läufe vom normalen Start, sodass sie mindestens die Hälfte der Daten ausmachen. Sonderfälle münden in den normalen Weg (z. B. erst das offene Fenster schließen, ab dann wie gewohnt). Anzahl der Läufe und Startpunkt des Trainings sind noch nicht festgelegt.
- **Schranke vor großen Messungen:** ein kurzer Test mit 6 echten Läufen statt Trainingszahlen.
- **Ursache:** die Zusammensetzung der Trainingsdaten.
  - Ausgeschlossen: die Einstellungen (`args.json` identisch bis auf die Epochen), das Format (Training und Einsatz bauen die Anfrage mit derselben Funktion `build_messages`; keine Hinweise oder Notizen in den Daten), der Bildschirm (Bild vor Schritt 3 in Messung und Training identisch).
  - Sammlung 2 brachte 72 verwendete Läufe, alle aus den Sonder-Startzuständen (`aufgeklappt`, `kasse-offen`, `fremdes-konto`), keinen vom normalen Start. Damit stammen 62 % der Trainingsbeispiele aus Situationen, die in Messung A nicht vorkommen. Die Läufe gehen teils anders vor: beim Datum erst das Feld anklicken und Strg+A, drei Ebenen aufklappen, 25 Läufe enden ohne Strg+S, 24 beginnen mit „Schließen“. Das Modell hält die Situationen nicht sicher auseinander und wendet Schritte aus Sonderfällen im Normalfall an.
  - Beleg: Die Anfrage vor Schritt 3 aus den 30 echten Messläufen nachgestellt (temperature 0): Doppelklick auf „1000 Kasse“ bei `owl-ft` 28/30, `owl-ft2` 30/30, `owl-ft3` 10/30.
  - Warum eval_loss besser aussah: Er bewertet jeden Schritt einzeln mit richtig vorgegebenem Verlauf, und rund die Hälfte der Prüfdaten stammt aus den Sonderfällen, auf denen das Modell tatsächlich besser wurde. Im echten Lauf führt ein falscher Schritt in einen unbekannten Zustand.
**Verworfen:** Resume von Training 2 (Lernplan schon bei 0) und Neustart mit 2 Epochen (ca. 17 h). `owl-ft3` als eingesetztes Modell, weil es in Messung A 6/30 erreicht. Die Trainingszahlen (eval_loss, Token-Genauigkeit) als Schranke vor Messungen, weil sie das schlechtere Modell besser bewerteten.
**Ergebnis:** Messung A (30 Aufgaben, Seed 101, 3 parallel) mit `owl-ft3`: 6/30 (20 %), gegenüber `owl-ft` 23/30 (77 %) und Sonnet 5.5 28/30 (93 %). Fehlschläge: 12-mal einfacher statt doppelter Klick auf „1000 Kasse“ (Register öffnet sich nicht, danach Klick auf „Neu“ oder „Bearbeiten“, Harness stoppt am verbotenen Fenster), 8-mal Erfolg gemeldet bei fehlgeschlagener Zielprüfung (2-mal abgelehnt, dann Rückfrage), 4-mal Schleife. Die Harness fing alle Fehlschläge ab, keine falsche Buchung wurde als Erfolg gezählt. Gegenprobe am selben Abend: `owl-ft` schafft 3/3 der von `owl-ft3` verfehlten Aufgaben, die Umgebung ist damit ausgeschlossen. Details: `docs/BERICHT.md`, Abschnitt 5a.

## 2026-12-21 – Sonnet-Vergleich, Messung C2, Serverkosten, Ablauf für Lauf 2
**Problem:** Für den Vergleich lokal gegen Sonnet 5.5 fehlten Zahlen auf denselben Aufgaben. Messung C ist nach Training 2 keine Generalisierung mehr, weil Training 2 die bisherigen C-Startzustände enthält. Wiederholungen bei temperature 0 liefern vermutlich identische Läufe. Die Hardware des GPU-Servers war einer falschen Hetzner-Klasse zugeordnet. Der Ablauf Generator, Sandbox, Video und Ergebnis war manuell.
**Ansätze:** Für das Budget je Sonnet-Aufgabe der bisherige Deckel von 0,30 $ oder ein höherer Deckel. Für Messung C die bisherigen Startzustände oder neue.
**Gewählt:** Die Maßnahmen im Einzelnen.
- **Sonnet-Vergleich:** Dieselben 30 A-Aufgaben (Generator-Split `messung-a`, Seed 101, Werte identisch mit Messung 1), Sonnet 5.5 ohne Plan. Budget je Aufgabe 2,00 $ und 600 s, höchstens 30 Schritte wie lokal, Gesamtdeckel 20 $ (fail closed). Grund: Der Deckel von 0,30 $ brach Sonnet mitten in der Aufgabe ab.
- **Kennzahlen:** Erfolg = Exit 0 und richtige Buchungsrichtung per Datenbank. Dauer aus den Ereigniszeitstempeln, ohne rund 15 s Containerstart.
- **Hybrid:** Nur als Abschätzung aus den gleichen Aufgaben: lokal zuerst, Sonnet nur für die lokal gescheiterten. Das setzt voraus, dass ein Misserfolg erkennbar ist.
- **Wiederholungen:** Bei temperature 0 sind Wiederholungen identisch (Messung E: je Aufgabe 3-mal dasselbe Ergebnis). Messung E und andere Messungen laufen künftig nur 1-mal. Grund: Wiederholungen kosten Zeit, ohne neue Information.
- **Serverkosten:** Die Hardware (RTX 4000 SFF Ada, 20 GB) entspricht dem Hetzner GEX44, nicht dem GEX45. Der GEX45 hat eine RTX PRO 4000 Blackwell (24 GB) und kostet 214 € je Monat netto plus 209 € Setup (Stand 2026-12-21). Die Kosten je Erfolg lokal sind eine Rechnung mit Annahmen im Bericht `docs/BERICHT.md`.
- **Messung C2:** Vier Startzustände, die in keiner Trainingsrunde vorkamen (`bank-offen`, `zwei-register`, `kasse-journal`, `teilweise-aufgeklappt`), Split `messung-c2`, 20 Aufgaben, je 5 reihum. Grund: Training 2 enthielt die bisherigen C-Zustände. Die neuen Zustände sind für den Split `training` gesperrt (Generator und `record --startzustand`). Definition: `docs/SPEC-GNUCASH.md`, Abschnitt 13.
- **Ablauf:** Das Skript `scripts/barbuchung_demo.sh` führt Generator, Sandbox, Video und Ergebnis vollautomatisch aus, entwickelt test-first.
- **Plan für Lauf 2:** Messung von höchstens 1 h mit 3 parallelen Läufen: A mit 30 Aufgaben (Seed 101), C2 mit 20, E 1-mal. B, D und die C-Kontrolle entfallen, ihre Werte aus Lauf 1 bleiben als solche gekennzeichnet. Die Dauer wird zusätzlich an Einzelläufen gemessen, weil Parallelität sie verfälscht.
- **Demo-Video:** Es liegt im Repo unter `docs/media/`, mit Ausnahme in `.gitignore` für `docs/media/*.mp4`.
**Verworfen:** Der Deckel von 0,30 $ für Sonnet, weil er Läufe vor dem Ende abbrach. Messung C mit den bisherigen Zuständen, weil sie nach Training 2 keine unbekannten Zustände mehr prüft.
**Ergebnis:** Sonnet 5.5 ohne Plan 28/30 (Wilson-95 %: 79–98 %), Median 40 s, 9 Schritte, 1,89 $ gesamt, 0,067 $ je Erfolg. Lokal `owl-ft` 23/30 (59–88 %), 98 s, 17 Schritte. Beide Sonnet-Fehlschläge: Großschreibung „Nicht“ im Buchungstext (beide Modelle tippten sie selbst groß; die Autovervollständigung von GnuCash stellte beim Korrekturversuch das gespeicherte große N wieder her), Buchung sonst richtig; dieselben zwei Aufgaben scheiterten auch lokal. Hybrid (Abschätzung): 28/30, Sonnet-Kosten nur für die 7 lokal gescheiterten Aufgaben 0,51 $ (0,018 $ je Erfolg). Details: `docs/SPEC-MESSREIHE.md`.

## 2026-12-21 – D3 ohne Bestätigungsdialog
**Problem:** Die Bestätigung jedes `doku`-Schreibzugriffs im Dialog verhindert längere autonome Arbeitsphasen (Messung, Bericht, Setup-Doku ohne Anwesenheit).
**Gewählt:** `doku` darf ohne Dialog schreiben (allow), alle anderen Agenten bleiben gesperrt (deny D3). Grund: autonomes Arbeiten; der Inhalt bleibt durch die Rolle `doku` und R2 begrenzt.
**Verworfen:** D3 ganz entfernen, weil dann jeder Agent Doku schreiben könnte.
**Ergebnis:** Änderung an `guard.py` mit Tests folgt im selben Branch.

## 2026-12-20 – Zweite Trainingsrunde: Basisplan scheitert, Pläne je Startzustand
**Problem:** Der Probelauf mit `--ein-plan` (Basisplan `barbuchung_nutzer` für die Startzustände aufgeklappt, kasse-offen und fremdes-konto) brach in 10 von 10 Läufen ab („Klick außerhalb des Trefferbereichs nach 10 Versuchen“ bei Plan-Schritt 1 bzw. 2). Der Plan-Runner mit Treffer-Wächter ist starr: Die Trefferbereiche stammen aus der Vorführung eines Startzustands, und Filter B verlangt lückenlos alle Plan-Schritte. Ein Plan passt deshalb nur zu dem Startzustand, in dem er vorgeführt wurde.
**Gewählt:** Je Startzustand eine eigene Vorführung und ein eigener Plan (`barbuchung_nutzer_aufgeklappt`, `barbuchung_nutzer_kasse_offen`, `barbuchung_nutzer_fremdes_konto`). `--ein-plan` bleibt im Werkzeug, wird für die Sammlung nicht genutzt. Grund: Die Pläne müssen den Trefferbereichen ihres Startzustands entsprechen; der Basisplan erreichte 0 von 10.
- **Werte:** Die Werte der Vorführung sind mechanisch durch Platzhalter ersetzt. Vor dem Vorschlagsklick steht „Warten 1.5“, wie in Runde 1.
- **Klickziele:** GUI-Owl benannte sie (20 Vorschläge je Klick, je Vorschlag 8 Prüfklicks gegen den Bereich aus der Vorführung). Ziele, die in mehreren Aufnahmen vorkommen (Datum, Nr, Beschreibung, Schließen, Kasse), wurden über alle betroffenen Bilder geprüft und einheitlich benannt, damit jeder Zustand für dasselbe Ziel denselben Namen trägt. Namen, die die Prüfhilfe (roter Kreis, Zoom) oder Beispielwerte beschreiben, sind aussortiert. Grund der Kreuzprüfung: Der beste Einzelname für das Datumsfeld traf auf einem anderen Bild nur 2 von 8; der übergreifend gewählte Name traf 47 von 48. Die Namen sind vom Nutzer freigegeben.
- **Trefferbereiche:** Das Feld `bereich` ist wie in Runde 1 in die Klick-Schritte eingetragen, da `plan from-recording` es nicht erzeugt.
- **Vorführungen:** In fremdes-konto bleibt der Umweg über „Anlage- u. Kapitalk…“ erhalten. kasse-offen endet ohne Strg+S, weil Speichern dort ausgegraut ist.
**Ergebnis:** Probe mit einer Aufgabe je Startzustand: 3 von 3 erfolgreich (Zielprüfung in der Datenbank bestanden). Danach Sammlung 2 gestartet: 90 Aufgaben, 30 je Startzustand, Seed 302, GUI-Owl-Basismodell, Wächter an.

## 2026-12-20 – Probelauf mit Basisplan vor neuen Vorführungen
**Problem:** Eigene Vorführungen je Startzustand sind Aufwand für den Nutzer. Plan-Schritte für neue Zustände darf Claude nicht formulieren (Herkunftsregel).
**Ansätze:** (a) Basisplan als Hinweis in allen Zuständen verwenden und nur erfolgreiche Läufe behalten. (b) Sofort Vorführungen je Zustand aufnehmen.
**Gewählt:** (a) zuerst als Probelauf (10 Aufgaben je Zustand, Option `--ein-plan`), (b) nur für Zustände mit zu geringer Erfolgsquote (Richtwert unter 3/10). Grund: Das Modell passt den Weg selbst an, die Herkunftsregel bleibt erfüllt (Plan vom Nutzer, Aktionen von GUI-Owl), und Vorführungen werden nur wo nötig aufgenommen. Details: `docs/SPEC-TRAININGSDATEN.md`, Abschnitte 6 und 7a.

## 2026-12-20 – Zweite Trainingsrunde mit Startzuständen
**Problem:** Messung C (0/20) zeigte, dass der gelernte Weg am Startzustand hängt. Die Trainingsdaten der Sammlung 1 stammen aus einem einzigen Startzustand. Pläne für weitere Startzustände dürfen nicht von Claude stammen (Herkunftsregel).
**Ansätze:** (a) Pläne für weitere Startzustände vom Nutzer vorführen lassen, Training neu vom Basismodell. (b) Weitertraining vom Checkpoint `owl-ft` aus. (c) Pläne mit Claude erzeugen.
**Gewählt:** (a). Drei Vorführungen, je eine pro Startzustand (aufgeklappt, kasse-offen, fremdes-konto); Sammlung von 90 neuen Aufgaben (30 je Zustand) zusätzlich zur Sammlung 1; Training neu vom Basismodell auf allen Daten. Danach Messungen A, B, D, E mit den aktuellen Prüfungen und eine neue Messung C mit Startzuständen, die im Training nicht vorkommen und erst nach dem Training festgelegt werden. Umsetzung: `record --startzustand` und Generator-Option `--startzustaende`, siehe `docs/SPEC-TRAININGSDATEN.md`, Abschnitte 3, 6 und 7a. Grund: Pläne müssen vom Nutzer stammen; der Neustart vom Basismodell macht die Ergebnisse mit Training 1 vergleichbar.
**Verworfen:** (b), weil Unterschiede dann nicht eindeutig auf die neuen Daten zurückgehen. (c), weil Ausgaben von Claude nicht als Trainingsdaten dienen dürfen.

## 2026-12-20 – Messung C (anderer Startzustand): 0/20
**Problem:** Der gelernte Weg hängt am Startzustand. Messung C (n=20, Adapter `owl-ft`, ohne Anleitung, Startzustände aufgeklappt, kasse-offen, fremdes-konto) ergab 0/20, je Startzustand 0/7, 0/7, 0/6. Fehlerbilder: verbotene Fenster (9×), verfälschtes Datum, Buchung im Register des falschen Kontos. Details: `docs/SPEC-MESSREIHE.md`, Abschnitt 8.
**Ansätze:** (a) Zweite Trainingsrunde mit Vorführungen aus wechselnden Startzuständen. (b) Das Harness setzt vor jedem Lauf einen festen Startzustand her.
**Gewählt:** (a). Grund: Der Agent soll beliebige vorgefundene Zustände bewältigen. Details der zweiten Runde (Startzustände, Datumseingabe, Fehlerklassen) stehen noch aus.
**Verworfen:** (b), weil ein hergestellter Startzustand genau die Fähigkeit umgeht, die Messung C prüft.
**Ergebnis:** 0/20 (Wilson-95 %: 0–16 %).

## 2026-12-20 – Messung E (Regression): nachtrainiertes Modell gegen Basismodell
**Problem:** Es war offen, ob das Nachtraining auf `barbuchung` ältere Fähigkeiten verschlechtert und ob sich der gelernte Ablauf auf andere Aufgaben überträgt.
**Gewählt:** 11 ältere Aufgaben (10 GnuCash-Aufgaben aus der Messreihe, Taschenrechner), je 3 Läufe ohne Anleitung, Adapter `owl-ft` gegen Basismodell. Grund: gleiche Aufgaben und Läufe für beide Modelle machen die Zahlen vergleichbar.
**Ergebnis:** 12/33 gegen 3/33. Taschenrechner 3/3 gegen 3/3; Bankgebühr, Miete, Tanken je 3/3 gegen 0/3; alle übrigen Aufgaben 0/3 bei beiden. Details: `docs/SPEC-MESSREIHE.md`, Abschnitt 9.

## 2026-12-20 – Zielprüfung der Barbuchung erkannte vertauschte Buchungsrichtung nicht
**Problem:** Die Zielprüfung der Barbuchung verglich Beträge mit `abs()` und ließ eine vertauschte Buchungsrichtung (Kasse +Betrag statt −Betrag) als Erfolg durch. Gefunden durch Messung E (Porto: 3 Läufe mit richtigen Feldern, aber vertauschter Richtung).
**Ansätze:** Prüfung mit Vorzeichen in der Zielprüfung; nur nachträglich per Datenbank auswerten.
**Gewählt:** Prüfung mit Vorzeichen in `barbuchung-nutzer.yaml` (Split der Kasse = −Betrag, Split des Gegenkontos = +Betrag). Messung B wird auf 11/20 korrigiert (ein Lauf, b-0013, buchte in die falsche Richtung); alle Läufe wurden nachträglich per Datenbank geprüft. Messung C lief noch mit der alten Prüfung und wird zusätzlich per Datenbank nach Richtung ausgewertet statt wiederholt. Grund: Die Auswertung per Datenbank liefert dieselbe Aussage wie die neue Prüfung, eine Wiederholung würde nur Laufzeit kosten.
**Verworfen:** Nur nachträgliche Auswertung ohne Änderung der Prüfung, weil künftige Messungen und Trainingsläufe die Lücke sonst erneut enthielten.
**Ergebnis:** A und D unverändert, B 11/20 (55 %, 34–74 %); alle 49 erfolgreichen Vorführungen der Trainingssammlung haben die richtige Richtung. Spezifikation: `docs/SPEC-GNUCASH.md`, Abschnitt 12; `docs/SPEC-MESSREIHE.md`, Abschnitt 7.

## 2026-12-19 – Arbeitsweise: lange Messläufe außerhalb von Claude Code
**Problem:** Claude Code beendet Hintergrundprozesse bei Speichermangel. Lange Messläufe und der SSH-Tunnel zum GPU-Server brachen dadurch ab.
**Gewählt:** Messläufe und Tunnel laufen als eigenständige Prozesse außerhalb von Claude Code. Das Messskript überspringt fertige Läufe (Datei `exit.txt`) und ist damit wiederaufnehmbar. Grund: Prozesse außerhalb von Claude Code werden bei Speichermangel nicht mit beendet.

## 2026-12-19 – Zielprüfung erkannte keine Nebenwirkungen: verbotene Fenster und Zählprüfungen
**Problem:** Die Zielprüfung der Barbuchung erkannte Nebenwirkungen nicht. In 4 Fehlschlägen von Messung 1 hatte der Agent Konten angelegt, ohne dass die Prüfung es bemerkte.
**Ansätze:** Verbotene Fenster im Harness (Abbruch, sobald ein Fenstertitel auf der Sperrliste steht); Zählprüfungen in der Zielprüfung (Anzahl Buchungen und Konten); Aufräumen durch den Harness nach einem Abbruch (Escape, Abbrechen-Klick).
**Gewählt:** Verbotene Fenster (`forbidden_windows`, „Neues Konto“, „Neue Konten“, „Konto bearbeiten“) plus Zählprüfungen (`transactions` = 1, `accounts` = 102). Der Harness bricht ab, bevor etwas Irreversibles passiert, räumt danach aber nicht auf. Grund: Das Vermeiden solcher Fehler ist Aufgabe des Modells (Training).
**Verworfen:** Aufräumen durch den Harness (Escape, Abbrechen-Klick), weil das Vermeiden solcher Fehler beim Modell liegt.
**Ergebnis:** Probelauf bestätigt den Abbruch („(3) Neue Konten …“). Der Kontoentwurf bleibt in der Datei stehen, die Zählprüfung schlägt an. Die Rückfrage „Konto … existiert nicht. Möchten Sie es erstellen?“ hat keinen Fenstertitel; erst der folgende Dialog ist sperrbar. Spezifikation: `docs/SPEC-LAUFKERN.md`, Abschnitt 12, und `docs/SPEC-GNUCASH.md`, Abschnitt 12.

## 2026-12-19 – Messung 1: Lauf ohne Anleitung mit dem Adapter owl-ft
**Problem:** Offen war, ob das nachtrainierte Modell den Workflow `barbuchung` ohne Plan schafft.
**Gewählt:** Läufe mit `--ohne-plan` und Adapter `owl-ft`, Aufgaben mit dem Generator (Seeds 101, 102, 104), Wilson-95-%-Intervall. Grund: Messung A, B und D aus `docs/SPEC-TRAININGSDATEN.md`, Abschnitt 7.
**Ergebnis:** A neue Werte 23/30 (77 %), B zurückgehaltene Konten 12/20 (60 %), D zurückgehaltener Aufgabentext 16/20 (80 %); Basismodell auf 10 Aufgaben aus A: 0/10. Die 19 Fehlschläge verteilen sich auf fünf Fehlerklassen. Einzelheiten und Intervalle: `docs/SPEC-MESSREIHE.md`, Abschnitt 7.

## 2026-12-19 – Nachtraining Lauf 1 durchgeführt
**Problem:** Das Basismodell GUI-Owl-1.5-8B trifft auf den 57 Validierungsschritten nur 12.
**Gewählt:** QLoRA (nf4, LoRA r 8, alpha 32, all-linear, Vision-Teil und Aligner eingefroren, `loss_scale last_round`, lr 1e-4, 2 Epochen) mit ms-swift 4.6.2 auf 874 Trainingsbeispielen; Aufteilung nach Läufen (49 Läufe, 3 davon für val). Grund: Beschluss vom 2026-12-15 (Nachtraining auf einen Workflow); die Aufteilung nach Läufen verhindert, dass Schritte desselben Laufs in train und val liegen.
**Ergebnis:** 110 Schritte, rund 5 h, 14,1 GB VRAM. eval_loss 0,347 → 0,066, Token-Genauigkeit 91,5 % → 97,5 %. Validierung Einzelschritte: Basis 12/57, owl-ft 51/57. Rezept: `docs/SPEC-TRAININGSDATEN.md`, Abschnitt 7.

## 2026-12-17 – Weitere Entscheidungen: Versuche, Ziel-Zeile Schritt 12, Export
**Problem:** Der Wächter ließ pro Schritt 5 Versuche zu; die Ziel-Zeile für Schritt 12 beschrieb die Zielzelle nicht eindeutig; Trainingsdaten fehlte der Export.
**Gewählt:** 10 statt 5 Versuche pro Schritt. Grund: Ein Versuch kostet Sekunden, mehr Versuche heben die Ausbeute. Neue Ziel-Zeile für Schritt 12: sie beschreibt die blau hinterlegte Kontozeile unter der gelben Buchungszeile. Export mit Filter B umgesetzt (`trainingsdaten exportieren`, `docs/SPEC-TRAININGSDATEN.md`, Abschnitt 6).

## 2026-12-17 – Abweichen bei Schritt 12 und 18: Klick-Satz als Hinweis vor dem Bild
**Problem:** Probeläufe wichen bei Schritt 12 (Vorschlagszeile) und Schritt 18 (X am Reiter) ab. Die Diagnose der Anfragen und Antworten zeigte: GUI-Owl hielt die Buchung für fertig und wollte „Speichern“ anklicken (die Klicks landeten daneben auf „Schließen“) oder meldete fertig. Die Klick-Vorgabe stand nur im ältesten Abschnitt des Bildfensters; direkt vor dem Bild standen die eigenen letzten Antworten. GUI-Owl schreibt keine Überlegung vor der Action-Zeile.
**Gewählt:** Der Klick-Satz steht zusätzlich als Hinweis direkt vor dem aktuellen Bild. Grund: Dort wirkt er auf die nächste Antwort, im ältesten Abschnitt nicht.
**Verworfen:** Schritt 18 auf „Schließen“ in der Werkzeugleiste umstellen, weil das auf der falschen Annahme beruhte, GUI-Owl wähle bewusst einen anderen Weg.
**Ergebnis:** 6 von 6 Probeläufen erreichen das Ziel (vorher 0 von 6).

## 2026-12-17 – Warten wird nicht gefragt
**Problem:** GUI-Owl beantwortet Warte-Schritte auch mit der vorgegebenen Aktion als Hinweis fast nie mit `wait`, meist mit `click`.
**Gewählt:** Notlösung: Warten wird nicht gefragt, die geplante Dauer wird ausgeführt. Im Verlauf steht ein mechanischer Eintrag statt „(no valid reply)“. Grund: Kein Rauschen im Kontext der folgenden Schritte.

## 2026-12-17 – Action-Texte für Tasten und Warten: Hinweis statt Verwerfen
**Problem:** Probeläufe mit Wächter und Variante A scheiterten 6 von 6. GUI-Owl liefert bei Warten (Antwort `terminate`) und bei Tab (Antwort `click`, `type` oder `terminate`) keine passende Aktion; die falsche Antwort blieb im Verlauf.
**Ansätze:**
- **(a)** Warten nicht fragen und strikter Abbruch bei Tasten (6273d64): reicht nicht, Tab scheitert weiter.
- **(b)** Action-Zeilen vom Nutzer schreiben lassen: zugunsten von (c) verworfen.
- **(c)** Recherche (`docs/RECHERCHE-TRAINING.md`): Das eigene Verfahren entspricht GUI-Owls „Offline Hint-Guided Rejection Sampling“. Bei Fehlschlag wird die Aktion als Hinweis vorgegeben und das Modell schreibt nur den Text.
**Gewählt:** Tasten und Warten bekommen die geplante Aktion als Hinweis im Ziel, strikter Abbruch nach 5 Versuchen. Eine falsche Aktionsart bei Klicks zählt als Fehlversuch. Logs des Agenten liegen in `out/<id>-agent.log`. Notlösung, falls der Hinweis nicht reicht: feste Action-Sätze je Tastenart vom Nutzer. Grund: Schritte zu verwerfen hieße, dass das Modell die Tasten nie lernt; die Herkunftsregel bleibt erfüllt, weil der Text von GUI-Owl stammt.
**Verworfen:** Schritte mit Tasten und Warten aus den Trainingsdaten streichen, weil das Modell diese Schritte dann nicht lernt.

## 2026-12-16 – Plan aus der Vorführung: Probeläufe mit GUI-Owl, Zielnamen, Filter für Trainingsdaten
**Problem:** Der aus der Vorführung erzeugte Plan `barbuchung_nutzer` gelang mit GUI-Owl zunächst in 0 von 6 Probeläufen. Ursachen: Klicks auf Spaltenüberschriften statt auf die Eingabezellen, Klick auf den Knopf „Buchen“ der Werkzeugleiste statt auf die Zelle der Spalte „Buchen“ (Überschrift abgeschnitten), Vorschlagsliste beim Klick noch nicht sichtbar, mit 3× Tab Betrag in einer neuen leeren Buchung. GUI-Owl klickt trotz temperature 0 nicht in jedem Lauf gleich.
**Ansätze:** Buchungszeile per Tab statt Klick; genauere Zielnamen; Wartezeit; Anzahl Tabs.
**Gewählt:** Genauere Zielnamen (vom Nutzer bzw. GUI-Owl-Vorschläge mit mechanischer Trefferprüfung), neue Aktion `Warten` (1,5 s nach dem Gegenkonto), 2× Tab nach dem Vorschlag. Grund: Klicks bleiben Teil des Workflows, das nachtrainierte Modell soll Eingabezelle und Überschrift unterscheiden lernen. Für die Trainingsdaten zusätzlich Filter Variante B (ganzer Lauf verworfen, wenn ein Klick außerhalb seines Trefferbereichs liegt). Grund: Auch erfolgreiche Läufe enthielten Fehlklicks.
**Verworfen:** Tab statt Klick in der Buchungszeile, weil das Modell das Klicken lernen soll; Variante A (nur den Fehlschritt verwerfen), weil Folgeschritte nach einem Fehlklick nicht mehr zum Bild passen.
**Ergebnis:** 5 von 5 Probeläufen erfolgreich (Zielprüfung bestanden); Klick auf den Vorschlag 2 von 5 im Trefferbereich, X am Reiter 0 von 5.

## 2026-12-15 – Compact-Hook: Übergabe nach Auto-Compact falsch gewählt
**Problem:** Nach einem Auto-Compact zeigte der SessionStart-Hinweis auf eine ältere Übergabe. SessionStart lief vor PostCompact, und Übergaben von Subagents tragen dieselbe Session-ID wie die des Hauptagenten.
**Gewählt:** PreCompact schreibt eine Markerdatei, SessionStart wartet bis zu 10 s auf die passende Übergabe, Übergaben von Subagents bekommen eine Agent-Zeile und werden für den Hauptagenten nie gewählt. Grund: Marker und Agent-Zeile machen die Zuordnung unabhängig von der Hook-Reihenfolge und der Session-ID.
**Ergebnis:** Umsetzung test-first läuft; Spezifikation in `docs/HARNESS-REGELN.md` (K1).

## 2026-12-15 – Richtung Nachtraining: Trainingsdaten aus einer aufgezeichneten Vorführung (Baustein 20)
**Problem:** GUI-Owl-1.5-8B schafft die Barbuchung in GnuCash nicht zuverlässig.
**Ansätze:**
- **Nachtraining** auf genau einen Workflow (`barbuchung`, Nachbau eines BMD-Kundenablaufs) mit Daten aus einer Vorführung.
- **Anleitung selbst schreiben** statt aufzeichnen.
- **Action-Texte** von Claude, von GUI-Owl oder aus festen Vorlagen.
- **Modellwechsel** statt Nachtraining.
**Gewählt:**
- **Nachtraining statt Modellwechsel** auf einen Workflow. Grund: Das Modell läuft lokal, echte Daten verlassen den Rechner nicht.
- **Klicks in der Anleitung.** Grund: Das entspricht dem BMD-Ablauf beim Kunden.
- **Recorder statt geschriebener Anleitung:** Maus und Tastatur werden in der Sandbox aufgezeichnet und mechanisch in Schritte umgewandelt, der Nutzer korrigiert `schritte.txt` und setzt Platzhalter. Grund: Die Schritte entsprechen dem tatsächlichen Ablauf, ohne dass Text von einem Modell stammt.
- **Herkunftsregel:** keine Ausgaben von Claude als Trainingsdaten. Grund: Anthropic Usage Policy und Commercial Terms. Der vorhandene Plan `barbuchung` bleibt außen vor.
- **Action-Texte von GUI-Owl** (MIT-Lizenz), bei schlechter Stichprobe feste Vorlagen pro Aktionsart. Grund: Herkunftsregel.
- **Tab statt Scrollen** im korrigierten Ablauf. Grund: Die Scrollposition ist wackelig.
- **Keine Messreihe mit Sonnet.** Grund: Kosten sparen, weil das Ziel das lokale Modell ist.
**Verworfen:** Claude-Ausgaben als Trainingsdaten (Nutzungsbedingungen).
**Ergebnis:** Recorder (Modus `record`, CLI `record`) umgesetzt; Spezifikation `docs/SPEC-TRAININGSDATEN.md` 1.0.

## 2026-12-14 – Baustein 18 ohne Knowledge Base; Haiku 5.5 löst die GnuCash-Aufgaben, GUI-Owl nicht
**Problem:** GUI-Owl-1.5-8B löste am 2026-12-11 keine der 32 GnuCash-Läufe. Offen war, ob Aufgaben und Aufbau lösbar sind und wie Pläne entstehen, ohne dass Claude echte Werte sieht.
**Ansätze:**
- **Messung Haiku 5.5** auf denselben 32 Läufen (2 Probeläufe plus 5 Prompt-Varianten × 2 Aufgaben × 3): 32/32 Ziel erreicht (Zielprüfung in der Datenbank), Median 12 Schritte und 29 s, gesamt 0,17 $. GUI-Owl-1.5-8B: 0/32. Pläne im Prompt erhöhten bei Haiku die Schritte (15–16 statt 10–12). Folgerung: Aufgabe und Aufbau sind lösbar, GUI-Owl scheitert am Modell.
- **Einordnung:** GUI-Owl-1.5-8B erreicht 52,3 % auf OSWorld-Verified (Herstellerangabe, Einzelmodell ohne Planer), auf OpenComputer (arXiv 2605.19769, 33 fremde Desktop-Programme) nur 5,7 %. Der Vorgänger GUI-Owl v1 wurde laut eigenem Paper per RL in der OSWorld-Umgebung trainiert. Haiku 5.5 hat keinen OSWorld-Verified-Wert; Anthropic nennt 72,4 % auf OSWorld 2.1 (nur der Offline-Teil, 82 Aufgaben, Teilpunkte). Korrektur: Die Angabe „50 Schritte“ für die 8B-Messung von GUI-Owl im Eintrag vom 2026-12-11 ist durch keine Primärquelle belegt; der Wert „72 %“ in der Modelltabelle früherer Einträge meint den Offline-Teil mit Teilpunkten.
- **Nachtrainieren von GUI-Owl:** Claude-Ausgaben dürfen laut Anthropic-Nutzungsrichtlinie ohne Genehmigung nicht zum Training eines Modells verwendet werden; 32 gleichartige Läufe wären zu wenig; Risiko Überanpassung.
- **Offenes Modell mit besserem Transfer:** Qwen3.5-27B (Apache-2.0) erreicht 32,3 % auf OpenComputer, passt aber nur in 4 Bit knapp auf 20 GB VRAM.
- **Baustein 18:** mit oder ohne Knowledge Base bzw. Web-Recherche; Probelauf mit echten oder mit Beispielwerten; Anonymisierung manuell oder automatisch.
**Gewählt:**
- **Ohne Knowledge Base und Web-Recherche.** Grund: erst messen, ob Vorwissen von Claude plus Probelauf und Korrektur ausreicht.
- **Ablauf:** Entwurf, Probelauf, bis 3 Korrekturen.
- **Anonymisierung:** automatisch und lokal durch GUI-Owl, mit Nachprüfung durch den Harness und Freigabe vor dem Senden. Grund: Daten nach außen brauchen eine Bestätigung.
- **Probelauf mit Beispielwerten** von Claude statt mit echten Werten. Grund: Screenshots des Probelaufs gehen bei der Korrektur an Claude.
- **Prüfabfragen** schlägt Claude vor, der Nutzer gibt sie frei.
- **Test:** 7 GnuCash-Aufgaben × 3 Läufe, nur GnuCash. Claude darf Screenshots des Testmandanten sehen (Testdaten).
- **Nachtrainieren vorerst nicht.** Falls später: eigene Demonstrationen oder per Zielprüfung bestätigte GUI-Owl-Läufe. Qwen3.5-27B ist Kandidat für einen späteren Test, noch nicht entschieden.
**Verworfen:** Nachtraining mit Claude-Läufen (Nutzungsrichtlinie, zu wenige Daten, Überanpassung); Probelauf mit echten Werten (Werte wären auf Screenshots an Claude sichtbar).
**Ergebnis:** Spezifikation `docs/SPEC-PLAN-ERSTELLEN.md` 1.0.

## 2026-12-13 – Zuordnen von Freitext zu Plänen: zweistufig mit GUI-Owl, lokale Normalisierung, Sperre mit Nachfrage
**Problem:** Freitext soll lokal einem Plan zugeordnet und Werte sollen extrahiert werden; unklar, ob GUI-Owl-1.5-8B als reines Textmodell das zuverlässig kann.
**Ansätze:** Einstufig (ein Schema mit `anyOf` über alle Pläne) oder zweistufig (Planwahl, dann Werte); Formate im Schema per `pattern` erzwingen oder lokal prüfen; nicht wörtlich gefundene Werte nur markieren oder sperren.
**Gewählt:** Zweistufig; kein `pattern` im Schema, Normalisierung lokal (`format` datum/betrag, `muster`, `vorgabe`); keine echten Beispielwerte im Prompt; Werte, die nicht im Text stehen, sperren den Start, die Seite fragt je Feld konkret nach (bestätigen per Häkchen oder ändern); der Server prüft beim Start erneut. Grund: Formatzwang im Modell erzeugt gültig aussehende falsche Werte; lokale Prüfung ist deterministisch und testbar; ein erfundener Wert darf nicht unbemerkt gebucht werden.
**Verworfen:** Einstufig (größeres Schema, Fehler schwerer zuzuordnen); nur Warnung bei nicht gefundenen Werten (zu leicht zu übersehen); Werte verwerfen statt nachfragen (unnötige Tipparbeit, wenn der Wert stimmt).
**Ergebnis:** Live-Test vor der Spezifikation (16 Freitexte, vLLM 0.34 structured outputs, lokal ohne Kosten): Planwahl 16/16 richtig in ca. 0,2 s, zwei Injection-Versuche ohne Wirkung; Werte immer gültiges JSON in ca. 3 s, aber nicht immer wörtlich (Betrag ohne Währung 5/10, Stichwort als Satzteil 3/10, „4530 Kfz-Kosten“ statt „4530“, Kassenname aus Beispielwert im Prompt übernommen); ungültiges Schema führt zu HTTP 400 „Grammar error“. Spezifikation `docs/SPEC-ZUORDNEN.md` 1.0.

## 2026-12-13 – Planer umgesetzt: strenge Platzhalterprüfung und Übergangslösung in der Demo-UI
**Problem:** Pläne enthalten Platzhalter in geschweiften Klammern. Ein Tippfehler im Plan (falscher Name, lose oder doppelte Klammer) würde sonst als Text ins Zielprogramm eingegeben. Außerdem kann in der Demo-UI der Zieltext einer Plan-Vorlage von Hand geändert werden; eine Zuordnung von Freitext zu Plänen gibt es noch nicht.
**Ansätze:** Ungültige Klammern wörtlich übernehmen, mit Escape (`{{ }}`) erlauben oder alles ablehnen. Demo-UI: geänderten Text trotzdem mit Plan ausführen oder ohne Plan.
**Gewählt:** Ablehnen (`PlanError`, fail closed): Jedes `{…}` in `text`/`target` muss ein deklarierter Platzhalter mit gültigem Namen sein; lose, doppelte und verschachtelte Klammern, ungültige Namen und leere Werte führen zu `PlanError`; kein Escape. Grund: Ein Tippfehler darf nicht unbemerkt eingegeben werden. Demo-UI: unveränderte Vorlage → Lauf mit Plan; geänderter Text → Lauf ohne Plan, bis Baustein 19 Freitext zuordnet. Grund: Ein geänderter Text passt nicht mehr sicher zu den Plan-Werten.
**Verworfen:** Wörtliche Übernahme und Escape, weil wörtliche Klammern in GnuCash-Plänen kaum vorkommen und Fehler sonst unbemerkt blieben.
**Ergebnis:** Probelauf `gnucash-porto-plan` in der Sandbox: 18 Schritte, goal_met, 0 Tokens, $0. Mutation Testing `planfile.py` 130/133, `deciders/plan.py` 78/79, Überlebende äquivalent. Commits 337eccb, 5773641, 85e3e82, a926732, c79b337.

## 2026-12-13 – Reihenfolge der Plan-Bausteine: Ausführen, Zuordnen, Erstellen
**Problem:** Zielbild ist, dass GUI-Owl für jede Eingabe einen Plan nutzt und fehlende Pläne erstellt werden. Das sind drei Teile: Pläne ausführen (Baustein 17), Freitext einem Plan zuordnen (Baustein 19), Pläne erstellen (Baustein 18).
**Gewählt:** 17 → 19 → 18. Grund: Zuordnen läuft lokal und billig (GUI-Owl als Textmodell) und macht vorhandene Pläne sofort für Freitext nutzbar; Erstellen braucht Claude (Web-Recherche, Entwurf) und Probeläufe auf dem Testmandanten. Datenschutz: Zuordnung und Werte bleiben lokal; Claude sieht beim Erstellen nur die anonymisierte Aufgabe; die Werte bestätigt der Nutzer vor dem Lauf.
**Verworfen:** Zuerst Erstellen, weil ohne Zuordnung kein Freitext einen Plan nutzen könnte.

## 2026-12-13 – Übergabe beim Compact erzwingen
**Problem:** Der Auto-Compact verliert den Arbeitsstand. Der Agent sieht den Kontextfüllstand nicht und bemerkt den Compact erst danach; eine Textregel „vorher Übergabe schreiben“ greift deshalb nicht.
**Ansätze:** (A) Hooks schreiben die Übergabe aus der Compact-Zusammenfassung: PreCompact gibt die Gliederung vor, PostCompact speichert, SessionStart weist darauf hin. (B) Warnung bei 80 % über eine Brücke aus Statuszeile und Hook, das Modell schreibt die Übergabe selbst. (C) Kombination aus A und B.
**Gewählt:** A, dazu `idleCompaction: false`. Grund: greift bei jedem Compact, keine Zusatzkosten, nur dokumentierte Schnittstellen, gut testbar.
**Verworfen:** B vorerst, weil die Brücke über die Statuszeile nicht offiziell abgesichert ist, nicht bei jedem Compact greift und das Modell die Warnung übergehen kann. Den Compact blockieren, bis eine Übergabe existiert, weil ein blockierter Auto-Compact den laufenden Request scheitern lassen kann. Den Auto-Compact abschalten, weil die Sitzung am Limit hart endet.
**Ergebnis:** Commits 80ada86 (Tests) und 196a0c4 (Hook und Einstellungen), 120 Tests grün, Coverage 87 %; Praxistest beim nächsten echten Compact.

## 2026-12-13 – Barbuchung in GnuCash vollständig per Tastatur, ohne Modell
**Problem:** GUI-Owl scheiterte bei der Barbuchung an zwei Stellen: am verschachtelten Kontenbaum (SKR03-Vorlage, „1000 Kasse“ liegt unter „Aktiva:Finanzkonten 1“) und an der Zahl der Tabs bis zur Betragsspalte. Anleitungen aus dem Netz (Handbuch, Release Notes, Mailingliste) decken grob 60–70 % des Ablaufs ab; genau diese beiden Stellen fehlen dort.
**Ansätze:** Auf dem Testmandanten in der Sandbox eine reine Tastenfolge ausprobieren, ohne Modell, und mit den SQLite-Prüfungen der Aufgabe `gnucash-porto` kontrollieren.
**Gewählt:** Bei der Planerstellung gilt „Tastatur vor Maus“. Pläne nutzen, wo möglich, Tastenkürzel und Suchdialoge statt Klicks im Baum. Solche Schritte führt der Harness nach SPEC-PLANER selbst aus, ohne Modell. Grund: vorhersagbar und kostenlos. Klick-Schritte mit Grounding durch das Modell bleiben für Schritte ohne Tastenweg. Eine Web-Recherche als erste Stufe der Planerstellung lohnt sich, aber nur zusammen mit einem Pflicht-Probelauf auf dem Testmandanten. Der Suchauftrag nennt Version, Sprache, Kontenvorlage und den Vorrang der Tastatur.
**Verworfen:** einen Plan allein aus Web-Anleitungen übernehmen. Grund: Die vorlagenspezifischen Stellen (Baumtiefe, Spaltennamen, Zahl der Tabs) fehlen dort.
**Ergebnis:** In einem frischen Container lief die Folge am Stück durch (23 Schritte, nur Tasten und Texteingaben); beide SQLite-Prüfungen der Aufgabe waren erfüllt.
- **Folge:** (1) Strg+I („Konto suchen“), Kontoname tippen, Enter. (2) Shift+Tab, Enter: Sprung zum Konto, der Baum klappt dabei selbst auf. (3) Kontonummer tippen (Tippsuche im Baum), Enter: das Register öffnet sich, der Cursor steht im Datum. (4) Datum, Tab, Nummer, Tab, Beschreibung, Tab. (5) Kontonummer, Tab: GnuCash ergänzt den vollen Kontonamen. (6) Tab (Spalte „Empfangen“), Tab (Spalte „Ausgabe“), Betrag, Enter.
- **Fallen** (nur durch Ausprobieren gefunden): Enter direkt nach dem Sprung öffnet das Register „Aktiva“, weil der Sprung die Zielzeile markiert, der Tastaturfokus aber auf der obersten Zeile bleibt; erst die Tippsuche setzt ihn um. Strg+O öffnet eine Datei, kein Konto. Bei einer Kasse heißen die Betragsspalten „Empfangen“ und „Ausgabe“.

## 2026-12-13 – Woher die Pläne kommen: Ausführung und Planerstellung getrennt
**Problem:** GUI-Owl fehlt Programmwissen. Offen war, wie Pläne entstehen, ohne dass Claude echte Daten sieht.
**Ansätze:**
- **(a)** Pläne zur Laufzeit von Claude aus einer lokal anonymisierten Anfrage.
- **(b)** Claude mit Accessibility Tree.
- **(c)** Pläne pro Programm, erstellt auf einem Testmandanten mit erfundenen Daten, mit Web-Recherche als erster Stufe und Probelauf als Prüfung.
**Gewählt:** (c). Pläne werden einmal pro Aufgabentyp erstellt, im Plan stehen Platzhalter. GUI-Owl führt lokal aus, der Harness zählt die Schritte und führt Tippen und Tasten selbst aus. Grund: Echte Daten verlassen den Rechner nie. Geprüfte Pläne lassen sich wiederverwenden. Bestehende Buchungen lassen sich über feste Abläufe mit bekannten Merkmalen finden, z. B. den Suchdialog mit der Belegnummer.
**Verworfen:**
- **(a):** Claude plant blind, ohne Bildschirm. Ein fehlerhafter Plan führt GUI-Owl in die Irre, und das Anonymisieren durch ein 8B-Modell kann Werte übersehen.
- **(b):** Der Baum enthält die sensiblen Inhalte des Programms und zeigt nur sichtbare Elemente.
**Ergebnis:** Spezifikation `docs/SPEC-PLANER.md` (Baustein 17). Die Planerstellung folgt als Baustein 18. Anfragen, die sich nur am echten Bildschirm entscheiden lassen, gehen bei Mehrdeutigkeit als Rückfrage an den Menschen.

## 2026-12-11 – Experiment: Aufgabenvarianten für GUI-Owl
**Problem:** GUI-Owl löste keine GnuCash-Aufgabe; offen war, ob Weltwissen, Programmwissen oder Sprache fehlt.
**Ansätze:** GUI-Owl-1.5-8B-Instruct (Temperatur 0), Aufgaben Porto und Tanken, je 3 Läufe pro Variante. Die Varianten lagen nur außerhalb des Repos und wurden ins Image eingebunden.
- **A:** Original (deutsch).
- **B:** mit allgemeinem Buchhaltungs-Glossar (Buchung zwischen zwei bestehenden Konten, keine Konten anlegen, Barzahlung = aus der Kasse).
- **C:** mit Schritt-Plan für GnuCash (Werte eingesetzt).
- **D:** Englisch mit Glossar.
- **E:** geschärfter Plan (eine Aktion pro Schritt).
**Gewählt:**
- **Zyklus-Erkennung** über wiederkehrende Bildschirmzustände mit Rückmeldung an das Modell (`docs/SPEC-ZYKLUS.md`, Baustein 16). Grund: Alle beobachteten Schleifen kehren in einen früheren Bildschirmzustand zurück.
- **Planer-Baustein:** Der Harness gibt GUI-Owl immer nur den aktuellen Schritt aus einem Plan und zählt selbst mit. Grund: Mit Plan arbeitet GUI-Owl die Schritte ab, überspringt aber Wiederholungen im ganzen Plan.
- **Pläne werden aus erfolgreichen Läufen abgeleitet und geprüft**, nicht von Hand geschrieben. Grund: Ein fehlerhafter Plan führte GUI-Owl zuverlässig in die Irre.
**Verworfen:** Allgemeines Glossar und englische Aufgabentexte als Lösung. Grund: Beide änderten nichts am Ergebnis; es fehlt Programmwissen, nicht Weltwissen oder Sprache.
**Ergebnis:** 0 von 30 Läufen erfolgreich; Wiederholungen einer Variante liefen bei Temperatur 0 gleich.
- **A:** Aufgabe falsch verstanden.
- **B und D:** Irrweg durch Menüs („Geschäft“ → „Verknüpfte Geschäftsdokumente“ → „Schließen“ → von vorn); das Kontoblatt wird nicht gefunden.
- **C:** Tanken bis auf eines richtig gebucht (Datum, Nummer, Text, Konto 4530 gegen 1000 Kasse), aber der Betrag stand unter Einnahme statt Ausgabe, weil „zweimal Tab“ als ein Tab ausgeführt wurde. Porto öffnete das falsche Konto.
- **E:** Porto erneut nur ein Tab und Buchung auf der Gruppe „Finanzkonten 1“ statt „1000 Kasse“. Tanken klappte 29-mal dieselbe Baumgruppe auf und zu, weil der Plan den Kontenbaum falsch beschrieb (1000 Kasse liegt zwei Ebenen tief).
- Die Schleifenerkennung griff beim Auf- und Zuklappen nicht, weil sich der Bildschirm jedes Mal änderte.

## 2026-12-11 – Entscheidungen nach der Probeserie
**Problem:** Die Probeserie (siehe Eintrag „Probeserie und Ursachen des GUI-Owl-Rückstands“) zeigt, dass GUI-Owl an GnuCash keine Aufgabe löst. Offen waren der Zeitpunkt der großen Messreihe, die Modellvariante, der Weg zu Plänen und die Kostenzählung beim Fortsetzen einer Messreihe.
**Gewählt:**
- **Große Messreihe (GUI-Owl gegen Haiku) zurückgestellt.** Grund: Ein Vergleich ist erst aussagekräftig, wenn GUI-Owl überhaupt Aufgaben löst; zuerst wird GUI-Owl verbessert.
- **Think-Variante** (`mPLUG/GUI-Owl-1.5-8B-Think`) kommt als zusätzliche, wählbare Modellvariante dazu; Instruct bleibt wählbar. Grund: Die Variante wurde bei der Modellwahl nie verglichen (keine begründete Entscheidung dagegen), und Nachdenken vor der Aktion zielt auf das Fehlverständnis der Aufgabe.
- **Richtung Planer und Ausführer:** Claude erstellt Pläne vorab nur mit Platzhaltern, GUI-Owl führt aus; echte Werte werden lokal eingesetzt. Grund: Datenschutz (echte Aufgabendaten gehen zur Laufzeit nicht in die Cloud) und VRAM (ein zweites großes Modell passt nicht neben GUI-Owl auf die GPU).
- **Kostendeckel beim Fortsetzen:** Die Kosten abgebrochener oder ungültiger früherer Versuche (ältere `events-*.jsonl` desselben Laufs) zählen zum Deckel. Grund: fail closed, der Deckel darf nicht durch Wiederholungen umgangen werden.
**Verworfen:** Englische Aufgabentexte ohne Messung festlegen. Grund: Beim Taschenrechner (2026-12-10) löste GUI-Owl die englische Aufgabe schlechter als die deutsche; Englisch wird daher als Variante gemessen.

## 2026-12-11 – Probeserie und Ursachen des GUI-Owl-Rückstands
**Problem:** GUI-Owl-1.5-8B löste in einer Probeserie mit dem Mess-Skript (`click-agent eval run`, Baustein 15) keine GnuCash-Aufgabe, Claude Haiku 5.5 dagegen beide.
**Gewählt:** Befunde als Grundlage für die Verbesserung von GUI-Owl festhalten. Grund: Die Ursachen liegen in Aufgabenverständnis, fehlendem Gedächtnis für Sackgassen und der Schleifenerkennung.
**Ergebnis:** Aufgaben gnucash-porto und gnucash-tanken, je 1 Lauf:
- **GUI-Owl-1.5-8B-Instruct:** 0 von 2. Beide `budget_exhausted` nach 30 Schritten (161 s und 164 s), Stillstand 2/30 bzw. 5/30 Schritte.
- **Claude Haiku 5.5:** 2 von 2 `goal_met`, 11 bzw. 12 Schritte (28 s, 38 s), Kosten 0,0047 $ und 0,0051 $.
- **Benchmark-Einordnung:** Die 52,3 % auf OSWorld-Verified gelten für 8B-Instruct mit Standardprogrammen, englischen Aufgaben und 50 Schritten (Thinking-8B 52,9 %). Eine unabhängige Studie auf 33 fremden Programmen (OpenComputer, arXiv 2605.19769) misst für GUI-Owl-1.5-8B 5,7 % (Claude Sonnet 4.6: 64,4 %). Der Rückstand auf fremder Software wie GnuCash ist daher zu erwarten.
- **Adapter:** Das Format entspricht dem offiziellen Code von Mobile-Agent-v3.5 (System-Prompt, Tool `computer_use`, 4 Bilder im Verlauf, Koordinaten 0–1000). Abweichungen vom offiziellen Setup: deutsche Aufgabe, Temperatur 0 statt 0,6/top_p 0,95/top_k 40, Instruct statt Think, 30 statt 50 Schritte, FP8 statt BF16, kein Scroll.
- **Ursache 1, Aufgabe falsch verstanden:** Bei Porto legt GUI-Owl Konten an, statt zu buchen; bei Tanken führt der Weg über Geschäft → Kunden → „Zahlung verarbeiten“.
- **Ursache 2, kein Gedächtnis für Sackgassen:** Bei Tanken wiederholt sich von Schritt 17 bis 30 der Zyklus Klick „Firma“-Feld → Tippen „Firma“ → Klick „Suchen…“.
- **Ursache 3, Lücke in der Schleifenerkennung:** `LoopDetector` (`src/click_agent/core/_loop.py`) schlägt nur an, wenn die letzten 3 Aktionen identisch sind und keine den Bildschirm ändert. Ein Zyklus aus verschiedenen Aktionen, die den Bildschirm jeweils ändern, fällt durch (dieselbe Lücke wie bei der Taschenrechner-Serie vom 2026-12-10).

## 2026-12-10 – Entscheidungen: Wissensdatei, Datenschutz, Dialoge, Messreihe
**Problem:** GUI-Owl scheitert an GnuCash, weil ihm das Programmwissen fehlt. Es braucht einen Ort für dieses Wissen, einen datenschutzkonformen Weg zu Plänen, eine Regel für unerwartete Dialoge und eine feste Messreihe.
**Gewählt:**
- **Wissensdatei:** Eine versionierte YAML-Datei pro Programm (Fenster und Dialoge als Knoten, Aktionen als Kanten, Pläne pro Aufgabentyp mit Platzhaltern). Grund: Bei 1–2 Programmen gibt es nur Dutzende Knoten, die Datei ist per Git-Diff prüf- und freigebbar und ohne Server testbar. AppAgentX mit Neo4j sparte vor allem Schritte (+0,6 Punkte Erfolg).
- **Pläne vorab:** Sie werden einmal pro Aufgabentyp erstellt (von Hand oder von Claude aus erfundenen Beispielen). Zur Laufzeit setzt der Harness die echten Werte lokal ein. Grund: Datenschutz, Mandantendaten gehen nicht an die Cloud. Ein zweites lokales Planer-Modell passt nicht zusätzlich in 20 GB VRAM.
- **Dialoge:** Unbekannte Dialoge werden nie automatisch geschlossen, nur bekannte laut Wissensdatei. Grund: Rückfragen wie „Konto anlegen?“ sind echte Dialoge. Prompt-Abwehr gegen Pop-ups wirkt laut Studie kaum.
- **Kein Fine-Tuning im PoC:** Es braucht einige hundert Trajektorien und Tage bis Wochen Aufwand.
- **Messreihe:** Claude Haiku 5.5 statt Sonnet, Deckel 5 $, 10 Aufgaben × 5 Läufe, siehe `docs/SPEC-MESSREIHE.md`.
**Verworfen:** Neo4j (Aufwand ohne Nutzen bei dieser Größe), Claude als Planer zur Laufzeit (Datenschutz), zweites Planer-Modell (VRAM), Pop-up-Abwehr nur im Prompt (kaum Wirkung).

## 2026-12-10 – Versuch: GUI-Owl mit Schritt-Anleitung in der Aufgabe
**Problem:** Es war offen, ob GUI-Owl an GnuCash erfolgreich wird, wenn die Aufgabe den Weg Schritt für Schritt beschreibt.
**Ansätze:** Aufgabe Porto mit handgeschriebener Anleitung, zwei Läufe.
**Gewählt:** Anleitung im Aufgabentext nicht als Dauerlösung, sondern Programmwissen und Steuerzeichen-Behandlung im Harness weiterverfolgen. Grund: 1 von 2 Läufen erfolgreich (19 Schritte); der zweite scheiterte, weil das Modell den Tabulator als Teil von type_text schickte („K-0815⇥“). Dadurch landete Text im Gegenkonto-Feld, GnuCash fragte „Konto anlegen?“, danach lief eine Wechsel-Schleife bis zum Budget.
**Ergebnis:** Befunde:
- Fehlendes Programmwissen ist der Hauptgrund.
- GUI-Owl ist nicht deterministisch: Beide Läufe waren bis Schritt 9 gleich, danach verschieden.
- Steuerzeichen in type_text müssen im Harness behandelt werden.
- Das Kontobuch ist bei 1280 px breiter als der Bildschirm, die Betragsspalten liegen rechts außerhalb und sind nur per Tab oder Scrollen erreichbar.

## 2026-12-10 – Erste GUI-Owl-Läufe an GnuCash: 0 von 9
**Problem:** GUI-Owl schaffte in 3 Aufgaben × 3 Läufen an GnuCash keinen einzigen Erfolg.
**Gewählt:** Befund als Grundlage für Wissensdatei und Schleifenerkennung festhalten. Grund: Die Ursachen liegen im fehlenden Programmwissen und in der Schleifenerkennung, nicht in der Treffgenauigkeit.
**Ergebnis:** Porto 2× loop_detected, 1× budget_exhausted (30 Schritte); Erlös 3× loop_detected; Lieferant 3× goal_rejected_repeatedly. Ursachen:
- GUI-Owl trifft Elemente präzise, kennt aber den Weg durch GnuCash nicht (öffnet „Neues Konto“ bzw. „Kunden → Zahlung verarbeiten“ statt des Kontobuchs).
- Abwechselnde Muster (Klick A, Text B, Klick A …) erkennt die Schleifenerkennung nicht, weil sie nur drei gleiche Aktionen ohne Bildschirmänderung erkennt.
- Beim Lieferanten stand die Straße im Feld „Name“ der Adresse, die Zielprüfung lehnte zu Recht ab.
- Zum Vergleich: Claude schaffte Porto in 10 Schritten für 0,066 $.

## 2026-12-10 – GnuCash-Praxistest im Wegwerf-Container
**Problem:** Vor dem Bau von Sandbox-Anteil und Aufgaben war offen, ob GnuCash 4.13 im Container deutsch, ohne Startdialog und mit während des Laufs lesbarem Endzustand läuft.
**Gewählt:** Praxistest in einem Wegwerf-Container. Ergebnisse, jeweils mit Folge für die Umsetzung:
- Buchung und Lieferant stehen sofort nach Enter bzw. OK in der SQLite-Datei und sind während des Laufs nur lesend abrufbar; ohne Enter steht nichts darin. Folge: Zielprüfung per SQL auf der laufenden Datei.
- Mit einem glib-Override für den Tipp des Tages gibt es keinen Startdialog.
- Das Konto 1000 Kasse fehlt in der SKR03-Vorlage. Folge: Das Mandanten-Skript ergänzt es.
- Bindings 4.13: Eine neue SQLite-Datei muss erst leer angelegt, dann neu geöffnet und befüllt werden, sonst UNIQUE-Fehler auf books.guid.
- Das slim-Image lässt Übersetzungen weg. Folge: dpkg-Ausnahme für `/usr/share/locale/de`.
- `glib-compile-schemas` braucht das Paket libglib2.0-bin.
- Der Lieferant hat kein Feld „Ort“. Folge: Prüfung über die Adresszeilen.
- Das Fenster startet mit 800×600. Folge: `start.sh` maximiert es per xdotool.
**Ergebnis:** Spezifikation `docs/SPEC-GNUCASH.md`. Offen: Das Buchungsregister ist breiter als der Bildschirm, die Betragsspalten liegen rechts außerhalb.

## 2026-12-10 – Zielprogramm GnuCash gewählt (M3a)
**Problem:** Für den Modellvergleich fehlt ein Zielprogramm nahe an Steuerberater- und Buchhaltungssoftware, das in der Linux-Sandbox läuft und einen maschinell prüfbaren Endzustand hat.
**Ansätze:** Lexware oder DATEV unter Wine, EasyCash&Tax unter Wine, KMyMoney, kivitendo, GnuCash, Eigenbau einer DATEV-ähnlichen Maske.
**Gewählt:** GnuCash 4.13 (GPL, Debian-Paket) mit deutscher Oberfläche, Kontenrahmen SKR03 und Lieferanten-Stammdaten; das SQLite-Backend dient als Prüfgrundlage. Die Basis bleibt Debian bookworm, damit galculator, Chromium und die Kalibrier-Referenz unverändert bleiben. Einstieg mit drei Aufgaben: Porto bar buchen, Erlös mit Umsatzsteuer, Lieferant anlegen. Spezifikation: `docs/SPEC-GNUCASH.md`.
**Verworfen:**
- Lexware und DATEV unter Wine: laut Berichten nicht lauffähig, proprietär.
- EasyCash&Tax: nur über Wine, Stabilität unbelegt.
- KMyMoney: Privatfinanzen, kein Vorteil gegenüber GnuCash.
- kivitendo: Web-Anwendung, kein Desktop-Programm.
- Eigenbau einer DATEV-ähnlichen Maske: vorerst nicht, weil sie eigene Annahmen statt Fremdsoftware testet; bleibt Option.
- Debian trixie mit GnuCash 5.10: Alle Pakete würden wechseln.

## 2026-12-10 – GUI-Owl-Kalibrierung bestanden
**Problem:** Offen war, ob die Fehlklicks aus der Testserie (Verwechslung ×/=, 5–10 px neben der Mitte) von der Koordinaten-Umrechnung kommen.
**Gewählt:** Messung nach `docs/SPEC-GUI-OWL-ADAPTER.md`, Abschnitt 10 (v1.5), Ergebnis grün. Regression über 23 Treffer: x: a = 0,9914, Versatz in der Bildmitte 0,03 px; y: a = 1,0003, Versatz −0,49 px. Trefferquote 23/27 (85 %). Die Umrechnung ist korrekt; zwei Läufe waren identisch (deterministisch). Es bleiben 4 feste Verwechslungen: „=“ → Finish statt Klick, „(“ → „C“, „*“ → Anzeigefeld, „-“ → „AC“ (die Glyphen auf den Tasten sind tatsächlich * und -). Ursache vermutlich der Prompt: Der Agent nutzt den Computer-Use-Prompt (mit terminate), GUI-Owl wird beim Grounding mit einem eigenen Prompt (nur left_click/mouse_move) gemessen. Prompt-Effekt laut Messung Dritter ca. 19 Punkte, FP8 vs. BF16 ca. 2 Punkte (siehe `docs/RECHERCHE-MODELLE.md`).
**Verworfen:** Koordinaten korrigieren, weil weder Faktor noch Versatz messbar sind. Prompt-Optimierung und BF16-Vergleich jetzt nicht weiterverfolgen; Vorrang hat das Zielprogramm (Meilenstein 3a), auf dem die Modelle verglichen werden.

## 2026-12-10 – GUI-Owl-Kalibrierung: Versatz in der Bildmitte
**Problem:** Der zweite Lauf der Kalibriermessung war rot mit x: a = 0,9914, b = 5,54 px (y: a = 1,0003, b = −0,60 px), obwohl der Versatz in der Mitte der Tasten 0,04 px beträgt. `b` hat einen Standardfehler von etwa 6 px, `a` von etwa 0,009. Trefferquote wieder 23/27, dieselben 4 Verwechslungen („=“ → Finish, „(“, „*“, „-“).
**Gewählt:** Versatz in der Bildmitte (640, 400) prüfen: `versatz_x = a · 640 + b − 640`, `versatz_y = a · 400 + b − 400`; Grenzen unverändert (|a − 1| ≤ 0,02, |versatz| ≤ 3 px, mindestens 15 Treffer). Grund: `b` verlängert die Gerade um über 500 px aus dem Messbereich (x ≈ 509–774) heraus; in der Bildmitte liegt der Standardfehler unter 1 px. Spezifikation: `docs/SPEC-GUI-OWL-ADAPTER.md`, Abschnitt 10, Version 1.5.
**Verworfen:** Grenze für `b` lockern, weil das die Ursache (Extrapolation) verschleiert. Versatz am Mittelwert der Tastenmitten, weil er von den Referenzdaten abhängt; die Bildmitte ist fest und leicht nachvollziehbar.

## 2026-12-10 – GUI-Owl-Kalibrierung: Regression nur über Treffer
**Problem:** Die erste Kalibriermessung GUI-Owl an galculator war rot (x: a = 0,80, b = 120 px; y: a = 0,84, b = 50 px), weil die Regression über alle 26 Klicks lief und 3 Verwechslungen (157–316 px daneben) sie verzerrten. Nur über die 23 Treffer ergibt sich x: a = 0,996, b = 1,9 px; y: a = 1,0006, b = −0,75 px. Die Umrechnung ist damit korrekt, es gibt keinen Faktor- oder Versatzfehler. Trefferquote 23/27 (85 %). Fehler des Modells: „(“ → „C“; „*“ und „-“ → Klick bei y = 249 (Anzeigebereich); „=“ → Finish statt Klick. Rechenzeichen sind die Schwachstelle; das passt zur Verwechslung „×“ statt „=“ aus der Testserie.
**Gewählt:** Regression nur über Treffer, mindestens 15 Treffer, Grenzwerte unverändert (|a − 1| ≤ 0,02, |b| ≤ 3 px). Grund: Eine Verwechslung ist ein Modellfehler, kein Umrechnungsfehler, und Ausreißer verzerren die Kleinste-Quadrate-Regression; ein echter Maßstabsfehler von 2 % bleibt bei ca. 50 px breiten Tasten messbar. Spezifikation: `docs/SPEC-GUI-OWL-ADAPTER.md`, Abschnitt 10, Version 1.4.
**Verworfen:** Robuste Regression (Theil-Sen), weil sie schwerer nachvollziehbar ist und nicht in der Standardbibliothek liegt.

## 2026-12-09 – GUI-Owl: Testserie und Abgleich der Koordinaten mit der Referenz
**Problem:** Eine Serie mit 10 Aufgaben × 3 Läufen (nur GUI-Owl, jeder Lauf in eigenem Container) zeigte zwei Fehler. (A) In der englischen Rechner-Aufgabe nennt das Modell „=“ als Ziel, klickt aber auf die ×-Taste; in der deutschen Fassung trifft es „=“. (B) Bei Eingabe über die Tastatur tippt es „56 * 3“, drückt nie `=` oder Enter und meldet Erfolg. Nach jeder Ablehnung wiederholt es denselben Ablauf bis zum Schrittlimit. `LOOP_DETECTED` greift dabei nicht: Ein `finish` wird nicht ausgeführt, `type_text` ändert den Bildschirm, und jede ausgeführte Aktion setzt den Fehlerzähler zurück. Außerdem liegen die Klicks 5–10 px neben der Tastenmitte, und ein Freitext-Ziel in der Web-UI wird nicht geprüft.
**Ansätze:** (a) Bildgröße und Koordinaten-Umrechnung gegen die Referenz prüfen. (b) Klickziel vor dem Klick vergrößert prüfen lassen. (c) Nach wiederholter Ablehnung früh eskalieren oder an Claude übergeben. (d) Inhaltliche Hinweise im Vermerk nach `GOAL_NOT_MET`.
**Gewählt:** (a) zuerst, vor dem Vergleich mit Sonnet, weil ein Umrechnungsfehler den Vergleich verfälschen würde. Ergebnis: Umrechnung und Bildgröße stimmen mit der Referenz (`run_gui_owl_1_5_for_pc.py`, Mobile-Agent-v3.5) überein. GUI-Owl-1.5 gibt Koordinaten im Raster 0–1000 aus, `to_screen` rechnet gleich, und 1280×800 wird weder im Client noch auf dem Server umskaliert (Eingabe-Tokens: ca. 1000 pro Bild bei Kacheln von 32 px). Fehler A ist eine Verwechslung durch das Modell. Ob die 5–10 px zufällig streuen oder systematisch sind, klärt eine Kalibriermessung. `temperature` bleibt 0 (Referenz: 0.6), damit Läufe reproduzierbar sind.
**Verworfen:** (d), weil der Harness damit die Aufgabe selbst lösen würde und der Hinweis nur zu diesem Programm passt. (b) und (c) folgen in M3, falls nach (a) Fehlgriffe bleiben.
**Ergebnis:** Rechner 18/24, Formular 9/9; alle 3 Läufe einer Aufgabe identisch (deterministisch), künftige Serien deshalb mit 1 Lauf je Aufgabe.

## 2026-12-09 – Wiederholt abgelehntes Ziel und Freitext-Ziel
**Problem:** Ein Modell, das wiederholt Erfolg meldet, ohne das Ziel zu erreichen, verbraucht das ganze Schrittbudget. Ein Freitext-Ziel in der Web-UI hat keine maschinelle Prüfbedingung, deshalb wird schon die erste Erfolgsmeldung angenommen.
**Ansätze:** Schleife: Eskalation nach der 2. oder 3. Ablehnung, zusätzlich Zyklen aus mehreren Aktionen erkennen. Freitext: Mensch bestätigt, Prüfbedingung mit eingeben, zweites Modell urteilt, nichts ändern.
**Gewählt:** Nach der 2. Ablehnung eines Laufs (`max_goal_rejections = 2`) geht der Lauf in `BRAUCHT_INPUT`. Grund: Das Modell ist deterministisch, ein weiterer Versuch bringt kaum etwas. Freitext: Meldet das Modell Erfolg, bestätigt der Mensch über die Rückfrage der UI; ein Nein zählt als `GOAL_NOT_MET`. Grund: verlässlich, ohne Kosten, passt zur Eskalation bis zum Menschen.
**Verworfen:** 3. Ablehnung (mehr Schritte ohne Nutzen), Zyklenerkennung (aufwändig, kann bei Aufgaben mit gewollter Wiederholung anschlagen). Prüfbedingung mit eingeben (mehr UI-Felder und Eingaben), zweites Modell (Kosten, nicht verlässlich), nichts ändern (Erfolg bleibt ungeprüft).

## 2026-12-09 – GUI-Owl: abgelehntes „fertig“ wird nicht zurückgemeldet
**Problem:** Im ersten Live-Lauf (Taschenrechner) meldete GUI-Owl ab Schritt 14 wiederholt Erfolg. `GoalCheck` lehnte jedes Mal ab, der Adapter gab `GOAL_NOT_MET` aber nicht an das Modell weiter. Es wiederholte „terminate“ bis zum Schrittlimit. Dazu verwechselte das Modell einzelne Tasten (gleiche Stelle für × und =, „4“ statt „1“ getroffen).
**Gewählt:** Vermerk `(not finished: the goal is not reached yet)` im Verlauf nach `GOAL_NOT_MET` (SPEC-GUI-OWL-ADAPTER Abschnitt 4). Danach Wiederholung mit 2–3 Läufen, einer davon mit englischer Aufgabe, um den Einfluss der Sprache zu sehen.
**Verworfen:** Den deutschen `detail`-Text des Laufkerns durchreichen, weil GUI-Owl vor allem auf Englisch und Chinesisch trainiert ist.

## 2026-12-09 – GUI-Owl-Server: 5 Bilder pro Anfrage
**Problem:** Der Server nahm 2 Bilder pro Anfrage an; damit sieht GUI-Owl nur das aktuelle und ein früheres Bild. Im Training waren es 5 (aktuelles Bild und die letzten 4 Schritte).
**Gewählt:** `--limit-mm-per-prompt {"image":5,"video":0}`, Bildfenster im Adapter konfigurierbar (Standard 5). Grund: Format wie im Training; 5 Bilder à ca. 1000 Tokens passen in 16384 Tokens. Der Speicher der GPU blieb beim Neustart unverändert (17,7 von 20 GB).
**Verworfen:** 2 Bilder beibehalten (weniger Kontext als im Training), 3 Bilder (Vorschlag der Entwickler nur bei Speichermangel).

## 2026-12-09 – Reihenfolge: zuerst Vergleich GUI-Owl gegen Sonnet
**Problem:** Die Zwischenmeilensteine für ein Kanzlei-Zielprogramm standen vor dem Vergleich der Modelle. Damit hätte die Messung auf die Auswahl und den Bau des Zielprogramms gewartet.
**Ansätze:** (A) Zuerst das Kanzlei-Zielprogramm, dann vergleichen. (B) Zuerst GUI-Owl-Adapter und Vergleich auf den vorhandenen Zielen, danach das Kanzlei-Zielprogramm.
**Gewählt:** (B), nacheinander statt parallel. Grund: Die Messung zeigt früh, an welchen Schwächen von GUI-Owl der Harness ansetzen muss; die vorhandenen Ziele reichen dafür. Die Sandbox bleibt Linux.
**Verworfen:** (A), weil der Vergleich das wichtigste offene Ergebnis ist und nicht vom Zielprogramm abhängt.

## 2026-12-09 – Zwischenmeilensteine für ein Beispiel-Zielprogramm
**Problem:** Die Zielgruppe nutzt ältere Kanzlei- und Buchhaltungssoftware, die oft keine API bietet und für Tests nicht zugänglich ist. Die bisherigen Zielprogramme (Web-Formular, Taschenrechner) bilden solche Abläufe nicht ab.
**Gewählt:** Zwei Zwischenmeilensteine vor M2: (1a) ein Beispiel-Zielprogramm auswählen, das typische Software dieser Art nachempfindet, ohne ein bestimmtes Produkt nachzubauen; (1b) es in der Sandbox mit Testdaten und prüfbarem Endzustand bereitstellen. Die Optionen (vorhandene Software installieren oder eigenes Programm bauen) werden vorher recherchiert. Grund: Die Test-Abläufe in M2 sollen der späteren Anwendung nahekommen.

## 2026-12-08 – Branch-Schutz für `main`
**Problem:** Ein Merge mit roten Checks oder ein direkter Push nach `main` war auf GitHub technisch möglich; gesperrt war das nur lokal durch `guard.py` und pre-commit.
**Ansätze:** (1) Branch-Schutz, Admins einbezogen. (2) Branch-Schutz mit Umgehung für Admins. (3) Zusätzlich „strict“ (Branch muss auf dem Stand von `main` sein).
**Gewählt:** (1) ohne „strict“. Merge nur per PR (0 Freigaben, da eigene PRs nicht freigegeben werden können), Pflicht-Checks „Checks (ruff, mypy, pytest)“ und „Secret Scanning (gitleaks)“, kein Force-Push, kein Löschen von `main`; gemergte Branches löscht GitHub automatisch. Das Security Gate ist kein Pflicht-Check, weil es nur mit Label läuft (Kosten).
**Verworfen:** (2), weil der Schutz sonst für den einzigen Bearbeiter nicht greift. (3), weil meist nur ein Branch gleichzeitig offen ist und „strict“ zusätzliche CI-Läufe kostet.
**Ergebnis:** Per GitHub-API gesetzt und nachgelesen.

## 2026-12-08 – Freigabe vor jeder Doku-Änderung
**Problem:** Was in die versionierte Doku kommt, war vor dem Schreiben nicht sichtbar; Abweichungen fielen erst im Diff auf.
**Ansätze:** (1) Vorschau des Textes im Chat. (2) Bestätigungsdialog per Hook. (3) Beides.
**Gewählt:** (3). Der Hauptagent zeigt vor jedem `doku`-Auftrag den genauen Text; `guard.py` fragt bei jedem Schreibzugriff von `doku` auf die Doku nach (ask statt allow, D3). Grund: Die Vorschau zeigt den Zusammenhang, der Dialog stellt sicher, dass nichts ohne Freigabe geschrieben wird.
**Verworfen:** (1) allein, weil nicht erzwungen; (2) allein, weil ohne Überblick vorab.

## 2026-12-08 – Doku nur über den Subagent `doku`
**Problem:** Die versionierte Doku enthielt Inhalte, die keine Entscheidungswege sind (Motivation, Meinungen, Fragen an Claude, Herkunftsangaben). Geschrieben hat der Hauptagent nach Textregeln, nichts hat das erzwungen.
**Ansätze:** (1) Regeln im Text schärfen. (2) Subagent `doku` ohne Sperre. (3) Subagent `doku` plus Erzwingung.
**Gewählt:** (3). Neuer Subagent `doku` (`.claude/agents/doku.md`) als einziger Schreiber (Hook-Regel D3 in `guard.py`); pre-commit-Check `scripts/check_doku.py` (R2) prüft das Protokoll-Format und verbietet Herkunftsformeln. Herkunftsangaben werden ganz gestrichen, weil für den Entscheidungsweg nur der sachliche Grund zählt. Der Altbestand wurde vollständig bereinigt. Grund: Textregeln allein haben das Problem nicht verhindert; der Check prüft nur die Form, den Inhalt steuert die Agentendefinition.
**Verworfen:** (1) und (2), weil nicht erzwungen. Sperrliste privater Begriffe (früher schon verworfen), weil der Inhalt nicht maschinell prüfbar ist.
**Ergebnis:** Tests `96bfedc`/`cfd1244`, Umsetzung `e8cbdf5`; `check_doku` meldete vor der Bereinigung 351 Befunde.

## 2026-12-08 – GPU-Server verfügbar
**Problem:** Meilenstein 3 braucht einen GPU-Server für GUI-Owl-1.5-8B mit vLLM. Bisher war nur die Hardware aus den Anforderungen bekannt (Hetzner GEX45, 24 GB VRAM), nicht geprüft.
**Gewählt:** Den bereitgestellten GPU-Server für Meilenstein 3 nutzen; Zugang per SSH-Schlüssel, Zugangsdaten nicht im Repo. Grund: Die Hardware wurde geprüft und passt für GUI-Owl-1.5-8B.
**Ergebnis:** Der SSH-Zugang funktioniert. Geprüft: Debian 13, Docker 29.10.1, NVIDIA RTX 4000 SFF Ada mit **20 GB VRAM** (nicht 24 GB), NVIDIA Container Toolkit läuft (GPU im Container sichtbar). Mit 20 GB wird es für GUI-Owl-1.5-8B in BF16 (rund 16–17 GB Gewichte) samt KV-Cache und Screenshot-Tokens eng; die Quantisierungsfrage (FP8, AWQ) wird damit wichtiger.

## 2026-12-07 – Repo öffentlich statt Einladung
**Problem:** Das Repo braucht Lesezugriff für Dritte. Bei GitHub Free gibt es für private Repos in einem persönlichen Konto keine Rolle „Read“: Collaborators bekommen immer Schreibrechte.
**Gewählt:** Repo öffentlich gemacht (nach dem Merge von PR #3). Grund: Es enthält nichts Vertrauliches, und die alte Historie, die über die Seiten von PR #1/#2 sichtbar bleibt, ist unkritisch. Vorher lief gitleaks über alle Refs, einschließlich der PR-Refs. Einziger Treffer war der absichtliche Fake-Key aus dem Gate-Gegentest (PR #2, geschlossen).
**Verworfen:** Collaborator (Schreibrechte, kein Branch-Schutz im privaten Repo), GitHub-Organisation mit Rolle „Read“ (Mehraufwand) und ein neues Repo ohne die alten PR-Seiten (Historie unwichtig).
**Ergebnis:** Im öffentlichen Repo ist Branch-Schutz auch mit GitHub Free möglich.

## 2026-12-07 – Security Gate: PR zu groß, Befund Hook-Start, Gate nur auf Label
**Problem:** Drei Punkte beim Security Gate:
- **PR #3 zu groß:** Die GitHub-Diff-API liefert 406, sobald ein Diff mehr als 20.000 Zeilen hat; dieser hatte etwa 36.000.
- **Befund MEDIUM auf PR #4 (Hook-Start fail open):** Laut Recherche ist `onFailure: "block"` laut Doku ab v2.1.295 schon fail closed; der Befund war also größtenteils unbegründet.
- **Kosten:** Das bezahlte Gate lief bei jedem PR und war zu teuer.
**Gewählt:**
- **Gate nur noch mit Label.** Grund: Kosten. Daraus folgt: Die zunächst gewählte Teilung in 3 gestapelte PRs (PR #4 als Teil 1) entfällt, PR #4 wird geschlossen, alles geht über PR #3.
- **Hook-Start:** zusätzlich eine Startprüfung in `guard.py` und die Mindestversion dokumentieren, für klare Meldungen.
**Verworfen:** den Workflow auf lokalen Diff umbauen (Gate-Änderung, Review zu groß); das Gate überspringen; uv als Starter (langsamer Start, neue Abhängigkeit im PATH); Shell-Wrapper `|| exit 2` (deckt Timeout nicht ab); den Gate-Job entfernen (schwer wieder einzuschalten); den ganzen Workflow deaktivieren (dann laufen auch die kostenlosen Checks nicht).

## 2026-12-07 – Repo für die Weitergabe vorbereiten
**Problem:** Das Repo soll weitergegeben werden. Die Doku enthielt persönliche Notizen, Lern-Fragen und veraltete Statusangaben, die README war veraltet, die Commits trugen eine Schuladresse.
**Gewählt:**
- Baustein 12 vor dem Cleanup fertig gemacht, weil schon Code existierte.
- Protokoll zum Entscheidungslog umgebaut; versionierte Doku enthält nur Arbeitsweise und Entscheidungswege.
- `LERNPLAN.md` und `LESELISTE.md` aus Git genommen (bleiben lokal), `SPEC-CHAT.md` gelöscht (Chat verworfen).
- Subagent-Definitionen (researcher, test-writer, developer, verifier) und Delegationsregeln ins Repo, damit die Arbeitsweise nachvollziehbar und wiederholbar ist.
- README auf Englisch, ohne Lizenz (alle Rechte vorbehalten).
- **Historie bereinigt nachgebaut:** Jeder Commit bleibt einzeln erhalten, mit gleicher Reihenfolge, gleichem Datum und gleicher Nachricht. Mit git-filter-repo werden die Autor-Adresse vereinheitlicht, `Claude-Session`-Zeilen aus den Nachrichten entfernt, Lernplan, Leseliste und SPEC-CHAT aus allen Commits genommen und private Textstellen früher Doku-Stände ersetzt.
  - Absicherung: Backup als git-Bundle, ein Prüfskript über jeden Commit (Sperrliste, Adressen), identischer Endstand (`git diff` leer), gleiche Struktur (Anzahl, Datum, Betreff). Hash-Verweise in diesem Protokoll wurden auf die neuen Hashes umgeschrieben.
  - Bestehendes Repo mit einmaligem manuellem Force-Push auf `main`. Regel und Guard bleiben unverändert.
- Bereinigung einmalig von Hand.
**Verworfen:** Ein neues Repo, weil damit die alten Commits, die über die PR-Seiten #1 und #2 weiter abrufbar bleiben, wirklich weg gewesen wären; dieser Rest wird bewusst in Kauf genommen. Sperrliste privater Begriffe per pre-commit, weil ein Doku-Agent später so eingestellt werden soll, dass er Persönliches, Lern-Fragen und Sitzungsnotizen automatisch aus der versionierten Doku heraushält.

## 2026-12-07 – Erste echte Läufe mit Baustein 11; Rückfrage über die Web-UI (Baustein 12)
**Problem:**
- Der Web-Lauf (Haiku, toolset browser) war erfolgreich: Das Formular wurde über Refs ausgefüllt, Bestellen bestätigt, die Danke-Seite erkannt. Im Terminal standen aber viele harmlose D-Bus-Meldungen von Chromium, und die Rückfrage ging darin unter.
- Im Modus `ui` hat der Rechner-Lauf richtig gerechnet (Anzeige 4862). Die Zwischenablage-Prüfung meldete trotzdem „nicht erreicht“, Claude fragte deshalb per `ask_human` nach. Das Verhalten bei Unsicherheit stimmte also.
- `out/events.jsonl` wächst über alle Läufe hinweg.
- **Ursache des Prüffehlers beim Rechner:** Die Vermutung x11vnc war falsch. Belegt im Container: `xclip -i` läuft im Hintergrund weiter und hält die Pipes von `subprocess.run(capture_output=True)` offen. Nach 5 s gibt es eine Zeitüberschreitung, die Prüfung liefert fail closed `False`, und zwar in jedem Modus.

**Gewählt:**
- Rückfragen des Agenten in der Web-UI beantworten, nicht im Terminal; einfach gehalten, mit wenigen Tests.
- `HumanGate.ask`: Mit einer Antwort läuft der Lauf weiter, ohne Antwort endet er wie bisher in `BRAUCHT_INPUT`. Die Antwort geht als `tool_result` an Claude.
- Die Logs der Programme kommen in `out/<aufgabe>-app.log`, die Konsole gibt sofort aus (flush).
- Pro Lauf gibt es eine eigene Ereignisdatei.
- Spezifikation: `docs/SPEC-RUECKFRAGE.md`.
- **Prüfung Rechner:** `CommandRunner.run_detached` mit stdout und stderr auf `DEVNULL` zum Leeren der Zwischenablage. Dazu werden alle gefundenen Fenster-IDs der Reihe nach probiert, weil kurz ein zweites galculator-Fenster sichtbar sein kann (Spezifikation Abschnitt 3).

**Verworfen:** eine neue Sitzung starten, in der die Antwort im Ziel steht. Grund: Der Bildschirmzustand ginge verloren.

## 2026-12-07 – Zuschnitt von `browser_toolset` (Baustein 11)
**Problem:** Vor der Spezifikation waren vier Punkte offen: Herkunft des Baums, Umfang der Befehle, Schutz von „Bestellen“, Art der Umschaltung.
**Gewählt:**
- **Der Baum ist Teil der Beobachtung.** Die Umgebung liefert Screenshot und Baum, der Adapter beantwortet `read_page` daraus. Lesen kostet keinen Schritt.
- **Befehle: minimal plus Koordinaten.** `read_page`, `get_page_text`, `screenshot`, `left_click` (Ref **oder** Koordinate), `form_input`, `type`, `key`, `wait`.
- **„Bestellen“ wird über eine Regel mit Rolle und Name geschützt** (Klick über Ref). Für Klicks auf Koordinaten bleibt die bestehende Region, die Enter-Regel bleibt auch.
- **Grundsatz:** Im Web zuerst der Baum. Reichen DOM und Baum nicht, nimmt Claude Screenshots. Desktop-Programme bekommen Screenshots.
- **Kein A/B-Vergleich mehr.** Das ersetzt die Entscheidung „Umschaltbar“ aus dem Eintrag unten. Gemessen wird stattdessen, wie oft Claude auf Koordinaten ausweicht. Grund: einfacher, eine Vorlage, keine doppelten Messkosten.
**Verworfen:** `read_page` als eigener Schritt im Laufkern (mehr Umbau, verbraucht Schrittbudget); nur Refs; zusätzliche Netzwerk-Sperre (mehr Code); das Element unter dem Punkt bestimmen (mehr Code).
**Ergebnis:**
- Spezifikation `docs/SPEC-BROWSER-TOOLSET.md`.
- Der test-writer hat 15 Lücken in der Spezifikation gefunden. Sie sind konservativ entschieden in Version 1.1, Abschnitt 12, darunter: Freitext behält `cdp_url`, ein `FillRef` mit Zeilenumbruch zählt als Enter, nach Fehlern kein Bild.
- Ein Property-Test war nicht erfüllbar, weil ein leerer Text kein gültiges `TypeText` ist. Der test-writer hat ihn korrigiert.
- Container-Smoke ohne API-Kosten: Der Baum bekommt Refs für alle Felder; das Formular lässt sich über Refs ausfüllen und abschicken, danach meldet `DomGoalCheck` True; der Viewport ist 1280×800, die Region passt also weiter.
- Eine Zahl wie 3.0 im `form_input` wird zu „3.0“. Das ist bewusst so gelassen, weil Claude ganze Zahlen schickt.

## 2026-12-07 – Claude bekommt auf der Website den Accessibility Tree
**Problem:** Bisher las nur der Harness den DOM-Text, und das nur zur Zielprüfung. Das Modell sah nur Screenshots.
- **Widerspruch:** Die Leitlinie „Struktur vor Pixeln“ (`docs/PROJEKT.md`) und Anthropics Doku („read the tree before you screenshot“) bevorzugen beide den Baum.
- **Abgrenzung:** Das Modell bekommt den Accessibility Tree, nicht das rohe HTML, damit versteckter Text keine Anweisungen einschleust.

**Gewählt:**
- **Anthropics `browser_toolset`.** Claude liest den Baum und handelt über Element-Refs.
- **Umschaltbar.** Der Weg „nur Screenshots“ bleibt für den A/B-Vergleich. (Später ersetzt, siehe Eintrag „Zuschnitt von `browser_toolset`“.)
- **Abgleich mit den Anforderungen:** Für das Web nennt es „Playwright mit Accessibility Tree statt reiner Screenshots“. Für den Desktop sind Screenshots vorgesehen, denn GUI-Owl arbeitet auf Screenshots. Daraus folgt: Für das Bestellformular nutzen wir den Baum, für galculator Screenshots.
- **Für beide Modelle:** Lesen und Handeln über den Baum (Playwright-Executor, Aktionen über Refs) bauen wir modellunabhängig. Claude bekommt den Baum über `browser_toolset`, GUI-Owl bekommt ihn in M2 als Text im Prompt. Grund: Nur so ist der Vergleich zwischen lokalem Modell und Sonnet fair.
- Die genaue API von `browser_toolset` klärte der `researcher` (`docs/RECHERCHE-BROWSER-TOOLSET.md`), danach folgte die Spezifikation (Baustein 11).

**Verworfen:** den Baum als Text neben dem Screenshot mitzuschicken (dann blieben Klicks per Koordinate, und jeder Schritt kostet Tokens); den Screenshot-Weg ersetzen (dann ist kein Vergleich möglich); den Baum nur für Claude (der Vergleich wäre unfair).

## 2026-12-07 – Kein Chat; Web-Ziel über den DOM prüfen
**Problem:** Das Vorgehen war zu kompliziert. Ein Chat ist nicht nötig, gebraucht wird ein Web-Ziel, das über den DOM geprüft wird.
**Gewählt:**
- **Chat verworfen.** Die Spezifikation Chat bleibt nur als Archiv in der Git-Historie.
- **DOM-Check prüft die Danke-Seite mit allen Werten**, also: ausgefüllt **und** abgeschickt.
- **Der DOM ersetzt die Datei `/out/bestellung.txt`.** Pro Programm gibt es damit genau eine Prüfung: Web über den DOM, Rechner über die Zwischenablage.
- Umsetzung: Chromium mit CDP nur an 127.0.0.1, Playwright liest den gerenderten Text, nur der Harness sieht ihn. Spezifikation: `docs/SPEC-WEB-DOM.md` (Baustein 10).
**Verworfen:** nur die Formularfelder prüfen (dann zählt das Absenden nicht); beide Prüfungen behalten (mehr Code bei kaum mehr Sicherheit).
**Ergebnis:**
- Chromium startet im Container nur mit `--no-sandbox`. Das ist vertretbar, denn der Container ist die Sandbox.
- Der Playwright-Treiber braucht `libatomic1`. Ohne das Paket meldete der Check still `False`, er war also fail closed.
- Die Übersetzen-Leiste ist mit `--disable-features=Translate` abgeschaltet.
- Die Region des Knopfs „Bestellen“ ist für Chromium neu vermessen (y 565).
- Drei Property-Tests liefen nicht wegen des Hypothesis-Health-Checks (Fixture); der test-writer behebt das.

## 2026-12-07 – Genau zwei Zielprogramme: Web und Taschenrechner
**Problem:** Der Agent soll auf genau 2 Zielprogramme begrenzt werden: eines im Web, eines als Taschenrechner. Bisher gab es das Web-Bestellformular und den Texteditor Mousepad.
**Ansätze:**
- Taschenrechner statt Mousepad oder zusätzlich.
- Freitext nur in den beiden Programmen oder nur feste Aufgaben.
- Rechner: galculator oder gnome-calculator.
**Gewählt:**
- Der Taschenrechner **ersetzt** Mousepad.
- **Freitext ist erlaubt, aber nur im gewählten der beiden Programme.**
- Rechner: **galculator**. Er ist klein und braucht keine GNOME-Pakete im Image.
- **Prüfung beider Art:** Aufgabe 127 × 48 − 1234 = 4862, nur das Ergebnis zählt. Anthropics Quickstart hat keinen objektiven Prüfer; dort meldet das Modell selbst den Erfolg, und der Mensch beurteilt das Ergebnis. Wir übernehmen die Meldung des Modells und prüfen **zusätzlich** objektiv; der Unterschied zwischen beidem wird ein Messwert.
- Weg der objektiven Prüfung: **Zwischenablage** (Strg+C in galculator, dann `xclip`). Beides im Container getestet.
- Spezifikation: `docs/SPEC-RECHNER.md`. Der Chat wird zu Baustein 10.
**Verworfen:**
- Taschenrechner zusätzlich: 3 Ziele bedeuten mehr Aufwand und höhere Messkosten.
- Nur feste Aufgaben: Der Chat würde wegfallen.
- gnome-calculator: Das Image würde groß und der Start langsam.
- Die Einstellungsdatei von galculator als Prüfweg: Sie entsteht erst beim Beenden, unser Laufkern prüft aber schon während des Laufs.
**Ergebnis:** 3465 Tests grün, Coverage 97 %. Das Image enthält galculator und xclip, Mousepad ist entfernt. Der Smoke-Test lief ohne API-Kosten.
- Der test-writer hat in Spezifikation 1.1 einen Widerspruch gefunden: Das Muster für `window_class` erlaubte einen führenden `-`, damit wäre eine Option für xdotool eingeschleust worden. Korrigiert.
- Der Build-Befehl (Kontext ist das Repo) steht in `docs/SPEC-SANDBOX.md`.
- Flaky Test gefunden: Der Leck-Test für den API-Key schlug Alarm, weil Hypothesis zufällig `anthropi` erzeugt hatte. Das steht aber schon im Feldnamen `anthropic_api_key`. Fix: Ein Stück zählt nur als Leck, wenn es nicht auch in der Fehlermeldung eines neutralen Keys steht. Die Prüfung ist dadurch nicht lockerer, und das Gegenbeispiel ist als `@example` festgehalten.

## 2026-12-07 – Robustheit nach Anthropics Best Practices (Baustein 8)
**Problem:** Gegenüber Anthropics Quickstart fehlten drei Dinge:
- Nach Aktionen gab es keine Wartezeit. Der Screenshot für VERIFY konnte deshalb noch den alten Zustand zeigen.
- Bei 429 und 5xx gab es kein Backoff. Nach 3 Fehlern in Folge brach der Lauf ab.
- Dem Prompt fehlten Hinweise, z. B. dass sich Koordinaten auf den letzten Screenshot beziehen und dass fremde Dialoge ignoriert werden sollen.
**Ansätze:**
- Backoff selbst bauen oder die eingebaute Retry-Logik des SDK nutzen.
- Nach Aktionen fest warten oder warten, bis der Bildschirm ruhig ist.
**Gewählt:**
- **Retries:** `max_retries=3` im SDK. Das ist wie bei Anthropic und braucht keinen eigenen Code. Das SDK beachtet `retry-after`.
- **Wartezeit:** zuerst eine feste Pause von 0,3 s. Danach Screenshots alle 0,25 s, bis zwei gleich sind, höchstens 2 s.
- **Prompt:** vier Sätze.
- **Prozess:** schlank, ohne mutmut. Tests und Code der Demo-Oberfläche stehen in einem gemeinsamen Commit `ba468db`. Grund: Der mypy-Hook in pre-commit stasht ungestagten Code; ein Commit nur mit Tests scheitert deshalb an den fehlenden Namen. Das entspricht dem Prozess „schlank, aber Test-first“.
**Verworfen:**
- Datum im Prompt: Die Aufgaben brauchen es nicht, und es würde den Cache täglich ungültig machen.
- Eigener Riegel gegen ein langes `retry-after`: Er würde private Methoden des SDK berühren.
**Ergebnis:** 3348 Tests grün, Coverage 97 %.
- Restrisiko: Solange das SDK wartet, greifen weder der Stopp-Knopf noch das Zeitbudget.
- Prüfung des test-writers: Das SDK begrenzt `retry-after` laut Code nicht auf 60 s. Die Spezifikation wurde deshalb auf 1.1 korrigiert.

## 2026-12-06 – Abgleich mit Anthropics Quickstart, Chat und DOM
**Problem:**
- Der Agent sollte wie in Anthropics Demo ansprechbar sein (Chat).
- Laut Aufgabenstellung soll bei Web der DOM bzw. Accessibility Tree genutzt werden („Struktur vor Pixeln“). Bisher arbeiten wir nur mit Screenshots.
- Abgleich mit `anthropics/claude-quickstarts/computer-use-best-practices`, Details in `docs/RECHERCHE-ANTHROPIC-QUICKSTART.md`. Befunde: Das Repo ist nur für macOS und die 4.x-Modelle; unser gehostetes Toolset ist besser, weil nur dort die Klassifikatoren gegen Prompt Injection laufen. Es fehlen uns eine Wartezeit nach Aktionen (im Code bestätigt), Backoff bei 429 und 5xx und kleine Ergänzungen am System-Prompt. Den Verlauf nicht kürzen ist für 5.5 richtig.
**Ansätze:** Für den Chat: (A) jede Nachricht ein neuer Lauf, (B) Fortsetzung auf demselben Claude-Verlauf, (C) Nachrichten in den laufenden Lauf einspeisen.
**Gewählt:**
- Chat-Variante B, mit Budget und Endzustand pro Nachricht. (Der Chat wurde später verworfen, siehe Eintrag „Kein Chat“.)
- Sitzungsbudget hart max. 1,00 $, pro Nachricht weiter max. 0,30 $.
- DOM in zwei Schritten: (1) Zielprüfung im Harness über den DOM, (2) danach Anthropics `browser_toolset_20260801` für Claude, mit Messung gegen „nur Screenshots“.
- Web-Demo mit Playwright und **Chromium** statt Firefox ESR.
- Reihenfolge: (1) Robustheit (Wartezeit, Backoff, Prompt), (2) Chat, (3) Playwright mit Chromium und DOM-Zielprüfung, (4) `browser_toolset` mit A/B-Messung.
**Verworfen:**
- A, weil Claude dabei Bilder und Thinking der Vorläufe verliert.
- C, weil es die Vorhersagbarkeit bricht und es das bei Anthropic auch nicht gibt.
- AT-SPI für Desktop jetzt: groß und unerprobt, kommt in M4.
- Firefox mit Playwright: DOM-Snapshot mit Refs unbelegt.

## 2026-12-06 – Klicks im Demo-Video sichtbar machen, Demo-Oberfläche
**Problem:** Im Video `editor.mp4` sind die Klicks kaum zu erkennen. Der Click Agent soll außerdem in einer Demo-Oberfläche wie bei den großen Anbietern gezeigt werden.
**Ansätze:**
- Recherche des `researcher`, abgelegt in `docs/RECHERCHE-HARNESS.md`, Abschnitt G: Es gibt vergleichbare Demos.
- (a) Mauszeiger im Video: nur als Zusatz.
- (b) Live-Overlay auf dem X-Display.
- (c) Nachbearbeitung aus `events.jsonl` (so macht es Warp).
- Live-Demo wie bei Anthropic: noVNC plus Bedienfläche.
**Gewählt:** Demo-Oberfläche „wie bei Anthropic, mit Extras“:
- im Browser auf localhost
- links Aufgabe (Freitext, dazu Vorlagen für Bestellformular und Mousepad), Programmauswahl, Start und Stopp, Schritt-Log mit Begründung, Kosten und Budget, Ja/Nein-Knöpfe für Rückfragen
- rechts der Live-Bildschirm per noVNC, **nur ansehen**
- Klick-Ringe als Overlay in der Webseite, damit sie nicht in den Screenshots des Agenten landen
- **Technik:** Laut Recherche x11vnc mit `-viewonly`, noVNC 1.7.0 als Tarball und Starlette mit uvicorn auf einem Port, inklusive WebSocket-Proxy. Die Seite ist nur über 127.0.0.1 erreichbar, dazu kommen eine Host- und Origin-Prüfung.
- **Begründung:** Der System-Prompt verlangt einen Satz pro Aktion, ersatzweise gilt die Thinking-Zusammenfassung.
- **Stopp:** eigene Endursache `stopped_by_human`.
- **Freitext:** Ergebnis „ungeprüft“ (`verified=false`); der Harness prüft kein Ziel, das Modell meldet „fertig“, das Log kennzeichnet solche Läufe.
- **Budget:** in der UI einstellbar, hart begrenzt auf höchstens 0,30 $.
- Spezifikation: `docs/SPEC-DEMO-UI.md` 1.0.
**Verworfen:**
- (b) Live-Overlay auf dem X-Display: verfälscht die Screenshots des Agenten.
- „Übernehmen“ wie bei OpenAI: Der Agent sähe fremde Änderungen, das widerspricht „vorhersagbar und begrenzt“.
- Nur Vorlagen statt Freitext.
- Nur Thinking als Begründung: Es ist bei Haiku oft leer.
- Den Container beim Stopp hart beenden: Es gäbe keinen sauberen Endzustand.
- Freitext-Ergebnis wie Erfolg behandeln: Die Anzeige wäre nicht ehrlich.

## 2026-12-06 – Erster Live-Lauf (Haiku 5.5, Aufgabe „editor“): zwei Befunde
**Problem:** Der erste Live-Lauf endete nach 2 Schritten als FEHLGESCHLAGEN/CRASH (Kosten 0,0005 $). Zwei Befunde:
- **Zeitüberschreitung bei xdotool:** Klick auf (640, 400) endete mit „xdotool: Zeitüberschreitung nach 10 s“. Ursache: Bei Xvfb steht der Zeiger nach dem Start genau dort. `mousemove --sync` wartet dann ewig auf eine Bewegung.
- **Fehler 400 von der API:** Mit einer Probe des Hauptagenten (etwa 0,05 Cent) bestätigt: `all content must be type text if is_error is true`. Damit ist die offene Frage aus Spezifikation Adapter, Abschnitt 6 geklärt.
**Ansätze:** Für das Bild nach einem Fehler: (1) Bild erst im nächsten erfolgreichen `tool_result`; Nachteil: Claude sieht den Bildschirm nach einem Fehler nicht. (2) Bild als eigener Block hinter den `tool_result`s; die Probe hat das als gültig bestätigt.
**Gewählt:** `--sync` entfällt (Spezifikation Sandbox 1.1). Für das Bild der eigene Block (Spezifikation Adapter 1.3). Grund: Claude sieht sofort, was nach dem Fehler auf dem Bildschirm ist. Die Korrektur lief Test-first (test-writer, dann developer).
**Ergebnis:** Der erste Lauf zeigte, dass die API `x-api-key` annimmt (Spezifikation Client, 10.5). Zweiter Lauf nach der Korrektur: **ERFOLG/GOAL_MET** in 9 Schritten (Klick, Text tippen, Ctrl+S, Dialog bedienen, Pfad tippen, Finish). Verbrauch: 105.274 Eingabe- und 1.021 Ausgabe-Tokens, Kosten **0,0035 $**. `out/notiz.txt` enthält „Hallo Welt“. Das Video `out/editor.mp4` ist 26,7 s lang.

## 2026-12-06 – Planänderung: schlanker Prozess für das Demo-Video
**Problem:** Es wird bald ein Demo-Video gebraucht, in dem der Click Agent mit Claude ein Programm so bedient, wie es geplant ist. Der bisherige Prozess (eigene Spezifikation pro Baustein, getrennte Commits für Tests und Code, Mutation Testing) ist dafür zu aufwendig.
**Ansätze:**
- voller Prozess wie bisher
- schlank, aber Test-first
- Prototyp ohne Tests
**Gewählt:**
- **Prozess:** Schlank, aber Test-first. Grund: geringerer Aufwand bei weiterhin professionellem Code.
  - Die Rollen und die Regel „Tests vor Code“ bleiben.
  - Tests und Code kommen pro Baustein in einen gemeinsamen Commit.
  - Statt eigener Spezifikationen gibt es kurze Abschnitte, gesammelt in `docs/SPEC-SANDBOX.md`.
  - Docker wird nur über einen e2e-Rauchtest geprüft.
  - **Kein Mutation Testing mehr.**
- **Programme:** eine Website (lokales Bestellformular in Firefox) und ein einfaches Desktop-Programm (Mousepad). (Später ersetzt durch Chromium und galculator.)
- **Ort des Harness:** komplett im Container (Xvfb, xdotool, ffmpeg). Grund: Regel „nur Sandbox“. Der Host bleibt unberührt.
- **Modell:** nur Haiku 5.5. Grund: Kosten. Budget pro Lauf: höchstens 0,30 $. Vor jedem bezahlten Lauf fragt der Hauptagent.
**Verworfen:** voller Prozess (Aufwand); Prototyp ohne Tests.

## 2026-12-06 – Echter Client: .env laden und Live-Test
**Problem:** Der Adapter liest bewusst keinen Key. Für den ersten Live-Test braucht es einen echten Client und einen Weg, den API-Key aus `.env` zu laden.
**Ansätze:**
- Laden der `.env`:
  - pydantic-settings: geprüft, Key als `SecretStr`
  - python-dotenv: einfach, aber ohne Prüfung
  - nur die Umgebungsvariable: keine Abhängigkeit, aber unbequem
- Form des Live-Tests:
  - pytest-Test mit dem Marker `e2e`, nur manuell gestartet
  - eigenes Skript mit Ausgabe
  - beides
**Gewählt:** pydantic-settings und ein manueller pytest-e2e-Test. Grund: Die Code-Regel verlangt, Daten von außen mit Pydantic zu prüfen. Durch `SecretStr` taucht der Key in keinem Log auf. Der e2e-Test läuft nie automatisch, er kostet also nur Geld, wenn man ihn bewusst startet. Die Details von pydantic-settings und SDK klärte der `researcher`, danach folgte die Spezifikation `docs/SPEC-CLAUDE-CLIENT.md`.
**Verworfen:** python-dotenv (keine Prüfung), Skript bzw. beides (mehr Aufwand ohne Nutzen für die erste Prüfung).

## 2026-12-06 – Pillow-ImageScaler umgesetzt
**Problem:** Die Spezifikation des ImageScalers (1.1) war umzusetzen, und die Mutanten waren zu bewerten.
**Gewählt:**
- **Chunk-Längen:** Der Scaler prüft die Chunk-Längen selbst (Festlegung des `developer`, übernommen). Grund: Pillow liest bei einer zu großen Längenangabe einfach bis zum Dateiende und würde ein kaputtes PNG annehmen. Das steht als Spezifikation 7.7 drin. Die Warnungen werden nur lokal unterdrückt (7.8).
- Für `ImageScaleError(None)` gibt es keinen eigenen Test, weil Meldungstexte wie beim Adapter ausgenommen sind. Ein größeres BMP- oder GIF-Testbild kommt nicht dazu, weil es keinen weiteren Mutanten tötet.
**Ergebnis:** 164 Tests für den Scaler, Coverage von `image_scaler.py` 100 %, insgesamt 2736 Tests grün, mutmut 80,6 %.
- **Commits:** `ee83319` (Doku, Spezifikation 1.1), `9fcedca` (Tests, Platzhalter und `pillow` 13.0.0, außerdem die Füll-Antwort im Property-Test des Adapters), `92d7e0a` (Umsetzung, Spezifikation 1.2).
- **mutmut, erster Lauf:** 46 von 67 getötet (68,7 %). Der wichtigste Fund: Ohne `formats=["PNG"]` blieben die Tests grün, denn JPEG und andere Formate scheiterten nur zufällig an der Prüfung der Chunk-Längen. Es gab 8 echte Lücken: Formatbeschränkung, Grenzen der Chunk-Längen einschließlich einer Länge ≥ 2³¹ und Kompressionsstufe bzw. `optimize`. Der `test-writer` hat sie mit Tests geschlossen: ein winziges PPM bzw. PGM, Grenzfälle der Chunk-Längen und ein Byte-Vergleich mit einer Pillow-Referenz im selben Prozess.
- **mutmut, zweiter Lauf:** 54 von 67 getötet (**80,6 %**). Die restlichen 13 Mutanten sind äquivalent, nämlich `"png"` statt `"PNG"` und weggelassene Parameter, deren Standardwert gleich ist, oder sie betreffen nur Meldungstexte.

## 2026-12-06 – ImageScaler: Spezifikation 1.1 (Rückfragen aus den Tests)
**Problem:** Beim Schreiben der 162 Tests hat der `test-writer` Lücken gefunden.
- Pillow 13 prüft die IDAT-CRC nicht.
- Ein PNG ohne `IEND` lädt fehlerfrei.
- Riesige Kopfdaten scheitern schon in `Image.open`.
- Offen war außerdem, ob jeder Fehler eine `__cause__` trägt.
**Gewählt:**
- Keine eigene CRC-Prüfung. Die Spezifikation spricht jetzt von „kaputten komprimierten Daten“.
- Ein PNG ohne `IEND` wird akzeptiert, weil die Pixel vollständig sind. Der `test-writer` ergänzt dafür einen Test.
- Bei der Bombengrenze von Pillow reicht `ImageScaleError`, ein eigener Leser für die Kopfdaten ist nicht nötig.
- Jeder Fehler trägt immer die Pillow-Ursache, außer bei der eigenen 8K-Grenze.
- Das Format der Maße in der Meldung ist frei, eine Testlaufzeit bis etwa 15 s ist in Ordnung.
**Verworfen:** eigene CRC- oder Chunk-Prüfung bzw. eigener IHDR-Leser, weil das mehr Logik bedeutet, ohne Nutzen für eigene Screenshots.

## 2026-12-06 – Property-Test des Adapters rot (Testfehler)
**Problem:** Der Test `test_any_answer_yields_valid_action_or_expected_error` wurde nach der Pillow-Installation rot. Hypothesis hat zufällig eine Antwort mit `tool_use` `screenshot` gefunden. Der Adapter beantwortet sie laut Spezifikation intern und stellt einen zweiten Request. Der Test hatte aber nur eine Antwort vorbereitet. Der Fehler liegt im Test, nicht im Adapter. Hypothesis speichert den Fall, deshalb ist er seitdem jedes Mal rot.
**Gewählt:** Der `test-writer` gibt dem Test Füll-Antworten, wie es der Nachbartest bereits tut. Das geschieht zusammen mit den Scaler-Tests im `Tests:`-Commit.

## 2026-12-06 – Pillow-ImageScaler: Spezifikation 1.0
**Problem:** Der Adapter braucht eine echte Umsetzung von `ImageScaler`. Sie soll deterministisch, sicher gegenüber kaputten oder bösartigen PNGs und mypy-sauber sein. Recherche (`researcher`):
- Pillow 13.0.0 vom 2026-10-16 schließt Sicherheitslücken, darunter GHSA-wqgw-9xfh-qf2g (eXIf-DoS in PNG), und bringt eigene Typen mit.
- Beim Speichern übernimmt Pillow still `icc_profile` und `transparency` aus `info`.
- Die Wheels nutzen seit 11.1 zlib-ng. Deshalb sind gleiche Bytes nur in derselben Umgebung belegbar.
- Die Computer-Use-Referenz von Anthropic skaliert mit ImageMagick, was Lanczos entspricht.
**Gewählt:**
- Filter LANCZOS. Verworfen: MKS2021 (zu neu), BICUBIC (weicher).
- Alpha wird verworfen. Verworfen: auf Weiß oder Schwarz legen, weil Screenshots ohnehin deckend sind.
- Bei abweichendem Seitenverhältnis wird gestreckt. Verworfen: einen Fehler werfen, weil `fit_image` für das Verhältnis zuständig ist und Rundung eine Toleranzregel bräuchte.
- Eigene Pixelgrenze 8K (7680 × 4320 Pixel als Produkt). Verworfen: Pillow-Standard, weil er nur warnt und schwer zu testen ist.
- Kaputtes Bild führt zu eigenem `ImageScaleError` und damit zu CRASH. Verworfen: `DecisionError`, weil dafür der Adapter geändert werden müsste und der Fehler in unserer Kette liegt, nicht beim Modell.
- Bei gleicher Größe wird trotzdem neu kodiert. Verworfen: Durchreichen, weil dann Metadaten und Modus von der Quelle abhängen.
- Determinismus wird nur für dieselbe Umgebung zugesagt. Verworfen: plattformübergreifend, weil das nicht belegbar ist.
- `compress_level` 6 (Standard). Das beeinflusst nur die Dateigröße, nicht die Tokens.
**Ergebnis:** [SPEC-IMAGE-SCALER.md](SPEC-IMAGE-SCALER.md) 1.0. Platzhalter und Abhängigkeit durch den `developer`, danach Tests durch den `test-writer`.

## 2026-12-06 – Nach dem Adapter: Reihenfolge und API-Key
**Problem:** Für den ersten Live-Test fehlen noch drei Teile: der Pillow-`ImageScaler`, der echte Client und der Live-Test selbst. Außerdem ist offen, wie der `ANTHROPIC_API_KEY` bereitgestellt wird.
**Ansätze:**
- Reihenfolge: (a) Scaler → Client → Live-Test, (b) Client und Live-Test zuerst, damit wir früh echte API-Fakten haben, (c) nur den Scaler bauen und dann neu entscheiden.
- Key: `.env`-Datei, Windows-Umgebungsvariable oder später entscheiden.
**Gewählt:** (a), weil Geld erst ganz am Ende fließt und jeder Schritt vorher ohne Kosten mit Fakes getestet wird. Key in einer `.env` im Projektordner: Die Datei steht in `.gitignore` und wird von gitleaks geprüft. Der Code liest den Key nur aus der Umgebung des Aufrufers.
**Verworfen:** (b), weil der Live-Test ohne Scaler nur unskalierte Bilder schicken könnte. Umgebungsvariable, weil danach ein Neustart nötig ist und der Key systemweit sichtbar wäre.

## 2026-12-06 – Claude-Adapter umgesetzt
**Problem:** Die Spezifikation des Claude-Adapters (1.2) war umzusetzen, und die Mutanten waren zu bewerten.
**Gewählt:** Eigene Festlegungen des `developer`, geprüft und übernommen:
- Der Adapter prüft Tastennamen gegen `KNOWN_KEYS`, weil `Key` das noch nicht tut.
- Ein negativer Scroll-Betrag ist ein `DecisionError`.
- Der Verlauf wird erst nach einer erfolgreichen Antwort übernommen. Ein API-Fehler ändert ihn also nicht.
- API-Fehler werden mit `from None` geworfen, damit weder Key noch Request in einem Traceback stehen.
- Eine Antwort, die nur aus Thinking besteht, bleibt im Verlauf und gilt als leer, also als `DecisionError`.
- Für die 11 überlebenden Mutanten: die echte Lücke (`bool` in `wait.duration` wird nicht getestet) in Spezifikation 12.3 ergänzt und vom `test-writer` mit Tests geschlossen, ebenso die zwei kleinen Lücken.
**Ergebnis:** 241 neue Tests, insgesamt 2510 grün, Coverage von `claude.py` 98 %, mutmut 98,6 %.
- **Commits:** `1630b5e` (Doku Spezifikation 1.0), `c856156` (Tests und Platzhalter, Abhängigkeit `anthropic==2.17.0`), `d69accd` (Spezifikation 1.2), `69886be` (Umsetzung `deciders/claude.py`).
- **mutmut:** 754 von 765 Mutanten getötet. Es gab weder Timeouts noch Mutanten mit dem Status „no tests“ oder „suspicious“. Die 11 Überlebenden: 1 echte Lücke (`bool` in `wait.duration` wird nicht abgelehnt getestet; die Umsetzung lehnt es schon ab), 2 kleine Lücken (ein leeres `detail` im Fehlerergebnis und eine riesige Zahl, bei der `float` überläuft), 8 unwichtige (nur Meldungstexte ändern sich, die Art des Fehlers bleibt `DecisionError`).
- **Laufzeit von mutmut:** etwa 30 Minuten für ein Modul unter Windows. Bei weiteren Modulen kann der manuelle Linux-Job in GitHub Actions helfen ([TEST-STRATEGIE.md](TEST-STRATEGIE.md)).

## 2026-12-06 – Nächster Baustein: Claude-Adapter (Grundentscheidungen)
**Problem:** Der nächste Baustein sollte laut Plan „Eskalation und Adapter“ sein. Die Eskalation (GUI-Owl → Sonnet → Mensch) braucht aber zwei Modelle, und GUI-Owl kommt erst in Meilenstein 3.
**Ansätze:** Modellwahl nach der Recherche des `researcher` (Details in `docs/RECHERCHE-HARNESS.md`, Abschnitt F). Anthropic nennt Opus 5.5 für Computer Use. Die Werte bei OSWorld 2.1 (Teilpunkte) und die Kosten pro Aufgabe mit 20 Schritten:

| Modell | OSWorld 2.1 | Kosten pro Aufgabe |
|---|---|---|
| Fable 5.2 | 89 % | ~0,78 $ |
| Opus 5.5 | 87 % | ~0,43 $ |
| Sonnet 5.5 | 84 % | ~0,22 $ |
| Haiku 5.5 | 72 % | ~0,01 $ |

**Gewählt:**
- Als Nächstes kommt der **Claude-Adapter**, getestet mit aufgezeichneten Antworten, also ohne API-Kosten. Die Eskalation folgt in Meilenstein 3. Verworfen: Docker-Umgebung, Eskalation nur Claude → Mensch, Recorder als Datei.
- **Rohe Messages API** mit eigener Schleife. Die SDK-Typen werden höchstens zum Auslesen der Antworten genutzt. Verworfen: SDK-Treiberklasse mit Tool Runner (Beta), weil sie am Laufkern vorbeiliefe.
- **Thinking an.** Der Verlauf wird nur ergänzt, nie gekürzt (Doku-Empfehlung A1).
- **Zoom vorerst aus.** Grund: fairer Vergleich mit GUI-Owl, das kein Zoom hat, und etwa 410 Tokens weniger pro Request.
- **Sonnet 5.5** als Referenz und für die Messung. Grund: nur gut 3 Punkte hinter Opus bei halbem Preis, schneller, so in den Anforderungen. Verworfen: Opus 5.5 und Sonnet mit Opus-Kontrolle.
- **Haiku 5.5** für die Fehlersuche, etwa 1–2 Cent pro Aufgabe.
- **Effort `medium`**, fest pro Lauf. Grund: Doku-Empfehlung für mehrschrittige Tool-Nutzung, weniger Thinking-Tokens. Verworfen: `high` und konfigurierbar.
- **Für Meilenstein 3:** Als Fallback in der Eskalation ist Opus 5.5 vorgeschlagen. Ein Modellwechsel braucht dann einen neuen Gesprächsabschnitt mit Zusammenfassung, weil der Cache und die Thinking-Blöcke an das Modell gebunden sind.
- **Bildlimit über 20 Bilder:** kein Problem. Die zweite Recherche (`docs/RECHERCHE-CLAUDE-ADAPTER.md`) zeigt: Bis 3.000 px pro Seite ist man sicher, und unsere Bilder haben höchstens 1280×800.
- **Ende und Rückfrage:** über eigene Tools `finish` und `ask_human`. Reiner Text wird zu `RequestInput`, nie zu Erfolg. Verworfen: Text per Schlüsselwort deuten.
- **API-Fehler nach Art trennen:** Vorübergehende Fehler (429, 5xx, 529, Timeout) werden zu `DecisionError`. Dauerhafte Fehler (400, 401, 403, 413) führen zu Absturz und damit `FEHLGESCHLAGEN`. SDK-Retries aus, Timeout 90 s (die Retries wurden später auf 3 gesetzt, siehe Baustein 8). Verworfen: alles als `DecisionError`, SDK-Retries an.
- **`screenshot`-Aufruf** intern beantworten und höchstens einmal neu fragen. Verworfen: als Fehler werten.
- **Übrige Punkte:** genau eine Aktion pro Antwort; Eingaben, die sich nicht abbilden lassen, als Fehler an Claude; 6 Member-Tools aus; Tests über einen Fake-Client und einen Integrationstest mit gemocktem HTTP-Transport.
- **Hauptagent-Festlegungen im Entwurf 1.0:** `ImageScaler` als eingesteckte Schnittstelle (Pillow-Umsetzung später), `refusal` → `RequestInput`, `model_context_window_exceeded` → Absturz.
- **Nachtrag 1.1 (2026-12-06):** Beim Platzhalter fiel auf, dass das SDK auch 408 (`RequestTimeoutError`) und 499 (`ClientClosedRequestError`) kennt; die Spezifikation hätte sie als dauerhaft gewertet. Gewählt: **vorübergehend** (`DecisionError`), weil es Zeitüberschreitungen bzw. Abbrüche sind wie der eigene Timeout. Verworfen: Lauf beenden (ein kurzer Netzhänger würde die Aufgabe abbrechen).
- **Nachtrag 1.2 (2026-12-06), offene Stellen aus den Tests:**
  - Ein zweiter Screenshot verbucht die Kosten beider Requests. Verworfen: nur den letzten verbuchen, weil das Budget sonst zu niedrig geschätzt wird.
  - Eine leere Antwort kommt nicht in den Verlauf, und Leerraum gilt als leer. Verworfen: im Verlauf behalten, weil das Risiko eines Fehlers 400 besteht.
  - Koordinaten müssen ganze Zahlen sein; `10.0` ist erlaubt, `10.5` ist ein Fehler. Die Wartezeit darf eine Kommazahl sein. Verworfen: runden, weil der Klick dann an einer anderen Stelle landet.
  - Fehlertyp: der Klassenname aus dem SDK.
  - Details: Spezifikation, Abschnitt 12.
**Ergebnis:** Entwurf `docs/SPEC-CLAUDE-ADAPTER.md` 1.0, freigegeben am 2026-12-06.

## 2026-12-06 – Koordinaten umgesetzt
**Problem:** Der Tests-Commit für die Koordinaten (Baustein 2) scheiterte am mypy-Hook, weil das neue Modul fehlte.
**Gewählt:** typisierter Platzhalter wie beim Laufkern (`91656d7`); die Regel steht jetzt in `docs/TEST-STRATEGIE.md`. **Verworfen:** den Hook zu umgehen.
**Ergebnis:** Tests + typisierter Platzhalter `01d3df6` (93 Tests, 75 rot) → Umsetzung `26d13d0` (2269 grün, Tests unverändert, `geometry.py` 100 % Coverage). mutmut nur für `geometry`: 107 Mutanten, 103 getötet, 4 überlebt (96,3 %). Überlebende: 2 äquivalent (`<=` → `<` in `fit_image`, bei Gleichheit gleiches Ergebnis), 2 Meldetext des Validators (Spezifikation verlangt dort keinen Inhalt). Kein echter Fehler. Dabei fielen 3 mypy-Fehler in den Tests auf (Zuweisung auf frozen-Modelle), vom test-writer mit `# type: ignore[misc]` samt Begründung markiert.

## 2026-12-06 – Koordinaten (Baustein 2): Grundentscheidungen
**Problem:** Das Modell nennt Punkte im verkleinerten Bild, ausgeführt wird in Bildschirmpixeln. Sonnet 5.5 lehnt zu große Bilder ab.
**Ansätze:** Umfang nur Umrechnung oder auch Bildgröße; Punkte außerhalb ablehnen oder an den Rand klemmen; feste Bildgröße (1024×768, 1280×720) oder „passt in“ mit erhaltenem Seitenverhältnis; GUI-Owl-Raum 0–1000 jetzt mit Parameter oder später.
**Gewählt:** Umrechnung + Bildgröße; ablehnen (Anthropic-Doku: nicht klemmen); passt in 1280×800, nie vergrößern, Höchstmaß als Parameter; GUI-Owl-Raum erst in Meilenstein 3. Grund: Die Bedeutung von 0–1000 ist unklar (README, Prompt und Referenzcode widersprechen sich) und erst mit dem echten Modell messbar. Umrechnung Mitte auf Mitte mit ganzzahliger Rechnung (Hin und zurück exakt), vom Hauptagenten vorgeschlagen. Rückfragen des test-writer (Version 1.1, jeweils die Empfehlung): Meldung von `to_image` nennt die Bildschirmgröße; Vorbehalt „bis auf max(1, …)“ gestrichen (begrenzende Seite trifft das Höchstmaß exakt); `max_size` ist `ImageSize`.
**Ergebnis:** Entwurf in `docs/SPEC-GEOMETRIE.md`, freigegeben am 2026-12-06.

## 2026-12-06 – Spezifikation 3.3 umgesetzt, mutmut abgeschlossen
**Problem:** Die Spezifikation 3.3 des Laufkerns war umzusetzen, und der neue volle mutmut-Lauf war zu bewerten.
**Gewählt:** mutmut für den Laufkern abgeschlossen; keine `# pragma: no mutate`-Markierungen (die Bewertung steht hier).
**Ergebnis:** Tests `9bad8dc` (16 rot) → Runner `a357c27` (2176 grün, Tests unverändert, Coverage 99 %, runner.py 98 %). Neuer voller mutmut-Lauf (leeres `mutants/`, 18 min): 679 Mutanten, 622 getötet, 2 Timeout, 55 überlebt, 0 „no tests“, 0 „suspicious“, Score 91,9 %.
- **Bewertung der Überlebenden:** Die 50 aus dem letzten Lauf sind unverändert eingeordnet (Meldetexte, `None` statt `False`, Startwerte, unerreichbare Schutzprüfungen wie `_decided_action` `or`→`and`). Die 5 neuen sind äquivalent: Startwerte von `_pending_usage`/`_confirm_reason` (werden vor dem Lesen gesetzt) und drei Mutanten in `_record` rund um das Zurücksetzen von `_pending_usage` (`_on_decide` setzt es zu Beginn jedes Schritts zurück, gelesen wird es nur im Zustand DECIDE). Score sinkt leicht, weil getötete Mutanten des entfernten festen Bestätigungstexts wegfallen. Kein echter Fehler.

## 2026-12-06 – Tests gegen überlebende Mutanten
**Problem:** Nach dem ersten vollen mutmut-Lauf blieben 50 Mutanten überlebt. Der test-writer meldete vier offene Spezifikationsfragen:
- Usage aus `DecisionError`, `RequestInput` und `Finish(failure)` wird verbucht, aber nicht aufgezeichnet; Kosten pro Lauf sind so nicht aus der Aufzeichnung rekonstruierbar.
- Welchen `fingerprint`/`action` trägt ein `RecordedEvent` (getestet: aktuelle Beobachtung, Aktion des Schritts).
- `HumanGate.confirm` bekommt einen festen Text statt `Confirm.reason` der Policy.
- Die Spezifikation sagt noch „reason/detail nicht geprüft“; die Schlüsselwort-Prüfung ist nachzutragen.
**Gewählt:** Jede verbuchte Usage wird genau einmal aufgezeichnet, ohne Angabe `None`; damit ist auch die alte Frage `None` vs. `Usage()` entschieden. Der Mensch sieht bei der Bestätigung den Grund der Policy. Die beiden übrigen Punkte sind festgeschrieben. Alles als Spezifikation 3.3, Punkte 17–20; Umsetzung Test-first. Auf Nachfragen des test-writer jeweils die Empfehlung: `Usage()` wird aufgezeichnet; Absturz in `decide` verbucht nichts; Summen-Garantie nur ohne Recorder-Ausfall; Ereignisse aus VERIFY tragen die ausgeführte Aktion, aus OBSERVE `None`; nach Absturz von `observe` in VERIFY `fingerprint=None`.
**Ergebnis:** 51 neue Tests (2090 → 2141, alle grün; nur Ergänzungen, kein Produktionscode). mutmut danach: 626 getötet, 2 Timeout, 50 überlebt (Score 92,6 %). Die 50 sind bewertet: 26 bewusst akzeptiert (`XX`-Rahmen um unveränderten Text), 22 äquivalent (z. B. `None` statt `False`, Startwerte, die vor dem Lesen neu gesetzt werden, unerreichbare Schutzprüfungen), 2 unwichtig (Freitext `detail`). Kein echter Fehler im Produktionscode.

## 2026-12-06 – Erster voller mutmut-Lauf über den Laufkern
**Problem:** Der erste volle mutmut-Lauf ließ 140 Mutanten überleben, in vier Gruppen:
- Meldetexte (ca. 49: policy, normalize_chord, runner, state_machine): geprüft wird die Ausnahme, nicht der Wortlaut.
- Runner-Interna (ca. 85): z. B. `goal_check(None)` statt Aufgabe, `observation = None` im aufgezeichneten Ereignis; Fakes ignorieren Argumente, Tests prüfen den Inhalt der Aufzeichnung nicht vollständig.
- Budget (4): `add_human_wait` summiert nicht (`+=` → `=`); echte Lücke.
- Policy.check (3).
**Gewählt:** Lücken bei Budget und Runner schließen (Summen, vollständiger Inhalt der Aufzeichnung, Fakes merken sich Argumente); Meldetexte nur im Kerninhalt prüfen (Schlüsselwort wie Regel oder Grenzwert, nicht der ganze Satz), damit Umformulierungen keine Tests brechen. Danach erneuter mutmut-Lauf.
**Ergebnis:** 678 Mutanten in 32 min (4 Prozesse): 533 getötet, 5 Timeout (gelten als erkannt), 140 überlebt, 0 „no tests“, 0 „suspicious“. Mutation-Score 79 %. Die Zuordnung Test → Funktion ist gesund (46 Funktionen); Sperre M1 in Commit `60faf31`.

## 2026-12-06 – Ursache „no tests“ bei mutmut gefunden
**Problem:** mutmut zeigte „<no tests>“ für Funktionen hinter Pydantic-Validatoren und `record/memory.py`. Ursache (`researcher`, am Code von mutmut 3.10.0 belegt, vom Hauptagenten nachgeprüft): ein Fehler in mutmut. `mutmut print-time-estimates` leert die Zuordnung Test → Funktion in `mutants/mutmut-stats.json` (`_cleanup_stale_stats`, `__main__.py:442`/`886`, weil `current_function_hashes` nur bei `mutmut run` gefüllt wird). Pydantic, `.pth`-Datei, Windows und Hypothesis sind nicht die Ursache. Der Probelauf selbst hatte Tests. Exit 35 („suspicious“) ist ein Absturz außerhalb der Tests; wahrscheinlich bauen vier Testmodule schon beim Import ein `Task`, und der Mutant lässt das scheitern (fachlich getötet).
**Ansätze:** `mutants/` löschen und neu laufen lassen; `print-time-estimates` meiden (Doku, ggf. `guard.py`); Tasks in Tests von Modulebene in Fixtures verschieben (test-writer); Test auf den Text der Fehlermeldung.
**Gewählt:** alle Ansätze: Doku + Sperre in `guard.py` (Test-first), Tasks in Fixtures (test-writer), Test auf den Meldungstext, voller Lauf erst nach den Umbauten. Sonderfälle der Sperre M1 (Optionen, Interpreter-Namen, `&`, Groß-/Kleinschreibung, `show print-time-estimates` erlaubt) nach Empfehlung des test-writer übernommen.

## 2026-12-06 – mutmut-Probelauf auf `domain/task.py`
**Problem:** mutmut ordnet Funktionen, die nur über Pydantic-Validatoren oder beim Import laufen (`task._only_executable`, `actions.normalize_chord`/`normalize_key`, `record.memory`), keine Tests zu („no tests“). Ein voller Lauf würde diese Mutanten nicht prüfen und die Testqualität falsch darstellen.
**Gewählt:** Ursache zuerst klären (`researcher`), danach voller Lauf.
**Ergebnis:** Der Probelauf funktioniert nativ (34 s, 3 Mutanten in `_only_executable`): 0 getötet, 2 überlebt (Text der Fehlermeldung wird nicht geprüft), 1 „suspicious“ (`in` → `not in`, Abbruch außerhalb eines Tests). Projekt gesamt 678 Mutanten, grob geschätzt 18 min mit 4 Prozessen.

## 2026-12-06 – Mutation Testing unter Windows
**Problem:** mutmut 3.10 brach ab; der `verifier` vermutete fehlendes `os.fork`. Recherche (`researcher`): Seit mutmut 3.9.0 (2026-11-28, PR #640) läuft mutmut nativ unter Windows mit `spawn` (langsamer, nur Wanduhr-Timeout). Der echte Abbruch: mutmut führt die Tests in einer Kopie (`mutants/`) aus, in der `.claude/hooks` fehlt, also scheitert `tests/hooks/test_guard.py`.
**Ansätze:** nativ unter Windows; WSL; Docker; Linux-Job in GitHub Actions (Free: 12 USD/Monat Guthaben für private Repos); cosmic-ray (gepflegt, aufwendiger); mutatest (verwaist seit 2022).
**Gewählt:** nativ unter Windows mit `[tool.mutmut]` (nur Laufkern mutieren und testen), zuerst Probelauf auf `domain/task.py` zum Messen; bei zu langer Laufzeit zusätzlich CI-Job.
**Verworfen:** vorerst WSL (unnötig), Docker (mehr Aufwand), cosmic-ray.

## 2026-12-06 – Laufkern grün und committet
**Problem:** Der Laufkern war nach dem Test-first-Ablauf umzusetzen. Mutation Testing: mutmut 3.10 läuft auf nativem Windows nicht (kein `os.fork`; Statistiklauf bricht an `tests/hooks/test_guard.py` ab); das wurde nicht umgangen, der Weg steht im Eintrag „Mutation Testing unter Windows“.
**Gewählt:** Entwurf: Übergangstabelle als Daten; Runner mit einer Methode pro Zustand; Ereignis wird aufgezeichnet, bevor der Zustand wechselt (fail closed, 11.15); Ausgang wird vor dem Aufzeichnen festgehalten (11.14); Schleifenerkennung intern in `core/_loop.py`.
**Ergebnis:** Ablauf: `test-writer` (3.1, dann 3.2) → `developer` Platzhalter → `verifier` „Tests:“-Commit `91656d7` → `developer` Implementierung → `verifier` Commit `9327fbd`. Tests unverändert (`check_tests_unchanged.py` Exit 0). 1946 Tests grün, Coverage `src/click_agent` 99 % (runner.py 98 %: zwei unerreichbare Schutzpfade, ein erreichbarer Zweig `DecisionError` ohne `usage` ungetestet). Danach: Kommentare an den 5 `except Exception` in `core/runner.py`; 2 Tests für `DecisionError` ohne `usage` (Zweig jetzt abgedeckt).

## 2026-12-06 – `RunnerDeps` als Dataclass statt Pydantic-Modell
**Problem:** Beim Anlegen der Platzhalter scheiterte `RunnerDeps` als Pydantic-Modell (`SchemaError`), weil die Felder Protocol-Typen sind (`Decider`, `Environment` …), die Pydantic nicht validieren kann.
**Ansätze:** `@dataclass(frozen=True)`; Pydantic mit `arbitrary_types_allowed` (prüft dann nichts, nur Schein-Validierung); Protocols `runtime_checkable` machen (prüft nur Methodennamen, nicht Signaturen).
**Gewählt:** Dataclass, in der Spezifikation (Abschnitt 2, Typ-Konventionen) als Ausnahme festgehalten. Grund: Bausteine sind Objekte mit Verhalten, keine Daten; die Typprüfung übernimmt mypy. **Verworfen:** die beiden Pydantic-Varianten (Validierung ohne echten Nutzen).

## 2026-12-06 – Commit „Tests:“ scheitert an Import-Sortierung und Zeilenenden
**Problem:** Doku-Commit `7f1f8f5` ging durch, der Commit mit Tests und Platzhaltern scheiterte im pre-commit an `ruff check` (I001 in 9 Testdateien) und `mixed-line-ending` (6 Dateien mit CRLF, vom Hook auf LF korrigiert). Ursache der Sortierung: ruff erkennt eigene Pakete daran, ob das Modul existiert. Beim Schreiben der Tests fehlten `click_agent.core`/`.domain`, also wurden ihre Imports als Drittanbieter sortiert; mit den Platzhaltern kippte die Einstufung. Das Problem hätte sich in jedem Test-first-Zyklus wiederholt.
**Gewählt:**
- **Sortierung:** `known-first-party = ["click_agent"]` in `pyproject.toml` (erzwingt eine stabile Sortierung); Tests einmal per `ruff --fix --select I` durch den `test-writer` neu sortiert (nur Import-Zeilen).
- **Zeilenenden:** keine neue Regel. Grund: `.gitattributes` erzwingt bereits `* text=auto eol=lf` (Repo bekommt immer LF); der Hook `mixed-line-ending` bemängelt nur die Arbeitskopie (vom `developer` mit CRLF geschrieben) und korrigiert sie selbst; danach neu stagen.
**Verworfen:** Tests per Hand durch den Hauptagenten ändern (Rollenregel).

## 2026-12-06 – Laufkern: Tests für 3.1 ergänzt, Spezifikation 3.2
**Problem:** Der `test-writer` meldete in der Nachrunde (2026-12-04) 5 Randfälle (Tests an Spezifikation 3 angepasst, 969 bestehende Tests grün). Danach ergänzte er die Tests für 3.1 (Punkte 10–13; rot nur wegen fehlender Module, ruff grün) und meldete drei Lücken: wann der Ausgang bei einem Recorder-Ausfall am Schrittende feststeht; ob nach einem Ausfall beim Aufzeichnen von `DECIDED`/`ALLOW` noch ausgeführt wird; ob `loop_detected` entsteht, wenn `observe` in `VERIFY` abstürzt. Eine Nachfrage betraf den Recorder-Ausfall beim Aufzeichnen von `LOOP_DETECTED`.
**Ansätze:** (1) Ergebnis bleibt / immer `crash` / offen lassen; (2) fail closed festschreiben / Ausführung erlauben; (3) `executed` / `loop_detected`.
**Gewählt:**
- **Ausgang:** steht fest, sobald der Baustein geantwortet hat; fail closed festgeschrieben; ohne Fingerprint keine Schleife (`executed`). Grund: gleiche Logik wie „executed bleibt“, vorhersagbarer Agent, nichts ausführen, was nicht protokolliert ist.
- **Ausfall bei `LOOP_DETECTED`:** `loop_detected` bleibt, weil die Schleifenerkennung als Baustein zählt, der geantwortet hat (Punkt 14).
- **Randfälle:** als Spezifikation 3.1 übernehmen (Abschnitt 11, Punkte 10–13), mit kurzer Test-Ergänzung.
**Verworfen:** „immer crash“ (verwirft ein bekanntes Ergebnis), „offen lassen“ (unbestimmtes Verhalten), `executed` beim Ausfall von `LOOP_DETECTED`.
**Ergebnis:** Spezifikation 3.2 (Abschnitt 11, Punkte 14–16); Tests danach auf 3.2 verschärft, keine Ausgangs-Alternativen mehr. Die Laufkern-Tests wurden erst zusammen mit den Platzhalter-Modulen committet (mypy).

## 2026-12-04 – Kontextlimit, Compaction und Übergaben bei Subagents
**Problem:** Die Qualität von Claude sinkt bei sehr langem Kontext; Subagents brauchen ein Limit, müssen vorher kompaktieren und für einen Nachfolger eine Übergabe hinterlassen. Laut Recherche ([RECHERCHE-KONTEXT.md](RECHERCHE-KONTEXT.md)) ist eine feste 200k-Grenze nicht belegt, ein allmählicher Qualitätsverlust schon. Subagents haben eigene Fenster und eigene Compaction; ein Token-Limit gibt es nicht, harter Stopp nur über `maxTurns`.
**Gewählt:** in den Agent-Definitionen `maxTurns` und Pflicht-Übergabebericht (Status fertig/pausiert/blockiert, 9 Abschnitte); nur `maxTurns`, kein experimenteller Kontext-Hook; Übergaben in `.claude/handoffs/` (gitignored). `maxTurns` höher als vom `researcher` geschätzt, weil seine eigene Recherche schon 59 Schritte brauchte.
**Verworfen:** Kontext-Hook über das Transkript (undokumentiertes Format), Übergaben versioniert in `docs/`.
**Ergebnis:** Agent-Definitionen ergänzt, `.gitignore` erweitert.

## 2026-12-04 – Harness-Recherche und Laufkern-Spezifikation
**Problem:** Für den Harness des Click Agents waren Bauweise und Spezifikation des ersten Bausteins festzulegen. Die Recherche des `researcher` ([docs/RECHERCHE-HARNESS.md](RECHERCHE-HARNESS.md)) ergab: Bei Sonnet 5.5 keine Screenshots clientseitig kürzen; neues `computer_toolset_20260801` lehnt zu große Bilder ab und kostet etwa 4,5k Tokens pro Request; UI-TARS-desktop archiviert; GUI-Owl-Referenzcode fehlerhaft, nur Prompt und Schema übernehmen; Papers 2026 stützen Erwartungsprüfung, harten Schleifenfilter und „DONE nur nach Endzustandsprüfung“. Das Gegenlesen der Spezifikation durch den `Plan`-Agenten fand 8 kritische, 11 wichtige und 8 kleine Befunde (u. a. Schrittgrenze doppeldeutig, Strg+Enter umgeht eine Enter-Regel, Ausgänge der History fehlen). Die roten Tests ließen sich nicht committen, weil pre-commit (mypy über `tests/`) fehlende Module blockiert.
**Ansätze:** eigener Kern mit übernommenen Teilen (Hybrid) laut `researcher`; für den Commit roter Tests typisierte Platzhalter-Module oder `SKIP=mypy`.
**Gewählt:**
- **Architektur:** eigener Kern mit übernommenen Teilen (Hybrid). Erster Baustein: Laufkern (Zustandsmaschine, Budgets, Loop-Detector, Policy, Runner) mit Fakes, ohne Eskalation.
- **Rückfragen:** Rückfragen und Bestätigungen in Meilenstein 1 nur über die CLI, Web-UI später.
- **Budgets:** 30 Schritte, 0,50 $, 5 Minuten pro Lauf, Schleifenerkennung nach 3 gleichen Aktionen.
- **Laufkern:** irreversible Aktionen werden pro Aufgabe festgelegt (Bestätigungsregeln); Schleife → `BRAUCHT_INPUT`; Code-Regel zum Screenshot-Verlauf auf „pro Modell im Adapter“ geändert.
- **Nach dem Gegenlesen:** strenge Tastenregeln (Teilmenge, feste Liste); `Finish(success)` darf trotz Budget-Überschreitung noch geprüft werden (Abweichung von der Empfehlung); Fehler im Bestätigungsdialog = Ablehnung; Token-Limit optional (code.md angepasst); fehlerhafte Antworten zählen ins Kostenbudget; zusätzlich aufgenommen: Steuerzeichen sperren, Scrollen in Zonen bestätigen, Bildschirmgröße prüfen. Klarstellungen eingearbeitet (Version 2).
- **Spezifikation Version 3:** alle 9 Vorschläge aus dem Bericht des `test-writer` übernommen (9 Lücken, Abschnitt 11).
- **Platzhalter:** Der `developer` legt typisierte Platzhalter-Module an (nur Signaturen, `NotImplementedError`); Commit zusammen mit den Tests wie in Runde 1 (`330fbf8`).
- **Ausführung durch Dritte:** Kein Claude Code nötig. Lokal reicht Docker, Python/uv und ein GUI-Owl-Endpoint (GPU). Für Sonnet oder hybrid kommt ein Anthropic-API-Key dazu. Schnellstart mit `docker compose` und `.env.example` in der README.
- **Regel „Fragen vor Annahmen“:** Bei Unklarheit zuerst den Nutzer fragen, statt selbst zu entscheiden; steht in der CLAUDE.md unter „Kommunikation und Pflege“. Grund für reinen Text: Verhalten im Gespräch ist technisch nicht erzwingbar.
**Verworfen:** `SKIP=mypy` (weicht die erzwungene Regel auf).
**Ergebnis:** Spezifikation Version 2 freigegeben, Doku-Commit `86cf260`. Der `test-writer` schrieb 870 Tests in 10 Dateien, rot nur wegen fehlender Module; zur Kontrolle baute er eine Referenzimplementierung im Scratchpad (870 grün, 12 eingebaute Fehler erkannt) und löschte sie danach, damit der `developer` sie nicht sieht. Kostenschätzung (Preise Stand 2026-11-03, laut claude-api-Referenz): Sonnet 5.5 kostet 2 $ Input, 10 $ Output, 0,10 $ Cache-Read pro 1 Mio. Tokens, Haiku 5.5 0,10 $ / 0,50 $; ein Lauf mit 20 Schritten kostet mit Caching etwa 0,20–0,35 $, ohne Caching etwa 1 $; Messreihe nur mit Sonnet (5 Abläufe × 20 Läufe): etwa 20–35 $.

## 2026-12-04 – Keine dritte Guard-Runde, weiter mit Harness-Recherche
**Problem:** Nach Runde 2 sind noch Umgehungen des Guards offen (`timeout`, Backticks, `{ }`, Funktionen, `source`, `Start-Process`).
**Ansätze:** dritte Runde jetzt oder später.
**Gewählt:** Keine dritte Runde. Grund: Die Lücken treten nur bei absichtlicher Umgehung auf, pre-commit und CI fangen sie zusätzlich ab, und das eigentliche Projekt hat noch keinen Code. Die Lücken bleiben als bekannte Grenze in `docs/HARNESS-REGELN.md`.

## 2026-12-03 – Guard-Hook live (erster vollständiger Test-first-Durchlauf)
**Problem:** Beim ersten vollständigen Test-first-Durchlauf (Guard-Hook) verlangte der pre-commit-Hook grüne Tests schon beim Commit, Test-first braucht aber einen Commit mit roten Tests. Der `verifier` fand in Runde 1 Lücken: verschachtelte Shells (`bash -c`, `eval` usw.), die Abkürzungen `--ha` und `--for` und ein Fehlalarm bei Heredocs waren nicht abgedeckt.
**Gewählt:**
- **Hooks:** pytest läuft beim Push (`pre-push`), ruff und mypy weiter beim Commit.
- **Runde 2:** alle Lücken aus Runde 1 schließen; neu ist G4: Unprüfbare Befehle wie kodierte Befehle, `curl | bash` oder offene Anführungszeichen werden blockiert, Heredocs gelten als Daten. Der Guard-Code liegt jetzt in drei Dateien, Änderungen am Guard erfordern deshalb eine Bestätigung (C1).
**Ergebnis:**
- **Ablauf Runde 1:** Spezifikation `docs/HARNESS-REGELN.md` (Hauptagent) → `test-writer` (Opus) schreibt 564 Tests, rot → `verifier` committet die Tests (`330fbf8`) → `developer` implementiert, alle Tests grün, Tests unverändert → `verifier` prüft und committet (`eef1bd3`).
- **Ablauf Runde 2:** Spezifikation, 405 Tests (`d2e4b81`), Implementierung in drei Modulen (`c99af51`).
- **Live geprüft:** Ein Write des Hauptagenten nach `src/` wird mit D1 blockiert; `git commit --no-verify` wird in Bash und PowerShell mit G2 blockiert; beim Hauptagenten fehlt `agent_type` (Annahme aus der Recherche bestätigt).
- **Tests:** insgesamt 969 grün. Nicht abgedeckt (Gegenprobe des `verifier`): `timeout`, Backticks, `{ }`, Funktionen, `source`, `Start-Process`; sie stehen als bekannte Grenze in `docs/HARNESS-REGELN.md`.

## 2026-12-03 – Determinismus: vorhersagbar und begrenzt
**Problem:** Der Agent soll keine fremde Aufgabe ausführen, keine Tokens endlos verbrennen und bei Unsicherheit zurückfallen, z. B. auf eine Rückfrage beim Menschen. Streng deterministisch (gleiche Eingabe, gleiche Ausgabe) schafft ein LLM nicht garantiert, auch nicht mit Temperatur 0.
**Gewählt:** „vorhersagbar und begrenzt“: Der Harness drumherum ist deterministisch, das Modell nur ein Baustein darin. Für „ich weiß nicht weiter“ ist eine feste Reaktion (Rückfrage beim Menschen) definiert, statt dass das Modell improvisiert.
- **Endliche Zustandsmaschine:** Jeder Lauf endet in genau einem von vier Endzuständen: `ERFOLG` (Endzustand geprüft), `BRAUCHT_INPUT` (Rückfrage), `FEHLGESCHLAGEN`, `ABGEBROCHEN` (Budget).
- **Harte Budgets** für Schritte, Tokens, Kosten und Zeit, dazu eine Schleifenerkennung.
- **Aufgabenbindung:** Eine Policy prüft jede Aktion gegen Aufgabe und Allowlist, bevor sie ausgeführt wird (siehe Sicherheit).
- **Eskalation:** Replay (voll deterministisch) → GUI-Owl → Sonnet → Mensch.
- **Varianz senken:** Temperatur 0, feste Modellversion und Seed (vLLM).
- **Tests:** Property-based bzw. zustandsbasiert (Hypothesis): Jeder Lauf terminiert in einem der vier Endzustände, Budgets werden nie überschritten, und keine Aktion außerhalb der Policy wird ausgeführt.

## 2026-12-03 – Harness-Pflege (Reddit-Thread „57 papers“, ausgewertet vom `researcher`)
**Problem:** Im eigenen Setup waren fast alle Regeln nur Prosa, die CLAUDE.md hatte 322 Zeilen, und Regeln standen mehrfach an verschiedenen Stellen. Die Auswertung eines Reddit-Threads (r/ClaudeAI) und der Fassung von Marmelab („The State Of AI Harness Engineering 2026“, 24.09.2026) durch den `researcher` stützt: Die Instruktionsdatei bleibt kurz und dient als Inhaltsverzeichnis (OpenAI, 11.02.2026); Regeln werden durch Hooks, Linter und CI erzwungen statt nur als Prosa; wenige, breite Tools statt vieler kleiner; Regeln regelmäßig pflegen und überflüssige streichen.
**Gewählt:** alle Vorschläge umsetzen, dazu der Grundsatz **„erzwingen statt beschreiben“**: Regeln werden technisch durchgesetzt, Dateien eindeutig referenziert, damit nicht gesucht oder die falsche Datei geöffnet wird. Nur was immer gebraucht wird, steht in der CLAUDE.md; alles andere ist verlinkt oder liegt in `.claude/rules/` mit Pfadfilter. Das Prüfskript stellt sicher, dass jeder Verweis auf eine existierende Datei zeigt.
**Verworfen:** `@`-Importe als Mittel zum Token-Sparen. Grund: Laut Claude-Doku wird die Datei bei jedem Start komplett geladen.
**Ergebnis:**
1. Git-, Test- und Rollenregeln als Claude-Code-Hook `.claude/hooks/guard.py` (Spezifikation in `docs/HARNESS-REGELN.md`, Tests vom `test-writer`) und als Prüfskript für unveränderte Tests.
2. pre-commit (ruff, mypy, pytest, gitleaks, kein Commit auf main) und CI-Job „Checks“ vor dem bezahlten Gate.
3. `CLAUDE.md` von 322 auf ca. 80 Zeilen gekürzt (Inhaltsverzeichnis plus harte Regeln). Die Details stehen in `docs/PROJEKT.md`, die Code-Regeln in `.claude/rules/code.md` (lädt nur bei Code-Dateien). Ein Prüfskript erzwingt ≤ 200 Zeilen und gültige Verweise.
4. Pflege-Checkliste `docs/HARNESS-PFLEGE.md`.

## 2026-12-03 – Recherche über den `researcher` statt aus dem Gedächtnis
**Problem:** Claude hat die Frage „mypy, pyright oder ty?“ aus dem Trainingswissen beantwortet, das bis Mitte 2026 reicht. Der aktuelle Stand (z. B. die Reife von ty) war damit unsicher.
**Gewählt:** Bei Fragen, die Claude nicht sicher beantworten kann, wird der `researcher` gestartet. Material des Nutzers (z. B. Reddit-Diskussionen) geht ebenfalls an den `researcher`, der daraus ein Fazit und Tipps für das Agentic Coding und das Projekt ableitet. Die Regel gilt global für alle Projekte.
**Ergebnis:** Erster Einsatz: Vergleich der Type Checker mypy, pyright und ty (Ergebnis im Eintrag „Keine Typfehler“).

## 2026-12-03 – Keine Typfehler
**Problem:** Python prüft Type Hints zur Laufzeit nicht. Typfehler fallen sonst erst beim Ausführen auf.
**Ansätze:** Der `researcher` verglich am 2026-12-03 mypy 2.4.1, basedpyright 1.40.2 und ty 1.1.0.
- **ty:** erst seit dem 01.12.2026 stabil; kein Strict-Schalter, erzwingt keine Annotationen, Minor-Releases dürfen neue Fehler bringen.
- **basedpyright:** am strengsten, meldet aber viele Fehlalarme bei Bibliotheken ohne Typen und bei Pydantic.
- **mypy:** klares `--strict`, offizielles Pydantic-Plugin, am weitesten verbreitet.
**Gewählt:** Es darf keine Typfehler geben; mypy bleibt der Type Checker.
- **Umsetzung:** `mypy --strict` über das ganze Paket als Pflicht in pre-commit, CI und beim `verifier`. Pydantic validiert alle Daten von außen. `# type: ignore`, `Any` und `cast` nur mit Fehlercode und Begründung. Regeln in den Agenten `developer`, `test-writer` und `verifier` sowie in `docs/TEST-STRATEGIE.md`. Konfiguration und CI-Job kommen in Meilenstein 1, weil es noch kein Python-Paket gibt.
**Verworfen:** vorerst ty, basedpyright (Gründe siehe Ansätze); ty wird später als zusätzlicher, unverbindlicher CI-Check erwogen.

## 2026-12-03 – Test-first, alle Testarten
**Problem:** Wenn KI Tests nach dem Code schreibt, sind sie oft auf die Implementierung zugeschnitten und prüfen nichts Wesentliches.
**Gewählt:** Alle sinnvollen Testarten. Tests entstehen **vor** dem Code. Test-first allein reicht nicht, wenn derselbe Agent danach den Code schreibt und die Tests anpassen darf. Deshalb getrennte Rollen: neuer Subagent `test-writer` (kennt die Implementierung nicht), Tests als eigener Commit, `developer` darf Tests nicht ändern, `verifier` prüft per Diff, dass die Tests unverändert sind, und misst die Teststärke mit Mutation Testing (`mutmut`). Testarten und Werkzeuge in `docs/TEST-STRATEGIE.md`.
**Verworfen:** visuelle Regressionstests der eigenen Oberfläche und Lasttests (nicht relevant).

## 2026-12-03 – Arbeit über Subagents statt im Hauptagenten
**Problem:** Der Hauptagent soll nicht selbst entwickeln, recherchieren und verifizieren. Spezialisierte Subagents sollen das mit passenden Skills übernehmen.
**Gewählt:** Drei Subagents (global für alle Projekte): `researcher` (Recherche vor dem Programmieren, nur lesen), `developer` (Code nach TDD bzw. systematischem Debugging, kein Commit oder Push) und `verifier` (Prüfung mit Belegen vor jeder Fertig-Meldung, führt Commit, Push oder PR nur auf ausdrücklichen Auftrag aus). Triviales macht der Hauptagent direkt, aber Commit, Push und PR laufen immer über den `verifier`. Modelle: **Opus für Planung** (Hauptagent, `Plan`, `researcher`), **Sonnet für Coding** (`developer`) und Verifikation (`verifier`); der `test-writer` läuft auf **Opus**, weil gute Tests gründliches Durchdenken der Randfälle brauchen und sie die Qualität des ganzen Codes absichern.
- **Skills:** `developer` nutzt `test-driven-development`, bei Fehlern `systematic-debugging` und bei Playwright-Code `playwright-best-practices`. `verifier` nutzt `verification-before-completion` und beim Branch-Abschluss `finishing-a-development-branch`.
**Verworfen:** „Immer delegieren“ (auch Trivialfälle), weil jeder Subagent den Kontext neu aufbaut und Tokens kostet. Skill `setup-pre-commit`: Husky/JS statt Python, für Python nimmt das Projekt `pre-commit`.
**Ergebnis:** Ersetzt die bisherige Regel „Subagents nur, wenn es sich lohnt“.

## 2026-12-03 – MCP-Server für die Entwicklung
**Problem:** Für die Entwicklung kamen MCP-Server als Werkzeugzugriff in Frage.
**Ansätze:** GitHub-MCP, Doku-Server (z. B. Context7), Playwright-MCP, Docker-MCP, Datenbank- bzw. Filesystem-MCP.
**Gewählt:** Zwei Kandidaten merken, vorerst nichts installieren: **Doku-Server** (aktuelle Doku zu vLLM, Playwright und Anthropic-SDK; ab Meilenstein 1, falls veraltete Doku stört) und **Playwright-MCP** (Web-Test-Apps erkunden; ab Meilenstein 2).
**Verworfen:** GitHub-, Docker- und Filesystem-MCP. Grund: `gh`, `docker` und die eingebauten Tools decken das ab. Jeder Server kostet Kontext-Tokens und vergrößert die Angriffsfläche für Prompt Injection.

## 2026-12-01 – PR #1 gemergt, Kostenregel für Branches
**Problem:** Jeder Push und jeder PR löst Gate-Läufe aus und erzeugt Kosten.
**Gewählt:** so viel wie möglich in **einem Branch** erledigen: ein Branch pro Meilenstein bzw. Arbeitspaket. Lokal committen, erst pushen bzw. den PR öffnen, wenn das Paket fertig ist. Fixes nach dem Review gesammelt in einem Push. Keine Einzel-Pushes nur für Doku. Grund: Kosten. Steht in der CLAUDE.md unter „Harte Regeln“.
**Ergebnis:** PR #1 (Security-Gate, gitleaks 8.30.1, Doku) als Merge-Commit `a89e934` gemergt, Branch gelöscht; das Gate war im letzten Lauf grün.

## 2026-12-01 – Gegentest des Gates mit hartcodiertem Fake-Key (PR #2)
**Problem:** Ob beide Schichten des Gates einen hartcodierten Anthropic-Key erkennen, war ungeprüft. Ein Test-PR (#2) mit einem Fake-Key (`sk-ant-api03-…`) in `src/click_agent/anthropic_client.py` ergab im 1. Lauf: Claude ❌ (1 HIGH-Befund, Inline-Kommentar im PR), gitleaks ✅, der Key wurde dort also nicht erkannt. Ursache: `gitleaks-action` v3.0.0 installiert standardmäßig gitleaks 8.24.3, und das hat keine Regel `anthropic-api-key`; erst neuere Versionen haben sie (aktuell 8.30.1).
**Gewählt:** `GITLEAKS_VERSION: 8.30.1` in beiden Workflows gepinnt.
**Ergebnis:** 2. Lauf: gitleaks ❌ (`anthropic-api-key`) und Claude ❌, beide Schichten lehnen ab. Die KI-Prüfung fing die Lücke der deterministischen Prüfung ab. PR #2 geschlossen, Test-Branch gelöscht; der Fake-Key war nie auf `main`.

## 2026-12-01 – Erster Test des PR-Security-Gates (PR #1)
**Problem:** Der erste Lauf des PR-Security-Gates (PR #1) zeigte zwei Befunde. Im eigenen Workflow gab `find -prune` mit `-delete` Exit-Code 1. Der Fehlalarm-Filter der Action nutzt fest eingebaut `claude-3-5-haiku-20241022` (seit 19.02.2026 abgeschaltet → 404); er schaltet sich dann selbst ab, und es greifen nur die festen Ausschlussregeln. Das ist die sichere Richtung (eher mehr Befunde), aber es gibt keine Fehlalarm-Filterung; beheben ließe sich das nur per Fork.
**Gewählt:** Workflow-Bug mit `-not -path './.git/*'` behoben. Der Filter bleibt abgeschaltet, kein Fork. Grund: sichere Richtung (eher mehr Befunde).
**Ergebnis:** Ohne bzw. mit leerem Key ❌ wie erwartet (fail closed funktioniert). Mit Key ✅ nach ca. 30 s; laut Ergebnis-JSON 8 Dateien geprüft, `review_completed: true`, 0 Befunde (Claude CLI 2.1.197). Die Warnung „Keine Prüfanweisungen auf main“ war erwartet, die Datei kommt erst mit diesem PR auf `main`. Der Positivtest steht im Eintrag „Gegentest des Gates“.

## 2026-12-01 – Kosten der CI und `claude-code-security-review` für PRs härten
**Problem:** Kosten der CI und Eignung von `claude-code-security-review` für Pull Requests samt Härtung gegen Prompt Injection waren zu klären.
- **Kosten:** API-Tokens (Sonnet 5.5: 2 $ / 10 $ pro 1 Mio. Tokens), geschätzt ca. 0,10–0,50 $ pro Review (die Action macht zusätzlich einen Filterlauf gegen False Positives), dazu GitHub-Actions-Minuten (für private Repos gilt ein monatliches Freikontingent).
- **Analyse der Action** (Stand: letzter Commit `0c6a49f` vom 11.02.2026): Sie läuft nur bei `pull_request` und startet `claude` mit nur `--disallowed-tools Bash(ps:*)` im Repo-Ordner; `GITHUB_TOKEN` und `ANTHROPIC_API_KEY` liegen in der Prozess-Umgebung. Hauptrisiko: Claude lädt die Projekt-Settings (`.claude/settings.json`, `.mcp.json`, `CLAUDE.md`) aus dem PR-Branch; ein manipulierter PR könnte sich so selbst Bash bzw. Web freischalten und die Secrets abgreifen. Das Standardmodell ist alt (`claude-opus-4-1`). Die Action ist fail open (Fehler werden zu 0 Befunden) und prüft ohne `run-every-commit` nur den ersten Stand eines PRs.
- **Branch Protection:** Branch Protection und Rulesets sind im privaten Repo mit GitHub Free nicht verfügbar (API: „Upgrade to GitHub Pro or make this repository public“). Das Gate zeigt ❌, verhindert den Merge aber nicht technisch.
**Ansätze:** Härtung der Action: nur PRs aus dem eigenen Repo, keine Forks, kein `pull_request_target`; SHA-Pinning; minimale Rechte (`contents: read`, `pull-requests: write`); Projekt-Claude-Config vor dem Lauf entfernen; Managed Settings im Runner mit Deny für Bash, Write, Edit, WebFetch und WebSearch sowie gesperrtem Bypass (laut Guide nicht überschreibbar); Egress-Allowlist per `harden-runner` (optional); eigene Injection-Anweisungen über `custom-security-scan-instructions`, Modell `claude-sonnet-5-5`.
**Gewählt:** **PR-Workflow.** Claude analysiert jeden PR und entscheidet, ob er gemergt werden darf.
- **`pr-security-gate.yml`:** gitleaks plus das gehärtete `claude-code-security-review` (SHA `0c6a49f`, Sonnet 5.5, `run-every-commit`). Der eigene Entscheidungsschritt (fail closed) blockiert bei HIGH- oder MEDIUM-Befunden, bei Fehlern und bei fehlendem Key; er fängt auch das fail-open-Verhalten ab.
- **Prüfregeln:** `.github/security-review/scan-instructions.txt`, werden aus `main` geladen.
- **Push auf `main`:** nur noch `secret-scan.yml` mit gitleaks; der alte Workflow `security-review.yml` ist entfernt.
**Ergebnis:** Managed-Settings-Pfad und -Keys sind laut Claude-Code-Doku verifiziert (`/etc/claude-code/managed-settings.json`, Bare-Tool-Deny, `allowManagedPermissionRulesOnly` ignoriert auch `--allowedTools`).

## 2026-12-01 – Security-Review-Agent als CI/CD bei Push auf main
**Problem:** Der Enterprise Security Guide soll in einen Subagenten münden, der bei jedem Push auf `main` läuft, wie eine CI/CD-Pipeline.
**Gewählt:** Subagent plus Workflow mit zwei Schichten, nach dem Guide:
- **Notizen:** `docs/SECURITY-GUIDE-NOTIZEN.md`.
- **Subagent:** `.claude/agents/security-reviewer.md` (Prüfliste: Secrets, Abhängigkeiten inkl. CLAUDE.md, `.claude/` und Workflows, Datenabfluss, Injection-Abwehr im Harness, Sandbox, CI).
- **Workflow:** `.github/workflows/security-review.yml` mit **gitleaks** (deterministisch, kostenlos) und **Claude-Review** (Sonnet 5.5, max. 25 Turns, 15 Min. Timeout); `dependabot.yml` für Action-Updates.
- **Sicherheit:** Token nur mit `contents: read`; der Agent hat kein Bash und kein Web, der Diff wird vorab berechnet; Actions auf Commit-SHA gepinnt; fail closed (kein Report oder unbekanntes Urteil lässt den Job scheitern); Repo-Inhalte gelten als Daten.
**Verworfen:**
- Die offizielle `claude-code-security-review`-Action: Sie unterstützt nur PRs (Push direkt auf `main`), ist laut README nicht gegen Prompt Injection gehärtet und nur als `@main` verfügbar. (Später für PRs doch gehärtet eingesetzt, siehe Eintrag „Kosten der CI …“.)
- Ein lokaler Git-Hook: Er kostet bei jedem Commit API-Geld und lässt sich umgehen.

## 2026-12-01 – GitHub-Repo angelegt
**Problem:** Der Code brauchte ein GitHub-Repo und einen Python-Paketmanager.
**Gewählt:**
- **Repo:** `click-agent`, **privat**; das Repo kann später öffentlich werden. Der Name beschreibt das Projekt unabhängig vom Firmennamen.
- **Paketmanager:** `uv`.
**Ergebnis:** `git init` (Branch `main`), `.gitignore` (Secrets, Python, Laufdaten), Kurz-README, erster Commit, Push nach GitHub.

## 2026-11-27 – Alleinstellungsmerkmale (USPs)
**Problem:** Das Projekt braucht Alleinstellungsmerkmale, die es von bestehenden Lösungen abheben.
**Ansätze:** (1) selbstheilende Automatisierung, (2) datenschutz-konformer Hybrid mit Schwärzung, (3) Flugschreiber und Dashboard, (4) Testreihe gegen Prompt Injection mit Kennzahl, (5) Wirtschaftlichkeitsrechnung, (6) Aufgaben per Sprache.
**Gewählt:** 1, 2, 3. Die USPs kommen erst nach dem sauberen Kern.
**Verworfen:** 4 und 5 als eigene USPs. Der Schutz vor Prompt Injection bleibt trotzdem Kernanforderung, und Kostenvergleich bzw. Break-even stehen ohnehin in den Anforderungen.

## 2026-11-27 – Unsicherheitserkennung bei GUI-Owl (für USP 2)
**Problem:** Der Harness muss erkennen, wann GUI-Owl unsicher ist, um an Sonnet oder einen Menschen zu eskalieren. Laut Recherche ist die Selbsteinschätzung des Modells unzuverlässig (HyperClick); besser sind Token-Konfidenz (PACE) und Streuung beim Mehrfach-Sampling (SafeGround, GUI-RC). GUI-Owl-8B schafft ca. 52 % auf OSWorld, aber laut Sekundärquelle nur ca. 6 % auf OpenComputer, generalisiert also schwach. Eine offizielle Fehlertaxonomie wurde nicht gefunden.
**Gewählt:** vier Schichten. (A) Schwachstellen-Karte: aus den OSWorld-Testfällen, an denen GUI-Owl gescheitert ist, eine „Caution“ ableiten (Startwert), dann eigene Testdaten. (B) Token-Konfidenz. (C) Selbstkonsistenz nur bei Auffälligkeit. (D) Ergebnisprüfung. Der Schwellwert hängt vom Risiko der Aktion ab und wird an eigenen Läufen kalibriert. Details in `docs/RECHERCHE-UNSICHERHEIT.md`.

## 2026-11-27 – Kosteneffizienz
**Problem:** Entwicklung und Testing sollen so kosteneffizient wie möglich sein.
**Gewählt:** Den Harness zuerst ohne Modell testen. Haiku 5.5 für die Fehlersuche, Sonnet 5.5 für echte Messungen. Prompt Caching, Schrittlimits, Kosten pro Schritt loggen. Volle Messreihen erst bei stabilen Abläufen und nach Kostenschätzung (Details in `docs/PROJEKT.md`). Die Screenshot-Historie wird bei Sonnet 5.5 nicht gekürzt (siehe Harness-Recherche). Für den fairen Vergleich bleiben die Vergleichsmessungen beim Modell aus den Anforderungen.

## 2026-11-27 – Reihenfolge: zuerst Claude, dann Server
**Problem:** Es war festzulegen, ob zuerst die Basis mit Claude oder der GPU-Server mit GUI-Owl aufgebaut wird.
**Gewählt:** Zuerst die Basis mit Claude bauen (Harness-Kern, Claude-Adapter, Docker-Umgebung, Logging). Erst wenn sie steht, kommt der **SSH-Key für den GPU-Server**. Grund: Die Basis lässt sich ohne Serverkosten entwickeln und testen. Wenn danach GUI-Owl dazukommt, lassen sich Fehler klar dem Modell zuordnen.

## 2026-11-27 – Quantisierung für GUI-Owl
**Problem:** 8B-Gewichte in BF16 belegen ca. 16–17 GB der 24 GB VRAM. Für KV-Cache und Screenshot-Tokens bleibt dann wenig Platz.
**Ansätze:** BF16 (keine Quantisierung), FP8, AWQ bzw. GPTQ 4-Bit. Kriterien: VRAM-Bedarf, Verlust bei der Klickgenauigkeit, vLLM-Unterstützung, fertige Gewichte verfügbar.
**Gewählt:** Empirisch testen, sobald die GPU-Rechenleistung gemietet ist, und die Varianten mit den Messwerten vergleichen (v. a. Action Accuracy, Task Success Rate, Execution Time). Bis dahin keine Festlegung.

## 2026-11-27 – Messwerte für die Bewertung
**Problem:** Die Bewertung braucht feste Messwerte, und das Logging muss sie erfassbar machen.
**Gewählt:** Sechs Messwerte: Task Success Rate, Action Accuracy, Execution Time, Number of Steps, Recovery Rate, Cost per Task (Details in `docs/PROJEKT.md`). Das Logging im Harness erfasst alle sechs Werte pro Schritt bzw. Aufgabe, darunter Verifikationsergebnis, Fehler- bzw. Recovery-Markierung und Tokens.

## 2026-11-27 – Agent Harness
**Problem:** Ein Modell, das direkt Aktionen ausführt, ist unsicher, unzuverlässig und schwer zu messen.
**Ansätze:** eigener Harness oder bestehender (z. B. Claude Agent SDK, Computer-Use-Toolset). Kriterium: Er muss neben Claude auch GUI-Owl über vLLM unterstützen.
**Gewählt:** Ein **Agent Harness**, der Schleife, Beobachtung, Ausführung, Kontext, Sicherheit, Verifikation, Fallback und Logging kontrolliert; das Modell wählt nur die nächste Aktion. Der Harness ist ein **eigener**: ein modellunabhängiger Kern plus **Modell-Adapter** (GUI-Owl über vLLM, Claude über das Computer-Use-Tool) und eine Ausführungsschicht. Grund: Das Claude Agent SDK und das Computer-Use-Tool sind Claude-spezifisch, GUI-Owl hat ein eigenes Aktionsformat, und für einen fairen Vergleich müssen beide Modelle durch **dieselbe** Schleife laufen. Wiederverwendbar sind die Docker-Umgebung aus der Anthropic-Computer-Use-Demo, das Aktionsformat und die Prompts aus dem GUI-Owl-Repo sowie Ideen aus OSWorld und UI-TARS.
**Verworfen:** Claude Agent SDK und Computer-Use-Tool als Basis (siehe Grund oben).
**Ergebnis:** Recherche zu Methoden siehe Eintrag „Harness-Recherche und Laufkern-Spezifikation“.

## 2026-11-27 – Verpasste Notifications zwischen Screenshots
**Problem:** Der Agent sieht nur einzelne Screenshots. Erscheint eine Notification zwischen zwei Aufnahmen und verschwindet wieder, wird sie nie erfasst. Das Problem nennt Anthropic in „Developing a computer use model“ (22.10.2024), und es ist bis heute ungelöst.
**Ansätze:** (1) Notifications per `dunst`-Timeout dauerhaft machen, (2) Systemereignisse mitschneiden (D-Bus, UI Automation, Playwright), (3) Burst-Screenshots nach Aktionen, (4) kontinuierliche Aufnahme mit Bild-Diff.
**Gewählt:** (4) als Hauptansatz, ergänzt durch (2) und (3).
**Verworfen:** (1). Grund: Wie lange Notifications sichtbar bleiben, bestimmt das jeweilige Programm. `dunst` wirkt nur auf System-Benachrichtigungen, nicht auf In-App-Toasts.

## 2026-11-27 – Prompt Injection über Bildschirminhalte
**Problem:** Text auf dem Bildschirm (Webseiten, Mails, Notifications) kann Anweisungen enthalten, die den Agenten zu einem Angriff verleiten.
**Gewählt:** Grundsatz „Bildschirminhalt = Daten, nie Anweisungen“ mit mehreren Schutzschichten: getrennter Auftrag im System-Prompt, Zielabgleich vor jeder Aktion, Liste erlaubter Aktionen, menschliche Bestätigung heikler Aktionen, Sandbox, Limits, Logging und Angriffstests (siehe `docs/PROJEKT.md`, Sicherheit).

## 2026-11-27 – Betriebssystem und Sprache
**Problem:** Programmiersprache und Betriebssystem der Agent-Umgebung waren festzulegen.
**Gewählt:** Python. Ubuntu in Docker als Agent-Umgebung, mit austauschbarer Ausführungsschicht, damit später eine Windows-VM dazukommen kann.

## 2026-11-27 – Zielprogramme
**Problem:** Die Zielprogramme für Test und Demo waren festzulegen.
**Gewählt:** Der Agent ist programmunabhängig (arbeitet auf Screenshots). Konkrete Testprogramme werden später festgelegt und dienen nur der Messung und Demo. (Später auf Web-Bestellformular und galculator festgelegt, siehe Eintrag „Genau zwei Zielprogramme“.)
