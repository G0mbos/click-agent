"""E2E: Recorder in der echten Sandbox (Docker, Image `click-agent-sandbox`).

Prüft nur, dass ein mit xdotool erzeugter Klick und Text in `events.jsonl` ankommen.
Kein Modellaufruf, keine Kosten. Start: `uv run pytest -m e2e tests/e2e/test_recording_live.py`.
"""

from __future__ import annotations

import shutil
import subprocess
import time

import pytest

from click_agent.recording import (
    DockerRecordingSandbox,
    Step,
    parse_events_jsonl,
    to_steps,
)

pytestmark = pytest.mark.e2e

IMAGE = "click-agent-sandbox"
CONTAINER = "click-agent-record-e2e"
TASK_ID = "gnucash-porto"


def _xdotool(*args: str) -> None:
    subprocess.run(  # noqa: S603  (feste Argumente, nur Testcontainer)
        ["docker", "exec", "-e", "DISPLAY=:99", CONTAINER, "xdotool", *args],  # noqa: S607
        check=True,
        timeout=30,
    )


def test_xdotool_click_and_text_arrive_in_events() -> None:
    if shutil.which("docker") is None:
        pytest.skip("docker nicht gefunden")
    sandbox = DockerRecordingSandbox(container_name=CONTAINER, image=IMAGE, port=16080)
    try:
        url = sandbox.start(TASK_ID)
        assert url.startswith("http://127.0.0.1:16080")
        time.sleep(5)  # Recorder bereit
        _xdotool("mousemove", "100", "120", "click", "1")
        time.sleep(1)
        _xdotool("type", "--delay", "50", "ab")
        time.sleep(1)
        events_jsonl, bilder = sandbox.stop_recording()
    finally:
        sandbox.close()
    steps = to_steps(parse_events_jsonl(events_jsonl))
    clicks = [s for s in steps if s.kind == "click"]
    assert clicks, "Klick fehlt in events.jsonl"
    assert (clicks[0].x, clicks[0].y) == (100, 120)
    assert clicks[0].bild is not None
    assert clicks[0].bild in bilder
    assert Step(kind="type", text="ab") in steps
