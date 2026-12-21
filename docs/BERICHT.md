# Ergebnisbericht: Barbuchung in GnuCash, lokal gegen Sonnet

Stand: 2026-12-21. **Lauf 1 (Adapter owl-ft); Werte aus Lauf 2 folgen.** Lauf 2 (Adapter owl-ft2) wird nachgetragen: A, C mit neuen Startzuständen (C2), E.

## 1. Aufgabe und Aufbau
- **Workflow:** Barbuchung in GnuCash 4.13 (Kassenbuchung mit Datum, Beleg, Text, Gegenkonto, Betrag). Die Zielprüfung liest die SQLite-Datei und prüft auch die Buchungsrichtung ([SPEC-GNUCASH.md](SPEC-GNUCASH.md), Abschnitt 12).
- **Lokal:** GUI-Owl-1.5-8B (FP8, vLLM) mit LoRA-Adapter `owl-ft`, ohne Plan ([SPEC-GUI-OWL-ADAPTER.md](SPEC-GUI-OWL-ADAPTER.md), Abschnitt 12).
- **Referenz:** Claude Sonnet 5.5 ohne Plan, dieselben Aufgaben. Budget je Aufgabe 2,00 $ und 600 s, höchstens 30 Schritte (wie lokal).
- **Erfolg:** Exit-Code 0 und Buchungsrichtung per Datenbank korrekt. Intervalle: Wilson 95 %.
- Reproduzieren: [SETUP.md](SETUP.md).

## 2. Messung A (30 identische Aufgaben, neue Werte)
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
- **Sonnet-Fehlschläge:** Beide (Aufgaben 1 und 30) scheiterten an der Großschreibung „Nicht“ im Buchungstext, die GnuCash per Autovervollständigung erzwingt; die Buchung selbst war richtig. In Aufgabe 30 fragte Sonnet korrekt per Rückfrage nach. Dieselben zwei Aufgaben scheiterten auch lokal.

## 3. Weitere Messungen lokal (Lauf 1)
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

## 4. Kosten je Erfolg lokal (Rechnung mit Annahmen)
- **Hardware getestet:** RTX 4000 SFF Ada, 20 GB (Hetzner GEX44-Klasse; Listenpreis bei Markteinführung 184 €/Monat netto). Nachfolger GEX45 mit RTX PRO 4000 Blackwell, 24 GB: 214 €/Monat netto plus 209 € Setup, stundengenau abgerechnet, keine Mindestlaufzeit (Stand Hetzner-Website 2026-12-21). Der tatsächliche Vertragspreis ist nicht geprüft.
- **Annahmen:** 214 €/Monat, etwa 113 s je Lauf einschließlich Containerstart, ein Lauf gleichzeitig, Erfolgsquote 77 %, Kurs etwa 1 $ = 0,9 €. Sonnet-Preise: 2 $ und 10 $ je Million Input- bzw. Output-Token.

| Auslastung | Läufe je Monat | Erfolge je Monat | Kosten je Erfolg |
|---|---|---|---|
| Volllast 24/7 | ≈ 22.900 | ≈ 17.600 | ≈ 0,012 € |
| 100 Läufe je Tag | ≈ 3.000 | ≈ 2.300 | ≈ 0,09 € |

- **Sonnet:** 0,067 $ je Erfolg ≈ 0,06 €.
- **Break-even** lokal gegen Sonnet: bei rund 4.600 Läufen je Monat (≈ 150 je Tag).

## 5. Grenzen
- Nur ein Workflow (Barbuchung) in einem Programm.
- Startzustand C in Lauf 1: 0/20. Die Verallgemeinerung auf andere UI-Zustände fehlt.
- Bei temperature 0 bringen Wiederholungen keine Varianz.
- Parallele Läufe verfälschen die Dauer.
- Hybrid ist eine Abschätzung aus denselben 30 Aufgaben.

## 6. Empfehlungen für den Produktivbetrieb
- **Harness-Schutz immer an:** verbotene Fenster, Zählprüfungen, Zielprüfung gegen die Datenbank, Rückfrage beim Menschen statt Raten, harte Budgets.
- **Hybrid:** lokal zuerst (Datenschutz, keine API-Kosten), bei erkanntem Misserfolg oder Rückfrage Sonnet als Fallback. Nur wenn Daten nach außen dürfen; echte Werte sonst nicht an Claude.
- **Aufwand je neuem Workflow:** Vorführung aufzeichnen und korrigieren, Daten sammeln (etwa 4 h Läufe), Training (etwa 5–7 h auf einer 20-GB-GPU), Messung A–E.
- **On-Prem und Datenschutz:** Das Modell läuft auf eigener Hardware, der Port ist nur lokal gebunden, der Zugang läuft per SSH-Tunnel.
- **Texte:** Groß-/Kleinschreibung durch die Autovervollständigung in der Zielprüfung beachten (Fehlerquelle bei beiden Modellen).
- **Startzustand** vor dem Lauf normieren (Fenster und Register schließen), solange Messung C schwach ist.

## 7. Abnahmeschwelle (offen, Vorschlag)
Lokal mindestens 90 % Erfolg auf Messung A mit Wilson-Untergrenze von mindestens 75 % und 0 falschen Buchungen (eine falsche Buchung ist schlimmer als eine Rückfrage). Darunter Hybrid-Betrieb. Die Schwelle ist noch nicht festgelegt.
