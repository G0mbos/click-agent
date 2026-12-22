# Ergebnisbericht: Barbuchung in GnuCash, lokal gegen Sonnet

Stand: 2026-12-22. **Ergebnis des Proof of Concept ist der Adapter `owl-ft` aus Lauf 1 mit festem Auftragssatz und Angleichung des Buchungstexts: 29/30 in der Endmessung (Abschnitt 3a).** Die Adapter owl-ft2, owl-ft3 und owl-ft4 (Abschnitt 5a) waren schlechter und werden nicht eingesetzt; Messungen C2 und E mit ihnen entfallen.

## Überblick
Ein lokaler Click Agent (GUI-Owl-1.5-8B mit Adapter) bedient GnuCash per Screenshot; gemessen wird der Workflow Barbuchung. In der Endmessung bucht der lokale Agent 29/30 Aufgaben richtig und erfüllt die Abnahmeschwelle (Abschnitt 9). Vorher-Stand (Messung A, wechselnder Wortlaut): lokal 25/30, Sonnet 5.5 30/30 nach dem Hauptmaßstab (zeichengenau 23/30 und 28/30). Die wichtigste Grenze: Der Startbildschirm muss stimmen; bei anderem Startzustand (Messung C) gelang lokal 0/20. Zwei weitere Trainings (owl-ft2/3 mit Sonderfall-Daten, owl-ft4 mit mehr Normalstart-Daten) verbesserten das Ergebnis nicht; die wahrscheinliche Ursache liegt in den Trainingsdaten (Abschnitt 5a).

**Hauptmaßstab:** Die Buchung ist am Ende richtig, ab dem Startbildschirm: Datum, Beleg, beide Konten, Betrag, Richtung, genau 1 Buchung, 102 Konten. Beim Buchungstext sind andere Groß-/Kleinschreibung und ausgeschriebene Abkürzungen zulässig, andere Abweichungen nicht. Alle Auswertungen stammen aus der Datenbank am Laufende.

## 1. Aufgabe und Aufbau
- **Workflow:** Barbuchung in GnuCash 4.13 (Kassenbuchung mit Datum, Beleg, Text, Gegenkonto, Betrag). Die Zielprüfung liest die SQLite-Datei und prüft auch die Buchungsrichtung ([SPEC-GNUCASH.md](SPEC-GNUCASH.md), Abschnitt 12).
- **Lokal:** GUI-Owl-1.5-8B (FP8, vLLM) mit LoRA-Adapter `owl-ft`, ohne Plan ([SPEC-GUI-OWL-ADAPTER.md](SPEC-GUI-OWL-ADAPTER.md), Abschnitt 12).
- **Referenz:** Claude Sonnet 5.5 ohne Plan, dieselben Aufgaben. Budget je Aufgabe 2,00 $ und 600 s, höchstens 30 Schritte (wie lokal).
- **Erfolg in den Messungen A bis E:** Exit-Code 0 und Buchungsrichtung per Datenbank korrekt (zeichengenau). Endmessung: Hauptmaßstab, zeichengenau zusätzlich angegeben. Intervalle: Wilson 95 %.
- **Fertiger Stand (Endmessung):** `owl-ft` ohne Plan-Schritte, mit festem Auftragssatz aus dem Plan ([SPEC-PLANER.md](SPEC-PLANER.md), Abschnitt 15) und Angleichung des Buchungstexts (Abschnitt 16).
- Reproduzieren: [SETUP.md](SETUP.md).

## 2. Ansatz
- **Harness:** Schleife beobachten → entscheiden → ausführen → prüfen, mit harten Budgets, garantierten Endzuständen und Policy ([SPEC-LAUFKERN.md](SPEC-LAUFKERN.md)).
- **Schutz:** verbotene Fenster ([SPEC-LAUFKERN.md](SPEC-LAUFKERN.md), Abschnitt 12), Zählprüfungen, Zielprüfung per SQLite ([SPEC-GNUCASH.md](SPEC-GNUCASH.md)), Rückfrage beim Menschen statt Raten ([SPEC-RUECKFRAGE.md](SPEC-RUECKFRAGE.md)).
- **Nachtraining** ([SPEC-TRAININGSDATEN.md](SPEC-TRAININGSDATEN.md), Abschnitte 2, 3, 7):
  1. Vorführung aufzeichnen und korrigieren.
  2. Läufe mit Zufallswerten sammeln. Herkunftsregel: nur lokale Läufe, nie Ausgaben von Sonnet.
  3. QLoRA mit ms-swift auf GUI-Owl-1.5-8B.
  4. Adapter in vLLM (FP8) bereitstellen ([SPEC-GUI-OWL-ADAPTER.md](SPEC-GUI-OWL-ADAPTER.md)).
  5. Messung A–E ([SPEC-MESSREIHE.md](SPEC-MESSREIHE.md)).

| Messung | Prüft |
|---|---|
| A | neue Werte |
| B | unbekannte Konten |
| C | anderer Startzustand |
| D | neue Formulierung |
| E | Regression auf älteren Aufgaben |

C2 sind vier Startzustände, die in keinem Training vorkamen; sie gehören zu Lauf 2.

## 3. Vorführung und Reproduktion
- **Demo-Video:** [media/barbuchung-owl-ft.mp4](media/barbuchung-owl-ft.mp4). Lokales Modell owl-ft, Barbuchung, 18 Schritte, etwa 110 s, Ziel erreicht und per Datenbank geprüft. Es kommen nur erfundene Werte vor. Das Video ist für das Repo auf 960 px und 5 Bilder/s verkleinert.
- **Ein Befehl für einen vollständigen Ablauf:** `scripts/barbuchung_demo.sh --modell owl-ft` (oder `--modell sonnet`). Das Skript erzeugt eine Aufgabe mit Zufallswerten, führt sie in der Sandbox (Docker) aus und legt Video, Ereignisdatei, Endbild und Exit-Code ab. Aufsetzen: [SETUP.md](SETUP.md).

## 3a. Hauptergebnis: Endmessung mit `owl-ft`
Alle Läufe dieses Abschnitts liefen mit `owl-ft` einzeln nacheinander.

| Stand | Aufgaben | richtig (Hauptmaßstab) | zeichengenau |
|---|---|---|---|
| Vorher: Messung A, wechselnder Wortlaut | 30 | 25/30 | 23/30 |
| Zwischenmessung: fester Auftragssatz | 30 neue (Seed 201) | 30/30 | 28/30 |
| **Endmessung: fertiger Stand (Commit 37a7935)** | 30 ganz neue (Seed 202) | **29/30** (Wilson 95 % etwa 83–99 %) | **29/30** |

Sonnet 5.5 erreichte auf den Aufgaben der Messung A 30/30 bzw. 28/30 (Abschnitt 4).

- **Endmessung:** Keine der Aufgaben kam in Training oder früheren Messungen vor. In keinem Lauf musste der Text angeglichen werden. Median 100 s je Buchung (98–104 s), Sonnet in Messung A etwa 40 s. Keine falsche Buchung wurde als Erfolg gemeldet.
- **Fehlschlag (Aufgabe 20):** Soll und Haben vertauscht. Das Modell drückte nach der Kontoauswahl nur einmal Tab statt zweimal, der Betrag landete in der falschen Spalte; in allen 29 richtigen Läufen waren es zwei Tab. Die Zielprüfung erkannte den Fehler, die falsche Buchung blieb aber gespeichert und müsste korrigiert werden.
- **Ablauf:** Der Messlauf wurde nach Aufgabe 25 wegen knappen Arbeitsspeichers gestoppt. Aufgabe 26 lief im Container ungestört zu Ende (Exitcode 0 vom Container), 27 bis 30 liefen danach. Kein Lauf wurde wiederholt.
- **Zwischenmessung, Einschränkungen:** 21 Läufe entstanden vor der Umsetzung mit von Hand eingesetztem Satz, 9 mit der Umsetzung. Die Aufgaben 18 und 19 waren zuerst an getippten `%C3%A4` gescheitert und wurden nach der Reparatur wiederholt; ohne Wiederholung 28/30. Die zwei nicht zeichengenauen Läufe (18, 24) schrieben „Betriebsausgaben“ statt „Betriebsausg.“; das war der Anlass für die Textangleichung.
- **Kontrolle der Textangleichung:** Aufgaben 18 und 24 erneut, 2/2 zeichengenau. Angeglichen wurde nur in Aufgabe 18, in Aufgabe 24 tippte das Modell den Text selbst richtig.
- **Vergleich mit Sonnet nur eingeschränkt:** Sonnet lief auf den 30 Aufgaben der Messung A, nicht auf denen der Endmessung.
- **Geltung:** nur für die Barbuchung mit festem Plan und passendem Startbildschirm; jede andere Aufgabe braucht einen eigenen Plan mit eigenem Satz.

## 4. Vorher-Stand: Messung A (30 identische Aufgaben, neue Werte, zeichengenau)
| Messwert | lokal owl-ft | Sonnet 5.5 | hybrid (Abschätzung) |
|---|---|---|---|
| Erfolgsquote | 23/30 = 77 % (59–88 %) | 28/30 = 93 % (79–98 %) | 28/30 = 93 % |
| Action Accuracy (Einzelschritt, 57 Val-Schritte) | 51/57 = 89 % (Basismodell 12/57 = 21 %) | nicht gemessen | – |
| Dauer Median je Lauf | 98 s (Erfolg 97 s) | 40 s | ≈ lokal + Sonnet für 7/30 |
| Schritte Median (Erfolg) | 17 | 9 | – |
| Recovery (Erfolg nach abgelehnter Erfolgsmeldung) | 0 von 4 | 0 von 2 | – |
| API-Kosten | 0 $ | 1,89 $ gesamt; 0,063 $ je Lauf; 0,067 $ je Erfolg | 0,51 $ gesamt = 0,018 $ je Erfolg |
| Input-Tokens je Lauf | 117k | 117k | – |
| Endzustände | 23 Erfolg, 6 braucht_input, 1 abgebrochen | 28 Erfolg, 2 braucht_input | – |

- Die Dauer enthält nicht den Containerstart von etwa 15 s.
- **Hybrid:** lokal zuerst, bei Misserfolg Sonnet. Berechnet aus denselben 30 Aufgaben: Erfolg = lokal ODER Sonnet; Kosten = Sonnet-Kosten nur der 7 lokal gescheiterten Aufgaben. Voraussetzung ist, dass ein Misserfolg erkannt wird (hier über die Zielprüfung).
- **Sonnet-Fehlschläge:** Beide (Aufgaben 1 und 30) scheiterten an der Großschreibung „Nicht“ im Buchungstext. Beide Modelle (lokal und Sonnet) tippten „Nicht“ selbst groß, weil der Aufgabentext es ohne Anführungszeichen mitten im Satz enthält. Die Autovervollständigung von GnuCash stellte beim Korrekturversuch das gespeicherte große N wieder her und verhinderte so nur die nachträgliche Korrektur. Die Buchung selbst war richtig. In Aufgabe 30 fragte Sonnet korrekt per Rückfrage nach. Dieselben zwei Aufgaben scheiterten auch lokal.

## 5. Weitere Messungen lokal (Lauf 1)
| Messung | Ergebnis |
|---|---|
| B: unbekannte Konten | 11/20 = 55 % (34–74 %) |
| D: neue Formulierung | 16/20 = 80 % (58–92 %) |
| C: anderer Startzustand | 0/20 (0–16 %) |
| Basismodell ohne Adapter (Aufgaben aus A, n=10) | 0/10 (0–28 %) |
| E: Regression (11 ältere Aufgaben, je 3 Läufe) | 12/33 gegen 3/33 beim Basismodell |

- Details und Korrekturen: [SPEC-MESSREIHE.md](SPEC-MESSREIHE.md), Abschnitte 7 bis 9.
- Wiederholungen bei temperature 0 lieferten identische Ergebnisse (E: 3× gleich je Aufgabe). Künftig 1 Wiederholung.
- **Fehlerklassen** (Abschnitt 7): Weg verlassen (Kontodialog statt Buchungsfenster), Schleife am Aufklapp-Pfeil im Kontenbaum, veränderter Buchungstext (Abkürzung ausgeschrieben, Großschreibung, verstümmelt), ausgelassenes Datum, Betrag ins Kontofeld getippt, vertauschte Buchungsrichtung.
- **Fehlerbilder bei anderem Startzustand** (Abschnitt 8): Klickziele des gelernten Wegs passen nicht zum aufgeklappten Baum; bei geöffneter Kasse verfälschtes Datum; im Register des falschen Kontos gebucht. Das Nachtraining hat einen festen Weg ab einem Startzustand gelernt.

## 5a. Training 2 bis 4 (Lauf 2): schlechter als Training 1
- **Training 2:** Daten Sammlung 1+2 (2288 train, 116 val), Einstellungen wie Training 1 (QLoRA nf4, r 8, alpha 32, lr 1e-4, cosine, warmup 0,05, max_length 8192), aber 1 statt 2 Epochen. Adapter `owl-ft2` = checkpoint-143, eval_loss 0,0809, eval_token_acc 0,9686, 8 h 32 min.
- **Messung `owl-ft2`:** Probe 1/3; Messung A nach 6 fertigen Läufen abgebrochen: 1/6 gegenüber 5/6 mit `owl-ft` auf denselben Aufgaben. Fehlerbilder: Betrag in „Empfangen“ (Richtung vertauscht), danach Schleife auf ausgegrautem „Schließen“; Erfolg gemeldet, Ziel fehlt.
- **Training 3 (zweite Epoche):** neuer Lauf ab checkpoint-143 von Training 2, lr 5e-5, frischer Lernplan (Resume nicht möglich, der Lernplan war schon bei 0; Neustart mit 2 Epochen hätte ca. 17 h gedauert). eval_loss 0,0875 (Schritt 20) → 0,0779 (Schritt 143, bester). Adapter `owl-ft3`.
- **Messung A mit `owl-ft3`** (30 Aufgaben, Seed 101, 3 parallel): 6/30 (20 %), gegenüber `owl-ft` 23/30 (77 %) und Sonnet 5.5 28/30 (93 %).
  - 12-mal einfacher statt doppelter Klick auf „1000 Kasse“: Das Register öffnet sich nicht, danach Klick auf „Neu“ oder „Bearbeiten“, die Harness stoppt am verbotenen Fenster.
  - 8-mal Erfolg gemeldet, Zielprüfung schlägt fehl (2-mal abgelehnt, dann Rückfrage).
  - 4-mal Schleife.
  - Die Harness fing alle Fehlschläge ab; keine falsche Buchung wurde als Erfolg gezählt.
  - Gegenprobe am selben Abend: `owl-ft` schafft 3/3 der von `owl-ft3` verfehlten Aufgaben, die Umgebung ist ausgeschlossen.
- **Ursache (Untersuchung 2026-12-21):** die Zusammensetzung der Trainingsdaten.
  - Ausgeschlossen: Einstellungen (`args.json` identisch bis auf die Epochen), Format (Training und Einsatz bauen die Anfrage mit derselben Funktion `build_messages`; keine Hinweise oder Notizen in den Daten), Bildschirm (Bild vor Schritt 3 in Messung und Training identisch).
  - Sammlung 2 brachte 72 verwendete Läufe, alle aus Sonder-Startzuständen (`aufgeklappt`, `kasse-offen`, `fremdes-konto`), keinen vom normalen Start. 62 % der Trainingsbeispiele stammen aus Situationen, die in Messung A nicht vorkommen. Die Läufe gehen teils anders vor (Datum: erst Feld anklicken und Strg+A; drei Ebenen aufklappen; 25 Läufe enden ohne Strg+S; 24 beginnen mit „Schließen“). Das Modell hält die Situationen nicht sicher auseinander und wendet Schritte aus Sonderfällen im Normalfall an.
  - Beleg: Die Anfrage vor Schritt 3 aus den 30 Messläufen nachgestellt (temperature 0): Doppelklick bei `owl-ft` 28/30, `owl-ft2` 30/30, `owl-ft3` 10/30.
  - eval_loss sah besser aus, weil er jeden Schritt einzeln mit richtig vorgegebenem Verlauf bewertet und rund die Hälfte der Prüfdaten aus den Sonderfällen stammt, auf denen das Modell tatsächlich besser wurde. Im echten Lauf führt ein falscher Schritt in einen unbekannten Zustand.
- **Entscheidungen:** `owl-ft` bleibt das eingesetzte Modell (Bericht und Demo unverändert). Maßstab ist das erreichte Ergebnis (Zielprüfung), nicht die Übereinstimmung einzelner Schritte mit den Trainingsdaten. Vor jeder großen Messung ein Test mit 6 echten Läufen ([SPEC-TRAININGSDATEN.md](SPEC-TRAININGSDATEN.md), Abschnitt 7b).

### Training 4 (2026-12-22): mehr Läufe vom normalen Start
- **Daten:** 50 neue Läufe vom normalen Start (49 erfolgreich, 931 Beispiele), alle 874 Beispiele aus Training 1, von den Sonderfällen je Startzustand 12 Läufe (708 Beispiele). Gesamt 2513 train, 116 val. Anteil normaler Start 72 % (Training 2: 38 %).
- **Training:** ab Adapter `owl-ft`, 1 Epoche, lr 5e-5, 158 Schritte, ca. 8 h. eval_loss 0,1071 → 0,0914 → 0,0856 → 0,0849. Adapter `owl-ft4`.
- **Kurztest** (6 echte Läufe, Aufgaben 0001–0006 aus Messung A, 3 parallel): `owl-ft4` 2/6, `owl-ft` 5/6 auf denselben Aufgaben. Keine volle Messung.
- **Fehlerbilder:** Der Doppelklick auf „1000 Kasse“ gelingt. Die Fehler liegen beim Ausfüllen der Buchungszeile: Datum nicht übernommen (2 Läufe), Buchungstext ausgeschrieben statt wie vorgegeben, Kontonummer und Betrag in falschen Feldern, Gegenkonto fehlt, einmal Schleife im Kalender. Die Harness fing alle 4 Fehlschläge ab; keine falsche Buchung wurde als Erfolg gezählt.
- **Nacheinander wiederholt:** `owl-ft4` 1/6, `owl-ft` 6/6 auf denselben Aufgaben. `owl-ft2` und `owl-ft3` wurden nur mit bis zu 3 gleichzeitigen Läufen gemessen; das kann Antworten verändern.

### Prüfung der Trainingsdaten (2026-12-22)
**Wahrscheinliche Ursache für Training 2 bis 4, nicht bewiesen:**
- Ab Training 2 gab es zwei Wege für dieselbe Buchungszeile. Normaler Weg: Datum direkt tippen, Gegenkontofeld anklicken, Reiter mit X schließen. Sonderfälle: Datumsfeld anklicken, Strg+A, mit Tab zum Gegenkonto, Knopf „Schließen“. Anteil des Sonderwegs: Training 2 72 von 118 Läufen, Training 4 36 von 131. Alle 8 Läufe von `owl-ft2`, die die Buchungszeile erreichten, nahmen den Sonderweg; alle 5 Fehlläufe von `owl-ft4` klickten nach dem Öffnen zuerst ins Datumsfeld.
- Strg+A war als `["a","ctrl"]` exportiert (Training 1: keine, Training 2: 72, Training 4: 36 Beispiele); die Modelle drückten teils nur „a“ (`owl-ft2` 4 von 9, `owl-ft4` 2 von 10, `owl-ft3` 0 von 17). Umlaute standen als `\u00e4` in den Daten. Beides ist im Export behoben (Commit 56d1df0), wirkt aber erst bei einem künftigen Training.

**Ohne Befund:** Systemprompt wie im Einsatz, Loss nur auf der letzten Antwort, Bilder vollständig, keine Dubletten, keine Überschneidung von train und val. Nicht jedes Bild wurde einzeln angesehen.

**Falsches Konto beim Start:** Beim ersten Schritt auf 6 Startbildern schließen `owl-ft` und `owl-ft4` es in 0 von 6 Fällen. `owl-ft` hat solche Daten nie gesehen; Training 2 enthielt nur 25, Training 4 nur 12 Beispiele, immer mit Konto 4910. Folge: Der Startbildschirm muss stimmen.

**Entscheidung:** kein Training 5, weil die Endmessung mit `owl-ft` die Abnahmeschwelle erfüllt.

## 6. Kosten je Erfolg lokal (Rechnung mit Annahmen)
Die Rechnung beruht auf dem Vorher-Stand (Messung A, 77 %), nicht auf der Endmessung.

- **Hardware getestet:** RTX 4000 SFF Ada, 20 GB (Hetzner GEX44-Klasse; Listenpreis bei Markteinführung 184 €/Monat netto). Nachfolger GEX45 mit RTX PRO 4000 Blackwell, 24 GB: 214 €/Monat netto plus 209 € Setup, stundengenau abgerechnet, keine Mindestlaufzeit (Stand Hetzner-Website 2026-12-21). Der tatsächliche Vertragspreis ist nicht geprüft.
- **Annahmen:** 214 €/Monat, etwa 113 s je Lauf einschließlich Containerstart, ein Lauf gleichzeitig, Erfolgsquote 77 %, Kurs etwa 1 $ = 0,9 €. Sonnet-Preise: 2 $ und 10 $ je Million Input- bzw. Output-Token.

| Auslastung | Läufe je Monat | Erfolge je Monat | Kosten je Erfolg |
|---|---|---|---|
| Volllast 24/7 | ≈ 22.900 | ≈ 17.600 | ≈ 0,012 € |
| 100 Läufe je Tag | ≈ 3.000 | ≈ 2.300 | ≈ 0,09 € |

- **Sonnet:** 0,067 $ je Erfolg ≈ 0,06 €.
- **Break-even** lokal gegen Sonnet: bei rund 4.600 Läufen je Monat (≈ 150 je Tag).

## 7. Grenzen
- Nur ein Workflow (Barbuchung) in einem Programm.
- Die Endmessung gilt nur für die Barbuchung mit festem Plan und passendem Startbildschirm; jede andere Aufgabe braucht einen eigenen Plan mit eigenem Satz.
- Startzustand: Messung C in Lauf 1 ergab 0/20, ein falsches Konto beim Start wird nicht geschlossen (Abschnitt 5a). Die Verallgemeinerung auf andere UI-Zustände fehlt.
- Vertauschtes Soll und Haben kommt vor (Endmessung, Aufgabe 20). Die Zielprüfung erkennt es, macht die gespeicherte Buchung aber nicht rückgängig.
- Weitere Trainingsdaten (Training 2 bis 4) verbesserten das Modell nicht; die Ursache ist wahrscheinlich, aber nicht bewiesen (Abschnitt 5a).
- Bei temperature 0 bringen Wiederholungen keine Varianz.
- Parallele Läufe verfälschen die Dauer.
- Hybrid ist eine Abschätzung aus denselben 30 Aufgaben.

## 8. Empfehlungen für den Produktivbetrieb
- **Modell:** `owl-ft` mit festem Auftragssatz und Textangleichung einsetzen. Ein Training 5 entfällt, weil die Schwelle erfüllt ist (Abschnitt 9).
- **Fehlbuchungen:** Nach jedem Lauf die Zielprüfung auswerten und eine als falsch erkannte, gespeicherte Buchung korrigieren.
- **Harness-Schutz immer an:** verbotene Fenster, Zählprüfungen, Zielprüfung gegen die Datenbank, Rückfrage beim Menschen statt Raten, harte Budgets.
- **Hybrid:** lokal zuerst (Datenschutz, keine API-Kosten), bei erkanntem Misserfolg oder Rückfrage Sonnet als Fallback. Nur wenn Daten nach außen dürfen; echte Werte sonst nicht an Claude.
- **Aufwand je neuem Workflow:** Vorführung aufzeichnen und korrigieren, Daten sammeln (etwa 4 h Läufe), Training (etwa 5–7 h auf einer 20-GB-GPU), Messung A–E.
- **On-Prem und Datenschutz:** Das Modell läuft auf eigener Hardware, der Port ist nur lokal gebunden, der Zugang läuft per SSH-Tunnel.
- **Texte:** Die Textangleichung gleicht Großschreibung und ausgeschriebene Abkürzungen an ([SPEC-PLANER.md](SPEC-PLANER.md), Abschnitt 16, mit Grenze); in Messungen angeglichene Läufe getrennt ausweisen.
- **Startbildschirm** vor dem Lauf herstellen (Fenster und Register schließen).

## 9. Abnahmeschwelle
**Festgelegt:** mindestens 28/30 richtig (Hauptmaßstab) und keine falsche Buchung als Erfolg gemeldet. Die Endmessung erfüllt sie (29/30, 0).
