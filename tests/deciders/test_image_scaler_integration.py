"""Pillow-ImageScaler im Zusammenspiel (docs/SPEC-IMAGE-SCALER.md, Abschnitte 2, 5, 6).

- Protocol: `PillowImageScaler()` lässt sich mypy-sauber als `ImageScaler` übergeben.
- Echter `ClaudeDecider` mit Fake-Client: Das Bild im Request ist ein PNG in `geometry.image`.
- Echter Runner: kaputter Screenshot → Ende mit CRASH; gültiger Screenshot → normaler Lauf.
"""

from __future__ import annotations

from anthropic.types import Message
from claude_fakes import (
    ApprovingGate,
    FakeMessagesClient,
    FixedGoalCheck,
    ListRecorder,
    SimpleEnvironment,
    TickingClock,
    all_images,
    big_screen,
    context,
    make_task,
    message,
    observation,
    tool_use,
)
from png_tools import assert_only_core_chunks, assert_solid, decode, solid_png

from click_agent.core.protocols import Observation
from click_agent.core.runner import EndCause, RunnerDeps, RunResult, run
from click_agent.core.state_machine import RunState
from click_agent.deciders.claude import ClaudeConfig, ClaudeDecider, ImageScaler
from click_agent.deciders.image_scaler import ImageScaleError, PillowImageScaler
from click_agent.domain.actions import Click, ExecutableAction
from click_agent.domain.geometry import ImageSize, ScreenGeometry
from click_agent.domain.task import ScreenSize

_COLOR = (30, 160, 90)


def _click_then_finish() -> list[Message | Exception]:
    return [
        message([tool_use("left_click", {"coordinate": [10, 20]}, block_id="toolu_I1")]),
        message(
            [tool_use("finish", {"status": "success", "reason": "erledigt"}, block_id="toolu_I2")]
        ),
    ]


class _PngEnvironment:
    """Liefert bei jeder Beobachtung einen echten, einfarbigen PNG-Screenshot in Bildschirmgröße."""

    def __init__(self, screen: ScreenSize) -> None:
        self.screen = screen
        self.executed: list[ExecutableAction] = []
        self._count = 0

    def observe(self) -> Observation:
        self._count += 1
        return Observation(
            fingerprint=f"fp-{self._count}",
            size=self.screen,
            image=solid_png(self.screen.width, self.screen.height, _COLOR),
        )

    def execute(self, action: ExecutableAction) -> None:
        self.executed.append(action)


def _run_with(
    environment: _PngEnvironment | SimpleEnvironment, client: FakeMessagesClient
) -> RunResult:
    deps = RunnerDeps(
        decider=ClaudeDecider(ClaudeConfig(), client, PillowImageScaler()),
        environment=environment,
        human=ApprovingGate(),
        goal_check=FixedGoalCheck(True),
        recorder=ListRecorder(),
        clock=TickingClock(),
    )
    return run(make_task(environment.screen), deps)


# --- Protocol ----------------------------------------------------------------------------------


def test_pillow_scaler_satisfies_image_scaler_protocol() -> None:
    scaler: ImageScaler = PillowImageScaler()  # mypy prüft die Zuweisung an das Protocol
    out = scaler.scale(solid_png(8, 6, _COLOR), ImageSize(width=4, height=3))
    assert decode(out).size == (4, 3)


# --- ClaudeDecider -----------------------------------------------------------------------------


def test_claude_decider_sends_png_in_geometry_image_size() -> None:
    screen = big_screen()
    geometry = ScreenGeometry.for_screen(screen)
    raw = solid_png(screen.width, screen.height, _COLOR)
    client = FakeMessagesClient(
        [message([tool_use("left_click", {"coordinate": [10, 20]}, block_id="toolu_D1")])]
    )
    decider = ClaudeDecider(ClaudeConfig(), client, PillowImageScaler())

    decision = decider.decide(context(task=make_task(screen), obs=observation(screen, image=raw)))

    assert isinstance(decision.action, Click)
    assert len(client.requests) == 1
    images = all_images(client.requests[0])
    assert len(images) == 1
    sent = images[0]
    assert sent != raw
    assert_only_core_chunks(sent)
    image = decode(sent)
    assert image.mode == "RGB"
    assert image.size == (geometry.image.width, geometry.image.height)
    assert image.size == (1280, 800)
    assert_solid(image, _COLOR)


# --- Runner ------------------------------------------------------------------------------------


def test_valid_screenshots_with_pillow_scaler_lead_to_success() -> None:
    environment = _PngEnvironment(big_screen())
    client = FakeMessagesClient(_click_then_finish())

    result = _run_with(environment, client)

    assert result.state == RunState.ERFOLG
    assert result.cause == EndCause.GOAL_MET
    assert len(client.requests) == 2
    assert environment.executed != []
    for request in client.requests:
        for png in all_images(request):
            assert decode(png).size == (1280, 800)


def test_broken_screenshot_ends_run_as_crash() -> None:
    """Abschnitt 5: `ImageScaleError` ist weder `DecisionError` noch `ClaudeFatalError` → CRASH."""
    environment = SimpleEnvironment(big_screen())  # liefert Bytes, die kein gültiges PNG sind
    broken = environment.observe().image
    try:
        PillowImageScaler().scale(broken, ImageSize(width=1280, height=800))
    except ImageScaleError:
        pass
    else:
        raise AssertionError("Vorbedingung: der Screenshot muss als kaputt abgelehnt werden")
    client = FakeMessagesClient(_click_then_finish())

    result = _run_with(environment, client)

    assert result.cause == EndCause.CRASH
    assert result.state == RunState.FEHLGESCHLAGEN
    assert client.requests == [], "kein Request mit kaputtem Bild"
    assert environment.executed == []
