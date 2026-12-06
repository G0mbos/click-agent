# Spezifikation: Pillow-ImageScaler (Meilenstein 1, Baustein 4)

**Stand:** 2026-12-06 · **Status:** Version 1.2 (Prüfung der Chunk-Längen, Abschnitt 7.7); 1.1 (Klarstellungen aus den Tests, Abschnitt 7); 1.0 nach Entscheidungen des Nutzers vom 2026-12-06
**Grundlage:** [SPEC-CLAUDE-ADAPTER.md](SPEC-CLAUDE-ADAPTER.md) (Protocol `ImageScaler`, Abschnitt 11), [SPEC-GEOMETRIE.md](SPEC-GEOMETRIE.md) (`ImageSize`, `fit_image`), Recherche vom 2026-12-06 und Entscheidungen in [PROTOKOLL.md](PROTOKOLL.md)

## 1. Ziel
Der Claude-Adapter ruft `scaler.scale(png, size)` auf. Damit bringt er jeden Screenshot auf die Bildgröße, die das Modell sieht, zum Beispiel von 1920×1200 auf 1280×800. Dieser Baustein ist die echte Umsetzung mit Pillow:
- Er liefert **genau** die verlangte Größe.
- Die Ausgabe ist ein einheitliches PNG: RGB, 8 Bit, ohne Metadaten.
- Kaputte oder zu große Eingaben werden mit einem eigenen Fehler abgelehnt.
- Er ist deterministisch in derselben Umgebung.

**Nicht enthalten:** Screenshots aufnehmen (`observe/`), JPEG-Ausgabe, Zoom, Schwärzen von Bereichen, Änderungen am Adapter.

## 2. Modul, Abhängigkeit, öffentliche Namen
- `src/click_agent/deciders/image_scaler.py`: `PillowImageScaler`, `ImageScaleError`, `MAX_INPUT_PIXELS`, `RESAMPLE`.
- Die Tests importieren nur diese Namen, außerdem `ImageSize` aus `domain/geometry.py` und für die Integration `ClaudeDecider` und Co. aus `deciders/claude.py`. Mit Pillow selbst erzeugen sie Testbilder und prüfen die Ausgabe.
- Abhängigkeit: `pillow>=13.0.0,<14`. Die exakte Version steht in `uv.lock`. Pillow 13.0.0 behebt mehrere Sicherheitslücken, darunter GHSA-wqgw-9xfh-qf2g (eXIf-DoS bei PNG). Pillow bringt eigene Typen mit, `types-Pillow` wird **nicht** installiert.

| Name | Art | Regel |
|---|---|---|
| `PillowImageScaler` | Klasse ohne Konstruktor-Argumente | erfüllt das Protocol `ImageScaler` aus `deciders/claude.py`: `scale(png: bytes, size: ImageSize) -> bytes`. Ohne Zustand, darf beliebig oft aufgerufen werden. |
| `ImageScaleError` | Unterklasse von `Exception`, **nicht** von `ValueError` | einziger Fehler, der aus `scale` herauskommt |
| `MAX_INPUT_PIXELS` | Konstante `int`, `7680 * 4320` (= 33.177.600, 8K) | Obergrenze für Breite × Höhe der **Eingabe** |
| `RESAMPLE` | Konstante, `PIL.Image.Resampling.LANCZOS` | der Filter beim Skalieren |

## 3. Verhalten von `scale(png, size)`
1. **Nur PNG öffnen:** `Image.open(BytesIO(png), formats=["PNG"])`. Andere Formate (JPEG, GIF, BMP …), leere Bytes und Zufallsbytes führen zu `ImageScaleError`.
2. **Pixelgrenze vor dem Dekodieren:** Laut Kopfdaten muss `breite * höhe <= MAX_INPUT_PIXELS` gelten. Sonst kommt `ImageScaleError` mit dem Schlüsselwort „zu groß“ und den Maßen. Grund ist der Schutz vor einer Dekompressionsbombe, also einer kleinen Datei, die sich beim Entpacken riesig aufbläht. Ein Bild mit genau `MAX_INPUT_PIXELS` ist erlaubt. Es zählt das Produkt, damit ein Bildschirm im Hochformat (4320×7680) ebenso geht.
3. **Dekodieren:** `load()`. Abgeschnittene oder beschädigte Daten führen zu `ImageScaleError`. `ImageFile.LOAD_TRUNCATED_IMAGES` wird nie gesetzt, `getexif()` und `exif_transpose()` werden nie aufgerufen.
4. **Farbmodus:** immer `convert("RGB")`. Ein Alpha-Kanal wird verworfen, ohne ihn auf einen Hintergrund zu rechnen (Entscheidung des Nutzers). Eingaben in den Modi RGB, RGBA, L, LA, P, 1 und I;16 sind erlaubt.
5. **Skalieren:** `resize((size.width, size.height), RESAMPLE)`, ohne `reducing_gap` und ohne `box`. Weicht das Seitenverhältnis ab, wird **gestreckt** (Entscheidung des Nutzers). Für das Verhältnis ist `fit_image` zuständig. Auch Vergrößern ist erlaubt: Das Protocol verlangt genau `size`.
6. **Auch bei gleicher Größe neu kodieren** (Entscheidung des Nutzers). Die Bytes der Eingabe werden nie durchgereicht.
7. **Speichern:** `info` leeren und als PNG speichern mit `compress_level=6`, `optimize=False`, `icc_profile=None`. Kein `pnginfo`, `exif`, `dpi` oder `transparency`. Die Ausgabe enthält damit nur die Chunks `IHDR`, einen oder mehrere `IDAT` und `IEND`, in dieser Reihenfolge.

## 4. Zusagen über die Ausgabe
- Sie ist ein gültiges PNG, das Pillow mit `formats=["PNG"]` wieder öffnet. Es hat den Modus `RGB` und die Größe `(size.width, size.height)`.
- **Nur diese Chunks:** `IHDR`, `IDAT`…, `IEND`. Kein `tEXt`, `iTXt`, `zTXt`, `tIME`, `iCCP`, `eXIf`, `pHYs`, `tRNS`, `gAMA`, `sRGB`, `PLTE`. Grund: Eingeschmuggelter Text oder Metadaten gelangen nicht zum Modell, und die Ausgabe hängt nur von den Pixeln ab.
- **Einfarbig bleibt einfarbig:** Ist jedes Eingabepixel `(r, g, b)` (bei RGBA mit beliebigem Alpha), dann ist jedes Ausgabepixel `(r, g, b)`, mit höchstens ±1 Abweichung pro Kanal. Die Toleranz deckt die Rundung der Festkomma-Gewichte ab.
- **Determinismus in derselben Umgebung** (Entscheidung des Nutzers):
  - Gleiche Eingabe und Größe ergeben im selben Prozess bzw. mit gleicher Pillow- und zlib-Version byte-gleiche Ausgaben.
  - Zwischen Plattformen (Windows ↔ Linux-Docker) werden nur Größe, Modus und Chunks zugesagt. Grund: Die Pillow-Wheels nutzen zlib-ng mit CPU-abhängigem Code.
- **Idempotent:** `scale(scale(x, s), s) == scale(x, s)`.
- **Nur die Pixel zählen:** Zwei Eingaben mit gleichen RGB-Pixeln, aber anderen Metadaten (Text-Chunk, ICC-Profil, pHYs) oder anderer Kompressionsstufe ergeben dieselben Ausgabe-Bytes.
- Die Eingabe-Bytes werden nicht verändert. Bei `bytes` ist das ohnehin so, und der Scaler hält keinen Zustand.

## 5. Fehler
- Alles, was beim Öffnen, Prüfen, Dekodieren, Umwandeln, Skalieren oder Speichern schiefgeht, kommt als `ImageScaleError` heraus. Andere Ausnahmen gibt es nicht. Dazu gehören:
  - `OSError` einschließlich `UnidentifiedImageError`,
  - `SyntaxError`, `ValueError`, `struct.error`,
  - `Image.DecompressionBombError`, `DecompressionBombWarning`.
  - Nicht dazu gehört `MemoryError`: Er wird nicht abgefangen.
- Die ursprüngliche Ausnahme bleibt als `__cause__` erhalten (`raise … from err`). Das hilft bei der Fehlersuche, und ein Screenshot enthält keine Secrets.
- Die Meldung ist kurz und deutsch. Sie enthält **nie** die Bild-Bytes, auch nicht in Auszügen. Bei der Pixelgrenze nennt sie die Maße.
- Warnungen von Pillow, insbesondere `DecompressionBombWarning`, dürfen nicht nach außen dringen. Die eigene Grenze liegt weit unter Pillows Warnschwelle, deshalb wird kein globaler `warnings`-Filter gesetzt.
- **Im Lauf** (Entscheidung des Nutzers): `ImageScaleError` ist weder `DecisionError` noch `ClaudeFatalError`. Wirft der Scaler im Adapter, endet der Lauf über die bestehende Regel des Laufkerns mit **CRASH**. Ein kaputter eigener Screenshot ist ein Fehler in unserer Kette, nicht beim Modell. Der Adapter bleibt unverändert.

## 6. Tests (für den `test-writer`)
Ort: `tests/deciders/test_image_scaler*.py`. Keine Golden-Bytes, die zwischen Plattformen brechen. Testbilder werden in Fixtures bzw. Funktionen mit Pillow erzeugt, nicht auf Modulebene (wegen mutmut, siehe [TEST-STRATEGIE.md](TEST-STRATEGIE.md)).
- **Unit:**
  - Größe, Modus und Format der Ausgabe. Beispiele: 1920×1080 → 1280×720, 1920×1200 → 1280×800, gleiche Größe, 1×1, Vergrößern, Strecken.
  - Jeder Eingabemodus aus Abschnitt 3.4.
  - Einfarbig bleibt einfarbig, auch bei RGBA.
  - Die Chunk-Liste wird mit einem eigenen kleinen Parser geprüft (Signatur, Länge, Typ, CRC), ohne Pillow.
- **Filter:** `RESAMPLE is Image.Resampling.LANCZOS`. Außerdem ein Pixel-Vergleich mit `Image.resize(..., LANCZOS)` auf demselben Bild im selben Prozess.
- **Determinismus, Idempotenz und „nur Pixel zählen“:** wie in Abschnitt 4.
- **Fehler:**
  - Eingaben: leere Bytes, Zufallsbytes, JPEG-, GIF- und BMP-Bytes, abgeschnittenes PNG, kaputter Chunk, kaputte komprimierte IDAT-Daten (siehe 7.1).
  - Eine handgebaute IHDR mit Maßen über `MAX_INPUT_PIXELS` und ohne Pixeldaten. Sie muss schnell scheitern, ohne zu dekodieren.
  - Die Grenze selbst: Maße mit Produkt `MAX_INPUT_PIXELS + 1` werden abgelehnt.
  - Für alle Fälle gilt: Es kommt `ImageScaleError`, die Meldung enthält keine Eingabe-Bytes, und keine Warnung dringt nach außen (`warnings` als Fehler im Test).
- **Property-based (Hypothesis):**
  - Eingabe: Quellgröße 1–64 je Seite, Zielgröße 1–64 je Seite, zufällige Farbe.
  - Eigenschaften: Größe, Modus und Chunks stimmen. Einfarbig bleibt einfarbig. Idempotent.
- **Protocol und Integration:**
  - `PillowImageScaler()` lässt sich mypy-sauber als `ImageScaler` übergeben.
  - Der echte `ClaudeDecider` mit Fake-Client und `PillowImageScaler` schickt ein Bild in `geometry.image`.
  - Ein kaputter Screenshot im Runner führt zum Ende mit CRASH.
- **Laufzeit:** Die ganze Datei soll in wenigen Sekunden laufen. Große Bilder (8K) nur über handgebaute Kopfdaten, nie wirklich dekodiert. Echte 1920×1200-Bilder höchstens in einzelnen Beispielen.

## 7. Klarstellungen 1.1 (Rückfragen des `test-writer`, Entscheidungen des Nutzers 2026-12-06)
1. **IDAT-Prüfsumme:** Pillow prüft die CRC der IDAT-Chunks nicht, und der Scaler prüft sie auch nicht selbst. Abgelehnt wird, was sich nicht dekodieren lässt, also kaputte komprimierte Daten. Ein Bild mit falscher IDAT-CRC, aber lesbaren Daten wird normal skaliert.
2. **Fehlendes `IEND`:** Sind die Pixel vollständig, wird ein PNG ohne `IEND` akzeptiert und normal skaliert. Die Ausgabe hat wie immer ein `IEND`.
3. **Riesige Kopfdaten über Pillows Bombengrenze:** Pillow lehnt sie schon in `Image.open` ab, also vor der eigenen Grenzprüfung. Verlangt ist nur `ImageScaleError`, nicht „zu groß“ mit Maßen. Der Scaler liest die Kopfdaten nicht selbst.
4. **Ursache:** Jeder `ImageScaleError` aus einer kaputten Eingabe trägt die Pillow-Ausnahme als `__cause__`, auch bei leeren Bytes. Ausnahme ist nur die eigene Pixelgrenze, denn sie greift ohne Pillow-Fehler.
5. **Meldung bei der Pixelgrenze:** Beide Maße stehen als Zahlen darin, das Format (`×` oder `x`) ist frei.
6. **Laufzeit:** Für alle Scaler-Tests zusammen sind bis etwa 15 s in Ordnung.
7. **Chunk-Längen (1.2, aus der Umsetzung):**
   - Reicht die Längenangabe eines Chunks über das Dateiende hinaus, ist das ein kaputter Chunk und führt zu `ImageScaleError` mit `__cause__`.
   - Pillow liest in diesem Fall einfach bis zum Ende und würde das Bild annehmen. Deshalb läuft der Scaler selbst über die Chunk-Köpfe. Er prüft dabei nur die Länge, nicht die CRC (siehe 7.1).
   - Ein fehlendes oder verkürztes Ende nach dem letzten vollständigen Chunk bleibt erlaubt (siehe 7.2).
   - Die Maße liest der Scaler weiterhin nicht selbst (siehe 7.3).
8. **Warnungen:**
   - Pillow warnt schon in `Image.open`, also vor der eigenen Grenze. Der Scaler unterdrückt Warnungen deshalb nur lokal mit `warnings.catch_warnings()` um `Image.open`.
   - Das ist in Python 3.12 nicht streng threadsicher, weil der globale Zustand kurz verändert wird. Für einen Agenten mit einem Thread pro Lauf ist das unkritisch.

## 8. Danach
Echter Client (`anthropic.Anthropic`, `max_retries=0`, `timeout=90`, Key nur aus der Umgebung des Aufrufers bzw. `.env`), danach der erste Live-Test mit Haiku 5.5 (Spezifikation Adapter, Abschnitt 11).
