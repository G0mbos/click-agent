"""Export ins ms-swift-Format: Ausgabe, Nachrichten, Antworten, Bilder (SPEC-TRAININGSDATEN, 6).

Unit-Tests über die öffentliche Schnittstelle `export_runs` mit kleinen Läufen in `tmp_path`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from export_fixtures import (
    BEREICH_ALPHA,
    DATA_SENTENCE,
    GOAL,
    HINT_SENTENCES,
    IMAGE_TAG,
    STANDARD_ACTION_TEXTS,
    USER_INTRO,
    ZIEL_ALPHA,
    ZIEL_BETA,
    ZIEL_GAMMA,
    TraceStep,
    all_output_text,
    assert_reply_matches,
    content,
    examples_of,
    images,
    make_dirs,
    messages,
    png,
    point_for,
    read_train,
    run_of,
    standard_plan_steps,
    standard_scenario,
    standard_steps,
    target,
    wait_reply,
    write_plan,
    write_run,
    write_task,
)
from PIL import Image

from click_agent.deciders.gui_owl import SYSTEM_PROMPT, parse_reply
from click_agent.deciders.image_scaler import PillowImageScaler
from click_agent.domain.actions import Click
from click_agent.domain.geometry import ScreenGeometry
from click_agent.domain.task import ScreenSize
from click_agent.export import ExportReport


def _expected_messages(
    texts: tuple[str, ...] | list[str], replies: list[str], k: int, goal: str = GOAL
) -> list[dict[str, object]]:
    """Aus der Spezifikation: Nachrichten des Adapters (image_window 5, kein Hinweis) im
    ms-swift-Format; `k` = Anzahl vorheriger exportierter Schritte."""
    start = max(k - 4, 0)
    previous = [f"Step {i + 1}: {texts[i]}" for i in range(start)]
    instruction = (
        f"{USER_INTRO}\n\nInstruction: {goal} {DATA_SENTENCE}\n\n"
        f"Previous actions:\n{chr(10).join(previous) if previous else 'None'}"
    )
    result: list[dict[str, object]] = [{"role": "system", "content": SYSTEM_PROMPT}]
    for i in range(start, k):
        result.append({"role": "user", "content": (instruction if i == start else "") + IMAGE_TAG})
        result.append({"role": "assistant", "content": replies[i], "loss": False})
    result.append({"role": "user", "content": (instruction if start == k else "") + IMAGE_TAG})
    result.append({"role": "assistant", "content": replies[k], "loss": True})
    return result


# --- Umfang, Reihenfolge, Bericht ------------------------------------------------------------


def test_one_example_per_trace_step_including_end(tmp_path: Path) -> None:
    scenario = standard_scenario(tmp_path)
    scenario.dirs.export()
    assert len(read_train(scenario.dirs.out)) == 7


def test_report_lists_used_run_and_counts_examples(tmp_path: Path) -> None:
    scenario = standard_scenario(tmp_path)
    report = scenario.dirs.export()
    assert report == ExportReport(verwendet=["lauf-a"], verworfen={}, beispiele=7)


def test_bericht_json_contains_the_report(tmp_path: Path) -> None:
    scenario = standard_scenario(tmp_path)
    report = scenario.dirs.export()
    bericht = json.loads((scenario.dirs.out / "bericht.json").read_text(encoding="utf-8"))
    assert bericht == report.model_dump(mode="json")
    assert ExportReport.model_validate(bericht) == report


def test_runs_are_sorted_by_id_and_steps_keep_their_order(tmp_path: Path) -> None:
    scenario = standard_scenario(tmp_path, run_ids=("lauf-b", "lauf-a", "lauf-c"))
    report = scenario.dirs.export()
    assert report.verwendet == ["lauf-a", "lauf-b", "lauf-c"]
    examples = read_train(scenario.dirs.out)
    assert [run_of(e) for e in examples] == ["lauf-a"] * 7 + ["lauf-b"] * 7 + ["lauf-c"] * 7
    for run_id in report.verwendet:
        texts = [parse_reply(target(e)).action_text for e in examples_of(scenario.dirs.out, run_id)]
        assert texts == list(STANDARD_ACTION_TEXTS)
    assert report.beispiele == 21


def test_every_line_has_only_messages_and_images(tmp_path: Path) -> None:
    scenario = standard_scenario(tmp_path)
    scenario.dirs.export()
    for example in read_train(scenario.dirs.out):
        assert set(example) == {"messages", "images"}


# --- Nachrichten -----------------------------------------------------------------------------


def test_system_message_is_the_system_prompt_without_loss(tmp_path: Path) -> None:
    scenario = standard_scenario(tmp_path)
    scenario.dirs.export()
    for example in read_train(scenario.dirs.out):
        assert messages(example)[0] == {"role": "system", "content": SYSTEM_PROMPT}


def test_first_example_has_instruction_goal_data_sentence_and_no_previous_actions(
    tmp_path: Path,
) -> None:
    scenario = standard_scenario(tmp_path)
    scenario.dirs.export()
    first = read_train(scenario.dirs.out)[0]
    user = messages(first)[1]
    assert user == {
        "role": "user",
        "content": (
            f"{USER_INTRO}\n\nInstruction: {GOAL} {DATA_SENTENCE}\n\nPrevious actions:\nNone"
            f"{IMAGE_TAG}"
        ),
    }
    assert len(messages(first)) == 3


def test_messages_match_the_adapter_layout_for_every_step(tmp_path: Path) -> None:
    """Exakter Aufbau inkl. Bildfenster 5: ab Schritt 6 werden alte Schritte zu `Step N:`."""
    scenario = standard_scenario(tmp_path)
    scenario.dirs.export()
    examples = read_train(scenario.dirs.out)
    replies = [target(e) for e in examples]
    for k, example in enumerate(examples):
        assert messages(example) == _expected_messages(STANDARD_ACTION_TEXTS, replies, k), k


def test_previous_actions_are_numbered_consecutively_despite_gaps(tmp_path: Path) -> None:
    """Trace-Schritt 4 fehlt (gescheitert); der Verlauf zählt trotzdem 1, 2, 3 …"""
    scenario = standard_scenario(tmp_path)
    scenario.dirs.export()
    last = read_train(scenario.dirs.out)[-1]
    user_text = content(messages(last)[1])
    assert "Previous actions:\nStep 1: Click the alpha button.\n" in user_text
    assert "Step 2: Type the text 'Porto' into the field." in user_text
    assert "Step 3:" not in user_text  # Schritt 3 steht schon als Bild/Antwort-Paar im Fenster
    assert "Step 8" not in user_text


def test_only_the_target_reply_has_loss_true(tmp_path: Path) -> None:
    scenario = standard_scenario(tmp_path)
    scenario.dirs.export()
    for example in read_train(scenario.dirs.out):
        msgs = messages(example)
        assert msgs[-1]["role"] == "assistant"
        assert msgs[-1]["loss"] is True
        for message in msgs[:-1]:
            if message["role"] == "assistant":
                assert message["loss"] is False
            else:
                assert "loss" not in message


def test_history_replies_repeat_the_earlier_targets(tmp_path: Path) -> None:
    scenario = standard_scenario(tmp_path)
    scenario.dirs.export()
    examples = read_train(scenario.dirs.out)
    replies = [target(e) for e in examples]
    for k, example in enumerate(examples):
        history = [content(m) for m in messages(example)[:-1] if m["role"] == "assistant"]
        assert history == replies[max(k - 4, 0) : k]


# --- Antworten (mechanisch, Roundtrip) -------------------------------------------------------


def test_every_reply_roundtrips_to_the_recorded_action(tmp_path: Path) -> None:
    scenario = standard_scenario(tmp_path)
    scenario.dirs.export()
    steps = scenario.steps["lauf-a"]
    screen = ScreenSize(width=1280, height=800)
    for example, step, text in zip(
        read_train(scenario.dirs.out), steps, STANDARD_ACTION_TEXTS, strict=True
    ):
        assert_reply_matches(target(example), text, step.action, screen)


def test_wait_step_gets_the_mechanical_wait_reply(tmp_path: Path) -> None:
    scenario = standard_scenario(tmp_path)
    scenario.dirs.export()
    assert target(read_train(scenario.dirs.out)[2]) == wait_reply(1.5)


def test_double_click_is_exported_as_double_click(tmp_path: Path) -> None:
    scenario = standard_scenario(tmp_path)
    scenario.dirs.export()
    parsed = parse_reply(target(read_train(scenario.dirs.out)[3]))
    assert parsed.action == "double_click"


def test_click_is_exported_as_left_click_with_coordinates_0_to_1000(tmp_path: Path) -> None:
    scenario = standard_scenario(tmp_path)
    scenario.dirs.export()
    for index in (0, 3, 5):
        parsed = parse_reply(target(read_train(scenario.dirs.out)[index]))
        coordinate = parsed.arguments["coordinate"]
        assert isinstance(coordinate, list)
        assert len(coordinate) == 2
        for value in coordinate:
            assert isinstance(value, int)
            assert not isinstance(value, bool)
            assert 0 <= value <= 1000
    assert parse_reply(target(read_train(scenario.dirs.out)[0])).action == "left_click"


def test_end_step_terminates_with_success(tmp_path: Path) -> None:
    scenario = standard_scenario(tmp_path)
    scenario.dirs.export()
    parsed = parse_reply(target(read_train(scenario.dirs.out)[-1]))
    assert parsed.action == "terminate"
    assert parsed.arguments["status"] == "success"
    assert parsed.action_text == "Terminate the task with success."


def test_type_and_key_replies_carry_text_and_keys(tmp_path: Path) -> None:
    scenario = standard_scenario(tmp_path)
    scenario.dirs.export()
    examples = read_train(scenario.dirs.out)
    typed = parse_reply(target(examples[1]))
    assert typed.action == "type"
    assert typed.arguments["text"] == "Porto"
    key = parse_reply(target(examples[4]))
    assert key.action == "key"


# --- Bilder ----------------------------------------------------------------------------------


def test_image_count_equals_image_tags_and_is_at_most_five(tmp_path: Path) -> None:
    scenario = standard_scenario(tmp_path)
    scenario.dirs.export()
    for example in read_train(scenario.dirs.out):
        tags = sum(content(m).count(IMAGE_TAG) for m in messages(example))
        assert tags == len(images(example))
        assert 1 <= len(images(example)) <= 5


def test_image_paths_are_relative_and_exist(tmp_path: Path) -> None:
    scenario = standard_scenario(tmp_path)
    scenario.dirs.export()
    pattern = re.compile(r"images/lauf-a/[0-9]{3}\.png")
    for example in read_train(scenario.dirs.out):
        for path in images(example):
            assert pattern.fullmatch(path), path
            assert (scenario.dirs.out / path).is_file()


def test_image_names_follow_the_trace_step_numbers_with_gaps(tmp_path: Path) -> None:
    """Trace-Schritt 4 fehlt: die Bilder heißen 001, 002, 003, 005, 006, 007, 008."""
    scenario = standard_scenario(tmp_path)
    scenario.dirs.export()
    own = [images(e)[-1] for e in read_train(scenario.dirs.out)]
    assert own == [f"images/lauf-a/{s.number:03d}.png" for s in scenario.steps["lauf-a"]]
    written = sorted(p.name for p in (scenario.dirs.out / "images" / "lauf-a").iterdir())
    assert written == ["001.png", "002.png", "003.png", "005.png", "006.png", "007.png", "008.png"]


def test_tasks_and_plans_folders_need_not_be_siblings(tmp_path: Path) -> None:
    """Aufgabe aus --aufgaben/<id>.json, Plan aus --plaene/<plan.file>, egal wo sie liegen."""
    dirs = make_dirs(tmp_path / "basis")
    dirs.aufgaben = tmp_path / "a" / "aufgaben"
    dirs.plaene = tmp_path / "b" / "tief" / "plaene"
    dirs.aufgaben.mkdir(parents=True)
    dirs.plaene.mkdir(parents=True)
    write_plan(dirs.plaene)
    write_task(dirs.aufgaben, "lauf-a")
    write_run(dirs.laeufe, "lauf-a", standard_steps())
    report = dirs.export()
    assert report.verwendet == ["lauf-a"]
    assert report.verworfen == {}
    assert report.beispiele == 7


def test_history_images_are_the_images_of_the_previous_steps(tmp_path: Path) -> None:
    scenario = standard_scenario(tmp_path)
    scenario.dirs.export()
    examples = read_train(scenario.dirs.out)
    own = [images(e)[-1] for e in examples]
    assert len(set(own)) == len(own)
    for k, example in enumerate(examples):
        assert images(example) == own[max(k - 4, 0) : k + 1]


def test_images_are_scaled_exactly_like_the_adapter_sends_them(tmp_path: Path) -> None:
    scenario = standard_scenario(tmp_path)
    scenario.dirs.export()
    geometry = ScreenGeometry.for_screen(ScreenSize(width=1280, height=800))
    scaler = PillowImageScaler()
    for example, step in zip(read_train(scenario.dirs.out), scenario.steps["lauf-a"], strict=True):
        written = (scenario.dirs.out / images(example)[-1]).read_bytes()
        assert written == scaler.scale(step.image, geometry.image)
        with Image.open(scenario.dirs.out / images(example)[-1]) as image:
            assert image.format == "PNG"
            assert image.mode == "RGB"


def test_large_screen_images_are_scaled_down_to_the_model_size(tmp_path: Path) -> None:
    dirs = make_dirs(tmp_path)
    screen = ScreenSize(width=2560, height=1600)
    plan = [dict(plan_step) for plan_step in standard_plan_steps()]
    for plan_step in plan:
        plan_step.pop("bereich", None)  # Bereiche gelten für 1280x800
    write_plan(dirs.plaene, plan)
    write_task(dirs.aufgaben, "gross", screen=screen)
    steps = standard_steps(screen)
    write_run(dirs.laeufe, "gross", steps)
    report = dirs.export()
    assert report.verwendet == ["gross"]
    geometry = ScreenGeometry.for_screen(screen)
    scaler = PillowImageScaler()
    for example, step in zip(read_train(dirs.out), steps, strict=True):
        path = dirs.out / images(example)[-1]
        with Image.open(path) as image:
            assert image.size == (geometry.image.width, geometry.image.height)
        assert path.read_bytes() == scaler.scale(step.image, geometry.image)
    for example, step, text in zip(read_train(dirs.out), steps, STANDARD_ACTION_TEXTS, strict=True):
        assert_reply_matches(target(example), text, step.action, screen)


# --- Herkunft ----------------------------------------------------------------------------------


def test_output_contains_no_hint_sentences_and_no_plan_targets(tmp_path: Path) -> None:
    scenario = standard_scenario(tmp_path)
    scenario.dirs.export()
    text = all_output_text(scenario.dirs.out)
    for sentence in (*HINT_SENTENCES, ZIEL_ALPHA, ZIEL_BETA, ZIEL_GAMMA):
        assert sentence not in text
    for marker in ("ZIEL-ALPHA", "ZIEL-BETA", "ZIEL-GAMMA", "Plan bb"):
        assert marker not in text


def test_target_text_is_kept_when_gui_owl_wrote_it_in_the_rationale(tmp_path: Path) -> None:
    dirs = make_dirs(tmp_path)
    write_plan(dirs.plaene)
    write_task(dirs.aufgaben, "lauf-a")
    steps = standard_steps()
    steps[0] = TraceStep(
        number=1,
        action=steps[0].action,
        rationale=f"Plan bb, Schritt 1/6: Click {ZIEL_ALPHA}.",
        image=steps[0].image,
    )
    write_run(dirs.laeufe, "lauf-a", steps)
    dirs.export()
    assert parse_reply(target(read_train(dirs.out)[0])).action_text == f"Click {ZIEL_ALPHA}."


# --- Ränder des Bereichs, Ausgabeordner, Determinismus ------------------------------------------


def test_click_on_the_edge_of_bereich_is_accepted(tmp_path: Path) -> None:
    """Ränder inklusive: x = x1 und y = y2 des Bereichs."""
    dirs = make_dirs(tmp_path)
    screen = ScreenSize(width=1000, height=1000)  # 1:1, jeder Pixel ist erreichbar
    write_plan(dirs.plaene)
    write_task(dirs.aufgaben, "rand", screen=screen)
    steps = standard_steps(screen)
    x1, _, _, y2 = BEREICH_ALPHA
    steps[0] = TraceStep(
        number=1,
        action=Click(point=point_for(x1, y2, screen)),
        rationale=steps[0].rationale,
        image=png(1000, 1000, (1, 2, 3)),
    )
    steps[3] = TraceStep(
        number=steps[3].number,
        action=Click(point=point_for(400, 350, screen), count=2),  # x2, y2 von BEREICH_BETA
        rationale=steps[3].rationale,
        image=steps[3].image,
    )
    write_run(dirs.laeufe, "rand", steps)
    report = dirs.export()
    assert report.verwendet == ["rand"]
    assert report.verworfen == {}


def test_missing_out_folder_is_created(tmp_path: Path) -> None:
    scenario = standard_scenario(tmp_path)
    nested = tmp_path / "neu" / "tief"
    scenario.dirs.out = nested
    scenario.dirs.export()
    assert (nested / "train.jsonl").is_file()


def test_existing_empty_out_folder_is_used(tmp_path: Path) -> None:
    scenario = standard_scenario(tmp_path)
    scenario.dirs.out.mkdir()
    scenario.dirs.export()
    assert (scenario.dirs.out / "bericht.json").is_file()


def _tree(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_export_twice_gives_byte_identical_output(tmp_path: Path) -> None:
    scenario = standard_scenario(tmp_path, run_ids=("lauf-b", "lauf-a"))
    scenario.dirs.export()
    first = _tree(scenario.dirs.out)
    scenario.dirs.out = tmp_path / "out2"
    scenario.dirs.export()
    assert _tree(scenario.dirs.out) == first
    assert "train.jsonl" in first
    assert "bericht.json" in first
