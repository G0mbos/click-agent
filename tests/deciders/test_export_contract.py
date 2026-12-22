"""Contract: Export == was `GuiOwlDecider` an die API schickt (docs/SPEC-TRAININGSDATEN.md, 6).

Der Adapter wird mit Fake-Client und echtem Pillow-Scaler Schritt für Schritt durch denselben
Verlauf geführt; der Fake antwortet mit den exportierten Ziel-Antworten. Jeder aufgezeichnete
Request muss nach der ms-swift-Umformung (Text + `<image>` als ein String, `loss`) genau dem
exportierten Beispiel entsprechen, die Bilder byte-gleich den exportierten Dateien. Zusätzlich
muss der Adapter aus jeder Ziel-Antwort wieder die aufgezeichnete Aktion machen.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import pytest
from export_fixtures import (
    GOAL,
    IMAGE_TAG,
    Dirs,
    TraceStep,
    assert_same_action,
    images,
    make_dirs,
    messages,
    read_train,
    standard_plan_steps,
    standard_steps,
    target,
    write_plan,
    write_run,
    write_task,
)
from gui_owl_fakes import (
    FakeChatClient,
    completion,
    image_of,
    make_task,
    messages_of,
    parts_of,
)

from click_agent.core.protocols import DecisionContext, Observation, StepOutcome, StepRecord
from click_agent.deciders.gui_owl import GuiOwlConfig, GuiOwlDecider
from click_agent.deciders.image_scaler import PillowImageScaler
from click_agent.domain.task import ScreenSize


def _swift(message: Mapping[str, object]) -> tuple[dict[str, object], list[bytes]]:
    """Request-Nachricht → ms-swift-Form (ohne `loss`) und die Bilder in Reihenfolge."""
    if isinstance(message["content"], str):
        return {"role": message["role"], "content": message["content"]}, []
    text = ""
    found: list[bytes] = []
    for part in parts_of(message):
        if part["type"] == "image_url":
            text += IMAGE_TAG
            found.append(image_of(part))
        else:
            value = part["text"]
            assert isinstance(value, str)
            text += value
    return {"role": message["role"], "content": text}, found


def _without_loss(message: Mapping[str, object]) -> dict[str, object]:
    return {key: value for key, value in message.items() if key != "loss"}


def _scenario(tmp_path: Path, screen: ScreenSize) -> tuple[Dirs, list[TraceStep]]:
    dirs = make_dirs(tmp_path)
    plan = [dict(step) for step in standard_plan_steps()]
    if screen != ScreenSize(width=1280, height=800):
        for step in plan:
            step.pop("bereich", None)  # Bereiche gelten für 1280x800
    write_plan(dirs.plaene, plan)
    write_task(dirs.aufgaben, "lauf-a", screen=screen)
    steps = standard_steps(screen)
    write_run(dirs.laeufe, "lauf-a", steps)
    return dirs, steps


@pytest.mark.parametrize(
    "screen",
    [
        pytest.param(ScreenSize(width=1280, height=800), id="1280x800"),
        pytest.param(ScreenSize(width=2560, height=1600), id="2560x1600-verkleinert"),
    ],
)
def test_exported_messages_equal_the_adapter_requests_for_the_same_history(
    tmp_path: Path, screen: ScreenSize
) -> None:
    dirs, steps = _scenario(tmp_path, screen)
    dirs.export()
    examples = read_train(dirs.out)
    assert len(examples) == len(steps)

    client = FakeChatClient([completion(target(example)) for example in examples])
    decider = GuiOwlDecider(GuiOwlConfig(), client, PillowImageScaler())
    history: list[StepRecord] = []
    for k, (example, step) in enumerate(zip(examples, steps, strict=True)):
        ctx = DecisionContext(
            task=make_task(screen, GOAL),
            observation=Observation(fingerprint=f"fp-{k}", size=screen, image=step.image),
            history=tuple(history),
        )
        decision = decider.decide(ctx)
        assert_same_action(decision.action, step.action)

        request = client.requests[k]
        converted = [_swift(m) for m in messages_of(request)]
        sent_messages = [message for message, _ in converted]
        sent_images = [image for _, found in converted for image in found]

        exported = messages(example)
        assert sent_messages == [_without_loss(m) for m in exported[:-1]], f"Schritt {k + 1}"
        assert sent_images == [(dirs.out / p).read_bytes() for p in images(example)]
        history.append(
            StepRecord(step=k + 1, action=step.action, outcome=StepOutcome.EXECUTED, detail="")
        )
    assert len(client.requests) == len(examples)
