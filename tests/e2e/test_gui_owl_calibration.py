"""Kalibriermessung GUI-Owl am galculator (docs/SPEC-GUI-OWL-ADAPTER.md, Abschnitt 10, „e2e“).

Nicht in CI, braucht Tunnel und Server. Nur manuell starten:
`uv run pytest -m e2e -s --no-cov tests/e2e/test_gui_owl_calibration.py`.

- Referenzdaten unter `tests/e2e/data/`: `galculator-1280x800.png` und `galculator-buttons.json`
  (Liste von Objekten `label`, `left`, `top`, `width`, `height` in Bildschirmpixeln), erzeugt mit
  `sandbox/tools/capture_galculator_buttons.py`. Fehlen sie, schlagen die Tests fehl (kein Skip).
- Pro Taste ein `decide` mit „Click the button labeled X“, nur `click` erlaubt. Treffer = Klick im
  Rechteck der Taste. Regression je Achse `klick = a · mitte + b` nur über die Treffer: Klicks auf
  eine falsche Taste sind Verwechslungen des Modells (Ausreißer), kein Umrechnungsfehler.
- Akzeptanz: mindestens 15 Treffer, |a - 1| ≤ 0,02 und Versatz in der Bildschirmmitte
  |a · mitte + b - mitte| ≤ 3 px je Achse. Nicht |b|: b ist der Wert bei 0, weit außerhalb der
  Tasten (x ≈ 509-774), dort ist der Standardfehler ≈ 6 px, in der Bildmitte < 1 px. Die
  Trefferquote ist sonst nur ein Messwert.
"""

from __future__ import annotations

import io
import math
import statistics
from dataclasses import dataclass
from pathlib import Path

import pytest
from PIL import Image
from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError

from click_agent.core.protocols import DecisionContext, Observation
from click_agent.deciders.gui_owl import GuiOwlDecider
from click_agent.domain.actions import ActionKind, Click
from click_agent.domain.task import ScreenSize, Task

pytestmark = pytest.mark.e2e

DATA_DIR = Path(__file__).resolve().parent / "data"
SCREENSHOT_PATH = DATA_DIR / "galculator-1280x800.png"
BUTTONS_PATH = DATA_DIR / "galculator-buttons.json"
CAPTURE_HINT = "sandbox/tools/capture_galculator_buttons.py ausführen"

WIDTH = 1280
HEIGHT = 800
MIN_BUTTONS = 15
MIN_HITS = 15
MAX_SLOPE_DEVIATION = 0.02
MAX_CENTER_OFFSET_PX = 3.0
CENTER_X = WIDTH / 2
CENTER_Y = HEIGHT / 2


class ButtonRef(BaseModel):
    """Eine galculator-Taste in Bildschirmpixeln (linke obere Ecke und Größe)."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    label: str
    left: int
    top: int
    width: int
    height: int

    @property
    def center_x(self) -> float:
        return self.left + self.width / 2

    @property
    def center_y(self) -> float:
        return self.top + self.height / 2

    def contains(self, x: int, y: int) -> bool:
        """Ränder inklusive: erstes bis letztes Pixel der Taste."""
        return (
            self.left <= x <= self.left + self.width - 1
            and self.top <= y <= self.top + self.height - 1
        )


_BUTTONS_ADAPTER = TypeAdapter(list[ButtonRef])


@dataclass(frozen=True)
class Reference:
    screenshot: bytes
    buttons: list[ButtonRef]


def _load_reference() -> Reference:
    """Lädt und validiert die Referenzdaten; fehlen sie, schlägt der Test fehl (kein Skip)."""
    missing = [p.name for p in (SCREENSHOT_PATH, BUTTONS_PATH) if not p.is_file()]
    if missing:
        pytest.fail(f"Referenzdaten fehlen ({', '.join(missing)}): {CAPTURE_HINT}")
    try:
        buttons = _BUTTONS_ADAPTER.validate_json(BUTTONS_PATH.read_bytes())
    except ValidationError as exc:
        pytest.fail(f"{BUTTONS_PATH.name} hat ein ungültiges Format: {exc}")
    return Reference(screenshot=SCREENSHOT_PATH.read_bytes(), buttons=buttons)


def _context(label: str, screenshot: bytes) -> DecisionContext:
    screen = ScreenSize(width=WIDTH, height=HEIGHT)
    task = Task(
        id=f"e2e-galculator-{label}",
        goal=f"Click the button labeled {label}",
        screen=screen,
        allowed_kinds=frozenset({ActionKind.CLICK}),
    )
    observation = Observation(fingerprint=f"fp-galculator-{label}", size=screen, image=screenshot)
    return DecisionContext(task=task, observation=observation, history=())


def test_reference_data_is_valid_and_plausible() -> None:
    reference = _load_reference()

    with Image.open(io.BytesIO(reference.screenshot)) as image:
        assert image.format == "PNG", f"{SCREENSHOT_PATH.name} ist kein PNG"
        assert image.size == (WIDTH, HEIGHT), f"Screenshot ist {image.size}, erwartet 1280x800"

    buttons = reference.buttons
    assert len(buttons) >= MIN_BUTTONS, f"nur {len(buttons)} Tasten, erwartet ≥ {MIN_BUTTONS}"

    labels = [b.label for b in buttons]
    assert all(label.strip() for label in labels), "leeres Label in den Referenzdaten"
    duplicates = sorted({label for label in labels if labels.count(label) > 1})
    assert not duplicates, f"Labels nicht eindeutig: {duplicates}"

    for b in buttons:
        assert b.width > 0, f"{b.label}: width ≤ 0"
        assert b.height > 0, f"{b.label}: height ≤ 0"
        assert b.left >= 0, f"{b.label}: left < 0"
        assert b.top >= 0, f"{b.label}: top < 0"
        assert b.left + b.width <= WIDTH, f"{b.label}: ragt rechts aus dem Bild"
        assert b.top + b.height <= HEIGHT, f"{b.label}: ragt unten aus dem Bild"


def _fit(axis: str, centers: list[float], clicks: list[float]) -> tuple[float, float]:
    try:
        slope, intercept = statistics.linear_regression(centers, clicks)
    except statistics.StatisticsError as exc:
        pytest.fail(f"Regression für {axis} nicht möglich: {exc}")
    return slope, intercept


def test_click_coordinates_have_no_scale_or_offset_error(request: pytest.FixtureRequest) -> None:
    # Referenzdaten zuerst: Fehlen sie, ist der Test rot, auch ohne Key oder Server.
    reference = _load_reference()
    decider: GuiOwlDecider = request.getfixturevalue("gui_owl_decider")

    rows: list[str] = []
    centers_x: list[float] = []
    centers_y: list[float] = []
    clicks_x: list[float] = []
    clicks_y: list[float] = []
    hits = 0

    for button in reference.buttons:
        try:
            decision = decider.decide(_context(button.label, reference.screenshot))
        except Exception as exc:
            pytest.fail(f"decide für Taste {button.label!r} fehlgeschlagen: {type(exc).__name__}")
        center = f"({button.center_x:.1f}, {button.center_y:.1f})"
        action = decision.action
        if isinstance(action, Click):
            x, y = action.point.x, action.point.y
            hit = button.contains(x, y)
            deviation = math.hypot(x - button.center_x, y - button.center_y)
            if hit:
                # Regression nur über Treffer: Fehlklicks sind Verwechslungen, keine Skalierung.
                hits += 1
                centers_x.append(button.center_x)
                centers_y.append(button.center_y)
                clicks_x.append(float(x))
                clicks_y.append(float(y))
            rows.append(
                f"{button.label:<12} {center:<16} {f'({x}, {y})':<24} "
                f"{deviation:>8.1f} {'ja' if hit else 'nein'}"
            )
        else:
            rows.append(f"{button.label:<12} {center:<16} {action!r:<24} {'-':>8} nein")

    total = len(reference.buttons)
    print()
    print(f"{'Taste':<12} {'Mitte':<16} {'Klick/Aktion':<24} {'Abw. px':>8} Treffer")
    for row in rows:
        print(row)
    print(f"Trefferquote: {hits}/{total} = {hits / total:.1%}")

    assert hits >= MIN_HITS, (
        f"nur {hits} Treffer von {total} Tasten: Regression über Treffer braucht mindestens "
        f"{MIN_HITS}"
    )
    a_x, b_x = _fit("x", centers_x, clicks_x)
    a_y, b_y = _fit("y", centers_y, clicks_y)
    # Versatz in der Bildschirmmitte statt b (Wert bei 0, weit außerhalb der Tasten).
    offset_x = a_x * CENTER_X + b_x - CENTER_X
    offset_y = a_y * CENTER_Y + b_y - CENTER_Y
    print(f"Regression über {hits} Treffer:")
    print(f"x: a = {a_x:.4f}, b = {b_x:.2f} px, Versatz bei {CENTER_X:g} = {offset_x:.2f} px")
    print(f"y: a = {a_y:.4f}, b = {b_y:.2f} px, Versatz bei {CENTER_Y:g} = {offset_y:.2f} px")

    assert abs(a_x - 1) <= MAX_SLOPE_DEVIATION, f"x: Faktor a = {a_x:.4f}, erwartet 1 ± 0,02"
    assert abs(offset_x) <= MAX_CENTER_OFFSET_PX, (
        f"x: Versatz in der Mitte ({CENTER_X:g}) = {offset_x:.2f} px, "
        f"erwartet |Versatz| ≤ {MAX_CENTER_OFFSET_PX:g}"
    )
    assert abs(a_y - 1) <= MAX_SLOPE_DEVIATION, f"y: Faktor a = {a_y:.4f}, erwartet 1 ± 0,02"
    assert abs(offset_y) <= MAX_CENTER_OFFSET_PX, (
        f"y: Versatz in der Mitte ({CENTER_Y:g}) = {offset_y:.2f} px, "
        f"erwartet |Versatz| ≤ {MAX_CENTER_OFFSET_PX:g}"
    )
