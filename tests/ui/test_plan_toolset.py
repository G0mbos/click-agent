"""`RunPlan.cdp_url` und `toolset` (docs/SPEC-BROWSER-TOOLSET.md, Abschnitte 8 und 12.1).

Die Umgebung nimmt `cdp_url` aus dem `DomGoal` der Vorlage, auch bei Freitext (`goal = None`).
Im Computer-Modus ist `cdp_url` `None`.
"""

from __future__ import annotations

from ui_fakes import (
    WEB_GOAL,
    clipboard_template,
    dom_goal_data,
    start_request,
    template,
    template_data,
)

from click_agent.cli import TaskFile
from click_agent.ui.plan import build_run_plan


def browser_template() -> TaskFile:
    data = template_data(task_id="web", goal=WEB_GOAL, title=None, goal_spec=dom_goal_data())
    data["toolset"] = "browser"
    return TaskFile.model_validate(data)


def test_browser_template_goal_carries_cdp_url_from_dom_goal() -> None:
    result = build_run_plan(browser_template(), "web", start_request(WEB_GOAL, "web"))
    assert result.verified is True
    assert result.cdp_url == "http://127.0.0.1:9222"


def test_free_text_on_browser_template_keeps_cdp_url_without_goal() -> None:
    result = build_run_plan(browser_template(), "web", start_request("Öffne die Hilfe.", "web"))
    assert result.verified is False
    assert result.goal is None
    assert result.cdp_url == "http://127.0.0.1:9222"


def test_computer_templates_have_no_cdp_url() -> None:
    editor = build_run_plan(template(), "editor", start_request())
    rechner = build_run_plan(clipboard_template(), "rechner", start_request("Rechne.", "rechner"))
    assert editor.cdp_url is None
    assert rechner.cdp_url is None


def test_computer_template_with_dom_goal_has_no_cdp_url() -> None:
    tpl = template(task_id="web", goal=WEB_GOAL, title=None, goal_spec=dom_goal_data())
    assert tpl.toolset == "computer"
    result = build_run_plan(tpl, "web", start_request(WEB_GOAL, "web"))
    assert result.cdp_url is None
