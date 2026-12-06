# Spezifikation: Koordinaten (Meilenstein 1, Baustein 2)

**Stand:** 2026-12-06 · **Status:** Version 1.1, freigegeben am 2026-12-06 (1.1: drei Klarstellungen nach Rückfragen des `test-writer`)
**Grundlage:** [RECHERCHE-HARNESS.md](RECHERCHE-HARNESS.md) (A2, Abschnitt D), [LESELISTE.md](LESELISTE.md), Entscheidungen vom 2026-12-06 in [PROTOKOLL.md](PROTOKOLL.md)

## 1. Ziel
Das Modell sieht nicht den Bildschirm, sondern ein verkleinertes Bild davon. Es nennt Klickpunkte in **Bildpixeln**. Ausgeführt wird in **Bildschirmpixeln** (`Point` aus `domain/actions.py`). Dieser Baustein:
1. berechnet die Größe des Bildes, das das Modell bekommt, aus der Bildschirmgröße (Abschnitt 4),
2. rechnet Punkte zwischen Bild und Bildschirm um, in beide Richtungen (Abschnitt 5),
3. lehnt Punkte außerhalb des Bildes ab, statt sie an den Rand zu klemmen (Abschnitt 6).

Alles ist reine Rechnung: kein Bildformat, kein Modell, keine Ein- oder Ausgabe.

**Nicht enthalten** (spätere Bausteine): der normierte Raum von GUI-Owl (0–1000, Meilenstein 3, Entscheidung des Nutzers), das Verkleinern der Pixel selbst (`observe/`), Zoom, DPI-Skalierung von Windows, Umrechnung ganzer Aktionen (macht der Modell-Adapter Punkt für Punkt), Anbindung an den Laufkern.

## 2. Modul und öffentliche Namen
`src/click_agent/domain/geometry.py`: `ImageSize`, `ImagePoint`, `MAX_IMAGE_SIZE`, `fit_image`, `ScreenGeometry`, `OutOfImageError`.
Tests importieren nur diese Namen. Typ-Konventionen wie im Laufkern ([SPEC-LAUFKERN.md](SPEC-LAUFKERN.md), Abschnitt 2): Pydantic-Modelle mit `frozen=True`, `extra="forbid"`.

## 3. Typen
| Name | Felder | Regeln |
|---|---|---|
| `ImageSize` | `width: int`, `height: int` | beide `> 0` |
| `ImagePoint` | `x: int`, `y: int` | beliebige ganze Zahlen, auch negative. Ob der Punkt im Bild liegt, prüft erst `ScreenGeometry` (eine Fehlerart für alles, was außerhalb liegt). |
| `ScreenGeometry` | `screen: ScreenSize`, `image: ImageSize` | `image.width <= screen.width` und `image.height <= screen.height` (nie vergrößern), sonst `ValidationError` |
| `MAX_IMAGE_SIZE` | Konstante `ImageSize(width=1280, height=800)` | Standard-Höchstmaß (Entscheidung des Nutzers) |
| `OutOfImageError` | Unterklasse von `ValueError` | Meldung enthält das Schlüsselwort „außerhalb“, den Punkt und die Größe, gegen die geprüft wurde: bei `to_display` die Bildgröße, bei `to_image` die Bildschirmgröße |

`ScreenSize` und `Point` kommen unverändert aus `domain/task.py` bzw. `domain/actions.py`.

## 4. Bildgröße: `fit_image(screen: ScreenSize, max_size: ImageSize = MAX_IMAGE_SIZE) -> ImageSize`
- Passt der Bildschirm in `max_size` (Breite und Höhe jeweils kleiner oder gleich), ist das Bild **genau so groß wie der Bildschirm**. Es wird nie vergrößert.
- Sonst: Faktor `f = min(max_w / W, max_h / H)`, **exakt** gerechnet (ganze Zahlen bzw. `fractions.Fraction`, kein `float`), Breite `= max(1, floor(W · f))`, Höhe `= max(1, floor(H · f))`.
- Folgen: Das Ergebnis passt immer in `max_size` und in den Bildschirm. Das Seitenverhältnis bleibt bis auf Abrundung erhalten. Mindestens eine Seite trifft das Höchstmaß, wenn verkleinert wurde.
- `ScreenGeometry.for_screen(screen, max_size=MAX_IMAGE_SIZE)` baut die Geometrie mit `image = fit_image(screen, max_size)`.

| Bildschirm | Bild |
|---|---|
| 1920×1080 | 1280×720 |
| 1920×1200 | 1280×800 |
| 2560×1440 | 1280×720 |
| 1366×768 | 1280×719 |
| 1024×768 | 1024×768 (passt, unverändert) |
| 3840×1080 | 1280×360 |

## 5. Umrechnung (Mitte auf Mitte)
Ein Bildpixel `x` deckt auf dem Bildschirm den Streifen `[x · W/w, (x+1) · W/w)` ab. Umgerechnet wird jeweils **die Mitte** des Pixels, dann abgerundet. So landet jeder Punkt sicher im Gegenstück, auch am Rand. Gerechnet wird nur mit ganzen Zahlen:

- `ScreenGeometry.to_display(p: ImagePoint) -> Point`: `X = ((2x + 1) · W) // (2w)`, `Y` entsprechend mit `H`, `h`.
- `ScreenGeometry.to_image(p: Point) -> ImagePoint`: `x = ((2X + 1) · w) // (2W)`, `y` entsprechend.
- `ScreenGeometry.in_image(p: ImagePoint) -> bool`: `0 <= x < w` und `0 <= y < h`.

**Garantien** (Property-Tests):
1. `to_display` liefert für jeden Punkt im Bild einen Punkt auf dem Bildschirm (`0 <= X < W`, `0 <= Y < H`).
2. Hin und zurück ist exakt: `to_image(to_display(q)) == q` für jeden Punkt `q` im Bild.
3. Zurück und hin weicht höchstens um eine halbe Bildpixel-Breite ab: `2 · |X' − X| <= W/w + 1` (entsprechend für `Y`).
4. Gleiche Größe heißt Identität: Ist `image == screen`, gilt `to_display(q) == (q.x, q.y)`.
5. Monoton: `x1 <= x2` folgt `X1 <= X2` (entsprechend in Gegenrichtung und für `y`).
6. Jeder Bildschirmpunkt hat ein Gegenstück: `to_image` liefert für jeden Punkt auf dem Bildschirm einen Punkt im Bild (`in_image` ist wahr).

Beispiel 1920×1080 → 1280×720 (Faktor 1,5): Bildpunkt `(0, 0)` → `(0, 0)`, `(1, 1)` → `(2, 2)`, `(1279, 719)` → `(1919, 1079)`.

## 6. Außerhalb: ablehnen (Entscheidung des Nutzers)
- `to_display` mit einem Punkt außerhalb des Bildes (negativ oder `x >= w` bzw. `y >= h`) wirft `OutOfImageError`. Es wird nie geklemmt.
- `to_image` mit einem Punkt außerhalb des Bildschirms (`X >= W` oder `Y >= H`; negative Werte verhindert schon `Point`) wirft `OutOfImageError`.
- Grund: Die Anthropic-Doku empfiehlt, unsinnige Eingaben abzulehnen statt zu klemmen. Ein geklemmter Klick träfe womöglich etwas ganz anderes.
- **Später im Laufkern:** Der Modell-Adapter fängt `OutOfImageError` und meldet eine `DecisionError` (Schritt endet mit `FAULT`, Spezifikation Laufkern 8). Das gehört zum Adapter, nicht zu diesem Baustein.

## 7. Tests (Hinweise für den `test-writer`)
- Property-Tests mit Hypothesis für Abschnitt 4 und 5: Bildschirmgrößen 1–8000 je Seite, Höchstmaße 1–3000 je Seite.
- Tabelle aus Abschnitt 4 und das Beispiel aus Abschnitt 5 als feste Beispiele.
- Randfälle: 1×1-Bildschirm, extrem schmale Formate (z. B. 8000×1), Bildschirm genau gleich `max_size`, eine Seite passt und die andere nicht.
- Fehlerfälle: Punkte direkt außerhalb (`x = w`, `x = −1`), `ScreenGeometry` mit zu großem Bild, `ImageSize` mit 0 oder negativ. Meldungen per Schlüsselwort prüfen (Spezifikation Laufkern, Punkt 20).
- Keine Domänenobjekte auf Modulebene bauen ([TEST-STRATEGIE.md](TEST-STRATEGIE.md)).
